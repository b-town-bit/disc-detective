"""A library made by an earlier release opens in this one: library_open brings its tables up to date, and what you
saved in it (your labels) comes through as yours.

Each released library shape is written out here exactly as that release made it, so a later schema change that
forgets its upgrade step fails here, not on someone's library. When a release changes the schema, add its shape."""
import sqlite3

from disc_detective import core, scan

H = "4EF58F525A245EAA70976876E3F563A7"

# The library as 0.4 made it (v0.4's LIBRARY_SCHEMA, with the columns its library_open added: titles.tracks,
# discs.tmdb).
LIBRARY_0_4 = """
CREATE TABLE discs (
    hash TEXT PRIMARY KEY, format TEXT, label TEXT, mastered TEXT, provider TEXT, kind TEXT,
    stream_files TEXT, newest_mtime REAL, root_entries TEXT,
    status TEXT, best_guess TEXT, identified_by TEXT, imdb_id TEXT,
    truth TEXT, notes TEXT, first_seen TEXT, last_seen TEXT, tool_version TEXT, tmdb TEXT);
CREATE TABLE titles (
    hash TEXT, title_id TEXT, role TEXT, duration REAL, chapters INT, episode_index INT,
    note TEXT, name TEXT, clips TEXT, tracks TEXT, PRIMARY KEY (hash, title_id));
CREATE TABLE evidence (hash TEXT, path TEXT, data BLOB, PRIMARY KEY (hash, path));
CREATE TABLE labels (
    hash TEXT, title_id TEXT, type TEXT, title TEXT, season INT, episode INT, updated TEXT,
    PRIMARY KEY (hash, title_id));
CREATE TABLE suggested (
    hash TEXT, title_id TEXT, type TEXT, title TEXT, season INT, episode INT, at TEXT,
    PRIMARY KEY (hash, title_id));
CREATE TABLE credits (imdb_id TEXT, person TEXT, character TEXT, job TEXT, source TEXT);
CREATE INDEX ix_credits_film ON credits(imdb_id);
CREATE TABLE credits_fetched (imdb_id TEXT PRIMARY KEY, source TEXT, fetched TEXT);
INSERT INTO discs (hash, format, kind, best_guess) VALUES ('{h}', 'bluray', 'tv', 'Chuck (2007) S2 D2');
INSERT INTO labels VALUES ('{h}', '00020.mpls', 'Extra', 'Gag Reel', NULL, NULL, '2026-12-14T13:31:39');
INSERT INTO labels VALUES ('{h}', '00012.mpls', 'Episode', 'Chuck Versus the Seduction', 2, 3, '2026-12-14T13:31:39');
""".format(h=H)


def columns(con, table):
    return {r[1] for r in con.execute("PRAGMA table_info(%s)" % table)}


def test_a_0_4_library_opens_with_its_labels_still_yours(tmp_path):
    """A 0.4 library opened by 0.5 (checked by hand on Chuck S2 D2 at the 0.5 release): labels.source added, the
    new tables made (film_language, clip_prints), both labels kept as they were and still yours -- so a later
    Detect titles reading the menus otherwise leaves them be."""
    path = str(tmp_path / "library.sqlite")
    old = sqlite3.connect(path)
    old.executescript(LIBRARY_0_4)
    old.close()

    con = core.library_open(path)
    assert "source" in columns(con, "labels")
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"film_language", "clip_prints"} <= tables
    mine = core.get_labels(con, H)
    assert mine == {"00020.mpls": {"type": "Extra", "title": "Gag Reel", "season": None, "episode": None},
                    "00012.mpls": {"type": "Episode", "title": "Chuck Versus the Seduction", "season": 2, "episode": 3}}
    assert not scan.save_menu_label(con, H, mine, "00020.mpls", {"type": "Featurette", "title": "Bloopers"})
    assert core.get_labels(con, H)["00020.mpls"]["title"] == "Gag Reel"
    con.close()
    core.library_open(path).close()                     # (opened again: nothing left to add, no error)
