"""A DVD menu page's subpicture: the overlay its buttons' highlights are drawn in. Read from the disc's own menu
file, from plain packs only: a scrambled one (CSS) is left as it is and the page goes without (never descrambled
here: that's a player's, with the user's own library). Decoded (its colours, strengths and run-length bitmap) and
drawn with one button lit in the colours its navigation pack gives a selected button, as a player draws it: so a
menu's picture can show the title's button lit without VLC moving the highlight onto it. Checked against VLC on
The Iron Giant's Deleted Scenes page: every button's lit pixels the same, a handful at the edges a shade apart."""
SECTOR = 2048
PACK = b"\x00\x00\x01\xba"
NAV = b"\x00\x00\x01\xbf"
SCAN_LIMIT = 2048           # sectors of a page's cells looked through for its first subpicture (4 MB)


class Scrambled(Exception):
    """The page's subpicture is in scrambled packs: not read."""


def _u16(b, o):
    return (b[o] << 8) | b[o + 1]


def read_unit(fh, first, last, stream=0x20, limit=SCAN_LIMIT):
    """(subpicture unit, navigation packet) of the sectors first..last of a menu file (fh): the first whole unit
    of the subpicture stream, and the first navigation packet with buttons (its PCI), each None if not found in
    the first `limit` sectors. Scrambled if a pack of the stream is."""
    data, need, pci = b"", None, None
    for sec in range(first, min(last, first + limit - 1) + 1):
        fh.seek(sec * SECTOR)
        x = fh.read(SECTOR)
        if len(x) < SECTOR or x[0:4] != PACK:
            continue
        if pci is None and x[0x26:0x2A] == NAV and x[0x2D + 0x60 + 17]:
            pci = x[0x2D:]
        elif x[0x11] == 0xBD and (need is None or len(data) < need):
            start = 0x17 + x[0x16]
            if start >= SECTOR or x[start] != stream:
                continue
            if x[0x14] & 0x30:
                raise Scrambled("a scrambled subpicture pack at sector %d" % sec)
            data += x[start + 1:0x14 + _u16(x, 0x12)]
            if need is None and len(data) >= 2:
                need = _u16(data, 0)
        if need and len(data) >= need and pci is not None:
            return data[:need], pci
    return (data[:need] if need and len(data) >= need else None), pci


