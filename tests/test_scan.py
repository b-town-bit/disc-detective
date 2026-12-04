"""The scan with no window: scan.Scan runs every step a front end needs, and nothing of Tk comes with it."""
import os
import subprocess
import sys

import pytest

from disc_detective import core, scan
import fixtures

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_scan_brings_no_window_with_it():
    """Any front end can run the scan: importing it loads no tkinter (the app's), on any Python."""
    out = subprocess.run([sys.executable, "-c", "import sys, disc_detective.scan; print('tkinter' in sys.modules)"],
                         capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"


def test_a_whole_scan_runs_with_no_window(tmp_path, imdb_dir, isolated):
    """Scan.run on a disc: identified, then every later step asked (a show's Blu-ray with no menus to read and no
    credits wanted: each step looks and passes), the report back; its library closed, no unlock left over."""
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    s = scan.Scan()
    args = s.args()
    args.imdb_dir, args.no_discdb_online, args.offline = imdb_dir, True, True
    rep = s.run(disc, args)
    assert "Justified" in (rep.get("best_guess") or "") and rep["kind"] == "tv"
    assert s.bd_open is None


def test_the_app_s_settings_are_a_command_line(monkeypatch, tmp_path):
    """The scan reads no settings: the app's are put as the command line (app.settings_cli), parsed by the command
    line's own parser (core.cli_args) -- the same call either way. Its keys never shown in the log."""
    from disc_detective import app
    argv = app.settings_cli({"tmdb_key": "k", "episode_order": "dvd", "menu_detect": True, "detect_in_scan": "weak",
                             "use_credits": False, "menu_every_title": True, "vlc": "C:/Program Files/VLC"})
    args = core.cli_args(argv)
    assert args.tmdb_key == "k" and args.episode_order == "dvd" and args.vlc == "C:/Program Files/VLC"
    assert core.scan_steps(args) == {"menus", "detect"} and args.detect_formats == ("DVD",)
    assert args.detect_when == "uncertain" and args.every_title
    assert "k" not in app.shown_cli(argv).split() and "***" in app.shown_cli(argv)
    # (and whatever line would write a key -- a message, its arguments, a library's error in a traceback: *** in
    # every handler's copy, the log files, the case notes, serve's notes alike)
    import logging
    monkeypatch.setattr(core, "_secrets", set())
    core.cli_args(["--tmdb-key", "eyJtmdbSECRET", "--gemini-key", "AIzaGEMINI42"])
    core.hide_secrets("short")                                            # (too short to be a key: left alone)
    monkeypatch.setattr(app, "SETTINGS", str(tmp_path / "settings.json"))
    app.save_settings({"tmdb_key": "fromSETTINGS1"})                      # (your Settings' keys, saved or loaded)
    assert {"eyJtmdbSECRET", "AIzaGEMINI42", "fromSETTINGS1"} == core._secrets
    heard = []
    hear = logging.Handler()
    hear.emit = lambda r: heard.append(logging.Formatter("%(message)s").format(r))
    core.logger.addHandler(hear)
    level = core.logger.level
    core.logger.setLevel(logging.INFO)                  # (setLevel, not the attribute: Python caches the level)
    try:
        core.logger.info("GET https://api.themoviedb.org/3/x?api_key=%s", "eyJtmdbSECRET")
        core.logger.info("asked Gemini with AIzaGEMINI42, a short answer")
        try:
            raise OSError("401 for key eyJtmdbSECRET")
        except OSError:
            core.logger.exception("TMDB failed")
    finally:
        core.logger.removeHandler(hear)
        core.logger.setLevel(level)
    said = "\n".join(heard)
    assert "SECRET" not in said and "GEMINI42" not in said and said.count("***") >= 3 and "short answer" in said
    assert "OSError: 401 for key ***" in said
    # (the command line's own first log line too: a key typed after --tmdb-key, or with =, never written)
    assert core.shown_cli(["scan", "E:", "--tmdb-key", "SECRET1", "--gemini-key=SECRET2"]) == \
        "scan E: --tmdb-key *** --gemini-key=***"
    # (the app's defaults: no Detect titles in a scan, credits on; a look at a DVD's menus always)
    assert core.scan_steps(core.cli_args(app.settings_cli({}))) == {"menus", "credits"}
    both = core.cli_args(app.settings_cli({"menu_detect": True, "bluray_menus": True, "detect_in_scan": "unknown"}))
    assert both.detect_formats == ("DVD", "Blu-ray") and both.detect_when == "unknown"
    # (the command line's own defaults: every step)
    plain = core.cli_args([])
    assert core.scan_steps(plain) == set(core.SCAN_STEPS) and plain.detect_formats == ("DVD", "Blu-ray")
    assert core.scan_steps(core.cli_args(["--steps", "menus,credits", "--skip", "credits"])) == {"menus"}


def test_a_step_no_one_knows_is_refused(capsys):
    import pytest
    for argv in (["--steps", "menus,lunch"], ["--detect-formats", "laserdisc"]):
        with pytest.raises(SystemExit) as stop:
            core.cli_args(argv)
        assert stop.value.code == 2
    assert "lunch" in capsys.readouterr().err


def test_a_scan_tells_its_steps_and_what_it_found(tmp_path, imdb_dir, isolated):
    """A scan as a job (jobs.Job): its steps, its match as soon as it's named, its lines, and its report last."""
    from disc_detective import jobs
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    args = core.cli_args(["--offline", "--no-discdb-online", "--imdb-dir", imdb_dir])
    events = []
    job = jobs.Job("scan", lambda j: scan.Scan(args, events=j.emit, stop=j.stop).run(disc, args), drive=disc,
                   listeners=[events.append])
    rep = job.run()
    kinds = [e["event"] for e in events]
    assert job.error is None and kinds[-1] == "done" and events[-1]["result"] is rep
    steps = [e["step"] for e in events if e["event"] == "step"]
    assert steps[0] == "identify" and "disc-menus" not in steps       # (a show's: no film menu project)
    found = next(e for e in events if e["event"] == "found")
    assert found["what"] == "match" and "Justified" in found["best_guess"]
    assert all(e["api"] == jobs.API and e["job"] == "scan" for e in events)
    assert any(e["event"] == "status" for e in events)                # (core.log's lines: the job's)


def test_a_scan_called_off_ends_at_its_next_step(tmp_path, isolated):
    from disc_detective import jobs
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    events = []

    def work(job):
        s = scan.Scan(core.cli_args(["--offline"]), events=job.emit, stop=job.stop)
        job.cancel()
        s.step("identify")
        raise AssertionError("not called off")
    job = jobs.Job("scan", work, drive=disc, listeners=[events.append])
    assert job.run() is None and job.error["code"] == "cancelled"
    assert [e["event"] for e in events] == ["error"]


def test_one_job_at_a_time_on_a_drive(tmp_path, isolated):
    """The single reader: a second job on a drive being read is told it's busy (this process's, or another Disc
    Detective's: its lock file); a lock left by a process that's gone is taken over."""
    from disc_detective import jobs
    disc = str(tmp_path / "disc")
    os.makedirs(disc)
    inner = []

    def first(job):
        second = jobs.Job("scan", lambda j: "read", drive=disc)
        inner.append((second.run(), second.error))
        return "done"
    assert jobs.Job("scan", first, drive=disc).run() == "done"
    assert inner[0][0] is None and inner[0][1]["code"] == "drive-busy"
    assert jobs.Job("scan", lambda j: "again", drive=disc).run() == "again"     # (let go when done)
    assert not os.listdir(jobs.lock_dir())
    import re
    lock = os.path.join(jobs.lock_dir(), re.sub(r"[^\w]+", "_", jobs.drive_key(disc)).strip("_") + ".lock")
    with open(lock, "w") as fh:          # (another Disc Detective's, running: this one's parent stands in)
        fh.write("%d\n" % os.getppid())
    busy = jobs.Job("scan", lambda j: "read", drive=disc)
    assert busy.run() is None and busy.error["code"] == "drive-busy"
    with open(lock, "w") as fh:          # (one that's gone)
        fh.write("999999999\n")
    assert jobs.Job("scan", lambda j: "read", drive=disc).run() == "read"
    assert not os.path.exists(lock)


def test_a_failing_job_tells_no_traceback(isolated):
    from disc_detective import jobs
    events = []

    def work(job):
        raise ValueError("bad sector map")
    job = jobs.Job("scan", work, listeners=[events.append])
    assert job.run() is None and job.error == {"code": "failed", "message": "ValueError: bad sector map"}
    assert events[-1]["event"] == "error" and "Traceback" not in str(events)


def test_the_command_line_scans_as_a_job(tmp_path, imdb_dir, isolated, capsys, monkeypatch):
    """disc-detective scan PATH --events: JSON lines, the report in the last; the plain way, the report on stdout
    and the scan's lines on stderr; a removed disc, its own exit code."""
    import json
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    base = ["disc-detective", "scan", disc, "--offline", "--no-discdb-online", "--imdb-dir", imdb_dir,
            "--db", str(tmp_path / "lib.sqlite")]
    monkeypatch.setattr(sys, "argv", base + ["--events"])
    core.main()
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert lines[-1]["event"] == "done" and "Justified" in lines[-1]["result"]["best_guess"]
    assert all(x["api"] == 1 for x in lines)
    monkeypatch.setattr(sys, "argv", base + ["--json"])
    core.main()
    got = json.loads(capsys.readouterr().out)
    assert got["api"] == 1 and "Justified" in got["best_guess"]
    monkeypatch.setattr(scan.Scan, "run", lambda self, drive, *a, **k: (_ for _ in ()).throw(
        SystemExit("the disc was removed")))
    monkeypatch.setattr(sys, "argv", base)
    from disc_detective import jobs
    monkeypatch.setattr(jobs.Job, "__init__", (lambda init: lambda self, *a, **k: (
        init(self, *a, **dict(k, disc_gone=lambda d: True))))(jobs.Job.__init__))
    import pytest
    with pytest.raises(SystemExit) as stop:
        core.main()
    assert stop.value.code == core.EXIT_CODES["disc-removed"]
    assert "the disc was removed" in capsys.readouterr().err


def test_a_read_the_disc_refused_is_told_from_a_file_missing():
    """A damaged or dirty stretch (CRC, read fault...) is the disc's; a file not there, or a lock (access denied, as
    a protected disc gives where it reads fine with its key), isn't."""
    code = min(core.DISC_READ_ERRORS)
    assert core.disc_read_error(OSError("Data error (cyclic redundancy check). (os error %d)" % code))
    assert core.disc_read_error(code=code)
    assert not core.disc_read_error(OSError("The system cannot find the file specified. (os error 2)"))
    assert not core.disc_read_error(code=None) and not core.disc_read_error(OSError("no code at all"))


def test_each_title_is_told_what_of_it_the_disc_wouldnt_give():
    rep = {"unreadable": [{"file": "00039.m2ts", "what": "menu", "error": "Data error", "titles": ["00034.mpls"]},
                          {"file": "00040.m2ts", "what": "video", "error": "Read fault", "titles": []},
                          {"file": "00038.m2ts", "what": "video", "error": "Read fault", "titles": ["00034.mpls"]}]}
    got = core.unreadable_titles(rep, [{"id": "00009.mpls", "seconds": 40, "length": 229}])
    # (00039: the film's pop-up menu, which its rip never reads: the log's, not the title's)
    assert got == {"00034.mpls": [{"what": "video", "file": "00038.m2ts", "error": "Read fault"}],
                   "00009.mpls": [{"what": "short", "seconds": 40}]}
    assert core.unreadable_titles({}) == {}


def test_a_step_runs_alone_or_on_the_state_handed_in(tmp_path, imdb_dir, isolated, capsys, monkeypatch):
    """Each step its own command (the user's, 2026-11-29): what it knows of an earlier one handed in (--state, an
    earlier --save), never looked up. On this disc's state no step before it runs again; alone, it identifies the
    disc first; another disc's state isn't used."""
    import json
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    base = ["--offline", "--no-discdb-online", "--imdb-dir", imdb_dir, "--db", str(tmp_path / "lib.sqlite")]
    saved = str(tmp_path / "state" / "s.json")

    def run(*words):
        monkeypatch.setattr(sys, "argv", ["disc-detective", *words, *base])
        core.main()
        return [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    events = run("identify", disc, "--save", saved, "--events")
    steps = [e["step"] for e in events if e["event"] == "step"]
    assert steps[0] == "identify" and not {"menus", "detect", "credits"} & set(steps)
    with open(saved, encoding="utf-8") as fh:
        state = json.load(fh)
    assert state["api"] == 1 and "Justified" in state["best_guess"]
    # credits on that state: nothing before it again, the disc's own report built on
    events = run("credits", disc, "--state", saved, "--events")
    steps = [e["step"] for e in events if e["event"] == "step"]
    assert "identify" not in steps and events[-1]["event"] == "done"
    assert events[-1]["result"]["content_hash"] == state["content_hash"]
    # alone: identified first
    events = run("credits", disc, "--events")
    assert [e["step"] for e in events if e["event"] == "step"][0] == "identify"
    # another disc's state: told, not used
    state["content_hash"] = "0" * 32
    wrong = str(tmp_path / "wrong.json")
    with open(wrong, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    events = run("credits", disc, "--state", wrong, "--events")
    assert any(e["event"] == "notice" and e["what"] == "other-disc" for e in events)
    assert events[-1]["result"]["content_hash"] != "0" * 32


def test_a_state_s_stakeout_is_kept_and_detect_puts_its_names_on_the_report(tmp_path, isolated, monkeypatch):
    """Detect titles alone (Scan.command "detect"): the menus staked out, the titles named, kept on the report for
    you to confirm; the scan again on that state: the stakeout kept, not staked out again. (A folder, never a
    drive: a disc left in E: was read by its program step.)"""
    from disc_detective import menus
    rep0 = {"content_hash": "AB" * 16, "format": "DVD", "kind": "movie", "path": str(tmp_path), "status": "best guess: x",
            "candidates": [{"kind": "movie", "name": "Film", "imdb_id": "tt1", "score": 70}], "discdb": {"hit": None},
            "labels": {}, "titles": [{"id": "Title 1", "role": "feature", "duration": 5000},
                                     {"id": "Title 2", "role": "extra", "duration": 300}]}
    raw = {"found": {"feature": 1, "extras": [{"title": 2, "name": "Making Of"}], "promos": []}, "pages": []}
    monkeypatch.setattr(core, "same_disc", lambda root, h: h == rep0["content_hash"])
    monkeypatch.setattr(menus, "find_vlc", lambda d=None: "vlc")
    s = scan.Scan(core.cli_args(["--offline"]))
    staked = []
    s.stakeout = lambda rep, vlc: staked.append(1) or raw
    s.name_titles = lambda got, rep: dict(got["found"])
    got = s.command("detect", str(tmp_path), state=dict(rep0))
    assert staked == [1] and got["menu_raw"] is raw and got["detected"]["Title 2"]["title"] == "Making Of"
    # its state handed to a scan: the stakeout kept
    s2 = scan.Scan(core.cli_args(["--offline"]))
    s2.stakeout = lambda rep, vlc: pytest.fail("staked out again")
    s2.menus_witness = lambda drive, args, rep, staked=False: rep
    s2.name_titles = lambda got, rep: dict(got["found"])
    s2.before = got
    again = s2.menus(str(tmp_path), core.cli_args([]), dict(rep0))
    assert again["menu_raw"] is raw


def test_detect_says_what_it_needs():
    s = scan.Scan(core.cli_args(["--offline"]))
    told = []
    s.events = lambda event, **d: told.append(d.get("what")) if event == "notice" else None
    s.vlc = lambda: None
    rep = {"content_hash": "C" * 32, "format": "DVD", "path": "E:\\"}
    assert s.detect("E:\\", None, rep) is rep and told == ["no-vlc"]


def test_rip_and_makemkv_are_commands_of_their_own(tmp_path, isolated, capsys, monkeypatch):
    """disc-detective makemkv E: --makemkv-log FILE: MakeMKV's reading kept where you say; disc-detective rip E:
    --state FILE --to DIR: the state's plan ripped, its exit code saying how it went (5: some titles not ripped)."""
    import json
    from disc_detective import makemkv, ripping
    monkeypatch.setattr(makemkv.Rip, "read_titles", lambda self, source: "TINFO:0,16,0,\"00001.mpls\"\n")
    kept = str(tmp_path / "mk" / "reading.txt")
    monkeypatch.setattr(sys, "argv", ["disc-detective", "makemkv", "E:", "--makemkvcon", "mkv.exe",
                                      "--makemkv-log", kept])
    core.main()
    assert open(kept, encoding="utf-8").read().startswith("TINFO:0,16")
    state = str(tmp_path / "s.json")
    core.write_state(state, {"content_hash": "D" * 32, "titles": []})
    asked = []

    def fake_rip(drive, rep, out, exe, job, extras=False, selected=None, reading_file=None, disc_gone=None):
        asked.append((drive, rep["content_hash"], out, selected, reading_file))
        return {"files": [out + "/Film.mkv"], "planned": planned, "missing": [], "failed": [], "problem": None,
                "short": [], "cancelled": False, "removed": False}
    monkeypatch.setattr(ripping, "rip", fake_rip)
    base = ["disc-detective", "rip", "E:", "--makemkvcon", "mkv.exe", "--state", state, "--to", str(tmp_path / "out"),
            "--makemkv-log", kept, "--titles", "00001.mpls"]
    planned = 1
    monkeypatch.setattr(sys, "argv", base)
    core.main()
    assert asked[-1] == ("E:", "D" * 32, str(tmp_path / "out"), {"00001.mpls"}, kept)
    assert "Film.mkv" in capsys.readouterr().out
    planned = 2                          # (one of two ripped)
    monkeypatch.setattr(sys, "argv", base + ["--json"])
    with pytest.raises(SystemExit) as stop:
        core.main()
    assert stop.value.code == core.EXIT_CODES["partly"]
    assert json.loads(capsys.readouterr().out)["planned"] == 2
    monkeypatch.setattr(sys, "argv", base[:base.index("--to")])
    with pytest.raises(SystemExit) as stop:
        core.main()
    assert stop.value.code == 2          # (no --to: told so)


def test_a_rip_tells_its_time_left_once_it_s_run_a_while(monkeypatch):
    from disc_detective import ripping
    now = [1000.0]
    monkeypatch.setattr(ripping.time, "time", lambda: now[0])
    eta = ripping._Eta([{"seconds": 3000}, {"seconds": 1000}])
    assert eta.left(0, 0.1) is None      # (too soon to say)
    now[0] += 300                        # (a quarter of the whole done in five minutes: fifteen to go)
    assert eta.left(0, 1 / 3) == 900



def test_a_rips_time_left_counts_makemkvs_reading_before_each_title_still_to_come():
    """MakeMKV reads the disc again before each title (a minute here) before it says it's begun: that wait, timed on
    the titles so far, is added for each title still to come -- a rip of many short extras isn't nearly over when
    its film is. Its done share is by length: the film counts for more than a trailer."""
    from disc_detective import ripping
    now = [0.0]
    eta = ripping._Eta([{"seconds": 2000}] + [{"seconds": 100}] * 5, clock=lambda: now[0])
    assert eta.left(0, 0.0) is None
    now[0] = 60.0                        # (a minute's reading, then the film rips at 4 s of it a second)
    assert eta.left(0, 0.0001) is None
    now[0] = 560.0
    assert abs(eta.done(0, 1.0) - 0.8) < 1e-9
    # (500 s ripped 2000 s of film: the five extras' 500 s take 125 s, and five minutes' readings 300 s more)
    assert eta.left(0, 1.0) == 125 + 300
    assert eta.left(1, 0.0) == 125 + 5 * 60         # (the next title begun: its own reading to come too)
    now[0] = 590.0                       # (its reading half done: half its wait left)
    assert eta.left(1, 0.0) == 125 + 4 * 60 + 30


def test_a_rip_of_another_disc_is_refused(tmp_path, isolated, monkeypatch):
    from disc_detective import jobs, ripping
    monkeypatch.setattr(core, "same_disc", lambda drive, h: False)
    job = jobs.Job("rip", lambda j: ripping.rip("E:", {"content_hash": "E" * 32}, str(tmp_path), "mkv.exe", j))
    assert job.run() is None and job.error["code"] == "other-disc"
    assert core.EXIT_CODES["other-disc"] == 6


def test_a_backup_folder_is_searched_by_its_name_and_one_with_no_video_is_said_plainly(tmp_path):
    """A folder has no volume label: its name searched as one (MakeMKV names its backups after the disc's), not a
    drive's root nor a name saying nothing of its disc. A backup stopped before its video: said so, not the
    fingerprint of nothing (D41D8CD9, every such folder's alike) and minutes spent unlocking video that isn't there."""
    assert core.folder_label(str(tmp_path / "GLADIATOR_2000")) == "GLADIATOR_2000"
    assert core.folder_label(str(tmp_path / "VIDEO_TS")) is None and core.folder_label(str(tmp_path / "backup")) is None
    assert core.folder_label("E:\\") is None if os.name == "nt" else core.folder_label("/") is None
    stream = tmp_path / "stopped" / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    with pytest.raises(SystemExit, match="no video in it"):
        core.identify(str(tmp_path / "stopped"), core.cli_args(["--offline", "--no-record"]))
    vts = tmp_path / "dvd" / "VIDEO_TS"
    vts.mkdir(parents=True)
    (vts / "VIDEO_TS.IFO").write_bytes(bytes(2048))         # (its menus' files only, no VOB of video)
    with pytest.raises(SystemExit, match="no video in it"):
        core.identify(str(tmp_path / "dvd"), core.cli_args(["--offline", "--no-record"]))


def test_a_credits_read_the_disc_refuses_is_one_line_not_a_traceback(monkeypatch, tmp_path):
    """The credits read failing for the disc, VLC or the decryption library (an OSError, a RuntimeError): a warning
    of one line saying why, no traceback; the scan goes on."""
    import logging
    from disc_detective import credits
    s = scan.Scan(core.cli_args(["--offline", "--imdb-dir", str(tmp_path)]))
    s.credits_wanted = lambda rep: True
    s.credits_titles = lambda rep: [{"id": "Title 1"}]
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: True)
    monkeypatch.setattr(credits, "Index", lambda d: (_ for _ in ()).throw(OSError("VLC drew nothing of title 1")))
    heard = []
    hear = logging.Handler()
    hear.emit = heard.append
    core.logger.addHandler(hear)
    try:
        rep = {"content_hash": "F" * 32, "format": "DVD", "path": "E:\\", "kind": "movie", "candidates": []}
        assert s.credits("E:\\", s.args(), rep) is rep
    finally:
        core.logger.removeHandler(hear)
    failed = [r for r in heard if "credits failed" in r.getMessage()]
    assert len(failed) == 1 and failed[0].exc_info is None and "VLC drew nothing" in failed[0].getMessage()


def test_a_film_the_disc_wont_read_is_marked_and_the_scan_goes_on(monkeypatch, tmp_path):
    """The credits step on a title the drive keeps retrying (credits.Unreadable): that title's reading stops, the
    scan goes on to the next, and its trouble is on the report for the warning by it (its own video)."""
    from disc_detective import credits
    s = scan.Scan(core.cli_args(["--offline", "--imdb-dir", str(tmp_path)]))
    s.credits_wanted = lambda rep: True
    s.credits_titles = lambda rep: [{"id": "00034.mpls"}, {"id": "00010.mpls"}]
    s.bd_disc = lambda rep, say: None
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: True)
    monkeypatch.setattr(credits, "Index", lambda d: type("I", (), {"close": lambda self: None})())
    monkeypatch.setattr(credits, "Casts", lambda key, path: None)
    monkeypatch.setattr(credits, "mpa_load", lambda d: {})

    class Source:
        def __init__(self, root, title, disc=None, check=None):
            self.title, self.grabs, self.check = title, 3, check
            self.trouble = [{"file": "00038.m2ts", "error": "a read took 140 s", "slow": True}] if title == "00034.mpls" else []

        def close(self):
            pass
    monkeypatch.setattr(credits, "DiscSource", Source)
    read = []

    class Reader:
        def __init__(self, *a, **k):
            pass

        def scan(self, src, **k):
            read.append(src.title)
            src.check()
            if src.trouble:
                raise credits.Unreadable(src.trouble[-1]["error"])
            return {"winner": None, "window": [], "grabs": 2, "seen": {"any": False}}
    monkeypatch.setattr(credits, "Scan", Reader)
    told = []
    s.events = lambda event, **d: told.append((event, d.get("stage"), d.get("title")))
    rep = {"content_hash": "F" * 32, "format": "Blu-ray", "path": "E:\\", "kind": "movie", "candidates": []}
    import logging
    said = []                            # (the app's log, by a handler of its own: it doesn't pass records on)
    hear = logging.Handler()
    hear.emit = lambda record: said.append(record.getMessage())
    core.logger.addHandler(hear)
    level = core.logger.level
    core.logger.setLevel(logging.INFO)
    try:
        got = s.credits("E:\\", s.args(), rep)
        # (and why they're read: a disc named for sure, only for its titles nothing's named)
        from test_credits import _cand
        s.credits("E:\\", s.args(), dict(rep, candidates=[_cand(1, "A", 80)]))
    finally:
        core.logger.removeHandler(hear)
        core.logger.setLevel(level)
    assert "nothing named the disc for sure: the credits of 00034.mpls, 00010.mpls read" in said
    assert "unknown titles as long as a film found: 00034.mpls, 00010.mpls; their credits read (another film?)" in said
    read = read[:2]
    assert read == ["00034.mpls", "00010.mpls"]                          # (the next title still read)
    assert got["unreadable"] == [{"file": "00038.m2ts", "what": "video", "error": "a read took 140 s",
                                  "titles": ["00034.mpls"]}]
    assert core.unreadable_titles(got) == {"00034.mpls": [{"what": "video", "file": "00038.m2ts",
                                                           "error": "a read took 140 s"}]}
    assert ("progress", "credits", "00034.mpls") in told                # (its frames told as it goes)


def test_a_title_named_as_not_a_film_has_the_disc_identified_again(monkeypatch, tmp_path):
    """Spider-Man's 40-minute E! special counted beside the film as a second film's worth of video; its menu
    project names it an extra: the disc identified again, its films counted without it (the menus' word handed in).
    Nothing named otherwise: nothing done."""
    s = scan.Scan(core.cli_args(["--offline", "--imdb-dir", str(tmp_path)]))
    asked = []

    def identify(drive, args):
        asked.append(dict(args.menu_named or {}))
        return {"films_apart": 1, "status": "probable: Spider-Man (2002)", "best_guess": "Spider-Man (2002)"}
    monkeypatch.setattr(core, "identify", identify)
    rep = {"films_apart": 2, "apart_ids": ["00001.mpls", "00303.mpls"], "best_guess": "Spider-Man & Spider-Mania",
           "detected": {"00303.mpls": {"type": "Extra", "title": "Spider-Mania", "exact": True}}}
    s.recount_films("E:\\", s.args(), dict(rep, detected={}))
    assert asked == []                                                  # (nothing named it: still maybe a film)
    s.recount_films("E:\\", s.args(), rep)
    assert rep["best_guess"] == "Spider-Man (2002)" and rep["detected"]["00303.mpls"]["title"] == "Spider-Mania"
    assert len(asked) == 1 and "00303.mpls" in asked[0]


def test_a_film_length_title_with_no_credits_has_the_disc_identified_again(monkeypatch, tmp_path):
    """The credits read on a title counted as maybe a second film, nothing seen at all (no card, crawl or names):
    most likely an extra -- the disc identified again with that, its films counted without it."""
    from disc_detective import credits
    s = scan.Scan(core.cli_args(["--offline", "--imdb-dir", str(tmp_path)]))
    s.credits_wanted = lambda rep: True
    s.credits_titles = lambda rep: [{"id": "00051.mpls"}]
    s.bd_disc = lambda rep, say: None
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: True)
    monkeypatch.setattr(credits, "Index", lambda d: type("I", (), {"close": lambda self: None})())
    monkeypatch.setattr(credits, "Casts", lambda key, path: None)
    monkeypatch.setattr(credits, "mpa_load", lambda d: {})
    monkeypatch.setattr(credits, "DiscSource", lambda root, title, disc=None, check=None: type(
        "S", (), {"title": title, "trouble": [], "close": lambda self: None})())
    monkeypatch.setattr(credits, "Scan", lambda *a, **k: type("R", (), {"scan": lambda self, src, **kw: {
        "winner": None, "window": [], "grabs": 2, "seen": {"any": False}}})())
    seen = []
    monkeypatch.setattr(core, "identify", lambda drive, args: seen.append(dict(args.credits_per_title)) or
                        {"films_apart": 1, "best_guess": "The Matrix (1999)"})
    rep = {"content_hash": "F" * 32, "format": "Blu-ray", "path": "E:\\", "kind": "movie", "candidates": [],
           "apart_ids": ["00000.mpls", "00051.mpls"], "films_apart": 2}
    got = s.credits("E:\\", s.args(), rep)
    assert got["best_guess"] == "The Matrix (1999)" and list(seen[0]) == ["00051.mpls"]
    # (a title not counted as a film showing none: nothing to count again)
    seen.clear()
    assert s.credits("E:\\", s.args(), dict(rep, apart_ids=["00000.mpls"])).get("best_guess") is None and not seen


