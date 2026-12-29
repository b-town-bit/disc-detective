"""A Blu-ray's menus from its own files: which program runs them, and a studio framework's menu
project naming the disc's playlists (Sony's BD-J, Muppets from Space's Blu-ray)."""
import os
import struct

from disc_detective import bdcode, bdlayout, bdmenus, bdsheets, bdsony, bdstreams, bdtable, bdtemplate, bdwarner, bdwatch, bdradius, menus, menutree


def entry(name, playlist, fps, seconds):
    return name.encode() + struct.pack(">Iff", playlist, fps, seconds) + b"\x00\x00"


def write_disc(tmp_path, entries):
    jar = tmp_path / "BDMV" / "JAR" / "03001"
    jar.mkdir(parents=True)
    body = b"\x00\x12Muppets_From_Space\x00\x00" + b"".join(
        struct.pack(">H", len(n)) + entry(n, p, f, s) for n, p, f, s in entries)
    (jar / "bluray-project.bin").write_bytes(body)
    # index.bdmv: first play and top menu a BD-J object "00000", one title an HDMV movie object 3
    bdj = lambda: bytes([0x80, 0, 0, 0, 0x80, 0]) + b"00000" + b"\x00"
    hdmv = bytes([0x40, 0, 0, 0, 0x40, 0, 0, 3, 0, 0, 0, 0])
    idx = 40
    indexes = struct.pack(">I", 0) + bdj() + bdj() + struct.pack(">H", 1) + hdmv
    head = b"INDX0200" + struct.pack(">II", idx, 0) + b"\x00" * (idx - 16)
    (tmp_path / "BDMV" / "index.bdmv").write_bytes(head + indexes)
    return str(tmp_path)


FILM, VIDEO = 23.976, 29.97
DISC = [("TMPL Main Menu", 3, FILM, 59823.6), ("FPL_MainFeature", 4, FILM, 5292.3),
        ("FPL_MainFeature_RegA", 762, FILM, 5292.3), ("SF_Cardshark_Serenade", 745, VIDEO, 23.0),
        ("SF_Eyes_Wide_Shut", 751, VIDEO, 9.9), ("SF_Theatrical_Trailer", 756, VIDEO, 141.1),
        ("SF_Smurfs", 802, FILM, 51.1), ("SF_Previews", 763, FILM, 116.2), ("SF_Play_All", 664, VIDEO, 366.2),
        ("PL_SPE_EASTER_EGG_7669", 2, FILM, 60.1), ("SF_Teaser_Trailer", 757, VIDEO, 1.0),
        ("SF_Gonzo_Disaster", 741, VIDEO, 4.0), ("SF_Music_Video", 758, VIDEO, 124.0)]


def titles():
    t = lambda pid, secs, role: {"id": "%05d.mpls" % pid, "duration": secs, "role": role}
    return [t(3, 59883.6, "loop"), t(4, 5292.3, "feature"), t(762, 5292.3, "duplicate"), t(745, 23.0, "junk"),
            t(751, 9.9, "junk"), t(756, 141.1, "extra"), t(802, 51.1, "junk"), t(763, 116.2, "junk"),
            t(664, 366.2, "extra"), t(2, 60.1, "junk"), t(757, 59.1, "junk"), t(741, 24.8, "junk"),
            t(758, 124.0, "extra")]


def test_the_program_that_runs_a_blu_rays_menus(tmp_path):
    root = write_disc(tmp_path, DISC)
    p = bdmenus.menu_program(root)
    assert p["first_play"] == p["top_menu"] == ("bdj", "00000") and p["titles"] == [("hdmv", 3)]
    assert bdmenus.menu_program(str(tmp_path / "nowhere")) is None
    # the project's own name, first in its file: the film's (a search term for a label saying nothing)
    assert bdmenus.project_title(root) == "Muppets From Space"
    assert bdmenus.project_title(str(tmp_path / "nowhere")) is None


def test_warners_menu_file_header_names_its_film(tmp_path):
    """LotR UK extended part 1 (2026-12-22): its label (FOTR_PT1-ish) said little, its Warner menu_base.prop's
    header comment names the film -- searched as the disc's own name (menu_titles). The studio's codes, the file's
    own words and what follows " - " left out; a header saying only what the file is (Arrow's "MENU_BASE", HP6's
    "HP6 - Domestic English") none; a comment further in never."""
    def disc(name, text):
        (tmp_path / name / "BDMV" / "JAR" / "04518").mkdir(parents=True)
        (tmp_path / name / "BDMV" / "JAR" / "04518" / "menu_base.prop").write_text(text)
        return str(tmp_path / name)
    rule = "#" * 40 + "\n"
    lotr = disc("lotr", rule + "##### Lord of the Rings, The Fellowship of the Ring DIM1 - BD01 Menu Config ######\n"
                        "x.type=Button\n")
    assert bdmenus.wb_title(lotr) == "Lord of the Rings, The Fellowship of the Ring"
    assert bdmenus.menu_file_titles(lotr) == ["Lord of the Rings, The Fellowship of the Ring"]
    assert bdmenus.wb_title(disc("matrix", rule + "##\tMatrix Disc Menu - English\t##\n" + rule)) == "Matrix"
    assert bdmenus.wb_title(disc("arrow", "#MENU_BASE\nx.type=Button\n")) is None
    assert bdmenus.wb_title(disc("hp6", "## HP6   - Domestic English\n")) is None
    assert bdmenus.wb_title(disc("deep", "x.type=Button\n# Lord of the Rings\n")) is None
    assert bdmenus.wb_title(str(tmp_path / "nowhere")) is None and bdmenus.menu_file_titles(str(tmp_path / "nowhere")) == []


def test_a_readers_playlists_are_each_opened_once(tmp_path, monkeypatch):
    """Toy Story (2026-12-22, file_reader_timing): its code table opened each playlist up to three times, 506
    opens, through separate readers of clips, lengths and pieces. One playlists() per reading: each file opened
    once, whoever asks; one not read is None, no clips, 0 s, no pieces."""
    from tests.fixtures import _bluray, T45
    _bluray(str(tmp_path), {"00745.mpls": ([("00800", 0, 23 * T45)], 1)}, {"00800": 23})
    root = str(tmp_path)
    opened = []
    real = open
    monkeypatch.setattr("builtins.open", lambda path, *a, **k: opened.append(str(path)) or real(path, *a, **k))
    pl = bdmenus.playlists(root)
    clips, length = bdmenus.playlist_readers(root, pl)
    pieces = bdmenus.playlist_pieces(root, pl)
    assert clips(745) and length(745) and pieces(745)
    assert sum(p.endswith("00745.mpls") for p in opened) == 1
    assert clips(9) == [] and length(9) == 0 and pieces(9) == [] and pl(9) is None


def index(first, top):
    """index.bdmv with this first play and top menu: "bdj" or "hdmv"."""
    obj = {"bdj": bytes([0x80, 0, 0, 0, 0x80, 0]) + b"00000" + b"\x00",
           "hdmv": bytes([0x40, 0, 0, 0, 0x40, 0, 0, 3, 0, 0, 0, 0])}
    return b"INDX0300" + struct.pack(">II", 40, 0) + b"\x00" * 24 + struct.pack(">I", 0) + obj[first] + obj[top] + struct.pack(">H", 0)


def styled(tmp_path, first="hdmv", top="hdmv", files=()):
    for name in files:
        path = tmp_path / "BDMV" / "JAR" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
    (tmp_path / "BDMV").mkdir(exist_ok=True)
    (tmp_path / "BDMV" / "index.bdmv").write_bytes(index(first, top))
    return bdmenus.menu_style(str(tmp_path))


def test_a_blu_rays_style_from_its_files(tmp_path):
    assert styled(tmp_path) == {"menu": "HDMV", "framework": None}
    assert styled(tmp_path, "hdmv", "bdj") == {"menu": "BD-J", "framework": None}
    assert styled(tmp_path, "bdj", "hdmv") == {"menu": "BD-J", "framework": None}
    assert bdmenus.menu_style(str(tmp_path / "nowhere")) == {"menu": None, "framework": None}
    (tmp_path / "BDMV" / "index.bdmv").write_bytes(b"INDX")      # (broken: not a failed scan)
    assert bdmenus.menu_style(str(tmp_path)) == {"menu": None, "framework": None}


def test_an_hdmv_first_play_going_on_to_java_makes_a_disc_java(tmp_path, monkeypatch):
    """Thor's Blu-ray, The First Avenger's, Shrek Forever After's: their first play and top menu HDMV, but the first
    play goes on to a Java title (hdmv-menus' trace of it): BD-J. One whose first play ends, or reaches an HDMV
    menu, HDMV still; a trace that fails says nothing."""
    import hdmv_menus
    trace = []

    class Disc:
        def __init__(self, root, aacs=None):
            pass

        def trace(self):
            if trace == "broken":
                raise ValueError("no MovieObject.bdmv")
            return trace
    monkeypatch.setattr(hdmv_menus, "Disc", Disc)
    trace[:] = [{"kind": "bdj", "title": 1, "jar": "00000"}]
    assert styled(tmp_path) == {"menu": "BD-J", "framework": None}
    trace[:] = [{"kind": "ended"}]
    assert styled(tmp_path) == {"menu": "HDMV", "framework": None}
    trace = "broken"
    assert styled(tmp_path) == {"menu": "HDMV", "framework": None}


def test_a_frameworks_files_make_a_disc_java_whatever_starts_it(tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    assert styled(a, files=["03001/bluray-project.bin"]) == {"menu": "BD-J", "framework": "Sony"}
    b = tmp_path / "b"
    b.mkdir()
    assert styled(b, files=["15631/menu_base.prop"]) == {"menu": "BD-J", "framework": "Warner"}
    c = tmp_path / "c"
    c.mkdir()
    assert styled(c, files=["onQClient.cfg", "00003/playlists.xml"]) == {"menu": "BD-J", "framework": "onQ"}
    d = tmp_path / "d"
    d.mkdir()
    assert styled(d, files=["00003/playlists.xml"])["framework"] is None     # (a common name: says nothing alone)


def test_only_hdmv_can_be_crawled():
    assert bdmenus.crawlable({"menu": "HDMV", "framework": None})
    for style in ({"menu": "BD-J", "framework": "onQ"}, {"menu": "BD-J", "framework": "Warner"}, {"menu": "BD-J", "framework": None},
                  {"menu": None, "framework": None}, None):
        assert not bdmenus.crawlable(style)


def test_a_styles_line_in_the_log():
    assert bdmenus.style_line({"menu": "BD-J", "framework": "onQ"}) == "BD-J, onQ"
    assert bdmenus.style_line({"menu": "HDMV", "framework": None}) == "HDMV"
    assert bdmenus.style_line({"menu": None, "framework": None}) == "no menu program found"


def test_a_menu_project_names_the_discs_playlists(tmp_path):
    """Muppets from Space: the film, its outtakes by name (the scan, by length, took them for
    junk), its own trailer, an Easter egg; an ad for another film at a film's frame rate among
    extras at video's (an outtake named like a film at video's stays an outtake); the previews;
    a Play All a play-all; a menu template and the film's region copies left be; a trailer whose
    time in the project can't be one's ("SF_Teaser_Trailer", 1 s for 59) yours to confirm; the
    music video Music, named by its song."""
    root = write_disc(tmp_path, DISC)
    entries = bdmenus.menu_project(root)
    assert [e["playlist"] for e in entries][:3] == ["00003.mpls", "00004.mpls", "00762.mpls"]
    assert entries[3] == {"name": "SF_Cardshark_Serenade", "playlist": "00745.mpls", "fps": 29.97, "seconds": 23.0}
    known = {"Smurfs": "The Smurfs", "Eyes Wide Shut": "Eyes Wide Shut"}.get
    labels = bdmenus.project_labels(titles(), entries, film="Muppets from Space", known_film=known)
    got = {k: (v["type"], v["title"]) for k, v in labels.items()}
    assert got == {"00004.mpls": ("MainMovie", None), "00745.mpls": ("Extra", "Cardshark Serenade"),
                   "00751.mpls": ("Extra", "Eyes Wide Shut"), "00756.mpls": ("Trailer", "Theatrical Trailer"),
                   "00802.mpls": ("Promo", "The Smurfs"), "00763.mpls": ("Promo", "Previews"),
                   "00002.mpls": ("Extra", "Easter Egg"), "00757.mpls": ("Trailer", "Teaser Trailer"),
                   "00758.mpls": ("Music", "Music Video")}      # (Gonzo's 4 s for 24.8: an outtake, not trusted)
    assert not labels["00757.mpls"]["exact"] and "1 s in the project, 59.1 s on the disc" in labels["00757.mpls"]["note"]
    assert bdmenus.project_play_alls(titles(), entries) == ["00664.mpls"]
    # "This Elevator is Going Down" plays its parts 1, 2 and 3, clip for clip: they're pieces of
    # it (the Play All's), not extras of their own; nor is a whole that plays something unnamed
    t = lambda pid, clips, secs: {"id": pid, "clip_list": clips, "duration": secs}
    ts = [t("00746.mpls", "00554,00553,00535", 40.8), t("00809.mpls", "00554", 11.2), t("00808.mpls", "00553", 14.9),
          t("00840.mpls", "00535", 14.7), t("00745.mpls", "00534", 23.0), t("00900.mpls", "00534,00777", 30.0)]
    named = {k: {} for k in ("00746.mpls", "00809.mpls", "00808.mpls", "00840.mpls", "00745.mpls", "00900.mpls")}
    assert bdmenus.project_pieces(ts, named) == {"00809.mpls": "00746.mpls", "00808.mpls": "00746.mpls",
                                                 "00840.mpls": "00746.mpls"}
    # all at one frame rate: no ads by name alone
    same = [dict(e, fps=VIDEO) for e in entries]
    assert bdmenus.project_labels(titles(), same, "Muppets from Space", known)["00802.mpls"]["type"] == "Extra"
    assert bdmenus.menu_project(str(tmp_path / "nowhere")) == []


def class_file(strings):
    """A Java class file of one method loading strings in order (ldc_w each), as a compiled
    menu page does."""
    pool, index = [], {}

    def utf8(s):
        if ("u", s) not in index:
            data = s.encode("utf-8")
            pool.append(b"\x01" + struct.pack(">H", len(data)) + data)
            index[("u", s)] = len(pool)
        return index[("u", s)]

    def string(s):
        u = utf8(s)
        if ("s", s) not in index:
            pool.append(b"\x08" + struct.pack(">H", u))
            index[("s", s)] = len(pool)
        return index[("s", s)]
    refs = [string(s) for s in strings]
    code_name, name, desc = utf8("Code"), utf8("init"), utf8("()V")
    pool.append(b"\x07" + struct.pack(">H", utf8("dp")))
    this = len(pool)
    code = b"".join(b"\x13" + struct.pack(">H", r) + b"\x57" for r in refs) + b"\xb1"   # ldc_w, pop; return
    attr = struct.pack(">HHI", 1, 1, len(code)) + code + struct.pack(">HH", 0, 0)
    method = struct.pack(">HHHH", 1, name, desc, 1) + struct.pack(">HI", code_name, len(attr)) + attr
    return (b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 50, len(pool) + 1) + b"".join(pool)
            + struct.pack(">HHHHH", 0x21, this, 0, 0, 0) + struct.pack(">H", 1) + method + struct.pack(">H", 0))


def test_the_menus_own_words_from_its_code(tmp_path):
    """Muppets from Space: the outtakes page's code, each button's text once per state, then
    the title it plays; in English and German, the English one the words of its ids. Its full
    titles ("Expectorating\nExtraterrestrials": its own line breaks), not the project's
    shorthand; a page of another film's ids, left in Sony's framework, isn't this disc's; a
    page giving two texts one title isn't trusted."""
    import zipfile
    root = write_disc(tmp_path, DISC)
    page = lambda texts: [x for t, i in texts for x in (t, "font2", "text_1", t, "font2", "text_2", i)]
    english = page([("Cardshark Serenade", "SF_Cardshark_Serenade"), ("Expectorating\nExtraterrestrials", "SF_Eyes_Wide_Shut"),
                    ("Theatrical Trailer", "SF_Theatrical_Trailer")])
    german = page([("Falschspieler-\nSerenade", "SF_Cardshark_Serenade"), ("Augen weit zu", "SF_Eyes_Wide_Shut"),
                   ("Kinotrailer", "SF_Theatrical_Trailer")])
    other = page([("The Making of You Got Served", "SF_The Making"), ("3RUN", "SF_3RUN")])
    unsure = page([("Boop-Kiss!", "SF_Cardshark_Serenade"), ("Rizzo", "SF_Cardshark_Serenade")])
    assert bdmenus.button_texts(english)[0] == ("Cardshark Serenade", "SF_Cardshark_Serenade")
    with zipfile.ZipFile(tmp_path / "BDMV" / "JAR" / "00000.jar", "w") as z:
        for name, seq in (("dp.class", english), ("do.class", german), ("cg.class", other), ("dr.class", unsure)):
            z.writestr(name, class_file(seq))
    texts = bdmenus.menu_texts(root, bdmenus.menu_project(root))
    assert texts == {"00745.mpls": "Cardshark Serenade", "00751.mpls": "Expectorating Extraterrestrials",
                     "00756.mpls": "Theatrical Trailer"}
    labels = bdmenus.project_labels(titles(), bdmenus.menu_project(root), "Muppets from Space", None, texts)
    assert labels["00751.mpls"]["title"] == "Expectorating Extraterrestrials"
    assert labels["00745.mpls"]["note"] == 'its menu button reads "Cardshark Serenade"'
    assert labels["00002.mpls"]["title"] == "Easter Egg"                   # (no button text: the project's)
    # (the page tables are a partial menu tree, since 2026-12-14: the English page alone, its buttons in order,
    # what each plays and its words; no links between pages, no main menu -- the code's tables say none)
    tree = bdsony._project_tree(root, bdmenus.menu_project(root))
    assert list(tree["pages"]) == ["00000.jar:dp.class#0"]
    assert [(b["action"]["plays"], b["words"]) for b in tree["buttons"].values()] == [
        (745, "Cardshark Serenade"), (751, "Expectorating Extraterrestrials"), (756, "Theatrical Trailer")]
    assert menutree.missing(menutree.coverage(tree)) == ["root", "ways"]
    # the music video's button: Music, its name the song's
    sung = bdmenus.project_labels(titles(), bdmenus.menu_project(root), "Muppets from Space", None,
                                  {"00758.mpls": "Music Video: “Shining Star” by The Dust Brothers"})
    assert (sung["00758.mpls"]["type"], sung["00758.mpls"]["title"]) == ("Music", "“Shining Star” by The Dust Brothers")


def test_a_blu_ray_playlist_watched_in_ffplay(monkeypatch, tmp_path):
    """Edit titles' play link on a Blu-ray: ffmpeg's ffplay plays the playlist by its own number
    ("00745.mpls": 745; no VLC title list to look up, an outtake of 23 s too), with MakeMKV's
    libmmbd on its search path to decrypt it; one window at a time, closed as VLC's are."""
    import subprocess
    from disc_detective import menus
    ran = []

    class Player:
        def __init__(self, cmd, **kw):
            self.cmd, self.env, self.open = cmd, kw.get("env") or {}, True
            ran.append(self)

        def poll(self):
            return None if self.open else 1

        def kill(self):
            self.open = False
    monkeypatch.setattr(subprocess, "Popen", Player)
    monkeypatch.setattr(bdwatch, "decryption_dirs", lambda: [r"C:\Program Files (x86)\MakeMKV"])
    monkeypatch.setattr(bdwatch, "straight_pieces", lambda source, playlist: None)  # (no disc read: a whole playlist)
    ffplay = str(tmp_path / "ffplay.exe")
    assert bdmenus.watch_playlist("E:\\", "00745.mpls", ffplay, title="Cardshark Serenade")
    cmd = ran[0].cmd
    assert cmd[0] == ffplay and cmd[cmd.index("-playlist") + 1] == "745" and cmd[-1] == "bluray:E:"
    assert "-sn" in cmd and "-x" not in cmd                       # (subtitles off; no picture known: its size)
    # (the main video, 0x1011, never ffplay's own pick: WALL-E's BURN-E clip shows its storyboards' picture-in-
    # picture stream, 0x1B00, otherwise)
    assert cmd[cmd.index("-vst") + 1] == "i:0x1011"
    assert ran[0].env["PATH"].startswith(r"C:\Program Files (x86)\MakeMKV")
    assert "-ast" not in cmd                                      # (no audio said: ffplay's pick)
    # an SD title (480 lines) at least 720 tall, its own shape; an HD one its own size
    assert bdmenus.watch_playlist("E:\\", "00746.mpls", ffplay, video={"height": 480, "aspect": "4:3"})
    cmd = ran[1].cmd
    assert (cmd[cmd.index("-x") + 1], cmd[cmd.index("-y") + 1]) == ("960", "720")
    assert bdmenus.watch_size({"height": 480, "aspect": "16:9"}) == (1280, 720)
    assert bdmenus.watch_size({"height": 1080, "aspect": "16:9"}) is None
    assert [p.open for p in ran] == [False, True]                 # (the one before: closed)
    # a dub its menus offer: in its own audio (Toy Story's Hungarian, 0x1104: app.spoken_pid)
    assert bdmenus.watch_playlist("E:\\", "00036.mpls", ffplay, audio=0x1104)
    assert ran[2].cmd[ran[2].cmd.index("-ast") + 1] == "i:0x1104"
    # a TrueHD track: its AC3 core (ffplay plays the TrueHD slow, adrift: Finding Nemo's), by its place among the
    # audio streams ffmpeg lists, each TrueHD followed by its core; no PID asked for: the title's first, a player's pick
    nemo = [{"lang": "en", "codec": "TrueHD", "pid": 0x1100}, {"lang": "en", "codec": "AC3", "pid": 0x1101},
            {"lang": "fr", "codec": "AC3", "pid": 0x1103}]
    assert bdmenus.audio_stream(0x1100, nemo) == "a:1"
    assert bdmenus.audio_stream(0x1101, nemo) == "i:0x1101"
    assert bdmenus.audio_stream(0x1102, [{"codec": "AC3", "pid": 0x1101}, {"codec": "TrueHD", "pid": 0x1100},
                                         {"codec": "TrueHD", "pid": 0x1102}]) == "a:4"
    assert bdmenus.audio_stream(None, nemo) is None
    assert bdmenus.audio_stream(0x1100) == "i:0x1100"            # (its tracks unknown: by PID)
    assert bdmenus.watch_playlist("E:\\", "00822.mpls", ffplay, tracks=nemo)
    assert ran[3].cmd[ran[3].cmd.index("-ast") + 1] == "a:1"
    # subtitles in your language: only their forced lines (app.forced_pid), as a player with subtitles off
    assert bdmenus.watch_playlist("E:\\", "00036.mpls", ffplay, forced=0x1201)
    cmd = ran[4].cmd
    assert cmd[cmd.index("-sst") + 1] == "i:0x1201" and cmd[cmd.index("-forced_subs_only") + 1] == "1"
    assert "-sn" not in cmd
    menus.stop_watching()
    assert not ran[4].open
    assert not bdmenus.watch_playlist("E:\\", "00745.mpls", None)  # (no ffplay: no link)
    (tmp_path / "ffplay.exe").write_bytes(b"")
    assert bdmenus.find_ffplay(str(tmp_path)) == ffplay


def test_a_blu_ray_title_is_watched_in_ffplay_even_when_the_stakeout_saw_it(monkeypatch):
    """Edit titles' play link on a Blu-ray: ffplay, by the playlist's own number, whenever it's installed, the
    stakeout having seen it play or not; VLC (by its number for the title) only without ffplay. A DVD's: VLC."""
    from disc_detective import app as dd_app, menus
    played = []
    monkeypatch.setattr(bdmenus, "watch_playlist", lambda src, tid, ff, **k: played.append(("ffplay", tid)) or True)
    monkeypatch.setattr(bdmenus, "watch_vlc", lambda folder, src, n, audio=None: played.append(("vlc", n)) or True)
    monkeypatch.setattr(menus, "watch_title", lambda folder, src, n, audio=None: played.append(("vlc dvd", n)) or True)

    class Desk:
        app = type("A", (), {"busy": False, "mkv_scan": None, "original": type("V", (), {"get": lambda self: False})()})()
        rep = {"path": "E:\\", "titles": [], "menu_raw": {"watch": {"00010.mpls": {"title": 3}}}}
        state, vlc, ffplay = {}, "C:/VLC", "C:/ffmpeg/ffplay.exe"
        seen_playing = dd_app.TitlesDialog.seen_playing

        def show_outcome(self, *a):
            played.append(("said", a[0]))
    desk = Desk()
    dd_app.TitlesDialog.watch(desk, "00010.mpls")              # (seen by the stakeout: ffplay all the same)
    dd_app.TitlesDialog.watch(desk, "00011.mpls")
    desk.ffplay = None
    dd_app.TitlesDialog.watch(desk, "00010.mpls")              # (no ffplay: VLC, by its number for it)
    dd_app.TitlesDialog.watch(desk, "Title 4")
    assert played == [("ffplay", "00010.mpls"), ("ffplay", "00011.mpls"), ("vlc", 3), ("vlc dvd", 4)]


def test_a_warner_film_disc_names_its_titles_from_its_menu_files(tmp_path):
    """Warner's BD-J framework on a film disc (Half-Blood Prince's): states.prop names the film's playlist, and
    each special feature's button the clip it plays and how long it runs; its art's words (read) are its name,
    else the name in the file, in words. Through project_labels: the film, and each feature an extra by its
    button's words, known (exact)."""
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "04518").mkdir(parents=True)
    (jar / "15631").mkdir()
    (jar / "04518" / "images.txt").write_text("sf_millennium_sel_png_eng,sheet.png,0,0,10,10\n")
    (jar / "04518" / "menu_base.prop").write_text(
        "millennium.name=TheMillenniumBridge\r\nmillennium.type=Button\r\n"
        "millennium.image=sf_millennium_nor_png,sf_millennium_sel_png_eng\r\n"
        "millennium.videoStream=200,206000000000\r\n"
        "millennium.class=com.wb.bdj.menu.SpecialFeatureClipButtonHelper,millennium_preview,special_features\r\n"
        "orphanage.name=WoolsOrphanage\r\norphanage.type=Button\r\norphanage.videoStream=205,169000000000\r\n"
        "orphanage.class=com.wb.bdj.menu.SpecialFeatureClipButtonHelper,orphanage_preview,special_features\r\n"
        "inmovie_on.videoStream=100,9210000000000\r\ninmovie_on.class=com.wb.bdj.menu.IMEEngineButtonHelper\r\n")
    (jar / "15631" / "states.prop").write_text("main_movie.streamIds=100\nmain_movie.duration=9210000000000\n")
    entries, texts = bdmenus.wb_film(str(tmp_path))
    assert [(e["name"], e["playlist"], e["seconds"]) for e in entries] == [
        ("FPL_MainFeature", "00100.mpls", 9210.0), ("SF_The_Millennium_Bridge", "00200.mpls", 206.0),
        ("SF_Wools_Orphanage", "00205.mpls", 169.0)]
    assert texts == {}                                   # (nothing to read the art with)
    titles = [{"id": "00100.mpls", "role": "feature", "duration": 9210}, {"id": "00200.mpls", "role": "extra", "duration": 207},
              {"id": "00205.mpls", "role": "extra", "duration": 168}]
    labels = bdmenus.project_labels(titles, entries, texts={"00205.mpls": "Wool's Orphanage"})
    assert labels["00100.mpls"]["type"] == "MainMovie" and labels["00100.mpls"]["exact"]
    assert (labels["00205.mpls"]["title"], labels["00205.mpls"]["exact"]) == ("Wool's Orphanage", True)
    assert (labels["00200.mpls"]["title"], labels["00200.mpls"]["exact"]) == ("The Millennium Bridge", False)
    assert bdmenus.wb_film(str(tmp_path / "none")) == ([], {})


def test_a_run_the_menus_offer_names_it_and_its_titles_are_its_pieces():
    """The rule on any disc: what the menus offer names it. Muppets from Space's previews, Smurfs and Zoo, a title
    each, but its menu offers only the run of them ("Previews"): that's labelled, the two its pieces, not labelled;
    with no button words known (nothing says what's offered), each as the project names it."""
    entries = [{"name": "FPL_MainFeature", "playlist": "00004.mpls", "seconds": 5292.0, "fps": "23.976"},
               {"name": "SF_Previews", "playlist": "00800.mpls", "seconds": 116.0, "fps": "23.976"},
               {"name": "SF_Smurfs", "playlist": "00801.mpls", "seconds": 60.0, "fps": "23.976"},
               {"name": "SF_Zoo", "playlist": "00802.mpls", "seconds": 56.0, "fps": "23.976"}]
    titles = [{"id": "00004.mpls", "role": "feature", "duration": 5292.0, "clip_list": "00004"},
              {"id": "00800.mpls", "role": "play-all", "duration": 116.0, "clip_list": "00801,00802"},
              {"id": "00801.mpls", "role": "junk", "duration": 60.0, "clip_list": "00801"},
              {"id": "00802.mpls", "role": "junk", "duration": 56.0, "clip_list": "00802"}]
    labels = bdmenus.project_labels(titles, entries, texts={"00800.mpls": "Previews", "00004.mpls": "Play Movie"})
    assert labels["00800.mpls"]["type"] == "Promo"
    assert "00801.mpls" not in labels and "00802.mpls" not in labels
    labels = bdmenus.project_labels(titles, entries)
    assert "00801.mpls" in labels and "00802.mpls" in labels


# ---- an episode only a Play All plays: its clip played whole, decrypted as it's read ----

def clip_disc(tmp_path, units):
    """A disc folder with one clip, 00016.m2ts, of the given aligned units ([bytes of UNIT])."""
    stream = tmp_path / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    (stream / "00016.m2ts").write_bytes(b"".join(units))
    return str(tmp_path)


def unit(first, fill):
    return bytes([first]) + bytes([fill]) * (bdmenus.UNIT - 1)


class FakeAacs:
    """MakeMKV's library stood in for: "decrypts" a unit by clearing its copy bits and flipping its body."""
    opened, closed = [], []

    def __init__(self, library, root):
        FakeAacs.opened.append((library, root))

    def decrypt(self, u):
        return bytes([u[0] & ~bdmenus.ENCRYPTED & 0xFF]) + bytes(b ^ 0xFF for b in u[1:])

    def close(self):
        FakeAacs.closed.append(True)


class FakePlayer:
    """ffplay stood in for: keeps what it's fed; its window open till killed (or, with ends_after, till that many
    bytes)."""

    def __init__(self, ends_after=None):
        self.fed, self.code, self.ends_after, self.command = bytearray(), None, ends_after, None
        outer = self

        class In:
            def write(self, b):
                outer.fed += b
                if outer.ends_after is not None and len(outer.fed) >= outer.ends_after:
                    outer.code = 0

            def close(self):
                pass
        self.stdin = In()

    def __call__(self, command, **kw):
        self.command = command
        return self

    def poll(self):
        return self.code

    def kill(self):
        self.code = -9


def test_a_clips_units_are_decrypted_in_order_into_the_player_and_the_disc_closed(tmp_path):
    FakeAacs.opened, FakeAacs.closed = [], []
    units = [unit(0xC0, 1), unit(0x00, 2), unit(0xC0, 3)]
    root = clip_disc(tmp_path, units)
    player = FakePlayer()
    w = bdmenus.ClipWatch(["ffplay", "-i", "pipe:0"], bdmenus.clip_path(root, "00016.m2ts"), root, "libmmbd64.dll",
                          opener=FakeAacs, popen=player).start()
    w._thread.join(timeout=5)
    assert bytes(player.fed) == FakeAacs.decrypt(None, units[0]) + units[1] + FakeAacs.decrypt(None, units[2])
    assert FakeAacs.opened == [("libmmbd64.dll", root)] and FakeAacs.closed == [True]
    assert w.failed is None


