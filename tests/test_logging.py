"""Log files: everything in disc_detective.log, problems (with tracebacks) in errors.log."""
import logging
import os
import subprocess
import sys

import pytest

from disc_detective import core
import fixtures

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def logs(tmp_path):
    d = core.setup_logging(str(tmp_path / "logs"))
    yield d
    for h in list(core.logger.handlers):
        core.logger.removeHandler(h)
        h.close()


def read(d, name):
    for h in core.logger.handlers:
        h.flush()
    p = os.path.join(d, name)
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""


def test_scan_is_logged_and_problems_go_to_errors(logs, tmp_path, imdb_dir):
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    args = core.default_args(imdb_dir=imdb_dir, no_discdb_online=True)   # index download fails: unreachable
    args.tmp_out = str(tmp_path / "t")
    args.library = core.library_open(args.db)
    core.identify(disc, args)
    args.library.close()
    main, errors = read(logs, "disc_detective.log"), read(logs, "errors.log")
    assert "scan " in main and "Justified" in main
    assert "index download failed" in errors and "scan " not in errors


def test_exceptions_keep_their_traceback(logs):
    try:
        raise ValueError("boom")
    except ValueError:
        core.logger.exception("rip failed")
    errors = read(logs, "errors.log")
    assert "rip failed" in errors and "Traceback" in errors and "ValueError: boom" in errors


def test_setting_up_twice_does_not_double_lines(logs):
    core.setup_logging(logs)
    core.logger.info("only once")
    assert read(logs, "disc_detective.log").count("only once") == 1
    assert sum(isinstance(h, logging.handlers.RotatingFileHandler) for h in core.logger.handlers) == 2


def test_command_line_writes_logs_in_the_home_folder(tmp_path, imdb_dir, isolated):
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"), with_thumb=False)
    env = dict(os.environ, PYTHONPATH=ROOT)
    out = subprocess.run([sys.executable, "-m", "disc_detective", disc, "--offline", "--no-record",
                          "--imdb-dir", imdb_dir], capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr
    text = open(os.path.join(str(isolated), "logs", "disc_detective.log"), encoding="utf-8").read()
    assert "disc-detective " in text and "scan " in text


def test_a_failed_command_says_what_went_wrong_without_a_traceback(tmp_path, monkeypatch, capsys):
    # the terminal is the CLI's interface: the error and where its details are; the traceback in errors.log
    real = core.setup_logging
    d = str(tmp_path / "logs")
    monkeypatch.setattr(core, "setup_logging", lambda: real(d))
    monkeypatch.setattr(sys, "argv", ["disc-detective", "E:"])

    def boom(args, ap):
        raise IndexError("list index out of range")
    monkeypatch.setattr(core, "_main", boom)
    try:
        with pytest.raises(SystemExit) as out:
            core.main()
        assert out.value.code == 1
        said = capsys.readouterr().err
        assert "IndexError: list index out of range" in said and "errors.log" in said and "Traceback" not in said
        assert "Traceback" in read(d, "errors.log")
    finally:
        for h in list(core.logger.handlers):
            core.logger.removeHandler(h)
            h.close()


def test_case_notes_name_an_error_without_its_traceback():
    from disc_detective import app
    try:
        raise IndexError("list index out of range")
    except IndexError:
        record = core.logger.makeRecord(core.logger.name, logging.ERROR, __file__, 1, "reading the menus failed",
                                        (), sys.exc_info())
    line = app.NotesFormatter().format(record)
    assert "Traceback" not in line and "\n" not in line
    assert line.endswith("ERROR   reading the menus failed: IndexError: list index out of range "
                         "(details are in errors.log)")
    # the same record still gives errors.log its traceback
    assert "Traceback" in logging.Formatter().format(record)
