"""The scan with no window: scan.Scan runs every step a front end needs, and nothing of Tk comes with it."""
import os
import subprocess
import sys
import types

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
    argv = app.settings_cli({"tmdb_key": "k", "subdl_key": "s", "episode_order": "dvd", "menu_detect": True, "detect_in_scan": "weak",
                             "use_credits": False, "menu_every_title": True, "vlc": "C:/Program Files/VLC"})
    args = core.cli_args(argv)
    assert args.tmdb_key == "k" and args.subdl_key == "s" and args.episode_order == "dvd" and args.vlc == "C:/Program Files/VLC"
    assert core.scan_steps(args) == {"menus", "detect", "dialogue"} and args.detect_formats == ("DVD",)
    assert args.detect_when == "uncertain" and args.every_title
    assert "k" not in app.shown_cli(argv).split() and "***" in app.shown_cli(argv)
    # (and whatever line would write a key -- a message, its arguments, a library's error in a traceback: *** in
    # every handler's copy, the log files, the case notes, serve's notes alike)
    import logging
    monkeypatch.setattr(core, "_secrets", set())
    core.cli_args(["--tmdb-key", "eyJtmdbSECRET", "--gemini-key", "AIzaGEMINI42", "--subdl-key", "subdlSECRET9"])
    core.hide_secrets("short")                                            # (too short to be a key: left alone)
    monkeypatch.setattr(app, "SETTINGS", str(tmp_path / "settings.json"))
    app.save_settings({"tmdb_key": "fromSETTINGS1", "subdl_key": "fromSETTINGS2"})                      # (your Settings' keys, saved or loaded)
    assert {"eyJtmdbSECRET", "AIzaGEMINI42", "subdlSECRET9", "fromSETTINGS1", "fromSETTINGS2"} == core._secrets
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
    assert core.scan_steps(core.cli_args(app.settings_cli({}))) == {"menus", "dialogue", "credits"}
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

    def fake_rip(drive, rep, out, exe, job, extras=False, selected=None, reading_file=None, disc_gone=None,
                 library=None):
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
    assert eta.left(0, 0.0001) is None   # (too soon to say)
    now[0] += 300                        # (a quarter of the whole done in five minutes: fifteen to go)
    assert eta.left(0, 1 / 3) == 900


def test_a_rips_time_left_follows_its_speed_now():
    """Serenity's film in the Pioneer (2026-12-18): the drive read 3.5 times as fast by its middle as at its start,
    so the speed since the start told it 60-180% too long most of the way. The titles still to come go at the speed of
    the last RATE_WINDOW seconds instead: here, 2 s of film a second for five minutes, then 4 -- not the 3 of the
    whole."""
    from disc_detective import ripping
    now = [0.0]
    eta = ripping._Eta([{"seconds": 1800}, {"seconds": 1800}], clock=lambda: now[0])
    for t in range(0, 601, 10):
        now[0] = float(t)
        film = 2 * t if t <= 300 else 600 + 4 * (t - 300)
        eta.left(0, max(film, 1) / 1800)
    assert eta.left(1, 0.0) == 1800 // 4    # (the next title's 1800 s at 4 a second, not 600 s at the whole's 3)


def test_a_rips_time_left_follows_the_discs_speed_curve(monkeypatch):
    """A disc spun at one speed is read faster further out: its speed squared grows in step with what's read
    (Serenity's film: 5.4 at 2% done, 21.2 at 58%). Along that curve, its time left is right from a few minutes in,
    where the speed so far told it half as long again. Never faster than OUTER_SPEEDUP times the slowest seen: the
    curve can't run on past a disc's edge."""
    from disc_detective import ripping
    monkeypatch.setattr(ripping, "FALLS_AT_MOST", 1e9)      # (the curve's own time: easing has its test)
    a, b = 1e-6, 3e-6                   # (speed squared, in the film's fraction a second: 3 times as fast by the end)
    now, f, eta = [0.0], 0.0, ripping._Eta([{"seconds": 7000}], clock=lambda: now[0])
    while f < 0.15:
        now[0] += 0.5
        f += 0.5 * (a + b * f) ** 0.5
        left = eta.left(0, f)
    truth = ripping.curve_seconds((a, b), f, a ** 0.5)   # (its slowest: at its start)
    assert abs(left - truth) / truth < 0.03
    assert ripping.curve_seconds((a, 1.0), 0.0, 0.001) == pytest.approx(1 / (0.001 * ripping.OUTER_SPEEDUP))


def test_a_rips_time_left_turns_where_its_title_changes_layer(monkeypatch):
    """A two-layer disc's second layer is read from its edge back in: its speed falls from where the title changes
    layer as it rose before (Enchanted's DVD film from 50.7%, Serenity's from 63.2%). Unfolded, the curve ran on
    rising and told both films 10-25% short through their second half; folded at the turn the drive and Windows
    give (layers.turns_in), 1-2%."""
    from disc_detective import ripping
    monkeypatch.setattr(ripping, "FALLS_AT_MOST", 1e9)      # (the curve's own time: easing has its test)
    assert ripping.folded(0.3, [0.5]) == 0.3 and ripping.folded(0.8, [0.632]) == pytest.approx(0.464)
    assert ripping.folded(0.9, [0.4, 0.7]) == pytest.approx(0.3)      # (a 4K disc's three layers: out, in, out)
    a, b, turn = 1e-6, 3e-6, 0.5
    speed = lambda f: (a + b * ripping.folded(f, [turn])) ** 0.5
    told = {}
    for turns in ([turn], []):
        now, f = [0.0], 0.0
        eta = ripping._Eta([{"seconds": 7000, "turns": turns}], clock=lambda now=now: now[0])
        while f < 0.6:
            now[0] += 0.5
            f += 0.5 * speed(f)
            left = eta.left(0, f)
        told[bool(turns)] = left
    truth = ripping.curve_seconds((a, b), f, a ** 0.5, [turn])
    assert abs(told[True] - truth) / truth < 0.03
    assert (truth - told[False]) / truth > 0.15                       # (unfolded: well short)


def test_a_rips_time_left_eases_past_a_short_swing():
    """Batman Begins' 4K in the Pioneer (2026-12-18): a steady 17 MB/s, but its first minutes' fit told 40 min of
    58 left, then 51 again; Gladiator's extended cut ran 3-4 min short after a layer change. The time told falls at
    most FALLS_AT_MOST a second and rises at most RISES_AT_MOST, so a swing that short barely shows; a title's end
    is news, so the next one's time is told as it is."""
    from disc_detective import ripping
    assert ripping.eased(None, 500, 0) == 500
    assert ripping.eased(1000, 400, 10) == 1000 - 10 * ripping.FALLS_AT_MOST       # (a swing down: followed slowly)
    assert ripping.eased(1000, 1200, 10) == 1000 + 10 * ripping.RISES_AT_MOST      # (up: slowly too)
    assert ripping.eased(1000, 995, 10) == 995                                     # (within: as it is)
    now = [0.0]
    eta = ripping._Eta([{"seconds": 3600}, {"seconds": 600}], clock=lambda: now[0])
    told, done = [], 0.0
    for t in range(0, 900):                     # (2 s of film a second, but 6 for a minute at 300 s: a swing)
        now[0] = float(t)
        done += 6 if 300 <= t < 360 else 2
        left = eta.left(0, done / 3600)
        if left is not None:
            told.append(left)
    assert all(b - a >= -ripping.FALLS_AT_MOST - 1 for a, b in zip(told, told[1:]))   # (never faster: 1 s rounding)
    now[0] += 1                                 # (the next title's time: as it is, not eased)
    assert eta.left(1, 0.0) < told[-1] - 100


def test_a_rips_time_left_times_later_titles_by_where_they_sit():
    """Enchanted's DVD (2026-12-19): each title ripped at 0.21 MB/s per mm of radius, its extras in the middle at
    5.5 MB/s, its film out to the edge at 9.8 -- so the film told at the extras' pace in bytes came out 75% too long
    (by length it happened to fit). With each title's place on the disc (layers.spots) and its bytes, a title still to
    come is timed at the speed its places are read at: here one extra in the middle, the slope the radius gives (no
    two places apart yet to fit one). No place known: by length, as before; never bytes alone."""
    from disc_detective import ripping
    layer = 2_295_104
    film_at = [600_000 + 70_000 * k for k in range(20)]
    plan = [{"seconds": 120, "bytes": 60e6, "spots": [100_000] * 20}, {"seconds": 6400, "bytes": 5.7e9, "spots": film_at}]
    assert ripping.sizes(plan) == [120, 6400] and ripping.sizes(plan, layer) == [60e6, 5.7e9]
    assert ripping.sizes([plan[0], dict(plan[1], spots=[])], layer) == [120, 6400]
    now = [0.0]
    eta = ripping._Eta(plan, clock=lambda: now[0], layer=layer)
    for t in range(0, 31):                      # (the extra at 2 MB a second: 30 s)
        now[0] = float(t)
        eta.left(0, max(t, 0.5) / 30)
    rho = (ripping.OUTER_SPEEDUP ** 2 - 1) / layer
    a = 2e6 ** 2 / (1 + rho * 100_000)
    want = sum(5.7e9 / 20 / (a * (1 + rho * x)) ** 0.5 for x in film_at)
    assert eta.left(1, 0.0) == pytest.approx(want, abs=2)
    assert want < 0.6 * 5.7e9 / 2e6             # (not its bytes at the extra's pace)


def test_a_places_speed_stays_between_the_slowest_and_the_edges():
    """Serenity's 20 extras (2026-12-19): a line fitted to a few titles' speeds dipped below nothing near the disc's
    middle, and a title there was told 2.8 million minutes (eased away on screen, still wrong). A place's speed is kept
    between the slowest stretch's seen and OUTER_SPEEDUP times that, as along a title's own curve."""
    from disc_detective import ripping
    plan = [{"bytes": 1e8, "spots": [5e6] * 20}, {"bytes": 1e8, "spots": [9e6] * 20}, {"bytes": 1e8, "spots": [1e5] * 20}]
    places = ripping._Places(plan, 12_219_392)
    places.add(0, 0.0, 1.0, 10.0)                         # (10 and 20 MB a second: the line crosses zero near the middle)
    places.add(1, 0.0, 1.0, 5.0)
    places.fit()
    a, b = places.line
    assert a + b * 1e5 < 0
    assert places.seconds(2) == pytest.approx(10.0)      # (at the slowest title's speed, not a crawl)
    places.line = (1e18, 0.0)
    assert places.seconds(2) == pytest.approx(10.0 / ripping.OUTER_SPEEDUP)


