"""Disc structure: which titles are episodes, play-alls, duplicates, versions, extras."""
from disc_detective.core import classify
from disc_detective import core, naming


def T(i, vts, dur, ch, segs, audio=1):
    h, m, s = dur
    return {"id": "Title %d" % i, "group": "VTS %d" % vts, "duration": h * 3600 + m * 60 + s, "chapters": ch,
            "segments": tuple((vts,) + x for x in segs), "audio": [{"lang": "en", "kind": ""}] * audio,
            "subs": [], "video": "NTSC 4:3"}


A, B, C, D, E, F, G = [(i * 100, i * 100 + 99) for i in range(1, 8)]


def episodes(ts):
    return [t["id"] for t in ts if t["role"] == "episode"]


def test_tv_disc_with_play_alls_and_duplicates():
    # duplicate episode titles, two play-alls covering pairs of episodes, short extras
    ts = [T(1, 1, (0, 43, 8), 5, [A], 2), T(2, 1, (0, 43, 8), 5, [A], 2), T(3, 1, (0, 43, 8), 5, [A], 2),
          T(4, 2, (0, 42, 46), 5, [B]), T(5, 2, (0, 42, 22), 5, [C]), T(6, 2, (1, 25, 8), 9, [B, C]),
          T(7, 3, (0, 43, 11), 5, [D], 2), T(8, 3, (0, 43, 11), 5, [D], 2), T(9, 3, (1, 26, 18), 9, [D, E], 2),
          T(10, 3, (0, 43, 7), 5, [E], 2), T(11, 3, (0, 43, 7), 5, [E], 2)] + \
         [T(12 + i, 4, (0, 0, 46 + i * 30), 2, [(900 + i, 950 + i)]) for i in range(4)]
    kind, _ = classify(ts, "DVD")
    assert kind == "tv" and len(episodes(ts)) == 5
    roles = {t["id"]: t["role"] for t in ts}
    assert roles["Title 6"] == roles["Title 9"] == "play-all"
    assert roles["Title 2"] == roles["Title 3"] == "duplicate"


def test_play_all_of_every_episode():
    ts = [T(1, 1, (2, 48, 42), 32, [A, B, C, D], 3), T(2, 1, (0, 42, 19), 8, [A], 3), T(3, 1, (0, 42, 19), 8, [A], 3),
          T(4, 1, (0, 41, 56), 8, [B], 3), T(5, 1, (0, 42, 6), 8, [C], 3), T(6, 1, (0, 42, 19), 9, [D], 3),
          T(7, 1, (0, 0, 0), 1, [])]
    kind, _ = classify(ts, "DVD")
    assert kind == "tv" and episodes(ts) == ["Title 2", "Title 4", "Title 5", "Title 6"]
    assert ts[0]["role"] == "play-all"


def test_play_all_with_an_intro_of_its_own():
    """Wallace & Gromit's Cracking Contraptions Play All: an intro card first (2% of it), no
    gadget title has it, then each gadget's pieces in turn. A play-all all the same; a first
    piece another title plays is that title, a part of it; one as big as a part isn't an intro."""
    intro = (0, 13253)
    parts = [(60000 * i, 60000 * i + 59999) for i in range(1, 11)]     # (the intro: 2% of it all)
    ts = [T(16, 9, (0, 22, 0), 11, [intro] + parts)] + \
         [T(17 + i, 9, (0, 2, 10), 1, [p]) for i, p in enumerate(parts)]
    classify(ts, "DVD")
    assert ts[0]["role"] == "play-all" and ts[0]["note"] == "plays " + ", ".join("Title %d" % n for n in range(17, 27))
    ts.append(T(40, 9, (0, 0, 20), 1, [intro]))
    classify(ts, "DVD")
    assert ts[0]["note"].startswith("plays Title 40, Title 17")
    # a first piece of its own as big as a part (a title, not an intro): no play-all of these
    ts = [T(16, 9, (0, 24, 0), 11, [(0, 59999)] + parts)] + \
         [T(17 + i, 9, (0, 2, 10), 1, [p]) for i, p in enumerate(parts)]
    classify(ts, "DVD")
    assert ts[0]["role"] != "play-all"


def test_the_film_in_two_screens_a_few_minutes_apart():
    """The Muppet Christmas Carol: widescreen at 85.8 minutes, 4:3 at 88.9 (another transfer, no
    video shared, and no button of its own naming an edition). One film in two screens: the
    widescreen one is the film, the 4:3 one its fullscreen version (left out under Prefer
    widescreen); not two cuts. Two of one screen that far apart stay cuts."""
    wide = T(1, 1, (1, 25, 51), 20, [A])
    full = T(3, 2, (1, 28, 56), 20, [B])
    wide["video_info"], full["video_info"] = {"standard": "NTSC", "aspect": "16:9"}, {"standard": "NTSC", "aspect": "4:3"}
    wide["video"], full["video"] = "NTSC 16:9", "NTSC 4:3"
    ts = [wide, full]
    classify(ts, "DVD")
    assert (wide["role"], full["role"], full.get("edition")) == ("feature", "version", "Fullscreen")
    same = [dict(wide, role=None), dict(full, role=None, video_info=dict(wide["video_info"]), video="NTSC 16:9")]
    classify(same, "DVD")
    assert [t["role"] for t in same] == ["feature", "feature"]


def test_movie_with_alternate_version():
    ts = [T(1, 5, (1, 34, 2), 37, [F], 4), T(2, 4, (1, 34, 2), 37, [G], 4), T(3, 3, (0, 0, 0), 2, [])]
    ts[0]["video"] = "NTSC 4:3 letterboxed"
    kind, _ = classify(ts, "DVD")
    assert kind == "movie"
    assert sorted(t["role"] for t in ts) == ["feature", "junk", "version"]


def test_play_all_whose_cells_do_not_line_up():
    ts = [T(1, 1, (0, 22, 1), 6, [A]), T(2, 1, (0, 21, 59), 6, [B]), T(3, 1, (0, 22, 3), 6, [C]),
          T(4, 1, (1, 6, 3), 18, [(5000, 5100)])]
    kind, _ = classify(ts, "DVD")
    assert kind == "tv" and len(episodes(ts)) == 3 and ts[3]["role"] == "play-all"


def test_dvd_decoy_titles():
    """Shaped like the real disc: the film three times over (title sets sharing video), decoys
    that scramble its cells, and one sneaky decoy of the exact same length that's almost in order."""
    import random
    # 23 cells; a gap after cell 10 (the layer break) so even the real film has one jump
    cells = [(i * 1000 + (500 if i > 10 else 0), i * 1000 + 999 + (500 if i > 10 else 0)) for i in range(23)]
    rnd = random.Random(4)

    def title(i, order, dur):
        vts = 9 + i // 4                                  # copies live in different title sets
        return {"id": "Title %d" % i, "group": "VTS %d" % vts, "duration": dur, "chapters": 17,
                "segments": tuple((vts,) + cells[k] for k in order), "audio": [{"lang": "en", "kind": ""}] * 3,
                "subs": [], "video": "NTSC 16:9"}
    real = list(range(23))
    sneaky = list(range(23))
    sneaky[3:5] = [4, 3]                                  # same length, almost in order
    ts = [title(9, sneaky, 4805.5)]
    for i in range(10, 22):
        if i in (12, 17, 20):
            ts.append(title(i, real, 4805.5))
        else:
            order = list(range(23))
            rnd.shuffle(order)
            ts.append(title(i, order, 4400 + 31 * i))
    ts.append(title(30, [0], 30))
    kind, ob = classify(ts, "DVD")
    assert kind == "movie"
    assert ob == {"decoys": 10, "copies": 2, "picked": "Title 12", "sure": True}
    roles = {t["id"]: t["role"] for t in ts}
    assert roles["Title 12"] == "feature" and roles["Title 9"] == "decoy"
    assert roles["Title 17"] == roles["Title 20"] == "duplicate"


def test_dvd_decoys_that_run_in_order_through_half_the_film():
    """The Sorcerer's Apprentice: besides scrambled decoys, a set of titles that run their cells
    in order but through half the video the film needs (3.4 Mbps for 109 minutes, copied in
    several title sets). The real film is the one in order through all of it."""
    import random
    big = [(i * 100000, i * 100000 + 99999) for i in range(20)]
    small = [(i * 50000, i * 50000 + 49999) for i in range(20)]
    rnd = random.Random(7)

    def title(i, vts, cells, dur=6540.2):
        return {"id": "Title %d" % i, "group": "VTS %d" % vts, "duration": dur, "chapters": 23,
                "segments": tuple((vts,) + c for c in cells), "audio": [{"lang": "en", "kind": ""}] * 3,
                "subs": [], "video": "NTSC 16:9"}
    ts = [title(4, 2, small), title(5, 2, small), title(10, 4, small)]           # half the video, in order
    for i in range(13, 20):
        order = big[:]
        rnd.shuffle(order)
        ts.append(title(i, 5 + i, order, 6400 + 20 * i))                         # scrambled
    ts.append(title(35, 10, big))                                                  # the film
    kind, ob = classify(ts, "DVD")
    roles = {t["id"]: t["role"] for t in ts}
    assert ob["picked"] == "Title 35" and ob["sure"] and roles["Title 35"] == "feature"
    assert roles["Title 4"] == roles["Title 10"] == "decoy"
    assert roles["Title 5"] == "decoy"                  # a copy of a decoy (Title 4's video) is one too


def test_ordinary_movie_is_not_called_protected():
    t = lambda i, d, ch: {"id": "Title %d" % i, "group": "VTS 1", "duration": d, "chapters": ch,
                         "segments": ((1, i * 10, i * 10 + 9),), "audio": [], "subs": [], "video": ""}
    ts = [t(1, 5400, 28), t(2, 5400, 28), t(3, 600, 2)]           # feature + full-screen version
    kind, ob = classify(ts, "DVD")
    assert kind == "movie" and not ob