def test_titles_whose_films_are_unknown_apart_are_identified_again_by_the_menus_words(monkeypatch, tmp_path):
    """Wallace & Gromit: Title 3 and Title 6 each as long as The Wrong Trousers and A Close Shave; the menus read their
    buttons ("Close S Have" on title 3, "The Wrong Trousers" on title 7, Title 6's very video): the disc identified
    again with every name the menus read, labelled or not. A copy and its original are one title: the credits read
    the original, never the copy."""
    s = scan.Scan(core.cli_args(["--offline", "--imdb-dir", str(tmp_path)]))
    asked = []
    monkeypatch.setattr(core, "identify", lambda drive, args: asked.append(dict(args.menu_named or {})) or
                        {"best_guess": "Wallace & Gromit Collection", "settled_titles": ["Title 3", "Title 6"]})
    titles = [{"id": "Title 3", "role": "feature", "duration": 1920},
              {"id": "Title 6", "role": "duplicate", "note": "same video as Title 7", "duration": 1860},
              {"id": "Title 7", "role": "feature", "duration": 1860}]
    found = {"extras": [{"title": 3, "name": "Close S Have", "kind": "Short"}, {"title": 7, "name": "The Wrong Trousers"}]}
    rep = {"titles": titles, "unsure_titles": {"Title 3": ["A Close Shave"], "Title 6": ["The Wrong Trousers"]},
           "menu_found": found}
    s.recount_films("E:\\", s.args(), dict(rep, menu_found={}))
    assert asked == []                                       # (no words for them: nothing to work out again)
    s.recount_films("E:\\", s.args(), rep)
    assert asked[0]["Title 3"]["title"] == "Close S Have" and asked[0]["Title 7"]["title"] == "The Wrong Trousers"
    assert scan.with_copies(titles, {"Title 6"}) == {"Title 6", "Title 7"}
    shorts = {"kind": "collection", "titles": titles, "candidates": [{"score": 90, "kind": "collection"}],
              "unsure_titles": {"Title 6": ["A Close Shave"]}, "discdb": {"hit": None}}
    assert [t["id"] for t in scan.Scan.credits_titles(shorts)] == ["Title 7"]
    # (an unsure title the menus named something -- Kung Fu Panda's shorts once called ads -- read all the same, and
    # never a settled title in its place)
    ads = dict(shorts, detected={"Title 7": {"type": "Promo", "title": "Sneak Peeks - The Wrong Trousers"},
                                 "Title 3": {"type": "MainMovie", "title": None}})
    assert [t["id"] for t in scan.Scan.credits_titles(ads)] == ["Title 7"]


