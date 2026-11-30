"""Long work as jobs: a scan run on its own thread (or the caller's), telling what it does as events, called off on
request, and one at a time on a drive -- the single-reader rule, held for every front end (the user's,
2026-11-29: the GUI and the command line both clients of the same work).

Each event is a plain dict, JSON-ready: {"api": API, "job": kind, "event": ..., "t": seconds since the job began,
...its own fields}. The events:
  step      {"step"}: a step of the work begun (a scan's: identify, program, menus, detect, disc-menus, credits)
  progress  {"stage", "k", "n"}: a crawl's stage, k of n (menus.CRAWL_STAGES)
  status    {"text", "tone"}: a line for the user (core.log's, core.step's story)
  notice    {"what"}: a word the user should see, its words the front end's ("unsupported")
  found     {"what", ...}: a result as it settles ("match": the disc as identify named it)
  error     {"code", "message"}: "cancelled", "drive-busy", "other-disc", "disc-removed", "stopped" or "failed"
  done      {"result"}: the work's answer (a scan's report)
Nothing here knows of a window; no traceback ever reaches the user (the log has it).
"""
import contextlib
import os
import re
import sys
import threading
import time

from . import core as di
from . import i18n

API = 1

_here = threading.local()
_running = []                     # (the jobs running in this process: a helper thread's event goes to the only one)
_drives = {}                      # {drive key: threading.Lock}, this process's
_drives_lock = threading.Lock()


class Cancelled(Exception):
    """The job was called off (Job.cancel)."""


class DriveBusy(Exception):
    """Another job is reading the drive: this process's, or another Disc Detective's."""


class OtherDisc(Exception):
    """The disc in the drive isn't the one the job's report is of (or there's none)."""


def current():
    """The job running on this thread (or the only one running, for a helper thread's word), or None."""
    job = getattr(_here, "job", None)
    if job is None and len(_running) == 1:
        job = _running[0]
    return job


def emit(event, **data):
    """An event for the job running here, if any (core.log's and core.step's lines: "status")."""
    job = current()
    if job is not None:
        job.emit(event, **data)
        return True
    return False


class Job:
    """One piece of long work: work(job) run, its events sent to each listener (on(fn)), cancel() to call it off at
    its next check. drive: the drive (or folder) it reads, taken for it alone while it runs (drive_lock). disc_gone:
    whether the drive's disc was taken out, for telling a removed disc from a failure."""

    def __init__(self, kind, work, drive=None, disc_gone=None, listeners=()):
        self.kind, self.work, self.drive = kind, work, drive
        self.disc_gone = disc_gone or (lambda d: globals()["disc_gone"](d))
        self.listeners = list(listeners)
        self.stop = threading.Event()
        self.stoppers = []        # (called by cancel(): what the work is waiting on, stopped -- MakeMKV)
        self.result = self.error = None
        self.t0 = None
        self.thread = None

    def on(self, fn):
        self.listeners.append(fn)
        return fn

    def emit(self, event, **data):
        ev = {"api": API, "job": self.kind, "event": event,
              "t": round(time.time() - (self.t0 or time.time()), 1)}
        ev.update(data)
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:             # (a listener's fault is never the job's)
                di.logger.exception(i18n.log("a job's listener failed"))

    def cancel(self):
        self.stop.set()
        for fn in list(self.stoppers):
            try:
                fn()
            except Exception:
                di.logger.exception(i18n.log("stopping a job failed"))

    def check(self):
        """Called off: Cancelled."""
        if self.stop.is_set():
            raise Cancelled()

    def fail(self, code, message):
        self.error = {"code": code, "message": message}
        self.emit("error", **self.error)

    def run(self):
        """The work, on this thread: its answer (None if it didn't finish: self.error says why)."""
        _here.job, self.t0 = self, time.time()
        _running.append(self)
        where = self.drive or ""
        try:
            with drive_lock(self.drive) if self.drive else contextlib.nullcontext():
                self.result = self.work(self)
            self.emit("done", result=self.result)
        except Cancelled:
            di.logger.info(i18n.log("{job} of {drive}: called off", job=self.kind, drive=where))
            self.fail("cancelled", i18n.ui("called off"))
        except OtherDisc as exc:
            di.logger.info(i18n.log("{job} of {drive}: {error}", job=self.kind, drive=where, error=exc))
            self.fail("other-disc", str(exc))
        except DriveBusy as exc:
            di.logger.info(i18n.log("{job} of {drive}: {error}", job=self.kind, drive=where, error=exc))
            self.fail("drive-busy", str(exc))
        except di.CommandRefused as exc:  # (what it was asked can't be done: said, with its code; not a failure)
            di.logger.info(i18n.log("{job} of {drive}: {error}", job=self.kind, drive=where, error=exc))
            self.fail(exc.code, str(exc))
        except SystemExit as exc:
            msg = str(exc)
            gone = self.disc_gone(self.drive)
            # (a disc taken out isn't a problem to report: the log has it, errors.log doesn't)
            (di.logger.info if gone else di.logger.warning)(i18n.log("scan of {drive}: {error}", drive=where, error=msg)
                                                            if self.kind == "scan" else
                                                            i18n.log("{job} of {drive}: {error}", job=self.kind,
                                                                     drive=where, error=msg))
            self.fail("disc-removed" if gone else "stopped", msg)
        except Exception as exc:          # (told, never a thread dying silently)
            msg = "%s: %s" % (type(exc).__name__, exc)
            if self.disc_gone(self.drive):    # (a read failing for its disc taken out: "the device is not ready")
                di.logger.info(i18n.log("scan of {drive}: the disc was removed ({msg})", drive=where, msg=msg))
                self.fail("disc-removed", msg)
            else:
                di.logger.exception(i18n.log("scan of {drive} failed", drive=where) if self.kind == "scan" else
                                    i18n.log("{job} of {drive} failed", job=self.kind, drive=where))
                self.fail("failed", msg)
        finally:
            _running.remove(self)
            _here.job = None
        return self.result

    def start(self):
        """The work on a thread of its own (wait() for it)."""
        self.thread = threading.Thread(target=self.run, daemon=True, name="job-%s" % self.kind)
        self.thread.start()
        return self

    def wait(self, timeout=None):
        """Waited on (start's thread): True once it's finished."""
        if self.thread is not None:
            self.thread.join(timeout)
            return not self.thread.is_alive()
        return True


