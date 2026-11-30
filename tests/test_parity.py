"""One answer however it's asked (the user's, 2026-11-29: the GUI and the command line both clients of the same
work): each command asked of serve, as the app asks, and of the plain command line, gives the same answer and the
same exit code -- a refusal's too."""
import json
import sys

import pytest

from disc_detective import client, core, drives

H = "ABCDEF12" + "0" * 24


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "lib.sqlite")
    con = core.library_open(path)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, truth, first_seen, last_seen) VALUES (?, 'DVD', 'FILM', "
                    "'Hercules (1998) {imdb-tt0000001}', '2026', '2026')", (H,))
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, 'Title 1', 'feature', 7080)", (H,))
    con.close()
    return path


def command_line(capsys, monkeypatch, words):
    """The plain command line's answer (its JSON) and exit code."""
    monkeypatch.setattr(sys, "argv", ["disc-detective"] + words)
    capsys.readouterr()
    try:
        core.main()
        code = 0
    except SystemExit as exc:
        code = exc.code or 0
    out = capsys.readouterr().out
    got = json.loads(out) if out.strip().startswith("{") else None
    if got is not None:
        got.pop("api", None)
    return got, code


def asked(engine, words):
    """serve's answer and the exit code its error stands for."""
    req = engine.run(words, timeout=60)
    assert req.done
    if req.error:
        return None, core.EXIT_CODES[req.error["code"]]
    return json.loads(json.dumps(req.result, default=str)), 0


REFUSED = [
    ["case", "nothing-like-a-disc", "--json"],
    ["answer", "0" * 32, "--json", "--", "Hercules (1997)"],
    ["answer", H, "--json"],
    ["episode", "tt1"],
    ["tmdb-id", "0" * 32],
    ["key-test", "tmdb"],
    ["key-test", "nothing"],
]


@pytest.mark.parametrize("words", [
    ["case", H, "--json"],
    ["case", "ABCDEF", "--json"],                       # (the start of a fingerprint)
    ["answer", H, "--json", "--", "Hercules (1997)"],
    ["label", H, "Title 1", "--type", "MainMovie", "--name", "Hercules", "--json"],
    ["label", H, "Title 1", "--clear", "--json"],
    ["find", "Hercul"],
    ["data-info"],
    ["discdb-lists"],
    ["packet-labels", H],
    ["reading", H],
    ["version"],
    ["tools", "makemkv"],
    ["drives"],
    ["disc-check", "E:\\", H],
] + REFUSED)                                            # (refused: the same code)
def test_serve_and_the_command_line_answer_alike(words, db, imdb_dir, capsys, monkeypatch):
    monkeypatch.setattr(drives, "optical_drives", lambda: ["E:\\"])
    monkeypatch.setattr(core, "same_disc", lambda root, h: h == H)
    monkeypatch.setattr(core, "find_makemkvcon", lambda: None)
    base = ["--offline", "--imdb-dir", imdb_dir, "--db", db]
    cmd, rest = words[0], words[1:]
    cli = command_line(capsys, monkeypatch, [cmd] + base + rest)
    engine = client.Client(inproc=True)
    try:
        served = asked(engine, [cmd] + base + rest)
    finally:
        engine.close()
    assert served == cli
    refused = words in REFUSED
    assert (cli[0] is None and cli[1] != 0) if refused else (cli[0] is not None and cli[1] == 0), cli


def test_help_names_every_command():
    text = core.make_parser().format_help()
    missing = [c for c in core.COMMANDS if not __import__("re").search(r"\b%s\b" % c, text.split("commands (")[1])]
    assert not missing
