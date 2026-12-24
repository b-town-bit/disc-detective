"""A Blu-ray's menu files as files, before any reader: which program runs its menus (index.bdmv: HDMV commands or
a BD-J application) and whose framework it is, which files hold words (content_files), playlist numbers mentioned in
them, plain text read whatever its encoding, binary fields, and a JAR's class names and Java calls. Shared by the
menu-family readers (bdwarner, bdtemplate, bdstreams, bdtable, bdlayout, bdcode, bdsony); reads files only, never a
picture, never a disc's streams (encrypted; these files aren't)."""
import codecs
import logging
import os
import re
import struct

from . import i18n

log = logging.getLogger("disc_detective")


def nothing_read(reader, why, theirs=False, **kw):
    """Log why a menu-file reader read nothing from a disc; returns None. reader and why: N_log strings, translated
    here, why's {placeholders} filled from kw. theirs: the disc has this reader's own files, so nothing read means
    something in them wasn't understood -- logged at INFO, kept in the log file; otherwise the disc is simply another
    kind (most readers find nothing on most discs) -- DEBUG, the case notes only. Never logs more than the disc's own
    file names.

    Example: a Warner TV disc whose menu_base.prop lists episodes, none for its label: "Warner's menu files (TV):
    nothing read -- no episode button for the disc's label" (INFO); a Warner film disc: "... no episode buttons (a
    film disc)" (DEBUG)."""
    log.log(logging.INFO if theirs else logging.DEBUG,
            i18n.log("{reader}: nothing read -- {why}", reader=i18n.log(reader), why=i18n.log(why, **kw)))


FRAMEWORK_FILES = (("Sony", "bluray-project.bin"), ("Warner", "menu_base.prop"))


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
        """An index.bdmv title entry (12 bytes) as what it runs: ("hdmv", movie object), ("bdj", its BD-J object's
        five-digit name), or (None, None)."""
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


def crawlable(style):
    """Whether a crawl can work a disc of this style (menu_style): HDMV's. A Java menu no reader of ours
    knows is left alone: Arrow's sat on its first play for four minutes, to nothing."""
    return bool(style) and style.get("menu") == "HDMV"


def style_line(style):
    """A disc's menu style for the log: "BD-J, onQ"."""
    style = style or {}
    return ", ".join(x for x in (style.get("menu") or "no menu program found", style.get("framework")) if x)


# ---- a menu template kept in plain text files (Spider-Man's Blu-ray: streams.xml, template.xml and
# dictionary.txt in a JAR folder), found by its files' shape, not by whose it is ----

def _cp1252(err):
    """A stray Windows-1252 byte in a UTF-8 file, as that ("SPIDER-MAN\\x99": its ™)."""
    return err.object[err.start:err.end].decode("cp1252", "replace"), err.end


codecs.register_error("disc_detective_cp1252", _cp1252)


def _plain_text(path):
    """A menu file's text: UTF-8, else Windows-1252 byte by byte, its byte-order mark and what's commented out
    (<!-- -->) left out. Raises OSError when it can't be read."""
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


def _jar_calls(root):
    """Every method of every .jar under BDMV/JAR, with its calls (bdjclass.jar_methods(calls=True)), in file
    order; [] where they can't be read."""
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        return [c for f in sorted(os.listdir(jar)) if f.lower().endswith(".jar")
                for c in bdjclass.jar_methods(os.path.join(jar, f), calls=True)]
    except (OSError, ValueError, struct.error, IndexError):
        return []


def _named_makes(seq, names=None):
    """Each object a method makes with a name first among its arguments: [(its class, the name, the ops giving its
    other arguments, the op straight after its <init> or None)], in the method's order; names given, only those.
    An object whose <init> doesn't follow is left out.

    Example: Toy Story 3, "new hw", "BonusMenu", get gr.c, 1, hw.<init>, put gr.d."""
    out = []
    for k, (kind, cls) in enumerate(seq[:-1]):
        if kind != "new" or seq[k + 1][0] != "str" or (names is not None and seq[k + 1][1] not in names):
            continue
        end = next((j for j in range(k + 2, len(seq))
                    if seq[j][0] == "call" and seq[j][1].startswith(cls + ".<init>(")), None)
        if end is not None:
            out.append((cls, seq[k + 1][1], seq[k + 2:end], seq[end + 1] if end + 1 < len(seq) else None))
    return out


def pages_made(calls, names=None):
    """Which page each class of a menu's code is made for: {class: the name it's first made with (_named_makes)}, in
    the order the code makes them. calls: _jar_calls' [(class, method, ops)]; names given, only those.

    Example: Toy Story 3, hw made with "BonusMenu"; Enchanted's first made, its main menu."""
    made = {}
    for _cls, _meth, seq in calls:
        for cls, name, _args, _after in _named_makes(seq, names):
            made.setdefault(cls, name)
    return made


def class_chain(cls, parents):
    """A class and each class it extends, nearest first: [cls, its parent, ...]; stops at a loop or a class with no
    parent listed (parents: {class: the class it extends}, None for none). Example: Finding Nemo's ga extends the
    disc's main class: [ga, that class]."""
    out = []
    while cls and cls not in out:
        out.append(cls)
        cls = (parents or {}).get(cls)
    return out


def _class_name(entry):
    """A .jar entry's class, dotted as the code names it: "disneyFramework/startup/X.class" -> "...startup.X"."""
    return entry[:-len(".class")].replace("/", ".") if entry.endswith(".class") else entry
