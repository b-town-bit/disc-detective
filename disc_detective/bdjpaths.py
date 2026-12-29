"""What a compiled Java method does on each of its paths, read from its class file without running it: every
method it calls, with the arguments it hands over where the code states them, path by path. A menu whose buttons
share one script that checks which button is lit (BD-Jive's Megamind: "if slot == 2: Bonus = 100, PlayBonus"),
read by telling the lit button's number in (known) and following only the branches that number takes.

Only the class file format is read (bdjclass's): no code is run. A value the code doesn't state (another call's
answer, a field) is a Call or Unknown, never a guess; a branch on one is followed both ways."""

import struct

from .bdjclass import _LEN, _class, _field, _pool, _utf8

PATHS_MOST = 64           # paths followed in one method, at most (the rest left out)
STEPS_MOST = 20000        # instructions followed in one method, all paths together
BACK_MOST = 8             # jumps back (loops) one path takes, at most: then it's left there
BUILDERS = ("java.lang.StringBuffer", "java.lang.StringBuilder")
EQUALS = "java.lang.String.equals(Ljava/lang/Object;)Z"


class Call:
    """A call's answer, unknown: what was called (ref, typed: "bdjive.c.y.f(Ljava/lang/String;)Lbdjive/c/w;"), on
    what (on: another Call, or None) and with what (args)."""
    __slots__ = ("ref", "on", "args")

    def __init__(self, ref, on, args):
        self.ref, self.on, self.args = ref, on, args

    def __repr__(self):
        return "Call(%s)" % self.ref.split("(")[0]


class Unknown:
    """A value the code doesn't state (a field, an array's element, a sum with an unknown)."""
    __repr__ = lambda self: "?"


class Joined:
    """A string built of pieces, some unknown: "gbtn" + the lit button's number."""
    __slots__ = ("parts",)

    def __init__(self, parts):
        self.parts = tuple(parts)

    def __repr__(self):
        return "Joined%r" % (self.parts,)


class _Builder:
    __slots__ = ("parts",)

    def __init__(self):
        self.parts = []


UNKNOWN = Unknown()


