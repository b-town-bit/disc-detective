"""The UI apart from the work (the user's, 2026-11-29: "The web developer in me needs to separate ui from function"):
the app asks serve for every scan, lookup, case-file read and drive question, and keeps only what a front end does --
its windows, its settings put as the command line's words, previews in a player, installers launched with your
consent, and formatting what it's been told. Read from app.py's own code, so a call that slips back in is caught."""
import ast
import os

import disc_detective
from disc_detective import core

APP = os.path.join(os.path.dirname(disc_detective.__file__), "app.py")

# the program's modules a front end may use, and what of them
MODULES = {
    "client": None,                     # (serve's client: how it asks)
    "core": None,                       # (checked below: helpers only)
    "i18n": None, "kinds": None, "plan": None, "theme": None,
    "naming": None,                     # (file names from plain values: no disc, data or network)
    "scan": {"detected_for", "discdb_item", "discdb_items", "found_by_menus", "menu_title_id", "short_films",
             "title_word", "NOT_IN_MENUS", "ROLE_TYPES"},             # (a report's words, not the Scan)
    "makemkv": {"MAKEMKV_SWITCHES", "makemkv_source"},                # (MakeMKV's own window's settings)
    "menus": {"CRAWL_STAGES", "Cancelled", "find_vlc", "get", "photo_of", "pressed_first", "stop_watching",
              "trace_add", "watch_title"},                            # (pictures drawn, titles watched in VLC)
    "bdmenus": {"find_ffplay", "watch_clip", "watch_playlist", "watch_vlc"},     # (titles watched in a player)
    "tools": {"BY_KEY", "LISTED", "WINGET_REPO", "choose", "folders_of", "how_to_get", "install", "keep_off_path",
              "loaded_from", "still_running", "which", "winget"},     # (installers launched, with your consent)
}
# core's helpers: none reads the case files, the data, the disc or the network
CORE = {"_dt", "_int", "_natural", "hide_secrets", "shown_cli", "adopt_guess", "ai_question", "apply_collection", "apply_labels", "best_guess",
        "clean_asin", "clean_upc", "cli_args", "data_home", "default_args", "episode_numbers", "episode_value",
        "films_by_headings", "films_to_titles", "hms", "labels_over_guess", "language_aside", "rip_language", "system_language",
        "log_dir", "logger", "makemkv_log_store", "now_iso", "parse_truth", "playlist_of", "release_date", "setup_logging", "several_films", "status", "strip_tags",
        "submission_steps", "truth_for", "truth_for_collection", "unreadable_titles", "without_lost_copies"}
# never in a front end: the work itself
NEVER = {"library_open", "imdb_open", "discdb_index_open", "identify", "fingerprint", "same_disc", "set_truth",
         "set_label", "get_labels", "update_data", "check_for_update", "known_update", "gemini_ask", "tmdb_get",
         "find_makemkvcon", "film_credits", "imdb_lookup", "episode_name", "build_packet", "find_tmdb", "thumbs_for",
         "status_hook", "progress"}


def app_tree():
    with open(APP, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def aliases(tree):
    """{name in app.py: the program's module it is} for `from . import x as y`, and the names imported from them."""
    mods, names = {}, {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module is None:
                for a in node.names:
                    mods[a.asname or a.name] = a.name
            else:
                for a in node.names:
                    names.setdefault(node.module, set()).add(a.name)
    return mods, names


def test_the_app_uses_only_what_a_front_end_may():
    tree = app_tree()
    mods, names = aliases(tree)
    wrong = sorted(set(mods.values()) - set(MODULES)) + sorted(set(names) - set(MODULES))
    assert not wrong, "the app imports the program's work: %s (ask serve instead)" % wrong
    for mod, got in names.items():
        allowed = MODULES[mod]
        assert allowed is None or got <= allowed, "from .%s: %s" % (mod, sorted(got - allowed))
    used = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in mods:
            used.setdefault(mods[node.value.id], set()).add(node.attr)
    for mod, got in used.items():
        allowed = CORE if mod == "core" else MODULES[mod]
        if mod == "core":
            got = {a for a in got if not a.isupper()}         # (its constants: words, versions, names)
        assert allowed is None or got <= allowed, "%s.%s: ask serve for it" % (mod, sorted(got - allowed))


def test_the_work_is_never_done_by_the_app():
    tree = app_tree()
    mods, _names = aliases(tree)
    core_names = {k for k, v in mods.items() if v == "core"}
    found = sorted({node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name) and node.value.id in core_names and node.attr in NEVER})
    assert not found, "the app does the work itself: %s" % found
    assert not CORE & NEVER
    for name in CORE:
        assert hasattr(core, name), "core.%s is gone: take it off the list" % name