def test_discdb_main_movie_decides_the_feature():
    """WALL·E UCE: four film-length playlists, TheDiscDB names one main movie. The near-identical
    ones are alternate versions, a 6.5 h maximizer is set aside, and the named copy of a
    duplicated short (Burn·E) is the one kept."""
    def t(i, mins, role, note="", clips=None):
        return {"id": i, "duration": mins * 60, "role": role, "note": note, "clip_list": clips}
    titles = [t("00081.mpls", 98, "feature", clips="20000"), t("00089.mpls", 97, "feature"),
              t("01000.mpls", 385, "feature"), t("00038.mpls", 7.5, "extra", clips="20003"),
              t("00065.mpls", 7.5, "duplicate", "same video as 00038.mpls", clips="20003"),
              t("00039.mpls", 7.5, "duplicate", "same video as 00038.mpls", clips="20003"),
              t("00050.mpls", 60, "feature")]
    hit = {"titles": [{"source": "00081.mpls", "item": {"type": "MainMovie", "title": "Wall·E"}},
                      {"source": "00065.mpls", "item": {"type": "Extra", "title": "Burn·E"}},
                      {"source": "20003.m2ts", "item": {}}, {"source": "00089.mpls", "item": {}}]}
    core.discdb_roles(titles, hit)
    role = {x["id"]: x["role"] for x in titles}
    assert role == {"00081.mpls": "feature", "00089.mpls": "version", "01000.mpls": "junk",
                    "00038.mpls": "duplicate", "00065.mpls": "extra", "00039.mpls": "duplicate",
                    "00050.mpls": "extra"}
    assert titles[5]["note"] == "same video as 00065.mpls"
    assert core.discdb_roles(titles, {"titles": [{"source": "00081.mpls", "item": {}}]}) == []   # no main named


def test_one_part_of_a_film_is_named_as_its_part():
    """The LotR UK extended set: the film over two discs (FELLOWSHIP_OF_THE_RING_EXT_PT1), each disc's feature named
    "- pt1" / "- pt2", Plex's way, so the two rips stack as one film. Which part: the dialogue's (where its words
    fall), never the disc's name ("Part 1" can be a film's own); no dialogue, none."""
    lotr = {"kind": "movie", "name": "The Lord of the Rings: The Fellowship of the Ring", "year": 2001, "imdb_id": "tt0120737"}
    names = naming.plex_names(lotr, part=1)
    assert names[0].endswith("(2001) {imdb-tt0120737}/The Lord of the Rings - The Fellowship of the Ring (2001) - pt1.mkv")
    args = core.cli_args([])
    assert core.film_part(args) is None
    args.credits_answer = {"winner": lotr, "part": 2}
    assert core.film_part(args) == 2
    assert naming.plex_names(lotr)[0].endswith("Fellowship of the Ring (2001).mkv")


def test_a_lone_films_cut_and_part_name_it_together():
    """LotR UK extended part 1 (2026-12-23): a disc of one cut of one film, in parts. The cut a name gives is its
    Plex edition (cut words only: a release's packaging isn't one, nor a cut the film's own name holds); its part
    goes after it, Plex's order ("{edition-Extended Edition} - pt1"), so the two discs stack as one edition. A disc
    of several cuts holds whole films: no part on them."""
    assert core.cut_in("The Fellowship of the Ring: Extended Edition") == "Extended Edition"
    assert core.cut_in("BLADE_RUNNER_DIRECTORS_CUT") == "Director's Cut"
    assert core.cut_in("Bambi Diamond Edition") is None and core.cut_in("SPECIAL_EDITION") is None
    assert core.lone_cut([None, "Fellowship", "FOTR_EXTENDED_EDITION"], "The Fellowship of the Ring") == "Extended Edition"
    assert core.lone_cut(["Film: The Final Cut"], "Film: The Final Cut") is None


def test_a_cut_word_ending_a_name_alone_is_its_cut_filled_out_and_theatrical_is_none():
    """The Hobbit: An Unexpected Journey extended Blu-ray (2026-12-26): its own name ("...Unexpected Journey Extended")
    and label (HOBBIT_PART1_EXTENDED) end in a bare "Extended", read as no cut, so its film had no Plex edition.
    A cut word ending a name alone is the cut, filled out (Extended Edition, Unrated Cut). The theatrical cut is the
    base film (the user's): never an edition, bare or in full. Not a cut the film's own name holds (South Park)."""
    assert core.cut_in("The Hobbit: An Unexpected Journey Extended") == "Extended Edition"
    assert core.lone_cut([None, "The Hobbit: An Unexpected Journey Extended", "The Hobbit", "HOBBIT_PART1_EXTENDED"],
                         "The Hobbit: An Unexpected Journey") == "Extended Edition"
    assert core.cut_in("Drag Me to Hell (Unrated)") == "Unrated Cut" and core.cut_in("World War Z (Extended)") == \
        "Extended Edition"
    assert core.cut_in("Needful Things Theatrical") is None and core.cut_in("The Shining (U.S. Theatrical)") is None
    assert core.cut_in("Blade Runner: Theatrical Cut") is None
    assert core.lone_cut(["South Park: Bigger, Longer & Uncut"], "South Park: Bigger, Longer & Uncut") is None
    assert core.cut_in("The Extended Family Christmas") is None     # (not at the end: the name's own word)
    assert naming.part_tail("Extended Edition - pt1") == ("Extended Edition", 1)
    assert naming.part_tail("pt2") == ("", 2)
    # however a label writes it (the user's "Extended Edition - part 1", 2026-12-23): one part, written back as "pt1"
    for said, part in (("Extended Edition - part 1", 1), ("Extended Edition, Part Two", 2), ("Extended: part II", 2),
                       ("Extended Edition pt. 3", 3), ("Part One", 1)):
        assert naming.part_tail(said)[1] == part, said
    assert naming.part_tail("Departure 2") == ("Departure 2", None)
    # but never the film's own: Deathly Hallows' "Part 1" is its name (its own disc split again would be "pt2")
    hp = "Harry Potter and the Deathly Hallows: Part 1"
    assert naming.part_tail("Harry Potter and the Deathly Hallows - Part 1", hp) == ("Harry Potter and the Deathly Hallows - Part 1", None)
    assert naming.part_tail("Harry Potter and the Deathly Hallows - Part 1 - pt2", hp)[1] == 2
    lotr = {"kind": "movie", "name": "The Lord of the Rings: The Fellowship of the Ring", "year": 2001, "imdb_id": "tt0120737"}
    names = naming.plex_names(lotr, sources=["00100.mpls"], editions={"00100.mpls": "Extended Edition"}, part=1)
    assert names[0].endswith("/The Lord of the Rings - The Fellowship of the Ring (2001) {edition-Extended Edition} - pt1.mkv")
    two = naming.plex_names(lotr, sources=["a", "b"], editions={"a": "Extended Edition", "b": "Theatrical Edition"}, part=1)
    assert not [n for n in two if " - pt" in n]


def test_two_main_movies_become_plex_editions():
    """The Iron Giant Signature Edition: TheDiscDB names both cuts; each gets its own Plex edition
    so the second rip doesn't overwrite the first."""
    titles = [{"id": "00099.mpls", "duration": 5398, "role": "feature", "note": ""},
              {"id": "00100.mpls", "duration": 5199, "role": "feature", "note": ""}]
    hit = {"titles": [{"source": "00099.mpls", "item": {"type": "MainMovie", "title": "The Iron Giant: Signature Edition"}},
                      {"source": "00100.mpls", "item": {"type": "MainMovie", "title": "The Iron Giant: Theatrical Edition"}}]}
    core.discdb_roles(titles, hit)
    eds = core.editions(titles, "The Iron Giant")
    assert eds == {"00099.mpls": "Signature Edition", "00100.mpls": "Theatrical Edition"}
    names = naming.plex_names({"kind": "movie", "name": "The Iron Giant", "year": 1999, "imdb_id": "tt0129167"},
                            sources=list(eds), editions=eds)
    assert len({n.split(" -> ")[1] for n in names}) == 2
    assert names[0].endswith("The Iron Giant (1999) {imdb-tt0129167}/The Iron Giant (1999) {edition-Theatrical Edition}.mkv")
    # no names from TheDiscDB: fall back to running time; one feature: no edition at all
    for t in titles:
        t.pop("discdb_title")
    assert core.editions(titles, "The Iron Giant") == {"00100.mpls": "87 Minute Cut", "00099.mpls": "90 Minute Cut"}
    assert core.editions(titles[:1], "The Iron Giant") == {}
    assert core.edition_name("Wall·E", "WALL·E") is None


def _title(i, secs, video, **vi):
    return {"id": i, "duration": secs, "chapters": 28, "role": None, "note": "", "audio": [], "subs": [],
            "group": "x", "segments": (i,), "video": video, "video_info": vi}


def test_widescreen_beats_full_screen_at_the_same_length():
    """A DVD with both versions: the 16:9 one is the feature even if the 4:3 one runs a hair
    longer; the 4:3 one is a 'Fullscreen' version (an edition if you tick it)."""
    full = _title("Title 2", 5400.4, "NTSC 4:3", standard="NTSC", aspect="4:3", letterboxed=False)
    wide = _title("Title 1", 5400.0, "NTSC 16:9", standard="NTSC", aspect="16:9", letterboxed=False)
    kind, _ = classify([full, wide], "DVD")
    assert kind == "movie" and wide["role"] == "feature" and full["role"] == "version"
    assert full["edition"] == "Fullscreen" and "fullscreen version of Title 1" in full["note"]


def test_version_labels():
    hd = {"height": 1080, "aspect": "16:9"}
    assert core.version_label({"height": 2160, "aspect": "16:9", "hdr": "HDR10"}, hd) == "4K"
    assert core.version_label(hd, {"height": 2160}) == "1080p"
    assert core.version_label(dict(hd, **{"3d": True}), hd) == "3D"
    assert core.version_label({"standard": "NTSC", "aspect": "4:3"}, {"standard": "NTSC", "aspect": "16:9"}) == "Fullscreen"
    assert core.version_label({"standard": "NTSC", "aspect": "4:3", "letterboxed": True},
                              {"standard": "NTSC", "aspect": "16:9"}) is None      # letterboxed: also widescreen
    assert core.version_label(hd, hd) is None
    assert core.video_text({"height": 2160, "scan": "p", "hdr": "HDR10", "aspect": "16:9", "codec": "HEVC"}) == \
        "2160p HDR10 16:9 HEVC"


def test_blu_ray_video_attributes():
    """PlayItem STN: one primary video stream, HEVC 2160p 23.976 HDR10; CLPI: 16:9."""
    item = bytes(32)                                       # clip name .. still time, no angles
    stn = bytearray(14)                                    # reserved, stream counts, reserved
    stn[2] = 1                                             # one primary video stream
    stn += bytes([9]) + bytes(9)                           # its stream entry
    stn += bytes([5, 0x24, (8 << 4) | 1, 1 << 4, 0, 0])    # attributes: HEVC, 2160p/23.976, HDR10
    v = core._stn_video(item + bytes(2) + bytes(stn))
    assert (v["height"], v["scan"], v["fps"], v["codec"], v["hdr"]) == (2160, "p", "23.976", "HEVC", "HDR10")
    clpi = bytearray(b"HDMV0300" + bytes(64))
    pi = 40
    clpi[12:16] = pi.to_bytes(4, "big")
    prog = bytes(4) + bytes([0, 1]) + bytes(4) + bytes(2) + bytes([1, 0]) + bytes(2) + bytes([4, 0x24, 0x81, 3 << 4, 0])
    clpi[pi:pi + len(prog)] = prog
    assert core.clpi_aspect(bytes(clpi)) == "16:9"


