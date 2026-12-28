"""Whole investigations on fake discs, the way the app and the command line run them."""
import json
import os
import struct
import subprocess
import sys

import pytest

from disc_detective import core
import fixtures

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(disc, tmp_path, **kw):
    args = core.default_args(**kw)
    args.tmp_out = str(tmp_path / "tmp")
    args.library = core.library_open(args.db)
    try:
        return core.identify(disc, args), args
    finally:
        args.library.close()


def test_tv_bluray(tmp_path, imdb_dir):
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED_S1_D1"))
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    assert rep["kind"] == "tv"
    eps = sorted((t for t in rep["titles"] if t["role"] == "episode"), key=lambda t: t["episode_index"])
    assert [t["id"] for t in eps] == ["00001.mpls", "00002.mpls", "00003.mpls", "00004.mpls"]
    roles = {t["id"]: t["role"] for t in rep["titles"]}
    assert roles["00005.mpls"] == "play-all" and roles["00006.mpls"] == "duplicate"
    top = rep["candidates"][0]
    assert core.is_probable(rep["candidates"]) and top["name"] == "Justified"
    assert any("s01e01 - Fire in the Hole" in n for n in rep["plex_names"])


def test_theDiscDB_naming_a_film_settles_a_disc_the_structure_left_unknown(tmp_path, github, imdb_dir, movie_disc,
                                                                            monkeypatch):
    """A disc whose structure says nothing sure (kind "unknown") that TheDiscDB names as a film is a film's disc,
    TheDiscDB's vote deciding. Fixed 2026-10-31 (multi-edition check: Gladiator 4K's case card said "Disc", its 22
    clips no sure feature); test added 2026-12-24 with the pre-2026-12-10 fixes."""
    classify = core.classify
    monkeypatch.setattr(core, "classify", lambda titles, fmt: ("unknown", classify(titles, fmt)[1]))
    rep, _ = run(movie_disc, tmp_path, imdb_dir=imdb_dir, no_discdb_online=True)
    assert rep["status"] == "identified (TheDiscDB)"
    assert rep["kind"] == "movie"
    assert {"kind": "movie", "weight": core.KIND_DECIDES, "by": "TheDiscDB"} in rep["kind_votes"]


def test_movie_found_in_downloaded_index(tmp_path, github, imdb_dir, movie_disc):
    rep, _ = run(movie_disc, tmp_path, imdb_dir=imdb_dir, no_discdb_online=True)
    assert rep["status"] == "identified (TheDiscDB)"
    assert rep["discdb"]["hit"]["title"] == "Test Movie Mystery"
    assert rep["best_guess"].startswith("Test Movie Mystery")


def test_your_library_remembers(tmp_path, imdb_dir):
    disc = fixtures.make_movie_bluray(str(tmp_path / "SOME_MOVIE"), minutes=118, seed=3)
    rep, args = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    assert rep["recorded"] and rep["personal_hit"] is None
    con = core.library_open(args.db)
    core.set_field(con, rep["content_hash"][:8], "truth", "Gone in 60 Seconds (2000)")
    with pytest.raises(ValueError):          # (a column name can't be bound: only truth and notes are written)
        core.set_field(con, rep["content_hash"][:8], "truth=NULL, notes", "x")
    con.close()
    rep2, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    assert rep2["status"] == "identified (your case files)"
    assert rep2["best_guess"] == "Gone in 60 Seconds (2000)"
    assert core.is_probable(rep2["candidates"]) and rep2["candidates"][0]["year"] == 2000


