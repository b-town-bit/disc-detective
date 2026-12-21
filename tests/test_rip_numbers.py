"""MakeMKV's title numbers belong to one scan: a rip must get the title it planned, not a number's."""
import os
import threading
import types

import pytest

pytest.importorskip("tkinter")
from disc_detective import app as dd_app, core, makemkv as mk  # noqa: E402

PLAY_ALL = "00001.mpls"
CLIP = "00004.mpls"
EXTRA = "00015.mpls"
# two numberings of one disc: a reading kept before every run had no minimum length (its 50-second
# clip left out), and every title (Chuck S2 D2's numbers shift like this)
DEFAULT = [PLAY_ALL, EXTRA]
EVERYTHING = [CLIP, PLAY_ALL, EXTRA]


def reading(titles, saving=False):
    """A scan's robot-mode text."""
    lines = []
    for i, src in enumerate(titles):
        lines.append('MSG:3307,0,2,"File %s was added as title #%d","File %%1 was added as title #%%2","%s","%d"' % (src, i, src, i))
    for i, src in enumerate(titles):
        lines += ['TINFO:%d,9,0,"0:43:00"' % i, 'TINFO:%d,16,0,"%s"' % (i, src)]
    if saving:
        lines.append('MSG:5014,131072,2,"Saving 1 titles into directory x","Saving %1 titles into directory %2","1","x"')
    return "\n".join(lines) + "\n"


def dvd_reading(numbers):
    lines = ['MSG:3028,0,3,"Title #%d was added (5 cell(s), 0:43:00)","Title #%%1 was added (%%2 cell(s), %%3)","%d","5","0:43:00"' % (n, n)
             for n in numbers]
    return "\n".join(lines) + "\n"



class Reading:
    """MakeMKV's reading of a disc (makemkv.Rip.read_titles' Popen), its text from the fake's run."""

    def __init__(self, text):
        import io
        self.text, self.returncode = text, None
        self.stdout = io.StringIO(text)

    def communicate(self, timeout=None):
        self.returncode = 0
        return self.text, None

    def wait(self, timeout=None):
        self.returncode = 0
        return 0

    def terminate(self):
        self.returncode = 1

    def kill(self):
        self.returncode = 1

class FakeMakeMKV:
    """makemkvcon: numbers its titles as `titles` says; a rip writes the file its number means. Every run is
    asked for every title (no minimum length)."""

    def __init__(self, titles, fail=None):
        self.titles, self.reads, self.rips = titles, 0, []
        self.fail = fail                 # a rip's closing messages, leaving a partial file behind
        test = self

        class Proc:
            returncode = None

            def __init__(self, cmd, **kw):
                self.number, self.work, self.stopped = int(cmd[-2]), cmd[-1], False
                assert "--minlength=0" in cmd
                self.listed = test.titles
                test.rips.append(self.number)
                self.stdout = self.lines()

            def lines(self):
                for line in reading(self.listed, saving=True).splitlines(True):
                    yield line
                if self.stopped:
                    return
                with open(os.path.join(self.work, "t%02d.mkv" % self.number), "w") as fh:
                    fh.write(self.listed[self.number])
                if test.fail:
                    yield from test.fail
                    return
                yield 'MSG:5036,260,1,"Copy complete. 1 titles saved.","Copy complete. %1 titles saved.","1"\n'

            def terminate(self):
                self.stopped = True

            def wait(self):
                self.returncode = 1 if self.stopped else 0

        self.Popen = lambda cmd, **kw: Reading(self.run(cmd, **kw).stdout) if "info" in cmd else Proc(cmd, **kw)

    def run(self, cmd, **kw):
        self.reads += 1
        assert "--minlength=0" in cmd
        return types.SimpleNamespace(stdout=reading(self.titles))