def _film(i, cells, audio=("en",)):
    """A title made of DVD cells (vts, first sector, last sector); 1 sector ~ 1 ms here."""
    return {"id": i, "duration": sum(b - a + 1 for _, a, b in cells) / 1000.0, "chapters": 20, "role": None,
            "note": "", "group": "VTS 6", "segments": tuple(cells), "video": "NTSC 16:9",
            "video_info": {"standard": "NTSC", "aspect": "16:9"},
            "audio": [{"lang": x, "kind": ""} for x in audio], "subs": []}


def test_the_film_with_only_some_of_its_sound_tracks_is_a_copy_of_it():
    """Thor: The Dark World (Blu-ray): 00801 plays the film's clip alone (no 0.8 s logo before it) with one of
    the film's six sound tracks, the English 2.0 Descriptive Video Service one its menus' audio setting picks.
    It was shown as a second main film, "likely another language's version": it's a copy of the film, hidden, noted
    as copies are (an empty row in Edit titles otherwise), and so are its own copies (00810, all six tracks).
    A version with an opening of its own and one sound track is still another language's version."""
    track = lambda pid, lang: {"lang": lang, "codec": "AC3", "channels": 2, "kind": "", "pid": pid}
    body = [(1000 + k, k * 600000, k * 600000 + 599999) for k in range(10)]
    film = dict(_film("00800.mpls", [(947, 0, 800)] + body), group="", video="1080p")
    film["audio"] = [track(4352 + k, lang) for k, lang in enumerate(("en", "en", "fr", "es", "pt", "en"))]
    dvs = dict(_film("00801.mpls", body), group="", video="1080p", audio=[track(4353, "en")])
    dub = dict(_film("00802.mpls", [(948, 0, 3000)] + body), group="", video="1080p", audio=[track(4354, "fr")])
    full = dict(dvs, id="00810.mpls", audio=film["audio"])
    classify([film, dvs, dub, full], "Blu-ray")
    assert (film["role"], dvs["role"], dub["role"]) == ("feature", "duplicate", "version")
    assert (full["role"], full["note"]) == ("duplicate", "same video as 00800.mpls")
    assert dvs["note"] == "same video as 00800.mpls"         # (a copy as the app shows one: "Copy of 00800.mpls")
    assert core.sound_pick(dvs, film) and not core.sound_pick(dub, film) and not core.sound_pick(film, film)


def test_translated_end_credits_are_versions_not_more_films():
    """Tangled DVD: three film titles, the same cells except the end credits. One feature (the
    first title); the others are versions. An extended cut (different scenes in the middle)
    stays a film of its own."""
    body = [(6, k * 600000, k * 600000 + 599999) for k in range(10)]      # 100 minutes of film
    t1 = _film("Title 1", body + [(6, 7000000, 7037787)])                 # credits ~38 s
    t2 = _film("Title 2", body + [(6, 7100000, 7140149)])                 # other credits ~40 s
    t3 = _film("Title 3", body + [(6, 7200000, 7240588)])
    kind, _ = classify([t3, t2, t1], "DVD")
    assert (t1["role"], t2["role"], t3["role"]) == ("feature", "version", "version")
    assert "end credits" in t2["note"] and t2["edition"] == "Alternate Credits"
    ext = _film("Title 4", body[:5] + [(6, 8000000, 8179999)] + body[5:] + [(6, 7000000, 7037787)])
    cut = _film("Title 1", body + [(6, 7000000, 7037787)])
    classify([cut, ext], "DVD")
    assert ext["role"] == "feature" and cut["role"] == "feature"         # 3 extra minutes mid-film


def test_another_language_playlist_is_named():
    body = [(6, k * 600000, k * 600000 + 599999) for k in range(10)]
    en = _film("Title 1", body + [(6, 7000000, 7037787)], audio=("en", "fr"))
    fr = _film("Title 2", body + [(6, 7100000, 7150000)], audio=("fr", "en"))
    classify([fr, en], "DVD")
    assert en["role"] == "feature" and fr["role"] == "version" and fr["edition"] == "French"


def test_blu_ray_audio_and_subtitle_languages():
    item = bytes(32)
    stn = bytearray(14)
    stn[2], stn[3], stn[4] = 1, 2, 2                       # video, two audio, two subtitle streams
    stn += bytes([9]) + bytes(9) + bytes([5, 0x1B, (6 << 4) | 1, 0, 0, 0])
    stn += bytes([9]) + bytes(9) + bytes([5, 0x86, (6 << 4) | 1]) + b"eng"
    stn += bytes([9]) + bytes(9) + bytes([5, 0x81, (3 << 4) | 1]) + b"spa"
    stn += bytes([9]) + bytes(9) + bytes([5, 0x90]) + b"fra" + bytes(1)
    stn += bytes([9, 1, 0x12, 0x01]) + bytes(6) + bytes([5, 0x90]) + b"eng" + bytes(1)   # (on this clip: its PID)
    v = core._stn_video(item + bytes(2) + bytes(stn))
    assert [(a["lang"], a["codec"], a["channels"]) for a in v["audio"]] == [("en", "DTS-HD MA", 6), ("es", "AC3", 2)]
    assert [x["lang"] for x in v["subs"]] == ["fr", "en"]
    assert [x.get("pid") for x in v["subs"]] == [None, 0x1201]


def test_picture_in_picture_copies_and_long_loops():
    """WALL·E without TheDiscDB: the film is intro + body; a PiP copy plays just the body, another
    a different intro + body; a 6.5 h playlist cycles a handful of clips. One feature."""
    def bd(i, items, **vi):
        return {"id": i, "duration": sum(o - a for _, a, o in items) / 45000.0, "chapters": 30, "role": None,
                "note": "", "group": "playlists", "segments": tuple(items), "audio": [], "subs": [],
                "video_info": dict({"height": 1080, "aspect": "16:9"}, **vi), "video": "1080p 16:9"}
    intro, body = ("00071", 0, 45000 * 10), ("20000", 0, 45000 * 5880)
    film = bd("00081.mpls", [intro, body])
    pip1 = bd("00089.mpls", [body], pip=True)
    pip2 = bd("00095.mpls", [("20001", 0, 45000 * 20), body], pip=True)
    loop = bd("01000.mpls", [("5000%d" % (k % 7), 0, 45000 * 56) for k in range(408)])
    classify([film, pip1, pip2, loop], "Blu-ray")
    assert film["role"] == "feature" and loop["role"] == "loop"
    assert pip1["role"] == pip2["role"] == "version" and pip1["edition"] == "Picture-in-Picture"


def test_a_films_extras_are_not_a_tv_season():
    """Robin Hood: Prince of Thieves: one 155-min film plus four episode-length extras (19, 32,
    50 and 60 min, 480i and 1080p). Episode-length titles that don't match each other aren't a season."""
    def t(i, mins, h, aspect):
        return {"id": i, "duration": mins * 60.0, "chapters": 5, "role": None, "note": "", "group": "playlists",
                "segments": ((i, 0, 45000 * mins * 60),), "audio": [], "subs": [], "video": "",
                "video_info": {"height": h, "aspect": aspect}}
    film = t("00033.mpls", 155, 1080, "16:9")
    extras = [t("00047.mpls", 32, 480, "4:3"), t("00049.mpls", 19.5, 480, "4:3"),
              t("00123.mpls", 60, 1080, "16:9"), t("00132.mpls", 50, 1080, "16:9")]
    kind, _ = classify([film] + extras, "Blu-ray")
    assert kind == "movie" and film["role"] == "feature" and all(x["role"] == "extra" for x in extras)
    season = [t("%05d.mpls" % k, 44 + k % 3, 1080, "16:9") for k in range(5)]          # a real season
    kind, _ = classify(season, "Blu-ray")
    assert kind == "tv"


def test_a_long_title_of_still_frames_is_not_the_film():
    """Sword in the Stone DVD: an interactive feature claims 103 minutes but has ~565 MB of video
    (0.9 Mbit/s); the 80-minute film is the feature. TheDiscDB's "01" is our Title 1."""
    def dvd(i, secs, sectors, cells):
        step = sectors // cells
        return {"id": i, "duration": secs, "chapters": 18, "role": None, "note": "", "group": "VTS 1",
                "segments": tuple((1, k * step, k * step + step - 1) for k in range(cells)), "audio": [], "subs": [],
                "video": "NTSC 16:9", "video_info": {"standard": "NTSC", "aspect": "16:9"}}
    film = dvd("Title 1", 4773, 1967442, 25)
    game = dvd("Title 34", 6204, 275948, 259)
    classify([film, game], "DVD")
    assert film["role"] == "feature" and game["role"] == "extra" and game.get("interactive")
    assert core.dvd_mbps(film) > 5 and core.dvd_mbps(game) < 1.5
    t = [dict(film, role="feature"), dict(game, role="feature")]
    core.discdb_roles(t, {"titles": [{"source": "01", "item": {"type": "MainMovie", "title": "The Sword in the Stone"}}]})
    assert t[0]["discdb_title"] == "The Sword in the Stone" and t[1]["role"] != "feature"


def test_extras_that_end_in_a_stub_cell_of_their_own():
    """Enchanted: each extra ends with a tiny cell of its own (a still before the menu), so the
    same video twice, or a play-all of short deleted scenes, still shows for what it is."""
    big = lambda i: (i * 100000, i * 100000 + 30000)
    stub = lambda i: (900000 + i * 200, 900000 + i * 200 + 186)
    ts = [T(1, 1, (1, 47, 0), 21, [big(1)]),
          T(2, 2, (0, 2, 29), 2, [big(2), stub(2)]),                     # deleted scenes: one long
          T(3, 2, (0, 1, 28), 2, [big(3), stub(3)]),                     # and two too short to list
          T(4, 2, (0, 0, 57), 2, [big(4), stub(4)]),
          T(5, 2, (0, 4, 35), 4, [big(2), big(3), big(4), stub(5)]),    # their play-all
          T(6, 2, (0, 4, 35), 4, [big(2), big(3), big(4), stub(6)]),    # and again
          T(7, 3, (0, 3, 34), 2, [big(7), stub(7)]),                     # a music video, twice
          T(8, 3, (0, 3, 34), 2, [big(7), stub(8)])]
    classify(ts, "DVD")
    role = {t["id"]: (t["role"], t["note"]) for t in ts}
    assert role["Title 5"] == ("play-all", "plays Title 2, Title 3, Title 4")
    assert role["Title 6"] == ("duplicate", "same video as Title 5")
    assert role["Title 7"][0] == "extra" and role["Title 8"] == ("duplicate", "same video as Title 7")
    assert role["Title 2"][0] == "extra" and role["Title 3"][0] == "junk"


