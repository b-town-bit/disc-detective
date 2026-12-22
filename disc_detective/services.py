"""The program's other commands: its data, TheDiscDB, and the drives -- what a front end asks for besides a disc's
steps and your case files (the user's, 2026-11-29: the UI separate from the work; nothing of it opened by a front
end). None takes the drive for a read: serve runs each on a thread of its own, so a download never keeps a scan or a
label waiting.

  data-info                        what disc data there is: TheDiscDB's index, IMDb's, its credits (and if stale)
  data-update [--data imdb,discdb] [--force]
                                   download or refresh it (progress events as it goes)
  data-refresh                     IMDb's credits and the MPA numbers built again if they're stale
  film-credits IMDB_ID             a film's people into your case files (IMDb's credits, else TMDB)
  find TEXT                        IMDb's films and shows whose title matches (Enter it myself's type-ahead)
  posters IMDB_ID...               small posters for them: {imdb id: file}
  episode SERIES SEASON EPISODE    an episode's name (TVmaze, else IMDb)
  discdb-lists                     Help TheDiscDB's lists: your discs it doesn't have, and those you can label better
  tmdb-id DISC                     the disc's TMDB id (TheDiscDB's form finds the film by it), kept
  packet DISC [ROOT]               a TheDiscDB packet from MakeMKV's saved reading (ROOT: the disc, or its backup)
  packet-labels DISC               what a packet would say of each title
  suggested DISC TITLE [--type T --name N --season S --episode E] | --clear
                                   an edit you've submitted on TheDiscDB, kept till its data has it
  drives [DRIVE...] [--probe] [--models]
                                   the optical drives; --probe: each one's state (ready, empty, busy) and disc's label;
                                   --models: their make and model
  disc-check PATH HASH             whether the disc there is the one fingerprinted
  reading DISC                     MakeMKV's saved reading of the disc: whether there is one (of every title), the
                                   titles it read short (of the state's titles, else the case files'), those it lists
  version [--check]                this version, and a newer one if one's been seen; --check: GitHub asked first
  tools [KEY...] [--makemkvcon F] [--vlc DIR] [--ffmpeg F] [--tesseract F]
                                   where MakeMKV, VLC, FFmpeg and Tesseract are (those given first: whether they're
                                   there), or a copy that won't run
  key-test tmdb|gemini|subdl       whether the key (--tmdb-key, --gemini-key, --subdl-key) works
  ask-ai IMAGE                     Gemini asked what film the disc's picture is (the state's report: its clues)
"""
import os

from . import core as di
from . import drives as drv
from . import i18n
from .i18n import ui

# {command: how many words it needs after it at least}
NEEDS = {"data-info": 0, "data-update": 0, "data-refresh": 0, "film-credits": 1, "find": 1, "posters": 1,
         "episode": 3, "discdb-lists": 0, "tmdb-id": 1, "packet": 1, "packet-labels": 1, "suggested": 2,
         "drives": 0, "disc-check": 2, "reading": 1, "version": 0, "tools": 0, "key-test": 1, "ask-ai": 1}
COMMANDS = tuple(NEEDS)
QUICK = ("suggested",)          # (your case files written: in turn with case, answer, label)


def _discdb_dir(args):
    return getattr(args, "discdb_dir", None) or di.default_discdb_dir()


def _online(args):
    return not getattr(args, "offline", False)


def _imdb(args):
    try:
        return di.imdb_open(args.imdb_dir, allow_download=False, log=lambda m: None)
    except Exception:
        return None


def _library_disc(args, word):
    from . import cases
    con = di.library_open(args.db)
    try:
        h = cases.disc_hash(con, word)
        row = con.execute("SELECT * FROM discs WHERE hash=?", (h,)).fetchone()
    finally:
        con.close()
    if row is None:
        raise di.CommandRefused(ui("{disc} isn't in your case files: scan it first", disc=h[:8]), "unknown-disc")
    return h, dict(row)


