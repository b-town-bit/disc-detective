"""BD-Jive menus (Technicolor's engine) whose buttons share their layer's script (Megamind, 2026-12-29), read from
their files: no playlist database, no button list. Found by structure, never by studio:
- the scene class (bdjive's: strings scrambled with one XOR byte) builds every page ("tEX" then its class), each
  page's layers ("lEX" then its class), each layer's graphic slots ("gbtn0" then its picture, "iEX_BDEXC") and the
  pages nested in it ("nEX_MF" then "tEX_MF");
- each layer's class: its methods ask which slot is lit (the call whose answer makes "gbtn" + its number) and act
  on it -- open a nested page (its open call handed OPEN first), or set a number register and send an event
  ("Bonus" = 120 + the slot, then "PlayBonus") that the event handler plays as a playlist ("00" + Bonus);
- the picture sheets: the scene's sheet list ("images/ENG/EX/EX.png"), each with its index beside it (EX.txt:
  "NAME$state,x,y,w,h"), a picture named in the scene without its one-letter kind ("iEX_MF": "EX_MF").
Reads files only (bdjpaths walks the code, never runs it); never guesses a link the code doesn't state."""
import os
import re

from . import bdjclass, bdjpaths
from .bdfiles import nothing_read
from .bdjive import _key, _plain
from .bdmodel import model_entries, playlist_pieces, playlist_readers, playlists
from .bdsheets import READ_SCALE, _sheet_piece
from .i18n import N_log

READER = N_log("its BD-Jive scene and layer scripts")

SLOT_RE = re.compile(r"gbtn(\d+)")       # a layer's graphic slot, by the number the lit-slot call answers
SLOT_PREFIX = "gbtn"
SHEET_END = ".png"
INDEX_END = ".txt"                       # a sheet's index of pictures beside it
UNLIT = "0"                              # a picture's state drawn unlit, in a sheet's index ("EX_MF$0")
OPEN = 1                                 # the first number a nested page's open call is handed to open it
OPEN_ARGS = "(II)V"
EVENT_ARGS = "ILjava/lang/String;)V"     # a call sending an event: (this, its code, its name)
HANDLER_ARGS = "(Ljava/lang/String;)V"   # a method an event's name is handed to
REGISTER_SET = "(Ljava/lang/String;I)V"  # a number register set: its name, its value
REGISTER_GET = "(Ljava/lang/String;)I"
PLAYLIST_DIGITS = 5
FORWARDS_MOST = 3                        # events one event's handling sends on, followed at most this deep


# ---- the scene ----

def scene(methods):
    """The scene in a BD-Jive disc's methods (bdjclass.jar_methods(calls=True)'s): {"sheets": [names, by number],
    "pages": {template: {"class", "layers": [{"class", "slots": {number: picture name}}], "under": [templates]}},
    "nested": {"nEX_MF": "tEX_MF"}}, or None where no class's strings unscramble into sheets and pages with slots.
    Of a class's methods: the one listing the most sheets its sheets, the one building the most pages its pages."""
    classes = {entry[:-len(".class")].replace("/", ".") for entry, _n, _s in methods}
    by_class = {}
    for entry, _name, seq in methods:
        by_class.setdefault(entry, []).append([v for k, v in seq if k == "str"])
    for strs in by_class.values():
        key = _key([s for ss in strs for s in ss])
        if key is None:
            continue
        sheets = max(([_plain(s, key) for s in ss if _plain(s, key).endswith(SHEET_END)] for ss in strs), key=len)
        built = max((_pages([s if s in classes else _plain(s, key) for s in ss], classes) for ss in strs),
                    key=lambda b: len(b[0]))
        pages, nested = built
        if any(layer["slots"] for p in pages.values() for layer in p["layers"]):
            return {"sheets": sheets, "pages": pages, "nested": nested}
    return None


def _pages(strs, classes):
    """The pages a method's strings build: ({template: {"class", "layers", "under"}}, {nested name: template}) -- a
    template ("t...") then its class; a layer ("l...") then its class, on the page last begun; a slot ("gbtn2")
    then its picture, on the layer last begun; a nested name ("n" + a template's rest) then its template."""
    pages, nested, page, layer = {}, {}, None, None
    for s, after in zip(strs, strs[1:] + [""]):
        if s.startswith("t") and after in classes:
            page, layer = pages.setdefault(s, {"class": after, "layers": [], "under": []}), None
        elif page is not None and s.startswith("l") and after in classes:
            layer = {"class": after, "slots": {}}
            page["layers"].append(layer)
        elif layer is not None and SLOT_RE.fullmatch(s) and after:
            layer["slots"].setdefault(int(SLOT_RE.fullmatch(s).group(1)), after)
        elif page is not None and s.startswith("n") and after == "t" + s[1:]:
            nested[s] = after
            page["under"].append(after)
    return pages, nested


# ---- what each slot does ----