def test_a_playlists_part_of_a_clip_is_read_alone(tmp_path):
    """A playlist playing a piece deep in a clip (Robin Hood's songs, out of the film's clip): only its units fed, from
    the one its start's in to the one its end's in, decrypted as they come."""
    FakeAacs.opened, FakeAacs.closed = [], []
    units = [unit(0xC0, k) for k in range(8)]
    root = clip_disc(tmp_path, units)
    player = FakePlayer()
    w = bdmenus.ClipWatch(["ffplay"], bdmenus.clip_path(root, "00016"), root, "lib", opener=FakeAacs, popen=player,
                          part=(3 * bdmenus.UNIT, 5 * bdmenus.UNIT)).start()
    w._thread.join(timeout=5)
    assert bytes(player.fed) == FakeAacs.decrypt(None, units[3]) + FakeAacs.decrypt(None, units[4])


def test_several_clips_parts_are_fed_one_after_another(tmp_path):
    """A playlist's pieces read straight (The Lion King's song selections: a little of the film's clip, then a
    sing-along clip): each clip's part fed in the playlist's order, decrypted as they come, the disc opened once."""
    FakeAacs.opened, FakeAacs.closed = [], []
    first = [unit(0xC0, k) for k in range(6)]
    root = clip_disc(tmp_path, first)
    second = [unit(0xC0, 10 + k) for k in range(3)]
    other = str(tmp_path / "BDMV" / "STREAM" / "00017.m2ts")
    (tmp_path / "BDMV" / "STREAM" / "00017.m2ts").write_bytes(b"".join(second))
    player = FakePlayer()
    w = bdmenus.ClipWatch(["ffplay"], bdmenus.clip_path(root, "00016"), root, "lib", opener=FakeAacs, popen=player,
                          pieces=[(bdmenus.clip_path(root, "00016"), (4 * bdmenus.UNIT, None)), (other, (0, None))]).start()
    w._thread.join(timeout=5)
    assert bytes(player.fed) == b"".join(FakeAacs.decrypt(None, u) for u in first[4:] + second)
    assert len(FakeAacs.opened) == 1 and FakeAacs.closed == [True]


def _pieces_disc(tmp_path, monkeypatch, items):
    """A made-up disc: playlists of (clip, in, out) pieces, every clip's entry points 2 s apart from 11.7 s."""
    from disc_detective import core
    (tmp_path / "BDMV" / "PLAYLIST").mkdir(parents=True)
    (tmp_path / "BDMV" / "CLIPINF").mkdir(parents=True)
    for clip in {c for pieces in items.values() for c, _, _ in pieces}:
        (tmp_path / "BDMV" / "CLIPINF" / (clip + ".clpi")).write_bytes(b"HDMV")
    for n in items:
        (tmp_path / "BDMV" / "PLAYLIST" / ("%05d.mpls" % n)).write_bytes(b"MPLS%d" % n)
    monkeypatch.setattr(core, "parse_mpls", lambda data: {"items": items[int(data[4:])]})
    monkeypatch.setattr(core, "clpi_entry_points", lambda data: [(11.7 + s, s * 1000 * 192) for s in range(0, 5000, 2)])


def test_a_playlist_playing_a_piece_deep_in_a_clip_is_that_part_of_it(tmp_path, monkeypatch):
    """Which part of a clip a playlist plays, by the clip's entry points: from the one at or before its start, to
    the first after its end, whole units; a bumper after it no matter; a piece from the clip's start a playlist as
    ever. Robin Hood's songs, an hour into the film's clip."""
    T, U = 45000, bdmenus.UNIT
    _pieces_disc(tmp_path, monkeypatch, {307: [("00800", 2950 * T, 3060 * T), ("00004", 0, T // 5)],
                                         304: [("00800", 12 * T, 140 * T)],
                                         306: [("00800", 224 * T, 293 * T), ("00800", 2950 * T, 3060 * T)]})
    [(clip, (start, stop))] = bdmenus.straight_pieces(str(tmp_path), "00307.mpls")
    assert clip == "00800.m2ts" and start % U == 0 and stop % U == 0
    assert start <= (2950 - 11.7) // 2 * 2 * 1000 * 192 and stop >= (3060 - 11.7) * 1000 * 192
    assert stop - start < 120 * 1000 * 192                  # (its part, not the clip up to it)
    assert bdmenus.straight_pieces(str(tmp_path), "00304.mpls") is None
    assert [c for c, _ in bdmenus.straight_pieces(str(tmp_path), "00306.mpls")] == ["00800.m2ts", "00800.m2ts"]


def test_a_playlist_starting_partway_into_a_clip_is_read_straight(tmp_path, monkeypatch):
    """The Lion King's song selections (704: 5 s of the film's clip from 45 s in, then a sing-along clip whole):
    ffplay's bluray: input found no settings for their sound there and played none, so they're read straight --
    every piece, in order, the first from its entry point; the sing-along clip whole."""
    T = 45000
    _pieces_disc(tmp_path, monkeypatch, {704: [("00905", int(45.06 * T), int(50.1 * T)), ("00916", int(11.7 * T), 200 * T)],
                                         701: [("00905", int(11.7 * T), 200 * T)]})
    pieces = bdmenus.straight_pieces(str(tmp_path), "00704.mpls")
    assert [c for c, _ in pieces] == ["00905.m2ts", "00916.m2ts"]
    (start, stop), (start2, _) = pieces[0][1], pieces[1][1]
    assert 0 < start <= (45.06 - 11.7) * 1000 * 192 < stop and start2 == 0
    assert bdmenus.straight_pieces(str(tmp_path), "00701.mpls") is None      # (from its clip's start: sound found)


def test_a_playlists_later_part_is_read_straight_from_its_own_pieces(tmp_path, monkeypatch):
    """The Dark Knight Rises' 00091.mpls(1) (2026-12-21): the playlist's silent behind-the-scenes clips after its
    film, a title of its own (core.mpls_parts). ffplay's bluray: input would play the playlist from the film's start,
    so the part's own pieces are read straight, each clip whole (its 1-s bridges left out, as any playlist's bumpers);
    the playlist's first part plays as ever."""
    T = 45000
    _pieces_disc(tmp_path, monkeypatch, {91: [("00004", int(11.7 * T), 9885 * T), ("00035", 0, T), ("00036", 0, 70 * T)]})
    from disc_detective import core
    parse = core.parse_mpls
    monkeypatch.setattr(core, "parse_mpls", lambda data: dict(parse(data), parts=[(0, 1), (1, 3)], item_chapters=[1, 0, 1],
                                                              chapter_times=[], video={}, item_video=[{}, {}, {}]))
    pieces = bdmenus.straight_pieces(str(tmp_path), "00091.mpls(1)")
    assert [c for c, _ in pieces] == ["00036.m2ts"] and pieces[0][1][0] == 0
    assert bdmenus.straight_pieces(str(tmp_path), "00091.mpls") is None      # (its film: from its clip's start)


def test_watching_a_playlist_of_a_piece_deep_in_a_clip_reads_that_part(monkeypatch):
    """The preview of such a playlist (Robin Hood's songs): its pieces read straight (watch_clip), not ffplay's
    bluray: input, which reads the clip up to it -- the outcome told as watch_clip's."""
    got = []
    monkeypatch.setattr(bdwatch, "straight_pieces", lambda source, playlist: [("00800.m2ts", (6144, 12288))])
    monkeypatch.setattr(bdwatch, "watch_clip", lambda source, clip, ffplay, **kw: got.append(
        (clip, kw["pieces"], kw["audio"], kw["forced"])) or "opening")
    english = [{"pid": 0x1100, "lang": "en", "codec": "DTS-HD MA"}, {"pid": 0x1103, "lang": "es", "codec": "AC3"}]
    assert bdmenus.watch_playlist("E:\\", "00308.mpls", "ffplay.exe", title="Love", tracks=english) == "opening"
    # (its audio the title's first, as the film's: not ffplay's own pick, Spanish)
    assert got == [("00800.m2ts", [("00800.m2ts", (6144, 12288))], "i:0x1100", None)]


def test_a_clip_stops_being_read_when_its_window_closes(tmp_path):
    FakeAacs.closed = []
    root = clip_disc(tmp_path, [unit(0xC0, k) for k in range(20)])
    player = FakePlayer(ends_after=3 * bdmenus.UNIT)
    w = bdmenus.ClipWatch(["ffplay"], bdmenus.clip_path(root, "00016"), root, "lib", opener=FakeAacs, popen=player).start()
    w._thread.join(timeout=5)
    assert len(player.fed) == 3 * bdmenus.UNIT and FakeAacs.closed == [True]


def test_killing_a_clips_watch_stops_its_player_and_closes_the_disc(tmp_path):
    import threading
    FakeAacs.closed = []
    gate = threading.Event()

    class Slow(FakeAacs):
        def decrypt(self, u):
            gate.wait(5)
            return super().decrypt(u)
    root = clip_disc(tmp_path, [unit(0xC0, k) for k in range(50)])
    player = FakePlayer()
    w = bdmenus.ClipWatch(["ffplay"], bdmenus.clip_path(root, "00016"), root, "lib", opener=Slow, popen=player).start()
    assert w.poll() is None
    gate.set()
    w.kill()
    assert player.code == -9 and FakeAacs.closed == [True] and w.poll() is not None


def test_a_disc_the_library_cant_open_says_why(tmp_path):
    root = clip_disc(tmp_path, [unit(0xC0, 1)])
    told = []

    def refuses(library, root):
        raise OSError("MakeMKV's library couldn't open the disc (error 7)")
    player = FakePlayer()
    w = bdmenus.ClipWatch(["ffplay"], bdmenus.clip_path(root, "00016"), root, "lib", opener=refuses, popen=player,
                          on_fail=told.append).start()
    w._thread.join(timeout=5)
    assert told == ["MakeMKV's library couldn't open the disc (error 7)"] and player.command is None


def test_watch_clip_plays_a_decrypted_folders_clip_as_it_is_and_says_what_it_lacks(tmp_path, monkeypatch):
    import subprocess
    from disc_detective import menus
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: started.append(cmd) or FakePlayer())
    monkeypatch.setattr(menus, "_watching", None)
    root = clip_disc(tmp_path, [unit(0x00, 1), unit(0x00, 2)])
    assert bdmenus.watch_clip(root, "00016.m2ts", None) == "ffplay"
    assert bdmenus.watch_clip(root, "00099.m2ts", "ffplay.exe") == "file"
    assert bdmenus.watch_clip(root, "00016.m2ts", "ffplay.exe", title="S02E02") == "playing"
    assert started[-1][-2:] == ["-i", bdmenus.clip_path(root, "00016.m2ts")] and "S02E02" in started[-1]
    assert started[-1][started[-1].index("-vst") + 1] == "i:0x1011"          # (the main video, not a picture-in-picture)
    (tmp_path / "BDMV" / "STREAM" / "00016.m2ts").write_bytes(unit(0xC0, 1))
    monkeypatch.setattr(bdwatch, "mmbd_library", lambda: None)
    assert bdmenus.watch_clip(root, "00016.m2ts", "ffplay.exe") == "library"


def write_template(tmp_path, folder="00000"):
    """A menu template in plain text files, made up in the shape of Spider-Man's Blu-ray's: streams.xml naming
    the videos' playlists (a comment before its declaration, a commented-out entry), template.xml's pages, and
    dictionary.txt's words, a column per language (a quoted text over two lines, a stray Windows-1252 byte)."""
    jar = tmp_path / "BDMV" / "JAR" / folder
    jar.mkdir(parents=True)
    (jar / "streams.xml").write_text(
        "﻿<!-- Streams -->\n<?xml version=\"1.0\"?>\n<streams><playlist>\n<feature>00001</feature>\n"
        "<added-value>\n<behind_0>00345</behind_0>\n<behind_1>00306</behind_1>\n<tv_1>00331</tv_1>\n"
        "<SF_3>00317</SF_3> <!-- Gag Outtakes -->\n<t00>00009</t00>\n<!-- <old_1>00777</old_1> -->\n"
        "</added-value></playlist></streams>\n", encoding="utf-8")
    (jar / "template.xml").write_text(
        "<?xml version=\"1.0\"?>\n<template>\n<special_features>\n"
        "<button-text>sf_0,sf_1,sf_2,sf_3,sf_4</button-text>\n"
        "<!-- <button>#old_1</button> -->\n"
        "<button>GAME,AV_1,#SF_3,AV_2,#t00</button>\n<menus>\n<GAME><button>~6</button></GAME>\n"
        "<AV_1><button-text>behind_0,behind_1</button-text><button>#behind_0,#behind_1</button></AV_1>\n"
        "<AV_2><button-text>tv_1</button-text><button>#tv_1</button>\n"
        "<button-text menu-language=\"jpn\">tv_9</button-text><button menu-language=\"jpn\">#tv_9</button></AV_2>\n"
        "</menus>\n</special_features>\n</template>\n", encoding="utf-8")
    (jar / "dictionary.txt").write_bytes(
        "﻿Item Type\teng\tspa\nsf_0\tTRIVIA\tTRIVIA\nsf_1\t\"BEHIND THE SCENES\nOF SPIDER-MAN".encode() + b"\x99\"\tDETR\xc3\x81S\n"
        + "sf_2\tGAGS & OUTTAKES\tTOMAS\nsf_3\tTV SPOTS\tANUNCIOS\nsf_4\tPREVIEWS\tAVANCES\nbehind_0\tPLAY ALL\tTODO\n"
          "behind_1\t    COSTUME DESIGN \tVESTUARIO\ntv_1\tAMAZING\tASOMBROSO\ntv_9\tCINGULAR\tCINGULAR\n".encode())
    return str(tmp_path)


def test_a_menu_template_in_plain_text_files_is_found_by_its_shape(tmp_path):
    """A menu template's files (streams.xml, template.xml, dictionary.txt) make a disc's style one, whoever made it;
    a folder missing one, or with the names but not their shape, isn't."""
    root = write_template(tmp_path / "a")
    (tmp_path / "a" / "BDMV" / "index.bdmv").write_bytes(index("hdmv", "bdj"))
    assert bdmenus.menu_style(root) == {"menu": "BD-J", "framework": "menu template"}
    b = tmp_path / "b" / "BDMV" / "JAR" / "00000"
    b.mkdir(parents=True)
    for name in bdmenus.TEMPLATE_FILES:
        (b / name).write_text("nothing of the kind")
    assert bdmenus.template_film(str(tmp_path / "b")) == ([], {})
    (tmp_path / "a" / "BDMV" / "JAR" / "00000" / "dictionary.txt").unlink()
    assert bdmenus.template_film(root) == ([], {})


def test_a_menu_templates_files_name_each_title_by_its_button(tmp_path):
    """Each page's buttons, their words' keys paired with what each does, in order: "#key" plays the video
    streams.xml gives that key, "AV_1" opens that page, whose button's words are its heading. Only the language
    with no menu-language of its own (English), what's commented out left out, the words recased; then through
    project_labels as any menu project's: the film, its Play All, a TV spot its own trailer, previews an ad."""
    root = write_template(tmp_path)
    entries, texts = bdmenus.template_film(root)
    assert [(e["name"], e["playlist"], e.get("under")) for e in entries] == [
        ("FPL_MainFeature", "00001.mpls", None),
        ("SF_Play_All_behind_0", "00345.mpls", "Behind the Scenes of Spider-Man"),
        ("SF_behind_1", "00306.mpls", "Behind the Scenes of Spider-Man"),
        ("SF_SF_3", "00317.mpls", None), ("SF_tv_1", "00331.mpls", "TV Spots"), ("SF_t00", "00009.mpls", None)]
    assert texts["00306.mpls"] == "Costume Design" and texts["00317.mpls"] == "Gags & Outtakes"
    titles = [{"id": i, "duration": d, "role": r} for i, d, r in (
        ("00001.mpls", 7272, "feature"), ("00345.mpls", 1940, "extra"), ("00306.mpls", 508, "extra"),
        ("00317.mpls", 185, "extra"), ("00331.mpls", 33, "junk"), ("00009.mpls", 524, "extra"))]
    labels = bdmenus.project_labels(titles, entries, "Spider-Man", None, texts)
    assert labels["00001.mpls"]["type"] == "MainMovie"
    assert "00345.mpls" not in labels and bdmenus.project_play_alls(titles, entries) == ["00345.mpls"]
    assert (labels["00306.mpls"]["type"], labels["00306.mpls"]["title"], labels["00306.mpls"]["exact"]) == ("Extra", "Costume Design", True)
    assert (labels["00331.mpls"]["type"], labels["00331.mpls"]["title"]) == ("Trailer", "Amazing")
    assert labels["00009.mpls"]["type"] == "Promo"


def test_a_menu_templates_pages_fill_the_menu_tree_even_its_main_menu_with_no_actions(tmp_path):
    """The template's pages are a menu tree (since 2026-12-14, the shared form), its titles and headings worked out
    there: each subpage by its path, opened by its button; a video's button plays its playlist. Spider-Man's main
    menu ("root") lists its buttons' words but not what they do (the framework's): kept as a partial page, the
    tree's root, no action guessed."""
    root = write_template(tmp_path)
    template = os.path.join(root, "BDMV", "JAR", "00000", "template.xml")
    with open(template, encoding="utf-8") as fh:
        text = fh.read()
    with open(template, "w", encoding="utf-8") as fh:
        fh.write(text.replace("<template>\n", "<template>\n<root><button-text>sf_0,sf_4</button-text></root>\n"))
    tree, feature = bdtemplate._template_tree(root)
    assert feature == 1 and tree["root"] == "root"
    assert [tree["buttons"][b]["action"] for b in tree["pages"]["root"]["buttons"]] == [None, None]
    sf = tree["pages"]["special_features"]["buttons"]
    assert [tree["buttons"][b]["action"] for b in sf] == [
        {"opens": "special_features/GAME"}, {"opens": "special_features/AV_1"}, {"plays": 317, "chapter": None},
        {"opens": "special_features/AV_2"}, {"plays": 9, "chapter": None}]
    assert tree["pages"]["special_features/GAME"]["buttons"] == []          # (a trivia game: no button words)
    assert menutree.heading(tree, "special_features/AV_1") == "Behind the Scenes of Spider-Man"
    # (the menu's order, a page's buttons where its button opens it)
    assert list(menutree.played(tree)) == [345, 306, 317, 331, 9]
    assert menutree.missing(menutree.coverage(tree)) == ["ways"]           # (the main menu opens nothing known)


def test_a_menu_templates_fixed_buttons_open_the_pages_their_keys_name(tmp_path):
    """Spider-Man's main menu has no <button> list (the framework fixes what its buttons do), but each key names a
    top page: "Special Features" special_features (a last "s" either way: "Languages" language). Those buttons
    open those pages -- every title then has its way from the main menu, its trail, and a title on Special
    Features itself that page's heading; a key naming no page (Play Movie) opens nothing."""
    root = write_template(tmp_path)
    jar = os.path.join(root, "BDMV", "JAR", "00000")
    with open(os.path.join(jar, "template.xml"), encoding="utf-8") as fh:
        text = fh.read()
    with open(os.path.join(jar, "template.xml"), "w", encoding="utf-8") as fh:
        fh.write(text.replace("<template>\n", "<template>\n<root><button-text>Play Movie,Special Features"
                                              "</button-text></root>\n"))
    with open(os.path.join(jar, "dictionary.txt"), "ab") as fh:
        fh.write(b"Play Movie\tPLAY MOVIE\tREPRODUCIR\nSpecial Features\tSPECIAL FEATURES\tEXTRAS\n")
    tree, _feature = bdtemplate._template_tree(root)
    assert [tree["buttons"][b]["action"] for b in tree["pages"]["root"]["buttons"]] == [None, {"opens": "special_features"}]
    assert menutree.missing(menutree.coverage(tree)) == []
    got = {e["playlist"]: (e.get("trail"), e.get("under")) for e in bdmenus.template_film(root)[0]}
    assert got["00306.mpls"] == (["Special Features", "Behind the Scenes of Spider-Man"], "Behind the Scenes of Spider-Man")
    assert got["00317.mpls"] == (["Special Features"], "Special Features")


def test_makemkvs_library_found_on_each_system(monkeypatch, tmp_path):
    """MakeMKV's libmmbd (the unlock: menus, credits, a Play All's episodes) found on Linux and macOS too: in its
    usual places, or beside makemkvcon wherever that's installed (its lib folder); none, None."""
    from disc_detective import bdhdmv, core
    lib = tmp_path / "usr" / "lib"
    lib.mkdir(parents=True)
    monkeypatch.setattr(bdwatch, "MMBD_DIRS", {"posix": (str(lib),), "darwin": (str(tmp_path / "Applications"),)})
    monkeypatch.setattr(core, "find_makemkvcon", lambda: None)
    assert bdmenus.mmbd_library("posix") is None
    (lib / "libmmbd.so.0").write_bytes(b"")
    assert bdmenus.mmbd_library("posix") == str(lib / "libmmbd.so.0")
    app = tmp_path / "Tools" / "MakeMKV.app" / "Contents"           # (an app kept outside /Applications)
    (app / "MacOS").mkdir(parents=True)
    (app / "lib").mkdir()
    (app / "lib" / "libmmbd.dylib").write_bytes(b"")
    assert bdmenus.mmbd_library("darwin") is None
    monkeypatch.setattr(core, "find_makemkvcon", lambda: str(app / "MacOS" / "makemkvcon"))
    assert bdmenus.mmbd_library("darwin") == str(app / "lib" / "libmmbd.dylib")
    monkeypatch.setattr(bdmenus, "mmbd_library", lambda: "found")
    assert bdhdmv.aacs_library() == "found"                         # (the unlock asks the same lookup)


def test_a_warner_film_disc_in_the_frameworks_newer_form_names_its_titles(tmp_path, monkeypatch):
    """Deathly Hallows part 1's: the film under states.prop's playlistIds, each featurette a button whose Enter
    plays its clip (playEC, as Arrow's extras), named from its object and kept with the words of the button that
    opens its page (under). A button that opens a page, or starts a title, plays nothing listed."""
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "04518").mkdir(parents=True)
    (jar / "15631").mkdir()
    (jar / "04518" / "images.txt").write_text("sf_focus_sel_png,sheet.png,0,0,10,10\n")
    (jar / "04518" / "menu_base.prop").write_text(
        "sf_Menu.children=button_MMM,button_focusPt\n"
        "button_MMM.onEnterPressed=featureController.jumpTitle,23\n"
        "button_focusPt.images=sf_focus_nor_png,sf_focus_sel_png,sf_focus_sel_png\n"
        "button_focusPt.onEnterPressed=menuController.activateMenu,focus_Menu\n"
        "focus_Menu.children=focus_carousel\n"
        "focus_carousel.children=button_playall,button_lastdays\n"
        "button_playall.onEnterPressed=ecController.playEC,ec,207\n"
        "button_lastdays.images=sf_focus_lastdays_nor_png,sf_focus_lastdays_sel_png,sf_focus_lastdays_sel_png\n"
        "button_lastdays.onEnterPressed=ecController.playEC,ec,201\n"
        "button_again.onEnterPressed=ecController.playEC,ec,201\n")
    (jar / "15631" / "states.prop").write_text("main_movie.playlistIds=100\n")
    entries, texts = bdmenus.wb_film(str(tmp_path))
    assert [(e["name"], e["playlist"], e["seconds"]) for e in entries] == [
        ("FPL_MainFeature", "00100.mpls", None), ("SF_Playall", "00207.mpls", None), ("SF_Lastdays", "00201.mpls", None)]
    titles = [{"id": "00100.mpls", "role": "feature", "duration": 8765}]
    assert bdmenus.project_labels(titles, entries)["00100.mpls"]["type"] == "MainMovie"    # (no time: none doubted)
    assert texts == {} and not any("under" in e for e in entries)     # (nothing to read the art with)
    said = {"sf_focus_sel_png": "FOCUS POINTS", "sf_focus_lastdays_sel_png": "THE LAST DAYS OF PRIVET DRIVE"}
    monkeypatch.setattr(bdwarner, "_sheet_reader", lambda folder, read, groups=None: (lambda name: said.get(name, ""), lambda name: None))
    entries, texts = bdmenus.wb_film(str(tmp_path), read=lambda image: "")
    assert texts == {"00201.mpls": "The Last Days of Privet Drive"}            # (a menu's capitals, as any's)
    assert [e.get("under") for e in entries] == [None, "Focus Points", "Focus Points"]   # (headings as names, any menu's)


def test_a_warner_bonus_disc_with_no_main_movie_has_its_extras_read(tmp_path):
    """The Hobbit: An Unexpected Journey's theatrical bonus disc (HOBBIT_PART1): its states.prop names no main
    movie (its states only a header, a disclaimer and a footer), and the reader stopped there ("a TV disc"),
    so none of its 18 extras was read though its menu_base.prop plays each. No main movie: a bonus disc's
    extras alone, nothing taken for the film."""
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "04518").mkdir(parents=True)
    (jar / "15631").mkdir()
    (jar / "04518" / "images.txt").write_text("sf01_sel_png,sheet.png,0,0,10,10\n")
    (jar / "04518" / "menu_base.prop").write_text(
        "sf_carousel.children=newzealand,vidBlogs\n"
        "newzealand.onEnterPressed=ecController.playEC,ec,201\n"
        "vidBlogs.onEnterPressed=menuController.activateMenu,vidBlogs_Menu\n"
        "vidBlogs_Menu.children=btn_vid_playall,btn_vid01\n"
        "btn_vid_playall.onEnterPressed=ecController.playEC,ecft,222\n"
        "btn_vid01.onEnterPressed=ecController.playEC,ec,202\n")
    (jar / "15631" / "states.prop").write_text("header.playlistIds=2\necftfooter.playlistIds=7\n")
    entries, _texts = bdmenus.wb_film(str(tmp_path))
    assert [(e["name"], e["playlist"]) for e in entries] == [
        ("SF_Newzealand", "00201.mpls"), ("SF_Vid_Playall", "00222.mpls"), ("SF_Extra_00202", "00202.mpls")]
    assert [e.get("unnamed") for e in entries] == [None, None, True]    # ("btn_vid01" only numbers its button)


def test_a_warner_button_with_no_words_is_named_by_its_boxs_title(tmp_path, monkeypatch):
    """The Hobbit Appendices Part 7's English menu: each feature button's picture is an arrow (the Play All's a
    running time, "04:31:11"), its title only in the box it shows when selected -- title, dates, description. So
    the buttons were named "04:31:11", "1", or by their objects ("Root Sf 01"). Now a reading with no letter
    names nothing; a wordless button takes its box's title, the words before its dates ("Oct0Ber 2011": an o read
    as a zero); a box with no dates names nothing (one of a description alone); an object named only by its place
    ("root_sf01") leaves its title unnamed, yours to name; "root_intro" is Intro."""
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "04518").mkdir(parents=True)
    (jar / "15631").mkdir()
    (jar / "04518" / "images.txt").write_text("x,sheet.png,0,0,10,10\n")
    lines = ["root.children=root_intro,root_playall,root_sf01,root_sf07,root_sf08"]
    for button, plays in (("root_intro", 201), ("root_playall", 202), ("root_sf01", 203), ("root_sf07", 209),
                          ("root_sf08", 210)):
        lines += ["%s.images=,%s_sel_png,%s_sel_png" % (button, button, button),
                  "%s.onEnterPressed=ecController.playEC,ec,%d" % (button, plays)]
        if button.startswith("root_sf"):
            box = "minimenu_" + button[-2:]
            # (either form: Five Armies Appendices' names the playlist too)
            form = "displayPreviewPlaylistMenu,%s,%d,0" % (box, plays) if button == "root_sf08" else "displayPreviewMenu,%s" % box
            lines += ["%s.onFocused=previewBoxController.%s" % (button, form),
                      "%s.children=%s_pointer,%s_box,%s_image" % (box, box, box, box),
                      "%s_pointer.images=HL_pointer_rt_png" % box, "%s_box.images=desc_box_png" % box,
                      "%s_image.images=mm_sf%s_desc_png" % (box, button[-2:])]
    (jar / "04518" / "menu_base.prop").write_text("\n".join(lines) + "\n")
    (jar / "15631" / "states.prop").write_text("ecftfooter.playlistIds=7\n")
    said = {"root_playall_sel_png": "04:31:11", "root_sf07_sel_png": "1",
            "mm_sf01_desc_png": "1 DAYS UNTIL 1ST DAY OF SHOOT Our journey begins with the countdown to filming.",
            "mm_sf07_desc_png": "The Misty Mountains September - October 2011 The Company is soaked in a storm.",
            "mm_sf08_desc_png": "Goblin Town Oct0Ber 2011 Barry Humphries degenerates into the Great Goblin."}
    monkeypatch.setattr(bdwarner, "_sheet_reader", lambda folder, read, groups=None: (lambda name: said.get(name, ""), lambda name: None))
    entries, texts = bdmenus.wb_film(str(tmp_path), read=lambda image: "")
    assert texts == {"00209.mpls": "The Misty Mountains", "00210.mpls": "Goblin Town"}
    named = {e["playlist"]: (e["name"], bool(e.get("unnamed"))) for e in entries}
    assert named["00201.mpls"] == ("SF_Intro", False)
    assert named["00203.mpls"][1] and named["00202.mpls"][1] is False     # (unnamed, yours; the Play All isn't)
    assert bdwarner.box_title("Rhosgobel May 2011 Peter Jackson is inspired") == "Rhosgobel"
    assert bdwarner.box_title("May the Best Man Win: a look back") == ""          # (a month, no year: no dates)


def test_warners_english_menu_is_found_whatever_its_case(tmp_path):
    """The Hobbit's Appendices Part 7 has its menu in seven languages, German's folder (03220) first; its
    sheets say "composite_HOBBIT_BDX1_ENG_1" in capitals, and only "_eng" in small letters (Arrow's
    "s1_eng_1") was looked for, so the German menu was read. "_eng" either case, as a name's own part:
    a "spoken_english" button picture in every language's sheets isn't a sign."""
    jar = tmp_path / "BDMV" / "JAR"
    for folder, sheet in (("03220", "DEU"), ("04518", "ENG"), ("05664", "FRA")):
        (jar / folder).mkdir(parents=True)
        (jar / folder / "menu_base.prop").write_text("root.children=root_sf01\n")
        (jar / folder / "images.txt").write_text(
            "spoken_english_nor_png,composite_HOBBIT_BDX1_%s_1.png,0,0,10,10\n" % sheet)
    assert os.path.basename(bdwarner._wb_folders(str(tmp_path))[0]) == "04518"
    (jar / "04518" / "images.txt").write_text("spoken_english_nor_png,composite_HOBBIT_BDX1_1.png,0,0,10,10\n")
    assert os.path.basename(bdwarner._wb_folders(str(tmp_path))[0]) == "03220"     # (none English: the first)


