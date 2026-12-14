"""What a BD-J menu's compiled Java code says, read from its class files without running it: each method's
string constants and whole numbers, in the order its code uses them. A menu whose tables are in its code, not in
text files (Disney's framework on The Sorcerer's Apprentice and Toy Story 2: "23 'topMenu'", "800 'feature'",
"250 'vam'" in a class's static setup), read the way Warner's menu_base.prop is: for what plays what.

Only the class file format is read (the JVM's own, documented): no code is run, decompiled or kept."""

import struct
import zipfile

# (each opcode's length in bytes, the opcode's own included; the switches and wide worked out where met)
_LEN = [1] * 256
for _op in (0x10, 0x12, 0x15, 0x16, 0x17, 0x18, 0x19, 0x36, 0x37, 0x38, 0x39, 0x3A, 0xA9, 0xBC):
    _LEN[_op] = 2
for _op in (0x11, 0x13, 0x14, 0x84, *range(0x99, 0xA9), 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xBB, 0xBD,
            0xC0, 0xC1, 0xC6, 0xC7):
    _LEN[_op] = 3
_LEN[0xC5] = 4
for _op in (0xB9, 0xBA, 0xC8, 0xC9):
    _LEN[_op] = 5


def _pool(b):
    """A class file's constant pool: [None, (tag, value), ...] (a long's or double's second slot None), and where
    the pool ends."""
    n = struct.unpack_from(">H", b, 8)[0]
    pool, o, i = [None] * n, 10, 1
    while i < n:
        tag = b[o]
        if tag == 1:                                    # Utf8
            ln = struct.unpack_from(">H", b, o + 1)[0]
            pool[i] = ("utf8", b[o + 3:o + 3 + ln].decode("utf-8", "replace"))
            o += 3 + ln
        elif tag == 3:                                  # Integer
            pool[i] = ("int", struct.unpack_from(">i", b, o + 1)[0])
            o += 5
        elif tag == 4:                                  # Float
            o += 5
        elif tag in (5, 6):                             # Long, Double: two slots
            o += 9
            i += 1
        elif tag == 8:                                  # String
            pool[i] = ("string", struct.unpack_from(">H", b, o + 1)[0])
            o += 3
        elif tag in (7, 16, 19, 20):                    # Class, MethodType, Module, Package
            pool[i] = ("ref1", struct.unpack_from(">H", b, o + 1)[0])
            o += 3
        elif tag in (9, 10, 11, 12, 17, 18):            # field/method refs, NameAndType, (Invoke)Dynamic
            pool[i] = ("ref2", struct.unpack_from(">HH", b, o + 1))
            o += 5
        elif tag == 15:                                 # MethodHandle
            o += 4
        else:
            raise ValueError("an unknown constant (tag %d)" % tag)
        i += 1
    return pool, o


def _utf8(pool, i):
    e = pool[i] if 0 < i < len(pool) else None
    return e[1] if e and e[0] == "utf8" else ""


def _field(pool, i, typed=False):
    """A field or method reference's "class.name" ("hk.au", "dj.d"), typed its type after it too ("dj.d()Lg;":
    a method's, telling two of one name apart), or ""."""
    e = pool[i] if 0 < i < len(pool) else None
    if not e or e[0] != "ref2":
        return ""
    cls, nt = (pool[j] if 0 < j < len(pool) else None for j in e[1])
    if not cls or cls[0] != "ref1" or not nt or nt[0] != "ref2":
        return ""
    return "%s.%s%s" % (_class(pool, e[1][0]), _utf8(pool, nt[1][0]), _utf8(pool, nt[1][1]) if typed else "")


def _class(pool, i):
    """A class constant's name, dotted ("disneyFramework.startup.FirstPlayXlet"), or ""."""
    e = pool[i] if 0 < i < len(pool) else None
    return _utf8(pool, e[1]).replace("/", ".") if e and e[0] == "ref1" else ""


