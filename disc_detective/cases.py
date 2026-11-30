"""Your case files' commands: what they hold for a disc, and your word on it (the user's, 2026-11-29: the UI asks the
program for these as for a scan, the case files never opened by a front end).

  case DISC                          what the case files hold for the disc: its row, its titles as scanned, your labels
  answer DISC "TRUTH"                your answer for the disc (core.truth_for's words); --forget: none
  label DISC TITLE [--type T] [--name NAME] [--season S] [--episode E]
                                     your label for one of its titles; no type and no name (or --clear): none

DISC is the disc's fingerprint (or the start of it, as --set-truth takes), or its drive or folder, fingerprinted. None
of these read more of the disc than its fingerprint, so they don't wait for the drive: serve runs them beside a scan.
"""
import os
import re

from . import core as di
from . import i18n
from .i18n import ui

CASE_COMMANDS = ("case", "answer", "label")
HASH_RE = re.compile(r"^[0-9A-Fa-f]{6,}$")


def disc_hash(con, word):
    """The disc a command names: a drive or folder (fingerprinted), else a fingerprint or the start of one in the case
    files. A whole fingerprint not in them yet is taken as it is (case says it has nothing)."""
    if os.path.isdir(word):
        fmt, base = di.detect_format(word)
        if not fmt:
            raise di.CommandRefused(ui("{path} isn't a DVD or Blu-ray", path=word), "unknown-disc")
        return di.fingerprint(fmt, base)["hash"]
    if con.execute("SELECT 1 FROM discs WHERE hash=?", (word,)).fetchone():
        return word
    if len(word or "") >= 32 and re.fullmatch(r"\w+", word) and not HASH_RE.match(word):
        return word                       # (a whole fingerprint, as a sample's or a test's may be written)
    if not HASH_RE.match(word or ""):
        raise di.CommandRefused(ui("{word} isn't a disc: give its drive, its folder or its fingerprint", word=word),
                                "unknown-disc")
    rows = [r[0] for r in con.execute("SELECT hash FROM discs WHERE hash LIKE ?", (word.upper() + "%",))]
    if len(rows) == 1:
        return rows[0]
    if not rows and len(word) >= 32:
        return word.upper()
    raise di.CommandRefused(ui_matches(word, len(rows)), "unknown-disc")


def ui_matches(word, n):
    return i18n.ui_n("{prefix} matches {n} disc in your case files", "{prefix} matches {n} discs in your case files",
                     n, prefix=word)


def case_of(con, h, args=None):
    """What the case files hold for a disc: {"hash", "found", "disc": its row, "titles": {title id: its row},
    "labels": yours (core.get_labels), "series": its series' IMDb id, "discdb": TheDiscDB's entry (args: where its
    index is)}."""
    row = con.execute("SELECT * FROM discs WHERE hash=?", (h,)).fetchone()
    titles = {r["title_id"]: dict(r) for r in con.execute("SELECT * FROM titles WHERE hash=?", (h,))}
    return {"hash": h, "found": row is not None, "disc": dict(row) if row else None, "titles": titles,
            "labels": di.get_labels(con, h), "series": di.series_of(con, h), "discdb": discdb_hit(args, h)}


def discdb_hit(args, h):
    """TheDiscDB's entry for the disc, from its downloaded index (core.index_hit), or None."""
    if args is None:
        return None
    index = di.discdb_index_open(getattr(args, "discdb_dir", None) or di.default_discdb_dir(), allow_download=False)
    if index is None:
        return None
    try:
        return di.index_hit(index, h)
    finally:
        index.close()


def checked(args):
    """The disc a case command names, and its words checked: its fingerprint. CommandRefused for a disc it can't
    name, an answer for one not in the case files (nothing there to keep it), or words the command doesn't take."""
    con = di.library_open(args.db)
    try:
        h = disc_hash(con, args.paths[0])
        if args.command != "answer":      # (a label needs no case: yours, kept by its fingerprint)
            return h
        if not con.execute("SELECT 1 FROM discs WHERE hash=?", (h,)).fetchone():
            raise di.CommandRefused(ui("{disc} isn't in your case files: scan it first", disc=h[:8]), "unknown-disc")
    finally:
        con.close()
    more = args.paths[1:]
    if args.command == "answer" and bool(getattr(args, "forget", False)) == bool(more):
        raise di.CommandRefused(ui('answer takes the answer ("Title (Year)") or --forget'), "bad-request")
    if args.command == "label" and len(more) != 1:
        raise di.CommandRefused(ui('label takes one title: label DISC "Title 3" --type Extra --name ...'),
                                "bad-request")
    return h


def run(args, h):
    """One case command (args.command) on the disc h (checked's): its answer, a dict."""
    more = args.paths[1:]
    if args.command == "answer":
        truth = None if args.forget else " ".join(more)
        di.set_truth(args.db, h, truth)
        return {"hash": h, "truth": truth}
    con = di.library_open(args.db)
    try:
        if args.command == "case":
            return case_of(con, h, args)
        tid = more[0]
        kind, name = (None, None) if args.clear else (args.type, args.name)
        season, episode = (None, None) if args.clear else (args.season, args.episode)
        di.set_label(con, h, tid, kind, name, season, episode)
        di.logger.info(i18n.log("label of {disc} {title}: {label}", disc=h[:8], title=tid,
                                label=" ".join(w for w in (kind, name) if w) or i18n.log("(cleared)")))
        return {"hash": h, "title_id": tid, "label": di.get_labels(con, h).get(tid)}
    finally:
        con.close()


def job(args):
    """A case command as a jobs.Job, its words checked first (CommandRefused): no drive taken (it reads no more of the
    disc than its fingerprint)."""
    from . import jobs
    h = checked(args)
    return jobs.Job(args.command, lambda job: run(args, h))


def print_case(got):
    """case's answer, for someone reading."""
    if not got["found"]:
        print(ui("{disc}: not in your case files", disc=got["hash"][:8]))
        return
    d = got["disc"]
    print("%s  %s  %s" % (got["hash"][:8], d.get("format") or "?", d.get("label") or ""))
    if d.get("truth"):
        print(ui("your answer: {truth}", truth=d["truth"]))
    for tid, lab in sorted(got["labels"].items(), key=lambda kv: di._natural(kv[0])):
        print("  %s: %s" % (tid, ", ".join(str(w) for w in (lab.get("type"), lab.get("text") or lab.get("title"),
                                                               lab.get("season"), lab.get("episode")) if w)))
