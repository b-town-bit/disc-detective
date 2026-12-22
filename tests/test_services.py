"""The data's, TheDiscDB's and the drives' commands (services.py), asked as a front end asks them: through serve's
client, each on a thread of its own (the user's, 2026-11-29: nothing of the work done by the UI)."""
import json
import threading

from disc_detective import client, core, drives, serve


H = "ABCDEF12" + "0" * 24


def library(tmp_path, h=H):
    db = str(tmp_path / "lib.sqlite")
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, truth, first_seen, last_seen) VALUES (?, 'DVD', 'FILM', "
                    "'Hercules (1998) {imdb-tt0000001}', '2026', '2026')", (h,))
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, 'Title 1', 'feature', 7080)", (h,))
    con.close()
    return db


def ask(engine, *words, state=None):
    req = engine.run(list(words), state=state, timeout=60)
    assert req.done
    return req


def test_lookups_the_drives_and_the_case_files(tmp_path, imdb_dir, monkeypatch):
    db = library(tmp_path)
    monkeypatch.setattr(drives, "optical_drives", lambda: ["E:\\"])
    monkeypatch.setattr(drives, "probe", lambda d, wait=3.0: {"drive": d, "state": "ready", "label": "FILM"})
    monkeypatch.setattr(core, "same_disc", lambda root, h: h == H)
    engine = client.Client(inproc=True, base=["--offline", "--imdb-dir", imdb_dir, "--db", db])
    try:
        got = ask(engine, "find", "Hercul").result
        assert got["imdb"] and any(m["name"] == "Hercules" for m in got["matches"])
        assert ask(engine, "drives", "--probe").result["states"] == [{"drive": "E:\\", "state": "ready",
                                                                       "label": "FILM"}]
        assert ask(engine, "disc-check", "E:\\", H).result["same"]
        assert not ask(engine, "disc-check", "E:\\", "0" * 32).result["same"]
        # MakeMKV's saved reading: none, then one
        assert ask(engine, "reading", H).result["saved"] is False
        store = core.makemkv_log_store(H)
        monkeypatch.setattr(core, "makemkv_log_store", lambda h: str(tmp_path / ("%s-all.txt" % h)))
        (tmp_path / ("%s-all.txt" % H)).write_text('TINFO:0,9,0,"1:58:00"\nTINFO:0,24,0,"1"\nTINFO:0,27,0,"t00.mkv"\n')
        got = ask(engine, "reading", H).result
        assert got["saved"] and got["whole"] and got["short"] == []
        assert store != core.makemkv_log_store(H)
        # an edit you've submitted on TheDiscDB: kept, then not
        assert ask(engine, "suggested", H, "Title 1", "--type", "MainMovie", "--name", "Hercules").result["submitted"]
        con = core.library_open(db)
        assert con.execute("SELECT title FROM suggested WHERE hash=?", (H,)).fetchone()[0] == "Hercules"
        con.close()
        assert ask(engine, "suggested", H, "Title 1", "--clear").result["submitted"] is None
        # what's wrong: said
        assert ask(engine, "episode", "tt1").error["code"] == "bad-request"
        assert ask(engine, "tmdb-id", "0" * 32).error["code"] == "unknown-disc"
        info = ask(engine, "data-info").result
        assert info["imdb"] and "credits_stale" in info
    finally:
        engine.close()


def test_a_lookup_isnt_kept_waiting_by_a_disc_request(tmp_path, monkeypatch):
    got = []
    srv = serve.Serve(got.append)
    hold, started = threading.Event(), threading.Event()
    real = core.command_job

    def held(path, args, **kw):
        if args.command == "scan":
            started.set()
            hold.wait(10)
        return real(path, args, **kw)
    monkeypatch.setattr(core, "command_job", held)
    monkeypatch.setattr(drives, "optical_drives", lambda: ["E:\\"])
    try:
        srv.read(json.dumps({"id": 1, "cmd": ["scan", str(tmp_path / "nothing")]}))
        assert started.wait(5)
        srv.read(json.dumps({"id": 2, "cmd": ["drives"]}))
        for _ in range(100):
            if any(e.get("id") == 2 and e.get("event") == "done" for e in got):
                break
            threading.Event().wait(0.05)
        done = [e for e in got if e.get("id") == 2 and e.get("event") == "done"]
        assert done and done[0]["result"]["drives"] == ["E:\\"]
    finally:
        hold.set()
        srv.stop()