def test_a_warner_buttons_reading_is_joined_where_its_object_is_named_as_one_word(tmp_path, monkeypatch):
    """The Matrix's Blu-ray (2026-12-07): RapidOCR read the Whoa TV spot's button "WHO A", the letters split by their
    spacing. Its object says "tvspots_whoa.name=whoa": with the dictionary, the reading's two words are joined
    where the name spells them as one (bdwarner._named_words; test_two_words_are_joined_when_the_disc_spells_them_joined).
    "TheMatrixTVSpots" keeps its four words. The names never fix spellings (2026-12-25: handed to the read as the
    disc's spellings, Deathly Hallows part 1's "HagridsMotorbike" made "Hagrids's Motorbike"); no dictionary, no join."""
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "04518").mkdir(parents=True)
    (jar / "15631").mkdir()
    (jar / "04518" / "menu_base.prop").write_text(
        "root.children=matrix_tv_spots\n"
        "matrix_tv_spots.name=TheMatrixTVSpots\n"
        "matrix_tv_spots.image=spots_png\n"
        "matrix_tv_spots.activateMenu=tv_spots_popup,RIGHT,39\n"
        "tv_spots_popup.children=tvspots_whoa\n"
        "tvspots_whoa.name=whoa\n"
        "tvspots_whoa.image=whoa_png\n"
        "tvspots_whoa.videoStream=25,16029000000\n"
        "tvspots_whoa.class=com.wb.bdj.menu.SpecialFeatureClipButtonHelper,tvspots_whoa_preview\n")
    (jar / "15631" / "states.prop").write_text("main_movie.streamIds=100\n")
    said = {"spots_png": "THE MATRIX TV SPOTS", "whoa_png": "WHO A"}
    monkeypatch.setattr(bdwarner, "_sheet_reader", lambda folder, read, groups=None: (lambda name: said.get(name, ""), lambda name: None))
    known = lambda w: w.lower() in {"who", "a", "whoa", "the", "matrix", "tv", "spots"}
    entries, texts = bdmenus.wb_film(str(tmp_path), read=lambda image: "", is_word=known)
    assert texts == {"00025.mpls": "Whoa"}
    assert [e.get("under") for e in entries if e["playlist"] == "00025.mpls"] == ["The Matrix TV Spots"]
    assert bdmenus.wb_film(str(tmp_path), read=lambda image: "")[1] == {"00025.mpls": "Who A"}


def test_two_words_are_joined_when_the_disc_spells_them_joined():
    """Two words read side by side are never joined ("Up Set"), unless the disc's own files spell the joined word
    and it's a word: The Matrix's "WHO A" (its button object named "whoa") -> WHOA. Deathly Hallows part 1's objects
    run real words together ("Lastdays", "Deatheaters", "Playall"): "THE LAST DAYS" stays apart, lastdays being no
    word (the first try, joining by the name alone, made "The Lastdays of Privet Drive": 2026-12-25)."""
    words = {"who", "a", "whoa", "the", "last", "days", "up", "set"}
    known = lambda w: w.lower() in words
    assert menus.join_split_words("WHO A", known, ["whoa"]) == "WHOA"
    assert menus.join_split_words("WHO A", known) == "WHO A"
    assert menus.join_split_words("THE LAST DAYS", known, ["Lastdays"]) == "THE LAST DAYS"
    assert menus.join_split_words("Up Set", known, ["The", "Matrix"]) == "Up Set"


def test_warners_menu_file_fills_the_menu_tree_its_pages_where_a_button_opens_them(tmp_path):
    """Warner's menu_base.prop as a menu tree (since 2026-12-14, the shared form; its titles' headings from there):
    a page each object a button activates, a button each object opening a page or playing a clip, either form; a
    button's page the nearest page climbing its parents (Deathly Hallows part 1's lastdays: focus_carousel, then
    focus_Menu), none where no page is known -- kept all the same, partial. Starting a title (jumpTitle) is no
    button here."""
    path = tmp_path / "menu_base.prop"
    path.write_text(
        "sf_Menu.children=button_MMM,button_focusPt,millennium\n"
        "button_MMM.onEnterPressed=featureController.jumpTitle,23\n"
        "button_focusPt.images=sf_focus_nor_png,sf_focus_sel_png,sf_focus_sel_png\n"
        "button_focusPt.onEnterPressed=menuController.activateMenu,focus_Menu\n"
        "focus_Menu.children=focus_carousel\n"
        "focus_carousel.children=button_lastdays\n"
        "button_lastdays.images=sf_focus_lastdays_nor_png,sf_focus_lastdays_sel_png,sf_focus_lastdays_sel_png\n"
        "button_lastdays.onEnterPressed=ecController.playEC,ec,201\n"
        "millennium.videoStream=200,206000000000\n"
        "millennium.class=com.wb.bdj.menu.SpecialFeatureClipButtonHelper,millennium_preview,special_features\n")
    tree = bdwarner._wb_tree(bdwarner._props(str(path)))
    assert list(tree["pages"]) == ["focus_Menu"] and tree["root"] is None
    assert {b: (x["page"], x["action"], x["picture"]) for b, x in tree["buttons"].items()} == {
        "button_focusPt": (None, {"opens": "focus_Menu"}, "sf_focus_sel_png"),
        "button_lastdays": ("focus_Menu", {"plays": 201, "chapter": None}, "sf_focus_lastdays_sel_png"),
        "millennium": (None, {"plays": 200, "chapter": None}, None)}
    assert tree["buttons"]["button_lastdays"]["state"] == "ec" and "state" not in tree["buttons"]["millennium"]
    assert menutree.heading(tree, "focus_Menu", {"sf_focus_sel_png": "FOCUS POINTS"}.get) == "FOCUS POINTS"
    assert menutree.missing(menutree.coverage(tree)) == ["button pages", "root", "ways"]


def test_warners_menu_file_fills_the_menu_tree_from_its_root_the_older_forms_openers_too(tmp_path):
    """Warner's menu bar (the object named root: Half-Blood Prince's TopMenu, Deathly Hallows part 1's RootMenu) is
    the tree's root page, and the older form's "special_features.activateMenu=special_features_popup,UP,38" opens a
    page (Half-Blood Prince: before 2026-12-14 its 15 featurettes sat on no known page, with no way in and no
    heading). A button that plays and names a page too keeps playing (its inmovie_on); a name opening nothing
    in the file opens no page."""
    path = tmp_path / "menu_base.prop"
    path.write_text(
        "root.children=special_features,bd_live\n"
        "root.activateMenu=\n"
        "special_features.image=mmm_nor_png,mmm_sel_png,mmm_sel_png\n"
        "special_features.activateMenu=special_features_popup,UP,38\n"
        "bd_live.activateMenu=no_such_page\n"
        "special_features_popup.children=millennium,mmm_group\n"
        "special_features_popup.activateMenu=\n"
        "millennium.videoStream=200,206000000000\n"
        "millennium.class=com.wb.bdj.menu.SpecialFeatureClipButtonHelper,millennium_preview,special_features\n"
        "mmm_group.children=inmovie_on\n"
        "inmovie_on.videoStream=100,9210000000000\n"
        "inmovie_on.class=com.wb.bdj.menu.SpecialFeatureClipButtonHelper\n"
        "inmovie_on.activateMenu=mmm_popup\n"
        "mmm_popup.children=\n")
    tree = bdwarner._wb_tree(bdwarner._props(str(path)))
    assert tree["root"] == "root" and set(tree["pages"]) == {"root", "special_features_popup", "mmm_popup"}
    assert {b: (x["page"], x["action"]) for b, x in tree["buttons"].items()} == {
        "special_features": ("root", {"opens": "special_features_popup"}),
        "millennium": ("special_features_popup", {"plays": 200, "chapter": None}),
        "inmovie_on": ("special_features_popup", {"plays": 100, "chapter": None})}
    places = menutree.title_places(tree, {"mmm_sel_png": "Maximum Movie Mode"}.get)
    assert places[200]["trail"] == ["Maximum Movie Mode"]
    assert menutree.heading(tree, "special_features_popup", {"mmm_sel_png": "Maximum Movie Mode"}.get) == \
        "Maximum Movie Mode"


def test_a_discs_menu_files_are_logged_with_the_playlists_they_name(tmp_path):
    """Files under BDMV/JAR that may hold a menu's content, surveyed for the disc's playlists: which name how many
    (a number as a playlist's file is written, or on a line about playlists; not any number) -- the file to study
    for a layout not read yet -- then the titles read, or why none: a layout not read yet, or nothing in them."""
    (tmp_path / "BDMV" / "PLAYLIST").mkdir(parents=True)
    for n in (100, 201, 202, 900):
        (tmp_path / "BDMV" / "PLAYLIST" / ("%05d.mpls" % n)).write_bytes(b"MPLS")
    jar = tmp_path / "BDMV" / "JAR" / "00000"
    jar.mkdir(parents=True)
    (jar / "a.bin").write_bytes(b"00201")
    (jar / "fonts.txt").write_text("glyph 100 201 width 202\n")          # (numbers, nothing about playlists)
    lines = bdmenus.files_lines(str(tmp_path))
    assert lines == ["possible menu content in its files: 2 under BDMV/JAR; none names its playlists",
                     "no titles in them to read: its menu's content likely inside its code"]
    (jar / "streams.xml").write_text("<added-value><B_0>00201</B_0><!-- Bloopers --><X>00333</X></added-value>\n"
                                     "<feature-playlist>100</feature-playlist>\n")
    lines = bdmenus.files_lines(str(tmp_path))
    assert lines == ["possible menu content in its files: 3 under BDMV/JAR; 2 of its playlists named in 00000/streams.xml (2)",
                     "no titles could be read from them: a layout not read yet"]
    (jar / "menu_base.prop").write_text("button_x.onEnterPressed=ecController.playEC,ec,202\n")
    (tmp_path / "BDMV" / "JAR" / "15631").mkdir()
    (tmp_path / "BDMV" / "JAR" / "15631" / "states.prop").write_text("main_movie.playlistIds=100\n")
    lines = bdmenus.files_lines(str(tmp_path))
    assert "Warner's framework" in lines[0] and "menu_base.prop (1)" in lines[0]
    assert lines[1] == "2 titles read from them (Warner's menu files)"
    # (an entry's number after a two-byte zero, a short word after it: Winter Soldier's 4K's bluray_project.bin)
    uhd = tmp_path / "uhd" / "BDMV" / "JAR" / "03001"
    uhd.mkdir(parents=True)
    entry = lambda name, num, secs: (struct.pack(">H", len(name)) + name + b"\x00\x00" + struct.pack(">I", num)
                                     + struct.pack(">H", 2) + b"2D" + struct.pack(">ff", 23.976, secs))
    (uhd / "bluray_project.bin").write_bytes(b"\x00\x04Film" + entry(b"FPL_MainFeature", 800, 8154.1)
                                             + entry(b"TMPL Main Menu", 149, 600.0) + b"\x00" * 16)
    assert bdmenus.menu_project(str(tmp_path / "uhd")) == [
        {"name": "FPL_MainFeature", "playlist": "00800.mpls", "fps": 23.976, "seconds": 8154.1},
        {"name": "TMPL Main Menu", "playlist": "00149.mpls", "fps": 23.976, "seconds": 600.0}]
    assert bdmenus.files_lines(str(tmp_path / "none")) == []
    # (a Java menu all in its code, The Sorcerer's Apprentice's: .jar files, picture sheets, no text)
    code = tmp_path / "code" / "BDMV" / "JAR"
    (code / "00001").mkdir(parents=True)
    (code / "00000.jar").write_bytes(b"PK")
    (code / "88887.jar").write_bytes(b"PK")
    (code / "00001" / "sheet.png").write_bytes(b"png")
    assert bdmenus.files_lines(str(tmp_path / "code")) == [
        "no plain text menu files (2 .jar under BDMV/JAR): its menu's content likely inside its code"]


def test_a_templates_streams_file_lists_its_extras_by_its_authors_notes_never_naming_them(tmp_path):
    """A menu template's streams.xml (Enchanted's): each video under <added-value> with a note beside it an extra,
    switched-off lines and videos without a note left out, the film its <feature>. The notes never name them (the
    user's, 2026-12-10: only a dictionary, kept general); without its menu's pages to read buttons off, each is
    yours to name."""
    jar = tmp_path / "BDMV" / "JAR" / "00000" / "menus"
    jar.mkdir(parents=True)
    (jar / "streams.xml").write_text(
        "<!-- header -->\n<?xml version=\"1.0\"?>\n<streams><playlist>\n"
        "<!--\n<start>00100</start>\n-->\n<feature>00001</feature>\n<added-value>\n"
        "<F_0>00005</F_0><!-- Happy Working Song -->\n<B_0>00002</B_0><!-- BLOOPERS -->\n"
        "<DS_0>00014</DS_0><!-- Play ALL-->\n<X_0>00030</X_0>\n<!-- <Y_0>00031</Y_0><!-- Gone --> -->\n"
        "</added-value></playlist></streams>\n")
    entries, texts = bdmenus.streams_film(str(tmp_path))
    assert [(e["playlist"], bool(e.get("unnamed"))) for e in entries] == [
        ("00001.mpls", False), ("00005.mpls", True), ("00002.mpls", True), ("00014.mpls", True)]
    assert entries[0]["name"] == "FPL_MainFeature" and texts == {}
    # (notes about nothing: not this reader's disc)
    (jar / "streams.xml").write_text("<streams><feature>00001</feature><added-value><F_0>00005</F_0></added-value></streams>")
    assert bdmenus.streams_film(str(tmp_path)) == ([], {})


def test_a_streams_templates_pages_make_its_menu_tree_its_code_linking_each_button(tmp_path):
    """Enchanted's menus beside its streams.xml: each Menu*.xml a page, its "buttons" group's widgets its buttons in
    order, each by its picture on a sprite sheet (Eng1.txt: "name,x,y,w,h"). Its code makes each page's class with
    the page's name; a key's prefix and the button's number ("DS_" + n) plays the nth key, a switch's case naming a
    key plays it, one key alone the button whose picture's name shares a word with its note ("credits"). A button
    naming a page opens it (its id "bonus", MenuBonus); a page named for the audio sets it. The root the first page
    made. Each title named by its button's words, its trail by the buttons leading to it, all read handed the words
    the files spell out (the notes', pages' and pictures': its dictionary, to put a reading right by)."""
    import zipfile
    from PIL import Image
    from disc_detective import menutree
    menus_dir = tmp_path / "BDMV" / "JAR" / "00000" / "menus"
    eng = menus_dir / "eng"
    eng.mkdir(parents=True)
    (menus_dir / "streams.xml").write_text(
        "<streams><playlist><feature>00001</feature><added-value>\n"
        "<B_0>00002</B_0><!-- Bloopers -->\n<DS_0>00014</DS_0><!-- Play ALL-->\n"
        "<DS_1>00009</DS_1><!-- Karate -->\n<DF_0>00111</DF_0><!-- DFiles Credits -->\n"
        "</added-value></playlist><feature><audio-streams>engPCM,fra</audio-streams></feature></streams>\n")
    pics = ["X_tmt1_en_features_nor", "X_tmt1_en_scene_nor", "X_tmt2_en_dFiles_nor", "X_tmt2_en_bloopers_nor",
            "X_tmt2_en_deleted_nor", "X_tmt3_en_playAll_nor", "X_tmt3_en_leaving_nor", "X_tmt3_en_play_nor",
            "X_tmt3_en_credits_nor", "X_tmt3_en_English_nor"]
    (eng / "Eng1.txt").write_text("dummy.png,0,0,0,0\n" + "".join(
        "%s.png,%d,0,10,10\n" % (p, 10 * k) for k, p in enumerate(pics)))
    sheet = Image.new("RGBA", (10 * len(pics), 10))
    for i in range(len(pics)):              # (each picture its own shade: the fake reader knows it by that)
        sheet.paste((i * 20, 0, 0, 255), (i * 10, 0, i * 10 + 10, 10))
    sheet.save(eng / "Eng1.png")

    def page(name, widgets):
        (eng / ("%s.xml" % name)).write_text('<?xml version="1.0"?>\n<resource><widget id="bg"><texture><ref>bg.png'
                                             '</ref></texture></widget><group id="buttons">' + "".join(
            '<widget id="%s"><texture><ref>%s.png</ref></texture></widget>' % (wid or p, p) for wid, p in widgets)
            + "<!-- <widget id=\"gone\"><texture><ref>gone.png</ref></texture></widget> --></group></resource>")
    page("MenuAOMain", [("bonus", pics[0]), ("scenes", pics[1])])
    page("MenuBonus", [(None, pics[2]), (None, pics[3]), (None, pics[4])])
    page("MenuDeleted", [(None, pics[5]), (None, pics[6])])
    page("MenuDFiles", [(None, pics[7]), (None, pics[8])])
    page("MenuAudio", [(None, pics[9])])
    append = "java.lang.StringBuffer.append(I)Ljava/lang/StringBuffer;"
    with zipfile.ZipFile(tmp_path / "BDMV" / "JAR" / "00000.jar", "w") as z:
        z.writestr("Main.class", _class({"i": [("new", "r"), ("str", "MenuAOMain"), ("call", "r.<init>"),
                                               ("new", "c"), ("str", "MenuBonus"), ("call", "c.<init>"),
                                               ("new", "b"), ("str", "MenuDeleted"), ("call", "b.<init>"),
                                               ("new", "h"), ("str", "MenuDFiles"), ("call", "h.<init>")]}, "Main"))
        z.writestr("b.class", _class({"b": [("str", "MenuDeleted"), ("new", "java.lang.StringBuffer"), ("str", "DS_"),
                                            ("call", "java.lang.StringBuffer.<init>"), ("call", append)]}, "b"))
        z.writestr("c.class", _class({"b": [("switch", 3), ("case", 0), ("int", 0), ("call", "q.g"), ("case", 1),
                                            ("str", "B_0"), ("case", 2), ("int", 2), ("call", "q.g")]}, "c"))
        z.writestr("h.class", _class({"b": [("int", 1), ("str", "MenuDFiles"), ("str", "DF_0")]}, "h"))
    tree = bdstreams._streams_tree(str(tmp_path))
    acts = {b: btn["action"] for b, btn in tree["buttons"].items()}
    assert tree["root"] == "MenuAOMain"
    assert acts == {"MenuAOMain/0": {"opens": "MenuBonus"}, "MenuAOMain/1": None,
                    "MenuBonus/0": {"opens": "MenuDFiles"}, "MenuBonus/1": {"plays": 2, "chapter": None},
                    "MenuBonus/2": {"opens": "MenuDeleted"}, "MenuDeleted/0": {"plays": 14, "chapter": None},
                    "MenuDeleted/1": {"plays": 9, "chapter": None}, "MenuDFiles/0": None,
                    "MenuDFiles/1": {"plays": 111, "chapter": None}, "MenuAudio/0": {"sets": "audio"}}
    assert all(btn["picture"] is not None for btn in tree["buttons"].values())
    assert menutree.title_ways(tree)[9] == ["MenuAOMain/0", "MenuBonus/2", "MenuDeleted/1"]
    words = {0: "Bonus Features", 60: "Bloopers", 80: "Deleted Scenes", 100: "Play All", 120: "2. Leaving Karate"}
    handed = []

    def read(im, own=()):
        handed.append(set(own))
        return words.get(im.getpixel((0, 0))[0], "")
    entries, texts = bdmenus.streams_film(str(tmp_path), read)
    assert next(e for e in entries if e["playlist"] == "00009.mpls")["trail"] == ["Bonus Features", "Deleted Scenes"]
    # (named by its button, not its note "Karate"; the Play All by its button's words too, not its note's)
    assert texts == {"00009.mpls": "Leaving Karate", "00002.mpls": "Bloopers"}      # (its list number aside)
    assert next(e for e in entries if e["playlist"] == "00014.mpls")["name"] == "SF_Play_All_00014"
    # (the trail's readings handed the disc's own words, to be put right by: its notes', pages' and pictures')
    assert handed and all({"karate", "deleted", "bloopers", "credits"} <= own for own in handed)
    # (no Menu*.xml pages beside it: no tree, its extras listed all the same, unnamed)
    for f in eng.glob("Menu*.xml"):
        f.unlink()
    assert bdstreams._streams_tree(str(tmp_path)) is None
    assert [e.get("unnamed") for e in bdmenus.streams_film(str(tmp_path), read)[0]][:2] == [None, True]


def test_a_table_of_the_discs_playlists_names_its_film_extras_ads_and_play_all(tmp_path):
    """A table of the disc's playlists by name, number, role and language (Toy Story 3's Playlist.prp): the film the
    feature in the menus' first language (Disc.prp's Menu.default), not its dub; each vam of that language an extra,
    named by the button whose runtime is its length ("Toys! 6:37"), or whose picture's name shares a word with its
    own; the SneakPeeks line's ads; a BonusPlayAll name whose playlist is only other extras' clips, a Play All's piece."""
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in ((800, 6153), (801, 6183), (259, 362), (251, 266), (257, 400), (409, 118), (290, 362)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    (pl / "00295.mpls").write_bytes(_mpls([("00251", 0, 266 * T), ("00257", 0, 400 * T)], 1))   # (Buzz's and Toys!' clips)
    folder = tmp_path / "BDMV" / "JAR" / "00001"
    (folder / "0").mkdir(parents=True)
    (folder / "Disc.prp").write_text("Menu.default = 0\nMenus = 0 3\n")
    (folder / "Playlist.prp").write_text(
        "Playlists = 8\nPlaylist.0 = TOPMENU 20 topMenu true 0 2 1\nPlaylist.1 = FEATURE_ENG 800 feature true 0 0 0\n"
        "Playlist.2 = FEATURE_DUT 801 feature true 3 0 0\nPlaylist.3 = DayNight0 259 vam true 0 3 1\n"
        "Playlist.4 = BuzzMission 251 vam true 0 1 2\nPlaylist.5 = Toys 257 vam true 0 1 2\n"
        "Playlist.6 = AllBonusVPC 295 vam true 0 1 2\nPlaylist.7 = Tangled 409 vam true 0 4 1\n"
        "Playlist.8 = DayNight3 290 vam true 3 3 1\n"
        "SneakPeeks = Tangled\nBonusPlayAll = DayNight0 AllBonusVPC\n")
    (folder / "0" / "Menus.prp").write_text(
        "BonusMenu.0 = header 0 bonus_features_text\nBonusMenu.2 = button 2 bf_scroll02_title_pos\n"
        "BonusMenu.3 = button 3 bf_scroll08_title_pos\nRecc1 = buzz_logs_text\n")
    (folder / "0" / "Regions.prp").write_text(
        "images=1\nimage1=Sheet1.png\nregions=4\nregion1=bonus_features_text,1,0,0,10,10\n"
        "region2=bf_scroll02_title_pos,1,10,0,10,10\nregion3=bf_scroll08_title_pos,1,20,0,10,10\n"
        "region4=buzz_logs_text,1,30,0,10,10\n")
    sheet = Image.new("RGBA", (40, 10))
    for i in range(4):                      # (each picture its own shade: the fake reader knows it by that)
        sheet.paste((i * 60, 0, 0, 255), (i * 10, 0, i * 10 + 10, 10))
    sheet.save(folder / "0" / "Sheet1.png")
    words = {0: "Bonus Features", 60: "Day & Night:\nTheatrical Short 6:05", 120: "Toys! 6:37", 180: "Buzz Logs"}
    read = lambda im: words[im.getpixel((0, 0))[0]]
    entries, texts = bdmenus.table_film(str(tmp_path), read)
    assert [(e["name"], e["playlist"]) for e in entries] == [
        ("FPL_MainFeature", "00800.mpls"), ("SF_DayNight0", "00259.mpls"), ("SF_BuzzMission", "00251.mpls"),
        ("SF_Toys", "00257.mpls"), ("SF_Play_All_AllBonusVPC", "00295.mpls"), ("SF_Sneak_Peeks_Tangled", "00409.mpls")]
    assert texts == {"00259.mpls": "Day & Night: Theatrical Short", "00257.mpls": "Toys!", "00251.mpls": "Buzz Logs"}
    # (no pictures read: the table alone, its own names)
    assert [e["name"] for e in bdmenus.table_film(str(tmp_path))[0]][:2] == ["FPL_MainFeature", "SF_DayNight0"]
    assert bdmenus.files_read(str(tmp_path)) == (6, "a table of its playlists")
    assert bdmenus.table_film(str(tmp_path / "none")) == ([], {})


def test_a_table_discs_buttons_are_linked_to_its_rows_by_its_code_not_their_runtimes(tmp_path, monkeypatch):
    """Toy Story 3's Bonus page, as its code has it: its page class made with the page's name ("BonusMenu"), its
    button switch handing a list an item ("case 1: 0, jh.p"), the relay calling the list's switch on its parent
    ("fi.b"), the list naming rows ("case 1: 'BuzzMission'"), or a name less its language number in a method it
    calls (case 0, gr.b: "DayNight" -- DayNight0 in English). Each button its row, whatever runtime it shows: here
    Day & Night's and Toys!' swapped, the link the code's; the runtimes alone would have swapped their names."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in ((800, 6153), (259, 362), (251, 266), (257, 400), (290, 362)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    folder = tmp_path / "BDMV" / "JAR" / "00001"
    (folder / "0").mkdir(parents=True)
    (folder / "Disc.prp").write_text("Menu.default = 0\n")
    (folder / "Playlist.prp").write_text(
        "Playlist.1 = FEATURE_ENG 800 feature true 0 0 0\nPlaylist.3 = DayNight0 259 vam true 0 3 1\n"
        "Playlist.4 = BuzzMission 251 vam true 0 1 2\nPlaylist.5 = Toys 257 vam true 0 1 2\n"
        "Playlist.8 = DayNight3 290 vam true 3 3 1\n")
    pics = ["bf_scroll01_title_pos", "bf_scroll02_title_pos", "bf_scroll03_title_pos", "bf_scroll08_title_pos"]
    (folder / "0" / "Menus.prp").write_text(
        "MainMenu.0 = button 0 play_text\nMainMenu.3 = button 3 bonus_text\nMainMenu.4 = decor 4 rec_text\n"
        "BonusMenu.0 = header 0 bonus_features_text\n" + "".join(
            "BonusMenu.%d = button %d %s\n" % (k + 2, k + 2, p) for k, p in enumerate(pics)))
    (folder / "0" / "Regions.prp").write_text("image1=Sheet1.png\n" + "".join(
        "region%d=%s,1,%d,0,10,10\n" % (k + 1, p, 10 * k) for k, p in enumerate(pics + ["bonus_text"])))
    sheet = Image.new("RGBA", (50, 10))
    for i in range(5):
        sheet.paste((i * 50, 0, 0, 255), (i * 10, 0, i * 10 + 10, 10))
    sheet.save(folder / "0" / "Sheet1.png")
    words = {0: "Play All Bonus 18:10", 50: "Day & Night 6:40", 100: "Buzz Logs 4:26", 150: "Toys! 6:02",
             200: "Bonus Features"}
    read = lambda im: words[im.getpixel((0, 0))[0]]
    with zipfile.ZipFile(tmp_path / "BDMV" / "JAR" / "00000.jar", "w") as z:
        z.writestr("gu.class", _class({"b": [("switch", 3), ("case", 0), ("call", "gr.b"), ("case", 1),
                                             ("str", "BuzzMission"), ("case", 2), ("str", "Toys")]}, "gu", "fi"))
        z.writestr("gr.class", _class({"b": [("str", "DayNight"), ("call", "ga.a")],
                                       "a": [("new", "ay"), ("str", "MainMenu"), ("call", "ay.<init>"), ("put", "gr.c"),
                                             ("new", "hw"), ("str", "BonusMenu"), ("get", "gr.c"), ("int", 1),
                                             ("call", "hw.<init>"), ("put", "gr.d")]}, "gr"))
        z.writestr("jh.class", _class({"p": [("call", "fi.b")]}, "jh"))
        z.writestr("hw.class", _class({"a": [("switch", 4), ("case", 0), ("call", "gr.c"), ("case", 1), ("int", 0),
                                             ("call", "jh.p"), ("case", 2), ("int", 1), ("call", "jh.p"), ("case", 3),
                                             ("int", 2), ("call", "jh.p")]}, "hw"))
    monkeypatch.setattr(bdtable, "menu_languages", lambda root: ["English", "Italian", "Hindi", "Dutch"])
    entries, texts = bdmenus.table_film(str(tmp_path), read)
    assert texts == {"00259.mpls": "Day & Night", "00251.mpls": "Buzz Logs", "00257.mpls": "Toys!", "00290.mpls": "Day & Night"}
    # (its menu tree: the pages as Menus.prp lists them, MainMenu's second button opening BonusMenu as the code
    # building it says -- "new hw('BonusMenu', gr.c, 1)" -- each title's way there its trail)
    assert next(e for e in entries if e["playlist"] == "00251.mpls")["trail"] == ["Bonus Features"]
    # (DayNight0 built from the language's number: DayNight3, 290, its copy in Dutch)
    copy = next(e for e in entries if e["playlist"] == "00290.mpls")
    assert (copy["copy_of"], copy["language"]) == ("00259.mpls", "Dutch")
    # (a button showing another runtime than its linked playlist's: its name kept, the slip said in its note)
    titles = [{"id": "%05d.mpls" % n, "duration": d} for n, d in ((800, 6153), (259, 362), (251, 266), (257, 400), (290, 362))]
    labels = bdmenus.project_labels(titles, entries, "Toy Story 3", None, texts)
    assert labels["00259.mpls"]["title"] == "Day & Night" and "its button shows 6:40, it runs 6:02: worth a look" in labels["00259.mpls"]["note"]
    assert labels["00257.mpls"]["title"] == "Toys!" and "worth a look" in labels["00257.mpls"]["note"]
    assert "worth a look" not in labels["00251.mpls"]["note"]
    rows = ["FEATURE_ENG", "DayNight0", "BuzzMission", "Toys", "DayNight3"]
    menus_prp = (folder / "0" / "Menus.prp").read_text()
    assert bdtable._table_links(str(tmp_path), menus_prp, rows, 3)["bf_scroll02_title_pos"] == "DayNight3"
    (tmp_path / "BDMV" / "JAR" / "00000.jar").unlink()         # (no code: the runtimes alone, swapped as shown)
    assert bdmenus.table_film(str(tmp_path), read)[1] == {"00259.mpls": "Toys!", "00251.mpls": "Buzz Logs",
                                                          "00257.mpls": "Day & Night"}


def _class_file(rows):
    """A class file whose one method pushes each row's index and playlist (sipush) and loads its role (ldc), as
    Disney's framework sets up its table of playlists: "0 23 'topMenu'"."""
    pool = [b"\x01" + struct.pack(">H", 4) + b"Code", b"\x01" + struct.pack(">H", 8) + b"<clinit>",
            b"\x01" + struct.pack(">H", 3) + b"()V"]
    code = b""
    for i, (playlist, role) in enumerate(rows):
        pool.append(b"\x01" + struct.pack(">H", len(role)) + role.encode())
        pool.append(b"\x08" + struct.pack(">H", len(pool)))          # (a String: the Utf8 just before it)
        code += b"\x11" + struct.pack(">h", i) + b"\x11" + struct.pack(">h", playlist) + b"\x12" + bytes([len(pool)])
        code += b"\x57\x57\x57"                                         # (pop, pop, pop)
    code += b"\xb1"                                                     # (return)
    attr = struct.pack(">HHI", 3, 1, len(code)) + code + struct.pack(">HH", 0, 0)
    method = struct.pack(">HHHH", 8, 2, 3, 1) + struct.pack(">HI", 1, len(attr)) + attr
    return (b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 49, len(pool) + 1) + b"".join(pool)
            + struct.pack(">HHHH", 0x21, 0, 0, 0) + struct.pack(">H", 0) + struct.pack(">H", 1) + method + struct.pack(">H", 0))


