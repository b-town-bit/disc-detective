"""A Blu-ray's menus from its own files, before anything is played (no VLC, no Java): which
program runs its menus (index.bdmv: HDMV commands or a BD-J application), and, for a studio
menu framework whose project file names the disc's playlists, what each title is.

Sony Pictures' BD-J framework ("radius", Muppets from Space's Blu-ray) keeps its menu project in
BDMV/JAR/<folder>/bluray-project.bin: each playlist by name ("FPL_MainFeature", "SF_Cardshark_
Serenade", "SF_Theatrical_Trailer"), its number, frame rate and running time. Its names are the
menus' own words, exact: no picture to read. (BD-J menus need Java to run; this needs nothing.)
The menus' AV streams are encrypted (AACS); these files aren't."""
import codecs
import os
import re
import struct

from . import tools
from .kinds import Role, Type

PROJECT_NAMES = ("bluray-project.bin",)
FRAMEWORK_FILES = (("Sony", "bluray-project.bin"), ("Warner", "menu_base.prop"))
ENTRY_RE = re.compile(rb"(?:F?PL_|SF_|TMPL )[ -~]{2,60}")
LENGTH_FIT = 0.02        # a name's running time within this of its playlist's (and 2 s) is its


def _u16(d, o):
    return struct.unpack(">H", d[o:o + 2])[0]


def _u32(d, o):
    return struct.unpack(">I", d[o:o + 4])[0]


def menu_program(root):
    """What runs a Blu-ray's menus (index.bdmv): {"first_play", "top_menu": ("bdj", "00000") or
    ("hdmv", movie object), "titles": [...]}; None without one."""
    path = os.path.join(root, "BDMV", "index.bdmv")
    try:
        with open(path, "rb") as fh:
            d = fh.read()
    except OSError:
        return None
    if d[:4] != b"INDX":
        return None

    def obj(b):
        kind = b[0] >> 6
        if kind == 1:
            return ("hdmv", _u16(b, 6))
        if kind == 2:
            return ("bdj", b[6:11].decode("ascii", "replace"))
        return (None, None)
    p = _u32(d, 8) + 4
    first, top = obj(d[p:p + 12]), obj(d[p + 12:p + 24])
    n = _u16(d, p + 24)
    titles = [obj(d[p + 26 + 12 * i: p + 38 + 12 * i]) for i in range(n)]
    return {"first_play": first, "top_menu": top, "titles": titles}


def _framework(root):
    """The studio menu framework whose files a disc has under BDMV/JAR, or None."""
    jar = os.path.join(root, "BDMV", "JAR")
    if os.path.isfile(os.path.join(jar, "onQClient.cfg")):
        return "onQ"
    try:
        folders = sorted(os.listdir(jar))
    except OSError:
        return None
    for folder in folders:
        for framework, name in FRAMEWORK_FILES:
            if os.path.isfile(os.path.join(jar, folder, name)):
                return framework
    # (a menu template in plain text files, by their shape: _template_folder)
    return "menu template" if _template_folder(root) else None


def menu_style(root):
    """What kind of menus a Blu-ray has, off its files in a moment: {"menu": "BD-J", "HDMV" or None,
    "framework": "Sony", "Warner", "onQ" or None}. A framework's files make it BD-J, whatever starts
    it; else its first play and top menu say: Java in either makes it BD-J, though other titles may
    be HDMV (Muppets from Space's)."""
    framework = _framework(root)
    try:
        program = menu_program(root) or {}
    except (struct.error, IndexError):       # (a broken index: as good as none)
        program = {}
    runs = {(program.get(k) or (None,))[0] for k in ("first_play", "top_menu")}
    menu = "BD-J" if framework or "bdj" in runs else "HDMV" if "hdmv" in runs else None
    if menu == "HDMV" and _first_play_goes_to_java(root):
        menu = "BD-J"
    return {"menu": menu, "framework": framework}


def _first_play_goes_to_java(root):
    """Whether a disc whose first play and top menu are HDMV goes on to a Java title as it starts (hdmv-menus'
    trace of its first play, off its navigation files, nothing unlocked: a moment) -- its menus Java's: Thor's and
    Captain America: The First Avenger's, an HDMV first play then title 1, JAR 00000; Shrek Forever After's, title
    21. False where it can't be told (hdmv-menus missing, its files unreadable)."""
    try:
        import hdmv_menus
        return any(e.get("kind") == "bdj" for e in hdmv_menus.Disc(root).trace())
    except Exception:                     # (a nicety: an early guess, the crawl's own trace decides later)
        return False


CONTENT_EXTS = (".prop", ".prp", ".properties", ".xml", ".txt", ".json", ".csv", ".ini", ".cfg", ".bin")


def content_files(root):
    """The files under BDMV/JAR that may hold a menu's content -- its text, layout, what each button plays -- as
    the menu's code reads them, not inside its .jar: Warner's menu_base.prop, Spider-Man's streams.xml, Sony's
    bluray-project.bin. Their paths under JAR ("04518/menu_base.prop"), sorted; [] for none."""
    jar = os.path.join(root, "BDMV", "JAR")
    out = []
    for at, dirs, files in os.walk(jar):
        dirs.sort()
        for f in sorted(files):
            if f.lower().endswith(CONTENT_EXTS):
                out.append(os.path.relpath(os.path.join(at, f), jar).replace(os.sep, "/"))
    return out


def files_read(root, label=None):
    """What this program's readers get from a disc's menu files, nothing read off pictures (quick): (how many
    titles they name, which reader named them), or (0, None) when none can -- a layout of files not read yet."""
    tries = (("Sony's menu project", lambda: menu_project(root)),
             ("Warner's menu files (TV)", lambda: _tv_titles(root, label)),
             ("Warner's menu files", lambda: wb_film(root)[0]),
             ("a menu template", lambda: template_film(root)[0]),
             ("a menu template's notes", lambda: streams_film(root)[0]),
             ("its menu's XML layout", lambda: [e for e in layout_film(root)[0] if not e.get("machinery")]),
             ("a table of its playlists", lambda: table_film(root)[0]),
             ("its code's table of its playlists",
              lambda: [e for e in code_table_film(root)[0] if not e.get("machinery")]))   # (its logo, cards: not titles)
    for name, read in tries:
        try:
            found = read() or []
        except (OSError, ValueError, struct.error, IndexError):
            found = []
        if found:
            return len(found), name
    return 0, None


def _tv_titles(root, label):
    menu = wb_menu(root, label) if label else None
    return (menu["episodes"] + menu["titles"]) if menu else []


PLAYLIST_WORDS = ("playlist", "stream", "ids=", "playec", "mpls", "videostream")   # (a line that's about playlists)
_NUMBER_RE = re.compile(r"(?<![\d.])(\d{1,5})(?![\d.])")


def playlist_mentions(root, files=None):
    """Which plain-text menu files (content_files, not .bin) name this disc's playlists, and how many each names:
    [(path under JAR, {playlist numbers})], most first. A number counts as one where it's a playlist on the disc
    and either written as a playlist's file is ("00201") or on a line about playlists ("playlistIds=100",
    "playEC,ec,201", "videoStream=200,...") -- not every number that happens to match one."""
    try:
        have = {int(f[:5]) for f in os.listdir(os.path.join(root, "BDMV", "PLAYLIST"))
                if f.lower().endswith(".mpls") and f[:5].isdigit()}
    except OSError:
        return []
    out = []
    for rel in files if files is not None else content_files(root):
        if rel.lower().endswith(".bin"):
            continue
        try:
            with open(os.path.join(root, "BDMV", "JAR", *rel.split("/")), encoding="latin1") as fh:
                text = fh.read(4 << 20)
        except OSError:
            continue
        named = set()
        for line in text.splitlines():
            about = any(w in line.lower() for w in PLAYLIST_WORDS)
            for m in _NUMBER_RE.finditer(line):
                n = int(m.group(1))
                if n in have and (len(m.group(1)) == 5 or about):
                    named.add(n)
        if named:
            out.append((rel, named))
    return sorted(out, key=lambda x: (-len(x[1]), x[0]))


def files_lines(root, label=None):
    """The log's two lines on a Blu-ray's menu files, or [] when it has none: that it has some (the framework
    when known, how many files) and which of them name its playlists (playlist_mentions: the file to study for a
    layout not read yet); and what came of them -- the titles read, or none: a disc whose menus are in its files
    in a layout not read yet, worth adding."""
    files = content_files(root)
    framework = _framework(root)
    if not files and not framework:
        # (a Java menu all in its code -- The Sorcerer's Apprentice's: two .jar, picture sheets -- said so, not
        # silence, which is a disc with no Java menu at all)
        try:
            jars = [f for f in os.listdir(os.path.join(root, "BDMV", "JAR")) if f.lower().endswith(".jar")]
        except OSError:
            jars = []
        if not jars:
            return []
        n, reader = files_read(root, label)
        return ["no plain text menu files (%d .jar under BDMV/JAR): its menu's content likely inside its code" % len(jars) +
                ("; %d titles read from it (%s)" % (n, reader) if n else "")]
    named = playlist_mentions(root, files)
    every = set().union(*(n for _, n in named)) if named else set()
    head = "possible menu content in its files: %s%d under BDMV/JAR" % (
        framework + "'s framework, " if framework and framework != "menu template" else "", len(files))
    if named:
        lines = [head + "; %d of its playlists named in %s" % (len(every), ", ".join(
            "%s (%d)" % (rel, len(n)) for rel, n in named[:4]) + (", ..." if len(named) > 4 else ""))]
    else:
        lines = [head + "; none names its playlists"]
    n, reader = files_read(root, label)
    lines.append("%d titles read from them (%s)" % (n, reader) if n else
                 "no titles could be read from them: a layout not read yet" if named else
                 "no titles in them to read: its menu's content likely inside its code")
    return lines


def crawlable(style):
    """Whether a crawl can work a disc of this style (menu_style): HDMV's. A Java menu no reader of ours
    knows is left alone: Arrow's sat on its first play for four minutes, to nothing."""
    return bool(style) and style.get("menu") == "HDMV"


def style_line(style):
    """A disc's menu style for the log: "BD-J, onQ"."""
    style = style or {}
    return ", ".join(x for x in (style.get("menu") or "no menu program found", style.get("framework")) if x)


def project_title(root):
    """The name a menu project gives itself, its film's as a rule (Sony's: "Muppets_From_Space"
    first in bluray-project.bin): "Muppets From Space"; None without one. For a disc whose
    label says nothing (LOGICAL_VOLUME_ID) or in shorthand (HP4), a name to search by."""
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        folders = sorted(os.listdir(jar))
    except OSError:
        return None
    for f in folders:
        for name in PROJECT_NAMES:
            try:
                with open(os.path.join(jar, f, name), "rb") as fh:
                    d = fh.read(256)
            except OSError:
                continue
            n = _u16(d, 0) if len(d) >= 2 else 0
            text = d[2:2 + n].decode("ascii", "replace") if 2 < n < 120 else ""
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_ '&:.,!-]+", text) and re.search(r"[A-Za-z]{3}", text):
                return re.sub(r"\s+", " ", text.replace("_", " ")).strip()
    return None


def _props(path):
    """A menu file's lines ("episode01.playlistNumber=51") as {"episode01": {"playlistNumber": "51"}}."""
    out = {}
    with open(path, encoding="latin1") as fh:
        for line in fh:
            m = re.match(r"\s*(\w+)\.(\w+)=(.*)$", line.rstrip())
            if m:
                out.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    return out


def _wb_folders(root):
    """Warner's BD-J framework (com.wb.bdj; Arrow S1 D1's): the folder of its English menu files, whose
    images.txt names its sheets, or the first with any; and the one with its states.prop. (None, None)."""
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        folders = [os.path.join(jar, f) for f in sorted(os.listdir(jar))]
    except OSError:
        return None, None
    menus_at = [f for f in folders if os.path.isfile(os.path.join(f, "menu_base.prop"))]
    states = next((f for f in folders if os.path.isfile(os.path.join(f, "states.prop"))), None)

    def english(folder):
        try:
            with open(os.path.join(folder, "images.txt"), encoding="latin1") as fh:
                return "_eng" in fh.read()
        except OSError:
            return False
    return next((f for f in menus_at if english(f)), menus_at[0] if menus_at else None), states


def _sheet_reader(folder, read):
    """A menu image, by its name: (its words, as read (a picture to its words) reads them, "" without
    read or the image; and the picture itself, over black, or None), from its piece of a sheet of
    images, as images.txt has it ("name,sheet,left,top,right,bottom")."""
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
        if name not in pieces:
            return None
        sheet, box = pieces[name]
        try:
            from PIL import Image
            if sheet not in sheets:
                sheets[sheet] = Image.open(os.path.join(folder, sheet)).convert("RGBA")
            piece = sheets[sheet].crop(box)
            flat = Image.new("RGBA", piece.size, (0, 0, 0, 255))
            flat.alpha_composite(piece)
            return flat.convert("RGB")
        except (OSError, ValueError, ImportError):
            return None

    def words(name):
        image = picture(name) if read else None
        if image is None:
            return ""
        try:
            return read(image.resize((image.width * 2, image.height * 2))).strip()
        except (OSError, ValueError):
            return ""
    return words, picture


def _own_image(o):
    """A Warner menu button's image, as it looks selected, where it has one ("images=nor,sel,sel"; HP6's "image=")."""
    names = (o.get("images") or o.get("image") or "").split(",")
    return names[1] if len(names) > 1 else names[0]


_PLAY_EC = re.compile(r"ecController\.playEC,(\w+),(\d+)$")     # (Enter plays a clip: its state, its playlist)


def _wb_pressed(props, own, words, leave=lambda name: False):
    """The buttons of Warner's newer form whose Enter plays a clip ("onEnterPressed=ecController.playEC,ec,201":
    HP7 part 1's featurettes, Arrow's extras), each playlist once: [{"object", "playlist" ("00201.mpls"), "read":
    its art's words, "under": the words of the button opening its page, "button": its image's name}]. own(state):
    whether a clip of that state counts (a box set's discs share one menu: each its own); leave(object): not
    listed."""
    opens = {}                      # (the page each button opens: "menuController.activateMenu,focus_Menu")
    for o in props.values():
        m = re.match(r"menuController\.activateMenu,(\w+)$", o.get("onEnterPressed") or "")
        if m:
            opens[m.group(1)] = o
    pages = {}                      # (each object's page: the nearest that lists it among its children)
    for page, o in props.items():
        pending, seen = [x for x in (o.get("children") or "").split(",") if x], set()
        while pending:
            child = pending.pop()
            if child not in seen:
                seen.add(child)
                pages.setdefault(child, page)
                pending.extend(x for x in (props.get(child, {}).get("children") or "").split(",") if x)

    def opener(name):
        at, hops = pages.get(name), 0
        while at and hops < 8:
            if at in opens:
                return opens[at]
            at, hops = pages.get(at), hops + 1
        return None
    out, listed = [], set()
    for name, o in props.items():
        m = _PLAY_EC.match(o.get("onEnterPressed") or "")
        if not m or not own(m.group(1)) or leave(name) or int(m.group(2)) in listed:
            continue
        listed.add(int(m.group(2)))
        by = opener(name)
        out.append({"object": name, "playlist": "%05d.mpls" % int(m.group(2)), "read": words(_own_image(o)),
                    "under": words(_own_image(by)) if by else "", "button": _own_image(o) or None})
    return out


WB_TICKS = 1e9          # a Warner menu file's running times, in these a second ("206000000000": 206 s)


def wb_film(root, read=None, crops=None):
    """A film disc's titles as Warner's BD-J framework's plain text files have them: (entries, texts), the shape of
    menu_project() and menu_texts(), for project_labels. The film is states.prop's main movie ("main_movie.
    streamIds=100", Half-Blood Prince's; "playlistIds=100", Deathly Hallows part 1's: FPL_MainFeature). Each special
    feature a button that plays a clip, in either of the framework's forms, as the file has it:
    - its helper a SpecialFeatureClipButton, "millennium.videoStream=200,206000000000" (Half-Blood Prince's), named
      "SF_The_Millennium_Bridge" from its name there;
    - its Enter playing it, "button_lastdays.onEnterPressed=ecController.playEC,ec,201" (Deathly Hallows part 1's,
      as Arrow's extras), named from its object ("SF_Lastdays"), with the words of the button opening its page
      (under: "FOCUS POINTS").
    texts: its button's art as read (a picture to its words) reads it ("The Millennium Bridge"; none without
    read). ([], {}) for another kind of disc. crops: a dict given, each named extra's button picture put in it
    ({"00201.mpls": the picture})."""
    from . import menus
    folder, shared = _wb_folders(root)
    if not folder:
        return [], {}
    try:
        props = _props(os.path.join(folder, "menu_base.prop"))
        states = _props(os.path.join(shared, "states.prop")) if shared else {}
    except OSError:
        return [], {}
    words, picture = _sheet_reader(folder, read)
    main = states.get("main_movie") or {}
    # (the film's playlists under whichever "...Ids" its file uses: Half-Blood Prince's streamIds, Deathly Hallows
    # part 1's playlistIds; the main movie's own, never another state's -- warnings and the menu's loop have theirs)
    ids = next((v for k, v in main.items() if k.endswith("Ids") and re.match(r"\d", v or "")), "")
    m = re.match(r"(\d+)", ids)
    if not m:
        return [], {}
    # (no running time given -- Deathly Hallows part 1's has none -- none to doubt it by, not 0 s)
    film = {"num": int(m.group(1)),
            "seconds": float(main["duration"]) / WB_TICKS if (main.get("duration") or "").isdigit() else None}
    titles, seen = [], {film["num"]}
    pic = lambda name: picture(name) if (crops is not None and name) else None
    for o in props.values():
        v = re.match(r"(\d+),(\d+)$", o.get("videoStream") or "")
        if not v or not (o.get("class") or "").startswith("com.wb.bdj.menu.SpecialFeatureClipButtonHelper"):
            continue
        num = int(v.group(1))
        if num in seen:
            continue
        seen.add(num)
        # ("DirectorDavidYatesReturns" -> SF_Director_David_Yates_Returns: nice() makes it words)
        parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", o.get("name") or "")
        titles.append({"num": num, "kind": "extra", "name": "SF_" + "_".join(parts), "seconds": int(v.group(2)) / WB_TICKS,
                       "words": words(_own_image(o)), "picture": pic(_own_image(o)), "whole": False})
    for b in _wb_pressed(props, lambda state: True, words):
        num = int(b["playlist"][:5])
        if num in seen:
            continue
        seen.add(num)
        parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", re.sub(r"^button_?", "", b["object"], flags=re.I))
        # (as any menu's: "THE RETURN OF GRIPHOOK", The Return of Griphook)
        titles.append({"num": num, "kind": "extra", "name": "SF_" + "_".join(p.capitalize() for p in parts),
                       "words": b["read"], "picture": pic(b["button"]), "under": b["under"], "whole": False})
    clips, length = playlist_readers(root)
    return model_entries({"film": film, "titles": titles}, clips, crops=crops, length=length,
                         pieces=playlist_pieces(root))