def test_a_copy_thediscdb_names_as_the_episode_takes_its_twins_place():
    """Arrow S1 D1 (2026-12-07): 00062 and 00071 play the same clip, the scan's episode the first, the second its copy;
    TheDiscDB names 00071 "Honor Thy Father". 00071 the episode, 00062 the copy -- not two episodes, two rips of one,
    the second named after another episode."""
    ep = lambda i, role, note="": {"id": "%05d.mpls" % i, "duration": 2545, "role": role, "note": note, "clip_list": "00042"}
    titles = [ep(51, "episode"), ep(62, "episode"), ep(71, "duplicate", "same video as 00062.mpls")]
    titles[0]["clip_list"] = "00041"
    hit = {"titles": [{"source": "00071.mpls", "item": {"type": "Episode", "title": "Honor Thy Father", "season": 1, "episode": 2}}]}
    core.discdb_roles(titles, hit)
    role = {x["id"]: (x["role"], x["note"]) for x in titles}
    assert role["00071.mpls"] == ("episode", "TheDiscDB: Honor Thy Father")
    assert role["00062.mpls"] == ("duplicate", "same video as 00071.mpls")
    assert role["00051.mpls"][0] == "episode"


def test_discdb_extras_too_short_for_the_scan():
    """Muppets from Space: outtakes of 10-40 seconds the scan sets aside as junk, that TheDiscDB
    names, are extras; an ad among them still becomes a promo by its name; unnamed short clips
    stay junk."""
    t = lambda i, d, role: {"id": "Title %d" % i, "duration": d, "role": role, "note": ""}
    titles = [t(1, 5291, "feature"), t(2, 13, "junk"), t(4, 14, "junk"), t(24, 61, "junk"), t(28, 30, "junk")]
    hit = {"titles": [{"source": "01", "item": {"type": "MainMovie", "title": "Muppets from Space"}},
                      {"source": "04", "item": {"type": "Extra", "title": "Outtake: Total Recoil"}},
                      {"source": "24", "item": {"type": "Trailer", "title": "Teaser Trailer"}},
                      {"source": "28", "item": {"type": "Trailer", "title": "Previews (Columbia)"}}]}
    core.discdb_roles(titles, hit)
    core.discdb_promos(titles, hit)
    role = {x["id"]: x["role"] for x in titles}
    assert role == {"Title 1": "feature", "Title 2": "junk", "Title 4": "extra", "Title 24": "extra",
                    "Title 28": "promo"}


def test_discdb_trailers_for_other_films_are_promos():
    """Muppets from Space's DVD on TheDiscDB: Trailers named for other well-known films (The Dark
    Crystal, The Storyteller, "Labrynth" misspelt) are ads, judged as a menu's page of trailers is
    (menus.other_films): its own Theatrical Trailer and Teaser Trailer, named without the film, are
    beside them, so the other names are other films'. No film known: only the ad words."""
    t = lambda i: {"id": "Title %d" % i, "duration": 100, "role": "extra", "note": ""}
    names = {23: "Theatrical Trailer", 24: "Teaser Trailer", 25: "The Dark Crystal", 26: "Labrynth",
             27: "The Storyteller"}
    hit = {"titles": [{"source": "%02d" % i, "item": {"type": "Trailer", "title": n}} for i, n in names.items()]}
    known = {"The Dark Crystal": "The Dark Crystal", "The Storyteller": "The Storyteller"}
    titles = [t(i) for i in names]
    changed = core.discdb_promos(titles, hit, film="Muppets from Space", known_film=known.get)
    assert [x["id"] for x in changed] == ["Title 25", "Title 26", "Title 27"]
    assert {x["id"]: x["role"] for x in titles} == {"Title 23": "extra", "Title 24": "extra", "Title 25": "promo",
                                                    "Title 26": "promo", "Title 27": "promo"}
    assert "another film" in titles[2]["note"]
    # named as the menus' ads are, by the one namer, in the hit itself (Edit titles and a rip go by it);
    # TheDiscDB's own words kept beside, and a second look at the same hit finds them promos still
    items = {x["source"]: x["item"] for x in hit["titles"]}
    assert items["25"]["type"] == "Promo" and items["25"]["title"] == "The Dark Crystal"
    assert items["26"]["title"] == "Labrynth" and items["26"]["discdb"] == {"type": "Trailer",
                                                                                     "title": "Labrynth"}
    assert items["23"] == {"type": "Trailer", "title": "Theatrical Trailer"}
    titles = [t(i) for i in names]
    assert [x["id"] for x in core.discdb_promos(titles, hit, film="Muppets from Space")] == [
        "Title 25", "Title 26", "Title 27"]
    hit = {"titles": [{"source": "%02d" % i, "item": {"type": "Trailer", "title": n}} for i, n in names.items()]}
    titles = [t(i) for i in names]
    assert core.discdb_promos(titles, hit) == []                           # (no film known: as before)


def test_discdb_main_movie_that_we_called_a_duplicate():
    """Aladdin 4K UCE: 00099 and 00800 play the same film; we kept 00099 and called 00800 its
    duplicate, but TheDiscDB names 00800. It becomes the feature; 00099 the duplicate."""
    def t(i, role, note=""):
        return {"id": i, "duration": 5441, "role": role, "note": note, "clip_list": "00902,00903"}
    titles = [t("00099.mpls", "feature"), t("00731.mpls", "duplicate", "same video as 00099.mpls"),
              t("00800.mpls", "duplicate", "same video as 00099.mpls"),
              t("00730.mpls", "version", "same length as 00099.mpls")]
    core.discdb_roles(titles, {"titles": [{"source": "00800.mpls", "item": {"type": "MainMovie", "title": "Aladdin"}}]})
    role = {x["id"]: (x["role"], x["note"]) for x in titles}
    assert role["00800.mpls"][0] == "feature" and role["00099.mpls"] == ("duplicate", "same video as 00800.mpls")
    assert role["00731.mpls"] == ("duplicate", "same video as 00800.mpls") and "00800" in role["00730.mpls"][1]


def test_a_shorter_copy_made_of_the_films_pieces_is_not_another_film():
    """Finding Nemo: the feature is logos + film body + credits; a PiP mode plays only the 88-min
    body. Same film (a version), not a second 'edition'."""
    def bd(i, items, **vi):
        return {"id": i, "duration": sum(o - a for _, a, o in items) / 45000.0, "chapters": 30, "role": None,
                "note": "", "group": "playlists", "segments": tuple(items), "audio": [], "subs": [],
                "video_info": dict({"height": 1080, "aspect": "16:9"}, **vi), "video": "1080p 16:9"}
    logo, body, credits = ("00872", 0, 45000 * 60), ("00873", 0, 45000 * 5266), ("00876", 0, 45000 * 720)
    film = bd("00800.mpls", [logo, body, credits])
    pip = bd("00822.mpls", [body], pip=True)
    other = bd("00900.mpls", [("00990", 0, 45000 * 5400)])                 # a genuinely different film
    classify([film, pip, other], "Blu-ray")
    assert film["role"] == "feature" and pip["role"] == "version" and pip["edition"] == "Picture-in-Picture"
    assert other["role"] == "feature"


def test_a_season_disc_with_a_two_hour_finale_is_reread_as_episodes():
    """SMALLVILLE_SEASON_10_DISC_6: the 84-minute finale made the disc look like a film."""
    titles = [{"id": "Title 1", "duration": 7579, "role": "play-all", "note": ""},
              {"id": "Title 2", "duration": 2539, "role": "extra", "note": ""},
              {"id": "Title 3", "duration": 5040, "role": "feature", "note": ""},
              {"id": "Title 5", "duration": 1183, "role": "extra", "note": ""},
              {"id": "Title 6", "duration": 1011, "role": "extra", "note": ""}]
    assert core.as_tv(titles)
    roles = {t["id"]: t["role"] for t in titles}
    assert roles == {"Title 1": "play-all", "Title 2": "episode", "Title 3": "episode",
                     "Title 5": "extra", "Title 6": "extra"}
    assert "two episodes" in titles[2]["note"]
    core.number_episodes(titles)
    assert [t.get("episode_index") for t in titles] == [None, 1, 2, None, None]


def test_shorts_a_little_under_eighteen_minutes_are_still_episodes():
    """THE_LITTLE_RASCALS_D1: ten 1930s shorts of 17-25 min and a play-all whose cells don't
    line up with them. The 17:34 short is an episode too, so the play-all is found by length."""
    lens = [(0, 25, 1), (0, 18, 51), (0, 20, 13), (0, 17, 34), (0, 20, 56), (0, 20, 48), (0, 20, 31),
            (0, 20, 7), (0, 19, 43), (0, 20, 25)]
    ts = [T(i + 2, 1, d, 4, [(1000 + i, 1000 + i)]) for i, d in enumerate(lens)]
    total = sum(h * 3600 + m * 60 + s for h, m, s in lens)
    ts.insert(0, T(1, 1, (0, 0, total), 34, [(5000, 5001)]))
    ts.append(T(12, 1, (0, 12, 0), 2, [(6000, 6001)]))          # a 12-minute featurette stays an extra
    kind, _ = classify(ts, "DVD")
    assert kind == "tv" and len(episodes(ts)) == 10
    assert ts[0]["role"] == "play-all" and ts[-1]["role"] == "extra"


def test_a_double_episode_inside_the_play_all_is_not_another_play_all():
    """LAST_MAN_STANDING_S1_D1: the play-all plays a 43-minute title and six 21-minute ones.
    The 43-minute title is two episodes, though its length equals two of the others."""
    eps = [T(i + 5, 3, (0, 21, 30 + i), 5, [(100 * (i + 2), 100 * (i + 2) + 99)]) for i in range(6)]
    dbl = T(4, 3, (0, 42, 57), 9, [(100, 199)])
    whole = T(3, 3, (2, 52, 21), 39, [(100, 199)] + [(100 * (i + 2), 100 * (i + 2) + 99) for i in range(6)])
    ts = [whole, dbl] + eps
    kind, _ = classify(ts, "DVD")
    assert kind == "tv" and dbl["role"] == "episode" and whole["role"] == "play-all"
    assert len(episodes(ts)) == 7