def test_the_version_the_programs_the_keys_and_gemini(tmp_path, monkeypatch):
    """version, tools, key-test and ask-ai: what About, Settings and Ask an AI ask (the user's, 2026-11-29)."""
    from disc_detective import tools
    db = library(tmp_path)
    looked = []
    rel = {"version": "99.0", "url": "u"}
    monkeypatch.setattr(core, "check_for_update", lambda: looked.append(1) or rel)
    monkeypatch.setattr(core, "known_update", lambda: rel if looked else None)
    engine = client.Client(inproc=True, base=["--db", db])
    try:
        assert ask(engine, "version").result["newer"] is None and not looked
        got = ask(engine, "version", "--check").result
        assert got["checked"] and got["newer"] == rel and got["version"] == core.VERSION
        looked.clear()
        assert not ask(engine, "version", "--check", "--offline").result["checked"] and not looked
        # the programs: the one given, there or not; a copy that won't run
        mine = tmp_path / "makemkvcon64.exe"
        mine.write_bytes(b"")
        monkeypatch.setattr(core, "find_makemkvcon", lambda: None)
        monkeypatch.setattr(tools, "which", lambda name: None)
        monkeypatch.setattr(tools, "found_broken", lambda name: "C:/ffmpeg/ffmpeg.exe" if name == "ffmpeg" else None)
        got = ask(engine, "tools", "makemkv", "ffmpeg", "--makemkvcon", str(mine)).result["tools"]
        assert sorted(got) == ["ffmpeg", "makemkv"]
        assert got["makemkv"] == {"path": str(mine), "chosen": str(mine), "chosen_ok": True, "broken": None}
        assert got["ffmpeg"]["path"] is None and got["ffmpeg"]["broken"] == "C:/ffmpeg/ffmpeg.exe"
        got = ask(engine, "tools", "makemkv", "--makemkvcon", str(tmp_path / "gone.exe")).result["tools"]
        assert got["makemkv"]["chosen_ok"] is False and got["makemkv"]["path"] is None
        # the keys: one that works, one that doesn't (said, not a failure), none given (refused)
        monkeypatch.setattr(core, "tmdb_get", lambda key, path, **p: {} if key == "good" else
                            (_ for _ in ()).throw(OSError("401 Unauthorized")))
        assert ask(engine, "key-test", "tmdb", "--tmdb-key", "good").result["ok"]
        got = ask(engine, "key-test", "tmdb", "--tmdb-key", "bad").result
        assert not got["ok"] and "401" in got["error"]
        assert ask(engine, "key-test", "tmdb").error["code"] == "bad-request"
        from disc_detective import subdl
        monkeypatch.setattr(subdl, "key_works", lambda key: None if key == "good" else
                            (_ for _ in ()).throw(subdl.Refused("HTTP 403: Not Authorized")))
        assert ask(engine, "key-test", "subdl", "--subdl-key", "good").result["ok"]
        assert "Not Authorized" in ask(engine, "key-test", "subdl", "--subdl-key", "bad").result["error"]
        # Gemini on the disc's picture, with its report's clues
        asked = []
        monkeypatch.setattr(core, "gemini_ask", lambda key, q, image=None, **kw: asked.append((key, image)) or
                            ('{"title": "Hercules", "year": 1997, "kind": "film"}', "m"))
        rep = {"content_hash": H, "format": "DVD", "label": "HERCULES", "titles": []}
        got = ask(engine, "ask-ai", "--gemini-key", "k", "--", "C:/pic.png", state=rep).result
        assert got["answer"]["title"] == "Hercules" and asked == [("k", "C:/pic.png")]
        assert ask(engine, "ask-ai", "--gemini-key", "k", "C:/pic.png").error["code"] == "bad-request"
    finally:
        engine.close()


def test_a_program_chosen_in_settings_is_used_by_the_command(tmp_path, monkeypatch):
    """--ffmpeg, --tesseract: the copy chosen with Find… used by the command's process (serve runs in its own since
    the UI split); "" goes back to the one found; tools only tells, it doesn't choose."""
    from disc_detective import tools
    monkeypatch.setattr(tools, "_CHOSEN", {})
    mine = tmp_path / "ffmpeg.exe"
    mine.write_bytes(b"")

    def given(command, *words):
        args = core.cli_args(list(words))
        args.command = command
        return args
    core.use_tools(given("data-info", "--ffmpeg", str(mine)))
    assert tools.chosen() == {"ffmpeg": str(mine)}
    core.use_tools(given("data-info", "--tesseract", str(mine)))
    assert tools.chosen() == {"ffmpeg": str(mine), "tesseract": str(mine)}
    core.use_tools(given("tools", "--ffmpeg", ""))
    assert "ffmpeg" in tools.chosen()
    core.use_tools(given("data-info", "--ffmpeg", ""))
    assert tools.chosen() == {"tesseract": str(mine)}