# ---- a menu template kept in plain text files (Spider-Man's Blu-ray: streams.xml, template.xml and
# dictionary.txt in a JAR folder), found by its files' shape, not by whose it is ----

def _cp1252(err):
    """A stray Windows-1252 byte in a UTF-8 file, as that ("SPIDER-MAN\\x99": its ™)."""
    return err.object[err.start:err.end].decode("cp1252", "replace"), err.end


codecs.register_error("disc_detective_cp1252", _cp1252)


def _plain_text(path):
    with open(path, "rb") as fh:
        b = fh.read()
    text = b.decode("utf-8", "disc_detective_cp1252").lstrip("﻿")
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)     # (what's commented out isn't on the disc's menus)


TEMPLATE_FILES = ("streams.xml", "template.xml", "dictionary.txt")


def _template_folder(root):
    """The JAR folder of a menu template in plain text files, or None: a streams.xml whose <added-value>
    names its videos' playlists ("<behind_3>00308</behind_3>"), a template.xml whose pages list their
    buttons' texts and what each does (<button-text>, <button>), and a dictionary.txt of each text by its
    key, a column per language (tab-separated)."""
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        folders = [os.path.join(jar, f) for f in sorted(os.listdir(jar))]
    except OSError:
        return None
    for f in folders:
        if not all(os.path.isfile(os.path.join(f, n)) for n in TEMPLATE_FILES):
            continue
        try:
            streams, template = (_plain_text(os.path.join(f, n)) for n in TEMPLATE_FILES[:2])
            with open(os.path.join(f, "dictionary.txt"), "rb") as fh:
                head = fh.readline()
        except OSError:
            continue
        if (re.search(r"<added-value>\s*<(\w+)>\s*\d{5}\s*</\1>", streams) and "<button-text>" in template
                and head.count(b"\t") >= 1):
            return f
    return None


def _dictionary(path):
    """dictionary.txt: {key: its English text} (the column headed eng, else the first after the keys)."""
    import csv
    import io
    rows = list(csv.reader(io.StringIO(_plain_text(path)), delimiter="\t"))
    if not rows:
        return {}
    head = [h.strip().lower() for h in rows[0]]
    col = next((i for i, h in enumerate(head) if i and h in ("eng", "en", "english")), 1)
    return {r[0].strip(): " ".join(r[col].split()) for r in rows[1:] if len(r) > col and r[0].strip() and r[col].strip()}


def _children(block):
    """A template block's elements without attributes (a language's own lists, menu-language="jpn", left
    out): [(tag, inside)], in order."""
    return re.findall(r"<(\w+)>(.*?)</\1>", block, re.S)


def template_film(root):
    """A film disc's titles as a menu template's plain text files have them (Spider-Man's Blu-ray): (entries,
    texts), the shape of menu_project() and menu_texts(), for project_labels. streams.xml names each video's
    playlist (<feature>, and <added-value>: "<behind_3>00308</behind_3>"); template.xml each page's buttons,
    their texts' keys (<button-text>) and, in the same order, what each does (<button>: "#behind_3" plays that
    video, "AV_2" opens the page of that name under <menus>); dictionary.txt each key's words ("SPIDER
    WRANGLER"). Each entry carries the words of the button that opens its page ("under": "Behind the Scenes
    of Spider-Man"); no running time (seconds None). ([], {}) for another kind of disc."""
    from . import menus
    folder = _template_folder(root)
    if not folder:
        return [], {}
    try:
        streams, template = (_plain_text(os.path.join(folder, n)) for n in TEMPLATE_FILES[:2])
        words = _dictionary(os.path.join(folder, "dictionary.txt"))
    except (OSError, UnicodeError):
        return [], {}
    added = re.search(r"<added-value>(.*?)</added-value>", streams, re.S)
    videos = {k: "%05d.mpls" % int(v) for k, v in re.findall(r"<(\w+)>\s*(\d{5})\s*</\1>", added.group(1))} if added else {}
    feature = re.search(r"<feature>\s*(\d{5})\s*</feature>", streams)
    if not feature:
        return [], {}
    titles, seen = [], {"%05d.mpls" % int(feature.group(1))}

    def walk(block, under, depth=0):
        subs = re.search(r"<menus>(.*)</menus>", block, re.S)
        own = block[:subs.start()] + block[subs.end():] if subs else block
        pages = dict(_children(subs.group(1))) if subs else {}
        keys = re.search(r"<button-text>([^<]*)</button-text>", own)
        does = re.search(r"<button>([^<]*)</button>", own)
        if not (keys and does):
            return
        for key, act in zip(keys.group(1).split(","), does.group(1).split(",")):
            key, act = key.strip(), act.strip()
            said = menus.nice_name(words.get(key) or "")
            if act.startswith("#") and act[1:] in videos and said and videos[act[1:]] not in seen:
                pl = videos[act[1:]]
                seen.add(pl)
                play_all = bool(re.fullmatch(r"play\s*all", said, re.I))
                titles.append({"num": int(pl[:5]), "kind": "extra", "words": said, "under": under, "whole": play_all,
                               "text_whole": True, "name": ("SF_Play_All_" if play_all else "SF_") + act[1:]})
            elif act in pages and depth < 6:
                walk(pages[act], said or under, depth + 1)
    for _tag, block in _children(re.sub(r"^\s*<\?xml[^>]*\?>", "", template.strip())):
        for _tag, page in _children(block) or [(None, block)]:
            if "<button-text>" in page:
                walk(page, "")
    clips, length = playlist_readers(root)
    return model_entries({"film": {"num": int(feature.group(1))}, "titles": titles}, clips, length=length,
                         pieces=playlist_pieces(root))


_STREAM_NAMED_RE = re.compile(r"<(\w+)>\s*(\d{5})\s*</\1>[ \t]*<!--(.*?)-->")


def _streams_files(root):
    """Each streams.xml under BDMV/JAR, its text with what's commented out left out but the authors' notes on a
    line's end kept ("<DS_1>00008</DS_1><!-- Lock Hair -->"): [(its path under JAR, text)]."""
    jar = os.path.join(root, "BDMV", "JAR")
    out = []
    for rel in content_files(root):
        if rel.rsplit("/", 1)[-1].lower() != "streams.xml":
            continue
        try:
            with open(os.path.join(jar, rel), "rb") as fh:
                text = fh.read().decode("utf-8", "disc_detective_cp1252").lstrip("﻿")
        except OSError:
            continue
        # (a comment holding a tag is something switched off -- "<!-- <start>00100</start> -->" -- not a note)
        out.append((rel, re.sub(r"<!--(?:(?!-->).)*<(?:(?!-->).)*-->", "", text, flags=re.S)))
    return out


def streams_film(root):
    """A film disc's titles as a menu template's streams.xml alone has them (Enchanted's Blu-ray: no template.xml
    or dictionary.txt to give its buttons' words): (entries, texts), the shape of menu_project() and menu_texts(),
    for project_labels. <feature> is the film; each video under <added-value> its playlist and, beside it, its
    authors' note of what it is ("<DS_1>00008</DS_1><!-- Lock Hair -->"): not its button's words, but what the
    disc's makers call it, its name here. A note "Play All" makes it the menus' Play All. Only videos with a note;
    no running time (seconds None). ([], {}) for another kind of disc, or one whose notes say nothing."""
    from . import menus
    titles, seen = [], set()
    feature = None
    for _rel, text in _streams_files(root):
        added = re.search(r"<added-value>(.*?)</added-value>", text, re.S)
        named = _STREAM_NAMED_RE.findall(added.group(1)) if added else []
        if not named:
            continue
        m = re.search(r"<feature>\s*(\d{5})\s*</feature>", text)
        if m and not feature:
            feature = int(m.group(1))
        for code, num, note in named:
            said = menus.nice_name(" ".join(note.split()))
            if int(num) in seen or not said or int(num) == feature:
                continue
            seen.add(int(num))
            play_all = bool(re.fullmatch(r"play\s*all", said, re.I))
            # (its authors' note its name: not its button's words, "named")
            titles.append({"num": int(num), "kind": "extra", "words": said, "named": said, "whole": play_all,
                           "text_whole": True, "name": ("SF_Play_All_" if play_all else "SF_") + code})
    if not titles:
        return [], {}
    clips, length = playlist_readers(root)
    return model_entries({"film": {"num": feature} if feature else None, "titles": titles}, clips, length=length,
                         pieces=playlist_pieces(root))


# ---- a table of the disc's playlists, each by name and role, in plain text (Toy Story 3's Blu-ray: Playlist.prp,
# "Playlist.7 = FEATURE_ENG 800 feature true 0 0 0"), with its menus' pages listing their buttons' pictures
# (Menus.prp) and where each sits on the picture sheets (Regions.prp), a folder per menu language ----

_TABLE_ROW_RE = re.compile(r"^\s*Playlist\.\d+\s*=\s*(\S+)\s+(\d{1,5})\s+(\w+)\s+(?:true|false)\s+(-?\d+)", re.M | re.I)
_RUNTIME_RE = re.compile(r"\b(\d{1,2}):([0-5]\d)\s*$")
TABLE_FIT = 5.0          # seconds: a runtime on a button this near its playlist's length is its (or 2% of it)
_NAME_NOISE = {"text", "pos", "title", "the", "and", "of", "pu", "bpu", "eng", "en", "n", "s", "a"}


def _prp(path):
    """A .prp file's "key = value" lines: {key: value} ("#" a comment)."""
    out = {}
    for line in _plain_text(path).splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _table_file(root):
    """The file under BDMV/JAR whose lines list the disc's playlists by name, number and role ("Playlist.7 =
    FEATURE_ENG 800 feature ..."): one naming a feature among at least three; or None."""
    jar = os.path.join(root, "BDMV", "JAR")
    for rel in content_files(root):
        path = os.path.join(jar, rel)
        try:
            rows = _TABLE_ROW_RE.findall(_plain_text(path))
        except OSError:
            continue
        if len(rows) >= 3 and any(r[2].lower() == CODE_FILM_ROLE for r in rows):
            return path
    return None


def _words_of(name):
    """A name's words, lower case: "BuzzMission" -> {"buzz", "mission"}; "buzz_logs_text" -> {"buzz", "logs"}."""
    parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name or "")
    return {p.lower() for p in parts} - _NAME_NOISE


def _table_links(root, menus_prp, names, lang, built=None):
    """Which row of the playlist table each page's button plays, as the menu's code says (Toy Story 3's): {button
    picture: row name}. Three steps of the code, found by their shape, its names scrambled:
    - a list switch whose cases name rows ("case 1: 'BuzzMission'"), or a row's name less its language number,
      the menu's added (case 0: "DayNight" + language: DayNight0 in English, DayNight3 in Dutch);
    - a relay calling that switch's method on its class, or one it extends ("jh.p(I)" calls "fi.b(I)", gu's own);
    - a page's button switch handing the relay an item ("case 1: 0, jh.p"), its class made with its page's name
      ("new hw('BonusMenu', ...)"), its buttons that page's in Menus.prp's order ("BonusMenu.2 = button 2
      bf_scroll01_title_pos": case 0). menus_prp: the language's Menus.prp text; names: the table's row names;
    lang: the menu's language number; built: a set given, each row name the code builds from its language number
    put in it ("DayNight0"). {} where the code says nothing so."""
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
        calls, parents = [], {}
        for f in jars:
            calls += bdjclass.jar_methods(os.path.join(jar, f), calls=True)
            parents.update(bdjclass.jar_parents(os.path.join(jar, f)))
    except (OSError, ValueError, struct.error, IndexError):
        return {}
    names = set(names)

    def row(text):
        """The row a string names: itself, or with the menu's language number after it; else None."""
        if text in names:
            return text
        if text + str(lang) in names:
            if built is not None:
                built.add(text + str(lang))
            return text + str(lang)
        return None

    def cases(seq):
        out, case = {}, None
        for x in seq:
            if x[0] == "case":
                case = x[1]
                out.setdefault(case, [])
            elif case is not None:
                out[case].append(x)
        return out
    bodies = {"%s.%s" % (_class_name(cls), meth): seq for cls, meth, seq in calls}

    def says(ops):
        """The row a case's own strings name, else one a method it calls names (Day & Night's case 0, "gr.b": its
        "DayNight" + language there)."""
        own = next((row(v) for k, v in ops if k == "str" and row(v)), None)
        return own or next((row(v) for k, c in ops if k == "call" and c in bodies
                            for kk, v in bodies[c] if kk == "str" and row(v)), None)
    lists = {}                                          # ("gu", "b(I)V") -> {item: row name}
    for cls, meth, seq in calls:
        named = {c: says(ops) for c, ops in cases(seq).items()}
        named = {c: n for c, n in named.items() if n and isinstance(c, int)}
        if len(named) >= 2:
            lists[(_class_name(cls), meth)] = named

    def ancestry(c):
        out = []
        while c and c not in out:
            out.append(c)
            c = parents.get(c)
        return out
    relays = {}                                         # "jh.p(I)V" -> the list it reaches
    for cls, meth, seq in calls:
        for (lcls, lmeth), items in lists.items():
            if any(k == "call" and v.rsplit(".", 1)[0] in ancestry(lcls) and v.rsplit(".", 1)[1] == lmeth
                   for k, v in seq):
                relays["%s.%s" % (_class_name(cls), meth)] = items
    made = {}                                           # a class -> the page name it's made with
    for _cls, _meth, seq in calls:
        for k, (kind, v) in enumerate(seq):
            if kind == "new":
                end = next((j for j in range(k + 1, len(seq)) if seq[j][0] == "call" and seq[j][1].startswith(v + ".<init>(")), None)
                said = [w for kk, w in seq[k + 1:end] if kk == "str"] if end else []
                if said:
                    made.setdefault(v, said[0])
    out = {}
    for cls, _meth, seq in calls:
        page = made.get(_class_name(cls))
        if not page:
            continue
        plays = {}
        for c, ops in cases(seq).items():
            item = next((v for k, v in ops if k == "int"), None)
            relay = next((relays[v] for k, v in ops if k == "call" and v in relays), None)
            if isinstance(c, int) and relay is not None and item in relay:
                plays[c] = relay[item]
        if not plays:
            continue
        buttons = [m.group(2) for m in sorted(re.finditer(r"^\s*%s\.(\d+)\s*=\s*button\s+\d+\s+(\w+)" % re.escape(page),
                                                           menus_prp, re.M), key=lambda m: int(m.group(1)))]
        for c, name in plays.items():
            if 0 <= c < len(buttons):
                out.setdefault(buttons[c], name)
    return out


def _table_pictures(folder, lang, read, crops=None):
    """The menu's button pictures in its language's folder (folder/<lang>/: Menus.prp's "button 4 bonus_text",
    "Recc0 = day_and_night_text"; Regions.prp's "region16=day_and_night_text,1,739,138,303,54" on its sheet
    "image1=EnglishComposite1.png"), each as read: {picture name: its words ("" without read)}. crops: a dict given,
    each picture read put in it too ({picture name: the picture, over black})."""
    place = os.path.join(folder, str(lang))
    try:
        menus_prp = _plain_text(os.path.join(place, "Menus.prp"))
        regions = _prp(os.path.join(place, "Regions.prp"))
    except OSError:
        return {}
    names = []
    for m in re.finditer(r"=\s*(?:button|buttonPart)\s+\d+\s+(\w+)|^\s*Recc\d+\s*=\s*(\w+)", menus_prp, re.M):
        n = m.group(1) or m.group(2)
        if n not in names and n != "empty":
            names.append(n)
    boxes = {}
    for k, v in regions.items():
        parts = v.split(",")
        if k.startswith("region") and len(parts) == 6 and all(p.strip().lstrip("-").isdigit() for p in parts[1:]):
            boxes[parts[0].strip()] = [int(p) for p in parts[1:]]
    out, sheets = {}, {}
    for n in names:
        said = ""
        if read and n in boxes:
            sheet, x, y, w, h = boxes[n]
            if sheet not in sheets:
                try:
                    from PIL import Image
                    sheets[sheet] = Image.open(os.path.join(place, regions.get("image%d" % sheet, ""))).convert("RGBA")
                except (OSError, ValueError):
                    sheets[sheet] = None
            if sheets[sheet] is not None:
                from PIL import Image
                piece = sheets[sheet].crop((x, y, x + w, y + h))
                back = Image.new("RGBA", piece.size, (0, 0, 0, 255))
                back.alpha_composite(piece)
                if crops is not None:
                    crops[n] = back.convert("RGB")
                said = read(back.convert("RGB").resize((w * 2, h * 2))) or ""
        out[n] = said
    return out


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