def test_a_titles_part_way_spot_counts_for_what_is_left_of_it():
    """Batman 4K's film (2026-12-19): what's left of a title was added up spot by spot, the spot it was part way
    through counted whole: up to a twentieth of the film too much, told 3 min long for most of an hour."""
    from disc_detective import ripping
    places = ripping._Places([{"bytes": 2e9, "spots": [1e6] * 20}], 12_219_392)
    places.line = (1e14, 0.0)                              # (10 MB a second throughout: 200 s in all)
    assert places.seconds(0) == pytest.approx(200.0)
    assert places.seconds(0, 0.049) == pytest.approx(200.0 * 0.951)
    assert places.seconds(0, 0.75) == pytest.approx(50.0)


def test_a_places_slope_waits_for_stretches_spread_across_the_disc():
    """Batman 4K's film (2026-12-19): its first 5 minutes' stretches, a few percent of a layer from the disc's centre,
    six at 17.1 MB/s or so, then three a spot further out wobbling 17-19; fitted alone, that told the film's outer half
    1.7x as fast and the film 10 min short, on a drive reading 4K at one speed (its profile's slope 0). The profile's
    slope holds till stretches spread across the disc; their level counts at once."""
    from disc_detective import ripping
    plan = [{"bytes": 64e9, "spots": [7.9e5 + 1.57e6 * k for k in range(10)] + [1.54e7 - 1.57e6 * k for k in range(10)]}]
    places = ripping._Places(plan, 15_946_975, {"speed": 18.6e6, "slope": 0.0})
    for k, speed in enumerate((16.7, 17.1, 17.1, 17.1, 17.1, 17.1, 19.0, 17.0, 18.9)):
        at = 0.008 * k if k < 6 else 0.05 + 0.008 * (k - 6)       # (the first six at its first spot, then its second)
        places.add(0, at, at + 0.008, 64e9 * 0.008 / (speed * 1e6))
    places.fit()
    a, b = places.line
    assert b * 15_946_975 < 0.3 * a                      # (the outer edge under 14% faster, not 1.7x)
    assert places.seconds(0, 0.074) == pytest.approx(64e9 * 0.926 / 17.6e6, rel=0.08)    # (the pace does the rest)


def test_a_titles_time_left_keeps_to_its_place_past_the_drive_spinning_up():
    """Batman 4K's film (2026-12-19): the drive spun up over its first minute (8.5 MB/s, then 18 flat); the film's own
    speed curve, fitted to that, took the speed as still rising and told it 2-3 min short for minutes. The title
    ripping is told along its place, at the pace its last minutes kept to it, the first 30 s of it left out of both
    (the old way: 4% short at 5 min)."""
    from disc_detective import ripping
    size, layer = 20e9, 15_946_975
    plan = [{"bytes": size, "spots": [8e5 + 7.4e5 * k for k in range(20)]}]
    now = [0.0]
    eta = ripping._Eta(plan, clock=lambda: now[0], layer=layer, profile={"speed": 18.0e6, "slope": 0.0})
    eta.left(0, 0.0)
    now[0], done = 30.0, 1e-6                              # (MakeMKV's opening: 30 s)
    eta.left(0, done)
    for t in range(1, 421):                                # (7 min of ripping, told each second)
        speed = 12e6 + 6e6 * min(1.0, t / 30)             # (spinning up over 30 s, then 18 MB/s)
        done += speed / size
        now[0] = 30.0 + t
        left = eta.left(0, done)
        if t % 60 == 0:
            assert left == pytest.approx((1 - done) * size / 18e6, rel=0.015)


def test_a_stalled_stretch_isnt_the_drives_speed():
    """The Dark Knight Rises' Blu-ray (2026-12-20): the drive stalled twice ~35 s early in the film, retrying a damaged
    spot (MakeMKV's read errors). Fitted as the disc's speed there, its line read 3 MB/s at the centre and a slope 9x
    the drive's, the film told 9 min long and later 5 short. A stretch the rip stood still in for STALL_SECONDS is left
    out of the fit: the speed the drive reads at is kept (the old way: 9.4 MB/s at the centre here, not 12)."""
    from disc_detective import ripping
    size, layer = 38e9, 10_624_127
    spots = [1.5e5 + 5.2e5 * k for k in range(20)]
    plan = [{"bytes": size, "spots": spots}]
    now = [0.0]
    eta = ripping._Eta(plan, clock=lambda: now[0], layer=layer, profile={"speed": 12.0e6, "slope": 3.8e-7})
    eta.left(0, 0.0)
    now[0], done = 60.0, 1e-6                              # (MakeMKV's opening: a minute)
    eta.left(0, done)
    for t in range(1, 301):                                # (5 min of ripping, told each second)
        if not 40 <= t < 75 and not 100 <= t < 135:        # (still while it retries, twice; else as the profile says)
            done += 12e6 * (1 + 3.8e-7 * spots[int(done * 20)]) ** 0.5 / size
        now[0] = 60.0 + t
        eta.left(0, done)
    assert eta.places.line[0] ** 0.5 == pytest.approx(12e6, rel=0.05)
    assert eta.places.line[1] / eta.places.line[0] == pytest.approx(3.8e-7, rel=0.2)


def test_a_stall_holds_the_time_left_and_leaves_the_pace_alone():
    """The Dark Knight Rises' Blu-ray (2026-12-20) stalled 35-46 s at a time on a damaged spot, MakeMKV still telling
    the same fraction every few seconds. Its pace took them as the drive slowing: a 40 s stall in its 2-min window
    read the drive 1.5x slower, the time left climbing through the stall and staying high till it left the window.
    A stall is time nothing's ripped: the time left holds through it (its seconds added to the rip's), and the pace
    after it is the drive's, the same as a rip that never stalled."""
    from disc_detective import ripping
    size, spots = 38e9, [1.5e5 + 5.2e5 * k for k in range(20)]

    def run(stall):
        now, done, told = [0.0], 1e-6, {}
        eta = ripping._Eta([{"bytes": size, "spots": spots}], clock=lambda: now[0], layer=10_624_127,
                           profile={"speed": 12.0e6, "slope": 3.8e-7})
        eta.left(0, 0.0)
        now[0] = 60.0                                      # (MakeMKV's opening: a minute)
        eta.left(0, done)
        for step in range(1, 401):                         # (told each second; the drive slower than its profile)
            if stall and 200 <= step < 240:                # (still 40 s, retrying)
                now[0] += 1
                told[step] = eta.left(0, done)
                continue
            done += 0.8 * 12e6 * (1 + 3.8e-7 * spots[int(done * 20)]) ** 0.5 / size
            now[0] += 1
            told[step] = eta.left(0, done)
        return told

    calm, stalled = run(False), run(True)
    assert abs(stalled[239] - stalled[200]) <= 2           # (held through the stall)
    assert stalled[400] == pytest.approx(calm[360], rel=0.01)    # (the same fraction: the same time left)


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


def _quiet_scan(tmp_path, rep0, said):
    """A scan of rep0's disc with its steps after identify left out, what it tells kept in said (events and the
    steps run, in order)."""
    s = scan.Scan(core.cli_args(["--offline", "--db", str(tmp_path / "lib.sqlite")]),
                  events=lambda event, **d: said.append(event))
    s.identify = lambda drive, args, state=None: dict(rep0)
    s.title_cards = lambda drive, args, rep: None
    s.program_map = lambda drive, rep: None
    s.menu_style = lambda rep: None
    s.seen_before = lambda args, rep: said.append("seen_before")
    s.credits = lambda drive, args, rep: said.append("credits") or rep
    return s


def test_a_known_disc_is_told_at_once_and_the_scan_goes_on(tmp_path, monkeypatch):
    """Mulan BD, 2026-12-11: TheDiscDB knew the disc from its fingerprint, yet it showed 47 s later, after its
    cover's words, menus and the rest. A disc your case files or TheDiscDB name: "identified" with its report as
    soon as identify has it, its cover's words read after (cover_ocr_later), then the rest. A disc still being
    worked out: nothing early, its menus or credits may name it."""
    said = []
    monkeypatch.setattr(core, "ocr", lambda image: said.append("cover") or ["MULAN"])
    known = {"content_hash": "AB" * 16, "format": "Blu-ray", "kind": "movie", "path": str(tmp_path), "titles": [],
             "discdb": {"hit": {"title": "Mulan", "year": 1998}}, "labels": {}, "candidates": [], "facts": {},
             "cover": {"image": "cover.png"}, "cover_ocr": None, "cover_ocr_later": True}
    rep = _quiet_scan(tmp_path, known, said).run(str(tmp_path))
    order = [x for x in said if x in ("identified", "cover", "seen_before", "credits")]
    assert order == ["identified", "cover", "seen_before", "credits"]
    assert rep["cover_ocr"] == ["MULAN"] and rep["facts"]["cover_phrases"] == ["MULAN"] and "cover_ocr_later" not in rep
    said.clear()
    _quiet_scan(tmp_path, dict(known, discdb={"hit": None}, cover_ocr_later=False), said).run(str(tmp_path))
    assert "identified" not in said and "cover" not in said


def test_menu_files_follow_detect_titles(tmp_path, monkeypatch):
    """Mulan BD, 2026-12-11: its menu files' button pictures, read by OCR, took 13 s of every scan -- as long as a
    crawl, behind no setting. Since 2026-12-22 (the user's: file_reader_timing, ~1 s): a Blu-ray's menu files'
    plain words read in every scan, their pictures only as Detect titles is set; Detect titles asked reads them,
    pictures too, whichever reader's, the crawl only if they name nothing."""
    said = []
    monkeypatch.setattr(core, "same_disc", lambda root, h: True)
    rep0 = {"content_hash": "CD" * 16, "format": "Blu-ray", "kind": "movie", "path": str(tmp_path), "titles": [],
            "discdb": {"hit": {"title": "Mulan", "year": 1998}}, "labels": {}, "candidates": [], "facts": {}}
    s = _quiet_scan(tmp_path, rep0, said)
    s.bd_menus = lambda drive, args, rep, pictures=True: said.append(("files", pictures)) or True
    s.menu_files = lambda rep, pictures=True: said.append(("tv files", pictures))
    s.run(str(tmp_path))
    assert ("files", False) in said and ("tv files", False) in said      # (Detect titles not set: plain words)
    assert ("files", True) not in said and ("tv files", True) not in said
    said.clear()
    s.detect = lambda drive, args, rep: pytest.fail("crawled though its files named its titles")
    s.command("detect", str(tmp_path), state=dict(rep0))
    assert said.count(("files", True)) == 1 and "found" in said
    said.clear()
    s.bd_menus = lambda drive, args, rep, pictures=True: said.append("files") or False      # (no reader fits: the crawl)
    s.detect = lambda drive, args, rep: said.append("crawl") or rep
    s.command("detect", str(tmp_path), state=dict(rep0))
    assert [x for x in said if x in ("files", "crawl")] == ["files", "crawl"]


