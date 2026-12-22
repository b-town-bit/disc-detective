"""Subtitles from SubDL (subdl.com), for the dialogue check (dialogue.py): a film's English files, or a season's. Asked
with the user's own free key (Settings; 2,000 searches and 50 downloads a day), as SubDL's terms have an app do. What's
downloaded is held in memory for the scan and dropped: never written, never passed on."""
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import core as di

API = "https://api.subdl.com/api/v1/subtitles"
DOWNLOADS = "https://dl.subdl.com"
SEARCH_WAIT, DOWNLOAD_WAIT = 20, 40     # (s)
PER_PAGE = 30                           # (files listed in a search: SubDL's most)
FILE_MOST = 2 * 2 ** 20                 # (bytes of one subtitle file: more isn't one)
PACK_FILES = 200                        # (files read of one zip)


class Refused(Exception):
    """SubDL won't answer: the key isn't right, the day's allowance is used up, or it can't be reached. Its words."""


def _said(exc):
    """Why SubDL refused, in its own words where it gave some (never the address: the key's in it)."""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            got = json.loads(exc.read(2000).decode("utf-8", "replace"))
            word = got.get("message") or got.get("error")
        except (ValueError, AttributeError, OSError):
            word = None
        return "HTTP %d%s" % (exc.code, ": %s" % word if word else "")
    return str(getattr(exc, "reason", None) or type(exc).__name__)


def _fetch(url, wait):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={
                "User-Agent": di.USER_AGENT, "Accept": "application/json, application/zip"}), timeout=wait) as r:
            return r.read()
    except (OSError, ValueError) as exc:        # (HTTPError and URLError are OSErrors)
        raise Refused(_said(exc)) from None     # (from None: a traceback would show the address)


def _search(key, **what):
    """SubDL's answer to one search: {"results", "subtitles"}, both [] for a film it doesn't know."""
    query = dict({k: v for k, v in what.items() if v is not None}, languages="EN", subs_per_page=PER_PAGE, api_key=key)
    try:
        got = json.loads(_fetch(API + "?" + urllib.parse.urlencode(query), SEARCH_WAIT))
    except ValueError:
        raise Refused("an answer that isn't JSON") from None
    return {k: got.get(k) or [] for k in ("results", "subtitles")}


def listed(key, film, kind="movie", season=None):
    """The English subtitles SubDL lists for a film or a show's season, as it orders them: its own items. film: {"imdb_id",
    "tmdb_id", "name", "year"}, what's known of it. By IMDb's id, else TMDB's, else the name and year (Emma. (2020) and
    Uncle Tom have no IMDb id there); by name only a film of that year counts."""
    ways = [{"imdb_id": film.get("imdb_id")}, {"tmdb_id": film.get("tmdb_id")},
            {"film_name": film.get("name"), "year": film.get("year")}]
    for way in ways:
        if not next(iter(way.values())):
            continue
        got = _search(key, type=kind, season_number=season, **way)
        if "film_name" in way and not any(str(r.get("year")) == str(film.get("year")) for r in got["results"][:1]):
            continue
        if got["subtitles"]:
            return got["subtitles"]
    return []


def _text(data):
    """A subtitle file's bytes as text: UTF-8 where it is, else Western European (the older ones)."""
    for enc in ("utf-8-sig", "utf-16"):
        try:
            if enc != "utf-16" or data[:2] in (b"\xff\xfe", b"\xfe\xff"):
                return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("cp1252", "replace")


def download(key, item):
    """The .srt files of one listed subtitle (listed's item): {file name: its text}. {} when its zip holds none."""
    # (the key goes in the address, as SubDL's own links have it: as a header alone, a browser check answers, 403)
    path = urllib.parse.urlsplit(item.get("url") or "").path
    if not re.fullmatch(r"/subtitle/[\w-]+\.zip", path):
        return {}
    data = _fetch("%s%s?%s" % (DOWNLOADS, path, urllib.parse.urlencode({"api_key": key})), DOWNLOAD_WAIT)
    out = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist()[:PACK_FILES]:
                if info.filename.lower().endswith(".srt") and info.file_size <= FILE_MOST:
                    out[info.filename.replace("\\", "/").split("/")[-1]] = _text(z.read(info))
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError):    # (a RAR, a password, a broken file)
        return {}
    return out


EPISODE_MARKS = (r"s0*{season}[ ._]?e(\d{{1,2}})(?:[ ._]?-?[ ._]?e?(\d{{2}})(?!\d))?", r"(?<!\d)0*{season}x(\d{{1,2}})(?:-(\d{{2}})(?!\d))?")


def file_episodes(name, season):
    """The episodes of a season a file's name says it is: (1,), (15, 16) for "S06E15-16"; () when it says none."""
    for mark in EPISODE_MARKS:
        m = re.search(mark.format(season=int(season)), name, re.I)
        if m:
            first, last = int(m.group(1)), int(m.group(2) or 0)
            return tuple(range(first, last + 1)) if first < last <= first + 3 else (first,)
    return ()


def packs(items):
    """A season's listed subtitles that hold the whole season, as SubDL orders them."""
    return [i for i in items if i.get("full_season")]


def key_works(key):
    """Asked of a film every subtitle site has (The Matrix): nothing said, or Refused with why."""
    _search(key, type="movie", imdb_id="tt0133093")