def _layout_backing(piece):
    """What to set a see-through picture on to read it: black under light words, white under dark ones (Hocus
    Pocus's dark red) -- by its own drawn pixels' brightness."""
    alpha = piece.getchannel("A").point(lambda a: 255 if a > 128 else 0)
    shown = piece.convert("L").histogram(mask=alpha)
    count = sum(shown)
    bright = sum(i * n for i, n in enumerate(shown)) / count if count else 255
    return (255, 255, 255, 255) if bright < 96 else (0, 0, 0, 255)


def _layout_picture(sheet, key):
    """A button's picture as it stands (its key's normal state, "BF_btn_01_N", "NEXTPREVIEW_NS", else its key's own,
    else selected, "_S"), on black: or None."""
    from PIL import Image
    got = next((sheet[k] for k in (key + "_N", key + "_NS", key, key + "_S") if k in sheet), None)
    if not got:
        return None
    image, (x, y, w, h) = got
    piece = image.convert("RGBA").crop((x, y, x + w, y + h))
    back = Image.new("RGBA", piece.size, _layout_backing(piece))
    back.alpha_composite(piece)
    return back.convert("RGB")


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


def layout_film(root, read=None, crops=None):
    """A film disc's titles as its menu's XML files have them (_layout_sets: The Great Mouse Detective's), in the
    menu model's shape, made into entries (model_entries): (entries, texts); ([], {}) for another kind of disc. The
    film what a button resumes, or plays, film-long; each other title a button plays from its start an extra, named
    by its picture (read) under the words of the button opening its page ("Bonus Features"); in another language's
    menu, the same button's own playlist that title in that language. A playlist no button plays, its own pop-up's
    buttons ads ("Next Preview"), an ad reel; any other the menu's own (its logo, warnings, cards, its menu). The
    set read the one in the film's first language (its first audio stream), else its first."""
    from . import core
    sets = [s for s in _layout_sets(root) if s["layout"] is not None]
    if not sets:
        return [], {}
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
        return [], {}
    # (the film: what a button resumes, or a playlist that says it is resumable, the longest; film-long)
    def film_of(s):
        names = {name for _p, b, name in plays(s) if name and any(v == "resume" for v, _a in _actions(b.get("enter")))}
        names |= {n for n, (_num, a) in s["playlists"].items() if _layout_resumable(a) and
                  any(name == n for _p, _b, name in plays(s))}
        best = max(names, key=lambda n: length(s["playlists"][n][0]), default=None)
        return best if best and length(s["playlists"][best][0]) >= core.FEATURE_MIN else None
    menus_sets = [s for s in menus_sets if film_of(s)]
    if not menus_sets:
        return [], {}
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


def table_film(root, read=None, crops=None):
    """A film disc's titles as a table of its playlists has them (Toy Story 3's Blu-ray: Playlist.prp): (entries,
    texts), the shape of menu_project() and menu_texts(), for project_labels. Each row a playlist's name, number,
    role and language: the film the "feature" in the menus' first language (Disc.prp's Menu.default; the others its
    dubs, the scan's); each "vam" (value-added material) of that language an extra, by its name, and the
    "SneakPeeks" line's ads; a name in a "BonusPlayAll" line whose playlist is only other extras' clips a Play
    All's piece. A button's
    picture (read: a picture to its words, its art read) names its extra: its runtime ("Toys! 6:37") as its
    playlist's long (TABLE_FIT), else a word of its picture's name in the playlist's ("buzz_logs_text",
    BuzzMission). No running time kept (seconds None): a button's can be off. ([], {}) for another kind of disc.
    crops: a dict given, each named extra's button picture put in it ({"00251.mpls": the picture})."""
    from . import core, menus
    path = _table_file(root)
    if not path:
        return [], {}
    folder = os.path.dirname(path)
    try:
        prp = _prp(path)
        text = _plain_text(path)
        disc = _prp(os.path.join(folder, "Disc.prp")) if os.path.isfile(os.path.join(folder, "Disc.prp")) else {}
    except (OSError, UnicodeError):
        return [], {}
    lang = int(disc["Menu.default"]) if (disc.get("Menu.default") or "").lstrip("-").isdigit() else 0
    rows = [(name, int(num), role.lower(), int(lg)) for name, num, role, lg in _TABLE_ROW_RE.findall(text)]
    ads = set((prp.get("SneakPeeks") or "").split())
    in_play_all = {n for k, v in prp.items() if re.match(r"\w*PlayAll\b", k, re.I) for n in v.split()}
    pl_dir = os.path.join(root, "BDMV", "PLAYLIST")

    def playlist(num):
        try:
            with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                return core.parse_mpls(fh.read())
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            return None
    film, versions, seen = None, [], set()
    feature = (next((r for r in rows if r[2] == CODE_FILM_ROLE and r[3] == lang), None) or
               next((r for r in rows if r[2] == CODE_FILM_ROLE), None))
    if feature:
        dubs = [r for r in rows if r[2] == CODE_FILM_ROLE and r[1] != feature[1]]
        names = menu_languages(root) if dubs else []
        film = dict({"num": feature[1]}, **({"spoken": names[feature[3]]} if 0 <= feature[3] < len(names) else {}))
        seen.add(feature[1])
        # (the film in the menu's other languages: each row's language number, in the menu's own list -- Toy Story
        # 3's "FEATURE_DUT 801 feature true 3": Dutch)
        for _name, num, _role, lg in dubs:
            if 0 <= lg < len(names):
                seen.add(num)
                versions.append({"num": num, "language": names[lg], "spoken": names[lg]})
    extras = [r for r in rows if r[2] in CODE_EXTRA_ROLES + CODE_AD_ROLES and r[3] == lang and r[1] not in seen]
    cut = {}
    pictures = _table_pictures(folder, lang, read, cut)
    # (each picture's words and runtime; a picture to the playlist its runtime is nearest, uniquely)
    timed, used = {}, set()
    for pic, said in pictures.items():
        lines = [ln.strip() for ln in said.splitlines() if ln.strip()] if "\n" in said else [said.strip()]
        m = _RUNTIME_RE.search(lines[-1]) if lines and lines[-1] else None
        if m:
            words = " ".join([*lines[:-1], lines[-1][:m.start()].strip()]).strip()
            timed[pic] = (int(m.group(1)) * 60 + int(m.group(2)), words)
    read_pl = {r[1]: playlist(r[1]) for r in extras}
    lengths = {n: (p or {}).get("duration") for n, p in read_pl.items()}
    clips = {n: [c for c, *_ in (p or {}).get("items") or []] for n, p in read_pl.items()}
    # (a Play All's piece: a name on a "...PlayAll" line whose playlist is only other extras' clips -- Toy Story 3's
    # AllBonusVPC, Buzz's and Toys!' back to back; DayNight0 beside it there its own)
    pieces = {r[1] for r in extras if r[0] in in_play_all and len(clips[r[1]]) > 1 and
              set(clips[r[1]]) <= {c for o in extras if o[1] != r[1] for c in clips[o[1]]}}
    named = {}
    # (what the menu's code says each button plays: its words the button's, its runtime off them -- the runtime a
    # check, not the link: a menu's timings can be far off; Toy Story 3's Bonus page, Day & Night, Buzz, Toys!)
    try:
        menus_prp = _plain_text(os.path.join(folder, str(lang), "Menus.prp"))
    except OSError:
        menus_prp = ""
    by_name, built, shown, copies = {r[0]: r for r in extras}, set(), {}, {}
    for pic, row_name in _table_links(root, menus_prp, [r[0] for r in rows], lang, built).items():
        r = by_name.get(row_name)
        if r and pic in pictures and r[1] not in pieces and r[0] not in ads and r[1] not in named:
            named[r[1]] = (timed[pic][1] if pic in timed else pictures[pic].strip(), pic)
            used.add(r[1])
            if pic in timed:
                shown[r[1]] = timed[pic][0]         # (its button's runtime: a check on the link, not the link)
            if row_name in built:
                # (its other languages' rows, the same name their language's number after it: its copies -- Day &
                # Night's DayNight3 and DayNight36, Dutch and Flemish, both 290)
                prefix = row_name[:-len(str(lang))]
                languages = menu_languages(root)
                theirs = {}
                for o_name, o_num, _role, o_lg in rows:
                    if o_lg != lang and o_num != r[1] and o_name == prefix + str(o_lg) and 0 <= o_lg < len(languages):
                        theirs.setdefault(o_num, []).append(languages[o_lg])
                copies[r[1]] = [{"num": n, "language": ", ".join(ls)} for n, ls in theirs.items()]
    for pic, (secs, words) in timed.items():
        if pic in {v[1] for v in named.values()}:
            continue
        near = [r for r in extras if lengths[r[1]] and r[1] not in pieces and abs(lengths[r[1]] - secs) <= max(TABLE_FIT, 0.02 * secs) and r[0] not in ads]
        near.sort(key=lambda r: abs(lengths[r[1]] - secs))
        if near and near[0][1] not in used and words:
            named[near[0][1]] = (words, pic)
            used.add(near[0][1])
    for r in extras:
        # (a Play All's piece named only by its runtime: a word alone, "bonus", is any heading's)
        if r[1] in named or r[0] in ads or r[1] in pieces:
            continue
        pic = next((p for p in pictures if p not in {v[1] for v in named.values()} and _words_of(p) & _words_of(r[0])), None)
        if pic:
            words = timed.get(pic, (None, pictures[pic].strip()))[1]
            named[r[1]] = (words or "", pic)
    titles = []
    for name, num, role, _lg in extras:
        if num in seen:
            continue
        seen.add(num)
        words, pic = named.get(num) or ("", None)
        if name in ads:
            titles.append({"num": num, "kind": "ad", "name": "SF_Sneak_Peeks_" + name})
            continue
        # (a Play All's piece its words kept, as any title's)
        titles.append({"num": num, "kind": "extra", "name": ("SF_Play_All_" if num in pieces else "SF_") + name,
                       "words": words, "whole": num in pieces, "text_whole": True,
                       "picture": cut.get(pic) if pic is not None else None,
                       **({"shown": shown[num]} if num in shown else {}),
                       **({"copies": copies[num]} if copies.get(num) else {})})
    clips_of, length = playlist_readers(root)
    return model_entries({"film": film, "versions": versions, "titles": titles}, clips_of, crops=crops, length=length,
                         pieces=playlist_pieces(root))


# ---- the same table of playlists by role, compiled into the menu's code (The Sorcerer's Apprentice's and Toy
# Story 2's Blu-rays: "15 250 'vam'" in a class's static setup, no names), read from its class files (bdjclass) ----

CODE_FILM_ROLE = "feature"        # (the disc's own word for its film, in its table: not our Role)
CODE_EXTRA_ROLES = ("vam",)         # (value-added material: the extras)
CODE_AD_ROLES = ("trailer",)        # (what its Sneak Peeks button plays: The Sorcerer's Apprentice's 275, 300)


def code_table(root, languages=None, audio=None):
    """The table of the disc's playlists by role in its menu's code, or []: [(playlist, role)] in the code's order,
    from the method with the most rows naming a "feature" among them -- each row its index, a playlist the disc
    has and a one-word role ("0 23 'topMenu'", "1 800 'feature'"). languages, a dict given: filled with each row's
    language where it names one ({playlist: "Hungarian"}: a field of the menu's language list, _language_list --
    Toy Story's six features, one per dub: "150 'feature' bu.a bk.a bp.a bp.b" -- English -- "36 'feature' bu.a
    bk.w bp.a bp.b"). audio, a dict given: filled with the audio stream the row's language plays in, its number
    in the playlist ({36: 5}: the row's audio set, _audio_sets, its entry in that language -- Toy Story's Dutch
    and Flemish both "nld" in the playlist, 4 and 6 by the menu's)."""
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
        have = {int(f[:5]) for f in os.listdir(os.path.join(root, "BDMV", "PLAYLIST"))
                if f.lower().endswith(".mpls") and f[:5].isdigit()}
    except OSError:
        return []
    best, best_seq, methods, numbered, said_roles = [], [], [], [], {}
    for f in jars:
        for cls, name, seq in bdjclass.jar_methods(os.path.join(jar, f)):
            if languages is not None and name == "<clinit>":
                methods.append((cls, name, seq))
            said_roles.update(_role_words(seq))
            rows = [(seq[k - 1][1], seq[k][1], k) for k in range(2, len(seq))
                    if seq[k][0] == "str" and seq[k - 1][0] == "int" and seq[k - 2][0] == "int"
                    and seq[k - 1][1] in have and re.fullmatch(r"[a-z][A-Za-z0-9]{1,30}", seq[k][1])]
            if len(rows) >= 3 and any(kind == CODE_FILM_ROLE for _, kind, _ in rows) and len(rows) > len(best):
                best, best_seq = rows, seq
            rows = _numbered_rows(seq, have)
            if len(rows) > len(numbered[0] if numbered else ()):
                numbered = [rows, seq]
    if not best and numbered:
        # (its roles numbers, not words: Finding Nemo's "2 800 1", "23 256 3" -- the words its code's own checks
        # say, the film's the one role all of whose playlists are a film's length)
        kinds = _number_roles(root, numbered[0], said_roles)
        rows = [(num, kinds[role], k) for num, role, k in numbered[0]]
        if any(kind == CODE_FILM_ROLE for _, kind, _ in rows):
            best, best_seq = rows, numbered[1]
    if languages is not None and best:
        names = dict(_language_list(methods)[1])
        ends = [k - 2 for _, _, k in best[1:]] + [len(best_seq)]
        sets = _audio_sets(best_seq, names)
        for (num, _kind, k), end in zip(best, ends):
            # (the row's own fields, up to the next row's index and playlist: one of them the language list's,
            # another its audio set)
            fields = [v for op, v in best_seq[k + 1:end] if op == "get"]
            said = next((names[v] for v in fields if v in names), None)
            if said:
                languages[num] = said
                stream = next((n for v in fields for n, lang in sets.get(v, ()) if lang == said), None)
                if audio is not None and stream:
                    audio[num] = stream
    return [(num, kind) for num, kind, _ in best]


CODE_ROWS_MIN = 3          # rows in a table of playlists by role, its roles numbers (_numbered_rows)
CODE_ROW_FIELDS = 12       # a row's own fields at most, before the next row (Finding Nemo's four)
_ROLE_SAID_RE = re.compile(r"There (?:is|are) no (.+?) (?:Playlists?|cards?|) ?specified")


def _numbered_rows(seq, have):
    """A table of playlists whose roles are numbers, as a method sets it up (code_table's; Finding Nemo's: "0 20 2
    bl.a be.a ...", "1 11 5 ...", "2 800 1 ..."): each row its index, one more than the last's from 0, a playlist
    the disc has (have) and its role, a number. [(playlist, role, where its role is)] -- the longest such run in
    seq, [] for none of CODE_ROWS_MIN rows."""
    best = []
    for start in range(len(seq) - 2):
        if seq[start] != ("int", 0):
            continue
        row = lambda j, i: j + 2 < len(seq) and seq[j] == ("int", i) and seq[j + 1][0] == seq[j + 2][0] == "int" \
            and seq[j + 1][1] in have and 0 <= seq[j + 2][1] < 256
        rows, k = [], start
        while k is not None and row(k, len(rows)):
            rows.append((seq[k + 1][1], seq[k + 2][1], k + 2))
            # (the next row a few of this one's own fields on: its language, its audio and subtitle sets)
            k = next((j for j in range(k + 3, min(len(seq), k + 3 + CODE_ROW_FIELDS)) if row(j, len(rows))), None)
        if len(rows) > len(best):
            best = rows
    return best if len(best) >= CODE_ROWS_MIN else []


def _role_words(seq):
    """The words a menu's code has for its playlists' roles where they're numbers: its check for each, the number
    then what it says when there's none -- Finding Nemo's "3 ... 'There are no Vam Playlists specified'": {3:
    "vam"}. {number: word, lower case, spaces gone}."""
    out = {}
    for k in range(2, len(seq)):
        if seq[k][0] == "str" and seq[k - 2][0] == "int":
            m = _ROLE_SAID_RE.fullmatch(str(seq[k][1]))
            if m:
                out.setdefault(seq[k - 2][1], re.sub(r"\W+", "", m.group(1)).lower())
    return out


def _number_roles(root, rows, said):
    """Each role number of a table (_numbered_rows') as a word: the code's own (said: _role_words'), else the film's
    (CODE_FILM_ROLE) for the one role none says all of whose playlists are a film's length and none a loop (a
    menu's background, hours of its few clips: Finding Nemo's top menu, 2), else "role<number>"."""
    from . import core
    pl_dir = os.path.join(root, "BDMV", "PLAYLIST")

    def film_long(num):
        try:
            with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                p = core.parse_mpls(fh.read())
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            return False
        counts = {}
        for c, *_ in p["items"]:
            counts[c] = counts.get(c, 0) + 1
        top = max(counts.values()) if counts else 0
        return (p.get("duration") or 0) >= core.FEATURE_MIN and not (top >= 4 and top * 2 >= len(p["items"]))
    roles = {}
    for num, role, _k in rows:
        roles.setdefault(role, []).append(num)
    films = [role for role, nums in roles.items() if role not in said and all(film_long(n) for n in nums)]
    return {role: said.get(role) or (CODE_FILM_ROLE if films == [role] else "role%d" % role) for role in roles}