def test_command_line_json(tmp_path, imdb_dir):
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"), with_thumb=False)
    env = dict(os.environ, PYTHONPATH=ROOT)
    out = subprocess.run([sys.executable, "-m", "disc_detective", disc, "--json", "--offline", "--no-record",
                          "--imdb-dir", imdb_dir], capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr
    rep = json.loads(out.stdout)
    assert rep["kind"] == "tv" and rep["format"] == "Blu-ray"


def test_makemkv_log_mapping(tmp_path):
    log = open(os.path.join(os.path.dirname(__file__), "data", "makemkv_psych_disc02.txt")).read()
    mk = core.parse_makemkv_log(log)
    assert mk["disc_name"] == "PSYCH" and len(mk["titles"]) == 13
    assert mk["titles"][3]["duration"] == 42 * 60 + 47 and mk["titles"][3]["dvd_title"] == 4
    ours = [{"title_id": "Title %d" % i, "role": "episode", "duration": t["duration"]}
            for i, t in enumerate(mk["titles"], 1)]
    pairs = core.map_makemkv(mk["titles"], ours, "DVD")
    assert pairs[3][0]["title_id"] == "Title 4" and pairs[3][1] == "source"


def test_film_in_reels_is_a_film_not_tv(tmp_path, imdb_dir):
    """Chicken Run: one feature playlist of four ~21-minute reels looked like 4 episodes."""
    disc = fixtures.make_reel_movie_bluray(str(tmp_path / "CHICKEN_RUN"))
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    assert rep["kind"] == "movie"
    roles = {t["id"]: t["role"] for t in rep["titles"]}
    assert roles["00800.mpls"] == "feature"
    assert sorted(i for i, r in roles.items() if r == "part") == ["00101.m2ts", "00102.m2ts", "00103.m2ts", "00104.m2ts"]
    assert not any(r == "episode" for r in roles.values())
    assert rep["candidates"][0]["name"] == "Chicken Run" and rep["candidates"][0]["year"] == 2000
    assert rep["facts"]["feature_minutes"] == 84 and "episode_count" not in rep["facts"]
    assert rep["plex_names"][0].endswith("Chicken Run (2000).mkv")


def test_your_answer_without_a_season_means_film(tmp_path, imdb_dir):
    disc = fixtures.make_reel_movie_bluray(str(tmp_path / "MYSTERY"), name="Disc 1")
    rep, args = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    con = core.library_open(args.db)
    core.set_field(con, rep["content_hash"][:8], "truth", "Chicken Run (2000)")
    con.close()
    rep2, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    assert rep2["kind"] == "movie" and rep2["candidates"][0]["name"] == "Chicken Run"
    assert {t["id"]: t["role"] for t in rep2["titles"]}["00800.mpls"] == "feature"


def test_collection_relabels_the_films(tmp_path, imdb):
    """Short films become features (identify copies titles into the report after this)."""
    import json as _json
    disc = _json.load(open(os.path.join(os.path.dirname(__file__), "data", "wallace_gromit_titles.json")))
    titles = disc["titles"]
    coll = core.imdb_collection(imdb, [("Wallace And Gromit", False)], titles, disc["facts"])
    core.apply_collection(coll, titles)
    assert [t["id"] for t in titles if t["role"] == "feature"] == ["Title 2", "Title 3", "Title 6"]


def test_exact_pick_is_used_as_is(tmp_path, imdb_dir, imdb):
    """Picking 'Hercules (2014)' from the list must give that film, not the better-known 1997 one."""
    disc = fixtures.make_movie_bluray(str(tmp_path / "HERCULES"), minutes=95, seed=21)
    rep, args = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    pick = next(c for c in core.imdb_lookup(imdb, "Hercules") if c["year"] == 2014)
    core.set_truth(args.db, rep["content_hash"], core.truth_for(pick))
    rep2, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    top = rep2["candidates"][0]
    assert (top["name"], top["year"], top["imdb_id"]) == ("Hercules", 2014, pick["imdb_id"])
    assert rep2["plex_names"][0].endswith("Hercules (2014).mkv")


def test_a_close_call_still_gets_names_and_a_plan(tmp_path, imdb_dir):
    """Hercules 1997 vs 2014 score close: not 'confident', but the top guess is used anyway
    (you correct it with Not right?), so names, plan and picture don't wait for a click."""
    disc = fixtures.make_movie_bluray(str(tmp_path / "HERCULES"), minutes=95, seed=31)
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="HERCULES")
    assert not core.is_probable(rep["candidates"])
    assert rep["status"].startswith("best guess: Hercules (1997)")
    assert rep["match"]["name"] == "Hercules" and rep["match"]["year"] == 1997 and not rep["match"]["sure"]
    assert rep["plex_names"][0].endswith("Hercules (1997).mkv")
    assert rep["best_guess"] == "Hercules (1997)"


def test_weak_guesses_are_not_acted_on():
    weak = [{"kind": "movie", "name": "X", "year": 1990, "score": 30}]
    assert core.adopt_guess(weak) is None and core.adopt_guess([]) is None
    assert core.adopt_guess([dict(weak[0], score=50)])["name"] == "X"


def _shorts(tmp_path, imdb_dir):
    disc = fixtures.make_shorts_bluray(str(tmp_path / "WALLACE_AND_GROMIT"))
    rep, args = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="WALLACE_AND_GROMIT")
    return disc, rep, args


def films_of(rep):
    return [(t["id"], t["role"]) for t in rep["titles"] if t["role"] in ("feature", "version")]


def test_short_films_collection(tmp_path, imdb_dir):
    disc, rep, args = _shorts(tmp_path, imdb_dir)
    assert rep["kind"] == "collection" and rep["match"]["kind"] == "collection"
    top = rep["candidates"][0]
    assert [(i["title_id"], i["name"]) for i in top["items"]] == [
        ("00001.mpls", "A Grand Day Out"), ("00002.mpls", "Wallace & Gromit: The Wrong Trousers"),
        ("00003.mpls", "Wallace & Gromit: A Close Shave")]
    assert films_of(rep) == [("00001.mpls", "feature"), ("00002.mpls", "feature"), ("00003.mpls", "feature"),
                             ("00004.mpls", "version")]
    assert len(rep["plex_names"]) == 3


def test_collection_beats_one_of_its_own_shorts(tmp_path, imdb_dir):
    """The real disc also has a title no short explains, which lowers the collection's score
    below A Close Shave's on its own (its runtime matches a title exactly). The short is one of
    the collection's films, so the collection stands instead of the disc becoming that one film."""
    disc = fixtures.make_shorts_bluray(str(tmp_path / "WALLACE_AND_GROMIT"), compilation=True)
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="WALLACE_AND_GROMIT")
    assert rep["kind"] == "collection" and rep["match"]["kind"] == "collection"
    assert [i["name"] for i in rep["candidates"][0]["items"]] == [
        "A Grand Day Out", "Wallace & Gromit: The Wrong Trousers", "Wallace & Gromit: A Close Shave"]
    assert len(rep["plex_names"]) == 3


def test_confirmed_collection_rebuilds_from_its_ids(tmp_path, imdb_dir):
    disc, rep, args = _shorts(tmp_path, imdb_dir)
    films = [(i["title_id"], i["imdb_id"]) for i in rep["candidates"][0]["items"]]
    truth = core.truth_for_collection(rep["candidates"][0]["name"], films)
    assert truth.startswith("Wallace & Gromit Collection {films:00001.mpls=tt")
    core.set_truth(args.db, rep["content_hash"], truth)
    rep2, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="WALLACE_AND_GROMIT")
    assert rep2["status"] == "identified (your case files)" and rep2["kind"] == "collection"
    assert rep2["candidates"][0]["why"].startswith("your answer")
    assert [(i["title_id"], i["imdb_id"]) for i in rep2["candidates"][0]["items"]] == films
    assert rep2["best_guess"] == "Wallace & Gromit Collection"