def slot_call(codes):
    """The call answering which slot of a layer is lit: the one whose answer the layer's code joins onto "gbtn"
    (bdjpaths.Joined), or None. codes: the layer class's methods (bdjpaths.method_codes')."""
    for code, pool in codes.values():
        for path in bdjpaths.walk(code, pool):
            for _ref, _on, args in path:
                for a in args:
                    if isinstance(a, bdjpaths.Joined) and a.parts[:1] == (SLOT_PREFIX,) \
                            and isinstance(a.parts[-1], bdjpaths.Call):
                        return a.parts[-1].ref
    return None


def _nested_in(value, nested):
    """The template of the last nested page a call's receiver chain names (".../nEX/lNested/nEX_MF": tEX_MF)."""
    while isinstance(value, bdjpaths.Call):
        for a in value.args:
            if isinstance(a, str) and a in nested:
                return nested[a]
        value = value.on
    return None


def path_actions(path, nested, plays_of):
    """What one path of a layer's code does: [{"opens": template} | {"plays": playlist number}], in order -- a
    nested page's open call handed OPEN; an event sent after a number register was set, played by its handler from
    that register (plays_of(event): event_plays' [(register name, its value -> playlist number)])."""
    out, registers = [], {}
    for ref, on, args in path:
        if ref.endswith(REGISTER_SET) and len(args) == 2 and isinstance(args[0], str) and isinstance(args[1], int):
            registers[args[0]] = args[1]
        elif ref.endswith(OPEN_ARGS) and args[:1] == [OPEN]:
            page = _nested_in(on, nested)
            if page:
                out.append({"opens": page})
        elif ref.endswith(EVENT_ARGS) and args and isinstance(args[-1], str):
            for register, playlist in plays_of(args[-1]):
                if register in registers:
                    num = playlist(registers[register])
                    if num is not None:
                        out.append({"plays": num})
    return out


def layer_actions(codes, slots, nested, plays_of):
    """What each of a layer's slots does: {slot: [actions]} (path_actions', each different one once, in the order
    the code meets them) -- every method of its class asking which slot is lit, walked once per slot. {} where none
    asks (slot_call)."""
    ref = slot_call(codes)
    if ref is None:
        return {}
    out = {}
    for slot in slots:
        acts = out.setdefault(slot, [])
        for code, pool in codes.values():
            for path in bdjpaths.walk(code, pool, known={ref: slot}):
                acts.extend(a for a in path_actions(path, nested, plays_of) if a not in acts)
    return out


def event_plays(handlers):
    """A function telling what an event's handling plays: event name -> [(register name, number -> playlist number
    or None)] -- for each handler method (handlers: [(code, pool)], each taking an event's name) walked with the
    event's name, each call handed a playlist's name built of digits and a number register's value (Megamind's
    "00" + Bonus), and the same for each event it sends on (FORWARDS_MOST deep). Each event walked once."""
    cache = {}

    def plays_of(event, depth=0):
        if event in cache:
            return cache[event]
        cache[event] = found = []
        for code, pool in handlers:
            for path in bdjpaths.walk(code, pool, params={1: event}):
                for ref, _on, args in path:
                    if args and isinstance(args[0], bdjpaths.Joined):
                        found.extend(x for x in _register_playlists(args[0]) if x not in found)
                    elif ref.endswith(EVENT_ARGS) and args and isinstance(args[-1], str) \
                            and args[-1] != event and depth < FORWARDS_MOST:
                        found.extend(x for x in plays_of(args[-1], depth + 1) if x not in found)
        return found

    return plays_of


def _register_playlists(joined):
    """[(register name, number -> playlist number or None)] for a string joined of digits and one register's value
    ("00" + Bonus: 130 -> 130; 5 -> None, "005" not a playlist's name), or [] for another."""
    *head, last = joined.parts
    if not (isinstance(last, bdjpaths.Call) and last.ref.endswith(REGISTER_GET) and last.args
            and isinstance(last.args[0], str) and all(isinstance(h, str) and h.isdigit() for h in head)):
        return []
    prefix = "".join(head)

    def number(value, prefix=prefix):
        name = prefix + str(value)
        return int(name) if len(name) == PLAYLIST_DIGITS and name.isdigit() else None

    return [(last.args[0], number)]


# ---- pictures ----