def test_credits_read_to_tell_titles_apart_name_each_title_not_the_disc(monkeypatch, tmp_path):
    """Wallace & Gromit's Title 3 and Title 7 (Title 6's very video) read to tell which short each is: each title's
    answer logged as its own, and their openings' words kept to those titles -- not the disc's words, where "A Matter
    of Loaf and Death" read off one brought other films near and the disc down to a guess."""
    import logging
    from disc_detective import credits
    s = scan.Scan(core.cli_args(["--offline", "--imdb-dir", str(tmp_path)]))
    titles = [{"id": "Title 3", "role": "feature", "duration": 1920}, {"id": "Title 7", "role": "feature", "duration": 1860},
              {"id": "Title 6", "role": "duplicate", "note": "same video as Title 7", "duration": 1860}]
    s.credits_wanted = lambda rep: True
    s.credits_titles = lambda rep: titles[:2]
    s.bd_disc = lambda rep, say: None
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: True)
    monkeypatch.setattr(credits, "Index", lambda d: type("I", (), {"close": lambda self: None})())
    monkeypatch.setattr(credits, "Casts", lambda key, path: None)
    monkeypatch.setattr(credits, "mpa_load", lambda d: {})
    monkeypatch.setattr(credits, "DiscSource", lambda root, title, disc=None, check=None: type(
        "S", (), {"title": title, "trouble": [], "close": lambda self: None})())
    films = {"Title 3": "A Close Shave", "Title 7": "The Wrong Trousers"}
    monkeypatch.setattr(credits, "Scan", lambda *a, **k: type("R", (), {"scan": lambda self, src, **kw: {
        "winner": {"imdb_id": src.title, "name": films[src.title]}, "window": [], "grabs": 2, "seen": {"any": True},
        "by": "the end credits", "phrases": [films[src.title], "A Matter of Loaf and Death"]}})())
    seen = []
    monkeypatch.setattr(core, "identify", lambda drive, args: seen.append(list(args.menu_phrases or [])) or {"kind": "collection"})
    said = []
    hear = logging.Handler()
    hear.emit = lambda record: said.append(record.getMessage())
    core.logger.addHandler(hear)
    level = core.logger.level
    core.logger.setLevel(logging.INFO)
    try:
        s.credits("E:\\", s.args(), {"content_hash": "F" * 32, "format": "Blu-ray", "path": "E:\\", "kind": "collection",
                                     "titles": titles, "candidates": [{"score": 90, "kind": "collection"}],
                                     "unsure_titles": {"Title 3": ["The Wrong Trousers"], "Title 6": ["A Close Shave"]}})
    finally:
        core.logger.removeHandler(hear)
        core.logger.setLevel(level)
    assert "Title 3's credits name A Close Shave" in said and "Title 7's credits name The Wrong Trousers" in said
    assert not any("name no one film" in line for line in said)
    assert seen == [[]]                                     # (no words of theirs the disc's)
    # (a double feature read with nothing unsure -- Little Drummer Boy & Cricket on the Hearth, forced: each title
    # naming its own film is said a title at a time too, not "no one film; close: both")
    said.clear()
    core.logger.addHandler(hear)
    core.logger.setLevel(logging.INFO)
    try:
        s.credits("E:\\", s.args(), {"content_hash": "F" * 32, "format": "Blu-ray", "path": "E:\\", "kind": "collection",
                                     "titles": titles, "candidates": [{"score": 50, "kind": "collection"}]})
    finally:
        core.logger.removeHandler(hear)
        core.logger.setLevel(level)
    assert "Title 3's credits name A Close Shave" in said and "Title 7's credits name The Wrong Trousers" in said
    assert not any("name no one film" in line for line in said) and any(x.startswith("the credits read:") for x in said)