def decode(data):
    """A subpicture unit's picture: {"area": [x0, x1, y0, y1], "colour": [4 palette numbers], "contrast": [4],
    "rows": [[colour index, ...], ...]} (indices 0-3: background, pattern, emphasis 1 and 2). None when it doesn't
    hold one (no area or no bitmap)."""
    if not data or len(data) < 4:
        return None
    size, ctrl = _u16(data, 0), _u16(data, 2)
    if ctrl >= size or size > len(data):
        return None
    colour, contrast, area, offsets = [0] * 4, [0] * 4, None, None
    pos, seen = ctrl, set()
    while pos + 4 <= len(data) and pos not in seen:
        seen.add(pos)
        nxt = _u16(data, pos + 2)
        i = pos + 4
        while i < len(data):
            cmd = data[i]
            i += 1
            if cmd == 0xFF:
                break
            if cmd in (0x00, 0x01, 0x02):
                continue
            if cmd in (0x03, 0x04):
                b0, b1 = data[i], data[i + 1]
                (colour if cmd == 0x03 else contrast)[:] = [b1 & 15, b1 >> 4, b0 & 15, b0 >> 4]
                i += 2
            elif cmd == 0x05:
                d = data[i:i + 6]
                area = [(d[0] << 4) | (d[1] >> 4), ((d[1] & 15) << 8) | d[2], (d[3] << 4) | (d[4] >> 4),
                        ((d[4] & 15) << 8) | d[5]]
                i += 6
            elif cmd == 0x06:
                offsets = [_u16(data, i), _u16(data, i + 2)]
                i += 4
            elif cmd == 0x07:
                i += _u16(data, i)
            else:
                break                           # (a command not known: what's been read is all there is)
        if nxt == pos:
            break
        pos = nxt
    if not area or not offsets or area[1] < area[0] or area[3] < area[2]:
        return None
    w, h = area[1] - area[0] + 1, area[3] - area[2] + 1
    try:
        top, bottom = _field(data, offsets[0], w, (h + 1) // 2), _field(data, offsets[1], w, h // 2)
    except IndexError:
        return None
    rows = [top[i // 2] if i % 2 == 0 else bottom[i // 2] for i in range(h)]
    return {"area": area, "colour": colour, "contrast": contrast, "rows": rows}


def _field(data, off, w, lines):
    """One field's lines, run-length decoded from byte off (a run of 1-3 in 4 bits, up to 255 in 16; a run of 0
    to the line's end; each line starts on a byte)."""
    out, nib = [], off * 2

    def get():
        nonlocal nib
        b = data[nib // 2]
        v = b >> 4 if nib % 2 == 0 else b & 15
        nib += 1
        return v
    for _ in range(lines):
        row = []
        while len(row) < w:
            v = get()
            if v < 0x4:
                v = (v << 4) | get()
                if v < 0x10:
                    v = (v << 4) | get()
                    if v < 0x40:
                        v = (v << 4) | get()
            run, c = v >> 2, v & 3
            row.extend([c] * min(run or w, w - len(row)))
        nib += nib % 2
        out.append(row)
    return out


def buttons(pci):
    """A navigation packet's buttons, as a player lights them: [{"n", "rect" (the disc's own lines), "colours",
    "contrast"}], each lit button's four colours and strengths from its colour group (none: not lit at all)."""
    hli = 0x60
    groups = []
    for k in range(3):
        sel = pci[hli + 22 + 8 * k: hli + 26 + 8 * k]
        groups.append(([sel[1] & 15, sel[1] >> 4, sel[0] & 15, sel[0] >> 4],
                       [sel[3] & 15, sel[3] >> 4, sel[2] & 15, sel[2] >> 4]))
    out = []
    for i in range(pci[hli + 17]):
        b = pci[hli + 46 + 18 * i: hli + 46 + 18 * (i + 1)]
        x = (b[0] << 16) | (b[1] << 8) | b[2]
        y = (b[3] << 16) | (b[4] << 8) | b[5]
        g = b[0] >> 6
        out.append({"n": i + 1, "rect": [(x >> 12) & 0x3FF, (y >> 12) & 0x3FF, x & 0x3FF, y & 0x3FF],
                    "colours": groups[g - 1][0] if g else None, "contrast": groups[g - 1][1] if g else None})
    return out


def lit(sub, button, palette, pal=False):
    """Button lit, alone: an RGBA picture the size of a frame (720x480, a PAL page's 576 lines brought to it) with
    the subpicture's pixels inside the button's rectangle in its lit colours, the rest clear. None if nothing of it
    would show (no colour group, or no pixel there it lights)."""
    from PIL import Image
    if not sub or not button.get("colours"):
        return None
    x0, x1, y0, y1 = sub["area"]
    bx0, by0, bx1, by1 = button["rect"]
    alpha = [0 if a == 0 else 255 if a == 15 else round(255 * (a + 1) / 16) for a in button["contrast"]]
    rgba = [tuple(palette[c][:3]) + (alpha[i],) if c < len(palette) else (0, 0, 0, 0)
            for i, c in enumerate(button["colours"])]
    img = Image.new("RGBA", (720, 576 if pal else 480), (0, 0, 0, 0))
    px = img.load()
    shown = 0
    for yy in range(max(by0, y0), min(by1, y1) + 1):
        row = sub["rows"][yy - y0]
        for xx in range(max(bx0, x0), min(bx1, x1) + 1):
            c = rgba[row[xx - x0]]
            if c[3] and xx < img.width and yy < img.height:
                px[xx, yy] = c
                shown += 1
    if not shown:
        return None
    return img.resize((720, 480), Image.BILINEAR) if pal else img