def test_fixing_one_title_of_a_collection(tmp_path, imdb_dir):
    """The Wrong Trousers and A Close Shave run the same length: swap them, then drop one."""
    disc, rep, args = _shorts(tmp_path, imdb_dir)
    ids = {i["title_id"]: i["imdb_id"] for i in rep["candidates"][0]["items"]}
    swapped = [("00001.mpls", ids["00001.mpls"]), ("00002.mpls", ids["00003.mpls"]), ("00003.mpls", ids["00002.mpls"])]
    core.set_truth(args.db, rep["content_hash"], core.truth_for_collection("Wallace & Gromit - 3 short films", swapped))
    rep2, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="WALLACE_AND_GROMIT")
    names = {i["title_id"]: i["name"] for i in rep2["candidates"][0]["items"]}
    assert names["00002.mpls"].endswith("A Close Shave") and names["00003.mpls"].endswith("The Wrong Trousers")
    two = swapped[:2]                                    # 00003 is not a film after all
    t2 = core.truth_for_collection("Wallace & Gromit Collection", two)
    assert t2.startswith("Wallace & Gromit Collection {films:")
    core.set_truth(args.db, rep["content_hash"], t2)
    rep3, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="WALLACE_AND_GROMIT")
    roles = dict((t["id"], t["role"]) for t in rep3["titles"])
    assert roles["00001.mpls"] == roles["00002.mpls"] == "feature"
    assert roles["00003.mpls"] == "extra" and len(rep3["plex_names"]) == 2


def test_collection_names():
    assert core.collection_name("Wallace And Gromit") == "Wallace & Gromit Collection"
    assert core.collection_name("Christmas Cartoon Collection") == "Christmas Cartoon Collection"


def test_collection_answer_text():
    pt = core.parse_truth("Wallace & Gromit - 2 short films {films:Title 2=tt0104361|Title 3=tt0108598}")
    assert pt["films"] == [("Title 2", "tt0104361"), ("Title 3", "tt0108598")]
    assert pt["title"] == "Wallace & Gromit - 2 short films" and pt["season"] is None
    assert core.strip_tags("W {films:Title 2=tt1}") == "W"


def test_exact_series_name_beats_a_partial_film_match(tmp_path, imdb_dir):
    """PSYCH S1 D1: a 78-minute extended pilot and a 66-minute cut make the disc look like a
    film, and Psycho Cop Returns (80 min) fits that length - but "Psych" is exactly a
    well-known series, while every film is only a partial name match."""
    disc = fixtures.make_movie_bluray(str(tmp_path / "PSYCH"), minutes=78)
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="PSYCH")
    assert rep["kind"] == "tv" and rep["candidates"][0]["name"] == "Psych"
    assert sum(1 for t in rep["titles"] if t["role"] == "episode") == 2      # pilot cut + documentary-length
    # an exact film name stays a film: the same disc labelled CHICKEN_RUN
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="CHICKEN_RUN")
    assert rep["kind"] == "movie"


def test_a_name_is_searched_shorter_only_when_it_finds_nothing(tmp_path, imdb_dir):
    """FELLOWSHIP_OF_THE_RING_EXT_PT1 (2026-12-22): the whole label names no title, so it's searched with words off
    its end too (core.shorter_queries) and finds the film. A name that finds its title whole isn't cut: Last Man
    Standing searched as "Last Man" too found Lastman, and the show was no longer probable."""
    disc = fixtures.make_movie_bluray(str(tmp_path / "FOTR"), minutes=106)
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="FELLOWSHIP_OF_THE_RING_EXT_PT1")
    assert "Fellowship Of The Ring" in rep["search_queries"]
    assert rep["candidates"][0]["name"] == "The Lord of the Rings: The Fellowship of the Ring"
    film = fixtures.make_movie_bluray(str(tmp_path / "GONE_IN_60_SECONDS"), minutes=118, seed=3)
    rep, _ = run(film, tmp_path, imdb_dir=imdb_dir, offline=True, label="GONE_IN_60_SECONDS")
    assert rep["search_queries"] == ["Gone In 60 Seconds"]


def test_warners_menu_header_is_searched_as_the_discs_own_name(tmp_path, imdb_dir):
    """LotR UK extended part 1 (2026-12-22): its Warner menu_base.prop's header names the film ("Lord of the Rings,
    The Fellowship of the Ring DIM1 - BD01 Menu Config"), read in every scan as Sony's project name is: searched as
    the disc's own name, it finds the film where the label says nothing."""
    disc = fixtures.make_movie_bluray(str(tmp_path / "BD01"), minutes=178)
    jar = os.path.join(disc, "BDMV", "JAR", "04518")
    os.makedirs(jar)
    with open(os.path.join(jar, "menu_base.prop"), "w") as fh:
        fh.write("#####\n##### Lord of the Rings, The Fellowship of the Ring DIM1 - BD01 Menu Config ######\n")
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="BD01")
    assert "Lord of the Rings, The Fellowship of the Ring" in rep["bd_meta"]["names"]
    assert rep["candidates"][0]["name"] == "The Lord of the Rings: The Fellowship of the Ring"


