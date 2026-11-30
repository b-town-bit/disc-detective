"""Your case files' commands (cases.py): case, answer, label -- from the command line and from serve, the case files
never opened by a front end (the user's, 2026-11-29). They read no more of a disc than its fingerprint, so serve runs
them beside a disc's request, not after it."""
import json
import subprocess
import sys
import threading

from disc_detective import client, core, serve


H = "ABCDEF12" + "0" * 24


def library(tmp_path, h=H):
    db = str(tmp_path / "lib.sqlite")
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, first_seen, last_seen) VALUES (?, 'DVD', 'FILM', '2026', "
                    "'2026')", (h,))
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, 'Title 3', 'extra', 420)", (h,))
    con.close()
    return db


def cli(*words):
    return subprocess.run([sys.executable, "-m", "disc_detective"] + list(words), capture_output=True, text=True,
                          encoding="utf-8", timeout=120)


def test_case_answer_and_label_from_the_command_line(tmp_path):
    db = library(tmp_path)
    got = cli("answer", "ABCDEF", "--db", db, "--", "Film (2001) {imdb-tt0000001}")
    assert got.returncode == 0, got.stderr
    got = cli("label", H[:8], "Title 3", "--type", "Extra", "--name=-Making Of", "--db", db)
    assert got.returncode == 0 and "Extra" in got.stdout, got.stderr
    got = cli("case", H, "--db", db, "--json")
    case = json.loads(got.stdout)
    assert case["api"] == 1 and case["found"] and case["disc"]["truth"] == "Film (2001) {imdb-tt0000001}"
    assert case["labels"]["Title 3"]["title"] == "-Making Of" and case["titles"]["Title 3"]["duration"] == 420
    assert case["series"] == "tt0000001"
    # cleared, forgotten
    assert cli("label", H, "Title 3", "--clear", "--db", db).returncode == 0
    assert cli("answer", H, "--forget", "--db", db).returncode == 0
    case = json.loads(cli("case", H, "--db", db, "--json").stdout)
    assert case["labels"] == {} and case["disc"]["truth"] is None
    # what can't be done: said, with its exit code
    assert cli("answer", "0" * 32, "Film", "--db", db).returncode == core.EXIT_CODES["unknown-disc"]
    assert cli("answer", H, "--db", db).returncode == core.EXIT_CODES["bad-request"]
    assert cli("case", "not-a-disc", "--db", db).returncode == core.EXIT_CODES["unknown-disc"]


def test_a_case_command_isnt_kept_waiting_by_a_disc_request(tmp_path):
    """A label saved while a rip runs: serve's other worker, at once."""
    db = library(tmp_path)
    got = []
    srv = serve.Serve(got.append)
    hold, started = threading.Event(), threading.Event()
    real = core.command_job

    def held(path, args, **kw):
        if args.command == "scan":
            started.set()
            hold.wait(10)
        return real(path, args, **kw)
    core.command_job, restore = held, core.command_job
    try:
        srv.read(json.dumps({"id": 1, "cmd": ["scan", str(tmp_path / "nothing")]}))
        assert started.wait(5)
        srv.read(json.dumps({"id": 2, "cmd": ["label", H, "Title 3", "--type", "Extra", "--db", db]}))
        for _ in range(100):
            if any(e.get("id") == 2 and e.get("event") == "done" for e in got):
                break
            threading.Event().wait(0.05)
        assert any(e.get("id") == 2 and e.get("event") == "done" for e in got)
        assert not any(e.get("id") == 1 and e.get("event") in ("done", "error") for e in got)    # (still held)
    finally:
        hold.set()
        core.command_job = restore
        srv.stop()
    assert core.get_labels(core.library_open(db), H)["Title 3"]["type"] == "Extra"


def test_the_client_hears_a_case_back(tmp_path):
    db = library(tmp_path)
    engine = client.Client(inproc=True)
    try:
        req = engine.run(["case", "--db", db, H], timeout=30)
        assert req.error is None and req.result["disc"]["label"] == "FILM"
        req = engine.run(["answer", "--db", db, "0" * 32, "Film"], timeout=30)
        assert req.error["code"] == "unknown-disc"
    finally:
        engine.close()
