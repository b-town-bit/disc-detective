"""A menu laid out in plain XML (disc_eng.xml: playlists by name, buttons on picture sheets; G-Force, Hocus
Pocus): pages, buttons, pop-ups and actions on the menu tree, each playlist named from its button's picture
(layout_film)."""
import os
import re
import struct

from .bdfiles import nothing_read
from .bdmodel import _page_setting, menus_ad_text, model_entries, playlist_pieces
from .bdsheets import _on_backing
from .i18n import N_log

READER = N_log("its menu's XML layout")


# ---- a menu laid out in plain XML: its playlists by name (disc_eng.xml: '<playlist id="BF_01" playlistID="130">'),
# its pages and buttons, each what it does ('<button key="BF_btn_01" enter="...;play,BF_01,0">'), their pictures on a
# sheet, each by name (MosaicA_eng.txt: "BF_btn_01_N.png,437,824,258,75;") -- The Great Mouse Detective's Blu-ray;
# one set per language of the menu's, by its file names' ends ----

_LAYOUT_DISC_RE = re.compile(r"disc(?:_(\w+))?\.xml$", re.I)


def _layout_sets(root):
    """Each set of a menu's XML files: [{"dir", "end" (its files' end: "eng", or ""), "playlists": {name: (number,
    its attributes)}, "layout": its layout file's root, or None}] -- a folder under BDMV/JAR with a disc file naming
    playlists; [] for none."""
    import xml.etree.ElementTree as ET
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        dirs = sorted(d for d in os.listdir(jar) if os.path.isdir(os.path.join(jar, d)))
    except OSError:
        return []
    out = []
    for d in dirs:
        path = os.path.join(jar, d)
        for f in sorted(os.listdir(path)):
            m = _LAYOUT_DISC_RE.fullmatch(f)
            if not m:
                continue
            end = m.group(1) or ""
            try:
                disc = ET.parse(os.path.join(path, f)).getroot()
            except (ET.ParseError, OSError):
                continue
            playlists = {p.get("id"): (int(p.get("playlistID")), dict(p.attrib)) for p in disc.iter("playlist")
                         if p.get("id") and (p.get("playlistID") or "").isdigit()}
            if not playlists:
                continue
            layout = None
            lay = os.path.join(path, "layout%s.xml" % ("_" + end if end else ""))
            try:
                layout = ET.parse(lay).getroot() if os.path.isfile(lay) else None
            except (ET.ParseError, OSError):
                layout = None
            out.append({"dir": path, "end": end, "playlists": playlists, "layout": layout})
    return out


def _actions(text):
    """A button's or a playlist's actions ("hideMenu;wait,250;play,BF_01,0"): [("play", ["BF_01", "0"]), ...]."""
    out = []
    for part in (text or "").split(";"):
        bits = [b.strip() for b in part.split(",")]
        if bits[0]:
            out.append((bits[0], bits[1:]))
    return out


def _layout_resumable(attrs):
    """Whether a playlist says it's resumable, by any spelling ('resumable="true"', 'resumableDiscTracker="True"':
    Hocus Pocus's)."""
    return any(k.lower().startswith("resumable") and (v or "").strip().lower() == "true" for k, v in attrs.items())


def _layout_buttons(layout):
    """A layout's buttons: [(its page's id, button)] in order (xml elements)."""
    return [(menu.get("id"), b) for menu in layout.iter("menu") for b in menu.iter("button")] if layout is not None else []


def _layout_plays(button, playlists):
    """The playlist name a button plays from its start ("play,BF_01,0", "resume,Feature,0"), or None: a chapter of
    one ("play,Feature,17": a scene) isn't its own title."""
    for verb, args in _actions(button.get("enter")):
        if verb in ("play", "resume") and args and args[0] in playlists and (len(args) < 2 or args[1] in ("", "0")):
            return args[0]
    return None


