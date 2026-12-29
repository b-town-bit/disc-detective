"""BD-Jive menus (Technicolor's engine: com/thomson/bluray/bdjive) from their files, the layout with a playlist
database (Shrek Forever After, 2026-12-28). Found by structure, never by studio:
- the scene class: its strings scrambled (one XOR byte per disc, the one turning them into picture sheets' names,
  "ENG/ExtrasSF_ENG.png"), it builds the sheet list, every picture (each state's box on a sheet, then its name:
  "S4_EN_EX_DS_GINGY_") and every page: its template ("tExtrasSFDS"), the class running it
  ("scripts.extras.sf.ds.TExtrasSFDS"), its buttons in order ("rItem_1".. each a picture) and the pages under it;
- a page's class: its button switch's case k opening the page whose class it calls first; its play method a list of
  names by button (a static array another class sets up: "DS_PlayAll", "DS_FairyTale"...) or one name;
- the playlist database (the "Blu-print" authoring tool's project, serialized Java: jserial): each name's playlist
  number and type ("CAT_FEATURE", "CAT_DUB_CARD"...).
Reads files only; never guesses a link the code doesn't state. Megamind's layout (no database, each layer's
script acting on its lit slot) is bdjivelayers'."""
import os
import re
import zipfile
from collections import Counter

from . import bdjclass, jserial
from .bdfiles import nothing_read
from .bdmodel import model_entries, playlist_pieces, playlist_readers, playlists
from .bdsheets import READ_SCALE, _sheet_piece
from .i18n import N_log

READER = N_log("its BD-Jive scene and playlist database")

SHEET_END = ".png"         # what a picture sheet's name ends with: the scrambled strings' key found by it
SHEETS_MIN = 2             # sheet names, at least, for a class to be the scene's
BOX_ARGS = "(IIIII)V"      # a picture state's box, made with its sheet, x, y, w, h
BUTTON_RE = re.compile(r"rItem_\d+")   # a page's button, in order (its cursor and markers aren't)
FILM_TYPE = "CAT_FEATURE"
MACHINERY = {"CAT_DUB_CARD": "card", "CAT_BONUS_DUB_CARD": "card", "CAT_MPAA_CARD": "card", "CAT_LOGO": "logo",
             "CAT_COMBO_WARNINGS": "warning", "CAT_MAIN_MENU_LOOP": "menu", "CAT_EXTRA_LOOP": "menu",
             "CAT_EXTRA_MM_LOOP": "menu"}   # (the database's types for the menu's own: never an extra)
OPENS_CALL = ".h()"        # a page's class handing out its page (TExtrasSFDS.h()): what a case opening it calls
EQUALS = "java.lang.String.equals("


# ---- the playlist database ----

def database(jar):
    """The playlist database in a .jar (a serialized Blu-print project, any entry: Shrek's
    00000/BlurayDataBase.dat): {name: (playlist number, type)}; {} without one. Raises what jserial.read does for
    one that breaks off."""
    with zipfile.ZipFile(jar) as z:
        for entry in z.namelist():
            if entry.endswith((".class", "/")) or entry.lower().endswith((".png", ".jpg", ".properties", ".xml")):
                continue
            with z.open(entry) as fh:
                if fh.read(len(jserial.MAGIC)) != jserial.MAGIC:
                    continue
            found = {}
            _playlists_in(jserial.read(z.read(entry)), found)
            if found:
                return found
    return {}