def _makemkv_reading(h):
    for path in (di.makemkv_log_store(h), di.makemkv_old_log_store(h)):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                return path, fh.read()
        except OSError:
            continue
    return None, None


def data_info(args, words):
    from . import credits
    imdb_dir = args.imdb_dir
    return {"discdb": di.discdb_index_info(_discdb_dir(args)), "imdb": di.imdb_index_info(imdb_dir),
            "credits": di.imdb_credits_info(imdb_dir), "credits_stale": bool(di.imdb_credits_stale(imdb_dir)),
            "mpa_stale": bool(credits.mpa_stale(imdb_dir))}


def data_update(args, words):
    which = tuple(args.data) if getattr(args, "data", None) else ("discdb", "imdb")
    got = di.update_data(args, which, force=bool(getattr(args, "force", False)), log=lambda m: di.log(m))
    di.logger.info(i18n.log("disc data updated: {result}", result=got))
    return got


def data_refresh(args, words):
    """IMDb's credits built again behind the index a scan refreshed (1.1 GB read), and the MPA numbers, if stale."""
    from . import credits
    done = {"credits": False, "mpa": False}
    if di.imdb_credits_stale(args.imdb_dir):
        try:
            di.imdb_credits_build(args.imdb_dir, log=di.logger.info)
            done["credits"] = True
        except Exception:
            di.logger.exception(i18n.log("refreshing IMDb's credits failed"))
    if credits.mpa_stale(args.imdb_dir) and _online(args):
        try:
            credits.mpa_refresh(args.imdb_dir, log=di.logger.info)
            done["mpa"] = True
        except Exception:
            di.logger.exception(i18n.log("refreshing the MPA certificate numbers failed"))
    return done


def film_credits(args, words):
    con = di.library_open(args.db)
    try:
        rows = di.film_credits(con, words[0], args.tmdb_key, args.imdb_dir, online=_online(args))
    finally:
        con.close()
    di.logger.info(i18n.log("credits of {imdb_id}: {count} in your case files", imdb_id=words[0], count=len(rows)))
    return {"imdb_id": words[0], "count": len(rows)}


def find(args, words):
    con = _imdb(args)
    if con is None:
        return {"matches": [], "imdb": False}
    try:
        return {"matches": di.imdb_lookup(con, " ".join(words)), "imdb": True}
    finally:
        con.close()


def posters(args, words):
    con = _imdb(args)
    if con is None:
        return {"posters": {}}
    try:
        cands = [c for c in (di.imdb_by_id(con, w) for w in words) if c]
    finally:
        con.close()
    return {"posters": di.thumbs_for(cands, args)}


def episode(args, words):
    series, season, number = words[:3]
    return {"name": di.episode_name(series, season, number, getattr(args, "episode_order", "aired"),
                                    tvmaze_dir=getattr(args, "tvmaze_dir", None), online=_online(args),
                                    imdb_dir=args.imdb_dir)}


def discdb_lists(args, words):
    online = _online(args) and not getattr(args, "no_discdb_online", False)
    con = di.library_open(args.db)
    index = di.discdb_index_open(_discdb_dir(args), allow_download=False)
    try:
        return {"submit": di.submission_candidates(con, index, online),
                "improve": di.improvement_candidates(con, index, online), "online": online}
    finally:
        con.close()
        if index is not None:
            index.close()


def tmdb_id(args, words):
    h, row = _library_disc(args, words[0])
    imdb_id = di.disc_imdb_id(row)
    key = getattr(args, "tmdb_key", None) or os.environ.get("TMDB_API_KEY") or None
    found = di.find_tmdb(imdb_id, key) if imdb_id else None
    if found:
        con = di.library_open(args.db)
        try:
            di.set_disc_tmdb(con, h, found)
        finally:
            con.close()
    return {"hash": h, "imdb_id": imdb_id, "tmdb": list(found) if found else None}