def _layout_sheet(s):
    """Its picture sheets: {picture name, ".png" off: (sheet image, (x, y, w, h))}, by its layout's own list (im,
    ic) or its folder's Mosaic*<end>.png / .txt."""
    from PIL import Image
    lay = s["layout"]
    ims = [x.strip() for x in (lay.get("im") or "").split(",") if x.strip()] if lay is not None else []
    ics = [x.strip() for x in (lay.get("ic") or "").split(",") if x.strip()] if lay is not None else []
    if not ims or len(ims) != len(ics):
        tail = ("_" + s["end"]) if s["end"] else ""
        ics = sorted(f for f in os.listdir(s["dir"]) if re.fullmatch(r"Mosaic\w*%s\.txt" % re.escape(tail), f, re.I)
                     and not f.lower().startswith("mosaicinfo"))
        ims = [f[:-4] + ".png" for f in ics]
    out = {}
    for im, ic in zip(ims, ics):
        try:
            with open(os.path.join(s["dir"], ic), encoding="utf-8", errors="replace") as fh:
                index = fh.read()
            sheet = Image.open(os.path.join(s["dir"], im))
            sheet.load()
        except OSError:
            continue
        for item in index.split(";"):
            bits = item.strip().rsplit(",", 4)
            if len(bits) == 5 and all(b.strip().lstrip("-").isdigit() for b in bits[1:]):
                name = re.sub(r"\.png$", "", bits[0].strip(), flags=re.I)
                out.setdefault(name, (sheet, tuple(int(b) for b in bits[1:])))
    return out


def _layout_picture(sheet, key):
    """A button's picture as it stands (its key's normal state, "BF_btn_01_N", "NEXTPREVIEW_NS", else its key's own,
    else selected, "_S"), on its backing: or None."""
    got = next((sheet[k] for k in (key + "_N", key + "_NS", key, key + "_S") if k in sheet), None)
    if not got:
        return None
    image, (x, y, w, h) = got
    return _on_backing(image.convert("RGBA").crop((x, y, x + w, y + h)))


def _layout_language(s, film_audio):
    """A set's language, and the film's audio stream it plays (from 0), by its own default audio button
    (languageDefaults audio="AO_btn_02" -> audiomap's audioout 1) and the film's audio there ("fr": French): (name,
    stream), or (None, None)."""
    from . import core
    lay = s["layout"]
    if lay is None:
        return None, None
    default = next((d.get("audio") for d in lay.iter("languageDefaults")), None)
    out = next((m.get("audioout") for m in lay.iter("map") if m.get("audiosel") == default and m.get("audioout")), None)
    if not out or not out.split(",")[0].isdigit():
        return None, None
    stream = int(out.split(",")[0])
    code = film_audio[stream].get("lang") if stream < len(film_audio) else None
    return core.LANG_NAMES.get(code), stream


def _layout_action(button, page_link, playlists, pages):
    """What a layout's button does, in the menu tree's form (menutree): opens a page ("updateMenuAndHide,07_BF"),
    plays a playlist from a chapter ("play,BF_01,0", "resume,Feature,0", "disctracker,06_RESUME,Warnings_prefeature,0"),
    sets its page's setting (a page linked to "audio", "subtitle"), or other."""
    for verb, args in _actions(button.get("enter")):
        low = verb.lower()
        if low.startswith(("updatemenu", "showmenu")) and args and args[0] in pages:
            return {"opens": args[0]}
        if low in ("play", "resume") and args and args[0] in playlists:
            chapter = int(args[1]) if len(args) > 1 and args[1].isdigit() else None
            return {"plays": playlists[args[0]][0], "chapter": chapter}
        if low == "disctracker" and len(args) > 1 and args[1] in playlists:
            return {"plays": playlists[args[1]][0], "chapter": None}
    setting = _page_setting(page_link)
    return {"sets": setting} if setting else {"does": "other"}


