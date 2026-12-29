"""A Blu-ray's menus from its own files, before anything is played (no VLC, no Java): the readers, one module
per menu family (bdwarner, bdtemplate, bdstreams, bdtable, bdlayout, bdcode, bdsony, bdjive, bdjivelayers, bdonq,
bdelements) over shared steps (bdfiles,
bdsheets, bdmodel), and previews (bdwatch). This module names them for callers (__all__) and holds what spans every
reader: which one names a disc's titles (files_read), the files' words for the log (files_lines) and the names the
files give the disc (menu_file_titles). The menus' AV streams are encrypted (AACS); these files aren't."""
import os
import struct

from . import (bdcode, bdelements, bdjive, bdjivelayers, bdlayout, bdonq, bdsony, bdstreams, bdtable, bdtemplate,
               bdwarner)
from .bdcode import (  # noqa: F401 (named for callers: __all__)
    BUTTON_PLACE, CODE_AD_ROLES, CODE_EXTRA_ROLES, CODE_FILM_ROLE, CODE_ROWS_MIN, CODE_ROW_FIELDS,
    CODE_TIME_FIT, COUNT_REACH, LABEL_PLACE_MIN, LANGUAGE_LIST_MIN, NUMBER_BEFORE_GROUP, PLAY_ALL_ALONE_RE,
    PLAY_PART_RE, SETTING_WORDS_RE, button_words, code_names, code_table, code_table_film,
    menu_languages)
from .bdfiles import (  # noqa: F401 (named for callers: __all__)
    CONTENT_EXTS, FRAMEWORK_FILES, PLAYLIST_WORDS, TEMPLATE_FILES, _framework, content_files,
    crawlable, menu_program, menu_style, playlist_mentions, style_line)
from .bdfiles import nothing_read
from .bdelements import (  # noqa: F401 (named for callers: __all__)
    element_film)
from .bdjive import (  # noqa: F401 (named for callers: __all__)
    jive_film)
from .bdjivelayers import (  # noqa: F401 (named for callers: __all__)
    layers_film)
from .bdonq import (  # noqa: F401 (named for callers: __all__)
    onq_film)
from .bdlayout import (  # noqa: F401 (named for callers: __all__)
    layout_film)
from .bdmodel import (  # noqa: F401 (named for callers: __all__)
    AD_COPY_FIT, BROKEN_LENGTH, LENGTH_FIT, MENU_CARD_MAX, PAGE_SETTINGS, PIECE_BUMPER,
    TABLE_FIT, language_copies, menus_ad_text, menus_nice, menus_play_all, model_entries,
    nice, playlist_pieces, playlist_readers, playlists, project_labels, project_pieces,
    project_play_alls)
from .bdsheets import (  # noqa: F401 (named for callers: __all__)
    DARK_LETTERING, EDGE_WIDTH, READ_SCALE)
from .bdsony import (  # noqa: F401 (named for callers: __all__)
    ENTRY_RE, MENU_ID_RE, MENU_NOISE_RE, PROJECT_ENTRY_TAIL, PROJECT_NAMES, PROJECT_PAD,
    PROJECT_WORD_MAX, button_texts, menu_project, menu_texts, project_film, project_title)
from .bdstreams import (  # noqa: F401 (named for callers: __all__)
    KEY_APPEND_REACH, MENU_PAGE_PREFIX, MENU_PAGE_RE, SPRITE_INDEX_FIELDS, STRING_APPEND_INT, streams_film)
from .bdtable import (  # noqa: F401 (named for callers: __all__)
    table_film)
from .bdtemplate import (  # noqa: F401 (named for callers: __all__)
    TEMPLATE_DEPTH, template_film)
from .bdwarner import (  # noqa: F401 (named for callers: __all__)
    WB_HEADER_CODE, WB_HEADER_READ, WB_HEADER_TAIL, WB_HEADER_WORDS, WB_PAGE_HOPS, WB_TICKS,
    wb_film, wb_menu, wb_title)
from .bdwatch import (  # noqa: F401 (named for callers: __all__)
    Aacs, ClipWatch, ENCRYPTED, FFPLAY_GLOBS, MAIN_VIDEO, MMBD_DIRS,
    MMBD_NAMES, PART_START, UNIT, WATCH_MIN_HEIGHT, audio_stream, clip_encrypted,
    clip_part, clip_path, decryption_dirs, find_ffplay, mmbd_library, straight_pieces,
    watch_clip, watch_playlist, watch_size, watch_vlc)
from .i18n import N_log