def _playlists_in(obj, found, depth=0):
    """Each object in obj (jserial's) with a playlist's id and name, into found: {name: (id, type)}."""
    if depth > jserial.DEPTH_MOST:
        return
    if isinstance(obj, dict):
        if isinstance(obj.get("playListId"), int) and isinstance(obj.get("playlistName"), str):
            found.setdefault(obj["playlistName"], (obj["playListId"], obj.get("playListContent_Type")))
        for v in obj.values():
            _playlists_in(v, found, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _playlists_in(v, found, depth + 1)


# ---- the scene: sheets, pictures, pages ----

def _key(strings):
    """The XOR byte that turns the most strings into picture sheets' names (ending SHEET_END), or None when fewer
    than SHEETS_MIN do."""
    votes = Counter()
    for s in strings:
        if len(s) > len(SHEET_END):
            k = ord(s[-1]) ^ ord(SHEET_END[-1])
            if _plain(s[-len(SHEET_END):], k) == SHEET_END:
                votes[k] += 1
    key, n = votes.most_common(1)[0] if votes else (None, 0)
    return key if n >= SHEETS_MIN else None


def _plain(s, key):
    return "".join(chr(ord(c) ^ key) for c in s)


def scene(methods):
    """The scene a BD-Jive disc's menus are built from, in its methods (bdjclass.jar_methods(calls=True)'s): {"sheets":
    [sheet names, by number], "pictures": {name: [(sheet, x, y, w, h), one per state]}, "pages": {template: {"class",
    "buttons": [picture names], "under": [templates of the pages under it]}}}, or None without one. Of a class's
    methods: the one listing the most sheets its sheets, the one boxing the most pictures its pictures, the one
    building the most pages its pages."""
    classes = {entry[:-len(".class")].replace("/", ".") for entry, _n, _s in methods}
    by_class = {}
    for entry, _name, seq in methods:
        by_class.setdefault(entry, []).append(seq)
    for seqs in by_class.values():
        key = _key([v for seq in seqs for k, v in seq if k == "str"])
        if key is None:
            continue
        sheets = max((_sheets(seq, key) for seq in seqs), key=lambda ss: sum(n.endswith(SHEET_END) for n in ss))
        pictures = max((_pictures(seq, key) for seq in seqs), key=len)
        pages = max((_pages(seq, key, classes) for seq in seqs), key=len)
        if pages:
            return {"sheets": sheets, "pictures": pictures, "pages": pages}
    return None


def _sheets(seq, key):
    """The sheet list a method builds: each sheet's name at its number ("2 'ENG/ExtrasMain_ENG.png'"); folders
    ("res/ENG/") kept in their places, as the numbers count them."""
    out, at = {}, None
    for k, v in seq:
        if k == "int":
            at = v
        elif k == "str" and at is not None:
            out.setdefault(at, _plain(v, key))
            at = None
    sheets = []
    while len(sheets) in out:              # (numbered from 0 on, none skipped: another string's number isn't one)
        sheets.append(out[len(sheets)])
    return sheets


def _pictures(seq, key):
    """The pictures a method boxes: {name: [(sheet, x, y, w, h)]}, each state's box made before its name."""
    out, boxes = {}, []
    for i, (k, v) in enumerate(seq):
        if k == "call" and v.endswith(BOX_ARGS) and i >= 5 and all(kk == "int" for kk, _ in seq[i - 5:i]):
            boxes.append(tuple(vv for _, vv in seq[i - 5:i]))
        elif k == "str":
            if boxes:
                out.setdefault(_plain(v, key), boxes)
            boxes = []
    return out


def _pages(seq, key, classes):
    """The pages a method builds: {template: {"class", "buttons", "under"}} -- a template ("tExtrasSF") followed by
    its class, one in the jar; then its buttons ("rItem_3", "S4_EN_EX_SF_DS_") and the pages under it ("nExtrasSFDS",
    "tExtrasSFDS")."""
    strs = [v if v in classes else _plain(v, key) for k, v in seq if k == "str"]
    pages, page = {}, None
    for s, after in zip(strs, strs[1:] + [""]):
        if s.startswith("t") and after in classes:
            page = pages.setdefault(s, {"class": after, "buttons": [], "under": []})
        elif page and BUTTON_RE.fullmatch(s):
            page["buttons"].append(after)
        elif page and s.startswith("n") and after == "t" + s[1:]:
            page["under"].append(after)
    return pages


# ---- what each page's buttons do ----

def name_lists(methods):
    """The lists of names classes set up (static arrays: "0 'DS_PlayAll' 1 'DS_FairyTale'", then the field):
    {"class.field": [names]}."""
    out = {}
    for _entry, name, seq in methods:
        if not name.startswith("<clinit>"):
            continue
        names, at = [], None
        for k, v in seq:
            if k == "int":
                at = v
            elif k == "str" and at is not None:
                if at == 0:
                    names = []
                if at == len(names):
                    names.append(v)
                at = None
            elif k == "put":
                if names:
                    out[v] = names
                names = []
    return out


def _cases(seq):
    """A method's switch cases: {case value: its body, [(kind, value)] up to the next case}."""
    out, now = {}, None
    for k, v in seq:
        if k == "case":
            now = out.setdefault(v, [])
        elif now is not None:
            now.append((k, v))
    return out


def page_actions(methods, page, pages, lists, names):
    """What a page's buttons do, as its class's code says: {button index: {"opens": template} | {"plays": name}} --
    the pages its cases open (_opened), then what the rest play: by a list of names (_list_plays), else by one name
    (_literal_play). Nothing the code doesn't state."""
    entry = pages[page]["class"].replace(".", "/") + ".class"
    own = [seq for e, _n, seq in methods if e == entry]
    out = _opened(own, page, pages)
    plays = _list_plays(own, lists)
    if plays is None:
        plays = _literal_play(own, names, out)
    out.update({k: v for k, v in plays.items() if k not in out})
    return out


def _opened(own, page, pages):
    """The pages a page's switch cases open: {case value: {"opens": template}} -- the page whose class the case calls
    first for its page (TExtrasSF's case 2: TExtrasSFDS.h()); never the page itself. own: its class's methods."""
    by_class = {p["class"]: t for t, p in pages.items()}
    out = {}
    for seq in own:
        for k, body in _cases(seq).items():
            first = next((v for kind, v in body if kind == "call" and OPENS_CALL in v), None)
            opened = by_class.get(first.split(OPENS_CALL)[0]) if first else None
            if opened and opened != page:
                out[k] = {"opens": opened}
    return out


def _list_plays(own, lists):
    """What a page's buttons play by the one list of names (lists') its class reads: {button index: {"plays": name}},
    each button by its place ("" plays nothing: TExtrasSF's "Bonus_SpotLight", "Bonus_Secrets", "", ...); None when
    it reads none, or more than one (which is whose isn't stated)."""
    read = {v for seq in own for kind, v in seq if kind == "get" and v in lists}
    if len(read) != 1:
        return None
    return {i: {"plays": n} for i, n in enumerate(lists[read.pop()]) if n}


def _literal_play(own, names, opened):
    """The one name of names a page's class plays, given to the one case starting the event it's played on, of those
    opening no page (opened): {case value: {"plays": name}}, or {}. TExtras' "Shreks_Yule_Log", played on
    "TIMER_ID_START_PLAYLIST", which only its case 2 starts (case 5 starts "TIMER_ID_HIDE_GRAPHICS")."""
    for seq in own:
        literal = {v for kind, v in seq if kind == "str" and v in names}
        if len(literal) != 1:
            continue
        name = literal.pop()
        event = _event_before(seq, name)
        starts = [k for s in own for k, body in _cases(s).items()
                  if event and ("str", event) in body and k not in opened]
        if len(starts) == 1:
            return {starts[0]: {"plays": name}}
    return {}


def _event_before(seq, name):
    """The event a method plays name on: the last string it compares (String.equals) before name; None for none."""
    event = None
    for (k, v), (k2, v2) in zip(seq, seq[1:]):
        if k == "str" and v == name:
            return event
        if k == "str" and k2 == "call" and v2.startswith(EQUALS):
            event = v
    return None


# ---- the menu tree and the titles ----

def _sheet_paths(root):
    """Each picture sheet's file under BDMV/JAR by its name, small: {"extrassf_eng.png": path}."""
    out = {}
    for folder, _dirs, files in os.walk(os.path.join(root, "BDMV", "JAR")):
        for f in files:
            if f.lower().endswith(SHEET_END):
                out.setdefault(f.lower(), os.path.join(folder, f))
    return out


def _picture(sc, name, paths, sheets):
    """A picture's first state (as drawn unlit) cut off its sheet, or None where its sheet isn't found."""
    boxes = sc["pictures"].get(name)
    if not boxes:
        return None
    sheet, x, y, w, h = boxes[0]
    file = os.path.basename(sc["sheets"][sheet]).lower() if 0 <= sheet < len(sc["sheets"]) else ""
    piece = _sheet_piece(sheets, paths[file], (x, y, x + w, y + h)) if file in paths else None
    return piece.resize((w * READ_SCALE, h * READ_SCALE)) if piece is not None else None


def jive_tree(root, sc, methods, db, pictures=False):
    """A BD-Jive disc's menu tree (menutree's form): each page with buttons, each button its picture (pictures:
    cut off its sheet) and what it does (page_actions; a name played its playlist in the database)."""
    from . import menutree
    tree = menutree.new(READER)
    lists, numbers = name_lists(methods), {n: num for n, (num, _t) in db.items()}
    paths, sheets = (_sheet_paths(root), {}) if pictures else ({}, None)
    for page, p in sc["pages"].items():
        if not p["buttons"]:
            continue
        acts = page_actions(methods, page, sc["pages"], lists, numbers)
        menutree.add_page(tree, page)
        for i, pic in enumerate(p["buttons"]):
            act = acts.get(i)
            if act and "plays" in act:
                act = {"plays": numbers[act["plays"]], "chapter": None} if act["plays"] in numbers else None
            menutree.add_button(tree, page, "%s/%d" % (page, i), act,
                                picture=_picture(sc, pic, paths, sheets) if pictures else None)
    # (the main menu: the first page with buttons the scene's top page holds -- Shrek's tMainMenu, its pop-up
    # tPopup after it, reaching more pages only through it)
    top = [t for t in sc["pages"] if not any(t in p["under"] for p in sc["pages"].values())]
    tree["root"] = next((t for page in top for t in sc["pages"][page]["under"] if t in tree["pages"]), None)
    if tree["root"] is None:
        menutree.find_root(tree)
    return tree


def jive_film(root, read=None, crops=None):
    """A film disc's titles as its BD-Jive menus have them (Shrek Forever After): (entries, texts), the shape of
    menu_project() and menu_texts(), for project_labels. The film the database's feature; its dub cards, logo,
    warnings and menu loops the menu's own (machinery); each playlist a button plays an extra by its database name
    ("SF_DS_Gingy"), its button's picture (read: read, its words) and its way there (trail; under: the button opening
    its page) -- only those a way from the main menu reaches. ([], {}) for another kind of disc, said why
    (nothing_read)."""
    folder = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".jar"))
    except OSError:
        jars = []
    db, jar = {}, None
    for path in jars:
        try:
            db = database(path)
        except zipfile.BadZipFile:            # (a .jar that isn't a zip: not this disc's database, said by none)
            continue
        if db:
            jar = path
            break
    if not db:
        return nothing_read(READER, N_log("no playlist database in its .jar files")) or ([], {})
    methods = bdjclass.jar_methods(jar, calls=True)
    sc = scene(methods)
    if not sc:
        return nothing_read(READER, N_log("no scene class building its pages"), theirs=True) or ([], {})
    tree = jive_tree(root, sc, methods, db, pictures=read is not None)
    from . import menutree
    places = menutree.title_places(tree, read)
    films = [num for _n, (num, kind) in db.items() if kind == FILM_TYPE]
    film = films[0] if films else None
    titles = []
    names = {num: n for n, (num, _t) in db.items()}
    # (only titles a way from the main menu reaches: a page none reaches -- Shrek's previews, opened by the engine's
    # events after its Previews loop, buttons of posters with no words -- is left to the scan, which knows ads)
    for num, place in places.items():
        if num == film:
            continue
        trail = place["trail"] or []
        titles.append({"num": num, "kind": "extra", "name": "SF_" + names.get(num, "%05d" % num),
                       "picture": place["picture"], **({"trail": trail, "under": trail[-1]} if trail else {})})
    played = {(b["action"] or {}).get("plays") for b in tree["buttons"].values()}
    machinery = [(num, MACHINERY[kind]) for _n, (num, kind) in db.items() if kind in MACHINERY and num not in played]
    pl = playlists(root)
    clips_of, length = playlist_readers(root, pl)
    return model_entries({"film": {"num": film} if film is not None else None, "titles": titles,
                          "machinery": machinery}, clips_of, read=read, crops=crops, length=length,
                         pieces=playlist_pieces(root, pl))