def _layout_tree(s, sheet):
    """A set of a layout's files (_layout_sets) as a menu tree (menutree): every page and button its layout lists,
    each button's picture off the sheet (unread), what it does. Its root the page its menu's backdrop shows (a
    looping playlist's "showMenu", Hocus Pocus's TopMenu: 01_MMAO) from which the most pages are reached; its
    pop-ups (menutree's "popups") the pages a playlist's pop-up key shows ("onPopUpOn=showMenu,PU"; Hocus Pocus's
    "showMenuCheckDiscTracker,none:PU_NO_RTF?Feature:02_PU": either), in the playlists' order."""
    from . import menutree
    tree = menutree.new("its menu's XML layout")
    lay = s["layout"]
    pages = {m.get("id") for m in lay.iter("menu") if m.get("id")}
    for menu in lay.iter("menu"):
        page = menu.get("id")
        if not page:
            continue
        menutree.add_page(tree, page)
        for b in menu.iter("button"):
            key = b.get("key") or b.get("id") or ""
            menutree.add_button(tree, page, "%s/%s" % (page, b.get("id") or key),
                                _layout_action(b, menu.get("link"), s["playlists"], pages),
                                picture=_layout_picture(sheet, key) if sheet else None)
    shown = [a for _n, (_num, attrs) in s["playlists"].items() if (attrs.get("loop") or "").lower() == "true"
             for v, args in _actions(attrs.get("onStart")) if v.lower().startswith("showmenu") for a in args if a in pages]
    menutree.find_root(tree, shown or sorted(pages))
    popups = [w for _n, (_num, attrs) in s["playlists"].items()
              for w in re.findall(r"\w+", attrs.get("onPopUpOn") or "") if w in pages]
    if popups:
        tree["popups"] = list(dict.fromkeys(popups))
    return tree


