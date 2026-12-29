"""Java menus whose every piece is an element built in code (Kung Fu Panda 3, 2026-12-29), read from their files.
Found by structure, never by studio: the code makes each element the same way -- new X; its tag; X.<init>(String, X)
-- then sets each attribute -- its key; its value; X.a(String, String). The elements:
- the playlist table ("playlist-metadata"): a "playlist" row per playlist, named by the disc's authors ("Feature",
  "AV01 Everybody Loves Panda Party"), some opening a page ("menu": the World of DreamWorks pages' loops);
- the pages ("menu") and, after each, its buttons ("button": its picture's name, the row it plays, the page it
  opens -- "submenu", or a row's page);
- the main menu's buttons, which say nothing themselves: the key handler's code names each with the page it opens
  ("mm_extras", "menu_extras", then a call taking two strings);
- the picture sheets: a sheet loaded ("vfs://eng/extras01_main.png"), then each picture's name and its box on it.
Reads files only; never guesses a link the code doesn't state."""
import os
import re
import zipfile

from . import bdjclass
from .bdfiles import nothing_read
from .bdmodel import model_entries, playlist_pieces, playlist_readers, playlists
from .bdsheets import READ_SCALE, _sheet_piece
from .i18n import N_log

READER = N_log("its menu elements built in code")

ELEMENT_INIT = re.compile(r"^(\w+)\.<init>\(Ljava/lang/String;L\1;\)V$")   # an element made: its tag, its parent
ATTRIBUTE_CALL = ".a(Ljava/lang/String;Ljava/lang/String;)V"   # an attribute set: its key, its value
LINK_ARGS = "(Ljava/lang/String;Ljava/lang/String;)V"          # a call taking a button and the page it opens
BOX_INIT = re.compile(r"^(\w+)\.<init>\(L\w+;IIIIIIII\)V$")     # a picture's box on its sheet: x, y, w, h, then 4 more
BOX_INTS = 8
SHEET_URL = "vfs://"                     # how the code names a picture sheet on the disc
SHEET_END = ".png"
TABLE_TAG, ROW_TAG, PAGE_TAG, BUTTON_TAG = "playlist-metadata", "playlist", "menu", "button"
TABLE_MARK = TABLE_TAG.encode()          # the table's tag in a class's bytes: the .jar to read
FILM_NAME = "feature"                    # the film's row; with more words, a copy of it ("Feature UK")
UNUSED = "_"                             # a row name's mark where a button names it without ("_SP04 Peanuts Movie")
ROW_CODE = re.compile(r"^[A-Za-z]{1,4}\d{1,3}\s+")   # the authors' code before a row's name ("AV01 ")
WORD_SPLIT = re.compile(r"[\s_]+")
# (a word of a row's name: the menu's own, never an extra -- only for rows no button plays)
MACHINERY = {"copyright": "warning", "anti-piracy": "warning", "regional": "warning", "parental": "warning",
             "mpaa": "warning", "warning": "warning", "fsk": "warning", "disclaimer": "warning",
             "logo": "logo", "dub": "card", "menu": "menu", "menus": "menu"}


# ---- the elements ----

def elements(seq):
    """A method's elements, in the order its code makes them: [{"tag": "button", attribute: value, ...}]. An attribute
    is set on the last element made (the code sets them straight after). [] for a method making none."""
    out = []
    for i, (kind, value) in enumerate(seq):
        if kind != "call" or i < 1 or seq[i - 1][0] != "str":
            continue
        if ELEMENT_INIT.match(value):
            out.append({"tag": seq[i - 1][1]})
        elif out and value.endswith(ATTRIBUTE_CALL) and i >= 2 and seq[i - 2][0] == "str":
            out[-1].setdefault(seq[i - 2][1], seq[i - 1][1])
    return out


def table_rows(methods):
    """The playlist table's rows: [{"name", "num", "menu"?, ...}] in its order, from the method making it; [] for none.
    A row with no name or a number that isn't one is left out."""
    for _c, _n, seq in methods:
        els = elements(seq)
        if not any(e["tag"] == TABLE_TAG for e in els):
            continue
        rows = [dict(e, num=int(e["id"])) for e in els
                if e["tag"] == ROW_TAG and e.get("name") and (e.get("id") or "").isdigit()]
        if rows:
            return rows
    return []