def test_a_table_of_playlists_compiled_into_the_menus_code_gives_their_kinds_and_play_alls(tmp_path):
    """The table of playlists by role in the menu's code (The Sorcerer's Apprentice's, Toy Story 2's): no names, so
    kinds only -- the first feature the film (the second its dub); each vam an extra, unnamed, yours to name; each
    trailer an ad; a vam whose playlist is only other extras' clips the menus' Play All (378: 375 and 376 back to
    back); intros, warnings and the menu the scan's. A row naming a playlist the disc hasn't left out."""
    import zipfile
    from tests.fixtures import _mpls
    from disc_detective.core import Type
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in ((23, 600), (11, 20), (200, 5545), (201, 5576), (375, 47), (376, 88), (390, 120), (275, 379)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    (pl / "00378.mpls").write_bytes(_mpls([("00375", 0, 47 * T), ("00376", 0, 88 * T)], 1))
    jar = tmp_path / "BDMV" / "JAR"
    jar.mkdir()
    rows = [(23, "topMenu"), (11, "studioLogo"), (200, "feature"), (201, "feature"), (378, "vam"), (375, "vam"),
            (376, "vam"), (390, "vam"), (300, "vam"), (275, "trailer")]
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("fc.class", _class_file(rows))
        z.writestr("menu.version", "build.number=1\n")
    assert bdmenus.code_table(str(tmp_path))[:3] == [(23, "topMenu"), (11, "studioLogo"), (200, "feature")]
    entries, texts = bdmenus.code_table_film(str(tmp_path))
    assert [e["name"] for e in entries] == ["FPL_MainFeature", "SF_Play_All_00378", "SF_Extra_00375", "SF_Extra_00376",
                                            "SF_Extra_00390", "SF_Sneak_Peeks_00275", "TMPL_00023", "TMPL_00011"] and texts == {}
    # (the menu's own -- its menu, its logo -- by the table's word: never an extra, nor labelled)
    assert [e.get("machinery") for e in entries[-2:]] == ["topMenu", "studioLogo"]
    titles = [{"id": "%05d.mpls" % n, "duration": d} for n, d in ((200, 5545), (378, 135), (375, 47), (376, 88), (390, 120), (275, 379),
                                                                  (23, 600), (11, 20))]
    labels = bdmenus.project_labels(titles, entries, "Toy Story 2", None, texts)
    assert labels["00200.mpls"]["type"] == Type.MAIN_MOVIE and "00378.mpls" not in labels
    assert "00023.mpls" not in labels and "00011.mpls" not in labels
    assert labels["00390.mpls"] == {"type": Type.EXTRA, "title": None, "note": "its menu's code lists it among the extras"}
    assert labels["00275.mpls"]["type"] == Type.PROMO
    assert bdmenus.project_play_alls(titles, entries) == ["00378.mpls"]
    assert bdmenus.files_lines(str(tmp_path)) == [
        "no plain text menu files (1 .jar under BDMV/JAR): its menu's content likely inside its code; "
        "6 titles read from it (its code's table of its playlists)"]


def test_a_menus_extras_in_another_language_are_copies_of_their_own(tmp_path, monkeypatch):
    """Aladdin's Song Selection: 720 to 727 French and Spanish, 710 to 717 English -- the same clip lengths one for
    one, each its own clips, no audio language in common: copies, in the French and Spanish its audio has, of the
    one in the film's language; a Play All's copy a Play All. Not one with words of its own (731, "Sing-Along with
    the Movie", as long as 730, "Original Theatrical Version"), nor one sharing a language."""
    from disc_detective import core
    plays = {710: ([84, 1, 126, 1], ["en"]), 711: ([84, 1], ["en"]), 712: ([126, 1], ["en"]),
             720: ([84, 1, 126, 1], ["fr", "es"]), 721: ([84, 1], ["fr", "es"]), 722: ([126, 1], ["fr", "es"]),
             730: ([33, 5408], ["en"]), 731: ([33, 5408], ["fr", "es"]), 740: ([50], ["en"]), 741: ([50], ["en", "fr"])}
    (tmp_path / "PLAYLIST").mkdir()
    for n in plays:
        (tmp_path / "PLAYLIST" / ("%05d.mpls" % n)).write_bytes(b"%d" % n)

    def parse(data):
        secs, langs = plays[int(data)]
        return {"items": [("%05d" % k, 0, s * 45000) for k, s in enumerate(secs)],
                "video": {"audio": [{"lang": c} for c in langs]}}
    monkeypatch.setattr(core, "parse_mpls", parse)
    words = {730: "Original Theatrical Version", 731: "Sing-Along with the Movie"}
    titles = [{"num": n, "kind": "extra", "words": words.get(n)} for n in plays]
    got = {t["num"]: t.get("copies") for t in bdmenus.language_copies(titles, str(tmp_path / "PLAYLIST"), "English")}
    fr_es = lambda n: [{"num": n, "language": "French, Spanish"}]
    assert got == {710: fr_es(720), 711: fr_es(721), 712: fr_es(722), 730: None, 731: None, 740: None, 741: None}
    model = {"film": {"num": 800}, "titles": [{"num": 710, "kind": "extra", "whole": True, "copies": fr_es(720)},
                                              {"num": 711, "kind": "extra", "copies": fr_es(721)}]}
    entries, _texts = bdmenus.model_entries(model, lambda num: [])
    assert [(e["name"], e.get("copy_of")) for e in entries[1:]] == [
        ("SF_Play_All_00710", None), ("SF_Play_All_00720", "00710.mpls"), ("SF_Extra_00711", None),
        ("SF_Extra_00721", "00711.mpls")]


def test_a_switch_case_playing_one_playlist_by_language_is_one_button(tmp_path):
    """Aladdin's PLAY page: case 0 the film (its own routine, none of the list), case 1 Sing-Along, "730 if English,
    else 731" -- one button, 730 its playlist, 731 its copy; its Song Selection's cases each a song's English and
    French-Spanish playlists. Several playlists of different lengths in a case: not a language's pick, nothing."""
    length = {730: 5441, 731: 5441, 710: 801, 720: 801, 711: 85, 721: 85, 600: 90, 601: 300}.get
    play = [("switch", 2), ("case", 0), ("call", "hc.bi"), ("case", 1), ("get", "bv.a"), ("call", "bv.equals"),
            ("int", 730), ("call", "hc.q"), ("int", 731), ("call", "hc.q")]
    songs = [("switch", 2), ("case", 0), ("int", 710), ("int", 720), ("case", 1), ("int", 711), ("int", 721)]
    odd = [("switch", 2), ("case", 0), ("call", "x.y"), ("case", 1), ("int", 600), ("int", 601)]
    methods = [("fn.class", "a", play), ("an.class", "a", songs), ("zz.class", "a", odd)]
    got = bdcode._code_switches(methods, {730, 731, 710, 720, 711, 721, 600, 601}, length)
    assert got == [("fn", {1: 730}, {730: [731]}), ("an", {0: 710, 1: 711}, {710: [720], 711: [721]})]
    assert bdcode._code_switches(methods, {730, 731}) == []          # (no lengths to tell a language's pick by)


def test_two_buttons_paired_by_runtimes_alike_are_left_unnamed(tmp_path):
    """A page's buttons paired with its list's playlists by runtimes alone: two playlists as long as each other
    (Aladdin's 730 and 731, both 1:30:41), which button is which isn't known -- neither named; told apart, both."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    for name, secs in (("tie", (90, 90)), ("apart", (90, 150))):
        root = tmp_path / name
        pl = root / "BDMV" / "PLAYLIST"
        pl.mkdir(parents=True)
        for n, s in ((200, 5545), (600, secs[0]), (601, secs[1])):
            (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, s * 45000)], 1))
        said = {"b_one_n": "Alpha (1:30)", "b_two_n": "Beta (%d:%02d)" % divmod(secs[1], 60)}
        names = list(said)
        sheet = Image.new("RGBA", (200, 40), (0, 0, 0, 0))
        layout = []
        for k, nm in enumerate(names):
            sheet.paste((40 + 60 * k, 40 + 60 * k, 40 + 60 * k, 255), (0, 20 * k, 200, 20 * k + 20))
            layout += [("str", nm), ("int", 0), ("int", 20 * k), ("int", 200), ("int", 20), ("put", "hk.f%d" % k)]
        jar = root / "BDMV" / "JAR"
        (jar / "00001").mkdir(parents=True)
        sheet.save(jar / "00001" / "GBR_ENComposite1.png")
        page = [("int", 2), ("int", 0), ("int", 0), ("get", "hk.f0"), ("int", 800), ("int", 300), ("int", 1),
                ("int", 1), ("int", 0), ("get", "hk.f1"), ("int", 800), ("int", 350), ("int", 1)]
        with zipfile.ZipFile(jar / "00000.jar", "w") as z:
            z.writestr("fc.class", _class_file([(200, "feature"), (600, "vam"), (601, "vam")]))
            z.writestr("hk.class", _class({"c": [("str", "GBR_ENComposite1.png")], "d": layout}))
            z.writestr("a.class", _class({"<init>": page}))
            z.writestr("ic.class", _class({"a": [("int", 600), ("int", 601)]}))
        shade = {40 + 60 * k: said[nm] for k, nm in enumerate(names)}
        read = lambda image: shade.get(image.convert("L").getpixel((1, 1)), "")
        _entries, texts = bdmenus.code_table_film(str(root), read)
        assert texts == ({} if name == "tie" else {"00600.mpls": "Alpha", "00601.mpls": "Beta"}), name


def test_a_playlist_of_songs_with_a_blank_between_isnt_a_menu_loop(tmp_path):
    """Aladdin's Song Selection (00710): seven songs, a 1-second blank after each -- the blank its most repeated clip,
    but a few seconds of thirteen minutes: not a menu loop. One clip repeated, most of its running time: one."""
    from tests.fixtures import _bluray, T45
    from disc_detective import core
    songs = [("%05d" % (917 + k), 0, s * T45) for k, s in enumerate((84, 126, 39, 147, 164, 162, 70))]
    blank = ("00933", 0, T45)
    _bluray(str(tmp_path), {"00710.mpls": ([x for song in songs for x in (song, blank)], 1),
                            "00020.mpls": ([("00050", 0, 60 * T45)] * 6 + [("00051", 0, 5 * T45)], 1)},
            dict({c: t / T45 for c, _, t in songs}, **{"00933": 1, "00050": 60, "00051": 5}))
    loops = {t["id"]: t["loop"] for t in core.parse_bluray(str(tmp_path / "BDMV"))["titles"]}
    assert loops == {"00710.mpls": None, "00020.mpls": "clip 00050 repeated 6 times"}


def test_songs_cut_from_the_films_clip_are_neither_a_loop_nor_each_others_play_all(tmp_path):
    """Robin Hood's Song Selection: each song its own part of the film's clip (00800), a 0.2-second bumper after it
    (00004); their Play All (306) the four parts, a short blank of the film's clip between -- the film's clip eight
    times, but different parts: no menu loop. Each song no Play All of the others (the same two clips, not the same
    parts); 306, all four whole in it, theirs."""
    from tests.fixtures import _bluray, T45
    from disc_detective import core
    parts = [(224, 293), (2950, 3060), (3081, 3249), (3360, 3472)]
    film = lambda a, b: ("00800", a * T45, b * T45)
    gap = ("00800", int(11.7 * T45), int(12.6 * T45))
    bumper = ("00004", int(11.7 * T45), int(11.9 * T45))
    lists = {"00306.mpls": ([x for a, b in parts for x in (film(a, b), gap)], 1)}
    lists.update({"%05d.mpls" % (307 + k): ([film(a, b), bumper], 1) for k, (a, b) in enumerate(parts)})
    _bluray(str(tmp_path), lists, {"00800": 5000, "00004": 12})
    loops = {t["id"]: t["loop"] for t in core.parse_bluray(str(tmp_path / "BDMV"))["titles"]}
    assert not any(loops.values())
    pieces = bdmenus.playlist_pieces(str(tmp_path))
    clips = lambda num: [c for c, *_ in pieces(num)]
    model = {"film": {"num": 800}, "titles": [{"num": n, "kind": "extra"} for n in range(306, 311)]}
    entries, _texts = bdmenus.model_entries(model, clips, pieces=pieces)
    assert [e["name"] for e in entries[1:]] == ["SF_Play_All_00306"] + ["SF_Extra_%05d" % n for n in range(307, 311)]


def _class(methods, this="", parent=""):
    """A class file of the given methods ({name: [(kind, value)]}): ("int", n) pushed (sipush), ("str", s) loaded
    (ldc_w), ("get" / "put", "cls.field") a static field read or set, ("oget" / "oput") an object's own, ("new", "cls") one made, ("call", "cls.name")
    a method called (its type "()V", or its own after it: "cls.name()Z"), ("switch", n) a switch on 0 .. n-1 whose cases start at the ("case",
    k) after it -- the shapes bdjclass reads; this, the class it is, extending parent."""
    pool, at = [], {}

    def const(key, raw):
        if key not in at:
            pool.append(raw)
            at[key] = len(pool)
        return at[key]
    utf8 = lambda s: const(("u", s), b"\x01" + struct.pack(">H", len(s.encode())) + s.encode())
    code_name, desc = utf8("Code"), utf8("()V")
    klass = lambda c: const(("c", c), b"\x07" + struct.pack(">H", utf8(c)))
    names = [klass(c) if c else 0 for c in (this, parent)]
    built = []
    for name, ops in methods.items():
        code, switch, starts = b"", None, {}
        for kind, v in ops:
            if kind == "switch":
                switch = len(code)
                code += b"\xaa" + b"\x00" * (3 - switch % 4) + b"\x00" * (12 + 4 * v)
            elif kind == "case":
                starts[v] = len(code)
            elif kind == "int":
                code += b"\x11" + struct.pack(">h", v)
            elif kind == "str":
                code += b"\x13" + struct.pack(">H", const(("s", v), b"\x08" + struct.pack(">H", utf8(v))))
            elif kind == "new":
                code += b"\xbb" + struct.pack(">H", klass(v))
            else:
                cls, field = v.split("(")[0].rsplit(".", 1)
                kinds = utf8(v[len(v.split("(")[0]):] or "()V" if kind == "call" else "Lhd;")
                nt = const(("nt", field, kind == "call"), b"\x0c" + struct.pack(">HH", utf8(field), kinds))
                ref = const((kind, v), (b"\x0a" if kind == "call" else b"\x09") + struct.pack(">HH", klass(cls), nt))
                code += {"get": b"\xb2", "put": b"\xb3", "oget": b"\xb4", "oput": b"\xb5",
                         "call": b"\xb6"}[kind] + struct.pack(">H", ref)
        code += b"\xb1"
        if switch is not None:                          # (its cases' starts, from the switch, after its padding)
            p = switch + 1 + (3 - switch % 4)
            table = struct.pack(">iii", len(code) - 1 - switch, 0, len(starts) - 1) + b"".join(
                struct.pack(">i", starts[k] - switch) for k in range(len(starts)))
            code = code[:p] + table + code[p + len(table):]
        attr = struct.pack(">HHI", 9, 9, len(code)) + code + struct.pack(">HH", 0, 0)
        built.append(struct.pack(">HHHH", 9, utf8(name), desc, 1) + struct.pack(">HI", code_name, len(attr)) + attr)
    return (b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 49, len(pool) + 1) + b"".join(pool)
            + struct.pack(">HHHH", 0x21, names[0], names[1], 0) + struct.pack(">HH", 0, len(built)) + b"".join(built)
            + struct.pack(">H", 0))


def test_a_compiled_tables_extras_are_named_by_their_pages_buttons_lined_up_by_runtime(tmp_path):
    """Names for the table in the menu's code (Toy Story 2's): a picture class places each button's picture on its
    sheet ("'ds_one_n' x y w h", kept in a field), a page class sets its buttons up with them, top to bottom ("4 0 0
    hk.a x y 1", "1 0 hk.b x y 1"), an order list method names the playlists in the page's order. The buttons
    read, their runtimes lined up with the playlists' lengths: a misread runtime between two that fit is named all
    the same; a page of sections names each by its heading (Woody in both); a Play All's button its Play All. A
    list the code ties to its page ("new sp(base.p())", base.p made by an extension of base as "new c()") is that
    page's, its buttons in order where they show no runtimes (a Sneak Peeks page's); the button whose case in its
    opener's switch hands it on names what's on it ("Sneak Peeks": ads)."""
    from disc_detective.core import Type
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    single = {200: 5545, 375: 47, 376: 88, 377: 116, 500: 112, 501: 123, 512: 22, 513: 30, 80: 60, 81: 90}
    for n, secs in single.items():
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    (pl / "00378.mpls").write_bytes(_mpls([("%05d" % n, 0, single[n] * T) for n in (375, 376, 377)], 1))
    said = {"ds_all_n": "Play All (4:11)", "ds_one_n": "Deleted Animation Intro (0:47)",
            "ds_two_n": "Godzilla Rex (1:2)", "ds_three_n": "Crossing The Road (1:56)",
            "gal_title_n": "GALLERIES", "gal_woody_n": "Woody (1:52)", "gal_buzz_n": "Buzz (2:03)",
            "viz_title_n": "3-D VISUALIZATION", "viz_woody_n": "Woody (0:22)", "viz_buzz_n": "Buzz (0:30)",
            "sp_all_n": "Play All", "sp_one_n": "Toy Story 3", "sp_two_n": "Tangled",
            "main_bonus_n": "Bonus Features", "main_sneak_n": "Sneak Peeks"}
    names = list(said)
    sheet = Image.new("RGBA", (200, 20 * len(names)), (0, 0, 0, 0))
    layout = []
    for k, name in enumerate(names):
        sheet.paste((20 + 15 * k, 20 + 15 * k, 20 + 15 * k, 255), (0, 20 * k, 200, 20 * k + 20))
        layout += [("str", name), ("int", 0), ("int", 20 * k), ("int", 200), ("int", 20), ("put", "hk.f%d" % k)]
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "00001").mkdir(parents=True)
    sheet.save(jar / "00001" / "GBR_ENComposite1.png")

    def page(rows):
        ops = [("int", len(rows)), ("int", 0), ("int", 0)]
        for k, name in enumerate(rows):
            ops += ([] if k == 0 else [("int", k), ("int", 0)]) + [("get", "hk.f%d" % names.index(name)),
                                                                   ("int", 800), ("int", 300 + 50 * k), ("int", 1)]
        return _class({"<init>": ops})
    rows = [(23, "topMenu"), (200, "feature"), (378, "vam"), (375, "vam"), (376, "vam"), (377, "vam"),
            (500, "vam"), (501, "vam"), (512, "vam"), (513, "vam"), (80, "vam"), (81, "vam")]
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("fc.class", _class_file(rows))
        z.writestr("hk.class", _class({"c": [("str", "GBR_ENComposite1.png")], "d": layout}))
        z.writestr("a.class", page(names[:4]))
        z.writestr("b.class", page(names[4:10]))
        z.writestr("c.class", page(names[10:13]))
        z.writestr("m.class", page(names[13:]))
        # (the code ties the third page's list to it: "reg.s = base.r(base.p())", base.p made by pages.p, "new
        # c()"; base.r by pages.r, "new sp(base.o(), ...)": a helper making the list, an argument got on the way --
        # Toy Story's dd.c, "new gi; ji.o(); gi.<init>")
        z.writestr("sp.class", _class({"a": [("int", 80), ("int", 81)]}, "sp"))
        z.writestr("pages.class", _class({"p": [("new", "c"), ("call", "c.<init>")],
                                          "q": [("new", "m"), ("call", "m.<init>")],
                                          "r": [("call", "base.ok()Z"), ("new", "sp"), ("call", "base.o"),
                                                ("call", "sp.<init>")]}, "pages", "base"))
        z.writestr("reg.class", _class({"d": [("call", "base.p"), ("call", "base.r"), ("put", "reg.s"),
                                              ("new", "mc"), ("call", "base.q"), ("call", "mc.<init>"), ("put", "reg.m")]},
                                       "reg"))
        # (and the main page's buttons: the second, "Sneak Peeks", hands on the sneak peeks' -- their ads)
        z.writestr("mc.class", _class({"a": [("switch", 2), ("case", 0), ("int", 1), ("case", 1), ("get", "reg.s")]}, "mc"))
        z.writestr("ic.class", _class({"a": [("int", n) for n in (378, 375, 376, 377)]}))
        z.writestr("v.class", _class({"a": [("int", n) for n in (500, 501, 512, 513)]}))
    # (another jar -- BD-Live's, Guardians of the Galaxy's 80000 -- its class names its own, shortened alike: its
    # "pages" extending nothing of the menu's; read with the menu's, the menu's pages lost their link to its lists)
    with zipfile.ZipFile(jar / "80000.jar", "w") as z:
        z.writestr("pages.class", _class({"run": [("call", "pages.go")]}, "pages", "java.lang.Thread"))
    shade = {20 + 15 * k: said[name] for k, name in enumerate(names)}
    read = lambda image: shade.get(image.convert("L").getpixel((1, 1)), "")
    crops = {}
    entries, texts = bdmenus.code_table_film(str(tmp_path), read, crops)
    assert [e["name"] for e in entries][:2] == ["FPL_MainFeature", "SF_Play_All_00378"]
    # (each title its button's picture, as read: to look at in Edit titles, the Play All's too)
    assert set(texts) < set(crops) and "00378.mpls" in crops
    assert all(bdmenus.menus_nice(bdcode._runtime_words(read(crops[pl]))[0]) == texts[pl].split(": ")[-1]
               for pl in texts)
    assert texts == {"00375.mpls": "Deleted Animation Intro", "00376.mpls": "Godzilla Rex",
                     "00377.mpls": "Crossing The Road", "00500.mpls": "Galleries: Woody", "00501.mpls": "Galleries: Buzz",
                     "00512.mpls": "3-D Visualization: Woody", "00513.mpls": "3-D Visualization: Buzz",
                     "00080.mpls": "Toy Story 3", "00081.mpls": "Tangled"}
    assert not any(e.get("unnamed") for e in entries)
    assert {e["playlist"]: e.get("under") for e in entries if e["playlist"] in ("00080.mpls", "00375.mpls")} == {
        "00080.mpls": "Sneak Peeks", "00375.mpls": None}
    # (its way from the main menu, the menu tree's: the Sneak Peeks page's titles one press in; a page no button
    # opens, none)
    assert {e["playlist"]: e.get("trail") for e in entries if e["playlist"] in ("00080.mpls", "00375.mpls")} == {
        "00080.mpls": ["Sneak Peeks"], "00375.mpls": None}
    titles = [{"id": e["playlist"], "duration": 60} for e in entries]
    labels = bdmenus.project_labels(titles, entries, "Toy Story 2", None, texts)
    assert labels["00080.mpls"]["type"] == Type.PROMO and labels["00080.mpls"]["title"] == "Toy Story 3"
    # (an ad by the page its menus open it from: their word, saved as the button's name is)
    assert labels["00080.mpls"].get("exact")
    # (no reader: kinds alone, as before)
    entries, texts = bdmenus.code_table_film(str(tmp_path))
    assert texts == {} and sum(1 for e in entries if e.get("unnamed")) == 9


def test_a_menu_built_page_under_page_gives_each_title_its_heading_and_its_way_from_the_main_menu(tmp_path):
    """Guardians of the Galaxy's and Civil War's menus: one method builds them, each page by a maker given the page
    it's under and its button's place there, kept in a field of the menu's own -- "in.k = hx.b(this, in.j, hx.f(),
    1)": Bonus Features, the main menu's second button; Featurettes under it, its first. A page made at two places
    by a check (a button shown or not) the higher: the full menu's pictures. Each title on Featurettes under
    "Featurettes", its way there "Bonus Features › Featurettes" (the menu tree's); the main menu's maker making one
    of two classes by a check (Guardians'), the one that's a page; its pictures not known, headings still, no ways."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in {200: 5545, 500: 60, 501: 120}.items():
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    said = {"main_play_n": "Play", "main_bonus_n": "Bonus Features", "bonus_feat_n": "Featurettes",
            "bonus_del_n": "Deleted Scenes", "feat_one_n": "Guide (1:00)", "feat_two_n": "Effects (2:00)"}
    names = list(said)
    sheet = Image.new("RGBA", (200, 20 * len(names)), (0, 0, 0, 0))
    layout = []
    for k, name in enumerate(names):
        sheet.paste((20 + 15 * k, 20 + 15 * k, 20 + 15 * k, 255), (0, 20 * k, 200, 20 * k + 20))
        layout += [("str", name), ("int", 0), ("int", 20 * k), ("int", 200), ("int", 20), ("put", "hk.f%d" % k)]
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "00001").mkdir(parents=True)
    sheet.save(jar / "00001" / "GBR_ENComposite1.png")

    def page(rows):
        ops = [("int", len(rows)), ("int", 0), ("int", 0)]
        for k, name in enumerate(rows):
            ops += ([] if k == 0 else [("int", k), ("int", 0)]) + [("get", "hk.f%d" % names.index(name)),
                                                                   ("int", 800), ("int", 300 + 50 * k), ("int", 1)]
        return _class({"<init>": ops})

    def build(main_pictures):
        with zipfile.ZipFile(jar / "00000.jar", "w") as z:
            z.writestr("fc.class", _class_file([(23, "topMenu"), (200, "feature"), (500, "vam"), (501, "vam")]))
            z.writestr("hk.class", _class({"c": [("str", "GBR_ENComposite1.png")], "d": layout}))
            z.writestr("pm.class", page(names[:2]))
            z.writestr("pb.class", page(names[2:4]))
            z.writestr("pf.class", page(names[4:]))
            # (each page's layout, and the class driving it made with it: "hx.b: new cb(...)")
            z.writestr("lay.class", _class({"m": [("new", "pm"), ("call", "pm.<init>")],
                                            "f": [("new", "pb"), ("call", "pb.<init>")],
                                            "d": [("new", "pf"), ("call", "pf.<init>")]}, "lay"))
            # (the main menu one class -- Civil War's; or one of two by a check, Guardians'; or neither a page, no layout)
            main = {"one": [("new", "cm"), ("call", "cm.<init>")],
                    "two": [("new", "cm"), ("call", "cm.<init>"), ("new", "cn"), ("call", "cn.<init>")],
                    "none": [("new", "co"), ("call", "co.<init>"), ("new", "cn"), ("call", "cn.<init>")]}[main_pictures]
            z.writestr("hx.class", _class({"a": [("call", "hq.bt()Z")] + main,
                                           "b": [("new", "cb"), ("call", "cb.<init>")],
                                           "c": [("call", "hq.bt()Z"), ("new", "cf"), ("call", "cf.<init>")]}, "hx"))
            z.writestr("in.class", _class({"bH": [
                *([] if main_pictures == "none" else [("call", "lay.m")]), ("int", -1), ("call", "hx.a"), ("oput", "in.j"),
                ("oget", "in.j"), ("call", "lay.f"), ("int", 0), ("call", "hx.b"), ("oput", "in.k"),   # (no Play)
                ("oget", "in.j"), ("call", "lay.f"), ("int", 1), ("call", "hx.b"), ("oput", "in.k"),
                ("oget", "in.k"), ("call", "lay.d"), ("int", 0), ("call", "hx.c"), ("oput", "in.q")]}, "in"))
            z.writestr("v.class", _class({"a": [("int", 500), ("int", 501)]}))
    shade = {20 + 15 * k: said[name] for k, name in enumerate(names)}
    read = lambda image: shade.get(image.convert("L").getpixel((1, 1)), "")
    for main in ("one", "two"):
        build(main)
        entries, texts = bdmenus.code_table_film(str(tmp_path), read)
        assert texts == {"00500.mpls": "Guide", "00501.mpls": "Effects"}
        got = {e["playlist"]: (e.get("under"), e.get("trail")) for e in entries if e["playlist"] in texts}
        assert got == {"00500.mpls": ("Featurettes", ["Bonus Features", "Featurettes"]),
                       "00501.mpls": ("Featurettes", ["Bonus Features", "Featurettes"])}
    # (the main menu's pictures not known: its heading still, never a way with a step left out)
    build("none")
    entries, texts = bdmenus.code_table_film(str(tmp_path), read)
    assert {e["playlist"]: (e.get("under"), e.get("trail")) for e in entries if e["playlist"] in texts} == {
        "00500.mpls": ("Featurettes", None), "00501.mpls": ("Featurettes", None)}


def test_a_page_whose_buttons_each_give_their_place_after_their_pictures_is_found():
    """Thor's and First Avenger's pages: each button its three pictures by state, then its place ("216 596 100
    12", or one a state: "3 0 243 1 243 2 243 ..."), an icon beside some with its own place; the page's buttons
    listed later by their order ("4 0 1 2 3"). A run of lone pictures, no states, no page."""
    fields = {"f%d" % k: name for k, name in enumerate(["b_one_n", "b_one_s", "b_one_a", "b_two_n", "b_two_s",
                                                         "b_two_a", "b_three_n", "b_three_s", "b_three_a", "icon"])}

    def button(k, place):
        return [("int", 3), ("int", 0), ("get", "f%d" % (3 * k)), ("int", 1), ("get", "f%d" % (3 * k + 1)),
                ("int", 2), ("get", "f%d" % (3 * k + 2))] + [("int", v) for v in place]
    seq = (button(0, (216, 596, 100, 12)) + [("get", "f9"), ("int", 211), ("int", 566), ("int", 100), ("int", 12)]
           + button(1, (3, 0, 243, 1, 243, 2, 243, 12)) + button(2, (215, 662, 100, 12))
           + [("str", "buttons"), ("int", 3), ("int", 0), ("int", 1), ("int", 2)])
    assert bdcode._state_pages([("cu.class", "<init>", seq)], fields) == [("cu", ["b_one_n", "b_two_n", "b_three_n"], {})]
    # (no list of its buttons after them: no page)
    assert bdcode._state_pages([("cu.class", "<init>", seq[:-4])], fields) == []
    # (counted straight after, Finding Nemo's way: a page of its own, buttons set up after it or not -- Winter
    # Soldier's main menu)
    nemo = button(0, ()) + button(1, ()) + [("int", 2), ("int", 893)] + button(2, (215, 662))
    assert bdcode._state_pages([("ek.class", "<init>", nemo)], fields) == [("ek", ["b_one_n", "b_two_n"], {})]


def test_a_huge_number_in_a_menus_code_is_no_list_of_buttons():
    """Serenity's Blu-ray: its menu's code has 2147483647 (Java's largest whole number) after buttons set up, and
    looking there for their list ("3 0 1 2") made a list of that many numbers: Detect titles took 30 GB, and Windows
    ran out of memory. A count past the code's end is passed over, nothing made of it, and the list after it found."""
    import tracemalloc
    huge = 5_000_000         # (big enough to show, small enough to fail safely: 200 MB)
    fields = {"f0": "b_one_n", "f2": "b_two_n"}
    buttons = [("int", 2), ("int", 0), ("get", "f0"), ("int", 1), ("get", "f1"), ("int", 2), ("int", 0), ("get", "f2"),
               ("int", 1), ("get", "f3"), ("str", "buttons"), ("get", "x"), ("get", "y"), ("int", huge)]
    tracemalloc.start()
    try:
        none = bdcode._state_pages([("a.class", "<init>", buttons)], fields)
        listed = bdcode._state_pages([("a.class", "<init>", buttons + [("int", 2), ("int", 0), ("int", 1)])], fields)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert (none, listed) == ([], [("a", ["b_one_n", "b_two_n"], {})])
    assert peak < 1_000_000


def test_a_settings_button_names_nothing_and_a_part_takes_its_label():
    """Thor: The Dark World's Featurettes page: "Play Part 1" and "Play Part 2" were named as read ("Play Part1"),
    under a label its page places beside them, "A Brother's Journey: Thor & Loki" (button_featurettes01_a, placed
    as a picture is, not a button). Its Deleted & Extended Scenes page's Play All is played by its commentary's Off
    button: it was named "Off". The labels a page places are found, none of its buttons' pictures among them; a
    setting's words name nothing; a part takes the one label beside it that isn't the page's heading."""
    fields = {"f%d" % k: name for k, name in enumerate(
        ["b_part1_n", "b_part1_s", "b_part1_a", "b_part2_n", "b_part2_s", "b_part2_a", "header", "b_journey_a"])}

    def button(k):
        return [("int", 3), ("int", 0), ("get", "f%d" % (3 * k)), ("int", 1), ("get", "f%d" % (3 * k + 1)),
                ("int", 2), ("get", "f%d" % (3 * k + 2))]
    seq = (button(0) + button(1) + [("int", 2), ("int", 0), ("int", 0), ("int", 0)]
           + [("int", 2), ("int", 0), ("get", "f6"), ("int", 330), ("int", 884), ("int", 0),
              ("int", 1), ("int", 0), ("get", "f7"), ("int", 698), ("int", 832), ("int", 0)])
    pages = [("le", ["b_part1_n", "b_part2_n"], {})]
    assert bdcode._page_labels([("le.class", "<init>", seq)], fields, pages) == {"le": ["header", "b_journey_a"]}
    labels = ["FEATURETTES", "A BROTHER'S JOURNEY: THOR & LOKI"]
    assert bdmenus.button_words("PLAY PART1", labels, "Featurettes") == "A Brother's Journey: Thor & Loki Part 1"
    assert bdmenus.button_words("PLAY PART1", ["FEATURETTES"], "Featurettes") == "PLAY PART1"      # (no label)
    # (its Play All, 00210, plays the two parts alone, not the page's featurettes)
    parts = ["PLAY ALL", "PLAY PART1", "PLAY PART2", "GAG REEL"]
    assert bdmenus.button_words("PLAY ALL", labels, "Featurettes", parts) == "A Brother's Journey: Thor & Loki"
    # (no parts on its page: its label another's -- Thor's deleted scenes, its commentary's)
    commentary = ["DELETED SCENES", "DELETED SCENES COMMENTARY BY DIRECTOR KENNETH BRANAGH"]
    assert bdmenus.button_words("PLAY ALL", commentary, "Deleted Scenes", ["PLAY ALL", "ON", "OFF"]) == "PLAY ALL"
    assert bdmenus.button_words("PLAY ALL", ["DELETED & EXTENDED SCENES", "PLAY ALL"],
                                "Deleted & Extended Scenes") == "PLAY ALL"
    assert bdmenus.button_words("OFF", ["DELETED & EXTENDED SCENES", "PLAY ALL"], "Deleted & Extended Scenes") == ""
    assert bdmenus.button_words("GAG REEL", labels, "Featurettes") == "GAG REEL"


def test_a_menus_table_of_actions_says_what_each_button_plays_and_opens():
    """Thor's: its pages made by number, each controller made with a page got by its number and kept in a field,
    then each field's table -- how many, each button's place and its action: a playlist played, another
    controller's page opened, or something else (a commentary's On). A table shorter than its page its last rows
    (the rows before it a light); a number with two pages (BD-Live's button or not) the one as long as its table."""
    found = [("cs", ["play", "extras"], {}), ("af", ["one_shot", "featurettes"], {}),
             ("ex", ["one_shot", "featurettes", "bd_live"], {}), ("cu", ["light", "on", "f1", "f2"], {})]
    act = lambda place, cls, *args: [("int", place), ("new", cls)] + list(args) + [("call", cls + ".<init>(Lbj;IZ)V")]
    methods = [
        ("q.class", "<init>(Lbn;)V", [("int", 2), ("int", 0), ("new", "cs"), ("int", 1), ("new", "af"),
                                      ("int", 2), ("int", 0), ("new", "cs"), ("int", 1), ("new", "ex"),
                                      ("int", 2), ("new", "cu")]),
        ("x.class", "ag()Ldp;", [("new", "bt"), ("call", "x.i()Lv;"), ("int", 1), ("call", "bt.<init>(Lv;I)V")]),
        ("x.class", "ah()Ldp;", [("new", "c"), ("call", "x.i()Lv;"), ("int", 2), ("call", "c.<init>(Lv;I)V")]),
        ("x.class", "c()V", [("new", "ba"), ("call", "x.ag()Ldp;"), ("call", "ba.<init>(Lbj;Ldp;)V"), ("oput", "bj.o"),
                             ("new", "dq"), ("call", "x.ah()Ldp;"), ("call", "dq.<init>(Lbj;Ldp;)V"), ("oput", "e.c"),
                             ("oget", "bj.o"), ("int", 3)] + act(0, "eb", ("int", 250), ("int", 1)) +
                            act(1, "dr", ("oget", "e.c")) + act(2, "cz", ("int", 6)) + [("call", "dv.a([Lch;)V")] +
                            [("oget", "e.c"), ("int", 3)] + act(0, "x", ("int", 2), ("int", 0)) +
                            act(1, "eb", ("int", 252), ("int", 1)) + act(2, "eb", ("int", 253), ("int", 0)) +
                            [("call", "dv.a([Lch;)V")])]
    plays, openers, first, buttons = bdcode._code_actions(methods, found, {250, 252, 253})
    assert plays == {"ex": {0: 250}, "cu": {2: 252, 3: 253}}
    assert openers == {"cu": ("ex", 1)} and first == "cs"
    assert buttons == {"ex": {0, 1, 2}, "cu": {1, 2, 3}}



def test_a_main_menu_with_no_table_opens_its_extras_by_its_controllers_switch():
    """Thor's main menu: no table, its controller made with two pages (its own first, its pop-up's), its class
    extending one whose switch shows another controller per case ("case 3: show(bj.o)", Extras) -- that page
    opened by the main menu's button at the case's place; a case showing nothing held, nothing."""
    found = [("cs", ["play", "settings", "scenes", "extras"], {}), ("pop", ["a", "b"], {}),
             ("ex", ["one_shot", "featurettes"], {})]
    methods = [
        ("q.class", "<init>(Lbn;)V", [("int", 0), ("new", "cs"), ("int", 1), ("new", "pop"), ("int", 2), ("new", "ex")]),
        ("x.class", "ab()Ldp;", [("new", "bt"), ("call", "x.i()Lv;"), ("int", 0), ("call", "bt.<init>(Lv;I)V")]),
        ("x.class", "ac()Ldp;", [("new", "bt"), ("call", "x.i()Lv;"), ("int", 1), ("call", "bt.<init>(Lv;I)V")]),
        ("x.class", "ag()Ldp;", [("new", "bt"), ("call", "x.i()Lv;"), ("int", 2), ("call", "bt.<init>(Lv;I)V")]),
        ("x.class", "c()V", [("new", "bc"), ("call", "x.ab()Ldp;"), ("call", "x.ac()Ldp;"), ("int", 4),
                             ("call", "bc.<init>(Lbj;Ldp;Ldp;I)V"), ("oput", "bj.l"),
                             ("new", "ba"), ("call", "x.ag()Ldp;"), ("call", "ba.<init>(Lbj;Ldp;)V"), ("oput", "bj.o")]),
        ("f.class", "a(I)V", [("case", 1), ("oget", "bj.m"), ("call", "dy.a(Lbb;)V"),
                              ("case", 3), ("oget", "bj.o"), ("call", "dy.a(Lbb;)V")])]
    plays, openers, first, _buttons = bdcode._code_actions(methods, found, {250}, {"bc": "f"})
    assert plays == {} and first == "cs"
    assert openers == {"ex": ("cs", 3)}
    assert bdcode._code_actions(methods, found, {250})[1] == {}

def test_winter_soldiers_menu_code_its_tabs_lone_play_and_main_menu_maker():
    """Winter Soldier's: a page class with both a grid of tabs ("Deleted Scenes" three times) and its buttons by
    state -- the buttons, more pictures shown; a switch playing one playlist (its Gag Reel) beside buttons opening
    pages, a switch of its own; its main menu's maker giving a number as it makes it ("new cs(..., -1)") a maker
    all the same."""
    fields = {"h": "image_headerDeleted", "f0": "on_n", "f1": "on_s", "f2": "off_n", "f3": "off_s",
              "f4": "scene_n", "f5": "scene_s"}
    grid = [("int", 2), ("int", 0), ("int", 0), ("get", "h"), ("int", 416), ("int", 895), ("int", 2),
            ("int", 1), ("int", 1), ("get", "h"), ("int", 416), ("int", 895), ("int", 2)]
    states = []
    for k in range(3):
        states += [("int", 2), ("int", 0), ("get", "f%d" % (2 * k)), ("int", 1), ("get", "f%d" % (2 * k + 1))]
    assert bdcode._code_pages([("fw.class", "<init>", grid + states + [("int", 3)])], fields) == [
        ("fw", ["on_n", "off_n", "scene_n"], {})]
    switch = lambda *cases: [x for k, body in enumerate(cases) for x in [("case", k)] + body]
    opens = [("call", "aa.p()Lkc;"), ("call", "hz.a(Lcd;)V")]
    got = bdcode._code_switches([("ch.class", "a(I)V", switch(opens, opens, [("int", 215), ("call", "hz.r(I)V")],
                                                                 opens))], {215})
    assert got == [("ch", {2: 215}, {})]
    assert bdcode._code_switches([("ch.class", "a(I)V", switch(opens, [("int", 215), ("call", "hz.r(I)V")]))],
                                  {215}) == []
    assert bdcode._made_classes([("new", "cs"), ("call", "he.a()Ljw;"), ("int", -1),
                                  ("call", "cs.<init>(Lhz;Lkc;Ljw;I)V")]) == ["cs"]


def test_made_classes_and_page_links_read_off_the_code_building_the_menu():
    """A maker: nothing but a class made (one of two, by a check); a page's link: the page it's made under, its
    button's place there, the higher of two; the root made at -1."""
    assert bdcode._made_classes([("call", "hq.bt()Z"), ("new", "as"), ("call", "x.y()Lju;"), ("call", "as.<init>(I)V"),
                                  ("new", "ch"), ("call", "ch.<init>(I)V")]) == ["as", "ch"]
    assert bdcode._made_classes([("new", "as"), ("call", "as.<init>()V"), ("int", 3)]) == []
    methods = [("hx.class", "a()V", [("new", "cm"), ("call", "cm.<init>()V")]),
               ("hx.class", "b()V", [("new", "cb"), ("call", "cb.<init>()V")]),
               ("in.class", "bH()V", [("int", -1), ("call", "hx.a()V"), ("oput", "in.j"),
                                      ("oget", "in.j"), ("call", "x.f()V"), ("int", 2), ("call", "hx.b()V"), ("oput", "in.k"),
                                      ("oget", "in.j"), ("call", "x.f()V"), ("int", 1), ("call", "hx.b()V"), ("oput", "in.k")])]
    assert bdcode._code_links(methods, {"cb": "pb"}) == ({"pb": ("in.j", 2)}, ["in.j"])



def test_page_links_in_the_other_shapes_of_the_code_building_the_menu():
    """Thor: The Dark World's: each maker given nothing, the page it's under read in its own making, straight or by
    a getter ("kk.i(): new dz(.., kk.e, page, 1)", "kk.l(): new cy(.., kk.s(), page, 0)", kk.s returning kk.a).
    Little Mermaid's: a flag after the place ("dl.f(hb, gl.b, page, 3, false)"). Sorcerer's Apprentice's: the
    class's own fields, a controller made where it's kept ("da.c = new fv(.., da.a, page, 2)")."""
    tdw = [("kk.class", "f()Lkl;", [("new", "ci"), ("call", "kk.a(Lij;)Lkb;"), ("int", -1), ("call", "ci.<init>(Lkl;Lkb;I)V")]),
           ("kk.class", "g()Lkl;", [("new", "by"), ("oget", "kk.c"), ("oget", "kk.d"), ("oget", "kk.c"),
                                    ("call", "kk.b(Lij;)Lkb;"), ("int", 1), ("call", "by.<init>(Lkl;Lkb;I)V")]),
           ("kk.class", "l()Lhr;", [("new", "cy"), ("call", "kk.s()Lkl;"), ("call", "kk.d(Lij;)Lkb;"), ("int", 0),
                                    ("call", "cy.<init>(Lkl;Lkb;I)V")]),
           ("kk.class", "s()Lkl;", [("oget", "kk.a")]),
           ("kk.class", "b(Llz;)V", [("oput", "kk.c"), ("call", "kk.f()Lkl;"), ("oput", "kk.d"),
                                     ("call", "kk.g()Lkl;"), ("oput", "kk.a"), ("call", "kk.l()Lhr;"), ("oput", "kk.f")])]
    assert bdcode._code_links(tdw, {"ci": "eo", "by": "fz", "cy": "le"}) == (
        {"fz": ("eo", 1), "le": ("fz", 0)}, ["eo"])
    lm = [("dl.class", "f(Lhb;Ljf;Ljc;IZ)Ljf;", [("new", "ey"), ("call", "ey.<init>()V")]),
          ("dl.class", "b(Lhb;Ljf;Ljc;IZ)Ljf;", [("new", "ec"), ("call", "ec.<init>()V")]),
          ("hk.class", "bE()V", [("int", -1), ("int", 0), ("call", "dl.b(Lhb;Ljf;Ljc;IZ)Ljf;"), ("oput", "gl.b"),
                                 ("oget", "gl.b"), ("int", 3), ("int", 0), ("call", "dl.f(Lhb;Ljf;Ljc;IZ)Ljf;"),
                                 ("oput", "gl.e")])]
    assert bdcode._code_links(lm, {"ec": "ej", "ey": "gk"}) == ({"gk": ("ej", 3)}, ["ej"])
    assert bdcode._flags_after_place("dl.f(Lhb;Ljf;Ljc;IZ)Ljf;") == 1 and bdcode._flags_after_place("a.b([IZ)V") is None
    sa = [("da.class", "a()V", [("new", "bh"), ("get", "da.l"), ("int", -1), ("call", "bh.<init>(Lfk;I)V"), ("put", "da.a"),
                                ("new", "fv"), ("get", "da.l"), ("get", "da.a"), ("call", "fh.k()Ld;"), ("int", 2),
                                ("call", "fv.<init>(Lfk;Lhd;Lgu;I)V"), ("put", "da.c")])]
    assert bdcode._code_links(sa, {"bh": "df", "fv": "gh"}) == ({"gh": ("df", 2)}, ["df"])
    # (its main menu's page: counted first, one row of five, each button its number before its pictures)
    fields = {"p%d" % k: "AOM_%d_N" % k for k in range(3)}
    seq = [("int", 1), ("int", 3), ("int", 0)]
    for k in range(3):
        seq += [("int", k), ("int", 0), ("int", 2), ("int", 0), ("get", "p%d" % k), ("int", 1), ("get", "s%d" % k),
                ("int", 400 + 100 * k), ("int", 946), ("int", 1)]
    seq += [("int", 0), ("int", 2), ("int", 0), ("get", "p0"), ("int", 1), ("get", "s0"), ("int", 404)]
    assert bdcode._code_pages([("df.class", "<init>", seq)], fields) == [("df", ["AOM_0_N", "AOM_1_N", "AOM_2_N"], {})]

def test_a_pages_buttons_by_their_states_pictures_are_named_by_the_switch_that_plays_them(tmp_path):
    """Finding Nemo's Bonus Features: its page sets each button up as its pictures by state ("3 0 hf.o 1 hf.p 2
    hf.n": en_bf_knick_nor, _sel, _act), then how many ("9"); the switch its code makes with that page plays a
    playlist per button ("case 0: 254", "case 1: 256", case 2 its Cine-Explore, none) -- each button its own
    playlist's name, no order list or runtimes needed. The pages and their switches made one after another, nothing
    kept between ("base.a(); base.e(); base.b(); base.c()"): each switch the page got just before it. Its main
    menu's Sneak Peeks button plays a list per language one after another ("case 2: ga.ar()", ga.ar calling the
    disc's class's e, a list for Canadian French, one for Latin Spanish, one for the rest): each an ad under it;
    the same trailer in each language (a clip of its own, as long) that ad in that language, aside as the film's
    dubs are; one every list has one copy for all; a playlist playing an ad's clips that ad too (274, before the
    menu: 277's); a bumper no button plays left alone."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in ((800, 6054), (254, 218), (256, 300), (255, 1057), (277, 85), (278, 85.1), (279, 85), (267, 85),
                    (272, 20), (250, 7)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, int(secs * T))], 1))
    (pl / "00274.mpls").write_bytes(_mpls([("00277", 0, 85 * T)], 1))
    (pl / "00275.mpls").write_bytes(_mpls([("00278", 0, int(85.1 * T))], 1))
    said = {"en_mm_play_nor": "Play", "en_mm_bf_nor": "Bonus Features", "en_mm_sp_nor": "Sneak Peeks",
            "en_bf_knick_nor": "Knick Knack",
            "en_bf_aquarium_nor": "Aquarium", "en_bf_cine_nor": "Cine-Explore", "en_bf_nemo_nor": "Roundtable"}
    names = list(said)
    sheet = Image.new("RGBA", (200, 20 * len(names)), (0, 0, 0, 0))
    layout = []
    for k, name in enumerate(names):
        sheet.paste((20 + 15 * k, 20 + 15 * k, 20 + 15 * k, 255), (0, 20 * k, 200, 20 * k + 20))
        layout += [("str", name), ("int", 0), ("int", 20 * k), ("int", 200), ("int", 20), ("put", "hf.f%d" % k)]
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "00001").mkdir(parents=True)
    sheet.save(jar / "00001" / "EnglishComposite1.png")

    def page(rows):
        ops = []
        for name in rows:
            f = "hf.f%d" % names.index(name)
            ops += [("int", 3), ("int", 0), ("get", f), ("int", 1), ("get", f + "s"), ("int", 2), ("get", f + "a")]
        ops += [("int", len(rows))] + [op for k in range(len(rows)) for op in (("int", k), ("int", 2), ("int", 0),
                                                                              ("int", 1400), ("int", 1), ("int", 250 + 90 * k))]
        return _class({"<init>": ops})
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("fc.class", _class_file([(800, "feature"), (254, "vam"), (256, "vam"), (255, "vam"), (277, "vam"),
                                            (278, "vam"), (279, "vam"), (267, "vam"), (272, "vam"), (274, "ptbs"),
                                            (275, "ptbs"), (250, "ptbs")]))
        z.writestr("be.class", _class({"<clinit>": [op for k, name in enumerate(LANGUAGES[:-1] + ["Canadian French",
                                                                                               "Latin Spanish"])
                                                    for op in (("str", name), ("put", "be.f%d" % k))]}, "be"))
        lists = [("get", "be.f23"), ("call", "be.equals"), ("int", 2), ("int", 0), ("int", 278), ("int", 1), ("int", 267),
                 ("get", "be.f24"), ("call", "be.equals"), ("int", 2), ("int", 0), ("int", 279), ("int", 1), ("int", 267),
                 ("int", 3), ("int", 0), ("int", 277), ("int", 1), ("int", 267), ("int", 2), ("int", 272)]
        z.writestr("xl.class", _class({"e": lists}, "xl", "ga"))
        z.writestr("ga.class", _class({"ar": [("call", "ga.V"), ("call", "ga.e"), ("call", "ga.c")]}, "ga"))
        z.writestr("db.class", _class({"a": [("switch", 3), ("case", 0), ("call", "ga.aL"), ("case", 1), ("call", "dq.f"),
                                             ("case", 2), ("call", "ga.ar")]}, "db"))
        z.writestr("hf.class", _class({"c": [("str", "EnglishComposite1.png")], "d": layout}))
        z.writestr("an.class", page(names[:3]))
        z.writestr("jg.class", page(names[3:]))
        z.writestr("pages.class", _class({"a": [("new", "an"), ("call", "an.<init>")],
                                          "b": [("new", "jg"), ("call", "jg.<init>")],
                                          "e": [("new", "db"), ("call", "db.<init>")],
                                          "c": [("new", "cn"), ("call", "cn.<init>")]}, "pages", "base"))
        z.writestr("dq.class", _class({"a": [("call", "base.a"), ("int", -1), ("call", "base.e"),
                                             ("call", "base.b"), ("int", 1), ("call", "base.c")]}, "dq"))
        z.writestr("cn.class", _class({"a": [("switch", 4), ("case", 0), ("int", 254), ("call", "ga.n"),
                                             ("case", 1), ("int", 256), ("call", "ga.n"), ("case", 2), ("int", 4),
                                             ("case", 3), ("int", 255), ("call", "ga.n")]}, "cn"))
    shade = {20 + 15 * k: said[name] for k, name in enumerate(names)}
    read = lambda image: shade.get(image.convert("L").getpixel((1, 1)), "")
    entries, texts = bdmenus.code_table_film(str(tmp_path), read)
    assert texts == {"00254.mpls": "Knick Knack", "00256.mpls": "Aquarium", "00255.mpls": "Roundtable"}
    assert not any(e.get("unnamed") for e in entries)
    ads = {e["playlist"][:5]: e for e in entries if e.get("under") == "Sneak Peeks"}
    assert sorted(ads) == ["00267", "00272", "00274", "00275", "00277", "00278", "00279"]   # (not the bumper, 250)
    assert [ads[n].get("language") for n in ("00277", "00278", "00279", "00267", "00272", "00274", "00275")] == [
        None, "Canadian French", "Latin Spanish", None, None, None, "Canadian French"]
    # (each copy of the one in the film's language; one before the menu, of the one before the menu)
    assert [ads[n].get("copy_of") for n in ("00278", "00279", "00275")] == ["00277.mpls", "00277.mpls", "00274.mpls"]
    from disc_detective.core import Type
    titles = [{"id": e["playlist"], "duration": 85} for e in entries]
    labels = bdmenus.project_labels(titles, entries, "Finding Nemo", None, texts)
    assert labels["00278.mpls"] == {"type": Type.PROMO, "title": "Sneak Peeks",
                                    "note": "its menu's \"Sneak Peeks\" button plays it, one after another"}


def test_a_button_its_switch_gives_another_job_is_no_heading(tmp_path):
    """Robin Hood's Bonus Features: its switch plays an extra for most buttons ("case 0: 300", "case 2: 302"...);
    "Disney Song Selection" opens another page, "Sing Along With The Movie" plays the film a way -- buttons of their
    own, no playlist from the list, but not headings over the buttons after them: each extra its own words alone."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in ((800, 4982), (300, 454), (302, 531), (304, 129), (305, 498)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, int(secs * T))], 1))
    said = {"bf_01_N": "Love Letters", "bf_03_N": "Disney Song Selection", "bf_04_N": "Art Gallery",
            "bf_06_N": "Sing Along With The Movie", "bf_07_N": "Oo-De-Lally Sing-Along Song", "bf_08_N": "Bonus Short"}
    names = list(said)
    sheet = Image.new("RGBA", (200, 20 * len(names)), (0, 0, 0, 0))
    layout = []
    for k, name in enumerate(names):
        sheet.paste((20 + 15 * k, 20 + 15 * k, 20 + 15 * k, 255), (0, 20 * k, 200, 20 * k + 20))
        layout += [("str", name), ("int", 0), ("int", 20 * k), ("int", 200), ("int", 20), ("put", "hf.f%d" % k)]
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "00001").mkdir(parents=True)
    sheet.save(jar / "00001" / "EnglishComposite1.png")
    ops = []
    for name in names:
        f = "hf.f%d" % names.index(name)
        ops += [("int", 3), ("int", 0), ("get", f), ("int", 1), ("get", f + "s"), ("int", 2), ("get", f + "a")]
    ops += [("int", len(names))] + [op for k in range(len(names)) for op in (("int", k), ("int", 2), ("int", 0),
                                                                            ("int", 1400), ("int", 1), ("int", 250 + 90 * k))]
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("fc.class", _class_file([(800, "feature"), (300, "vam"), (302, "vam"), (304, "vam"), (305, "vam")]))
        z.writestr("hf.class", _class({"c": [("str", "EnglishComposite1.png")], "d": layout}))
        z.writestr("jg.class", _class({"<init>": ops}))
        z.writestr("pages.class", _class({"b": [("new", "jg"), ("call", "jg.<init>")],
                                          "c": [("new", "cn"), ("call", "cn.<init>")]}, "pages", "base"))
        z.writestr("dq.class", _class({"a": [("call", "base.b"), ("int", 1), ("call", "base.c")]}, "dq"))
        z.writestr("cn.class", _class({"a": [("switch", 6), ("case", 0), ("int", 300), ("call", "ga.n"),
                                             ("case", 1), ("call", "jk.bB"), ("call", "ga.a"),
                                             ("case", 2), ("int", 302), ("call", "ga.n"),
                                             ("case", 3), ("call", "jk.bx"), ("call", "ga.aB"),
                                             ("case", 4), ("int", 304), ("call", "ga.n"),
                                             ("case", 5), ("int", 305), ("call", "ga.n")]}, "cn"))
    shade = {20 + 15 * k: said[name] for k, name in enumerate(names)}
    read = lambda image: shade.get(image.convert("L").getpixel((1, 1)), "")
    _entries, texts = bdmenus.code_table_film(str(tmp_path), read)
    assert texts == {"00300.mpls": "Love Letters", "00302.mpls": "Art Gallery", "00304.mpls": "Oo-De-Lally Sing-Along Song",
                     "00305.mpls": "Bonus Short"}


