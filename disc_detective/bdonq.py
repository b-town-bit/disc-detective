"""onQ menus (a BD-J framework: JAR/onQClient.cfg) from their files: the playlist table its config names
(The Dark Knight 4K, 2026-12-28). Found by structure: a config whose playlist-meta key points at an XML file of
<playlist name=... id=... duration_ms=...> rows, one per playlist, each named by the disc's authors ("Feature",
"WRN_Europe", "Menu_Intro").
Reads files only; names nothing the table's names don't say. Its buttons (drawn by code) aren't read: a disc with
extras is named by the scan's other steps."""
import os
import xml.etree.ElementTree as ET

from .bdfiles import nothing_read
from .bdmodel import model_entries, playlist_pieces, playlist_readers, playlists
from .i18n import N_log

READER = N_log("its onQ playlist table")

CONFIG = "onQClient.cfg"               # the framework's config, in BDMV/JAR
META_KEY = "app.playlist-meta.file"    # the config's key naming the playlist table
DISC_PATH = "file:///vfs/"             # how the config spells the disc's root
TABLE_MOST = 1 << 20                   # bytes: a playlist table bigger than this isn't one (The Dark Knight's: 6 KB)
WORD_SPLIT = "_"                       # between an authoring name's words ("WRN_Europe")
FILM_NAME = "feature"                  # the film's own name; with more words, a copy of it ("Feature_JPN")
MACHINERY = {"wrn": "warning", "warning": "warning", "logo": "logo", "menu": "menu", "menus": "menu",
             "dub": "card", "lang": "menu"}   # (a name's first word: the menu's own, never an extra)


def table_path(root):
    """The playlist table's path a disc's onQ config names, or None: no config, no such key, or a path off the disc.

    Example: The Dark Knight's "app.playlist-meta.file=file:///vfs/BDMV/JAR/00003/playlists.xml"."""
    try:
        with open(os.path.join(root, "BDMV", "JAR", CONFIG), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        key, _eq, value = line.partition("=")
        if key.strip() == META_KEY and value.strip().startswith(DISC_PATH):
            rel = value.strip()[len(DISC_PATH):]
            if ".." in rel.split("/"):
                return None
            return os.path.join(root, *rel.split("/"))
    return None


def table_rows(path):
    """A playlist table's rows: [(name, playlist number)] in its order, or None when the file isn't one (unreadable,
    too big, not XML, no <playlist> rows). A row without a name or a number is left out."""
    try:
        if os.path.getsize(path) > TABLE_MOST:
            return None
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    rows = [(p.get("name"), p.get("id")) for p in root.iter("playlist")]
    rows = [(name, int(num)) for name, num in rows if name and num and num.isdigit()]
    return rows or None


def table_model(rows):
    """What a playlist table's names say, as bdmodel.model_entries' model: the film the one row named exactly
    FILM_NAME (none if no row or several are), the menu's own (machinery) each row whose first word MACHINERY has.
    Every other row is left to the scan, its copies of the film ("Feature_JPN") too: a name never guesses more."""
    first = lambda name: name.split(WORD_SPLIT)[0].lower()
    films = [num for name, num in rows if name.lower() == FILM_NAME]
    return {"film": {"num": films[0]} if len(films) == 1 else None, "titles": [],
            "machinery": [(num, MACHINERY[first(name)]) for name, num in rows if first(name) in MACHINERY]}


def onq_film(root, read=None, crops=None):
    """A film disc's titles as its onQ playlist table names them (The Dark Knight 4K): (entries, texts), the shape
    of menu_project() and menu_texts(), for project_labels -- its film and the menu's own (table_model). read and
    crops: as the other readers take them, unused (no button pictures read). ([], {}) for another kind of disc,
    said why (nothing_read)."""
    path = table_path(root)
    if path is None:
        return nothing_read(READER, N_log("no onQ config naming a playlist table")) or ([], {})
    rows = table_rows(path)
    if not rows:
        return nothing_read(READER, N_log("its playlist table unreadable"), theirs=True) or ([], {})
    pl = playlists(root)
    clips_of, length = playlist_readers(root, pl)
    return model_entries(table_model(rows), clips_of, length=length, pieces=playlist_pieces(root, pl))