def pages(methods):
    """Each page and its buttons: {page id: [button element, ...]}, in the code's order. A button belongs to the page
    made before it in the same method; one made again (another language's, the same id) kept once, the first."""
    out, seen = {}, set()
    for _c, _n, seq in methods:
        page = None
        for e in elements(seq):
            if e["tag"] == PAGE_TAG and e.get("id"):
                page = e["id"]
                out.setdefault(page, [])
            elif e["tag"] == BUTTON_TAG and page is not None and e.get("id") and e["id"] not in seen:
                seen.add(e["id"])
                out[page].append(e)
    return out


def code_links(methods, buttons, pages_):
    """The pages buttons open as the code says: {button id: page id} -- a button's id and a page's, then a call taking
    the two (Kung Fu Panda 3's main menu: "mm_extras", "menu_extras", s.a(String, String)). The first said kept."""
    out = {}
    for _c, _n, seq in methods:
        for i in range(2, len(seq)):
            (k1, b), (k2, p), (k3, call) = seq[i - 2], seq[i - 1], seq[i]
            if (k1, k2, k3) == ("str", "str", "call") and call.endswith(LINK_ARGS) and b in buttons and p in pages_:
                out.setdefault(b, p)
    return out


def sprites(methods):
    """Each picture's place on its sheet: {picture name: (sheet path as the code names it, (x, y, w, h))}. The first
    said kept: the code's first language's (Kung Fu Panda 3's English, then each other language's own sheets)."""
    out = {}
    for _c, _n, seq in methods:
        sheet = None
        for i, (kind, value) in enumerate(seq):
            if kind == "str" and value.startswith(SHEET_URL) and value.lower().endswith(SHEET_END):
                sheet = value[len(SHEET_URL):]
            elif kind == "call" and sheet and BOX_INIT.match(value) and i > BOX_INTS + 1:
                ints, name = seq[i - BOX_INTS:i], seq[i - BOX_INTS - 2]
                if all(k == "int" for k, _v in ints) and name[0] == "str" and seq[i - BOX_INTS - 1][0] == "new":
                    out.setdefault(name[1], (sheet, tuple(v for _k, v in ints[:4])))
    return out


# ---- the menu tree and the titles ----

def row_named(rows, name):
    """The table's row a button names (playitem): the first of that name, else of it marked unused ("_SP04 Peanuts
    Movie" for "SP04 Peanuts Movie"); None for a name no row has."""
    if not name:
        return None
    return (next((r for r in rows if r["name"] == name), None) or
            next((r for r in rows if r["name"] == UNUSED + name), None))


def button_action(button, rows, links, pages_):
    """What a button does (menutree's form), as its element or the code says, or None: the page it opens ("submenu",
    the code's link, or its row's "menu"); else the row it plays -- a gallery's own show (its "auto_gallery"), not
    the instructions before it (playitem: "Gallery Inst ENG", 30 s)."""
    if button.get("submenu") in pages_:
        return {"opens": button["submenu"]}
    if button["id"] in links:
        return {"opens": links[button["id"]]}
    row = row_named(rows, button.get("auto_gallery") or button.get("playitem"))
    if row is None:
        return None
    if row.get("menu") in pages_:
        return {"opens": row["menu"]}
    return {"plays": row["num"], "chapter": None}


def _sheet_paths(root):
    """Each picture sheet under BDMV/JAR by its path there, small and with "/": {"04001/eng/extras01_main.png": path}."""
    base, out = os.path.join(root, "BDMV", "JAR"), {}
    for folder, _dirs, files in os.walk(base):
        for f in files:
            if f.lower().endswith(SHEET_END):
                path = os.path.join(folder, f)
                out[os.path.relpath(path, base).replace(os.sep, "/").lower()] = path
    return out


def _picture(name, boxes, paths, sheets):
    """A button's picture cut off its sheet (the sheet found by the path the code names, under any folder), scaled to
    read; None where its box or sheet isn't found."""
    if name not in boxes:
        return None
    sheet, (x, y, w, h) = boxes[name]
    tail = "/" + sheet.lower()
    path = next((p for rel, p in sorted(paths.items()) if ("/" + rel).endswith(tail)), None)
    piece = _sheet_piece(sheets, path, (x, y, x + w, y + h)) if path else None
    return piece.resize((w * READ_SCALE, h * READ_SCALE)) if piece is not None else None