def test_a_sneak_peeks_button_playing_one_list_for_every_language_plays_ads(tmp_path):
    """Robin Hood's main menu: its Sneak Peeks button plays one list, no language's own ("7 0 260 1 261 ... 6 266"),
    of the table's extras: each an ad under it. A list of other playlists (the film, a card) a button calls isn't one:
    only the table's extras make a list."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in ((800, 4982), (300, 454), (260, 20), (261, 32), (262, 61), (50, 10)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, int(secs * T))], 1))
    said = {"mm_play_n": "Play", "mm_bf_n": "Bonus Features", "mm_sp_n": "Sneak Peeks", "bf_love_n": "Love Letters"}
    names = list(said)
    sheet = Image.new("RGBA", (200, 20 * len(names)), (0, 0, 0, 0))
    layout = []
    for k, name in enumerate(names):
        sheet.paste((20 + 15 * k, 20 + 15 * k, 20 + 15 * k, 255), (0, 20 * k, 200, 20 * k + 20))
        layout += [("str", name), ("int", 0), ("int", 20 * k), ("int", 200), ("int", 20), ("put", "hf.f%d" % k)]
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "00001").mkdir(parents=True)
    sheet.save(jar / "00001" / "EnglishComposite1.png")

    def page(rows):
        ops = []
        for name in rows:
            f = "hf.f%d" % names.index(name)
            ops += [("int", 3), ("int", 0), ("get", f), ("int", 1), ("get", f + "s"), ("int", 2), ("get", f + "a")]
        ops += [("int", len(rows))] + [op for k in range(len(rows)) for op in (("int", k), ("int", 2), ("int", 0),
                                                                              ("int", 1400), ("int", 1), ("int", 250 + 90 * k))]
        return _class({"<init>": ops})
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("fc.class", _class_file([(800, "feature"), (300, "vam"), (260, "vam"), (261, "vam"), (262, "vam"),
                                            (50, "staytuned")]))
        z.writestr("be.class", _class({"<clinit>": [op for k, name in enumerate(LANGUAGES[:-1])
                                                    for op in (("str", name), ("put", "be.f%d" % k))]}, "be"))
        z.writestr("xl.class", _class({"b": [("int", 3), ("int", 0), ("int", 260), ("int", 1), ("int", 261), ("int", 2),
                                             ("int", 262)],
                                       "c": [("int", 2), ("int", 0), ("int", 800), ("int", 1), ("int", 50)]}, "xl", "ga"))
        z.writestr("ga.class", _class({"ar": [("call", "ga.b")], "aq": [("call", "ga.c")]}, "ga"))
        z.writestr("db.class", _class({"a": [("switch", 3), ("case", 0), ("call", "ga.aq"), ("case", 1), ("call", "dq.f"),
                                             ("case", 2), ("call", "ga.ar")]}, "db"))
        z.writestr("hf.class", _class({"c": [("str", "EnglishComposite1.png")], "d": layout}))
        z.writestr("an.class", page(names[:3]))
        z.writestr("jg.class", page(names[3:]))
        z.writestr("pages.class", _class({"a": [("new", "an"), ("call", "an.<init>")],
                                          "b": [("new", "jg"), ("call", "jg.<init>")],
                                          "e": [("new", "db"), ("call", "db.<init>")],
                                          "c": [("new", "cn"), ("call", "cn.<init>")]}, "pages", "base"))
        z.writestr("dq.class", _class({"a": [("call", "base.a"), ("int", -1), ("call", "base.e"),
                                             ("call", "base.b"), ("int", 1), ("call", "base.c")]}, "dq"))
        z.writestr("cn.class", _class({"a": [("switch", 1), ("case", 0), ("int", 300), ("call", "ga.n")]}, "cn"))
    shade = {20 + 15 * k: said[name] for k, name in enumerate(names)}
    read = lambda image: shade.get(image.convert("L").getpixel((1, 1)), "")
    entries, texts = bdmenus.code_table_film(str(tmp_path), read)
    ads = {e["playlist"][:5]: e for e in entries if e.get("under") == "Sneak Peeks"}
    assert sorted(ads) == ["00260", "00261", "00262"]          # (not the film nor the card the Play button's list has)
    from disc_detective.core import Type
    titles = [{"id": e["playlist"], "duration": 30} for e in entries]
    labels = bdmenus.project_labels(titles, entries, "Robin Hood", None, texts)
    assert all(labels["%s.mpls" % n]["type"] == Type.PROMO for n in ads)


LANGUAGES = ["English", "French", "Spanish", "Dutch", "Norwegian", "Danish", "Swedish", "Finnish", "Icelandic", "German",
             "Italian", "Japanese", "Chinese", "Thai", "Korean", "Indonesian", "Malaysian", "Polish", "Russian", "Arabic",
             "Ukranian", "Czech", "Hungarian", "Parisian French"]


def test_the_films_dubs_are_named_by_the_menus_languages(tmp_path):
    """The film in each of the menu's languages (Toy Story's six features: its title cards and dub credits each
    language's): the menu's code keeps its list of languages ("'English' -> lang.a", ...), and each feature row
    points at one ("150 'feature' fmt.a lang.a", "36 'feature' fmt.a lang.w"); the text form gives its number in
    that list (Toy Story 3's "FEATURE_DUT 801 feature true 3"). The first the film; each other a main movie named
    by its language, the menus' word. Beside the rows, the audio sets: each stream's number in the playlist, its
    language and coding ("1 2 'Parisian French' ... DOLBY_AC3_AUDIO"), a row naming its set -- the stream each
    feature plays in (Toy Story's Dutch and Flemish both "nld" in the playlist, 4 and 6 by the menu's). The
    subtitles' sets, no coding, aren't audio."""
    import zipfile
    from tests.fixtures import _mpls
    from disc_detective.core import Type
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n in (150, 151, 36, 801, 375, 376):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, (4887 if n < 400 and n not in (375, 376) else 60) * T)], 1))
    jar = tmp_path / "BDMV" / "JAR"
    jar.mkdir()
    fields = "abcdefghijklmnopqrstuvwx"
    languages = [op for k, name in enumerate(LANGUAGES) for op in (("str", name), ("put", "lang." + fields[k]))]
    table = [("int", 3)]
    for i, (lang, coding) in enumerate((("a", "DTS_AUDIO"), ("x", "DOLBY_AC3_AUDIO"), ("w", "DOLBY_AC3_AUDIO"))):
        table += [("int", i), ("int", i + 1), ("get", "lang." + lang), ("get", "gv.a"), ("int", 0),
                  ("get", "org.bluray.ti.CodingType." + coding)]
    table += [("put", "tbl.aud"), ("int", 1), ("int", 0), ("int", 1), ("get", "lang.w"), ("get", "gv.a"), ("get", "hz.a"),
              ("int", 0), ("put", "tbl.sub")]
    for i, (n, role, lang) in enumerate(((150, "feature", "a"), (151, "feature", "x"), (36, "feature", "w"),
                                         (375, "vam", "a"), (376, "vam", "a"))):
        table += [("int", i), ("int", n), ("str", role), ("get", "fmt.a"), ("get", "lang." + lang),
                  ("get", "tbl.aud"), ("get", "tbl.sub")]
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("lang.class", _class({"<clinit>": languages}, "lang"))
        z.writestr("fmt.class", _class({"<clinit>": [("str", "HD"), ("put", "fmt.a")]}, "fmt"))
        z.writestr("tbl.class", _class({"<clinit>": table}, "tbl"))
    said, audio = {}, {}
    assert bdmenus.code_table(str(tmp_path), said, audio)[:3] == [(150, "feature"), (151, "feature"), (36, "feature")]
    assert said == {150: "English", 151: "Parisian French", 36: "Hungarian", 375: "English", 376: "English"}
    assert audio == {150: 1, 151: 2, 36: 3, 375: 1, 376: 1}
    assert bdmenus.menu_languages(str(tmp_path))[3] == "Dutch"
    entries, texts = bdmenus.code_table_film(str(tmp_path))
    assert [(e["name"], e.get("language")) for e in entries][:3] == [
        ("FPL_MainFeature", None), ("FPL_Feature_00151", "Parisian French"), ("FPL_Feature_00036", "Hungarian")]
    # (each feature's spoken language and the audio stream its menu plays it in, for scan.film_languages)
    assert [(e.get("spoken"), e.get("audio")) for e in entries][:3] == [("English", 1), ("Parisian French", 2),
                                                                       ("Hungarian", 3)]
    titles = [{"id": e["playlist"], "duration": 4887 if e["playlist"] < "00375" else 60} for e in entries]
    labels = bdmenus.project_labels(titles, entries, "Toy Story", None, texts)
    assert (labels["00150.mpls"]["type"], labels["00150.mpls"]["title"]) == (Type.MAIN_MOVIE, None)
    assert (labels["00036.mpls"]["type"], labels["00036.mpls"]["title"]) == (Type.MAIN_MOVIE, "Hungarian")
    assert labels["00036.mpls"]["exact"]
    # (the text form: a language's number in the same list)
    folder = jar / "00001"
    folder.mkdir()
    (folder / "Disc.prp").write_text("Menu.default = 0\n")
    (folder / "Playlist.prp").write_text("Playlists = 3\nPlaylist.0 = FEATURE_ENG 150 feature true 0 0 0\n"
                                         "Playlist.1 = FEATURE_DUT 801 feature true 3 0 0\n"
                                         "Playlist.2 = Bonus 375 vam true 0 1 2\n")
    entries, _ = bdmenus.table_film(str(tmp_path))
    assert [(e["playlist"], e.get("language"), e.get("spoken")) for e in entries if e["name"].startswith("FPL_")] == [
        ("00150.mpls", None, "English"), ("00801.mpls", "Dutch", "Dutch")]


def test_a_tables_roles_by_number_are_named_by_the_codes_own_checks(tmp_path):
    """A table of playlists whose roles are numbers, not words (Finding Nemo's: "2 800 1 bl.a be.a ...", "23 256
    3 ..."): each number's word the code's own check says ("3 ... 'There are no Vam Playlists specified'": vam);
    the film's, which no check names, the one role all of whose playlists are a film's length and none a loop (its
    top menu, 2: two clips over and over for hours). Each row's language and audio set as a worded table's: 802 the
    film in Canadian French, its fourth stream."""
    import zipfile
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    (pl / "00020.mpls").write_bytes(_mpls([("%05d" % (21 + k % 2), 0, 91 * T) for k in range(300)], 1))
    for n in (800, 802):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("00801", 0, 286 * T), ("%05d" % (n + 72), 0, 5266 * T)], 1))
    for n in (252, 253):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, 300 * T)], 1))
    # (its audio set-up: one clip played through in minute-long pieces, a role no check names)
    (pl / "00307.mpls").write_bytes(_mpls([("00307", k * 60 * T, (k + 1) * 60 * T) for k in range(7)], 1))
    jar = tmp_path / "BDMV" / "JAR"
    jar.mkdir()
    fields = "abcdefghijklmnopqrstuvwx"
    names = LANGUAGES[:-1] + ["Canadian French"]
    languages = [op for k, name in enumerate(names) for op in (("str", name), ("put", "be." + fields[k]))]
    table = [("int", 2)]
    for i, (lang, coding) in enumerate((("a", "DTS_AUDIO"), ("x", "DOLBY_AC3_AUDIO"))):
        table += [("int", i), ("int", (1, 4)[i]), ("get", "be." + lang), ("get", "gi.a"), ("int", 0),
                  ("get", "org.bluray.ti.CodingType." + coding)]
    table += [("put", "eb.f"), ("int", 5)]
    for i, (n, role, lang) in enumerate(((20, 2, "a"), (800, 1, "a"), (802, 1, "x"), (252, 3, "a"), (253, 3, "a"),
                                           (307, 38, "a"))):
        table += [("int", i), ("int", n), ("int", role), ("get", "bl.a"), ("get", "be." + lang),
                  ("get", "eb.f"), ("get", "aa.b")]
    # (another method's run of numbers, longer, naming no film: not the table -- GotG2's "3 0", "3 0", ...)
    other = [op for i in range(8) for op in (("int", i), ("int", 252), ("int", 0))]
    checks = [("get", "java.lang.System.out"), ("str", "There is no Feature Playlist specified"),
              ("int", 3), ("get", "java.lang.System.out"), ("str", "There are no Vam Playlists specified"),
              ("int", 9), ("get", "java.lang.System.out"), ("str", "There are no DubCard Playlists specified")]
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("be.class", _class({"<clinit>": languages}, "be"))
        z.writestr("eb.class", _class({"<clinit>": table}, "eb"))
        z.writestr("hl.class", _class({"p": checks}, "hl"))
        z.writestr("ao.class", _class({"<init>": other}, "ao"))
    said, audio = {}, {}
    assert bdmenus.code_table(str(tmp_path), said, audio) == [(20, "role2"), (800, "feature"), (802, "feature"),
                                                               (252, "vam"), (253, "vam"), (307, "role38")]
    assert (said[800], said[802], audio[802]) == ("English", "Canadian French", 4)
    entries, _ = bdmenus.code_table_film(str(tmp_path))
    assert [(e["playlist"], e.get("language")) for e in entries][:2] == [("00800.mpls", None),
                                                                         ("00802.mpls", "Canadian French")]
    # (a role it has no word for, its extras' named: the menu's own, not an extra -- Finding Nemo's audio set-up)
    assert {e["playlist"]: e.get("machinery") for e in entries}["00307.mpls"] == "role38"
    # (no role all film-long: no film, no table)
    (pl / "00802.mpls").write_bytes(_mpls([("00874", 0, 60 * T)], 1))
    assert bdmenus.code_table(str(tmp_path)) == []


def test_two_cuts_of_the_film_on_roles_of_their_own_are_both_the_film(tmp_path):
    """Two roles no check names, each film-long (Beauty and the Beast's 25th anniversary Blu-ray: 800 the original,
    role 1; 801 the special edition, role 63) -- one film's cuts, branching from each other (the same pieces but a
    scene swapped like for like): both the film's. Two film-long roles that aren't one film's cuts: neither."""
    import zipfile
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    (pl / "00020.mpls").write_bytes(_mpls([("%05d" % (21 + k % 2), 0, 91 * T) for k in range(300)], 1))
    (pl / "00800.mpls").write_bytes(_mpls([("00500", 0, 1500 * T), ("00501", 0, 600 * T), ("00502", 0, 3000 * T)], 1))
    (pl / "00801.mpls").write_bytes(_mpls([("00500", 0, 1500 * T), ("00511", 0, 602 * T), ("00502", 0, 3000 * T)], 1))
    (pl / "00252.mpls").write_bytes(_mpls([("00252", 0, 300 * T)], 1))
    jar = tmp_path / "BDMV" / "JAR"
    jar.mkdir()
    table = [op for i, (n, role) in enumerate(((20, 2), (800, 1), (801, 63), (252, 3)))
             for op in (("int", i), ("int", n), ("int", role))]
    checks = [("int", 3), ("get", "java.lang.System.out"), ("str", "There are no Vam Playlists specified")]
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("eb.class", _class({"<clinit>": table}, "eb"))
        z.writestr("hl.class", _class({"p": checks}, "hl"))
    assert bdmenus.code_table(str(tmp_path)) == [(20, "role2"), (800, "feature"), (801, "feature"), (252, "vam")]
    # (another film entirely, nothing shared: no telling which is the disc's)
    (pl / "00801.mpls").write_bytes(_mpls([("00600", 0, 5200 * T)], 1))
    assert bdmenus.code_table(str(tmp_path)) == []


def test_a_compiled_tables_play_alls_are_named_by_their_pages_headings(tmp_path, monkeypatch):
    """Each Play All of the table in the menu's code named by its page's heading (the user's, 2026-12-05: "Play All"
    says nothing away from its page): Toy Story's Deleted Scenes; its Story page's "Play All With Intro" (an intro
    clip of its own first, so not only other extras' clips: a Play All by its button) "Story With Intro"; Toy Story
    2's Publicity Play All, no button of its own, the heading its pieces share."""
    import zipfile
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    single = {200: 5545, 375: 47, 376: 88, 380: 30, 381: 60, 382: 70, 389: 20, 600: 50, 601: 40}
    for n, secs in single.items():
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    for n, parts in ((378, (375, 376)), (390, (389, 381, 382)), (604, (600, 601))):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % p, 0, single[p] * T) for p in parts], 1))
    jar = tmp_path / "BDMV" / "JAR"
    jar.mkdir()
    rows = [(200, "feature")] + [(n, "vam") for n in (378, 375, 376, 390, 380, 381, 382, 604, 600, 601)]
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        z.writestr("fc.class", _class_file(rows))
        z.writestr("menu.version", "build.number=1\n")
    named = {378: "PLAY ALL", 375: "Intro", 376: "Godzilla Rex", 390: "PLAY ALL WITH INTRO", 380: "Pitch",
             381: "Story Reel", 382: "Storyboard", 600: "Trailers", 601: "TV Spots"}
    unders = {378: "Deleted Scenes", 375: "Deleted Scenes", 376: "Deleted Scenes", 390: "Story", 380: "Story",
              381: "Story", 382: "Story", 600: "Publicity", 601: "Publicity"}
    monkeypatch.setattr(bdcode, "code_names", lambda root, nums, read, cut, played=None, trails=None, notes=None:
                        (named, unders))
    entries, texts = bdmenus.code_table_film(str(tmp_path), lambda image: "")
    from disc_detective import menus
    # (the readings: its button's words and its page's heading; the one namer names it, as scan does for its row)
    said = {e["playlist"]: {"name": e.get("said") or "", "heading": e.get("under")}
            for e in entries if e["name"].startswith("SF_Play_All")}
    assert said == {"00378.mpls": {"name": "PLAY ALL", "heading": "Deleted Scenes"},
                    "00390.mpls": {"name": "PLAY ALL WITH INTRO", "heading": "Story"},
                    "00604.mpls": {"name": "", "heading": "Publicity"}}
    assert menus.play_all_names(said) == {"00378.mpls": ("DeletedScene", "Deleted Scenes"),
                                          "00390.mpls": ("Extra", "Story with Intro"),
                                          "00604.mpls": ("Extra", "Publicity")}
    assert "00390.mpls" not in texts and texts["00381.mpls"] == "Story Reel"