def method_codes(b):
    """A class file's methods' bytecode: {name + type ("e()V"): (code, pool)}; {} for a class with none."""
    if b[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class file")
    pool, o = _pool(b)
    o += 6
    o += 2 + 2 * struct.unpack_from(">H", b, o)[0]
    out = {}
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
                    out[_utf8(pool, name) + _utf8(pool, desc)] = (b[o + 14:o + 14 + code_len], pool)
                o += 6 + ln
    return out


def _arg_count(ref):
    """How many arguments a method reference's type takes ("x.a(Lq;ILjava/lang/String;)V": 3)."""
    desc = ref[ref.index("(") + 1:ref.index(")")]
    n, i = 0, 0
    while i < len(desc):
        while desc[i] == "[":
            i += 1
        i = desc.index(";", i) + 1 if desc[i] == "L" else i + 1
        n += 1
    return n


def _known(v):
    return isinstance(v, (int, str))


def _decide(op, a, b):
    """An if's outcome (True: it jumps) when both sides are known numbers; None otherwise."""
    if not (isinstance(a, int) and isinstance(b, int)):
        return None
    return {0: a == b, 1: a != b, 2: a < b, 3: a >= b, 4: a > b, 5: a <= b}[op]


def walk(code, pool, known=None, params=None):
    """A method's paths: [[(ref, on, args)], ...], each the calls one path makes, in order (ref typed, as Call's;
    on and args as the code states them: ints, strings, Call, Joined or Unknown). known: {ref: value}, the answer
    of a call the caller knows (the lit button's number); params: {local slot: value}, what the method is handed
    (an event's name: slot 1). Two known strings compared (String.equals) are known; a branch on a value not known
    is followed both ways. A path meeting an instruction not read here ends there. At most PATHS_MOST paths."""
    known = known or {}
    out, todo, steps = [], [(0, (), dict(params or {}), [], 0)], 0
    while todo and len(out) < PATHS_MOST and steps < STEPS_MOST:
        pc, stack, local, calls, back = todo.pop()
        stack, local = list(stack), dict(local)
        try:
            _follow(code, pool, known, pc, stack, local, calls, back, todo, steps)
        except _Ended as end:
            steps = end.steps
        except (IndexError, struct.error, KeyError):     # (code not as read here -- a stack run dry: the path ends)
            calls.append(("?", None, []))
            steps += 1
        out.append(calls)
    return out


class _Ended(Exception):
    def __init__(self, steps):
        self.steps = steps


def _follow(code, pool, known, pc, stack, local, calls, back, todo, steps):
    """One path of walk's, from pc: its calls into calls, the other way of each branch not known onto todo. Ends
    by raising _Ended with the steps taken so far."""
    while steps < STEPS_MOST:
        steps += 1
        if pc >= len(code):
            break
        op = code[pc]
        nxt = pc + _LEN[op]
        if op == 0x00:                                  # nop
            pass
        elif op == 0x01:                                # aconst_null
            stack.append(None)
        elif 0x02 <= op <= 0x08:                        # iconst
            stack.append(op - 3)
        elif op == 0x10:
            stack.append(struct.unpack_from(">b", code, pc + 1)[0])
        elif op == 0x11:
            stack.append(struct.unpack_from(">h", code, pc + 1)[0])
        elif op in (0x12, 0x13):                        # ldc, ldc_w
            i = code[pc + 1] if op == 0x12 else struct.unpack_from(">H", code, pc + 1)[0]
            e = pool[i] if 0 < i < len(pool) else None
            stack.append(_utf8(pool, e[1]) if e and e[0] == "string" else e[1] if e and e[0] == "int"
                         else UNKNOWN)
        elif 0x09 <= op <= 0x0F or op == 0x14:          # l/f/dconst, ldc2_w: (longs, floats, doubles not followed)
            stack.append(UNKNOWN)
        elif 0x15 <= op <= 0x19:                        # i/l/f/d/aload
            stack.append(local.get(code[pc + 1], UNKNOWN))
        elif 0x1A <= op <= 0x2D:                        # i/l/f/d/aload_n
            stack.append(local.get((op - 0x1A) % 4, UNKNOWN))
        elif 0x36 <= op <= 0x3A:                        # i/l/f/d/astore
            local[code[pc + 1]] = stack.pop()
        elif 0x3B <= op <= 0x4E:                        # i/l/f/d/astore_n
            local[(op - 0x3B) % 4] = stack.pop()
        elif op == 0x57:                                # pop
            stack.pop()
        elif op == 0x59:                                # dup
            stack.append(stack[-1])
        elif op in (0x60, 0x64, 0x68):                  # iadd, isub, imul
            b, a = stack.pop(), stack.pop()
            stack.append((a + b if op == 0x60 else a - b if op == 0x64 else a * b)
                         if isinstance(a, int) and isinstance(b, int) else UNKNOWN)
        elif 0x61 <= op <= 0x73 or 0x78 <= op <= 0x83 or 0x94 <= op <= 0x98:  # other sums, shifts, compares
            stack.pop()
            stack.pop()
            stack.append(UNKNOWN)
        elif 0x74 <= op <= 0x77 or 0x85 <= op <= 0x93:  # negations, conversions
            stack.pop()
            stack.append(UNKNOWN)
        elif op == 0x5F:                                # swap
            stack[-1], stack[-2] = stack[-2], stack[-1]
        elif op == 0x84:                                # iinc
            v = local.get(code[pc + 1], UNKNOWN)
            local[code[pc + 1]] = v + struct.unpack_from(">b", code, pc + 2)[0] if isinstance(v, int) \
                else UNKNOWN
        elif 0x99 <= op <= 0xA6 or op in (0xC6, 0xC7):  # if<cond>, if_icmp<cond>, if_acmp<cond>, if[non]null
            if op <= 0x9E:                              # (against 0)
                a, b, cond = stack.pop(), 0, op - 0x99
            elif op <= 0xA4:
                b, a = stack.pop(), stack.pop()
                cond = op - 0x9F
            else:                                       # (objects: same or not, known only for null / strings)
                b = stack.pop() if op <= 0xA6 else None
                a = stack.pop()
                same = a == b if all(v is None or _known(v) for v in (a, b)) else None
                a, b, cond = (None, None, 0) if same is None else (int(same), 1, 0 if op in (0xA5, 0xC6) else 1)
            jumps = _decide(cond, a, b)
            target = pc + struct.unpack_from(">h", code, pc + 1)[0]
            if jumps is None:                           # (not known: both ways, the jump's on the list)
                if target > pc or back < BACK_MOST:
                    todo.append((target, tuple(stack), dict(local), list(calls), back + (target <= pc)))
            elif jumps:
                if target <= pc:
                    back += 1
                    if back > BACK_MOST:
                        break
                nxt = target
        elif op in (0xAA, 0xAB):                        # tableswitch, lookupswitch
            key, p = stack.pop(), (pc + 4) & ~3
            default = pc + struct.unpack_from(">i", code, p)[0]
            if op == 0xAA:
                lo, hi = struct.unpack_from(">ii", code, p + 4)
                cases = {lo + i: pc + struct.unpack_from(">i", code, p + 12 + 4 * i)[0] for i in range(hi - lo + 1)}
            else:
                n = struct.unpack_from(">i", code, p + 4)[0]
                cases = {k: pc + off for k, off in (struct.unpack_from(">ii", code, p + 8 + 8 * i)
                                                    for i in range(n))}
            if isinstance(key, int):
                nxt = cases.get(key, default)
            else:                                       # (not known: every case, the default followed here)
                for target in sorted(set(cases.values()) - {default}):
                    todo.append((target, tuple(stack), dict(local), list(calls), back))
                nxt = default
        elif op == 0xA7:                                # goto
            target = pc + struct.unpack_from(">h", code, pc + 1)[0]
            if target <= pc:
                back += 1
                if back > BACK_MOST:
                    break
            nxt = target
        elif 0xAC <= op <= 0xB1:                        # returns
            break
        elif op in (0xB2, 0xB4):                        # getstatic, getfield
            if op == 0xB4:
                stack.pop()
            stack.append(UNKNOWN)
        elif op in (0xB3, 0xB5):                        # putstatic, putfield
            stack.pop()
            if op == 0xB5:
                stack.pop()
        elif 0xB6 <= op <= 0xB9:                        # invoke*
            ref = _field(pool, struct.unpack_from(">H", code, pc + 1)[0], typed=True)
            n = _arg_count(ref)
            args = stack[len(stack) - n:] if n else []
            del stack[len(stack) - n:]
            on = stack.pop() if op != 0xB8 else None
            cls = ref.split("(")[0].rsplit(".", 1)[0]
            if cls in BUILDERS and isinstance(on, _Builder):
                on.parts.extend(args)
                if ".toString(" in ref:
                    stack.append("".join(map(str, on.parts)) if all(map(_known, on.parts))
                                 else Joined(on.parts))
                elif not ref.endswith(")V"):
                    stack.append(on)
                pc = nxt
                continue
            if ref == EQUALS and _known(on) and args and _known(args[0]):
                stack.append(int(on == args[0]))
                pc = nxt
                continue
            calls.append((ref, on, args))
            if not ref.endswith(")V"):
                stack.append(known.get(ref, Call(ref, on, args)))
        elif op == 0xBB:                                # new: a string builder followed, others unknown
            cls = _class(pool, struct.unpack_from(">H", code, pc + 1)[0])
            stack.append(_Builder() if cls in BUILDERS else Call("new " + cls + "()", None, []))
        elif op == 0xC0:                                # checkcast
            pass
        elif op in (0xC1, 0xBE):                        # instanceof, arraylength
            stack.pop()
            stack.append(UNKNOWN)
        elif op in (0x2E, 0x32, 0x33, 0x34, 0x35):      # i/a/b/c/s aload
            stack.pop()
            stack.pop()
            stack.append(UNKNOWN)
        else:                                           # (not read here: the path ends)
            calls.append(("?", None, [op]))
            break
        pc = nxt
    raise _Ended(steps)