def rip(tmp_path, monkeypatch, saved, now, ids=(PLAY_ALL,), on_disc=(), fail=None):
    """Rip these titles with `saved` as the saved reading and MakeMKV numbering as `now`.
    on_disc: the scan's titles, (id, seconds). fail: each rip's closing messages, instead of success."""
    store = tmp_path / "store" / "reading.txt"
    if saved is not None:
        store.parent.mkdir(exist_ok=True)
        store.write_text(saved)
    mkv = FakeMakeMKV(now, fail)
    monkeypatch.setattr(dd_app.subprocess, "Popen", mkv.Popen)
    monkeypatch.setattr(dd_app.subprocess, "run", mkv.run)
    monkeypatch.setattr(dd_app, "NO_WINDOW", 0, raising=False)
    from disc_detective import jobs, ripping
    monkeypatch.setattr(ripping, "rip_path", lambda path, item, rep: path)
    monkeypatch.setattr(ripping.di, "same_disc", lambda drive, h: True)
    monkeypatch.setattr(mk, "sting_root", lambda d: None)      # (not whatever disc is in the real drive)
    out = tmp_path / "out"
    out.mkdir()

    def plan(rep, mk_titles, extras=None, selected=None):
        return [{"mk": m["index"], "title_id": m["source"], "role": "extra", "length": "0:43:00", "dest": m["source"] + ".mkv"}
                for m in mk_titles if m["source"] in ids]
    monkeypatch.setattr(ripping, "plan_rip", plan)
    rep = {"content_hash": "ABCDEF12", "titles": [{"id": i, "duration": s} for i, s in on_disc]}
    job = jobs.Job("rip", lambda j: ripping.rip("E:\\", rep, str(out), "makemkvcon", j, reading_file=str(store)),
                   disc_gone=lambda d: False)
    got = job.run()
    assert job.error is None, job.error
    done, planned = got["files"], got["planned"]
    problem = got["problem"]
    mkv.app = types.SimpleNamespace(rip_problem=problem["message"] if problem else None)
    return {os.path.basename(p): open(p).read() for p in done}, planned, mkv, store


def test_same_numbers_rip_as_planned_with_no_second_reading(tmp_path, monkeypatch):
    got, planned, mkv, _ = rip(tmp_path, monkeypatch, reading(DEFAULT), DEFAULT)
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL} and planned == 1
    assert mkv.rips == [0] and mkv.reads == 0


def test_a_titles_wait_is_makemkvs_not_its_folders(tmp_path, monkeypatch):
    """Spider-Man's DVD ripped into G: (2026-12-19): the drive asleep, making the first title's work folder took 27 s,
    and its start, told before that, timed it as part of MakeMKV's opening - each of the 9 later titles told 32 s
    longer to open (5 min too long through the film). Each title's start is told once its folder's made."""
    from disc_detective import ripping
    seen = []

    class Watched(ripping._Eta):
        def left(self, i, fraction):
            if fraction == 0:
                seen.append(any(n.startswith(".ripping_") for n in os.listdir(tmp_path / "out")))
            return super().left(i, fraction)
    monkeypatch.setattr(ripping, "_Eta", Watched)
    got, _planned, _mkv, _ = rip(tmp_path, monkeypatch, reading(DEFAULT), DEFAULT, ids=(PLAY_ALL, EXTRA))
    assert len(got) == 2 and seen and all(seen)


def test_numbers_moved_rips_the_planned_title_not_the_old_number(tmp_path, monkeypatch):
    """The saved reading's numbers aren't the disc's now (read by another MakeMKV, say): number 0 is another title."""
    got, planned, mkv, store = rip(tmp_path, monkeypatch, reading(DEFAULT), EVERYTHING)
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL} and planned == 1      # never the 50-second clip
    assert mkv.rips == [0, 1] and mkv.reads == 1
    assert mk.makemkv_added(store.read_text()) == mk.makemkv_added(reading(DEFAULT))    # (not rewritten)