def test_a_page_of_columns_and_its_buttons_panels_are_read_from_the_code():
    """The Sorcerer's Apprentice's pages (an older build of the same framework): its buttons in columns, each's
    column after its place ("2 1 gp.c 476 737 2"), and after them a panel shown beside each button by its place
    ("0 gn.a gp.p 945 606 6": its runtime, where the button has none). A button's "Runtime:" word isn't its name."""
    fields = {"gp.a": "BF_01_S", "gp.b": "BF_02_S", "gp.c": "BF_03_S", "gp.p": "PU_BF_01", "gp.q": "PU_BF_03"}
    seq = [("int", 7), ("int", 3), ("int", 0), ("int", 0), ("get", "gp.a"), ("int", 481), ("int", 737), ("int", 2),
           ("int", 1), ("int", 0), ("get", "gp.b"), ("int", 445), ("int", 817), ("int", 2),
           ("int", 2), ("int", 1), ("get", "gp.c"), ("int", 476), ("int", 737), ("int", 2),
           ("int", 3), ("int", 0), ("get", "gn.a"), ("get", "gp.p"), ("int", 945), ("int", 606), ("int", 6),
           ("int", 1), ("int", 2), ("get", "gn.a"), ("get", "gp.q"), ("int", 937), ("int", 606), ("int", 6)]
    assert bdcode._code_pages([("ct.class", "<init>", seq)], fields) == [
        ("ct", ["BF_01_S", "BF_02_S", "BF_03_S"], {0: "PU_BF_01", 2: "PU_BF_03"})]
    assert bdcode._runtime_words("A Candidate In Calcutta\nRuntime: 1:10") == ("A Candidate In Calcutta", 70)
    # (a dash ending a line before a capital: a separator, its space lost -- Finding Nemo's Roundtable; a word broken
    # over two lines not)
    assert bdcode._runtime_words("Finding Nemo-\nA Filmmakers'\nRoundtable")[0] == "Finding Nemo - A Filmmakers' Roundtable"
    assert bdcode._runtime_words("Behind-\nthe-Scenes")[0] == "Behind- the-Scenes"


def test_a_page_the_code_ties_to_its_list_is_paired_by_place_its_runtimes_the_check():
    """A list the code drives its page with: buttons and playlists paired in the code's order, runtimes only
    checking it. A last button showing none still its list's last playlist, the Info button after it none (The
    Sorcerer's Apprentice's Timon & Pumbaa); a first button whose runtime is off its place's playlist still its
    (the menu's slip: Toy Story 2's Sneak Peek shows 4:00, runs 3:13), unless its runtime fits another playlist no
    button bears out (two switched); a page whose runtimes don't fit its list at all none."""
    lengths = {1: 771, 2: 627, 3: 704, 4: 612, 5: 900}
    page = [("Magic", 771), ("Science", 627), ("Making", 704), ("Fantasia", 612), ("Timon", None), ("Info", None)]
    assert bdcode._by_code(page, [1, 2, 3, 4, 5], lengths) == [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4)]
    page = [("Sneak Peek", 240), ("Magic", 627), ("Science", 704), ("Making", 612)]
    assert bdcode._by_code(page, [5, 2, 3, 4], {**lengths, 5: 193}) == [(0, 0), (1, 1), (2, 2), (3, 3)]
    page = [("A", 240), ("B", 193), ("Magic", 627), ("Science", 704), ("Making", 612)]
    assert bdcode._by_code(page, [5, 6, 2, 3, 4], {**lengths, 5: 193, 6: 240}) == [(2, 2), (3, 3), (4, 4)]
    page = [("A", 60), ("B", 70), ("C", 80)]
    assert bdcode._by_code(page, [1, 2, 3], lengths) is None
    # (no runtimes anywhere: in order, a Play All first that the list leaves out)
    page = [("Play All", None), ("A", None), ("B", None)]
    assert bdcode._by_code(page, [1, 2], lengths) == [(1, 0), (2, 1)]


def test_a_menu_laid_out_in_xml_names_its_titles_by_its_buttons_pictures(tmp_path, monkeypatch):
    """The Great Mouse Detective's Blu-ray: its playlists by name in disc_<language>.xml, its pages and buttons in
    layout_<language>.xml (a button's "play,BF_01,0"), their pictures on a sheet by name. The film what a button
    resumes; each other title a button plays an extra named by its picture, under the words of the button opening its
    page; in the other language's menu its own playlist that title in that language. A playlist no button plays, its
    pop-up's buttons ads, an ad reel; the menu's own the rest, its backdrop too (a pop-up's "Menus" button's)."""
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, clip, secs in ((100, "00003", 4456), (130, "00016", 281), (131, "00019", 120), (809, "00334", 8),
                          (803, "00306", 8), (50, "00004", 600), (609, "00328", 10), (603, "00302", 10),
                          (40, "00017", 269), (20, "00000", 24)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([(clip, 0, secs * T)], 1))
    for n in (30, 31):                     # (the reel of trailers before the menu, the same in both languages)
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("00015", 0, 90 * T), ("00007", 0, 96 * T)], 1))
    menu = tmp_path / "BDMV" / "JAR" / "00000"
    menu.mkdir(parents=True)
    # (each picture its own size: the reader below knows it by that)
    said = {(252, 37): "Bonus Features", (202, 38): "Sneak Peeks", (258, 75): "So You Think\nYou Can Sleuth?",
            (365, 124): "The Making Of", (64, 38): "Info", (240, 32): "NEXT PREVIEW", (107, 39): "Menus", (68, 46): "Play"}
    pics = {"MM_BF_N": (252, 37), "MM_SP_N": (202, 38), "BF_btn_01_N": (258, 75), "BF_btn_02_N": (365, 124),
            "BF_btn_04_N": (64, 38), "NEXTPREVIEW_NS": (240, 32), "PU_Menus_N": (107, 39), "MM_Play_N": (68, 46)}
    sheet, index, y = Image.new("RGBA", (400, 600), (0, 0, 0, 0)), [], 0
    for name, (w, h) in pics.items():
        index.append("%s.png,0,%d,%d,%d;" % (name, y, w, h))
        y += h
    for end, lang_pl in (("eng", {"Trailer": 30, "Warnings": 609, "BF_02": 809}),
                         ("frp", {"Trailer": 31, "Warnings": 603, "BF_02": 803})):
        (menu / ("disc_%s.xml" % end)).write_text(
            '<disc><playlist id="Trailer_%s" playlistID="%d" onPopUpOn="showMenu,Trailer_PopUp_Menu"/>'
            '<playlist id="TopMenu" playlistID="50" onStart="showMenu,MM" loop="true"/>'
            '<playlist id="Feature" playlistID="100" resumable="true"/>'
            '<playlist id="SP_01" playlistID="40"/><playlist id="Warnings" playlistID="%d"/>'
            '<playlist id="BF_01" playlistID="130"/><playlist id="BF_03" playlistID="131"/>'
            '<playlist id="BF_04" playlistID="%d"/></disc>' % (end, lang_pl["Trailer"], lang_pl["Warnings"], lang_pl["BF_02"]))
        (menu / ("layout_%s.xml" % end)).write_text(
            '<layout im="MosaicA_%s.png" ic="MosaicA_%s.txt"><menu id="MM">'
            '<button key="MM_Play" enter="hideMenu;resume,Feature,0"/><button key="MM_BF" enter="updateMenuAndHide,BF"/>'
            '<button key="MM_SP" enter="hideMenu;play,SP_01,0"/></menu>'
            '<menu id="BF"><button key="BF_btn_01" enter="hideMenu;play,BF_01,0"/>'
            '<button key="BF_btn_02" enter="hideMenu;play,BF_03,0"/><button key="BF_btn_04" enter="play,BF_04,0"/></menu>'
            '<menu id="SS"><button key="SS_btn_18" enter="play,Feature,17"/></menu>'
            '<menu id="PU"><button key="PU_Menus" enter="hideMenu;play,TopMenu,0"/></menu>'
            '<menu id="Trailer_PopUp_Menu"><button key="NEXTPREVIEW" enter="playNextChapter"/></menu></layout>' % (end, end))
        sheet.save(menu / ("MosaicA_%s.png" % end))
        (menu / ("MosaicA_%s.txt" % end)).write_text("".join(index))
    boot = tmp_path / "BDMV" / "JAR" / "22222"     # (the program before the menu: its logo)
    boot.mkdir()
    (boot / "disc.xml").write_text('<disc><playlist id="Logo_eng" playlistID="20"/></disc>')
    (boot / "layout.xml").write_text('<layout><menu id="OPT"><button key="OPT_btn_01" enter="setLanguage"/></menu></layout>')
    monkeypatch.setattr(bdlayout, "_layout_language", lambda s, audio: {"eng": ("English", 0), "frp": ("French", 1)}[s["end"]])
    crops = {}
    entries, texts = bdmenus.layout_film(str(tmp_path), lambda image: said.get(image.size, ""), crops)
    got = [(e["name"], e.get("under"), e.get("machinery"), e.get("copy_of"), e.get("spoken")) for e in entries]
    assert got == [("FPL_MainFeature", None, None, None, "English"),
                   ("SF_Extra_00040", None, None, None, None),
                   ("SF_Extra_00130", "Bonus Features", None, None, None),
                   ("SF_Extra_00131", "Bonus Features", None, None, None),
                   ("SF_Sneak_Peeks_00030", "NEXT PREVIEW", None, None, None),
                   ("TMPL_00050", None, "TopMenu", None, None),
                   ("TMPL_00609", None, "Warnings", None, None),
                   ("TMPL_00031", None, "Trailer_frp", None, None),
                   ("TMPL_00603", None, "Warnings", None, None),
                   ("TMPL_00020", None, "Logo_eng", None, None),
                   # (an 8-second "Info", its French copy too: a card, the menu's own, however its button reads)
                   ("TMPL_00809", None, "card", None, None), ("TMPL_00803", None, "card", None, None)]
    assert entries[0]["audio"] == 1 and entries[4]["played"]
    assert texts == {"00040.mpls": "Sneak Peeks", "00130.mpls": "So You Think You Can Sleuth?", "00131.mpls": "The Making Of"}
    assert sorted(crops) == ["00040.mpls", "00130.mpls", "00131.mpls"]
    assert bdmenus.files_lines(str(tmp_path))[-1].endswith("4 titles read from them (its menu's XML layout)")
    # what the namer makes of them: the film, its extras by their buttons, Sneak Peeks and the reel ads
    titles = [{"id": e["playlist"], "duration": 100} for e in entries]
    labels = bdmenus.project_labels(titles, entries, "The Great Mouse Detective", None, texts)
    assert labels["00130.mpls"]["title"] == "So You Think You Can Sleuth?" and labels["00130.mpls"]["exact"]
    assert labels["00040.mpls"]["type"] == "Promo" and labels["00030.mpls"]["type"] == "Promo"
    assert "00050.mpls" not in labels and "00020.mpls" not in labels
    # (the menu model alone: nothing but the film, nothing)
    assert bdmenus.model_entries({"film": {"num": 100}}, lambda n: []) == ([], {})


def test_a_layout_menus_pop_ups_are_the_pages_its_playlists_pop_up_key_shows(tmp_path):
    """An XML layout's pop-ups (menutree's "popups"): the pages a playlist's onPopUpOn shows, in either form --
    "showMenu,PU" (The Great Mouse Detective's), "showMenuCheckDiscTracker,none:PU_NO_RTF?Feature:02_PU" (Hocus
    Pocus's: both its pages) -- each once, a name that's no page (Feature, dummy) left out. Before 2026-12-14 their
    Menus button (playing 50) was on no way from the root."""
    menu = tmp_path / "BDMV" / "JAR" / "00000"
    menu.mkdir(parents=True)
    (menu / "disc_eng.xml").write_text(
        '<disc><playlist id="TopMenu" playlistID="50" onStart="showMenu,MM" loop="True"/>'
        '<playlist id="Feature" playlistID="100" onPopUpOn="checkSurfing;showMenu,PU,dummy"/>'
        '<playlist id="BF_01" playlistID="130" onPopUpOn="showMenuCheckDiscTracker,none:PU_NO_RTF?Feature:PU"/></disc>')
    (menu / "layout_eng.xml").write_text(
        '<layout><menu id="MM"><button key="MM_BF" enter="updateMenuAndHide,BF"/></menu>'
        '<menu id="BF"><button key="BF_btn_01" enter="hideMenu;play,BF_01,0,self"/></menu>'
        '<menu id="PU"><button key="PU_Menus" enter="play,TopMenu,0"/></menu>'
        '<menu id="PU_NO_RTF"><button key="PU_Menus" enter="play,TopMenu,0"/></menu></layout>')
    s = [s for s in bdlayout._layout_sets(str(tmp_path)) if s["layout"] is not None][0]
    tree = bdlayout._layout_tree(s, None)
    assert tree["root"] == "MM" and tree["popups"] == ["PU", "PU_NO_RTF"]
    assert menutree.title_ways(tree) == {130: ["MM/MM_BF", "BF/BF_btn_01"], 50: ["PU/PU_Menus"]}


def test_a_layout_menus_film_by_any_resumable_spelling_and_a_play_buttons_title_by_its_page(tmp_path):
    """Hocus Pocus's Blu-ray, the same XML layout as The Great Mouse Detective's: its film says it's resumable as
    'resumableDiscTracker="True"', its Play button reaching it only through the warnings (disctracker); an extra on a
    page of its own whose button says only "Play" named by the page (the button opening it: "Trivia And Treats
    Edition") -- by the namer, its button's words kept as they read --, its other page's extra by its own button.
    Its buttons' words dark red on clear: read set on white."""
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, clip, secs in ((100, "00006", 5768), (130, "00015", 5766), (131, "00016", 278), (409, "00031", 5),
                          (50, "00004", 600)):
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([(clip, 0, secs * T)], 1))
    menu = tmp_path / "BDMV" / "JAR" / "00000"
    menu.mkdir(parents=True)
    said = {(252, 37): "Bonus Features", (258, 75): "Trivia And Treats Edition", (365, 78): "Original Featurette",
            (68, 46): "Play"}
    pics = {"MM_BF_N": (252, 37), "BF_btn_01_N": (258, 75), "BF_btn_02_N": (365, 78), "TR_btn_01_N": (68, 46)}
    sheet, index, y = Image.new("RGBA", (400, 300), (0, 0, 0, 0)), [], 0
    for name, (w, h) in pics.items():
        sheet.paste((90, 10, 10, 255), (4, y + 4, w - 4, y + h - 4))   # (dark red words, clear around them)
        index.append("%s.png,0,%d,%d,%d;" % (name, y, w, h))
        y += h
    sheet.save(menu / "MosaicA_eng.png")
    (menu / "MosaicA_eng.txt").write_text("".join(index))
    (menu / "disc_eng.xml").write_text(
        '<disc><playlist id="TopMenu" playlistID="50" onStart="showMenu,MM" loop="True"/>'
        '<playlist id="Feature" playlistID="100" resumableDiscTracker="True"/>'
        '<playlist id="Warnings_prefeature" playlistID="409" onEnd="resume,Feature,0"/>'
        '<playlist id="BF_01" playlistID="130"/><playlist id="BF_02" playlistID="131"/></disc>')
    (menu / "layout_eng.xml").write_text(
        '<layout im="MosaicA_eng.png" ic="MosaicA_eng.txt"><menu id="MM">'
        '<button key="MM_PLAY" enter="disctracker,06_RESUME,Warnings_prefeature,0"/>'
        '<button key="MM_BF" enter="updateMenuAndHide,BF"/></menu>'
        '<menu id="BF"><button key="BF_btn_01" enter="updateMenuAndHide,TR"/>'
        '<button key="BF_btn_02" enter="hideMenu;play,BF_02,0,self"/></menu>'
        '<menu id="SS"><button key="01" enter="play,Feature,0"/></menu>'
        '<menu id="TR"><button key="TR_btn_01" enter="hideMenu;play,BF_01,0,self"/></menu></layout>')
    backs = []

    def read(image):
        backs.append(image.getpixel((0, 0)))
        return said.get(image.size, "")
    entries, texts = bdmenus.layout_film(str(tmp_path), read)
    got = [(e["name"], e.get("under")) for e in entries if not e.get("machinery")]
    assert got == [("FPL_MainFeature", None), ("SF_Extra_00131", "Bonus Features"),
                   ("SF_Extra_00130", "Trivia And Treats Edition")]
    assert texts == {"00130.mpls": "Play", "00131.mpls": "Original Featurette"}
    # (each its way there from the main menu, by the menu tree: the page its backdrop shows the root)
    trails = {e["playlist"]: e.get("trail") for e in entries}
    assert trails["00131.mpls"] == ["Bonus Features"]
    assert trails["00130.mpls"] == ["Bonus Features", "Trivia And Treats Edition"]
    titles = [{"id": "00130.mpls", "role": "extra", "duration": 5766, "clip_list": "00015"},
              {"id": "00131.mpls", "role": "extra", "duration": 278, "clip_list": "00016"}]
    labels = bdmenus.project_labels(titles, entries, "Hocus Pocus", None, texts)
    assert labels["00130.mpls"]["title"] == "Trivia And Treats Edition"
    assert labels["00131.mpls"]["title"] == "Original Featurette"
    # (its dark words read set on white, not black)
    assert backs and all(b == (255, 255, 255) for b in backs)
    clear = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    clear.paste((90, 10, 10, 255), (2, 2, 8, 8))
    assert bdsheets._layout_backing(clear) == (255, 255, 255, 255)
    clear.paste((240, 230, 200, 255), (2, 2, 8, 8))
    assert bdsheets._layout_backing(clear) == (0, 0, 0, 255)


def test_light_letters_in_a_dark_outline_are_read_on_black():
    """Harry Potter and the Deathly Hallows Part 1's Blu-ray: its buttons' teal words, each outlined thick in black
    beside a round play mark. Judged by all their pixels they were dark (the outline outweighing the teal) and set
    on white, where RapidOCR read "0 MAGICAL TENTSI" -- the play mark a 0, the ! an I -- where on black it reads
    "MAGICAL TENTS!", as it did before the shared read. Now light letters in a dark outline go on black; dark
    letters with a light bevel (Enchanted's) and plain dark ones (Hocus Pocus's) stay on white, light ones on
    black."""
    from PIL import Image

    def letter(fill, edge, size=40, width=2):
        # (a made-up stroke: a bar its fill's colour inside an edge of width pixels, on nothing)
        piece = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        piece.paste(edge + (255,), (2, 2, size - 2, size - 2))
        piece.paste(fill + (255,), (2 + width, 2 + width, size - 2 - width, size - 2 - width))
        return piece

    black, white = (0, 0, 0, 255), (255, 255, 255, 255)
    teal_outlined = letter((60, 140, 150), (10, 10, 10), size=16)    # (a narrow stroke: its outline a big share)
    alpha = teal_outlined.getchannel("A")
    assert sum(teal_outlined.convert("L").histogram(mask=alpha)[:bdmenus.DARK_LETTERING]) >         sum(alpha.histogram()[255:]) / 2                               # (judged as a whole: dark)
    assert bdsheets._layout_backing(teal_outlined) == black
    assert bdsheets._layout_backing(letter((30, 20, 20), (230, 200, 150))) == white     # (a light bevel)
    assert bdsheets._layout_backing(letter((90, 10, 10), (90, 10, 10))) == white        # (plain dark)
    assert bdsheets._layout_backing(letter((240, 230, 200), (240, 230, 200))) == black  # (plain light)
    assert bdsheets._layout_backing(letter((240, 230, 200), (120, 110, 100))) == black  # (light, a darker edge)


