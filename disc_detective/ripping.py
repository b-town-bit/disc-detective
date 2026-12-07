"""Ripping, with no window in it: MakeMKV's reading of a disc's titles (makemkv_read) and the rip of a plan's titles
(rip), each as a jobs.Job's work -- the app and the command line run the same (the user's, 2026-11-29). What a step
knows of an earlier one is handed to it: the scan's report (its state), MakeMKV's reading as a file.

The rip's events (jobs.Job.emit, beside the job's own):
  progress  {"stage": "rip", "k", "n", "fraction", "file", "seconds_left"}: title k of n, how far it's got
  notice    {"what": "sting"}: our own playlists made for titles MakeMKV doesn't list;
            {"what": "renumbered"}: MakeMKV numbers the titles differently now: read again
  found     {"what": "file", "path", "title_id"}: a title ripped and in its place
Its answer: {"files", "planned", "missing" (asked for, not listed by MakeMKV), "failed" ([{"title_id", "why"}]),
"problem" ({"kind": "sting"|"makemkv", "message"} or None), "short" (titles MakeMKV reads well short), "cancelled",
"removed" (the disc taken out: the rest not ripped)}.
"""
import os
import shutil
import time

from . import core as di
from . import i18n
from . import jobs
from . import makemkv
from .plan import plan_rip, preview_titles, rip_path


def makemkv_read(drive, exe, job=None, save=None):
    """MakeMKV's reading of the disc in drive (its robot-mode text, every title), saved to save if given. job: its
    cancel() stops MakeMKV."""
    mkv = makemkv.Rip(exe, (lambda: job.stop.is_set()) if job else (lambda: False))
    if job is not None:
        job.stoppers.append(mkv.stop)
    di.logger.info(i18n.log("MakeMKV reads {drive}", drive=drive))
    try:
        reading = mkv.read_titles(makemkv.makemkv_source(drive))
    except RuntimeError:
        if job is not None:
            job.check()                     # (called off, MakeMKV stopped: not a reading gone wrong)
        raise
    if job is not None:
        job.check()
    if save:
        os.makedirs(os.path.dirname(os.path.abspath(save)) or ".", exist_ok=True)
        with open(save, "w", encoding="utf-8", newline="") as fh:
            fh.write(reading)
    return reading


def reading_from(path):
    """MakeMKV's reading kept in path, if it holds any titles, else None."""
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return text if di.parse_makemkv_log(text)["titles"] else None


PROGRESS_EVERY = 0.5                # (seconds between a rip's progress events, at least)


class _Eta:
    """Time left for a rip: from how fast its titles have gone so far (each title's share of the whole by its
    length), told once it has ripped a while (WARMUP). MakeMKV reads the disc again before each title (minutes on a
    protected one) before it says it's begun: that wait, timed on the titles so far, is added once for each title
    still to come, so a rip of many short extras isn't told as nearly over. clock: time.time, unless a test's."""

    WARMUP = 20                         # seconds of ripping before a time left is told

    def __init__(self, plan, clock=None):
        self.clock = clock or time.time
        self.lengths = [max(1.0, float(p.get("seconds") or 0)) for p in plan]
        self.total = sum(self.lengths) or 1.0
        self.waits = {}                 # {title: seconds before its ripping began (MakeMKV reading the disc)}
        self.ripped = {}                # {title: (its seconds ripped, seconds spent ripping them)}
        self.now = None                 # [title, when it started, when its ripping began or None]

    def done(self, i, fraction):
        """How much of the whole rip is done (by length), title i that far along."""
        return (sum(self.lengths[:i]) + self.lengths[i] * fraction) / self.total

    def left(self, i, fraction):
        """Seconds left, title i that far along (told from its start: fraction 0); None till it can be said."""
        now = self.clock()
        if self.now is None or self.now[0] != i:
            self.now = [i, now, None]
        if fraction > 0 and self.now[2] is None:
            self.now[2] = now
            self.waits[i] = now - self.now[1]
        if self.now[2] is not None:
            self.ripped[i] = (self.lengths[i] * fraction, now - self.now[2])
        length = sum(x for x, _ in self.ripped.values())
        spent = sum(x for _, x in self.ripped.values())
        if spent < self.WARMUP or length <= 0.01 * self.total:
            return None
        wait = sum(self.waits.values()) / len(self.waits) if self.waits else 0.0
        waits = wait * (len(self.lengths) - i - 1)
        if self.now[2] is None:         # (this title's own wait still going)
            waits += max(0.0, wait - (now - self.now[1]))
        return int(self.total * (1 - self.done(i, fraction)) / (length / spent) + waits)


