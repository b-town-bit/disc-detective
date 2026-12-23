"""Icons drawn into menu buttons' pictures (a play icon, a TV, a flag) that a page's buttons all begin with: found by
comparing the page's pictures, and painted out so only the words are read (OCR reads an icon as "0", "O" or "13]").
Plain pictures in and out: never reads, never decides what a button names.
"""


MARK_LEAST = 3            # buttons a page's shared mark is told by, at least (fewer: none looked for)
MARK_INK = 40             # a pixel this far from its picture's background (its corner's colour) is ink
MARK_ALIKE = 12           # pixels this close on every button are the same picture
MARK_SHAPE = (0.5, 1.5)   # a mark's width over its height: an icon, about square (a shared word is wider)
MARK_TALL = 1 / 3         # of the buttons' height, at least: a mark, not a speck
MARK_START = 2            # px: the mark begins where the ink does, within this
MARK_TALLER = 1.1         # a mark is this much taller than the words beside it (median of the buttons): an icon, not
                          # a first letter (The Matrix's "What Is ..." buttons' W: 1.0; HP7 Part 2's icon 1.13-1.37)
MARK_BESIDE = 3           # the words beside it: within this many of its widths after it


def shared_mark(pictures):
    """The icon a page's button pictures all begin with (a play icon, Arrow's TV), as a box (x0, y0, x1, y1) in
    each picture's own pixels, or None. Their top-left corners line up; the mark is the first run of columns whose
    ink is alike on every button, starting where the ink does, about square, at least a third of their height,
    taller than the words beside it (MARK_TALLER). Never a word or a letter every button begins with ("Episode 1",
    "Episode 2": wider than tall; The Matrix's "What Is ..." buttons' W: as tall as the letters after it); never
    with fewer than MARK_LEAST pictures.

    Example: HP7 Part 2's Focus Points buttons, a round play icon (4, 4, 39, 38) read as "0", "O" or "①"."""
    if len(pictures) < MARK_LEAST:
        return None
    try:
        import numpy as np
    except ImportError:
        return None
    arrays = [np.asarray(p.convert("RGB"), dtype=np.int16) for p in pictures]
    h, w = min(a.shape[0] for a in arrays), min(a.shape[1] for a in arrays)
    stack = np.stack([a[:h, :w] for a in arrays])
    ink = np.abs(stack - stack[:, :1, :1]).max(axis=3) > MARK_INK
    alike = (np.abs(stack - np.median(stack, axis=0)).max(axis=(0, 3)) <= MARK_ALIKE) & ink.all(axis=0)
    columns = np.nonzero(alike.any(axis=0))[0]
    if not len(columns) or not ink.any(axis=1).any(axis=1).all():
        return None
    x0 = x1 = int(columns[0])
    while x1 + 1 < w and alike[:, x1 + 1].any():
        x1 += 1
    rows = np.nonzero(alike[:, x0:x1 + 1].any(axis=1))[0]
    y0, y1 = int(rows[0]), int(rows[-1])
    first_ink = min(int(np.nonzero(i.any(axis=0))[0][0]) for i in ink)
    wide, tall = x1 - x0 + 1, y1 - y0 + 1
    if tall < h * MARK_TALL or not MARK_SHAPE[0] <= wide / tall <= MARK_SHAPE[1] or x0 > first_ink + MARK_START:
        return None
    beside = [np.nonzero(i[y0:y1 + 1, x1 + 1:x1 + 1 + wide * MARK_BESIDE].any(axis=1))[0] for i in ink]
    heights = sorted(rows[-1] - rows[0] + 1 for rows in beside if len(rows))
    if heights and tall < MARK_TALLER * heights[len(heights) // 2]:
        return None
    return x0, y0, x1, y1


def without_mark(picture, box):
    """A button's picture with its shared mark (shared_mark's box) painted in its background, its corner's colour:
    the words alone to read."""
    out = picture.convert("RGB")
    out.paste(out.getpixel((0, 0)), (box[0], box[1], box[2] + 1, box[3] + 1))
    return out