def test_mulans_menu_code_its_started_xlet_picks_the_pages_its_builder_gets(tmp_path):
    """Mulan's Blu-ray: its titles start one xlet (the BDJO's "title.MulanXletUSASingleFeature"), which makes a
    page set by the menu's language ("il" for one, else "fs") -- each a version of the pages' maker "al", whose
    getters it only declares ("al.d()": its main menu). A call on one read as the started version's making a page
    of the menu's pictures ("fs.d", or "cg.h" fs inherits); a call its own class defines as it is. Its builder's
    pages by the getter each maker is given ("x.b = al.a(.., fs.d(), -1)"), one class ("ba") driving both its main
    menus; a played list on each page that class drives; a lone play the class of a page's own switch."""
    bdjo = tmp_path / "BDMV" / "BDJO"
    bdjo.mkdir(parents=True)
    (bdjo / "00000.bdjo").write_bytes(b"BDJO0200\x00*****\x00\x1ctitle.MulanXletUSASingleFeature\x00\x0500000")
    assert "title.MulanXletUSASingleFeature" in bdcode._bdjo_started(str(tmp_path))
    assert "00000" not in bdcode._bdjo_started(str(tmp_path))
    parents = {"al": "nl", "iq": "al", "cg": "iq", "fs": "cg", "bk": "iq", "il": "bk"}
    page = lambda cls, name, made: (cls + ".class", name, [("new", made), ("call", made + ".<init>()V")])
    methods = [("title/MulanXletUSASingleFeature.class", "f(Lav;)Lnl;", [("new", "il"), ("call", "il.<init>()V"),
                                                                          ("new", "fs"), ("call", "fs.<init>()V")]),
               page("cg", "d()Lmq;", "fw"), page("cg", "h()Lmq;", "hr"), page("fs", "d()Lmq;", "kb"),
               page("bk", "d()Lmq;", "nq"), page("bk", "h()Lmq;", "fu"), page("cg", "x()Lmq;", "mt"),
               ("x.class", "a()V", [("call", "al.d()Lmq;"), ("call", "al.h()Lmq;"), ("call", "cg.x()Lmq;"),
                                    ("call", "al.z()Lmq;")])]
    got = bdcode._code_dispatch(methods, parents, {"title.MulanXletUSASingleFeature"}, {"fw", "hr", "kb", "mt"})
    assert [v for _k, v in got[-1][2]] == ["fs.d()Lmq;", "cg.h()Lmq;", "cg.x()Lmq;", "al.z()Lmq;"]
    assert bdcode._code_dispatch(methods, parents, set()) == methods
    # (its builder: each page by the getter its maker is given, its controller "ba" driving two)
    built = [("al.class", "a(Llh;Lfr;Lmq;I)Lfr;", [("new", "ba"), ("call", "ba.<init>(Llh;Lfr;Lmq;I)V")]),
             ("al.class", "b(Llh;Lfr;Lmq;I)Lfr;", [("new", "le"), ("call", "le.<init>(Llh;Lfr;Lmq;I)V")]),
             page("fs", "d()Lmq;", "kb"), page("fs", "e()Lmq;", "dn"), page("cg", "x()Lmq;", "mt"),
             ("x.class", "a()V", [("call", "fs.d()Lmq;"), ("int", -1), ("call", "al.a(Llh;Lfr;Lmq;I)Lfr;"),
                                  ("oput", "x.b"), ("oget", "x.b"), ("call", "fs.e()Lmq;"), ("int", 1),
                                  ("call", "al.b(Llh;Lfr;Lmq;I)Lfr;"), ("oput", "x.c"),
                                  ("call", "cg.x()Lmq;"), ("int", -1), ("call", "al.a(Llh;Lfr;Lmq;I)Lfr;"),
                                  ("oput", "x.L")])]
    assert bdcode._code_links(built, {"ba": "mt"}, {"kb", "dn", "mt"}) == ({"dn": ("kb", 1)}, ["kb", "mt"])
    lists = [("title.MulanXletUSASingleFeature", "e(Lav;)[I", {None: [250, 251]})]
    switch = [("ba.class", "a(I)V", [("case", 4), ("call", "title.MulanXletUSASingleFeature.e(Lav;)[I")])]
    assert bdcode._code_played_lists(switch, {}, {"ba": {"kb", "mt"}}, lists) == {
        ("kb", 4): {None: [250, 251]}, ("mt", 4): {None: [250, 251]}}
    # (its Storyboard page's switch: 301 its first button, its second opening a page -- the page's own, by the code)
    lone = [("bb.class", "a(I)V", [("case", 0), ("int", 301), ("call", "lh.z(I)V"), ("case", 1), ("call", "x.q()V")])]
    assert bdcode._code_switches(lone, {301}) == []
    assert bdcode._code_switches(lone, {301}, tied={"bb": "b"}) == [("bb", {0: 301}, {})]


def test_titles_a_reader_found_but_none_kept_are_logged_with_why(caplog):
    """Enchanted's saved menu copy (its playlists cut to 1-second pieces): streams_film found 14 titles and
    model_entries kept none -- every one shorter than a menu card -- with nothing in the log (the ROADMAP's "not
    covered", 2026-12-24). Now it says so at INFO (its files were there): each a card, or too few kept."""
    import logging
    from disc_detective import bdmodel
    model = {"film": None, "titles": [{"num": n, "kind": "extra", "words": "Scene %d" % n} for n in (1, 2, 3)]}
    with caplog.at_level(logging.DEBUG, logger="disc_detective"):
        assert bdmodel.model_entries(model, lambda num: [num], length=lambda num: 1) == ([], {})
        assert bdmodel.model_entries(dict(model, titles=model["titles"][:1]), lambda num: [num])[0] == []
        assert bdmodel.model_entries({"film": {"num": 9}, "titles": []}, lambda num: [num]) == ([], {})
    said = [(r.levelno, r.getMessage()) for r in caplog.records]
    assert said == [(logging.INFO, "the menu files' titles: nothing read -- every title found (3) shorter than a menu card (10 s)"),
                    (logging.INFO, "the menu files' titles: nothing read -- too few titles kept to read the menus by (1 found)")]


def test_a_reader_that_reads_nothing_says_why(tmp_path, monkeypatch, caplog):
    """A menu-file reader that reads nothing logs a short reason, never silence (the dev standards; 2026-12-24): a
    broken reader must not look like a disc with no menus. A disc simply not a reader's kind: DEBUG (most readers on
    most discs). Its own files there but not understood: INFO, kept in the log file -- a Warner TV disc listing
    episodes only under other discs' labels (Arrow's set: every disc lists them all); a reader whose files break off
    mid-read (files_read keeps going, saying which reader and why)."""
    import logging
    from disc_detective import bdsony, bdwarner
    log = "disc_detective"
    with caplog.at_level(logging.DEBUG, logger=log):
        assert bdmenus.files_read(str(tmp_path), "ARROW_S1_D1") == (0, None)
    said = {r.getMessage() for r in caplog.records}
    assert "its menu project file: nothing read -- no BDMV/JAR folder" in said
    assert all(r.levelno == logging.DEBUG for r in caplog.records)       # (no menu files: not a fault)
    # (a Warner TV disc whose episodes are all another disc's: something to look at)
    jar = tmp_path / "BDMV" / "JAR" / "04518"
    jar.mkdir(parents=True)
    (jar / "menu_base.prop").write_text("episode1.type=EpisodeButton\nepisode1.discName=ARROW_S1_D2\n"
                                        "episode1.playlistNumber=51\n")
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=log):
        assert bdwarner.wb_menu(str(tmp_path), "ARROW_S1_D1") is None
        assert bdwarner.wb_film(str(tmp_path)) == ([], {})
    got = [(r.levelno, r.getMessage()) for r in caplog.records]
    assert (logging.INFO, "Warner's menu files (TV): nothing read -- no episode button for the disc's label") in got
    assert (logging.DEBUG, "Warner's menu files: nothing read -- no main movie in states.prop and no button playing a clip") in got
    # (a film disc's menu_base.prop has no episode buttons: a film, DEBUG)
    (jar / "menu_base.prop").write_text("x.type=Button\n")
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=log):
        bdwarner.wb_menu(str(tmp_path), "HP6")
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.DEBUG, "Warner's menu files (TV): nothing read -- no episode buttons (a film disc)")]

    def broken(root):
        raise ValueError("unpack past the end")
    monkeypatch.setattr(bdmenus, "menu_project", broken)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=log):
        bdmenus.files_read(str(tmp_path))
    assert (logging.INFO, "its menu project file: nothing read -- its files broke off: ValueError('unpack past the end')"
            ) in [(r.levelno, r.getMessage()) for r in caplog.records]
    assert bdsony.READER == "its menu project file"


def _radius_methods(page_table=True):
    """A made-up radius menu's compiled code, Muppets' and Emma's shapes (2026-12-24): [(class entry, method,
    sequence)] as bdjclass.jar_methods(calls=True) gives them -- the page names' constants; a registry making the
    shown pages' classes (the main menu's parent never made); the main menu's handlers in the class it extends; an
    extras page opening the outtakes page and naming a page no class shows (a template's leftover); an outtakes page
    with handlers for two titles, its page table (words before ids, Sony's) listing a third; a resume pop-up opening
    the main menu; two sibling copies of the setup page, both made; and the disc's words table (ids then words,
    Universal's) naming titles of several pages."""
    get_open = lambda field: [("get", field), ("call", "ab.a(Ljava/lang/String;)V")]
    play = lambda ident: [("str", ident), ("call", "ab.a(Ljava/lang/String;Ljava/lang/Object;)V")]
    out = [
        ("bd.class", "<clinit>()V", [("str", "firstTierMenu"), ("put", "bd.dS"), ("str", "extrasMenu"), ("put", "bd.fK"),
                                     ("str", "outtakesMenu"), ("put", "bd.fF"), ("str", "resumeMenu"), ("put", "bd.fG"),
                                     ("str", "setupMenu"), ("put", "bd.fJ"), ("str", "extendedMenu"), ("put", "bd.fX")]),
        ("bd.class", "b()V", [("new", c) for c in ("bk", "bj", "bp", "bs", "c1", "c2")]),
        ("js.class", "firstTierMenu_onInit(Ljava/lang/Object;Ljava/lang/Object;)V", []),
        ("js.class", "tm_ExtrasButton_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", get_open("bd.fK")),
        ("js.class", "tm_SetupButton_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", get_open("bd.fJ")),
        ("bk.class", "firstTierMenu_onInit(Ljava/lang/Object;Ljava/lang/Object;)V", []),
        ("bj.class", "extrasMenu_onLoad(Ljava/lang/Object;Ljava/lang/Object;)V", []),
        ("bj.class", "SF_Previews_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", play("SF_Previews")),
        ("bj.class", "Outtakes_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", get_open("bd.fF")),
        ("bj.class", "extended_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", get_open("bd.fX")),
        ("bp.class", "outtakesMenu_onInit(Ljava/lang/Object;Ljava/lang/Object;)V", []),
        ("bp.class", "SF_Play_All_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", play("SF_Play_All")),
        ("bp.class", "SF_Total_Recoil_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", play("SF_Total_Recoil")),
        ("bs.class", "resumeMenu_onLoad(Ljava/lang/Object;Ljava/lang/Object;)V", []),
        ("bs.class", "yesButton_onOK(Ljava/lang/Object;Ljava/lang/Object;)V", get_open("bd.dS")),
        ("c1.class", "setupMenu_onInit(Ljava/lang/Object;Ljava/lang/Object;)V", []),
        ("c2.class", "setupMenu_onInit(Ljava/lang/Object;Ljava/lang/Object;)V", []),
        ("ce.class", "<clinit>()V", [("str", "SF_Play_All"), ("str", "Play All"), ("str", "SF_Total_Recoil"),
                                     ("str", "Total Recoil"), ("str", "SF_Previews"), ("str", "Previews"),
                                     ("str", "SF_Music_Video"), ("str", "Music Video")]),
    ]
    if page_table:
        out.append(("dp.class", "a()V", [("str", "Play All"), ("str", "SF_Play_All"), ("str", "Total Recoil"),
                                         ("str", "SF_Total_Recoil"), ("str", "Expectorating\nExtraterrestrials"),
                                         ("str", "SF_Expectorating")]))
        # (the extras page's table: its opener's words the same string as its name, before it -- Muppets' "Outtakes")
        out.append(("ci.class", "init()V", [("str", "Previews"), ("str", "text_305"), ("str", "SF_Previews"),
                                            ("str", "Outtakes"), ("str", "font2"), ("str", "text_308"), ("str", "Outtakes"),
                                            ("str", "Music Video"), ("str", "text_312"), ("str", "SF_Music_Video")]))
    return out


RADIUS_ENTRIES = [{"name": "FPL_MainFeature", "playlist": "00800.mpls"}, {"name": "SF_Play_All", "playlist": "00664.mpls"},
                  {"name": "SF_Total_Recoil", "playlist": "00737.mpls"}, {"name": "SF_Expectorating", "playlist": "00740.mpls"},
                  {"name": "SF_Previews", "playlist": "00763.mpls"}, {"name": "SF_Music_Video", "playlist": "00758.mpls"}]


def _radius_disc(tmp_path, page_table=True):
    """A disc folder whose BDMV/JAR/00000.jar holds _radius_methods' classes, built as class files (_class): the
    main menu's class bk extends js, the setup copies c1 and c2 a shared base."""
    import zipfile
    parents = {"bk": "js", "c1": "cb", "c2": "cb"}
    classes = {}
    for entry, name, seq in _radius_methods(page_table):
        classes.setdefault(entry[:-len(".class")], {})[name.split("(")[0]] = seq
    jar = tmp_path / "BDMV" / "JAR"
    jar.mkdir(parents=True)
    with zipfile.ZipFile(jar / "00000.jar", "w") as z:
        for cls, methods in classes.items():
            z.writestr(cls + ".class", _class(methods, cls, parents.get(cls, "java/lang/Object")))
    return str(tmp_path)


def test_a_radius_menus_tree_comes_from_its_button_handlers(tmp_path, monkeypatch):
    """The radius BD-J framework (Sony's Muppets from Space, Universal's Emma, Disney's Winter Soldier 4K; 2026-12-24)
    keeps its callbacks' names though the classes are scrambled: a page's class names its page (outtakesMenu_onInit,
    the name one of the code's constants), a button's handler is <button>_onOK, playing a title by its id or opening
    a page by its constant. Pinned: a page shown by a made class, the main menu's handlers in the class it extends;
    two made copies of one page (Winter Soldier's template families) and a page no class shows (Emma's Extended
    Scenes) open nothing; a page's order from its own list, not the disc's words table naming every title (which put
    Emma's extras on her deleted-scenes page), a title it lists with no handler played (Muppets' Expectorating); the
    root the framework's main menu, not the resume pop-up reaching it (Muppets' resumeMenu); words from the code's
    table (Sony's page tables fill the rest: test_a_radius_titles_carry_their_pages_heading_and_way)."""
    tree = bdradius.radius_tree(_radius_disc(tmp_path, page_table=False), RADIUS_ENTRIES)
    assert tree["root"] == "firstTierMenu"
    assert {p: [(b.split("/", 1)[1], tree["buttons"][b]["action"]) for b in page["buttons"]]
            for p, page in tree["pages"].items()} == {
        "firstTierMenu": [("tm_ExtrasButton", {"opens": "extrasMenu"})],
        "extrasMenu": [("SF_Previews", {"plays": 763, "chapter": None}), ("Outtakes", {"opens": "outtakesMenu"})],
        "outtakesMenu": [("SF_Play_All", {"plays": 664, "chapter": None}), ("SF_Total_Recoil", {"plays": 737, "chapter": None})],
        "resumeMenu": [("yesButton", {"opens": "firstTierMenu"})]}
    assert {b: btn["words"] for b, btn in tree["buttons"].items() if btn["words"]} == {
        "extrasMenu/SF_Previews": "Previews", "outtakesMenu/SF_Play_All": "Play All",
        "outtakesMenu/SF_Total_Recoil": "Total Recoil"}
    # (with its page table, the title it lists with no handler of its own is played: Muppets' Expectorating)
    tree = bdradius.radius_tree(_radius_disc(tmp_path / "t"), RADIUS_ENTRIES)
    assert [b.split("/", 1)[1] for b in tree["pages"]["outtakesMenu"]["buttons"]] == [
        "SF_Play_All", "SF_Total_Recoil", "SF_Expectorating"]


def test_a_radius_disc_without_page_tables_takes_its_words_from_the_handlers_tree(tmp_path, monkeypatch):
    """Emma's code (2026-12-24) has no page tables of Sony's kind, so bdsony.menu_texts found none and named nothing:
    its words come off the button handlers' tree (bdradius), from the code's own words table, ids then words."""
    root = _radius_disc(tmp_path, page_table=False)
    assert bdsony.menu_texts(root, RADIUS_ENTRIES) == {"00763.mpls": "Previews", "00664.mpls": "Play All",
                                                       "00737.mpls": "Total Recoil"}


def test_a_radius_titles_carry_their_pages_heading_and_way(tmp_path, monkeypatch):
    """Muppets from Space (2026-12-24): its outtakes are on a page the extras page's "Outtakes" button opens, as the
    button handlers' tree (bdradius) shows; project_film hands each title its page's heading and way ("under":
    "Outtakes", "trail": ["Outtakes"]) to project_labels, as every reader's titles are. The opener's words come from
    Sony's page table, where its name follows the same string (its words, each state's, then the button's name):
    only its last place is the name -- taken at every place, the extras' Previews would lose its words to it. A
    title whose page's opener has no words (the main menu's tm_ExtrasButton) carries none. Words: the page tables'
    first, the code's own table after (Music Video)."""
    root = _radius_disc(tmp_path)
    entries, texts = bdsony.project_film(root, RADIUS_ENTRIES)
    by = {e["name"]: e for e in entries}
    assert [(n, by[n].get("under"), by[n].get("trail")) for n in ("SF_Play_All", "SF_Expectorating", "SF_Previews")] == [
        ("SF_Play_All", "Outtakes", ["Outtakes"]), ("SF_Expectorating", "Outtakes", ["Outtakes"]),
        ("SF_Previews", None, None)]
    assert texts == {"00664.mpls": "Play All", "00737.mpls": "Total Recoil", "00740.mpls": "Expectorating Extraterrestrials",
                     "00763.mpls": "Previews", "00758.mpls": "Music Video"}
    assert bdsony.project_film(root, []) == ([], {})



# ---- BD-Jive (Shrek Forever After's layout: a scrambled scene class, page classes, a playlist database) ----

class _Serialized:
    """Java's serialization format written by hand, as ObjectOutputStream writes it (handles counted the same way):
    objects of classes with int and String fields, arrays of them, class descriptions written once then referred
    back to -- the shapes a Blu-print project's playlist database has."""
    def __init__(self):
        self.out, self.n, self.strings, self.descs = bytearray(b"\xac\xed\x00\x05"), 0, {}, {}

    def handle(self):
        self.n += 1
        return 0x7E0000 + self.n - 1

    def utf(self, s):
        self.out += struct.pack(">H", len(s.encode())) + s.encode()

    def string(self, s):
        if s in self.strings:
            self.out += b"\x71" + struct.pack(">I", self.strings[s])
            return
        self.out += b"\x74"
        self.utf(s)
        self.strings[s] = self.handle()

    def desc(self, name, fields):
        """fields: [(type char, name, its class's name for "L" / "[")]."""
        if name in self.descs:
            self.out += b"\x71" + struct.pack(">I", self.descs[name])
            return
        self.out += b"\x72"
        self.utf(name)
        self.out += b"\x00" * 8
        self.descs[name] = self.handle()
        self.out += b"\x02" + struct.pack(">H", len(fields))
        for kind, fname, cls in fields:
            self.out += kind.encode()
            self.utf(fname)
            if cls:
                self.string(cls)
        self.out += b"\x78\x70"

    def obj(self, name, fields, values):
        self.out += b"\x73"
        self.desc(name, fields)
        self.handle()
        for (kind, _f, _c), v in zip(fields, values):     # (ints before objects, as the reader takes them)
            if kind == "I":
                self.out += struct.pack(">i", v)
        for (kind, _f, _c), v in zip(fields, values):
            if kind != "I":
                v()

    def array(self, name, items):
        self.out += b"\x75"
        self.desc(name, [])
        self.handle()
        self.out += struct.pack(">i", len(items))
        for item in items:
            item()


def _jive_database(rows):
    """A Blu-print project (Shrek's 00000/BlurayDataBase.dat, made up): one disc listing rows, (playlist, type,
    name) each, as serialized PlayList objects."""
    w = _Serialized()
    playlist = [("I", "playListId", None), ("L", "playListContent_Type", "Ljava/lang/String;"),
                ("L", "playlistName", "Ljava/lang/String;")]
    plays = [lambda r=r: w.obj("x.PlayList", playlist, [r[0], lambda: w.string(r[1]), lambda: w.string(r[2])])
             for r in rows]
    disc = lambda: w.obj("x.Disc", [("[", "playList", "[Lx/PlayList;")],
                         [lambda: w.array("[Lx.PlayList;", plays)])
    w.obj("x.BlurayProject", [("L", "blurayProjectName", "Ljava/lang/String;"), ("[", "disc", "[Lx/Disc;")],
          [lambda: w.string("Made_Up_BD"), lambda: w.array("[Lx.Disc;", [disc])])
    return bytes(w.out)