def _audio_sets(seq, names):
    """The audio sets a menu's table keeps beside its rows ({field: [(stream number, language)]}), each a count,
    then per stream its index, its number in the playlist, its language (a field of the language list) and its
    coding ("org.bluray.ti.CodingType.DOLBY_AC3_AUDIO"), kept in a field: Toy Story's "bp.a", "0 1 English ...
    DTS_AUDIO", "1 2 English RNIB ... DOLBY_AC3_AUDIO", ... A set with any entry not audio isn't one (the
    subtitles' beside them)."""
    sets, start = {}, 0
    for k, (op, field) in enumerate(seq):
        if op != "put":
            continue
        part, start = seq[start:k], k + 1
        heads = [j for j in range(2, len(part)) if part[j][0] == "get" and part[j][1] in names
                 and part[j - 1][0] == "int" and part[j - 2][0] == "int"]
        if not heads:
            continue
        ends = heads[1:] + [len(part)]
        entries = []
        for j, end in zip(heads, ends):
            if not any(o == "get" and "CodingType" in str(v) and str(v).endswith("AUDIO") for o, v in part[j:end]):
                entries = []
                break
            entries.append((part[j - 1][1], names[part[j][1]]))
        if entries:
            sets[field] = entries
    return sets


LANGUAGE_LIST_MIN = 20      # names in a menu's language list ("English", "French", "Spanish", "Dutch", ...)


def _language_list(methods):
    """The menu's list of languages, as its code keeps it (methods: bdjclass's): the static initializer keeping the
    most names in fields one after another ("'English' -> bk.a", "'French' -> bk.b", ...: Disney's framework's, 50
    or more, its order the language numbers its text tables give -- Toy Story 3's "FEATURE_DUT 801 feature true 3":
    Dutch, the fourth). ([names], [(field, name)]), ([], []) for none of LANGUAGE_LIST_MIN or more names."""
    best = []
    for cls, name, seq in methods:
        if name != "<clinit>":
            continue
        kept = [(seq[k][1], seq[k - 1][1]) for k in range(1, len(seq))
                if seq[k][0] == "put" and seq[k - 1][0] == "str" and re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][A-Za-z]*)*", seq[k - 1][1])]
        if len(kept) > len(best):
            best = kept
    return ([n for _, n in best], best) if len(best) >= LANGUAGE_LIST_MIN else ([], [])


def menu_languages(root):
    """The menu's language list (_language_list), from its .jar files: [names], index = language number."""
    import zipfile
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
        methods = [m for f in jars for m in bdjclass.jar_methods(os.path.join(jar, f)) if m[1] == "<clinit>"]
    except (OSError, zipfile.BadZipFile):
        return []
    return _language_list(methods)[0]


CODE_TIME_FIT = 0.12       # of a runtime (or 3 s): a button's runtime this near its playlist's length is its


def _code_sheets(methods):
    """The menu's button pictures where the code places them on its picture sheets, its English ones (a class
    naming "GBR_ENComposite1.png" ... and, in its biggest method, each picture's name and box, then the field it is
    kept in: "'tb_outtakes_n' 1161 670 186 24 -> hk.bz", the sheets one after another, each starting again at 0 0):
    ({name: (sheet file, x, y, w, h)}, {field: name})."""
    sets = {}
    for cls, _name, seq in methods:
        files = [v for k, v in seq if k == "str" and re.search(r"Composite\d*\.png$", v, re.I)]
        if len(files) >= 1:
            sets.setdefault(cls, [])
            sets[cls] += [f for f in files if f not in sets[cls]]
    english = [c for c, fs in sets.items() if any(re.search(r"(?i)(^|_)(en|eng|english)(_|composite)", f) for f in fs)]
    if not english:
        return {}, {}
    cls = english[0]
    files = sets[cls]
    best = []
    for c, _name, seq in methods:
        if c != cls:
            continue
        groups = [(seq[i][1], [seq[i + j][1] for j in range(1, 5)],
                   seq[i + 5][1] if i + 5 < len(seq) and seq[i + 5][0] == "put" else None)
                  for i in range(len(seq) - 4)
                  if seq[i][0] == "str" and all(seq[i + j][0] == "int" for j in range(1, 5)) and re.fullmatch(r"\w+", seq[i][1])]
        if len(groups) > len(best):
            best = groups
    out, fields, sheet, placed = {}, {}, 0, False
    for name, (x, y, w, h), field in best:
        if (x, y) == (0, 0) and placed and w > 0:
            sheet += 1
        if w <= 0 or h <= 0:
            continue
        placed = True
        if sheet < len(files):
            out.setdefault(name, (files[sheet], x, y, w, h))
            if field:
                fields.setdefault(field, name)
    for c, _name, seq in methods:                       # (a picture kept in a second field too: "hk.eI = hk.dZ")
        if c == cls:
            for (k0, a), (k1, b) in zip(seq, seq[1:]):
                if k0 == "get" and k1 == "put" and a in fields:
                    fields.setdefault(b, fields[a])
    return out, fields


def _code_pages(methods, fields):
    """Each menu page's buttons, top to bottom as its class sets them up, by the picture field each shows: "9 0 0
    hk.bJ 893 253 1" (nine buttons, the first hk.bJ's), "1 0 hk.df 846 334 1", ... (on a page of columns each
    button's column second: The Sorcerer's Apprentice's "2 1 gp.O 476 737 2") -> [(its class, [picture name,
    ...], {button: its panel's picture})], pages of two buttons or more, some of whose pictures are known (fields:
    _code_sheets'); one not, None (Toy Story 2's Design page, one of its 34 another class's). A button's panel: a
    picture the page shows beside it, set up after them by its place ("0 gn.a gp.X 945 606 6": The Sorcerer's
    Apprentice's, "Runtime: 12:51" and what it is)."""
    pages = []
    for cls, _name, seq in methods:
        seq = [x for x in seq if x[0] != "str"]
        for start in range(len(seq) - 6):
            if seq[start][0] != "int" or not 2 <= seq[start][1] <= 99 or seq[start + 1:start + 3] != [("int", 0), ("int", 0)]:
                continue
            n, rows, j = seq[start][1], [], start + 3
            for k in range(n):
                # (each after the first its place and its column: "1 0", or on a page of columns "2 1", "3 1")
                head = [] if k == 0 else [("int", k), seq[j + 1] if j + 1 < len(seq) and seq[j + 1][0] == "int"
                                          and 0 <= seq[j + 1][1] < n else None]
                at = seq[j:j + len(head) + 4]
                if len(at) < len(head) + 4 or at[:len(head)] != head or at[len(head)][0] != "get" or \
                        at[len(head) + 1][0] != "int" or at[len(head) + 2][0] != "int":
                    break
                rows.append(fields.get(at[len(head)][1]))
                j += len(head) + 4
            if len(rows) == n and any(rows):
                panels, shown = {}, {f for f, name in fields.items() if name in rows}
                for t in range(j, len(seq) - 3):
                    if seq[t][0] == "get" and seq[t][1] in fields and seq[t][1] not in shown and \
                            seq[t + 1][0] == seq[t + 2][0] == "int":
                        before = [x for x in seq[max(j, t - 2):t] if x[0] == "int"]
                        if before and 0 <= before[-1][1] < n:
                            panels.setdefault(before[-1][1], fields[seq[t][1]])
                pages.append((_class_name(cls), rows, panels))
                break
    known = {cls for cls, _rows, _panels in pages}
    return pages + [p for p in _state_pages(methods, fields) if p[0] not in known]


def _state_pages(methods, fields):
    """Menu pages that set up each button as its pictures by state, then how many buttons there are: Finding Nemo's
    Bonus Features, "3 0 hf.o 1 hf.p 2 hf.n" (three states: en_bf_knick_nor, _sel, _act), "3 0 hf.an ...", ...
    then "9" and their places -> [(its class, [each button's first picture, its normal one], {})], as
    _code_pages', pages of two buttons or more, some of whose pictures are known (fields: _code_sheets')."""
    pages = []
    for cls, _name, seq in methods:
        seq = [x for x in seq if x[0] != "str"]

        def group(j):
            """The button set up at j: (its first picture's field, where the next starts), or None."""
            if j >= len(seq) or seq[j][0] != "int" or not 2 <= seq[j][1] <= 4:
                return None
            states = seq[j][1]
            at = seq[j + 1:j + 1 + 2 * states]
            if len(at) < 2 * states or any(at[2 * s] != ("int", s) or at[2 * s + 1][0] != "get" for s in range(states)):
                return None
            return at[1][1], j + 1 + 2 * states
        best, j = [], 0
        while j < len(seq):
            rows, k = [], j
            while group(k):
                field, k = group(k)
                rows.append(fields.get(field))
            if len(rows) >= 2 and k < len(seq) and seq[k] == ("int", len(rows)) and any(rows) and len(rows) > len(best):
                best = rows
            j = k if rows else j + 1
        if best:
            pages.append((_class_name(cls), best, {}))
    return pages


def _language_lists(methods, names, have, lone=()):
    """Methods returning a list of playlists for each of the menu's languages (Finding Nemo's Sneak Peeks: "be.aa
    ... 5 0 278 1 267 2 268 3 261 4 270" -- Canadian French's -- "be.X ... 5 0 279 ...", then "7 0 277 1 267 ...",
    the one for any other language): [(its class, its name, {language, None for the rest: [playlist, ...]})].
    names: the language list's fields (_language_list's), have: the disc's playlists. Each list how many, then
    each its place and playlist. Or one list for every language, when it's two or more of lone's (the table's
    extras), no other: Robin Hood's Sneak Peeks, "7 0 260 1 261 ... 6 266" ({None: [...]})."""
    out = []
    for cls, name, seq in methods:
        lists, lang, i = {}, None, 0
        while i < len(seq):
            kind, v = seq[i]
            if kind == "get" and v in names:
                lang = names[v]
            elif kind == "int" and 1 <= v <= 99:
                at = seq[i + 1:i + 1 + 2 * v]
                if len(at) == 2 * v and all(at[2 * j] == ("int", j) and at[2 * j + 1][0] == "int" and
                                            at[2 * j + 1][1] in have for j in range(v)):
                    lists.setdefault(lang, [at[2 * j + 1][1] for j in range(v)])
                    lang, i = None, i + 1 + 2 * v
                    continue
            i += 1
        if len(lists) >= 2 and any(lang for lang in lists) or \
                list(lists) == [None] and len(lists[None]) >= 2 and set(lists[None]) <= set(lone):
            out.append((_class_name(cls), name, lists))
    return out


def _code_played_lists(methods, parents, controllers, lists):
    """Which button plays which language list (_language_lists'), as the code says: a case of a page's class's
    button switch calling the list's method, or a method that does (Finding Nemo's main menu: "case 4: ga.ar()",
    ga.ar calling "ga.e(...)", the disc's class's e, ga a class it extends) -> {(page class, button's place): the
    lists}. methods: bdjclass's, calls kept."""
    def chain(c):
        out = []
        while c and c not in out:
            out.append(c)
            c = parents.get(c)
        return out
    owners = {}                                         # ((class, method): the lists, by each class it extends)
    for cls, name, found in lists:
        for c in chain(cls):
            owners.setdefault((c, name), found)
    calls = {}
    for cls, name, seq in methods:
        calls[(_class_name(cls), name)] = [v for k, v in seq if k == "call"]

    def target(v):
        head = v.split("(")[0]
        return head.rsplit(".", 1)[0].replace("/", "."), v[len(head.rsplit(".", 1)[0]) + 1:]

    def reach(v, depth):
        key = target(v)
        if key in owners:
            return owners[key]
        if depth:
            for w in calls.get(key, ()):
                got = reach(w, depth - 1)
                if got:
                    return got
        return None
    out = {}
    for cls, _name, seq in methods:
        own = _class_name(cls)
        if own not in controllers:
            continue
        case = None
        for kind, v in seq:
            if kind == "case":
                case = v
            elif kind == "call" and isinstance(case, int) and (controllers[own], case) not in out:
                got = reach(v, 1)
                if got:
                    out[(controllers[own], case)] = got
    return out


def _code_switches(methods, playlists, length=None):
    """Each button switch that plays a playlist for a button (Finding Nemo's Bonus Features: "case 0: 254 ga.n",
    "case 1: 256 ...", "case 2:" its Cine-Explore, none): [(its class, {button's place: playlist}, {playlist: its
    copies})], two or more buttons playing one of playlists each, or one and another playing none of them. A case
    playing one of several as long as each other (length: a playlist's running time, by its number), by the menu's
    language, plays the first, the rest its copies -- Aladdin's Sing-Along, "730 if English, else 731"; its Song
    Selection, each song's case its English and French-Spanish playlists. methods: bdjclass's, its calls kept."""
    out = []
    for cls, _name, seq in methods:
        cases, case = {}, None
        for kind, v in seq:
            if kind == "case":
                case = v
                cases.setdefault(case, [])
            elif case is not None and kind == "int" and v in playlists and v not in cases[case]:
                cases[case].append(v)
        plays, copies = {}, {}
        for c, nums in cases.items():
            if not isinstance(c, int) or not nums:
                continue
            if len(nums) == 1:
                plays[c] = nums[0]
            elif length is not None and all(length(n) and abs(length(n) - length(nums[0])) <= 1.0 for n in nums):
                plays[c], copies[nums[0]] = nums[0], nums[1:]
        if len(plays) >= 2 or (plays and copies and len(cases) >= 2):
            out.append((_class_name(cls), plays, copies))
    return out


def _class_name(entry):
    """A .jar entry's class, dotted as the code names it: "disneyFramework/startup/X.class" -> "...startup.X"."""
    return entry[:-len(".class")].replace("/", ".") if entry.endswith(".class") else entry


def _code_controllers(methods, parents, pages):
    """What drives each menu page, as the code says: ({class: the page it's made with}, {field: the class kept
    in it}). A class made (new jn) with a page got from a method (gj.d) whose own class, or one extending it (dj),
    makes nothing but that page (dj.d: new ir) is that page's -- Toy Story 2's "ex.d = new jn(..., gj.d(), 2)", its
    Bonus Features page; or made by such a method given the page ("ex.p = gj.c(..., gj.i(), 5)", gn.c making its
    Sneak Peeks list, a name the main menu's maker shares; Toy Story's "aa.b = ji.c(aa.a, 5)", dd.c making its gi).
    Each kept in the field it's put in next."""
    makes, made_by = {}, {}                             # (class, method) -> the page, or the other class, it makes
    init = lambda v, cls: v.startswith(cls + ".<init>(")
    for cls, name, seq in methods:
        # (nothing but the one class made, its arguments got by calls: Toy Story's "new gi; ji.o(); gi.<init>")
        if len(seq) >= 2 and seq[0][0] == "new" and seq[-1][0] == "call" and init(seq[-1][1], seq[0][1]) and \
                all(k == "call" and not init(v, seq[0][1]) for k, v in seq[1:-1]):
            (makes if seq[0][1] in pages else made_by)[(_class_name(cls), name)] = seq[0][1]

    def chain(c):
        out = []
        while c and c not in out:
            out.append(c)
            c = parents.get(c)
        return out
    under, made_under = {}, {}                          # (class, method) -> made by it or an extension's
    for src, dst in ((makes, under), (made_by, made_under)):
        for (cls, name), made in src.items():
            for c in chain(cls):
                dst.setdefault((c, name), set()).add(made)
    links, fields = {}, {}
    for _cls, _name, seq in methods:
        making = []                                     # (class being made, the pages its making got)
        got_here = set()                                # (the pages got since the last value kept)
        last = None                                     # (the class just made, to be kept)
        for kind, v in seq:
            if kind == "put":
                if last:
                    fields.setdefault(v, last)
                got_here, last = set(), None
            elif kind == "new":
                making.append((v, set()))
            elif kind == "call" and making and init(v, making[-1][0]):
                cls, got = making.pop()
                if len(got) == 1:
                    links.setdefault(cls, set()).update(got)
                last = cls
            elif kind == "call" and "." in v.split("(")[0]:
                key = (v.split("(")[0].rsplit(".", 1)[0], v[len(v.split("(")[0].rsplit(".", 1)[0]) + 1:])
                if len(got_here) == 1:
                    for made in made_under.get(key, ()):
                        links.setdefault(made, set()).update(got_here)
                if len(made_under.get(key, ())) == 1:
                    last = next(iter(made_under[key]))
                if made_under.get(key):
                    # (its page used: the next maker's the one got after it -- Finding Nemo's "dp.a(); dp.e(...,
                    # page, -1); dp.b(); dp.c(..., page, 1)", one after another, nothing kept between)
                    got_here = set()
                pages_got = under.get(key, set())
                got_here |= pages_got
                if making:
                    making[-1][1].update(pages_got)
    return {cls: next(iter(got)) for cls, got in links.items() if len(got) == 1}, fields


def _code_openers(methods, controllers, fields):
    """Which button opens which page, as the code says: each case of a page's class's button switch that hands on
    one other page's class (Toy Story 2's main menu: "case 5: ... ex.p", its Sneak Peeks) -> {page class: (its
    opener's page class, the button's place on that page)}."""
    out = {}
    for cls, _name, seq in methods:
        own = _class_name(cls)
        if own not in controllers:
            continue
        case, got = None, {}
        for kind, v in seq + [("case", None)]:
            if kind == "case":
                if case is not None and len(set(got.get(case, ()))) == 1:
                    child = got[case][0]
                    if controllers.get(child) and child != own:
                        out.setdefault(controllers[child], (controllers[own], case))
                case = v
            elif kind == "get" and case is not None and v in fields and fields[v] in controllers:
                got.setdefault(case, []).append(fields[v])
    return out


def _runtime_words(said):
    """A button's words and the runtime it shows: "Toys! (6:37)" -> ("Toys!", 397); no runtime: (words, None). The
    word saying it's a runtime left out too ("A Model Student Runtime: 1:13")."""
    # (a dash ending a line before a capital a separator, its space lost to the reading: Finding Nemo's "Finding
    # Nemo -" / "A Filmmakers' Roundtable" read "Finding Nemo-")
    said = re.sub(r"(?<=\w)-[ \t]*\n\s*(?=[A-Z0-9])", " - ", said or "")
    flat = re.sub(r"\s*\bRun\s*time\b\s*:?", " ", " ".join(said.split()), flags=re.I).strip()
    m = re.search(r"\(?\s*(\d{0,2}):([0-5]\d)\s*\)?", flat)
    if not m:                                           # (a runtime misread, "(3:": left out too)
        return re.sub(r"\s*\(\s*[\d:.]*\s*\)?\s*$", "", flat), None
    return (flat[:m.start()] + flat[m.end():]).strip(" -"), int(m.group(1) or 0) * 60 + int(m.group(2))


