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


# What a listed file's name says, before it's downloaded (downloads are the scarce thing: 50 a day). Soft signs, added
# up (none decides alone); the order they give is SubDL's otherwise. Names seen 2026-12-22 (coverage.json).
USELESS = re.compile(r"commentary|(?<![a-z])forced(?![a-z])", re.I)       # (WALL·E's first: "..._eng Commentary")
EXTRAS = re.compile(r"(?<![a-z])(?:extras|bonus|special[ ._-]?features)(?![a-z])", re.I)   # (the disc's extras:
                                        # Batman v Superman's "BluRay EXTRAS")
LONE_CD = re.compile(r"(?<![a-z])cd[ ._-]?\d(?!\d)", re.I)                 # (half a film: Now You See Me 2's "CD1")
YEARS = re.compile(r"(?<!\d)(19[2-9]\d|20[0-4]\d)(?!\d)")
CUT_MARKS = {"extended": r"extended|(?<![a-z])ee(?![a-z])", "director": r"director|(?<![a-z])dc(?![a-z])",
             "unrated": r"unrated", "uncut": r"uncut", "final": r"final[ ._-]?cut", "signature": r"signature",
             "theatrical": r"theatrical"}
USELESS_SCORE = -100                    # a commentary's words or forced lines alone: never the film's dialogue
LONE_CD_SCORE = -4                      # half the film
EXTRAS_SCORE = -4                       # the bonus features' lines, not the film's
OTHER_YEAR_SCORE = -4                   # dated another year: another film ("Aladdin and the Return of Jafar (1994)")
SAME_CUT_SCORE, OTHER_CUT_SCORE = 2, -2  # naming the disc's cut / another
SOME_CUT_SCORE = -1                     # naming a longer cut when the disc's isn't known: most discs are the film as shown
# (no sign for hearing-impaired files: a disc's own English track is often one, and those matched best -- The Music
# Man's and Pocahontas' "DVD.US.Retail" HI files 100%, the plain ones after them 75-87%; library run 2026-12-23)
SAME_LENGTH_SCORE = 2                   # naming a running time the disc's film runs (an exact sign of its cut)
OTHER_SPEED_SCORE = 1                   # naming one it runs only at the other speed, PAL's or film's: PAL's 4% is near
                                        # what some cuts differ by (Iron Giant's theatrical file "[01.26.32]" from a PAL
                                        # copy would be the Signature's 1:29:59), so less than naming the disc's cut
PAL_MADE = re.compile(r"(?<![a-z])pal(?![a-z])|(?<!\d)25[ ._]?fps", re.I)   # (a file made from a PAL copy, a soft
                                        # sign: "PAL.DVD", "25fps")
DVD_FOR_BLURAY_SCORE = -1               # made from a DVD, for a Blu-ray: they matched Blu-ray discs worse (middle 80%,
                                        # Blu-ray- and web-made 95-96%: subdl_choice/sources.txt); web files are fine
# a running time a name gives: "(2.09.14 runtime)", "[01.26.32, 2.53 GiB]", "1h.38m.25s" (Now You See Me 2, Iron
# Giant, WALL·E), never a version's "2.2016" or a sound's "5.1"
RUNTIME = re.compile(r"(?<![\d.])0?([0-3])(?:h\.?|[.:])\s?([0-5]\d)m?[.:]([0-5]\d)s?(?!\d)", re.I)
LENGTH_NEAR = 90.0                      # s a running time may be off the disc's and be the same cut (rounding, logos)
DVD_MADE = re.compile(r"dvd", re.I)
BLURAY_MADE = re.compile(r"blu-?ray|bdrip|brrip|bdremux|(?<![a-z])bd(?![a-z])|uhd", re.I)


def cut_mark(text):
    """The cut a name says (CUT_MARKS' key: "extended", "director", ...), or None."""
    return next((k for k, mark in CUT_MARKS.items() if re.search(mark, text or "", re.I)), None)


def runtime_in(name):
    """The running time a file's name gives (RUNTIME), in s, or None."""
    m = RUNTIME.search(name or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None


def length_score(name, disc):
    """How much a running time a file's name gives (runtime_in) says it's the disc's cut: SAME_LENGTH_SCORE when it's
    the disc's film's (disc["seconds"]) within LENGTH_NEAR; else OTHER_SPEED_SCORE when it's that at the other speed
    (dialogue.PAL_FAST) the disc's own allows -- a file made from a PAL copy for a disc that isn't PAL, a film-speed
    file for a PAL disc, either when the disc's speed isn't known (disc["pal"] None) -- raised to SAME_LENGTH_SCORE
    when the name says it was made from a PAL copy (PAL_MADE); 0 for no time or another length."""
    from .dialogue import PAL_FAST
    said, seconds, pal = runtime_in(name), disc.get("seconds"), disc.get("pal")
    if not said or not seconds:
        return 0
    if abs(said - seconds) <= LENGTH_NEAR:
        return SAME_LENGTH_SCORE
    named_pal = bool(PAL_MADE.search(name))
    if pal is not True and abs(said - seconds / (1 + PAL_FAST)) <= LENGTH_NEAR:     # (a PAL copy's, 4% short)
        return SAME_LENGTH_SCORE if named_pal else OTHER_SPEED_SCORE
    if pal is not False and not named_pal and abs(said - seconds * (1 + PAL_FAST)) <= LENGTH_NEAR:   # (the film's)
        return OTHER_SPEED_SCORE
    return 0


def score(item, film, disc=None):
    """How worth downloading a listed file looks by its name and flags (the scores above, added). film: {"name",
    "year"} (a year in its name is no other film's: Blade Runner 2049). disc: what's known of the disc, each may be
    missing -- "cut", as a name gives it ("Extended Edition"); "seconds", its film's running time; "pal", whether it
    plays at PAL speed; "format" ("Blu-ray", "DVD")."""
    disc, name = disc or {}, "%s %s" % (item.get("release_name") or "", item.get("name") or "")
    got = USELESS_SCORE if USELESS.search(name) else 0
    got += LONE_CD_SCORE if LONE_CD.search(name) else 0
    got += EXTRAS_SCORE if EXTRAS.search(name) else 0
    years = {int(y) for y in YEARS.findall(name)} - {int(y) for y in YEARS.findall(film.get("name") or "")}
    got += OTHER_YEAR_SCORE if film.get("year") and years and all(abs(y - int(film["year"])) > 1 for y in years) else 0
    said, wanted = cut_mark(name), cut_mark(disc.get("cut"))
    if wanted:
        got += SAME_CUT_SCORE if said == wanted else OTHER_CUT_SCORE if said else 0
    elif said and said != "theatrical":
        got += SOME_CUT_SCORE
    got += length_score(name, disc)
    got += DVD_FOR_BLURAY_SCORE if disc.get("format") == "Blu-ray" and DVD_MADE.search(name) \
        and not BLURAY_MADE.search(name) else 0
    return got


def ranked(items, film, disc=None):
    """listed's items in the order worth downloading (score; disc: what's known of the disc; ties in SubDL's order).
    Nothing dropped: a file looking worse is only tried later."""
    return sorted(items, key=lambda item: -score(item, film, disc))


def packs(items):
    """A season's listed subtitles that hold the whole season, as SubDL orders them."""
    return [i for i in items if i.get("full_season")]


def key_works(key):
    """Asked of a film every subtitle site has (The Matrix): nothing said, or Refused with why."""
    _search(key, type="movie", imdb_id="tt0133093")