def test_a_serialized_java_object_is_read_as_plain_data():
    """A Blu-print project's playlist database (Shrek Forever After's BlurayDataBase.dat, 2026-12-28) read without
    Java: objects as dicts of their fields, arrays as lists, a class description or string written once and referred
    back to after (every PlayList after the first); bytes that aren't a serialized stream None; one breaking off an
    error, never a made-up object."""
    import pytest
    from disc_detective import jserial
    data = _jive_database([(61, "CAT_FEATURE", "09_Movie"), (222, "CAT_BONUS_FEATURE", "DS_FairyTale")])
    got = jserial.read(data)
    assert got["blurayProjectName"] == "Made_Up_BD"
    rows = got["disc"][0]["playList"]
    assert [(r["playListId"], r["playListContent_Type"], r["playlistName"]) for r in rows] == [
        (61, "CAT_FEATURE", "09_Movie"), (222, "CAT_BONUS_FEATURE", "DS_FairyTale")]
    assert rows[1]["_class"] == "x.PlayList"
    assert jserial.read(b"PK\x03\x04 a zip") is None
    with pytest.raises((ValueError, struct.error, IndexError)):
        jserial.read(data[:len(data) // 2])


JIVE_KEY = 0x2A


def _scrambled(s):
    return "".join(chr(ord(c) ^ JIVE_KEY) for c in s)


def _jive_disc(tmp_path, database=True):
    """A made-up BD-Jive disc in Shrek Forever After's shapes (2026-12-28): a scene class, its strings scrambled,
    listing two sheets, boxing each picture's two states (unlit first) and building the pages -- the main menu (its
    Extras button), its pop-up after it (opening the main menu), Extras (Special Features opening a page; Shrek's
    Yule Log, its one name played on the event one case starts; Previews starting another), Special Features
    (Spotlight; Deleted Scenes opening a page), Deleted Scenes (Play All and two scenes) and a previews page no
    button opens (the engine's events do: its poster button plays a trailer); page classes whose
    switch case opens a page and whose play method reads a list of names another class sets up; the playlist
    database naming each playlist and its type (the film, extras, a trailer, the menu loop, a dub card); the
    playlists. Returns (root, read): read gives each picture's words by its colour on the sheet."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    single = {61: 5000, 119: 800, 123: 1800, 222: 120, 223: 90, 80: 150, 66: 600, 55: 12}
    for n, secs in single.items():
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    (pl / "00225.mpls").write_bytes(_mpls([("%05d" % n, 0, single[n] * T) for n in (222, 223)], 1))
    said = {"iMM_EXTRAS_": "EXTRAS", "iEX_SF_": "Special Features", "iEX_YULE_": "Shrek's Yule Log",
            "iEX_PRE_": "Previews", "iSF_SPOT_": "Spotlight On Shrek", "iSF_DS_": "Deleted Scenes",
            "iDS_ALL_": "Play All", "iDS_ONE_": "Fairy-tale Creatures Attack", "iDS_TWO_": "Gingy Attack (Test)",
            "iMM_SELECTOR": "", "iPRE_POSTER_": "", "iPOP_HOME_": "Main Menu"}
    sheet = Image.new("RGBA", (100, 20 * len(said) * 2), (0, 0, 0, 0))
    colour, pictures = {}, []
    for k, name in enumerate(list(said) * 2):           # (each picture's unlit state, then its lit one)
        grey = 10 + 12 * k
        sheet.paste((grey, grey, grey, 255), (0, 20 * k, 100, 20 * k + 20))
        colour[grey] = said[name] if k < len(said) else "LIT, NOT READ"
    folder = tmp_path / "BDMV" / "JAR" / "00001" / "res" / "ENG"
    folder.mkdir(parents=True)
    sheet.save(folder / "Sheet_ENG.png")
    for k, name in enumerate(said):
        box = lambda at: [("new", "com/t/d"), ("int", 0), ("int", 0), ("int", 20 * at), ("int", 100), ("int", 20),
                          ("call", "com/t/d.<init>(IIIII)V")]
        pictures += box(k) + box(k + len(said)) + [("str", _scrambled(name))]
    page = lambda t, cls, buttons, under=(): (
        [("str", _scrambled(t)), ("str", cls)] +
        [op for i, b in enumerate(buttons) for op in (("str", _scrambled("rItem_%d" % (i + 1))), ("str", _scrambled(b)))] +
        [op for u in under for op in (("str", _scrambled("n" + u[1:])), ("str", _scrambled(u)))])
    pages = (page("tMain", "scripts.TMain", [], ["tMainMenu", "tPopup"]) +
             page("tMainMenu", "scripts.mm.TMainMenu", ["iMM_EXTRAS_"], ["tExtras"]) +
             [("str", _scrambled("rCursor")), ("str", _scrambled("iMM_SELECTOR"))] +
             page("tExtras", "scripts.TExtras", ["iEX_SF_", "iEX_YULE_", "iEX_PRE_"], ["tExtrasSF"]) +
             page("tExtrasSF", "scripts.TExtrasSF", ["iSF_SPOT_", "iSF_DS_"], ["tExtrasDS"]) +
             page("tExtrasDS", "scripts.TExtrasDS", ["iDS_ALL_", "iDS_ONE_", "iDS_TWO_"]) +
             page("tPopup", "scripts.TPopup", ["iPOP_HOME_"]) +
             page("tPreviews", "scripts.TPreviews", ["iPRE_POSTER_"]))
    sheets = [("int", 0), ("str", _scrambled("ENG/Sheet_ENG.png")), ("int", 1), ("str", _scrambled("res/ENG/")),
              ("int", 2), ("str", _scrambled("Other_ENG.png"))]
    opens = lambda cls: ("call", "scripts/%s.h()Lscripts/%s;" % (cls, cls))
    equals = ("call", "java/lang/String.equals(Ljava/lang/Object;)Z")
    names = lambda field, ns: [("int", len(ns))] + [op for i, n in enumerate(ns) for op in (("int", i), ("str", n))] + \
        [("put", "scripts/common/Consts." + field)]
    classes = {
        "a/a.class": _class({"b": pictures, "c": pages, "a": sheets}, "a/a"),
        "scripts/TMain.class": _class({"x": []}, "scripts/TMain"),
        "scripts/TPopup.class": _class({"b": [("switch", 1), ("case", 0), opens("mm/TMainMenu")]}, "scripts/TPopup"),
        "scripts/mm/TMainMenu.class": _class({"b": [("switch", 1), ("case", 0), opens("TExtras")]}, "scripts/mm/TMainMenu"),
        # (Extras: a page, the Yule Log by its one name on the event case 1 starts, Previews on another event)
        "scripts/TExtras.class": _class({
            "a": [("str", "TIMER_ID_HIDE_GRAPHICS"), equals, ("str", "TIMER_ID_START_PLAYLIST"), ("call", "g.t(I)V"),
                  ("str", "TIMER_ID_START_PLAYLIST"), equals, ("str", "00086"), ("call", "g.c(I)V"),
                  ("str", "Shreks_Yule_Log"), ("call", "g.a(I)V")],
            "b": [("switch", 3), ("case", 0), opens("TExtrasSF"), ("case", 1), ("str", "TIMER_ID_START_PLAYLIST"),
                  ("case", 2), ("str", "TIMER_ID_HIDE_GRAPHICS")]}, "scripts/TExtras"),
        "scripts/TExtrasSF.class": _class({
            "a": [("str", "TIMER_ID_START_PLAYLIST"), equals, ("get", "scripts/common/Consts.u"), ("call", "g.a(I)V")],
            "b": [("switch", 2), ("case", 0), ("str", "TIMER_ID_START_PLAYLIST"), ("case", 1), opens("TExtrasDS")]},
            "scripts/TExtrasSF"),
        "scripts/TExtrasDS.class": _class({"a": [("get", "scripts/common/Consts.v")]}, "scripts/TExtrasDS"),
        "scripts/TPreviews.class": _class({"a": [("get", "scripts/common/Consts.w")]}, "scripts/TPreviews"),
        "scripts/common/Consts.class": _class({"<clinit>": names("u", ["Bonus_SpotLight", ""]) +
                                                names("v", ["DS_PlayAll", "DS_FairyTale", "DS_Gingy"]) +
                                                names("w", ["TL_Other"])}, "scripts/common/Consts"),
    }
    with zipfile.ZipFile(tmp_path / "BDMV" / "JAR" / "00000.jar", "w") as z:
        for entry, data in classes.items():
            z.writestr(entry, data)
        if database:
            z.writestr("00000/BlurayDataBase.dat", _jive_database([
                (61, "CAT_FEATURE", "09_Movie"), (119, "CAT_BONUS_FEATURE", "Bonus_SpotLight"),
                (123, "CAT_BONUS_FEATURE", "Shreks_Yule_Log"),
                (225, "CAT_BONUS_FEATURE", "DS_PlayAll"), (222, "CAT_BONUS_FEATURE", "DS_FairyTale"),
                (223, "CAT_BONUS_FEATURE", "DS_Gingy"), (80, "CAT_BONUS_FEATURE", "TL_Other"),
                (66, "CAT_MAIN_MENU_LOOP", "Main_Menu"), (55, "CAT_DUB_CARD", "DUB_CARDS_FRA")]))

    def read(picture):
        grey = picture.convert("L").getpixel((picture.width // 2, picture.height // 2))
        return colour.get(grey, "")
    return str(tmp_path), read


def test_a_bd_jive_menu_is_read_from_its_scene_and_playlist_database(tmp_path):
    """Shrek Forever After (2026-12-28): its menu in BD-Jive's files, no Java run. The scene class (strings scrambled,
    its key found by the sheets' names) gives each page's buttons and pictures; a page's switch case opens a page; its
    play method's list names what each button plays, in the playlist database, or its one name is played by the one
    case starting the event it's played on (Shrek's Yule Log; Previews, starting another, plays nothing named). The film the database's feature; each
    title a button plays named by its button (the unlit picture read) with its way there; the menu loop and the dub
    card the menu's own; the main menu the scene's first page with buttons, never its pop-up (which reaches more,
    through it: Shrek's tPopup); a page no way from the main menu reaches (Shrek's previews, opened by the engine's events)
    left to the scan. Without reading pictures, the same titles by their database names. Before: no reader fitted,
    its 74-second deleted scene junk."""
    from disc_detective import bdjive
    root, read = _jive_disc(tmp_path)
    entries, texts = bdjive.jive_film(root, read=read)
    by = {e["playlist"]: e for e in entries}
    assert by["00061.mpls"]["name"] == "FPL_MainFeature"
    assert [by[p]["name"] for p in ("00119.mpls", "00225.mpls", "00222.mpls", "00223.mpls")] == [
        "SF_Bonus_SpotLight", "SF_DS_PlayAll", "SF_DS_FairyTale", "SF_DS_Gingy"]
    assert texts["00119.mpls"] == "Spotlight On Shrek" and texts["00123.mpls"] == "Shrek's Yule Log"
    assert texts["00222.mpls"] == "Fairy-tale Creatures Attack" and texts["00223.mpls"] == "Gingy Attack (Test)"
    assert by["00222.mpls"]["trail"] == ["EXTRAS", "Special Features", "Deleted Scenes"]
    assert by["00123.mpls"]["trail"] == ["EXTRAS"]
    assert (by["00066.mpls"]["machinery"], by["00055.mpls"]["machinery"]) == ("menu", "card")
    assert "00080.mpls" not in by
    plain, plain_texts = bdjive.jive_film(root)
    assert {e["playlist"] for e in plain} == set(by) and not plain_texts
    from disc_detective import bdjclass
    jar = os.path.join(root, "BDMV", "JAR", "00000.jar")
    methods = bdjclass.jar_methods(jar, calls=True)
    assert bdjive.jive_tree(root, bdjive.scene(methods), methods, bdjive.database(jar))["root"] == "tMainMenu"


def test_a_bd_jive_disc_without_a_playlist_database_isnt_read(tmp_path, caplog):
    """Megamind's BD-Jive layout has no playlist database (2026-12-08): not this reader's, said why, nothing named."""
    import logging
    from disc_detective import bdjive
    root, _read = _jive_disc(tmp_path, database=False)
    with caplog.at_level(logging.DEBUG, logger="disc_detective"):
        assert bdjive.jive_film(root) == ([], {})
    assert any("no playlist database" in r.getMessage() for r in caplog.records)



def _assembled(methods, this):
    """A class file of the given methods ({name + type: [op]}), assembled: ("int", n) sipush, ("str", s) ldc_w,
    ("get", "cls.f") getstatic, ("call" / "static" / "special", "cls.m(type)") invokevirtual / -static / -special,
    ("new", cls), ("dup",), ("aload" / "iload" / "istore", n), ("iadd",), ("if_icmpne" / "ifeq" / "goto", label),
    ("label", name), ending in return -- for bdjpaths, which follows a method's branches."""
    pool, at = [], {}

    def const(key, raw):
        if key not in at:
            pool.append(raw)
            at[key] = len(pool)
        return at[key]
    utf8 = lambda s: const(("u", s), b"\x01" + struct.pack(">H", len(s.encode())) + s.encode())
    klass = lambda c: const(("c", c), b"\x07" + struct.pack(">H", utf8(c)))

    def ref(v, method=True):
        cls, name = v.split("(")[0].rsplit(".", 1) if method else v.rsplit(".", 1)
        kind = utf8(v[len(v.split("(")[0]):] if method else "Lhd;")
        nt = const(("nt", name, kind), b"\x0c" + struct.pack(">HH", utf8(name), kind))
        return const(("r", v), (b"\x0a" if method else b"\x09") + struct.pack(">HH", klass(cls), nt))
    sizes = {"int": 3, "str": 3, "get": 3, "call": 3, "static": 3, "special": 3, "new": 3, "dup": 1, "aload": 2,
             "iload": 2, "istore": 2, "iadd": 1, "if_icmpne": 3, "ifeq": 3, "goto": 3, "label": 0}
    jump = lambda op: lambda v, pc, where: op + struct.pack(">h", where[v] - pc)
    encode = {"int": lambda v, pc, where: b"\x11" + struct.pack(">h", v),
              "str": lambda v, pc, where: b"\x13" + struct.pack(
                  ">H", const(("s", v), b"\x08" + struct.pack(">H", utf8(v)))),
              "get": lambda v, pc, where: b"\xb2" + struct.pack(">H", ref(v, method=False)),
              "call": lambda v, pc, where: b"\xb6" + struct.pack(">H", ref(v)),
              "static": lambda v, pc, where: b"\xb8" + struct.pack(">H", ref(v)),
              "special": lambda v, pc, where: b"\xb7" + struct.pack(">H", ref(v)),
              "new": lambda v, pc, where: b"\xbb" + struct.pack(">H", klass(v)),
              "dup": lambda v, pc, where: b"\x59", "iadd": lambda v, pc, where: b"\x60",
              "label": lambda v, pc, where: b"",
              "aload": lambda v, pc, where: b"\x19" + bytes([v]), "iload": lambda v, pc, where: b"\x15" + bytes([v]),
              "istore": lambda v, pc, where: b"\x36" + bytes([v]),
              "if_icmpne": jump(b"\xa0"), "ifeq": jump(b"\x99"), "goto": jump(b"\xa7")}
    built = []
    for name, ops in methods.items():
        where, pc = {}, 0
        for op in ops:
            if op[0] == "label":
                where[op[1]] = pc
            pc += sizes[op[0]]
        code, pc = b"", 0
        for op in ops:
            code += encode[op[0]](op[1] if len(op) > 1 else None, pc, where)
            pc += sizes[op[0]]
        code += b"\xb1"
        attr = struct.pack(">HHI", 9, 9, len(code)) + code + struct.pack(">HH", 0, 0)
        mname, mdesc = name[:name.index("(")], name[name.index("("):]
        built.append(struct.pack(">HHHH", 9, utf8(mname), utf8(mdesc), 1) + struct.pack(">HI", utf8("Code"), len(attr))
                     + attr)
    this_at = klass(this)
    return (b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 49, len(pool) + 1) + b"".join(pool)
            + struct.pack(">HHHH", 0x21, this_at, 0, 0) + struct.pack(">HH", 0, len(built)) + b"".join(built)
            + struct.pack(">H", 0))


LIT = "x.y.M()I"                                     # (the lit slot's number, as Megamind's layers ask it)
REGISTER = "x.d.a(Ljava/lang/String;I)V"
SEND = "x.e.a(Lx/aj;ILjava/lang/String;)V"
HAND_ON = "x.e.a(Lx/aj;I)V"


def _lit(*then):
    """A layer method's start in Megamind's shape: the lit slot's number kept (local 1), its graphic "gbtn" + it."""
    return [("get", "x.v.V"), ("call", LIT), ("istore", 1), ("get", "x.v.V"), ("new", "java/lang/StringBuffer"),
            ("dup",), ("str", "gbtn"), ("special", "java/lang/StringBuffer.<init>(Ljava/lang/String;)V"), ("iload", 1),
            ("call", "java/lang/StringBuffer.append(I)Ljava/lang/StringBuffer;"),
            ("call", "java/lang/StringBuffer.toString()Ljava/lang/String;"),
            ("call", "x.y.e(Ljava/lang/String;)Lx/ab;"), *then]


def _opens(nested):
    """A nested page opened, its way from the scene's top: lNested, nMM, ..., nested; then a(OPEN, 0)."""
    return [("get", "x.v.V"), ("str", "lNested"), ("call", "x.ae.e(Ljava/lang/String;)Lx/y;"), ("str", nested),
            ("call", "x.y.f(Ljava/lang/String;)Lx/w;"), ("call", "x.w.m()Lx/ae;"), ("int", 1), ("int", 0),
            ("call", "x.ae.a(II)V")]


def _plays_bonus(base):
    """The register "Bonus" set to base + the lit slot, then the event "PlayBonus" sent (Megamind's Previews)."""
    return [("str", "Bonus"), ("iload", 1), ("int", base), ("iadd",), ("static", REGISTER),
            ("get", "x.v.ac"), ("aload", 0), ("int", 5), ("str", "PlayBonus"), ("call", SEND)]


def _if_slot(k, then, label):
    return [("iload", 1), ("int", k), ("if_icmpne", label), *then, ("label", label)]


def test_a_methods_paths_follow_the_branches_its_known_values_take():
    """bdjpaths (Megamind, 2026-12-29): a layer's code checks which slot is lit -- "if slot == 2: Bonus = 100,
    PlayBonus" -- where bdjclass's sequence (no branches, no sums) ran every slot's actions together. With the lit
    slot's number known, only its branch is followed and its sum worked out; not known, both ways; two known
    strings compared (String.equals) decide; "gbtn" + an unknown number is a Joined, its last piece the call
    answering it."""
    from disc_detective import bdjpaths
    code, pool = bdjpaths.method_codes(_assembled({"e()V": _lit(
        *_if_slot(2, [("str", "Bonus"), ("int", 100), ("static", REGISTER)], "other"),
        *_plays_bonus(170))}, "L"))["e()V"]
    sets = lambda path: [args for ref, _on, args in path if ref.endswith(REGISTER[REGISTER.index("("):])]
    assert [sets(p) for p in bdjpaths.walk(code, pool, known={LIT: 2})] == [[["Bonus", 100], ["Bonus", 172]]]
    assert [sets(p) for p in bdjpaths.walk(code, pool, known={LIT: 0})] == [[["Bonus", 170]]]
    paths = bdjpaths.walk(code, pool)
    assert len(paths) == 2
    joined = next(a for p in paths for _r, _o, args in p for a in args if isinstance(a, bdjpaths.Joined))
    assert joined.parts[0] == "gbtn" and joined.parts[1].ref == LIT
    handler, hpool = bdjpaths.method_codes(_assembled({"a(Ljava/lang/String;)V": [
        ("aload", 1), ("str", "PlayBonus"), ("call", "java/lang/String.equals(Ljava/lang/Object;)Z"),
        ("ifeq", "end"), ("static", "x.a.play()V"), ("label", "end")]}, "H"))["a(Ljava/lang/String;)V"]
    played = lambda event: [[r for r, _o, _a in p] for p in bdjpaths.walk(handler, hpool, params={1: event})]
    assert played("PlayBonus") == [["x.a.play()V"]] and played("WOD") == [[]]


def _layers_disc(tmp_path):
    """A made-up layered BD-Jive disc in Megamind's shapes (2026-12-29): a scene class, its strings scrambled,
    listing two sheets and building the pages -- the main menu (Play: an event sent with no number set; Extras: its
    layer's code opens Extras when slot 1 is lit), Extras (The Button of Doom: Bonus = 100, PlayBonus; Previews handed on to its after-press
    method, which opens Previews) and Previews (two trailers: Bonus = 170 + the slot); the event handler playing
    "00" + Bonus on PlayBonus; each sheet's index beside it; the playlists. Returns (root, read): read gives each
    picture's words by its colour on the sheet."""
    import zipfile
    from PIL import Image
    from tests.fixtures import _mpls
    T = 45000
    pl = tmp_path / "BDMV" / "PLAYLIST"
    pl.mkdir(parents=True)
    for n, secs in {0: 5700, 100: 950, 170: 63, 171: 128, 50: 12}.items():
        (pl / ("%05d.mpls" % n)).write_bytes(_mpls([("%05d" % n, 0, secs * T)], 1))
    said = {"MM": {"PLAY": "PLAY", "EXTRAS": "EXTRAS"},
            "EX": {"EX_DOOM": "Megamind: The Button of Doom", "EX_PRE": "Previews", "PRE_KFP2": "Kung Fu Panda 2",
                   "PRE_RANGO": "Rango"}}
    colour = {}
    for k, (folder, pictures) in enumerate(said.items()):
        where = tmp_path / "BDMV" / "JAR" / "00500" / "images" / "ENG" / folder
        where.mkdir(parents=True)
        sheet = Image.new("RGBA", (100, 40 * len(pictures)), (0, 0, 0, 0))
        index = []
        for i, (name, words) in enumerate(pictures.items()):
            grey, lit = 20 + 40 * k + 8 * i, 200
            sheet.paste((grey, grey, grey, 255), (0, 40 * i, 100, 40 * i + 20))
            sheet.paste((lit, lit, lit, 255), (0, 40 * i + 20, 100, 40 * i + 40))
            colour[grey] = words
            index += ["%s$1,0,%d,100,20" % (name, 40 * i + 20), "%s$0,0,%d,100,20" % (name, 40 * i)]
        sheet.save(where / ("%s.png" % folder))
        (where / ("%s.txt" % folder)).write_text("\n".join(index) + "\n", encoding="utf-8")
    s = lambda v: ("str", _scrambled(v))
    layer = lambda name, cls, slots: [s(name), ("str", cls)] + [
        op for k, pic in slots.items() for op in (s("gbtn%d" % k), s("i" + pic))]
    scene = ([("int", 0), s("images/ENG/MM/MM.png"), ("int", 1), s("images/ENG/EX/EX.png")] +
             [s("tMM"), ("str", "scripts.TIMELINE_tMM")] + layer("lMM", "scripts.LAYER_tMM_lMM", {0: "PLAY", 1: "EXTRAS"}) +
             [s("nEX"), s("tEX")] +
             [s("tEX"), ("str", "scripts.TIMELINE_tEX")] + layer("lEX", "scripts.LAYER_tEX_lEX", {0: "EX_DOOM", 1: "EX_PRE"}) +
             [s("nEX_PRE"), s("tEX_PRE")] +
             [s("tEX_PRE"), ("str", "scripts.TIMELINE_tEX_PRE")] +
             layer("lEX_PRE", "scripts.LAYER_tEX_PRE_lEX_PRE", {0: "PRE_KFP2", 1: "PRE_RANGO"}))
    hand_on = [("get", "x.v.ac"), ("aload", 0), ("int", 5), ("call", HAND_ON)]
    builder = "java/lang/StringBuffer"
    classes = {
        "b/a.class": _assembled({"g()V": scene}, "b/a"),
        "scripts/LAYER_tMM_lMM.class": _assembled({"e()V": _lit(*_if_slot(0, [  # (Play: an event, no number set)
            ("get", "x.v.ac"), ("aload", 0), ("int", 5), ("str", "PlayBonus"), ("call", SEND)], "on"), *hand_on), "j()V": [
            ("get", "x.v.V"), ("call", LIT), ("istore", 1), *_if_slot(1, _opens("nEX"), "end")]}, "scripts/LAYER_tMM_lMM"),
        "scripts/LAYER_tEX_lEX.class": _assembled({"e()V": _lit(
            ("iload", 1), ("int", 0), ("if_icmpne", "on"), ("str", "Bonus"), ("int", 100), ("static", REGISTER),
            ("get", "x.v.ac"), ("aload", 0), ("int", 5), ("str", "PlayBonus"), ("call", SEND), ("goto", "end"),
            ("label", "on"), *hand_on, ("label", "end")),
            "j()V": [("get", "x.v.V"), ("call", LIT), ("istore", 1), *_if_slot(1, _opens("nEX_PRE"), "end")]},
            "scripts/LAYER_tEX_lEX"),
        "scripts/LAYER_tEX_PRE_lEX_PRE.class": _assembled({"e()V": _lit(*_plays_bonus(170))},
                                                         "scripts/LAYER_tEX_PRE_lEX_PRE"),
        "scripts/TIMELINE_tMM.class": _assembled({"a()V": []}, "scripts/TIMELINE_tMM"),
        "scripts/TIMELINE_tEX.class": _assembled({"a()V": []}, "scripts/TIMELINE_tEX"),
        "scripts/TIMELINE_tEX_PRE.class": _assembled({"a()V": []}, "scripts/TIMELINE_tEX_PRE"),
        # (the event handler: PlayBonus plays "00" + Bonus)
        "scripts/Jive_Listener.class": _assembled({"a(Ljava/lang/String;)V": [
            ("aload", 1), ("str", "PlayBonus"), ("call", "java/lang/String.equals(Ljava/lang/Object;)Z"),
            ("ifeq", "end"), ("new", builder), ("dup",), ("str", "00"),
            ("special", builder + ".<init>(Ljava/lang/String;)V"), ("str", "Bonus"),
            ("static", "x.d.b(Ljava/lang/String;)I"), ("call", builder + ".append(I)Ljava/lang/StringBuffer;"),
            ("call", builder + ".toString()Ljava/lang/String;"), ("static", "x.a.a(Ljava/lang/String;)V"),
            ("label", "end")]}, "scripts/Jive_Listener"),
    }
    with zipfile.ZipFile(tmp_path / "BDMV" / "JAR" / "00000.jar", "w") as z:
        for entry, data in classes.items():
            z.writestr(entry, data)

    def read(picture):
        grey = picture.convert("L").getpixel((picture.width // 2, picture.height // 2))
        return colour.get(grey, "")
    return str(tmp_path), read


def test_a_layered_bd_jive_menu_is_read_from_its_layers_scripts(tmp_path):
    """Megamind (2026-12-29): BD-Jive with no playlist database -- its buttons are a layer's graphic slots, one
    script per layer acting on the lit one. Each slot's action from its layer's code, walked for that slot only
    (bdjpaths): a nested page opened (Extras, Previews: by the after-press method the press hands on to), a playlist
    played by the event sent after a number register was set, "00" + it as the event handler builds it (The Button
    of Doom 100, Previews 170 + the slot; the same event with no number set plays nothing named). Each title named by its slot's picture (cut off its sheet by the index
    beside it, the unlit state, read) with its way there; without reading, by the picture's name. Before: no reader
    fitted, Megamind's 62-second Mega Rap and 97-second deleted scene junk."""
    from disc_detective import bdjivelayers
    root, read = _layers_disc(tmp_path)
    entries, texts = bdjivelayers.layers_film(root, read=read)
    by = {e["playlist"]: e for e in entries}
    assert set(by) == {"00100.mpls", "00170.mpls", "00171.mpls"}
    assert texts == {"00100.mpls": "Megamind: The Button of Doom", "00170.mpls": "Kung Fu Panda 2",
                     "00171.mpls": "Rango"}
    assert by["00100.mpls"]["trail"] == ["EXTRAS"] and by["00171.mpls"]["trail"] == ["EXTRAS", "Previews"]
    plain, plain_texts = bdjivelayers.layers_film(root)
    assert {e["playlist"]: e["name"] for e in plain} == {
        "00100.mpls": "EX_DOOM", "00170.mpls": "PRE_KFP2", "00171.mpls": "PRE_RANGO"} and not plain_texts
    assert bdmenus.files_read(root) == (3, bdjivelayers.READER)
    from disc_detective import bdjclass
    jar = os.path.join(root, "BDMV", "JAR", "00000.jar")
    codes = bdjivelayers._jar_codes(jar)
    tree = bdjivelayers.layers_tree(root, bdjivelayers.scene(bdjclass.jar_methods(jar, calls=True)),
                                    lambda cls: codes.get(cls, {}), lambda event: [])
    assert tree["root"] == "tMM"


def test_a_bd_jive_scene_without_layer_slots_isnt_read_as_layers(tmp_path, caplog):
    """Shrek Forever After's BD-Jive scene (2026-12-28) lists buttons, not layer slots: not this reader's, said why
    (its own reader, bdjive, names its titles); a disc with no .jar the same."""
    import logging
    from disc_detective import bdjivelayers
    root, _read = _jive_disc(tmp_path / "shrek")
    with caplog.at_level(logging.DEBUG, logger="disc_detective"):
        assert bdjivelayers.layers_film(root) == ([], {})
        assert bdjivelayers.layers_film(str(tmp_path / "none")) == ([], {})
    assert any("no scene class building layers with slots" in r.getMessage() for r in caplog.records)

def test_a_film_and_the_menus_own_alone_are_kept():
    """The Dark Knight 4K's onQ table (2026-12-28) names its film and the menu's own -- logos, warnings, cards, menu
    loops -- and no extras (the disc has none). model_entries dropped everything with no title beside the film, so its
    341-second "WRN_Europe", 36 warning cards, stayed an extra. A film with the menu's own is kept; a film alone still
    isn't (test_titles_a_reader_found_but_none_kept_are_logged_with_why)."""
    from disc_detective import bdmodel
    entries, texts = bdmodel.model_entries({"film": {"num": 33}, "titles": [], "machinery": [(9, "warning"), (0, "logo")]},
                                           lambda num: [num])
    assert [(e["playlist"], e["name"], e.get("machinery")) for e in entries] == [
        ("00033.mpls", "FPL_MainFeature", None), ("00009.mpls", "TMPL_00009", "warning"), ("00000.mpls", "TMPL_00000", "logo")]
    assert texts == {}


ONQ_TABLE = """<?xml version="1.0"?>
<playlist-metadata>
\t<disc name="UHD-1_Film" id="1" />
\t<playlist name="Logo" id="00000" duration_ms="15557" />
\t<playlist name="Menu_Intro" id="00002" duration_ms="82916" />
\t<playlist name="WRN_Europe" id="00009" duration_ms="341341" />
\t<playlist name="NONE_4K_Environment" id="00024" duration_ms="6006" />
\t<playlist name="DUB_Credit_FRE" id="00027" duration_ms="10010" />
\t<playlist name="LANG_SELECT_BG" id="00032" duration_ms="10010" />
\t<playlist name="Feature" id="00033" duration_ms="9132248" />
\t<playlist name="Menus" id="00034" duration_ms="5945940" />
\t<playlist name="Feature_JPN" id="00020" duration_ms="9132248" />
</playlist-metadata>
"""


def _onq_disc(tmp_path, table=ONQ_TABLE, where="file:///vfs/BDMV/JAR/00003/playlists.xml"):
    """A disc with an onQ config naming its playlist table (The Dark Knight 4K's, cut down)."""
    jar = tmp_path / "BDMV" / "JAR"
    (jar / "00003").mkdir(parents=True)
    (jar / "onQClient.cfg").write_text("\napp.playlist-meta.file=%s\ndebug.enableConsole=false\n" % where, encoding="utf-8")
    (jar / "00003" / "playlists.xml").write_text(table, encoding="utf-8")
    return str(tmp_path)


def test_an_onq_playlist_table_names_the_film_and_the_menus_own(tmp_path):
    """The Dark Knight 4K (4C7D8D17, 2026-12-28): its onQ config names JAR/00003/playlists.xml, a row per playlist
    with its authors' name. The scan took 00009 (WRN_Europe, 341 s of warning cards) for an extra. Now "Feature" is
    the film, a name's first word the menu's own (WRN a warning, Logo, Menu/Menus/LANG a menu, DUB a card); its
    Japanese copy (Feature_JPN, the same clip) and a name no word places (NONE_4K_Environment) are left to the scan."""
    entries, texts = bdmenus.onq_film(_onq_disc(tmp_path))
    assert [(e["playlist"], e.get("machinery")) for e in entries] == [
        ("00033.mpls", None), ("00000.mpls", "logo"), ("00002.mpls", "menu"), ("00009.mpls", "warning"),
        ("00027.mpls", "card"), ("00032.mpls", "menu"), ("00034.mpls", "menu")]
    assert entries[0]["name"] == "FPL_MainFeature" and texts == {}
    assert bdmenus.files_read(_onq_disc(tmp_path / "again")) == (1, "its onQ playlist table")


def test_an_onq_table_with_two_films_names_neither(tmp_path):
    """A film is the one row named exactly "Feature": two such rows (which one the menu plays isn't in the table)
    name no film -- never a guess -- and with no film the table gives nothing (model_entries: the menu's own kept only
    beside the film)."""
    table = ONQ_TABLE.replace('name="Feature_JPN"', 'name="Feature"')
    entries, _texts = bdmenus.onq_film(_onq_disc(tmp_path, table))
    assert entries == []


def test_a_disc_without_a_readable_onq_table_says_why(tmp_path, caplog):
    """No onQ config: another kind of disc (DEBUG). A config naming a path off the disc ("..") isn't followed. A
    table there but not XML: its own files not understood (INFO, kept in the log file)."""
    import logging
    from disc_detective import bdonq
    with caplog.at_level(logging.DEBUG, logger="disc_detective"):
        assert bdmenus.onq_film(str(tmp_path)) == ([], {})
        assert bdmenus.onq_film(_onq_disc(tmp_path / "broken", table="<playlist-metadata><playlist")) == ([], {})
    said = [(r.levelno, r.getMessage()) for r in caplog.records]
    assert (logging.DEBUG, "its onQ playlist table: nothing read -- no onQ config naming a playlist table") in said
    assert (logging.INFO, "its onQ playlist table: nothing read -- its playlist table unreadable") in said
    assert bdonq.table_path(_onq_disc(tmp_path / "off", where="file:///vfs/../../secret.xml")) is None


# ---- menu elements built in code (Kung Fu Panda 3's) ----

ELEMENT_INIT = "di.<init>(Ljava/lang/String;Ldi;)V"
ELEMENT_ATTR = "di.a(Ljava/lang/String;Ljava/lang/String;)V"


def _element(tag, **attrs):
    """The code making one element as Kung Fu Panda 3's does: new; its tag; <init>; each attribute's key, value, a()."""
    ops = [("new", "di"), ("str", tag), ("call", ELEMENT_INIT)]
    for k, v in attrs.items():
        ops += [("str", k), ("str", v), ("call", ELEMENT_ATTR)]
    return ops


def _rows(*rows):
    """The playlist table's code: (name, number[, page it opens])."""
    ops = _element("playlist-metadata")
    for name, num, *page in rows:
        ops += _element("playlist", name=name, id="%05d" % num, **({"menu": page[0]} if page else {}))
    return ops


def _page(page, *buttons):
    """A page's code: the page, then each button (its attributes)."""
    ops = _element("menu", id=page, visible="false")
    for b in buttons:
        ops += _element("button", **b)
    return ops


ELEMENT_ROWS = [("Feature", 800), ("Feature UK", 802), ("AV01 Everybody Loves Panda Party", 200),
                ("Gallery Inst ENG", 290), ("Gallery Auto", 330), ("World of Dreamworks", 300, "menu_wod_main"),
                ("Shrek", 310, "menu_wod_shrek"), ("WoD01 Shrek I'm A Believer", 210), ("_SP01 Ice Age 5", 231),
                ("Copyright ENG", 100), ("TCFHE Logo 7 Sec", 72), ("Dub Credits SPA", 171), ("Menu Loop", 192),
                ("FP01 Ice Age 5", 250), ("Dutch Age", 78)]


def _element_disc(tmp_path, rows=ELEMENT_ROWS, sheet=False):
    """A disc whose menu is elements built in code (Kung Fu Panda 3's, cut down): its table, the main menu (its
    Extras button linked by its key handler's code), the extras page, Sneak Peeks and World of DreamWorks' pages;
    sheet: the main menu's and the first extra's button pictures on a sheet (12 x 4 and 20 x 6)."""
    import zipfile
    from PIL import Image
    jar = tmp_path / "BDMV" / "JAR"
    jar.mkdir(parents=True)
    classes = {
        "hi": _rows(*rows),
        "d": _page("menu_ao", {"id": "mm_play", "normaltexture": "mm_play_s.png"},
                   {"id": "mm_extras", "normaltexture": "mm_extras_s.png"}),
        "im": [("str", "mm_extras"), ("str", "menu_extras"), ("call", "s.a(Ljava/lang/String;Ljava/lang/String;)V")],
        "n": _page("menu_extras",
                   {"id": "extras_party", "playitem": "AV01 Everybody Loves Panda Party", "normaltexture": "extras_party_s.png"},
                   {"id": "extras_gal", "playitem": "Gallery Inst ENG", "auto_gallery": "Gallery Auto"},
                   {"id": "extras_wod", "playitem": "World of Dreamworks"},
                   {"id": "extras_sp", "submenu": "extras_menu_sneak_peek"}),
        "ix": _page("extras_menu_sneak_peek", {"id": "extras_sp01", "playitem": "SP01 Ice Age 5"}),
        "ar": _page("menu_wod_main", {"id": "wod_mm_shrek", "playitem": "Shrek"}),
        "bp": _page("menu_wod_shrek", {"id": "wod_shrek", "playitem": "WoD01 Shrek I'm A Believer"},
                    {"id": "wod_shrek_back", "playitem": "World of Dreamworks"}),
        "fj": [("str", "eng"), ("call", "java.lang.String.equals(Ljava/lang/Object;)Z"),
               ("str", "vfs://eng/extras01_main.png"), ("call", "t.a(Ljava/lang/String;)Lc;")]
              + [op for name, box in (("mm_extras_s.png", (0, 0, 12, 4)), ("extras_party_s.png", (0, 4, 20, 6)))
                 for op in [("str", name), ("new", "jg")] + [("int", v) for v in box + (0, 0, 1, 1)]
                 + [("call", "jg.<init>(Lc;IIIIIIII)V")]],
    }
    with zipfile.ZipFile(jar / "04001.jar", "w") as z:
        for name, ops in classes.items():
            z.writestr(name + ".class", _class({"a": ops}, this=name, parent="java/lang/Object"))
    if sheet:
        (jar / "04001" / "eng").mkdir(parents=True)
        Image.new("RGBA", (20, 10), (255, 255, 255, 255)).save(jar / "04001" / "eng" / "extras01_main.png")
    return str(tmp_path)


def test_menu_elements_built_in_code_name_the_film_its_extras_and_the_menus_own(tmp_path):
    """Kung Fu Panda 3 (21D10E25, 2026-12-29): every piece of its menu is an element built in code -- the playlist
    table, each page and its buttons, the picture sheets. The scan took its sneak peeks and forced previews for
    extras and junked the short World of DreamWorks clips and a music video. Now: "Feature" the film (its copies
    left to the scan); each title a button reached from the main menu plays (the main menu's Extras opening its
    page as its key handler's code says) an extra by its row's name; a gallery's own show, not the instructions
    before it; a page opened by its row ("World of Dreamworks" its menu_wod_main); a row named with "_" before it
    when the button names it without ("_SP01 Ice Age 5"); the menu's own by its rows' loops and words (Copyright a
    warning, Logo, Dub a card, Menu); rows no word places (a forced preview, "Dutch Age") left to the scan."""
    entries, texts = bdmenus.element_film(_element_disc(tmp_path))
    assert [(e["playlist"], e["name"], e.get("machinery")) for e in entries] == [
        ("00800.mpls", "FPL_MainFeature", None),
        ("00200.mpls", "SF_Everybody_Loves_Panda_Party", None), ("00330.mpls", "SF_Gallery_Auto", None),
        ("00231.mpls", "SF_Ice_Age_5", None), ("00210.mpls", "SF_Shrek_I'm_A_Believer", None),
        ("00300.mpls", "TMPL_00300", "menu"), ("00310.mpls", "TMPL_00310", "menu"), ("00100.mpls", "TMPL_00100", "warning"),
        ("00072.mpls", "TMPL_00072", "logo"), ("00171.mpls", "TMPL_00171", "card"), ("00192.mpls", "TMPL_00192", "menu")]
    assert texts == {}
    assert bdmenus.files_read(_element_disc(tmp_path / "again")) == (5, "its menu elements built in code")   # (the film and its four)


def test_menu_elements_button_pictures_are_cut_from_their_sheets_and_read(tmp_path):
    """A button's picture ("normaltexture") cut from the sheet the code loads ("vfs://eng/extras01_main.png", found
    under any JAR folder) by the box the code gives it, read for its words; the button opening its page names its
    heading (under). The main menu's Extras: its words the extras' heading."""
    words = {(24, 8): "Extras", (40, 12): "Everybody Loves Panda Party"}
    entries, texts = bdmenus.element_film(_element_disc(tmp_path, sheet=True), read=lambda image: words.get(image.size, ""))
    party = next(e for e in entries if e["playlist"] == "00200.mpls")
    assert texts["00200.mpls"] == "Everybody Loves Panda Party" and party["under"] == "Extras"


def test_menu_elements_with_two_films_or_none_name_no_film_and_say_why(tmp_path, caplog):
    """Two rows named "Feature" (which one the menu plays isn't said) name no film, never a guess; its extras still
    named. No .jar holding a playlist table: another kind of disc (DEBUG). A table with no rows readable: its own
    code not understood (INFO, kept in the log file)."""
    import logging
    rows = [r if r[0] != "Feature UK" else ("Feature", 802) for r in ELEMENT_ROWS]
    entries, _texts = bdmenus.element_film(_element_disc(tmp_path / "two", rows))
    assert "FPL_MainFeature" not in [e["name"] for e in entries] and "00200.mpls" in [e["playlist"] for e in entries]
    (tmp_path / "none" / "BDMV" / "JAR").mkdir(parents=True)
    with caplog.at_level(logging.DEBUG, logger="disc_detective"):
        assert bdmenus.element_film(str(tmp_path / "none")) == ([], {})
        assert bdmenus.element_film(_element_disc(tmp_path / "empty", rows=[])) == ([], {})
    said = [(r.levelno, r.getMessage()) for r in caplog.records]
    assert (logging.DEBUG, "its menu elements built in code: nothing read -- no playlist table built in its code") in said
    assert (logging.INFO, "its menu elements built in code: nothing read -- its playlist table's rows unreadable") in said
