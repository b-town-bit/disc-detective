"""disc-detective serve: the commands as a long-running process, for a front end (the user's, 2026-11-29: the UI
separate from the work, as a web page is from its server). One request a line on stdin, its events a line each on
stdout, JSON both ways; the requests are command lines, the same words and the same answers as the command line's.

  in   {"id": 7, "cmd": ["scan", "E:\\\\", "--skip", "credits"], "state": {...}}   a command (state: optional, a
                                                                                report, as --state's file holds)
       {"cancel": 7}                                                            call request 7 off
       {"release": "E:\\\\"}                                                     a Blu-ray kept unlocked let go (out)
       {"bye": true}                                                            stop (or stdin closed)
  out  {"api": 1, "event": "ready", "version"}                                  once, first
       {"api": 1, "id": 7, "job": "scan", "event": "step" | "progress" | ... "done" | "error", ...}
       {"api": 1, "event": "note", "level", "text", "id"}                       the log's lines (--notes)

The requests that read the disc run one at a time, in turn, on one thread (one laser reads the disc: one job at a
time, and a Blu-ray opened for reading stays on the thread that opened it); those that write your case files (case,
answer, label: core.CASE_COMMANDS; suggested) on another, in turn too, so an answer saved or a label isn't kept
waiting by a rip; the other lookups (services.py: the data, TheDiscDB, the drives, the programs) each on a thread of
its own, so a download keeps nothing waiting. What the process keeps between requests is the Blu-ray unlock alone
(14 s each time otherwise): it changes no answer, only how soon it comes. Anything else a command knows of an
earlier one is handed to it in its request. docs/API.md has it all for a front end's author.
"""
import argparse
import json
import logging
import os
import queue
import sys
import threading

from . import core as di
from . import i18n
from . import jobs
from .services import QUICK

API = jobs.API