def test_plain_menu_files_open_no_picture_and_never_undo_a_label(tmp_path, monkeypatch):
    """2026-12-22: a scan with Detect titles off reads a Blu-ray's menu files' plain words, no picture opened (no
    read, no place for button pictures, no OCR dictionary). It names only titles nothing has labelled: Enchanted's
    deleted scene, named off its button's picture by an earlier Detect titles, keeps that name -- the plain
    words ("Lock Hair") never put it back."""
    import types
    from disc_detective import bdmenus
    given = []
    monkeypatch.setattr(bdmenus, "menu_project", lambda root: [])
    monkeypatch.setattr(bdmenus, "template_film", lambda root: ([], {}))
    for name in ("layout_film", "table_film", "code_table_film", "jive_film", "onq_film", "element_film",
                 "layers_film"):
        monkeypatch.setattr(bdmenus, name, lambda root, read, crops: ([], {}))
    monkeypatch.setattr(bdmenus, "wb_film", lambda root, read, crops, is_word=None: ([], {}))
    entries = [{"name": "FPL_MainFeature", "playlist": "00001.mpls", "fps": None, "seconds": None},
               {"name": "SF_DS_1", "playlist": "00008.mpls", "fps": None, "seconds": None},
               {"name": "SF_B_0", "playlist": "00002.mpls", "fps": None, "seconds": None}]

    def streams(root, read=None, crops=None):
        given.append((read, crops))
        return entries, {"00008.mpls": "Lock Hair", "00002.mpls": "Bloopers"}
    monkeypatch.setattr(bdmenus, "streams_film", streams)
    monkeypatch.setattr(bdmenus, "project_pieces", lambda titles, labels: {})
    monkeypatch.setattr(bdmenus, "project_play_alls", lambda titles, entries: [])
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: types.SimpleNamespace(close=lambda: None))
    s = scan.Scan()
    s.menu_dictionary = lambda rep, args, log: pytest.fail("the OCR's dictionary made with no picture to read")
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    h = "F7B687EB" + "0" * 24
    core.set_label(con, h, "00008.mpls", "Extra", "A Lock Of Prince Edward's Hair", source=core.LABEL_MENUS)
    rep = {"format": "Blu-ray", "content_hash": h, "kind": "movie", "candidates": [], "best_guess": "Enchanted (2007)",
           "discdb": {"hit": None}, "labels": core.get_labels(con, h),
           "titles": [{"id": "00001.mpls", "role": "feature", "duration": 7113, "clip_list": "00001"},
                      {"id": "00008.mpls", "role": "extra", "duration": 90, "clip_list": "00008"},
                      {"id": "00002.mpls", "role": "extra", "duration": 200, "clip_list": "00002"}]}
    s.bd_menus("E:\\", types.SimpleNamespace(library=con, imdb_dir=str(tmp_path)), rep, pictures=False)
    assert given == [(None, None)]
    saved = core.get_labels(con, h)
    assert saved["00008.mpls"]["title"] == "A Lock Of Prince Edward's Hair"
    assert "00008.mpls" not in (rep.get("detected") or {}) and "00002.mpls" in rep["detected"]
    con.close()


def test_a_blu_rays_button_pictures_get_the_proper_names_of_the_film_the_namer_has(monkeypatch, tmp_path):
    """The film's proper names (menus.film_name_words) for a Blu-ray's button pictures come from the film as the
    namer has it (scan.naming_film, the scan's best guess), as a crawled DVD's do -- not the IMDb match's name:
    Raiders of the Lost Ark, saved as "Indiana Jones and the Raiders of the Lost Ark", has Indiana and Jones
    (its hero's name) to give a capital to; the match's name has no word anyone in it is called."""
    import types
    from disc_detective import bdmenus, menus
    given = []
    monkeypatch.setattr(bdmenus, "menu_project", lambda root: [])
    monkeypatch.setattr(bdmenus, "template_film", lambda root: ([], {}))
    for name in ("layout_film", "table_film", "code_table_film", "jive_film", "onq_film", "element_film",
                 "layers_film"):
        monkeypatch.setattr(bdmenus, name, lambda root, read, crops: ([], {}))
    monkeypatch.setattr(bdmenus, "wb_film", lambda root, read, crops, is_word=None: ([], {}))

    def streams(root, read=None, crops=None):
        read("button picture")
        return [], {}
    monkeypatch.setattr(bdmenus, "streams_film", streams)
    monkeypatch.setattr(menus, "read_picture", lambda image, names, is_word, proper: given.append(proper) or "")
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: types.SimpleNamespace(close=lambda: None))
    s = scan.Scan()
    s.menu_dictionary = lambda rep, args, log: (None, lambda w, spelt=False: not spelt, ["Harrison Ford", "Indiana Jones"])
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    rep = {"format": "Blu-ray", "content_hash": "A" * 32, "kind": "movie", "candidates": [], "discdb": {"hit": None},
           "best_guess": "Indiana Jones and the Raiders of the Lost Ark (1981)", "match": {"name": "Raiders of the Lost Ark"},
           "labels": {}, "titles": [{"id": "00001.mpls", "role": "feature", "duration": 6900, "clip_list": "00001"}]}
    s.bd_menus("E:\\", types.SimpleNamespace(library=con, imdb_dir=str(tmp_path)), rep)
    assert given == [{"indiana": "Indiana", "jones": "Jones"}]
    con.close()

def test_a_step_with_no_state_keeps_its_case_files_open(monkeypatch):
    """A step asked for with no state handed in (credits E:\\): the disc identified first, a run within the step's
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
    # (its way there from the main menu, where the menu tree knows it: the picture window's "Main Menu › ..." line)
    got = scan.button_pictures(crops, {}, "ABC", {"00260.mpls": ["Bonus Features", "Sneak Peeks"]})
    assert got["00260.mpls"]["page_trail"] == ["Bonus Features", "Sneak Peeks"] and "page_trail" not in got["00378.mpls"]


def test_a_play_all_carries_its_menus_name_in_its_note():
    """Each play-all's name as its menus give it (its page's heading), after its note for its row in Edit titles
    (app.play_all_text); said again, replaced; a title that isn't a play-all left be."""
    titles = [{"id": "00317.mpls", "role": core.Role.PLAY_ALL, "note": "plays 00250.mpls, 00251.mpls"},
              {"id": "Title 5", "role": core.Role.PLAY_ALL, "note": "plays Title 6, Title 7"},
              {"id": "00250.mpls", "role": core.Role.EXTRA, "note": ""}]
    scan.name_play_alls(titles, {"00317.mpls": ("DeletedScene", "Deleted Scenes"), "Title 5": ("Extra", "Story With Intro"),
                                 "00250.mpls": ("Extra", "Pitch")})
    scan.name_play_alls(titles, {"00317.mpls": ("DeletedScene", "Deleted Scenes")})
    assert [t["note"] for t in titles] == ['plays 00250.mpls, 00251.mpls -- the menus call it "Deleted Scenes" (DeletedScene)',
                                           'plays Title 6, Title 7 -- the menus call it "Story With Intro" (Extra)', ""]


def test_a_named_play_alls_one_unnamed_piece_first_or_last_is_its_intro():
    """Toy Story's "Story With Intro" (00322): 00285, its 74-second intro, then three storyreels each named by a
    button. The intro, no button of its own, a piece of it. Not one in its middle, not its longest, not with two
    unnamed, nor a Play All its menus don't name."""
    def titles(first=74, note=' -- the menus call it "Story With Intro" (Extra)'):
        return [{"id": "00322.mpls", "role": core.Role.PLAY_ALL, "note": "plays ..." + note,
                 "parts": ["00285.mpls", "00286.mpls", "00287.mpls", "00288.mpls"]},
                {"id": "00285.mpls", "role": core.Role.EXTRA, "duration": first},
                {"id": "00286.mpls", "role": core.Role.EXTRA, "duration": 283},
                {"id": "00287.mpls", "role": core.Role.EXTRA, "duration": 282},
                {"id": "00288.mpls", "role": core.Role.EXTRA, "duration": 202}]
    named = {"00286.mpls", "00287.mpls", "00288.mpls"}
    ts = titles()
    scan.intro_pieces(ts, named)
    assert (ts[1]["role"], ts[1]["note"]) == (core.Role.SEGMENT, "part 1 of 4 of 00322.mpls, which plays it whole")
    for ts, mine in ((titles(first=300), named), (titles(note=""), named), (titles(), named - {"00288.mpls"}),
                     (titles(), {"00285.mpls", "00286.mpls", "00288.mpls"})):
        scan.intro_pieces(ts, mine)
        assert all(t["role"] == core.Role.EXTRA for t in ts[1:])


def test_an_extra_the_menus_list_is_one_however_short():
    """Aladdin's Song Selection: its 85-second "Arabian Nights" (00711), the menu's code listing it but no name read,
    an extra, yours to name, not junk; a card the menus' own (8 s), and a title they don't list, as they were."""
    titles = [{"id": "00711.mpls", "role": core.Role.JUNK, "duration": 85},
              {"id": "00809.mpls", "role": core.Role.JUNK, "duration": 8},
              {"id": "00020.mpls", "role": core.Role.JUNK, "duration": 60},
              {"id": "00713.mpls", "role": core.Role.JUNK, "duration": 40},
              {"id": "00723.mpls", "role": core.Role.JUNK, "duration": 40},
              {"id": "00040.mpls", "role": core.Role.JUNK, "duration": 59}]
    entries = [{"name": "SF_Extra_00711", "playlist": "00711.mpls", "unnamed": True},
               {"name": "SF_Extra_00809", "playlist": "00809.mpls", "unnamed": True},
               {"name": "SF_Extra_00713", "playlist": "00713.mpls"},                       # (named: "One Jump Ahead Reprise")
               {"name": "SF_Extra_00723", "playlist": "00723.mpls", "copy_of": "00713.mpls"},
               {"name": "SF_Sneak_Peeks_00040", "playlist": "00040.mpls"}]                # (an ad: hidden, as it was)
    scan.listed_extras(titles, entries)
    assert [t["role"] for t in titles] == [core.Role.EXTRA, core.Role.JUNK, core.Role.JUNK, core.Role.EXTRA,
                                           core.Role.EXTRA, core.Role.JUNK]
    assert titles[0]["note"] == "its menu's code lists it among the extras"
    assert titles[3]["note"] == "its menus list it among the extras"