def test_a_lone_films_cut_named_by_the_disc_is_its_plex_edition(tmp_path, imdb_dir):
    """LotR UK extended part 1 (2026-12-23): one film on the disc, its own name saying which cut ("... Extended
    Edition"): named as that Plex edition, not only when a disc holds two cuts. A release's packaging ("Special
    Edition") changes nothing in the film: no edition."""
    for header, ending in (("Lord of the Rings, The Fellowship of the Ring Extended Edition",
                            "(2001) {edition-Extended Edition}.mkv"),
                           ("Lord of the Rings, The Fellowship of the Ring Special Edition", "(2001).mkv")):
        disc = fixtures.make_movie_bluray(str(tmp_path / header[-16:].replace(" ", "_")), minutes=178)
        jar = os.path.join(disc, "BDMV", "JAR", "04518")
        os.makedirs(jar)
        with open(os.path.join(jar, "menu_base.prop"), "w") as fh:
            fh.write("##### %s - BD01 Menu Config ######\n" % header)
        rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, label="BD01")
        assert rep["plex_names"][0].endswith("The Fellowship of the Ring " + ending), rep["plex_names"]


def test_a_bonus_disc_is_extras_named_after_its_film_disc(tmp_path, imdb_dir):
    """SWISS_FAMILY_ROBINSON_BONUS: shaped like a TV disc (a documentary, some 20-minute pieces),
    but the label says it's the set's bonus disc: all extras, under the film disc's answer."""
    film = fixtures.make_movie_bluray(str(tmp_path / "GONE_IN_60_SECONDS"), minutes=118, seed=3)
    rep, args = run(film, tmp_path, imdb_dir=imdb_dir, offline=True, label="GONE_IN_60_SECONDS")
    assert core.is_probable(rep["candidates"]) and rep["candidates"][0]["year"] == 2000
    bonus = fixtures.make_shorts_bluray(str(tmp_path / "GONE_IN_60_SECONDS_BONUS"))
    rep2, _ = run(bonus, tmp_path, imdb_dir=imdb_dir, offline=True, label="GONE_IN_60_SECONDS_BONUS")
    assert rep2["label_parsed"]["bonus"] and rep2["extras_disc"] and rep2["kind"] == "movie"
    assert not [t for t in rep2["titles"] if t["role"] in ("feature", "episode", "version")]
    assert rep2["bonus_of"].startswith("Gone in 60 Seconds (2000) {imdb-tt")
    assert rep2["best_guess"] == "Gone in 60 Seconds (2000)"
    assert rep2["identified_by"] == "your case files (the set's film disc)"
    # with no film disc in the library: still extras, searched under the title without "Bonus"
    rep3, _ = run(bonus, tmp_path, imdb_dir=imdb_dir, offline=True, label="GONE_IN_60_SECONDS_BONUS",
                  db=str(tmp_path / "empty.sqlite"))
    assert rep3["extras_disc"] and rep3["search_queries"][0] == "Gone In 60 Seconds" and not rep3.get("bonus_of")


def test_a_short_can_premiere_on_its_own_disc(tmp_path, imdb):
    """Kung Fu Panda: Secrets of the Scroll (2016) premiered on a disc mastered in October 2015:
    a short made for the set comes out after its disc is mastered, so a year's grace."""
    disc = fixtures.make_shorts_bluray(str(tmp_path / "WALLACE_AND_GROMIT"))
    fmt, base = core.detect_format(disc)
    titles = core.parse_bluray(base)["titles"]
    core.classify(titles, fmt)
    for mastered, years in (("1994-06", [1989, 1993, 1995]), ("1993-06", [1989, 1993])):
        c = core.imdb_collection(imdb, [("Wallace And Gromit", False)], titles, {"mastered": mastered})
        assert [i["year"] for i in c["items"]] == years, mastered      # two years after: still too late


def _bd_item(clip, seconds, audio):
    """A playlist item with its tracks: a video stream, and an English audio track per audio (none: silent)."""
    video = bytes([9, 1, 0, 0x10, 0x11, 0, 0, 0, 0, 0]) + bytes([5, 0x1B, 0x61, 0, 0, 0])
    sound = bytes([9, 1, 0, 0x11, 0x00, 0, 0, 0, 0, 0]) + bytes([5, 0x81, 0x61, 0x65, 0x6E, 0x67])
    entries = video + sound * audio
    stn = struct.pack(">HH", 12 + len(entries) + 2, 0) + bytes([1, audio, 0, 0, 0, 0, 0]) + bytes(5) + entries
    head = clip.encode() + b"M2TS" + bytes([0, 1, 0]) + struct.pack(">II", 1000, 1000 + seconds * 45000)
    body = head + bytes(12) + stn
    return struct.pack(">H", len(body)) + body


def test_a_playlist_whose_tracks_change_is_two_titles(tmp_path):
    """The Dark Knight Rises' Blu-ray (2026-12-21): 00091.mpls plays its film, then 53 silent clips of
    behind-the-scenes video the menu jumps into. MakeMKV makes two titles of it where its tracks change, 00091.mpls
    (the film) and 00091.mpls(1); taken whole, the film was 13 min longer than MakeMKV's and the rip said it came
    out short. A title of each part, as MakeMKV's; a playlist whose tracks don't change stays whole."""
    def playlist(items):
        body = b"\0\0" + struct.pack(">HH", len(items), 0) + b"".join(items)
        marks = struct.pack(">H", 0)
        head = b"MPLS0200" + struct.pack(">III", 40, 44 + len(body), 0) + bytes(20)
        return head + struct.pack(">I", len(body)) + body + struct.pack(">I", len(marks)) + marks
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    (pl / "00091.mpls").write_bytes(playlist([_bd_item("00004", 9873, 2), _bd_item("00035", 1, 0),
                                              _bd_item("00036", 70, 0), _bd_item("00062", 1, 0)]))
    (pl / "00100.mpls").write_bytes(playlist([_bd_item("00004", 9873, 2)]))
    (pl / "00200.mpls").write_bytes(playlist([_bd_item("00005", 600, 2), _bd_item("00006", 600, 2)]))
    got = {t["id"]: t for t in core.parse_bluray(str(tmp_path / "BDMV"))["titles"]}
    assert sorted(got) == ["00091.mpls", "00091.mpls(1)", "00100.mpls", "00200.mpls"]
    assert round(got["00091.mpls"]["duration"]) == 9873 and got["00091.mpls"]["clip_list"] == "00004"
    assert round(got["00091.mpls(1)"]["duration"]) == 72 and got["00091.mpls(1)"]["clip_list"] == "00035,00036,00062"
    assert got["00091.mpls(1)"]["audio"] == [] and len(got["00091.mpls"]["audio"]) == 2
    assert got["00091.mpls"]["segments"] == got["00100.mpls"]["segments"]        # (the same film: a copy)
    assert round(got["00200.mpls"]["duration"]) == 1200
    assert core.playlist_of("00091.mpls(1)") == ("00091.mpls", 1) and core.playlist_of("Title 3") is None