def disc_gone(path):
    """Whether a drive's disc has been taken out (its root not there): a folder never is."""
    return bool(path) and is_drive(path) and not os.path.isdir(path)


def is_drive(path):
    """A drive's root (E:, E:\\), not a folder on one."""
    return bool(re.fullmatch(r"[A-Za-z]:[\\/]?", path or ""))


def drive_key(path):
    """One name for a drive (or folder) however it's written: E:, e:\\, E:/."""
    p = os.path.normcase(os.path.abspath(path + ("\\" if re.fullmatch(r"[A-Za-z]:", path or "") else "")))
    return p.rstrip("\\/") or p


def lock_dir():
    return os.path.join(di.data_home(), "locks")


def _alive(pid):
    """Whether a process is still running (a lock its own, or left behind by one that died)."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x1000, False, pid)        # (PROCESS_QUERY_LIMITED_INFORMATION)
        if not h:
            return ctypes.GetLastError() == 5          # (access denied: there, someone else's)
        try:
            code = ctypes.c_ulong()
            k32.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
            return code.value == 259                   # (STILL_ACTIVE)
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextlib.contextmanager
def drive_lock(path):
    """The drive (or folder) taken for one job: this process's other jobs, and other Disc Detectives (a lock file
    under data_home/locks, its process's id in it), told DriveBusy. A lock whose process has gone is taken over. A
    home that can't be written: this process's lock alone."""
    key = drive_key(path)
    with _drives_lock:
        mine = _drives.setdefault(key, threading.Lock())
    if not mine.acquire(blocking=False):
        raise DriveBusy(i18n.ui("{drive} is being read already", drive=path))
    held = None
    try:
        held = _take_file(key, path)
        yield
    finally:
        if held:
            try:
                os.remove(held)
            except OSError:
                pass
        mine.release()


def _take_file(key, path):
    """The lock file for key, taken (its path), or None where no file can be kept; DriveBusy if another running
    Disc Detective has it."""
    name = re.sub(r"[^\w]+", "_", key).strip("_") or "root"
    try:
        os.makedirs(lock_dir(), exist_ok=True)
    except OSError:
        return None
    f = os.path.join(lock_dir(), name + ".lock")
    for _attempt in range(2):
        try:
            fd = os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                with open(f, encoding="utf-8") as fh:
                    pid = int((fh.read().strip() or "0").split()[0])
            except (OSError, ValueError):
                pid = 0
            if pid != os.getpid() and _alive(pid):
                raise DriveBusy(i18n.ui("{drive} is being read by another Disc Detective", drive=path))
            try:                          # (left behind by one that's gone: taken over)
                os.remove(f)
            except OSError:
                pass
            continue
        except OSError:
            return None
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("%d\n" % os.getpid())
        return f
    raise DriveBusy(i18n.ui("{drive} is being read by another Disc Detective", drive=path))