def _code(code, pool, calls=False, own=False):
    """A method's bytecode as [(kind, value)]: ("str", a string constant), ("int", a whole number pushed), ("get" /
    "put", a static field read or set: "hk.au"), in order; with calls, ("new", a class made: "ir") and ("call", a
    method called, its type after it: "dj.d()Lg;", "jn.<init>(Lex;Lih;Lhy;I)V") and ("case", a switch's value,
    where its case starts) too; with own, ("oget" / "oput", an object's own field read or set: "in.ab") too; other
    instructions left out."""
    out, pc, cases = [], 0, {}
    while pc < len(code):
        op = code[pc]
        for k in cases.pop(pc, ()):                     # (where a switch's case starts: ("case", its value))
            out.append(("case", k))
        if op in (0xAA, 0xAB):                          # tableswitch, lookupswitch: padded to 4 bytes
            p = (pc + 4) & ~3
            if op == 0xAA:
                lo, hi = struct.unpack_from(">ii", code, p + 4)
                jumps = [(lo + i, struct.unpack_from(">i", code, p + 12 + 4 * i)[0]) for i in range(hi - lo + 1)]
                end = p + 12 + 4 * (hi - lo + 1)
            else:
                n = struct.unpack_from(">i", code, p + 4)[0]
                jumps = [struct.unpack_from(">ii", code, p + 8 + 8 * i) for i in range(n)]
                end = p + 8 + 8 * n
            if calls:
                for k, off in jumps:
                    cases.setdefault(pc + off, []).append(k)
            pc = end
            continue
        if op == 0xC4:                                  # wide
            pc += 6 if code[pc + 1] == 0x84 else 4
            continue
        if 0x02 <= op <= 0x08:                          # iconst_m1 .. iconst_5
            out.append(("int", op - 3))
        elif op == 0x10:                                # bipush
            out.append(("int", struct.unpack_from(">b", code, pc + 1)[0]))
        elif op == 0x11:                                # sipush
            out.append(("int", struct.unpack_from(">h", code, pc + 1)[0]))
        elif op in (0x12, 0x13):                        # ldc, ldc_w
            i = code[pc + 1] if op == 0x12 else struct.unpack_from(">H", code, pc + 1)[0]
            e = pool[i] if 0 < i < len(pool) else None
            if e and e[0] == "string":
                out.append(("str", _utf8(pool, e[1])))
            elif e and e[0] == "int":
                out.append(("int", e[1]))
        elif op in (0xB2, 0xB3):                        # getstatic, putstatic
            field = _field(pool, struct.unpack_from(">H", code, pc + 1)[0])
            if field:
                out.append(("get" if op == 0xB2 else "put", field))
        elif own and op in (0xB4, 0xB5):                # getfield, putfield
            field = _field(pool, struct.unpack_from(">H", code, pc + 1)[0])
            if field:
                out.append(("oget" if op == 0xB4 else "oput", field))
        elif calls and op == 0xBB:                      # new
            out.append(("new", _class(pool, struct.unpack_from(">H", code, pc + 1)[0])))
        elif calls and 0xB6 <= op <= 0xB9:              # invokevirtual, -special, -static, -interface
            out.append(("call", _field(pool, struct.unpack_from(">H", code, pc + 1)[0], typed=True)))
        pc += _LEN[op]
    return out


def methods(b, calls=False, own=False):
    """A class file's methods: [(name, [(kind, value)])] (_code's, calls and own its; with calls, each name its type
    after it: "d()Lg;"), for the ones with code."""
    if b[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class file")
    pool, o = _pool(b)
    o += 6                                              # access flags, this class, super class
    o += 2 + 2 * struct.unpack_from(">H", b, o)[0]      # interfaces
    out = []
    for kind in ("fields", "methods"):
        count = struct.unpack_from(">H", b, o)[0]
        o += 2
        for _ in range(count):
            _flags, name, desc, attrs = struct.unpack_from(">HHHH", b, o)
            o += 8
            for _ in range(attrs):
                attr, ln = struct.unpack_from(">HI", b, o)
                if kind == "methods" and _utf8(pool, attr) == "Code":
                    code_len = struct.unpack_from(">I", b, o + 10)[0]
                    out.append((_utf8(pool, name) + (_utf8(pool, desc) if calls else ""),
                                _code(b[o + 14:o + 14 + code_len], pool, calls, own)))
                o += 6 + ln
    return out


def parent(b):
    """A class file's class and the class it extends, dotted: ("dj", "gn")."""
    if b[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class file")
    pool, o = _pool(b)
    this, sup = struct.unpack_from(">HH", b, o + 2)
    return _class(pool, this), _class(pool, sup)


def jar_methods(path, calls=False, own=False):
    """Every method of every class in a .jar (a zip), as methods() gives them: [(class, name, sequence)]. A class
    that can't be read is left out."""
    out = []
    with zipfile.ZipFile(path) as z:
        for entry in z.namelist():
            if not entry.endswith(".class"):
                continue
            try:
                out.extend((entry, name, seq) for name, seq in methods(z.read(entry), calls, own))
            except (ValueError, struct.error, IndexError, zipfile.BadZipFile):
                continue
    return out


def jar_parents(path):
    """Each class in a .jar and the class it extends: {"dj": "gn", ...}. A class that can't be read is left out."""
    out = {}
    with zipfile.ZipFile(path) as z:
        for entry in z.namelist():
            if entry.endswith(".class"):
                try:
                    this, sup = parent(z.read(entry))
                except (ValueError, struct.error, IndexError, zipfile.BadZipFile):
                    continue
                out[this] = sup
    return out