def test_a_menu_playing_a_split_playlist_means_its_main_part():
    """Most playlists MakeMKV splits (1,591 of 1,829 in TheDiscDB, 2026-12-21) start with a few seconds of their own
    (a warning, a logo), the film the part after: "00800.mpls(1)", the plain id the warning. A menu's button plays
    the playlist, so a menu reader's "00800.mpls" means the film: every reader's playlists made the titles they
    mean (core.menus_mean), else a name landed on the warning and the film's length never fit the menu's.
    The Dark Knight Rises' film is its playlist's first part: as it is."""
    from disc_detective import scan
    titles = [{"id": "00800.mpls", "duration": 10}, {"id": "00800.mpls(1)", "duration": 7000},
              {"id": "00091.mpls", "duration": 9873}, {"id": "00091.mpls(1)", "duration": 777},
              {"id": "00200.mpls", "duration": 600}, {"id": "00016.m2ts", "duration": 1300}]
    meant = core.menus_mean(titles)
    assert meant == {"00800.mpls": "00800.mpls(1)"}
    assert core.menu_title("00800.mpls", meant) == "00800.mpls(1)" and core.menu_title("00200.mpls", meant) == "00200.mpls"
    entries = [{"name": "FPL_MainFeature", "playlist": "00800.mpls"}, {"name": "Trailer", "playlist": "00200.mpls",
                                                                       "copy_of": "00800.mpls"}]
    crops = {"00800.mpls": "picture", "00200.mpls": "its picture"}
    got, texts, crops = scan.menus_meant(titles, entries, {"00800.mpls": "Play Movie"}, crops)
    assert [e["playlist"] for e in got] == ["00800.mpls(1)", "00200.mpls"] and got[1]["copy_of"] == "00800.mpls(1)"
    assert texts == {"00800.mpls(1)": "Play Movie"} and crops == {"00800.mpls(1)": "picture", "00200.mpls": "its picture"}
    assert scan.menus_meant(titles[2:], entries, None, {}) == (entries, None, {})   # (nothing split to mean)


def test_shorts_can_run_newest_first(imdb):
    """The Kung Fu Panda Secrets disc runs its shorts newest first. Here: Loaf and Death (2008),
    A Close Shave, The Wrong Trousers, then A Grand Day Out (1989), the only 23-minute one."""
    mk = lambda i, secs: {"id": "%05d.mpls" % i, "role": "episode", "duration": secs, "segments": ((str(i), 0, 1),)}
    titles = [mk(1, 1800), mk(2, 1830), mk(3, 1860), mk(4, 23 * 60)]
    c = core.imdb_collection(imdb, [("Wallace And Gromit", False)], titles, {"mastered": "2010-01"})
    assert [i["year"] for i in c["items"]] == [2008, 1995, 1993, 1989]
    assert "newest first" in c["why"]


def test_interactual_disc_id_names_the_film(tmp_path):
    """Spider-Man (2002), disc 1: volume label DVD_VIDEO, but InterActual Player's disc.id (its
    DVD-ROM software) names the film. Any other disc.id, or none, says nothing."""
    (tmp_path / "disc.id").write_bytes(b"[InterActual]\r\nid=100000150000180000018\r\nver=1.00.02.0731\r\n"
                                       b"name=Spiderman 2002 disc 1\r\nowner=Coulumbia Tri Star Home Video\r\n")
    assert core.interactual_name(str(tmp_path)) == "Spiderman 2002 disc 1"
    lp = core.parse_label(core.interactual_name(str(tmp_path)))
    assert (lp["query"], lp["year"], lp["disc"]) == ("Spiderman", 2002, 1)
    (tmp_path / "disc.id").write_bytes(b"name=Something Else\r\n")
    assert core.interactual_name(str(tmp_path)) is None
    (tmp_path / "disc.id").unlink()
    assert core.interactual_name(str(tmp_path)) is None


def test_a_dvds_own_text_names_the_film(tmp_path):
    """Spider-Man 2: volume label DVD_VIDEO, no DVD-ROM files, but VIDEO_TS.IFO points to text
    data naming the disc; a picture format in it isn't the name (Muppets from Space's
    "MUPPETS PAN-SCAN"); no text data, no name."""
    vts = tmp_path / "VIDEO_TS"
    vts.mkdir()

    def ifo(text, sector=1):
        head = bytearray(b"DVDVIDEO-VMG" + bytes(2048 - 12))
        head[0xD4:0xD8] = sector.to_bytes(4, "big")
        txt = b"Sony" + bytes(8) + b"\x00\x01\x00\x00\x01Aen" + bytes(40) + b"\x00\x3b" + text + b"\t" + text + b"\t"
        (vts / "VIDEO_TS.IFO").write_bytes(bytes(head) + txt.ljust(2048, b"\x00"))
    ifo(b"Spider-Man 2 (Special Edition)")
    assert core.dvd_text_name(str(vts)) == "Spider-Man 2 (Special Edition)"
    assert core.parse_label(core.dvd_text_name(str(vts)))["query"] == "Spider Man 2"
    ifo(b"MUPPETS PAN-SCAN")
    assert core.dvd_text_name(str(vts)) == "MUPPETS"
    ifo(b"Anything", sector=0)
    assert core.dvd_text_name(str(vts)) is None


