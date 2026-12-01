"""A DVD menu page's subpicture, read from plain packs only, decoded and drawn with a button lit (dvdspu), and the
crawl's step that draws each pictured page's buttons (menus.draw_highlights). The discs here are made up: a menu
file of one navigation pack and one subpicture pack."""
import os

import pytest

from disc_detective import dvdspu, menus

W, H = 16, 6                    # the subpicture's area: x 100-115, y 50-55
X0, Y0 = 100, 50
# indices: a 4x2 block of 3 (the highlight's shape, unseen until lit) at x 102-105 of every line; 1 elsewhere left
ROWS = [[1, 1] + [3] * 4 + [0] * 10 for _ in range(H)]
BLUE = [91, 165, 236]


def _rle(rows):
    """Run-length encode lines as a subpicture does: (nibbles, each line starting on a byte)."""
    nib = []
    for row in rows:
        runs, i = [], 0
        while i < len(row):
            j = i
            while j < len(row) and row[j] == row[i] and j - i < 255:
                j += 1
            runs.append((j - i, row[i]))
            i = j
        for n, c in runs:
            v = (n << 2) | c
            k = 1 if n < 4 else 2 if n < 16 else 3 if n < 64 else 4
            nib += [(v >> (4 * s)) & 15 for s in range(k - 1, -1, -1)]
        if len(nib) % 2:
            nib.append(0)
    return bytes((nib[i] << 4) | nib[i + 1] for i in range(0, len(nib), 2))


def _unit(colour=(0, 0, 0, 0), contrast=(0, 0, 0, 0)):
    top, bottom = _rle(ROWS[0::2]), _rle(ROWS[1::2])
    pix = top + bottom
    ctrl = 4 + len(pix)
    x1, y1 = X0 + W - 1, Y0 + H - 1
    nib = lambda q: bytes([(q[3] << 4) | q[2], (q[1] << 4) | q[0]])
    seq = (b"\x00\x00" + ctrl.to_bytes(2, "big") + b"\x01" + b"\x03" + nib(colour) + b"\x04" + nib(contrast)
           + b"\x05" + bytes([X0 >> 4, ((X0 & 15) << 4) | (x1 >> 8), x1 & 255, Y0 >> 4, ((Y0 & 15) << 4) | (y1 >> 8),
                              y1 & 255])
           + b"\x06" + (4).to_bytes(2, "big") + (4 + len(top)).to_bytes(2, "big") + b"\xff")
    body = pix + seq
    return (4 + len(body)).to_bytes(2, "big") + ctrl.to_bytes(2, "big") + body


def _spu_pack(unit, scrambled=False):
    pes = bytes([0x81 | (0x10 if scrambled else 0), 0x80, 5]) + b"\x21\x00\x01\x00\x01" + b"\x20" + unit
    s = b"\x00\x00\x01\xba" + bytes(10) + b"\x00\x00\x01\xbd" + len(pes).to_bytes(2, "big") + pes
    return s + bytes(2048 - len(s))


def _nav_pack(buttons, group_colours, group_contrast):
    """A navigation pack: its buttons [(x0, y0, x1, y1)], all in colour group 1, lit in those colours."""
    s = bytearray(2048)
    s[0:4] = b"\x00\x00\x01\xba"
    s[0x0E:0x12] = b"\x00\x00\x01\xbb"
    s[0x26:0x2A] = b"\x00\x00\x01\xbf"
    hli = 0x2D + 0x60
    s[hli + 17] = len(buttons)
    c, a = group_colours, group_contrast
    s[hli + 22:hli + 26] = bytes([(c[3] << 4) | c[2], (c[1] << 4) | c[0], (a[3] << 4) | a[2], (a[1] << 4) | a[0]])
    for i, (x0, y0, x1, y1) in enumerate(buttons):
        x, y = (1 << 22) | (x0 << 12) | x1, (y0 << 12) | y1
        o = hli + 46 + 18 * i
        s[o:o + 6] = x.to_bytes(3, "big") + y.to_bytes(3, "big")
    return bytes(s)


BUTTONS = [(100, 50, 107, 55), (108, 50, 115, 55)]       # (button 1 holds the block; 2 holds nothing lit)