def _fits(button, playlist, lengths):
    """A button's runtime near its playlist's length (CODE_TIME_FIT, or 3 s)."""
    return (button[1] is not None and lengths.get(playlist) is not None and
            abs(lengths[playlist] - button[1]) <= max(3.0, CODE_TIME_FIT * button[1]))


def _fit_chain(buttons, playlists, lengths):
    """The most buttons whose runtime fits a playlist's length, both in order: [(button, playlist)]."""
    n, m = len(buttons), len(playlists)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1],
                             best[i + 1][j + 1] + _fits(buttons[i], playlists[j], lengths))
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if _fits(buttons[i], playlists[j], lengths) and best[i][j] == best[i + 1][j + 1] + 1:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def _by_code(buttons, playlists, lengths):
    """A page the code ties to its order list, its buttons ([(words, runtime)]) paired with the list's playlists by
    place, both in the code's order: [(button, playlist)], or None where the page's runtimes don't bear it out. The
    runtimes check it: _align's runs (fits a steady distance apart, not a runtime alike by chance) at least half the
    buttons showing one, and the anchors the rest is paired between. Between two anchors (or before the first,
    after the last) the buttons and playlists left pair in order; more buttons than playlists, the ones showing no
    runtime and not a Play All if that evens them, else the ones nearest the anchor at the page's start or end (The
    Sorcerer's Apprentice's Timon & Pumbaa, no runtime, before its Info button), else left unpaired. A button so
    paired whose runtime is off its playlist's kept (the menu's slip: Toy Story 2's "Sneak Peek: The Characters"
    shows 4:00, its 309 runs 3:13, as the user timed it), unless it fits another of the list's playlists no button
    of its own bears out (two titles' places switched, the code's order in doubt): left unpaired. A playlist with no
    button left: None. No runtimes on the page at all: _in_order's, None if it pairs none."""
    n, m = len(buttons), len(playlists)
    timed = sum(1 for b in buttons if b[1] is not None)
    if not timed:
        return _in_order(buttons, playlists) or None
    chain, sure = _align(buttons, playlists, lengths)
    if not chain or 2 * sure < timed:
        return None
    pairs, marks = [], [(-1, -1)] + chain + [(n, m)]
    for (i0, j0), (i1, j1) in zip(marks, marks[1:]):
        if i1 < n:
            pairs.append((i1, j1))
        left = list(range(j0 + 1, j1))
        if not left:
            continue
        rows = list(range(i0 + 1, i1))
        if len(rows) > len(left):
            bare = [r for r in rows if buttons[r][1] is None and not re.fullmatch(r"(?i)play\s*all", buttons[r][0])]
            if len(bare) == len(left):
                rows = bare
            elif i0 < 0:
                rows = rows[-len(left):]
            elif i1 == n:
                rows = rows[:len(left)]
            else:
                continue                                # (which buttons are its playlists' unclear: unnamed)
        if len(rows) < len(left):
            return None
        pairs.extend(zip(rows, left))
    borne = {j for i, j in pairs if _fits(buttons[i], playlists[j], lengths)}
    return sorted((i, j) for i, j in pairs if buttons[i][1] is None or j in borne or
                  not any(_fits(buttons[i], playlists[o], lengths) for o in range(m) if o != j and o not in borne))


def _align(buttons, playlists, lengths):
    """A page's buttons ([(words, runtime)]) to its order list's playlists, in order: ([(button, playlist)], how
    sure). The buttons whose runtime fits a playlist's length (CODE_TIME_FIT), the most such in order; of those, runs
    of two or more a button's place and its playlist's place keep the same distance apart (a page starting with a
    Play All its list leaves out: Toy Story 2's Publicity; a section's heading moving the rest down one: its Design
    page's Galleries, 3-D Visualization and Colour), each with every button between its first and last (a runtime
    misread or off: Pinocchio's "(2:5)", Jessie's Gag's 1:00 for 1:10), the last run to the end where one button
    and one playlist are left (Baseball Woody's 0:19 for 22 s). How sure: the fits in those runs."""
    n, m = len(buttons), len(playlists)
    pairs = _fit_chain(buttons, playlists, lengths)
    runs = []                                           # (fits a place apart the same: [gap, first row, last row, fits])
    for i, j in pairs:
        if runs and runs[-1][0] == i - j:
            runs[-1][2], runs[-1][3] = i, runs[-1][3] + 1
        else:
            runs.append([i - j, i, i, 1])
    kept = []
    for run in runs:
        if run[3] < 2:
            continue                                    # (one fit alone: a runtime alike by chance)
        if kept and kept[-1][0] == run[0]:
            kept[-1][2], kept[-1][3] = run[2], kept[-1][3] + run[3]
        else:
            kept.append(run)
    if kept and kept[-1][2] + 1 == n - 1 and kept[-1][2] + 1 - kept[-1][0] == m - 1:
        kept[-1][2] += 1                                # (the last button the last playlist, the one left on both)
    return [(i, i - gap) for gap, first, last, _n in kept for i in range(first, last + 1) if 0 <= i - gap < m], \
        sum(run[3] for run in kept)


def code_names(root, extras, read, crops=None, played=None):
    """Names for the extras of a menu whose table is in its code (code_table_film's): each page's button pictures
    (_code_pages: Toy Story 2's Toy Box page, Outtakes to Autographed Pictures) read (read: a picture to its words),
    lined up with the code's order lists -- a method listing only extras' playlists, in the page's order ("350 351
    352 353 354") -- by their runtimes (_align). Each list's page the one the code drives it with
    (_code_controllers), else the one its runtimes fit surest. ({playlist number: its button's words}, {playlist
    number: the words of the button opening its page}: _code_openers', "Sneak Peeks", "Deleted Scenes"). crops: a dict
    given, each paired playlist's button picture put in it, as read ({playlist number: the picture, over black}).
    played: a dict given, each button playing a list per language filled in (_code_played_lists: Finding Nemo's
    Sneak Peeks) -- {its words: {language, None for the rest: [playlist number, ...]}}."""
    from . import bdjclass, core, menus
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
    except OSError:
        return {}, {}
    methods = [m for f in jars for m in bdjclass.jar_methods(os.path.join(jar, f))]
    calls = [m for f in jars for m in bdjclass.jar_methods(os.path.join(jar, f), calls=True)]
    parents = {}
    for f in jars:
        parents.update(bdjclass.jar_parents(os.path.join(jar, f)))
    pictures, fields = _code_sheets(methods)
    if not pictures:
        return {}, {}
    vams = set(extras)
    lengths = {}
    for num in vams:
        try:
            with open(os.path.join(root, "BDMV", "PLAYLIST", "%05d.mpls" % num), "rb") as fh:
                lengths[num] = core.parse_mpls(fh.read())["duration"]
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            pass
    lists, owners = [], []                              # (each list, and the class it's in)
    keyed = {}                                          # (a list that's a switch's: {its place: button's place})
    switched = {}                                       # (each switch's class: its playlists, their copies too)
    # (each switch's buttons that do something, whatever: opening a page, playing the film a way -- buttons, not a
    # section's heading: Robin Hood's "Disney Song Selection", "Sing Along With The Movie")
    acting = {}
    for cls, _name, seq in calls:
        case = None
        for kind, v in seq:
            if kind == "case":
                case = v
            elif isinstance(case, int) and kind in ("call", "int", "get"):
                acting.setdefault(_class_name(cls), set()).add(case)
    for cls, plays, copies in _code_switches(calls, vams, lengths.get):
        nums = sorted(set(plays.values()), key=lambda n: min(c for c, p in plays.items() if p == n))
        switched.setdefault(cls, set()).update(nums, *copies.values())
        if nums not in lists:
            keyed[len(lists)] = {nums.index(p): c for c, p in plays.items()}
            lists.append(nums)
            owners.append(cls)
    for cls, _name, seq in methods:
        seq = [x for x in seq if x[0] not in ("get", "put")]
        if len(seq) >= 2 and all(k == "int" for k, _ in seq):
            nums = list(dict.fromkeys(v for _, v in seq if v in vams))
            # (the switch's own playlists, as a list of numbers: its buttons known already -- Aladdin's fn, "730, 731")
            if set(nums) <= switched.get(_class_name(cls), set()):
                continue
            if len(nums) >= 2 and len(nums) >= len(seq) - 2 and nums not in lists:
                lists.append(nums)
                owners.append(_class_name(cls))
    sheets, said, cut = {}, {}, {}

    def words(name):
        if name is None:
            return "", None
        if name not in said:
            sheet, x, y, w, h = pictures[name]
            if sheet not in sheets:
                try:
                    from PIL import Image
                    sheets[sheet] = Image.open(os.path.join(jar, *_sheet_folder(jar, sheet))).convert("RGBA")
                except (OSError, ValueError):
                    sheets[sheet] = None
            text = ""
            if sheets[sheet] is not None:
                from PIL import Image
                piece = sheets[sheet].crop((x, y, x + w, y + h))
                back = Image.new("RGBA", piece.size, (0, 0, 0, 255))
                back.alpha_composite(piece)
                cut[name] = back.convert("RGB")
                text = read(cut[name].resize((w * 2, h * 2))) or ""
            said[name] = _runtime_words(text)
        return said[name]
    found = _code_pages(methods, fields)
    pages = [rows for _cls, rows, _panels in found]

    def shown(k):
        """Page k's buttons as read, [(words, runtime)]: a runtime its panel's where the button shows none."""
        out = []
        for i, name in enumerate(pages[k]):
            said_here = words(name)
            if said_here[1] is None and i in found[k][2]:
                said_here = (said_here[0], words(found[k][2][i])[1])
            out.append(said_here)
        return out
    controllers, kept = _code_controllers(calls, parents, {cls for cls, _rows, _panels in found})
    linked = {cls: page for cls, page in controllers.items() if cls in owners}
    at = {cls: k for k, (cls, _rows, _panels) in enumerate(found)}
    openers = _code_openers(calls, controllers, kept)
    if played is not None:
        try:
            have = {int(f[:5]) for f in os.listdir(os.path.join(root, "BDMV", "PLAYLIST"))
                    if f.lower().endswith(".mpls") and f[:5].isdigit()}
        except OSError:
            have = set()
        fields_of = dict(_language_list([m for m in methods if m[1] == "<clinit>"])[1])
        by_language = _language_lists(calls, fields_of, have, lone=vams)
        for (page, button), plays in _code_played_lists(calls, parents, controllers, by_language).items():
            k = at.get(page)
            said_here = words(pages[k][button])[0] if k is not None and button < len(pages[k]) else ""
            if said_here:
                played.setdefault(menus_nice(said_here), plays)

    def opened_by(k):
        """The words of the button opening page k (its runtime off: none have one), or ""."""
        page, button = openers.get(found[k][0], (None, None))
        rows = pages[at[page]] if page in at else []
        return words(rows[button])[0] if button is not None and 0 <= button < len(rows) else ""
    def fit(k, nums, by_code=False):
        """Page k's buttons paired with a list's playlists (_align's, or _by_code's: None where its runtimes say the
        page isn't the list's), less the buttons opening other pages (never a playlist: The Sorcerer's Apprentice's
        "Deleted Scenes" among its extras)."""
        keep = [i for i in range(len(pages[k])) if (found[k][0], i) not in set(openers.values())]
        said_here = [shown(k)[i] for i in keep]
        if by_code:
            pairs = _by_code(said_here, nums, lengths)
            return None if pairs is None else [(keep[i], j) for i, j in pairs]
        pairs, sure = _align(said_here, nums, lengths)
        return [(keep[i], j) for i, j in pairs], sure
    # (a list the code ties to its page: paired by place, the page's runtimes the check; a page they don't bear
    # out left unnamed, its list not tried elsewhere either)
    chosen, dropped = [], set()                         # (list, page, its buttons paired with the list's playlists)
    for li, nums in enumerate(lists):
        k = at.get(linked.get(owners[li]))
        if k is None:
            continue
        if li in keyed:                                 # (a switch: each button's own playlist, as the code says)
            pairs = sorted((b, j) for j, b in keyed[li].items() if b < len(pages[k]))
            if pairs:
                chosen.append((li, k, pairs))
            else:
                dropped.add(li)
            continue
        pairs = fit(k, nums, by_code=True)
        if pairs is None:
            dropped.add(li)
            continue
        chosen.append((li, k, pairs))
    # (a list the code doesn't tie to a page: every page tried, the surest pairs first -- a list fits its own page
    # best, a page another's only by chance: Toy Story 2's Production list, six runtimes, over its Sneak Peeks
    # list's three)
    lists_done, pages_done = {li for li, _k, _p in chosen} | dropped, {k for _li, k, _p in chosen}
    tried = []
    for li, nums in enumerate(lists):
        for k, page in enumerate(pages):
            if li in lists_done or k in pages_done:
                continue
            pairs, sure = fit(k, nums)
            if sure >= min(2, len(nums)):
                tried.append((sure, li, k, pairs))
    tried.sort(key=lambda t: -t[0])
    for score, li, k, pairs in tried:
        if li in lists_done or k in pages_done:
            continue
        if any(s2 == score and (l2 == li) != (k2 == k) and l2 not in lists_done and k2 not in pages_done
               for s2, l2, k2, _p in tried):
            continue                                    # (as sure as another pairing of the same list or page)
        lists_done.add(li)
        pages_done.add(k)
        chosen.append((li, k, pairs))
    out, under = {}, {}
    for li, k, pairs in chosen:
        heading = opened_by(k)
        # (a page of sections, each under a heading -- a button of words, no runtime, none of the list's, above
        # them: its Design page's "GALLERIES", "3-D VISUALIZATION" -- names them by it, the sections' own names
        # alike: Woody in both)
        played = {i for i, _j in pairs}
        heads = [i for i in range(len(pages[k])) if i not in played and shown(k)[i][0] and
                 shown(k)[i][1] is None and any(r > i for r in played)
                 and not (li in keyed and i in acting.get(owners[li], ()))]
        heads = [i for i in heads if any(i < r < min([h for h in heads if h > i] or [len(pages[k])]) for r in played)]
        # (what the page as a whole shows: a numbered list's numbers, misread or not, dropped; a "1" read "I")
        texts = menus.page_numbers([words(name)[0] for name in pages[k]])
        # (paired by runtimes, two of its list's alike: which is which not known -- Aladdin's 730 and 731, both 1:30:41,
        # the page's first button the film's, not the list's -- no name; a switch's buttons, the code's own word, are)
        tied = set() if li in keyed else {n for n in lists[li] for o in lists[li] if o != n and n in lengths and
                                         o in lengths and abs(lengths[n] - lengths[o]) <= 1.0}
        for i, j in pairs:
            if lists[li][j] in tied:
                continue
            text = texts[i]
            above = [h for h in heads if h < i]
            if text and above and len(heads) >= 2:
                head = words(pages[k][above[-1]])[0]
                text = "%s: %s" % (head.title() if head.isupper() else head, text)
            if text and lists[li][j] not in out:
                out[lists[li][j]] = text
            if heading:
                under.setdefault(lists[li][j], heading)
            if crops is not None and cut.get(pages[k][i]) is not None:
                crops.setdefault(lists[li][j], cut[pages[k][i]])
    return out, under


def _in_order(buttons, playlists):
    """A page whose buttons show no runtimes, its list's playlists in order: [(button, playlist)], when the two are
    as many, or the page one more, a Play All first (Toy Story 2's Sneak Peeks); else []."""
    if any(b[1] is not None for b in buttons):
        return []
    lead = len(buttons) - len(playlists)
    if lead == 1 and re.fullmatch(r"(?i)play\s*all", buttons[0][0]) or lead == 0:
        return [(i + lead, i) for i in range(len(playlists))]
    return []


def _sheet_folder(jar, sheet):
    """Where under BDMV/JAR a picture sheet the code names lies ("GBR_ENComposite1.png": 00001/...)."""
    for at, _dirs, files in os.walk(jar):
        if sheet in files:
            return os.path.relpath(os.path.join(at, sheet), jar).split(os.sep)
    return [sheet]