def test_a_chain_pointing_past_the_end_of_the_ifo_is_skipped():
    """A broken program chain used to throw away the whole title set (all lengths 0)."""
    import struct
    d = bytearray(4 * 2048)
    d[:12] = b"DVDVIDEO-VTS"
    struct.pack_into(">I", d, 0xC8, 1)          # title table at sector 1
    struct.pack_into(">I", d, 0xCC, 2)          # chain table at sector 2
    struct.pack_into(">HHI", d, 2048, 1, 0, 11)
    struct.pack_into(">I", d, 2048 + 8, 12)
    struct.pack_into(">HH", d, 2048 + 12, 1, 1)
    pg = 2 * 2048
    struct.pack_into(">HHI", d, pg, 2, 0, 0)
    struct.pack_into(">I", d, pg + 8 + 4, 24)                 # chain 1: inside the file
    struct.pack_into(">I", d, pg + 16 + 4, 10 ** 6)           # chain 2: far past the end
    d[pg + 24 + 4:pg + 24 + 8] = bytes([0x00, 0x21, 0x30, 0xC0])   # 0:21:30 NTSC
    v = core.parse_vts(bytes(d))
    assert round(v["pgcs"][0]["duration"]) == 21 * 60 + 30 and v["pgcs"][1]["duration"] == 0


def test_firefly_bluray_two_hour_pilot_and_a_lower_resolution_featurette():
    """FIREFLYUS_D1: Serenity (86:42) has a clip of its own, so it isn't a play-all of the next
    two episodes just because the lengths add up; it's a double-length episode. The 28-minute
    480i making-of is a featurette, not an episode."""
    hd, sd = {"height": 1080}, {"height": 480}

    def P(n, secs, clips, ch, vi):
        return {"id": "%05d.mpls" % n, "group": "playlists", "duration": secs, "chapters": ch,
                "segments": tuple((c, 0, int(secs * 45000)) for c in clips), "audio": [], "subs": [],
                "video": "", "video_info": vi}
    ts = [P(1, 5202, ["00001"], 21, hd), P(2, 2564, ["00002"], 13, hd), P(3, 2635, ["00003"], 13, hd),
          P(4, 2639, ["00004"], 13, hd), P(6, 1720, ["00007"], 2, sd)]
    kind, _ = classify(ts, "Blu-ray")
    assert kind == "tv"
    assert [t["role"] for t in ts] == ["episode", "episode", "episode", "episode", "extra"]
    for t, nm in zip(ts, ["FEATURE_EP_Pilot", "FEATURE_EP_01", "FEATURE_EP_02", "FEATURE_EP_03", "TRL_BUFFY"]):
        t["authoring_name"] = nm
    core.apply_authoring_names(ts)
    assert ts[-1]["role"] == "extra" and "trailer" in ts[-1]["note"]


def test_a_film_built_from_pieces_is_the_feature_not_a_play_all():
    """Finding Nemo's Blu-ray (seamless branching): 00800 plays its opening, a title card, the 88-minute body, its
    credits and a closing piece, each a playlist of its own (00820-00826); 00802 the same with another title card
    and credits. The film, not a Play All of them: its body alone (00822, no opening, no credits) is a piece of it.
    A Play All is made entirely of other titles, none of them a film (two episodes: still one)."""
    def P(n, clips):
        secs = sum(s for _, s in clips)
        return {"id": "%05d.mpls" % n, "group": "playlists", "duration": secs, "chapters": 33 if len(clips) > 1 else 1,
                "segments": tuple((c, 0, int(s * 45000)) for c, s in clips), "audio": [{"lang": "en", "kind": ""}],
                "subs": [], "video": "", "video_info": {"height": 1080, "aspect": "16:9"}}
    opening, card, body, credits, end = ("00801", 286), ("00872", 52), ("00873", 5266), ("00876", 425), ("00877", 25)
    ts = [P(800, [opening, card, body, credits, end]), P(802, [opening, ("00878", 52), body, ("00880", 425), end]),
          P(820, [opening]), P(821, [card]), P(822, [body]), P(825, [credits]), P(826, [end])]
    kind, _ = classify(ts, "Blu-ray")
    role = {t["id"]: t["role"] for t in ts}
    assert kind == "movie" and role["00800.mpls"] == "feature" and role["00802.mpls"] == "version"
    # (each piece its place in the film, as a named title's parts say: "part 3 of 5")
    assert {t["id"]: t["note"] for t in ts[2:]}["00822.mpls"] == "part 3 of 5 of 00800.mpls, which plays it whole"
    # a piece only one language's versions play in that language, as they are; one they share, as it was
    film = [dict(id="00800.mpls", role="feature", clip_list="00801,00872,00873,00876,00877", audio=[{"pid": 0x1100}],
                 spoken={"language": "English", "code": "en", "audio": 0, "dub": False}),
            dict(id="00802.mpls", role="version", clip_list="00801,00878,00873,00880,00877",
                 audio=[{"pid": 0x1100}, {"pid": 0x1103}],
                 spoken={"language": "Canadian French", "code": "fr", "audio": 1, "dub": True, "copy_of": "x"}),
            dict(id="00827.mpls", role="segment", clip_list="00878", audio=[{"pid": 0x1100}, {"pid": 0x1103}]),
            dict(id="00822.mpls", role="segment", clip_list="00873", audio=[{"pid": 0x1100}])]
    core.pieces_spoken(film)
    assert film[2]["spoken"] == {"language": "Canadian French", "code": "fr", "audio": 1, "dub": True}
    assert "spoken" not in film[3]
    # (00802 the film but for its own title card and credits, in the same places: its language read later)
    assert ts[1]["local_of"] == "00800.mpls" and [p[:4] for p in ts[1]["own_pieces"]] == [[1, 2, 1, "00878"], [3, 4, 3, "00880"]]
    assert [p[:4] for p in ts[0]["own_pieces"]] == [[1, 2, 1, "00872"], [3, 4, 3, "00876"]]
    assert core.own_pieces(ts[1], ts[0]) == [(1, 2, 1, 2), (3, 4, 3, 4)]
    long_own = dict(ts[1], segments=ts[1]["segments"][:3] + (("00880", 0, 45000 * 900),) + ts[1]["segments"][4:])
    assert core.own_pieces(long_own, ts[0]) == []                 # (15 minutes of its own: another cut)
    # a dub's credits: the film's one piece, its two (the credits, then its card): Toy Story's Hungarian
    dub = dict(ts[0], segments=ts[0]["segments"][:3] + (("00539", 0, 45000 * 400), ("00554", 0, 45000 * 47)) +
               ts[0]["segments"][4:])
    assert core.own_pieces(dub, ts[0]) == [(3, 4, 3, 5)]
    # a scene only it has (an extended cut's): not a language's
    extended = dict(ts[0], segments=ts[0]["segments"][:3] + (("00999", 0, 45000 * 120),) + ts[0]["segments"][3:])
    assert core.own_pieces(extended, ts[0]) == []
    # a longer scene in the middle in place of the film's: a cut's (The Iron Giant's Signature Edition), not a
    # language's card, however short
    longer = dict(ts[0], segments=ts[0]["segments"][:1] + (("00999", 0, 45000 * 90),) + ts[0]["segments"][2:])
    assert core.own_pieces(longer, ts[0]) == []
    # at the end, both credits (an anime's English dub: its own after the film's): its end, free in length
    both = dict(ts[0], segments=ts[0]["segments"] + (("00998", 0, 45000 * 300),))
    assert core.own_pieces(both, ts[0]) == [(5, 5, 5, 6)]
    # a decoy's pieces the film's own, in another order: not a language's
    shuffled = dict(ts[0], segments=(ts[0]["segments"][0], ts[0]["segments"][3], ts[0]["segments"][2],
                                     ts[0]["segments"][1], ts[0]["segments"][4]))
    assert core.own_pieces(shuffled, ts[0]) == []
    # a DVD's: its cells, each as long as its playing time says
    cells = lambda *c: tuple((1, a, a + 99) for a in c)
    dvd = {"segments": cells(0, 100, 200, 300), "seg_secs": [286, 52, 5266, 425]}
    fr = {"segments": cells(0, 900, 200, 300), "seg_secs": [286, 52, 5266, 425]}
    assert core.own_pieces(fr, dvd) == [(1, 2, 1, 2)]
    assert core.own_pieces(dict(fr, seg_secs=None), dvd) == []        # (its cells' times unknown: not measured)
    assert [role[x] for x in ("00820.mpls", "00822.mpls", "00825.mpls")] == ["segment"] * 3
    assert "00800.mpls" in ts[4]["note"]
    # two episodes and their recap: a Play All still
    eps = [P(900, [("00901", 2600), ("00902", 2650)]), P(901, [("00901", 2600)]), P(902, [("00902", 2650)])]
    classify(eps, "Blu-ray")
    assert eps[0]["role"] == "play-all"
    assert core.film_of_pieces({"duration": 6054}, [{"duration": 5266}, {"duration": 286}])
    assert not core.film_of_pieces({"duration": 5250}, [{"duration": 2600}, {"duration": 2650}])


def test_a_film_cut_into_short_pieces_is_the_feature_when_other_versions_branch_from_it():
    """Beauty and the Beast's 25th anniversary Blu-ray: three versions of the film, each 18-19 pieces of 1-12
    minutes, each piece a playlist of its own; none film-length. 00800 and 00220 the same pieces in the same order
    but for some swapped like for like (another take of a scene, its titles); 00801 the special edition, its
    opening swapped and a song's scene in place of a shorter one. The film, its versions, not Play Alls: their
    pieces segments. A long Play All of episodes and the same with intros added (none swapped) still Play Alls."""
    def P(n, clips):
        return {"id": "%05d.mpls" % n, "group": "playlists", "duration": sum(s for _, s in clips),
                "chapters": len(clips), "segments": tuple((c, 0, int(s * 45000)) for c, s in clips),
                "audio": [{"lang": "en", "kind": ""}], "subs": [], "video": "",
                "video_info": {"height": 1080, "aspect": "16:9"}}
    body = [("00%03d" % (304 + 3 * k), 600 - 20 * k) for k in range(8)]
    theatrical = [("00300", 218), ("00302", 285)] + body + [("00328", 57), ("00331", 266)]
    other = [("00300", 218), ("00303", 285)] + body + [("00330", 57), ("00331", 266)]
    special = [("00301", 218), ("00302", 285)] + body + [("00329", 401)]
    pieces = {c: s for c, s in theatrical + other + special}
    ts = [P(800, theatrical), P(220, other), P(801, special)] +         [P(810 + k, [(c, s)]) for k, (c, s) in enumerate(sorted(pieces.items()))]
    kind, _ = classify(ts, "Blu-ray")
    role = {t["id"]: t["role"] for t in ts}
    assert kind == "movie"
    assert {role[x] for x in ("00800.mpls", "00220.mpls", "00801.mpls")} <= {"feature", "version"}
    # (each piece a segment of it; one too short to be anything, under a minute, junk as it was)
    assert all(role[t["id"]] == ("segment" if t["duration"] >= 60 else "junk") for t in ts[3:])
    assert core.branched_film(ts[0], ts[:3]) and core.branched_film(ts[2], ts[:3])
    # (no other version: a Play All of short pieces, however long)
    assert not core.branched_film(ts[0], ts[:1])
    # a long Play All of episodes, and another with an intro before each (nothing swapped): still Play Alls
    eps = [("00901", 2600), ("00902", 2650)]
    intros = [("00905", 40), ("00901", 2600), ("00906", 40), ("00902", 2650)]
    tv = [P(900, eps), P(903, intros), P(901, [eps[0]]), P(902, [eps[1]]), P(905, [intros[0]]), P(906, [intros[2]])]
    assert not core.branched_film(tv[0], tv[:2]) and not core.branched_film(tv[1], tv[:2])