def rip(drive, rep, out, exe, job, extras=False, selected=None, reading_file=None, disc_gone=None, original=False):
    """The plan's titles ripped (plan.plan_rip: rep's titles, extras or not, or just those selected; original: a film
    in its original language by default, core.rip_language), each saved where
    Plex has it under out. reading_file: MakeMKV's reading of the disc, used if it holds one, else the disc read and
    the reading kept there. job: its events and cancel() (MakeMKV stopped). The answer: see the module's word."""
    lang = {"original": True} if original else {}   # (plan_rip's: a film in its original language by default)
    disc_gone = disc_gone or job.disc_gone
    if rep.get("content_hash") and not di.same_disc(drive, rep["content_hash"]):
        raise jobs.OtherDisc(i18n.ui("the disc in {drive} isn't the one this report is of", drive=drive))
    mkv = makemkv.Rip(exe, lambda: job.stop.is_set())
    job.stoppers.append(mkv.stop)
    answer = {"files": [], "planned": 0, "missing": [], "failed": [], "problem": None, "short": [], "cancelled": False,
              "removed": False}
    undo = None
    try:
        source = makemkv.makemkv_source(drive)
        reading = reading_from(reading_file)
        if reading:
            di.logger.info(i18n.log("using MakeMKV's saved reading of the disc"))
        else:
            reading = mkv.read_titles(source)
            if reading_file:
                os.makedirs(os.path.dirname(os.path.abspath(reading_file)) or ".", exist_ok=True)
                with open(reading_file, "w", encoding="utf-8", newline="") as fh:
                    fh.write(reading)
        full = reading
        mk = di.parse_makemkv_log(reading)
        plan = plan_rip(rep, mk["titles"], extras, selected, **lang)
        # what you asked for, by the disc's own list, that MakeMKV doesn't list at all (with no minimum length,
        # every title it can reach): a sting for those
        wanted = {p["title_id"] for p in plan_rip(rep, preview_titles(rep), extras, selected, **lang)}
        missing = wanted - {p["title_id"] for p in plan}
        own = {}                           # our playlists, once there are any: {its file: the title}
        if missing and not job.stop.is_set():
            try:
                sting = mkv.sting(drive, missing, lambda: job.emit("notice", what="sting"))
                if sting:
                    source, own, undo = sting
                    reading = mkv.read_titles(source)
                    plan = plan_rip(rep, makemkv.named_titles(reading, own), extras, selected, **lang)
                    missing = wanted - {p["title_id"] for p in plan}
            except makemkv.STING_ERRORS as exc:
                # the rest of the rip goes ahead without them, from the disc as it was
                di.logger.warning(i18n.log("the sting fell through: {error}", error=exc))
                if undo:
                    undo()
                    undo = None
                source, own = makemkv.makemkv_source(drive), {}
                if not job.stop.is_set():
                    answer["problem"] = {"kind": "sting", "message": str(exc)}
        if missing:                        # (the answer says so: fewer ripped than asked for)
            di.logger.warning(i18n.log("MakeMKV doesn't list these, so they can't be ripped: {titles}",
                                       titles=", ".join(sorted(missing))))
        answer["missing"] = sorted(missing)
        answer["planned"] = len(plan) + len(missing)
        expected = makemkv.makemkv_added(reading)
        numbers = None                     # once read again: which number each title has now
        di.logger.info(i18n.log("rip {disc} from {drive} ({source}) into {folder}: {count} titles",
                                disc=(rep.get("content_hash") or "")[:8], drive=drive, source=source, folder=out,
                                count=len(plan)))
        ripping = {item["title_id"] for item in plan}
        answer["short"] = [s for s in di.lab_short_titles(full, rep.get("titles"), rep.get("format")) if s["id"] in ripping]
        for item in plan:
            di.logger.info("  " + i18n.log("MakeMKV title {number} ({title_id}, {length}) -> {dest}", number=item["mk"],
                                           title_id=item["title_id"], length=item["length"], dest=item["dest"]))
        eta = _Eta(plan)
        # One MakeMKV run per title: makemkvcon's mkv takes one title or "all", not a list, and each run rescans
        # the disc (minutes, on a protected one). A list is a requested MakeMKV feature
        # (forum.makemkv.com/forum/viewtopic.php?f=10&t=40891): once it's there, one run for the whole plan.
        for i, item in enumerate(plan):
            if job.stop.is_set():
                break
            number = item["mk"] if numbers is None else numbers.get(item["title_id"])
            if number is None:
                di.logger.warning(i18n.log("MakeMKV doesn't list {title_id} now: not ripped", title_id=item["title_id"]))
                answer["failed"].append({"title_id": item["title_id"], "why": "not-listed"})
                continue
            name = item["dest"].split("/")[-1]

            told = [0.0]

            def progress(fraction, i=i, name=name, told=told):
                # (MakeMKV says how far it's got many times a second: told twice a second at most, its start and
                # end always)
                now = time.time()
                if 0 < fraction < 1 and now - told[0] < PROGRESS_EVERY:
                    return
                told[0] = now
                job.emit("progress", stage="rip", k=i + 1, n=len(plan), fraction=round(fraction, 3), file=name,
                         seconds_left=eta.left(i, fraction), done=round(eta.done(i, fraction), 4))
            progress(0.0)
            work = os.path.join(out, ".ripping_%s_%d" % ((rep.get("content_hash") or "")[:8], item["mk"]))
            shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work)
            ok = mkv.title(source, number, work, expected, progress=progress)
            if mkv.numbers_changed and numbers is None and not job.stop.is_set():
                # numbered differently from the reading the plan used (MakeMKV's minimum title length changed, or
                # this is a backup of the disc read): read again, once, and the same titles asked for by their new
                # numbers. The kept reading stays as it was: packets use it. A second difference stops the title.
                di.logger.warning(i18n.log("MakeMKV numbers this disc's titles differently from its saved reading: reading it again"))
                job.emit("notice", what="renumbered")
                fresh = mkv.read_titles(source)
                expected = makemkv.makemkv_added(fresh)
                again = plan_rip(rep, makemkv.named_titles(fresh, own), extras, selected, **lang)
                numbers = {p["title_id"]: p["mk"] for p in again}
                number = numbers.get(item["title_id"])
                if number is None:
                    di.logger.warning(i18n.log("MakeMKV doesn't list {title_id} now: not ripped", title_id=item["title_id"]))
                else:
                    shutil.rmtree(work, ignore_errors=True)
                    os.makedirs(work)
                    progress(0.0)
                    ok = mkv.title(source, number, work, expected, progress=progress)
            files = [f for f in os.listdir(work) if f.lower().endswith(".mkv")]
            if ok and files and not job.stop.is_set():
                dest = rip_path(os.path.join(out, *item["dest"].split("/")), item, rep)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(os.path.join(work, max(files, key=lambda f: os.path.getsize(os.path.join(work, f)))), dest)
                answer["files"].append(dest)
                di.logger.info("  " + i18n.log("ripped {dest}", dest=dest))
                job.emit("found", what="file", path=dest, title_id=item["title_id"])
            elif not job.stop.is_set():
                gone = disc_gone(drive)
                why = ("numbered differently from the reading" if mkv.numbers_changed else "no file written" if ok
                       else "MakeMKV reported a failure, exit code %s" % getattr(mkv, "exit_code", "?"))
                # (a disc taken out isn't a problem to report: the log has it, errors.log doesn't)
                (di.logger.info if gone else di.logger.warning)(
                    i18n.log("MakeMKV title {number} did not rip (the disc was removed)", number=number) if gone else
                    i18n.log("MakeMKV title {number} did not rip ({why})", number=number, why=why))
                if mkv.problem and not gone:
                    answer["problem"] = {"kind": "makemkv", "message": mkv.problem}
                if gone:                   # (taken out mid-rip: the rest would only fail too)
                    shutil.rmtree(work, ignore_errors=True)
                    di.logger.info(i18n.log("the disc was removed: rip aborted"))
                    answer["removed"] = True
                    return answer
                answer["failed"].append({"title_id": item["title_id"], "why": why})
            shutil.rmtree(work, ignore_errors=True)
        answer["cancelled"] = job.stop.is_set()
        di.logger.info((i18n.log("rip finished: {ripped} of {total} titles (cancelled)", ripped=len(answer["files"]),
                                 total=answer["planned"]) if answer["cancelled"] else
                        i18n.log("rip finished: {ripped} of {total} titles", ripped=len(answer["files"]),
                                 total=answer["planned"])))
        return answer
    finally:
        if undo:
            try:
                undo()
            except OSError as exc:
                di.logger.warning(i18n.log("couldn't clean up after the sting: {error}", error=exc))