def test_an_editions_name_isnt_the_titles():
    """IRON_GIANT_SIGNATURE_EDITION is The Iron Giant: an edition's name goes with the EDITION,
    CUT or VERSION after it; the same words in a title stay (Ultimate Avengers, Blood Diamond)."""
    q = lambda label: core.parse_label(label)["query"]
    assert q("IRON_GIANT_SIGNATURE_EDITION") == "Iron Giant"
    assert q("ALIEN_25TH_ANNIVERSARY_EDITION") == "Alien"
    assert q("BLADE_RUNNER_FINAL_CUT") == "Blade Runner"
    assert q("ULTIMATE_AVENGERS") == "Ultimate Avengers"
    assert q("BLOOD_DIAMOND") == "Blood Diamond"
    assert q("SPIDER_MAN_2_SPECIAL_EDITION") == "Spider Man 2"            # a sequel's number stays


def test_a_shows_disc_with_no_episodes_is_its_bonus_disc():
    show = {"kind": "tv", "name": "Psych"}
    after = [{"id": "Title 2", "role": "extra", "duration": 2592}, {"id": "Title 3", "role": "junk", "duration": 26}]
    assert core.not_the_film({"kind": "unknown"}, after, show)
    # episodes on it, or already called something else: not
    assert not core.not_the_film({"kind": "unknown"}, after + [{"id": "Title 5", "role": "episode", "duration": 2592}], show)
    assert not core.not_the_film({"kind": "tv"}, after, show)
    assert not core.not_the_film({"kind": "unknown", "extras_disc": True}, after, show)
    assert not core.not_the_film({"kind": "unknown"}, [], show)


def test_a_bonus_discs_long_play_all_isnt_measured_against_the_film():
    """The Hobbit: An Unexpected Journey's theatrical bonus disc (HOBBIT_PART1, no BONUS word):
    its longest title the video blogs' 127-minute Play All, over 0.6 of the film's 169, so the
    disc was taken for one that might hold the film, and the rip plan's fallback ripped a 15-minute
    blog as the film. A Play All (or a copy) strings other titles together: never the film's
    length. Its blogs alone (15 minutes at most) are well short: the film's extras disc."""
    film = {"name": "The Hobbit: An Unexpected Journey", "year": 2012, "kind": "movie", "runtime": 169}
    blogs = [{"id": "002%02d.mpls" % n, "role": "extra", "duration": 883} for n in range(2, 12)]
    play_all = {"id": "00222.mpls", "role": "play-all", "duration": 7628}
    copy = {"id": "00225.mpls(1)", "role": "duplicate", "duration": 7628}
    assert core.not_the_film({"kind": "unknown"}, blogs + [play_all, copy], film)
    # a long extra that isn't a Play All still counts: it could be the film
    assert not core.not_the_film({"kind": "unknown"}, blogs + [dict(play_all, role="extra")], film)


def test_a_disc_with_none_of_its_film_is_its_extras_disc():
    """Speed Racer's DVD game disc (SRTMDGFF2_DES): named Speed Racer by you, but nothing on it
    is the film (its longest title 30 minutes, the film 135): the film's special-features disc.
    A 47-minute special whose one title is the special stays the film."""
    game = [{"id": "Title %d" % n, "role": "extra", "duration": d} for n, d in ((1, 397), (2, 1816), (3, 305))]
    film = {"name": "Speed Racer", "year": 2008, "kind": "movie", "runtime": 135}
    assert core.not_the_film({"kind": "unknown"}, game, film)
    assert core.not_the_film({"kind": "unknown"}, game, dict(film, runtime=None))     # (90 minutes, then)
    special = [{"id": "Title 1", "role": "extra", "duration": 47 * 60}]
    assert not core.not_the_film({"kind": "unknown"}, special, {"kind": "movie", "runtime": 47})
    # a disc the scan found the film on, or one already an extras disc: not this
    assert not core.not_the_film({"kind": "unknown"}, game + [{"id": "Title 9", "role": "feature", "duration": 8100}], film)
    assert not core.not_the_film({"kind": "movie"}, game, film)
    assert not core.not_the_film({"kind": "unknown", "extras_disc": True}, game, film)


def test_a_films_credits_as_words(tmp_path, monkeypatch):
    """The film's people (cast, characters, crew), from TMDB once, kept in your case files:
    words for reading its menus ("Hogarth Hughes", The Iron Giant's)."""
    import json
    calls = []

    def fake_get(key, path, **params):
        calls.append(path)
        if path.startswith("/find/"):
            return {"movie_results": [{"id": 10386}], "tv_results": []}
        return {"cast": [{"name": "Eli Marienthal", "character": "Hogarth Hughes"},
                         {"name": "Christopher McDonald", "character": "Kent Mansley"}],
                "crew": [{"name": "Brad Bird", "job": "Director"}]}
    monkeypatch.setattr(core, "tmdb_get", fake_get)
    db, imdb = str(tmp_path / "library.sqlite"), str(tmp_path / "imdb")
    words = core.film_credit_words("tt0129167", "KEY", home=str(tmp_path), db=db, imdb_dir=imdb)
    assert {"hogarth", "hughes", "mansley", "bird", "marienthal"} <= words
    con = core.library_open(db)
    assert ("Brad Bird", None, "director") in core.film_credits(con, "tt0129167")
    assert con.execute("SELECT source FROM credits_fetched").fetchone()[0] == "tmdb"
    calls.clear()                               # kept: no TMDB the next time, nor offline
    assert core.film_credit_words("tt0129167", None, online=False, home=str(tmp_path), db=db, imdb_dir=imdb) == words
    assert not calls
    assert core.film_credit_words(None, "KEY", db=db) == set()
    # none to be had (no key): not marked as fetched, asked again another time
    assert core.film_credits(con, "tt0000001", None, imdb, home=str(tmp_path)) == []
    assert con.execute("SELECT 1 FROM credits_fetched WHERE imdb_id='tt0000001'").fetchone() is None


