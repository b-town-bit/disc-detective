"""Java's serialized objects (the ObjectOutputStream format, documented in Java's Object Serialization Specification),
read as plain data: an object as a dict of its fields ("_class" its class's name), an array as a list, a string as a
str. Only the bytes are read: no class is loaded and nothing is run. Made for a BD-Jive menu's playlist database
(Shrek Forever After's 00000/BlurayDataBase.dat, the "Blu-print" authoring tool's project); objects that write
their own extra data (custom writeObject) have it skipped, not read."""
import struct

MAGIC = b"\xac\xed\x00\x05"        # (a serialized stream's magic and version)
HANDLES = 0x7E0000                 # (the first back-reference's number)
NULL, REFERENCE, CLASS_DESC, OBJECT, STRING, ARRAY, END_BLOCK, LONG_STRING = (
    0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x78, 0x7C)
BLOCK_DATA, LONG_BLOCK_DATA = 0x77, 0x7A   # (raw bytes an object writes itself: a byte's or an int's length first)
WRITE_METHOD, SERIALIZABLE = 0x01, 0x02     # (a class description's flags)
PRIMITIVES = {"B": "b", "C": "H", "D": "d", "F": "f", "I": "i", "J": "q", "S": "h", "Z": "?"}
DEPTH_MOST = 200                   # objects inside objects: deeper is a broken file, not a menu's database


class _Reader:
    def __init__(self, data):
        self.data, self.at, self.handles, self.depth = data, 0, [], 0

    def take(self, fmt):
        got = struct.unpack_from(">" + fmt, self.data, self.at)
        self.at += struct.calcsize(">" + fmt)
        return got[0]

    def text(self, size):
        s = self.data[self.at:self.at + size].decode("utf-8", "replace")
        self.at += size
        return s

    def content(self):
        """The next item: an object, array, string, class description, back-reference or None."""
        tc = self.take("B")
        if tc == NULL:
            return None
        if tc == REFERENCE:
            return self.handles[self.take("I") - HANDLES]
        if tc in (STRING, LONG_STRING):
            s = self.text(self.take("H" if tc == STRING else "Q"))
            self.handles.append(s)
            return s
        self.depth += 1
        if self.depth > DEPTH_MOST:
            raise ValueError("objects nested too deep")
        try:
            if tc == CLASS_DESC:
                return self.class_desc()
            if tc == OBJECT:
                return self.instance()
            if tc == ARRAY:
                return self.array()
        finally:
            self.depth -= 1
        raise ValueError("an item of an unknown kind (0x%02x) at %d" % (tc, self.at - 1))

    def class_desc(self):
        desc = {"name": self.text(self.take("H")), "fields": []}
        self.take("Q")                                  # (its serial version id)
        self.handles.append(desc)
        desc["flags"] = self.take("B")
        for _ in range(self.take("H")):
            kind, name = chr(self.take("B")), self.text(self.take("H"))
            desc["fields"].append((kind, name, self.content() if kind in "L[" else None))
        self.skip_block()
        desc["super"] = self.content()
        return desc

    def skip_block(self):
        """Past a class's or object's extra data (raw bytes or items), to its end marker."""
        while self.data[self.at] != END_BLOCK:
            if self.data[self.at] in (BLOCK_DATA, LONG_BLOCK_DATA):
                self.at += 1
                self.at += self.take("B" if self.data[self.at - 1] == BLOCK_DATA else "i")
            else:
                self.content()
        self.at += 1

    def value(self, kind):
        return self.take(PRIMITIVES[kind]) if kind in PRIMITIVES else self.content()

    def instance(self):
        desc = self.content()
        obj = {"_class": desc["name"]}
        self.handles.append(obj)
        chain = []
        while desc:
            chain.append(desc)
            desc = desc["super"]
        for d in reversed(chain):                       # (the furthest parent's fields first)
            fields = [f for f in d["fields"] if f[0] not in "L["] + [f for f in d["fields"] if f[0] in "L["]
            for kind, name, _cls in fields:
                obj[name] = self.value(kind)
            if d["flags"] & WRITE_METHOD and d["flags"] & SERIALIZABLE:
                self.skip_block()
        return obj

    def array(self):
        desc = self.content()
        out = []
        self.handles.append(out)
        for _ in range(self.take("i")):
            out.append(self.value(desc["name"][1]))
        return out


def read(data):
    """The first object of a serialized stream (data: its bytes), as plain data; None when data isn't one. Raises
    ValueError (or struct.error, IndexError) for a stream that breaks off or holds what this doesn't read."""
    if not data.startswith(MAGIC):
        return None
    r = _Reader(data)
    r.at = len(MAGIC)
    return r.content()