class Serve:
    """The requests' dispatcher: read(line) for each line in, write(event) for each out (a front end in this
    process can give its own; main gives stdin and stdout). Each request's job run in turn on the worker thread."""

    def __init__(self, write, base=None):
        self.write = write
        self.base = base                  # (the serve command's own options: --db and the like, each request's own
                                          #  words over them)
        self.todo = queue.Queue()         # (the disc's requests)
        self.quick = queue.Queue()        # (your case files')
        self.jobs = {}                    # {request id: its job}, waiting or running
        self.cancelled = set()
        self.unlocked = {}                # {(path, fingerprint): the Blu-ray unlocked}: kept across requests
        self.lock = threading.Lock()
        self.loose = set()                # (the threads of the requests that run on their own)
        self.running = {}                 # {worker thread's id: its request's id}, for the notes
        self.workers = [threading.Thread(target=self._work, args=(q,), daemon=True, name=name)
                        for q, name in ((self.todo, "serve-worker"), (self.quick, "serve-cases"))]
        for w in self.workers:
            w.start()

    @property
    def current(self):
        """The request the thread asking is running (else the disc's): a note's."""
        here = self.running.get(threading.get_ident())
        if here is not None:
            return here
        return self.running.get(self.workers[0].ident)

    def say(self, ev):
        with self.lock:
            try:
                self.write(ev)
            except Exception:             # (a client gone: nothing to tell it)
                pass

    def read(self, line):
        """One line in. False: stop."""
        line = line.strip()
        if not line:
            return True
        try:
            req = json.loads(line)
        except ValueError as exc:
            self.say({"api": API, "event": "error", "code": "bad-request", "message": "not JSON: %s" % exc})
            return True
        if not isinstance(req, dict):
            self.say({"api": API, "event": "error", "code": "bad-request", "message": "a request is an object"})
            return True
        if req.get("bye"):
            return False
        if "cancel" in req:
            self.cancel(req["cancel"])
            return True
        if "release" in req:
            self.release(req["release"] if isinstance(req["release"], str) else None)
            return True
        rid, cmd = req.get("id"), req.get("cmd")
        if rid is None or not isinstance(cmd, list) or not cmd or not all(isinstance(w, str) for w in cmd):
            self.say({"api": API, "id": rid, "event": "error", "code": "bad-request",
                      "message": "a request needs an id and cmd, a list of words"})
            return True
        if cmd[0] in di.SERVICE_COMMANDS and cmd[0] not in QUICK:
            # (the data's, TheDiscDB's, the drives': each on a thread of its own, none kept waiting by another)
            t = threading.Thread(target=self._one, args=((rid, cmd, req.get("state")),), daemon=True,
                                 name="serve-" + cmd[0])
            self.loose.add(t)
            t.start()
            return True
        quick = cmd[0] in di.CASE_COMMANDS or cmd[0] in QUICK
        (self.quick if quick else self.todo).put((rid, cmd, req.get("state")))
        return True

    def cancel(self, rid):
        self.cancelled.add(rid)
        job = self.jobs.get(rid)
        if job is not None:
            job.cancel()

    def release(self, path=None, keep=None):
        """The Blu-rays kept unlocked let go (path: those of that drive or folder, else all; keep(path, fingerprint):
        False for each to let go, else kept): its disc out of the drive, the library's helper (MakeMKV's, for its
        libmmbd) stopped with it. hdmv-menus 0.1.6 and later: a disc may be let go from any thread; its close on a
        thread of its own, so nothing here waits for it."""
        def same(p):
            return os.path.normcase(os.path.normpath(p or "")) == os.path.normcase(os.path.normpath(path))
        gone = [k for k in list(self.unlocked)
                if (path is None or same(k[0])) and (keep is None or not keep(*k))]
        discs = [self.unlocked.pop(k, None) for k in gone]
        discs = [d for d in discs if d is not None]
        if not discs:
            return
        di.logger.info(i18n.log("a Blu-ray kept unlocked let go: {disc} (no longer in the drive)",
                                disc=", ".join((h or "?")[:8] for _, h in gone)))
        threading.Thread(target=discs.clear, daemon=True, name="serve-release").start()

    def stop(self):
        """No more requests: the running one called off, the worker let go."""
        for rid in list(self.jobs):
            self.cancel(rid)
        for q in (self.todo, self.quick):
            q.put(None)
        for w in self.workers:
            w.join(30)
        for t in list(self.loose):
            t.join(5)

    def _work(self, todo):
        while True:
            item = todo.get()
            if item is None:
                return
            self._one(item)

    def _one(self, item):
        rid, cmd, state = item
        try:
            self.run(rid, cmd, state)
        except Exception as exc:          # (never the worker dying: told, the next request goes on)
            di.logger.exception(i18n.log("serve: request {id} failed", id=rid))
            self.say({"api": API, "id": rid, "event": "error", "code": "failed",
                      "message": "%s: %s" % (type(exc).__name__, exc)})
        finally:
            self.jobs.pop(rid, None)
            self.loose.discard(threading.current_thread())

    def parse(self, cmd):
        """A request's words as the command line's (core.make_parser): (command, args), or SystemExit with the
        parser's word on what's wrong."""
        words = list(cmd)
        command = words.pop(0) if words and words[0] in di.COMMANDS else "scan"
        if command == "serve":
            raise SystemExit("serve can't be asked for from serve")
        if "-h" in words or "--help" in words:      # (help is the command line's, on its stdout: not here)
            raise SystemExit("help isn't a request: disc-detective --help")
        ap = di.make_parser()

        def refuse(message):              # (the parser's word on what's wrong: told, not printed and exited)
            raise SystemExit(message)
        ap.error = refuse
        if self.base is not None:         # (serve's own options under the request's: --db, --imdb-dir...)
            ap.set_defaults(**{k: v for k, v in vars(self.base).items() if k not in ("paths", "command", "notes")})
        args = ap.parse_intermixed_args(words)
        args.command = command
        args.db = os.path.abspath(args.db)
        if not args.paths and command in di.DISC_COMMANDS + ("scan",):
            raise SystemExit("%s needs a disc" % command)
        return command, args

    def run(self, rid, cmd, state):
        if rid in self.cancelled:
            self.cancelled.discard(rid)
            self.say({"api": API, "id": rid, "event": "error", "code": "cancelled", "message": di.ui("called off")})
            return
        try:
            command, args = self.parse(cmd)
        except SystemExit as exc:
            self.say({"api": API, "id": rid, "event": "error", "code": "bad-request", "message": str(exc)})
            return
        if self.unlocked and command not in di.CASE_COMMANDS + di.SERVICE_COMMANDS:
            # (a disc's request: any kept unlock whose disc has left its drive let go first -- one folder's listing)
            self.release(keep=di.same_disc)
        try:
            job = di.command_job(args.paths[0] if args.paths else "", args, state=state, unlocked=self.unlocked)
        except di.CommandRefused as exc:
            self.say({"api": API, "id": rid, "event": "error", "code": exc.code, "message": str(exc)})
            return
        job.on(lambda ev: self.say(dict(ev, id=rid)))
        self.jobs[rid] = job
        self.running[threading.get_ident()] = rid
        if rid in self.cancelled:
            job.cancel()
        try:
            job.run()
        finally:
            self.running.pop(threading.get_ident(), None)
            self.cancelled.discard(rid)
            if job.error and job.kind not in di.CASE_COMMANDS + di.SERVICE_COMMANDS:     # (whatever stopped it, the disc may be another
                                                                    #  now: unlocked afresh)
                self.unlocked.clear()


