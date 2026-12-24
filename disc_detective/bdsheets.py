"""A menu's button pictures cut from the picture sheets its files keep (_sheet_piece, _sheet_reader) and made
readable: lettering lifted off the button's backing (_layout_backing) and scaled up (READ_SCALE) for OCR. Shared by
every reader that reads pictures; reads no words itself."""
import os



def _sheet_reader(folder, read, groups=None):
    """A menu image, by its name: (its words, as read (a picture to its words) reads them, "" without
    read or the image; and the picture itself, over black, or None), from its piece of a sheet of
    images, as images.txt has it ("name,sheet,left,top,right,bottom"). groups(picture): {image name: the names of
    the buttons it's listed with, itself too} (_wb_groups'); an icon they all begin with (icons.shared_mark) isn't
    read as words (HP7 Part 2's play icon read "0"; test_an_icon_every_button_of_a_page_begins_with_isnt_read)."""
    pieces, sheets = {}, {}
    try:
        with open(os.path.join(folder, "images.txt"), encoding="latin1") as fh:
            for line in fh:
                p = line.strip().split(",")
                if len(p) == 6 and all(x.isdigit() for x in p[2:]):
                    pieces[p[0]] = (p[1], tuple(int(x) for x in p[2:]))
    except OSError:
        pass

    def picture(name):
        """A button picture cut from its sheet; None for a name no sheet lists or a sheet that can't be read."""
        if name not in pieces:
            return None
        sheet, box = pieces[name]
        return _sheet_piece(sheets, os.path.join(folder, sheet), box)

    marks, grouped = {}, []

    def mark(name):
        """The icon a button's picture shares with its group's (icons.shared_mark), as a box; None without groups,
        or when a picture of the group is missing. Each group worked out once."""
        if groups is None:
            return None
        from . import icons
        if not grouped:
            grouped.append(groups(picture))
        group = grouped[0].get(name) or ()
        if group not in marks:
            pics = [p for p in map(picture, group) if p is not None]
            marks[group] = icons.shared_mark(pics) if len(pics) == len(group) else None
        return marks[group]

    def words(name):
        """A button picture's words as read (read, the shared icon blanked first); "" without read or picture, or
        when reading fails."""
        image = picture(name) if read else None
        if image is None:
            return ""
        box = mark(name)
        if box:
            from . import icons
            image = icons.without_mark(image, box)
        try:
            return read(image.resize((image.width * 2, image.height * 2))).strip()
        except (OSError, ValueError):
            return ""
    return words, picture


READ_SCALE = 2           # a sheet's picture is read at this many times its size: small lettering reads better


DARK_LETTERING = 96        # (a picture's drawn pixels this bright or darker on average: set on white to read)


EDGE_WIDTH = 5             # (a letter's edge: its drawn pixels this near the see-through, a filter's size)


_BLACK, _WHITE = (0, 0, 0, 255), (255, 255, 255, 255)


def _brightness(grey, mask):
    """The mean brightness of grey's pixels under mask, or None where it covers none."""
    shown = grey.histogram(mask=mask)
    count = sum(shown)
    return sum(i * n for i, n in enumerate(shown)) / count if count else None


def _layout_backing(piece):
    """What to set a see-through picture on to read it: black under light words, white under dark ones, by its
    drawn pixels' brightness (Hocus Pocus's dark red; Mulan's Blu-ray, its words black) -- except light letters
    in a dark outline, their inside light and their edge dark, on black whatever the outline does to the
    whole: Harry Potter and the Deathly Hallows Part 1's teal words, outlined black, read on white as
    "0 MAGICAL TENTSI" (the play mark a 0, the ! an I) and on black as "MAGICAL TENTS!" (2026-12-14). Only that
    way: letters judged light stay on black (a light inside and a darker edge on Lion King's and Thor: The Dark
    World's put on white read worse), and dark ones with a light bevel stay on white (Enchanted's).
    test_light_letters_in_a_dark_outline_are_read_on_black. Every menu-picture reader's."""
    from PIL import ImageChops, ImageFilter
    alpha = piece.getchannel("A").point(lambda a: 255 if a > 128 else 0)
    grey = piece.convert("L")
    bright = _brightness(grey, alpha)
    if bright is None or bright >= DARK_LETTERING:
        return _BLACK
    inside = alpha.filter(ImageFilter.MinFilter(EDGE_WIDTH))
    fill, edge = _brightness(grey, inside), _brightness(grey, ImageChops.subtract(alpha, inside))
    outlined = fill is not None and edge is not None and fill >= DARK_LETTERING > edge
    return _BLACK if outlined else _WHITE


def _on_backing(piece):
    """A picture cut off a sheet (RGBA) set on the backing its lettering shows on (_layout_backing): RGB."""
    from PIL import Image
    back = Image.new("RGBA", piece.size, _layout_backing(piece))
    back.alpha_composite(piece)
    return back.convert("RGB")


def _sheet_piece(sheets, path, box):
    """The picture at box (left, top, right, bottom) on the sheet at path, on its backing (_on_backing): RGB, or
    None where the sheet can't be opened. sheets: a dict kept across calls, so each sheet is opened once."""
    if path not in sheets:
        try:
            from PIL import Image
            sheets[path] = Image.open(path).convert("RGBA")
        except (OSError, ValueError, ImportError):
            sheets[path] = None
    return _on_backing(sheets[path].crop(box)) if sheets[path] is not None else None