def test_a_play_all_with_bumpers_between_its_pieces_or_a_little_less_of_each():
    """Toy Story's Blu-ray: 00012, played before its menu, is its three Sneak Peeks with a 7-second bumper before
    the first two (226 and 228, playlists of their own); 00350 "Trailers" plays its two trailers (298, 342) each
    from 5.5 s in. Both a Play All of them. Its pieces of no named title (yours or the menus') then pieces of it,
    a little less as long together too."""
    T45 = 45000

    def P(n, items):
        segs = tuple((c, a * T45, b * T45) for c, a, b in items)
        return {"id": "%05d.mpls" % n, "group": "playlists", "duration": sum(b - a for _, a, b in items),
                "chapters": 1, "segments": segs, "audio": [{"lang": "en", "kind": ""}], "subs": [], "video": "",
                "video_info": {"height": 1080, "aspect": "16:9"}, "clip_list": ",".join(c for c, _a, _b in items)}
    ts = [P(12, [("00412", 0, 7), ("00413", 0, 112), ("00414", 0, 7), ("00415", 0, 98), ("00416", 0, 105)]),
          P(226, [("00412", 0, 7)]), P(227, [("00413", 0, 112)]), P(228, [("00414", 0, 7)]),
          P(229, [("00415", 0, 98)]), P(230, [("00416", 0, 105)]),
          P(350, [("00484", 6, 97), ("00514", 6, 183)]), P(298, [("00484", 0, 97)]), P(342, [("00514", 0, 183)]),
          P(500, [("00501", 0, 5400)])]
    classify(ts, "Blu-ray")
    by = {t["id"]: t for t in ts}
    assert by["00012.mpls"]["role"] == "play-all" and by["00012.mpls"]["note"] == "plays 00227.mpls, 00229.mpls, 00230.mpls"
    assert by["00350.mpls"]["role"] == "play-all" and by["00350.mpls"]["parts"] == ["00298.mpls", "00342.mpls"]
    assert by["00226.mpls"]["role"] == "junk"
    # (a piece from too far in, a fifth of it gone: another cut, not the piece)
    cut = [P(350, [("00484", 20, 97), ("00514", 40, 183)]), P(298, [("00484", 0, 97)]), P(342, [("00514", 0, 183)])]
    classify(cut, "Blu-ray")
    assert cut[0]["role"] != "play-all"
    # its pieces named by it: a little less as long together than they are (268 s of 280), still its pieces
    named = [{"id": "00350.mpls", "clip_list": "00484,00514", "duration": 268},
             {"id": "00298.mpls", "clip_list": "00484", "duration": 97}, {"id": "00342.mpls", "clip_list": "00514", "duration": 183}]
    assert core.title_wholes(named, {"00350.mpls"}) == {"00350.mpls": ["00298.mpls", "00342.mpls"]}
    assert core.title_wholes([dict(named[0], duration=200)] + named[1:], {"00350.mpls"}) == {}


def test_the_films_pieces_move_with_the_film_its_menus_name():
    """Toy Story's: the scan's pick for the film 00035 (Flemish), its pieces "part of the feature (00035.mpls)"; its
    menus' film 00150 (English). Pieces of 00150 now, their places in it; one only 00035 plays (its own card), 00035's."""
    titles = [{"id": "00150.mpls", "role": "feature", "clip_list": "00400,00401,00402"},
              {"id": "00035.mpls", "role": "version", "clip_list": "00400,00505,00402"},
              {"id": "00100.mpls", "role": "part", "clip_list": "00400", "note": "part of the feature (00035.mpls)"},
              {"id": "00328.mpls", "role": "part", "clip_list": "00505", "note": "part of the feature (00035.mpls)"},
              {"id": "00999.mpls", "role": "part", "clip_list": "00999", "note": "part of the feature (00035.mpls)"}]
    assert core.repoint_film_pieces(titles, "00150.mpls") == 2
    assert [(t["role"], t["note"]) for t in titles[2:]] == [
        ("segment", "part 1 of 3 of 00150.mpls, which plays it whole"),
        ("segment", "part 2 of 3 of 00035.mpls, which plays it whole"),
        ("part", "part of the feature (00035.mpls)")]


def test_authoring_names_are_read_in_playlist_order(tmp_path):
    jar = tmp_path / "BDMV" / "JAR" / "10000"
    jar.mkdir(parents=True)
    (jar / "PLsInfo.txt").write_text("# Playlist name:FEATURE_EP_Pilot\np1=1\n# Playlist name:EP9 WarStories\r\n"
                                     "# Playlist name:Menu\n")
    assert core.authoring_names(str(tmp_path / "BDMV")) == ["FEATURE_EP_Pilot", "EP9 WarStories", "Menu"]


def test_discdb_series_episodes_are_episodes_whatever_their_length():
    """SHERLOCK_THE_ABOMINABLE_BRIDE: one 93-minute special, which TheDiscDB lists as an
    Episode (season 0, episode 9). It looked like a film to the structure."""
    ts = [{"id": "00800.mpls", "role": "feature", "duration": 5588, "note": ""},
          {"id": "00250.mpls", "role": "extra", "duration": 1794, "note": ""}]
    hit = {"type": "series", "titles": [
        {"source": "00800.mpls", "item": {"title": "The Abominable Bride", "type": "Episode", "season": "0", "episode": "9"}},
        {"source": "00250.mpls", "item": {"title": "Mark Gatiss - A Study in Sherlock", "type": "Featurette"}}]}
    changed = core.discdb_roles(ts, hit)
    assert ts[0]["role"] == "episode" and ts[0]["episode_index"] == 1 and ts[1]["role"] == "extra"
    assert changed == [("00800.mpls", "feature", "episode")]


def test_picture_in_picture_mode_is_never_the_feature():
    """Warner's Maximum Movie Mode (Deathly Hallows Part 1): the film with a picture-in-picture
    track, 22 minutes longer because it pauses for featurettes, with its own copies of every other
    scene. The plain film is the feature; the PiP mode is an optional version, even though longer."""
    def bd(i, clips, pip=False):
        segs = tuple((c, s, e) for c, s, e in clips)
        v = {"codec": "H.264", "height": 1080, "scan": "p", "fps": "23.976", "aspect": "16:9"}
        if pip:
            v["pip"] = True
        return {"id": "%05d.mpls" % i, "group": "playlists", "duration": sum(e - s for _, s, e in clips) / 45000,
                "chapters": 30, "segments": segs, "video_info": v, "audio": [{"lang": "en", "kind": ""}],
                "subs": [], "video": core.video_text(v)}
    n = 45000 * 60                                    # a minute in 45 kHz ticks
    film = [("%05d" % (10 + k), k * 10 * n, (k + 1) * 10 * n - 1) for k in range(15)]          # 150 min
    mmm = [seg if k % 2 else ("%05d" % (60 + k), seg[1], seg[2] + 3 * n) for k, seg in enumerate(film)]
    ts = [bd(100, film), bd(200, mmm, pip=True)]
    kind, _ = classify(ts, "Blu-ray")
    roles = {t["id"]: (t["role"], t.get("edition")) for t in ts}
    assert kind == "movie" and roles["00100.mpls"] == ("feature", None)
    assert roles["00200.mpls"] == ("version", "Picture-in-Picture")
    # Part 2's: the overlay drawn into the picture, no PiP stream, but English only where the film
    # has four languages, and 37 minutes longer (+15% or more): the same, not a longer cut
    four = [{"lang": x, "kind": ""} for x in ("en", "fr", "es", "pt")]
    long_mmm = [seg if k % 2 else ("%05d" % (60 + k), seg[1], seg[2] + 5 * n) for k, seg in enumerate(film)]
    ts = [dict(bd(100, film), audio=four), bd(200, long_mmm)]
    classify(ts, "Blu-ray")
    assert [(t["role"], t.get("edition")) for t in ts] == [("feature", None), ("version", "Picture-in-Picture")]
    # a longer cut with the film's languages stays a cut (The Iron Giant's Signature Edition)
    ts = [dict(bd(100, film), audio=four), dict(bd(200, long_mmm), audio=four)]
    classify(ts, "Blu-ray")
    assert [t["role"] for t in ts] == ["feature", "feature"]