def packet(args, words):
    h, _row = _library_disc(args, words[0])
    path, text = _makemkv_reading(h)
    if text is None:
        raise SystemExit(ui("no saved MakeMKV reading of {disc}: scan it with MakeMKV installed", disc=h[:8]))
    out = getattr(args, "packet_dir", None) or os.path.join(os.path.dirname(args.db), "packets", "thediscdb_%s" % h[:8])
    con = di.library_open(args.db)
    try:
        pk = di.build_packet(con, h, text, out, root=words[1] if len(words) > 1 else None, find_edition=True,
                             every_title=path == di.makemkv_log_store(h))
    finally:
        con.close()
    return dict(pk, out=out)


def packet_labels(args, words):
    h, _row = _library_disc(args, words[0])
    _path, text = _makemkv_reading(h)
    if text is None:
        return {"hash": h, "reading": False, "entries": []}
    con = di.library_open(args.db)
    try:
        try:
            entries = di.packet_labels(con, h, text)[4]
        except SystemExit:                # (a reading with no titles)
            entries = []
    finally:
        con.close()
    return {"hash": h, "reading": True, "entries": entries}


def suggested(args, words):
    h, _row = _library_disc(args, words[0])
    tid = words[1]
    edit = None if args.clear else {"type": args.type, "title": args.name, "season": args.season,
                                    "episode": args.episode}
    con = di.library_open(args.db)
    try:
        di.set_suggested(con, h, tid, edit)
    finally:
        con.close()
    return {"hash": h, "title_id": tid, "submitted": None if edit is None else di.now_iso()}


def drives(args, words):
    found = list(words) or drv.optical_drives()
    got = {"drives": found}
    if getattr(args, "probe", False):
        got["states"] = [drv.probe(d) for d in found]
    if getattr(args, "models", False):
        got["models"] = drv.drive_models(found)
    return got


def reading(args, words, state=None):
    from . import cases
    con = di.library_open(args.db)
    try:
        h = cases.disc_hash(con, words[0])
        stored = [dict(r) for r in con.execute("SELECT * FROM titles WHERE hash=?", (h,))]
        row = con.execute("SELECT format FROM discs WHERE hash=?", (h,)).fetchone()
    finally:
        con.close()
    path, text = _makemkv_reading(h)
    if text is None:
        return {"hash": h, "saved": False, "whole": False, "short": [], "listed": None}
    mine = state if state and state.get("content_hash") == h else None
    fmt = (mine or {}).get("format") or (row["format"] if row else None)
    titles = (mine or {}).get("titles") or [dict(t, id=t["title_id"]) for t in stored]
    listed = {t["title_id"] for t, _x in di.map_makemkv(di.parse_makemkv_log(text)["titles"], stored, fmt).values()
              if t}
    return {"hash": h, "saved": True, "whole": path == di.makemkv_log_store(h),
            "short": di.lab_short_titles(text, titles, fmt), "listed": sorted(listed)}


def disc_check(args, words):
    return {"path": words[0], "same": bool(di.same_disc(words[0], words[1]))}


def version(args, words):
    """This version, and the newer one seen (core.known_update); --check: GitHub asked first, unless offline (a
    check that fails says why, what was seen before kept)."""
    checked, error = False, None
    if getattr(args, "check", False) and _online(args):
        try:
            di.check_for_update()
            checked = True
        except Exception as exc:          # (offline, GitHub down: said, not a failure)
            di.logger.info(i18n.log("newer version check: {error}", error=exc))
            error = str(exc)
    return {"version": di.VERSION, "newer": di.known_update(), "checked": checked, "error": error}


TOOL_FLAGS = {"makemkv": "makemkvcon", "vlc": "vlc", "ffmpeg": "ffmpeg", "tesseract": "tesseract"}