def test_later_titles_use_the_new_numbers_straight_away(tmp_path, monkeypatch):
    got, planned, mkv, _ = rip(tmp_path, monkeypatch, reading(DEFAULT), EVERYTHING, ids=(PLAY_ALL, EXTRA))
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL, EXTRA + ".mkv": EXTRA} and planned == 2
    assert mkv.rips == [0, 1, 2] and mkv.reads == 1        # one wasted scan, then none


def test_a_title_no_longer_listed_is_left_out_not_replaced(tmp_path, monkeypatch):
    got, planned, mkv, _ = rip(tmp_path, monkeypatch, reading(EVERYTHING), [EXTRA], ids=(CLIP,))
    assert got == {} and planned == 1
    assert mkv.reads == 1


def test_a_reading_without_messages_rips_as_before(tmp_path, monkeypatch):
    """A saved log without the scan's messages can't be compared: the number's all there is."""
    plain = "".join(l for l in reading(DEFAULT).splitlines(True) if not l.startswith("MSG:"))
    got, _, mkv, _ = rip(tmp_path, monkeypatch, plain, DEFAULT)
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL} and mkv.reads == 0


def test_no_saved_reading_reads_once_and_saves_it(tmp_path, monkeypatch):
    got, _, mkv, store = rip(tmp_path, monkeypatch, None, DEFAULT)
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL} and mkv.reads == 1 and store.exists()


SCAN = ((PLAY_ALL, 15415), (CLIP, 50), (EXTRA, 340))


def test_a_short_title_rips_from_the_one_reading(tmp_path, monkeypatch):
    """Muppets from Space's outtakes: labelled, under 2 minutes. Every reading has no minimum length, so the one
    reading lists them, and it's kept (for the next rip and TheDiscDB packets)."""
    got, planned, mkv, store = rip(tmp_path, monkeypatch, None, EVERYTHING, ids=(PLAY_ALL, CLIP), on_disc=SCAN)
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL, CLIP + ".mkv": CLIP} and planned == 2
    assert mkv.reads == 1 and mkv.rips == [0, 1]
    assert mk.makemkv_added(store.read_text()) == mk.makemkv_added(reading(EVERYTHING))


def test_a_saved_reading_serves_a_short_title_without_reading_again(tmp_path, monkeypatch):
    got, planned, mkv, _ = rip(tmp_path, monkeypatch, reading(EVERYTHING), EVERYTHING, ids=(PLAY_ALL, CLIP), on_disc=SCAN)
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL, CLIP + ".mkv": CLIP} and planned == 2 and mkv.reads == 0


def test_a_title_makemkv_doesnt_list_counts_as_not_ripped(tmp_path, monkeypatch):
    """Chuck's episodes, with no way to reach them (no sting here): said so, and the disc not read again for them."""
    got, planned, mkv, _ = rip(tmp_path, monkeypatch, reading([PLAY_ALL]), [PLAY_ALL], ids=(PLAY_ALL, "00016.m2ts"),
                               on_disc=((PLAY_ALL, 15415), ("00016.m2ts", 2521)))
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL} and planned == 2 and mkv.reads == 0


def test_a_short_one_clip_playlist_listed_as_its_stream_file_keeps_its_identity():
    """Lengths alone couldn't tell several 8-second outtakes apart."""
    ours = [{"title_id": "00742.mpls", "role": "junk", "duration": 8, "clips": "00042"},
            {"title_id": "00749.mpls", "role": "junk", "duration": 8, "clips": "00049"},
            {"title_id": "00700.mpls", "role": "loop", "duration": 8, "clips": "00070"}]
    mk = [{"index": 0, "source": "00049.m2ts", "duration": 8}, {"index": 1, "source": "00070.m2ts", "duration": 8}]
    pairs = core.map_makemkv(mk, ours, "Blu-ray")
    assert pairs[0][0]["title_id"] == "00749.mpls" and pairs[0][1] == "clip"
    assert 1 not in pairs                                  # (a menu loop stays nobody's title)