def test_a_disc_with_only_its_film_is_said_so():
    """Mulan's 4K disc: the film, a copy of it, menu loops and short clips -- nothing for its menus to name, said so
    in the log, not left looking like a menu not read. An extra, or a long title the scan calls junk, and it isn't."""
    R = core.Role
    t = lambda role, secs: {"id": "x", "role": role, "duration": secs}
    disc = [t(R.FEATURE, 5271), t(R.DUPLICATE, 5271), t(R.LOOP, 14571), t(R.JUNK, 42), t(R.JUNK, 8)]
    assert scan.film_only(disc)
    assert not scan.film_only(disc + [t(R.EXTRA, 300)]) and not scan.film_only(disc + [t(R.JUNK, 600)])
    assert not scan.film_only([t(R.JUNK, 42)]) and not scan.film_only([])


def test_where_thediscdb_names_titles_otherwise_than_the_menus():
    """TheDiscDB and the disc's menus naming a title differently (Toy Story's): the film for one and not the other,
    or names that don't say the same; not TheDiscDB's section before the button's words, its own spelling, the
    film's name beside a dub's language, or a name one side leaves out. Three or more kept for Edit titles."""
    assert scan._names_agree("Hobbies", "Toy Story Treats: Hobbies")
    assert scan._names_agree("Galleries: Woody", "Gallery: Woody")
    assert scan._names_agree("Sing-Along: Oo-De-Lally", "Oo-De-Lally Sing-Along", "Robin Hood")    # (another order)
    assert not scan._names_agree("Sing-Along: Oo-De-Lally", "Oo-De-Lally Sing-Along Sing-Along")      # (each word counted)
    assert scan._names_agree("Parisian French", "Toy Story (French)", "Toy Story")
    assert not scan._names_agree("Hungarian", "Toy Story", "Toy Story")
    assert not scan._names_agree("Character Interview", "Publicity")
    hit = {"titles": [{"source": "00036.mpls", "item": {"type": "MainMovie", "title": "Toy Story"}},
                      {"source": "00151.mpls", "item": {"type": "MainMovie", "title": "Toy Story (French)"}},
                      {"source": "00302.m2ts", "item": {"type": "Extra", "title": "Toy Story Treats: Hobbies"}},
                      {"source": "00287.m2ts", "item": {"type": "Extra", "title": "\"The Chase\" Storyreel"}},
                      {"source": "00349.m2ts", "item": {"type": "Extra", "title": "Publicity"}},
                      {"source": "00350.m2ts", "item": {"type": "Extra", "title": "Posters"}}]}
    menus_ = lambda kind, name: {"type": kind, "title": name, "source": core.LABEL_MENUS}
    rep = {"best_guess": "Toy Story (1995)", "discdb": {"hit": hit},
           "titles": [{"id": "%05d.mpls" % n, "role": "extra", "clip_list": "%05d" % n} for n in (36, 151, 302, 287, 349, 350)],
           "labels": {"00036.mpls": menus_("MainMovie", "Hungarian"), "00151.mpls": menus_("MainMovie", "Parisian French"),
                      "00302.mpls": menus_("Extra", "Hobbies"), "00287.mpls": menus_("Extra", "Andy's New Toy Storyreel"),
                      "00349.mpls": menus_("Interview", "Character Interview"),
                      "00350.mpls": {"type": "Extra", "title": "My Own Name", "source": "user"}}}
    assert [tid for tid, _, _ in scan.discdb_disagreements(rep)] == ["00036.mpls", "00287.mpls", "00349.mpls"]
    scan.Scan.discdb_check(rep)
    assert rep["discdb_disagrees"] == ["00036.mpls", "00287.mpls", "00349.mpls"]
    assert rep["discdb_differs"]["00287.mpls"] == {"ours": {"type": "Extra", "title": "Andy's New Toy Storyreel"},
                                                   "theirs": {"type": "Extra", "title": "\"The Chase\" Storyreel"}}
    del rep["labels"]["00349.mpls"]
    scan.Scan.discdb_check(rep)
    assert "discdb_disagrees" not in rep
    assert sorted(rep["discdb_differs"]) == ["00036.mpls", "00287.mpls"]      # (each still marked by its title)
    # (the film the menus leave unnamed, TheDiscDB filling it in as it always does: no disagreement)
    rep["labels"]["00036.mpls"]["title"] = ""
    assert [tid for tid, _, _ in scan.discdb_disagreements(rep)] == ["00287.mpls"]
    del rep["labels"]["00287.mpls"]
    scan.Scan.discdb_check(rep)
    assert "discdb_differs" not in rep


def test_a_shorter_name_told_whole_by_thediscdbs_is_no_disagreement():
    """Enchanted (the user's, 2026-12-05): a name every word of which TheDiscDB's tells, in order ("Lock Hair" in "A
    Lock Of Prince Edward's Hair"), says the same: no disagreement. Every word in order counts: the start of one
    ("w/"), words run together ("DFiles"). A name another title's fits better isn't agreement; a tie ("Prince", in
    two titles) keeps its own. (Its names are its buttons' words since 2026-12-10, the notes only a dictionary.)"""
    assert scan.name_fit("Lock Hair", "A Lock Of Prince Edward's Hair") == 1
    assert scan.name_fit("Exit w/Twist", "Exit With A Twist") == 1
    assert scan.name_fit("DFiles Credits", "The D Files Interactive - credits") == 1
    assert scan.name_fit("Karate", "Leaving Karate") == 2
    assert scan.name_fit("Hair Lock", "A Lock Of Prince Edward's Hair") == 0          # (out of order)
    assert scan.name_fit("Andy's New Toy Storyreel", "\"The Chase\" Storyreel") == 0
    hit = {"titles": [{"source": "00008.m2ts", "item": {"type": "DeletedScene", "title": "A Lock Of Prince Edward's Hair"}},
                      {"source": "00010.m2ts", "item": {"type": "DeletedScene", "title": "I Am Not Waiting For My Prince"}},
                      {"source": "00111.m2ts", "item": {"type": "Other", "title": "The D Files Interactive - credits"}}]}
    rep = {"best_guess": "Enchanted (2007)", "discdb": {"hit": hit}, "content_hash": "e" * 32,
           "titles": [{"id": "%05d.mpls" % n, "role": "extra", "clip_list": "%05d" % n} for n in (8, 10, 111)]}
    rep["labels"] = {tid: {"type": "Extra", "title": n, "source": core.LABEL_MENUS}
                     for tid, n in (("00008.mpls", "Lock Hair"), ("00010.mpls", "Prince"), ("00111.mpls", "DFiles Credits"))}
    assert scan.discdb_disagreements(rep) == []
    rep["labels"]["00008.mpls"]["title"] = "Prince"              # (a run of words in 00008's and 00010's: a tie)
    assert scan.discdb_disagreements(rep) == []
    # (its words apart in its own, in a row in another's: that other title's name, a disagreement)
    hit["titles"].append({"source": "00013.m2ts", "item": {"type": "DeletedScene", "title": "Waiting Prince Reprise"}})
    rep["titles"].append({"id": "00013.mpls", "role": "extra", "clip_list": "00013"})
    rep["labels"]["00010.mpls"]["title"] = "Waiting Prince"
    assert [tid for tid, _, _ in scan.discdb_disagreements(rep)] == ["00010.mpls"]


def test_a_plural_in_thediscdbs_name_is_no_disagreement():
    """HP7 Part 2's Blu-ray (the user's, 2026-12-23): the menu files' "Costumes" was logged as a disagreement with
    TheDiscDB's "Deathly Hallows Costume Changes", though every word of ours is in theirs -- "costume" wasn't taken
    for "costumes". A word's plural is the word; another word still isn't ("Costume" in "Customs")."""
    assert scan.name_fit("Costumes", "Deathly Hallows Costume Changes") == 1
    assert scan.name_fit("Costume", "Deathly Hallows Costumes") == 1
    assert scan.name_fit("Costume", "Customs") == 0
    hit = {"titles": [{"source": "00212.m2ts", "item": {"type": "Extra", "title": "Deathly Hallows Costume Changes"}}]}
    rep = {"best_guess": "Harry Potter and the Deathly Hallows: Part 2 (2011)", "discdb": {"hit": hit},
           "titles": [{"id": "00212.mpls", "role": "extra", "clip_list": "00212"}],
           "labels": {"00212.mpls": {"type": "Extra", "title": "Costumes", "source": core.LABEL_MENUS}}}
    assert scan.discdb_disagreements(rep) == []