def code_table_film(root, read=None, crops=None):
    """A film disc's titles as the table of playlists in its menu's code has them (code_table): (entries, texts),
    the shape of menu_project() and menu_texts(), for project_labels. The first "feature" the film (the rest its
    dubs, the scan's); each "vam" an extra; each "trailer" an ad; a vam whose playlist is only other extras' clips
    the menus' Play All (Toy Story 2's 378: 375, 376 and 377 back to back). Intros, warnings, cards, the menu: the
    scan's. Each extra named by its button (code_names: read, a picture to its words, reads them), or unnamed,
    yours to name. ([], {}) for another kind of disc."""
    from . import core
    languages, audio = {}, {}
    rows = code_table(root, languages, audio)
    if not rows:
        return [], {}
    pl_dir = os.path.join(root, "BDMV", "PLAYLIST")

    def clips(num):
        try:
            with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                return [c for c, *_ in core.parse_mpls(fh.read())["items"]]
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            return []
    feature = next(num for num, kind in rows if kind == CODE_FILM_ROLE)
    # (its language, "spoken", and the audio stream the menu plays it with, its number in the playlist: a dub's
    # own, by the menu's, to preview and rip it with)
    spoken = lambda num: dict({"spoken": languages[num]} if languages.get(num) else {},
                              **({"audio": audio[num]} if audio.get(num) else {}))
    seen = {feature}
    # (the film in each of the menu's other languages: the dubs, its title cards and dub credits theirs -- Toy
    # Story's "Hungarian", English pictures till its last half minute)
    versions = []
    for num, kind in rows:
        if kind == CODE_FILM_ROLE and num not in seen and languages.get(num):
            seen.add(num)
            versions.append(dict({"num": num, "language": languages[num]}, **spoken(num)))
    extras = []
    for num, role in rows:
        if num not in seen and (role in CODE_EXTRA_ROLES or role in CODE_AD_ROLES):
            seen.add(num)
            extras.append((num, role))
    named, unders, cut, played = {}, {}, {}, {}
    if read:
        try:
            named, unders = code_names(root, [num for num, role in extras if role in CODE_EXTRA_ROLES], read, cut, played)
        except (OSError, ValueError, struct.error, IndexError):
            named, unders, cut, played = {}, {}, {}, {}
    if crops is not None:                               # (each title's button picture: "00251.mpls")
        crops.update(("%05d.mpls" % num, image) for num, image in cut.items())
    played_ads = _played_ads(played, languages.get(feature), clips, [num for num, _kind in rows], pl_dir)
    ready = []
    for num, entry in played_ads.items():
        if num not in seen or num in {n for n, _role in extras}:
            seen.add(num)
            ready.append(entry)
    titles = [{"num": num, "kind": "ad" if role in CODE_AD_ROLES else "extra", "words": named.get(num),
               "under": unders.get(num)} for num, role in extras if num not in played_ads]
    titles = language_copies(titles, pl_dir, languages.get(feature))
    # (the menu's own: its logo, a warning, a card, its set-up pictures -- Toy Story's "maximizerGamma", five minutes
    # of a test pattern -- by the table's own word for it; or a role it has no word for, where it names its extras'
    # -- not one of them: Finding Nemo's audio set-up, 307 to 310, roles 38 and 39 of its numbered table)
    named_extras = any(role in CODE_EXTRA_ROLES for _num, role in rows)
    machinery = [(num, role) for num, role in rows if num not in seen and role != CODE_FILM_ROLE
                 and (named_extras or not re.fullmatch(r"role\d+", role))]
    return model_entries({"film": dict({"num": feature}, **spoken(feature)), "versions": versions, "ready": ready,
                          "titles": titles, "machinery": machinery}, clips, length=playlist_readers(root)[1],
                         pieces=playlist_pieces(root))


def language_copies(titles, pl_dir, spoken=None):
    """A menu's extras with each one's copies in other languages ("copies": [{"num", "language"}], model_entries'):
    a copy the same clip lengths, one for one in order, with no audio language in common, and no words of its own
    but its original's -- Aladdin's Song Selection: 720 to 727 French and Spanish, 710 to 717 English, each song
    its own clips. The original the one in the film's language (spoken: "English"), else the first. Its language
    its audio's ("French, Spanish": one copy for the menus' two). titles: model_entries' titles, copies taken out."""
    from . import core
    code = core.language_code(spoken)

    def read(num):
        try:
            with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                p = core.parse_mpls(fh.read())
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            return None
        langs = [a.get("lang") for a in p["video"].get("audio") or [] if a.get("lang")]
        return tuple(round((b - a) / 45000) for _c, a, b in p["items"]), list(dict.fromkeys(langs))
    seen = {t["num"]: read(t["num"]) for t in titles if t["kind"] == "extra"}
    gone, copies = set(), {}
    for t in titles:
        mine = seen.get(t["num"])
        if not mine or t["num"] in gone or not mine[0] or (code and code not in mine[1]):
            continue
        for u in titles:
            theirs = seen.get(u["num"])
            if u is t or u["num"] in gone or u["num"] in copies or not theirs or theirs[0] != mine[0] or \
                    set(theirs[1]) & set(mine[1]) or not theirs[1] or (u.get("words") or t.get("words")) != t.get("words"):
                continue
            names = [core.LANG_NAMES.get(c) for c in theirs[1]]
            if all(names):
                gone.add(u["num"])
                copies.setdefault(t["num"], []).append({"num": u["num"], "language": ", ".join(names)})
    return [dict(t, copies=(t.get("copies") or []) + copies[t["num"]]) if t["num"] in copies else t
            for t in titles if t["num"] not in gone]


# ---- the middle piece: what any menu's files say, in one shape (a menu model), made into the menu project's
# entries for project_labels -- each reader only finds it (code_table_film, layout_film) ----

def playlist_readers(root):
    """A disc's playlists, each read once: (clips, length) -- by its number, its clips ["00016"] and its running
    time, s (0 for one not read)."""
    from . import core
    pl_dir, read_pl = os.path.join(root, "BDMV", "PLAYLIST"), {}

    def playlist(num):
        if num not in read_pl:
            try:
                with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                    read_pl[num] = core.parse_mpls(fh.read())
            except (OSError, ValueError, KeyError, IndexError, struct.error):
                read_pl[num] = None
        return read_pl[num]
    return (lambda num: [c for c, *_ in (playlist(num) or {}).get("items") or []],
            lambda num: (playlist(num) or {}).get("duration") or 0)


def playlist_pieces(root):
    """A disc's playlists' pieces, each read once: by its number, [(clip, in, out)] -- which part of each clip
    it plays (45 kHz ticks)."""
    from . import core
    pl_dir, read_pl = os.path.join(root, "BDMV", "PLAYLIST"), {}

    def pieces(num):
        if num not in read_pl:
            try:
                with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                    read_pl[num] = [tuple(x[:3]) for x in core.parse_mpls(fh.read())["items"]]
            except (OSError, ValueError, KeyError, IndexError, struct.error):
                read_pl[num] = []
        return read_pl[num]
    return pieces


MENU_CARD_MAX = 10       # s: a title a button plays shorter than this is a card, not an extra (core.PART_MIN)
PIECE_BUMPER = 2         # s: a piece this short in a playlist is a bumper or a gap, not a piece of what it plays


def model_entries(model, clips, read=None, crops=None, length=None, pieces=None):
    """A disc's menus as its files say, in one shape, made into (entries, texts), the shape of menu_project() and
    menu_texts(), for project_labels; ([], {}) with nothing but the film. model:
      "film": {"num", "spoken"?, "audio"?, "seconds"?} (or None) -- the film, its language and the audio stream (from 1) the
        menu plays, its running time as the files give it;
      "versions": [{"num", "language", "spoken"?, "audio"?}] -- the film in the menu's other languages;
      "ready": [entry] -- entries a reader made itself (Finding Nemo's played ads);
      "titles": [{"num", "kind": "extra" or "ad", "words"?, "picture"?, "under"?, "played"?, "copies"?}] -- what its
        buttons play: its button's words (or its picture, read: read), the words of the button opening its page
        (under), each copy in another language ({"num", "language"}: the same button in that language's menu).
        As the reader has it, too: its own entry name ("name": "SF_The_Millennium_Bridge", a name for the namer
        where its words aren't read), running time and frame rate ("seconds", "fps"), the runtime its button shows
        where the code links it ("shown": a check, said in its note where it's off), its words its authors' notes
        ("named"), whether it's a Play All ("whole": its own reading, not its clips'), and a Play All's words kept
        as its name ("text_whole");
      "machinery": [(num, word)] -- the menu's own: its logo, a warning, a card, set-up pictures, its menu.
    clips: a playlist's clips, by its number. An extra whose clips are all other extras', two or more of them whole
    in it, or its button saying "Play All", the menus' Play All (Toy Story 2's 378: 375, 376 and 377 back to back);
    an extra with no words or name of its own, yours to name. pieces: a playlist's pieces, by its number
    (playlist_pieces'): another extra whole in it only when each of its pieces is one of this one's (no bumpers:
    Robin Hood's songs, each its own part of the film's clip, none another's Play All). length: a playlist's running time, by its number: a
    title shorter than MENU_CARD_MAX the menu's own card (The Great Mouse Detective's 8-second "Info"). crops: each
    named title's button picture ({"00251.mpls": image})."""
    entries, texts = [], {}
    pl = lambda num: "%05d.mpls" % num
    film = model.get("film")
    if film:                     # (none named: its extras alone, as Enchanted's notes would give them without one)
        entries.append(dict({"name": "FPL_MainFeature", "playlist": pl(film["num"]), "fps": None,
                             "seconds": film.get("seconds")}, **{k: film[k] for k in ("spoken", "audio") if film.get(k)}))
    for v in model.get("versions") or ():
        entries.append(dict({"name": "FPL_Feature_%05d" % v["num"], "playlist": pl(v["num"]), "fps": None,
                             "seconds": None, "language": v["language"]},
                            **{k: v[k] for k in ("spoken", "audio") if v.get(k)}))
    entries.extend(model.get("ready") or ())
    machinery = list(model.get("machinery") or ())
    titles = []
    for t in model.get("titles") or ():
        if length is not None and t["kind"] == "extra" and 0 < (length(t["num"]) or 0) < MENU_CARD_MAX:
            # (a card, however its button reads -- "Info": the menu's own, its copies too)
            machinery += [(t["num"], "card")] + [(c["num"], "card") for c in t.get("copies") or ()]
            continue
        titles.append(t)
    for t in titles:
        if not t.get("words") and t.get("picture") is not None and read:
            t["words"] = read(t["picture"]) or None
        if t.get("picture") is not None and crops is not None and menus_nice(t.get("words")):
            crops[pl(t["num"])] = t["picture"]
    of = {t["num"]: clips(t["num"]) for t in titles if t["kind"] == "extra"}
    unders = {t["num"]: t.get("under") for t in titles}
    own_fields = lambda t: {k: t[k] for k in ("seconds", "fps", "shown") if k in t}
    for t in titles:
        num = t["num"]
        if t["kind"] == "ad":
            entries.append(dict({"name": t.get("name") or "SF_Sneak_Peeks_%05d" % num, "playlist": pl(num), "fps": None,
                                 "seconds": None}, **own_fields(t),
                                **({"under": t["under"]} if t.get("under") else {}),
                                **({"played": True} if t.get("played") else {})))
            continue
        own = of[num]
        name = menus_nice(t.get("words"))
        # (its button saying only what it does, "Play", the one title on its page: the page's name is its own --
        # Hocus Pocus's "We Love Hocus Pocus: Trivia And Treats Edition" page, its "Play")
        if name and _nav_only(name) and t.get("under") and \
                sum(1 for o in titles if o["kind"] == "extra" and o.get("under") == t["under"]) == 1:
            name = menus_nice(t["under"])
        if "whole" in t:
            whole = bool(t["whole"])
        else:
            # (a Play All: all its clips other extras', two or more of them whole in it -- 3-D Visualization's, some
            # of its pieces two clips; or its button says so, more words or not: Toy Story's "Play All With Intro")
            others = [cs for o, cs in of.items() if o != num and cs]
            if pieces is not None:
                main = lambda o: {p for p in pieces(o) if p[2] - p[1] > PIECE_BUMPER * 45000}
                inside = sum(1 for o, cs in of.items() if o != num and cs and main(o) and main(o) <= set(pieces(num)))
            else:
                inside = sum(1 for cs in others if set(cs) <= set(own))
            whole = len(own) > 1 and set(own) <= {c for cs in others for c in cs} and inside >= 2
            whole = whole or bool(name and menus_play_all(name))
        if name and (not whole or t.get("text_whole")):
            texts[pl(num)] = name
        heading = menus_nice(t.get("under"))
        # (no button of its own, a Play All its page's list leaves out -- Toy Story 2's Publicity: the heading its
        # pieces, the extras whose clips it plays, all share)
        shared = {unders.get(o) for o, cs in of.items() if o != num and cs and set(cs) <= set(own)} if whole else set()
        heading = heading or (menus_nice(shared.pop()) if len(shared) == 1 else "")
        entries.append(dict({"name": t.get("name") or ("SF_Play_All_%05d" if whole else "SF_Extra_%05d") % num,
                             "playlist": pl(num), "fps": None, "seconds": None}, **own_fields(t),
                            **({} if whole or name or t.get("name") else {"unnamed": True}),
                            **({"named": t["words"] if t["named"] is True else t["named"]} if t.get("named") else {}),
                            # (a Play All's button words, for the namer with its heading: "Story With Intro")
                            **({"said": t["words"]} if whole and t.get("words") and not t.get("text_whole") else {}),
                            # (the button opening its page: "Sneak Peeks" its ads, "Deleted Scenes" its kind)
                            **({"under": heading} if heading else {})))
        for c in t.get("copies") or ():
            # (the same button in another language's menu, its own playlist: that title in that language, aside as
            # the film's dubs are)
            entries.append(dict(entries[-1], name=("SF_Play_All_%05d" if whole else "SF_Extra_%05d") % c["num"], playlist=pl(c["num"]),
                                spoken=c["language"], language=c["language"], copy_of=pl(num)))
            if name and not whole:
                texts[pl(c["num"])] = name
    if len(entries) < 2:
        return [], texts
    have = {e["playlist"] for e in entries}
    for num, word in machinery:
        # (never an extra; the scan's, as it is)
        if pl(num) not in have:
            have.add(pl(num))
            entries.append({"name": "TMPL_%05d" % num, "playlist": pl(num), "fps": None, "seconds": None,
                            "machinery": word})
    return entries, texts


AD_COPY_FIT = 0.5          # s: an ad's copy in another language as long as it (Finding Nemo's 85.1 s each)


def _played_ads(played, film_lang, clips, table, pl_dir):
    """The ads a button plays one after another, a list per language (code_names' played: Finding Nemo's "Sneak
    Peeks", the button its Play All, no playlist of its own): {playlist number: its entry}, each under the
    button's words. The list for the film's language (film_lang; or the one for any other language) the ads'
    own; an ad in another language's list as long as one of those (AD_COPY_FIT), each the only such in both, that
    ad in that language ("spoken": aside as the film's dubs are) -- the same trailer, its title cards that
    language's, a clip of its own. One every list has is one copy for all. A playlist of the disc's table (table)
    playing the same clips as an ad that ad too (Finding Nemo's 274, played before the menu, its 277)."""
    from . import core, menus
    lengths = {}

    def secs(num):
        if num not in lengths:
            try:
                with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                    lengths[num] = core.parse_mpls(fh.read())["duration"]
            except (OSError, ValueError, KeyError, IndexError, struct.error):
                lengths[num] = None
        return lengths[num]
    near = lambda a, b: secs(a) is not None and secs(b) is not None and abs(secs(a) - secs(b)) <= AD_COPY_FIT
    out = {}
    for words, lists in played.items():
        if not menus._ad_text(words):
            continue
        main_key = None if None in lists else film_lang
        main = lists.get(main_key)
        if not main:
            continue
        shared = set.intersection(*(set(v) for v in lists.values()))
        spoken = {}
        for key, nums in lists.items():
            if key == main_key or not key:
                continue
            own = [p for p in nums if p not in shared and p not in main]
            mains = [m for m in main if m not in shared]
            for p in own:
                fits = [m for m in mains if near(m, p)]
                if len(fits) == 1 and [q for q in own if near(q, fits[0])] == [p]:
                    spoken[p] = {"spoken": key, "language": key, "copy_of": "%05d.mpls" % fits[0]}
                    if film_lang:
                        spoken.setdefault(fits[0], {"spoken": film_lang})
        for key in [main_key] + [k for k in lists if k != main_key]:
            for num in lists[key]:
                out.setdefault(num, {"name": "SF_Sneak_Peeks_%05d" % num, "playlist": "%05d.mpls" % num, "fps": None,
                                     "seconds": None, "under": words, "played": True, **spoken.get(num, {})})
    listed = set(out)
    for num in table:
        own = clips(num)
        twin = next((p for p in listed if own and clips(p) == own), None) if num not in out else None
        if twin is not None:
            out[num] = dict(out[twin], name="SF_Sneak_Peeks_%05d" % num, playlist="%05d.mpls" % num)
    for num in set(out) - listed:
        # (a copy's twin a copy of its original's twin: Finding Nemo's 275, before the menu, of 274, not 277)
        of = out[num].get("copy_of")
        mates = [q for q in set(out) - listed if of and clips(q) == clips(int(of[:5]))] if of else []
        if len(mates) == 1:
            out[num]["copy_of"] = "%05d.mpls" % mates[0]
    return out


def menus_play_all(text):
    """Whether a button's words say "Play All" (menus.PLAY_ALL_RE)."""
    from . import menus
    return bool(menus.PLAY_ALL_RE.search(text or ""))


def menus_ad_text(text):
    """Whether words are an ad's ("Sneak Peeks", "Next Preview": menus._ad_text)."""
    from . import menus
    return menus._ad_text(text)


def _nav_only(text):
    """Words saying only what a button does or where it goes ("Play", "Menu": menus._nav_only)."""
    from . import menus
    return menus._nav_only(text)


def menus_nice(text):
    """A button's words as a name (menus.nice_name), "" for none."""
    from . import menus
    return menus.nice_name(" ".join((text or "").split())) if text else ""