def test_a_box_set_disc_from_thediscdb_is_a_collection(imdb):
    """TheDiscDB files a double feature under one film but names both as main movies: two Plex
    movies, each found on IMDb by its name and length. Its own versions stay versions, and a
    mislabelled extra ("Play All Deleted Scenes") is an extra. One film's cuts are not a collection."""
    hit = {"title": "The Prince of Egypt", "year": 1998, "type": "movie", "titles": [
        {"source": "00001.mpls", "item": {"title": "The Prince of Egypt", "type": "MainMovie"}},
        {"source": "00002.mpls", "item": {"title": "Shrek 2", "type": "MainMovie"}},
        {"source": "00003.mpls", "item": {"title": "The Prince of Egypt (Sing-Along Version)", "type": "MainMovie"}},
        {"source": "00004.mpls", "item": {"title": "Play All Deleted Scenes", "type": "MainMovie"}}]}
    mk = lambda i, minutes: {"id": "%05d.mpls" % i, "role": "extra", "duration": minutes * 60, "chapters": 9}
    titles = [mk(1, 99), mk(2, 93), mk(3, 101), mk(4, 12)]
    core.discdb_roles(titles, hit)
    c = core.discdb_collection(imdb, titles, hit, {"mastered": "2010-01"}, name="Double Feature Collection")
    assert c and c["kind"] == "collection" and c["source"] == "TheDiscDB"
    assert [(i["title_id"], i["name"], i["year"]) for i in c["items"]] == [
        ("00001.mpls", "The Prince of Egypt", 1998), ("00002.mpls", "Shrek 2", 2004)]
    assert all(i["imdb_id"] for i in c["items"])
    assert c["versions"] == [{"title_id": "00003.mpls", "same_as": "00001.mpls"}]
    assert next(t for t in titles if t["id"] == "00004.mpls")["role"] == "extra"
    names = core.apply_collection(c, titles)
    assert any("Shrek 2 (2004) {imdb-tt" in n for n in names) and len(names) == 2
    # one film's two cuts: editions, not a collection
    cuts = {"title": "Apollo 13", "year": 1995, "type": "movie", "titles": [
        {"source": "00001.mpls", "item": {"title": "Apollo 13 (Theatrical Cut)", "type": "MainMovie"}},
        {"source": "00002.mpls", "item": {"title": "Apollo 13 (IMAX Version)", "type": "MainMovie"}}]}
    t2 = [mk(1, 140), mk(2, 116)]
    core.discdb_roles(t2, cuts)
    assert core.discdb_collection(imdb, t2, cuts, {"mastered": "2010-01"}) is None


def test_a_collection_naming_a_copy_makes_its_twin_the_copy():
    """Wallace & Gromit: titles 6 and 7 the same video; the scan keeps 6, but the menu's Wrong
    Trousers plays 7 (6 is the Play All's way in, and jumps elsewhere played alone). The answer
    naming 7 the film: 6 is the copy now, not a film-length title no menu plays (a promo)."""
    titles = [{"id": "Title 6", "role": "feature", "note": "", "duration": 1862},
              {"id": "Title 7", "role": "duplicate", "note": "same video as Title 6", "duration": 1862},
              {"id": "Title 8", "role": "duplicate", "note": "same video as Title 6", "duration": 1862}]
    # (the answer's same-length titles, versions as a rule: this one's the same video, a copy)
    c = {"kind": "collection", "items": [{"title_id": "Title 7", "imdb_id": "tt0108598",
                                          "name": "Wallace & Gromit: The Wrong Trousers", "year": 1993}],
         "versions": [{"title_id": "Title 6", "same_as": "Title 7"}, {"title_id": "Title 8", "same_as": "Title 7"}]}
    core.apply_collection(c, titles)
    assert [(t["role"], t["note"]) for t in titles] == [
        ("duplicate", "same video as Title 7"), ("feature", "film 1: Wallace & Gromit: The Wrong Trousers (1993)"),
        ("duplicate", "same video as Title 7")]


def test_the_copy_the_menus_play_is_the_original():
    """Of two titles of one video, the one the menus play is the original when they never play
    the other (Wallace & Gromit's Wrong Trousers: title 7; title 6 its Play All's way in): roles
    swap, and the scan's guesses follow. Both played (a commentary's Play), neither: as it was."""
    titles = [{"id": "Title 6", "role": "feature", "note": "short film 3", "episode_index": 3},
              {"id": "Title 7", "role": "duplicate", "note": "same video as Title 6"},
              {"id": "Title 8", "role": "duplicate", "note": "same video as Title 6"}]
    rep = {"titles": titles, "candidates": [{"kind": "collection", "items": [{"title_id": "Title 6"}],
                                             "versions": [{"title_id": "Title 9", "same_as": "Title 6"}]}],
           "plex_names": ["Title 6        -> A Close Shave (1995)/A Close Shave (1995).mkv"]}
    assert core.prefer_played(rep, {"Title 7"}) == {"Title 6": "Title 7"}
    assert [(t["id"], t["role"], t["note"]) for t in titles] == [
        ("Title 6", "duplicate", "same video as Title 7"), ("Title 7", "feature", "short film 3"),
        ("Title 8", "duplicate", "same video as Title 7")]
    assert titles[1]["episode_index"] == 3 and "episode_index" not in titles[0]
    assert rep["candidates"][0]["items"][0]["title_id"] == "Title 7"
    assert rep["candidates"][0]["versions"][0]["same_as"] == "Title 7"
    assert rep["plex_names"] == ["Title 7        -> A Close Shave (1995)/A Close Shave (1995).mkv"]
    # both played (The Iron Giant's), or neither: nothing moves
    twins = lambda: {"titles": [{"id": "Title 1", "role": "feature", "note": ""},
                                {"id": "Title 4", "role": "duplicate", "note": "same video as Title 1"}]}
    for played in ({"Title 1", "Title 4"}, set(), {"Title 1"}):
        r = twins()
        assert core.prefer_played(r, played) == {} and r["titles"][0]["role"] == "feature"
    # copies the menus all play: the one they call the feature is the film's (Order of the Phoenix's
    # Play Movie, 00060; its Play Movie with Focus Points 00059, read first; the scan's pick, 00000)
    r = {"titles": [{"id": "00000.mpls", "role": "feature", "note": ""},
                    {"id": "00059.mpls", "role": "duplicate", "note": "same video as 00000.mpls"},
                    {"id": "00060.mpls", "role": "duplicate", "note": "same video as 00000.mpls"}]}
    core.prefer_played(r, {"00059.mpls", "00060.mpls"}, feature="00060.mpls")
    assert [(t["id"], t["role"], t["note"]) for t in r["titles"]] == [
        ("00000.mpls", "duplicate", "same video as 00060.mpls"), ("00059.mpls", "duplicate", "same video as 00060.mpls"),
        ("00060.mpls", "feature", "")]


def test_the_discs_program_on_the_scan():
    """What the disc's program says its menus do, before any VLC (menus.program_map): Wallace &
    Gromit's Wrong Trousers button plays title 7, its Play All goes on from title 1 into title 6
    (the same video, only that chain reaches it). Title 7 is the original; the Play All plays 2, 3
    and 7. A run going on into a title a button plays itself (Enchanted's deleted scenes, into
    the film) or into a bumper isn't the play-all's."""
    titles = [{"id": "Title 1", "role": "play-all", "note": "plays Title 2, Title 3"},
              {"id": "Title 2", "role": "feature", "note": ""}, {"id": "Title 3", "role": "feature", "note": ""},
              {"id": "Title 6", "role": "feature", "note": "short film 3"},
              {"id": "Title 7", "role": "duplicate", "note": "same video as Title 6"},
              {"id": "Title 9", "role": "junk", "note": ""}, {"id": "Title 11", "role": "play-all", "note": "plays Title 2"}]
    rep = {"titles": titles}
    where = lambda n: [{"page": [7, 26, 1], "button": n, "chapter": 1}]
    pmap = {"plays": {1: where(1), 2: where(2), 3: where(3), 7: where(4), 11: where(5)},
            "chains": {1: {"after": [], "into": 6}, 11: {"after": [9], "into": 2}}, "chained": [6, 9], "opening": []}
    core.apply_program_map(rep, pmap)
    by = {t["id"]: (t["role"], t["note"]) for t in titles}
    assert by["Title 7"] == ("feature", "short film 3") and by["Title 6"] == ("duplicate", "same video as Title 7")
    assert by["Title 1"] == ("play-all", "plays Title 2, Title 3, Title 7")
    assert by["Title 11"] == ("play-all", "plays Title 2") and rep["program_map"] is pmap
    rep2 = {"titles": [{"id": "Title 1", "role": "feature", "note": ""}]}
    core.apply_program_map(rep2, None)
    assert "program_map" not in rep2
    # what a player plays before the menu, no button offering it: previews (The Lego Movie's,
    # two taken for extras by their length); one a button plays too stays what it was
    lego = {"titles": [{"id": "Title 1", "role": "feature", "note": ""}, {"id": "Title 7", "role": "extra", "note": ""},
                       {"id": "Title 8", "role": "extra", "note": ""}, {"id": "Title 5", "role": "junk", "note": ""}]}
    core.apply_program_map(lego, {"plays": {1: where(1), 8: where(2)}, "chains": {}, "chained": [], "opening": [5, 8, 7]})
    assert [t["role"] for t in lego["titles"]] == ["feature", "promo", "extra", "promo"]
    # the short ones a run plays on its way into the film: previews (The Sorcerer's Apprentice's
    # FastPlay: sneak peeks 66, 70, 74 and 78, then the film, 35); a longer one isn't
    sorc = {"titles": [{"id": "Title 35", "role": "feature", "note": "", "duration": 6540}] +
            [{"id": "Title %d" % n, "role": r, "note": "", "duration": d}
             for n, r, d in ((66, "junk", 68), (70, "extra", 150), (74, "extra", 121), (78, "junk", 77), (57, "extra", 1320))]}
    core.apply_program_map(sorc, {"plays": {35: where(1), 66: where(2), 57: where(3)}, "opening": [],
                                  "chains": {66: {"after": [70, 74, 78], "into": 35}}, "chained": [70, 74, 78]})
    assert [t["role"] for t in sorc["titles"]] == ["feature", "promo", "promo", "promo", "promo", "extra"]


def test_the_film_is_what_the_main_menus_play_plays():
    """The scan's film, a title no button plays, while the Play on the menu the disc opens on
    plays another of a film's length: that one's the film (its name follows). With a button
    the program couldn't follow, or no one Play to go by: a doubt said, nothing changed."""
    titles = lambda: [{"id": "Title 4", "role": "feature", "note": "", "duration": 6900},
                      {"id": "Title 9", "role": "extra", "note": "", "duration": 6500},
                      {"id": "Title 12", "role": "extra", "note": "", "duration": 300}]
    pmap = {"start": [1, 2, 1], "unsure": 0, "chains": {}, "chained": [], "opening": [],
            "plays": {9: [{"page": [1, 2, 1], "button": 1, "chapter": 1}], 12: [{"page": [1, 5, 1], "button": 2, "chapter": 1}]}}
    rep = {"titles": titles(), "plex_names": ["Title 4        -> Film (2001) {imdb-tt1}/Film (2001).mkv"]}
    said = core.apply_program_map(rep, pmap)
    assert [t["role"] for t in rep["titles"]] == ["extra", "feature", "extra"] and len(said) == 1
    assert rep["plex_names"] == ["Title 9        -> Film (2001) {imdb-tt1}/Film (2001).mkv"]
    rep = {"titles": titles()}
    said = core.apply_program_map(rep, dict(pmap, unsure=2))                # (a button it couldn't follow)
    assert [t["role"] for t in rep["titles"]] == ["feature", "extra", "extra"] and "worth a look" in said[0]
    rep = {"titles": titles()}
    pmap["plays"][4] = [{"page": [1, 2, 1], "button": 2, "chapter": 1}]     # (both played: they agree enough)
    assert core.apply_program_map(rep, pmap) == [] and rep["titles"][0]["role"] == "feature"