def test_tmdbs_credits_are_kept_six_months_at_most(tmp_path):
    """TMDB's terms: nothing of theirs is kept over six months. Their credits older than that
    go when the library opens (fetched again when next needed); IMDb's stay."""
    import datetime
    db = str(tmp_path / "library.sqlite")
    con = core.library_open(db)
    then = (datetime.datetime.now() - datetime.timedelta(days=200)).isoformat(timespec="seconds")
    recent = datetime.datetime.now().isoformat(timespec="seconds")
    for imdb_id, source, when in (("tt1", "tmdb", then), ("tt2", "tmdb", recent), ("tt3", "imdb", then)):
        con.execute("INSERT INTO credits VALUES (?,?,?,?,?)", (imdb_id, "Somebody", None, "actor", source))
        con.execute("INSERT INTO credits_fetched VALUES (?,?,?)", (imdb_id, source, when))
    con.commit()
    con.close()
    con = core.library_open(db)
    assert sorted(r[0] for r in con.execute("SELECT imdb_id FROM credits_fetched")) == ["tt2", "tt3"]
    assert sorted(r[0] for r in con.execute("SELECT imdb_id FROM credits")) == ["tt2", "tt3"]
    con.close()


def test_tmdbs_pictures_are_kept_six_months_at_most(tmp_path):
    """TMDB's downloads in the art folder over six months old go, with the pictures made from
    them; TheDiscDB's and the disc's own stay, however old."""
    import json
    import os
    import time
    art = tmp_path / "art"
    art.mkdir()
    old = time.time() - 200 * 86400

    def put(name, source=None, aged=False):
        p = art / name
        p.write_text(json.dumps({"source": source, "what": "poster"}) if source else "x")
        if aged:
            os.utime(p, (old, old))
    put("tt1_tmdb.jpg", aged=True)                      # an old TMDB download ...
    put("tt1_tmdb.id", aged=True)
    put("tt1_342x513.png")                              # ... and the picture made from it lately
    put("tt1_342x513.json", "TMDB")
    put("tt2_342x513.png", aged=True)                   # TheDiscDB's, old
    put("tt2_342x513.json", "TheDiscDB", aged=True)
    put("tt3_tmdb.jpg")                                 # TMDB's, recent
    put("tt4_tmdb.coll", aged=True)                     # a collection lookup
    put("tmdb_movie_5.jpg", aged=True)
    put("tmdbcoll_9_342x513.png", aged=True)
    put("tmdbcoll_9_342x513.json", "TMDB", aged=True)
    put("opt_abc.jpg", aged=True)                       # the chooser's: TMDB's ...
    put("opt_abc_120x180.png")
    put("opt_abc_120x180.json", "TMDB")
    put("opt_def.jpg", aged=True)                       # ... and TheDiscDB's
    put("opt_def_120x180.json", "TheDiscDB")
    assert core.tmdb_art_expire(str(art)) == 11
    assert sorted(os.listdir(art)) == ["opt_def.jpg", "opt_def_120x180.json", "tt2_342x513.json",
                                       "tt2_342x513.png", "tt3_tmdb.jpg"]


def test_a_sweep_with_nothing_old_opens_no_file(tmp_path, monkeypatch):
    """Mulan BD, 2026-12-11: the TMDB sweep read every sidecar in the art folder (1,310) on a session's first
    scan; after an antivirus update each open is checked again, 23 s of nothing in the log. Nothing old: no
    file opened, its dates from the folder's listing."""
    import builtins
    import json
    art = tmp_path / "art"
    art.mkdir()
    for k in range(3):
        (art / ("tt%d_342x513.json" % k)).write_text(json.dumps({"source": "TMDB"}))
        (art / ("tt%d_342x513.png" % k)).write_text("x")
    (art / "tt9_tmdb.jpg").write_text("x")
    real = builtins.open

    def no_reading(file, *a, **k):
        assert not str(file).startswith(str(art)), "opened %s" % file
        return real(file, *a, **k)
    monkeypatch.setattr(builtins, "open", no_reading)
    assert core.tmdb_art_expire(str(art)) == 0
    monkeypatch.undo()
    assert len(list(art.iterdir())) == 7