def wb_menu(root, label, read=None, pictures=False):
    """What Warner's BD-J framework's plain text files say of a TV disc (its menu covers the whole set), as a menu
    model with its episodes in the film's place: {"season", "disc", "episodes": [{"num", "number", "words",
    "picture"}], "titles": [{"num", "kind": "extra", "words", "under", "of_episode", "picture"}]}, or None for
    another kind of disc, or one its files don't list by this label. "words": a button's words as read (a picture
    to its words) reads them off the menu's sheets, its art ("" without read; an episode's without its number);
    "under": the words of the button that leads to its page; "picture": its button's image (pictures), else None.
    A "scissor" button beside an episode ties a page's extra to that episode (of_episode)."""
    folder, shared = _wb_folders(root)
    if not folder or not label:
        return None
    try:
        props = _props(os.path.join(folder, "menu_base.prop"))
        states = _props(os.path.join(shared, "states.prop")) if shared else {}
    except OSError:
        return None
    words, picture = _sheet_reader(folder, read)
    pic = lambda name: picture(name) if (pictures and name) else None
    episodes = []
    for name, o in props.items():
        m = re.match(r"episode(\d+)$", name)
        if m and o.get("type") == "EpisodeButton" and o.get("discName") == label and (o.get("playlistNumber") or "").isdigit():
            number = int(o.get("episodeStringName") or m.group(1))
            said = re.sub(r"\b0*%d\b" % number, " ", words(_own_image(o)))
            episodes.append({"num": int(o["playlistNumber"]), "number": number,
                             "words": re.sub(r"\s+", " ", said).strip(), "picture": pic(_own_image(o))})
    if not episodes:
        return None
    own = {n for n, o in states.items() if o.get("discName") == label}
    pressed = lambda o: _PLAY_EC.match(o.get("onEnterPressed") or "")
    scissors = {}
    for name, o in props.items():
        m, e = pressed(o), re.match(r"episode(\d+)scis$", name)
        if m and e and m.group(1) in own:
            scissors[int(m.group(2))] = int(e.group(1))
    titles = [{"num": int(b["playlist"][:5]), "kind": "extra", "words": b["read"], "under": b["under"],
               "of_episode": scissors.get(int(b["playlist"][:5])), "picture": pic(b["button"])}
              for b in _wb_pressed(props, lambda state: state in own, words,
                                   leave=lambda name: re.match(r"episode\d+scis$", name))]
    listed = {t["num"] for t in titles}
    for num, number in scissors.items():
        if num not in listed:
            titles.append({"num": num, "kind": "extra", "words": "", "under": "", "of_episode": number, "picture": None})
    season = re.search(r"_S(\d+)(?:_|$)", label, re.I)
    try:
        number = (_props(os.path.join(shared, "disc_set.prop")).get(label) or {}).get("discNum") if shared else None
    except OSError:
        number = None
    return {"season": int(season.group(1)) if season else None, "disc": int(number) if (number or "").isdigit() else None,
            "episodes": sorted(episodes, key=lambda e: e["number"]), "titles": titles}


def menu_project(root):
    """The playlists a disc's menu project names (Sony's BD-J framework: bluray-project.bin
    under BDMV/JAR): [{"name": "SF_Cardshark_Serenade", "playlist": "00745.mpls", "fps", "seconds"}],
    in the file's order, each playlist once (its first name). [] for a disc without one."""
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        folders = sorted(os.listdir(jar))
    except OSError:
        return []
    out, seen = [], set()
    for f in folders:
        for name in PROJECT_NAMES:
            path = os.path.join(jar, f, name)
            try:
                with open(path, "rb") as fh:
                    d = fh.read()
            except OSError:
                continue
            for m in ENTRY_RE.finditer(d):
                i = m.end()
                if i + 12 > len(d):
                    continue
                pid = _u32(d, i)
                fps, secs = struct.unpack(">f", d[i + 4:i + 8])[0], struct.unpack(">f", d[i + 8:i + 12])[0]
                # (a name followed by a playlist's number, a video frame rate and a time: an entry)
                if not (0 < pid < 100000 and 20 <= fps <= 61 and 0 < secs < 200000):
                    continue
                pl = "%05d.mpls" % pid
                if pl in seen:
                    continue
                seen.add(pl)
                out.append({"name": m.group().decode("ascii"), "playlist": pl, "fps": round(fps, 3),
                            "seconds": round(secs, 1)})
    return out


def project_pieces(titles, labels):
    """Named titles that are pieces of another named one: {piece: whole}. A whole plays nothing
    but the pieces' own clips, each exactly (Muppets from Space's "This Elevator is Going Down":
    "This Elevator 1", "2" and "3" back to back; its Play All strings the pieces together, its
    menu lists the whole). Ripping both saves it twice: the pieces are pieces."""
    by = {t["id"]: t for t in titles}
    clips = lambda t: [c for c in re.split(r"[,\s]+", (t or {}).get("clip_list") or (t or {}).get("clips") or "") if c]
    single = {}                         # {its one clip: the named title that's only that}
    for tid in labels:
        cs = clips(by.get(tid))
        if len(cs) == 1:
            single.setdefault(cs[0], tid)
    out = {}
    for tid in labels:
        cs = clips(by.get(tid))
        parts = [single.get(c) for c in cs]
        if len(cs) < 2 or not all(parts) or tid in parts:
            continue
        # (and as long as they are together: the same stretch of each clip)
        if abs(sum(by[p].get("duration") or 0 for p in parts) - (by[tid].get("duration") or 0)) <= 1.0:
            for p in parts:
                out[p] = tid
    return out


def project_play_alls(titles, entries):
    """The titles the menu project calls a Play All ("SF_Play_All": Muppets from Space's outtakes,
    one after another), its running time its playlist's: play-alls, not extras of their own."""
    by = {t["id"]: t for t in titles}
    return [e["playlist"] for e in entries if re.search(r"play[ _]?all", e["name"], re.I) and e["playlist"] in by
            and (e["seconds"] is None or       # (a menu template's: no running time, its playlist by number)
                 abs((by[e["playlist"]].get("duration") or 0) - e["seconds"]) <= max(2.0, LENGTH_FIT * e["seconds"]))]


# ---- the menus' own words, in their Java code (Sony's framework: a table per menu page and
# language, each button's text and the title it plays) ----

def _class_strings(b):
    """The string constants each method of a Java class file loads, in order (ldc, ldc_w):
    [[...], ...]. [] for what isn't a class file this reads."""
    if b[:4] != b"\xca\xfe\xba\xbe":
        return []
    n, o, pool, i = _u16(b, 8), 10, {}, 1
    while i < n:
        tag = b[o]
        if tag == 1:
            ln = _u16(b, o + 1)
            pool[i] = ("utf8", b[o + 3:o + 3 + ln].decode("utf-8", "replace"))
            o += 3 + ln
        elif tag in (3, 4):
            o += 5
        elif tag in (5, 6):
            o += 9
            i += 1
        elif tag in (7, 8, 16, 19, 20):
            pool[i] = ("string", _u16(b, o + 1)) if tag == 8 else None
            o += 3
        elif tag in (9, 10, 11, 12, 17, 18):
            o += 5
        elif tag == 15:
            o += 4
        else:
            return []
        i += 1
    o += 6
    o += 2 + 2 * _u16(b, o)                       # (its interfaces)

    def members(o, codes):
        count = _u16(b, o)
        o += 2
        for _ in range(count):
            na = _u16(b, o + 6)
            o += 8
            for _ in range(na):
                an, al = _u16(b, o), _u32(b, o + 2)
                if (pool.get(an) or ("", ""))[1] == "Code":
                    codes.append(b[o + 14:o + 14 + _u32(b, o + 10)])
                o += 6 + al
        return o
    codes = []
    o = members(o, [])                            # fields (no code)
    members(o, codes)
    out = []
    for code in codes:
        seq = []
        for k in range(len(code) - 1):
            idx = code[k + 1] if code[k] == 0x12 else _u16(code, k + 1) if code[k] == 0x13 and k + 2 < len(code) else None
            e = pool.get(idx) if idx else None
            if e and e[0] == "string" and (pool.get(e[1]) or ("",))[0] == "utf8":
                seq.append(pool[e[1]][1])
        out.append(seq)
    return out


MENU_ID_RE = re.compile(r"^(?:F?PL_|SF_)")
MENU_NOISE_RE = re.compile(r"^(?:font\d*|text_\d+|[a-z0-9]+(?:_[a-z0-9]+)+|[a-z]{1,8}\d*)$")


def button_texts(seq):
    """A menu page's buttons, from the strings its code loads: [(text, the title id it plays)],
    in the page's order. Each button's text comes once per state (normal, selected...), then
    the id of what it plays ("Cardshark Serenade" ... "SF_Cardshark_Serenade"); the id last
    before the next text is its."""
    pairs, text = [], None
    for s in seq:
        if MENU_ID_RE.match(s):
            if text is not None:
                if pairs and pairs[-1][0] == text:
                    pairs[-1] = (text, s)
                else:
                    pairs.append((text, s))
        elif s.strip() and not MENU_NOISE_RE.match(s):
            text = s
    return pairs


def _key(name):
    """A title id to compare by: "SF_Excuse Me_Pepe" and "SF_ExcuseMe_Pepe" alike."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def menu_texts(root, entries):
    """The menus' own words for the titles a menu project names (entries: menu_project()),
    {playlist: text}, from the menu application's Java code (BDMV/JAR/*.jar): the page tables
    whose ids are this disc's (another film's left in the framework aren't), each id one
    text; of a page's languages, the one whose words are most its ids' (English, on Muppets
    from Space: "Expectorating\\nExtraterrestrials" for SF_Expectorating). Lines joined:
    "Expectorating Extraterrestrials". {} when there's none."""
    import zipfile
    ids = {_key(e["name"]): e["playlist"] for e in entries}
    named = {e["playlist"]: e["name"] for e in entries}
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = [os.path.join(jar, f) for f in sorted(os.listdir(jar)) if f.lower().endswith(".jar")]
    except OSError:
        return {}
    words = lambda s: set(re.findall(r"[a-z0-9]{3,}", s.lower().replace("_", " ")))
    best = {}                                      # {the page's ids, as a set: (how English it is, {playlist: text})}
    for path in jars:
        try:
            z = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile):
            continue
        for name in z.namelist():
            if not name.endswith(".class"):
                continue
            try:
                seqs = _class_strings(z.read(name))
            except (ValueError, IndexError, struct.error):
                continue
            for seq in seqs:
                pairs = [(t, ids[_key(i)]) for t, i in button_texts(seq) if _key(i) in ids]
                plays = [p for _, p in pairs]
                if len(pairs) < 2 or len(set(plays)) != len(plays):      # (each title once: else unsure)
                    continue
                fit = sum(len(words(t) & words(named[p])) for t, p in pairs) / len(pairs)
                page = frozenset(plays)
                if page not in best or fit > best[page][0]:
                    best[page] = (fit, {p: t for t, p in pairs})
    out = {}
    for fit, texts in best.values():
        if fit <= 0:
            continue
        for p, t in texts.items():
            lines = [x.strip() for x in t.split("\n") if x.strip()]
            joined = ""
            for x in lines:
                joined = joined + x if joined.endswith("-") or not joined else joined + " " + x
            # (a space the menu's text keeps inside its quotes: '"Shining Star "')
            joined = re.sub(r'"\s*([^"]*?)\s*"', r'"\1"', joined)
            out.setdefault(p, joined)
    return out


def nice(name):
    """A project name as a title: "SF_Cardshark_Serenade" -> "Cardshark Serenade"."""
    rest = re.sub(r"^(?:F?PL_|SF_)", "", name)
    rest = re.sub(r"\s+", " ", rest.replace("_", " ")).strip()
    return rest


def project_labels(titles, entries, film=None, known_film=None, texts=None):
    """The menu project's word on each title (the shape of core.get_labels: {"00745.mpls":
    {"type", "title", "note"}}), as Detect titles' labels are for a DVD: waiting for you in Edit
    titles. Only a name whose running time is its playlist's (LENGTH_FIT). The film
    ("FPL_MainFeature") a main movie (its region copies, the scan's duplicates, left be); a menu
    template, a Play All: nothing (the scan has them); "Previews", or a film other than this
    one (known_film: core.known_film; film, this disc's film's name): an ad; a trailer of this
    film: Trailer; the rest extras by their names (Muppets from Space's 26 outtakes, which the
    scan, by length alone, took for junk)."""
    from collections import Counter
    from . import menus
    from .core import AD_RE
    by = {t["id"]: t for t in titles}
    plain = lambda s: " ".join(re.findall(r"[a-z0-9]+", (s or "").lower()))
    # (another film's name isn't enough: Muppets from Space's outtakes are called "Eyes Wide Shut"
    # and "The Return". Its ads are at a film's frame rate, its own extras not: Smurfs, Zoo at
    # 23.976 among outtakes at 29.97. All at one rate: no ads by name)
    rates = Counter(e["fps"] for e in entries if e["name"].startswith("SF_"))
    usual = rates.most_common(1)[0][0] if rates else None
    out, extras = {}, []
    for e in entries:
        t = by.get(e["playlist"])
        if not t:
            continue
        # a name whose running time isn't its playlist's: not trusted, but for an ad (hidden, never ripped
        # unless ticked: Muppets from Space's "SF_Previews", 197 s for its two previews' 116) and a trailer
        # whose time in the project can't be one (its "SF_Teaser_Trailer", 1 s for 59): yours to confirm
        # (no running time given -- a menu template's, its playlist by number -- nothing to doubt)
        off = e["seconds"] is not None and abs((t.get("duration") or 0) - e["seconds"]) > max(2.0, LENGTH_FIT * e["seconds"])
        if off and not (AD_RE.search(nice(e["name"])) or
                        (e["seconds"] < BROKEN_LENGTH and re.search(r"\btrailer\b|\bteaser\b", nice(e["name"]), re.I))):
            continue
        # (the menu's own words when its code has them, texts: menu_texts(); else the project's name)
        name, word = nice(e["name"]), "the menus' project names it \"%s\"" % e["name"]
        exact = bool((texts or {}).get(e["playlist"])) and not off    # (its button's words, its playlist: known)
        if exact:
            name, word = texts[e["playlist"]], ("its menu files call it \"%s\"" if e.get("named") else
                                                "its menu button reads \"%s\"") % texts[e["playlist"]]
        if off:
            word += " (%s s in the project, %s s on the disc: worth a look)" % (_secs(e["seconds"]), _secs(t.get("duration")))
        # (the button its code links to it showing another runtime: its name kept, the runtime the menu's slip, said --
        # a runtime only ever a check on a link)
        if e.get("shown") and t.get("duration") and abs(t["duration"] - e["shown"]) > max(TABLE_FIT, 0.02 * e["shown"]):
            word += " (its button shows %d:%02d, it runs %d:%02d: worth a look)" % (
                *divmod(int(e["shown"]), 60), *divmod(int(round(t["duration"])), 60))
        if e["name"].startswith("TMPL") or re.search(r"\bmenu\b|\bplay all\b|\bbackground|\bbckgrnd", name, re.I):
            continue
        if e["name"].startswith("FPL_"):
            if e.get("language"):
                # (the film in another of the menu's languages: named by it, the menus' word, by the one namer --
                # "Hungarian"; a copy the scan found of another title, too: what it is, its language)
                kind, name, _why = menus.name_extras([{"key": t["id"], "language": e["language"]}], film)[t["id"]]
                out[t["id"]] = {"type": kind, "title": name, "exact": True,
                                "note": "its menu's code lists it as the film in %s" % e["language"]}
            elif t.get("role") not in (Role.DUPLICATE, Role.LOOP):
                out[t["id"]] = {"type": Type.MAIN_MOVIE, "title": None, "note": word, "exact": True}
            continue
        if e.get("unnamed"):
            # (an extra by the menu's own table, its name not known: yours to name, as an extra)
            out[t["id"]] = {"type": Type.EXTRA, "title": None, "note": "its menu's code lists it among the extras"}
            continue
        if e.get("under") and menus._ad_text(e["under"]):
            # (on a page its menus open as ads -- "Sneak Peeks": "Sneak Peeks - Toy Story 3"; the menus' word, as
            # its button's is: saved as theirs, not a judgement left in Edit titles. One a button plays among
            # others, no button of its own (Finding Nemo's): "Sneak Peeks", its own name not known)
            if e.get("played") and not exact:
                out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"said": e["under"]}),
                                "note": "its menu's \"%s\" button plays it, one after another" % e["under"]}
                continue
            out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"said": e["under"], "own": name}),
                            "note": "%s, under \"%s\"" % (word, e["under"]), **({"exact": True} if exact else {})}
            continue
        if AD_RE.search(name) or re.fullmatch(r"SPHE|Sony.*", name):
            # (named as any disc's ads are: menus.ad_name)
            out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"said": name}), "note": word}
            continue
        trailer = menus.title_kind(name)[0] == Type.TRAILER
        other = known_film(name) if known_film and not trailer and usual and e["fps"] != usual else None
        if other and not (film and (plain(film) in plain(other) or plain(other) in plain(film))):
            out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"own": other}), "note": word + ": another film, an ad"}
            continue
        extras.append({"key": t["id"], "name": name, "note": word, "exact": exact,
                       **({"names_film": known_film(name)} if trailer and known_film else {}),
                       # (its page's heading, where the files give it: its kind, the way there -- "TV Spots")
                       **({"kind": menus.heading_kind(e["under"]), "via": e["under"]} if e.get("under") else {})})
    # what each is, and what it's called: the one namer's, as on any disc (menus.name_extras): "Music Video:
    # “Shining Star” by ..." Music, its name what follows; another film's trailer an ad, a judgement, not exact
    said = {e["key"]: e for e in extras}
    for key, (kind, title, why) in menus.name_extras(extras, film).items():
        out[key] = {"type": kind, "title": title, "note": menus.with_why(said[key]["note"], why),
                    **({"exact": said[key]["exact"]} if kind != Type.PROMO else {})}
    # (what the menus offer names it, as on any disc, the user's: a title no button plays, all of whose clip is in
    # one a button does -- the menus' run of them, a Play All -- is that one's piece, not labelled: Muppets from
    # Space's previews, Smurfs and Zoo, offered only as "Previews" one after the other)
    if texts:
        from .core import title_pieces
        for piece in title_pieces(titles, set(texts)):
            if piece not in texts:
                out.pop(piece, None)
    return out


BROKEN_LENGTH = 2.0     # seconds: a running time in a menu project this short is no trailer's


def _secs(x):
    return ("%.1f" % (x or 0)).rstrip("0").rstrip(".")