def picture_index(root, sheets):
    """Each picture's unlit box by its name: {"EX_MF": (sheet path, (left, top, right, bottom))} -- from each of the
    scene's sheets (in its order: the first language's first) found under BDMV/JAR, by the index beside it."""
    files = {}
    for folder, _dirs, names in os.walk(os.path.join(root, "BDMV", "JAR")):
        for f in names:
            if f.lower().endswith(SHEET_END):
                path = os.path.join(folder, f)
                files.setdefault(path.replace(os.sep, "/").lower(), path)
    out = {}
    for sheet in sheets:
        path = next((p for k, p in files.items() if k.endswith("/" + sheet.lower().lstrip("/"))), None)
        if path is None:
            continue
        try:
            with open(path[:-len(SHEET_END)] + INDEX_END, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        for line in lines:
            name, _, rest = line.partition("$")
            state, *box = rest.split(",")
            if state == UNLIT and len(box) == 4 and all(b.strip().isdigit() for b in box):
                x, y, w, h = (int(b) for b in box)
                out.setdefault(name.strip(), (path, (x, y, x + w, y + h)))
    return out


def _picture(index, name, cut):
    """A slot's picture cut off its sheet (its scene name without its kind letter), or None where not indexed."""
    found = index.get(name[1:])
    if not found:
        return None
    path, box = found
    piece = _sheet_piece(cut, path, box)
    return piece.resize(((box[2] - box[0]) * READ_SCALE, (box[3] - box[1]) * READ_SCALE)) if piece else None


# ---- the menu tree and the titles ----

def layers_tree(root, sc, codes_of, plays_of, pictures=False):
    """A layered BD-Jive disc's menu tree (menutree's form): each page with slots, a button per slot and per thing
    it does (a slot opening one page or another by the player's profile: Megamind's Extras -- both kept, the second
    "<slot>/2"), its picture (pictures: cut off its sheet). codes_of(class): its methods' code."""
    from . import menutree
    tree = menutree.new(READER)
    index, cut = (picture_index(root, sc["sheets"]), {}) if pictures else ({}, None)
    for page, p in sc["pages"].items():
        for layer in p["layers"]:
            if not layer["slots"]:
                continue
            acts = layer_actions(codes_of(layer["class"]), layer["slots"], sc["nested"], plays_of)
            menutree.add_page(tree, page)
            for slot, pic in sorted(layer["slots"].items()):
                picture = _picture(index, pic, cut) if pictures else None
                for i, act in enumerate(acts.get(slot) or [None]):
                    if act and "plays" in act:
                        act = {"plays": act["plays"], "chapter": None}
                    menutree.add_button(tree, page, "%s/%s/%d%s" % (page, layer["class"], slot,
                                                                    "/%d" % (i + 1) if i else ""),
                                        act, picture=picture)
    menutree.find_root(tree)             # (Megamind's tMM: every page reached from it)
    return tree


def _jar_codes(path):
    """Each class's methods' code in a .jar: {class dotted: {name + type: (code, pool)}}; a class not read left out."""
    import struct
    import zipfile
    out = {}
    with zipfile.ZipFile(path) as z:
        for entry in z.namelist():
            if entry.endswith(".class"):
                try:
                    out[entry[:-len(".class")].replace("/", ".")] = bdjpaths.method_codes(z.read(entry))
                except (ValueError, struct.error, IndexError):
                    continue
    return out


def layers_film(root, read=None, crops=None):
    """A film disc's titles as its layered BD-Jive menus have them (Megamind): (entries, texts), the shape of
    menu_project() and menu_texts(), for project_labels. Each playlist a slot plays, reached from the main menu, an
    extra by its picture's name ("SF_MTC"), its picture (read: read, its words) and its way there (trail; under: the
    slot opening its page). The film isn't named (no database says which): the scan's. ([], {}) for another kind of
    disc, said why (nothing_read)."""
    import zipfile
    folder = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".jar"))
    except OSError:
        jars = []
    sc, jar, methods = None, None, None
    for path in jars:
        try:
            methods = bdjclass.jar_methods(path, calls=True)
        except zipfile.BadZipFile:
            continue
        sc = scene(methods)
        if sc:
            jar = path
            break
    if not sc:
        return nothing_read(READER, N_log("no scene class building layers with slots")) or ([], {})
    codes = _jar_codes(jar)
    handlers = [codes[c][m] for c, ms in codes.items() for m in ms if m.endswith(HANDLER_ARGS)]
    tree = layers_tree(root, sc, lambda cls: codes.get(cls, {}), event_plays(handlers), pictures=read is not None)
    from . import menutree
    if not menutree.played(tree):
        return nothing_read(READER, N_log("no slot's code plays a playlist"), theirs=True) or ([], {})
    places = menutree.title_places(tree, read)
    pics = {b["action"]["plays"]: bid for bid, b in tree["buttons"].items() if (b["action"] or {}).get("plays")}
    titles = []
    for num, place in places.items():
        trail = place["trail"] or []
        slot_pic = _slot_picture_name(sc, pics.get(num))
        titles.append({"num": num, "kind": "extra", "name": slot_pic or "%05d" % num, "picture": place["picture"],
                       **({"trail": trail, "under": trail[-1]} if trail else {})})
    pl = playlists(root)
    clips_of, length = playlist_readers(root, pl)
    return model_entries({"film": None, "titles": titles, "machinery": []}, clips_of, read=read, crops=crops,
                         length=length, pieces=playlist_pieces(root, pl))


def _slot_picture_name(sc, button):
    """The picture name (without its kind letter) of the slot a button id names, or None."""
    if not button:
        return None
    page, cls, slot = button.split("/")[:3]
    for layer in sc["pages"].get(page, {}).get("layers", ()):
        if layer["class"] == cls and int(slot) in layer["slots"]:
            return layer["slots"][int(slot)][1:]
    return None