def element_tree(root, methods, rows, pictures=False):
    """The disc's menu tree (menutree's form): each page with its buttons, each button what it does (button_action)
    and its picture (pictures: cut off its sheet, by its "normaltexture"; a button drawn on its page's background has
    none). The root: menutree.find_root's."""
    from . import menutree
    tree = menutree.new(READER)
    found = pages(methods)
    links = code_links(methods, {b["id"] for bs in found.values() for b in bs}, found)
    boxes, paths, sheets = (sprites(methods), _sheet_paths(root), {}) if pictures else ({}, {}, None)
    for page, buttons in found.items():
        menutree.add_page(tree, page)
        for b in buttons:
            pic = _picture(b["normaltexture"], boxes, paths, sheets) if pictures and b.get("normaltexture") else None
            menutree.add_button(tree, page, b["id"], button_action(b, rows, links, found), picture=pic)
    menutree.find_root(tree)
    return tree


def _jar_with_table(root):
    """The .jar under BDMV/JAR whose classes hold the playlist table's tag, or None."""
    folder = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".jar"))
    except OSError:
        return None
    for path in jars:
        try:
            with zipfile.ZipFile(path) as z:
                if any(n.endswith(".class") and TABLE_MARK in z.read(n) for n in z.namelist()):
                    return path
        except (zipfile.BadZipFile, OSError):
            continue
    return None


def row_title(name):
    """A row's name as a title's for the namer, its authors' code left off: "AV01 Everybody Loves Panda Party" ->
    "SF_Everybody_Loves_Panda_Party"."""
    return "SF_" + "_".join(ROW_CODE.sub("", name.lstrip(UNUSED)).split())


def machinery(rows, played):
    """The menu's own among the rows no button plays: [(num, word)] -- a row opening a page (its loop), else by a word
    of its name (MACHINERY: "Copyright ENG" a warning, "TCFHE Logo 7 Sec" a logo, "Dub Credits SPA" a card). Each
    playlist once."""
    looping = {r["num"] for r in rows if r.get("menu")}
    out = {}
    for r in rows:
        if r["num"] in played or r["num"] in out:
            continue
        if r["num"] in looping:
            out[r["num"]] = "menu"
            continue
        word = next((MACHINERY[w] for w in WORD_SPLIT.split(r["name"].lower()) if w in MACHINERY), None)
        if word:
            out[r["num"]] = word
    return list(out.items())


def element_film(root, read=None, crops=None):
    """A film disc's titles as its menu elements have them (Kung Fu Panda 3): (entries, texts), the shape of
    menu_project() and menu_texts(), for project_labels. The film the one row named "Feature" (none if not exactly
    one); each playlist a button plays, reached from the main menu, an extra by its row's name, its button's picture
    (read: read, its words) and its way there (trail; under: the button opening its page); the menu's own by
    machinery(). ([], {}) for another kind of disc, said why (nothing_read)."""
    jar = _jar_with_table(root)
    if jar is None:
        return nothing_read(READER, N_log("no playlist table built in its code")) or ([], {})
    methods = bdjclass.jar_methods(jar, calls=True)
    rows = table_rows(methods)
    if not rows:
        return nothing_read(READER, N_log("its playlist table's rows unreadable"), theirs=True) or ([], {})
    tree = element_tree(root, methods, rows, pictures=read is not None)
    from . import menutree
    places = menutree.title_places(tree, read)
    films = [r["num"] for r in rows if r["name"].strip().lower() == FILM_NAME]
    film = films[0] if len(set(films)) == 1 else None
    names = {}
    for r in rows:
        names.setdefault(r["num"], r["name"])
    titles = []
    for num, place in places.items():
        if num == film:
            continue
        trail = place["trail"] or []
        titles.append({"num": num, "kind": "extra", "name": row_title(names.get(num, "%05d" % num)),
                       "picture": place["picture"], **({"trail": trail, "under": trail[-1]} if trail else {})})
    pl = playlists(root)
    clips_of, length = playlist_readers(root, pl)
    return model_entries({"film": {"num": film} if film is not None else None, "titles": titles,
                          "machinery": machinery(rows, set(menutree.played(tree)) | {film})},
                         clips_of, read=read, crops=crops, length=length, pieces=playlist_pieces(root, pl))