class NoteHandler(logging.Handler):
    """The log's lines as note events (--notes): the client keeps the log, one writer to its files."""

    def __init__(self, serve):
        super().__init__(logging.DEBUG)
        self.serve = serve

    def emit(self, record):
        try:
            text = record.getMessage()
            if record.exc_info:
                text += "\n" + logging.Formatter().formatException(record.exc_info)
            self.serve.say({"api": API, "event": "note", "level": record.levelname, "text": text,
                            "id": self.serve.current})
        except Exception:
            pass


def download_progress(srv, every=0.15):
    """core.progress for serve: a download's bytes so far as a progress event ("download"), the request whose it is
    (its thread's, else the disc's), at most every `every` s (and its last)."""
    import time
    last = [0.0]

    def told(label, done, total):
        now = time.time()
        if now - last[0] >= every or (total and done >= total):
            last[0] = now
            srv.say({"api": API, "id": srv.current, "event": "progress", "stage": "download", "label": label,
                     "done": done, "total": total})
    return told


def private_streams():
    """The requests' stream and the events', serve's alone: copies of stdin and stdout kept for them, and the
    process's own stdin made empty and its stdout sent to stderr. A program a command runs (FFmpeg reads its stdin
    for keys) never takes a request meant for serve, and nothing printed by it, or by the work, gets among the
    events."""
    sys.stdout.flush()
    inp = os.fdopen(os.dup(sys.stdin.fileno()), "r", encoding="utf-8", newline=None)
    out = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
    empty = os.open(os.devnull, os.O_RDONLY)
    os.dup2(empty, 0)
    os.close(empty)
    if sys.stderr is None:                # (a windowed build started without one: its stray output dropped)
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), 1)
    sys.stdin = open(os.devnull, encoding="utf-8")
    sys.stdout = sys.stderr
    return inp, out


def main(args=None):
    """disc-detective serve: requests read from stdin until it closes (or {"bye": true}); 0 when it's done."""
    args = args or argparse.Namespace(notes=False)
    requests, out = private_streams()

    def write(ev):
        out.write(json.dumps(ev, default=str) + "\n")
        out.flush()
    srv = Serve(write, base=args)
    if getattr(args, "notes", False):     # (the client keeps the log: not this process's files)
        for h in list(di.logger.handlers):
            if getattr(h, "_disc_detective", False):
                di.logger.removeHandler(h)
                h.close()
        di.logger.addHandler(NoteHandler(srv))
        di.logger.setLevel(logging.DEBUG)
    di.status_hook = None                 # (a job's lines are its status events)
    di.progress = download_progress(srv)  # (a download's progress, whichever request it's for: progress events)
    srv.say({"api": API, "event": "ready", "version": di.VERSION})
    try:
        for line in requests:
            if not srv.read(line):
                break
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
    return 0