def tools(args, words):
    """Each tool (or those named): {"path": where it is (one given first), "chosen": the one given, "chosen_ok":
    whether it's there (and runs), "broken": a copy found that won't run (FFmpeg, Tesseract)}."""
    from . import menus
    from . import tools as tl
    given = {k: (getattr(args, flag, None) or "").strip() for k, flag in TOOL_FLAGS.items()}
    keys = [w for w in words if w in TOOL_FLAGS] or list(TOOL_FLAGS)
    got = {}
    for k in keys:
        p = given[k]
        if not p:
            ok = None
        elif k == "vlc":
            ok = menus.find_vlc(p) == p
        else:
            ok = os.path.isfile(p) and (k == "makemkv" or tl.runs(k, p))
        path = tl.find(k, given)
        broken = tl.found_broken(k) if k in ("ffmpeg", "tesseract") and not path else None
        got[k] = {"path": path, "chosen": p or None, "chosen_ok": ok, "broken": broken}
    return {"tools": got}


def key_test(args, words):
    """Whether a key works: TMDB's (asked for its configuration), Gemini's (asked for a word), SubDL's (a search):
    {"ok", "model", "error"}."""
    which = words[0]
    key = (getattr(args, "%s_key" % which, None) or "").strip() if which in ("tmdb", "gemini", "subdl") else ""
    if which not in ("tmdb", "gemini", "subdl"):
        raise di.CommandRefused(ui("key-test takes tmdb, gemini or subdl"), "bad-request")
    if not key:
        raise di.CommandRefused(ui("key-test {which} needs its key (--{which}-key)", which=which), "bad-request")
    try:
        if which == "tmdb":
            di.tmdb_get(key, "/configuration")
            return {"ok": True, "model": None, "error": None}
        if which == "subdl":
            from . import subdl
            subdl.key_works(key)
            return {"ok": True, "model": None, "error": None}
        _text, model = di.gemini_ask(key, "Reply with the single word OK.")
        return {"ok": True, "model": model, "error": None}
    except Exception as exc:              # (a key that doesn't work: said, not a failure)
        return {"ok": False, "model": None, "error": str(exc)}


def ask_ai(args, words, state=None):
    """Gemini asked what the picture is, with the clues of the disc's report (the state): {"text", "model",
    "answer": core.parse_ai_answer's, "error"}."""
    if not state:
        raise di.CommandRefused(ui("ask-ai needs the disc's report (--state)"), "bad-request")
    key = getattr(args, "gemini_key", None) or os.environ.get("GEMINI_API_KEY")
    if not key:
        raise di.CommandRefused(ui("ask-ai needs a Gemini key (--gemini-key)"), "bad-request")
    try:
        text, model = di.gemini_ask(key, di.ai_question(state, as_json=True), words[0])
    except Exception as exc:              # (Gemini out of reach, or the key refused: said)
        return {"text": None, "model": None, "answer": None, "error": str(exc)}
    return {"text": text, "model": model, "answer": di.parse_ai_answer(text), "error": None}


RUN = {"data-info": data_info, "data-update": data_update, "data-refresh": data_refresh, "film-credits": film_credits,
       "find": find, "posters": posters, "episode": episode, "discdb-lists": discdb_lists, "tmdb-id": tmdb_id,
       "packet": packet, "packet-labels": packet_labels, "suggested": suggested, "drives": drives,
       "disc-check": disc_check, "reading": reading, "version": version, "tools": tools, "key-test": key_test,
       "ask-ai": ask_ai}
STATEFUL = ("reading", "ask-ai")         # (a report handed in: --state's, or serve's request's)


def job(args, state=None):
    """One of these commands as a jobs.Job (no drive taken), its words checked first (CommandRefused)."""
    from . import jobs
    words = list(args.paths)
    if len(words) < NEEDS[args.command]:
        raise di.CommandRefused(ui("{command} needs {n} word(s) after it: disc-detective --help", command=args.command,
                                   n=NEEDS[args.command]), "bad-request")
    if state is None and getattr(args, "state", None):
        state = di.read_state(args.state)
    if args.command in STATEFUL:
        return jobs.Job(args.command, lambda job: RUN[args.command](args, words, state))
    return jobs.Job(args.command, lambda job: RUN[args.command](args, words))