def test_thediscdbs_cleaner_name_is_kept_where_the_menus_read_the_same(monkeypatch):
    """HP7 Part 2's Blu-ray (the user's, 2026-12-23): Detect titles read its buttons' play icon into the names ("0
    Neville's Stand", "O harry returns TO HOGWARTS") and those replaced TheDiscDB's clean names. Where the two say
    the same, the cleaner is kept (name_quality: symbols, a lone letter before the words, mixed case); a real
    conflict, a tie, another type or your own label as they are, ours kept where ours is the cleaner, and where
    theirs adds words (Toy Story's "Professor Rex", their "Toy Story Treats: Professor Rex": button names as is)."""
    from disc_detective import name_quality
    assert name_quality.junk("O harry returns TO HOGWARTS") == 2 and name_quality.junk("Harry Returns to Hogwarts") == 0
    assert name_quality.junk("\u2460 the Room of Requirement Set") == 1 and name_quality.junk("A Lock of Hair") == 0
    assert name_quality.junk("HArRy") == 1 and name_quality.junk("McDonald's DVD Extras") == 0
    assert name_quality.junk("Toy Story 2 Trailer") == 0                # (a number in the name is the name's)
    item = lambda n, kind, title: {"source": "%05d.m2ts" % n, "item": {"type": kind, "title": title}}
    hit = {"titles": [item(217, "Extra", "Neville's Stand"), item(213, "Extra", "Harry Returns to Hogwarts"),
                      item(214, "Extra", "The Hogwarts Shield"), item(216, "Extra", "Publicity"),
                      item(218, "Extra", "\u25c6 Molly Takes Down Bellatrix \u00bb"), item(219, "Extra", "Final Farewells"),
                      item(220, "DeletedScene", "Play All"), item(215, "Extra", "Toy Story Treats: Professor Rex")]}
    menus_ = lambda title, kind="Extra": {"type": kind, "title": title, "source": core.LABEL_MENUS}
    rep = {"best_guess": "Harry Potter and the Deathly Hallows: Part 2 (2011)", "discdb": {"hit": hit},
           "content_hash": "c" * 32,
           "titles": [{"id": "%05d.mpls" % n, "role": "extra", "clip_list": "%05d" % n} for n in range(213, 221)],
           "labels": {"00217.mpls": menus_("0 Neville's Stand"), "00214.mpls": menus_("The Hogwarts Shield"),
                      "00216.mpls": menus_("0 Character Interview"), "00218.mpls": menus_("Molly Takes Down Bellatrix"),
                      "00219.mpls": {"type": "Extra", "title": "0 Final Farewells", "source": "user"},
                      "00220.mpls": menus_("O Play All"), "00215.mpls": menus_("ProFessor Rex")},
           "detected": {"00213.mpls": {"type": "Extra", "title": "O harry returns TO HOGWARTS"}}}
    saved = []
    monkeypatch.setattr(core, "set_label", lambda con, h, tid, *a, **k: saved.append((tid, a[1], k.get("source"))))
    assert scan.keep_cleaner_names(rep, con="library") == ["00213.mpls", "00217.mpls"]
    assert rep["labels"]["00217.mpls"]["title"] == "Neville's Stand" and rep["labels"]["00217.mpls"]["read"] == "0 Neville's Stand"
    assert rep["detected"]["00213.mpls"]["title"] == "Harry Returns to Hogwarts"
    assert saved == [("00217.mpls", "Neville's Stand", core.LABEL_MENUS)]          # (the library's label too)
    assert rep["labels"]["00216.mpls"]["title"] == "0 Character Interview"            # (a real conflict: ours)
    assert rep["labels"]["00214.mpls"]["title"] == "The Hogwarts Shield"              # (a tie)
    assert rep["labels"]["00218.mpls"]["title"] == "Molly Takes Down Bellatrix"       # (ours the cleaner)
    assert rep["labels"]["00219.mpls"]["title"] == "0 Final Farewells"                # (yours)
    assert rep["labels"]["00220.mpls"]["title"] == "O Play All"                       # (another type)
    assert rep["labels"]["00215.mpls"]["title"] == "ProFessor Rex"     # (theirs adds words: the button's are its name)
    assert scan.keep_cleaner_names(rep) == []                                          # (done once)


def test_the_menus_dictionary_with_the_films_people_still_answers_spellings(monkeypatch):
    """The Blu-ray menu-file readers' dictionary adds the film's people's names to the titles' words; its wrapper
    took a word alone, so asking how titles spell a word ("TaKes": menus._stray_capitals_fixed) failed there and the
    misread capital stayed. Spellings go to the titles' dictionary; plain words still count the people's."""
    from disc_detective import menus
    asked = []
    titles = lambda w, spelt=False: asked.append((w, spelt)) or (not spelt and w.lower() == "takes")
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: object())
    monkeypatch.setattr(core, "title_words", lambda con: titles)
    monkeypatch.setattr(scan.Scan, "film_people", staticmethod(lambda rep, args: (["Pete Docter"], {"docter"})))
    _con, is_word, _names = scan.Scan.menu_dictionary({}, types.SimpleNamespace(imdb_dir="x"), lambda m: None)
    assert is_word("Docter") and is_word("takes") and not is_word("TaKes", spelt=True)
    assert asked[-1] == ("TaKes", True)
    assert menus.tidy_reading("Buzz TaKes Manhattan", is_word) == "Buzz Takes Manhattan"


def test_the_film_in_each_of_its_menus_languages(monkeypatch):
    """Toy Story's six features, the film in each language its menus offer (bdmenus' entries, "spoken" and the
    audio stream the menu plays it in): the menus' film the feature, the scan's pick (00035, Flemish) a version, its
    name for the film moving with it; each dub's audio its own (Dutch and Flemish both "nl", the menu's streams 4 and
    6); one in a language not watched here waits under Show more and isn't ripped unless ticked, its rip a Plex
    edition with its own audio the default."""
    from disc_detective import app, i18n, plan
    from disc_detective.kinds import Role
    monkeypatch.setattr(i18n, "system_languages", lambda: ["en_GB"])
    for v in ("LANGUAGE", "LC_ALL", "LANG"):
        monkeypatch.delenv(v, raising=False)
    audio = [{"lang": "en", "codec": "DTS-HD MA", "pid": 0x1100}, {"lang": "en", "codec": "AC3", "pid": 0x1101},
             {"lang": "fr", "codec": "DTS", "pid": 0x1102}, {"lang": "nl", "codec": "DTS", "pid": 0x1103},
             {"lang": "hu", "codec": "AC3", "pid": 0x1104}, {"lang": "nl", "codec": "AC3", "pid": 0x1106}]
    title = lambda tid, role: {"id": tid, "role": role, "duration": 4887, "note": "", "audio": list(audio),
                               "clip_list": "00401,00402"}
    rep = {"format": "Blu-ray", "content_hash": "a" * 32, "kind": "movie",
           "titles": [title("00150.mpls", Role.VERSION), title("00152.mpls", Role.VERSION),
                      title("00035.mpls", Role.FEATURE), title("00036.mpls", Role.VERSION)],
           "candidates": [{"kind": "movie", "name": "Toy Story", "year": 1995, "imdb_id": "tt0114709", "score": 100}],
           "plex_names": ["00035.mpls     -> Toy Story (1995) {imdb-tt0114709}/Toy Story (1995).mkv"]}
    entries = [{"name": "FPL_MainFeature", "playlist": "00150.mpls", "spoken": "English", "audio": 1},
               {"name": "FPL_Feature_00152", "playlist": "00152.mpls", "language": "Dutch", "spoken": "Dutch", "audio": 4},
               {"name": "FPL_Feature_00035", "playlist": "00035.mpls", "language": "Flemish", "spoken": "Flemish", "audio": 6},
               {"name": "FPL_Feature_00036", "playlist": "00036.mpls", "language": "Hungarian", "spoken": "Hungarian"}]
    scan.film_languages(rep, entries)
    by = {t["id"]: t for t in rep["titles"]}
    assert [by[t]["role"] for t in ("00150.mpls", "00152.mpls", "00035.mpls", "00036.mpls")] == [
        Role.FEATURE, Role.VERSION, Role.VERSION, Role.VERSION]
    assert by["00035.mpls"]["note"] == "the film in Flemish (its menu's code says)"
    assert rep["plex_names"] == ["00150.mpls     -> Toy Story (1995) {imdb-tt0114709}/Toy Story (1995).mkv"]
    assert by["00150.mpls"]["spoken"] == {"language": "English", "code": "en", "audio": 0, "dub": False}
    assert [by[t]["spoken"]["audio"] for t in ("00152.mpls", "00035.mpls", "00036.mpls")] == [3, 5, 4]
    # (an ad in a language, a Sneak Peeks list's copy -- Finding Nemo's: its language, aside as a dub is, still an ad)
    rep["titles"].append(dict(title("00278.mpls", Role.JUNK), duration=85))
    scan.film_languages(rep, [{"name": "SF_Sneak_Peeks_00278", "playlist": "00278.mpls", "language": "French",
                               "spoken": "French", "under": "Sneak Peeks", "played": True}])
    ad = rep["titles"][-1]
    assert ad["role"] == Role.JUNK and ad["spoken"]["code"] == "fr" and core.language_aside(ad, rep, "en")
    rep["titles"].pop()
    # (Hungarian: no stream from the menu, the playlist's one "hu" -- a language two share, none)
    assert [app.spoken_pid(by[t]) for t in ("00150.mpls", "00035.mpls", "00036.mpls")] == [0x1100, 0x1106, 0x1104]
    # one language in the rip plan: this computer's, as a player's settings -- English; the dubs under Show more,
    # not ripped unless ticked (a dub labelled MainMovie, a feature once labels are applied, all the same)
    assert core.rip_language(rep) == "en"
    by["00035.mpls"]["role"] = Role.FEATURE
    assert [core.language_aside(by[t], rep, "en") for t in ("00150.mpls", "00035.mpls")] == [False, True]
    by["00035.mpls"]["role"] = Role.VERSION
    assert app.under_more(Role.VERSION, "MainMovie", False, True) and not app.under_more(Role.VERSION, "MainMovie", False)
    titles = plan.preview_titles(rep)
    assert [p["title_id"] for p in plan.plan_rip(rep, titles, False)] == ["00150.mpls"]
    rep["labels"] = {"00035.mpls": {"type": "MainMovie", "title": "Flemish"}, "00152.mpls": {"type": "MainMovie", "title": "Dutch"}}
    picked = {p["title_id"]: p for p in plan.plan_rip(rep, titles, False, selected={"00150.mpls", "00035.mpls", "00152.mpls"})}
    assert picked["00035.mpls"]["dest"].endswith("Toy Story (1995) {edition-Flemish}.mkv")
    # (the rips as MakeMKV makes them: which audio plays, the player's choice)
    assert not any("audio" in p or "subs" in p for p in picked.values())
    # a Dutch computer: Dutch the plan's language -- the Dutch and Flemish dubs ticked (both Dutch), the film aside
    monkeypatch.setattr(i18n, "system_languages", lambda: ["nl_NL"])
    assert [core.language_aside(by[t], rep, core.rip_language(rep)) for t in
            ("00150.mpls", "00152.mpls", "00035.mpls", "00036.mpls")] == [True, False, False, True]
    # a German one: no German version, so the film kept, every dub aside
    monkeypatch.setattr(i18n, "system_languages", lambda: ["de_DE"])
    assert [core.language_aside(by[t], rep, core.rip_language(rep)) for t in
            ("00150.mpls", "00152.mpls", "00036.mpls")] == [False, True, True]
    # original languages preferred (the rip menu's setting): the film's own, where TMDB says -- else this computer's
    monkeypatch.setattr(i18n, "system_languages", lambda: ["en_GB"])
    rep["original_language"] = "hu"
    assert (core.rip_language(rep), core.rip_language(rep, original=True)) == ("en", "hu")
    assert [p["title_id"] for p in plan.plan_rip(rep, titles, False, original=True)] == ["00036.mpls"]
    del rep["original_language"]
    assert core.rip_language(rep, original=True) == "en"