BATMAN_4K = {"format": "Blu-ray", "content_hash": "4179467980BB399FD577E24C2D0746EE", "best_guess": "Batman Begins (2005)",
             "titles": [{"id": "00009.mpls", "role": "extra", "duration": 341, "clip_list": "00008"},
                        {"id": "00020.mpls", "role": "feature", "duration": 8404, "clip_list": "00030"},
                        {"id": "00033.mpls", "role": "duplicate", "duration": 8404, "clip_list": "00030",
                         "note": "same video as 00020.mpls"}]}


def batman_listed(*sources):
    """MakeMKV's list of Batman Begins 4K: the sources given, in order, at their lengths."""
    seconds = {"00009.mpls": 341, "00020.mpls": 8404, "00033.mpls": 8404}
    return [{"index": i, "source": s, "duration": seconds[s], "duration_text": "0:00:00"} for i, s in enumerate(sources)]


def test_a_copy_makemkv_lists_in_place_of_the_film_is_ripped_as_the_film():
    """Batman Begins 4K: MakeMKV keeps 00033.mpls of the film's two copies, the scan 00020.mpls. The film was
    missing from the rip; 00033, MakeMKV's number for it, is ripped as the film."""
    from disc_detective import plan
    got = plan.plan_rip(BATMAN_4K, batman_listed("00009.mpls", "00033.mpls"), False)
    assert [(p["mk"], p["title_id"], p["dest"]) for p in got] == [
        (1, "00020.mpls", "Batman Begins (2005)/Batman Begins (2005).mkv")]
    # (the copy asked for by name: that copy, as asked -- it was skipped, renamed the film; the film asked for: 00033)
    picked = plan.plan_rip(BATMAN_4K, batman_listed("00009.mpls", "00033.mpls"), False, selected={"00033.mpls"})
    assert [(p["mk"], p["title_id"]) for p in picked] == [(1, "00033.mpls")]
    picked = plan.plan_rip(BATMAN_4K, batman_listed("00009.mpls", "00033.mpls"), False, selected={"00020.mpls"})
    assert [(p["mk"], p["title_id"]) for p in picked] == [(1, "00020.mpls")]
    # (the copy asked for, MakeMKV listing only the film: the film's rip, as the copy asked for -- Gladiator 4K's
    # 00416, a copy of 00391, was "missing")
    picked = plan.plan_rip(BATMAN_4K, batman_listed("00009.mpls", "00020.mpls"), False, selected={"00033.mpls"})
    assert [(p["mk"], p["title_id"]) for p in picked] == [(1, "00033.mpls")]
    # (both listed: each its own title, the copy left out)
    assert [p["title_id"] for p in plan.plan_rip(BATMAN_4K, batman_listed("00020.mpls", "00033.mpls"), False)] == [
        "00020.mpls"]


def test_a_rip_plan_keeps_each_titles_length_for_its_time_left():
    """The plan dropped its titles' lengths, so the rip's time left weighed them all alike: a 2-hour film the same as
    a 5-minute extra (seen replaying Enchanted's DVD, film + extras)."""
    from disc_detective import plan, ripping
    got = plan.plan_rip(BATMAN_4K, batman_listed("00009.mpls", "00020.mpls"), True)
    assert [p["seconds"] for p in got] == [341, 8404]
    assert ripping._Eta(got).sizes == [341, 8404]     # (no bytes known: by length)


def test_a_film_makemkv_doesnt_list_isnt_replaced_by_an_extra():
    """Batman Begins 4K: with the film not paired, the rip's fallback (the longest title) named the 5-minute extra
    00009 "Batman Begins (2005).mkv". The scan has the film: nothing stands in for it (the rip says it's missing)."""
    from disc_detective import plan
    rep = dict(BATMAN_4K, titles=BATMAN_4K["titles"][:2])
    assert plan.plan_rip(rep, batman_listed("00009.mpls"), False) == []
    # (nothing classified to rip: the longest title still stands in)
    rep = dict(BATMAN_4K, titles=[dict(t, role="extra") for t in BATMAN_4K["titles"][:2]])
    assert [p["title_id"] for p in plan.plan_rip(rep, batman_listed("00009.mpls"), False)] == ["00009.mpls"]