def _disc(tmp_path, scrambled=False):
    vt = tmp_path / "VIDEO_TS"
    vt.mkdir()
    (vt / "VTS_01_0.VOB").write_bytes(_nav_pack(BUTTONS, (0, 0, 0, 1), (0, 0, 0, 15)) +
                                      _spu_pack(_unit(), scrambled))
    (vt / "VTS_01_0.IFO").write_bytes(bytes(0x200))
    return str(tmp_path)


def test_a_subpicture_is_read_decoded_and_drawn_with_a_button_lit(tmp_path):
    root = _disc(tmp_path)
    with open(os.path.join(root, "VIDEO_TS", "VTS_01_0.VOB"), "rb") as fh:
        unit, pci = dvdspu.read_unit(fh, 0, 1)
    sub = dvdspu.decode(unit)
    assert sub["area"] == [X0, X0 + W - 1, Y0, Y0 + H - 1] and sub["rows"] == ROWS
    assert sub["contrast"] == [0, 0, 0, 0]                  # (unlit, nothing of it shows: the highlight's shape)
    btns = dvdspu.buttons(pci)
    assert [b["rect"] for b in btns] == [list(r) for r in BUTTONS] and btns[0]["colours"] == [0, 0, 0, 1]
    palette = [[0, 0, 0], BLUE] + [[128, 128, 128]] * 14
    img = dvdspu.lit(sub, btns[0], palette)
    assert img.size == (720, 480)
    # the block lit in the group's emphasis colour, fully seen; the rest of the button clear, as is all outside it
    assert img.getpixel((103, 52)) == tuple(BLUE) + (255,) and img.getpixel((101, 52))[3] == 0
    assert img.getpixel((110, 52))[3] == 0 and img.getbbox() == (102, 50, 106, 56)
    # a button nothing of which it lights: no picture
    assert dvdspu.lit(sub, btns[1], palette) is None
    # a PAL page: brought to the 480 lines everything else is on
    assert dvdspu.lit(sub, btns[0], palette, pal=True).size == (720, 480)


def test_a_scrambled_subpicture_is_left_alone(tmp_path):
    root = _disc(tmp_path, scrambled=True)
    with open(os.path.join(root, "VIDEO_TS", "VTS_01_0.VOB"), "rb") as fh, pytest.raises(dvdspu.Scrambled):
        dvdspu.read_unit(fh, 0, 1)
    assert dvdspu.decode(b"") is None and dvdspu.decode(b"\x00\x08\x00\x09\x00\x00\x00\x00") is None


@pytest.mark.parametrize("scrambled", [False, True])
def test_the_crawl_draws_each_pictured_buttons_highlight(tmp_path, scrambled):
    root = _disc(tmp_path, scrambled)
    out = tmp_path / "out"
    out.mkdir()
    pages = {(1, 1): {"cells": [{"first": 0, "last": 1}], "program_cells": [1],
                      "palette": [[0, 0, 0], BLUE] + [[128, 128, 128]] * 14}}
    page = {"domain": 1, "page": 1, "program": 1, "image": "page_1_1_1.png",
            "buttons": [{"n": 1, "rect": list(BUTTONS[0])}, {"n": 2, "rect": list(BUTTONS[1])},
                        {"n": 3, "rect": [0, 0, 9, 9], "picture": "page_1_1_1_b3.png"}]}
    said = []
    menus.draw_highlights(root, pages, [page, {"domain": 1, "page": 2, "program": 1, "image": None, "buttons": []}],
                          str(out), said.append)
    if scrambled:
        assert not any(b.get("highlight") for b in page["buttons"]) and "1 scrambled" in said[-1]
        return
    assert page["buttons"][0]["highlight"] == "page_1_1_1_lit1.png" and (out / "page_1_1_1_lit1.png").exists()
    assert "highlight" not in page["buttons"][1] and "highlight" not in page["buttons"][2]   # (none; its own picture)
    assert "1 buttons on 1 of 1 pages" in said[-1]
    # and each title's picture says where its button's lit look is
    page["buttons"][0]["plays"] = {"title": 4, "chapter": 1}
    pics = menus.title_pictures({"pages": [page], "found": {}}, str(out))
    assert pics[4]["highlight"] == os.path.join(str(out), "page_1_1_1_lit1.png")