def test_the_films_language_versions_by_the_words_on_their_own_pieces(monkeypatch):
    """Finding Nemo's Blu-ray: 00800, 00802 and 00803 the film but for their title cards and credits (core.own_pieces).
    Each one's language the words only it shows (presents / présente, un film de / presenta una película de): the
    film English, the others French and Spanish, aside on an English computer. The title itself needn't be read
    (Toy Story's says Toy Story in every language). Words no language's, but words enough: another language, not
    known; one language read, or none known: left as versions (the user's, 2026-12-07)."""
    from disc_detective import i18n, scan
    from disc_detective.kinds import Role
    monkeypatch.setattr(scan, "menu_languages", lambda drive, rep: {})      # (no table in its menu's code)
    assert scan.text_language({"presente", "un", "pixar", "nemo"}) == ("fr", ["presente", "un"])
    assert scan.text_language({"pelicula", "presenta", "una"})[0] == "es"
    assert scan.text_language({"pixar", "nemo"}) == (None, [])
    assert scan.text_language({"la"}) == (None, [])                       # (French, Spanish, Italian alike)
    assert scan.own_words({"presente", "un", "nemo"}, {"presents", "nemo"}) == {"presente", "un"}
    assert scan.own_words({"pictvres", "zorglub"}, {"pictures"}, slips=True) == {"zorglub"}
    au = [{"lang": "en", "pid": 0x1100}, {"lang": "en", "pid": 0x1101}, {"lang": "fr", "pid": 0x1103},
          {"lang": "es", "pid": 0x1104}]

    def disc(cards):
        ts = [{"id": "00800.mpls", "role": Role.FEATURE, "audio": au, "own_pieces": [[1, 2, 1, "00872", 0, 45000 * 52, 0, 52]]},
              {"id": "00802.mpls", "role": Role.VERSION, "audio": au, "local_of": "00800.mpls", "note": "",
               "own_pieces": [[1, 2, 1, "00878", 0, 45000 * 52, 0, 52]]},
              {"id": "00803.mpls", "role": Role.VERSION, "audio": au, "local_of": "00800.mpls", "note": "",
               "own_pieces": [[1, 2, 1, "00879", 0, 45000 * 52, 0, 52]]}]
        rep = {"path": "E:\\", "format": "Blu-ray", "titles": ts}
        s = scan.Scan()
        monkeypatch.setattr(s, "bd_disc", lambda rep: None)
        monkeypatch.setattr(s, "piece_words", lambda rep, m, seg, *a: set(cards[seg[0]].split()))
        s.title_cards("E:\\", None, rep)
        return {t["id"]: t for t in ts}
    by = disc({"00872": "walt disney pictures presents a pixar animation studios film finding nemo",
               "00878": "walt disney pictures presente un film de pixar animation studios trouver nemo",
               "00879": "walt disney pictures presenta una pelicula de pixar animation studios buscando nemo"})
    assert [by[t]["spoken"]["code"] for t in ("00800.mpls", "00802.mpls", "00803.mpls")] == ["en", "fr", "es"]
    assert by["00802.mpls"]["spoken"]["audio"] == 2 and by["00802.mpls"]["spoken"]["dub"]
    assert by["00800.mpls"]["spoken"]["audio"] == 0 and not by["00800.mpls"]["spoken"]["dub"]
    assert by["00800.mpls"]["role"] == Role.FEATURE and "French" in by["00802.mpls"]["note"]
    rep = {"titles": list(by.values())}
    monkeypatch.setattr(i18n, "system_languages", lambda: ["en_US"])
    assert [core.language_aside(by[t], rep, core.rip_language(rep)) for t in
            ("00800.mpls", "00802.mpls", "00803.mpls")] == [False, True, True]
    # words of no language known on one: another language, unless one audio language is left for it
    by = disc({"00872": "walt disney pictures presents a pixar film", "00878": "walt disney pictures zorglub vlaxt pixar",
               "00879": "walt disney pictures presenta una pelicula pixar"})
    # (its language the one audio language no version has: French)
    assert by["00802.mpls"]["spoken"]["code"] == "fr" and "only audio language left" in by["00802.mpls"]["note"]
    assert [by[t]["spoken"]["code"] for t in ("00800.mpls", "00803.mpls")] == ["en", "es"]
    # none known: as they were
    by = disc({"00872": "pixar nemo", "00878": "pixar zorglub vlaxt", "00879": "pixar nemo"})
    assert not any(t.get("spoken") for t in by.values())
    # a dub whose own piece is its credits' card after the film's credits (Toy Story's Hungarian: 22 s longer, its
    # opening the English one): its card read, not the credits it shares with another dub
    # (Toy Story's: the English opening shared by the film and the Hungarian, the Dutch its own; the dubs' credits
    # one piece, their cards each its own; the Hindi card in English, a dub's: another language, not a second English)
    au = [{"lang": "en", "pid": 0x1100}, {"lang": "nl", "pid": 0x1103}, {"lang": "hu", "pid": 0x1104},
          {"lang": "nl", "pid": 0x1105, "name": "Flemish"}, {"lang": "hi", "pid": 0x1106}]
    film = {"id": "00150.mpls", "role": Role.FEATURE, "audio": au,
            "own_pieces": [[1, 2, 1, "00405", 0, 45000 * 134, 0, 134], [5, 6, 5, "00410", 0, 45000 * 25, 0, 25]]}
    hu = {"id": "00036.mpls", "role": Role.VERSION, "audio": au, "local_of": "00150.mpls", "note": "",
          "own_pieces": [[5, 6, 5, "00539", 0, 45000 * 24, 0, 24], [5, 6, 6, "00554", 0, 45000 * 24, 0, 24]]}
    nl = {"id": "00152.mpls", "role": Role.VERSION, "audio": au, "local_of": "00150.mpls", "note": "",
          "own_pieces": [[1, 2, 1, "00505", 0, 45000 * 134, 0, 134], [5, 6, 5, "00539", 0, 45000 * 24, 0, 24],
                         [5, 6, 6, "00541", 0, 45000 * 24, 0, 24]]}
    hi = {"id": "00037.mpls", "role": Role.VERSION, "audio": au, "local_of": "00150.mpls", "note": "",
          "own_pieces": [[5, 6, 5, "00539", 0, 45000 * 24, 0, 24], [5, 6, 6, "00556", 0, 45000 * 22, 0, 22]]}
    words = {"00405": "walt disney pictures presents a pixar animation studios film",
             "00505": "walt disney pictures presenteert een film van pixar animation studios", "00410": "pixar",
             "00539": "pixar animation studios", "00554": "magyar hangok szinkronrendezo forditas",
             "00541": "nederlandse stemmen vertaling regie",
             "00556": "cast woody kishore bhatt dub studio sound vision india director writer translator"}
    s = scan.Scan()
    monkeypatch.setattr(s, "bd_disc", lambda rep: None)
    monkeypatch.setattr(s, "piece_words", lambda rep, m, seg, *a: set(words[seg[0]].split()))
    rep = {"path": "E:\\", "format": "Blu-ray", "original_language": "en", "titles": [hu, film, nl, hi]}
    hu["role"], film["role"], hu["local_of"] = Role.FEATURE, Role.VERSION, None      # (the scan's pick: the Hungarian)
    for t in (film, nl, hi):
        t["local_of"] = "00036.mpls"
    hu["own_pieces"] = [[1, 2, 1, "00405", 0, 45000 * 134, 0, 134], [5, 6, 5, "00539", 0, 45000 * 24, 0, 24],
                        [6, 7, 6, "00554", 0, 45000 * 24, 0, 24]]
    film["own_pieces"] = [[5, 7, 5, "00410", 0, 45000 * 25, 0, 25]]
    nl["own_pieces"] = [[1, 2, 1, "00505", 0, 45000 * 134, 0, 134], [6, 7, 6, "00541", 0, 45000 * 24, 0, 24]]
    hi["own_pieces"] = [[6, 7, 6, "00556", 0, 45000 * 22, 0, 22]]
    s.title_cards("E:\\", None, rep)
    # (the Hindi card in English, a dub's: not a second English; its audio language the one no version has: Hindi)
    assert [t["spoken"]["code"] for t in (film, hu, nl, hi)] == ["en", "hu", "nl", "hi"]
    assert film["role"] == Role.FEATURE and hu["role"] == Role.VERSION          # (the film: its original language's)
    assert hi["spoken"]["dub"] and "Hindi" in hi["note"] and hi["spoken"]["audio"] == 4
    # a card that says Flemish ("Vlaamse cast"): the Flemish, its track the one named so
    assert scan.card_spoken(nl, "nl", ["vlaamse"], "en", "Flemish")["audio"] == 3
    assert scan.card_spoken(nl, "nl", ["vlaamse"], "en", "Flemish")["language"] == "Flemish"
    assert scan.card_spoken(nl, "nl", ["nederlandse"], "en")["audio"] is None       # (two Dutch tracks: which unknown)
    # the credits scan off: nothing read, each version another language where its own pieces play
    for t in (film, hu, nl, hi):
        t.pop("spoken", None)
    hu["role"], film["role"], nl["own_at"] = Role.FEATURE, Role.VERSION, 4865
    s = scan.Scan()
    s.steps = s.steps - {"credits"}
    monkeypatch.setattr(s, "piece_words", lambda *a: pytest.fail("read with the credits scan off"))
    s.title_cards("E:\\", None, rep)
    assert nl["spoken"]["unread"] and nl["spoken"]["at"] == 4865 and "another language at 1:21:05?" in nl["note"]
    assert core.language_aside(nl, rep, "en") and not core.language_aside(hu, rep, "en")
    # its menu's code's table naming each one's language (bdmenus.code_table: Finding Nemo's, Toy Story's): that,
    # nothing read, the credits scan on or off; the stream its menu plays (Toy Story's Dutch and Flemish both "nl")
    for t in (film, hu, nl, hi):
        t.pop("spoken", None)
    hu["role"], film["role"] = Role.FEATURE, Role.VERSION
    monkeypatch.setattr(scan, "menu_languages", lambda drive, rep: {
        "00150.mpls": ("English", 1), "00036.mpls": ("Hungarian", 3), "00152.mpls": ("Flemish", 4),
        "00037.mpls": ("Hindi", 5)})
    s.title_cards("E:\\", None, rep)
    assert [t["spoken"]["language"] for t in (film, hu, nl, hi)] == ["English", "Hungarian", "Flemish", "Hindi"]
    assert film["role"] == Role.FEATURE and hu["role"] == Role.VERSION          # (the film: its original language's)
    assert nl["spoken"]["audio"] == 3 and nl["spoken"]["code"] == "nl" and "menu's code says" in nl["note"]