READ_ERROR = ('MSG:2003,0,3,"Error \'Scsi error - MEDIUM ERROR:L-EC UNCORRECTABLE ERROR\' occurred while reading \'/VIDEO_TS/VTS_03_1.VOB\' at offset \'12787712\'",'
              '"Error \'%1\' occurred while reading \'%2\' at offset \'%3\'","Scsi error - MEDIUM ERROR:L-EC UNCORRECTABLE ERROR","/VIDEO_TS/VTS_03_1.VOB","12787712"\n')
NONE_SAVED = 'MSG:5037,260,2,"Copy complete. 0 titles saved, 1 failed.","Copy complete. %1 titles saved, %2 failed.","0","1"\n'


def test_a_failed_rip_isnt_filed_even_with_a_partial_file_and_a_clean_exit(tmp_path, monkeypatch):
    got, planned, mkv, _ = rip(tmp_path, monkeypatch, reading(DEFAULT), DEFAULT, fail=[READ_ERROR, NONE_SAVED])
    assert got == {} and planned == 1
    assert "MEDIUM ERROR" in mkv.app.rip_problem
    assert not [f for f in os.listdir(tmp_path / "out") if f.endswith(".mkv")]


def test_a_rip_whose_work_folder_went_says_makemkv_failed_and_goes_on(tmp_path, monkeypatch):
    """Spider-Man's DVD into the scratchpad (2026-12-19): its work folder gone before MakeMKV wrote to it ("The system
    cannot find the path specified"), the rip crashed listing it (FileNotFoundError) and stopped. The title's a
    failure like any other, MakeMKV's words the problem, and the next title rips."""
    real, calls = mk.Rip.title, []

    def title(self, source, idx, work, *a, **kw):
        calls.append(idx)
        if len(calls) > 1:
            return real(self, source, idx, work, *a, **kw)
        os.rmdir(work)
        self.problem = "Error 'OS error - The system cannot find the path specified' occurred while creating"
        return False
    monkeypatch.setattr(mk.Rip, "title", title)
    got, planned, mkv, _ = rip(tmp_path, monkeypatch, reading(DEFAULT), DEFAULT, ids=(PLAY_ALL, EXTRA))
    assert got == {EXTRA + ".mkv": EXTRA} and planned == 2
    assert "cannot find the path" in mkv.app.rip_problem


def test_no_count_in_the_messages_falls_back_on_the_exit_code(tmp_path, monkeypatch):
    """As in another language: the file and a clean exit are all there is to go on."""
    got, _, mkv, _ = rip(tmp_path, monkeypatch, reading(DEFAULT), DEFAULT, fail=[])
    assert got == {PLAY_ALL + ".mkv": PLAY_ALL} and mkv.app.rip_problem is None


def test_makemkv_problem_and_count_read_its_messages():
    assert mk.makemkv_saved('MSG:5005,128,1,"1 titles saved","%1 titles saved","1"\n') == 1
    assert mk.makemkv_saved(NONE_SAVED) == 0
    assert mk.makemkv_saved(READ_ERROR) is None and mk.makemkv_saved('TINFO:0,9,0,"1 titles saved"') is None
    assert mk.makemkv_problem(READ_ERROR).startswith("Error 'Scsi error")
    assert mk.makemkv_problem(NONE_SAVED) is None            # says that it failed, not why
    assert mk.makemkv_problem('MSG:5010,0,0,"Failed to open disc","Failed to open disc"\n') == "Failed to open disc"
    assert mk.makemkv_problem('MSG:5011,0,0,"Operation successfully completed","Operation successfully completed"\n') is None
    assert mk.makemkv_problem('MSG:3016,0,1,"Title #00001.mpls was skipped","Title #%1 was skipped","00001.mpls"\n') is None