def test_a_tv_special_disc(imdb):
    """RUDOLPH_THE_RED_NOSED_REINDEER: a 47-minute TV movie and its extras looks like a TV disc of
    two episodes, but no series has that name: the title whose length fits the special is it."""
    mk = lambda i, minutes: {"id": "Title %d" % i, "role": "episode", "duration": minutes * 60,
                             "episode_index": i, "chapters": 8}
    titles = [mk(10, 52.1), mk(11, 47.0), {"id": "Title 14", "role": "extra", "duration": 828}]
    c = core.special_on_disc(imdb, [("The Snowman Who Sang", False)], titles, {"mastered": "2018-09"})
    assert c and (c[0]["name"], c[0]["year"]) == ("The Snowman Who Sang", 1964)
    roles = {t["id"]: t["role"] for t in titles}
    assert roles == {"Title 10": "extra", "Title 11": "feature", "Title 14": "extra"}
    # the real disc: the special (52 min, English 5.1 + 2.0, Spanish, French) beside a 47-minute
    # commentary featurette (English stereo): the one with the full soundtracks is the special
    rich = [dict(mk(10, 52.1), audio=[{"lang": l, "channels": ch} for l, ch in (("en", 6), ("en", 2), ("es", 2), ("fr", 2))]),
            dict(mk(11, 47.0), audio=[{"lang": "en", "channels": 2}])]
    assert core.special_on_disc(imdb, [("The Snowman Who Sang", False)], rich, {"mastered": "2018-09"})
    assert [t["role"] for t in rich] == ["feature", "extra"]
    # the real disc: the special (52 min, English 5.1 + 2.0, Spanish, French) beside a 47-minute
    # commentary featurette (English stereo): the one with the full soundtracks is the special
    rich = [dict(mk(10, 52.1), audio=[{"lang": l, "channels": ch} for l, ch in (("en", 6), ("en", 2), ("es", 2), ("fr", 2))]),
            dict(mk(11, 47.0), audio=[{"lang": "en", "channels": 2}])]
    assert core.special_on_disc(imdb, [("The Snowman Who Sang", False)], rich, {"mastered": "2018-09"})
    assert [t["role"] for t in rich] == ["feature", "extra"]
    # nothing that fits: left alone
    other = [mk(10, 52.1), mk(11, 30.0)]
    assert core.special_on_disc(imdb, [("The Snowman Who Sang", False)], other, {"mastered": "2018-09"}) is None
    assert {t["role"] for t in other} == {"episode"}


def test_two_films_named_in_one_label(imdb):
    """LITTLE_DRUMMER_CRICKET_HEARTH: The Little Drummer Boy and Cricket on the Hearth. Each film
    explains part of the label and pairs with its own title by length (TV listings include ad
    breaks: Cricket is 60 minutes on IMDb, 49.5 on the disc)."""
    mk = lambda i, minutes: {"id": "Title %d" % i, "role": "episode", "duration": minutes * 60, "chapters": 6}
    titles = [mk(8, 49.5), mk(17, 25.7)]
    c = core.label_double_feature(imdb, "Tin Soldier Lantern Harbor", titles, {"mastered": "2018-08"})
    assert c and c["kind"] == "collection"
    assert [(i["title_id"], i["name"]) for i in c["items"]] == [("Title 8", "Lantern by the Harbor"),
                                                                 ("Title 17", "The Tin Soldier Waltz")]
    assert c["name"] == "The Tin Soldier Waltz & Lantern by the Harbor"          # in the label's order
    # a label that is one film's name isn't split up, and lengths have to fit
    assert core.label_double_feature(imdb, "Tin Soldier Lantern Harbor", [mk(8, 90), mk(17, 25.7)],
                                     {"mastered": "2018-08"}) is None


def test_a_pip_track_built_into_the_film_is_optional():
    """V for Vendetta (Warner's In-Movie Experience): the PiP video is multiplexed into the film's
    own clip, so every playlist of the film carries it. That's an optional track, not a PiP mode:
    the film is still the feature, and the optional track isn't mentioned."""
    v = {"codec": "VC-1", "height": 1080, "scan": "p", "fps": "23.976", "aspect": "16:9", "pip": True}
    n = 45000 * 60
    mk = lambda i: {"id": "%05d.mpls" % i, "group": "playlists", "duration": 132.5 * 60, "chapters": 32,
                    "segments": (("00003", 0, int(132.5 * n)),), "video_info": dict(v),
                    "audio": [{"lang": "en", "kind": ""}], "subs": [], "video": core.video_text(v)}
    ts = [mk(3), mk(39), mk(47)]
    kind, _ = classify(ts, "Blu-ray")
    feat = [t for t in ts if t["role"] == "feature"]
    assert kind == "movie" and len(feat) == 1
    assert "picture-in-picture" not in feat[0]["video"]           # optional: like a spare soundtrack
    assert not any(t.get("edition") == "Picture-in-Picture" for t in ts)


def test_pieces_of_a_seamless_film_are_not_extras():
    """Gladiator 4K: the film is 22 clips, and many have a playlist of their own. Those are pieces
    of the film, not extras: marked "segment", so Include extras doesn't rip them. A real extra,
    and a short film whose two clips aren't the film's, stay extras."""
    film = ",".join("%05d" % n for n in range(498, 520))
    titles = [{"id": "00389.mpls", "role": "feature", "duration": 9300, "clip_list": film},
              {"id": "00356.mpls", "role": "extra", "duration": 1030, "clip_list": "00498"},
              {"id": "00362.mpls", "role": "extra", "duration": 660, "clip_list": "00504,00505"},
              {"id": "00700.mpls", "role": "extra", "duration": 900, "clip_list": "00700"},
              {"id": "00701.mpls", "role": "extra", "duration": 300, "clip_list": "00498,00701"}]
    assert core.mark_film_pieces(titles) == 2
    assert [t["role"] for t in titles] == ["feature", "segment", "segment", "extra", "extra"]
    assert "00389.mpls" in titles[1]["note"]
    # a two-clip feature (logo + film) isn't seamless branching: nothing is marked
    two = [{"id": "1", "role": "feature", "duration": 6000, "clip_list": "00001,00002"},
           {"id": "2", "role": "extra", "duration": 600, "clip_list": "00002"}]
    assert core.mark_film_pieces(two) == 0 and two[1]["role"] == "extra"


def test_a_blu_rays_episode_order_by_its_play_all():
    """play_titles_order: the episodes' order by a Play All, by playlist: one the disc's programs play in a
    row (Chuck's PLAY ALL plays the first episode's own playlist and goes on: hdmv-menus' "then"), or a
    Play All playlist of the episodes' clips (its "parts", in its order); a Play All in a run is its parts.
    Too short to be episodes, or fewer than two: nothing to go by."""
    ep = lambda n, d=2580: {"id": "%05d.mpls" % n, "duration": d, "role": "episode"}
    titles = [ep(71), ep(72), ep(73), ep(201, 94), {"id": "00120.mpls", "duration": 4708, "role": "loop"}]
    got = core.play_titles_order(titles, [["00072.mpls"], ["00071.mpls", "00072.mpls", "00073.mpls", "00120.mpls"]])
    # (the menu's loop it goes back to no episode: the scan says it's a loop)
    assert got == {"order": ["00071.mpls", "00072.mpls", "00073.mpls"], "seconds": [2580, 2580, 2580], "twins": {}}
    # (a Play All playlist of its own, its parts in its order)
    titles = [ep(1), ep(2), ep(3), {"id": "00009.mpls", "duration": 7740, "role": "play-all",
                                    "parts": ["00002.mpls", "00001.mpls", "00003.mpls"]}]
    assert core.play_titles_order(titles)["order"] == ["00002.mpls", "00001.mpls", "00003.mpls"]
    assert core.play_titles_order(titles, [["00009.mpls"]])["order"] == ["00002.mpls", "00001.mpls", "00003.mpls"]
    assert core.play_titles_order([ep(1), ep(201, 94)], [["00001.mpls", "00201.mpls"]]) is None

def test_one_reader_of_our_episode_names():
    """Our episode names are read back by one reader (naming.episode_in), for rip plans, Edit titles and the rip
    card's order alike: there were three (2026-12-24 cleanup), one needing the file's ending to find the code at all.
    The code is found anywhere; the name is what follows it up to the ending, "" when nothing does."""
    assert naming.episode_in("S (2011)/Season 01/S (2011) - s01e01-e02 - Pilot.mkv") == (1, [1, 2], "Pilot")
    assert naming.episode_in("S/Season 02/Deleted Scenes/s02e03 - Sc. 4") == (2, [3], "")
    assert naming.episode_in("S/Season 01/S - s01e04.mkv") == (1, [4], "")
    assert naming.episode_in("Film (2001)/Film (2001).mkv") is None


def test_a_guessed_episodes_two_names_are_joined_as_a_labelled_ones():
    """Two episodes' names joined with a slash (as a menu has them) are saved as "A & B" whether the scan guessed
    them or a label gave them (naming.episode_title): the guessed name used to drop the slash ("Pilot Last Baby")."""
    show = {"kind": "tv", "name": "Show", "year": 2011, "imdb_id": "tt1"}
    guessed = naming.plex_names(show, 1, {"guess": ["S01E01-E02 Pilot / Last Baby"]})[0]
    labelled = naming.episode_dest(naming.film_folder("Show", 2011, "tt1"), naming.film_show("Show", 2011), 1, [1, 2],
                                   "Pilot / Last Baby")
    assert guessed == labelled and guessed.endswith("Show (2011) - s01e01-e02 - Pilot & Last Baby.mkv")


def test_a_films_file_name_is_built_from_its_name_not_cut_off_its_folder():
    """A film's file begins with naming.film_show, the same as a show's episodes do. plex_names used to cut it off
    the folder's name at the first " {", which went wrong for a film whose own name holds one (no real disc yet:
    2026-12-24 cleanup)."""
    film = {"kind": "movie", "name": "Film {Redux}", "year": 2001, "imdb_id": "tt2"}
    assert naming.plex_names(film) == ["Film {Redux} (2001) {imdb-tt2}/Film {Redux} (2001).mkv"]