def test_a_films_preview_is_heard_in_your_language_or_its_own_with_the_setting(monkeypatch, tmp_path):
    """La Vita è Bella: one title, Italian and English audio. Its preview in English, this computer's, as a player
    set to English plays it; with "Foreign films and shows in their original language" in Italian, TMDB's word for
    it (asked once, kept in your case files). VLC told the language, its own pick where the title has none."""
    from disc_detective import app, i18n, menus
    from disc_detective.kinds import Role
    monkeypatch.setattr(i18n, "system_languages", lambda: ["en_US"])
    asked = []
    monkeypatch.setattr(core, "tmdb_get", lambda key, path, **k: asked.append(path) or
                        {"movie_results": [{"id": 637, "original_language": "it"}]})
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    assert core.original_language(con, "tt0118799", "key") == "it"
    assert core.original_language(con, "tt0118799", None) == "it" and asked == ["/find/tt0118799"]   # (kept)
    assert core.original_language(con, "tt0000001", None) is None                                  # (no key)
    con.close()
    t = {"id": "00800.mpls", "role": Role.FEATURE, "audio": [{"lang": "it", "pid": 0x1100}, {"lang": "en", "pid": 0x1101}]}
    rep = {"original_language": "it", "titles": [t]}
    assert app.spoken_pid(t, core.rip_language(rep)) == 0x1101
    assert app.spoken_pid(t, core.rip_language(rep, original=True)) == 0x1100
    assert app.spoken_pid(t, "ja") is None                       # (no track in it: the player's own pick)
    # (VLC: DVDs, and a Blu-ray without ffplay -- a dub in its own language)
    assert app.preview_language(t, "en") == "en"
    assert app.preview_language(dict(t, spoken={"code": "hu", "dub": True}), "en") == "hu"
    assert menus.vlc_audio("en") == ["--audio-language=en"] and menus.vlc_audio(None) == []
    # its subtitles in this computer's language (English here, even heard in Italian): only their forced lines shown
    t["subs"] = [{"lang": "it", "pid": 0x1200}, {"lang": "en", "pid": 0x1201}, {"lang": "en", "pid": 0x1202}]
    assert app.forced_pid(t) == 0x1201
    monkeypatch.setattr(i18n, "system_languages", lambda: ["ja_JP"])
    assert app.forced_pid(t) is None and app.forced_pid({}) is None   # (none in it: subtitles off)


def test_a_shows_preview_follows_the_language_setting(monkeypatch):
    """An anime (the user's, 2026-12-05: many watch it in Japanese): its episodes previewed in English, this
    computer's, or Japanese with original languages preferred; the rips as MakeMKV makes them either way."""
    from disc_detective import app, i18n, plan
    from disc_detective.kinds import Role
    monkeypatch.setattr(i18n, "system_languages", lambda: ["en_US"])
    ep = {"id": "00001.mpls", "role": Role.EPISODE, "duration": 1440, "note": "", "episode_index": 1, "clip_list": "00001",
          "audio": [{"lang": "ja", "pid": 0x1100}, {"lang": "en", "pid": 0x1101}], "subs": [{"lang": "en"}]}
    rep = {"format": "Blu-ray", "content_hash": "c" * 32, "kind": "tv", "original_language": "ja", "titles": [ep],
           "candidates": [{"kind": "tv", "name": "Cowboy Bebop", "year": 1998, "imdb_id": "tt0213338", "score": 100}]}
    assert [app.spoken_pid(ep, core.rip_language(rep, o)) for o in (False, True)] == [0x1101, 0x1100]
    for o in (False, True):
        assert not any("audio" in p or "subs" in p for p in plan.plan_rip(rep, plan.preview_titles(rep), False, original=o))


def test_the_shows_original_language_is_looked_up_too(monkeypatch):
    from disc_detective import core
    monkeypatch.setattr(core, "original_language", lambda con, imdb_id, key=None, online=True: "ja" if key else None)
    args = type("A", (), {"library": None, "tmdb_key": "k", "offline": False})()
    rep = {"candidates": [{"kind": "tv", "name": "Cowboy Bebop", "imdb_id": "tt0213338", "score": 100}]}
    monkeypatch.setattr(core, "adopt_guess", lambda c: True)
    scan.Scan.film_language(args, rep)
    assert rep["original_language"] == "ja"


def test_the_report_says_each_titles_name_from_its_label():
    """The command line's report: a title named by a label shows its name -- 'from the menus: Extra "Arabian
    Nights"' for the bare "from the menus: Extra" a label's role leaves, after the scan's own note otherwise
    ("same video as ..."); a name the note already says (TheDiscDB's, a Play All the menus call so), or none,
    the note alone. Another disc's and your own labels likewise."""
    said = lambda note, my: core.label_said({"note": note}, my)
    menus = lambda title, kind="Extra": {"type": kind, "title": title, "source": core.LABEL_MENUS}
    assert said("from the menus: Extra", menus("Arabian Nights")) == 'from the menus: Extra "Arabian Nights"'
    assert said(None, menus("Genie 101")) == 'from the menus: Extra "Genie 101"'
    assert said("same video as 00800.mpls", menus("Aladdin", "MainMovie")) == \
        'same video as 00800.mpls -- from the menus: MainMovie "Aladdin"'
    assert said("TheDiscDB: Classic Bonus Preview", menus("Classic Bonus Preview")) == "TheDiscDB: Classic Bonus Preview"
    assert said("from the menus: MainMovie", menus(None, "MainMovie")) == "from the menus: MainMovie"
    assert said("", None) == ""
    assert said("", {"type": "Extra", "title": "Outtakes", "source": core.LABEL_SEEN}) == \
        'as on another disc: Extra "Outtakes"'
    assert said("your label: Extra", {"type": "Extra", "title": "Outtakes", "source": "user"}) == \
        'your label: Extra "Outtakes"'


def test_a_copy_of_the_film_waits_under_show_more_whatever_its_down_as():
    """The Matrix (Blu-ray): 00000 and 00004 the same video, yours 00000 the film, 00004 its copy -- but TheDiscDB
    calls 00004 the main movie, and a main movie was always in view: the copy sat second in Edit titles, before
    the extras, and would count UNCONFIRMED. A copy waits under Show more whatever it's down as."""
    from disc_detective import app
    from disc_detective.kinds import Role
    assert app.under_more(Role.DUPLICATE, "MainMovie", False) and app.under_more(Role.DUPLICATE, "Episode", True)
    assert not app.under_more(Role.FEATURE, "MainMovie", False) and not app.under_more(Role.EPISODE, "Episode", False)


# ---- the dialogue, compared (dialogue.py) ----------------------------------------------------------------------

def talking(monkeypatch, tmp_path, verdicts=None, picks=None, *words):
    """A scan with a SubDL key whose titles' dialogue is made up: verdicts {imdb id: share} (dialogue.Check.film's),
    picks what its episodes are. (scan, what's asked: films compared and identify's settings)."""
    from disc_detective import dialogue
    s = scan.Scan(core.cli_args(["--subdl-key", "k" * 12, "--imdb-dir", str(tmp_path)] + list(words)))
    s.vlc, s.disc_gone = lambda: "vlc", lambda drive: False
    asked = {"films": [], "identified": [], "closed": 0}

    class Talk:
        def __init__(self):
            self.judged, self.packs, self.parts = {}, {}, {}

        def film(self, title, films, check=None):
            for f in films:
                asked["films"].append(f["imdb_id"])
                self.judged[(title["id"], f["imdb_id"])] = (verdicts.get(f["imdb_id"], 0.05), 2)
                if verdicts.get(f["imdb_id"], 0) >= dialogue.SAME:
                    return f, verdicts[f["imdb_id"]]
            return None, None

        ruled_out = dialogue.Check.ruled_out

        def episodes(self, show, season, titles, check=None, told=None):
            self.packs[(show["imdb_id"], season)] = []
            return picks or {}

        def close(self):
            asked["closed"] += 1
    monkeypatch.setattr(dialogue, "subdl_check", lambda *a, **k: Talk())

    def identify(drive, args):
        asked["identified"].append({k: getattr(args, k, None) for k in (
            "credits_answer", "credits_per_title", "dialogue_episodes", "dialogue_against")})
        return {"status": "probable", "candidates": [{"imdb_id": "tt2", "score": 95, "name": "B"}], "kind": "movie"}
    monkeypatch.setattr(core, "identify", identify)
    return s, asked


def guessed(**more):
    """A Blu-ray film nothing has named for sure: two guesses, near each other."""
    return dict({"content_hash": "D" * 32, "format": "Blu-ray", "path": "E:\\", "kind": "movie",
                 "titles": [{"id": "00001.mpls", "role": "feature", "duration": 6000}],
                 "candidates": [{"kind": "movie", "imdb_id": "tt1", "name": "A", "year": 2006, "score": 70},
                                {"kind": "movie", "imdb_id": "tt2", "name": "B", "year": 2009, "score": 68}]}, **more)


def test_a_film_its_dialogue_matches_is_the_discs_before_any_credits(monkeypatch, tmp_path):
    """The user's order (2026-12-21): what's suspected compared first, quicker than the credits; a match identifies the
    disc again as a credits' winner does, and nothing's left for the credits to ask."""
    s, asked = talking(monkeypatch, tmp_path, {"tt2": 0.99})
    args = s.args()
    got = s.dialogue("E:\\", args, guessed())
    assert asked["films"] == ["tt1", "tt2"] and got["candidates"][0]["imdb_id"] == "tt2" and asked["closed"] == 1
    answer = asked["identified"][0]["credits_answer"]
    assert answer["winner"]["imdb_id"] == "tt2" and "99%" in answer["why"]
    assert list(asked["identified"][0]["credits_per_title"]) == ["00001.mpls"]
    assert not s.credits_wanted(got) and not s.dialogue_wanted(args, got)


def test_the_dialogue_says_which_part_of_its_film_a_title_is(monkeypatch, tmp_path):
    """A film over two discs: the part the dialogue placed the title as (dialogue.part_of) goes with its answer, for
    its file's name (core.film_part)."""
    s, asked = talking(monkeypatch, tmp_path, {"tt2": 0.99})
    args = s.args()
    s.dialogue_check(args, guessed()).parts["00001.mpls"] = 2
    s.dialogue("E:\\", args, guessed())
    assert asked["identified"][0]["credits_answer"]["part"] == 2