def outcome_of(monkeypatch, done, planned, problem):
    seen = []
    monkeypatch.setattr(dd_app.th, "set_dot", lambda *a: None)
    fake = types.SimpleNamespace(show_progress=lambda on: None, set_busy=lambda on: None, rip_dot=None, rep=None, cancelled=False,
                                 last_out=None, rip_short=[], rip_problem=problem, set_outcome=lambda text, colour: seen.append(text))
    dd_app.App.rip_done(fake, done, planned, None)
    return seen[0]


def test_the_outcome_shows_what_makemkv_said(monkeypatch):
    text = outcome_of(monkeypatch, [], 1, "MakeMKV says: Failed to open disc")
    assert text == "0 of 1 title ripped. MakeMKV says: Failed to open disc"


def test_the_outcome_without_a_message_stays_as_it_was(monkeypatch):
    assert outcome_of(monkeypatch, [], 2, None) == "Evidence bagged: 0 of 2 titles ripped (details in the logs)"


def test_a_title_that_recovered_says_nothing_of_earlier_problems(monkeypatch):
    assert outcome_of(monkeypatch, ["a/b.mkv"], 1, "Failed to open disc") == "Evidence bagged: 1 of 1 title ripped"


def test_added_titles_of_a_blu_ray_ignore_message_order():
    forward = reading(DEFAULT)
    backward = "".join(reversed(forward.splitlines(True)))
    assert mk.makemkv_added(forward) == mk.makemkv_added(backward) == [(PLAY_ALL, "0"), (EXTRA, "1")]
    assert mk.makemkv_added(reading(DEFAULT)) != mk.makemkv_added(reading(EVERYTHING))


def test_added_titles_of_a_dvd_keep_their_order():
    assert mk.makemkv_added(dvd_reading([1, 3, 4])) == ["1", "3", "4"]
    assert mk.makemkv_added(dvd_reading([1, 3, 4])) != mk.makemkv_added(dvd_reading([1, 2, 3, 4]))


def test_added_titles_of_text_without_them():
    assert mk.makemkv_added("") == [] and mk.makemkv_added('MSG:5011,0,0,"Done","Done"\n') == []


def test_a_reading_called_off_is_called_off_not_a_failure(tmp_path, monkeypatch):
    # The Iron Giant: MakeMKV's reading, stopped for Detect titles, ends with no titles; that's the job called off,
    # not "MakeMKV found no titles" with a traceback in errors.log
    from disc_detective import jobs, ripping
    job = jobs.Job("makemkv", lambda j: ripping.makemkv_read(str(tmp_path), "makemkvcon", j))
    monkeypatch.setattr(mk.subprocess, "Popen", lambda *a, **kw: Reading(""))
    job.stop.set()
    job.run()
    assert job.error["code"] == "cancelled"
    # not called off: no titles is a failure, said as one
    job = jobs.Job("makemkv", lambda j: ripping.makemkv_read(str(tmp_path), "makemkvcon", j))
    job.run()
    assert job.error["code"] == "failed" and "found no titles" in job.error["message"]


ADDED = ('MSG:3028,0,3,"Title #1 was added (43 cell(s), 1:29:32)","Title #%1 was added (%2 cell(s), %3)",'
         '"1","43","1:29:32"\n')
BAD = ("MSG:2003,0,3,\"Error 'Scsi error - MEDIUM ERROR:L-EC UNCORRECTABLE ERROR' occurred while reading "
       "'/VIDEO_TS/VTS_03_1.VOB' at offset '20193280'\",\"Error '%1' occurred while reading '%2' at offset '%3'\"\n")


