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


def test_the_app_s_settings_are_a_command_line():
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
    you to confirm; the scan again on that state: the stakeout kept, not staked out again."""
    from disc_detective import menus
    rep0 = {"content_hash": "AB" * 16, "format": "DVD", "kind": "movie", "path": "E:\\", "status": "best guess: x",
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
    got = s.command("detect", "E:\\", state=dict(rep0))
    assert staked == [1] and got["menu_raw"] is raw and got["detected"]["Title 2"]["title"] == "Making Of"
    # its state handed to a scan: the stakeout kept
    s2 = scan.Scan(core.cli_args(["--offline"]))
    s2.stakeout = lambda rep, vlc: pytest.fail("staked out again")
    s2.menus_witness = lambda drive, args, rep, staked=False: rep
    s2.name_titles = lambda got, rep: dict(got["found"])
    s2.before = got
    again = s2.menus("E:\\", core.cli_args([]), dict(rep0))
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


def test_a_rip_of_another_disc_is_refused(tmp_path, isolated, monkeypatch):
    from disc_detective import jobs, ripping
    monkeypatch.setattr(core, "same_disc", lambda drive, h: False)
    job = jobs.Job("rip", lambda j: ripping.rip("E:", {"content_hash": "E" * 32}, str(tmp_path), "mkv.exe", j))
    assert job.run() is None and job.error["code"] == "other-disc"
    assert core.EXIT_CODES["other-disc"] == 6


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
    got = s.credits("E:\\", s.args(), rep)
    assert read == ["00034.mpls", "00010.mpls"]                          # (the next title still read)
    assert got["unreadable"] == [{"file": "00038.m2ts", "what": "video", "error": "a read took 140 s",
                                  "titles": ["00034.mpls"]}]
    assert core.unreadable_titles(got) == {"00034.mpls": [{"what": "video", "file": "00038.m2ts",
                                                           "error": "a read took 140 s"}]}
    assert ("progress", "credits", "00034.mpls") in told                # (its frames told as it goes)