def test_the_imdb_credits_index(tmp_path, monkeypatch):
    """IMDb's credits, read as they download: the well-known titles' cast and crew, searchable by
    name and by character; a film's credits from it, not TMDB, when it's there."""
    import sqlite3
    idx = sqlite3.connect(":memory:")
    idx.executescript("CREATE TABLE titles (id INTEGER PRIMARY KEY); CREATE TABLE ratings (id INTEGER PRIMARY KEY, votes INT);"
                      "INSERT INTO titles VALUES (129167), (5); INSERT INTO ratings VALUES (129167, 200000), (5, 3);")
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: idx)
    rows = {"title.principals.tsv.gz": [
                ["tt0129167", "1", "nm0547093", "actor", "\\N", '["Hogarth Hughes"]'],
                ["tt0129167", "2", "nm0083348", "director", "\\N", "\\N"],
                ["tt0129167", "3", "nm0000001", "cinematographer", "\\N", "\\N"],     # (not kept: the job)
                ["tt0000005", "1", "nm0000002", "actor", "\\N", '["Somebody"]']],        # (not kept: too few votes)
            "name.basics.tsv.gz": [["nm0547093", "Eli Marienthal"], ["nm0083348", "Brad Bird"], ["nm0000002", "X"]]}
    monkeypatch.setattr(core, "_remote_tsv", lambda name: iter(rows[name]))
    imdb = tmp_path / "imdb"
    imdb.mkdir()
    info = core.imdb_credits_build(str(imdb), log=lambda m: None)
    assert info["people"] == 2 and info["current"]
    con = core.imdb_credits_open(str(imdb))
    assert con.execute("SELECT rowid FROM people_fts WHERE people_fts MATCH 'marienthal'").fetchone()[0] == 547093
    assert con.execute("SELECT title FROM credits WHERE rowid IN (SELECT rowid FROM characters_fts "
                       "WHERE characters_fts MATCH 'hogarth')").fetchone()[0] == 129167
    con.close()
    monkeypatch.setattr(core, "tmdb_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no TMDB")))
    lib = core.library_open(str(tmp_path / "library.sqlite"))
    got = core.film_credits(lib, "tt0129167", "KEY", str(imdb), home=str(tmp_path))
    assert sorted(got) == [("Brad Bird", None, "director"), ("Eli Marienthal", "Hogarth Hughes", "actor")]
    assert lib.execute("SELECT source FROM credits_fetched").fetchone()[0] == "imdb"


def test_a_disc_named_by_its_menus(tmp_path, imdb_dir):
    """Nothing names it (a catalogue number for a label, no cover art): what its menus show,
    read as cover art is (the app's second look: menus.menu_phrases), names it, loosely
    searched ("the wan princess"), the feature's length deciding. Rush Hour / Rush Hour 2's
    double feature, its posters on its menu, was named this way."""
    disc = fixtures.make_movie_bluray(str(tmp_path / "7000077241_1"), minutes=90)
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    assert rep["status"].startswith("unidentified")
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, menu_phrases=["the wan princess"])
    assert rep["menu_ocr"] == ["the wan princess"] and "the wan princess" in rep["facts"]["cover_phrases"]
    assert rep["candidates"][0]["name"] == "The Swan Princess" and core.is_probable(rep["candidates"])


def test_same_disc_takes_the_fingerprint_again(tmp_path):
    """Before a rip or Detect titles: the disc in the drive still the one scanned, by its fingerprint taken again
    (file sizes alone): another disc, or none, isn't."""
    disc = fixtures.make_movie_bluray(str(tmp_path / "FILM"))
    fmt, base = core.detect_format(disc)
    h = core.fingerprint(fmt, base)["hash"]
    assert core.same_disc(disc, h)
    other = fixtures.make_movie_bluray(str(tmp_path / "OTHER"), minutes=120, seed=3)
    assert not core.same_disc(other, h)
    assert not core.same_disc(str(tmp_path / "EMPTY"), h)


def test_shared_files_alone_name_no_disc():
    """A disc nothing else identifies stays unidentified, though it shares files with another disc in your case
    files: those are often a studio's own (its logo and warnings, on unrelated films), not a set's."""
    rep = {"siblings": [{"hash": "1" * 32, "known_as": "21 (2008)", "label": "21", "confirmed": True,
                         "shared_files": 2, "same_mastering_day": False}], "candidates": [], "discdb": {"hit": None}}
    rep["status"] = core.status(rep, None)        # (as a scan works it out, before its best guess)
    assert "21" not in rep["status"] and rep["status"].startswith("unidentified")
    guess, why = core.best_guess(rep)
    assert guess is None or "21" not in guess


def test_the_title_the_credits_name_says_what_the_disc_is(tmp_path, imdb_dir):
    """Merlin's Apprentice (2006): two 92-minute parts read as a film's two cuts; its credits named IMDb's
    mini-series, so the disc is a show's and the parts its episodes. And the other way: credits naming a film on
    a disc shaped like episodes make it a film's. A close list settles nothing."""
    f = lambda m: m * 60 * fixtures.T45
    pls = {"00000.mpls": ([("00001", 0, 12 * fixtures.T45)], 1), "00001.mpls": ([("00011", 0, f(92))], 12),
           "00002.mpls": ([("00012", 0, f(92) + 9000)], 12)}
    disc = fixtures._bluray(str(tmp_path / "MERLINS_APPRENTICE"), pls, {"00001": 12, "00011": 92 * 60, "00012": 92 * 60 + 1})
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True)
    assert rep["kind"] == "movie"
    show = {"winner": {"imdb_id": "tt0463826", "name": "Merlin's Apprentice", "year": 2006, "type": "tvMiniSeries"},
            "by": "the end credits"}
    rep, _ = run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, credits_answer=show)
    eps = sorted((t for t in rep["titles"] if t["role"] == "episode"), key=lambda t: t["episode_index"])
    assert rep["kind"] == "tv" and rep["kind_by"] == "credits" and [t["id"] for t in eps] == ["00001.mpls", "00002.mpls"]
    assert not rep.get("credits_cuts")
    close = {"winner": None, "window": [show["winner"]], "by": None}
    assert run(disc, tmp_path, imdb_dir=imdb_dir, offline=True, credits_answer=close)[0]["kind"] == "movie"
    tv = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED_S1_D1"))
    film = {"winner": {"imdb_id": "tt0000001", "name": "A Film", "year": 2010, "type": "movie"}, "by": "the MPA card"}
    rep, _ = run(tv, tmp_path, imdb_dir=imdb_dir, offline=True, credits_answer=film)
    assert rep["kind"] == "movie" and rep["kind_by"] == "credits"