def test_a_step_with_no_state_keeps_its_case_files_open(monkeypatch):
    """A step asked for with no state handed in (credits E:\): the disc identified first, a run within the step's
    session -- the case files still open after it, for the step's own identify again."""
    rep0 = {"content_hash": "CD" * 16, "format": "DVD", "kind": "movie", "path": "E:\\", "status": "best guess: x",
            "candidates": [], "discdb": {"hit": None}, "labels": {}, "titles": []}
    monkeypatch.setattr(core, "identify", lambda drive, args: dict(rep0))
    s = scan.Scan(core.cli_args(["--offline"]))
    seen = []
    s.credits = lambda drive, args, rep: seen.append(args.library.execute("SELECT 1").fetchone()[0]) or rep
    s.command("credits", "E:\\")
    assert seen[-1] == 1          # (the step itself, after the run within it)


def test_a_lone_feature_s_name_counts_as_the_menus_naming_it():
    """The menus' one feature button named (Kung Fu Panda's "Secrets of the Furious Five" on title 55): named as an
    extra's or a features list's name is, so its title isn't read for credits to tell which film it is."""
    rep = {"menu_found": {"feature": 55, "feature_name": "Secrets of the Furious Five",
                          "extras": [{"title": 56, "name": "Mash-Up of Blunders"}, {"title": 57, "name": ""}]}}
    assert scan.menu_named(rep) == {"Title 55": {"title": "Secrets of the Furious Five"},
                                    "Title 56": {"title": "Mash-Up of Blunders"}}
    assert scan.menu_named({"menu_found": {"feature": 3, "feature_name": ""}}) == {}


