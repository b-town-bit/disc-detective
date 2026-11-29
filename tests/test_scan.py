"""The scan with no window: scan.Scan runs every step a front end needs, and nothing of Tk comes with it."""
import os
import subprocess
import sys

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
    s = scan.Scan({})
    args = s.args()
    args.imdb_dir, args.no_discdb_online, args.offline = imdb_dir, True, True
    rep = s.run(disc, args)
    assert "Justified" in (rep.get("best_guess") or "") and rep["kind"] == "tv"
    assert s.bd_open is None
    # a scan's settings are the front end's: its TMDB key, its episode order
    args = scan.scan_args({"tmdb_key": "k", "episode_order": "dvd"})
    assert args.tmdb_key == "k" and args.episode_order == "dvd"
    assert core.default_args().episode_order == scan.scan_args({}).episode_order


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