class Endless:
    """makemkvcon reading a disc it never finishes: its first lines, then `then` for ever (None: nothing at
    all), until it's killed."""

    def __init__(self, first, then):
        self.killed, self.returncode, self.done = False, None, threading.Event()
        test = self

        def lines():
            yield from first
            while not test.killed and then is not None:
                yield then
            test.done.wait()                 # (then None: quiet till it's killed)
        self.stdout = lines()

    def kill(self):
        self.killed, self.returncode = True, -9
        self.done.set()

    terminate = kill

    def wait(self, timeout=None):
        return self.returncode


def test_a_damaged_spot_is_logged_and_the_reading_given_up_when_it_never_recovers(monkeypatch):
    # The Iron Giant: every title listed in a minute, then the same unreadable spot retried for 15 minutes and
    # more. Said once as it's met; given up after STALL_LIMIT seconds of nothing else, saying where and why
    import logging
    clock = iter(range(0, 10 ** 6, 20))
    monkeypatch.setattr(mk.time, "time", lambda: next(clock))
    procs = []
    monkeypatch.setattr(mk.subprocess, "Popen", lambda *a, **kw: procs.append(Endless([ADDED], BAD)) or procs[-1])
    # (heard on the app's own logger: not through the root, which core.setup_logging cuts it off from, nor
    # pytest's caplog, which hears a record once or twice by version)
    heard = []
    keep = logging.Handler(logging.WARNING)
    keep.emit = heard.append
    mk.logger.addHandler(keep)
    try:
        with pytest.raises(SystemExit, match="couldn't read /VIDEO_TS/VTS_03_1.VOB at 19 MB"):
            mk.Rip("makemkvcon").read_titles("dev:E:")
    finally:
        mk.logger.removeHandler(keep)
    assert procs[0].killed
    said = [r.getMessage() for r in heard if "can't read part of the disc" in r.getMessage()]
    assert len(said) == 1 and "VTS_03_1.VOB at 19 MB" in said[0]
    assert mk.read_error(ADDED) is None and mk.read_error(BAD) == ("/VIDEO_TS/VTS_03_1.VOB", 20193280)


def test_a_reading_that_says_the_same_thing_for_ever_is_given_up(monkeypatch):
    """MakeMKV caught in a loop, one line again and again: a line said before is no progress, so after
    QUIET_LIMIT seconds of nothing new the reading is given up, saying so."""
    clock = iter(range(0, 10 ** 6, 30))
    monkeypatch.setattr(mk.time, "time", lambda: next(clock))
    proc = Endless([], ADDED)
    monkeypatch.setattr(mk.subprocess, "Popen", lambda *a, **kw: proc)
    with pytest.raises(SystemExit, match=r"progress reading the disc \(dev:E:\): nothing new in 5 minutes"):
        mk.Rip("makemkvcon").read_titles("dev:E:")
    assert proc.killed


def test_a_slow_reading_still_saying_new_things_runs_to_its_end(monkeypatch):
    """The Iron Giant DVD in a healthy drive (2026-12-16): MakeMKV listed every title in 16 minutes, a new
    line at least every 94 s; a 15-minute limit on the whole reading would have stopped it a minute short.
    A reading still saying new things runs as long as it takes."""
    clock = iter(range(0, 10 ** 6, 90))
    monkeypatch.setattr(mk.time, "time", lambda: next(clock))
    lines = ['MSG:3034,0,2,"Audio stream #2 in title #%d looks empty and was skipped"\n' % n for n in range(20)]
    lines += ['TINFO:0,9,0,"1:29:32"\n', 'TINFO:0,2,0,"The Iron Giant"\n']
    monkeypatch.setattr(mk.subprocess, "Popen", lambda *a, **kw: Reading("".join(lines)))
    text = mk.Rip("makemkvcon").read_titles("dev:E:")       # (some 30 minutes on the fake clock)
    assert text.endswith('"The Iron Giant"\n')


