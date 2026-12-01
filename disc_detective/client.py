"""A front end's way to the work: disc-detective serve, asked for each command and heard back (the user's,
2026-11-29: the UI calls the program as anyone could, nothing of the work in it). No window in this module: any
front end can use it.

    engine = Client()                                   # serve as a process of its own (or Client(inproc=True))
    req = engine.request(["scan", "E:\\\\"], state=None, on_event=told)
    req.wait()                                          # its answer: req.result, or req.error {"code", "message"}
    req.cancel()

Each event comes to on_event on the client's reader thread (a window posts it on to its own). The process is
started at the first request, and again after it's gone (a request it had: error "serve-gone"). In-process
(inproc, tests): the same dispatcher (serve.Serve) on a thread of this process, each event through JSON all the
same, so what a front end gets is what it would get from the process.
"""
import itertools
import json
import os
import subprocess
import sys
import threading

from . import jobs

NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def serve_command():
    """How to start serve: the packaged build's program, or this Python's module."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "serve"]
    return [sys.executable, "-m", "disc_detective", "serve"]


class Request:
    """One command asked of serve: its events to on_event, its answer once it's done (wait)."""

    def __init__(self, client, rid, cmd, on_event):
        self.client, self.id, self.cmd, self.on_event = client, rid, cmd, on_event
        self.result = self.error = None
        self.finished = threading.Event()

    def heard(self, ev):
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:
                from . import core
                core.logger.exception("a request's listener failed")
        if ev.get("event") == "done":
            self.result = ev.get("result")
            self.finished.set()
        elif ev.get("event") == "error":
            self.error = {"code": ev.get("code") or "failed", "message": ev.get("message") or ""}
            self.finished.set()

    def cancel(self):
        self.client.send({"cancel": self.id})

    def wait(self, timeout=None):
        """True once it's done (or stopped: error)."""
        return self.finished.wait(timeout)

    @property
    def done(self):
        return self.finished.is_set()


class Client:
    """serve, for a front end. on_note(level, text): the log's lines from serve's process (its --notes), for the
    front end's own log; in-process the log is the front end's already."""

    def __init__(self, inproc=None, on_note=None, base=()):
        self.inproc = bool(os.environ.get("DISC_DETECTIVE_INPROC")) if inproc is None else inproc
        self.on_note = on_note
        self.base = list(base)
        self.ids = itertools.count(1)
        self.waiting = {}                 # {request id: Request}
        self.lock = threading.Lock()
        self.proc = self.srv = None

    # ---- the line to serve ----
    def start(self):
        with self.lock:
            if self.inproc:
                if self.srv is None:
                    from . import serve
                    from . import core
                    self.srv = serve.Serve(lambda ev: self.heard(json.loads(json.dumps(ev, default=str))),
                                           base=core.make_parser().parse_args(self.base))
                return
            if self.proc is not None and self.proc.poll() is None:
                return
            self.proc = subprocess.Popen(serve_command() + ["--notes"] + self.base, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
            threading.Thread(target=self._listen, args=(self.proc,), daemon=True, name="serve-listener").start()

    def _listen(self, proc):
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            self.heard(ev)
        # (its process gone: whatever it had, said so; the next request starts it again)
        for rid, req in list(self.waiting.items()):
            if not req.done:
                req.heard({"api": jobs.API, "id": rid, "event": "error", "code": "serve-gone",
                           "message": "the work's process stopped"})
        self.waiting.clear()

    def heard(self, ev):
        if ev.get("event") == "note":
            if self.on_note:
                self.on_note(ev.get("level") or "INFO", ev.get("text") or "")
            return
        req = self.waiting.get(ev.get("id"))
        if req is None:
            return
        req.heard(ev)
        if req.done:
            self.waiting.pop(req.id, None)

    def send(self, obj):
        self.start()
        if self.inproc:
            self.srv.read(json.dumps(obj))
            return
        try:
            self.proc.stdin.write(json.dumps(obj, default=str) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):     # (its process gone: the listener says so to whatever was waiting)
            pass

    # ---- asking ----
    def request(self, cmd, state=None, on_event=None):
        """A command (the command line's words) asked of serve: its Request."""
        rid = next(self.ids)
        req = Request(self, rid, list(cmd), on_event)
        self.waiting[rid] = req
        msg = {"id": rid, "cmd": req.cmd}
        if state is not None:
            msg["state"] = state
        self.send(msg)
        return req

    def run(self, cmd, state=None, on_event=None, timeout=None):
        """A command asked and waited for (timeout: this long at most): its Request, done unless it timed out."""
        req = self.request(cmd, state, on_event)
        req.wait(timeout)
        return req

    def release(self, path):
        """A Blu-ray serve keeps unlocked let go (its disc out of the drive at path): nothing started for it."""
        if self.inproc and self.srv is None or not self.inproc and (self.proc is None or self.proc.poll() is not None):
            return
        self.send({"release": path})

    def close(self):
        """serve stopped: anything running called off."""
        if self.inproc:
            if self.srv is not None:
                self.srv.stop()
                self.srv = None
            return
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.stdin.write(json.dumps({"bye": True}) + "\n")
            proc.stdin.flush()
            proc.stdin.close()
            proc.wait(10)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            proc.kill()