def test_the_dialogue_is_only_compared_with_a_key_and_a_guess(monkeypatch, tmp_path):
    """No key, offline, left out, nothing guessed, or named already (yours, TheDiscDB's, surely): not compared."""
    s, asked = talking(monkeypatch, tmp_path, {})
    args, sure = s.args(), [{"kind": "movie", "imdb_id": "tt1", "name": "A", "score": 95}]
    assert s.dialogue_wanted(args, guessed())
    for rep in (guessed(candidates=[]), guessed(candidates=sure), guessed(personal_hit={"truth": "A"}),
                guessed(discdb={"hit": {"title": "A"}}), guessed(extras_disc=True), guessed(format="CD")):
        assert not s.dialogue_wanted(args, rep), rep
    monkeypatch.delenv("SUBDL_API_KEY", raising=False)
    assert not s.dialogue_wanted(core.cli_args([]), guessed())
    s.options.offline = True
    assert not s.dialogue_wanted(s.args(), guessed())
    s, _asked = talking(monkeypatch, tmp_path, {}, None, "--skip", "dialogue")
    assert not s.dialogue_wanted(s.args(), guessed())


def test_after_the_credits_only_the_films_they_added_are_compared(monkeypatch, tmp_path):
    """In the Navy and Hold That Ghost, left close by the credits: compared then, those compared before not again; and
    with nothing new, nothing done."""
    s, asked = talking(monkeypatch, tmp_path, {})
    args, rep = s.args(), guessed()
    assert s.dialogue("E:\\", args, rep)["candidates"]
    asked["films"].clear()
    steps = asked["closed"]
    s.dialogue("E:\\", args, rep)
    assert asked["films"] == [] and asked["closed"] == steps
    rep["candidates"].insert(1, {"kind": "movie", "imdb_id": "tt3", "name": "C", "year": 1941, "score": 69})
    s.dialogue("E:\\", args, rep)
    assert asked["films"] == ["tt3"]


def test_a_best_guess_whose_subtitles_say_otherwise_is_put_lower(monkeypatch, tmp_path):
    """The film the scan would go ahead with ruled out: the disc identified again with that known."""
    s, asked = talking(monkeypatch, tmp_path, {"tt1": 0.05, "tt2": 0.35})
    s.dialogue("E:\\", s.args(), guessed())
    assert asked["identified"][0]["dialogue_against"] == {"tt1"} and asked["identified"][0]["credits_answer"] is None
    cands = core.dialogue_against([{"imdb_id": "tt1", "score": 70, "why": "name"}, {"imdb_id": "tt2", "score": 68}], {"tt1"})
    assert [c["imdb_id"] for c in cands] == ["tt2", "tt1"] and cands[1]["score"] == 40 and "subtitles" in cands[1]["why"]
    # (a guess lower down ruled out: nothing the answer goes by has changed)
    s, asked = talking(monkeypatch, tmp_path, {"tt1": 0.35, "tt2": 0.05})
    s.dialogue("E:\\", s.args(), guessed())
    assert asked["identified"] == []


def test_a_double_feature_keeps_the_film_its_dialogue_told(monkeypatch, tmp_path):
    """One title's film told by its dialogue, the other's then by its credits (In the Navy and Hold That Ghost): the
    disc identified again with both, neither the only winner."""
    from disc_detective import credits
    s, asked = talking(monkeypatch, tmp_path, {"tt1": 0.9})
    args, rep = s.args(), guessed()
    s.dialogue("E:\\", args, rep)
    s.credits_wanted, s.credits_titles = lambda rep: True, lambda rep: [{"id": "00002.mpls"}]
    s.bd_disc = lambda rep, say: None
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: True)
    monkeypatch.setattr(credits, "Index", lambda d: type("I", (), {"close": lambda self: None})())
    monkeypatch.setattr(credits, "Casts", lambda key, path: None)
    monkeypatch.setattr(credits, "mpa_load", lambda d: {})
    monkeypatch.setattr(credits, "DiscSource", lambda *a, **k: type("S", (), {"trouble": [], "close": lambda self: None})())
    ghost = {"imdb_id": "tt9", "name": "Hold That Ghost", "year": 1941, "type": "movie"}
    monkeypatch.setattr(credits, "Scan", lambda *a, **k: type("R", (), {"scan": lambda self, src, **kw: {
        "winner": ghost, "window": [], "grabs": 2, "seen": {"any": True}}})())
    s.credits("E:\\", args, rep)
    last = asked["identified"][-1]
    assert {t: a["winner"]["imdb_id"] for t, a in last["credits_per_title"].items()} == {"00001.mpls": "tt1", "00002.mpls": "tt9"}
    assert last["credits_answer"]["winner"] is None and [f["imdb_id"] for f in last["credits_answer"]["window"]] == ["tt1", "tt9"]


def shows_disc(**more):
    """Friends season 6, disc 21, as identify leaves it: the show sure, its episodes guessed from the disc's number."""
    return dict({"content_hash": "E" * 32, "format": "DVD", "path": "E:\\", "kind": "tv",
                 "label_parsed": {"season": 6, "disc": 21},
                 "titles": [{"id": "Title %d" % (n + 2), "role": "episode", "episode_index": n, "duration": 1300} for n in (2, 1)],
                 "candidates": [{"kind": "tv", "imdb_id": "tt0108778", "name": "Friends", "year": 1994, "score": 105}]}, **more)


def test_a_shows_episodes_are_told_by_their_dialogue(monkeypatch, tmp_path):
    """Friends season 6, disc 21 guessed as episodes 20 on, its titles 1 to 6: identified again with which each is.
    Not asked when the menus name them all, the season isn't known, or DVD order is wanted (files go as aired)."""
    s, asked = talking(monkeypatch, tmp_path, {}, {"Title 3": ((1,), 0.8), "Title 4": ((2,), 0.9)})
    args = s.args()
    assert [t["id"] for t in s.episodes_due(args, shows_disc())] == ["Title 3", "Title 4"]
    s.dialogue("E:\\", args, shows_disc())
    assert asked["identified"][0]["dialogue_episodes"] == {
        "show": "tt0108778", "season": 6, "picks": {"Title 3": (1,), "Title 4": (2,)}, "parts": {}}
    assert asked["identified"][0]["credits_answer"] is None                # (the show was sure already)
    assert not s.dialogue_wanted(args, shows_disc())                       # (told once a scan)
    s, _asked = talking(monkeypatch, tmp_path, {})
    menus_say = {"Title 3": {"episode": 1}, "Title 4": {"episode": 2}}
    assert not s.dialogue_wanted(s.args(), shows_disc(detected=menus_say))
    assert s.dialogue_wanted(s.args(), shows_disc(detected={"Title 3": {"episode": 1}}))
    assert not s.dialogue_wanted(s.args(), shows_disc(label_parsed={"season": None}))
    s, _asked = talking(monkeypatch, tmp_path, {}, None, "--episode-order", "dvd")
    assert not s.dialogue_wanted(s.args(), shows_disc())


def test_subdl_refusing_never_stops_a_scan(monkeypatch, tmp_path):
    """The day's downloads used up: said in the log, the scan goes on as without a key; called off, it stops."""
    from disc_detective import jobs, subdl
    s, asked = talking(monkeypatch, tmp_path, {})
    rep = guessed()
    s.dialogue_film = lambda *a: (_ for _ in ()).throw(subdl.Refused("HTTP 429: Daily Limit"))
    assert s.dialogue("E:\\", s.args(), rep) is rep and asked["closed"] == 1
    s.dialogue_film = lambda *a: (_ for _ in ()).throw(jobs.Cancelled())
    with pytest.raises(jobs.Cancelled):
        s.dialogue("E:\\", s.args(), rep)


def test_the_discs_known_cut_says_which_subtitles_to_fetch_first():
    """What the dialogue check is told of the disc (subdl.ranked): its feature's length and format, and its cut: the edition the scan's names give the film, else a film
    label of yours ("Extended Edition - part 1", the LotR UK disc); a release's packaging ("Special Edition") is no
    cut; nothing known, None."""
    lotr = "The Lord of the Rings - The Fellowship of the Ring (2001)"
    rep = {"plex_names": ["00100.mpls      -> %s {imdb-tt0120737}/%s {edition-Extended Edition}.mkv" % (lotr, lotr)]}
    assert scan.Scan.disc_cut(rep) == "Extended Edition"
    rep = {"plex_names": [], "labels": {"00100.mpls": {"type": "MainMovie", "title": "Extended Edition - part 1"},
                                        "00200.mpls": {"type": "Extra", "title": "Director's Cut Featurette"}}}
    assert scan.Scan.disc_cut(rep) == "Extended Edition"
    assert scan.Scan.disc_cut({"labels": {"1": {"type": "MainMovie", "title": "Special Edition"}}}) is None
    assert scan.Scan.disc_cut({}) is None
    rep = {"format": "Blu-ray", "titles": [{"id": "00100.mpls", "role": "feature", "duration": 6343},
                                           {"id": "00200.mpls", "role": "extra", "duration": 7000}]}
    assert scan.Scan.disc_facts(rep) == {"cut": None, "seconds": 6343, "pal": None, "format": "Blu-ray"}
    rep["titles"][0]["video_info"] = {"height": 1080, "fps": "23.976"}
    assert scan.Scan.disc_facts(rep)["pal"] is False
    rep = {"format": "DVD", "titles": [{"id": "1", "role": "feature", "duration": 5120,
                                        "video_info": {"standard": "PAL", "aspect": "16:9"}}]}
    assert scan.Scan.disc_facts(rep) == {"cut": None, "seconds": 5120, "pal": True, "format": "DVD"}


def test_a_discs_speed_is_pal_by_its_standard_or_frames():
    """Whether a title plays 4% fast (core.pal_speed), for the subtitle files' running times: a DVD's PAL standard; a
    Blu-ray's 25 or 50 frames (UK television sets; films are 23.976 on Blu-ray anywhere); unknown, None."""
    assert core.pal_speed({"standard": "PAL"}) is True
    assert core.pal_speed({"standard": "NTSC"}) is False
    assert core.pal_speed({"height": 1080, "fps": "25"}) is True
    assert core.pal_speed({"height": 576, "fps": "50"}) is True
    assert core.pal_speed({"height": 1080, "fps": "23.976"}) is False
    assert core.pal_speed({"height": 1080}) is None
    assert core.pal_speed(None) is None
