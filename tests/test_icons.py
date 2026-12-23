"""Icons drawn into menu buttons' pictures, found and painted out (disc_detective.icons)."""
from disc_detective import icons


def test_a_pages_shared_icon_is_found_and_a_shared_word_isnt():
    """icons.shared_mark: the icon every button picture of a page begins with (HP7 Part 2's play icon, 2026-12-23),
    as a box in their pixels; never a word every button begins with ("Episode 1", "Episode 2": wider than tall),
    never with fewer than three buttons, never where one button lacks it, never a first letter every button begins
    with, as tall as the words after it (The Matrix's "What Is ..." buttons lost their W: "Hat Is Bullet Time?")."""
    from PIL import Image, ImageDraw

    def button(start, width, icon=True, letter=False):
        im = Image.new("RGB", (160, 40), (255, 255, 255))
        d = ImageDraw.Draw(im)
        if icon:
            d.ellipse((4, 4, 34, 34), outline=(0, 0, 0), width=3)
        if start:          # the same word first on every button
            d.rectangle((4, 10, 70, 30), fill=(0, 0, 0))
        if letter:         # the same letter first, the words after it as tall
            d.rectangle((4, 10, 22, 30), fill=(0, 0, 0))
            d.rectangle((25, 10, 40 + width % 9, 30), fill=(0, 0, 0))
        d.rectangle((80, 8 + width % 7, 80 + width, 30), fill=(0, 0, 0))
        return im
    x0, y0, x1, y1 = icons.shared_mark([button(False, w) for w in (20, 45, 60)])
    assert (x0, y0) == (4, 4) and 33 <= x1 <= 35 and 33 <= y1 <= 35
    assert icons.shared_mark([button(False, w) for w in (20, 45)]) is None
    assert icons.shared_mark([button(True, w, icon=False) for w in (20, 45, 60)]) is None
    assert icons.shared_mark([button(False, 20), button(False, 45), button(False, 60, icon=False)]) is None
    assert icons.shared_mark([button(False, w, icon=False, letter=True) for w in (20, 45, 60)]) is None
    blank = icons.without_mark(button(False, 20), (x0, y0, x1, y1))
    assert blank.getpixel((5, 19)) == (255, 255, 255) and blank.getpixel((85, 25)) == (0, 0, 0)