__all__ = ["AD_COPY_FIT", "Aacs", "BROKEN_LENGTH", "BUTTON_PLACE", "CODE_AD_ROLES", "CODE_EXTRA_ROLES",
           "CODE_FILM_ROLE", "CODE_ROWS_MIN", "CODE_ROW_FIELDS", "CODE_TIME_FIT", "CONTENT_EXTS", "COUNT_REACH",
           "ClipWatch", "DARK_LETTERING", "EDGE_WIDTH", "ENCRYPTED", "ENTRY_RE", "FFPLAY_GLOBS", "FRAMEWORK_FILES",
           "KEY_APPEND_REACH", "LABEL_PLACE_MIN", "LANGUAGE_LIST_MIN", "LENGTH_FIT", "MAIN_VIDEO", "MENU_CARD_MAX",
           "MENU_ID_RE", "MENU_NOISE_RE", "MENU_PAGE_PREFIX", "MENU_PAGE_RE", "MMBD_DIRS", "MMBD_NAMES",
           "NUMBER_BEFORE_GROUP", "PAGE_SETTINGS", "PART_START", "PIECE_BUMPER", "PLAYLIST_WORDS",
           "PLAY_ALL_ALONE_RE", "PLAY_PART_RE", "PROJECT_ENTRY_TAIL", "PROJECT_NAMES", "PROJECT_PAD",
           "PROJECT_WORD_MAX", "READ_SCALE", "SETTING_WORDS_RE", "SPRITE_INDEX_FIELDS", "STRING_APPEND_INT",
           "TABLE_FIT", "TEMPLATE_DEPTH", "TEMPLATE_FILES", "UNIT", "WATCH_MIN_HEIGHT", "WB_HEADER_CODE",
           "WB_HEADER_READ", "WB_HEADER_TAIL", "WB_HEADER_WORDS", "WB_PAGE_HOPS", "WB_TICKS", "audio_stream",
           "button_texts", "button_words", "clip_encrypted", "clip_part", "clip_path", "code_names", "code_table",
           "code_table_film", "content_files", "crawlable", "decryption_dirs", "element_film", "files_lines", "files_read",
           "find_ffplay", "jive_film", "language_copies", "layers_film", "layout_film", "menu_file_titles", "menu_languages", "menu_program",
           "menu_project", "menu_style", "menu_texts", "project_film", "menus_ad_text", "menus_nice", "menus_play_all",
           "mmbd_library", "model_entries", "nice", "onq_film", "playlist_mentions", "playlist_pieces", "playlist_readers",
           "playlists", "project_labels", "project_pieces", "project_play_alls", "project_title", "straight_pieces",
           "streams_film", "style_line", "table_film", "template_film", "watch_clip", "watch_playlist", "watch_size",
           "watch_vlc", "wb_film", "wb_menu", "wb_title"]


def files_read(root, label=None):
    """What this program's readers get from a disc's menu files, nothing read off pictures (quick): (how many
    titles they name, which reader named them), or (0, None) when none can -- a layout of files not read yet."""
    tries = ((bdsony.READER, lambda: menu_project(root)),
             (bdwarner.READER_TV, lambda: _tv_titles(root, label)),
             (bdwarner.READER_FILM, lambda: wb_film(root)[0]),
             (bdtemplate.READER, lambda: template_film(root)[0]),
             (bdstreams.READER, lambda: streams_film(root)[0]),
             (bdlayout.READER, lambda: [e for e in layout_film(root)[0] if not e.get("machinery")]),
             (bdtable.READER, lambda: table_film(root)[0]),
             (bdcode.READER,
              lambda: [e for e in code_table_film(root)[0] if not e.get("machinery")]),   # (its logo, cards: not titles)
             (bdjive.READER, lambda: [e for e in jive_film(root)[0] if not e.get("machinery")]),
             (bdonq.READER, lambda: [e for e in onq_film(root)[0] if not e.get("machinery")]),
             (bdelements.READER, lambda: [e for e in element_film(root)[0] if not e.get("machinery")]),
             (bdjivelayers.READER, lambda: layers_film(root)[0]))
    for name, read in tries:
        try:
            found = read() or []
        except (OSError, ValueError, struct.error, IndexError) as exc:
            # (its files there but not as expected: said, never silence -- test_a_reader_that_reads_nothing_says_why)
            nothing_read(name, N_log("its files broke off: {error}"), theirs=True, error=repr(exc))
            found = []
        if found:
            return len(found), name
    return 0, None


def _tv_titles(root, label):
    """A Warner TV disc's episodes and extras (wb_menu) by its label, for files_read; [] without a label or for
    another kind of disc."""
    menu = wb_menu(root, label) if label else None
    return (menu["episodes"] + menu["titles"]) if menu else []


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


def menu_file_titles(root):
    """The names a disc's menu files give themselves, to search by beside its label and metadata: Sony's project
    (project_title), Warner's header (wb_title); [] for none. Plain files only, read in every scan (~40 ms)."""
    return [n for n in (project_title(root), wb_title(root)) if n]
