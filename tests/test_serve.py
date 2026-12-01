"""serve and its client: the work asked for as command lines, by a front end, in turn; its events and answers back,
the same as the command line's (the user's, 2026-11-29: the UI separate from the work)."""
import json
import sys

import pytest

from disc_detective import client, core, serve
import fixtures


def ask(engine, *words, state=None):
    events = []
    req = engine.run(list(words), state=state, on_event=events.append)
    return req, events


@pytest.mark.parametrize("inproc", [True, False])
def test_a_front_end_asks_for_a_scan_and_hears_it_back(tmp_path, imdb_dir, inproc):
    """The same request, in this process (the tests' way) or of serve's own (the app's): a step's events in order,
    each with the request's id, the report in the last; a request that's wrong said so, the next one still heard."""
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    notes = []
    engine = client.Client(inproc=inproc, on_note=lambda level, text: notes.append(text),
                           base=["--offline", "--no-discdb-online", "--imdb-dir", imdb_dir,
                                 "--db", str(tmp_path / "lib.sqlite")])
    try:
        req, events = ask(engine, "identify", disc)
        assert req.error is None and "Justified" in req.result["best_guess"]
        assert events[0]["event"] == "step" and events[-1]["event"] == "done"
        assert all(e["id"] == req.id and e["api"] == 1 for e in events)
        # its state handed back in: the step after it builds on it, nothing before it run again
        req2, events2 = ask(engine, "credits", disc, state=req.result)
        assert req2.error is None and "identify" not in [e.get("step") for e in events2 if e["event"] == "step"]
        bad, _ = ask(engine, "scan", disc, "--steps", "lunch")
        assert bad.error["code"] == "bad-request" and "lunch" in bad.error["message"]
        none, _ = ask(engine, "scan")
        assert none.error["code"] == "bad-request"
        helped, _ = ask(engine, "scan", disc, "--help")
        assert helped.error["code"] == "bad-request"
        again, _ = ask(engine, "identify", disc)
        assert again.error is None                 # (still listening)
        if not inproc:
            assert notes and any("Justified" in n for n in notes)      # (its log's lines, for the front end's log)
    finally:
        engine.close()


def test_a_request_called_off_before_its_turn_never_runs(tmp_path):
    got = []
    srv = serve.Serve(got.append)
    ran = []
    import threading
    hold = threading.Event()
    srv.run = (lambda real: lambda rid, cmd, state: (ran.append(rid), hold.wait(5) if rid == 1 else None,
                                                     real(rid, cmd, state)))(srv.run)
    srv.read(json.dumps({"id": 1, "cmd": ["scan"]}))
    srv.read(json.dumps({"id": 2, "cmd": ["scan"]}))
    srv.read(json.dumps({"cancel": 2}))
    hold.set()
    srv.stop()
    said = {e["id"]: e for e in got if e.get("event") == "error"}
    assert said[2]["code"] == "cancelled" and said[1]["code"] == "bad-request"
    assert not srv.read(json.dumps({"bye": True}))


def test_what_isnt_a_request_is_said_so():
    got = []
    srv = serve.Serve(got.append)
    try:
        srv.read("not json")
        srv.read(json.dumps(["scan"]))
        srv.read(json.dumps({"id": 3}))
        srv.read(json.dumps({"id": 4, "cmd": ["serve"]}))
    finally:
        srv.stop()
    codes = [e["code"] for e in got if e.get("event") == "error"]
    assert codes == ["bad-request"] * 4


def test_a_blu_ray_kept_unlocked_is_let_go_once_its_disc_is_out(tmp_path, monkeypatch):
    """serve keeps a Blu-ray's unlock between requests; once that disc has left its drive it's let go (MakeMKV's
    helper stopped with it): before a disc's request, those no longer there; on the front end's word, that drive's."""
    import threading
    import weakref

    class Disc:                           # (an unlocked disc: only whether it's been let go matters here)
        pass
    here = fixtures.make_tv_bluray(str(tmp_path / "HERE"))
    h = core.fingerprint(*core.detect_format(here))["hash"]
    kept = {"here": Disc(), "gone": Disc(), "other": Disc()}
    alive = {k: weakref.ref(d) for k, d in kept.items()}
    srv = serve.Serve(lambda ev: None)

    def refused(*a, **k):                 # (the request itself beside the point: it never starts)
        raise core.CommandRefused("not here")
    monkeypatch.setattr(core, "command_job", refused)

    def settle():                         # (each let go on a thread of its own)
        for t in [t for t in threading.enumerate() if t.name == "serve-release"]:
            t.join(5)
    try:
        srv.unlocked.update({(here, h): kept.pop("here"), (here, "ANOTHER DISC"): kept.pop("gone"),
                             (str(tmp_path / "OTHER"), "X"): kept.pop("other")})
        # a disc's request: those no longer in their drives let go, the one still there kept
        asked = []
        real = srv.release
        srv.release = lambda *a, **k: (asked.append(1), real(*a, **k))
        srv.run(1, ["identify", str(tmp_path / "nowhere")], None)
        assert asked
        settle()
        assert alive["here"]() is not None and alive["gone"]() is None and alive["other"]() is None
        # a case file's request: nothing checked
        asked.clear()
        srv.run(2, ["case", "list"], None)
        assert not asked
        # the front end's word: that drive's let go, however it's written
        srv.read(json.dumps({"release": str(tmp_path / "HERE") + "\\" if sys.platform == "win32" else here}))
        settle()
        assert alive["here"]() is None and not srv.unlocked
    finally:
        srv.stop()


def test_the_packaged_build_and_a_checkout_start_serve_their_own_way(monkeypatch):
    assert client.serve_command()[1:] == ["-m", "disc_detective", "serve"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert client.serve_command() == [sys.executable, "serve"]
    assert "serve" in core.COMMANDS