def test_a_reading_gone_quiet_is_given_up(monkeypatch):
    """A drive stuck on a disc (the Pioneer and the Iron Giant, 2026-11-30): MakeMKV said nothing for 10
    minutes. QUIET_LIMIT seconds with no line at all gives the reading up."""
    clock = iter(range(0, 10 ** 6, 200))
    monkeypatch.setattr(mk.time, "time", lambda: next(clock))
    proc = Endless([ADDED], None)
    monkeypatch.setattr(mk.subprocess, "Popen", lambda *a, **kw: proc)
    with pytest.raises(SystemExit, match="nothing new in 5 minutes"):
        mk.Rip("makemkvcon").read_titles("dev:E:")
    assert proc.killed


def test_no_makemkv_run_uses_the_small_read_cache(monkeypatch):
    """Braveheart's 4K film (93 GB, 2026-12-17): --cache=1, a 1 MB read cache taken from MakeMKV's
    drive-list example, held its rip to 3 MB/s (9 hours; 17 without) and its reading to 50 s (32
    without, the same titles). No run has it: a rip, a reading, the drive list, the command line's."""
    runs = []

    class Proc:
        returncode = 0

        def __init__(self, cmd, **kw):
            runs.append(cmd)
            self.stdout = iter(())

        def wait(self, timeout=None):
            return 0
    ran = lambda cmd, **kw: runs.append(cmd) or types.SimpleNamespace(stdout="", returncode=0)
    monkeypatch.setattr(mk.subprocess, "Popen", Proc)
    monkeypatch.setattr(mk.subprocess, "run", ran)
    monkeypatch.setattr(core.subprocess, "run", ran)
    monkeypatch.setattr(core, "find_makemkvcon", lambda: "makemkvcon")
    rip = mk.Rip("makemkvcon")
    rip.title("dev:D:", 4, "work")
    for call in (lambda: rip.read_titles("dev:D:"), lambda: rip.discatt("D:", "sting"),
                 lambda: core.run_makemkv("D:")):
        with pytest.raises((RuntimeError, SystemExit)):          # (the fakes list nothing)
            call()
    assert len(runs) == 4                    # (the rip, the reading, the drive list, the command line's)
    assert not [r for r in runs if "--cache=1" in r]


def test_a_rips_progress_is_its_saving_not_makemkvs_opening(monkeypatch):
    """Serenity's film (2026-12-18): MakeMKV's progress through its opening of the disc (clips, playlists,
    decryption: 0.2 to 0.5 in 30 s) was told as the rip's, "45 s left", then the rip began at 1%, two hours
    left. Only its saving counts (SAVING_TASK); a run whose steps aren't named is told as before."""
    opening = ['PRGT:3404,0,"Opening Blu-ray disc"', 'PRGC:3400,0,"Processing AV clips"', "PRGV:0,12800,65536",
               "PRGV:0,33000,65536", 'MSG:5011,0,0,"Operation successfully completed","x"']
    saving = ['PRGT:5024,0,"Saving all titles to MKV files"', 'PRGC:5057,0,"Analyzing seamless segments"',
              "PRGV:0,0,65536", 'PRGC:5017,0,"Saving to MKV file"', "PRGV:0,32768,65536", "PRGV:0,65536,65536",
              'MSG:5005,128,1,"1 titles saved","%1 titles saved","1"']
    for lines, want in ((opening + saving, [0.0, 0.5, 1.0]), ([x for x in opening + saving if not x.startswith("PRG")]
                                                               + ["PRGV:0,16384,65536"], [0.25])):
        told, said = [], "\n".join(lines) + "\n"
        monkeypatch.setattr(mk.subprocess, "Popen", lambda *a, said=said, **kw: Reading(said))
        assert mk.Rip("makemkvcon").title("dev:E:", 0, "work", progress=told.append)
        assert told == want