def test_the_disc_s_answer_is_a_guess_whatever_its_kind():
    """The credits' guesses keep the disc's own answer though its kind isn't the disc's (Rudolph's, a film, its
    special and a 47-minute documentary read as two episodes): the others only of the disc's kind."""
    rep = {"kind": "tv", "candidates": [
        {"kind": "movie", "name": "Rudolph the Red-Nosed Reindeer", "imdb_id": "tt0058536", "year": 1964, "runtime": 47},
        {"kind": "movie", "name": "Rudolph's Shiny New Year", "imdb_id": "tt0075154", "year": 1976, "runtime": 50},
        {"kind": "tv", "name": "A Show", "imdb_id": "tt0000001", "year": 1990, "runtime": 25}]}
    assert [g["name"] for g in scan.credits_guesses(rep)] == ["Rudolph the Red-Nosed Reindeer", "A Show"]


def test_a_blu_rays_menu_file_buttons_are_saved_to_look_at(tmp_path, monkeypatch):
    """The button pictures a Blu-ray's menu files were read by (code_table_film's crops) saved with the disc's menu
    pictures, each title's as a crawl's are for Edit titles: the whole picture its button, its words beside it."""
    from PIL import Image
    from disc_detective import menus
    monkeypatch.setattr(menus, "menu_dir", lambda h: str(tmp_path / h))
    crops = {"00260.mpls": Image.new("RGB", (321, 64)), "00378.mpls": Image.new("RGB", (100, 30))}
    got = scan.button_pictures(crops, {"00260.mpls": "Discover Blu-ray 3D With Timon & Pumbaa"}, "ABC")
    assert got["00260.mpls"] == {"image": str(tmp_path / "ABC" / "button_00260_mpls.png"), "rect": [0, 0, 321, 64],
                                 "button": [0, 0, 321, 64], "text": "Discover Blu-ray 3D With Timon & Pumbaa", "alone": True}
    assert got["00378.mpls"]["text"] == "" and os.path.isfile(got["00378.mpls"]["image"])
    assert scan.button_pictures(crops, {}, None) == {} and scan.button_pictures({}, {}, "ABC") == {}