# ---- a title played to see what it is (Edit titles' play link): ffmpeg's ffplay, the playlist by
# its own number (no VLC: no title list to look up, no minute-long floor), MakeMKV's libmmbd
# decrypting (libbluray in ffmpeg finds it on the search path) ----

FFPLAY_GLOBS = (r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\*FFmpeg*\*\bin\ffplay.exe",
                r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffplay.exe",
                r"C:\ffmpeg\bin\ffplay.exe", r"%ProgramFiles%\ffmpeg\bin\ffplay.exe",
                r"%USERPROFILE%\scoop\apps\ffmpeg\current\bin\ffplay.exe",
                r"C:\ProgramData\chocolatey\bin\ffplay.exe")


def find_ffplay(setting=None):
    """ffmpeg's player, ffplay: the setting (the file, or its folder), the search path, or where
    ffmpeg installs (WinGet, scoop, chocolatey, C:\\ffmpeg); None without it."""
    import glob
    import shutil
    if setting:
        p = os.path.join(setting, "ffplay.exe") if os.path.isdir(setting) else setting
        if os.path.isfile(p):
            return p
    p = tools.which("ffplay")
    if p:
        return p
    for g in FFPLAY_GLOBS:
        hits = sorted(glob.glob(os.path.expandvars(g)))
        if hits:
            return hits[-1]
    return None


def decryption_dirs():
    """The folders holding MakeMKV's libmmbd (its AACS / BD+ in libbluray's place): MakeMKV's own,
    and VLC's, where it's often copied."""
    from . import core, menus
    dirs = []
    exe = core.find_makemkvcon()
    for d in ([os.path.dirname(exe)] if exe else []) + [r"C:\Program Files (x86)\MakeMKV", r"C:\Program Files\MakeMKV",
                                                         menus.find_vlc(None) or ""]:
        if d and d not in dirs and any(os.path.isfile(os.path.join(d, n)) for n in ("libmmbd.dll", "libmmbd64.dll")):
            dirs.append(d)
    return dirs


WATCH_MIN_HEIGHT = 720      # a standard-definition title's window at least this tall (480 lines: too small)


def watch_size(video):
    """The window to watch a title in (video: the scan's video_info): an SD one, 480 or 576 lines,
    at WATCH_MIN_HEIGHT and its own shape (960 x 720 for 4:3, 1280 x 720 for 16:9); None for an HD
    one (its own size) or one whose picture isn't known."""
    v = video or {}
    if not v.get("height") or v["height"] >= WATCH_MIN_HEIGHT:
        return None
    wide = v.get("aspect") == "16:9"
    return (round(WATCH_MIN_HEIGHT * (16 / 9 if wide else 4 / 3)), WATCH_MIN_HEIGHT)


def watch_vlc(folder, source, title, audio=None):
    """Plays a title of a Blu-ray in VLC's own window, by VLC's number for it, as a stakeout saw it.
    One window at a time, as menus.watch_title's (audio: the language to hear it in, its too). False if
    there's no VLC player to open."""
    import subprocess
    from . import menus
    exe = menus.vlc_player(folder) if folder else None
    if not exe:
        return False
    menus.stop_watching()
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(decryption_dirs() + [env.get("PATH", "")])
    root = source.replace("\\", "/").rstrip("/")
    menus._watching = subprocess.Popen([exe] + menus.vlc_audio(audio) + ["bluray:///%s/#%d" % (root, title)], env=env,
                                       close_fds=True)
    return True


# A Blu-ray's main video is stream 0x1011, by the format's rules; ffplay's own pick can be the picture-in-picture one
# (0x1B00): WALL-E's BURN-E clip carries its storyboards there, and its preview showed only them (2026-12-03).
MAIN_VIDEO = "i:0x1011"


def audio_stream(audio, tracks=None):
    """ffplay's -ast for the audio stream with this PID (audio): "i:0x1101". A TrueHD track's own AC3 core instead
    (ffmpeg reads the PID as two streams, the TrueHD and its core, and plays the TrueHD at less than half speed, its
    sound adrift: Finding Nemo's 7.1, 2026-12-07; the core keeps up), picked by its place among the audio streams
    ("a:1"): ffmpeg lists them by PID, each TrueHD followed by its core. tracks: the title's audio (core's "audio":
    codec and pid each), in any order. None without a PID."""
    if not audio:
        return None
    tracks = sorted((a for a in tracks or [] if a.get("pid")), key=lambda a: a["pid"])
    track = next((a for a in tracks if a["pid"] == audio), None)
    if not track or track.get("codec") != "TrueHD":
        return "i:0x%X" % audio
    before = sum(1 + (a.get("codec") == "TrueHD") for a in tracks if a["pid"] < audio)
    return "a:%d" % (before + 1)


def watch_playlist(source, playlist, ffplay, title=None, video=None, audio=None, forced=None, tracks=None, on_fail=None):
    """Plays one playlist of a Blu-ray (a drive or a folder) in ffplay's window of its own, to see
    what it is: by its number ("00745.mpls": 745), its menus left alone, its subtitles off (the
    first, ffplay's pick: German, on Muppets from Space), an SD picture big enough to see
    (watch_size). One window at a time (menus.watch_title's: the one before closed first, and
    before the drive is needed). audio: the PID of the audio stream to play (a dub's own: app.spoken_pid), else
    the title's first, as a player picks (tracks: its audio, core's; a TrueHD one's AC3 core: audio_stream), else
    ffplay's pick. forced: the PID of the subtitles in this computer's language (app.forced_pid), only their forced
    lines shown, as a player with subtitles off shows them (signs, a line in another language); else none.
    False without ffplay. A playlist playing a piece deep in a clip (playlist_part: Robin Hood's songs, out of the
    film's clip), which ffmpeg's bluray: input reaches only by reading the clip up to it: that part read straight
    (watch_clip's, on_fail told if the disc can't be opened), its outcome ("opening", "playing", "library",
    "file"). Else True."""
    import subprocess
    from . import menus
    if not ffplay:
        return False
    # (its audio as a player picks it: the PID asked for, else the title's first -- in the part read straight too,
    # not ffplay's own pick, Robin Hood's songs in Spanish)
    audio = audio_stream(audio or next((a.get("pid") for a in tracks or []), None), tracks)
    part = playlist_part(source, playlist)
    if part:
        return watch_clip(source, part[0], ffplay, title=title or playlist, video=video, on_fail=on_fail, part=part[1],
                          audio=audio, forced=forced)
    menus.stop_watching()
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(decryption_dirs() + [env.get("PATH", "")])
    num = int(re.match(r"\d+", os.path.basename(playlist)).group())
    root = source.rstrip("\\/") if re.fullmatch(r"[A-Za-z]:[\\/]?", source) else source
    flags = 0x08000000 if os.name == "nt" else 0           # (CREATE_NO_WINDOW: its picture, no console)
    size = watch_size(video)
    menus._watching = subprocess.Popen(
        [ffplay, "-hide_banner", "-loglevel", "error", "-window_title", title or playlist, "-vst", MAIN_VIDEO]
        + (["-sst", "i:0x%X" % forced, "-forced_subs_only", "1"] if forced else ["-sn"])
        + (["-ast", audio] if audio else [])
        + (["-x", str(size[0]), "-y", str(size[1])] if size else [])
        + ["-playlist", str(num), "-i", "bluray:" + root], env=env, creationflags=flags, close_fds=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


# ---- an episode only a Play All plays (Chuck Season 2's): its own clip, played whole ----
# ffmpeg's bluray: input can't seek into such a Play All (every clip in it starts its clock at the same time: -ss
# finds no frame past the first clip, -chapter is ignored), but each episode is a clip of its own: its file, read
# in aligned units, decrypted by the user's own MakeMKV (libmmbd's libaacs functions), piped into ffplay. A
# Blu-ray scan needs MakeMKV anyway: nothing fetched, nothing shipped (the user's, 2026-11-16).

UNIT = 6144                 # an aligned unit: 32 source packets, AACS decrypts one at a time
ENCRYPTED = 0xC0            # the first byte's copy permission bits: set, the unit is encrypted
MMBD_NAMES = {"nt": ("libmmbd64.dll", "libmmbd.dll"), "darwin": ("libmmbd.dylib",), "posix": ("libmmbd.so.0", "libmmbd.so")}
MMBD_DIRS = {"darwin": ("/Applications/MakeMKV.app/Contents/lib",), "posix": ("/usr/lib", "/usr/local/lib", "/usr/lib/x86_64-linux-gnu")}
# (macOS and Linux names and places as MakeMKV installs them: untested)


def mmbd_library(system=None):
    """MakeMKV's libmmbd, as installed with it: the file (the 64-bit one for a 64-bit Python), or None. Linux and
    macOS: its usual places, and beside makemkvcon wherever it is (its lib folder: MakeMKV.app/Contents/lib from
    Contents/MacOS, /usr/local/lib from /usr/local/bin). system: "nt", "darwin" or "posix" (this one's, if None)."""
    import sys
    from . import core
    system = system or ("nt" if os.name == "nt" else ("darwin" if sys.platform == "darwin" else "posix"))
    names = MMBD_NAMES[system]
    if system == "nt":
        names = names[:1] if sys.maxsize > 2 ** 32 else names[1:]
        dirs = decryption_dirs()
    else:
        exe = core.find_makemkvcon()
        here = os.path.dirname(exe) if exe else None
        dirs = list(MMBD_DIRS[system]) + ([here, os.path.join(os.path.dirname(here), "lib")] if here else [])
    for d in dirs:
        for n in names:
            if os.path.isfile(os.path.join(d, n)):
                return os.path.join(d, n)
    return None


def clip_path(source, clip):
    """A clip's file on a Blu-ray (a drive or a folder): "00016.m2ts" (or "00016") -> BDMV/STREAM/00016.m2ts."""
    from . import core
    bdmv = core.find_child(source, "BDMV") or os.path.join(source, "BDMV")
    stream = core.find_child(bdmv, "STREAM") or os.path.join(bdmv, "STREAM")
    return os.path.join(stream, os.path.splitext(os.path.basename(clip))[0] + ".m2ts")


def clip_encrypted(path, units=16):
    """True if a clip's first aligned units are encrypted (a disc's), False if not (a decrypted backup's)."""
    with open(path, "rb") as fh:
        for _ in range(units):
            u = fh.read(UNIT)
            if len(u) < UNIT:
                break
            if u[0] & ENCRYPTED:
                return True
    return False


class Aacs:
    """libaacs's functions in MakeMKV's libmmbd, through ctypes: a disc opened, its units decrypted in place."""

    def __init__(self, library, root):
        import ctypes
        if os.name == "nt":
            os.add_dll_directory(os.path.dirname(library))
        self._c = ctypes
        lib = self._lib = ctypes.CDLL(library)
        lib.aacs_open2.restype = ctypes.c_void_p
        lib.aacs_open2.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]
        lib.aacs_decrypt_unit.restype = ctypes.c_int
        lib.aacs_decrypt_unit.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lib.aacs_close.argtypes = [ctypes.c_void_p]
        err = ctypes.c_int(0)
        self._h = lib.aacs_open2(os.fsencode(root), None, ctypes.byref(err))
        if not self._h:
            raise OSError("MakeMKV's library couldn't open the disc (error %d)" % err.value)
        self._buf = ctypes.create_string_buffer(UNIT)

    def decrypt(self, unit):
        self._c.memmove(self._buf, unit, UNIT)
        if self._lib.aacs_decrypt_unit(self._h, self._buf) != 1:
            raise OSError("MakeMKV's library couldn't decrypt the clip")
        return self._buf.raw

    def close(self):
        h, self._h = self._h, None
        if h:
            self._lib.aacs_close(h)


class ClipWatch:
    """A clip played whole in ffplay's window, decrypted as it's read (Aacs), from a thread: opening the disc first
    (MakeMKV's library takes 12-17 s), ffplay's window after. Stands in for its Popen in menus._watching: poll()
    None while playing or opening, kill() stops it all and closes the disc. failed: why it stopped short, if it did
    (on_fail told, from its thread). part: (from, to), the bytes of it to play (playlist_part's), else all of it;
    library None: a decrypted folder's clip, nothing to open."""

    def __init__(self, command, path, root, library, on_fail=None, opener=Aacs, popen=None, part=None):
        import subprocess
        import threading
        self.command, self.path, self.root, self.library = command, path, root, library
        self.part = part
        self.on_fail, self.opener = on_fail, opener
        self.popen = popen or subprocess.Popen
        self.proc, self.failed, self._stop = None, None, threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _run(self):
        import subprocess
        aacs = None
        try:
            aacs = self.opener(self.library, self.root) if self.library else None
            if self._stop.is_set():
                return
            flags = 0x08000000 if os.name == "nt" else 0       # (CREATE_NO_WINDOW: its picture, no console)
            self.proc = self.popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
            start, stop = self.part or (0, None)
            with open(self.path, "rb") as fh:
                fh.seek(start)
                at = start
                while not self._stop.is_set() and self.proc.poll() is None and (stop is None or at < stop):
                    unit = fh.read(UNIT)
                    at += len(unit)
                    if len(unit) < UNIT:
                        break
                    if unit[0] & ENCRYPTED:
                        if aacs is None:
                            break
                        unit = aacs.decrypt(unit)
                    try:
                        self.proc.stdin.write(unit)
                    except OSError:         # (its window closed)
                        break
            try:
                self.proc.stdin.close()
            except OSError:
                pass
        except OSError as exc:
            if not self._stop.is_set():
                self.failed = str(exc)
                if self.on_fail:
                    self.on_fail(self.failed)
        finally:
            if aacs is not None:
                aacs.close()

    def poll(self):
        if self._thread.is_alive():
            return None
        return self.proc.poll() if self.proc is not None else 0

    def kill(self):
        self._stop.set()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        self._thread.join(timeout=5)


def watch_clip(source, clip, ffplay, title=None, video=None, on_fail=None, part=None, audio=None, forced=None):
    """Plays one clip of a Blu-ray (a drive or a folder) whole in ffplay's window: an episode only a Play All plays
    ("00016.m2ts"); or part of it (part: (from, to) bytes, playlist_part's) -- a playlist that plays a piece deep in
    a clip, which ffmpeg's bluray: input reaches only by reading the clip up to it; audio, forced: its audio stream
    (ffplay's -ast: audio_stream's) and forced subtitles' PID, as watch_playlist picks them. A decrypted folder's file as it is (its window can seek); a disc's decrypted as it's read by
    the user's MakeMKV (ClipWatch: no seeking, the window after the disc's opened). One window at a time
    (menus._watching). "playing" (its window open), "opening" (the disc being opened, its window after: on_fail
    told if it can't be); else why not: "ffplay", "file" (no such clip), "library" (no MakeMKV)."""
    import subprocess
    from . import menus
    if not ffplay:
        return "ffplay"
    path = clip_path(source, clip)
    menus.stop_watching()
    try:
        locked = clip_encrypted(path)
    except OSError:
        return "file"
    size = watch_size(video)
    head = [ffplay, "-hide_banner", "-loglevel", "error", "-window_title", title or clip, "-vst", MAIN_VIDEO] + \
        (["-sst", "i:0x%X" % forced, "-forced_subs_only", "1"] if forced else ["-sn"]) + \
        (["-ast", audio] if audio else []) + \
        (["-x", str(size[0]), "-y", str(size[1])] if size else [])
    flags = 0x08000000 if os.name == "nt" else 0
    if not locked and part:
        menus._watching = ClipWatch(head + ["-f", "mpegts", "-i", "pipe:0"], path, None, None, on_fail, part=part).start()
        return "playing"
    if not locked:
        menus._watching = subprocess.Popen(head + ["-i", path], creationflags=flags, close_fds=True,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "playing"
    library = mmbd_library()
    if not library:
        return "library"
    root = source if source.endswith(("\\", "/")) else source + os.sep
    menus._watching = ClipWatch(head + ["-f", "mpegts", "-i", "pipe:0"], path, root, library, on_fail, part=part).start()
    return "opening"


PART_DEEP = 30           # s: a playlist's piece starting this far into its clip is played as that part (playlist_part)


def playlist_part(source, playlist):
    """The part of a clip a playlist plays, when it plays one piece (bumpers aside: PIECE_BUMPER) starting deep in
    it (PART_DEEP on): ("00800.m2ts", (from, to) bytes, whole aligned units, from the entry point at or before its
    start to the first after its end) -- Robin Hood's song selections, each a song out of the film's clip, an hour
    in, which ffmpeg's bluray: input reads the clip up to. Else None: played as a playlist."""
    from . import core
    bdmv = core.find_child(source, "BDMV") or os.path.join(source, "BDMV")
    num = int(re.match(r"\d+", os.path.basename(playlist)).group())
    try:
        items = core.parse_mpls(core.read_file(os.path.join(core.find_child(bdmv, "PLAYLIST") or
                                                           os.path.join(bdmv, "PLAYLIST"), "%05d.mpls" % num)))["items"]
        main = [x for x in items if x[2] - x[1] > PIECE_BUMPER * 45000]
        if len(main) != 1:
            return None
        clip, t_in, t_out = main[0][:3]
        points = core.clpi_entry_points(core.read_file(os.path.join(core.find_child(bdmv, "CLIPINF") or
                                                                    os.path.join(bdmv, "CLIPINF"), clip + ".clpi")))
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        return None
    if not points or t_in / 45000 - points[0][0] < PART_DEEP:
        return None
    start = max([o for p, o in points if p <= t_in / 45000] or [points[0][1]])
    stop = min([o for p, o in points if p > t_out / 45000] or [None], key=lambda o: o if o is not None else float("inf"))
    start -= start % UNIT
    stop = None if stop is None else stop + (-stop) % UNIT
    return clip + ".m2ts", (start, stop)