def layout_film(root, read=None, crops=None):
    """A film disc's titles as its menu's XML files have them (_layout_sets: The Great Mouse Detective's), in the
    menu model's shape, made into entries (model_entries): (entries, texts); ([], {}) for another kind of disc. The
    film what a button resumes, or plays, film-long; each other title a button plays from its start an extra, named
    by its picture (read) under the words of the button opening its page ("Bonus Features"); in another language's
    menu, the same button's own playlist that title in that language. A playlist no button plays, its own pop-up's
    buttons ads ("Next Preview"), an ad reel; any other the menu's own (its logo, warnings, cards, its menu). The
    set read the one in the film's first language (its first audio stream), else its first."""
    from . import core
    every = _layout_sets(root)
    sets = [s for s in every if s["layout"] is not None]
    if not sets:
        return nothing_read(READER, N_log("its disc XML names playlists, but no layout XML could be read") if every else
                            N_log("no disc XML naming playlists"), theirs=bool(every)) or ([], {})
    pl_dir = os.path.join(root, "BDMV", "PLAYLIST")
    read_pl = {}

    def playlist(num):
        if num not in read_pl:
            try:
                with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                    read_pl[num] = core.parse_mpls(fh.read())
            except (OSError, ValueError, KeyError, IndexError, struct.error):
                read_pl[num] = None
        return read_pl[num]
    clips = lambda num: [c for c, *_ in (playlist(num) or {}).get("items") or []]
    length = lambda num: (playlist(num) or {}).get("duration") or 0

    def plays(s):
        return [(page, b, _layout_plays(b, s["playlists"])) for page, b in _layout_buttons(s["layout"])]
    menus_sets = [s for s in sets if any(name for _p, _b, name in plays(s))]
    if not menus_sets:
        return nothing_read(READER, N_log("no layout button plays a playlist"), theirs=True) or ([], {})
    # (the film: what a button resumes, or a playlist that says it is resumable, the longest; film-long)
    def film_of(s):
        """A layout set's film: the longest playlist a button resumes or one its disc file marks resumable,
        named by a button; None when none is film-long (core.FEATURE_MIN)."""
        names = {name for _p, b, name in plays(s) if name and any(v == "resume" for v, _a in _actions(b.get("enter")))}
        names |= {n for n, (_num, a) in s["playlists"].items() if _layout_resumable(a) and
                  any(name == n for _p, _b, name in plays(s))}
        best = max(names, key=lambda n: length(s["playlists"][n][0]), default=None)
        return best if best and length(s["playlists"][best][0]) >= core.FEATURE_MIN else None
    menus_sets = [s for s in menus_sets if film_of(s)]
    if not menus_sets:
        return nothing_read(READER, N_log("no button resumes or plays a film-long playlist"), theirs=True) or ([], {})
    first = film_of(menus_sets[0])
    film_audio = ((playlist(menus_sets[0]["playlists"][first][0]) or {}).get("video") or {}).get("audio") or []
    langs = {id(s): _layout_language(s, film_audio) for s in menus_sets}
    main = next((s for s in menus_sets if langs[id(s)][1] == 0), menus_sets[0])
    film_name = film_of(main)
    film_num = main["playlists"][film_name][0]
    language, stream = langs[id(main)]
    film = dict({"num": film_num}, **({"spoken": language} if language else {}),
                **({"audio": stream + 1} if stream is not None else {}))
    versions = []
    for s in menus_sets:
        n = s["playlists"].get(film_name, (None,))[0]
        if s is not main and n is not None and n != film_num and langs[id(s)][0] and n not in {v["num"] for v in versions}:
            versions.append({"num": n, "language": langs[id(s)][0], "spoken": langs[id(s)][0],
                             **({"audio": langs[id(s)][1] + 1} if langs[id(s)][1] is not None else {})})
    sheet = _layout_sheet(main)
    words = {}

    def said(key):
        """A picture's words (read), once."""
        if key not in words:
            image = _layout_picture(sheet, key) if read else None
            words[key] = (read(image) or None) if image is not None else None
        return words[key]
    buttons = plays(main)
    from . import menutree
    places = menutree.title_places(_layout_tree(main, sheet), read)
    # (each page's way in: the button opening it, on another page -- "updateMenuAndHide,BF")
    opener = {}
    for page, b, _name in buttons:
        for verb, args in _actions(b.get("enter")):
            if verb.lower().startswith(("updatemenu", "showmenu")) and args and args[0] != page:
                opener.setdefault(args[0], b.get("key") or b.get("id"))
    # (the menu itself: a playlist showing a page as it starts, or looping -- its background, "TopMenu", a pop-up's
    # "Menus" button's)
    backdrop = {n for n, (_num, a) in main["playlists"].items() if a.get("loop") == "true" or
                any(v.lower().startswith("showmenu") for v, _a in _actions(a.get("onStart")))}
    titles, taken = [], {film_name} | backdrop
    for page, b, name in buttons:
        if not name or name in taken:
            continue
        taken.add(name)
        num = main["playlists"][name][0]
        key = b.get("key") or b.get("id") or ""
        t = {"num": num, "kind": "extra", "picture": _layout_picture(sheet, key) if read else None,
             "under": said(opener[page]) if page in opener else None}
        if num in places:             # (its way there from the main menu: the menu tree's, "Bonus Features › ...")
            t["trail"] = places[num]["trail"]
        copies = []
        for s in menus_sets:
            n = s["playlists"].get(name, (None,))[0]
            if s is not main and n is not None and n != num and langs[id(s)][0] and clips(n) != clips(num) \
                    and n not in {c["num"] for c in copies}:
                copies.append({"num": n, "language": langs[id(s)][0]})
        if copies:
            t["copies"] = copies
        titles.append(t)
    played = {t["num"] for t in titles} | {c["num"] for t in titles for c in t.get("copies") or ()} | \
        {film_num} | {v["num"] for v in versions}
    pages = {}
    for page, b, _name in buttons:
        pages.setdefault(page, []).append(b)
    machinery = []
    for s in sets:
        for name, (num, attrs) in s["playlists"].items():
            if num in played or num in {m for m, _w in machinery}:
                continue
            # (its own pop-up, its buttons ads -- "Next Preview": the reel of trailers before the menu; not the menu
            # itself, its page under it)
            popups = [a[0] for v, a in _actions(attrs.get("onPopUpOn")) if v.lower().startswith("showmenu") and a]
            ads = [w for p in popups if s is main and name not in backdrop for b in pages.get(p, ())
                   for w in [said(b.get("key") or "")] if w and menus_ad_text(w)]
            if ads:
                played.add(num)
                titles.append({"num": num, "kind": "ad", "under": ads[0], "played": True})
            else:
                machinery.append((num, name))
    return model_entries({"film": film, "versions": versions, "titles": titles, "machinery": machinery},
                         clips, read, crops, length, pieces=playlist_pieces(root))
