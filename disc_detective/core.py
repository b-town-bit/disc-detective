#!/usr/bin/env python3
r"""
Disc Detective - figure out which movie or show is on a DVD or Blu-ray, and what
every title on it is, without reading any video.

The investigation, cheapest clue first:

  1. Fingerprint      TheDiscDB ContentHash (MD5 of stream file sizes). Instant.
  2. Database lookup  TheDiscDB online (GraphQL), then the downloaded TheDiscDB
                      index (or a local clone of github.com/TheDiscDb/data).
                      A hit usually closes the case.
  3. Disc structure   DVD IFO / Blu-ray MPLS parsing: titles, durations,
                      chapters, audio/subtitle tracks, commentary flags.
                      Classifies movie / TV / short-film collection, finds
                      episodes, play-all titles, duplicates, alternate
                      versions, extras and junk.
  4. Disc metadata    Volume label (show / season / disc number, sequel numbers,
                      truncation-aware), DVD provider ID, mastering date,
                      Blu-ray META/DL title XML, embedded cover art, optional
                      OCR of the cover with tesseract.
  5. Candidates       IMDb's non-commercial datasets, downloaded once per user and
                      indexed locally (no API key). Ranks by name, runtime,
                      release year vs mastering date and popularity; suggests
                      Plex names with the IMDb id. TMDB (optional key) is a fallback.
  6. Picture          The disc's own art, TheDiscDB box art / poster, or TMDB.

Usage:
  disc-detective D:\
  disc-detective D:\ --json > result.json
  disc-detective /path/to/backup --label PSYCH    (label override)
  disc-detective --list                           (your library of scanned discs)
  disc-detective --set-truth 3EBA9FFF "Psych S1 D2" (confirm a disc; instant next time)
  disc-detective --update-data                    (refresh IMDb + TheDiscDB data now)
  disc-detective --to-submit                      (your discs TheDiscDB doesn't have yet)
  disc-detective --to-improve                     (discs TheDiscDB has, with titles to label)
  disc-detective --packet 3EBA9FFF --makemkv-log disc02.txt   (TheDiscDB submission)
  disc-detective D:\ --keep-evidence              (dev: keep IFOs/playlists for --corpus)
  disc-detective --corpus                         (dev: re-parse and score kept discs)

(Without installing: python -m disc_detective ...  With no arguments it opens the app.)

Everything lives in ~/.disc_detective (env DISC_DETECTIVE_HOME): your library of
scanned discs, the IMDb and TheDiscDB data, the picture cache, app settings.

Optional tools, used when found: Pillow or ffmpeg (pictures), tesseract (OCR).
"""
import argparse
import datetime as _dt
import difflib
import glob
import hashlib
import itertools
import json
import logging
import logging.handlers
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import i18n
from . import naming
from . import tools
from .i18n import N_, N_log, Said, ui, ui_n
from .kinds import Role, Type, join_title, no_mark, title_parts

VERSION = "0.6.dev0"      # (between releases: the release's own, "0.6", set just before its tag)
USER_AGENT = "disc-detective/" + VERSION
# helper programs (ffmpeg, tesseract, git, makemkvcon) are console programs: on Windows each
# would flash a console window from the app, so they start without one
NO_CONSOLE = {"creationflags": 0x08000000} if os.name == "nt" else {}
PROJECT_REPO = "b-town-bit/disc-detective"   # GitHub repo that publishes the TheDiscDB index
LEGACY_HOME = os.path.join(os.path.expanduser("~"), ".disc_identify")     # name before the rename


def say(msg):
    """A progress message for the command line, in the interface's language (the default for core's
    long jobs: the IMDb and TheDiscDB downloads)."""
    print(i18n.for_ui(msg), flush=True)


def env(name, default=None):
    """DISC_DETECTIVE_<name>, or the old DISC_IDENTIFY_<name> from before the rename."""
    return os.environ.get("DISC_DETECTIVE_" + name) or os.environ.get("DISC_IDENTIFY_" + name) or default


def data_home():
    """~/.disc_detective (env DISC_DETECTIVE_HOME). Moves an old ~/.disc_detective over once."""
    if os.environ.get("DISC_DETECTIVE_HOME"):
        return os.environ["DISC_DETECTIVE_HOME"]
    home = os.path.join(os.path.expanduser("~"), ".disc_detective")
    if not os.path.exists(home) and os.path.isdir(LEGACY_HOME):
        try:
            os.rename(LEGACY_HOME, home)             # same parent folder: instant, keeps the IMDb data
        except OSError:
            return LEGACY_HOME                       # in use / no permission: keep using it
    old_settings = os.path.join(home, "disc_ripper.json")
    if os.path.exists(old_settings) and not os.path.exists(os.path.join(home, "settings.json")):
        try:
            os.replace(old_settings, os.path.join(home, "settings.json"))
        except OSError:
            pass
    return home
DISCDB_GRAPHQL = "https://thediscdb.com/graphql"
TMDB_API = "https://api.themoviedb.org/3"
# Wikidata's query service: an IMDb id's TMDB id, with no key (TheDiscDB's form asks for the TMDB one)
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")   # free-tier models; the first that answers
TMDB_IMG = "https://image.tmdb.org/t/p/w342"
# (TMDB's API terms, section 3, as of 2023-10-20: shown with its logo)
TMDB_CREDIT = "This product uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB."
# (IMDb's condition for using its non-commercial datasets: this statement, word for word)
IMDB_CREDIT = "Information courtesy of IMDb (https://www.imdb.com). Used with permission."
DISCDB_RAW = "https://raw.githubusercontent.com/TheDiscDb/data/main/data/"
# A slim index of TheDiscDB (fingerprints, big-file sizes, title lists, IMDb ids; no images),
# rebuilt weekly by a GitHub Action and published as a release asset. Override with env
# DISC_DETECTIVE_DISCDB_URL (e.g. your fork, or file:///... for testing).
DISCDB_INDEX_URL = env("DISCDB_URL") or \
    "https://github.com/%s/releases/download/discdb-index/discdb_index.sqlite.gz" % PROJECT_REPO
# Disc Detective's own releases (version tags, v0.4: the Build workflow's), asked for with the weekly index
GITHUB_API = "https://api.github.com"
UPDATE_FILE = "update.json"             # (in the data folder: the newest release last seen, for About)
DISCDB_INDEX_DB = "discdb_index.sqlite"
DISCDB_INDEX_VERSION = 1
DISCDB_MAX_AGE_DAYS = 7
DISCDB_NOTICE = ("Disc data from TheDiscDB (thediscdb.com, github.com/TheDiscDb/data), "
                 "MIT License, Copyright (c) 2021 Luke Foust.")
progress = None   # optional hook: progress(label, done_bytes, total_bytes) for GUIs
ART_POSTER = (200, 300)  # main picture box (w, h) in the GUI: posters fill it, wide stills fit its width
ART_THUMB = (64, 96)     # the row of film posters under a collection's plan
ART_PICK = (40, 60)      # beside each guess in "Not right?" and the type-ahead list

# Classification thresholds, in seconds.
JUNK_MAX = 120          # shorter than this: menus, logos, warnings
EPISODE_MIN = 18 * 60   # sitcom with ads removed is ~20 min
EPISODE_MAX = 70 * 60   # an hour drama is ~42-48 min; specials run long
FEATURE_MIN = 70 * 60
SAME_LENGTH_TOL = 2     # seconds


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def _natural(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]


def hms(seconds):
    seconds = int(round(seconds or 0))
    return "%d:%02d:%02d" % (seconds // 3600, seconds % 3600 // 60, seconds % 60)


def find_child(parent, name):
    """Case-insensitive child lookup (discs vary between upper and lower case)."""
    try:
        for entry in os.listdir(parent):
            if entry.upper() == name.upper():
                return os.path.join(parent, entry)
    except OSError:
        pass
    return None


def read_file(path):
    with open(path, "rb") as fh:
        return fh.read()


def u8(b, o):
    return b[o]


def u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def lang(b):
    s = b.decode("latin-1", "replace").strip("\0 \xff")
    return s if s.isalpha() else ""


# --------------------------------------------------------------------------
# 1. fingerprint
# --------------------------------------------------------------------------

def detect_format(root):
    bdmv = find_child(root, "BDMV")
    if bdmv and find_child(bdmv, "STREAM"):
        return "Blu-ray", bdmv
    vts = find_child(root, "VIDEO_TS")
    if vts:
        return "DVD", vts
    return None, None


SECRET_FLAGS = ("--tmdb-key", "--gemini-key", "--subdl-key")


def shown_cli(argv):
    """A command line as the log may show it: its keys hidden (--tmdb-key KEY and --tmdb-key=KEY alike)."""
    out = list(argv)
    for i, w in enumerate(out):
        flag = w.split("=", 1)[0]
        if flag in SECRET_FLAGS and "=" in w:
            out[i] = flag + "=***"
        elif w in SECRET_FLAGS and i + 1 < len(out):
            out[i + 1] = "***"
    return " ".join('"%s"' % w if " " in w else w for w in out)


def content_hash(sizes):
    """TheDiscDB ContentHash: MD5 over each file size as little-endian int64."""
    md5 = hashlib.md5()
    for size in sizes:
        md5.update(struct.pack("<q", size))
    return md5.hexdigest().upper()


def fingerprint(fmt, base):
    d = find_child(base, "STREAM") if fmt == "Blu-ray" else base
    # one directory listing gives every size and date (scandir: no per-file stat on Windows,
    # which matters on an optical drive with hundreds of stream files)
    with os.scandir(d) as it:
        entries = [e for e in it if e.is_file() and (fmt != "Blu-ray" or e.name.lower().endswith(".m2ts"))]
    stats = sorted(((e.name, e.stat()) for e in entries), key=lambda x: x[0].upper())
    return {
        "hash": content_hash(st.st_size for _, st in stats),
        "files": [(f, st.st_size) for f, st in stats],
        "newest_mtime": max((st.st_mtime for _, st in stats), default=None),
    }


def same_disc(root, content_hash):
    """Whether the disc in root is still the one fingerprinted (its content_hash): the fingerprint
    taken again (one folder's listing of sizes: quick), before anything else is done to it. A
    case's folder rebuilt from its evidence (a sample): yes. No disc, or unreadable: no."""
    if load_sample(root):
        return True
    try:
        fmt, base = detect_format(root)
        return bool(fmt) and fingerprint(fmt, base)["hash"] == content_hash
    except OSError:
        return False


# --------------------------------------------------------------------------
# 2. TheDiscDB lookup
# --------------------------------------------------------------------------

DISCDB_QUERY = """
query ($hash: String) {
  mediaItems(where: { releases: { some: { discs: { some: { contentHash: { eq: $hash } } } } } }) {
    nodes {
      title year type
      releases {
        slug title year locale regionCode
        discs { index name format contentHash
          titles { index duration sourceFile segmentMap displaySize
            item { title type season episode } } } } } }
}"""


def discdb_online(content_hash_value, timeout=15):
    body = json.dumps({"query": DISCDB_QUERY, "variables": {"hash": content_hash_value}}).encode()
    req = urllib.request.Request(DISCDB_GRAPHQL, data=body, headers={
        "Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    if data.get("errors"):
        raise RuntimeError(data["errors"][0].get("message", "GraphQL error"))
    for node in data["data"]["mediaItems"]["nodes"]:
        for rel in node.get("releases") or []:
            for disc in rel.get("discs") or []:
                if (disc.get("contentHash") or "").upper() == content_hash_value:
                    return {
                        "source": "thediscdb.com",
                        "title": node.get("title"), "year": node.get("year"), "type": node.get("type"),
                        "release": rel.get("title") or rel.get("slug"), "slug": rel.get("slug"),
                        "locale": rel.get("locale"),
                        "disc": disc.get("name"), "format": disc.get("format"),
                        "titles": [{
                            "source": t.get("sourceFile"), "duration": t.get("duration"),
                            "size": t.get("displaySize"),
                            "item": (t.get("item") or {}),
                        } for t in disc.get("titles") or []],
                    }
    return None


def discdb_boxset(hit, index=None, repo=None):
    """The TheDiscDB box set this disc belongs to, or None: {"title", "year", "slug", "folder",
    "front", "disc": its name in the set, "number", "count"}. A box set's discs are filed under
    each film in a release of the set's own slug (the Indiana Jones bonus disc: under Raiders,
    in 2021-indiana-jones-4-movie-collection-4k), and boxset.json lists them by name."""
    slug, name = (hit or {}).get("slug"), (hit or {}).get("disc") or ""
    if not slug:
        return None
    sets = []
    if index is not None:
        try:
            sets = [(r[0], r[1], r[2], r[3], r[4], json.loads(r[5] or "[]")) for r in index.execute(
                "SELECT slug, folder, title, year, front, discs FROM boxsets WHERE slug=?", (slug,))]
        except Exception:                 # an index from before box sets were in it
            sets = []
    elif repo:
        for f in glob.glob(os.path.join(repo, "data", "sets", "*", "boxset.json")):
            try:
                with open(f, encoding="utf-8-sig") as fh:
                    b = json.load(fh)
            except (OSError, ValueError):
                continue
            if b.get("Slug") == slug:
                d = os.path.dirname(f)
                sets.append((slug, os.path.basename(d), b.get("Title"), _int(b.get("Year")),
                             1 if os.path.exists(os.path.join(d, "front.jpg")) else 0,
                             [{"index": x.get("Index"), "name": x.get("Name"), "format": x.get("Format"),
                               "slug": x.get("Slug")} for x in b.get("Discs") or []]))
    norm = lambda x: re.sub(r"[^a-z0-9]+", "", (x or "").lower())
    film = norm("%s %s" % (hit.get("title") or "", hit.get("year") or ""))
    others = set()                        # the names of the release's other discs
    if index is not None:
        try:
            others = {norm(r[0]) for r in index.execute("SELECT disc FROM discs WHERE slug=?", (slug,))} - {norm(name)}
        except Exception:
            pass
    for _, folder, title, year, front, discs in sets:
        mine = next((d for d in discs if norm(d.get("name")) == norm(name)), None)
        if not mine:
            # a film's disc is often just "4K" in its own file and the film's name in the set's:
            # the one disc of the set filed under this film that isn't another disc by name
            # (Raiders: its 4K disc, not the bonus disc that's also filed under it)
            under = [d for d in discs if norm(d.get("title_slug")) == film and norm(d.get("name")) not in others]
            mine = under[0] if len(under) == 1 else None
        # the release is the set's own, so the disc is in it even when which disc stays unknown
        return {"title": title, "year": year, "slug": slug, "folder": folder, "front": bool(front),
                "disc": (mine or {}).get("name") or name, "number": (mine or {}).get("index"),
                "count": len(discs) or None}
    return None


HASH_RE = re.compile(r'"ContentHash"\s*:\s*"([0-9A-Fa-f]{32})"')
HSH_RE = re.compile(r"^HSH:\d+,([^,]*),.*,(\d+)\s*$")


def discdb_local_index(repo):
    """Build (and cache) hash -> disc json path, plus big-file size -> disc paths."""
    data = os.path.join(repo, "data")
    cache = os.path.join(repo, ".disc_detective_index.json")
    stamp = os.path.getmtime(os.path.join(repo, ".git")) if os.path.exists(os.path.join(repo, ".git")) else 0
    if os.path.exists(cache):
        try:
            with open(cache, encoding="utf-8") as fh:
                idx = json.load(fh)
            if idx.get("stamp") == stamp and idx.get("version") == VERSION and idx.get("sep") == "/":
                return idx
        except (OSError, ValueError):
            pass
    hashes, sizes, imdb = {}, {}, {}

    def rel_of(p):                      # always "/" (Windows would give backslashes)
        return os.path.relpath(p, data).replace(os.sep, "/")
    for dirpath, _, filenames in os.walk(data):
        for fn in filenames:
            path = os.path.join(dirpath, fn)
            if fn == "metadata.json" and "cover.jpg" in filenames:
                try:
                    with open(path, encoding="utf-8-sig") as fh:
                        ext = (json.load(fh).get("ExternalIds") or {})
                    if ext.get("Imdb"):
                        imdb[ext["Imdb"]] = rel_of(dirpath)
                except (OSError, ValueError, AttributeError):
                    pass
            elif re.match(r"disc\d+\.json$", fn):
                with open(path, encoding="utf-8-sig", errors="replace") as fh:
                    m = HASH_RE.search(fh.read(4096))
                if m:
                    hashes[m.group(1).upper()] = rel_of(path)
            elif re.match(r"disc\d+\.txt$", fn):
                rel = rel_of(path)[:-4] + ".json"
                with open(path, encoding="utf-8-sig", errors="replace") as fh:
                    for line in fh:
                        if line.startswith("HSH:"):
                            m = HSH_RE.match(line.strip())
                            if m and int(m.group(2)) >= 50_000_000:
                                sizes.setdefault(m.group(2), []).append(rel)
    idx = {"version": VERSION, "sep": "/", "stamp": stamp, "hashes": hashes, "sizes": sizes, "imdb": imdb}
    try:
        with open(cache, "w", encoding="utf-8") as fh:
            json.dump(idx, fh)
    except OSError:
        pass
    return idx


def describe_local_disc(repo, rel):
    data = os.path.join(repo, "data")
    with open(os.path.join(data, rel), encoding="utf-8-sig") as fh:
        disc = json.load(fh)
    parts = rel.replace("\\", "/").split("/")
    release = {}
    rel_json = os.path.join(data, os.path.dirname(rel), "release.json")
    if os.path.exists(rel_json):
        with open(rel_json, encoding="utf-8-sig") as fh:
            release = json.load(fh)
    return {
        "source": "local TheDiscDB clone",
        "title": parts[1] if len(parts) > 1 else rel,
        "type": parts[0] if parts else None,
        "release": release.get("Title") or (parts[2] if len(parts) > 2 else None),
        "disc": disc.get("Name"), "format": disc.get("Format"),
        "titles": [{
            "source": t.get("SourceFile"), "duration": t.get("Duration"), "size": t.get("DisplaySize"),
            "item": {k.lower(): v for k, v in (t.get("Item") or {}).items() if k != "Chapters"},
        } for t in disc.get("Titles") or []],
        "path": rel,
    }


def discdb_lookup(fp, repo=None, online=True, index=None):
    """The downloaded index first, then a local clone; thediscdb.com only for a disc neither has, for
    what's been added since (no connection: said in errors, and the scan goes on)."""
    result = {"hit": None, "near": [], "errors": []}
    if index is not None:
        result["hit"] = index_hit(index, fp["hash"])
    if result["hit"] is None and repo:
        idx = discdb_local_index(repo)
        rel = idx["hashes"].get(fp["hash"])
        if rel:
            result["hit"] = describe_local_disc(repo, rel)
    if result["hit"] is None and online:
        try:
            result["hit"] = discdb_online(fp["hash"])
        except Exception as exc:  # network down, schema change, etc.
            result["errors"].append("online lookup failed: %s" % exc)
    if result["hit"] is None and index is not None and not repo:
        result["near"] = index_near(index, fp)
    if result["hit"] is None and repo:
        # near match: discs sharing several large, exact file sizes. Ignore sizes that
        # are common across the database (standard 1 GB VOB splits, padding files).
        votes = {}
        big = sorted({s for _, s in fp["files"] if s >= 50_000_000})
        useful = [s for s in big if 0 < len(idx["sizes"].get(str(s), [])) <= 3]
        for s in useful:
            for rel in set(idx["sizes"].get(str(s), [])):
                votes[rel] = votes.get(rel, 0) + 1
        for rel, n in sorted(votes.items(), key=lambda kv: -kv[1])[:3]:
            if n >= 2:
                result["near"].append({"path": rel, "shared_large_files": n, "of": len(big)})
    return result


# --------------------------------------------------------------------------
# 2b. TheDiscDB slim index (built by the publishing Action, downloaded by everyone)
# --------------------------------------------------------------------------

DISCDB_INDEX_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE discs (hash TEXT PRIMARY KEY, path TEXT, kind TEXT, title TEXT, year INT, release TEXT,
                    slug TEXT, disc TEXT, format TEXT, front INT, titles TEXT, locale TEXT);
CREATE TABLE sizes (size INT, path TEXT);
CREATE TABLE posters (imdb TEXT PRIMARY KEY, folder TEXT, title TEXT, year INT);
CREATE TABLE prints (folder TEXT, release TEXT, print TEXT);
CREATE TABLE boxsets (slug TEXT, folder TEXT, title TEXT, year INT, front INT, discs TEXT);
"""
# boxsets: TheDiscDB's box sets (data/sets/<Title (Year)>/boxset.json). Their discs are filed
# under each film's folder in a release of the box set's slug; this says which set it is.
# prints: a fingerprint (image_print, hex) of each release's front.jpg, for finding a disc
# by its own cover art. Built only where the images are checked out (and Pillow is there).


def _git_paths(repo, *patterns):
    """Paths git tracks (works in a sparse, blobless checkout where images aren't on disk)."""
    try:
        out = subprocess.run(["git", "-C", repo, "ls-files", "--", *patterns], capture_output=True,
                             text=True, encoding="utf-8", timeout=300, **NO_CONSOLE)
    except (OSError, subprocess.SubprocessError):
        return None
    return set(out.stdout.splitlines()) if out.returncode == 0 else None


def discdb_build_index(repo, out_path, commit=None, log=say):
    """TheDiscDB data checkout -> slim SQLite index. Images need not be checked out."""
    import sqlite3
    data = os.path.join(repo, "data")
    images = _git_paths(repo, "data/**/front.jpg", "data/**/cover.jpg") \
        if os.path.exists(os.path.join(repo, ".git")) else None
    has = (lambda rel: ("data/" + rel) in images) if images is not None \
        else (lambda rel: os.path.exists(os.path.join(data, rel)))
    tmp = out_path + ".building"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.executescript(DISCDB_INDEX_SCHEMA)
    meta_cache, n_discs, n_sizes, n_prints = {}, 0, 0, 0

    def title_meta(folder):
        if folder not in meta_cache:
            m = {}
            try:
                with open(os.path.join(data, folder, "metadata.json"), encoding="utf-8-sig") as fh:
                    m = json.load(fh)
            except (OSError, ValueError):
                pass
            meta_cache[folder] = m
        return meta_cache[folder]

    n_sets = 0
    for dirpath, dirs, files in os.walk(data):
        dirs.sort()
        rel_dir = os.path.relpath(dirpath, data).replace(os.sep, "/")
        parts = rel_dir.split("/")
        if len(parts) == 2 and parts[0] == "sets" and "boxset.json" in files:
            try:
                with open(os.path.join(dirpath, "boxset.json"), encoding="utf-8-sig") as fh:
                    b = json.load(fh)
            except (OSError, ValueError):
                b = None
            if b and b.get("Slug"):
                discs = [{"index": d.get("Index"), "name": d.get("Name"), "format": d.get("Format"),
                          "slug": d.get("Slug"), "title_slug": d.get("TitleSlug")} for d in b.get("Discs") or []]
                con.execute("INSERT INTO boxsets VALUES (?,?,?,?,?,?)",
                            (b["Slug"], parts[1], b.get("Title") or parts[1], _int(b.get("Year")),
                             1 if has(rel_dir + "/front.jpg") else 0, json.dumps(discs, separators=(",", ":"))))
                n_sets += 1
            continue
        if len(parts) == 2 and parts[0] in ("movie", "series") and "metadata.json" in files:
            m = title_meta(rel_dir)
            imdb = (m.get("ExternalIds") or {}).get("Imdb")
            if imdb and has(rel_dir + "/cover.jpg"):
                con.execute("INSERT OR IGNORE INTO posters VALUES (?,?,?,?)",
                            (imdb, rel_dir, m.get("Title"), _int(m.get("Year"))))
        if len(parts) != 3 or parts[0] not in ("movie", "series"):
            continue
        folder = "/".join(parts[:2])
        m = title_meta(folder)
        release = {}
        if "release.json" in files:
            try:
                with open(os.path.join(dirpath, "release.json"), encoding="utf-8-sig") as fh:
                    release = json.load(fh)
            except (OSError, ValueError):
                pass
        front = 1 if has(rel_dir + "/front.jpg") else 0
        if front and os.path.exists(os.path.join(dirpath, "front.jpg")):
            fpr = image_print(os.path.join(dirpath, "front.jpg"))
            if fpr is not None:
                con.execute("INSERT INTO prints VALUES (?,?,?)", (folder, parts[2], "%064x" % fpr))
                n_prints += 1
        for fn in sorted(files):
            path = rel_dir + "/" + fn
            if re.match(r"disc\d+\.json$", fn):
                try:
                    with open(os.path.join(dirpath, fn), encoding="utf-8-sig") as fh:
                        d = json.load(fh)
                except (OSError, ValueError):
                    continue
                h = (d.get("ContentHash") or "").upper()
                if not re.fullmatch(r"[0-9A-F]{32}", h):
                    continue
                titles = [{"source": t.get("SourceFile"), "duration": t.get("Duration"),
                           "size": t.get("DisplaySize"),
                           "item": {k.lower(): v for k, v in (t.get("Item") or {}).items() if k != "Chapters"}}
                          for t in d.get("Titles") or []]
                title = m.get("Title") or re.sub(r"\s*\(\d{4}\)$", "", parts[1])
                year = _int(m.get("Year")) or _int((re.search(r"\((\d{4})\)$", parts[1]) or [None, None])[1])
                con.execute("INSERT OR IGNORE INTO discs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (h, path, parts[0], title, year, release.get("Title") or parts[2],
                             release.get("Slug") or parts[2], d.get("Name"), d.get("Format"), front,
                             json.dumps(titles, separators=(",", ":")), release.get("Locale")))
                n_discs += 1
            elif re.match(r"disc\d+\.txt$", fn):
                jpath = path[:-4] + ".json"
                rows = set()
                with open(os.path.join(dirpath, fn), encoding="utf-8-sig", errors="replace") as fh:
                    for line in fh:
                        if line.startswith("HSH:"):
                            mm = HSH_RE.match(line.strip())
                            if mm and int(mm.group(2)) >= 50_000_000:
                                rows.add((int(mm.group(2)), jpath))
                con.executemany("INSERT INTO sizes VALUES (?,?)", sorted(rows))
                n_sizes += len(rows)
    con.execute("CREATE INDEX ix_sizes ON sizes(size)")
    built = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    n_posters = con.execute("SELECT COUNT(*) FROM posters").fetchone()[0]
    con.executemany("INSERT INTO meta VALUES (?,?)", [
        ("version", str(DISCDB_INDEX_VERSION)), ("built", built), ("commit", commit or ""),
        ("discs", str(n_discs)), ("posters", str(n_posters)), ("prints", str(n_prints)), ("boxsets", str(n_sets)),
        ("notice", DISCDB_NOTICE)])
    con.commit()
    con.execute("VACUUM")
    con.close()
    os.replace(tmp, out_path)
    log(Said("TheDiscDB index: {discs} discs, {sizes} large-file sizes, {posters} posters, {prints} cover prints -> {path}",
             discs=n_discs, sizes=n_sizes, posters=n_posters, prints=n_prints, path=out_path))
    return out_path


def default_discdb_dir():
    return env("DISCDB_DIR") or os.path.join(data_home(), "discdb")


def _stream(resp, dest, label):
    """Copy an HTTP response to dest, reporting progress through the `progress` hook."""
    total = _int(resp.headers.get("Content-Length")) if getattr(resp, "headers", None) else None
    done = 0
    with open(dest, "wb") as fh:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if progress:
                progress(label, done, total)
    return done


def discdb_index_download(discdb_dir, force=False, log=say):
    """Fetch the published index when missing or older than a week (ETag: unchanged = no download)."""
    import gzip, sqlite3
    os.makedirs(discdb_dir, exist_ok=True)
    path = os.path.join(discdb_dir, DISCDB_INDEX_DB)
    etag_file = path + ".etag"
    if os.path.exists(path) and not force:
        age = (_dt.datetime.now().timestamp() - os.path.getmtime(path)) / 86400
        if age < DISCDB_MAX_AGE_DAYS:
            return False
    # (and, as often, whether there's a newer Disc Detective: no check of its own, About shows it)
    try:
        check_for_update()
    except Exception as exc:                  # (never in the index's way)
        logging.getLogger("disc_detective").info("newer version check: %s", exc)
    headers = {"User-Agent": USER_AGENT}
    if os.path.exists(path) and os.path.exists(etag_file):
        with open(etag_file, encoding="utf-8") as fh:
            headers["If-None-Match"] = fh.read().strip()
    log(Said("checking for a newer TheDiscDB index ...") if os.path.exists(path) else Said("downloading the TheDiscDB index ..."))
    try:
        resp = urllib.request.urlopen(urllib.request.Request(DISCDB_INDEX_URL, headers=headers), timeout=60)
    except urllib.error.HTTPError as exc:
        if exc.code == 304:                    # unchanged since our copy
            os.utime(path)
            return False
        raise
    gz = path + ".gz.part"
    with resp:
        _stream(resp, gz, "TheDiscDB index")
        etag = resp.headers.get("ETag") if getattr(resp, "headers", None) else None
    part = path + ".part"
    with gzip.open(gz, "rb") as src, open(part, "wb") as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)
    os.remove(gz)
    con = sqlite3.connect(part)
    try:
        meta = dict(con.execute("SELECT key, value FROM meta"))
    finally:
        con.close()
    if _int(meta.get("version")) != DISCDB_INDEX_VERSION:
        os.remove(part)
        raise RuntimeError("TheDiscDB index format %s needs a different version of this program" % meta.get("version"))
    os.replace(part, path)
    if etag:
        with open(etag_file, "w", encoding="utf-8") as fh:
            fh.write(etag)
    log(Said("TheDiscDB index: {discs} discs, built {date}", discs=meta.get("discs"), date=meta.get("built")))
    return True


def discdb_index_open(discdb_dir, allow_download=True, force=False, log=say, errors=None):
    """sqlite connection to the index (downloading/refreshing it first when allowed), or None."""
    import sqlite3
    path = os.path.join(discdb_dir, DISCDB_INDEX_DB)
    if allow_download:
        try:
            discdb_index_download(discdb_dir, force=force, log=log)
        except Exception as exc:              # offline / not published yet: use what we have
            if errors is not None:
                errors.append("index download failed: %s" % exc)
    if not os.path.exists(path):
        return None
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def version_key(v):
    """A version, for comparing: "0.10" after "0.9", "0.3.0" the same as "0.3", and a copy between releases
    ("0.4.dev0", main's from source after 0.3 is out) after the last release but before its own."""
    m = re.match(r"\D*(\d+(?:\.\d+)*)(.*)", str(v or ""))
    if not m:
        return ((), 1)
    nums = [int(x) for x in m.group(1).split(".")]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return (tuple(nums), 0 if re.search(r"dev|a|b|rc|pre", m.group(2), re.I) else 1)


def latest_release(timeout=15):
    """Disc Detective's newest release on GitHub: a version tag (v0.4), not a draft or pre-release, nor the TheDiscDB
    index's. {"version", "url": its page, "notes", "published", "assets": {file name: download address}}, or None."""
    req = urllib.request.Request("%s/repos/%s/releases?per_page=30" % (GITHUB_API, PROJECT_REPO),
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        releases = json.load(resp)
    ours = [r for r in releases if re.fullmatch(r"v\d+(\.\d+)*", r.get("tag_name") or "")
            and not r.get("draft") and not r.get("prerelease")]
    if not ours:
        return None
    r = max(ours, key=lambda r: version_key(r["tag_name"]))
    return {"version": r["tag_name"][1:], "url": r.get("html_url"), "notes": r.get("body") or "",
            "published": (r.get("published_at") or "")[:10],
            "assets": {a["name"]: a["browser_download_url"] for a in r.get("assets") or []}}


def check_for_update():
    """Ask GitHub for the newest release, and note it (UPDATE_FILE) for the About box: the newer one, or None."""
    rel = latest_release()
    os.makedirs(data_home(), exist_ok=True)
    with open(os.path.join(data_home(), UPDATE_FILE), "w", encoding="utf-8") as fh:
        json.dump({"checked": now_iso(), "release": rel}, fh)
    return rel if rel and version_key(rel["version"]) > version_key(VERSION) else None


def known_update():
    """The newer release last seen (check_for_update), or None: this version's as new or newer, or none seen."""
    try:
        with open(os.path.join(data_home(), UPDATE_FILE), encoding="utf-8") as fh:
            rel = json.load(fh).get("release")
    except (OSError, ValueError, AttributeError):
        return None
    return rel if rel and version_key(rel.get("version")) > version_key(VERSION) else None


def discdb_index_info(discdb_dir):
    """For settings screens: what the local index is and when it was built."""
    import sqlite3
    path = os.path.join(discdb_dir, DISCDB_INDEX_DB)
    if not os.path.exists(path):
        return None
    try:
        con = sqlite3.connect(path)
        meta = dict(con.execute("SELECT key, value FROM meta"))
        con.close()
    except sqlite3.Error:
        return None
    meta["checked"] = _dt.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
    meta["path"] = path
    return meta


def index_hit(con, h):
    r = con.execute("SELECT * FROM discs WHERE hash=?", (h,)).fetchone()
    if not r:
        return None
    built = (con.execute("SELECT value FROM meta WHERE key='built'").fetchone() or [""])[0]
    return {"source": "TheDiscDB index (%s)" % built[:10], "title": r["title"], "year": r["year"],
            "type": r["kind"], "release": r["release"], "slug": r["slug"], "disc": r["disc"],
            "format": r["format"], "titles": json.loads(r["titles"] or "[]"), "path": r["path"],
            "front": bool(r["front"]),
            # (the release's language and country, "en-us": an index built before it was kept has none)
            "locale": r["locale"] if "locale" in r.keys() else None}


HOME_COUNTRY = None        # this computer's country, for a release whose own isn't known: None, its locale's (tests set it)


def us_release(hit):
    """Whether a TheDiscDB release is an American one: its locale says ("en-us"); not known (an index from before
    locales were kept), this computer's country does."""
    loc = (hit or {}).get("locale") or ""
    if loc:
        return bool(re.search(r"(^|[-_])us$", loc.strip(), re.I))
    if HOME_COUNTRY:
        return HOME_COUNTRY.upper() == "US"
    import locale
    try:
        here = locale.getlocale()[0] or ""
    except ValueError:
        here = ""
    here = here or os.environ.get("LANG", "")
    return bool(re.search(r"([-_]US\b)|United States", here))


def discdb_film_name(hit, imdb_name):
    """The name for a film TheDiscDB knows, IMDb's by its id (imdb_name) to hand: IMDb's, which is the American
    one ("Harry Potter and the Sorcerer's Stone"), for an American release; else TheDiscDB's, which is TMDB's
    and the original's ("...Philosopher's Stone": a UK release's, and a German one's English name)."""
    if not imdb_name or us_release(hit):
        return imdb_name or (hit or {}).get("title")
    return (hit or {}).get("title") or imdb_name


def index_near(con, fp):
    votes = {}
    big = sorted({s for _, s in fp["files"] if s >= 50_000_000})
    for s in big:
        paths = [r[0] for r in con.execute("SELECT DISTINCT path FROM sizes WHERE size=?", (s,))]
        if 0 < len(paths) <= 3:           # common sizes (1 GB VOB splits, padding) prove nothing
            for p in paths:
                votes[p] = votes.get(p, 0) + 1
    return [{"path": p, "shared_large_files": n, "of": len(big)}
            for p, n in sorted(votes.items(), key=lambda kv: -kv[1])[:3] if n >= 2]


# --------------------------------------------------------------------------
# 3a. DVD structure
# --------------------------------------------------------------------------

AUDIO_CODING = {0: "AC3", 2: "MPEG1", 3: "MPEG2", 4: "LPCM", 6: "DTS"}
AUDIO_EXT = {3: "commentary", 4: "commentary"}
SUB_EXT = {5: "captions", 6: "captions", 7: "captions", 13: "commentary", 14: "commentary", 15: "commentary"}


def bcd(b):
    return (b >> 4) * 10 + (b & 0x0F)


def dvd_time(b, o):
    h, m, s, f = b[o], b[o + 1], b[o + 2], b[o + 3]
    rate = 25.0 if (f >> 6) == 1 else 29.97
    return bcd(h) * 3600 + bcd(m) * 60 + bcd(s) + bcd(f & 0x3F) / rate


def parse_vts(data):
    """Return per-VTS attributes plus PGC durations and cell ranges."""
    va = u16(data, 0x200)
    std = {0: "NTSC", 1: "PAL"}.get((va >> 12) & 3, "?")
    aspect = {0: "4:3", 3: "16:9"}.get((va >> 10) & 3, "?")
    letterboxed = bool(va & 0x0004)
    audio = []
    for i in range(min(u16(data, 0x202), 8)):
        a = data[0x204 + i * 8: 0x204 + i * 8 + 8]
        audio.append({
            "lang": lang(a[2:4]),
            "codec": AUDIO_CODING.get(a[0] >> 5, "?"),
            "channels": (a[1] & 7) + 1,
            "kind": AUDIO_EXT.get(a[5], ""),
        })
    subs = []
    for i in range(min(u16(data, 0x254), 32)):
        s = data[0x256 + i * 6: 0x256 + i * 6 + 6]
        subs.append({"lang": lang(s[2:4]), "kind": SUB_EXT.get(s[5], "")})

    pgci = u32(data, 0xCC) * 2048
    pgcs = []
    for i in range(u16(data, pgci)):
        off = pgci + u32(data, pgci + 8 + i * 8 + 4)
        if off + 0xEA > len(data):
            # a chain pointing past the end of the file (protection or bad authoring): skip it,
            # don't lose the whole title set over it
            pgcs.append({"duration": 0.0, "programs": 0, "cells": [], "cell_secs": []})
            continue
        dur = dvd_time(data, off + 4)
        ncells = data[off + 3]
        cp = u16(data, off + 0xE8)   # cell playback information table
        cells, cell_secs = [], []
        for c in range(ncells):
            co = off + cp + c * 24
            if co + 24 <= len(data):
                cells.append((u32(data, co + 8), u32(data, co + 20)))
                cell_secs.append(dvd_time(data, co + 4))      # (its playing time: a language's own piece measured)
        pgcs.append({"duration": dur, "programs": data[off + 2], "cells": cells, "cell_secs": cell_secs})

    ptt = u32(data, 0xC8) * 2048
    ntitles = u16(data, ptt)
    end = ptt + u32(data, ptt + 4) + 1
    offs = [ptt + u32(data, ptt + 8 + i * 4) for i in range(ntitles)] + [end]
    title_pgcs = []
    for i in range(ntitles):
        seen = []
        for o in range(offs[i], offs[i + 1], 4):
            pgcn = u16(data, o)
            if 1 <= pgcn <= len(pgcs) and pgcn not in seen:
                seen.append(pgcn)
        title_pgcs.append(seen)
    return {"standard": std, "aspect": aspect, "letterboxed": letterboxed,
            "audio": audio, "subs": subs, "pgcs": pgcs, "title_pgcs": title_pgcs}


def parse_dvd(vts_dir):
    ifo = find_child(vts_dir, "VIDEO_TS.IFO")
    try:
        vmg = read_file(ifo)
    except PermissionError:
        # Some drives refuse reads until the disc is authenticated; the backup copy often works.
        bup = find_child(vts_dir, "VIDEO_TS.BUP")
        if not bup:
            raise
        vmg = read_file(bup)
    if vmg[:12] != b"DVDVIDEO-VMG":
        raise ValueError("VIDEO_TS.IFO is not a DVD-Video VMG")
    provider = vmg[0x40:0x60].decode("latin-1", "replace").strip("\0 ")
    tt = u32(vmg, 0xC4) * 2048
    vts_cache, titles = {}, []
    for i in range(u16(vmg, tt)):
        e = tt + 8 + i * 12
        nch, vtsn, ttn = u16(vmg, e + 2), vmg[e + 6], vmg[e + 7]
        if vtsn not in vts_cache:
            path = find_child(vts_dir, "VTS_%02d_0.IFO" % vtsn)
            try:
                vts_cache[vtsn] = parse_vts(read_file(path)) if path else None
            except (OSError, struct.error, IndexError):
                vts_cache[vtsn] = None
        v = vts_cache[vtsn]
        vi = {"standard": v["standard"], "aspect": v["aspect"], "letterboxed": v["letterboxed"]} if v else {}
        dur, cells, cell_secs = 0.0, [], []
        if v and ttn <= len(v["title_pgcs"]):
            for pgcn in v["title_pgcs"][ttn - 1]:
                dur += v["pgcs"][pgcn - 1]["duration"]
                cells += v["pgcs"][pgcn - 1]["cells"]
                cell_secs += v["pgcs"][pgcn - 1].get("cell_secs") or []
        titles.append({
            "id": "Title %d" % (i + 1), "source": "VTS %d / title %d" % (vtsn, ttn),
            "group": "VTS %d" % vtsn, "duration": dur, "chapters": nch,
            "segments": tuple((vtsn,) + c for c in cells),
            **({"seg_secs": cell_secs} if len(cell_secs) == len(cells) else {}),
            "audio": v["audio"] if v else [], "subs": v["subs"] if v else [],
            "video": video_text(vi) if v else "?",
            "video_info": vi,
        })
    return {"provider": provider, "titles": titles}


# --------------------------------------------------------------------------
# 3b. Blu-ray structure
# --------------------------------------------------------------------------

def parse_mpls(data):
    """A playlist: its items [(clip, in, out)], chapters, duration, the first item's video (and its tracks), chapter
    times, all of it as a whole; and its parts (mpls_parts), the titles MakeMKV makes of it."""
    if data[:4] != b"MPLS":
        raise ValueError("not an MPLS playlist")
    pl, marks = u32(data, 8), u32(data, 12)
    n_items = u16(data, pl + 6)
    o = pl + 10
    items, streams = [], []
    for _ in range(n_items):
        length = u16(data, o)
        clip = data[o + 2:o + 7].decode("latin-1")
        t_in, t_out = u32(data, o + 14), u32(data, o + 18)
        items.append((clip, t_in, t_out))
        try:
            streams.append(_stn_video(data[o + 2:o + 2 + length]))
        except (IndexError, struct.error):
            streams.append(None)
        o += length + 2
    video = (streams[0] if streams else None) or {}
    n_marks = u16(data, marks + 4)
    per_item = [0] * len(items)
    starts, acc = [], 0
    for _, t_in, t_out in items:
        starts.append(acc)
        acc += max(0, t_out - t_in)
    times = []
    for i in range(n_marks):
        m = marks + 6 + i * 14
        if data[m + 1] == 1:
            ref = u16(data, m + 2)
            if ref < len(per_item):
                per_item[ref] += 1
                times.append((starts[ref] + u32(data, m + 4) - items[ref][1]) / 45000.0)
    duration = sum(max(0, t_out - t_in) for _, t_in, t_out in items) / 45000.0
    try:
        if _mpls_3d(data):
            video["3d"] = True
    except (IndexError, struct.error):
        pass
    return {"items": items, "chapters": sum(per_item), "item_chapters": per_item, "duration": duration,
            "video": video, "chapter_times": sorted(times), "parts": mpls_parts(streams), "item_video": streams}


def _tracks(video):
    """An item's audio and subtitle tracks (_stn_video's), as a key: two items with the same play as one title."""
    return (tuple((a["lang"], a["codec"], a["channels"]) for a in video.get("audio", [])),
            tuple(s["lang"] for s in video.get("subs", [])))


def mpls_parts(streams):
    """The parts of a playlist, as MakeMKV makes titles of them: [(first item, item after the last)], a new part
    where an item's tracks (_tracks) differ from the item before's. Items whose tracks aren't read join the part
    they're in. One part: the playlist whole.

    Example: The Dark Knight Rises' 00091.mpls, its film (5 audio tracks, 6 subtitles) then 53 silent clips of
    behind-the-scenes video: two parts, MakeMKV's 00091.mpls and 00091.mpls(1)."""
    cuts = [k for k in range(1, len(streams))
            if streams[k] and streams[k - 1] and _tracks(streams[k]) != _tracks(streams[k - 1])]
    edges = [0] + cuts + [len(streams)]
    return [(a, b) for a, b in zip(edges, edges[1:])]


def part_id(playlist, k):
    """A playlist's part k as a title's id, MakeMKV's way: "00091.mpls" for the first, "00091.mpls(1)" after."""
    return playlist if k == 0 else "%s(%d)" % (playlist, k)


def playlist_of(tid):
    """(playlist file, part) of a Blu-ray playlist title's id: "00091.mpls(1)" -> ("00091.mpls", 1),
    "00091.mpls" -> ("00091.mpls", 0); None for any other id (a stream file's, a DVD's)."""
    m = re.fullmatch(r"(\d{5}\.mpls)(?:\((\d+)\))?", tid or "", re.I)
    return (m.group(1), int(m.group(2) or 0)) if m else None


def menus_mean(titles):
    """{playlist: the title a menu playing it means}, for each playlist split into parts (mpls_parts) whose longest
    part isn't its first: "00800.mpls" -> "00800.mpls(1)", a few seconds' warning, then the film. A menu plays a
    playlist from its start, but what it offers is its main part; the plain id names the first part, as MakeMKV's.
    Playlists needing nothing left out (menu_title: as they are)."""
    best = {}
    for t in titles:
        whole = (playlist_of(t.get("id")) or (None,))[0]
        if whole and (whole not in best or (t.get("duration") or 0) > (best[whole].get("duration") or 0)):
            best[whole] = t
    return {whole: t["id"] for whole, t in best.items() if t["id"] != whole}


def menu_title(playlist, meant):
    """The title id a menu's playlist ("00800.mpls") means, meant menus_mean's."""
    return meant.get(playlist, playlist)


def mpls_part(p, k):
    """Part k of a parsed playlist (parse_mpls's parts) as a playlist of its own: its items, chapters, duration,
    first item's video, chapter times from its start. The playlist itself for its only part."""
    if len(p["parts"]) == 1:
        return p
    a, b = p["parts"][k]
    lengths = [max(0, t_out - t_in) / 45000.0 for _, t_in, t_out in p["items"]]
    start, duration = sum(lengths[:a]), sum(lengths[a:b])
    video = dict(p["item_video"][a] or {}, **({"3d": True} if p["video"].get("3d") else {}))
    return {"items": p["items"][a:b], "chapters": sum(p["item_chapters"][a:b]), "item_chapters": p["item_chapters"][a:b],
            "duration": duration, "video": video, "parts": [(0, b - a)], "item_video": p["item_video"][a:b],
            "chapter_times": [t - start for t in p["chapter_times"] if start <= t < start + duration]}


BD_VIDEO_FORMAT = {1: 480, 2: 576, 3: 480, 4: 1080, 5: 720, 6: 1080, 7: 576, 8: 2160}
BD_INTERLACED = {1, 2, 4}
BD_RATE = {1: "23.976", 2: "24", 3: "25", 4: "29.97", 6: "50", 7: "59.94"}
BD_CODEC = {0x01: "MPEG-1", 0x02: "MPEG-2", 0x1B: "H.264", 0x20: "H.264", 0x24: "HEVC", 0xEA: "VC-1"}
BD_RANGE = {1: "HDR10", 2: "Dolby Vision"}


BD_AUDIO = {0x80: "LPCM", 0x81: "AC3", 0x82: "DTS", 0x83: "TrueHD", 0x84: "DD+", 0x85: "DTS-HD",
            0x86: "DTS-HD MA", 0xA1: "DD+", 0xA2: "DTS-HD"}
BD_CHANNELS = {1: 1, 3: 2, 6: 6, 12: 8}
ISO639_2 = {"eng": "en", "spa": "es", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de", "ita": "it",
            "jpn": "ja", "por": "pt", "nld": "nl", "dut": "nl", "zho": "zh", "chi": "zh", "kor": "ko",
            "rus": "ru", "ces": "cs", "cze": "cs", "ron": "ro", "rum": "ro", "tha": "th", "pol": "pl",
            "hun": "hu", "tur": "tr", "swe": "sv", "dan": "da", "nor": "no", "fin": "fi", "ell": "el",
            "gre": "el", "heb": "he", "ara": "ar", "hin": "hi", "ind": "id", "ukr": "uk", "vie": "vi",
            # (every LANG_NAMES language: Harry Potter 1's Slovak clip says "slk")
            "slk": "sk", "slo": "sk", "slv": "sl", "hrv": "hr", "bul": "bg", "isl": "is", "ice": "is", "cat": "ca",
            "msa": "ms", "may": "ms", "tam": "ta", "tel": "te"}


def _bd_lang(b):
    code = b.decode("latin-1", "replace").strip("\0 ").lower()
    return ISO639_2.get(code, code or None)


def _stn_video(item):
    """Primary video of a PlayItem (its bytes after the length field): resolution, rate, codec,
    HDR (UHD discs), 3D (MVC). From the STN table."""
    q = 32                                    # clip name .. still time
    if item[10] & 0x10:                       # multi-angle: skip the extra angles
        q += 2 + (item[32] - 1) * 10
    stn = item[q + 2:]
    nv, na, npg, e = stn[2], stn[3], stn[4], 14
    if not nv:
        return {}

    pids = []

    def streams(n):
        nonlocal e
        out = []
        for _ in range(n):
            # (the stream entry: its PID, for a stream on the disc's own clip -- type 1)
            pids.append(int.from_bytes(stn[e + 2:e + 4], "big") if stn[e] >= 3 and stn[e + 1] == 1 else None)
            e += 1 + stn[e]
            out.append(bytes(stn[e + 1:e + 1 + stn[e]]))
            e += 1 + stn[e]
        return out
    vids, auds = streams(nv), streams(na)
    audio_pids = pids[nv:]
    pgs = streams(npg)
    sub_pids = pids[nv + na:]
    attr = vids[0]
    fmt, rate = attr[1] >> 4, attr[1] & 15
    out = {"codec": BD_CODEC.get(attr[0], "?"), "height": BD_VIDEO_FORMAT.get(fmt),
           "scan": "i" if fmt in BD_INTERLACED else "p", "fps": BD_RATE.get(rate),
           "audio": [dict({"lang": _bd_lang(a[2:5]), "codec": BD_AUDIO.get(a[0], "?"),
                           "channels": BD_CHANNELS.get(a[1] >> 4, 0), "kind": ""}, **({"pid": pid} if pid else {}))
                     for a, pid in zip(auds, audio_pids) if len(a) >= 5],
           "subs": [dict({"lang": _bd_lang(g[1:4]), "kind": ""}, **({"pid": pid} if pid else {}))
                    for g, pid in zip(pgs, sub_pids) if len(g) >= 4 and g[0] == 0x90]}
    if attr[0] == 0x24 and len(attr) > 2:
        out["hdr"] = BD_RANGE.get(attr[2] >> 4)
    if attr[0] == 0x20:                       # MVC: 3D
        out["3d"] = True
    if stn[7]:                                # secondary video: picture-in-picture (commentary mode)
        out["pip"] = True
    return out


def _mpls_3d(data):
    """A 3D playlist carries an STN_SS table in its extension data (ID 2/1)."""
    ext = u32(data, 16)
    if not ext or ext + 12 > len(data) or u32(data, ext) == 0:
        return False
    n = data[ext + 11]
    for i in range(n):
        e = ext + 12 + i * 12
        if u16(data, e) == 2 and u16(data, e + 2) == 1:
            return True
    return False


def clpi_aspect(data):
    """Frame shape of a clip's video (4:3 / 16:9) from its CLPI ProgramInfo, or None."""
    if data[:4] != b"HDMV":
        return None
    p = u32(data, 12)                         # ProgramInfo
    if data[p + 5] < 1:
        return None
    o = p + 6
    nstreams = data[o + 6]
    o += 8
    for _ in range(nstreams):
        o += 2                                # PID
        ln, coding = data[o], data[o + 1]
        if coding in BD_CODEC:                # video: [format|rate][aspect|...]
            return {2: "4:3", 3: "16:9"}.get(data[o + 3] >> 4)
        o += 1 + ln
    return None


def clpi_entry_points(data):
    """A clip's entry points (its CPI's EP_map, the first stream's: the video's): [(seconds on the clip's clock,
    byte offset in its .m2ts)], each where a picture can be decoded from. A fine entry's packet number is
    added to its coarse entry's high bits (libbluray's way), carried on when the fine numbers wrap."""
    if data[:4] != b"HDMV":
        raise ValueError("not a CLPI clip info file")
    em = u32(data, 16) + 6                    # (CPI: its length, then reserved bits and its type)
    bits = int.from_bytes(data[em + 4:em + 14], "big")   # (PID first; then 10 reserved, 4 type, 16 coarse,
    n_coarse, n_fine = (bits >> 50) & 0xFFFF, (bits >> 32) & 0x3FFFF      #  18 fine, 32 the table's address)
    start = em + (bits & 0xFFFFFFFF)
    fine_at = start + u32(data, start)
    coarse = []
    for i in range(n_coarse):
        c = u32(data, start + 4 + i * 8)
        coarse.append((c >> 14, c & 0x3FFF, u32(data, start + 8 + i * 8)))
    out, last = [], -1
    for k, (ref, pts_c, spn_c) in enumerate(coarse):
        for j in range(ref, coarse[k + 1][0] if k + 1 < len(coarse) else n_fine):
            f = u32(data, fine_at + j * 4)
            pts = ((pts_c & ~0x01) << 19) + (((f >> 17) & 0x7FF) << 9)        # (90 kHz)
            spn = (spn_c & ~0x1FFFF) + (f & 0x1FFFF)
            while spn < last:
                spn += 0x20000
            last = spn
            out.append((pts / 90000.0, spn * 192))   # (a source packet: 192 bytes)
    return out


def video_text(v):
    """'1080p 16:9 H.264', '2160p HDR10 HEVC', 'NTSC 4:3' ... for the title list."""
    if not v:
        return ""
    if v.get("standard"):
        return "%s %s%s" % (v["standard"], v.get("aspect") or "?", " letterboxed" if v.get("letterboxed") else "")
    bits = ["%s%s" % (v["height"], v.get("scan", "")) if v.get("height") else "",
            "3D" if v.get("3d") else "", v.get("hdr") or "", v.get("aspect") or "", v.get("codec") or ""]
    text = " ".join(b for b in bits if b and b != "?")
    if v.get("pip") and not v.get("pip_optional"):     # an optional PiP track is like a spare
        text += " + picture-in-picture"                 # soundtrack: not worth a mention
    return text


def video_rank(v):
    """Which of two copies of a film is the one to keep: higher resolution, then widescreen."""
    v = v or {}
    wide = v.get("aspect") == "16:9" or bool(v.get("letterboxed"))
    height = v.get("height") or (576 if v.get("standard") == "PAL" else 480 if v.get("standard") else 0)
    return (height, bool(v.get("hdr")), wide)


PAL_RATES = ("25", "50")    # a Blu-ray's frames (BD_RATE) at PAL speed: UK television sets; films are 23.976 anywhere


def pal_speed(v):
    """Whether a title plays at PAL speed, 4% faster than the film (v: its video_info): a DVD's PAL standard, a
    Blu-ray's 25 or 50 frames (PAL_RATES); None when neither is known."""
    v = v or {}
    if v.get("standard"):
        return v["standard"] == "PAL"
    return v["fps"] in PAL_RATES if v.get("fps") else None


def version_label(v, other):
    """How this copy differs from the other one: 'Fullscreen', 'Widescreen', '4K', '1080p', '3D'."""
    v, other = v or {}, other or {}
    wide = lambda x: x.get("aspect") == "16:9" or bool(x.get("letterboxed"))
    if bool(v.get("3d")) != bool(other.get("3d")):
        return "3D" if v.get("3d") else "2D"
    if bool(v.get("pip")) != bool(other.get("pip")) and v.get("pip"):
        return "Picture-in-Picture"
    if (v.get("height") or 0) != (other.get("height") or 0) and v.get("height"):
        return "4K" if v["height"] >= 2160 else "%dp" % v["height"]
    if v.get("aspect") and other.get("aspect") and wide(v) != wide(other):
        return "Widescreen" if wide(v) else "Fullscreen"
    return None


def authoring_names(bdmv):
    """Playlist names from an authoring tool's PLsInfo.txt, in playlist order, or []."""
    jar = find_child(bdmv, "JAR")
    for path in sorted(glob.glob(os.path.join(jar, "*", "PLsInfo.txt"))) if jar else []:
        try:
            text = read_file(path).decode("latin-1")
        except OSError:
            continue
        found = [x.strip() for x in re.findall(r"^#\s*Playlist name:[ \t]*(.*?)[ \t]*\r?$", text, re.M)]
        if found:
            return found
    return []


AUTHORING_ROLES = [(r"^(TRL|TRAILER)", Role.EXTRA, "trailer"),
                   (r"^(VAM|BONUS|EXTRA|FEATURETTE|MAKING|BTS|DELETED)", Role.EXTRA, "bonus material"),
                   (r"FEATURE_EP|^EP_?\d|EPISODE", Role.EPISODE, "an episode")]


def apply_authoring_names(titles):
    """Trust the authoring names where they're unambiguous: a playlist named as a trailer or
    a featurette is an extra, one named as an episode is an episode (unless it's a play-all)."""
    for t in titles:
        nm = (t.get("authoring_name") or "").upper()
        for pat, role, what in AUTHORING_ROLES:
            if nm and re.search(pat, nm):
                if role == Role.EPISODE and t["role"] in (Role.PLAY_ALL, Role.DUPLICATE, Role.JUNK, Role.MENU, Role.LOOP):
                    break
                if t["role"] in (Role.EPISODE, Role.EXTRA, Role.VERSION, Role.FEATURE) and t["role"] != role:
                    t["role"] = role
                t["note"] = ("authoring name %s: %s" % (t["authoring_name"], what)) + \
                    ("; " + t["note"] if t.get("note") and "authoring" not in t["note"] else "")
                break


FORMAT_WORDS = re.compile(r"(?<![A-Za-z])(?:blu-?ray(?:\s*(?:disc|3d))?|4k(?:\s*ultra\s*hd)?|ultra\s*hd|uhd)(?![A-Za-z])", re.I)


def meta_title(name):
    """The film's name from the disc metadata, without the format and trademark signs the
    studio added for the menu ("Miracle Blu-ray\u2122" -> "Miracle")."""
    t = re.sub(r"[\u2122\u00ae\u00a9]|\((?:tm|r|c)\)", " ", name or "", flags=re.I)
    t = FORMAT_WORDS.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip(" -:\u2013\u2014|")
    return t                     # "" when it named only the format


def interactual_name(root):
    """The film's name from InterActual Player's disc.id, the DVD-ROM software on many 2001-2006
    Columbia TriStar, Universal and Fox DVDs ("[InterActual] ... name=Spiderman 2002 disc 1"),
    or None. The volume label of those discs often says nothing (DVD_VIDEO)."""
    path = find_child(root, "disc.id")
    try:
        text = read_file(path).decode("latin-1") if path else ""
    except OSError:
        return None
    m = re.search(r"^\s*name\s*=\s*(.+?)\s*$", text, re.M | re.I) if "[interactual]" in text.lower() else None
    return meta_title(m.group(1)) or None if m else None


DVD_FORMAT_WORDS = re.compile(r"\b(?:pan[\s&-]*(?:and[\s-]*)?scan|wide[\s-]*screen|full[\s-]*screen|"
                              r"letter[\s-]*box(?:ed)?)\b", re.I)


def dvd_text_name(vts_dir):
    """The disc's name from the DVD text data in VIDEO_TS.IFO (TXTDT, which a DVD-Video's header
    may point to: Spider-Man 2's says "Spider-Man 2 (Special Edition)", under a DVD_VIDEO volume
    label), or None. Its items are separated by tabs after a 12-byte header and a language table."""
    path = find_child(vts_dir, "VIDEO_TS.IFO")
    try:
        vmg = read_file(path) if path else b""
    except OSError:
        return None
    if vmg[:12] != b"DVDVIDEO-VMG" or len(vmg) < 0xD8:
        return None
    sector = u32(vmg, 0xD4)
    if not sector or sector * 2048 + 16 > len(vmg):
        return None
    block = vmg[sector * 2048 + 12: sector * 2048 + 4096]
    for m in re.finditer(rb"[A-Za-z0-9][\x20-\x7e]{3,}", block):
        # (the picture format isn't the name: Muppets from Space's says "MUPPETS PAN-SCAN")
        name = meta_title(DVD_FORMAT_WORDS.sub(" ", m.group().decode("ascii")).strip())
        if len(re.findall(r"[A-Za-z]", name)) >= 3:
            return name
    return None


def read_bd_meta(bdmv):
    """A Blu-ray's metadata (BDMV/META/DL): {"names": the titles it gives itself, "toc": [(number, name)],
    "thumbnails": its pictures' paths}."""
    meta = {"names": [], "toc": [], "thumbnails": []}
    dl = find_child(find_child(bdmv, "META") or "", "DL") if find_child(bdmv, "META") else None
    for xml_path in sorted(glob.glob(os.path.join(dl, "*.xml"))) if dl else []:
        try:
            root = ET.parse(xml_path).getroot()
        except ET.ParseError:
            continue
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            if tag == "name" and el.text and meta_title(el.text):
                meta["names"].append(meta_title(el.text))
            elif tag == "titleName" and el.text:
                meta["toc"].append((el.get("titleNumber"), el.text.strip()))
            elif tag == "thumbnail" and el.get("href"):
                meta["thumbnails"].append(os.path.join(dl, el.get("href")))
    if dl:
        for img in glob.glob(os.path.join(dl, "*.jpg")) + glob.glob(os.path.join(dl, "*.JPG")):
            if img not in meta["thumbnails"]:
                meta["thumbnails"].append(img)
    return meta


def _playlist_title(tid, p, clip_aspect):
    """A scan's title of a playlist (or its part: mpls_part), tid its id: its length, chapters, pieces, tracks,
    picture (clip_aspect: a clip's aspect ratio), and whether it's one piece looped (a menu's background)."""
    counts, spans = {}, {}
    for c, t_in, t_out in p["items"]:
        # (the same piece of a clip, over and over: not the clip's different pieces one after another --
        # Robin Hood's Song Selection Play All, four songs out of the film's clip)
        counts[(c, t_in, t_out)] = counts.get((c, t_in, t_out), 0) + 1
        spans[(c, t_in, t_out)] = spans.get((c, t_in, t_out), 0) + max(0, t_out - t_in) / 45000
    top_piece, top_n = max(counts.items(), key=lambda kv: kv[1]) if counts else (None, 0)
    top_clip = top_piece[0] if top_piece else None
    # (one piece repeated, most of its running time: a menu background loop -- not a 1-second blank between
    # songs, Aladdin's Song Selection's)
    loop = top_n >= 4 and top_n * 2 >= len(p["items"]) and spans.get(top_piece, 0) * 2 >= (p["duration"] or 0)
    v = dict(p["video"])
    bd_audio, bd_subs = v.pop("audio", []), v.pop("subs", [])
    if p["items"]:
        v["aspect"] = clip_aspect(p["items"][0][0])
    return {
        "id": tid, "source": tid, "group": "playlists", "video_info": v,
        "loop": ("clip %s repeated %d times" % (top_clip, top_n)) if loop else None,
        "duration": p["duration"], "chapters": p["chapters"], "item_chapters": p["item_chapters"],
        "segments": tuple(p["items"]),
        "clips": "+".join(c for c, _, _ in p["items"][:6]) + ("..." if len(p["items"]) > 6 else ""),
        "clip_list": ",".join(dict.fromkeys(c for c, _, _ in p["items"])),
        "audio": bd_audio, "subs": bd_subs, "video": video_text(v),
    }


def parse_bluray(bdmv):
    titles = []
    from .makemkv import clear_own_playlists
    clear_own_playlists(os.path.dirname(os.path.abspath(bdmv)))      # (left by a rip that never finished)
    pl_dir = find_child(bdmv, "PLAYLIST")
    clip_dir = find_child(bdmv, "CLIPINF")
    aspects = {}
    # one listing of CLIPINF, not one per lookup: a disc can carry hundreds of clips (My Fair
    # Lady's extras disc: 763), and listing a folder on an optical drive is slow
    try:
        clip_files = {f.upper(): os.path.join(clip_dir, f) for f in os.listdir(clip_dir)} if clip_dir else {}
    except OSError:
        clip_files = {}

    def clip_aspect(clip):
        if clip not in aspects:
            path = clip_files.get((clip + ".clpi").upper())
            try:
                aspects[clip] = clpi_aspect(read_file(path)) if path else None
            except (OSError, IndexError, struct.error):
                aspects[clip] = None
        return aspects[clip]
    for fn in sorted(os.listdir(pl_dir) if pl_dir else []):
        if not fn.lower().endswith(".mpls"):
            continue
        try:
            whole = parse_mpls(read_file(os.path.join(pl_dir, fn)))
        except (OSError, ValueError, struct.error, IndexError):
            continue
        # (a title of each part, as MakeMKV makes them: The Dark Knight Rises' film then its silent extras, one
        # playlist; whole, the film was told 13 min short of MakeMKV's -- test_a_playlist_whose_tracks_change_is_two_titles)
        for k in range(len(whole["parts"])):
            titles.append(_playlist_title(part_id(fn, k), mpls_part(whole, k), clip_aspect))

    # Discs authored with Panasonic's tools may carry BDMV/JAR/*/PLsInfo.txt, which names
    # every playlist in order (FEATURE_EP_Pilot, VAM_Making, TRL_BUFFY, Fox_Logo...).
    names = authoring_names(bdmv)
    n_files = len([f for f in os.listdir(pl_dir) if f.lower().endswith(".mpls")]) if pl_dir else 0
    if names and len(names) == n_files:
        # one name per playlist file, in order: 00001.mpls is the first (paired by number, so
        # a playlist we couldn't read doesn't shift the rest)
        files = sorted(f for f in os.listdir(pl_dir) if f.lower().endswith(".mpls"))
        by_file = dict(zip(files, names))
        for t in titles:
            if t["id"] in by_file:
                t["authoring_name"] = by_file[t["id"]]
    # Some TV discs have no per-episode playlists: one play-all strings the episode clips
    # together and the menu jumps into it. Expose each episode-length clip as its own title.
    have = {t["segments"] for t in titles}
    virtual = []
    for t in titles:
        items = list(t["segments"])
        clips = {c for c, _, _ in items}
        lens = [(o - i) / 45000.0 for _, i, o in items]
        if len(items) >= 2 and len(clips) == len(items) and all(EPISODE_MIN <= x <= EPISODE_MAX for x in lens):
            for k, item in enumerate(items):
                if (item,) in have:
                    continue
                have.add((item,))
                virtual.append({
                    # named like MakeMKV / TheDiscDB name stream-file titles
                    "id": "%s.m2ts" % item[0], "source": "%s item %d" % (t["id"], k + 1),
                    "group": "playlists", "loop": None, "duration": lens[k],
                    "chapters": t.get("item_chapters", [0] * len(items))[k],
                    "segments": (item,), "clips": item[0], "clip_list": item[0], "audio": [], "subs": [],
                    "video": t["video"], "video_info": t.get("video_info"),
                })
    titles += virtual
    return {"titles": titles, "meta": read_bd_meta(bdmv)}


# --------------------------------------------------------------------------
# 3c. classification
# --------------------------------------------------------------------------

# a DVD cell this small (sectors: under 1 MB) is a stub, not video worth comparing: Enchanted
# ends each extra with a cell of its own (~187 sectors, a still before the menu), so two titles
# playing the same video, or a play-all and its parts, would otherwise never match
STUB_SECTORS = 512
PART_MIN = 10           # a junk title this long (seconds) can still be a play-all's part
PLAY_ALL_INTRO = 0.03   # a play-all's own first or last piece (its intro) is at most this much of it
PLAY_ALL_TRIM = 0.1     # a Blu-ray play-all may play a piece's clip less this much of it, its start or end
PLAY_ALL_BUMPERS = 0.1  # a play-all's bumpers between its pieces (stubs of their own) at most this much of it


def content_cells(segments):
    """A title's segments without the DVD stub cells (all of them, if that's all there is)."""
    real = tuple(s for s in segments if not (len(s) == 3 and isinstance(s[1], int)
                                             and s[2] - s[1] < STUB_SECTORS))
    return real or tuple(segments)


def without_lost_copies(listed):
    """A list of titles, less the copies of titles not on it: a studio logo isn't listed, so neither
    is a second title of that logo (Boy Meets World S1 D1's titles 12 and 13)."""
    ids = {t["id"] for t in listed}

    def lost(t):
        m = re.match(r"same video as (.+?)\s*$", t.get("note") or "") if t.get("role") == Role.DUPLICATE else None
        return m and m.group(1) not in ids
    return [t for t in listed if not lost(t)]


KIND_DECIDES, KIND_STRONG, KIND_SOFT = "decides", "strong", "soft"   # (how much a vote on the disc's kind counts)


def kind_vote(rep, kind, weight, by):
    """One piece of evidence on what the disc is, a film's or a show's (the user's, 2026-12-02: the structure's
    reading is the first guess, voted on with everything else -- your answer, TheDiscDB, the label, the searches, the
    menus, the credits): kept on the report, in the order found, for the log (kind_said)."""
    rep.setdefault("kind_votes", []).append({"kind": kind, "weight": weight, "by": by})


def kind_said(rep):
    """The disc's kind and the votes on it, for the log: "a film: your answer (decides); the structure: 2
    episode-length titles (a show's, soft)"."""
    word = {"movie": "a film", "tv": "a show", "collection": "films", "unknown": "unknown"}
    votes = "; ".join("%s (%s%s)" % (v["by"], "" if v["kind"] == rep.get("kind") else word.get(v["kind"], v["kind"]) + "'s, "
                                      if v["kind"] in ("movie", "tv") else "", v["weight"])
                      for v in rep.get("kind_votes") or [])
    return "%s: %s" % (word.get(rep.get("kind"), rep.get("kind")), votes or "no evidence")


def film_of_pieces(whole, parts, others=()):
    """Whether a title made of others' pieces is the film built from them (seamless branching), not a Play All: a
    Play All is made entirely of other titles, none of them a film (the user's, 2026-12-07). One film-length piece
    makes it the film: Finding Nemo's 00800, its opening, a title card, the 88-minute body 00822, its credits. Or,
    its pieces all short, another version of it among others (branched_film): Beauty and the Beast's 25th
    anniversary Blu-ray, three cuts of 18-19 pieces of 1-12 minutes each."""
    return any(p["duration"] >= FEATURE_MIN for p in parts) or branched_film(whole, others)


BRANCH_SHARED = 0.5      # another version of a film shares at least this much of it, its pieces in the same order


def branched_film(whole, others):
    """Whether a film-length title is one version of a film built from pieces: another film-length title among
    others plays most of the same pieces (BRANCH_SHARED of it) in the same order, and in one place at least plays a
    piece of its own as long as whole's there (MIDDLE_SLACK) -- the same scene, a branch's other take, its title,
    its credits. Beauty and the Beast's 25th anniversary Blu-ray: 00800 and 00220 the same 19 pieces but for nine
    swapped like for like, 00801 the special edition, its opening swapped and a song's scene added. A Play All
    of independent titles is never so: another of it adds pieces (intros) but swaps none like for like."""
    import difflib
    a, sa = [tuple(x) for x in whole.get("segments") or ()], piece_secs(whole)
    if whole["duration"] < FEATURE_MIN or len(a) < 2 or sa is None:
        return False
    for o in others:
        b, sb = [tuple(x) for x in o.get("segments") or ()], piece_secs(o)
        if o is whole or o["duration"] < FEATURE_MIN or len(b) < 2 or sb is None or a == b:
            continue
        ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        shared = sum(sum(sa[i1:i2]) for op, i1, i2, _j1, _j2 in ops if op == "equal")
        swapped = any(op == "replace" and abs(sum(sa[i1:i2]) - sum(sb[j1:j2])) <= MIDDLE_SLACK
                      for op, i1, i2, j1, j2 in ops)
        if shared >= BRANCH_SHARED * whole["duration"] and swapped:
            return True
    return False


LOCAL_PIECE = 10 * 60     # (s) a language's own run of pieces at most: a title card, its credits
MIDDLE_SLACK = 3.0        # (s) a run in the film's middle as long as the film's there, to this: a language's card or
                          # sign, not a cut's longer scene (The Iron Giant's Signature Edition, 3:20 longer)
END_TAIL = 120            # (s) a run with at most this after it is the film's end: its credits, free in length


def piece_secs(t):
    """Each of a title's pieces' playing time, s: a Blu-ray clip's by its in and out times, a DVD cell's by its own
    (parse_dvd's "seg_secs"). None where they aren't known."""
    segs = t.get("segments") or ()
    if t.get("seg_secs") and len(t["seg_secs"]) == len(segs):
        return [float(x) for x in t["seg_secs"]]
    if segs and all(len(x) == 3 and isinstance(x[0], str) and isinstance(x[1], int) for x in segs):
        return [(x[2] - x[1]) / 45000.0 for x in segs]
    return None


def own_pieces(t, ref):
    """Where a title is ref but for short pieces of its own in ref's place, the rest the same pieces in the same
    order: [(ref's places i1:i2, its places j1:j2)], each run of its own; else []. Lined up by their pieces, not
    their places (difflib). In the film's middle a run puts pieces of the same length (MIDDLE_SLACK) in place of
    ref's, never a scene only one has: a language's title card or signs, not a cut's scene (the user's,
    2026-12-07). At its end (END_TAIL after it at most) a run differs as it will, at most LOCAL_PIECE each side:
    a dub's own cast, both its credits and the film's (an anime's English dub). Its own pieces none of ref's
    elsewhere, nor ref's there its: a DVD decoy's reordered cells aren't a language's. Blu-ray clips and DVD
    cells (their times known): Finding Nemo's 00802 beside 00800, [(1, 2, 1, 2), (3, 4, 3, 4)]; Toy Story's
    Hungarian, its end two pieces for the film's one, [(10, 11, 10, 12)]."""
    import difflib
    a, b = [tuple(x) for x in t.get("segments") or ()], [tuple(x) for x in ref.get("segments") or ()]
    sa, sb = piece_secs(t), piece_secs(ref)
    if len(a) < 2 or len(b) < 2 or sa is None or sb is None:
        return []
    ops = difflib.SequenceMatcher(None, b, a, autojunk=False).get_opcodes()
    runs = [(i1, i2, j1, j2) for op, i1, i2, j1, j2 in ops if op != "equal"]
    if not runs or not any(op == "equal" for op, *_ in ops):
        return []
    for i1, i2, j1, j2 in runs:
        mine, theirs = sum(sa[j1:j2]), sum(sb[i1:i2])
        if mine > LOCAL_PIECE or theirs > LOCAL_PIECE or set(a[j1:j2]) & set(b) or set(b[i1:i2]) & set(a):
            return []
        end = sum(sa[j2:]) <= END_TAIL and sum(sb[i2:]) <= END_TAIL
        if not end and (i1 == i2 or j1 == j2 or abs(mine - theirs) > MIDDLE_SLACK):
            return []
    return runs


def mark_language_versions(titles, main, roles=(Role.VERSION, Role.FEATURE)):
    """The film's other titles that are it but for short pieces of their own in its places (own_pieces: its title
    card, its credits, a dub's credits after them): another language's version, maybe (Finding Nemo's 00802:
    "Trouver Nemo", French credits; Toy Story's Hungarian, 22 s longer). Their language read off those pieces
    later (scan's title_cards); till then each a version of it ("local_of"). Each run's pieces kept with the
    film's places it takes and their own: [film's from, film's to, place, (its piece: clip, in, out or VTS,
    first sector, last), where it plays (s), how long]; the film's pieces there on it, one place each (the report
    keeps no segments). roles: the titles' it looks at, by the role they have (as_movie's: its Play Alls too, Toy
    Story's six films each a run of scene clips)."""
    for t in titles:
        runs = own_pieces(t, main) if t is not main and t.get("role") in roles else []
        if not runs:
            continue
        t["local_of"], t["role"] = main["id"], Role.VERSION
        st, sm = piece_secs(t), piece_secs(main)
        at = lambda secs, i: round(sum(secs[:i]), 2)
        t["own_pieces"] = [[i1, i2, j] + list(t["segments"][j]) + [at(st, j), st[j]]
                           for i1, i2, j1, j2 in runs for j in range(j1, j2)]
        # (where in it its first own piece plays, s: "another language at 1:21:05?" while it isn't read)
        t["own_at"] = round(at(st, runs[0][2]))
        have = {p[2] for p in main.get("own_pieces") or ()}
        main["own_pieces"] = sorted((main.get("own_pieces") or []) + [[i, i + 1, i] + list(main["segments"][i]) + [at(sm, i), sm[i]]
                                    for i1, i2, j1, j2 in runs for i in range(i1, i2) if i not in have])
        t.pop("edition", None)              # (no screen of its own: its very clips but a few)
        t["note"] = "same film as %s but for short pieces of its own (%s): another language's version?" % (
            main["id"], ", ".join(str(p[3]) if isinstance(p[3], str) else "cell %d-%d" % (p[4], p[5])
                                  for p in t["own_pieces"]))


def classify(titles, fmt):
    """Label each title: junk / duplicate / play-all / version / feature / episode / extra."""
    for t in titles:
        t["role"], t["note"] = None, ""
        if t.get("loop"):
            t["role"], t["note"] = Role.LOOP, "menu loop: " + t["loop"]
        elif t["duration"] < JUNK_MAX:
            t["role"] = Role.JUNK
    real = [t for t in titles if t["role"] is None and t["segments"]]
    content = {t["id"]: content_cells(t["segments"]) for t in titles if t.get("segments")}

    # exact duplicates: identical underlying video segments
    first_by_sig = {}
    for t in real:
        sig = content[t["id"]]
        if sig in first_by_sig:
            t["role"], t["note"] = Role.DUPLICATE, "same video as %s" % first_by_sig[sig]["id"]
        else:
            first_by_sig[sig] = t
    uniq = [t for t in real if t["role"] is None]

    # short titles of one video too (Psych S6 D3's deleted scene, titles 22 and 23: a 7-second stub
    # apart), or of a longer one's. Not stubs alone: logos and blanks may look alike
    has_video = lambda sig: any(len(s) != 3 or not isinstance(s[1], int) or s[2] - s[1] >= STUB_SECTORS for s in sig)
    first_short = dict(first_by_sig)
    for t in titles:
        if t["role"] == Role.JUNK and t.get("segments") and t["duration"] >= PART_MIN and has_video(content[t["id"]]):
            first = first_short.setdefault(content[t["id"]], t)
            if first is not t:
                t["role"], t["note"] = Role.DUPLICATE, "same video as %s" % first["id"]

    # play-all: segments are the concatenation of 2+ other titles' segments. Its parts may be
    # short enough to count as junk on their own (Enchanted's deleted scenes: 43-88 seconds)
    seg_owner = {}
    for t in uniq + [x for x in titles if x["role"] == Role.JUNK and x["duration"] >= PART_MIN and x.get("segments")]:
        seg_owner.setdefault(content[t["id"]][0], []).append(t)
    # (a piece of its own first or last, small beside it: its intro card, Wallace & Gromit's Cracking
    # Contraptions Play All before its ten gadgets, none of which has it)
    sectors = lambda s: s[2] - s[1] if len(s) == 3 and isinstance(s[1], int) else None
    holders = {}
    for k, c in content.items():
        for s in c:
            holders.setdefault(s, set()).add(k)

    def own_piece(s, segs, tid):
        whole = sum(sectors(x) or 0 for x in segs)
        return sectors(s) is not None and bool(whole) and sectors(s) <= PLAY_ALL_INTRO * whole and \
            holders.get(s, set()) <= {tid}
    by_id = {t["id"]: t for t in titles}
    # (a Blu-ray's piece by its clip, a title of one clip: a Play All playing a little less of it -- Toy Story's
    # Trailers, each trailer from 5.5 s in)
    by_clip = {}
    if fmt == "Blu-ray":
        for owners in seg_owner.values():
            for cand in owners:
                if len(content[cand["id"]]) == 1:
                    by_clip.setdefault(content[cand["id"]][0][0], []).append(cand)

    def trimmed(s, t):
        """The one-clip title whose clip s plays but for a little of its start and end (PLAY_ALL_TRIM), or None."""
        if len(s) != 3 or not isinstance(s[1], int):
            return None
        fits = []
        for cand in by_clip.get(s[0], ()):
            c = content[cand["id"]][0]
            if cand is not t and cand["role"] != Role.PLAY_ALL and c[1] <= s[1] and s[2] <= c[2] and \
                    (s[1] - c[1]) + (c[2] - s[2]) <= PLAY_ALL_TRIM * (c[2] - c[1]):
                fits.append(cand)
        return fits[0] if len(fits) == 1 else None

    def bumper(s):
        """How long s plays, s, where it's a stub of a title of its own, too short to be anything (under PART_MIN:
        a bumper between a Play All's trailers -- Toy Story's 7-second 226 and 228); else None."""
        stubs = [by_id[h] for h in holders.get(s, ()) if h in by_id and content[h] == (s,)
                 and by_id[h]["role"] == Role.JUNK and by_id[h]["duration"] < PART_MIN]
        return stubs[0]["duration"] if stubs else None
    for t in sorted(uniq, key=lambda x: -x["duration"]):
        parts, pos, segs, skipped = [], 0, content[t["id"]], 0.0
        if len(segs) > 2 and own_piece(segs[0], segs, t["id"]):
            pos = 1
        if len(segs) > 2 and own_piece(segs[-1], segs, t["id"]):
            segs = segs[:-1]
        while pos < len(segs):
            match = None
            for cand in seg_owner.get(segs[pos], []):
                if cand is t or cand["role"] == Role.PLAY_ALL:
                    continue
                n = len(content[cand["id"]])
                if segs[pos:pos + n] == content[cand["id"]] and (match is None or n > len(content[match["id"]])):
                    match = cand
            if not match and by_clip:
                match = trimmed(segs[pos], t)
                if match:
                    parts.append(match)
                    pos += 1
                    continue
            stub = bumper(segs[pos]) if not match else None
            if stub is not None and skipped + stub <= PLAY_ALL_BUMPERS * t["duration"]:
                # (a bumper between its pieces, none of them: its pieces still each other title's, back to back)
                skipped += stub
                pos += 1
                continue
            if not match:
                break
            parts.append(match)
            pos += len(content[match["id"]])
        if pos == len(segs) and len(parts) >= 2 and film_of_pieces(t, parts, uniq):
            # the film itself, built from pieces (seamless branching: Finding Nemo's 00800 plays its opening, a
            # language's title card, the 88-minute body 00822, its credits), each piece a playlist of its own: not
            # a Play All of independent titles (the user's, 2026-12-07). Its pieces are parts of it
            for k, part in enumerate(parts, 1):
                if part["role"] is None:
                    # (its place in it, as a named title's parts say: "part 3 of 5 of 00800.mpls")
                    part["role"], part["note"] = Role.SEGMENT, "part %d of %d of %s, which plays it whole" % (
                        k, len(parts), t["id"])
        elif pos == len(segs) and len(parts) >= 2:
            t["role"] = Role.PLAY_ALL
            t["note"] = "plays " + ", ".join(p["id"] for p in parts)
            t["parts"] = [p["id"] for p in parts]        # (in its order: its episodes', play_titles_order)
            for k, part in enumerate(parts):
                part["in_play_all"] = True
                part.setdefault("play_order", (t["id"], k))
    # duration fallback for play-alls whose cells don't line up (some DVD authoring):
    # a title as long as a run of 2+ consecutive episode-length titles in its group.
    def num(t):
        return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", t["id"])]
    uniq = [t for t in uniq if t["role"] is None]
    # the shortest episode: 18 minutes, or a bit less when the disc's episodes run short
    # (1930s shorts of 17-25 minutes); never below 10, so featurettes stay extras
    ep_lengths = sorted(t["duration"] for t in uniq if EPISODE_MIN <= t["duration"] <= EPISODE_MAX)
    ep_min = EPISODE_MIN
    if len(ep_lengths) >= 3:
        ep_min = max(10 * 60, min(EPISODE_MIN, 0.8 * ep_lengths[(len(ep_lengths) - 1) // 2]))
    for t in sorted(uniq, key=lambda x: -x["duration"]):
        # a piece of a confirmed play-all is content (a double episode), not another play-all.
        # Only DVDs need this: a Blu-ray play-all always reuses the episodes' own clips, so a
        # playlist with a clip of its own (Firefly's two-hour Serenity) isn't one by length.
        if fmt != "DVD" or t["duration"] < 2 * EPISODE_MIN or t.get("in_play_all"):
            continue
        pool = sorted((x for x in uniq if x is not t and x["role"] is None and x["group"] == t["group"]
                       and ep_min <= x["duration"] <= EPISODE_MAX), key=num)
        for i in range(len(pool)):
            total = 0.0
            for j in range(i, len(pool)):
                total += pool[j]["duration"]
                n = j - i + 1
                if n >= 2 and abs(total - t["duration"]) <= SAME_LENGTH_TOL * n + 2:
                    t["role"] = Role.PLAY_ALL
                    t["note"] = "length equals %s" % ", ".join(x["id"] for x in pool[i:j + 1])
                    for part in pool[i:j + 1]:
                        part["in_play_all"] = True
                    break
                if total > t["duration"] + 10:
                    break
            if t["role"]:
                break
    uniq = [t for t in uniq if t["role"] is None]

    for t in uniq:                     # hours of the same few clips over and over: a background loop
        segs = t.get("segments") or ()
        nclips = len({x[0] for x in segs}) if fmt == "Blu-ray" else 0
        if t["role"] is None and t["duration"] >= FEATURE_MIN and nclips and len(segs) >= 10 * nclips:
            t["role"], t["note"] = Role.LOOP, "repeats %d clips %d times (a background or slideshow loop)" % (
                nclips, len(segs))
    uniq = [t for t in uniq if t["role"] != Role.LOOP]
    if fmt == "DVD":                   # a "film" with almost no video: an interactive game / slideshow
        rates = [r for r in (dvd_mbps(t) for t in uniq if t["duration"] >= FEATURE_MIN) if r]
        top_rate = max(rates, default=0)
        for t in uniq:
            rate = dvd_mbps(t)
            # far below the disc's real film-length video (relative: a whole disc can be low-rate)
            if t["role"] is None and t["duration"] >= FEATURE_MIN and rate is not None \
                    and rate < 1.5 and rate < 0.25 * top_rate:
                t["interactive"] = True
                t["role"], t["note"] = Role.EXTRA, ("interactive feature or slideshow, not a film: %.1f Mbit/s of "
                                                 "video for its length (mostly still frames)" % rate)
        uniq = [t for t in uniq if t["role"] is None]
    long_ = [t for t in uniq if t["duration"] >= FEATURE_MIN]
    eps = [t for t in uniq if ep_min <= t["duration"] <= EPISODE_MAX]

    # Same length to the frame and same chapters, but different video: alternate versions
    # (widescreen/full screen, censored/uncut). Different TV episodes are often within a
    # second or two of each other, so episodes only collapse on a near-exact match.
    def same_length(a, b, tol):
        return abs(a["duration"] - b["duration"]) <= tol and a["chapters"] == b["chapters"]

    if len(eps) >= 2 and (not long_ or len(season_like(eps)) >= 3 * len(long_)):
        kind = "tv"
        primaries = []
        for t in sorted(eps, key=lambda x: x["id"]):
            # a title the play-all includes is its own episode, however close in length
            twin = None if t.get("in_play_all") else next(
                (p for p in primaries if same_length(p, t, 0.1) and not p.get("in_play_all")), None)
            if twin:
                t["role"], t["note"] = Role.VERSION, "identical length to %s: likely an alternate version" % twin["id"]
            else:
                t["role"] = Role.EPISODE
                primaries.append(t)
        typical = sorted(t["duration"] for t in primaries)[(len(primaries) - 1) // 2] if primaries else 0
        for t in long_:
            if typical and t["duration"] <= 2.3 * typical and t["duration"] <= 150 * 60:
                # about twice an episode: a two-hour pilot or finale (Firefly's Serenity)
                t["role"], t["note"] = Role.EPISODE, "double length: likely two episodes or a two-hour episode"
            else:
                t["role"], t["note"] = Role.EXTRA, "long title on an episode disc (special or feature)"
        if fmt == "Blu-ray":
            # an episode-length title in lower resolution than the episodes is a featurette
            hs = sorted((t.get("video_info") or {}).get("height") or 0 for t in titles if t["role"] == Role.EPISODE)
            top = hs[len(hs) // 2] if hs else 0
            for t in titles:
                h = (t.get("video_info") or {}).get("height") or 0
                if t["role"] == Role.EPISODE and top and h and h < top:
                    t["role"], t["note"] = Role.EXTRA, "lower resolution than the episodes (%d vs %d lines): a featurette" % (h, top)
        # When a play-all covers the episodes of one title set, an episode-length title sitting
        # outside it, in a different title set, is usually a bonus (pilot, other show, featurette).
        covered = [t for t in titles if t.get("in_play_all") and t["role"] == Role.EPISODE]
        play_alls = [t for t in titles if t["role"] == Role.PLAY_ALL]
        if len(play_alls) == 1 and len(covered) >= 3:   # one "play everything" title
            groups = {t["group"] for t in covered}
            for t in titles:
                if t["role"] == Role.EPISODE and not t.get("in_play_all") and t["group"] not in groups:
                    t["role"], t["note"] = Role.EXTRA, "episode-length but outside the play-all (bonus episode?)"
    elif long_:
        kind = "movie"
        long_.sort(key=lambda x: -x["duration"])
        close = lambda a, b: same_length(a, b, SAME_LENGTH_TOL) or abs(a["duration"] - b["duration"]) <= 5
        # Copies of the film at the same length (widescreen + full screen, 4K + 1080p): keep the
        # best picture as the feature: higher resolution, then widescreen, then no PiP overlay.
        def same_film(t, ref):
            """Same film with a different opening/ending (or minus one): localized credits, a
            different studio logo, a picture-in-picture mode. Not different scenes mid-film."""
            share, where = shared_video(t, ref)
            if where is None and share >= 0.99 and t["duration"] <= ref["duration"]:
                # t plays nothing but ref's pieces: ref without its logos / credits, or a PiP mode
                # over the film's main clip. Part of the same film however much shorter.
                return t["duration"] >= 0.6 * ref["duration"]
            if where is None:
                share = max(share, shared_video(ref, t)[0]) if share >= 0.85 else 0
            return share >= 0.85 and where in ("start", "end", None) and abs(t["duration"] - ref["duration"]) <= 240
        # A picture-in-picture mode runs longer than the film when it pauses for its extra segments
        # (Warner's Maximum Movie Mode: +22 min). Measure copies against the plain film.
        # (Its overlay can be drawn into the picture, no stream of its own: Deathly Hallows Part 2's
        # Maximum Movie Mode, 167 min to the film's 130, half its scenes its own, English only to
        # the film's four languages. A cut keeps the film's: The Iron Giant's Signature Edition, six
        # of six. Marked as a PiP mode, as one with its stream is)
        langs = lambda t: {a.get("lang") for a in t.get("audio") or [] if a.get("lang")}
        for t in long_:
            plain = next((x for x in long_ if x is not t and len(langs(t)) == 1 < len(langs(x)) and
                          t["duration"] >= 1.15 * x["duration"] and
                          max(shared_video(t, x)[0], shared_video(x, t)[0]) >= 0.3), None)
            if plain and not (t.get("video_info") or {}).get("pip"):
                t["video_info"] = dict(t.get("video_info") or {}, pip=True, pip_drawn=True)
                t["video"] = video_text(t["video_info"])
        pip = lambda t: bool((t.get("video_info") or {}).get("pip"))
        ref = next((t for t in long_ if not pip(t) and t["duration"] >= 0.6 * long_[0]["duration"]), long_[0])
        # (and its other screens a few minutes apart: the widescreen one the film, presentations)
        twins = [t for t in long_ if close(ref, t) or same_film(t, ref) or presentations(ref, t)]
        num = lambda t: int(re.sub(r"\D", "", t["id"]) or 0)
        # DVD players start with the lowest title (usually the original-language one)
        first_lang = lambda t: (t.get("audio") or [{}])[0].get("lang")
        main = max(twins, key=lambda t: video_rank(t.get("video_info"))
                   + (not (t.get("video_info") or {}).get("pip"), first_lang(t) in (None, "en"),
                      -num(t) if fmt == "DVD" else t["duration"]))
        main["role"] = Role.FEATURE
        if pip(main):
            # every copy of the film carries the PiP stream: it's built into the film's video, an
            # optional track switched on from the menu (Warner's In-Movie Experience, V for
            # Vendetta), not a mode of its own
            for t in titles:                     # the film's copies too (duplicates of the same video)
                if pip(t) and (t in long_ or shared_video(t, main)[0] >= 0.99):
                    t["video_info"] = dict(t["video_info"], pip_optional=True)
                    t["video"] = video_text(t["video_info"])
        for t in long_:
            if t is main:
                continue
            shared, where = shared_video(t, main)
            gap = t["duration"] - main["duration"]
            what = version_label(t.get("video_info"), main.get("video_info"))
            if not what and not pip(t) and sound_pick(t, main):
                # (the film with one of its sound tracks picked, not another language's version: those play
                # their own title cards -- Thor: The Dark World's 00801, its DVS track;
                # test_the_film_with_only_some_of_its_sound_tracks_is_a_copy_of_it)
                # (noted as any copy is, "same video as", which every reader of copies goes by; its own copies
                # then the film's too -- Thor's 00810, the same video as 00801)
                kept = sorted({LANG_NAMES.get(a.get("lang"), a.get("lang") or "?") for a in t.get("audio") or []})
                logger.info(i18n.log("{title}: the film ({film}) with only {kept} of its {all} sound tracks ({langs}): a "
                                     "sound its menus pick, e.g. descriptive audio or a commentary; a copy of it",
                                     title=t["id"], film=main["id"], kept=len(t.get("audio") or []),
                                     all=len(main.get("audio") or []), langs=", ".join(kept)))
                for x in [t] + [x for x in titles if x.get("role") == Role.DUPLICATE and x.get("note") == "same video as %s" % t["id"]]:
                    x["role"], x["note"] = Role.DUPLICATE, "same video as %s" % main["id"]
                continue
            if same_film(t, main) and what:
                t["role"], t["edition"] = Role.VERSION, what
                t["note"] = "%s version of %s (%s)" % (what.lower(), main["id"], t["video"])
                continue
            if same_film(t, main):
                # The same film with its own opening or end credits: localized title cards / credits.
                # (Different scenes in the middle is another cut, e.g. an extended edition: kept.)
                t["role"], t["edition"] = Role.VERSION, "Alternate %s" % ("Credits" if where == "end" else "Titles")
                lang_t, lang_m = first_lang(t), first_lang(main)
                language = LANG_NAMES.get(lang_t, lang_t) if lang_t and lang_t != lang_m else None
                t["note"] = ("same film as %s except the %s (%d s %s): %s"
                             % (main["id"], "end credits" if where == "end" else "opening titles",
                                abs(round(gap)), "longer" if gap > 0 else "shorter",
                                "the %s version (%s audio first)" % (language, language) if language
                                else "likely another language's version"))
                if language:
                    t["edition"] = language
                continue
            if pip(t) and not pip(main) and max(shared, shared_video(main, t)[0]) >= 0.3:
                # Its own copies of some scenes (overlay, pauses for featurettes) interleaved with
                # the film's: the film with picture-in-picture extras, never the default rip
                t["role"], t["edition"] = Role.VERSION, "Picture-in-Picture"
                t["note"] = ("%s with picture-in-picture extras (%d%% the same video, %+d min)"
                             % (main["id"], round(100 * max(shared, shared_video(main, t)[0])), round(gap / 60)))
                continue
            if close(main, t):
                t["role"] = Role.VERSION
                what = version_label(t.get("video_info"), main.get("video_info"))
                if what:
                    t["edition"] = what
                    t["note"] = "%s version of %s (%s vs %s)" % (what.lower(), main["id"], t["video"], main["video"])
                else:
                    t["note"] = "same length as %s%s" % (main["id"], (" (%s vs %s)" % (main["video"], t["video"]))
                                                         if main["video"] != t["video"] else "")
            elif presentations(main, t) and version_label(t.get("video_info"), main.get("video_info")):
                # the film in another screen, a few minutes apart (another transfer): a screen
                # version, not an edition, unless a button of its own names it (Detect titles:
                # The Iron Giant's "Signature Edition"). The Muppet Christmas Carol's 4:3, 88.9
                # min, beside its widescreen 85.8
                what = version_label(t.get("video_info"), main.get("video_info"))
                t["role"], t["edition"] = Role.VERSION, what
                t["note"] = "%s version of %s (%s vs %s, %+d min)" % (what.lower(), main["id"], t["video"],
                                                                    main["video"], round(gap / 60))
            else:
                t["role"] = Role.FEATURE
        mark_language_versions(long_, main)
        for t in eps:
            t["role"] = Role.EXTRA
    else:
        kind = "unknown"
    for t in titles:
        if t["role"] is None:
            t["role"] = Role.EXTRA

    # Blu-ray playlist obfuscation: many unique playlists of near-identical feature length
    features = [t for t in titles if t["role"] in (Role.FEATURE, Role.VERSION)]
    obfuscated = fmt == "Blu-ray" and len(features) >= 6
    if fmt == "DVD" and kind == "movie":
        obfuscated = dvd_decoys(features) or obfuscated
        if obfuscated:                        # a copy of a decoy is a decoy too
            role = {t["id"]: t["role"] for t in titles}
            for t in titles:
                m = re.match(r"same video as (.+)$", t.get("note") or "")
                if t["role"] == Role.DUPLICATE and m and role.get(m.group(1)) == Role.DECOY:
                    t["role"], t["note"] = Role.DECOY, "decoy title (copy protection)"
    for t in titles:                      # (a decoy's not another language's version of the film)
        if t["role"] == Role.DECOY:
            t.pop("local_of", None)
            t.pop("own_pieces", None)
    return kind, obfuscated


# a language's name, as a menu has it ("Hungarian", "Parisian French", "English RNIB": one word of it), to its code
LANGUAGE_CODES = {"english": "en", "french": "fr", "spanish": "es", "castilian": "es", "german": "de", "italian": "it",
                  "japanese": "ja", "portuguese": "pt", "dutch": "nl", "flemish": "nl", "chinese": "zh",
                  "mandarin": "zh", "cantonese": "zh", "korean": "ko", "russian": "ru", "polish": "pl",
                  "swedish": "sv", "danish": "da", "norwegian": "no", "finnish": "fi", "icelandic": "is",
                  "czech": "cs", "slovak": "sk", "hungarian": "hu", "turkish": "tr", "thai": "th", "greek": "el",
                  "hebrew": "he", "arabic": "ar", "hindi": "hi", "tamil": "ta", "telugu": "te", "bengali": "bn",
                  "indonesian": "id", "malay": "ms", "ukrainian": "uk", "ukranian": "uk", "vietnamese": "vi",
                  "romanian": "ro", "croatian": "hr", "serbian": "sr", "slovenian": "sl", "slovene": "sl",
                  "bulgarian": "bg", "estonian": "et", "latvian": "lv", "lithuanian": "lt", "catalan": "ca",
                  "basque": "eu", "galician": "gl", "persian": "fa", "farsi": "fa", "filipino": "tl",
                  "tagalog": "tl", "afrikaans": "af", "zulu": "zu", "maori": "mi", "welsh": "cy", "irish": "ga"}


def language_code(name):
    """The code of a language a menu names ("Hungarian": "hu"; "Parisian French", "English SDH": a word of it), or
    None."""
    words = re.findall(r"[a-z]+", (name or "").lower())
    return next((LANGUAGE_CODES[w] for w in [" ".join(words)] + words if w in LANGUAGE_CODES), None)


LANG_TAG = r"([a-z]{2,3})(?:$|[_.@-])"     # a locale's language: "en_GB", "en-gb", "de"; not "C", "POSIX"


def lead_audio(t):
    """A title's first audio track as it's sorted for playing ({lang, codec, ...}, {} for none): the stream its
    menus play it with (its "spoken": a dub's own -- Toy Story's Flemish, its sixth), else its first."""
    place, audio = ((t or {}).get("spoken") or {}).get("audio"), (t or {}).get("audio") or []
    return audio[place] if place is not None and 0 <= place < len(audio) else audio[0] if audio else {}


def system_language():
    """This computer's language, as a player's settings have it ("en"): its display language (i18n's), else the
    locale's; None when nothing says."""
    from . import i18n
    import locale
    try:
        here = locale.getlocale()[0] or ""
    except ValueError:
        here = ""
    for code in (i18n.system_languages() or []) + [os.environ.get(v) or "" for v in ("LANGUAGE", "LC_ALL", "LANG")] + [here]:
        m = re.match(LANG_TAG, (code or "").lower())
        if m:
            return m.group(1)
    return None


def rip_language(rep, original=False):
    """The one language a disc's rip plan is in by default ("en"): this computer's, as a player's settings are --
    the disc's own aside (a German disc in a region-free player set to English plays in English); or, original
    (the rip menu's "Foreign films and shows in their original language", off by default), the film's or show's
    own where TMDB says it (rep["original_language"]: La Vita è Bella's Italian, an anime's Japanese). The film's
    version in it ticked, the rest there to pick by hand, and previews heard in it; the rips as MakeMKV makes them,
    every audio track and subtitle in them. None when nothing says."""
    return (rep.get("original_language") if original else None) or system_language()


def _spoken_language(t):
    sp = (t or {}).get("spoken") or {}
    return lead_audio(t).get("lang") if sp.get("audio") is not None else sp.get("code")


def language_aside(t, rep, lang):
    """Whether a title is the film in a language the rip plan sets aside (under Show more, unticked; lang:
    rip_language's): one of the versions its menus offer in other languages (its "spoken": scan.film_languages),
    its language its first sorted audio track's (lead_audio). The version in lang the one kept, the film itself
    set aside for it (a German disc's English dub, on an English computer); none in lang, the film kept, every dub
    aside. One language in the rip plan by default, the user's to change."""
    if not (t or {}).get("spoken"):
        return False
    group = [x for x in rep.get("titles") or [] if x.get("spoken")]
    if lang and any(_spoken_language(x) == lang for x in group):
        return _spoken_language(t) != lang
    return bool(t["spoken"].get("dub"))


def original_language(con, imdb_id, key=None, online=True):
    """A film's or show's original language ("it": La Vita è Bella; "ja": an anime), as TMDB has it (its IMDb
    lookup, with your key), kept in your case files (con: library_open; "" kept for none, not asked again). None where it isn't known."""
    if not re.fullmatch(r"tt\d+", imdb_id or ""):
        return None
    if con is not None:
        row = con.execute("SELECT lang FROM film_language WHERE imdb_id=?", (imdb_id,)).fetchone()
        if row is not None:
            return row[0] or None
    if not key or not online:
        return None
    try:
        found = tmdb_get(key, "/find/%s" % imdb_id, external_source="imdb_id")
    except (OSError, ValueError):
        return None
    hit = ((found.get("movie_results") or found.get("tv_results") or [{}])[0]) or {}
    lang = {"cn": "zh"}.get((hit.get("original_language") or "").lower(), (hit.get("original_language") or "").lower())
    if con is not None:
        with con:
            con.execute("INSERT OR REPLACE INTO film_language (imdb_id, lang, fetched) VALUES (?, ?, ?)",
                        (imdb_id, lang, now_iso()))
    return lang or None


LANG_NAMES = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
              "ja": "Japanese", "pt": "Portuguese", "nl": "Dutch", "zh": "Chinese", "ko": "Korean",
              "ru": "Russian", "pl": "Polish", "sv": "Swedish", "da": "Danish", "no": "Norwegian",
              "fi": "Finnish", "cs": "Czech", "hu": "Hungarian", "tr": "Turkish", "th": "Thai", "hi": "Hindi",
              "ar": "Arabic", "he": "Hebrew", "el": "Greek", "ro": "Romanian", "uk": "Ukrainian", "sk": "Slovak",
              "sl": "Slovenian", "hr": "Croatian", "bg": "Bulgarian", "is": "Icelandic", "ca": "Catalan",
              "id": "Indonesian", "ms": "Malay", "vi": "Vietnamese", "ta": "Tamil", "te": "Telugu"}


def dvd_mbps(t):
    """Average data rate of a DVD title from its cells' sector ranges (Mbit/s), or None. Real
    video runs 3-10; a title that plays a few stills for an hour shows well under 1."""
    segs = [x for x in t.get("segments") or () if len(x) == 3 and isinstance(x[1], int)]
    if not segs or not t.get("duration"):
        return None
    sectors = sum(b - a + 1 for _, a, b in segs)
    return sectors * 2048 * 8 / t["duration"] / 1e6


def season_like(eps):
    """The episode-length titles that look like one season: similar length (within 25% of the
    typical one) and the same picture format. A film's extras (a 32-min 4:3 making-of, an hour-long
    1080p documentary) are episode-length too, but they don't match each other."""
    if len(eps) < 2:
        return eps
    durs = sorted(t["duration"] for t in eps)
    mid = durs[len(durs) // 2]
    fmt = lambda t: ((t.get("video_info") or {}).get("height"), (t.get("video_info") or {}).get("aspect"),
                     (t.get("video_info") or {}).get("standard"))
    from collections import Counter
    common = Counter(fmt(t) for t in eps).most_common(1)[0][0]
    return [t for t in eps if abs(t["duration"] - mid) <= 0.25 * mid and fmt(t) == common]


def shared_video(a, b):
    """How much of title a plays the same pieces of video as b (0..1, weighted by size), and
    where a's own pieces sit: 'start', 'end' or 'middle'. DVD pieces are cell sector ranges,
    Blu-ray pieces are clip in/out times."""
    sa, sb = list(a.get("segments") or ()), set(b.get("segments") or ())
    size = lambda seg: (seg[2] - seg[1] + 1) if len(seg) == 3 and isinstance(seg[1], int) else 1
    total = sum(size(x) for x in sa)
    if not total or not sb:
        return 0.0, None
    own = [i for i, x in enumerate(sa) if x not in sb]
    share = 1 - sum(size(sa[i]) for i in own) / total
    if not own:
        return share, None
    where = "end" if min(own) >= len(sa) * 0.8 else "start" if max(own) < len(sa) * 0.2 else "middle"
    return share, where


def _track_key(a):
    """A sound track, as two playlists sharing it show it: its stream (pid), else what it is."""
    return a.get("pid") or (a.get("lang"), a.get("codec"), a.get("channels"))


def sound_pick(t, film):
    """Whether t is the film with only some of its sound tracks: it plays the film's own pieces and nothing
    else, and carries fewer of the film's sound tracks and none of its own -- what a menu's sound setting
    plays (descriptive audio, a commentary). Says nothing of which setting.

    Example: Thor: The Dark World's 00801, the film's clip with its English 2.0 Descriptive Video Service
    track alone (00800 has six)."""
    share, where = shared_video(t, film)
    mine, its = {_track_key(a) for a in t.get("audio") or []}, {_track_key(a) for a in film.get("audio") or []}
    return share >= 0.99 and where is None and bool(mine) and mine < its


def _in_order(t):
    """How much of a title plays its pieces in disc order (1.0 = straight through). Decoy titles
    reuse the real film's cells in a scrambled order; the real one runs them sequentially."""
    cells = [seg[1:] for seg in t.get("segments") or ()]
    if len(cells) < 2:
        return 0.5
    return sum(1 for a, b in zip(cells, cells[1:]) if b[0] == a[1] + 1) / (len(cells) - 1)


def dvd_decoys(features):
    """DVD title obfuscation (many 2009-2012 Disney / Sony / Lionsgate DVDs): dozens of
    feature-length titles with the same chapter count. Decoys reuse the film's cells in a
    scrambled order; the real film runs them in order and is often there several times over
    (title sets pointing at the same video). Keep one real copy; mark copies and decoys so
    nobody rips 40 titles. Returns what was found, or None."""
    from collections import Counter
    if len(features) < 6:
        return None
    chapters, n = Counter(t["chapters"] for t in features).most_common(1)[0]
    if n < 0.6 * len(features):
        return None
    num = lambda t: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", t["id"])]
    top = max(_in_order(t) for t in features)
    group = sorted((t for t in features if _in_order(t) >= top - 1e-9), key=num)   # the most in-order
    # in order, but short of video: another kind of decoy. The Sorcerer's Apprentice has 24
    # titles that run their cells in order through only half the film's sectors (3.4 Mbps for
    # 109 minutes) and one, the real one, through all of it (6.5 Mbps, like the scrambled decoys)
    sectors = lambda t: sum(s[2] - s[1] + 1 for s in t.get("segments") or ()
                            if len(s) == 3 and isinstance(s[1], int))
    most = max(sectors(t) for t in group)
    if most:
        group = [t for t in group if sectors(t) >= 0.98 * most]
    same_film = max(t["duration"] for t in group) - min(t["duration"] for t in group) <= 1.0
    sure = top >= 0.9 and same_film and len(group) < len(features)
    best = group[0]
    copies = 0
    for t in features:
        if t is best:
            continue
        if sure and t in group:
            t["role"], t["note"] = Role.DUPLICATE, "another copy of the film (%s)" % best["id"]
            copies += 1
        else:
            t["role"], t["note"] = Role.DECOY, "decoy title (copy protection)"
    best["role"] = Role.FEATURE
    best["note"] = ("the real film: plays in order, unlike the %d decoys" % (len(features) - 1 - copies)
                    if sure else "picked from %d look-alike titles (couldn't tell which is real: check it)"
                    % len(features))
    return {"decoys": len(features) - 1 - copies, "copies": copies, "picked": best["id"], "sure": sure}


# --------------------------------------------------------------------------
# 4. disc metadata: label, provider, date, cover art
# --------------------------------------------------------------------------

def as_movie(titles, own=()):
    """The disc turned out to be a film: reread the structure that way. Blu-ray features are
    often several clips played back to back, which on their own look exactly like a TV
    disc's play-all of episodes. But a Play All is never the film (the user's, 2026-12-01: a feature is its own
    thing, not a group of smaller independent ones): a title made of two or more others each named on its own
    (own: their ids -- yours, the menus' buttons) is a Play All of them, Wallace & Gromit's title 1 of its shorts.
    Returns False if nothing on the disc is film-length."""
    def play_all(t):
        whole = set(t.get("segments") or ())
        return sum(1 for o in titles if o is not t and o["id"] in own and o.get("segments")
                   and set(o["segments"]) <= whole) >= 2
    playable = [t for t in titles if t.get("role") not in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE) and t.get("segments")
                and not (own and play_all(t))]
    if not playable:
        return False
    main = max(playable, key=lambda t: t["duration"])
    if main["duration"] < FEATURE_MIN * 0.75:
        return False
    whole = set(main["segments"])
    for t in titles:
        t.pop("episode_index", None)
        if t is main:
            continue
        if t.get("role") in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE):
            continue
        if t.get("segments") and set(t["segments"]) <= whole:
            t["role"], t["note"] = Role.PART, "part of the feature (%s)" % main["id"]
        elif abs(t["duration"] - main["duration"]) <= 5:
            t["role"], t["note"] = Role.VERSION, "same length as %s" % main["id"]
        elif t.get("role") in (Role.EPISODE, Role.FEATURE, Role.EXTRA):
            t["role"], t["note"] = Role.EXTRA, ""
    main["role"] = Role.FEATURE
    main["note"] = "the film" + (" (plays %s)" % ", ".join(t["id"] for t in titles if t.get("role") == Role.PART)
                                 if any(t.get("role") == Role.PART for t in titles) else "")
    for t in titles:
        t.pop("local_of", None)
        t.pop("own_pieces", None)
    mark_language_versions(titles, main, (Role.VERSION, Role.FEATURE, Role.PLAY_ALL, Role.EXTRA))
    return True


def pieces_spoken(titles):
    """A piece of the film only one language's versions play (Finding Nemo's 00827, its Canadian French title card,
    in 00802 alone) in that language, as they are ("spoken": scan.film_languages', title_cards'): its audio
    label, its preview's language, aside with them. Its stream the one theirs is, by its PID. A piece in versions
    of several languages, or of none with one, as it was. titles changed in place."""
    films = [f for f in titles if f.get("role") in (Role.FEATURE, Role.VERSION) and f.get("spoken")]
    clips_of = lambda x: [c for c in (x.get("clip_list") or "").split(",") if c]
    for t in titles:
        mine = clips_of(t)
        if t.get("role") != Role.SEGMENT or t.get("spoken") or not mine:
            continue
        holders = [f for f in films if set(mine) <= set(clips_of(f))]
        if not holders or len({f["spoken"].get("code") or f["spoken"].get("language") for f in holders}) != 1:
            continue
        sp, theirs = holders[0]["spoken"], holders[0].get("audio") or []
        pid = theirs[sp["audio"]].get("pid") if sp.get("audio") is not None and sp["audio"] < len(theirs) else None
        place = next((k for k, a in enumerate(t.get("audio") or []) if pid is not None and a.get("pid") == pid), None)
        t["spoken"] = {k: v for k, v in dict(sp, audio=place).items() if k != "copy_of"}


def piece_note(t, whole):
    """A piece of the film's note: a clip of its own, its place in the film's -- "part 2 of 9 of 00800.mpls, which
    plays it whole", as a named title's parts are; more clips, or one the film plays more than once, "part of the
    film (one piece of 00800.mpls)"."""
    clips = [c for c in (t.get("clip_list") or "").split(",") if c]
    order = [c for c in (whole.get("clip_list") or "").split(",") if c]
    at = [i for i in range(len(order)) if order[i] == clips[0]] if len(clips) == 1 else []
    return ("part %d of %d of %s, which plays it whole" % (at[0] + 1, len(order), whole["id"]) if len(at) == 1
            else "part of the film (one piece of %s)" % whole["id"])


def repoint_film_pieces(titles, film):
    """The film's pieces (the scan's "part of the feature (...)", as_movie's, its pick then) pieces of the film as it
    is now, by its menus (film: its id) -- Toy Story's, the scan's pick 00035 Flemish, the film 00150 English: "part 2
    of 12 of 00150.mpls", aside as any piece of the film is; one only its versions play, theirs (the first's: 00328,
    Flemish 00035's alone). A piece none plays as it was. Returns how many."""
    clips_of = lambda t: [c for c in (t.get("clip_list") or "").split(",") if c]
    wholes = sorted((t for t in titles if t["id"] == film or t.get("role") == Role.VERSION),
                    key=lambda t: (t["id"] != film, t["id"]))
    if not wholes or wholes[0]["id"] != film:
        return 0
    n = 0
    for t in titles:
        clips = clips_of(t)
        whole = next((w for w in wholes if clips and set(clips) <= set(clips_of(w))), None)
        if whole and t.get("role") == Role.PART:
            t["role"], t["note"] = Role.SEGMENT, piece_note(t, whole)
            n += 1
    return n


def mark_film_pieces(titles):
    """A 4K disc built for seamless branching keeps its film as many clips, and some of those
    clips get a playlist of their own (Gladiator's 00356.mpls is the film's first 17 minutes):
    such a title is a piece of the film, not an extra, so it isn't ripped with the extras.
    Marks them role "segment"; returns how many."""
    films = [t for t in titles if t.get("role") in (Role.FEATURE, Role.VERSION)
             and len((t.get("clip_list") or "").split(",")) >= 3]
    n = 0
    for t in titles:
        clips = [c for c in (t.get("clip_list") or "").split(",") if c]
        if t.get("role") != Role.EXTRA or not clips:
            continue
        whole = next((f for f in films if set(clips) <= set(f["clip_list"].split(","))
                      and len(clips) < len(f["clip_list"].split(","))), None)
        if whole:
            t["role"], t["note"] = Role.SEGMENT, piece_note(t, whole)
            n += 1
    return n


def as_tv(titles):
    """The label says this is a season's disc (SMALLVILLE_SEASON_10_DISC_6) but the structure
    read it as a film, usually because one title is a double-length episode (a two-hour
    finale). Reread it as episodes: every title of at least 40% of the longest (and at least
    18 minutes) is an episode, shorter ones stay extras; play-alls and copies keep their role.
    Returns False if nothing on the disc looks like an episode."""
    keep = (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE, Role.PLAY_ALL, Role.DECOY, Role.SEGMENT)
    cands = [t for t in titles if t.get("role") not in keep and not t.get("interactive")]
    if not cands:
        return False
    longest = max(t["duration"] for t in cands)
    eps = [t for t in cands if t["duration"] >= max(18 * 60, 0.4 * longest)]
    if not eps:
        return False
    for t in cands:
        if t in eps:
            t["role"], t["note"] = Role.EPISODE, ""
            t.pop("edition", None)
        elif t.get("role") in (Role.FEATURE, Role.VERSION, Role.PART):
            t["role"], t["note"] = Role.EXTRA, ""
    typical = sorted(t["duration"] for t in eps)[(len(eps) - 1) // 2]
    for t in eps:
        if t["duration"] >= 1.7 * typical:
            t["note"] = "double length: likely two episodes"
    return True


def as_tv_possible(titles):
    """Would as_tv find episodes here? (without changing anything)"""
    import copy
    return as_tv(copy.deepcopy(titles))


def number_episodes(titles):
    """Episode order: follow the play-all when there is one (file numbers can be interleaved)."""
    for t in titles:
        t.pop("episode_index", None)
    eps_sorted = sorted((t for t in titles if t["role"] == Role.EPISODE),
                        key=lambda t: (t.get("play_order") or ("~", 0), _natural(t["id"])))
    for n, t in enumerate(eps_sorted, 1):
        t["episode_index"] = n


def movie_facts(titles, facts):
    f = {k: v for k, v in facts.items() if k not in ("episode_minutes", "episode_count")}
    feats = [t["duration"] for t in titles if t.get("role") == Role.FEATURE]
    if feats:
        f["feature_minutes"] = round(max(feats) / 60)
        f["feature_cuts"] = feature_cuts(feats)
    return f


def feature_cuts(durations):
    """Distinct feature lengths in minutes: a theatrical and an extended cut both count, since
    IMDb lists one runtime (The Muppet Christmas Carol: 85 widescreen, 89 extended fullscreen)."""
    out = []
    for m in sorted(d / 60 for d in durations):
        if not out or m - out[-1] >= 1.5:
            out.append(m)
    return [round(m, 1) for m in out]


def runtime_target(runtime, facts):
    """(difference, disc minutes) between a listed runtime and the closest feature cut."""
    target = facts.get("feature_minutes")
    if not target or not runtime:
        return None, target
    cuts = facts.get("feature_cuts") or [target]
    best = min(cuts, key=lambda c: abs(runtime - c))
    return abs(runtime - best), round(best)


LABEL_WAIT = 8.0       # seconds a scan waits for a disc just put in to say its name (Windows)


FOLDER_NOT_LABEL = {"video_ts", "bdmv", "backup", "backups", "disc", "dvd", "bluray", "blu-ray", "rips", "movies", "tv"}


def folder_label(root):
    """A folder's name, searched by as a disc's volume label is (a backup's: MakeMKV names it after the disc's own,
    GLADIATOR_2000); None for a drive's root, or a name that says nothing of its disc (VIDEO_TS, backup)."""
    path = os.path.abspath(root).rstrip("\\/")
    if os.path.splitdrive(path)[1] in ("", "\\", "/"):
        return None
    name = os.path.basename(path)
    return name if name and name.lower() not in FOLDER_NOT_LABEL else None


def volume_label(root, wait=0.0):
    """The disc's volume label (None: none, or a folder, not a disc's own root). wait: seconds to keep asking a drive
    that can't say yet, its disc just put in (a scan: LABEL_WAIT); Windows reads its files a moment before it can name
    the volume, and a scan that asked once went without (label=-, 2026-11-14)."""
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            buf = ctypes.create_unicode_buffer(261)
            drive = os.path.splitdrive(os.path.abspath(root))[0] + "\\"
            if os.path.abspath(root).rstrip("\\") != drive.rstrip("\\"):
                return None
            start, err = time.monotonic(), None
            while True:
                if k32.GetVolumeInformationW(drive, buf, 261, None, None, None, None, 0):
                    if err is not None:
                        logger.info(i18n.log("{drive}: its volume label after {seconds:.1f} s (Windows error {err} before)", drive=drive, seconds=time.monotonic() - start, err=err))
                    return buf.value or None
                err = ctypes.get_last_error()
                if time.monotonic() - start >= wait or not os.path.isdir(root):
                    if wait:
                        logger.info(i18n.log("{drive}: no volume label (Windows error {err})", drive=drive, err=err))
                    return None
                time.sleep(0.5)
        except Exception:
            pass
        return None
    real = os.path.realpath(root)
    if sys.platform == "darwin" and real.startswith("/Volumes/"):
        return real.split("/")[2]
    if shutil.which("findmnt"):
        try:
            src = subprocess.run(["findmnt", "-no", "SOURCE", "--target", real],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            mnt = subprocess.run(["findmnt", "-no", "TARGET", "--target", real],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            if src.startswith("/dev/") and mnt == real:
                out = subprocess.run(["lsblk", "-no", "LABEL", src], capture_output=True,
                                     text=True, timeout=5).stdout.strip()
                return out or None
        except Exception:
            pass
    return None


REGIONS = {"US", "USA", "UK", "CA", "CAN", "EUR", "EU", "AUS", "AU", "NZ", "JPN", "JP", "NA"}
NUMBER_WORDS = {w: i for i, w in enumerate(
    "ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE TEN ELEVEN TWELVE THIRTEEN FOURTEEN FIFTEEN "
    "SIXTEEN SEVENTEEN EIGHTEEN NINETEEN TWENTY".split(), 1)}

NOISE = {"DVD", "DVD9", "DVD5", "BD", "BLURAY", "BLU", "RAY", "UHD", "4K", "HD", "WS", "FS",
         "WIDESCREEN", "FULLSCREEN", "FULL", "SCREEN", "NTSC", "PAL", "R1", "R2", "R4", "AC3", "DTS",
         "SE", "CE", "SPECIAL", "COLLECTORS", "EDITION", "ED", "DISC", "DISK", "SIDE", "VIDEO",
         "US", "USA", "UK", "CA", "ENG", "EN", "MOVIE", "FEATURE", "COMPLETE", "SERIES", "SEASON",
         "FILM", "TV", "VOL", "VOLUME", "PART", "DIGITAL", "COPY", "MAIN"}


EDITION_RE = re.compile(
    r"\b(?:\d+(?:ST|ND|RD|TH)\s+)?(?:SIGNATURE|ANNIVERSARY|ANNIV|ULTIMATE|DIAMOND|PLATINUM|GOLD|DEFINITIVE|"
    r"DELUXE|LIMITED|COMMEMORATIVE|REMASTERED|RESTORED|DIRECTORS?|DIR|EXTENDED|UNRATED|UNCUT|THEATRICAL|"
    r"FINAL|CRITERION|STEELBOOK|COLLECTORS?|SPECIAL|FAMILY|HOLIDAY|MILLENNIUM|CLASSIC)"
    r"(?:\s+(?:ANNIVERSARY|ANNIV|COLLECTORS?|SPECIAL|DELUXE|LIMITED))*\s+(?:EDITION|ED|CUT|VERSION)\b")


SHORTER_MOST = 3         # trailing words a name's search drops at most (shorter_queries)
SHORTER_LEAST = 2        # words a shorter search keeps at least


EDITION_SPELLED = {"ED": "Edition", "ANNIV": "Anniversary", "DIR": "Director's", "DIRECTORS": "Director's",
                   "COLLECTORS": "Collector's"}


def _edition_words(text):
    """text as editions are read from it: upper case, apostrophes gone, punctuation and underscores spaces."""
    return re.sub(r"[_.\-:;,!/|()\[\]]+", " ", re.sub(r"['\u2019]", "", (text or "").upper()))


def edition_in(text):
    """The edition a disc's name, label or cover banner names, as a cover would ("Swan Princess (Special
    Edition)" -> "Special Edition", IRON_GIANT_SIGNATURE_EDITION -> "Signature Edition"), or None."""
    s = _edition_words(text)
    m = EDITION_RE.search(s)
    if not m:
        return None
    # ("25TH" -> "25th": a number's ending in lower case)
    return " ".join(w.lower() if w[0].isdigit() else EDITION_SPELLED.get(w, w.capitalize()) for w in m.group().split())


# an edition that's a cut of the film (it changes what plays), not a release's packaging ("Special", "Diamond",
# "Steelbook"): only these name a lone film's Plex edition on their own (the user's, 2026-12-23)
CUT_RE = re.compile(r"\b(?:extended|director's|unrated|uncut|theatrical|final)\b|\bcut$", re.I)
# the film as it was in cinemas: the base film, never an edition of its own (the user's, 2026-12-26)
BASE_CUT_RE = re.compile(r"\btheatrical\b", re.I)
# a cut word ending a name on its own, as the cut it is ("The Hobbit: An Unexpected Journey Extended", the disc's own
# name; TheDiscDB's "World War Z (Extended)"): "Edition" or "Cut" added, as names give them in full
BARE_CUTS = {"EXTENDED": "Extended Edition", "UNRATED": "Unrated Cut", "UNCUT": "Uncut", "DIRECTORS": "Director's Cut"}


def cut_in(text):
    """The cut of the film a name gives (edition_in, of cut words alone: CUT_RE), or a cut word ending it alone
    (BARE_CUTS, filled out): "The Fellowship of the Ring: Extended Edition" -> "Extended Edition", HOBBIT_PART1_EXTENDED
    -> "Extended Edition". None for a release's packaging ("Diamond Edition") and for the theatrical cut, the base
    film (BASE_CUT_RE: "Theatrical Cut", "(Theatrical)")."""
    words = _edition_words(text).split()
    ed = edition_in(text) or (BARE_CUTS.get(words[-1]) if words else None)
    return ed if ed and CUT_RE.search(ed) and not BASE_CUT_RE.search(ed) else None


def lone_cut(texts, film):
    """The cut a disc's one film is, from the first of texts (its TheDiscDB title, the disc's own names, its volume
    label) naming one (cut_in), or None. Never one the film's own name holds (an IMDb title with the cut in it is
    that film, not an edition of it)."""
    own = (cut_in(film) or "").lower()
    return next((c for c in map(cut_in, texts) if c and c.lower() != own), None)


# Labels the authoring tool or the OS fills in when nobody named the disc: no title in them,
# so nothing to search for (LOGICAL_VOLUME_ID searched as "Logical Id" finds junk).
PLACEHOLDER_LABEL = re.compile(
    r"(LOGICAL[ _]?VOLUME[ _]?ID|VOLUME[ _]?(ID|LABEL)?|NEW[ _]?VOLUME|UNTITLED|NO[ _]?NAME|NONAME|"
    r"BD[ _\-]?ROM|BD[ _]?VIDEO|BLU[ _\-]?RAY|BDMV|DVD[ _\-]?(ROM|VIDEO)?|VIDEO[ _]?TS|CD[ _\-]?ROM|"
    r"DISC|DISK|MOVIE|FEATURE|TITLE|LABEL|VOLUME[ _]?1|DISC[ _]?1)", re.I)


BONUS_WORDS = re.compile(r"\b(BONUS(\s+(DISC|FEATURES?|MATERIALS?))?|EXTRAS|SPECIAL\s+FEATURES|"
                         r"SUPPLEMENT(S|AL)?(\s+(DISC|FEATURES|MATERIAL))?)\b")


def shorter_queries(query):
    """A name's searches with 1 to SHORTER_MOST trailing words dropped, each its own search beside the whole one, for
    a name that finds no title named like it (named_like; identify): what ends a disc's name that isn't the film's
    ("EXT PT1", "PART ONE", "25 ANN ED", "TRILOGY", "DOJ") left off, however it's spelled, the whole name still
    searched (Deathly Hallows Part 1 is a film's name). Never fewer than SHORTER_LEAST words, never one ending on a
    small word (LABEL_STOP: "Fellowship Of The"). Benched on the user's confirmed discs
    (temp/reader_outputs/label_search): 60 of 86 right from the label alone, 54 before; searched only when needed,
    Last Man Standing keeps its whole name ("Last Man" found Lastman)."""
    words = (query or "").split()
    return [" ".join(words[:-n]) for n in range(1, SHORTER_MOST + 1)
            if len(words) - n >= SHORTER_LEAST and words[-n - 1].lower() not in LABEL_STOP]


def parse_label(label):
    """Split a volume label (or a disc's own name) into a search query plus hints: season, disc, year."""
    if not label:
        return None
    raw = label.strip()
    if PLACEHOLDER_LABEL.fullmatch(raw):
        return {"raw": raw, "season": None, "disc": None, "side": None, "year": None, "query": "",
                "maybe_truncated": False, "placeholder": True}
    s = re.sub(r"[_.\-:;,!/|()\[\]]+", " ", raw.upper())
    s = re.sub(r"([A-Z])(\d)", r"\1 \2", s) if re.search(r"\b(?:S|D|SEASON|SERIES|DISC|DISK|BD|DVD|DIM)\d", s) else s
    info = {"raw": raw, "season": None, "disc": None, "side": None, "year": None}
    # SWISS_FAMILY_ROBINSON_BONUS: the set's bonus disc. The words go; the title is searched
    m = BONUS_WORDS.search(s)
    if m and s[:m.start()].strip():
        info["bonus"] = True
        s = s[:m.start()] + " " + s[m.end():]
    # IRON_GIANT_SIGNATURE_EDITION: an edition's name ("25th Anniversary", "Director's") goes with
    # the word EDITION / CUT / VERSION after it (only there: "Ultimate", "Diamond" can be a title's)
    s = EDITION_RE.sub(" ", s)
    # SEASON_TWO, SERIES_THREE: spelled-out numbers after a season word
    s = re.sub(r"\b(SEASON|SERIES)\s+(%s)\b" % "|".join(NUMBER_WORDS),
               lambda m: "%s %d" % (m.group(1), NUMBER_WORDS[m.group(2)]), s)
    # "Series" is the British "season" on a TV disc: one with a disc number, or with the show's
    # name before it (SHERLOCK_SERIES_3). At the start with no disc it's a title (SERIES_7_THE_CONTENDERS).
    has_disc = re.search(r"\b(?:D|DISC|DISK|BD|DVD|DIM)\s*\d", s)
    m = re.search(r"\bSERIES\s*\d", s)
    series_is_title = bool(m and not has_disc and not s[:m.start()].strip())
    pats = [
        (r"\bS(?:EASON)?\s*(\d{1,2})\s*D(?:ISC|ISK)?\s*(\d{1,2})\b", ("season", "disc")),
        (r"\bSEASON\s*(\d{1,2})\b" if series_is_title else r"\b(?:SEASON|SERIES)\s*(\d{1,2})\b",
         ("season",)),                                            # British discs: SERIES_3
        (r"\bSE?\s*(\d{1,2})\b(?=\s|$)", ("season",)),
        # PUSHING_DAISIES_S1_BD01_DIM2 is disc 2: every disc of that set says BD01, DIM counts
        (r"\bDIM\s*(\d{1,2})\b", ("disc",)),
        (r"\b(?:D(?:ISC|ISK|VD)?|BD)\s*(\d{1,2})\b", ("disc",)),     # D1, DISC_1, DVD3, BD01
        (r"\bSIDE\s*([AB12])\b", ("side",)),
    ]
    first_mark = None
    for pat, keys in pats:
        m = re.search(pat, s)
        if m:
            for k, g in zip(keys, m.groups()):
                if info[k] is None:
                    info[k] = g if k == "side" else int(g)
            if keys != ("side",):
                first_mark = m.start() if first_mark is None else min(first_mark, m.start())
            s = s[:m.start()] + " " * (m.end() - m.start()) + s[m.end():]
    # PUSHING_DAISIES_S1_BD01_DIM1: the title comes before the season / disc marks; what
    # follows them is authoring codes
    if first_mark is not None and s[:first_mark].strip() and s[first_mark:].strip():
        s = s[:first_mark]
    m = re.search(r"\b(19[2-9]\d|20[0-4]\d)\b", s)
    if m and s[:m.start()].strip():       # a leading number is part of the title (2001, 1917)
        info["year"] = int(m.group(1))
        s = s.replace(m.group(1), " ")
    run_together = not re.search(r"[\s_.\-:]", raw)
    if run_together:
        # GONE60SECONDS -> GONE 60 SECONDS, SHREK2 -> SHREK 2. Noise words are only
        # meaningful as separate tokens, so don't filter fragments of one word (SE7EN).
        s = re.sub(r"(?<=[A-Z])(?=\d)|(?<=\d)(?=[A-Z])", " ", s)
        words = s.split()
        info["alt_query"] = raw.capitalize() if re.search(r"\d", raw) else None
    else:
        words = s.split()
        # POCAHONTAS_USA_DES, TITLE_UK_SE: after a region code comes release / edition codes
        cut = next((i for i, w in enumerate(words) if i >= 1 and w in REGIONS), None)
        if cut is not None:
            words = words[:cut]
        words = [w for i, w in enumerate(words) if w not in NOISE
                 or (w == "SERIES" and i + 1 < len(words)
                     and (words[i + 1] == "OF" or series_is_title and words[i + 1].isdigit()))]
    # drop a trailing authoring/production code (PRINCE_OF_EGYPT_UPB2) when a real title precedes it
    if len(words) >= 3 and re.fullmatch(r"(?=.*[A-Z])(?=.*\d)[A-Z0-9]{3,6}", words[-1]):
        words = words[:-1]
    # SISTER_ACT2: a number stuck to the last word is a sequel number (Sister Act 2)
    if not run_together and len(words) >= 2:
        m = re.fullmatch(r"([A-Z]{2,})(\d{1,2})", words[-1])
        if m:
            words = words[:-1] + [m.group(1), m.group(2)]
    info["query"] = " ".join(w.capitalize() for w in words)
    # one more try without a short trailing code (..._DES): searched only alongside the full query
    if not run_together and len(words) >= 2 and re.fullmatch(r"[A-Z]{2,3}", words[-1]) \
            and words[-1] not in ROMAN:
        info["short_query"] = " ".join(w.capitalize() for w in words[:-1])
    # Old DVD labels are often cut to 8-11 characters with no separators.
    info["maybe_truncated"] = bool(words) and len(raw) <= 11 and "_" not in raw and " " not in raw
    return info


def mastering_date(fp):
    if not fp.get("newest_mtime"):
        return None
    d = _dt.datetime.fromtimestamp(fp["newest_mtime"], _dt.timezone.utc)
    return d.strftime("%Y-%m") if 1996 <= d.year <= _dt.datetime.now().year else None


def first_frame(src, dest):
    """A video file's first picture saved as a PNG (a DVD's JACKET_P still: an MPEG program stream), or
    None: by OpenCV (it comes with RapidOCR, its own copy of FFmpeg's decoder inside), else an ffmpeg
    you installed."""
    try:
        import cv2
    except ImportError:
        cv2 = None
    if cv2 is not None:
        try:
            cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
            try:
                ok, frame = cap.read()
            finally:
                cap.release()
            if ok and frame is not None:
                done, png = cv2.imencode(".png", frame)     # (encoded, then written: any folder's name)
                if done:
                    with open(dest, "wb") as fh:
                        fh.write(png.tobytes())
                    return dest
        except Exception as exc:
            logger.debug(i18n.log("OpenCV couldn't read {src}: {error}", src=src, error=exc))
    ff = tools.which("ffmpeg")
    if ff:
        subprocess.run([ff, "-loglevel", "error", "-y", "-f", "mpeg", "-i", src, "-frames:v", "1", dest],
                       capture_output=True, timeout=30, **NO_CONSOLE)
        if os.path.exists(dest) and os.path.getsize(dest):
            return dest
    return None


def extract_cover(root, fmt, outdir, bd_meta=None):
    """Save embedded cover art. A DVD's JACKET_P stills are MPEG program streams (first_frame)."""
    os.makedirs(outdir, exist_ok=True)
    if fmt == "DVD":
        jp = find_child(root, "JACKET_P")
        if not jp:
            return None
        cands = sorted(glob.glob(os.path.join(jp, "*.MP2")) + glob.glob(os.path.join(jp, "*.mp2")),
                       key=os.path.getsize, reverse=True)
        if not cands:
            return {"found": None, "image": None, "note": ""}
        out = first_frame(cands[0], os.path.join(outdir, "cover.png"))
        return {"found": cands[0], "image": out, "note": "" if out else "couldn't decode it"}
    thumbs = (bd_meta or {}).get("thumbnails") or []
    thumbs = [t for t in thumbs if os.path.isfile(t)]
    if not thumbs:
        return None
    best = max(thumbs, key=os.path.getsize)
    out = os.path.join(outdir, "cover" + os.path.splitext(best)[1].lower())
    try:                                  # a picture is a nicety: a disc that won't read it, or a
        os.makedirs(outdir, exist_ok=True)  # temp folder gone meanwhile, never fails the scan
        if os.path.exists(out):
            os.chmod(out, stat.S_IWRITE | stat.S_IREAD)
        shutil.copyfile(best, out)
    except OSError as exc:
        logger.warning(i18n.log("cover art: couldn't copy {picture}: {error}", picture=best, error=exc))
        return {"found": best, "image": None, "note": "couldn't read the disc's picture"}
    return {"found": best, "image": out, "note": ""}


def ocr(image):
    """Phrases read off cover art, best first ("3 NINJAS", "KICK BACK"): RapidOCR's, else Windows'
    OCR's (ocr_phrases), else Tesseract's (_tesseract_phrases). RapidOCR reads stylized titles the
    others can't: The Swan Princess's gold script as "the wan princess" (Windows: nothing;
    Tesseract: junk), near enough for a title search."""
    if not image:
        return None
    try:
        from PIL import Image
        from . import menus
        with Image.open(image) as im:
            pic = im.convert("RGB")
        for read, scale in ((menus.rapid_lines, 1), (menus.windows_lines, 2 if pic.width <= 800 else 1)):
            lines = read(pic.resize((pic.width * scale, pic.height * scale), Image.LANCZOS) if scale > 1 else pic)
            phrases = ocr_phrases(lines or [])
            if phrases:
                return phrases
    except Exception:
        pass
    return _tesseract_phrases(image)


def ocr_phrases(lines, least=0.8):
    """A picture's lines of text ([(text, (x0, y0, x1, y1), how sure)]) as phrases, biggest
    lettering first (a title is the biggest words on a cover): lines stacked right under one
    another, overlapping side to side and of a size, are one phrase (The Swan Princess's "the",
    "wan", "princess"); words of a letter or less sure than least left out."""
    lines = [(" ".join(re.findall(r"[A-Za-z0-9&'\-]{2,}|\b[AI]\b|\d", t)), b) for t, b, s in lines if s >= least]
    # (a banner about the packaging, not the film: Spider-Man's "WIDESCREEN SPECIAL EDITION",
    # right over its title, joined to it, the title wasn't found)
    lines = [x for x in lines if x[0] and not packaging(x[0])]
    # words side by side on one line, read apart (an arched title: The Naughty Nineties' "THE",
    # "NAUGHTY", "NINETIES", each a little higher or lower, touching): one line again, left to right
    rows = []
    for text, b in sorted(lines, key=lambda x: x[1][0]):
        h = b[3] - b[1]
        for r in rows:
            rb = r[-1][1]
            low = min(h, rb[3] - rb[1])
            if min(b[3], rb[3]) - max(b[1], rb[1]) >= 0.5 * low and b[0] - rb[2] <= 0.6 * low and \
                    max(h, rb[3] - rb[1]) <= 3 * low:
                r.append((text, b))
                break
        else:
            rows.append([(text, b)])
    lines = [(" ".join(t for t, _ in r), (min(b[0] for _, b in r), min(b[1] for _, b in r),
                                           max(b[2] for _, b in r), max(b[3] for _, b in r))) for r in rows]
    lines.sort(key=lambda x: x[1][1])
    groups = []
    for text, b in lines:
        h = b[3] - b[1]
        for g in groups:
            t2, b2 = g[-1]
            h2 = b2[3] - b2[1]
            low = min(h, h2)
            # (right under it: overlapping by up to 60% of a line, as stylized titles do, The Swan
            # Princess's "the" inside the S of "wan"; or a gap up to 80% of one)
            if -0.6 * low <= b[1] - b2[3] <= 0.8 * low and min(b[2], b2[2]) > max(b[0], b2[0]) and \
                    max(h, h2) <= 4 * low:
                g.append((text, b))
                break
        else:
            groups.append([(text, b)])
    groups.sort(key=lambda g: -max(b[3] - b[1] for _, b in g))
    out = []
    for g in groups:
        ph = " ".join(t for t, _ in g)
        # (only small words: no title to search - Fellowship's thumbnail's logo read as "The")
        if ph.lower() not in (x.lower() for x in out) and set(ph.lower().split()) - LABEL_STOP:
            out.append(ph)
    # and a stacked block's lines of two words or more, each on its own, biggest first: a blurb
    # and a quote stack up, the title in one of their lines (3 Ninjas Kick Back's "3 NINJAS KICK
    # BACK has the right stuff!"); one word alone ("princess") would only find look-alikes
    lines = sorted(((t, b) for g in groups if len(g) > 1 for t, b in g if len(t.split()) >= 2),
                   key=lambda x: -(x[1][3] - x[1][1]))
    for t, _ in lines:
        if t.lower() not in (x.lower() for x in out):
            out.append(t)
    return out[:8]


EDITION_WORDS = {"SIGNATURE", "ANNIVERSARY", "ANNIV", "ULTIMATE", "DIAMOND", "PLATINUM", "GOLD", "DEFINITIVE",
                 "DELUXE", "LIMITED", "COMMEMORATIVE", "REMASTERED", "RESTORED", "DIRECTOR", "DIRECTORS", "EXTENDED",
                 "UNRATED", "UNCUT", "THEATRICAL", "FINAL", "CRITERION", "STEELBOOK", "COLLECTOR", "COLLECTORS",
                 "FAMILY", "HOLIDAY", "MILLENNIUM", "CLASSIC", "CUT", "VERSION", "PACK", "SET", "BONUS", "BRAND"}


def packaging(text):
    """Whether a line read off a cover is about the packaging, not the film: only words a label's
    noise is made of (NOISE: "WIDESCREEN", "DVD") and editions' ("SPECIAL EDITION", "2-DISC
    COLLECTOR'S EDITION", "15TH ANNIVERSARY")."""
    ws = re.findall(r"[A-Z0-9]+", text.upper().replace("'", ""))
    return bool(ws) and all(w in NOISE or w in EDITION_WORDS or re.fullmatch(r"\d+(?:ST|ND|RD|TH|DISC)?", w)
                            or w == "DISC" for w in ws)


def _tesseract_phrases(image):
    """Tesseract's phrases off cover art. A DVD's menu still is small (720x480), so it is
    enlarged in grey first; only confident words count, and a phrase ends at any word tesseract
    wasn't sure of, so logo lettering and fine print drop out."""
    if not image or not tools.which("tesseract"):
        return None
    src = image
    try:
        from PIL import Image, ImageOps
        im = Image.open(image)
        if im.width < 1400:
            k = 3 if im.width <= 800 else 2
            im = im.resize((im.width * k, im.height * k), Image.LANCZOS)
        src = os.path.splitext(image)[0] + "_ocr.png"
        ImageOps.grayscale(im.convert("RGB")).save(src)
    except Exception:
        src = image                      # no Pillow / unreadable: tesseract tries the original
    phrases = []
    for psm in ("11", "3"):
        try:
            tsv = no_mark(subprocess.run([tools.which("tesseract"), src, "stdout", "--psm", psm, "tsv"],
                                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                                         timeout=60, **NO_CONSOLE).stdout)
        except Exception:
            return None
        lines = {}
        for line in tsv.splitlines()[1:]:
            cols = line.split("\t")
            if len(cols) < 12 or not cols[11].strip():
                continue
            try:
                conf = float(cols[10])
            except ValueError:
                continue
            lines.setdefault((cols[2], cols[3], cols[4]), []).append((conf, cols[11].strip()))
        for words in lines.values():
            run = []
            for conf, w in words + [(0, "")]:
                w = w.strip(" .,:;!?\"'()[]\u201c\u201d\u2018\u2019")
                good = conf >= 85 and w and re.fullmatch(r"[A-Za-z0-9&'\-]+", w) and \
                    (w.isdigit() or (len(w) >= 2 and re.search(r"[aeiouyAEIOUY]", w)))
                if good:
                    run.append(w)
                    continue
                if len(run) >= 2:
                    ph = " ".join(run)
                    if ph.lower() not in (x.lower() for x in phrases):
                        phrases.append(ph)
                run = []
    return phrases[:8] or None


# --------------------------------------------------------------------------
# 5a. IMDb (default source): official non-commercial datasets, local index
# --------------------------------------------------------------------------
# IMDb publishes daily TSV dumps for personal, non-commercial use. Each install
# downloads its own copy (nothing is redistributed), then every lookup is local,
# instant and needs no API key. IMDb ids are what Plex uses ({imdb-tt...}).

IMDB_BASE = "https://datasets.imdbws.com/"
IMDB_FILES = ("title.basics.tsv.gz", "title.episode.tsv.gz", "title.ratings.tsv.gz")
IMDB_DB = "imdb_index.sqlite"
IMDB_MAX_AGE_DAYS = 30
IMDB_MOVIE_TYPES = ("movie", "tvMovie", "video")
IMDB_TV_TYPES = ("tvSeries", "tvMiniSeries")
IMDB_SHORT_TYPES = ("short", "tvShort")
IMDB_KEEP_TYPES = IMDB_MOVIE_TYPES + IMDB_TV_TYPES + ("tvSpecial",)
IMDB_SHORT_MIN_RUNTIME = 5      # shorts are indexed for short-film collections; skip clips
IMDB_SHORT_MIN_VOTES = 20       # ... and the obscure ones (there are about a million shorts)
IMDB_INDEX_VERSION = 2          # bump to rebuild existing indexes when the schema changes


def default_imdb_dir():
    return env("IMDB") or os.path.join(data_home(), "imdb")


def norm_title(s):
    s = re.sub(r"[^a-z0-9]", "", (s or "").lower())
    return s[3:] if s.startswith("the") and len(s) > 6 else s


def tt(n):
    return "tt%07d" % n


def imdb_download(imdb_dir, force=False, log=say):
    os.makedirs(imdb_dir, exist_ok=True)
    fresh = True
    for name in IMDB_FILES:
        path = os.path.join(imdb_dir, name)
        age = (_dt.datetime.now().timestamp() - os.path.getmtime(path)) / 86400 if os.path.exists(path) else None
        if age is not None and age < IMDB_MAX_AGE_DAYS and not force:
            continue
        fresh = False
        log(Said("downloading IMDb dataset {name} ...", name=name))
        req = urllib.request.Request(IMDB_BASE + name, headers={"User-Agent": USER_AGENT})
        tmp = path + ".part"
        with urllib.request.urlopen(req, timeout=60) as r:
            _stream(r, tmp, "IMDb " + name.split(".")[1])
        os.replace(tmp, path)
    return fresh


def imdb_index_info(imdb_dir):
    """For settings screens: is the IMDb index built, and when."""
    import sqlite3
    path = os.path.join(imdb_dir, IMDB_DB)
    if not os.path.exists(path):
        return None
    try:
        con = sqlite3.connect(path)
        titles = con.execute("SELECT COUNT(*) FROM titles").fetchone()[0]
        version = con.execute("PRAGMA user_version").fetchone()[0]
        con.close()
    except sqlite3.Error:
        return None
    return {"built": _dt.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d"),
            "titles": titles, "current": version >= IMDB_INDEX_VERSION, "path": path}


def update_data(args, which=("discdb", "imdb"), force=False, log=say):
    """Download/refresh the disc data now (first-run screens, Settings > Update now)."""
    done = {}
    if "discdb" in which:
        discdb_index_download(getattr(args, "discdb_dir", None) or default_discdb_dir(), force=force, log=log)
        done["discdb"] = discdb_index_info(getattr(args, "discdb_dir", None) or default_discdb_dir())
    if "imdb" in which:
        con = imdb_open(args.imdb_dir, allow_download=True, force=force, log=log)
        if con is not None:
            con.close()
        done["imdb"] = imdb_index_info(args.imdb_dir)
        # (its credits are part of it, built after it: 1.1 GB each time)
        if force or imdb_credits_stale(args.imdb_dir):
            imdb_credits_build(args.imdb_dir, log=log)
        done["credits"] = imdb_credits_info(args.imdb_dir)
        # (and the MPA certificate numbers the credits witness reads off a film's end card: credits.mpa_build)
        from . import credits
        try:
            credits.mpa_refresh(args.imdb_dir, log=log, force=force)
        except Exception as exc:
            log(Said("couldn't fetch the MPA certificate numbers ({error}): tried again next time", error=exc))
    return done


def _tsv(path):
    import gzip
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")      # tolerate \r\n (a copy saved on Windows)
        for line in fh:
            yield dict(zip(header, line.rstrip("\r\n").split("\t")))


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def imdb_build(imdb_dir, log=say):
    """Build the local SQLite index from the TSV dumps (one-time, a few minutes)."""
    import sqlite3
    db_path = os.path.join(imdb_dir, IMDB_DB)
    tmp = db_path + ".building"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE titles (id INTEGER PRIMARY KEY, type TEXT, title TEXT, year INT, end_year INT,
                             runtime INT, norm TEXT, alt TEXT);
        CREATE TABLE ep_titles (id INTEGER PRIMARY KEY, title TEXT, runtime INT, year INT);
        CREATE TABLE ep_map (id INTEGER PRIMARY KEY, parent INT, season INT, episode INT);
        CREATE TABLE ratings (id INTEGER PRIMARY KEY, votes INT);
    """)
    log(Said("indexing IMDb titles (one-time, takes a few minutes) ..."))
    keep, eps = [], []
    for row in _tsv(os.path.join(imdb_dir, "title.basics.tsv.gz")):
        ttype = row.get("titleType")
        if row.get("isAdult") == "1":
            continue
        n = _int(row["tconst"][2:])
        if ttype == "tvEpisode":
            eps.append((n, row["primaryTitle"], _int(row["runtimeMinutes"]), _int(row["startYear"])))
        elif ttype in IMDB_KEEP_TYPES or (ttype in IMDB_SHORT_TYPES and
                                          (_int(row["runtimeMinutes"]) or 0) >= IMDB_SHORT_MIN_RUNTIME):
            # originalTitle too: "Wallace & Gromit: The Wrong Trousers" is "The Wrong Trousers" originally
            alt = row.get("originalTitle") if row.get("originalTitle") != row["primaryTitle"] else None
            keep.append((n, ttype, row["primaryTitle"], _int(row["startYear"]), _int(row["endYear"]),
                         _int(row["runtimeMinutes"]), norm_title(row["primaryTitle"]), alt))
        if len(keep) >= 50000:
            con.executemany("INSERT INTO titles VALUES (?,?,?,?,?,?,?,?)", keep); keep = []
        if len(eps) >= 50000:
            con.executemany("INSERT INTO ep_titles VALUES (?,?,?,?)", eps); eps = []
    con.executemany("INSERT INTO titles VALUES (?,?,?,?,?,?,?,?)", keep)
    con.executemany("INSERT INTO ep_titles VALUES (?,?,?,?)", eps)
    batch = []
    for row in _tsv(os.path.join(imdb_dir, "title.episode.tsv.gz")):
        batch.append((_int(row["tconst"][2:]), _int(row["parentTconst"][2:]),
                      _int(row["seasonNumber"]), _int(row["episodeNumber"])))
        if len(batch) >= 50000:
            con.executemany("INSERT INTO ep_map VALUES (?,?,?,?)", batch); batch = []
    con.executemany("INSERT INTO ep_map VALUES (?,?,?,?)", batch)
    batch = []
    for row in _tsv(os.path.join(imdb_dir, "title.ratings.tsv.gz")):
        batch.append((_int(row["tconst"][2:]), _int(row["numVotes"])))
        if len(batch) >= 50000:
            con.executemany("INSERT INTO ratings VALUES (?,?)", batch); batch = []
    con.executemany("INSERT INTO ratings VALUES (?,?)", batch)
    con.execute("DELETE FROM titles WHERE type IN (%s) AND COALESCE((SELECT votes FROM ratings r "
                "WHERE r.id = titles.id), 0) < ?" % ",".join("?" * len(IMDB_SHORT_TYPES)),
                (*IMDB_SHORT_TYPES, IMDB_SHORT_MIN_VOTES))
    con.executescript("""
        CREATE TABLE episodes AS
            SELECT m.parent AS parent, m.season AS season, m.episode AS episode, m.id AS id,
                   e.title AS title, e.runtime AS runtime, e.year AS year
            FROM ep_map m JOIN ep_titles e ON e.id = m.id
            WHERE m.parent IN (SELECT id FROM titles);
        DROP TABLE ep_map; DROP TABLE ep_titles;
        CREATE INDEX ix_ep ON episodes(parent, season, episode);
        CREATE INDEX ix_norm ON titles(norm);
    """)
    try:
        con.executescript("""
            CREATE VIRTUAL TABLE titles_fts USING fts5(title, alt, content='titles', content_rowid='id');
            INSERT INTO titles_fts(rowid, title, alt) SELECT id, title, alt FROM titles;
        """)
    except sqlite3.OperationalError:
        log(Said("note: this Python's SQLite lacks FTS5; word search falls back to prefix matching"))
    con.execute("PRAGMA user_version = %d" % IMDB_INDEX_VERSION)
    con.commit()
    con.execute("VACUUM")
    con.close()
    os.replace(tmp, db_path)
    return db_path


def imdb_open(imdb_dir, allow_download=True, force=False, log=say):
    """Return a sqlite connection to the local IMDb index, downloading/building if needed."""
    import sqlite3
    db_path = os.path.join(imdb_dir, IMDB_DB)
    have_files = all(os.path.exists(os.path.join(imdb_dir, f)) for f in IMDB_FILES)
    if allow_download:
        imdb_download(imdb_dir, force=force, log=log)
        have_files = True
    if not os.path.exists(db_path) and not have_files:
        return None
    newest = max((os.path.getmtime(os.path.join(imdb_dir, f)) for f in IMDB_FILES
                  if os.path.exists(os.path.join(imdb_dir, f))), default=0)
    stale = False
    if os.path.exists(db_path):
        c = sqlite3.connect(db_path)
        stale = c.execute("PRAGMA user_version").fetchone()[0] < IMDB_INDEX_VERSION
        c.close()
        if stale and not have_files:
            log(Said("note: IMDb index is from an older version; run once without --offline to rebuild it"))
            stale = False
        elif stale:
            log(Said("IMDb index is from an older version; rebuilding ..."))
    if not os.path.exists(db_path) or stale or (have_files and os.path.getmtime(db_path) < newest):
        imdb_build(imdb_dir, log=log)
    return sqlite3.connect(db_path)


# a word is a word when a title this well known has it (OCR's misreadings mostly aren't)
WORD_VOTES = 100          # words in titles with this many votes count as words (1000 left out "costume", "blooper")
SPELT_ROWS = 500          # the most titles with a word looked through for its spelling (title_words' spelt)


def title_words(con):
    """is_word(w): whether a well-known title has the word, the IMDb index as a dictionary; is_word(w, spelt=True):
    whether one spells it so, letter case and all ("DeLorean", "YouTube", "iPhone"; none spells "TaKes", OCR's misread
    small capital -- of SPELT_ROWS titles with it at most). None without the index (or FTS5): then nothing can be
    checked."""
    if con is None:
        return None
    seen, spelt_seen = {}, {}

    def is_word(w, spelt=False):
        if spelt:
            if w not in spelt_seen:
                rows = con.execute("SELECT t.title FROM titles_fts f JOIN titles t ON t.id = f.rowid JOIN ratings r "
                                   "ON r.id = t.id WHERE titles_fts MATCH ? AND r.votes >= ? LIMIT ?",
                                   ('"%s"' % w.lower().replace('"', ''), WORD_VOTES, SPELT_ROWS)).fetchall()
                so = re.compile(r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(w))
                spelt_seen[w] = any(so.search(t or "") for (t,) in rows)
            return spelt_seen[w]
        w = w.lower()
        if w not in seen:
            seen[w] = con.execute("SELECT 1 FROM titles_fts f JOIN ratings r ON r.id = f.rowid "
                                  "WHERE titles_fts MATCH ? AND r.votes >= ? LIMIT 1",
                                  ('"%s"' % w.replace('"', ''), WORD_VOTES)).fetchone() is not None
        return seen[w]
    try:
        is_word("the")
    except Exception:
        return None
    return is_word


def word_checker(imdb_dir):
    """title_words for any thread (a stakeout reads its buttons several at once): its own
    read-only connection to the IMDb index, one lookup at a time. None without the index."""
    import sqlite3
    import threading
    path = os.path.join(imdb_dir, IMDB_DB) if imdb_dir else None
    if not path or not os.path.exists(path):
        return None
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path.replace("\\", "/"), uri=True, check_same_thread=False)
    except sqlite3.Error:
        return None
    lookup, lock = title_words(con), threading.Lock()
    if lookup is None:
        return None

    def is_word(w, spelt=False):
        with lock:
            return lookup(w, spelt=spelt)
    return is_word


# The IMDb credits index (part of the IMDb download, built after its index): who's in the well-known
# titles, and as whom; to search a film by the names in its credits (credits.py: a disc's end and
# opening credits read by OCR), and words for reading menus. title.principals and name.basics (1.1 GB together) are
# read as they download, never kept: only titles with CREDIT_VOTES votes or more, and these jobs
IMDB_CREDITS_DB = "imdb_credits.sqlite"
IMDB_CREDIT_FILES = ("title.principals.tsv.gz", "name.basics.tsv.gz")
IMDB_CREDIT_JOBS = ("actor", "actress", "self", "director", "writer", "composer")
IMDB_CREDITS_VERSION = 1
CREDIT_VOTES = WORD_VOTES


def _remote_tsv(name):
    """An IMDb dataset's rows (lists of fields) as it downloads, decompressed on the way and not
    kept; the header row skipped. Progress through the `progress` hook."""
    import gzip
    import io
    req = urllib.request.Request(IMDB_BASE + name, headers={"User-Agent": USER_AGENT})
    resp = urllib.request.urlopen(req, timeout=60)
    total, seen = _int(resp.headers.get("Content-Length")), [0]
    label = "IMDb " + name.split(".")[1]

    class Counted(io.RawIOBase):
        def readable(self):
            return True

        def readinto(self, b):
            data = resp.read(len(b))
            b[:len(data)] = data
            seen[0] += len(data)
            if progress:
                progress(label, seen[0], total)
            return len(data)
    try:
        with io.TextIOWrapper(gzip.GzipFile(fileobj=io.BufferedReader(Counted(), 1 << 20)),
                              encoding="utf-8", newline="") as fh:
            fh.readline()
            for line in fh:
                yield line.rstrip("\r\n").split("\t")
    finally:
        resp.close()


def imdb_credits_build(imdb_dir, log=say):
    """Build the IMDb credits index (IMDB_CREDITS_DB) from title.principals and name.basics, read
    as they download: the people of the titles the IMDb index has CREDIT_VOTES votes for, with
    full-text search on their names and the characters they play. Needs the IMDb index."""
    import sqlite3
    idx = imdb_open(imdb_dir, allow_download=False, log=log)
    if idx is None:
        raise RuntimeError("the IMDb index is needed first")
    keep = {r[0] for r in idx.execute("SELECT t.id FROM titles t JOIN ratings r ON r.id = t.id "
                                      "WHERE r.votes >= ?", (CREDIT_VOTES,))}
    idx.close()
    path = os.path.join(imdb_dir, IMDB_CREDITS_DB)
    tmp = path + ".building"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE credits (title INT, person INT, job TEXT, characters TEXT);
        CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT);
    """)
    log(Said("reading IMDb credits for {count} titles (title.principals: about 790 MB, not kept) ...",
             count="{:,}".format(len(keep))))
    people, batch = set(), []
    for f in _remote_tsv(IMDB_CREDIT_FILES[0]):
        # tconst, ordering, nconst, category, job, characters (a JSON list, or \N)
        if len(f) < 6 or f[3] not in IMDB_CREDIT_JOBS:
            continue
        t = _int(f[0][2:])
        if t not in keep:
            continue
        p = _int(f[2][2:])
        try:
            chars = " / ".join(json.loads(f[5])) if f[5] != "\\N" else None
        except ValueError:
            chars = None
        batch.append((t, p, f[3], chars or None))
        people.add(p)
        if len(batch) >= 100000:
            con.executemany("INSERT INTO credits VALUES (?,?,?,?)", batch)
            batch = []
    con.executemany("INSERT INTO credits VALUES (?,?,?,?)", batch)
    log(Said("reading IMDb names for {count} people (name.basics: about 310 MB, not kept) ...",
             count="{:,}".format(len(people))))
    batch = []
    for f in _remote_tsv(IMDB_CREDIT_FILES[1]):
        p = _int(f[0][2:]) if f and len(f) > 1 else None
        if p in people:
            batch.append((p, f[1]))
            if len(batch) >= 100000:
                con.executemany("INSERT OR IGNORE INTO people VALUES (?,?)", batch)
                batch = []
    con.executemany("INSERT OR IGNORE INTO people VALUES (?,?)", batch)
    log(Said("indexing IMDb credits ..."))
    con.executescript("""
        CREATE INDEX ix_credits_title ON credits(title);
        CREATE INDEX ix_credits_person ON credits(person);
        CREATE VIRTUAL TABLE people_fts USING fts5(name, content='people', content_rowid='id');
        INSERT INTO people_fts(people_fts) VALUES('rebuild');
        CREATE VIRTUAL TABLE characters_fts USING fts5(characters, content='credits', content_rowid='rowid');
        INSERT INTO characters_fts(characters_fts) VALUES('rebuild');
    """)
    con.execute("PRAGMA user_version = %d" % IMDB_CREDITS_VERSION)
    con.commit()
    con.close()
    os.replace(tmp, path)
    return imdb_credits_info(imdb_dir)


def imdb_credits_open(imdb_dir):
    """The IMDb credits index (imdb_credits_build), or None when it isn't built."""
    import sqlite3
    path = os.path.join(imdb_dir, IMDB_CREDITS_DB)
    return sqlite3.connect(path) if os.path.exists(path) else None


def imdb_credits_stale(imdb_dir):
    """Whether the IMDb credits index wants building: there's none, or the IMDb index is newer."""
    info, index = imdb_credits_info(imdb_dir), imdb_index_info(imdb_dir)
    return not info or not info["current"] or bool(index and index["built"] > info["built"])


def imdb_credits_info(imdb_dir):
    """For settings screens: is the IMDb credits index built, when, and how big."""
    import sqlite3
    path = os.path.join(imdb_dir, IMDB_CREDITS_DB)
    if not os.path.exists(path):
        return None
    try:
        con = sqlite3.connect(path)
        people = con.execute("SELECT COUNT(*) FROM people").fetchone()[0]
        version = con.execute("PRAGMA user_version").fetchone()[0]
        con.close()
    except sqlite3.Error:
        return None
    return {"built": _dt.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d"), "people": people,
            "current": version >= IMDB_CREDITS_VERSION, "path": path, "mb": os.path.getsize(path) // 2 ** 20}


# an ad's reading matched to a well-known film (the user's trial, 2026-11-19: 31 of 53 readings right, none wrong)
PROMO_ACCEPT = 0.75     # how close the reading's letters must be to the title's
PROMO_MARGIN = 0.08     # and how far ahead of the next name
PROMO_YEARS = 3         # a film this near the disc's year scores a little more (PROMO_NEAR)
PROMO_NEAR = 0.05
PROMO_NUMBER = 0.10     # a sequel's number only one of them has: a little less
PROMO_VOTES = 1000
PROMO_ONE_WORD = 0.82   # a reading of one word, how close it must be alone, before PROMO_NEAR ("NPLAINSIGHT": not InSight)
# words an ad's logo carries that aren't its film's name
PROMO_MARKETING = {"disney", "disneys", "pixar", "dreamworks", "sony", "warner", "special", "edition", "platinum",
                   "diamond", "anniversary", "collectors", "collector", "dvd", "blu", "ray", "bluray", "hd", "sneak",
                   "peek", "peeks", "preview", "previews", "trailer", "trailers", "coming", "soon", "now", "available",
                   "only", "theaters", "acr", "tm"}
_PROMO_STOP = {"the", "a", "an", "of", "and", "in", "on", "to"}
_title_vocab = {}


def title_vocabulary(con):
    """The words well-known titles have, each with how many titles have it ({word: titles}, 3 or more), and the same
    by length: the IMDb index's own word list (fts5vocab). Kept for the session, by the index's file. ({}, {})
    without FTS5's vocabulary table."""
    try:
        path = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), "") or str(id(con))
    except Exception:
        return {}, {}
    if path not in _title_vocab:
        vocab = {}
        try:
            con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.title_vocab USING fts5vocab(main, 'titles_fts', 'row')")
            for term, docs in con.execute("SELECT term, doc FROM temp.title_vocab WHERE doc >= 3"):
                if term.isalpha():
                    vocab[term] = docs
        except Exception:
            vocab = {}
        by_len = {}
        for term in vocab:
            by_len.setdefault(len(term), []).append(term)
        _title_vocab[path] = (vocab, by_len)
    return _title_vocab[path]


def _near_title_word(w, vocab, by_len):
    """The word titles have nearest w, a letter or two off (the most common of the nearest; its first letter
    shared, or one lost or gained there), else w."""
    import difflib
    if w in vocab:
        return w
    near = []
    least = 0.8 if len(w) <= 4 else 0.75
    for n in (len(w) - 1, len(w), len(w) + 1, len(w) + 2):
        for t in by_len.get(n, ()):
            if t[0] != w[0] and t[1:2] != w[:1] and t[:1] != w[1:2]:
                continue
            m = difflib.SequenceMatcher(None, w, t)
            if m.real_quick_ratio() >= least and m.quick_ratio() >= least:
                r = m.ratio()
                if r >= least:
                    near.append((r, vocab[t], t))
    return max(near)[2] if near else w


def _run_together(w, vocab, by_len):
    """A long word that's two or three title words run together ("litlemermaid": little mermaid), each four
    letters or more and a title word or one near it: the split with the fewest words, then the fewest put right.
    None when it isn't."""
    near = lambda x: x if x in vocab else (lambda got: got if got != x and len(got) >= 4 else None)(
        _near_title_word(x, vocab, by_len))
    best, n = None, len(w)
    for i in range(4, n - 3):
        a = near(w[:i])
        if not a:
            continue
        b = near(w[i:])
        if b:
            best = min(best or ((9,), ""), ((2, (a != w[:i]) + (b != w[i:])), a + " " + b))
        for j in range(i + 4, n - 3):
            b, c = near(w[i:j]), near(w[j:])
            if b and c:
                best = min(best or ((9,), ""), ((3, (a != w[:i]) + (b != w[i:j]) + (c != w[j:])), " ".join((a, b, c))))
    return best[1] if best else None


def _title_word(w, vocab, by_len):
    """A word read off an ad's logo as titles have it: as it is; a trademark sign read as letters cut off
    ("mant", "riderm"); run together with others, split ("litlemermaid"); else the nearest title word."""
    if w in vocab or len(w) < 3 or not w.isalpha():
        return w
    for cut in (1, 2):
        if len(w) - cut >= 3 and w[:-cut] in vocab and w[-cut:] in ("t", "tm", "m", "w"):
            return w[:-cut]
    if len(w) >= 8:
        split = _run_together(w, vocab, by_len)
        if split:
            return split
    return _near_title_word(w, vocab, by_len)


def _split_rare(w, vocab):
    """A word titles have, but far fewer than two common ones it splits into ("tinkerbell": tinker bell)."""
    if w in vocab and len(w) >= 8:
        for i in range(3, len(w) - 2):
            a, b = w[:i], w[i:]
            if vocab.get(a, 0) > 5 * vocab[w] and vocab.get(b, 0) > 5 * vocab[w]:
                return a + " " + b
    return w


DIGIT_LOOKS = {"O": "0", "o": "0", "I": "1", "l": "1"}     # letters OCR reads for digits
NUMBER_READINGS = 8     # the most readings of one word number_readings gives


def number_readings(word, most=NUMBER_READINGS):
    """The ways a word holding a digit may really read, one at a time (the user's, 2026-11-19): each letter OCR reads
    for a digit (DIGIT_LOOKS) in a run of them and digits -- beside a digit, or beside one beside a digit -- taken as
    that digit, fewest taken first, then left to right ("PINOCCHIO7OTH": PINOCCHIO70TH, PINOCCHI07OTH, ...); at most
    `most`. Not the word as it is; nothing for a word with no digit. Its caller says which reading is a number
    (menus.number_slips) or names a title (promo_match)."""
    slots = []
    for m in re.finditer(r"[\dOoIl]+", word or ""):
        if re.search(r"\d", m.group(0)):
            slots += [m.start() + i for i, c in enumerate(m.group(0)) if not c.isdigit()]
    given = 0
    for k in range(1, len(slots) + 1):
        for pick in itertools.combinations(slots, k):
            chars = list(word)
            for i in pick:
                chars[i] = DIGIT_LOOKS[chars[i]]
            yield "".join(chars)
            given += 1
            if given >= most:
                return


def _promo_scored(con, words, year):
    """Well-known titles with any of words, each scored against their letters: [(score, title, votes)], best first,
    one per name (the most voted of a name's several years). Up to a year past the disc's (year)."""
    import difflib
    letters = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
    read = letters(" ".join(words))
    q = " OR ".join('"%s"' % w for w in words if w not in _PROMO_STOP and len(w) >= 3)
    if len(read) < 3 or not q:
        return []
    rows = con.execute("SELECT t.title, t.year, r.votes FROM titles_fts f JOIN titles t ON t.id = f.rowid "
                       "JOIN ratings r ON r.id = t.id WHERE titles_fts MATCH ? AND r.votes >= ? AND t.year <= ? "
                       "AND t.type IN (%s) ORDER BY r.votes DESC LIMIT 300"
                       % ",".join("'%s'" % k for k in IMDB_MOVIE_TYPES + IMDB_TV_TYPES),
                       (q, PROMO_VOTES, (year or 2100) + 1)).fetchall()
    nums = lambda x: {w for w in re.findall(r"[a-z0-9]+", x.lower())
                      if (w.isdigit() and len(w) <= 2) or w in ("ii", "iii", "iv")}
    mine = nums(" ".join(words))
    best = {}
    for title, ty, votes in rows:
        tl = letters(title)
        s = difflib.SequenceMatcher(None, read, tl).ratio()
        if len(read) >= 10 and read in tl:          # (a logo's subtitle line read whole: "Ariel's Beginning")
            s = max(s, 0.85)
        if year and ty and abs(int(ty) - year) <= PROMO_YEARS:
            s += PROMO_NEAR
        if nums(title) != mine:
            s -= PROMO_NUMBER
        s = round(s, 3)
        if tl not in best or (s, votes) > best[tl][::2]:
            best[tl] = (s, title, votes)
    return sorted(best.values(), key=lambda x: (x[0], x[2]), reverse=True)


def promo_match(con, text, year=None):
    """The well-known film an ad's reading names ("Spider-Mantm 2": Spider-Man 2; "Disney ANNAH ONTANA": Hannah
    Montana; "Herbie FULLYOADED": Herbie: Fully Loaded), or None: its logo's words dropped (PROMO_MARKETING), each
    other put right as titles have it (_title_word), the titles with any of them scored by letters (spaces aside),
    the best PROMO_ACCEPT or more and PROMO_MARGIN ahead of the next name. {"title", "score", "plain": whether
    the reading needed no word put right}. Tried too: a rare word read as two common ones ("TinkerBell"), and a
    number's letters read as digits, each way number_readings gives, the fewest first ("3OROCK": 30 Rock)."""
    if con is None or not text:
        return None
    vocab, by_len = title_vocabulary(con)
    if not vocab:
        return None
    raw = [w.replace("'s", "") for w in re.findall(r"[a-z0-9']+", text.lower())]
    raw = [w for w in raw if w and w not in PROMO_MARKETING]
    fixed = " ".join(_title_word(w, vocab, by_len) if w.isalpha() else w for w in raw).split()
    tries = [fixed]
    split = " ".join(_split_rare(w, vocab) for w in fixed).split()
    if split != fixed:
        tries.append(split)
    for i, w in enumerate(raw):
        for reading in number_readings(w):          # (its number split from its letters: "30rock", 30 rock)
            slips = raw[:i] + re.findall(r"\d+|[a-z']+", reading) + raw[i + 1:]
            tries.append(" ".join(_title_word(x, vocab, by_len) if x.isalpha() else x for x in slips).split())
    got = None
    for words in tries:
        scored = _promo_scored(con, words, year)
        if scored and (got is None or scored[0][0] > got[0][0][0]):
            got = (scored, words)
    if not got:
        return None
    scored, words = got
    second = scored[1][0] if len(scored) > 1 else 0
    if scored[0][0] < PROMO_ACCEPT or scored[0][0] - second < PROMO_MARGIN:
        return None
    named = [w for w in words if w not in _PROMO_STOP]
    if len(named) == 1:
        import difflib
        letters = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
        if difflib.SequenceMatcher(None, letters(named[0]), letters(scored[0][1])).ratio() < PROMO_ONE_WORD:
            return None
    return {"title": scored[0][1], "score": scored[0][0], "plain": words == raw}


def title_fix(con, text, year=None, also=()):
    """An ad's reading put right as the film it names (promo_match), its other readings (also: the same ad's
    buttons elsewhere) tried as well, the best match kept: "Ghost Riderm." Ghost Rider; "PACIFIER" The Pacifier.
    A reading already the film's name as read, words added or not ("Annie Special Anniversary Edition", "Hellboy DVD",
    "Christmas With The Kranks"), stays as read; nothing matched, as read. Up to a year past the disc's year (year), a little more for films
    near it. The menus' sneak peeks only: an extra named for its film ("The Making of ...") isn't the film."""
    if con is None or not text:
        return text
    letters = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
    best = None
    for reading in [text] + [a for a in also or () if a and a != text]:
        hit = promo_match(con, reading, year)
        if hit and (best is None or hit["score"] > best[0]["score"]):
            best = (hit, reading)
    if not best:
        return text
    hit, reading = best
    if letters(hit["title"]) == letters(reading) or hit["plain"] and letters(hit["title"]) in letters(reading):
        return reading
    # (and what kind of clip it says it is: Muppets from Space's "Muppets Fromspace Teaser")
    kinds = [w.capitalize() for w in re.findall(r"[a-z]+", reading.lower())
             if w in AD_CLIP_WORDS and w not in hit["title"].lower()]
    return " ".join([hit["title"]] + kinds)


AD_CLIP_WORDS = ("teaser", "trailer", "spot", "featurette", "preview", "clip")
KNOWN_FILM_SIM = 0.85   # a menu's name this close to a well-known film's title is that film


def known_film(con, text):
    """The well-known film (or show) a menu's name is, closely ("Men in Black Ii": Men in Black
    II; "xXx"), or None: its words all in the title, 1000 votes or more, and the whole name near
    it (KNOWN_FILM_SIM). Spider-Man's Trailers page: ads for other films (menus.other_films)."""
    import difflib
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    if con is None or not words:
        return None
    plain = lambda t: " ".join(re.findall(r"[a-z0-9]+", t.lower()))
    try:
        rows = con.execute(
            "SELECT t.title FROM titles_fts f JOIN titles t ON t.id = f.rowid JOIN ratings r ON r.id = t.id "
            "WHERE titles_fts MATCH ? AND r.votes >= 1000 AND t.type IN (%s) ORDER BY r.votes DESC LIMIT 50"
            % ",".join("'%s'" % k for k in IMDB_MOVIE_TYPES + IMDB_TV_TYPES),
            (" ".join('"%s"' % w for w in words),)).fetchall()
    except Exception:
        return None
    best = max(((difflib.SequenceMatcher(None, plain(text), plain(t)).ratio(), t) for (t,) in rows), default=None)
    return best[1] if best and best[0] >= KNOWN_FILM_SIM else None


def _fts_query(q, prefix_last):
    toks = re.findall(r"[a-z0-9]+", q.lower())
    toks = [t for t in toks if t not in ("the", "a", "an", "of", "and", "in")] or toks
    if not toks:
        return None
    parts = ['"%s"' % t for t in toks]
    if prefix_last:
        parts[-1] += "*"
    return " AND ".join(parts)


def imdb_search(con, query, truncated, types, limit=40, loose=False):
    """Candidate rows: exact normalized title, prefix (truncated labels), and word match. loose
    (a phrase read off cover art): also well-known titles with any of its words, since OCR of a
    stylized title can miss a letter that word match needs ("the wan princess": The Swan
    Princess); how near the whole title is (name_score) ranks them after."""
    n = norm_title(query)
    qmarks = ",".join("?" * len(types))
    base = ("SELECT t.id, t.type, t.title, t.year, t.end_year, t.runtime, COALESCE(r.votes,0) "
            "FROM titles t LEFT JOIN ratings r ON r.id = t.id WHERE t.type IN (%s) " % qmarks)
    rows = {}
    if n:
        for r in con.execute(base + "AND t.norm = ? ORDER BY 7 DESC LIMIT ?", (*types, n, limit)):
            rows[r[0]] = r
        if truncated or len(n) >= 6:
            for r in con.execute(base + "AND t.norm >= ? AND t.norm < ? ORDER BY 7 DESC LIMIT ?",
                                 (*types, n, n + "{", limit)):
                rows.setdefault(r[0], r)
    fq = _fts_query(query, prefix_last=True)
    if fq:
        try:
            sql = ("SELECT t.id, t.type, t.title, t.year, t.end_year, t.runtime, COALESCE(r.votes,0) "
                   "FROM titles_fts f JOIN titles t ON t.id = f.rowid LEFT JOIN ratings r ON r.id = t.id "
                   "WHERE titles_fts MATCH ? AND t.type IN (%s) ORDER BY 7 DESC LIMIT ?" % qmarks)
            for r in con.execute(sql, (fq, *types, limit)):
                rows.setdefault(r[0], r)
        except Exception:
            pass   # no FTS5 in this SQLite build
    # (not "the", "and"...: in thousands of titles, the best known of them crowd out the one wanted)
    words = [w for w in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(w) >= 3 and w not in LOOSE_SKIP]
    if loose and words:
        try:
            sql = ("SELECT t.id, t.type, t.title, t.year, t.end_year, t.runtime, COALESCE(r.votes,0) "
                   "FROM titles_fts f JOIN titles t ON t.id = f.rowid JOIN ratings r ON r.id = t.id "
                   "WHERE titles_fts MATCH ? AND t.type IN (%s) AND r.votes >= ? ORDER BY 7 DESC LIMIT ?" % qmarks)
            for r in con.execute(sql, (" OR ".join('"%s"' % w for w in words), *types, LOOSE_VOTES, LOOSE_ROWS)):
                rows.setdefault(r[0], r)
        except Exception:
            pass
    return list(rows.values())


BONUS_SEP = " - "        # IMDb files a film's bonus material as "<the film's title> - <what it is>"


def bonus_parent(con, row):
    """The film an IMDb row is the bonus material of, as an imdb_search row, or None: a "video" titled "<film> -
    <what it is>" ("The Hobbit: An Unexpected Journey - Extended Edition Scenes", "... - Audio Commentary by the
    Cast"), whose film is in the index as a film, out no later and better known. Never a film of its own: a "video"
    whose title starts with no such film's (a direct-to-video sequel) is itself."""
    (_n, ttype, title, year, _end, _runtime, votes) = row
    if ttype != "video" or BONUS_SEP not in (title or ""):
        return None
    pieces = title.split(BONUS_SEP)
    for k in range(1, len(pieces)):
        found = con.execute(
            "SELECT t.id, t.type, t.title, t.year, t.end_year, t.runtime, COALESCE(r.votes,0) FROM titles t "
            "LEFT JOIN ratings r ON r.id = t.id WHERE t.norm = ? AND t.type IN ('movie', 'tvMovie') "
            "AND t.year <= ? ORDER BY 7 DESC LIMIT 1", (norm_title(BONUS_SEP.join(pieces[:k])), year or 9999)).fetchone()
        if found and found[6] > votes:
            return found
    return None


LOOSE_VOTES = 1000      # a cover phrase's loose search: well-known titles only
LOOSE_ROWS = 400        # (the best known with any of its words; name_score sorts them)
LOOSE_SKIP = {"the", "and", "for", "with", "from", "you", "your", "his", "her", "its", "our", "not", "but",
              "are", "was", "who", "what", "all", "new", "one", "two", "man", "dvd", "disc", "movie", "edition",
              "special", "collector", "widescreen", "fullscreen"}


# what a run-together label word may have skipped between its pieces: any words (labels are cut
# to fit: MENGOATS = The Men Who Stare at Goats); a well-known title having the pieces in that
# order is the check, and runtime and the rest still rank the candidates
RUNON_GAP = r"(?: [a-z0-9]+)*?"


def split_runon(con, query):
    """A label word no title contains, split into words that appear together, in that order, in a well-known
    title; None when nothing needs splitting. Example: HARRYPOTTER3 -> "Harry Potter 3"."""
    def has(phrase, min_votes=0):
        try:
            r = con.execute("SELECT COALESCE(MAX(r.votes), 0) FROM titles_fts f LEFT JOIN ratings r ON r.id = f.rowid "
                            "WHERE titles_fts MATCH ?", ('"%s"' % phrase,)).fetchone()
        except Exception:
            return 0                     # no FTS5 in this SQLite build
        return r[0] if r and r[0] is not None else 0

    spelled = {}

    def has_loosely(words):
        """The words in a known title, in order, with words the label dropped between them or an
        apostrophe it lost (ITSWONDERFULLIFE = It's a Wonderful Life; FATHERBRIDE = Father of
        the Bride; MENGOATS = The Men Who Stare at Goats)."""
        long = [x for x in words if len(x) >= 4] or words
        try:
            rows = con.execute("SELECT t.title, COALESCE(r.votes, 0) FROM titles_fts f JOIN titles t ON t.id = f.rowid "
                               "LEFT JOIN ratings r ON r.id = f.rowid WHERE titles_fts MATCH ? ORDER BY 2 DESC LIMIT 30",
                               (" AND ".join('"%s"' % x for x in long),)).fetchall()
        except Exception:
            return 0
        gap = RUNON_GAP
        # (a piece may carry a possessive "s" in the title: KINGSPEECH = The King's Speech)
        pat = re.compile(r"(?:^| )" + (gap + " ").join(re.escape(w) + "s?" for w in words) + r"(?: |$)")
        for title, votes in rows:
            orig = re.findall(r"[A-Za-z0-9'\u2019]+", title)
            plain = " ".join(re.sub(r"['\u2019]", "", x).lower() for x in orig)
            m = pat.search(plain)
            if m:
                i = plain[:m.start()].count(" ") + (1 if m.group(0).startswith(" ") else 0)
                j = i + len(m.group(0).strip().split(" "))
                spelled[" ".join(words)] = " ".join(orig[i:j])   # as the title writes them
                return votes
        return 0

    def pieces(w, depth=0):
        """Ways to cut w into title words (each a known word), longest pieces first."""
        if depth > 3:
            return []
        out = []
        for i in range(len(w) - 2, 1, -1):
            left, right = w[:i], w[i:]
            if len(right) < 2 or not (has(left) or (left.endswith("s") and has(left[:-1] + " s"))):
                continue
            if has(right):
                out.append([left, right])
            out += [[left] + rest for rest in pieces(right, depth + 1)]
        return out

    words, changed = (query or "").split(), False
    for k, w in enumerate(words):
        lw = w.lower()
        if len(lw) < 7 or not lw.isalpha() or has(lw):
            continue
        best = max(((has(" ".join(p)) or has_loosely(p), p) for p in pieces(lw)), default=(0, None))
        if best[0] >= 1000:              # the words occur together in a title people know
            words[k] = spelled.get(" ".join(best[1])) or " ".join(x.capitalize() for x in best[1])
            changed = True
    return " ".join(words) if changed else None


PICTURE_WORD_MOST = 55   # the best a title found by one word read off a picture, only part of its name, can score


NAMED_LIKE = 0.9         # a title named this like a search (name_score, "The" aside): the search found it


def imdb_types(kind):
    """The IMDb title types a kind of disc is searched among."""
    return (IMDB_TV_TYPES if kind == "tv" else IMDB_MOVIE_TYPES if kind == "movie"
            else IMDB_MOVIE_TYPES + IMDB_SHORT_TYPES + ("tvSpecial",) if kind == "any film" else IMDB_KEEP_TYPES)


def named_like(con, query, truncated, kind):
    """Whether a search finds a title named like it (NAMED_LIKE), a leading "The" left off both: "Iron Giant" finds The
    Iron Giant; "Fellowship Of The Ring Ext" finds nothing so named."""
    bare = lambda s: re.sub(r"^the\s+", "", (s or "").strip().lower())
    return any(name_score(bare(query), bare(r[2]), truncated) >= NAMED_LIKE
               for r in imdb_search(con, query, truncated, imdb_types(kind)))


def imdb_candidates(con, queries, kind, facts):
    """Rank IMDb titles with the same explainable signals as TMDB, plus popularity."""
    import math
    types = imdb_types(kind)
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else None
    best = {}
    queries = list(queries)
    for query, truncated in list(queries):
        split = split_runon(con, query)          # HARRYPOTTER3: words run together
        if split and split.lower() not in (q.lower() for q, _ in queries):
            queries.append((split, truncated))
    covered = {p.lower() for p in facts.get("cover_phrases") or []}     # (read off cover art: searched loosely)
    for query, truncated in queries:
        for row in imdb_search(con, query, truncated, types, loose=(query or "").lower() in covered):
            ns = name_score(query, row[2], truncated)
            if ns < 0.6:
                continue
            # (IMDb's entry for a film's extras names the film: the film is scored in its place, by the name the
            # search found -- Fellowship's "... - Special Extended Edition Scenes" came out over the film itself)
            parent = bonus_parent(con, row)
            (n, ttype, title, year, end_year, runtime, votes) = parent or row
            score = ns * 50
            why = ["name %.0f%%" % (ns * 100)] + (["by IMDb's entry for its extras, \"%s\"" % row[2]] if parent else [])
            if master_year and year:
                if year <= master_year:
                    score += 10
                else:
                    score -= 40
                    why.append("released after the disc was mastered")
            if ttype in IMDB_TV_TYPES:
                target = facts.get("episode_minutes")
                diff = abs(runtime - target) if target and runtime else None
            else:
                diff, target = runtime_target(runtime, facts)
            if target and runtime:
                score += max(0, 30 - diff * 6) if ttype not in IMDB_TV_TYPES else max(0, 20 - diff * 3)
                why.append("runtime %d vs disc %d min" % (runtime, target))
            if facts.get("truth_year") and year:
                # release and premiere years often differ by one (V for Vendetta: 2006 in
                # TheDiscDB, 2005 on IMDb): a year off still mostly counts, more than that not
                off = abs(year - facts["truth_year"])
                score += 40 if off == 0 else 30 if off == 1 else -40
            pop = min(15, 3 * math.log10(votes + 1))
            score += pop
            if votes:
                why.append("%s votes" % format(votes, ","))
            # (one word read off a picture, only part of this title's name: a guess to confirm -- Fellowship's opening
            # read "Middle" of "Middle-earth", and Middle Men came out probable)
            picture_word = (query or "").lower() in covered and len(query.split()) == 1 and ns < 1
            if picture_word:
                score = min(score, PICTURE_WORD_MOST)
                why.append("only one word read off a picture")
            cand = {"kind": "tv" if ttype in IMDB_TV_TYPES else "movie", "imdb_id": tt(n), "_n": n,
                    "name": title, "year": year, "type": ttype, "runtime": runtime, "score": round(score, 1),
                    "why": "; ".join(why), "source": "IMDb", "name_score": ns, "votes": votes,
                    "picture_word": picture_word}
            if n not in best or best[n]["score"] < cand["score"]:
                best[n] = cand
    # Sequel numbers: AN_AMERICAN_TAIL_2 is "An American Tail: Fievel Goes West". Order the
    # franchise by release year and favour the Nth film; runtime and year still have to agree.
    for query, truncated in queries:
        m = re.match(r"^(.*?\S)\s+(\d|II|III|IV|V|VI|VII|VIII|IX)$", (query or "").strip(), re.I)
        if not m or kind == "tv":
            continue
        base, num = m.group(1), m.group(2).upper()
        n = int(num) if num.isdigit() else ROMAN.get(num)
        if not n or n < 2:
            continue
        words = lambda x: re.findall(r"[a-z0-9]+", x.lower().replace("&", "and"))
        bw = words(base)
        pool = imdb_search(con, base, True, IMDB_MOVIE_TYPES, limit=60)
        # A title that carries the number ("Pocahontas 2: Journey to a New World", "Rocky II",
        # "Father of the Bride Part II", "Kill Bill: Vol. 2") beats counting look-alikes by year
        # (several unrelated "Pocahontas" films came out in 1995; counting "Father of the Bride"
        # films makes #2 the 1991 remake of the 1950 film).
        marks = {str(n), {v: k for k, v in ROMAN.items()}.get(n, "").lower()} - {""}

        def carries_number(title):
            rest = words(title)[len(bw):] if words(title)[:len(bw)] == bw else []
            if rest[:1] and rest[0] in SEQUEL_WORDS:
                rest = rest[1:]
            return bool(rest) and rest[0] in marks
        numbered = [r for r in pool if carries_number(r[2])]
        if numbered:
            pick = max(numbered, key=lambda r: r[6])
            why = ["sequel %d by its title, \"%s\"" % (n, pick[2])]
            score = 50 + 25
        else:
            family = [r for r in pool if words(r[2])[:len(bw)] == bw and r[3] and r[6] >= 100]
            # the franchise's own films, not the documentaries and cash-ins that share its name
            # ("Harry Potter: Witchcraft Repackaged", 480 votes, beside films with 500,000+)
            top = max((r[6] for r in family), default=0)
            family = [r for r in family if r[6] >= 0.02 * top]
            family.sort(key=lambda r: (r[3], -r[6]))
            if len(family) < n:
                continue
            pick = family[n - 1]
            why = ["film #%d of %d titled \"%s\u2026\" by release year" % (n, len(family), base)]
            score = 0.85 * 50 + 25
            sure, note = numbered_fit(pick, family, facts.get("feature_minutes"))
            if note:
                why.append(note)
        (fid, ttype, title, year, _, runtime, votes) = pick
        if master_year and year:
            score += 10 if year <= master_year else -40
        target = facts.get("feature_minutes")
        if target and runtime and abs(runtime - target) > max(15, 0.2 * target):
            continue                     # the Nth film by count, but not the film on this disc
        if target and runtime:
            score += max(0, 30 - abs(runtime - target) * 6)
            why.append("runtime %d vs disc %d min" % (runtime, target))
        score += min(15, 3 * math.log10(votes + 1))
        why.append("%s votes" % format(votes, ","))
        if not numbered and not sure:
            score = min(score, 55)       # counted by number only: a guess to confirm
        cand = {"kind": "movie", "imdb_id": tt(fid), "_n": fid, "name": title, "year": year, "type": ttype,
                "score": round(score, 1), "why": "; ".join(why), "source": "IMDb"}
        if fid not in best or best[fid]["score"] < cand["score"]:
            best[fid] = cand
    # A one-word label that names a whole series of films (MUPPET_US): when no title it matches
    # by name runs as long as the disc, the series' best runtime fit is the better guess. Only a
    # guess: two films of the series can run about as long.
    if kind != "tv" and facts.get("feature_minutes"):
        fits = [c for c in best.values() if c["kind"] == "movie" and runtime_target(c.get("runtime"), facts)[0] is not None
                and runtime_target(c["runtime"], facts)[0] <= 5]
        one_word = [q for q, _ in queries if len(re.findall(r"[a-z0-9]+", (q or "").lower())) == 1
                    and len(q.strip()) >= 4]
        for query in ([] if fits else one_word):
            pool = [r for r in imdb_search(con, query, True, IMDB_MOVIE_TYPES, limit=60)
                    if r[5] and r[3] and (not master_year or r[3] <= master_year)]
            top = max((r[6] for r in pool), default=0)
            family = [r for r in pool if r[6] >= max(1000, 0.02 * top)]
            if len(family) < 3:
                continue
            ranked = sorted(family, key=lambda r: runtime_target(r[5], facts)[0])
            diff, target = runtime_target(ranked[0][5], facts)
            if diff > 2:
                continue
            (fid, ttype, title, year, _, runtime, votes) = ranked[0]
            gap = runtime_target(ranked[1][5], facts)[0] - diff
            score = max((c["score"] for c in best.values()), default=0) + (8 if gap >= 3 else 2)
            score = min(score, 59)       # picked by runtime alone: a guess to confirm
            why = ["closest runtime of %d \"%s\" films (%d vs disc %d min)" % (len(family), query, runtime, target),
                   "%s votes" % format(votes, ",")]
            cand = {"kind": "movie", "imdb_id": tt(fid), "_n": fid, "name": title, "year": year, "type": ttype,
                    "runtime": runtime, "score": round(score, 1), "why": "; ".join(why), "source": "IMDb",
                    "name_score": name_score(query, title, True), "votes": votes}
            if fid not in best or best[fid]["score"] < cand["score"]:
                best[fid] = cand
    # Several titles of exactly the same name (a film and an obscure namesake): the far
    # better-known one is almost always meant.
    votes = {n: (con.execute("SELECT votes FROM ratings WHERE id=?", (n,)).fetchone() or [0])[0] for n in best}
    groups = {}
    for n, c in best.items():
        groups.setdefault(re.sub(r"[^a-z0-9]", "", c["name"].lower()), []).append(n)
    for ns in groups.values():
        if len(ns) < 2:
            continue
        ns.sort(key=lambda n: -votes[n])
        if votes[ns[0]] >= 1000 and votes[ns[0]] >= 20 * max(votes[ns[1]], 1):
            c = best[ns[0]]
            c["score"] = round(c["score"] + 10, 1)
            c["why"] += "; far better known than other titles of that name"
            if c.get("picture_word"):        # (still only a word off a picture)
                c["score"] = min(c["score"], PICTURE_WORD_MOST)
    for c in best.values():
        c.pop("picture_word", None)
    out = sorted(best.values(), key=lambda c: -c["score"])[:5]
    return out


ROMAN = {"II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9}
SEQUEL_WORDS = {"part", "chapter", "vol", "volume", "episode", "book"}    # "Part II", "Chapter 2"


def _title_num(t):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", t["id"])]


def collection_name(query):
    """"Wallace And Gromit" -> "Wallace & Gromit Collection" (the plan already says how many films)."""
    name = re.sub(r"\bAnd\b", "&", (query or "").strip())
    return name if re.search(r"\bcollection\b", name, re.I) else "%s Collection" % name


UNSURE_FIT = 3          # minutes: a title's length this near another paired film's as its own: which it is, unknown


def unsure_items(items):
    """A pairing of titles and films by length (items: [{"title_id", "name", "runtime", "disc_minutes"}]): the
    titles whose length fits another of the films about as well as their own (UNSURE_FIT) -- which is which,
    unknown (the user's, 2026-12-01: "probable" is per title). Wallace & Gromit's Wrong Trousers and Close Shave,
    30 minutes each, its titles 32 and 31; In the Navy and Hold That Ghost, 86 each. {title id: [the other films
    it could be]}."""
    out = {}
    for a in items:
        if not a.get("runtime") or a.get("disc_minutes") is None:
            continue
        own = abs(a["disc_minutes"] - a["runtime"])
        could = [b["name"] for b in items if b is not a and b.get("runtime") and b["name"] != a["name"]
                 and abs(a["disc_minutes"] - b["runtime"]) <= own + UNSURE_FIT]
        if could:
            out[a["title_id"]] = could
    return out


def _distinct_names(names):
    """Each film's name less what all of them share in front ("Wallace & Gromit: "): what tells one from another,
    as letters and digits."""
    words = [re.findall(r"[a-z0-9]+", (n or "").lower().replace("&", " and ")) for n in names]
    lead = 0
    while len(words) > 1 and all(len(w) > lead + 1 for w in words) and len({w[lead] for w in words}) == 1:
        lead += 1
    out = []
    for w in words:
        rest = w[lead:]
        if len(rest) > 1 and rest[0] in ("the", "a", "an"):     # ("A Close Shave": "close shave" on its button)
            rest = rest[1:]
        out.append("".join(rest))
    return out


def settle_items(cand, words):
    """A collection's titles paired by length whose films are unknown apart (unsure_items), settled each by its own
    words alone (words: {title id: [phrases]} -- its menu button's, its opening's title, its credits' film), never
    by elimination, the user's: two titles that long may be two cuts of one film, so each is read. A title whose
    words name just one of the films it could be is that film; the others' films moved round to match, a title
    left with no words of its own keeping the film left over as a guess, still unsure. Two titles naming the same
    film: its two cuts, the second a version of the first (cand's "versions"), the film nothing names dropped.
    The titles settled, [title id]; each noted "by" its own words."""
    items = cand.get("items") or []
    unsure = unsure_items(items)
    if not unsure:
        return []
    names = [it["name"] for it in items]
    key = dict(zip(names, _distinct_names(names)))
    byid = {it["title_id"]: it for it in items}
    keep = ("title_id", "disc_minutes")
    film = {it["name"]: {k: v for k, v in it.items() if k not in keep} for it in items}
    order = lambda tids: sorted(tids, key=lambda x: _title_num({"id": x}))
    named = {}                                   # {title id: the film its own words name}
    for tid in order(unsure):
        said = " ".join(re.sub(r"[^a-z0-9]", "", (w or "").lower().replace("&", "and")) for w in words.get(tid) or [])
        options = [byid[tid]["name"]] + unsure[tid]
        hits = [n for n in options if said and key.get(n) and key[n] in said]
        if len(hits) == 1:
            named[tid] = hits[0]
    if not named:
        return []
    first = {}                                   # {film: the first title naming it}
    for tid in order(named):
        first.setdefault(named[tid], tid)
    cuts = [tid for tid in order(named) if first[named[tid]] != tid]
    for tid in cuts:                             # (a second cut of a film another title is: a version of it)
        cand.setdefault("versions", []).append({"title_id": tid, "same_as": first[named[tid]],
                                                "why": "names the same film as %s: another cut of it" % first[named[tid]]})
        items.remove(byid[tid])
    taken = set(first)
    # (the films no title's words claim, for the titles none of whose words did: as before, in their order)
    kept = {it["name"] for it in items if it["title_id"] not in first.values() and it["name"] not in taken}
    spare = [n for n in names if n not in taken and n not in kept]
    for it in items:
        tid = it["title_id"]
        if tid in first.values():
            it.update(film[named[tid]], by="its own words")
        elif it["name"] in taken:                # (its film named by another title: the film left over, a guess)
            if spare:
                it.update(film[spare.pop(0)])
    if spare:                                    # (a film nothing on the disc is left showing: not on it)
        cand["unmatched_films"] = spare
    return order(first.values())


def imdb_collection(con, queries, titles, facts):
    """A disc of separate short films (Wallace & Gromit, Pixar shorts, cartoon collections) looks
    like a TV disc: several 20-35 minute titles. When the label names a franchise with short
    films on IMDb, pair each title with a short: release order follows disc order, runtimes must
    agree. Returns one candidate whose items name every title, or None."""
    words = lambda x: set(re.findall(r"[a-z0-9]+", (x or "").lower().replace("&", " and ")))
    stop = {"the", "a", "an", "of", "and", "in", "collection", "shorts", "short", "films", "adventures"}
    allp = sorted((t for t in titles if t.get("role") in (Role.EPISODE, Role.VERSION)), key=_title_num)
    # a second copy of a film (same length to the second) must not use up a film of its own
    pieces, twins = [], []
    for t in allp:
        twin = next((p for p in pieces if abs(p["duration"] - t["duration"]) <= 1.5), None)
        (twins.append((t, twin)) if twin else pieces.append(t))
    if len(pieces) < 2:
        return None
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else None
    best = None
    for query, _ in queries:
        need = words(query) - stop
        if not need:
            continue
        rows = {}
        for r in imdb_search(con, " ".join(sorted(need, key=query.lower().find)), False,
                             IMDB_SHORT_TYPES + IMDB_MOVIE_TYPES, limit=200):
            (n, ttype, title, year, _, runtime, votes) = r
            alt = con.execute("SELECT alt FROM titles WHERE id=?", (n,)).fetchone()[0]
            if (ttype in IMDB_SHORT_TYPES or (runtime or 99) <= 45) and runtime and year \
                    and need <= (words(title) | words(alt)) and votes >= IMDB_SHORT_MIN_VOTES \
                    and (not master_year or year <= master_year + 1):
                # (+1: a short made for the set premieres on its own disc, which is mastered months
                # before release: Kung Fu Panda: Secrets of the Scroll, 2016, on a disc from Oct 2015)
                rows[n] = r
        shorts = sorted(rows.values(), key=lambda r: (r[3], -r[6]))
        if len(shorts) < 2:
            continue
        fits = lambda t, r: abs(t["duration"] / 60 - r[5]) <= max(3, 0.15 * r[5])
        # longest order-preserving pairing (disc order vs release order), closest runtimes on ties
        def pairing(order):
            P, S = len(pieces), len(order)
            dp = [[(0, 0.0)] * (S + 1) for _ in range(P + 1)]
            for i in range(P - 1, -1, -1):
                for j in range(S - 1, -1, -1):
                    opts = [dp[i + 1][j], dp[i][j + 1]]
                    if fits(pieces[i], order[j]):
                        m, d = dp[i + 1][j + 1]
                        opts.append((m + 1, d - abs(pieces[i]["duration"] / 60 - order[j][5])))
                    dp[i][j] = max(opts)
            i = j = 0
            out = []
            while i < P and j < S:
                if fits(pieces[i], order[j]) and dp[i][j] == (dp[i + 1][j + 1][0] + 1, dp[i + 1][j + 1][1]
                                                              - abs(pieces[i]["duration"] / 60 - order[j][5])):
                    out.append((pieces[i], order[j])); i += 1; j += 1
                elif dp[i][j] == dp[i + 1][j]:
                    i += 1
                else:
                    j += 1
            return out, -dp[0][0][1]
        # Discs usually run oldest first; some run newest first (the Kung Fu Panda Secrets disc:
        # Secrets of the Scroll, then the Masters, then the Furious Five). The runtimes decide,
        # and newest first has to fit clearly better (a minute in all) to win.
        pairs, off = pairing(shorts)
        rev, rev_off = pairing(shorts[::-1])
        newest_first = (len(rev), -rev_off) > (len(pairs), -off) and (len(rev) > len(pairs) or rev_off <= off - 1)
        if newest_first:
            pairs = rev
        if len(pairs) < 2 or (best and len(pairs) <= len(best["items"])):
            continue
        matched = {t["id"] for t, _ in pairs}
        items = [{"title_id": t["id"], "imdb_id": tt(r[0]), "name": r[2], "year": r[3], "runtime": r[5],
                  "disc_minutes": round(t["duration"] / 60, 1)} for t, r in pairs]
        versions = [{"title_id": t["id"], "same_as": tw["id"]} for t, tw in twins if tw["id"] in matched]
        unmatched = [t["id"] for t in pieces if t["id"] not in matched] + \
                    [t["id"] for t, tw in twins if tw["id"] not in matched]
        same_rt = len({it["runtime"] for it in items}) < len(items)
        why = ["%d of %d episode-length titles pair with \"%s\" short films in %s" %
               (len(pairs), len(allp), query, "reverse release order (newest first; the runtimes fit that)"
                if newest_first else "release order")]
        if same_rt:
            why.append("some films share a runtime, so their order is assumed from the disc")
        if versions:
            why.append("%s: same length as another title (second version?)" %
                       ", ".join(v["title_id"] for v in versions))
        score = 60 + 10 * len(pairs) - 10 * len(unmatched)
        best = {"kind": "collection", "imdb_id": None, "name": collection_name(query),
                "year": min(it["year"] for it in items), "type": "collection", "score": round(score, 1),
                "why": "; ".join(why), "source": "IMDb", "items": items, "versions": versions,
                "unmatched": unmatched, "shorts": True, "by_length": True}
    return best


def _initials(title):
    w = re.findall(r"[A-Za-z0-9']+", title or "")
    if w and w[0].lower() in ("the", "a", "an"):
        w = w[1:]
    return "".join(x[0].upper() for x in w)


def _one_word(title):
    """A one-word title (leading article dropped) in upper case, else '' (for TZN = TarZaN)."""
    t = re.sub(r"^(the|a|an)\s+", "", (title or "").strip(), flags=re.I)
    return t.upper() if re.fullmatch(r"[A-Za-z]+", t) else ""


def _first_word(title):
    """A title's first word (leading article dropped), letters only, in upper case."""
    w = re.findall(r"[A-Za-z']+", re.sub(r"^(the|a|an)\s+", "", (title or "").strip(), flags=re.I))
    return w[0].replace("'", "").upper() if w else ""


def numbered_fit(pick, family, minutes, words=()):
    """Whether a franchise's Nth film is confirmed by the disc, not only by its number. The films
    of a series often run alike (Harry Potter: 140-161 min), so a loose runtime match proves
    little: the film must be within 5 minutes, or the series' closest runtime, or carry the
    label's other words (HP5_PHOENIX). Otherwise it is a guess to check (a number on a label
    can mean the disc, or a Part 2)."""
    title_words = set(re.findall(r"[a-z0-9]+", pick[2].lower()))
    if words and all(w in title_words for w in words):
        return True, "the label's \"%s\" is in the title" % " ".join(words)
    runtime = pick[5] if len(pick) > 6 else pick[4]
    if not minutes or not runtime:
        return False, "no runtime to confirm it by"
    rt = lambda r: (r[5] if len(r) > 6 else r[4]) or 0
    closest = min((r for r in family if rt(r)), key=lambda r: abs(rt(r) - minutes), default=None)
    if abs(runtime - minutes) <= 5 or (closest is not None and closest[0] == pick[0]):
        return True, None
    return False, "runtime doesn't single it out among the series"


LABEL_STOP = {"the", "a", "an", "of", "and", "on", "in", "to", "at", "for", "with", "s"}


def label_double_feature(con, query, titles, facts):
    """LITTLE_DRUMMER_CRICKET_HEARTH: two films squeezed into one label (The Little Drummer Boy,
    Cricket on the Hearth). Well-known films that each explain part of the label's words, each
    pairing with its own title on the disc by runtime (TV listings count ad breaks: up to 25%
    over), make a double feature (or more). Returns a collection candidate, or None."""
    import itertools
    words = [w for w in re.findall(r"[a-z0-9]+", (query or "").lower()) if w not in LABEL_STOP]
    if len(words) < 3 or con is None:
        return None
    sig = lambda t: [w for w in re.findall(r"[a-z0-9]+", t.lower().replace("&", " and ")) if w not in LABEL_STOP]
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else 9999
    types = IMDB_MOVIE_TYPES + IMDB_SHORT_TYPES + ("tvSpecial",)
    found = {}
    for size in (4, 3, 2):
        for i in range(len(words) - size + 1):
            window = words[i:i + size]
            for (n, ttype, title, year, _, runtime, votes) in imdb_search(con, " ".join(window), False, types, limit=20):
                tw = sig(title)
                if not runtime or not year or year > master_year + 1 or votes < 500 or not tw:
                    continue
                inside = [w for w in tw if w in words]
                # most of the film's own words are in the label, and the window is its words
                if len(inside) < 2 or len(inside) / len(tw) < 0.6 or not set(window) <= set(tw):
                    continue
                span = frozenset(k for k, w in enumerate(words) if w in tw)
                if n not in found or found[n][0] < len(span):
                    found[n] = (len(span), span, (n, ttype, title, year, runtime, votes))
    films = sorted(found.values(), key=lambda x: (-x[0], -x[2][5]))
    playable = [t for t in titles if t.get("role") not in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE, Role.PLAY_ALL, Role.DECOY, Role.SEGMENT)
                and t.get("duration", 0) >= 10 * 60]
    fits = lambda t, rt: rt * 0.8 - 3 <= t["duration"] / 60 <= rt * 1.25 + 3 or abs(t["duration"] / 60 - rt) <= 3
    best = None
    for k in (3, 2):
        for combo in itertools.combinations(films[:8], k):
            spans = [f[1] for f in combo]
            if any(a & b for a, b in itertools.combinations(spans, 2)):
                continue                      # each film explains its own words of the label
            if len(frozenset().union(*spans)) < 0.6 * len(words):
                continue                      # together they account for most of the label
            as_film = lambda f: {"imdb_id": f[2][0], "type": f[2][1], "name": f[2][2], "year": f[2][3], "runtime": f[2][4]}
            if tv_extras([({}, as_film(f)) for f in combo]):
                continue                      # (a TV special beside its film: its extra, tv_extras)
            # each film its own disc title, closest runtimes
            for order in itertools.permutations(playable, k):
                if all(fits(t, f[2][4]) for t, f in zip(order, combo)):
                    off = sum(abs(t["duration"] / 60 - f[2][4]) for t, f in zip(order, combo))
                    if not best or (k, -off) > (len(best[0]), -best[2]):
                        best = (combo, order, off)
        if best:
            break
    if not best:
        return None
    combo, order, _ = best
    pairs = sorted(zip(order, combo), key=lambda p: _title_num(p[0]))
    items = [{"title_id": t["id"], "imdb_id": tt(f[2][0]), "name": f[2][2], "year": f[2][3],
              "runtime": f[2][4], "disc_minutes": round(t["duration"] / 60, 1)} for t, f in pairs]
    in_label = sorted(pairs, key=lambda p: min(p[1][1]))         # named in the label's order
    return {"kind": "collection", "imdb_id": None, "name": " & ".join(f[2][2] for _, f in in_label),
            "year": min(i["year"] for i in items), "type": "collection", "score": 90.0,
            "why": "the label names %d films, each as long as its own title on the disc: %s" % (
                len(items), "; ".join("%s = %s (%s, %d vs disc %.0f min)" % (i["title_id"], i["name"], i["year"],
                                                                         i["runtime"], i["disc_minutes"]) for i in items)),
            "source": "label", "items": items, "versions": [], "unmatched": []}


SEVERAL_FILMS_MIN = 40 * 60      # a title this long can be one of a disc's films
SEVERAL_FILMS_FIT = 6            # minutes: a candidate this near a title's length is likely it
SEVERAL_FILMS_NEAR = 15          # score: each film of a double feature is a strong guess, near the top
SEVERAL_FILMS_SHARED = 0.5       # titles sharing this much video are cuts of one film (The Iron Giant)
SEVERAL_FILMS_TOP = 5            # a double feature's films are among this many top guesses
SEVERAL_FILMS_NAME = 0.75        # each named well by what was read (not a better-known film sharing a word)
SEVERAL_FILMS_SURE = 0.85        # named this well, it needn't score near the top


def several_films(titles, cands):
    """Each feature-length title with the candidate film whose running time fits it best (within
    SEVERAL_FILMS_FIT minutes, a film to one title), in title order: the films of a double
    feature (Rush Hour and Rush Hour 2, one disc)."""
    titles = [t for t in titles if t.get("duration", 0) >= SEVERAL_FILMS_MIN
              and t.get("role") in (Role.FEATURE, Role.VERSION, Role.LONGEST, Role.EXTRA)]
    films = [c for c in cands if c.get("kind") == "movie" and c.get("imdb_id") and c.get("runtime")]
    pairs = sorted((abs(c["runtime"] - t["duration"] / 60), i, k) for i, t in enumerate(titles)
                   for k, c in enumerate(films) if abs(c["runtime"] - t["duration"] / 60) <= SEVERAL_FILMS_FIT)
    got, used = {}, set()
    for _, i, k in pairs:
        if i not in got and k not in used:
            used.add(k)
            got[i] = films[k]
    return [(titles[i], c) for i, c in sorted(got.items())]


def films_to_titles(titles, films):
    """The films you say are on a disc, each matched to a title of the disc by length: the
    closest running times first, a title to one film; a film with no running time takes the
    longest title left. Returns (pairs of title and film, films with no title left)."""
    rows = [t for t in titles if t.get("duration", 0) >= 10 * 60
            and t.get("role") in (Role.FEATURE, Role.VERSION, Role.LONGEST, Role.EXTRA, Role.EPISODE)]
    got, used = {}, set()
    for _, k, i in sorted((abs(f["runtime"] - t["duration"] / 60), k, i) for k, f in enumerate(films)
                          if f.get("runtime") for i, t in enumerate(rows)):
        if k not in got and i not in used:
            got[k] = i
            used.add(i)
    left = sorted((i for i in range(len(rows)) if i not in used), key=lambda i: -rows[i]["duration"])
    for k in range(len(films)):
        if k not in got and left:
            got[k] = left.pop(0)
    pairs = sorted(((rows[i], films[k]) for k, i in got.items()), key=lambda p: _title_num(p[0]))
    return pairs, [f for k, f in enumerate(films) if k not in got]


def picture_copy(t):
    """Whether a title is the film's copy in another picture (the scan's version of it: fullscreen,
    widescreen, 4K): its own video but the same film (Anastasia's 4:3 and letterboxed, 94.0
    minutes each, made "Anastasia & Anastasa (1962)"). Not one with other opening titles or
    credits: two films a second apart look like that (Abbott and Costello Go to Mars and Meet Dr.
    Jekyll and Mr. Hyde)."""
    return t.get("role") == Role.VERSION and bool(t.get("edition")) and not str(t["edition"]).startswith("Alternate")


MAIN_CONTENT = (Type.MAIN_MOVIE, Type.EPISODE, Type.SHORT)    # a disc's own content; any other type an extra's


def not_films(labels, per_credits=None):
    """The titles that can't be one of a disc's films (the user's, 2026-12-01: an extra doesn't count as a feature):
    named as something else -- labels, yours, the menus' exact names saved with them (Spider-Man's 40-minute E!
    special "Spider-Mania", a TV movie on IMDb by its length, its menu button an extra's) -- or read with no credits
    at all (per_credits: scan.Scan.credits' answers by title; seen nothing: most likely an extra). A title nothing's
    named still counts: it may be the second film (In the Navy, Hold That Ghost). {title id}."""
    out = {tid for tid, lab in (labels or {}).items() if (lab or {}).get("type") and lab["type"] not in MAIN_CONTENT}
    for tid, a in (per_credits or {}).items():
        seen = (a or {}).get("seen")
        if seen is not None and not seen.get("any") and not (a or {}).get("winner"):
            out.add(tid)
    return out


TV_EXTRA_TYPES = ("tvMovie", "tvSpecial")   # IMDb's kinds of a TV special
TV_EXTRA_YEARS = 1                           # the film's year, to this
TV_EXTRA_MINUTES = 60                        # under about an hour
TV_EXTRA_NEEDS = 1.5                         # the year 1, under an hour 1, the film's name in its own 0.5


def tv_extras(pairs):
    """The TV specials among a disc's films that are most likely a theatrical film's extra (agreed 2026-12-01):
    Spider-Man's 40-minute E! special "Spider-Mania", a tvMovie on IMDb (2002, 41 min), paired by its length as the
    disc's second film. Soft signs that add up, never its kind alone: beside a theatrical film (IMDb's "movie") on
    the disc, of the film's year (TV_EXTRA_YEARS), under TV_EXTRA_MINUTES, the film's name in its own (a little
    weight): TV_EXTRA_NEEDS of them. Disney's two-film sets pair a film with its TV remake (Freaky Friday, 1976 and
    1995; The Love Bug, 1968 and 1997): other years and feature length, so they still pair; and a disc of TV
    specials alone (Rudolph, Frosty) has no theatrical film. pairs: [(title, film)]. {imdb id: (film it's beside,
    [signs])}."""
    words = lambda name: {w for w in re.findall(r"[a-z0-9]+", (name or "").lower()) if w not in LABEL_STOP and len(w) >= 3}
    films = [c for _, c in pairs if c.get("type") == "movie"]
    out = {}
    for t, c in pairs:
        if c.get("type") not in TV_EXTRA_TYPES or c.get("imdb_id") in out:
            continue
        minutes = c.get("runtime") or (t.get("duration") or 0) / 60
        for f in films:
            signs = []
            if c.get("year") and f.get("year") and abs(c["year"] - f["year"]) <= TV_EXTRA_YEARS:
                signs.append(("the film's year", 1.0))
            if 0 < minutes < TV_EXTRA_MINUTES:
                signs.append(("%.0f min" % minutes, 1.0))
            if words(c.get("name")) & words(f.get("name")):
                signs.append(("the film's name in its own", 0.5))
            if sum(w for _, w in signs) >= TV_EXTRA_NEEDS:
                out[c["imdb_id"]] = (f, [s for s, _ in signs])
                break
    return out


def without_tv_extras(pairs):
    """pairs, [(title, film)], without the TV specials that are a film's extra (tv_extras), each logged."""
    extras = tv_extras(pairs)
    for iid, (f, signs) in extras.items():
        c = next(c for _, c in pairs if c.get("imdb_id") == iid)
        logger.info(i18n.log("{name} ({year}), a TV special beside {film}: most likely its extra, not a second film ({signs})",
                             name=c.get("name"), year=c.get("year"), film=f.get("name"), signs=", ".join(signs)))
    return [p for p in pairs if p[1].get("imdb_id") not in extras]


def films_apart(titles):
    """How many feature-length titles of a disc are their own video (not cuts or copies of one
    another, which share most of it; nor its copies in another picture, picture_copy): two or
    more, it may hold several films (Abbott and Costello's One Night in the Tropics and Buck
    Privates, a label naming neither)."""
    return len(apart_titles(titles))


def apart_titles(titles):
    """films_apart's titles: each feature-length title of its own video, the longest first."""
    kept = []
    for t in sorted((t for t in titles if t.get("duration", 0) >= SEVERAL_FILMS_MIN and t.get("segments")
                     and t.get("role") in (Role.FEATURE, Role.VERSION, Role.LONGEST, Role.EXTRA) and not picture_copy(t)),
                    key=lambda t: -t["duration"]):
        if not any(max(shared_video(t, k)[0], shared_video(k, t)[0]) >= SEVERAL_FILMS_SHARED or
                   presentations(t, k) for k in kept):
            kept.append(t)
    return kept


def presentations(a, b):
    """Whether two film-length titles are one film's two presentations: one widescreen (or
    letterboxed), one 4:3, about as long (within 15%): The Muppet Christmas Carol's theatrical
    cut in widescreen, 85.8 min, and its extended cut (the song back in) only in 4:3, 88.9; two
    transfers, no video shared. (No double feature in the library mixes them: Abbott and
    Costello's are 4:3 both, Rush Hour's 16:9 both.)"""
    wide = lambda t: (t.get("video_info") or {}).get("aspect") == "16:9" or (t.get("video_info") or {}).get("letterboxed")
    if not (a.get("video_info") and b.get("video_info")) or bool(wide(a)) == bool(wide(b)):
        return False
    lo, hi = sorted((a.get("duration") or 0, b.get("duration") or 0))
    return lo > 0 and hi <= 1.15 * lo


HEADING_MATCH = 0.6     # a film's name this near its menu's heading (as read) is that film's menu...
HEADING_LEAD = 0.2      # ...and this much nearer it than to any other film


def heading_score(heading, film):
    """How well a menu's heading (as read) names a film: as a name (name_score), or the film's
    name found inside it, letters only, whatever else it says ("BUD ABBOTT COSTELLO IN BUCK
    PRIVATES": Buck Privates, 1.0; "OneNight TROiICS", run together and misread: 0.7)."""
    h, f = re.sub(r"[^a-z0-9]", "", (heading or "").lower()), re.sub(r"[^a-z0-9]", "", (film or "").lower())
    if not h or not f:
        return 0.0
    if len(h) <= len(f):
        inside = difflib.SequenceMatcher(None, h, f).ratio()
    else:
        inside = max(difflib.SequenceMatcher(None, h[i:i + len(f)], f).ratio() for i in range(len(h) - len(f) + 1))
    return max(name_score(heading, film, False), inside)


def films_by_headings(items, headings):
    """Which title each film of a disc is, by the headings of the films' own menus (Detect titles:
    {title id: heading}): The Ghost and Mr. Chicken's menu reads "The Ghost and Chicken", plays
    title 1. {imdb id: title id}, or None unless every film's name clearly matches a heading
    of its own (else the lengths have it)."""
    named = {t: h for t, h in headings.items() if h}
    if len(items) < 2 or len(named) < len(items):
        return None
    # (words in every film's heading are the disc's, its stars': set aside, in the headings and the
    # films' names alike, "BUD ABBOTT LOU COSTELLO IN THE NAVY" isn't Bud Abbott Lou Costello Meet
    # the Killer, Boris Karloff's for sharing their names)
    norm = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())
    shared = set.intersection(*({norm(w) for w in h.split()} for h in named.values())) - \
        {"", "the", "a", "an", "of", "and", "in"}
    own = lambda text: " ".join(w for w in (text or "").split() if norm(w) not in shared)
    fit = lambda h, name: heading_score(own(h), own(name)) if own(h) else 0.0
    out, left = {}, []
    for it in items:
        scores = sorted(((fit(h, it["name"]), t) for t, h in named.items()), reverse=True)
        best, tid = scores[0]
        rival = max([fit(named[tid], o["name"]) for o in items if o is not it] or [0])
        if best < HEADING_MATCH or best - rival < HEADING_LEAD:
            left.append(it)
        elif tid in out.values():
            return None
        else:
            out[it["imdb_id"]] = tid
    # one film whose heading didn't read (Hold That Ghost's: only "BUD ABBOTT LOU COSTELLO"): the
    # one title left is its
    rest = [t for t in named if t not in out.values()]
    if len(left) == 1 and len(rest) == 1 and out:
        out[left[0]["imdb_id"]] = rest[0]
    return out if len(out) == len(items) else None


def double_feature(titles, cands):
    """Two (or more) films on one disc, from the scan's own guesses: feature-length titles of their
    own video (not cuts of one film, which share most of it), each as long as a different strong
    candidate (among the top SEVERAL_FILMS_TOP, scoring near the top, its name matching what was
    read: October Collections' Ghost Town, 60%, far better known than The Reluctant Astronaut, 84%,
    isn't its second film). Films of different names only: two of one name (Who Done It?, 1942
    and 1956; The Little Giant, 1933, and Little Giant, 1946) are one name read twice, as far as
    this can tell. An original and its remake on one disc pair by their own menus (films_by_title,
    with Detect titles), each read apart. None unless that holds for two or more."""
    if not cands or cands[0].get("kind") != "movie":
        return None
    top = cands[0]["score"]
    # (near the top; or, its name read off the disc for sure, further down: Ride 'Em Cowboy, 92%
    # from "Ride'em Cooboy", 17 points under Keep 'Em Flying, IMDb's 82 minutes against the disc's 86)
    strong = [c for c in cands[:SEVERAL_FILMS_TOP] if c.get("name_score", 1) >= SEVERAL_FILMS_NAME and
              (c.get("score", 0) >= max(GUESS_MIN, top - SEVERAL_FILMS_NEAR) or
               (c.get("name_score", 0) >= SEVERAL_FILMS_SURE and c.get("score", 0) >= GUESS_MIN))]
    seen = set()
    named_apart = [c for c in strong if not (_plain_name(c["name"]) in seen or seen.add(_plain_name(c["name"])))]
    pairs = without_tv_extras(several_films([t for t in titles if not picture_copy(t)], named_apart))
    if len(pairs) >= 2 and not any(max(shared_video(a, b)[0], shared_video(b, a)[0]) >= SEVERAL_FILMS_SHARED
                                   for (a, _), (b, _) in itertools.combinations(pairs, 2)):
        return dict(films_on_disc(titles, pairs, "%d films, each as long as its own title on the disc" % len(pairs),
                                  min(95.0, max(c["score"] for _, c in pairs) + 10)), by_length=True)
    return None


def _plain_name(name):
    """A film's name to compare by: letters and digits, a leading article gone (The Little Giant,
    1933, and Little Giant, 1946: one name)."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^\s*(the|a|an)\s+", "", (name or "").lower()))


def films_on_disc(titles, pairs, why, score):
    """A disc of several films as a collection candidate: pairs, [(title, film)], each film's
    title; titles as long as one of them (to the second and a half), its versions."""
    pairs = sorted(pairs, key=lambda p: _title_num(p[0]))
    items = [{"title_id": t["id"], "imdb_id": c["imdb_id"], "name": c["name"], "year": c.get("year"),
              "runtime": c.get("runtime"), "disc_minutes": round(t["duration"] / 60, 1)} for t, c in pairs]
    mine = {t["id"] for t, _ in pairs}
    versions = [{"title_id": t["id"], "same_as": m["id"]} for t in titles if t["id"] not in mine
                and t.get("role") in (Role.FEATURE, Role.VERSION) for m in [next(
                    (m for m, _ in pairs if abs(m["duration"] - t["duration"]) <= 1.5), None)] if m]
    return {"kind": "collection", "imdb_id": None, "name": " & ".join(i["name"] for i in items),
            "year": min(i["year"] or 9999 for i in items), "type": "collection", "score": score,
            "why": "%s: %s" % (why, "; ".join("%s = %s (%s, %s vs disc %.0f min)" % (
                i["title_id"], i["name"], i["year"], i["runtime"] or "?", i["disc_minutes"]) for i in items)),
            "source": "IMDb", "items": items, "versions": versions, "unmatched": []}


TITLE_FILM_FIT = 6       # minutes: a film read off a title's own menu is as long as the title, to this


CAST_BONUS = 20         # score: a film whose cast has the disc's own words (its stars), over one that shares them by name
CAST_LOOKS = 4          # films a title's cast is looked up for, its best (the credits are kept: asked once a film)


LEADS = 2               # the first billed actors of a film: its leads


def lead_words(imdb_dir, imdb_id, n=LEADS):
    """The words of a film's leads' names (its first n billed actors, the IMDb credits index):
    Abbott and Costello Go to Mars's "bud", "abbott", "lou", "costello", which its own name has
    and a menu naming the stars reads (their other film's page: "Bud ABBOTT and COSTELLO COMIN'
    ROUND THE MOUNTAIN"). set() without the credits index."""
    num = _int((imdb_id or "")[2:])
    ic = imdb_credits_open(imdb_dir or default_imdb_dir()) if num else None
    if ic is None:
        return set()
    try:
        names = [r[0] for r in ic.execute(
            "SELECT p.name FROM credits c JOIN people p ON p.id = c.person WHERE c.title=? "
            "AND c.job IN ('actor', 'actress', 'self') ORDER BY c.rowid LIMIT ?", (num, n))]
    finally:
        ic.close()
    return {re.sub(r"[^a-z0-9]", "", w.lower()) for nm in names for w in nm.split()} - {""}


def film_people(args):
    """imdb id -> the words of a film's people's names (film_credits: your case files' copy, else
    the IMDb credits index or TMDB, kept once fetched), for films_by_title. None without a library."""
    lib = getattr(args, "library", None)
    if lib is None:
        return None
    key = getattr(args, "tmdb_key", None) or os.environ.get("TMDB_API_KEY")
    online = not getattr(args, "offline", False)

    def people(imdb_id):
        return {re.sub(r"[^a-z0-9]", "", w.lower()) for row in film_credits(lib, imdb_id, key, args.imdb_dir, online)
                for w in (row[0] or "").split()} - {""}
    return people


def films_by_title(con, titles, title_phrases, facts, cands=(), cast=None, leads=None):
    """A disc of several films whose own menus were read (Detect titles: menus.feature_phrases,
    {title id: phrases}): each title searched for by its own menu's words alone, its own length
    the length to fit (as if each were a disc of its own): the best film named well (as
    double_feature asks) and as long as it. Films of one name can pair this way (an original and
    its remake, each its own menu). A title its own words don't name (Meet the Killer, Boris
    Karloff's page, read in pieces) takes the best of cands, the scan's other guesses, as long as
    it and another film than the rest. cast: imdb id -> the words of its people's names (credits:
    film_credits), to weigh the disc's own words (its stars) by: a film they're in, over one only
    named like it (Abbott and Costello in the Foreign Legion over Caught in the Foreign Legion,
    both 1950 and 80 minutes). leads: imdb id -> its leads' name words (lead_words): a film named
    after its stars is weighed by the rest of its name, its stars' names set aside in the
    readings too (Abbott and Costello Go to Mars isn't Comin' Round the Mountain's "Bud ABBOTT and
    COSTELLO COMIN' ROUND THE MOUNTAIN"). A collection candidate when every title has its own
    film, at least one by its menu; else None."""
    byid = {t["id"]: t for t in titles}
    if leads:                            # (each film's leads asked once)
        known, ask = {}, leads
        leads = lambda iid: known[iid] if iid in known else known.setdefault(iid, ask(iid))
    # the words every film's pages have are the disc's (its stars, "BUD ABBOTT LOU COSTELLO"), not
    # one film's: set aside in the readings searched and in the films' names they're weighed
    # against alike. Searched with them, Hold That Ghost's "BUD ABBOTT LOU COSTELLO HOLD TH" found
    # Bud Abbott and Lou Costello in Hollywood; weighed with them, "IN THE FOREIGN JEGION" took
    # Caught in the Foreign Legion over Abbott and Costello in the Foreign Legion
    norm = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())
    shared = set.intersection(*({norm(w) for p in phs for w in p.split()} for phs in title_phrases.values())) - \
        {"", "the", "a", "an", "of", "and", "in"} if len(title_phrases) >= 2 else set()
    mine = lambda text: " ".join(w for w in (text or "").split() if norm(w) not in shared)
    scrap = lambda p: len(p.split()) == 1 and len(re.sub(r"[^A-Za-z]", "", p)) <= 4
    # (the disc's own words that would be names: two of them in a film's credits, it's theirs)
    stars = {w for w in shared if len(w) >= 3}

    def starring(c):
        if not cast or len(stars) < 2:
            return False
        try:
            people = cast(c["imdb_id"])
        except Exception:
            return False
        return len(stars & people) >= 2
    pairs, missing, sure = [], [], []
    for tid, phrases in sorted(title_phrases.items(), key=lambda x: _natural(x[0])):
        t = byid.get(tid)
        if not t:
            return None
        minutes = t["duration"] / 60
        queries = list(dict.fromkeys(q for q in (mine(p) for p in phrases) if q and not scrap(q)))
        if not queries:              # (all the disc's words: an original and its remake, named alike)
            queries = list(dict.fromkeys(p for p in phrases if p and not scrap(p)))
        # (searched by its own words and its whole readings: a film named after its stars is found
        # by the whole, Bud Abbott and Lou Costello Meet the Invisible Man; weighed by its own words)
        whole = [p for p in dict.fromkeys(phrases) if p and not scrap(p) and p not in queries]
        own = dict(facts, feature_minutes=round(minutes), cover_phrases=queries + whole)
        found = imdb_candidates(con, [(q, False) for q in queries + whole], "movie", own) if queries else []
        little = ("the", "a", "an", "of", "and", "in")

        def fit(c):
            """How well a film's name is a title's own readings: the disc's words, and, known, the
            film's stars' names set aside in both (Abbott and Costello Go to Mars is "Go to Mars",
            nothing like "COMIN' ROUND THE MOUNTAIN"); with the little words and without ("Meet
            the Invisible Man" is "MEET Invisible mAn"; "Lost in Alaska" is "LOSTIN LOST A"), the
            better. Not known, the better of that and its whole name."""
            stars = leads(c["imdb_id"]) if leads else set()
            if not stars:
                return max([name_score(q, mine(c["name"]) or c["name"], False) for q in queries] +
                           [c.get("name_score", 0)])
            off = lambda text, drop: " ".join(w for w in mine(text).split() if norm(w) not in stars | drop)
            return max([name_score(off(q, d) or q, off(c["name"], d) or c["name"], False)
                        for q in queries for d in (set(), set(little))] or [0])
        ranked = sorted(((c["score"] + 50 * (fit(c) - c.get("name_score", 0)), c) for c in found
                         if fit(c) >= SEVERAL_FILMS_NAME and c.get("runtime") and abs(c["runtime"] - minutes) <= TITLE_FILM_FIT),
                        key=lambda x: -x[0])
        ranked = sorted(((sc + (CAST_BONUS if k < CAST_LOOKS and starring(c) else 0), c)
                         for k, (sc, c) in enumerate(ranked)), key=lambda x: -x[0])
        best = ranked[0][1] if ranked else None
        (pairs.append((t, best)) if best else missing.append(t))
        if best:
            sure.append(fit(best) >= SEVERAL_FILMS_SURE)
    if not pairs:
        return None
    for t in missing:                    # (its menu said nothing that names it: the scan's guesses, by length)
        minutes = t["duration"] / 60
        used = {c["imdb_id"] for _, c in pairs}
        names = {_plain_name(c["name"]) for _, c in pairs}
        fill = max((c for c in cands if c.get("kind") == "movie" and c.get("imdb_id") not in used
                    and _plain_name(c.get("name")) not in names and c.get("name_score", 0) >= SEVERAL_FILMS_NAME
                    and c.get("runtime") and abs(c["runtime"] - minutes) <= TITLE_FILM_FIT),
                   key=lambda c: c.get("score", 0), default=None)
        if not fill:
            return None
        pairs.append((t, fill))
    pairs = without_tv_extras(pairs)
    if len(pairs) < 2 or len({c["imdb_id"] for _, c in pairs}) < len(pairs):
        return None
    if missing:
        return films_on_disc(titles, pairs, "films named by their own menus, the rest by length", 95.5)
    df = films_on_disc(titles, pairs, "each film named by its own menu", 96.0)
    df["sure"] = all(sure)             # (each title's own words name its film clearly: probable, as credits would)
    return df


def special_on_disc(con, queries, titles, facts):
    """A disc that looks like TV but holds one TV special / TV movie / short and its extras
    (Rudolph the Red-Nosed Reindeer, 1964: 47 minutes). Searches those kinds of title; the match
    has to be confident, and its runtime has to fit one title on the disc (+-3 min or 10%),
    which becomes the feature and the rest extras. Returns the candidates, or None."""
    playable = [t for t in titles if t.get("role") not in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE, Role.PLAY_ALL, Role.DECOY, Role.SEGMENT)
                and t.get("duration", 0) >= 10 * 60]
    if not playable:
        return None
    # the special needn't be the longest title (Rudolph: 47 minutes, beside a 52-minute one), so
    # each long title in turn: the best confident match whose runtime fits the title it was tried for
    best = None
    for t in sorted(playable, key=lambda t: -t["duration"])[:4]:
        f = {k: v for k, v in facts.items() if k not in ("episode_minutes", "episode_count")}
        f["feature_minutes"] = round(t["duration"] / 60)
        f.pop("feature_cuts", None)
        c = imdb_candidates(con, queries, "any film", f)
        if not is_probable(c) or not c[0].get("runtime") or c[0]["kind"] == "tv":
            continue
        rt = c[0]["runtime"]
        if abs(t["duration"] / 60 - rt) > max(3, 0.1 * rt):
            continue
        if not best or c[0]["score"] > best[1][0]["score"]:
            best = (t, c)
    if not best:
        return None
    main, c = best
    as_short_film(titles, c[0], main)
    return c


def as_short_film(titles, film, main=None):
    """The disc turned out to be one film shorter than a feature -- a TV special, a TV movie, a short (Rudolph the
    Red-Nosed Reindeer, 47 minutes in IMDb, 52 on the disc, beside a 47-minute documentary): the title as long as
    the film its feature, the rest extras. Of the titles about that long (IMDb's runtime is often a broadcast
    length), the one with the full set of soundtracks: Rudolph's special has English 5.1 and 2.0, Spanish and
    French, the featurette English stereo only. main: the title tried for it, if none's that long. False if nothing
    on the disc is."""
    rt = film.get("runtime")
    playable = [t for t in titles if t.get("role") not in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE, Role.PLAY_ALL, Role.DECOY, Role.SEGMENT)
                and t.get("duration", 0) >= 10 * 60]
    if not rt or not playable:
        return False
    near = [t for t in playable if 0.8 * rt <= t["duration"] / 60 <= 1.3 * rt]
    richness = lambda t: (len({a.get("lang") for a in t.get("audio") or []}),
                          max([a.get("channels") or 0 for a in t.get("audio") or []] or [0]),
                          -abs(t["duration"] / 60 - rt))
    main = max(near, key=richness) if near else main
    if main is None:
        return False
    for t in titles:
        if t is main:
            t["role"], t["note"] = Role.FEATURE, "the special: %s (%s, %d min)" % (film["name"], film.get("year"), rt)
            t.pop("episode_index", None)
        elif t.get("role") in (Role.EPISODE, Role.FEATURE, Role.VERSION, Role.PART):
            t["role"], t["note"] = Role.EXTRA, t.get("note") or ""
            t.pop("episode_index", None)
    return True


def _franchise(con, letters):
    """The best-known run of films whose titles start with words of these initials ("Lord of the
    Rings"): (its name, its films oldest first, not look-alikes with a sliver of its votes:
    [(id, type, title, year, runtime, votes)]), or None."""
    k = len(letters)
    groups = {}
    for (fid, ttype, title, year, runtime, votes) in con.execute(
            "SELECT t.id, t.type, t.title, t.year, t.runtime, COALESCE(r.votes, 0) FROM titles t "
            "LEFT JOIN ratings r ON r.id = t.id WHERE t.type IN ('movie', 'video', 'tvMovie') "
            "AND t.year IS NOT NULL AND COALESCE(r.votes, 0) >= 100"):
        w = re.findall(r"[A-Za-z0-9']+", title)
        if w and w[0].lower() in ("the", "a", "an"):
            w = w[1:]
        if len(w) < k or "".join(x[0].upper() for x in w[:k]) != letters:
            continue
        groups.setdefault(" ".join(x.lower() for x in w[:k]), []).append(
            (fid, ttype, title, year, runtime, votes))
    best = None
    for base, rows in groups.items():
        top = max(r[5] for r in rows)
        family = sorted((r for r in rows if r[5] >= 0.02 * top), key=lambda r: (r[3], -r[5]))
        if len(family) < 2 or top < 5000:
            continue                     # a franchise: two or more well-known films
        weight = sum(r[5] for r in family)
        if not best or weight > best[0]:
            best = (weight, base, family)
    return best[1:] if best else None


def imdb_initials_named(con, label, facts):
    """LOTR_FELLOWSHIP_TH_D2: a franchise's initials and a word of the film's title. Both have to
    agree on one film, so a name that merely starts like initials finds nothing (IRON_GIANT)."""
    import math
    m = re.match(r"^([A-Za-z]{2,4})[\s_.\-]+([A-Za-z]{3,})(?:[\s_.\-]+[A-Za-z0-9]+)*$", (label or "").strip())
    if not m:
        return []
    found = _franchise(con, m.group(1).upper())
    if not found:
        return []
    base, family = found
    word = m.group(2).lower()
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else 9999
    films = [r for r in family if word in re.findall(r"[a-z0-9']+", r[2].lower()) and r[3] <= master_year]
    if len(films) != 1:
        return []
    (fid, ttype, title, year, runtime, votes) = films[0]
    why = ["label %s: the %s film with \"%s\" in its title" % (label, " ".join(x.capitalize() for x in base.split()), word),
           "%s votes" % format(votes, ",")]
    return [{"kind": "movie", "imdb_id": tt(fid), "_n": fid, "name": title, "year": year, "type": ttype,
             "runtime": runtime, "score": round(85 + min(15, 3 * math.log10(votes + 1)), 1), "why": "; ".join(why),
             "source": "IMDb", "votes": votes}]


# (a series word, then a short run of letters: "HOBBIT_BOTFA_EE_BONUS", "The Hobbit AUJ: The Appendices Part 7")
SERIES_THEN_INITIALS = re.compile(r"^(?:the[\s_]+)?([A-Za-z]{3,})[\s_:.\-]+([A-Za-z]{2,6})(?![A-Za-z])", re.I)
SERIES_MIN_VOTES = 5000      # a film this well known, at least, to be named by its initials alone
ARTICLES = ("the", "a", "an")


def _initials_after(title, word):
    """The initials of a title's words after word (its first time, a whole word), with and without a leading
    article: "The Hobbit: The Battle of the Five Armies", "hobbit" -> {"TBOTFA", "BOTFA"}; "An Unexpected Journey"
    keeps its "An" too (AUJ). An empty set when the word isn't in it or nothing follows it."""
    words = re.findall(r"[A-Za-z0-9']+", title or "")
    at = next((i for i, w in enumerate(words) if w.lower() == word), None)
    rest = words[at + 1:] if at is not None else []
    if not rest:
        return set()
    forms = {"".join(w[0] for w in rest).upper()}
    if rest[0].lower() in ARTICLES and len(rest) > 1:
        forms.add("".join(w[0] for w in rest[1:]).upper())
    return forms


def imdb_series_initials(con, texts, facts):
    """The Hobbit Appendices: a series word, then the initials of the rest of the film's title ("HOBBIT_BOTFA_EE_BONUS",
    "The Hobbit AUJ: The Appendices Part 7..."). texts: the label and the disc's own names, each read the same way. One
    well-known film (SERIES_MIN_VOTES, out by the disc's mastering) with that word and those initials after it: that
    film, as imdb_initials_named's; [] for none, or several (no guess between them). Needs no running time: a bonus
    disc has none of the film's. The word and the initials both have to agree, so a word followed by any short word
    finds nothing (HOBBIT_PART1: no Hobbit film goes on "P...")."""
    import math
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else 9999
    for text in texts:
        m = SERIES_THEN_INITIALS.match((text or "").strip())
        if not m:
            continue
        word, letters = m.group(1).lower(), m.group(2).upper()
        rows = con.execute(
            "SELECT t.id, t.type, t.title, t.year, t.runtime, COALESCE(r.votes, 0) FROM titles t "
            "LEFT JOIN ratings r ON r.id = t.id WHERE t.type IN ('movie', 'video', 'tvMovie') "
            "AND t.title LIKE ? AND t.year <= ? AND COALESCE(r.votes, 0) >= ?",
            ("%" + word + "%", master_year, SERIES_MIN_VOTES)).fetchall()
        films = [r for r in rows if letters in _initials_after(r[2], word)]
        if len(films) != 1:
            continue
        (fid, ttype, title, year, runtime, votes) = films[0]
        why = "%s: the \"%s\" film whose title goes on %s after it; %s votes" % (
            text, word.capitalize(), letters, format(votes, ","))
        return [{"kind": "movie", "imdb_id": tt(fid), "_n": fid, "name": title, "year": year, "type": ttype,
                 "runtime": runtime, "score": round(85 + min(15, 3 * math.log10(votes + 1)), 1), "why": why,
                 "source": "IMDb", "votes": votes}]
    return []


def imdb_initials_numbered(con, label, facts):
    """HP4, LOTR_2, POTC3, HP5_PHOENIX: a franchise's initials and a film number (and maybe a
    word of its title). The franchise is the best-known run of films whose titles start with words
    of those initials ("Harry Potter..."); its Nth film by release year, counting only the
    franchise's own films (not look-alikes with a fraction of its votes). The disc's runtime has
    to agree, and confirm it (numbered_fit), or it is only a guess."""
    import math
    m = re.match(r"^([A-Za-z]{2,4})[\s_.\-]?(\d{1,2})((?:[\s_.\-]+[A-Za-z]+)*)$", (label or "").strip())
    if not m:
        return []
    letters, n = m.group(1).upper(), int(m.group(2))
    extra = [w for w in re.findall(r"[a-z]+", m.group(3).lower()) if w not in ("the", "a", "an", "of", "and")]
    if n < 1:
        return []
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else 9999
    found = _franchise(con, letters)
    if not found or len(found[1]) < n:
        return []
    base, family = found
    pick = family[n - 1]
    (fid, ttype, title, year, runtime, votes) = pick
    minutes = facts.get("feature_minutes")
    if minutes and runtime and abs(runtime - minutes) > max(15, 0.2 * minutes):
        return []
    if year > master_year:
        return []
    sure, note = numbered_fit(pick, family, minutes, extra)
    score = 50 + 25 + 10 + min(15, 3 * math.log10(votes + 1))
    why = ["label %s: film #%d of %d whose titles start \"%s\" (initials %s) by release year"
           % (label, n, len(family), " ".join(x.capitalize() for x in base.split()), letters)]
    if minutes and runtime:
        score += max(0, 30 - abs(runtime - minutes) * 6)
        why.append("runtime %d vs disc %d min" % (runtime, minutes))
    why.append("%s votes" % format(votes, ","))
    if note:
        why.append(note)
    if not sure:
        score = min(score, 55)           # a guess to confirm, not a probable match
    return [{"kind": "movie", "imdb_id": tt(fid), "_n": fid, "name": title, "year": year, "type": ttype,
             "runtime": runtime, "score": round(score, 1), "why": "; ".join(why), "source": "IMDb",
             "votes": votes}]


# Disney's DVD label code: the film's letters, then "0N" and "N" + a letter + a number (0NNW1,
# 0NNF1), sometimes written with separators (SRC-0N-NW1.1_DES = The SoRCerer's Apprentice).
# The letters before it are the film's (initials, or the consonants of its first word)
DISNEY_CODE = re.compile(r"^([A-Za-z]{2,4})[\s_.\-]*[0O]N[\s_.\-]*N[A-Za-z][\s_.\-]*\d", re.I)


def imdb_initials(con, label, facts):
    """Last resort for code-like labels (BCS0NNW1): studios often start them with the title's
    initials (B C = The Black Cauldron). Sometimes the code skips the first word (NGE0NNW1 =
    The Emperor's New Groove), so initials starting at the second word count too, ranked below
    titles that start with them. Films with the feature's length (+-4 min) released by the
    mastering date, best known first. Only a clear favourite becomes a guess."""
    import math
    named = imdb_initials_named(con, label, facts)            # LOTR_FELLOWSHIP = that Lord of the Rings film
    if named:
        return named
    numbered = imdb_initials_numbered(con, label, facts)      # HP4 = the 4th Harry Potter film
    if numbered:
        return numbered
    raw = re.sub(r"[^A-Za-z0-9]", "", label or "")
    run = re.match(r"[A-Za-z]{2,}", raw)
    minutes = facts.get("feature_minutes")
    if not run or not re.search(r"\d", raw) or not minutes:
        return []
    # only real codes: a short letter run, no word breaks (SISTER_ACT2 is words, not initials);
    # Disney's code is one whatever its separators
    disney = DISNEY_CODE.match((label or "").strip())
    if not disney and (len(run.group(0)) > 4 or re.search(r"[\s_.\-]", label or "")):
        return []
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else 9999
    rows = con.execute(
        "SELECT t.id, t.type, t.title, t.year, t.runtime, COALESCE(r.votes, 0) FROM titles t "
        "LEFT JOIN ratings r ON r.id = t.id WHERE t.type IN ('movie', 'video', 'tvMovie') "
        "AND t.runtime BETWEEN ? AND ? AND t.year <= ? AND COALESCE(r.votes, 0) >= 500",
        (minutes - 4, minutes + 4, master_year)).fetchall()
    letters = run.group(0).upper()

    def scored(hits, want, tier):
        hits.sort(key=lambda r: -r[5])
        out = []
        for i, (n, ttype, title, year, runtime, votes) in enumerate(hits[:5]):
            nxt = hits[i + 1][5] if i + 1 < len(hits) else 0
            clear = i == 0 and votes >= 5000 and votes >= 3 * max(nxt, 1)
            score = (30 + min(15, 3 * math.log10(votes + 1)) + (10 if clear else 0)
                     + 2 * (len(want) - 2) + (6 if tier == 0 else 0))
            where = {0: "starts with the initials", 1: "has, after its first word, the initials",
                     2: "spells out the letters"}[tier]
            why = "label %s: %s %s %s; %d min like the disc; %s votes%s" % (
                label, title, where, " ".join(want), runtime, format(votes, ","),
                " (%.0fx the next)" % (votes / max(nxt, 1)) if clear and nxt else "")
            out.append({"kind": "movie", "imdb_id": tt(n), "_n": n, "name": title, "year": year,
                        "type": ttype, "runtime": runtime, "score": round(score, 1), "why": why,
                        "source": "IMDb"})
        return out

    out = []
    for k in range(len(letters), 1, -1):           # most specific first: BCS, then BC
        want = letters[:k]
        tiers = {0: [], 1: []}                     # 0: title starts with them, 1: from its 2nd word
        for r in rows:
            ini = _initials(r[2])
            if ini.startswith(want):
                tiers[0].append(r)
            elif ini[1:].startswith(want):
                tiers[1].append(r)
        if k == len(letters) >= 3 and not tiers[0] and not tiers[1]:
            # no title has all these initials. One-word titles get shortened to their consonants
            # instead (TZN0NNW1 = TarZaN: the word's first and last letters, some in between).
            # Those compete with the shorter initials below (NG = Emperor's New Groove still
            # beats a little-known film called Nightmare); the better-known film wins.
            # Or just its syllables' first letters, in order, ending anywhere (RKM0NNF1 = RocKetMan).
            skel = re.compile("^" + ".*".join(want) + "$")
            hits = [r for r in rows if _one_word(r[2]) and skel.match(_one_word(r[2]))]
            loose = re.compile("^" + ".*".join(want))
            if not hits:
                hits = [r for r in rows if _one_word(r[2]) and loose.match(_one_word(r[2]))]
                if disney:
                    # Disney's code can spell out a longer title's first word the same way
                    # (SRC-0N-NW1: The SoRCerer's Apprentice); those compete with the loose
                    # one-word fits (SCaRecrow) by how well known they are. A one-word title that
                    # fits exactly still wins outright (TZN is Tarzan, not Tarzan Escapes)
                    hits += [r for r in rows if not _one_word(r[2]) and loose.match(_first_word(r[2]))]
            out += scored(hits, want, 2)
        if tiers[0] or tiers[1]:
            for tier, hits in tiers.items():
                out += scored(hits, want, tier)
            break
    out.sort(key=lambda c: -c["score"])
    return out[:5]


def imdb_season(con, cand, season, disc, n_eps, lengths=None, fmt=None, hints=None, before=None):
    """Episode guess from IMDb's list (aired order). With the disc's episode lengths it is
    placed the same way as TVmaze's (double-length titles, a shorter last disc)."""
    rows = con.execute("SELECT episode, title, id FROM episodes WHERE parent=? AND season=? "
                       "ORDER BY episode", (cand["_n"], season)).fetchall()
    rts = dict(con.execute("SELECT episode, runtime FROM episodes WHERE parent=? AND season=?",
                           (cand["_n"], season)).fetchall())
    rows = [r for r in rows if r[0] is not None]
    # an episode 0 inside a season is an unaired pilot or special (Smallville S1E00), not the
    # first episode on disc 1; keep it only when the disc holds exactly the whole season with it
    if any(r[0] == 0 for r in rows) and not (len(rows) == n_eps and disc in (None, 1)):
        rows = [r for r in rows if r[0] != 0]
    info = {"episodes_in_season": len(rows)}
    if not rows or not n_eps:
        return info
    if lengths and len(lengths) == n_eps and not (len(rows) == n_eps and disc in (None, 1)):
        seq = [{"season": season, "number": e, "name": t, "runtime": rts.get(e)} for e, t, _ in rows]
        g = tvmaze_season_guess({"aired": seq, "dvd": None}, season, disc or 1, lengths, "aired", fmt, hints, before)
        if g:
            g["source"] = "IMDb aired order"
            g["note"] = g["note"].replace("TVmaze aired order, named in aired order", "IMDb aired order")
            return g
    if len(rows) == n_eps and (disc in (None, 1)):
        chosen, info["note"] = rows, "disc holds the complete season (%d episodes)" % n_eps
    elif disc:
        start = (disc - 1) * n_eps
        chosen = rows[start:start + n_eps]
        info["note"] = "assumes %d episodes on every earlier disc; confirm by subtitle matching" % n_eps
    else:
        return info
    info["guess"] = ["S%02dE%02d %s" % (season, e, t) for e, t, _ in chosen]
    info["ids"] = [tt(i) for _, _, i in chosen]
    return info


def credits_settled_type(args):
    """The IMDb type of the title the disc's own credits named clearly (scan.Scan.credits's winner, not a
    close list): "tvMiniSeries", "movie" ... -- or None."""
    win = (getattr(args, "credits_answer", None) or {}).get("winner") or {}
    return win.get("type") if win.get("imdb_id") else None


def show_seasons(imdb_dir, imdb_id):
    """How many seasons IMDb lists for a show (specials, season 0, not counted), or None unknown: 1 a show
    with only one (Merlin 1998, The Cape), its season not worth showing."""
    import sqlite3
    path = os.path.join(imdb_dir or "", IMDB_DB)
    if not str(imdb_id or "").startswith("tt") or not os.path.exists(path):
        return None
    con = sqlite3.connect(path)
    try:
        n = con.execute("SELECT COUNT(DISTINCT season) FROM episodes WHERE parent=? AND season > 0 AND episode > 0",
                        (int(imdb_id[2:]),)).fetchone()[0]
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return n or None


def show_season(con, n, name, rep, disc_no):
    """The season a show's disc holds when its label doesn't say (FIREFLYUS_D1, SHERLOCK DISC 1):
    the show only ever had one (a mini-series, or a show cancelled after one: Merlin 1998, The
    Cape), or only one had aired when the disc was mastered, or another disc of the same set you
    confirmed says which, or a disc number with no season (season 1). n: the show's IMDb number.
    (season, why) or (None, None)."""
    first_year = {r[0]: r[1] for r in con.execute(
        "SELECT season, MIN(year) FROM episodes WHERE parent=? AND episode > 0 "
        "GROUP BY season", (n,)) if r[0]}
    season, why = season_from_dates(first_year, rep.get("mastered"))
    if not why and rep.get("sibling_season") and rep.get("sibling_hint") and \
            name_score(rep["sibling_hint"], name, False) >= 0.9:
        season, why = rep["sibling_season"], "the season of another disc of this set"
    if not why and disc_no and 1 in first_year:
        # HOGANS_HEROES_D1: a disc number but no season. First-season sets
        # often leave the season off (later ones say S2, S3...): assume 1
        season, why = 1, "assumed: the label has a disc number but no season"
    return season, why


def season_from_dates(first_year, mastered):
    """The season a label-less disc must hold, from {season: year its first episode aired}:
    the only season there is, or the only one out by the mastering date. (None, None) if
    that doesn't settle it."""
    if len(first_year) == 1:
        return next(iter(first_year)), "the show has only one season"
    master = int(mastered[:4]) if mastered else None
    out = [sn for sn, y in first_year.items() if master and y and y <= master]
    if len(out) == 1:
        return out[0], "the only season out when the disc was mastered (%s)" % mastered
    return None, None


def film_part(args):
    """Which part of its film a movie disc's feature is, or None: the dialogue's, by where its words fall in the film's
    subtitles (dialogue.part_of) -- as an episode's parts are named. Never from the disc's name: "Part 1" can be the
    film's own (Deathly Hallows), a split disc may say "PT1" or "Part One"."""
    return (getattr(args, "credits_answer", None) or {}).get("part")


# --------------------------------------------------------------------------
# 5a. Artwork: something to look at when confirming a match
# --------------------------------------------------------------------------
# Order: the disc's own art (this exact release), TheDiscDB box art / poster, TMDB poster
# (needs the optional key). IMDb's datasets have no images and its pages may not be scraped.
# Tk shows PNG/GIF only, so pictures are converted (Pillow if installed, else ffmpeg) and
# cached beside the library: a disc seen before shows its picture instantly, offline.

def default_art_dir(db_path=None):
    return os.path.join(os.path.dirname(os.path.abspath(db_path or default_library())), "art")


def image_converter():
    """What can turn a JPEG into something Tk shows: "Pillow", "ffmpeg" or None."""
    try:
        import PIL  # noqa: F401
        return "Pillow"
    except ImportError:
        return "ffmpeg" if tools.which("ffmpeg") else None


def to_png(src, dest, box):
    """Scale an image to fit box=(w, h) and save as PNG. Returns dest, or None if no converter."""
    bw, bh = box
    try:
        from PIL import Image
    except ImportError:
        Image = None
    if Image is not None:
        try:
            with Image.open(src) as im:
                im = im.convert("RGB")
                f = min(bw / im.width, bh / im.height)
                im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.LANCZOS).save(dest, "PNG")
            return dest
        except Exception:
            return None
    ff = tools.which("ffmpeg")
    if ff:
        subprocess.run([ff, "-loglevel", "error", "-y", "-i", src, "-vf", "scale=%d:%d:force_original_aspect_ratio=decrease" % (bw, bh),
                        "-frames:v", "1", dest], capture_output=True, timeout=30, **NO_CONSOLE)
        return dest if os.path.exists(dest) and os.path.getsize(dest) else None
    return None


def _download(url, dest, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    if len(data) < 500 or data[:1] not in (b"\xff", b"\x89", b"G", b"R"):   # jpeg/png/gif/webp
        raise ValueError("not an image")
    with open(dest, "wb") as fh:
        fh.write(data)
    return dest


def _art_entry(art_dir, key, src, source, what, box, credit=None, ref=None):
    """Convert src into the cache as <key>.png (+ sidecar json). None if it can't be shown.
    ref: where the picture is in its source ("TMDb ID #11943"), shown under it. A download made
    for it (<key>_dl.jpg) goes once it's converted: the .png is what's kept."""
    png = os.path.join(art_dir, key + ".png")
    try:
        if not to_png(src, png, box):
            return None
    finally:
        if os.path.basename(src) == key + "_dl.jpg":
            try:
                os.remove(src)
            except OSError:
                pass
    entry = {"image": png, "source": source, "what": what}
    if credit:
        entry["credit"] = credit
    if ref:
        entry["ref"] = ref
    with open(os.path.join(art_dir, key + ".json"), "w", encoding="utf-8") as fh:
        json.dump(entry, fh)
    return entry


# TMDB's terms: nothing of theirs is kept longer than six months. Their posters, the copies
# made from them and their collection lookups (art folder), and their credits (library), go
# once older, and are fetched again when next needed.
TMDB_KEEP_DAYS = 182
_tmdb_swept = set()


def tmdb_art_expire(art_dir, now=None):
    """Remove TMDB's files in art_dir older than TMDB_KEEP_DAYS, with what was made from them:
    downloads (<imdb>_tmdb.jpg/.id/.coll, tmdb_*.jpg, tmdbcoll_*.jpg, a chooser's opt_*.jpg
    from TMDB) and converted pictures whose sidecar names TMDB. Returns how many files went.
    Dates come from the folder's listing, and a sidecar is read only where its picture could go (old, or made
    from a download going): a sweep with nothing old opens no file. (Mulan BD, 2026-12-11: reading all 1,310
    sidecars took 23 s on the first scan after each antivirus update, every file checked again;
    test_a_sweep_with_nothing_old_opens_no_file.)"""
    cutoff = (now if now is not None else time.time()) - TMDB_KEEP_DAYS * 86400
    try:
        with os.scandir(art_dir) as listing:          # (its dates from the listing: no file opened)
            ages = {e.name: e.stat().st_mtime for e in listing if e.is_file()}
    except OSError:
        return 0
    path = lambda n: os.path.join(art_dir, n)
    old = lambda n: n in ages and ages[n] < cutoff
    sidecars = sorted(n[:-5] for n in ages if n.endswith(".json"))     # (converted pictures' stems)
    told = {}

    def from_tmdb(stem):
        """Whether a converted picture's sidecar names TMDB: read once, when asked."""
        if stem not in told:
            try:
                with open(path(stem + ".json"), encoding="utf-8") as fh:
                    side = json.load(fh)
            except (OSError, ValueError):
                side = None
            told[stem] = isinstance(side, dict) and side.get("source") == "TMDB"
        return told[stem]
    gone, dropped = 0, []
    for n in sorted(ages):
        stem, ext = os.path.splitext(n)
        if not old(n):
            continue
        tmdb = (stem.endswith("_tmdb") and ext in (".jpg", ".id", ".coll")) or             (ext == ".jpg" and (stem.startswith(("tmdb_", "tmdbcoll_")) or
                                (stem.startswith("opt_") and any(m.startswith(stem + "_") and from_tmdb(m)
                                                                 for m in sidecars))))
        if not tmdb:
            continue
        try:
            os.remove(path(n))
            gone += 1
        except OSError:
            continue
        dropped.append(stem[:-5] if stem.endswith("_tmdb") else stem)
    for m in sidecars:
        if (old(m + ".json") or any(m.startswith(p + "_") for p in dropped)) and from_tmdb(m):
            for n in (m + ".json", m + ".png"):
                try:
                    os.remove(path(n))
                    gone += 1
                except OSError:
                    pass
    if gone:
        logger.info(i18n.log("TMDB: {gone} cached file(s) over {days} days old removed", gone=gone, days=TMDB_KEEP_DAYS))
    return gone


def _tmdb_sweep(art_dir):
    """tmdb_art_expire, once a run for each art folder."""
    key = os.path.abspath(art_dir)
    if key not in _tmdb_swept:
        _tmdb_swept.add(key)
        tmdb_art_expire(art_dir)


def _art_cached(art_dir, key):
    _tmdb_sweep(art_dir)
    png, side = os.path.join(art_dir, key + ".png"), os.path.join(art_dir, key + ".json")
    if os.path.exists(png) and os.path.exists(side):
        try:
            with open(side, encoding="utf-8") as fh:
                e = json.load(fh)
            e["image"] = png
            return e
        except (OSError, ValueError):
            pass
    return None


def _raw(path):
    return DISCDB_RAW + urllib.parse.quote(path, safe="/")


def poster_from_tmdb(poster_path, key_name, art_dir, box=ART_POSTER, errors=None):
    """A TMDB poster we already have the path of (from a TMDB search result)."""
    name = "%s_%dx%d" % (key_name, box[0], box[1])
    hit = _art_cached(art_dir, name)
    if hit or not poster_path:
        return hit
    try:
        orig = os.path.join(art_dir, key_name + ".jpg")
        if not os.path.exists(orig):
            _download(TMDB_IMG + poster_path, orig)
        m = re.search(r"_(\d+)$", key_name)
        return _art_entry(art_dir, name, orig, "TMDB", "poster", box, credit=TMDB_CREDIT,
                          ref="TMDb ID #%s" % m.group(1) if m else None)
    except Exception as exc:
        if errors is not None:
            errors.append("TMDB poster: %s" % exc)
    return None


FOREIGN_RELEASE = re.compile(
    r"\b(german|germany|deutsch|uk|british|french|france|italian|italy|spanish|spain|japanese|japan|"
    r"korean|korea|australian|australia|nordic|scandinavian|dutch|polish|czech|russian|chinese|"
    r"mexican|brazilian|canadian)\b", re.I)


def foreign_shelf(folder, title, repo=None, index=None):
    """True when TheDiscDB files a film under another title than ours and has only other
    markets' releases of it ("2017 4K UHD - German"): its poster is then likely that market's
    art (Philosopher's Stone, for the American Sorcerer's Stone). Titles that are only phrased
    differently (Se7en / Seven, X2 / X2: X-Men United) are US releases and keep their poster."""
    shelved = re.sub(r"\s*\(\d{4}\)$", "", folder.rsplit("/", 1)[-1])
    if norm_title(shelved) == norm_title(title):
        return False
    if index is not None:
        rels = [r[0] or "" for r in index.execute("SELECT DISTINCT release FROM discs WHERE path LIKE ?",
                                                   (folder + "/%",))]
    elif repo:
        rels = [d.replace("-", " ") for d in os.listdir(os.path.join(repo, "data", folder))
                if os.path.isdir(os.path.join(repo, "data", folder, d))] \
            if os.path.isdir(os.path.join(repo, "data", folder)) else []
    else:
        rels = []
    return bool(rels) and all(FOREIGN_RELEASE.search(r) for r in rels)


def poster_for_imdb(imdb_id, art_dir, repo=None, key=None, online=True, box=ART_POSTER, errors=None, index=None,
                    title=None):
    """A poster for an IMDb id: TheDiscDB's cover.jpg (local clone, or via the index), then TMDB.
    TMDB goes first when TheDiscDB filed the film under another title than ours (title): its
    poster is then likely another market's (a German release's "Philosopher's Stone" for the
    American "Sorcerer's Stone"); TheDiscDB's stays the fallback."""
    if not imdb_id:
        return None
    folder = None
    if repo:
        try:
            folder = discdb_local_index(repo).get("imdb", {}).get(imdb_id)
        except OSError:
            folder = None
    elif index is not None:
        r = index.execute("SELECT folder FROM posters WHERE imdb=?", (imdb_id,)).fetchone()
        folder = r[0] if r else None
    tmdb_first = bool(key and online and folder and title and foreign_shelf(folder, title, repo, index))
    name = "%s_%dx%d%s" % (imdb_id, box[0], box[1], "_t" if tmdb_first else "")
    hit = _art_cached(art_dir, name)
    if hit:
        return hit

    def from_discdb():
        if not folder:
            return None
        ref = "TheDiscDB · %s" % folder.replace("\\", "/").split("/")[-1]
        if repo:
            return _art_entry(art_dir, name, os.path.join(repo, "data", folder, "cover.jpg"), "TheDiscDB", "poster", box,
                              ref=ref)
        if not online:
            return None
        try:
            orig = os.path.join(art_dir, imdb_id + "_discdb.jpg")
            if not os.path.exists(orig):
                _download(_raw(folder + "/cover.jpg"), orig)
            return _art_entry(art_dir, name, orig, "TheDiscDB", "poster", box, ref=ref)
        except Exception as exc:
            if errors is not None:
                errors.append("TheDiscDB poster: %s" % exc)
        return None

    def from_tmdb():
        if not (key and online):
            return None
        try:
            orig = os.path.join(art_dir, imdb_id + "_tmdb.jpg")
            idfile = os.path.join(art_dir, imdb_id + "_tmdb.id")
            if not os.path.exists(orig):
                found = tmdb_get(key, "/find/%s" % imdb_id, external_source="imdb_id")
                res = (found.get("movie_results") or []) + (found.get("tv_results") or [])
                pick = next((r for r in res if r.get("poster_path")), None)
                if not pick:
                    return None
                _download(TMDB_IMG + pick["poster_path"], orig)
                with open(idfile, "w") as fh:
                    fh.write(str(pick.get("id") or ""))
            try:
                with open(idfile) as fh:
                    tid = fh.read().strip()
            except OSError:
                tid = ""
            return _art_entry(art_dir, name, orig, "TMDB", "poster", box, credit=TMDB_CREDIT,
                              ref="TMDb ID #%s" % tid if tid else None)
        except Exception as exc:
            if errors is not None:
                errors.append("TMDB poster: %s" % exc)
        return None

    for get in ((from_tmdb, from_discdb) if tmdb_first else (from_discdb, from_tmdb)):
        e = get()
        if e:
            return e
    return None


def discdb_art(rep, art_dir, repo=None, online=True, errors=None, prefer="poster"):
    """From TheDiscDB for this disc: the title's poster, else this release's box art
    (prefer="box": the other way round)."""
    hit = (rep.get("discdb") or {}).get("hit")
    if not hit:
        return None
    name = rep["content_hash"] + ("_box" if prefer == "box" else "_discdb")
    cached = _art_cached(art_dir, name)
    if cached:
        return cached
    tries = []
    if hit.get("path") and repo:      # local clone: data/<type>/<Title (Year)>/<release>/discNN.json
        rel_dir = os.path.join(repo, "data", os.path.dirname(hit["path"]))
        tries += [(os.path.join(rel_dir, "front.jpg"), "box art"),
                  (os.path.join(os.path.dirname(rel_dir), "cover.jpg"), "poster")]
    elif hit.get("path") and online:  # downloaded index: same layout on GitHub
        rel_dir = os.path.dirname(hit["path"].replace("\\", "/"))
        if hit.get("front", True):
            tries.append((_raw(rel_dir + "/front.jpg"), "box art"))
        tries.append((_raw(os.path.dirname(rel_dir) + "/cover.jpg"), "poster"))
    elif online and hit.get("title") and hit.get("slug"):
        q = urllib.parse.quote
        folder = "%s/%s" % ({"series": "series"}.get(str(hit.get("type")).lower(), "movie"),
                            q("%s (%s)" % (hit["title"], hit["year"]) if hit.get("year") else hit["title"]))
        tries += [(DISCDB_RAW + folder + "/" + q(hit["slug"]) + "/front.jpg", "box art"),
                  (DISCDB_RAW + folder + "/cover.jpg", "poster")]
    if prefer != "box":
        tries.sort(key=lambda t: t[1] != "poster")      # stable: poster first, box art next
    for src, what in tries:
        try:
            if src.startswith("http"):
                tmp = os.path.join(art_dir, name + "_dl.jpg")
                _download(src, tmp)
                src = tmp
            if os.path.exists(src):
                parts = (hit.get("path") or "").replace("\\", "/").split("/")
                ref = "TheDiscDB · %s" % (" / ".join(parts[1:3]) if len(parts) >= 3 else hit.get("title") or "")
                e = _art_entry(art_dir, name, src, "TheDiscDB", what, ART_POSTER, ref=ref)
                if e:
                    return e
        except Exception as exc:
            if errors is not None:
                errors.append("TheDiscDB image: %s" % exc)
    return None


def boxset_art(rep, art_dir, repo=None, online=True, errors=None):
    """A box set's bonus disc: the set's own cover (TheDiscDB's data/sets/<set>/front.jpg), which
    is what's on the shelf, rather than the poster of the film the disc is filed under."""
    bs = rep.get("boxset") or {}
    if not bs.get("front") or not bs.get("folder"):
        return None
    name = rep["content_hash"] + "_boxset"
    cached = _art_cached(art_dir, name)
    if cached:
        return cached
    try:
        if repo:
            src = os.path.join(repo, "data", "sets", bs["folder"], "front.jpg")
        elif online:
            src = os.path.join(art_dir, name + "_dl.jpg")
            _download(_raw("sets/%s/front.jpg" % bs["folder"]), src)
        else:
            return None
        if os.path.exists(src):
            return _art_entry(art_dir, name, src, "TheDiscDB", "box set cover", ART_POSTER,
                              ref="TheDiscDB \u00b7 %s" % bs["title"])
    except Exception as exc:
        if errors is not None:
            errors.append("TheDiscDB box set cover: %s" % exc)
    return None


# --------------------------------------------------------------------------
# Cover line-up: the disc's own cover art against the candidates' box art and posters
# --------------------------------------------------------------------------
# A DVD's JACKET_P still is usually the retail cover itself, so it matches another release's
# front scan in TheDiscDB (same art, other size, borders, compression) far more closely than
# any other film's. Fingerprints (difference hashes, Pillow only) of the same art differ in
# ~5% of their bits; unrelated covers in 35% or more.
COVER_MATCH = 0.20          # at most this share of differing bits: the same artwork
PRINT_N = 16                # 16x16 = 256-bit fingerprints


def image_print(path):
    """Fingerprint of an image's artwork (uniform borders trimmed): an int, or None."""
    try:
        from PIL import Image, ImageChops, ImageFilter, ImageOps
        with Image.open(path) as im:
            im = im.convert("RGB")
        corner = im.getpixel((0, 0))
        if max(corner) < 40 or min(corner) > 215:  # black bars (a DVD still) or a white scan margin
            bg = Image.new("RGB", im.size, corner)
            box = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
            if box and (box[2] - box[0]) * (box[3] - box[1]) > 0.2 * im.width * im.height:
                im = im.crop(box)
        g = ImageOps.grayscale(im).filter(ImageFilter.BoxBlur(1)).resize((PRINT_N + 1, PRINT_N), Image.LANCZOS)
        px = list(g.tobytes())
    except Exception:
        return None
    bits = 0
    for y in range(PRINT_N):
        row = y * (PRINT_N + 1)
        for x in range(PRINT_N):
            bits = bits << 1 | (px[row + x] > px[row + x + 1])
    return bits


def print_distance(a, b):
    return bin(a ^ b).count("1") / (PRINT_N * PRINT_N)


def reference_art(cand, art_dir, repo=None, key=None, online=True, index=None, errors=None, limit=4):
    """(image path, what it is) for a candidate: TheDiscDB's box art of each release of the film
    (other pressings of this disc, often), its poster, and TMDB's poster."""
    imdb_id = cand.get("imdb_id")
    if not imdb_id:
        return []
    out, folder = [], None
    if repo:
        try:
            folder = discdb_local_index(repo).get("imdb", {}).get(imdb_id)
        except OSError:
            folder = None
    elif index is not None:
        r = index.execute("SELECT folder FROM posters WHERE imdb=?", (imdb_id,)).fetchone()
        folder = r[0] if r else None
    if folder:
        rels = []
        if repo:
            base = os.path.join(repo, "data", folder)
            rels = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))) if os.path.isdir(base) else []
        elif index is not None:
            rows = index.execute("SELECT DISTINCT path FROM discs WHERE path LIKE ? AND front=1",
                                 (folder.replace("\\", "/") + "/%",)).fetchall()
            rels = sorted({r[0].replace("\\", "/").split("/")[-2] for r in rows})
        for rel in rels[:limit]:
            what = "TheDiscDB's box art for its %s release" % rel
            if repo:
                src = os.path.join(repo, "data", folder, rel, "front.jpg")
                if os.path.exists(src):
                    out.append((src, what))
                continue
            dest = os.path.join(art_dir, "%s_%s_front.jpg" % (imdb_id, re.sub(r"[^A-Za-z0-9]+", "_", rel)))
            try:
                if not os.path.exists(dest) and online:
                    _download(_raw("%s/%s/front.jpg" % (folder, rel)), dest)
                if os.path.exists(dest):
                    out.append((dest, what))
            except Exception as exc:
                if errors is not None:
                    errors.append("TheDiscDB box art: %s" % exc)
    # the posters (poster_for_imdb keeps the downloaded originals beside its thumbnails)
    poster_for_imdb(imdb_id, art_dir, repo, key, online, ART_PICK, errors, index, cand.get("name"))
    for src, what in ((os.path.join(art_dir, imdb_id + "_discdb.jpg"), "TheDiscDB's poster"),
                      (os.path.join(repo, "data", folder, "cover.jpg") if repo and folder else "", "TheDiscDB's poster"),
                      (os.path.join(art_dir, imdb_id + "_tmdb.jpg"), "TMDB's poster")):
        if src and os.path.exists(src):
            out.append((src, what))
    return out


def found_by_cover(rep, covers, index, args, kind):
    """Nothing confident yet: look the disc's cover up among all of TheDiscDB's box art. The
    film found joins the candidates near the top; its runtime still has to fit the disc."""
    prints = [p for p in (image_print(c) for c in covers) if p is not None]
    hits = cover_search(index, prints) if prints else {}
    if not hits:
        return None
    con = imdb_open(args.imdb_dir, allow_download=False) if not getattr(args, "no_imdb", False) else None
    films = []
    for folder, (release, d) in hits.items():
        r = index.execute("SELECT imdb, title, year FROM posters WHERE folder=?", (folder,)).fetchone()
        if not r or not r[0]:
            continue
        c = imdb_by_id(con, r[0]) if con is not None else None
        films.append((c or {"kind": "tv" if folder.startswith("series/") else "movie", "imdb_id": r[0],
                             "name": r[1], "year": r[2]}, folder, release, d))
    if con is not None:
        con.close()
    minutes = (rep.get("facts") or {}).get("feature_minutes")
    boxed = len(films) > 1
    if boxed:
        # a box set's art: which of its films is on this disc goes by the feature's length
        fit = [f for f in films if minutes and f[0].get("runtime") and abs(f[0]["runtime"] - minutes) <= 5]
        if len(fit) != 1:
            return None
        films = fit
    if not films:
        return None
    c, folder, release, d = films[0]
    if kind == "tv" and c.get("kind") != "tv":
        return None                      # a film's box art on a disc of episodes: not this disc
    why = "the disc's cover matches TheDiscDB's box art for %s %s release" % (
        "the" if boxed else c["name"] + "'s", release)
    if boxed:
        why += "; %s by its %d-minute runtime" % (c["name"], c["runtime"])
    others = [x["score"] for x in rep["candidates"] if x.get("imdb_id") != c.get("imdb_id")]
    score = max(85.0, max(others, default=0) + 16)   # the same box art outweighs a weak label match
    if c.get("kind") == "movie" and minutes and c.get("runtime") and \
            abs(c["runtime"] - minutes) > max(15, 0.2 * minutes):
        score, why = 55.0, why + "; but it runs %d min against the disc's %d" % (c["runtime"], minutes)
    c = dict(c, score=score, why=why, source="cover art", cover_match=release)
    rep["candidates"] = [c] + [x for x in rep["candidates"] if x.get("imdb_id") != c["imdb_id"]]
    rep["cover_found"] = {"folder": folder, "release": release, "distance": round(d, 2)}
    return c


def index_prints(index, folder=None):
    """(folder, release, print) rows of TheDiscDB's box art in the index; [] for an older index."""
    if index is None:
        return []
    try:
        q = "SELECT folder, release, print FROM prints" + (" WHERE folder=?" if folder else "")
        return [(f, r, int(p, 16)) for f, r, p in index.execute(q, (folder,) if folder else ())]
    except Exception:
        return []


COVER_FIND = 0.15            # stricter for a search of all of TheDiscDB's box art: series in
                             # one studio's cover template come within 0.10-0.25 of each other


def cover_search(index, prints):
    """The disc's cover against every release's box art in TheDiscDB: {folder: (release,
    distance)} of the films whose art is the same picture. One film, or the films of a box
    set (its box art is filed under each of them); several unrelated ones mean no answer."""
    hits = {}
    for folder, release, ref in index_prints(index):
        d = min(print_distance(p, ref) for p in prints)
        if d <= COVER_FIND and (folder not in hits or d < hits[folder][1]):
            hits[folder] = (release, d, ref)
    if not hits:
        return {}
    best = min(hits.values(), key=lambda h: h[1])[2]
    if any(print_distance(h[2], best) > 0.05 for h in hits.values()):
        return {}                        # look-alike covers (one studio's series template): can't tell
    return {f: (r, d) for f, (r, d, _) in hits.items()}


def cover_lineup(rep, covers, args, index=None, key=None, top=5):
    """Hold the disc's cover art up against the top candidates' box art and posters; a
    candidate whose art is the same picture moves up (and says so)."""
    prints = [p for p in (image_print(c) for c in covers) if p is not None]
    cands = [c for c in rep["candidates"][:top] if c.get("imdb_id") and c.get("kind") != "collection"
             and not c.get("cover_match")]          # already found by its cover
    if not prints or not cands:
        return None
    art_dir = getattr(args, "art_dir", None) or default_art_dir(getattr(args, "db", None))
    os.makedirs(art_dir, exist_ok=True)
    online = not getattr(args, "offline", False)
    errors, seen = [], []
    for c in cands:
        best = (1.0, None)
        r = index.execute("SELECT folder FROM posters WHERE imdb=?", (c["imdb_id"],)).fetchone() \
            if index is not None else None
        for _, release, ref in index_prints(index, r[0]) if r else []:   # no download needed
            d = min(print_distance(p, ref) for p in prints)
            if d < best[0]:
                best = (d, "TheDiscDB's box art for its %s release" % release)
        for src, what in [] if best[0] <= COVER_MATCH else \
                reference_art(c, art_dir, getattr(args, "discdb_repo", None), key, online, index, errors):
            ref = image_print(src)
            if ref is not None:
                best = min(best, (min(print_distance(p, ref) for p in prints), what), key=lambda b: b[0])
        seen.append({"name": c["name"], "year": c.get("year"), "distance": round(best[0], 2), "art": best[1]})
        if best[0] <= COVER_MATCH:
            c["score"] = round(c["score"] + 30, 1)
            c["why"] += "; the disc's cover matches %s" % best[1]
            c["cover_match"] = best[1]
    rep["candidates"].sort(key=lambda c: -c["score"])
    rep["cover_lineup"] = seen
    if errors:
        rep.setdefault("art_errors", []).extend(errors[:3])
    return seen


def thumb_for(cand, art_dir, repo=None, key=None, online=True, index=None, box=ART_PICK):
    """A small poster for one guess (IMDb id: TheDiscDB then TMDB; TMDB match: its own poster).
    Reuses downloads already cached for the full-size picture."""
    try:
        t = None
        if cand.get("imdb_id"):
            t = poster_for_imdb(cand["imdb_id"], art_dir, repo, key, online, box, None, index, cand.get("name"))
        if not t and cand.get("tmdb_id") and cand.get("poster_path") and online:
            t = poster_from_tmdb(cand["poster_path"], "tmdb_%s_%s" % (cand.get("kind"), cand["tmdb_id"]), art_dir, box)
        return (t or {}).get("image")
    except Exception:
        return None


def thumbs_for(cands, args):
    """Small posters for a list of guesses (the app's type-ahead), from a background thread:
    opens its own connections. Returns {imdb_id: png path}."""
    art_dir = getattr(args, "art_dir", None) or default_art_dir(getattr(args, "db", None))
    os.makedirs(art_dir, exist_ok=True)
    if image_converter() is None or getattr(args, "no_art", False):
        return {}
    online = not getattr(args, "offline", False)
    key = getattr(args, "tmdb_key", None) or os.environ.get("TMDB_API_KEY")
    index = discdb_index_open(getattr(args, "discdb_dir", None) or default_discdb_dir(), allow_download=False)
    try:
        return {c["imdb_id"]: p for c in cands if c.get("imdb_id")
                for p in [thumb_for(c, art_dir, getattr(args, "discdb_repo", None), key, online, index)] if p}
    finally:
        if index is not None:
            index.close()


def _disc_art(rep, art_dir):
    art = _art_cached(art_dir, rep["content_hash"] + "_disc")
    cover = rep.get("cover") or {}
    if not art and cover.get("image") and os.path.exists(cover["image"]):
        src = cover["image"]
        try:
            src = os.path.join(art_dir, rep["content_hash"] + "_disc_trim.png")
            trim_bars(cover["image"]).save(src, "PNG")
        except Exception:
            src = cover["image"]
        found = os.path.normpath(cover.get("found") or "").replace("\\", "/").split("/")
        art = _art_entry(art_dir, rep["content_hash"] + "_disc", src, "disc", "disc art", ART_POSTER,
                         ref="Disc · %s" % "/".join(found[-2:]) if found[-1:] != [""] else None)
    return art


def tmdb_film_collection(imdb_id, art_dir, key):
    """The TMDB collection a film belongs to ("Rush Hour Collection"): {id, name, poster_path},
    or {} for a film in none. Kept in art_dir: asked once a film."""
    path = os.path.join(art_dir, imdb_id + "_tmdb.coll")
    _tmdb_sweep(art_dir)
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        pass
    found = tmdb_get(key, "/find/%s" % imdb_id, external_source="imdb_id").get("movie_results") or []
    coll = (tmdb_get(key, "/movie/%s" % found[0]["id"]).get("belongs_to_collection") or {}) if found else {}
    coll = {k: coll.get(k) for k in ("id", "name", "poster_path")} if coll.get("id") else {}
    os.makedirs(art_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(coll, fh)
    return coll


def tmdb_films_collection_poster(items, art_dir, key, errors=None):
    """The poster of the TMDB collection every film of a disc belongs to (Rush Hour and Rush
    Hour 2: "Rush Hour Collection"). None when any of them is in another collection or none:
    a double feature of unrelated films isn't one series."""
    try:
        colls = [tmdb_film_collection(it["imdb_id"], art_dir, key) for it in items if it.get("imdb_id")]
    except Exception as exc:
        if errors is not None:
            errors.append("TMDB collection: %s" % exc)
        return None
    if len(colls) < 2 or len(colls) < len(items) or not colls[0].get("poster_path") or \
            any(c.get("id") != colls[0]["id"] for c in colls):
        return None
    art = poster_from_tmdb(colls[0]["poster_path"], "tmdbcoll_%s" % colls[0]["id"], art_dir, errors=errors)
    return dict(art, what="collection poster", ref=colls[0].get("name")) if art else None


def tmdb_collection_poster(name, art_dir, key, errors=None):
    """TMDB groups films into collections ("Wallace & Gromit Collection"), each with its own poster."""
    q = re.sub(r"\bcollection\b", "", strip_tags(name), flags=re.I).strip(" -")
    if not q:
        return None
    try:
        res = tmdb_get(key, "/search/collection", query=q).get("results") or []
    except Exception as exc:
        if errors is not None:
            errors.append("TMDB collection: %s" % exc)
        return None
    best = None
    for r in res:
        n = re.sub(r"\bcollection\b", "", r.get("name") or "", flags=re.I).strip(" -")
        sc = name_score(q, n, False)
        if r.get("poster_path") and sc >= 0.7 and (not best or sc > best[0]):
            best = (sc, r)
    if not best:
        return None
    art = poster_from_tmdb(best[1]["poster_path"], "tmdbcoll_%s" % best[1]["id"], art_dir, errors=errors)
    return dict(art, what="collection poster") if art else None


# --- choosing a different picture -------------------------------------------

ART_CHOOSE = (100, 150)             # tiles for picking a picture (TheDiscDB submission, later)


def art_options(rep, args, index=None, tmdb_max=8):
    """Every picture we could show for this disc, best first: this release's box front and back,
    the film's poster, other releases' box art (TheDiscDB), TMDB posters (with a key), the disc's
    own artwork. Each: {src, source, what, label}; src is a URL or a local file. Nothing is
    downloaded here except TMDB's list of posters."""
    repo = getattr(args, "discdb_repo", None)
    online = not getattr(args, "offline", False)
    key = getattr(args, "tmdb_key", None) or os.environ.get("TMDB_API_KEY")
    opts, seen = [], set()

    def add(src, source, what, label):
        if src and src not in seen:
            seen.add(src)
            opts.append({"src": src, "source": source, "what": what, "label": label})

    def img(rel):                       # a TheDiscDB file: local clone or GitHub
        if repo:
            f = os.path.join(repo, "data", rel)
            return f if os.path.exists(f) else None
        return _raw(rel) if online else None

    cands = rep.get("candidates") or []
    c = adopt_guess(cands)
    imdbs = []
    if c and c.get("kind") == "collection":
        imdbs = [it["imdb_id"] for it in c.get("items") or [] if it.get("imdb_id")]
    elif c and c.get("imdb_id"):
        imdbs = [c["imdb_id"]]
    hit = (rep.get("discdb") or {}).get("hit") or {}
    rel_dir = os.path.dirname(hit["path"].replace("\\", "/")) if hit.get("path") else None
    films = []                          # TheDiscDB film folders: data/<type>/<Title (Year)>
    if rel_dir and c and c.get("kind") != "collection":
        films.append(os.path.dirname(rel_dir))
    for i in imdbs:
        if index is not None:
            r = index.execute("SELECT folder FROM posters WHERE imdb=?", (i,)).fetchone()
            if r and r[0] not in films:
                films.append(r[0])
        elif repo:
            rel = discdb_local_index(repo).get("imdb", {}).get(i)
            if rel and rel not in films:
                films.append(rel)
    if rel_dir:
        rel_name = hit.get("release") or "this release"
        add(img(rel_dir + "/front.jpg"), "TheDiscDB", "box art", "Box front (%s)" % rel_name)
        add(img(rel_dir + "/back.jpg"), "TheDiscDB", "box back", "Box back (%s)" % rel_name)
    for f in films:
        name = re.sub(r"^.*/", "", f)
        add(img(f + "/cover.jpg"), "TheDiscDB", "poster", "Poster: %s" % name)
    for f in films:                     # the same film's other releases
        others = []
        if index is not None:
            others = [(os.path.dirname(p), rel) for p, rel in index.execute(
                "SELECT path, release FROM discs WHERE path LIKE ? AND front=1", (f + "/%",))]
        elif repo:
            others = [(os.path.relpath(os.path.dirname(x), os.path.join(repo, "data")).replace(os.sep, "/"), None)
                      for x in glob.glob(os.path.join(repo, "data", f, "*", "front.jpg"))]
        for d, rel in sorted(set(others)):
            if d != rel_dir:
                add(img(d + "/front.jpg"), "TheDiscDB", "box art",
                    "Box front (%s)" % (rel or d.rsplit("/", 1)[-1].replace("-", " ")))
    if key and online and imdbs and not (c and c.get("kind") == "collection"):
        try:
            found = tmdb_get(key, "/find/%s" % imdbs[0], external_source="imdb_id")
            kind = "movie" if found.get("movie_results") else "tv"
            res = (found.get("movie_results") or found.get("tv_results") or [None])[0]
            if res:
                ims = tmdb_get(key, "/%s/%s/images" % (kind, res["id"]), include_image_language="en,null")
                posters = sorted(ims.get("posters") or [], key=lambda x: -(x.get("vote_average") or 0))
                for n, ptr in enumerate(posters[:tmdb_max], 1):
                    add(TMDB_IMG + ptr["file_path"], "TMDB", "poster", "TMDB poster %d" % n)
        except Exception as exc:
            logger.info(i18n.log("TMDB posters: {error}", error=exc))
    cover = (rep.get("cover") or {}).get("image")
    if cover and os.path.exists(cover):
        add(os.path.abspath(cover), "disc", "disc art", "From the disc")
    return opts


def art_option_load(opt, art_dir, box=ART_POSTER):
    """Fetch (if needed) and convert one option at a size; None if it isn't there (404) or can't be shown."""
    import hashlib
    tag = hashlib.sha1(opt["src"].encode("utf-8")).hexdigest()[:16]
    name = "opt_%s_%dx%d" % (tag, box[0], box[1])
    hit = _art_cached(art_dir, name)
    if hit:
        return dict(hit, label=opt.get("label"))
    src = opt["src"]
    try:
        if src.startswith("http"):
            orig = os.path.join(art_dir, "opt_%s.jpg" % tag)
            if not os.path.exists(orig):
                _download(src, orig)
            src = orig
        if not os.path.exists(src):
            return None
        e = _art_entry(art_dir, name, src, opt["source"], opt["what"], box,
                       credit=TMDB_CREDIT if opt["source"] == "TMDB" else None)
        return dict(e, label=opt.get("label")) if e else None
    except Exception as exc:
        logger.info(i18n.log("picture {picture}: {error}", picture=opt.get("label"), error=exc))
        return None


def art_options_loaded(rep, args, box=ART_THUMB):
    """For the app's picture chooser (background thread): the options that actually load, each
    with a small image. Opens its own index connection."""
    art_dir = getattr(args, "art_dir", None) or default_art_dir(getattr(args, "db", None))
    os.makedirs(art_dir, exist_ok=True)
    if image_converter() is None:
        return []
    index = discdb_index_open(getattr(args, "discdb_dir", None) or default_discdb_dir(), allow_download=False)
    try:
        out = []
        for o in art_options(rep, args, index):
            e = art_option_load(o, art_dir, box)
            if e:
                out.append(dict(o, thumb=e["image"]))
        return out
    finally:
        if index is not None:
            index.close()


def trim_bars(path):
    """The picture without the black (or white) bars around it: a DVD's cover still is the
    cover in the middle of a black 720x480 frame. Needs Pillow."""
    from PIL import Image, ImageChops
    with Image.open(path) as im:
        im = im.convert("RGB")
    corner = im.getpixel((0, 0))
    if max(corner) < 40 or min(corner) > 215:
        box = ImageChops.difference(im, Image.new("RGB", im.size, corner)).convert("L") \
            .point(lambda v: 255 if v > 24 else 0).getbbox()
        if box and (box[2] - box[0]) * (box[3] - box[1]) > 0.2 * im.width * im.height:
            im = im.crop(box)
    return im


def disc_images(rep, art_dir, sources):
    """The disc's own pictures (a DVD's cover still, a Blu-ray's menu thumbnails), each kept full
    size for copying out and scaled for the picture panel; copies of one picture in several
    sizes count once (the largest)."""
    def area(p):
        try:
            from PIL import Image
            with Image.open(p) as im:
                return im.width * im.height
        except Exception:
            return os.path.getsize(p) if os.path.exists(p) else 0
    out, kept = [], []
    for src in sorted((p for p in sources if p and os.path.exists(p)), key=area, reverse=True):
        fpr = image_print(src)
        if fpr is not None and any(print_distance(fpr, k) <= 0.1 for k in kept):
            continue                     # the same picture in a smaller size
        if fpr is not None:
            kept.append(fpr)
        key = "%s_discimg%d" % (rep["content_hash"], len(out))
        full = os.path.join(art_dir, key + "_full.png")
        try:
            trim_bars(src).save(full, "PNG")         # a DVD still's black bars around the cover go
        except Exception:
            full = src if src.lower().endswith((".png", ".jpg", ".jpeg")) else None
        e = _art_entry(art_dir, key, full or src, "disc", "the disc's own art", ART_POSTER)
        if e and full:
            out.append({"image": e["image"], "full": full})
    return out


def medium_text(rep):
    """("DVD", "Dual Layer", "7.31 GB")-style facts about the disc itself. The layers follow from
    how much is on it (more than one layer holds means at least two)."""
    fmt, size = rep.get("format"), rep.get("content_bytes") or 0
    uhd = any(((t.get("video_info") or {}).get("height") or 0) >= 2160 for t in rep.get("titles") or [])
    kind = "4K UHD Blu-ray" if fmt == "Blu-ray" and uhd else (fmt or "Disc")
    layers = None
    if fmt == "DVD" and size:
        layers = "Single Layer" if size <= 4.7e9 else "Dual Layer"
    elif fmt == "Blu-ray" and size:
        layers = "Single Layer" if size <= 25.0e9 else "Dual Layer" if size <= 50.0e9 else \
            "Triple Layer" if size <= 66.8e9 else "Quad Layer"
    return kind, layers, ("%.2f GB" % (size / 1e9)) if size else None


def ai_question(rep, as_json=False):
    """What to ask a chat AI along with the disc's picture: the clues the disc gives, and an
    answer in a form the type-ahead understands ("Title (Year)"), or JSON for the API."""
    # (the one you copy into a chat, in the interface's language; the API's, Gemini's, in English: its answer is
    # read back by the code)
    say = (lambda msg, **kw: msg.format(**kw)) if as_json else ui
    say_n = (lambda one, many, n, **kw: (one if n == 1 else many).format(n=n, **kw)) if as_json else ui_n
    facts = rep.get("facts") or {}
    clues = []
    if rep.get("label") and not (rep.get("label_parsed") or {}).get("placeholder"):
        clues.append(say('its volume label is "{label}"', label=rep["label"].strip()))
    if facts.get("feature_minutes"):
        clues.append(say("the main feature runs about {minutes} minutes", minutes=facts["feature_minutes"]))
    elif facts.get("episode_count"):
        clues.append(say_n("it holds {n} episode of about {minutes} minutes",
                           "it holds {n} episodes of about {minutes} minutes", facts["episode_count"],
                           minutes=facts.get("episode_minutes") or 0))
    if rep.get("mastered"):
        clues.append(say("the disc was made around {date}", date=rep["mastered"]))
    disc = {"Blu-ray": N_("a Blu-ray disc"), "DVD": N_("a DVD")}.get(rep.get("format"), N_("a disc"))
    if as_json:
        answer = ('Reply with JSON only: {"title": "...", "year": 1994, "kind": "film" or "tv"}, the title and '
                  'year as IMDb lists them; "title": null if you can\'t tell.')
    else:
        answer = ui("Answer with just the title and year as IMDb lists them, like: Title (Year). If you can't tell, "
                    "say so.")
    clue_text = say("Clues: {clues}. ", clues="; ".join(clues)) if clues else ""
    return say("This picture comes from {disc}. Which film or TV show is it? ", disc=disc if as_json else ui(disc)) + \
        clue_text + answer


def gemini_ask(key, question, image=None, timeout=40):
    """One question (and picture) to Gemini through the API: its text answer, and the model.
    Raises on a bad key or network trouble (the message says which)."""
    import base64
    parts = []
    if image:
        data, mime = None, "image/png"
        try:
            import io
            from PIL import Image
            with Image.open(image) as im:
                im = im.convert("RGB")
                im.thumbnail((1024, 1024))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=88)
            data, mime = buf.getvalue(), "image/jpeg"
        except Exception:
            with open(image, "rb") as fh:
                data = fh.read()
            mime = "image/jpeg" if image.lower().endswith((".jpg", ".jpeg")) else "image/png"
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode("ascii")}})
    parts.append({"text": question})
    body = json.dumps({"contents": [{"parts": parts}]}).encode("utf-8")
    last = None
    for model in GEMINI_MODELS:
        req = urllib.request.Request(GEMINI_API % model, data=body, method="POST", headers={
            "Content-Type": "application/json", "x-goog-api-key": key, "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                res = json.load(r)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:          # that model isn't offered (any more): try the next
                last = exc
                continue
            detail = ""
            try:
                detail = json.load(exc).get("error", {}).get("message", "")
            except Exception:
                pass
            raise RuntimeError("Gemini: %s %s" % (exc.code, detail or exc.reason))
        text = "".join(p.get("text", "") for c in res.get("candidates") or []
                       for p in (c.get("content") or {}).get("parts") or [])
        return text.strip(), model
    raise RuntimeError("Gemini: no model available (%s)" % last)


def parse_ai_answer(text):
    """{"title", "year", "kind"} from an AI's reply: JSON (perhaps in a code block), or
    "Title (Year)". None when it couldn't tell."""
    t = (text or "").strip()
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            title = (d.get("title") or "").strip() if isinstance(d.get("title"), str) else ""
            if title:
                return {"title": title, "year": _int(d.get("year")), "kind": "tv" if str(d.get("kind")).lower() == "tv" else "movie"}
            return None
        except ValueError:
            pass
    t = t.strip("*\"'\u201c\u201d. \n")
    m = re.match(r"^(.*?)\s*\((\d{4})[^)]*\)$", t)
    if m and len(m.group(1)) <= 120:
        return {"title": m.group(1).strip(), "year": int(m.group(2)), "kind": None}
    return None


def ai_lookup(con, answer, facts):
    """The IMDb entry for an AI's answer, scored like any candidate: its runtime has to fit the
    disc before the answer counts as a confident match."""
    found = imdb_lookup(con, "%s (%s)" % (answer["title"], answer["year"]) if answer.get("year") else answer["title"])
    found = [c for c in found if name_score(answer["title"], c["name"], False) >= 0.85]
    if answer.get("kind"):
        found = [c for c in found if c["kind"] == answer["kind"]] or found
    if answer.get("year"):
        found = [c for c in found if c.get("year") and abs(c["year"] - answer["year"]) <= 1] or []
    if not found:
        return None
    c = dict(found[0])
    minutes = (facts or {}).get("feature_minutes")
    why = "Gemini read the disc's picture as %s (%s)" % (answer["title"], answer.get("year") or "?")
    score = 72.0
    if c["kind"] == "movie" and minutes and c.get("runtime"):
        if abs(c["runtime"] - minutes) <= max(8, 0.12 * minutes):
            score, why = 88.0, why + "; runtime %d vs disc %d min" % (c["runtime"], minutes)
        else:
            score, why = 50.0, why + "; but it runs %d min against the disc's %d" % (c["runtime"], minutes)
    c.update(score=score, why=why, source="Gemini + IMDb")
    return c


def ask_gemini(rep, covers, args, kind):
    """Nothing confident, and the disc has pictures: ask Gemini (your key) what they show, then
    check its answer against IMDb. The answer joins the candidates; a fitting runtime makes it
    the match."""
    key = getattr(args, "gemini_key", None) or os.environ.get("GEMINI_API_KEY")
    if not key or not covers:
        return None
    con = imdb_open(args.imdb_dir, allow_download=False, log=lambda m: None)
    if con is None:
        return None
    try:
        q = ai_question(rep, as_json=True)
        kept, tried = [], 0
        for img in covers:
            fpr = image_print(img)
            if fpr is not None and any(print_distance(fpr, k) <= 0.1 for k in kept):
                continue                 # the same picture in another size
            if fpr is not None:
                kept.append(fpr)
            tried += 1
            text, model = gemini_ask(key, q, img)
            ans = parse_ai_answer(text)
            rep.setdefault("ai_answers", []).append({"model": model, "answer": text[:300]})
            if ans:
                c = ai_lookup(con, ans, rep.get("facts"))
                if c:
                    same = next((x for x in rep["candidates"] if x.get("imdb_id") == c["imdb_id"]), None)
                    if same:             # it agrees with a guess we had: that guess becomes the match
                        same["score"] = round(max(same["score"], c["score"]), 1)
                        same["why"] += "; " + c["why"]
                    else:
                        rep["candidates"].insert(0, c)
                    rep["candidates"].sort(key=lambda x: -x["score"])
                    return c
            if tried >= 2:
                break
    finally:
        con.close()
    return None


def find_artwork(rep, args, index=None):
    """Fill rep["art"] (main picture) and, for short-film collections, each film's thumbnail."""
    art_dir = getattr(args, "art_dir", None) or default_art_dir(getattr(args, "db", None))
    os.makedirs(art_dir, exist_ok=True)
    online = not getattr(args, "offline", False)
    repo = getattr(args, "discdb_repo", None)
    key = getattr(args, "tmdb_key", None) or os.environ.get("TMDB_API_KEY")
    errors = []
    rep["art"], rep["art_note"] = None, None
    try:
        rep["disc_images"] = disc_images(rep, art_dir, rep.get("disc_art_sources") or [])
    except Exception as exc:
        rep["disc_images"] = []
        errors.append("disc pictures: %s" % exc)
    if image_converter() is None:
        rep["art_note"] = "No picture: install Pillow (pip install pillow) or ffmpeg to show posters"
        return None
    cands = rep.get("candidates") or []
    c = cands[0] if cands else None
    collection = bool(c and c.get("kind") == "collection" and adopt_guess(cands))
    # TheDiscDB: the title's poster first (easiest to recognise), else this release's box art.
    # A collection keeps its box: its folder's poster is one film's, not the whole disc's.
    art = boxset_art(rep, art_dir, repo, online, errors) if rep.get("extras_disc") else None
    art = art or discdb_art(rep, art_dir, repo, online, errors, prefer="box" if collection else "poster")
    sure = is_probable(cands)
    if collection:
        for it in c["items"]:
            it["art"] = poster_for_imdb(it["imdb_id"], art_dir, repo, key, online, ART_THUMB, errors, index)
        # the big picture should be the whole disc, not one film of it
        if not art and key and online:       # the films' own TMDB collection, else one of the disc's name
            art = tmdb_films_collection_poster(c["items"], art_dir, key, errors) or \
                tmdb_collection_poster(c["name"], art_dir, key, errors)
        art = art or _disc_art(rep, art_dir)
        if not art:
            first = c["items"][0]
            art = poster_for_imdb(first["imdb_id"], art_dir, repo, key, online, errors=errors, index=index)
            if art:
                art = dict(art, what="first film's poster")
    elif c and not art:
        # a confident match, or the top guess (labelled as one): a poster helps you check it either way
        poster = None
        if c.get("imdb_id"):
            poster = poster_for_imdb(c["imdb_id"], art_dir, repo, key, online, errors=errors, index=index,
                                     title=c.get("name"))
        if not poster and c.get("tmdb_id") and online:
            poster = poster_from_tmdb(c.get("poster_path"), "tmdb_%s_%s" % (c.get("kind"), c["tmdb_id"]),
                                      art_dir, errors=errors)
        if poster and not sure:
            poster = dict(poster, guess=True)
        art = poster
    if not art:                          # last resort: the disc's own images (often a menu still)
        art = _disc_art(rep, art_dir)
    rep["art"] = art
    # small posters beside the other guesses: how most people recognise the right one
    if online or repo:
        for g in cands[:6]:
            if g.get("kind") != "collection":
                g["thumb"] = thumb_for(g, art_dir, repo, key, online, index)
    if errors:
        rep["art_errors"] = errors
    if not art:                          # say why, so a missing picture isn't a mystery
        cov = rep.get("cover") or {}
        if cov.get("found") and not cov.get("image"):
            rep["art_note"] = "No picture: the disc has its cover art; install ffmpeg to show it"
        elif not c:
            rep["art_note"] = "No picture: nothing identified yet to look one up for"
        elif not online:
            rep["art_note"] = "No picture: offline"
        elif errors:
            rep["art_note"] = "No picture: " + errors[0]
        elif index is None and not repo and not key:
            rep["art_note"] = ("No picture: the TheDiscDB index hasn't downloaded yet "
                               "(Settings > TheDiscDB > Update now)")
        elif key:
            rep["art_note"] = "No picture: neither TheDiscDB nor TMDB has a poster for %s" % (
                c.get("imdb_id") or "this title")
        else:
            rep["art_note"] = ("No picture for this title in TheDiscDB; a TMDB key in Settings "
                               "adds more posters")
    return art


# --------------------------------------------------------------------------
# 5b. TMDB candidates (optional fallback, needs a key)
# --------------------------------------------------------------------------

def tmdb_get(key, path, **params):
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if len(key) > 40:            # v4 read access token
        headers["Authorization"] = "Bearer " + key
    else:                        # v3 api key
        params["api_key"] = key
    url = TMDB_API + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as r:
        return json.load(r)


def film_credits(con, imdb_id, key=None, imdb_dir=None, online=True, home=None):
    """A film's people, [(person, character, job)], from your case files (con: library_open);
    fetched once if they aren't there: from the IMDb credits index when you have it (Settings),
    else from TMDB (with a key, online). [] for a film with none to be had."""
    if not imdb_id:
        return []
    if con.execute("SELECT 1 FROM credits_fetched WHERE imdb_id=?", (imdb_id,)).fetchone() is None:
        rows, source = None, None
        if rows is None:
            ic = imdb_credits_open(imdb_dir or default_imdb_dir())
            if ic is not None:
                try:
                    rows = [tuple(r) for r in ic.execute(
                        "SELECT p.name, c.characters, c.job FROM credits c JOIN people p ON p.id = c.person "
                        "WHERE c.title = ?", (int(imdb_id[2:]),))] or None
                    source = "imdb" if rows else None
                finally:
                    ic.close()
        if rows is None and key and online:
            try:
                found = tmdb_get(key, "/find/%s" % imdb_id, external_source="imdb_id")
                hit, kind = (found.get("movie_results") or [None])[0], "movie"
                if hit is None:
                    hit, kind = (found.get("tv_results") or [None])[0], "tv"
                rows = []
                if hit:
                    got = tmdb_get(key, "/%s/%d/credits" % (kind, hit["id"]))
                    rows = [(x.get("name"), x.get("character") or None, "actor") for x in got.get("cast") or []] + \
                           [(x.get("name"), None, (x.get("job") or "").lower() or None) for x in got.get("crew") or []]
                    rows = [r for r in rows if r[0]]
                source = "tmdb"
            except Exception as e:
                logger.info(i18n.log("TMDB: no credits for {imdb_id} ({error})", imdb_id=imdb_id, error=e))
                rows = None
        if rows is not None:
            con.executemany("INSERT INTO credits VALUES (?,?,?,?,?)", [(imdb_id,) + tuple(r) + (source,) for r in rows])
            con.execute("INSERT OR REPLACE INTO credits_fetched VALUES (?,?,?)",
                        (imdb_id, source, _dt.datetime.now().isoformat(timespec="seconds")))
            con.commit()
    return [tuple(r) for r in con.execute("SELECT person, character, job FROM credits WHERE imdb_id=?", (imdb_id,))]


def film_credit_words(imdb_id, key, online=True, home=None, db=None, imdb_dir=None):
    """The words of a film's people (film_credits): its cast, the characters they play, its
    crew. Menus name extras after them ("Hogarth Hughes", "Kent Mansley": The Iron Giant's
    characters; "Brad Bird Trailer"), words no title has: with these they read as words, not
    OCR's junk. set() without them."""
    if not imdb_id:
        return set()
    con = library_open(db or default_library())
    try:
        rows = film_credits(con, imdb_id, key, imdb_dir, online, home)
    finally:
        con.close()
    return {w for r in rows for n in r[:2] if n for w in re.findall(r"[^\W\d_]{2,}", n.lower())}


def name_score(query, name, truncated):
    q, n = query.lower(), (name or "").lower()
    if not q or not n:
        return 0.0
    squash = lambda s: re.sub(r"[^a-z0-9]", "", s)
    if squash(n) == squash(q):
        return 1.0
    if truncated and squash(n).startswith(squash(q)):
        return 0.85   # truncated label: a prefix is plausible, but exact names win ties
    return difflib.SequenceMatcher(None, squash(q), squash(n)).ratio()


def tmdb_candidates(key, queries, kind, facts):
    """Rank movie or TV candidates with simple, explainable scores."""
    out, seen = [], set()
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else None
    for query, truncated in queries:
        if not query:
            continue
        search_q = query
        kinds = ["tv"] if kind == "tv" else ["movie"] if kind == "movie" else ["movie", "tv"]
        for k in kinds:
            res = tmdb_get(key, "/search/%s" % k, query=search_q).get("results", [])[:8]
            for r in res:
                ident = (k, r["id"])
                if ident in seen:
                    continue
                seen.add(ident)
                name = r.get("title") or r.get("name")
                date = r.get("release_date") or r.get("first_air_date") or ""
                year = int(date[:4]) if date[:4].isdigit() else None
                score = name_score(query, name, truncated) * 50
                why = ["name %.0f%%" % (name_score(query, name, truncated) * 100)]
                if master_year and year:
                    if year <= master_year:
                        score += 10
                    else:
                        score -= 40
                        why.append("released after the disc was mastered")
                # one details call gives the runtime and the IMDb id (Plex names, TheDiscDB posters)
                try:
                    det = tmdb_get(key, "/%s/%d" % (k, r["id"]), append_to_response="external_ids") or {}
                except Exception:
                    det = {}
                imdb_id = det.get("imdb_id") or (det.get("external_ids") or {}).get("imdb_id") or None
                if k == "movie" and facts.get("feature_minutes"):
                    rt = det.get("runtime") or 0
                    if rt:
                        diff, target = runtime_target(rt, facts)
                        score += max(0, 30 - diff * 6)
                        why.append("runtime %d vs disc %d min" % (rt, target))
                if k == "tv" and facts.get("episode_minutes"):
                    rts = det.get("episode_run_time") or []
                    if rts:
                        diff = min(abs(x - facts["episode_minutes"]) for x in rts)
                        score += max(0, 20 - diff * 3)
                        why.append("episode length %s vs disc %d min" % (rts, facts["episode_minutes"]))
                out.append({"kind": k, "tmdb_id": r["id"], "name": name, "year": year,
                            "score": round(score, 1), "why": "; ".join(why),
                            "poster_path": r.get("poster_path") or det.get("poster_path"),
                            "imdb_id": imdb_id})
    out.sort(key=lambda c: -c["score"])
    return out[:5]


def imdb_names(args, cands):
    """Name TMDB guesses the way IMDb does. TMDB's main English title can be the British one
    ("Harry Potter and the Philosopher's Stone") where IMDb's is the American ("...Sorcerer's
    Stone"); the IMDb id is what Plex names the file by, so its title goes with it."""
    todo = [c for c in cands if c.get("source") == "TMDB" and c.get("imdb_id")]
    if not todo or getattr(args, "no_imdb", False):
        return
    try:
        con = imdb_open(args.imdb_dir, allow_download=False)
    except Exception:
        return
    if con is None:
        return
    with con:
        for c in todo:
            i = imdb_by_id(con, c["imdb_id"])
            if i and i["name"] and i["name"] != c["name"]:
                c["tmdb_name"], c["name"] = c["name"], i["name"]
                c["year"] = c.get("year") or i["year"]
    con.close()


def tmdb_season_guess(key, cand, season, disc, n_eps):
    """If label gave season + disc, guess the episode range (assumes equal discs)."""
    try:
        s = tmdb_get(key, "/tv/%d/season/%d" % (cand["tmdb_id"], season))
    except Exception:
        return None
    eps = s.get("episodes") or []
    if not eps or not disc or not n_eps:
        return {"episodes_in_season": len(eps)}
    start = (disc - 1) * n_eps
    chosen = eps[start:start + n_eps]
    return {"episodes_in_season": len(eps),
            "guess": ["S%02dE%02d %s" % (season, e["episode_number"], e.get("name", "")) for e in chosen],
            "note": "assumes %d episodes on every earlier disc; confirm by subtitle matching" % n_eps}


# --------------------------------------------------------------------------
# 4c. TVmaze: episode lists, including DVD order (free, no key; data CC BY-SA, credit TVmaze)
# --------------------------------------------------------------------------
# A disc follows the DVD order, which for some shows isn't the broadcast order (Firefly's
# DVDs start with the two-hour "Serenity", aired last). TVmaze keeps both, links each DVD
# entry to the aired episode(s) it holds, and splits two-hour finales into their parts.

TVMAZE_API = "https://api.tvmaze.com"
TVMAZE_MAX_AGE = 14 * 86400          # episode lists change rarely; refresh every two weeks


def default_tvmaze_dir():
    return os.path.join(os.path.dirname(default_library()), "tvmaze")


def _tvmaze_fetch(path):
    req = urllib.request.Request(TVMAZE_API + path, headers={"User-Agent": USER_AGENT,
                                                             "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:      # /lookup redirects to the show
        return json.loads(r.read().decode("utf-8"))


def tvmaze_get(path, cache_dir=None, online=True):
    """GET from TVmaze with a file cache. Offline (or on an error) a cached copy is used."""
    cache = os.path.join(cache_dir or default_tvmaze_dir(),
                         re.sub(r"[^A-Za-z0-9]+", "_", path.strip("/")) + ".json")
    fresh = os.path.exists(cache) and time.time() - os.path.getmtime(cache) < TVMAZE_MAX_AGE
    if online and not fresh:
        try:
            data = _tvmaze_fetch(path)
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
        except Exception:
            pass
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as fh:
            return json.load(fh)
    return None


def tvmaze_orders(imdb_id, cache_dir=None, online=True):
    """{"show": id, "aired": [episodes], "dvd": [DVD entries] or None} for an IMDb series id."""
    show = tvmaze_get("/lookup/shows?imdb=%s" % imdb_id, cache_dir, online)
    if not show or not show.get("id"):
        return None
    sid = show["id"]
    aired = tvmaze_get("/shows/%d/episodes?specials=1" % sid, cache_dir, online) or []
    dvd = None
    for lst in tvmaze_get("/shows/%d/alternatelists" % sid, cache_dir, online) or []:
        if lst.get("dvd_release"):
            dvd = tvmaze_get("/alternatelists/%d/alternateepisodes?embed=episodes" % lst["id"], cache_dir, online)
            break
    return {"show": sid, "name": show.get("name"), "aired": aired, "dvd": dvd or None}


def episode_name(series_imdb, season, episode, order="aired", tvmaze_dir=None, online=True, imdb_dir=None):
    """An episode's title from its season and number: TVmaze's list in the order asked for (DVD
    order where TVmaze has one, as on the disc's case), else IMDb's. None when neither knows it.
    Several episodes ("1-2"): their names joined, as menus and TheDiscDB have them, if all are known."""
    numbers = episode_numbers(episode)
    if len(numbers) > 1:
        names = [episode_name(series_imdb, season, n, order, tvmaze_dir, online, imdb_dir) for n in numbers]
        return " / ".join(names) if all(names) else None
    season, episode = _int(season), numbers[0] if numbers else None
    if not series_imdb or season is None or not episode:
        return None
    try:
        orders = tvmaze_orders(series_imdb, tvmaze_dir, online)
    except Exception:
        orders = None
    if orders:
        if order == "dvd" and orders.get("dvd"):
            for e in orders["dvd"]:
                if e.get("season") == season and e.get("number") == episode:
                    emb = (e.get("_embedded") or {}).get("episodes") or []
                    name = e.get("name") or (emb[0].get("name") if emb else None)
                    if name:
                        return name
        for e in orders.get("aired") or []:
            if e.get("season") == season and e.get("number") == episode and e.get("name"):
                return e["name"]
    try:
        con = imdb_open(imdb_dir or default_imdb_dir(), allow_download=False, log=lambda *a: None)
    except Exception:
        con = None
    if con is not None:
        try:
            r = con.execute("SELECT title FROM episodes WHERE parent=? AND season=? AND episode=?",
                            (int(series_imdb[2:]), season, episode)).fetchone()
            if r and r[0] and not re.fullmatch(r"Episode #?[\d.]+", r[0]):
                return r[0]
        except Exception:
            pass
        finally:
            con.close()
    return None


def series_of(con, h):
    """A disc's series IMDb id, from your library (its match, or the id in your confirmed answer)."""
    r = con.execute("SELECT imdb_id, truth, kind FROM discs WHERE hash=?", (h,)).fetchone()
    if not r:
        return None
    m = re.search(r"\{imdb-(tt\d+)\}", r["truth"] or "")
    return (m.group(1) if m else None) or r["imdb_id"]


def episode_numbers(value):
    """The episodes a label or TheDiscDB says a title holds, as numbers: 5, "5", "1-2", "11 - 12",
    "1-E2", "1 & 2", "1, 2, 3". [] for anything else ("1-2 + 3 OVA's")."""
    s = str(value if value is not None else "").strip()
    if re.fullmatch(r"\d+", s):
        return [int(s)] if int(s) else []
    m = re.fullmatch(r"[Ee]?(\d+)\s*[-–]\s*[Ee]?(\d+)", s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return list(range(a, b + 1)) if a and 0 < b - a < 50 else []
    parts = re.split(r"\s*[,&+]\s*", s)
    return [int(p) for p in parts] if len(parts) > 1 and all(p.isdigit() and int(p) for p in parts) else []


def episode_value(value):
    """An episode as it's kept: a number, or text for several ("1-2", "1, 3"). None for nonsense."""
    n = episode_numbers(value)
    if len(n) < 2:
        return n[0] if n else None
    return "%d-%d" % (n[0], n[-1]) if n == list(range(n[0], n[-1] + 1)) else ", ".join(map(str, n))


def set_aside_specials(titles, specials, regular_runtimes):
    """Titles that are a season's special rather than an episode: SHERLOCK DISC 2's 55-minute
    unaired pilot and 32-minute "Unlocking Sherlock" are listed with those runtimes, while the
    episodes run 90. A title within a few minutes of a special, and well off the episodes'
    length, becomes an extra under the special's name. Returns the titles changed."""
    rts = sorted(r for r in regular_runtimes if r)
    typical = rts[(len(rts) - 1) // 2] if rts else 0
    changed, used = [], set()
    for t in [t for t in titles if t.get("role") == Role.EPISODE]:
        m = t["duration"] / 60.0
        if typical and abs(m - typical) <= 0.15 * typical:
            continue                                  # episode-length: an episode
        for sp in specials:
            rt = sp.get("runtime")
            # a special listed at the episodes' own length (often just the time slot) says nothing
            if not rt or (typical and abs(rt - typical) <= 0.15 * typical):
                continue
            if sp.get("name") not in used and abs(m - rt) <= max(2, 0.06 * rt):
                t["role"], t["special_name"] = Role.EXTRA, sp["name"]
                t["note"] = "the special \"%s\" (%d min)" % (sp["name"], rt)
                used.add(sp["name"])
                changed.append(t)
                break
    if changed:
        number_episodes(titles)
    return changed


def place_disc(lengths, runtimes, start):
    """Where in the season a disc's episodes sit. lengths: the disc's episode titles in seconds,
    in disc order; runtimes: the season's listed runtimes in minutes. A title may hold two
    listed episodes (a two-part finale stored as one title). Starting near `start` (the
    same-count-per-disc guess), returns (first index, [episodes per title], cost) with the best
    match of relative lengths, or None. Listed runtimes are usually the time slot (60), so
    only the lengths relative to the disc's own typical episode are compared."""
    if not lengths or not runtimes:
        return None
    typ_disc = sorted(lengths)[(len(lengths) - 1) // 2]
    typ_list = sorted(r for r in runtimes if r)[len(runtimes) // 2] if any(runtimes) else 0
    if not typ_disc or not typ_list:
        return None
    rel = [x / typ_disc for x in lengths]
    q = [(r or typ_list) / typ_list for r in runtimes]

    def walk(s):
        cost, widths, j = 0.0, [], s
        for r in rel:
            if j >= len(q):
                return None
            one = abs(r - q[j])
            two = abs(r - q[j] - q[j + 1]) if j + 1 < len(q) else 99
            if two + 0.25 < one:              # clearly two episodes' worth
                widths.append(2); cost += two; j += 2
            else:
                widths.append(1); cost += one; j += 1
        return cost, widths

    best = None
    for s in range(len(q)):
        w = walk(s)
        if w is None:
            continue
        cost = w[0] + 0.05 * abs(s - start)   # equal fits: stay with the counting guess
        if best is None or cost < best[2]:
            best = (s, w[1], cost)
    return best


DVD_MINUTES = 180      # a dual-layer DVD usually holds about 3 hours of episodes


def _name_key(text):
    """Letters only, CamelCase split, without episode-number prefixes: 'EP10 HeartOfGold' ->
    'heartofgold'; 'FEATURE_EP_01' -> '' (no name in it)."""
    t = re.sub(r"(?i)^(FEATURE_)?EP(ISODE)?[ _]*\d*[ _]*", "", text or "")
    return re.sub(r"[^a-z]", "", t.lower())


def match_episode_names(hints, seq):
    """{title position: episode} where a disc name clearly names one episode: the name is in
    the episode's title (OBJECTINSPACE in Objects in Space) or spells it as an abbreviation
    (MESG = The Message). Ambiguous or reused matches are dropped."""
    out, used = {}, {}
    for i, h in enumerate(hints):
        k = _name_key(h)
        if len(k) < 4:
            continue
        hits = []
        for e in seq:
            n = re.sub(r"[^a-z]", "", (e.get("name") or "").lower())
            n2 = re.sub(r"^the", "", n)
            sub = re.compile(".*".join(map(re.escape, k)))
            if k in n or n2.startswith(k[:6]) and sub.search(n) or (sub.search(n2) and n2[:1] == k[:1]):
                hits.append(e)
        if len(hits) == 1:
            e = hits[0]
            if id(e) in used:                 # two names for one episode: trust neither
                out.pop(used[id(e)], None)
                continue
            used[id(e)] = i
            out[i] = e
    return out


def _menu_key(text):
    """A menu's words for an episode, letters and digits only, the menu's own number off the front
    ("3Hothead", "MISSING 9. Forget Me Not" keeps its stray word: _menu_score looks inside)."""
    # (numbers and marks up to the first letter, one number among them at least: one run, not a repeated group,
    # which a long run of digits would split every which way before giving up, as code scanning found)
    t = re.sub(r"^(?=[\W\d]*\d)[\W\d]*(?=[^\W\d_])", "", text or "")
    t = re.sub(r"\bvs\b\.?", "versus", t.lower())           # (Chuck vs. the Ring, Chuck Versus the Ring)
    return re.sub(r"[^a-z0-9]", "", t)


NAME_COMMON_SHARE = 0.1    # an opening this many of a show's names share says nothing of which it is
NAME_COMMON_WORDS = 6


def name_commons(names):
    """The openings a show's episode names share, as runs of words: Friends' "the one with", "the
    one where"; Chuck's "chuck versus the". A lone "the" or "a" is no such thing: too little to matter,
    and part of a name as often as not."""
    split = [re.findall(r"[a-z0-9']+", re.sub(r"\bvs\b\.?", "versus", (n or "").lower())) for n in names]
    counts = {}
    for words in split:
        for k in range(1, min(len(words), NAME_COMMON_WORDS + 1)):      # (never a whole name)
            counts[tuple(words[:k])] = counts.get(tuple(words[:k]), 0) + 1
    least = max(3, NAME_COMMON_SHARE * len(names))
    return {p for p, n in counts.items() if n >= least and not (len(p) == 1 and p[0] in ("the", "a", "an"))}


def _name_parts(name, commons):
    """(an episode name's common opening, the rest), each as _menu_key has it."""
    words = re.findall(r"[a-z0-9']+", re.sub(r"\bvs\b\.?", "versus", (name or "").lower()))
    k = max((k for k in range(1, len(words)) if tuple(words[:k]) in commons), default=0)
    squash = lambda w: re.sub(r"[^a-z0-9]", "", "".join(w))
    return squash(words[:k]), _menu_key(" ".join(words[k:]))


def _past_opening(reading, opening):
    """A reading without the common opening it starts with, or has after stray words: what's after
    the last letters matching it, misreadings and all. As it was, when it doesn't have it (a menu
    may leave it off: "The Prom Video")."""
    if not opening:
        return reading
    sm = difflib.SequenceMatcher(None, opening, reading, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size]
    if sum(b.size for b in blocks) < 0.7 * len(opening):
        return reading
    return reading[blocks[-1].b + blocks[-1].size:]


def _menu_score(reading, name, commons=()):
    """How well a menu's words read as an episode's name, 0 to 1, by the part of the name that's its
    own (commons: name_commons; "The One with the Prom Video" is "the Prom Video"; a reading of the
    opening alone, a wrapped name's first line, names nothing): the whole of that; or its start, a
    wrapped name's first line ("Kommandant" for Kommandant of the Year); or it inside words read
    around it, off a thumbnail ("MISSING 9. Forget Me Not", "play domestic pilot"). A few letters
    leave little to go on: one wrong in five, no more ("Ring" isn't "King")."""
    opening, n = _name_parts(name, commons)
    r = _past_opening(_menu_key(reading), opening)
    if not n or not r:
        return 0.0
    if r == n:
        return 1.0
    if len(r) < 3:
        return 0.0
    ratio = lambda a, b: difflib.SequenceMatcher(None, a, b).ratio()
    best = ratio(r, n)
    if len(n) > len(r) >= 6:
        best = max(best, ratio(r, n[:len(r)]) * 0.95)
    if len(r) > len(n) >= 4:
        best = max(best, max(ratio(r[i:i + len(n)], n) for i in range(len(r) - len(n) + 1))
                   * (0.95 if len(n) >= 8 else 0.85))
    return best if len(n) >= 6 or best >= 0.8 else 0.0


MENU_NAME_FLOOR = 0.72     # a menu's words this close to an episode's name: may be it
MENU_NAME_SURE = 0.85      # and this close: it is, whatever its neighbours


PLAY_ALL_PART_MIN = 600     # shorter than this, a Play All's title isn't an episode (a page of ads, of scenes)


def play_all_order(titles, runs):
    """The order of a disc's episodes by its Play All, no reading needed: {"order": title numbers,
    "seconds": theirs, "twins": {title: titles of the same video}}, or None. titles: parse_dvd's.
    runs: what the disc's program plays on after what (dvdvm), each [first, then, ...]; a title in
    a run may hold others, by its cells. Psych S1 D3's: title 4 (its cells: 1, 2, 3), then 14 (the
    video of 12, the one the menu's button plays) and 5."""
    num = lambda t: int(t["id"].split()[1])
    cells = {num(t): content_cells(t["segments"]) for t in titles if t.get("segments")}
    seconds = {num(t): t["duration"] for t in titles}
    long_enough = {n for n in cells if seconds[n] >= PLAY_ALL_PART_MIN}
    twins = {a: sorted(b for b in long_enough if b != a and cells[b] == cells[a]) for a in long_enough}

    def parts(n):
        """The titles a title holds, in its order; one of each video."""
        whole, found, seen = cells.get(n) or (), [], set()
        for m in sorted(long_enough):
            if len(cells[m]) < len(whole) and set(cells[m]) <= set(whole) and cells[m] not in seen:
                seen.add(cells[m])
                found.append((whole.index(cells[m][0]), m))
        return [m for _, m in sorted(found)]

    def expanded(run):
        out = []
        for n in run:
            for m in parts(n) or [n]:
                if m in long_enough and m not in out:
                    out.append(m)
        return out

    orders = [expanded(r) for r in runs] + [expanded([n]) for n in sorted(long_enough)]
    best = max(orders, key=len, default=[])
    if len(best) < 2:
        return None
    return {"order": best, "seconds": [seconds[n] for n in best],
            "twins": {str(n): v for n, v in twins.items() if v}}


def play_titles_order(titles, runs=()):
    """The order of a disc's episodes by its Play All, by its titles' ids (a Blu-ray's playlists): the
    same as play_all_order's ({"order", "seconds", "twins"}), or None. titles: the scan's (a Play All
    among them carries its "parts", in its order). runs: what the disc's programs play on after what,
    each [first, then, ...] (a Blu-ray's menu buttons, hdmv-menus' "then": Chuck's PLAY ALL plays its
    first episode's own playlist and goes on to the next, no Play All playlist of its own); a Play All
    in one is its parts. The longest run of titles long enough to be episodes."""
    seconds = {t["id"]: t.get("duration") or 0 for t in titles}
    parts = {t["id"]: list(t.get("parts") or []) for t in titles if t.get("role") == Role.PLAY_ALL}
    # (not what the scan knows isn't an episode: the menu's loop, Chuck's 00120, 78 minutes of its backdrop)
    not_one = {t["id"] for t in titles if t.get("role") in (Role.LOOP, Role.JUNK, Role.MENU, Role.DUPLICATE, Role.PLAY_ALL, Role.DECOY, Role.SEGMENT)}
    long_enough = lambda n: seconds.get(n, 0) >= PLAY_ALL_PART_MIN and n not in not_one

    def expanded(run):
        out = []
        for n in run:
            for m in parts.get(n) or [n]:
                if long_enough(m) and m not in out:
                    out.append(m)
        return out
    orders = [expanded(r) for r in runs] + [expanded([p]) for p in sorted(parts)]
    best = max(orders, key=len, default=[])
    if len(best) < 2:
        return None
    return {"order": best, "seconds": [seconds[n] for n in best], "twins": {}}


def menu_play_order(readings, play):
    """Readings in a Play All's order, for menu_episodes: those it plays first ("in_play"), by the
    button of the same video if it's a twin that plays (Psych S1 D3's 14, the button playing 12), a
    title it plays that has no reading added with no words, to be found by its place; the rest after."""
    if not play:
        return list(readings)
    by_title = {r["title"]: r for r in readings}
    twins = {int(k) if str(k).isdigit() else k: v for k, v in (play.get("twins") or {}).items()}
    ordered, used = [], set()
    for n, seconds in zip(play["order"], play["seconds"]):
        t = next((x for x in [n] + twins.get(n, []) if x in by_title and x not in used), None)
        if t is not None:
            used.add(t)
            ordered.append(dict(by_title[t], in_play=True))
        elif not any(x in by_title for x in twins.get(n, [])):
            ordered.append({"title": n, "text": "", "seconds": seconds, "bonus": False, "kind": None, "in_play": True})
    return ordered + [r for r in readings if r["title"] not in used]


def _menu_run(scores, numbers):
    """The best assignment of readings to episodes in order, one each: (total, [(reading,
    episode position, score)]). Episodes next to each other count for more, as do readings carrying
    an episode's own number: of two similar names, the one beside its neighbours."""
    states = {-1: (0.0, [])}
    for i, row in enumerate(scores):
        new = dict(states)
        for last, (total, picks) in states.items():
            for j in range(last + 1, len(row)):
                if row[j] < MENU_NAME_FLOOR:
                    continue
                t = total + row[j] + (0.25 if picks and j == last + 1 else 0) + (0.05 if numbers[i][j] else 0)
                if j not in new or t > new[j][0]:
                    new[j] = (t, picks + [(i, j, row[j])])
        states = new
    return max(states.values(), key=lambda x: x[0])


def _joined_episodes(eps, texts):
    """eps, with two neighbours made one where some reading names both as one button does
    ("PILOT / LAST BABY PROOFING STANDING", OCR often dropping the slash): {"number": "1-2", "name":
    "Pilot / Last Baby Proofing Standing"}. Length doesn't come into it: two short episodes may be as
    long as one (TheDiscDB's Aaahh!!! Real Monsters). A reading closer to one name alone isn't both."""
    ratio = lambda a, b: difflib.SequenceMatcher(None, a, b).ratio()
    keys = [(t, _menu_key(t)) for t in texts if t]
    out, i = [], 0
    while i < len(eps):
        pair = eps[i:i + 2]
        said = None
        if len(pair) == 2 and pair[1]["number"] == pair[0]["number"] + 1:
            whole = _menu_key("%s %s" % (pair[0]["name"], pair[1]["name"]))
            for text, r in keys:
                if len(r) >= 0.7 * len(whole):
                    q = ratio(r, whole)
                    if q >= MENU_NAME_SURE and q > max(ratio(r, _menu_key(e["name"])) for e in pair):
                        said = text
                        break
        if said is None:
            out.append(eps[i])
            i += 1
        else:
            runtimes = [e.get("runtime") for e in pair]
            out.append(dict(pair[0], number="%d-%d" % (pair[0]["number"], pair[1]["number"]),
                            name=(" & " if "&" in said else " / ").join(e["name"] for e in pair),
                            runtime=sum(runtimes) if all(runtimes) else None))
            i += 2
    return out


def numbered_episodes(readings, orders, season, order="aired"):
    """Each reading's episode by the number the disc's own files give it ("number"): the same answer as
    menu_episodes, each "by": "disc", the name from the show's list. What was read off the menu (its
    art, by OCR) only checks it's the right show: None if most of what was read isn't that episode's
    name, or the list doesn't have them, for menu_episodes and a search by name to take over."""
    pool = (orders or {}).get("dvd") if order == "dvd" and (orders or {}).get("dvd") else (orders or {}).get("aired")
    eps = {e["number"]: e for e in pool or [] if e.get("season") == season and e.get("number") is not None and e.get("name")}
    numbered = [(i, r) for i, r in enumerate(readings) if r.get("number") is not None]
    if not numbered or any(r["number"] not in eps for _, r in numbered):
        return None
    commons = name_commons([e["name"] for e in eps.values()])
    said = [(r, eps[r["number"]]) for _, r in numbered if re.sub(r"^\W*\d+\W*", "", r.get("text") or "")]
    agree = sum(1 for r, e in said if _menu_score(r["text"], e["name"], commons) >= MENU_NAME_SURE)
    if said and 2 * agree <= len(said):
        return None
    return {"season": season, "picks": {i: {"season": season, "number": r["number"], "name": eps[r["number"]]["name"],
                                            "score": 1.0, "by": "disc"} for i, r in numbered}}


def menu_episodes(readings, orders, season=None, order="aired"):
    """Which episode each menu reading names: {"season": the season found, "picks": {index:
    {"season", "number", "name", "score", "by"}}}, or None. readings: [{"text", "seconds", "bonus",
    "switch", "only_kind"}], in the menus' order (a number may be "1-2": _joined_episodes); the show's whole list searched, a run within one season
    taken, a hint of the season (season) only settling a tie. Fuzzy, for OCR's sake. A reading
    the run missed, between two it found with as many episodes between them, is the episode in its
    place ("by": "neighbours"), if long enough for one. Readings a Play All puts in order (in_play:
    menu_play_order) reach further, to the run's two ends, each taking the episode at its place ("by":
    "play-all"), unless a name it's sure of disagrees with that order. Bonus materials are nobody's
    episode, and nor is anything far shorter than the season's episodes (a deleted scene, named for
    its episode)."""
    if order == "dvd" and (orders or {}).get("dvd"):
        pool = (orders or {}).get("dvd")
    else:
        pool = (orders or {}).get("aired") or []
    by_season = {}
    for e in pool:
        if e.get("season") and e.get("number") is not None and e.get("name"):
            by_season.setdefault(e["season"], []).append(e)
    usable = [i for i, r in enumerate(readings) if not (r.get("bonus") or r.get("switch") or r.get("only_kind") or r.get("only_cut"))]
    if not usable or not by_season:
        return None
    commons = name_commons([e["name"] for eps in by_season.values() for e in eps])
    best = None
    for s, eps in sorted(by_season.items()):
        eps = sorted(eps, key=lambda e: e["number"])
        known = sorted(e["runtime"] for e in eps if e.get("runtime"))
        least = 0.5 * 60 * known[len(known) // 2] if known else 0
        eps = _joined_episodes(eps, [readings[i].get("text") for i in usable])

        def fits(i):
            return (readings[i].get("seconds") or least) >= least
        scores = [[_menu_score(readings[i].get("text"), e["name"], commons) if fits(i) else 0.0 for e in eps]
                  for i in usable]
        numbers = [[(re.match(r"\W*(\d+)", readings[i].get("text") or "") or [0, ""])[1] == str(e["number"]) for e in eps]
                   for i in usable]
        total, picks = _menu_run(scores, numbers)
        if not picks:
            continue
        rank = (total + (0.1 if s == season else 0), s == season)
        if best is None or rank > best[0]:
            best = (rank, s, eps, picks, scores, fits)
    if best is None:
        return None
    _, s, eps, run, scores, fits = best
    # one weak match alone says nothing of a whole show
    if len(run) == 1 and run[0][2] < MENU_NAME_SURE:
        return None
    entry = lambda j, score, by: {"season": s, "number": eps[j]["number"], "name": eps[j]["name"],
                                  "score": round(score, 3), "by": by}
    out = {usable[a]: entry(j, q, "name") for a, j, q in run}
    taken = {j for _, j, _ in run}
    # out of the run: the disc's own order isn't the list's; sure of the name all the same
    disagrees = False
    for a, i in enumerate(usable):
        if i in out:
            continue
        j = max(range(len(eps)), key=lambda k: scores[a][k])
        if scores[a][j] >= MENU_NAME_SURE and j not in taken:
            out[i] = entry(j, scores[a][j], "name")
            taken.add(j)
            disagrees = disagrees or bool(readings[i].get("in_play"))
    placed = lambda i: "play-all" if readings[i].get("in_play") else "neighbours"
    # between two neighbours, as many readings as episodes: each in its place
    for (a, ja, _), (b, jb, _) in zip(run, run[1:]):
        if b - a == jb - ja > 1:
            for k in range(1, b - a):
                i = usable[a + k]
                if i not in out and fits(i) and ja + k not in taken and (readings[i].get("seconds") or 0):
                    out[i] = entry(ja + k, scores[a + k][ja + k], placed(i))
                    taken.add(ja + k)
    # before the run's first and after its last: the Play All says who's there
    if not disagrees:
        first, j0, _ = run[0]
        last, j1, _ = run[-1]
        for a, j in [(first - k, j0 - k) for k in range(1, first + 1)] + \
                [(last + k, j1 + k) for k in range(1, len(usable) - last)]:
            i = usable[a]
            if 0 <= j < len(eps) and i not in out and readings[i].get("in_play") and fits(i) and j not in taken:
                out[i] = entry(j, scores[a][j], "play-all")
                taken.add(j)
    return {"season": s, "picks": out}


def show_episodes(imdb_id, tvmaze_dir=None, online=True, imdb_dir=None):
    """A show's episodes, for reading its menus by: TVmaze's lists (tvmaze_orders' shape), else
    IMDb's. None when neither knows it."""
    if not imdb_id:
        return None
    try:
        orders = tvmaze_orders(imdb_id, tvmaze_dir, online)
    except Exception:
        orders = None
    if orders and orders.get("aired"):
        return orders
    try:
        con = imdb_open(imdb_dir or default_imdb_dir(), allow_download=False, log=lambda *a: None)
        rows = con.execute("SELECT season, episode, title, runtime FROM episodes WHERE parent=?",
                           (int(imdb_id[2:]),)).fetchall()
    except Exception:
        return None
    seq = [{"season": s, "number": e, "name": t, "runtime": r} for s, e, t, r in rows]
    return {"aired": seq, "dvd": None} if seq else None


MENU_SHOW_NAMES = 3        # names a menu must share with a show to say it's that show


def shows_by_episodes(con, readings):
    """The show a menu's words name, nothing else having said: IMDb's episodes searched, across
    every show, for each reading's longest word; a show with several of them is then read through
    properly (menu_episodes). The best candidate: {imdb_by_id's, "season", "named"}, with at least
    MENU_SHOW_NAMES names in one season, and clearly the best (a tie, a remake and its original say
    nothing, unless one's far the better known); else None."""
    usable = [r for r in readings if not (r.get("bonus") or r.get("switch") or r.get("only_kind")) and r.get("text")]
    words = {}
    for i, r in enumerate(usable):
        long = re.findall(r"[a-z]{5,}", (r["text"] or "").lower())
        if long:
            words[i] = max(long, key=len)
    if len(set(words.values())) < MENU_SHOW_NAMES:
        return None
    unique = sorted(set(words.values()))
    rows = con.execute("SELECT parent, title FROM episodes WHERE " + " OR ".join(["title LIKE ?"] * len(unique)),
                       ["%" + w + "%" for w in unique]).fetchall()
    hits = {}
    for parent, title in rows:
        low = (title or "").lower()
        for w in unique:
            if w in low:
                hits.setdefault(parent, set()).add(w)
    shows = sorted((p for p, h in hits.items() if len(h) >= MENU_SHOW_NAMES), key=lambda p: -len(hits[p]))[:15]
    found = []
    for parent in shows:
        eps = con.execute("SELECT season, episode, title, runtime FROM episodes WHERE parent=?", (parent,)).fetchall()
        got = menu_episodes(usable, {"aired": [{"season": s, "number": e, "name": t, "runtime": m} for s, e, t, m in eps],
                                     "dvd": None})
        named = [p for p in (got or {"picks": {}})["picks"].values() if p["by"] == "name"]
        if len(named) < MENU_SHOW_NAMES:
            continue
        cand = imdb_by_id(con, tt(parent))
        if not cand or cand["kind"] != "tv":
            continue
        votes = (con.execute("SELECT votes FROM ratings WHERE id=?", (parent,)).fetchone() or [0])[0] or 0
        found.append((len(named), round(sum(p["score"] for p in named), 1), votes,
                      dict(cand, season=got["season"], named=len(named), why="its menus name its episodes")))
    found.sort(key=lambda x: x[:3], reverse=True)
    if not found:
        return None
    if len(found) > 1 and found[1][:2] == found[0][:2] and found[0][2] < 5 * found[1][2]:
        return None
    return found[0][3]


def tvmaze_season_guess(orders, season, disc, lengths, name_order="aired", fmt=None, hints=None, before=None):
    """Episode guess for a disc from TVmaze: placed by DVD order when TVmaze has one, named
    by the order asked for (Plex uses aired order unless you change the show's setting).
    lengths: the disc's episode titles (seconds) in disc order; fmt "DVD" lets a short disc
    (a set's last) be told from a full one."""
    if not orders or not season or not lengths:
        return None
    regular = lambda e: e.get("season") == season and e.get("number") is not None
    if orders.get("dvd"):
        seq = [e for e in orders["dvd"] if regular(e)]
        src = "TVmaze DVD order"
    else:
        seq = [e for e in orders.get("aired") or [] if regular(e)]
        src = "TVmaze aired order"
    seq.sort(key=lambda e: e["number"])
    if not seq:
        return None
    runtimes = [e.get("runtime") for e in seq]
    typ = sorted(r for r in runtimes if r)[len([r for r in runtimes if r]) // 2] if any(runtimes) else 60
    units = [(r or typ) / typ for r in runtimes]            # a two-hour episode counts twice
    typ_disc = sorted(lengths)[(len(lengths) - 1) // 2]
    this_disc = sum(round(x / typ_disc) or 1 for x in lengths)
    per_disc = this_disc
    if fmt == "DVD":                    # a full DVD of hour-long episodes holds about 4
        per_disc = max(per_disc, int(DVD_MINUTES // max(1, typ_disc / 60)))
    notes = []
    known = before is not None
    first, before = 0, (before if known else (disc - 1) * per_disc if disc else 0)
    while first < len(seq) and sum(units[:first]) + 0.5 < before:
        first += 1
    if known:
        notes.append("the earlier discs of this set in your case files hold %d episodes" % before)
    elif first + len(lengths) > len(seq) or (disc and disc > 1 and this_disc < per_disc
                                             and first + len(lengths) >= len(seq) - 1):
        last = max(0, len(seq) - len(lengths))
        if last != first:
            notes.append("a shorter last disc: the season's last episodes")
        first = last
    placed = place_disc(lengths, runtimes, first)
    if placed:
        if placed[0] != first:
            notes.append("placed by episode lengths")
        first, widths = placed[0], placed[1]
    else:
        widths = [1] * len(lengths)
    if first + sum(widths) > len(seq):   # a long title read as two at the season's end
        widths = [1] * len(lengths)
    def name(entries):
        if name_order == "dvd" or not orders.get("dvd"):
            code = naming.episode_code(season, [e["number"] for e in entries])
        else:                          # the aired episode(s) each DVD entry holds
            aired = [a for e in entries for a in (e.get("_embedded") or {}).get("episodes") or []]
            code = naming.episode_code(season, [a.get("number") for a in aired if a.get("season") == season]) \
                or naming.episode_code(season, [e["number"] for e in entries])
        return "%s %s" % (code, " / ".join(e.get("name") or "" for e in entries))

    placed_entries, j = [], first
    for w in widths:
        entries = seq[j:j + w]
        j += w
        if not entries:
            break
        placed_entries.append(entries)
    # The disc's own playlist names may spell the episode out (EP10 HeartOfGold, EP13_Mesg):
    # where one clearly matches an episode of the season, that beats counting and order
    by_name = {i: e for i, e in match_episode_names(hints or [], seq).items() if i < len(placed_entries)}
    if by_name:
        notes.append("%d matched by the disc's own playlist names" % len(by_name))
        # the rest take this disc's other episodes, in order, skipping the ones matched by name
        taken = {id(e) for e in by_name.values()}
        pool = [e for es in placed_entries for e in es if id(e) not in taken]
        out = []
        for i, es in enumerate(placed_entries):
            if i in by_name:
                out.append([by_name[i]])
            else:
                n = len(es)
                out.append(pool[:n] or es)
                pool = pool[n:]
        placed_entries = out
    guess = [name(entries) for entries in placed_entries]
    if 2 in widths:
        notes.append("a long title holds two episodes")
    named = "DVD order" if name_order == "dvd" and orders.get("dvd") else "aired order"
    return {"episodes_in_season": len(seq), "guess": guess, "source": src, "order": name_order,
            "has_dvd_order": bool(orders.get("dvd")),
            "note": "; ".join(["%s, named in %s" % (src, named)] + notes +
                              ([] if known else ["episodes on earlier discs are estimated; check the names"]))}


# --------------------------------------------------------------------------
# main pipeline
# --------------------------------------------------------------------------

def bonus_disc_sibling(con, query, own_hash):
    """SWISS_FAMILY_ROBINSON_BONUS: the film disc of the same set, already in your library under
    the same title (SWISS_FAMILY_ROBINSON), says what this bonus disc belongs to. Your confirmed
    answer first, else a confident match it recorded (with its IMDb id). Returns a truth string."""
    if con is None or not query:
        return None
    want = norm_title(query)
    found = None
    for label, truth, guess, imdb in con.execute(
            "SELECT label, truth, best_guess, imdb_id FROM discs WHERE hash != ? AND label IS NOT NULL", (own_hash,)):
        lp = parse_label(label) or {}
        if lp.get("bonus") or norm_title(lp.get("query") or "") != want:
            continue
        if truth:
            return truth
        if imdb and guess and not found:
            found = "%s {imdb-%s}" % (strip_tags(guess), imdb)
    return found


def bonus_disc_extras(titles):
    """A bonus disc holds no film and no episodes, whatever its titles' lengths look like (a
    49-minute documentary, 20-minute featurettes): all of it is extras."""
    for t in titles:
        if t["role"] in (Role.FEATURE, Role.VERSION, Role.EPISODE, Role.PART):
            t["role"], t["note"] = Role.EXTRA, "on the set's bonus disc"
            t.pop("episode_index", None)


def discdb_extras_disc(titles, hit):
    """A film's special-features disc (MY FAIR LADY DISC 2): TheDiscDB files it under the film and
    names its titles, but none is the main movie. Then nothing on it is the film, however long (a
    58-minute making-of is not My Fair Lady): every playable title is an extra, under TheDiscDB's
    name where it has one. Returns True when that's the case (titles changed)."""
    if str((hit or {}).get("type", "")).lower() != "movie" or not hit.get("titles"):
        return False
    items = {str(x.get("source") or "").lower(): x.get("item") or {} for x in hit["titles"]}
    if any(it.get("type") == Type.MAIN_MOVIE for it in items.values()) or not any(it.get("type") for it in items.values()):
        return False                     # the film is on it, or TheDiscDB hasn't sorted its titles
    for t in titles:
        if t["role"] in (Role.FEATURE, Role.VERSION, Role.EPISODE, Role.PART):
            it = items.get(t["id"].lower()) or {}
            t["role"] = Role.EXTRA
            t["note"] = "TheDiscDB: %s" % it["title"] if it.get("title") else "on the film's special-features disc"
            t.pop("episode_index", None)
    return True


# a TheDiscDB "Trailer" or "Other" named like an ad for something else, not this film's trailer
# (singular "Preview", "Promo", "Commercial", "TV Spot" are left alone: often this show's own
# episode preview or this film's own spot, which are extras worth keeping)
AD_RE = re.compile(r"\b(advert\w*|previews|commercials|sneak peeks|coming soon|also available|"
                   r"other (titles|releases|dvds?|blu-?rays?|movies|films))\b", re.I)


def discdb_promos(titles, hit, film=None, known_film=None):
    """Titles TheDiscDB files as a Trailer that are really ads for other releases: "Advertisement
    for other CBS DVDs", "Previews (...)", "Commercials", "Also available from"; and whatever it
    files as Other (logos, warnings, disclaimers: not extras). Made promos, which aren't ripped
    unless ticked. And its Trailers for other films, judged as a menu scan's page of trailers is
    (menus.other_films: film, this disc's film's name; known_film, core.known_film): Muppets from
    Space's DVD files The Dark Crystal, Labrynth and The Storyteller beside its own Theatrical Trailer
    and Teaser Trailer. Those are named as the menus' ads are, by the one namer (menus.ad_name: "The
    Dark Crystal"), in the hit's own item, so Edit titles and a rip go by it alike; TheDiscDB's words kept beside
    it ("discdb"). Returns the titles changed."""
    items = {str(x.get("source") or "").lower(): x.get("item") or {} for x in (hit or {}).get("titles") or []}
    changed, trailers = [], []
    for t in titles:
        clips = (t.get("clip_list") or "").split(",") if t.get("clip_list") else []
        keys = [t["id"].lower()] + ([clips[0].lower() + ".m2ts"] if len(clips) == 1 else [])
        m = re.fullmatch(r"Title (\d+)", t["id"])
        if m:
            keys += ["%02d" % int(m.group(1)), m.group(1)]
        it = next((items[k] for k in keys if items.get(k)), {})
        if t.get("role") in (Role.JUNK, Role.MENU, Role.LOOP, Role.SEGMENT, Role.PROMO):
            continue
        if it.get("type") == Type.PROMO and it.get("discdb"):      # (named already, the hit judged before)
            t["role"], t["note"] = Role.PROMO, "TheDiscDB: Trailer \"%s\", a trailer for another film" % it["discdb"]["title"]
            changed.append(t)
        elif it.get("type") == Type.TRAILER and AD_RE.search(it.get("title") or ""):
            t["role"], t["note"] = Role.PROMO, "TheDiscDB: %s \"%s\", which looks like an ad" % (it["type"], it["title"])
            changed.append(t)
        elif it.get("type") == Type.OTHER:
            t["role"], t["note"] = Role.PROMO, "TheDiscDB: Other" + (" \"%s\"" % it["title"] if it.get("title") else "")
            changed.append(t)
        elif it.get("type") == Type.TRAILER and it.get("title"):
            trailers.append((t, it))
    if film and trailers:
        from . import menus
        # (TheDiscDB's trailers as one page of them: the one rule every disc's trailers have, menus.other_films)
        ads = menus.other_films([{"key": t["id"], "name": it["title"], "page": ("thediscdb",),
                                  "names_film": known_film(it["title"]) if known_film else None}
                                 for t, it in trailers], film)
        for t, it in trailers:
            if t["id"] in ads:
                t["role"], t["note"] = Role.PROMO, "TheDiscDB: Trailer \"%s\", a trailer for another film" % it["title"]
                it.setdefault("discdb", {"type": it["type"], "title": it["title"]})
                it.update(type=Type.PROMO, title=menus.ad_name({"own": ads[t["id"]]}))
                changed.append(t)
    return changed


def discdb_roles(titles, hit):
    """TheDiscDB names the disc's main movie, so trust it over our length-based guess: other
    film-length titles become alternate versions (close in length) or extras, and an overlong
    one (a maximizer or seamless 'everything' playlist) is set aside. Returns what changed."""
    items = {str(x.get("source") or "").lower(): x.get("item") or {} for x in hit.get("titles") or []}
    mains = {k for k, it in items.items() if it.get("type") == Type.MAIN_MOVIE}

    def keys(t):
        ks = [t["id"].lower()]
        m = re.match(r"title (\d+)$", ks[0])
        if m:                                         # TheDiscDB numbers DVD titles "01", "04" ...
            ks += ["%02d" % int(m.group(1)), m.group(1)]
        clips = t.get("clip_list") or ""
        if clips and "," not in clips:
            ks.append(clips.lower() + ".m2ts")       # playlist of one clip
        return ks

    changed = []

    def named_extra(t, it):
        """A title TheDiscDB names as an extra (an outtake, a teaser...) that the scan set aside as
        too short to matter: it's an extra (Muppets from Space: outtakes of 10-40 seconds). An ad
        among them still becomes a promo, by its name (discdb_promos, after this). Other (a logo,
        a warning) isn't an extra: it stays set aside."""
        if it and it.get("type") not in (None, "", Type.MAIN_MOVIE, Type.EPISODE, Type.OTHER) and t["role"] == Role.JUNK:
            changed.append((t["id"], t["role"], Role.EXTRA))
            t["role"], t["note"] = Role.EXTRA, "TheDiscDB: %s" % (it.get("title") or it.get("type"))
            return True
        return False

    if not mains:
        # a series disc: the titles TheDiscDB lists as episodes are the episodes, whatever their
        # length (SHERLOCK_THE_ABOMINABLE_BRIDE: one 93-minute special, S00E09)
        for t in titles:
            it = next((items[k] for k in keys(t) if items.get(k)), None)
            if named_extra(t, it):
                continue
            if it and it.get("type") == Type.EPISODE and t["role"] != Role.EPISODE:
                if t["role"] == Role.DUPLICATE and (t.get("note") or "").startswith("same video as "):
                    # TheDiscDB names this copy: it becomes the episode, its twin the copy (Arrow S1 D1's 00071,
                    # the same clip as 00062: both episodes before, two rips of Honor Thy Father, one named Damaged)
                    twin = next((x for x in titles if x["id"] == t["note"][len("same video as "):]), None)
                    if twin and twin["role"] == Role.EPISODE:
                        changed.append((twin["id"], twin["role"], Role.DUPLICATE))
                        twin["role"], twin["note"] = Role.DUPLICATE, "same video as %s" % t["id"]
                changed.append((t["id"], t["role"], Role.EPISODE))
                t["role"], t["discdb_title"] = Role.EPISODE, it.get("title")
                t["note"] = "TheDiscDB: %s" % (it.get("title") or "episode")
            elif it and it.get("type") not in (None, "", Type.EPISODE) and t["role"] in (Role.EPISODE, Role.FEATURE, Role.VERSION):
                changed.append((t["id"], t["role"], Role.EXTRA))
                t["role"], t["note"] = Role.EXTRA, "TheDiscDB: %s" % (it.get("title") or it.get("type"))
        if changed:
            number_episodes(titles)
        return changed
    main_len = [t["duration"] for t in titles if any(k in mains for k in keys(t)) and t.get("duration")]
    if not main_len:
        return []
    for t in titles:
        ks = keys(t)
        listed = next((items[k] for k in ks if items.get(k)), None)     # entries TheDiscDB named
        if listed and listed.get("type") == Type.MAIN_MOVIE:
            t["discdb_title"] = listed.get("title")
            if t["role"] == Role.DUPLICATE and (t.get("note") or "").startswith("same video as "):
                # TheDiscDB names this copy: it becomes the feature, its twin the duplicate
                twin = next((x for x in titles if x["id"] == t["note"][len("same video as "):]), None)
                if twin:
                    changed.append((twin["id"], twin["role"], Role.DUPLICATE))
                    twin["role"], twin["note"] = Role.DUPLICATE, "same video as %s" % t["id"]
                    for x in titles:
                        if x is not t and x.get("note") == "same video as %s" % twin["id"]:
                            x["note"] = "same video as %s" % t["id"]
                        elif x is not t and twin["id"] in (x.get("note") or ""):
                            x["note"] = x["note"].replace(twin["id"], t["id"])
            if t["role"] not in (Role.FEATURE,):
                changed.append((t["id"], t["role"], Role.FEATURE))
                t["role"], t["note"] = Role.FEATURE, "TheDiscDB: main movie"
            continue
        if listed and t["role"] == Role.DUPLICATE and (t.get("note") or "").startswith("same video as "):
            twin = next((x for x in titles if x["id"] == t["note"][len("same video as "):]), None)
            if twin and not any(items.get(k) for k in keys(twin)):      # keep the copy TheDiscDB names
                changed.append((t["id"], Role.DUPLICATE, twin["role"]))
                t["role"], t["note"], twin["role"], twin["note"] = twin["role"], twin["note"], \
                    Role.DUPLICATE, "same video as %s" % t["id"]
                for x in titles:                                       # other copies point at the named one
                    if x is not t and x.get("note") == "same video as %s" % twin["id"]:
                        x["note"] = "same video as %s" % t["id"]
            continue
        if named_extra(t, listed):
            continue
        if t["role"] != Role.FEATURE:
            continue
        d = t.get("duration") or 0
        if listed:
            role, note = Role.EXTRA, "TheDiscDB: %s" % (listed.get("title") or listed.get("type") or "extra")
        elif any(abs(d - m) <= 0.1 * m for m in main_len):
            role, note = Role.VERSION, "film-length, but TheDiscDB's main movie is another title: likely an alternate version"
            ref = min((x for x in titles if any(k in mains for k in keys(x))),
                      key=lambda x: abs((x.get("duration") or 0) - d))
            what = version_label(t.get("video_info"), ref.get("video_info"))
            if what:
                t["edition"] = what
                note = "%s version of %s (TheDiscDB's main movie)" % (what.lower(), ref["id"])
        elif d > 1.5 * max(main_len):
            role, note = Role.JUNK, "much longer than TheDiscDB's main movie (maximizer or all-in-one playlist)"
        else:
            role, note = Role.EXTRA, "not TheDiscDB's main movie"
        changed.append((t["id"], t["role"], role))
        t["role"], t["note"] = role, note
    return changed


def edition_name(title, film):
    """The edition a title names beyond its film's name; None when it's just the film's name. Example: 'The Iron
    Giant: Signature Edition' -> 'Signature Edition'."""
    if not title:
        return None
    norm = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
    rest = title
    words = re.split(r"(\s*[:\-\u2013\u2014(]\s*)", title, maxsplit=1)
    if len(words) == 3 and norm(words[0]) == norm(film):
        rest = words[2].rstrip(") ")
    elif norm(title) == norm(film) or norm(title).startswith(norm(film)) and len(norm(title)) - len(norm(film)) < 3:
        return None
    rest = re.sub(r"[{}]", "", rest).strip()
    return rest or None


def editions(titles, film):
    """Two or more real features (theatrical + extended, say): give each a Plex edition so they
    don't overwrite each other: named from TheDiscDB when it knows, else by running time."""
    feats = [t for t in titles if t["role"] == Role.FEATURE]
    if len(feats) < 2:
        return {}
    out, seen = {}, set()
    for t in sorted(feats, key=lambda t: t.get("duration") or 0):
        others = [x for x in feats if x is not t]
        diff = version_label(t.get("video_info"), others[0].get("video_info")) if len(others) == 1 else None
        name = (edition_name(t.get("discdb_title"), film) or diff
                or "%d Minute Cut" % round((t.get("duration") or 0) / 60))
        if name.lower() in seen:
            name = "%s (%d min)" % (name, round((t.get("duration") or 0) / 60))
        seen.add(name.lower())
        out[t["id"]] = name
    return out


def identify(root, args):
    sample = load_sample(root)
    if sample:
        fmt = sample["format"]
        base = find_child(root, "BDMV" if fmt == "Blu-ray" else "VIDEO_TS") or root
        fp = {"hash": content_hash(sz for _, sz in sample["stream_files"]),
              "files": [tuple(x) for x in sample["stream_files"]],
              "newest_mtime": sample.get("newest_mtime")}
    else:
        fmt, base = detect_format(root)
        if not fmt:
            raise SystemExit("%s: no BDMV/STREAM or VIDEO_TS folder found" % root)
        fp = fingerprint(fmt, base)
        if not any(size for name, size in fp["files"] if fmt == "Blu-ray" or name.upper().endswith(".VOB")):
            # (a backup stopped before its video: the fingerprint of nothing, the same for every such folder, and
            # minutes spent unlocking video that isn't there -- said plainly instead, 2026-12-03)
            raise SystemExit(ui("{folder}: no video in it (a backup that didn't finish?)", folder=root))
    rep = {"path": root, "format": fmt, "tool_version": VERSION, "from_sample": bool(sample)}
    if sample and sample.get("truth"):
        rep["truth"] = sample["truth"]

    rep["content_hash"] = fp["hash"]
    rep["stream_files"] = len(fp["files"])
    rep["content_bytes"] = sum(size for _, size in fp["files"])
    rep["mastered"] = mastering_date(fp)

    # Your confirmed discs act as a private disc database (skipped when the input is a
    # disc rebuilt from evidence, so corpus scoring never grades a disc against its own answer).
    lib = getattr(args, "library", None)
    step("prints")
    personal = personal_lookup(lib, fp["hash"]) if lib is not None and not sample else None
    rep["labels"] = get_labels(lib, fp["hash"]) if lib is not None else {}   # yours: they name the rips
    # (the titles named each on its own -- yours, the menus' a scan hands in: a title made of two or more of them
    # is their Play All, never the film -- as_movie)
    named_ids = set(rep["labels"]) | set(getattr(args, "menu_named", None) or {})
    rep["personal_hit"] = personal

    index_errors = []
    index = discdb_index_open(getattr(args, "discdb_dir", None) or default_discdb_dir(),
                              allow_download=not args.offline, force=getattr(args, "discdb_update", False),
                              log=log, errors=index_errors)
    db = discdb_lookup(fp, repo=args.discdb_repo, index=index,
                       online=not args.offline and not personal and not getattr(args, "no_discdb_online", False))
    db["errors"] += index_errors
    if index is None and not args.discdb_repo:
        db["errors"].append("no TheDiscDB index yet (it downloads automatically when online)")
    rep["discdb"] = db
    rep["boxset"] = discdb_boxset(db["hit"], index, args.discdb_repo) if db["hit"] else None

    # structure
    step("scene")
    bd_meta = None
    try:
        if fmt == "DVD":
            s = parse_dvd(base)
            rep["provider"] = s["provider"] or None
            # the disc naming itself (searched like a Blu-ray's metadata title): InterActual's
            # disc.id, or the DVD's own text data
            name = interactual_name(root) or dvd_text_name(base)
            if name:
                bd_meta = {"names": [name], "toc": [], "thumbnails": []}
                rep["bd_meta"] = {"names": [name], "toc": []}
        else:
            s = parse_bluray(base)
            bd_meta = s["meta"]
            # and the names its menu files give themselves (Sony's project: "Muppets_From_Space"; Warner's header:
            # "Lord of the Rings, The Fellowship of the Ring"), searched as the disc's own names too: a label saying
            # nothing (LOGICAL_VOLUME_ID) or in shorthand (HP4, FOTR_PT1)
            from . import bdmenus
            for project in bdmenus.menu_file_titles(root):
                if project.lower() not in (n.lower() for n in bd_meta["names"]):
                    bd_meta = dict(bd_meta, names=list(bd_meta["names"]) + [project], project=bd_meta.get("project") or project)
            rep["bd_meta"] = {k: v for k, v in bd_meta.items() if k != "thumbnails"}
        titles = s["titles"]
        kind, obfuscated = classify(titles, fmt)
        if kind == "tv":
            apply_authoring_names(titles)
    except Exception as exc:
        titles, kind, obfuscated = [], "unknown", False
        rep["structure_error"] = str(exc)
    rep["kind"] = kind
    if kind in ("tv", "movie"):
        n_eps = sum(1 for t in titles if t.get("role") == Role.EPISODE)
        kind_vote(rep, kind, KIND_SOFT, "the structure: %d episode-length titles" % n_eps if kind == "tv"
                  else "the structure: a feature-length title")
    rep["playlist_obfuscation"] = obfuscated
    rep["discdb_roles"] = discdb_roles(titles, (db.get("hit") or {}))
    number_episodes(titles)
    rep["titles"] = [{k: v for k, v in t.items() if k not in ("segments", "in_play_all", "item_chapters", "play_order")}
                     for t in titles]
    # (the titles that may be one of its films: not one named as something else, nor read with no credits at all)
    # (named: yours, and the menus' word a scan hands in -- menu_named, scan.menu_named -- yours first)
    others = not_films(dict(getattr(args, "menu_named", None) or {}, **rep["labels"]), getattr(args, "credits_per_title", None))
    film_like = [t for t in titles if t["id"] not in others]
    apart = apart_titles(film_like)
    rep["films_apart"] = len(apart)
    rep["apart_ids"] = [t["id"] for t in apart]   # (which: the report's titles keep no segments to tell)

    eps = [t for t in titles if t["role"] == Role.EPISODE]
    feats = [t for t in titles if t["role"] == Role.FEATURE]
    facts = {"mastered": rep["mastered"]}
    if eps:
        facts["episode_minutes"] = round(sorted(t["duration"] for t in eps)[len(eps) // 2] / 60)
        facts["episode_count"] = len(eps)
    if feats:
        facts["feature_minutes"] = round(max(t["duration"] for t in feats) / 60)
        facts["feature_cuts"] = feature_cuts([t["duration"] for t in feats])
    commentary = any(a.get("kind") == "commentary" for t in titles if t["role"] in (Role.EPISODE, Role.FEATURE)
                     for a in t["audio"])
    facts["commentary_flagged"] = commentary
    rep["facts"] = facts

    # metadata
    step("clues")
    label = args.label or (sample.get("label") if sample else volume_label(root, wait=LABEL_WAIT))
    if not label and not sample and folder_label(root):
        # (a backup folder has no volume label: its name, MakeMKV naming its backups after the disc's -- GLADIATOR_2000;
        # searched by like any label, never the answer by itself)
        label = folder_label(root)
        rep["label_from"] = "folder"
        logger.info(i18n.log("no volume label: the folder's name read as one ({label})", label=label))
    rep["label"] = label
    rep["label_parsed"] = parse_label(label)
    cover = extract_cover(root, fmt, args.out or args.tmp_out, bd_meta) if not args.no_cover else None
    if cover:
        cover["saved"] = bool(args.out)
    rep["cover"] = cover
    # (a disc your case files or TheDiscDB name: its cover's words name nothing, read after it's shown --
    # scan.Scan.cover_words; the user's, 2026-12-11: a known disc shown at once)
    later = bool(personal or db["hit"])
    rep["cover_ocr"] = ocr(cover["image"]) if cover and cover.get("image") and not later else None
    rep["cover_ocr_later"] = bool(later and cover and cover.get("image"))
    # and what the disc's menus show, read when nothing else named it (menus.menu_phrases: the
    # app's second look; Rush Hour / Rush Hour 2's double feature, posters on its menu, no art)
    shown = [ph for ph in getattr(args, "menu_phrases", None) or [] if ph]
    if shown:
        rep["menu_ocr"] = shown
        rep["cover_ocr"] = (rep["cover_ocr"] or []) + [ph for ph in shown if ph not in (rep["cover_ocr"] or [])]
    # (read off pictures: searched loosely, a letter missed. Set here, the cover read: the facts
    # above came first, and had none)
    facts["cover_phrases"] = [ph[:60] for ph in rep["cover_ocr"] or []]

    # candidates
    queries = []
    lp = rep["label_parsed"]
    if bd_meta and bd_meta["names"]:
        bl = parse_label(bd_meta["names"][0])
        bl["maybe_truncated"] = False   # disc metadata titles are full names, not clipped labels
        queries.append((bl["query"], False))
        if lp and rep.get("label_from") == "folder":     # (a folder's name: searched too, the disc's own name leads)
            queries.append((lp["query"], True))
            lp = None
        lp = lp or bl
        if lp is not bl:
            for k in ("season", "disc"):
                lp[k] = lp.get(k) or bl.get(k)
    for name in (bd_meta or {}).get("names", [])[1:]:          # (its other names: a menu project's)
        q = parse_label(name).get("query")
        if q and (q, False) not in queries:
            queries.append((q, False))
    if lp and lp.get("query"):
        queries.append((lp["query"], lp["maybe_truncated"]))
    if lp and lp.get("alt_query"):
        queries.append((lp["alt_query"], lp["maybe_truncated"]))
    names = {q.lower() for q, _tr in queries if q}     # (the disc's own names: searched shorter if need be, below)
    for ph in rep["cover_ocr"] or []:
        queries.append((ph[:60], False))     # each phrase on its own: the title is one of them
    # A confirmed answer (your library or TheDiscDB) still goes through IMDb, so the rip
    # gets proper Plex names with the IMDb id.
    anchor = personal["truth"] if personal else None
    if not anchor and db["hit"]:
        h = db["hit"]
        anchor = h.get("title") or ""
        if h.get("year") and not re.search(r"\(\d{4}\)", anchor):
            anchor += " (%s)" % h["year"]
        seasons = [str((t.get("item") or {}).get("season")) for t in h.get("titles") or []
                   if (t.get("item") or {}).get("season")]
        if seasons:
            anchor += " S%s" % max(set(seasons), key=seasons.count)
    # what its menus' episodes say, where nothing confirmed has (scan.Scan.name_episodes): a show, not saved
    menu_answer = getattr(args, "menu_answer", None) if not anchor else None
    anchor = anchor or menu_answer
    if not anchor and lp and lp.get("bonus") and lib is not None and not sample:
        anchor = bonus_disc_sibling(lib, lp.get("query"), fp["hash"])
        if anchor:
            rep["bonus_of"] = anchor             # the set's film disc, from your library
    if anchor:
        pt = parse_truth(anchor)
        if pt["season"] is None and getattr(args, "menu_season", None):
            pt["season"] = args.menu_season       # (your answer named the show alone: its menus, the season)
        queries = [(pt["title"], False)]
        lp = dict(lp or {"raw": None, "side": None, "year": None},
                  season=pt["season"] if pt["season"] is not None else (lp or {}).get("season"),
                  disc=pt["disc"] or (lp or {}).get("disc"), query=pt["title"], maybe_truncated=False)
        facts["truth_year"] = pt["year"]
        if pt["title"] and db["hit"] and kind == "unknown":
            # (the disc's kind too, not only the search's: Gladiator 4K's structure says nothing
            # sure, TheDiscDB a film; the case card said "Disc")
            kind = rep["kind"] = "tv" if pt["season"] is not None else "movie"
            kind_vote(rep, kind, KIND_DECIDES, "TheDiscDB")
        if db["hit"] and str(db["hit"].get("type", "")).lower() in ("series", "tv", "show") and kind != "tv":
            kind = rep["kind"] = "tv"           # TheDiscDB files it under a series (a special's disc)
            kind_vote(rep, "tv", KIND_DECIDES, "TheDiscDB files it under a series")
            eps = [t for t in titles if t["role"] == Role.EPISODE]
            facts = {k: v for k, v in facts.items() if k != "feature_minutes"}
            if eps:
                facts["episode_minutes"] = round(sorted(t["duration"] for t in eps)[(len(eps) - 1) // 2] / 60)
                facts["episode_count"] = len(eps)
            rep["facts"] = facts
        hit_is_movie = db["hit"] and str(db["hit"].get("type", "")).lower() == "movie"
        if db["hit"] and discdb_extras_disc(titles, db["hit"]):
            kind = rep["kind"] = "movie"         # the film's extras disc: the film isn't on it
            kind_vote(rep, "movie", KIND_DECIDES, "TheDiscDB: the film's extras disc")
            rep["extras_disc"] = True
            facts = {k: v for k, v in facts.items() if k not in ("feature_minutes", "episode_minutes", "episode_count")}
            rep["facts"] = facts
            eps = []
        elif kind == "tv" and not pt["season"] and not pt["films"] and (hit_is_movie or personal) and as_movie(titles, named_ids):
            kind = "movie"                     # your answer / TheDiscDB say film: the "episodes" are reels
            kind_vote(rep, "movie", KIND_DECIDES, "your answer" if personal else "TheDiscDB")
            facts = movie_facts(titles, facts)
            rep["facts"] = facts
            rep["kind"] = kind
            eps = []
    # another disc of the same set (shared menu files) that you confirmed as a TV show: this one
    # is the same show, even if its structure looks like a film (Psych S1 D1's extended pilot)
    if lib is not None:
        step("old cases")
    rep["siblings"] = find_siblings(lib, fp, fp["hash"])
    # shared studio boilerplate (logos, warnings) also links unrelated discs, so the sibling's
    # show has to fit this disc's own label too (PSYCH and PSYCH; not ROBIN_HOOD_POT and Chuck)
    own = (lp or {}).get("query") or ""

    def fits(x):
        t = parse_truth(x["known_as"])
        same_label = x.get("label") and x["label"] == rep.get("label")
        return t.get("season") and t.get("title") and (same_label or (own and name_score(own, t["title"], False) >= 0.85))
    sib_tv = next((parse_truth(x["known_as"]) for x in rep["siblings"] if x.get("confirmed") and fits(x)), None)
    if sib_tv and not anchor and sib_tv.get("title"):
        rep["sibling_hint"] = sib_tv["title"]
        rep["sibling_season"] = sib_tv.get("season")
        queries.insert(0, (sib_tv["title"], False))
        if kind == "movie" and as_tv(titles):
            kind = rep["kind"] = "tv"
            kind_vote(rep, "tv", KIND_STRONG, "a disc of the same set you confirmed is a show's")
            number_episodes(titles)
            eps = [t for t in titles if t["role"] == Role.EPISODE]
            facts = {k: v for k, v in facts.items() if k != "feature_minutes"}
            facts["episode_minutes"] = round(sorted(t["duration"] for t in eps)[(len(eps) - 1) // 2] / 60)
            facts["episode_count"] = len(eps)
            rep["facts"] = facts
    if kind == "unknown" and lp and lp.get("season"):
        kind = rep["kind"] = "tv"          # structure unreadable, but the label names a season
        kind_vote(rep, "tv", KIND_STRONG, "the label names a season")
    if kind == "movie" and lp and lp.get("season") and not (anchor and pt.get("films")) and as_tv(titles):
        # the label (or your answer) names a season and disc: a TV disc whose two-hour
        # finale looked like a film
        kind = rep["kind"] = "tv"
        kind_vote(rep, "tv", KIND_STRONG, "the label names a season and disc")
        number_episodes(titles)
        eps = [t for t in titles if t["role"] == Role.EPISODE]
        facts = {k: v for k, v in facts.items() if k != "feature_minutes"}
        facts["episode_minutes"] = round(sorted(t["duration"] for t in eps)[(len(eps) - 1) // 2] / 60)
        facts["episode_count"] = len(eps)
        rep["facts"] = facts
    settled = credits_settled_type(args)
    if settled and not anchor and not db["hit"] and not (lp or {}).get("bonus"):
        # the title the disc's own credits named clearly says what the disc is, as your answer or
        # TheDiscDB's would: Merlin's Apprentice (2006), IMDb's mini-series, its two 92-minute parts
        # episodes, not a film's two cuts; the disc's titles must read that way too
        if settled in IMDB_TV_TYPES and kind != "tv" and as_tv(titles):
            kind = rep["kind"] = "tv"
            kind_vote(rep, "tv", KIND_STRONG, "the credits name a show")
            number_episodes(titles)
            eps = [t for t in titles if t["role"] == Role.EPISODE]
            facts = {k: v for k, v in facts.items() if k != "feature_minutes"}
            facts["episode_minutes"] = round(sorted(t["duration"] for t in eps)[(len(eps) - 1) // 2] / 60)
            facts["episode_count"] = len(eps)
            rep["facts"] = facts
            rep["kind_by"] = "credits"
        elif settled not in IMDB_TV_TYPES and kind == "tv" and as_movie(titles, named_ids):
            kind = rep["kind"] = "movie"
            kind_vote(rep, "movie", KIND_STRONG, "the credits name a film")
            facts = movie_facts(titles, facts)
            rep["facts"] = facts
            eps = []
            rep["kind_by"] = "credits"
    if (lp or {}).get("bonus"):
        bonus_disc_extras(titles)
        rep["extras_disc"] = True
        # search the title as a film or a show (a series has bonus discs too); no runtime to go by
        kind = "tv" if anchor and pt.get("season") is not None else "movie" if anchor else "unknown"
        rep["kind"] = "tv" if kind == "tv" else "movie"
        facts = {k: v for k, v in facts.items() if k not in ("feature_minutes", "episode_minutes", "episode_count")}
        rep["facts"] = facts
        eps = []
    dedup = []
    for q, tr in queries:
        if q and q.lower() not in (x[0].lower() for x in dedup):
            dedup.append((q, tr))
    queries = dedup
    rep["label_parsed"] = lp
    rep["search_queries"] = [q for q, _ in queries]
    key = args.tmdb_key or os.environ.get("TMDB_API_KEY")
    rep["candidates"] = []
    season = lp.get("season") if lp else None
    disc_no = lp.get("disc") if lp else None
    if (db["hit"] is None or anchor) and queries and not getattr(args, "no_imdb", False):
        try:
            step("files")
            con = imdb_open(args.imdb_dir, allow_download=not args.offline,
                            force=getattr(args, "imdb_update", False), log=log)
            if con is None:
                rep["imdb_note"] = "IMDb data not downloaded yet (run once without --offline)"
            else:
                with con:
                    exact = pt.get("imdb_id") if anchor else None
                    if anchor and not exact and db["hit"] and index is not None and db["hit"].get("path") \
                            and not pt.get("films"):
                        # TheDiscDB knows the film's IMDb id: no search for it (a search on the name
                        # can land on a same-titled making-of from the right year)
                        r = index.execute("SELECT imdb FROM posters WHERE folder=?", (os.path.dirname(os.path.dirname(
                            db["hit"]["path"].replace("\\", "/"))),)).fetchone()
                        exact = r[0] if r else None
                    picked = imdb_by_id(con, exact) if exact else None
                    if picked and db["hit"] and not personal and not pt.get("films"):
                        # (TheDiscDB's film by its IMDb id: named as the release's country does, discdb_film_name)
                        picked = dict(picked, name=discdb_film_name(db["hit"], picked["name"]))
                    if picked and menu_answer:
                        picked["why"] = "its menus name its episodes"
                    if anchor and pt.get("films"):
                        picked = collection_from_ids(con, pt["films"], titles, anchor, pt.get("extras"))
                    elif db["hit"] and not personal:
                        # a box-set disc: TheDiscDB names several different films on it
                        own = parse_label(rep.get("label")) or {}     # named after the label (ABBOTT_AND_COSTELLO)
                        film_imdb = None
                        if index is not None and db["hit"].get("path"):
                            r = index.execute("SELECT imdb FROM posters WHERE folder=?", (
                                os.path.dirname(os.path.dirname(db["hit"]["path"].replace("\\", "/"))),)).fetchone()
                            film_imdb = r[0] if r else None
                        picked = discdb_collection(con, titles, db["hit"], facts,
                                                   collection_name(own["query"]) if own.get("query") else None,
                                                   film_imdb) or picked
                    if not picked:
                        more = [(short, False) for q, tr in queries if q.lower() in names
                                and not named_like(con, q, tr, kind) for short in shorter_queries(q)]
                        queries += [m for m in more if m[0].lower() not in (q.lower() for q, _tr in queries)]
                        rep["search_queries"] = [q for q, _ in queries]
                    rep["candidates"] = [picked] if picked else imdb_candidates(con, queries, kind, facts)
                    if picked and picked.get("kind") == "movie" and kind == "tv" and anchor and not menu_answer \
                            and pt["season"] is None and not pt.get("films") and as_short_film(titles, picked):
                        # your answer or TheDiscDB a film, as_movie finding no feature-length title: it decides all
                        # the same, the title as long as the film its feature (Rudolph's special, 52 minutes on
                        # the disc, beside a 47-minute documentary: the structure's two "episodes")
                        kind = rep["kind"] = "movie"
                        kind_vote(rep, "movie", KIND_DECIDES, "your answer" if personal else "TheDiscDB")
                        facts = movie_facts(titles, facts)
                        rep["facts"] = facts
                        eps = []
                    if not rep["candidates"] and not anchor and lp and lp.get("short_query"):
                        # nothing for the whole label: try it without its short trailing code (_DES)
                        rep["candidates"] = imdb_candidates(con, [(lp["short_query"], False)], kind, facts)
                        rep["search_queries"].append(lp["short_query"])
                    if kind == "tv" and not anchor:
                        # a disc of short films looks like TV; a collection that explains the titles wins
                        # over a TV match it beats (tiny IMDb TV entries can look "confident")
                        coll = imdb_collection(con, queries, titles, facts)
                        top_tv = rep["candidates"][0]["score"] if rep["candidates"] else 0
                        if coll and (not is_probable(rep["candidates"]) or coll["score"] > top_tv):
                            rep["candidates"].insert(0, coll)
                    if kind == "tv" and not is_probable(rep["candidates"]) and not anchor:
                        longest = max((t["duration"] for t in titles
                                       if t.get("role") not in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE)), default=0)
                        if longest >= FEATURE_MIN * 0.75:
                            mf = dict(movie_facts(titles, facts), feature_minutes=round(longest / 60), feature_cuts=None)
                            mc = imdb_candidates(con, queries, "movie", mf)
                            tv_best = rep["candidates"][0]["score"] if rep["candidates"] else 0
                            # the film has to be about as long as the disc's longest title: a 3½-hour
                            # play-all of shorts is not the 82-minute Little Rascals (1994)
                            fits = mc and mc[0].get("runtime") and \
                                abs(mc[0]["runtime"] - longest / 60) <= max(15, 0.2 * longest / 60)
                            if is_probable(mc) and fits and mc[0]["score"] > tv_best and as_movie(titles, named_ids):
                                kind = rep["kind"] = "movie"
                                kind_vote(rep, "movie", KIND_STRONG, "a film as long as its longest title matches better than any show")
                                facts = movie_facts(titles, facts)
                                rep["facts"] = facts
                                rep["candidates"] = mc
                                eps = []
                    tv_top = rep["candidates"][0] if rep["candidates"] else None
                    # (a collection has no votes of its own; its films carry them)
                    weak_tv = not is_probable(rep["candidates"]) or (tv_top and tv_top.get("kind") != "collection"
                                                                     and (tv_top.get("votes") or 0) < 1000)
                    # (the structure the only word for a show -- two episode-length titles, no season named, nothing
                    # else voting -- a film or special matching better outvotes it however well a show matched)
                    thin_tv = sum(1 for t in titles if t.get("role") == Role.EPISODE) <= 2 and                         not (lp or {}).get("season") and                         all(v["weight"] == KIND_SOFT for v in rep.get("kind_votes") or [] if v["kind"] == "tv")
                    if kind == "tv" and (weak_tv or thin_tv) and not anchor:
                        # a TV special, a TV movie or a short (Rudolph the Red-Nosed Reindeer, a 47-
                        # minute TV movie, plus its extras): too short for a film, but one title on
                        # the disc is exactly as long as a well-known one of those. Also when the only
                        # TV match is a near-empty entry (Santa Claus Is Comin' to Town: a 2011 "series"
                        # with no votes, beside the 1970 special): the better-scoring one wins.
                        saved = [(t, t.get("role"), t.get("note"), t.get("episode_index")) for t in titles]
                        sp = special_on_disc(con, queries, titles, facts)
                        in_coll = sp and tv_top and tv_top.get("kind") == "collection" and \
                            sp[0].get("imdb_id") in {it.get("imdb_id") for it in tv_top.get("items") or []}
                        # (one short of a collection that pairs several: Wallace & Gromit's A Close
                        # Shave beside A Grand Day Out and The Wrong Trousers; the collection stands)
                        if sp and tv_top and (sp[0]["score"] <= tv_top["score"] or in_coll):
                            for t, role, note, ei in saved:      # the TV match stands: undo the roles
                                t["role"], t["note"] = role, note
                                if ei is not None:
                                    t["episode_index"] = ei
                            sp = None
                        if sp:
                            kind = rep["kind"] = "movie"
                            kind_vote(rep, "movie", KIND_STRONG, "a special or TV movie as long as one of its titles matches better")
                            facts = movie_facts(titles, facts)
                            rep["facts"] = facts
                            rep["candidates"] = sp
                            eps = []
                    if not is_probable(rep["candidates"]) and not anchor and lp and lp.get("query"):
                        # two (or three) films squeezed into one label: LITTLE_DRUMMER_CRICKET_HEARTH
                        lf = label_double_feature(con, lp["query"], titles, facts)
                        if lf:
                            rep["candidates"] = [lf] + rep["candidates"]
                            eps = []
                    if kind == "movie" and not anchor and as_tv_possible(titles):
                        # check the other reading too: "PSYCH" is exactly a well-known series, while
                        # every film it finds is only a partial name match (Psycho Cop Returns)
                        tf = {k: v for k, v in facts.items() if k != "feature_minutes"}
                        tc = imdb_candidates(con, queries, "tv", tf)
                        top_m = rep["candidates"][0] if rep["candidates"] else None
                        if tc and tc[0].get("name_score", 0) >= 0.999 and tc[0].get("votes", 0) >= 10000 \
                                and (not top_m or top_m.get("name_score", 0) < 0.999) and as_tv(titles):
                            kind = rep["kind"] = "tv"
                            kind_vote(rep, "tv", KIND_STRONG, "a well-known show of exactly its name")
                            number_episodes(titles)
                            eps = [t for t in titles if t["role"] == Role.EPISODE]
                            facts = dict(tf, episode_minutes=round(
                                sorted(t["duration"] for t in eps)[(len(eps) - 1) // 2] / 60), episode_count=len(eps))
                            rep["facts"] = facts
                            rep["candidates"] = imdb_candidates(con, queries, "tv", facts)
                    if not is_probable(rep["candidates"]) and not anchor and rep.get("label"):
                        # LOTR_FELLOWSHIP_TH_D2: the label names a film, whatever the titles' lengths
                        # made of the disc (41 and 21 minutes: two "episodes"). Far shorter than the
                        # film: its special-features disc
                        # (or a series word and the rest's initials, in the label or the disc's own names: The
                        # Hobbit Appendices, "HOBBIT_BOTFA_EE_BONUS" -- test_a_series_word_and_initials_name_the_film)
                        named = imdb_initials_named(con, rep["label"], facts) or imdb_series_initials(
                            con, [rep["label"]] + list((rep.get("bd_meta") or {}).get("names") or []), facts)
                        if named:
                            rep["candidates"] = named
                            longest = max((t["duration"] for t in titles if t["role"] != Role.DUPLICATE), default=0)
                            if longest / 60 < EXTRAS_SHARE * (named[0].get("runtime") or 90):
                                bonus_disc_extras(titles)
                                rep["extras_disc"] = True
                                facts = {k: v for k, v in facts.items() if k not in ("feature_minutes", "episode_minutes", "episode_count")}
                                rep["facts"] = facts
                                eps = []
                            elif kind == "tv" and as_movie(titles, named_ids):
                                facts = movie_facts(titles, facts)
                                rep["facts"] = facts
                                eps = []
                            kind = rep["kind"] = "movie"
                            kind_vote(rep, "movie", KIND_STRONG, "the label names a film")
                    if not is_probable(rep["candidates"]) and not anchor and kind == "movie" and rep.get("label"):
                        # BCS0NNW1-style codes, HP4: also when the words found only junk (HP-414...)
                        step("code")
                        ini = imdb_initials(con, rep["label"], facts)
                        if ini and (not rep["candidates"] or ini[0]["score"] > rep["candidates"][0]["score"]):
                            seen = {c["imdb_id"] for c in ini}
                            rep["candidates"] = (ini + [c for c in rep["candidates"] if c["imdb_id"] not in seen])[:5]
                    top = rep["candidates"][0] if rep["candidates"] else None
                    if top and top["kind"] == "tv" and not season and eps and top.get("_n"):
                        season, why = show_season(con, top["_n"], top["name"], rep, disc_no)
                        if why:
                            rep["season_note"] = why
                            rep["label_parsed"] = lp = dict(lp or {}, season=season)
                    if top and top["kind"] == "tv" and season and top.get("_n"):
                        sp_rows = con.execute("SELECT title, runtime, episode FROM episodes WHERE parent=? "
                                              "AND season=?", (top["_n"], season)).fetchall()
                        if set_aside_specials(titles, [{"name": r[0], "runtime": r[1]} for r in sp_rows if r[2] == 0],
                                              [r[1] for r in sp_rows if r[2]]):
                            eps = [t for t in titles if t["role"] == Role.EPISODE]
                    if top and top["kind"] == "tv" and season:
                        ordered = sorted(eps, key=lambda t: t.get("episode_index") or 0)
                        rep["episode_guess"] = imdb_season(
                            con, top, season, disc_no, len(eps), [t["duration"] for t in ordered], fmt,
                            [t.get("authoring_name") or "" for t in ordered],
                            episodes_before(lib, top["name"], season, disc_no, fp["hash"]))
                con.close()
        except Exception as exc:
            rep["candidates_error"] = "IMDb: %s" % exc
    if db["hit"] is None and key and queries and not is_probable(rep["candidates"]):
        try:
            step("witnesses")
            tm = tmdb_candidates(key, queries, kind, facts)
            for c in tm:
                c["source"] = "TMDB"
            merged = {}
            for c in sorted(rep["candidates"] + tm, key=lambda c: -c["score"]):
                k = c.get("imdb_id") or ("tmdb", c.get("kind"), c.get("tmdb_id")) or id(c)
                if k not in merged:
                    merged[k] = c
                elif c.get("poster_path") and not merged[k].get("poster_path"):
                    merged[k]["poster_path"], merged[k]["tmdb_id"] = c["poster_path"], c.get("tmdb_id")
            rep["candidates"] = list(merged.values())[:5]
            imdb_names(args, rep["candidates"])
            top = rep["candidates"][0] if rep["candidates"] else None
            db_path = os.path.join(getattr(args, "imdb_dir", None) or "", IMDB_DB)
            if top and top["kind"] == "tv" and not season and eps and str(top.get("imdb_id") or "").startswith("tt") \
                    and os.path.exists(db_path):
                # (the season looked for in IMDb was its top show's; TMDB's may be another: Merlin
                #  (1998)'s two parts, one season, not BBC's Merlin of five)
                import sqlite3
                c2 = sqlite3.connect(db_path)
                try:
                    s2, why = show_season(c2, int(top["imdb_id"][2:]), top["name"], rep, disc_no)
                finally:
                    c2.close()
                if why:
                    season = s2
                    rep["season_note"] = why
                    rep["label_parsed"] = lp = dict(lp or {}, season=season)
            if top and top.get("source") == "TMDB" and top["kind"] == "tv" and season:
                rep["episode_guess"] = tmdb_season_guess(key, top, season, disc_no, len(eps))
        except Exception as exc:
            rep["candidates_error"] = "TMDB: %s" % exc
    top = rep["candidates"][0] if rep["candidates"] else None
    if rep.get("extras_disc") and (lp or {}).get("bonus") and top:
        rep["kind"] = "tv" if top["kind"] == "tv" else "movie"
    hit = db.get("hit") or {}
    if top and top["kind"] == "tv" and eps and hit.get("titles"):
        # TheDiscDB names each episode of this very disc (season and number): no guessing
        by_src = {str(x.get("source") or "").lower(): x.get("item") or {} for x in hit["titles"]}
        ordered = sorted(eps, key=lambda t: t.get("episode_index") or 0)
        items = [by_src.get(t["id"].lower()) or by_src.get("%02d" % int(t["id"].split()[-1]))
                 if t["id"].lower().startswith("title ") else by_src.get(t["id"].lower()) for t in ordered]
        if items and all(it and it.get("season") not in (None, "") and episode_numbers(it.get("episode")) for it in items):
            ss = {int(it["season"]) for it in items}
            if len(ss) == 1:
                season = ss.pop()
                rep["episode_guess"] = {"source": "TheDiscDB",
                                        "guess": ["%s %s" % (naming.episode_code(season, episode_numbers(it["episode"])), it.get("title") or "")
                                                  for it in items],
                                        "note": "TheDiscDB names each episode on this disc" +
                                                ("; season 0 is where Plex keeps specials" if season == 0 else "")}
    if top and top["kind"] == "tv" and eps and season is None and not rep.get("episode_guess"):
        rep["episode_guess"] = {"note": "the label doesn't say which season, so the episodes can't be "
                                        "named yet: they rip as Episode 01, 02, ... in disc order"}
    if top and top["kind"] == "tv" and top.get("imdb_id") and season and eps \
            and not getattr(args, "no_tvmaze", False) and rep.get("episode_guess", {}).get("source") != "TheDiscDB":
        try:
            step("timeline")
            orders = tvmaze_orders(top["imdb_id"], getattr(args, "tvmaze_dir", None), online=not args.offline)
            if orders and rep.get("season_note"):
                # the season was inferred, not on the label: make sure TVmaze sees the show the same
                # way (THE_LITTLE_RASCALS_D1: IMDb has one season of 13; TVmaze 22 seasons of shorts
                # from 1922). If not, naming these episodes would be guesswork.
                aired = [e for e in orders.get("aired") or [] if e.get("number") is not None]
                tv_seasons = {e.get("season") for e in aired if e.get("season")}
                s_years = [int(e["airdate"][:4]) for e in aired if e.get("season") == season and e.get("airdate")]
                start = top.get("year")
                if ("only one season" in rep["season_note"] and len(tv_seasons) > 1) or \
                        (s_years and start and abs(min(s_years) - start) > 2):
                    rep["episode_guess"] = {"note": "the label doesn't say which season and IMDb and TVmaze "
                                                    "disagree on the show's seasons, so the episodes aren't "
                                                    "named: they rip as Episode 01, 02, ... in disc order"}
                    orders = None
                    season = None
            if orders:
                in_season = [e for e in orders.get("aired") or [] if e.get("season") == season]
                if set_aside_specials(titles, [e for e in in_season if e.get("number") is None],
                                      [e.get("runtime") for e in in_season if e.get("number") is not None]):
                    eps = [t for t in titles if t["role"] == Role.EPISODE]
            ordered = sorted(eps, key=lambda t: t.get("episode_index") or 0)
            lengths = [t["duration"] for t in ordered]
            g = tvmaze_season_guess(orders, season, disc_no, lengths, getattr(args, "episode_order", "aired"), fmt,
                                    hints=[t.get("authoring_name") or "" for t in ordered],
                                    before=episodes_before(lib, top["name"], season, disc_no, fp["hash"]))
            if g:
                rep["episode_guess"] = g
        except Exception as exc:
            rep["candidates_error"] = "TVmaze: %s" % exc
    told = getattr(args, "dialogue_episodes", None)       # (which episode each title is, by what's said in it)
    if told and top and top["kind"] == "tv" and top.get("imdb_id") == told["show"] and season == told["season"] \
            and rep.get("episode_guess", {}).get("source") != "TheDiscDB":
        from . import dialogue
        order = [t["id"] for t in sorted(eps, key=lambda t: t.get("episode_index") or 0)]
        name = lambda numbers: episode_name(top["imdb_id"], season, "-".join(map(str, numbers)), "aired",
                                            getattr(args, "tvmaze_dir", None), not args.offline, args.imdb_dir)
        picks = dialogue.listed_only(told["picks"], lambda n: name((n,)) is not None)   # (a file's name may say more)
        rep["episode_guess"] = dialogue.episode_guess(order, picks, season, name, told.get("parts")) \
            or rep.get("episode_guess") or {}
    if rep.get("episode_guess", {}).get("guess") and rep.get("season_note"):
        g = rep["episode_guess"]
        g["note"] = "season %s: %s; %s" % (season, rep["season_note"], g["note"])
    # the disc's own cover art (a DVD's JACKET_P still, a Blu-ray's menu thumbnails) against
    # the candidates' box art: the same picture is strong evidence
    covers = ([cover["image"]] if cover and cover.get("image") else []) + ((bd_meta or {}).get("thumbnails") or [])
    rep["disc_art_sources"] = covers
    if covers and not db["hit"] and not personal and not is_probable(rep["candidates"]):
        try:
            found_by_cover(rep, covers, index, args, kind)
        except Exception as exc:
            rep["lineup_error"] = "%s: %s" % (type(exc).__name__, exc)
    if covers and rep["candidates"] and not is_probable(rep["candidates"]) and not args.offline:
        try:
            step("lineup")
            cover_lineup(rep, covers, args, index, key)
        except Exception as exc:          # a nicety like the artwork: never fail a scan over it
            rep["lineup_error"] = "%s: %s" % (type(exc).__name__, exc)
    if covers and not db["hit"] and not personal and not is_probable(rep["candidates"]) and not args.offline \
            and (getattr(args, "gemini_key", None) or os.environ.get("GEMINI_API_KEY")):
        try:
            step("ai")
            ask_gemini(rep, covers, args, kind)
        except Exception as exc:          # a bonus witness: never fail a scan over it
            rep["ai_error"] = str(exc)
    answer = getattr(args, "credits_answer", None)        # (the film's own credits read: scan.Scan.credits)
    before_credits = list(rep["candidates"])              # (the scan's own guesses: credits_films' film it had)
    # (the credits read only for titles of films paired by length, to tell which is which: each title's answer
    # settles that title (settle_items), never the disc as one film -- Wallace & Gromit's Title 3 naming A Close
    # Shave is one of its shorts, not the disc's film)
    top0 = (rep["candidates"] or [None])[0]
    paired = set()
    if top0 and top0.get("by_length"):
        paired = {it["title_id"] for it in top0.get("items") or []}
        for t in titles:                 # (a copy and its original one title: either way round)
            m = re.match(r"same video as (.+?)\s*$", t.get("note") or "")
            if m and (m.group(1) in paired or t["id"] in paired):
                paired |= {t["id"], m.group(1)}
    per_title_only = bool(paired) and set(getattr(args, "credits_per_title", None) or {}) <= paired
    confirmed = [] if db["hit"] or personal else credits_confirm(top0, getattr(args, "credits_per_title", None))
    if confirmed:                         # (each title its own film: the pair confirmed, ahead as the credits put it)
        rest = max((c.get("score", 0) for c in rep["candidates"][1:]), default=0)
        top0["score"] = round(max(top0["score"], CREDITS_FLOOR, rest + CREDITS_LEAD), 1)
        top0["why"] = "; ".join(x for x in (top0.get("why"), "each title's credits name its film") if x)
        rep["credits_confirmed"] = confirmed
    against = getattr(args, "dialogue_against", None)     # (films whose subtitles say something else altogether)
    if against and not db["hit"] and not personal:
        rep["candidates"] = dialogue_against(rep["candidates"], against)
    if answer and not db["hit"] and not personal and not per_title_only and not confirmed:
        try:
            ccon = imdb_open(args.imdb_dir, allow_download=False, log=lambda m: None)
            if ccon is not None:
                try:
                    credits_seen(rep, answer, ccon)
                finally:
                    ccon.close()
        except Exception as exc:
            rep["candidates_error"] = "IMDb: %s" % exc
    if not db["hit"] and not personal and kind == "movie":
        # each film's own menu read (Detect titles): each title searched for by its own words
        df = None
        per_title = getattr(args, "title_phrases", None) or {}
        if len(per_title) >= 2 and films_apart(film_like) >= 2:
            try:
                tcon = imdb_open(args.imdb_dir, allow_download=False, log=lambda m: None)
                try:
                    df = films_by_title(tcon, titles, per_title, facts, rep["candidates"], cast=film_people(args),
                                        leads=lambda iid: lead_words(args.imdb_dir, iid))
                    if df and df.pop("sure", False):     # (ahead of any one film: probable, the credits' way)
                        df["score"] = round(max(df["score"], max((c.get("score", 0) for c in rep["candidates"]),
                                                                 default=0) + CREDITS_LEAD), 1)
                finally:
                    tcon.close()
            except Exception as exc:
                rep["candidates_error"] = "IMDb: %s" % exc
        per_credits = getattr(args, "credits_per_title", None)
        if per_credits:                   # (each title's own credits: scan.Scan.credits)
            cf = credits_films(titles, per_credits, before_credits)
            if cf:                        # (ahead of the film the credits named alone: probable as the disc's films)
                cf["score"] = round(max(cf["score"], max((c.get("score", 0) for c in rep["candidates"]), default=0)
                                        + CREDITS_LEAD), 1)
                df = cf
            cuts = credits_cuts(titles, per_credits)
            if cuts:
                rep["credits_cuts"] = cuts
        df = df or double_feature(film_like, rep["candidates"])
        if df:
            rep["candidates"].insert(0, df)
    top = (rep["candidates"] or [None])[0]
    if top and top.get("by_length") and not db["hit"] and not personal:
        # (films paired with titles by their lengths: a title as long as another of them too, which it is settled by
        # its own words -- its menu button's name, its opening's title, its credits' film -- else left unsure, for the
        # scan to read its menus and credits: "probable" is per title, the user's)
        words = {}
        for tid, phrases in (getattr(args, "title_phrases", None) or {}).items():
            words.setdefault(tid, []).extend(phrases)
        for tid, lab in dict(getattr(args, "menu_named", None) or {}, **rep["labels"]).items():
            if (lab or {}).get("title"):
                words.setdefault(tid, []).append(lab["title"])
        for tid, a in (getattr(args, "credits_per_title", None) or {}).items():
            words.setdefault(tid, []).extend((a or {}).get("phrases") or [])
            if ((a or {}).get("winner") or {}).get("name"):
                words[tid].append(a["winner"]["name"])
        for t in titles:                 # (a copy's words its original's, and back: Wallace & Gromit's menu plays
            m = re.match(r"same video as (.+?)\s*$", t.get("note") or "") if t.get("role") == Role.DUPLICATE else None
            if m:                        #  Title 7, the very video of Title 6, the one paired)
                both = list(words.get(t["id"]) or []) + list(words.get(m.group(1)) or [])
                if both:
                    words[t["id"]], words[m.group(1)] = both, both
        settled = settle_items(top, words)
        unsure = {tid: alts for tid, alts in unsure_items(top.get("items") or []).items() if tid not in settled}
        if settled:
            rep["settled_titles"] = settled
        if unsure:
            rep["unsure_titles"] = unsure
    if adopt_guess(rep["candidates"]) and rep["candidates"][0]["kind"] == "collection":
        rep["kind"] = "collection"
        rep["plex_names"] = apply_collection(rep["candidates"][0], titles)
    elif adopt_guess(rep["candidates"]):
        eds = {}
        if rep["candidates"][0]["kind"] == "movie":
            srcs = [t["id"] for t in titles if t["role"] == Role.FEATURE][:1]
            eds = editions(titles, rep["candidates"][0]["name"])
            if eds:
                srcs = list(eds)
            elif srcs:
                # one film: its Plex edition when a name says which cut it is (LotR's "Extended Edition")
                feature = next(t for t in titles if t["id"] == srcs[0])
                cut = lone_cut([feature.get("discdb_title")] + list((rep.get("bd_meta") or {}).get("names") or [])
                               + [rep.get("label")], rep["candidates"][0]["name"])
                eds = {srcs[0]: cut} if cut else {}
        else:
            srcs = [t["id"] for t in sorted((t for t in titles if t.get("episode_index")),
                                            key=lambda t: t["episode_index"])]
        rep["plex_names"] = naming.plex_names(rep["candidates"][0], season, rep.get("episode_guess"), srcs,
                                       editions=eds, part=film_part(args))
    mark_film_pieces(titles)
    if db["hit"]:
        icon = None
        try:
            if not getattr(args, "no_imdb", False):
                icon = imdb_open(args.imdb_dir, allow_download=False, log=lambda m: None)
        except Exception:
            pass
        try:
            discdb_promos(titles, db["hit"], film=db["hit"].get("title"),
                          known_film=(lambda n: known_film(icon, n)) if icon else None)
        finally:
            if icon:
                icon.close()
    apply_labels(titles, rep.get("labels"))
    rep["titles"] = [{k: v for k, v in t.items() if k not in ("segments", "in_play_all", "item_chapters", "play_order")}
                     for t in titles]
    labels_over_guess(rep)
    m = adopt_guess(rep["candidates"])
    rep["match"] = {"name": m["name"], "year": m.get("year"), "kind": m["kind"], "imdb_id": m.get("imdb_id"),
                    "sure": is_probable(rep["candidates"]), "source": m.get("source"),
                    "season": season if m["kind"] == "tv" else None,   # 0: specials
                    "disc": disc_no if m["kind"] == "tv" else None,
                    "seasons": show_seasons(getattr(args, "imdb_dir", None), m.get("imdb_id")) if m["kind"] == "tv" else None,
                    "films": len(m.get("items") or []) or None} if m else None
    if m and not_the_film(rep, titles, m):
        # the film's extras disc, named by you or TheDiscDB but not by its label (Speed Racer's
        # DVD game disc, SRTMDGFF2_DES): nothing on it is the film. Or a show's: no episodes on it
        rep["extras_disc"] = True
        rep["kind"] = "tv" if m["kind"] == "tv" else "movie"
        rep["facts"] = {k: v for k, v in (rep.get("facts") or {}).items()
                        if k not in ("feature_minutes", "episode_minutes", "episode_count")}
    for c in rep["candidates"]:
        c.pop("_n", None)
    if len(rep.get("kind_votes") or []) > 1:     # (more than the structure's word: how the vote went)
        logger.info(i18n.log("the disc reads as {said}", said=kind_said(rep)))
    rep["status"] = status(rep, key)
    rep["best_guess"], rep["identified_by"] = best_guess(rep)
    if not getattr(args, "no_art", False):
        try:
            step("photos")
            find_artwork(rep, args, index)
        except Exception as exc:          # artwork is a nicety; never fail a scan over it
            rep["art"], rep["art_errors"] = None, ["%s: %s" % (type(exc).__name__, exc)]
    if index is not None:
        index.close()
    log_report(rep)
    if lib is not None and not sample and not getattr(args, "no_record", False):
        rep["evidence_stored"] = record_disc(lib, rep, fp, root, fmt, base, getattr(args, "keep_evidence", False))
        rep["recorded"] = True
        rep["library_path"] = os.path.abspath(args.db)
    return rep


EXTRAS_SHARE = 0.6        # a disc whose longest title is under this share of the film's length
NOT_MEASURED = (Role.PLAY_ALL, Role.DUPLICATE)    # titles strung from others, or copies: never the film's length


def not_the_film(rep, titles, m):
    """Whether a disc matched to a film holds none of it: the scan found no film on it (no
    feature, cut, episode or part: its kind unknown), and its longest title is well short of the
    film's running time (90 minutes when IMDb doesn't say). Play Alls and copies aren't measured:
    a Play All strings other titles together, never the film (The Hobbit's theatrical bonus disc,
    HOBBIT_PART1: its video blogs' 127-minute Play All against the film's 169). A 47-minute special
    whose one title is the special is the film, not its extras. A show has no such length to go
    by: found to be a show's, with no episodes, it's that show's bonus disc (Psych's, its one
    title Psych After Pshow)."""
    if rep.get("extras_disc") or m.get("kind") not in ("movie", "tv") or rep.get("kind") not in ("unknown", None):
        return False
    if not titles or any(t.get("role") in (Role.FEATURE, Role.VERSION, Role.EPISODE, Role.PART) for t in titles):
        return False
    if m["kind"] == "tv":
        return True
    longest = max((t.get("duration") or 0 for t in titles if t.get("role") not in NOT_MEASURED), default=0) / 60
    return longest < EXTRAS_SHARE * (m.get("runtime") or 90)


NOT_A_FILM = re.compile(r"\b(maximum movie mode|picture[- ]in[- ]picture|play all|deleted scenes?|commentary|"
                        r"featurettes?|bonus|interactive|trailers?)\b", re.I)
VERSION_NOTE = re.compile(r"\([^)]*\b(version|cut|edition|dub(bed)?|audio|language|subtitled)\b[^)]*\)\s*$", re.I)
GENERIC_PART = re.compile(r"(chapter|part|disc|episode|reel|act|volume|vol\.?)\s*[\w]+", re.I)


def discdb_collection(con, titles, hit, facts, name=None, film_imdb=None):
    """A box-set disc in TheDiscDB (Zatoichi: three films a disc; Aladdin with The Return of
    Jafar): it's filed under one film, but names several different films as main movies. Those
    are separate Plex movies, not editions of the filed one. Each is looked up on IMDb by its
    name, its runtime against its title's length. None when the main movies are one film's
    editions (Theatrical Cut / Uncut), so editions() handles them."""
    film = hit.get("title") or ""
    norm = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
    groups, not_films = {}, []
    for t in titles:
        nm = t.get("discdb_title")
        if t.get("role") != Role.FEATURE or not nm:
            continue
        if NOT_A_FILM.search(nm):          # "Play All Deleted Scenes", "Maximum Movie Mode": mislabelled
            not_films.append(t)
            continue
        base = re.sub(r"\s*\([^)]*\)\s*$", "", nm).strip() or nm      # "Film (Extended)" -> "Film"
        same = (edition_name(nm, film) is None or norm(nm).startswith(norm(film))
                or difflib.SequenceMatcher(None, norm(base), norm(film)).ratio() >= 0.9
                or GENERIC_PART.fullmatch(base.strip()) is not None          # "Chapter 2": a part of it
                or VERSION_NOTE.search(nm) is not None        # "My Uncle (English Version)": Mon Oncle's
                or (t.get("video_info") or {}).get("pip"))
        key = "" if same else norm(base)
        groups.setdefault(key, (base if not same else film, []))[1].append(t)
    if len(groups) < 2:
        return None
    for t in not_films:
        t["role"], t["note"] = Role.EXTRA, "TheDiscDB: %s" % t["discdb_title"]
    master_year = int(facts["mastered"][:4]) if facts.get("mastered") else None
    items, versions, unmatched = [], [], []
    for key, (nm, ts) in sorted(groups.items(), key=lambda kv: min(_title_num(t) for t in kv[1][1])):
        # the title named just the film comes first (not its sing-along version), then the longest
        ts = sorted(ts, key=lambda t: (VERSION_NOTE.search(t["discdb_title"]) is not None, -(t.get("duration") or 0)))
        main = ts[0]
        minutes = round((main.get("duration") or 0) / 60)
        f = {"feature_minutes": minutes}
        if key == "" and hit.get("year"):
            f["truth_year"] = hit["year"]
        if master_year:
            f["mastered"] = "%d-12" % master_year
        # films, shorts and TV specials alike (Wallace & Gromit, the Peanuts specials)
        found = imdb_candidates(con, [(nm, False)], "any film", f) if con is not None else []
        if key == "" and film_imdb and con is not None:   # the filed film: TheDiscDB knows its IMDb id
            exact = imdb_by_id(con, film_imdb)
            found = [dict(exact, name_score=1.0)] if exact else found
        # the name as TheDiscDB gives it, or IMDb's with a franchise in front ("Wallace & Gromit: A Close Shave")
        named = lambda c: c.get("name_score", name_score(nm, c["name"], False)) >= 0.85 or (
            len(norm(nm)) >= 6 and norm(c["name"]).endswith(norm(nm)) and ":" in c["name"])
        c = next((x for x in found if named(x)), None)
        ok = c and (
            not c.get("runtime") or not minutes or abs(c["runtime"] - minutes) <= max(15, 0.2 * minutes))
        same = next((it for it in items if ok and it["imdb_id"] == c["imdb_id"]), None)
        if same:                           # Mon Oncle / My Uncle (English Version): one film, two versions
            versions += [{"title_id": t["id"], "same_as": same["title_id"]} for t in ts]
            continue
        items.append({"title_id": main["id"], "name": c["name"] if ok else nm, "year": c["year"] if ok else None,
                      "imdb_id": c["imdb_id"] if ok else None, "runtime": c.get("runtime") if ok else None,
                      "disc_minutes": round((main.get("duration") or 0) / 60, 1), "discdb_title": main["discdb_title"]})
        versions += [{"title_id": t["id"], "same_as": main["id"]} for t in ts[1:]]
    if len(items) < 2:
        return None                        # one film after all: editions() names its versions
    found = sum(1 for it in items if it["imdb_id"])
    return {"kind": "collection", "imdb_id": None, "name": name or collection_name(film),
            "year": min((it["year"] for it in items if it["year"]), default=hit.get("year")),
            "type": "collection", "score": 100.0 if found == len(items) else 80.0,
            "why": "TheDiscDB names %d films on this disc (%d found on IMDb)" % (len(items), found),
            "source": "TheDiscDB", "items": items, "versions": versions, "unmatched": unmatched}


def apply_program_map(rep, pmap):
    """What the disc's program says its menus do (menus.program_map: no VLC), on the scan:
    of two titles of one video, the one a button plays is the original (prefer_played:
    Wallace & Gromit's Wrong Trousers, title 7, not its Play All's way in, 6); and a play-all
    that goes on into a title after its own end says so ("plays Title 2, Title 3, Title 7").
    Kept as rep["program_map"]. Nothing when there's no map."""
    if not pmap or not pmap.get("plays"):
        return
    rep["program_map"] = pmap
    moved = prefer_played(rep, {"Title %s" % t for t in pmap["plays"]})
    byid = {t["id"]: t for t in rep.get("titles") or []}
    # (only what no button plays itself, and is something: Enchanted's deleted scenes go on into
    # the film, which its Play button plays; other runs end in a bumper or another play-all)
    only = set(pmap.get("chained") or [])
    for n, chain in (pmap.get("chains") or {}).items():
        t = byid.get("Title %s" % n)
        if not t or t.get("role") != Role.PLAY_ALL or not t.get("note", "").startswith("plays "):
            continue
        held = re.findall(r"Title \d+", t["note"])
        more = [moved.get("Title %s" % x, "Title %s" % x) for x in
                (chain.get("after") or []) + ([chain["into"]] if chain.get("into") else []) if x in only]
        more = [x for x in more if x not in held and x in byid and
                byid[x].get("role") not in (Role.JUNK, Role.MENU, Role.LOOP, Role.PLAY_ALL, Role.DECOY)]
        if more:
            t["note"] = "plays " + ", ".join(held + more)
    # what a player plays before the menu and no button plays: its previews, ads (The Lego
    # Movie's four, two of them taken for extras by their length), as Detect titles has them
    offered = set(pmap["plays"]) | {x for c in (pmap.get("chains") or {}).values()
                                    for x in (c.get("after") or []) + ([c["into"]] if c.get("into") else [])}
    for n in pmap.get("opening") or []:
        t = byid.get("Title %s" % n)
        if t and n not in offered and t.get("role") in (Role.EXTRA, Role.JUNK):
            t["role"], t["note"] = Role.PROMO, "plays before the menu on a player (no button offers it): previews"
    # the short ones a run plays on its way into a film: its previews (The Sorcerer's
    # Apprentice's FastPlay: four sneak peeks, then the film)
    for n, chain in (pmap.get("chains") or {}).items():
        film = byid.get("Title %s" % chain.get("into")) if chain.get("into") else None
        if not film or (film.get("duration") or 0) < SEVERAL_FILMS_MIN:
            continue
        for x in [n] + list(chain.get("after") or []):
            t = byid.get("Title %s" % x)
            if t and (t.get("duration") or 0) <= PROMO_MAX and t.get("role") in (Role.EXTRA, Role.JUNK):
                t["role"], t["note"] = Role.PROMO, "plays on the way into the film (%s): a preview" % film["id"]
    return film_check(rep, pmap)


PROMO_MAX = 4 * 60      # seconds: a preview the disc plays on its way into the film is this short, at most


def film_check(rep, pmap):
    """The scan's film, against the disc's program: a film no button plays, while a Play on the
    menu the disc opens on plays another of a film's length, isn't the film: that one is (when
    the program answered every button: one it couldn't follow might play it). Less sure than
    that: a doubt, said. Returns what it found to say (for the case notes), [] when they agree.
    (On 36 discs, among them WALL-E's 71 decoys and The Sorcerer's Apprentice's 43, they agreed.)"""
    byid = {t["id"]: t for t in rep.get("titles") or []}
    played = {"Title %s" % n for n in pmap.get("plays") or {}}
    feats = [t for t in rep.get("titles") or [] if t.get("role") == Role.FEATURE]
    unplayed = [t for t in feats if t["id"] not in played]
    if not unplayed or not played:
        return []
    film_length = lambda tid: (byid.get(tid) or {}).get("duration", 0) >= SEVERAL_FILMS_MIN and \
        (byid.get(tid) or {}).get("role") not in (Role.DECOY, Role.DUPLICATE, Role.JUNK, Role.MENU, Role.LOOP, Role.PROMO)
    start = list(pmap.get("start") or [])
    on_start = {"Title %s" % n for n, ws in pmap["plays"].items() for w in ws
                if list(w["page"]) == start and w.get("chapter", 1) == 1 and film_length("Title %s" % n)}
    said = []
    fid = next(iter(on_start)) if len(on_start) == 1 else None
    if fid and len(unplayed) == 1 and not pmap.get("unsure") and fid not in {t["id"] for t in feats}:
        film, t = byid[fid], unplayed[0]
        film["role"], film["note"] = Role.FEATURE, "the film the main menu's Play plays"
        t["role"], t["note"] = Role.EXTRA, "film-length, but no menu button plays it"
        names = []
        for n in rep.get("plex_names") or []:                # (the name it'd be saved as: the film's)
            src, sep, dest = n.partition(" -> ")
            names.append("%-14s -> %s" % (film["id"], dest) if sep and src.strip() == t["id"] else n)
        if rep.get("plex_names"):
            rep["plex_names"] = names
        said.append("the disc's program: the film is %s, which the main menu's Play plays; %s, no menu "
                    "button plays" % (film["id"], t["id"]))
    else:
        said += ["the disc's program: no menu button plays %s, taken for the film; worth a look" % t["id"]
                 for t in unplayed if [x for x in played if film_length(x)]]
    return said


def prefer_played(rep, played, unread=(), keep=(), feature=None):
    """Of two titles of the same video, the one a disc's menus play is the original (played: the
    title ids its buttons play, Detect titles), when they never play the other: Wallace &
    Gromit's Wrong Trousers button plays title 7; title 6, the scan's pick, is its Play All's way
    in, and jumps elsewhere played alone. Or when only its button was read (unread: those played by
    buttons whose words weren't): Psych S6 D3's commentary, named on its episode's page, title 6,
    its page of commentaries, title 5's, not needing a look. So the picture of its button is its
    own. Both played and read (a commentary's Play, a scene's), or neither: as the scan has it. Its
    roles and notes swap, and the scan's guesses (their films' titles, the names they'd be saved
    as) follow. An original in keep (yours, TheDiscDB's) stays. Of copies the menus all play, the
    one they call the feature (feature: its id) is the film's: Order of the Phoenix's Play Movie plays
    00060, its Play Movie with Focus Points 00059, the scan's pick 00000 played by neither. Returns
    {old original: new}."""
    heard = lambda tid: (0 if tid not in played else 1 if tid in unread else 2) + (3 if tid == feature else 0)
    titles = rep.get("titles") or []
    byid = {t["id"]: t for t in titles}
    moved = {}
    for t in titles:
        m = re.match(r"same video as (.+?)\s*$", t.get("note") or "") if t.get("role") == Role.DUPLICATE else None
        was = byid.get(m.group(1)) if m else None
        if not was or heard(t["id"]) <= heard(was["id"]) or was.get("role") == Role.DUPLICATE or was["id"] in keep:
            continue
        for k in ("role", "note", "episode_index", "in_play_all", "play_order"):
            if k in was:
                t[k] = was.pop(k)
            else:
                t.pop(k, None)
        was["role"], was["note"] = Role.DUPLICATE, "same video as %s" % t["id"]
        for o in titles:                        # (its other copies: this one's now)
            if o is not t and o.get("role") == Role.DUPLICATE and o.get("note") == m.group(0):
                o["note"] = was["note"]
        moved[was["id"]] = t["id"]
    if not moved:
        return moved
    for c in rep.get("candidates") or []:
        for it in c.get("items") or []:
            it["title_id"] = moved.get(it.get("title_id"), it.get("title_id"))
        for v in c.get("versions") or []:
            v["title_id"] = moved.get(v.get("title_id"), v.get("title_id"))
            v["same_as"] = moved.get(v.get("same_as"), v.get("same_as"))
        if c.get("unmatched"):
            c["unmatched"] = [moved.get(x, x) for x in c["unmatched"]]
    names = []
    for n in rep.get("plex_names") or []:
        src, sep, dest = n.partition(" -> ")
        names.append("%-14s -> %s" % (moved[src.strip()], dest) if sep and src.strip() in moved else n)
    if rep.get("plex_names"):
        rep["plex_names"] = names
    return moved


def apply_collection(cand, titles):
    """Each short film is its own Plex movie; second copies become versions."""
    byid = {t["id"]: t for t in titles}
    names = []
    named = {it["title_id"] for it in cand["items"]}
    for k, it in enumerate(cand["items"], 1):
        t = byid[it["title_id"]]
        # a copy named the film (the one its menu plays: Wallace & Gromit's Wrong Trousers, title
        # 7; title 6, the same video, its Play All's way in, jumps elsewhere played alone): the
        # copy's twin is the copy now
        m = re.match(r"same video as (.+?)\s*$", t.get("note") or "") if t.get("role") == Role.DUPLICATE else None
        if m and m.group(1) in byid and m.group(1) not in named:
            twin = byid[m.group(1)]
            twin["role"], twin["note"] = Role.DUPLICATE, "same video as %s" % t["id"]
            twin.pop("episode_index", None)
            for o in titles:                     # (other copies of it: copies of this one now)
                if o is not t and o.get("role") == Role.DUPLICATE and o.get("note") == m.group(0):
                    o["note"] = "same video as %s" % t["id"]
        what = "short film" if cand.get("shorts") else "film"
        t["role"], t["note"] = Role.FEATURE, "%s %d: %s (%s)" % (what, k, it["name"], it.get("year") or "?")
        t.pop("episode_index", None)
        pn = naming.plex_names({"kind": "movie", "name": it["name"], "year": it["year"], "imdb_id": it["imdb_id"]})
        if not pn:                                   # not on IMDb: a plain Plex folder of its name
            pn = [naming.plain_film_file(it["name"], it.get("year"))]
        names += [naming.name_line(it["title_id"], n.split(naming.NAME_ARROW)[-1]) for n in pn]
    for v in cand.get("versions") or []:
        t = byid[v["title_id"]]
        # (as long as a film's title, but its very video: a copy, not a second version)
        twin = lambda a, b: a.get("role") == Role.DUPLICATE and a.get("note") == "same video as %s" % b["id"]
        if v["same_as"] in byid and (twin(t, byid[v["same_as"]]) or twin(byid[v["same_as"]], t)):
            continue
        t["role"], t["note"] = Role.VERSION, v.get("why") or "same length as %s: likely a second version" % v["same_as"]
        t.pop("episode_index", None)
    for tid in cand.get("unmatched") or []:
        byid[tid]["role"], byid[tid]["note"] = Role.EXTRA, "episode-length, no matching short film"
        byid[tid].pop("episode_index", None)
    return names


def best_guess(rep):
    """Name the most likely title and which signal produced it (confirmed or not)."""
    if rep.get("personal_hit"):
        return strip_tags(rep["personal_hit"]["truth"]), "your case files"
    c = rep.get("candidates") or []
    if rep.get("bonus_of") and c:                # a bonus disc named after its set's film disc
        return "%s (%s)" % (c[0]["name"], c[0]["year"]), "your case files (the set's film disc)"
    if c and c[0].get("kind") == "collection" and c[0].get("source") == "TheDiscDB":
        return "%s: %s" % (c[0]["name"], ", ".join("%s (%s)" % (i["name"], i["year"] or "?") for i in c[0]["items"])), \
            "TheDiscDB"                          # a box-set disc: its films, not the one it's filed under
    hit = rep["discdb"]["hit"]
    if hit:
        # the film or show (the disc's own name in TheDiscDB, "Blu-ray" or "Movie", is in the details), as its
        # files are named: the match's name when it's TheDiscDB's film (discdb_film_name), else TheDiscDB's
        m = rep.get("match") or {}
        name = m["name"] if m.get("name") and m.get("kind") in ("movie", "tv") else hit.get("title") or "?"
        return ("%s (%s)" % (name, hit["year"]) if hit.get("year") else name), "TheDiscDB"
    c = rep.get("candidates") or []
    if rep["status"].startswith(("probable", "best guess")) and c and c[0]["kind"] == "collection":
        return "%s: %s" % (c[0]["name"], ", ".join("%s (%s)" % (i["name"], i["year"]) for i in c[0]["items"])), \
            ("IMDb short films" if c[0].get("shorts") else
             "IMDb, each film by its menus" if (c[0].get("why") or "").startswith("each film named by its own menu")
             else "IMDb, each film by its credits" if "by its own title's credits" in (c[0].get("why") or "")
             else "IMDb, each film by its length" if c[0].get("source") == "IMDb" else "the label + IMDb")
    if rep["status"].startswith(("probable", "best guess")) and c:
        g = "%s (%s)" % (c[0]["name"], c[0]["year"])
        lp = rep.get("label_parsed") or {}
        if c[0]["kind"] == "tv":
            g += "".join(" %s%s" % (k[0].upper(), lp[k]) for k in ("season", "disc") if lp.get(k))
        return g, ("%s ranking" if rep["status"].startswith("probable") else "%s best guess") % c[0].get("source", "TMDB")
    lp = rep.get("label_parsed") or {}
    tail = ""
    if lp.get("season"):
        tail += " S%s" % lp["season"]
    if lp.get("disc"):
        tail += " D%s" % lp["disc"]
    names = (rep.get("bd_meta") or {}).get("names") or []
    if names:
        already = re.search(r"season|series|disc|\bS\d+|\bD\d+", names[0], re.I)
        return names[0] + ("" if already else tail), "disc metadata (unconfirmed)"
    if lp.get("query"):
        return lp["query"] + tail, "volume label (unconfirmed)"
    if rep.get("cover") and rep["cover"].get("image"):
        return None, "cover art only (needs a look)"
    return None, "nothing yet"


def parse_truth(truth):
    """A recorded answer for a disc, its parts: {"title", "year", "season", "disc", "imdb_id", "films": [(film,
    IMDb id)], "extras": {title: IMDb id}}; a part not given None (films, extras: empty). A disc of several films
    ({films:...}) has no season or disc. Examples: 'Gone in 60 Seconds (2000)', 'Psych S1 D2 {imdb-tt0491738}'."""
    t = truth or ""
    imdb = re.search(r"\{imdb-(tt\d+)\}", t)
    t = re.sub(r"\{imdb-tt\d+\}", " ", t)
    films = re.search(r"\{films:([^}]*)\}", t)
    t = re.sub(r"\{films:[^}]*\}", " ", t)
    films = [tuple(x.split("=", 1)) for x in films.group(1).split("|") if "=" in x] if films else []
    # (a disc of several films: whose film each extra is, by its menu: {extras:Title 3=tt0063591})
    extras = re.search(r"\{extras:([^}]*)\}", t)
    t = re.sub(r"\{extras:[^}]*\}", " ", t)
    extras = dict(x.split("=", 1) for x in extras.group(1).split("|") if "=" in x) if extras else {}
    year = re.search(r"\((\d{4})\)", t)
    season = re.search(r"\b(?:S|season\s*)0*(\d+)\b", t, re.I)
    disc = re.search(r"\b(?:D|dis[ck]\s*)0*(\d+)\b", t, re.I)
    title = re.sub(r"\(\d{4}\)|\b(?:S|season\s*)\d+\b|\b(?:D|dis[ck]\s*)\d+\b", " ", t, flags=re.I)
    return {"title": " ".join(title.split()), "year": int(year.group(1)) if year else None,
            "season": None if films else (int(season.group(1)) if season else None),
            "disc": None if films else (int(disc.group(1)) if disc else None),
            "imdb_id": imdb.group(1) if imdb else None, "films": films, "extras": extras}


def truth_verdict(guess, truth):
    """Compare a guessed title with the recorded truth. Years must agree when both have one;
    a prefix counts (truncated labels) unless the extra part is a number (Shrek vs Shrek 2)."""
    def split(x):
        x = x or ""
        year = re.search(r"\((\d{4})\)", x)
        core = re.split(r" \| ", x)[0]
        core = re.sub(r"\(\d{4}\)|\bS\d+\b|\bD\d+\b|\bseason\s*\d+|\bdis[ck]\s*\d+", " ", core, flags=re.I)
        core = re.sub(r"[^a-z0-9]", "", core.lower())
        return re.sub(r"^the", "", core), (year.group(1) if year else None)
    g, gy = split(guess)
    t, ty = split(truth)
    if not g:
        return "missed"
    if gy and ty and gy != ty:
        return "WRONG"
    same = g == t or any(long_.startswith(short) and not long_[len(short):][:1].isdigit()
                         for short, long_ in ((g, t), (t, g)))
    if not same:
        # small word dropped from a cramped label (GONE60SECONDS) - but numbers must agree
        digits = lambda x: re.findall(r"\d+", x)
        same = (difflib.SequenceMatcher(None, g, t).ratio() >= 0.85 and digits(g) == digits(t))
    if not same:
        return "WRONG"
    # season / disc: right show but missing or different season/disc is only partial
    def tags(x):
        x = re.sub(r"\bseason\s*(\d+)", r"S\1", x or "", flags=re.I)
        x = re.sub(r"\bdis[ck]\s*(\d+)", r"D\1", x, flags=re.I)
        return set(re.findall(r"\b([SD])0*(\d+)\b", x))
    want, have = tags(truth), tags(guess)
    if want - have:
        return "WRONG" if (have - want) else "partial"
    return "ok"


def is_split_size(size):
    """DVD VOBs are split just under 1 GiB; those sizes recur on unrelated discs."""
    return 1073741824 - 2 * 1024 * 1024 <= size <= 1073741824


logger = logging.getLogger("disc_detective")
status_hook = None   # front ends show progress messages here (the app's status line); default: stderr

# ---- secrets never logged (the user, 2026-12-03: logs may one day leave the machine -- crash reports, a site, a
# web version -- so no key in them, whatever line writes it: a message, a library's error, a traceback)
SECRET_ENV = ("TMDB_API_KEY", "GEMINI_API_KEY", "SUBDL_API_KEY")
SECRET_MIN = 8                   # (a value shorter than this isn't a key: hiding it would garble ordinary words)
_secrets = set()


def hide_secrets(*values):
    """Keys to keep out of the log (the command line's, your Settings', the environment's): each one written as ***
    wherever it would appear."""
    for v in values:
        if v and len(str(v).strip()) >= SECRET_MIN:
            _secrets.add(str(v).strip())


def without_secrets(text):
    """text with every known key written as ***."""
    for s in sorted(_secrets, key=len, reverse=True):
        text = text.replace(s, "***")
    return text


class SecretFilter(logging.Filter):
    """On the app's logger: a record's message, its traceback and its stack, keys hidden (without_secrets) before
    any handler writes it -- the log files, the case notes, serve's notes to the app alike."""

    def filter(self, record):
        if not _secrets:
            return True
        try:
            said = record.getMessage()
        except Exception:
            return True
        hidden = without_secrets(said)
        if hidden != said:
            record.msg, record.args = hidden, ()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = without_secrets(record.exc_text)
        if record.stack_info:
            record.stack_info = without_secrets(record.stack_info)
        return True


logger.addFilter(SecretFilter())
hide_secrets(*(os.environ.get(k) for k in SECRET_ENV))


# The steps of an investigation. The log gets what is actually done; the app's status line gets
# the detective's version of it (each tied to the step, so the story follows the work).
STEPS = {
    # (the log's words, then the app's: marked to translate where they're shown, each in its own
    # area's language: i18n.log, i18n.ui)
    "prints": (N_log("fingerprint: looking the disc up in your case files and TheDiscDB"), N_("Dusting for fingerprints")),
    "scene": (N_log("reading the disc's structure (playlists / title sets)"), N_("Securing the scene")),
    "clues": (N_log("reading the volume label, disc metadata and cover art"), N_("Searching for clues")),
    "old cases": (N_log("checking discs of the same set you've confirmed"), N_("Comparing notes with old cases")),
    "files": (N_log("searching the local IMDb index"), N_("Checking the case files")),
    "code": (N_log("reading the label as a studio code / title initials"), N_("Cracking the code")),
    "witnesses": (N_log("asking TMDB (online)"), N_("Interviewing witnesses")),
    "timeline": (N_log("fetching episode lists from TVmaze"), N_("Reconstructing the timeline")),
    "lineup": (N_log("comparing the disc's cover art with the candidates' box art"), N_("Holding a line-up")),
    "menus": (N_log("reading the disc's menus (nothing else named it)"), N_("Looking through the mug book")),
    "routes": (N_log("running the disc's program: what its menus' buttons play, and what plays after what"),
               N_("Reviewing case notes")),
    # (a DVD's played in VLC, its buttons pressed; a Blu-ray's read from its files, nothing played)
    "stakeout": (N_log("Detect titles: the disc's menus read, each button's words and what it plays"),
                 N_("Staking out the suspects")),
    "ai": (N_log("asking Gemini what the disc's picture shows"), N_("Calling in an expert witness")),
    "dialogue": (N_log("comparing the disc's dialogue with the subtitles of what it's thought to be"),
                 N_("Listening to the wiretaps")),
    "photos": (N_log("looking up posters and box art"), N_("Pinning photos to the evidence board")),
    "lab": (N_log("running MakeMKV on the disc"), N_("Sending the disc to the lab")),
    "footage": (N_log("reading the film's own credits off the disc (nothing else named it for sure)"),
                N_("Reviewing the security footage")),
}


def step(key):
    """Report an investigation step: plainly in the log, in character on the app's status line."""
    plain, story = STEPS[key]
    logger.info(i18n.log("step: {step}", step=i18n.log(plain)))
    if status_hook:
        status_hook(i18n.ui(story) + "\u2026")
    else:
        _job_said("status", text=i18n.ui(story) + "\u2026", key=key)


def log(msg, tone="info"):
    """A progress message: to the log file, and to the screen (tone: its light there, "info", "warn", "bad", "good").
    A Said one goes to each in its own area's language."""
    logger.info(i18n.for_log(msg))
    if status_hook:
        status_hook(i18n.for_ui(msg), tone)
    elif not _job_said("status", text=i18n.for_ui(msg), tone=tone):    # (a job's: its listeners show it)
        print(i18n.for_ui(msg), file=sys.stderr, flush=True)


def _job_said(event, **data):
    """An event for the job running here (jobs.emit), if one is: True if told."""
    from . import jobs
    return jobs.emit(event, **data)



def log_dir():
    return os.path.join(data_home(), "logs")


def setup_logging(directory=None, level=logging.INFO):
    """disc_detective.log (everything) and errors.log (warnings and errors, with tracebacks),
    1 MB each with 3 old copies kept. Safe to call more than once."""
    d = directory or log_dir()
    os.makedirs(d, exist_ok=True)
    for h in list(logger.handlers):
        if getattr(h, "_disc_detective", False):
            logger.removeHandler(h)
            h.close()
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    for name, lvl in (("disc_detective.log", level), ("errors.log", logging.WARNING)):
        h = logging.handlers.RotatingFileHandler(os.path.join(d, name), maxBytes=1_000_000, backupCount=3,
                                                 encoding="utf-8", delay=True)
        h.setLevel(lvl)
        h.setFormatter(fmt)
        h._disc_detective = True
        logger.addHandler(h)
    # the files keep INFO and up; the app's case notes window also shows the DEBUG detail
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    return d


def log_details(rep):
    """The working behind a scan, at DEBUG: not in the log files, but in the app's case notes."""
    if not logger.isEnabledFor(logging.DEBUG):
        return
    d = logger.debug
    d("fingerprint %s: %s, %s stream files, mastered %s", rep.get("content_hash"), rep.get("format"),
      rep.get("stream_files"), rep.get("mastered") or "?")
    d("structure: %s%s", rep.get("kind"), " (playlist obfuscation)" if rep.get("playlist_obfuscation") else "")
    for t in rep.get("titles") or []:
        if t.get("duration", 0) >= 120 or t.get("role") in (Role.FEATURE, Role.EPISODE, Role.VERSION):
            d("  %-12s %-9s %6.1f min  %s%s%s", t["id"], t.get("role"), t["duration"] / 60, t.get("video") or "",
              (" [%s]" % t["edition"]) if t.get("edition") else "", ("  " + t["note"]) if t.get("note") else "")
    lp = rep.get("label_parsed") or {}
    d("label %r -> query %r%s%s%s", rep.get("label"), lp.get("query"),
      " season %s" % lp["season"] if lp.get("season") else "", " disc %s" % lp["disc"] if lp.get("disc") else "",
      " (placeholder)" if lp.get("placeholder") else "")
    names = (rep.get("bd_meta") or {}).get("names")
    if names:
        d("disc metadata names: %s", ", ".join(names))
    d("facts: %s", rep.get("facts"))
    d("searched: %s", ", ".join(rep.get("search_queries") or []) or "nothing")
    for x in rep.get("ai_answers") or []:
        d("Gemini (%s) said: %s", x["model"], x["answer"])
    if rep.get("ai_error"):
        d("Gemini: %s", rep["ai_error"])
    for x in rep.get("cover_lineup") or []:
        d("cover line-up: %s (%s): %s%s", x["name"], x.get("year") or "?",
          "%.0f%% different from %s" % (100 * x["distance"], x["art"]) if x.get("art") else "no box art to compare",
          " - a match" if x.get("art") and x["distance"] <= COVER_MATCH else "")
    hit = (rep.get("discdb") or {}).get("hit")
    if hit:
        d("TheDiscDB: %s (%s) %s", hit.get("title"), hit.get("year"), hit.get("release") or "")
    if rep.get("personal_hit"):
        d("your case files: %s", rep["personal_hit"].get("truth"))
    for c in (rep.get("candidates") or [])[:5]:
        d("  candidate %-45s %-6s %6s  %s", "%s (%s)" % (c.get("name"), c.get("year") or "?"), c.get("source") or "",
          c.get("score"), c.get("why") or "")
    g = rep.get("episode_guess") or {}
    if g:
        d("episodes: %s%s", "; ".join(g.get("guess") or []) or "-", ("  (%s)" % g["note"]) if g.get("note") else "")
    d("status: %s", rep.get("status"))


def log_report(rep):
    """One line per scan in the log, plus anything that went wrong along the way."""
    log_details(rep)
    logger.info(i18n.log("scan {disc}  {format}  label={label}  -> {guess}  [{source}; {status}]", disc=rep.get("content_hash", "?")[:8], format=rep.get("format"), label=rep.get("label") or "-", guess=rep.get("best_guess") or "?", source=rep.get("identified_by") or "-", status=rep.get("status") or "-"))
    for e in (rep.get("discdb") or {}).get("errors") or []:
        logger.warning(i18n.log("TheDiscDB: {error}", error=e))
    for k in ("candidates_error", "imdb_note"):
        if rep.get(k):
            logger.warning("%s", rep[k])
    for e in rep.get("art_errors") or []:
        logger.warning(i18n.log("picture: {error}", error=e))
    a = rep.get("art")
    if a:
        logger.info((i18n.log("picture: {what} from {source} (top guess)", what=a.get("what"), source=a.get("source")) if a.get("guess") else
                     i18n.log("picture: {what} from {source}", what=a.get("what"), source=a.get("source"))))
    note = rep.get("art_note")
    if note and not rep.get("art"):
        (logger.warning if re.search(r"Pillow|index|offline", note) else logger.info)("%s", note)


GUESS_MIN = 45   # below this, the top candidate isn't worth acting on: the disc stays unidentified


def adopt_guess(c):
    """The candidate to go ahead with: a confident match, or else a reasonable top guess
    (names, rip plan and picture follow it; "Not right?" corrects it)."""
    if not c:
        return None
    if is_probable(c):
        return c[0]
    return c[0] if c[0].get("score", 0) >= GUESS_MIN else None


def disc_tmdb(row):
    """A library disc's TMDB id, as found and kept (find_tmdb): ("movie", 671), ("tv", 1234), or None."""
    keys = row.keys() if hasattr(row, "keys") else row
    m = re.fullmatch(r"(movie|tv)/(\d+)", (row["tmdb"] if "tmdb" in keys else "") or "")
    return (m.group(1), int(m.group(2))) if m else None


def find_tmdb(imdb_id, key=None):
    """An IMDb id's TMDB id, ("movie", 671) or ("tv", 1234), or None: TMDB's own lookup with your key (Settings),
    else Wikidata's, which needs none (its items link IMDb's id to TMDB's: P345 to P4947, a film, or P4983, a
    show). Only the IMDb id is sent. Asked for when you ask (Help TheDiscDB's Find TMDB id), then kept."""
    if not re.fullmatch(r"tt\d+", imdb_id or ""):
        return None
    if key:
        found = tmdb_get(key, "/find/%s" % imdb_id, external_source="imdb_id")
        for kind, results in (("movie", found.get("movie_results")), ("tv", found.get("tv_results"))):
            if results:
                return kind, int(results[0]["id"])
        return None
    query = ('SELECT ?movie ?tv WHERE { ?item wdt:P345 "%s" . OPTIONAL { ?item wdt:P4947 ?movie } '
             'OPTIONAL { ?item wdt:P4983 ?tv } } LIMIT 1' % imdb_id)
    url = WIKIDATA_SPARQL + "?" + urllib.parse.urlencode({"query": query, "format": "json"})
    req = urllib.request.Request(url, headers={"Accept": "application/sparql-results+json", "User-Agent":
                                               USER_AGENT + " (https://github.com/b-town-bit/disc-detective)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rows = json.load(r).get("results", {}).get("bindings") or []
    for kind, name in (("movie", "movie"), ("tv", "tv")):
        value = ((rows[0] if rows else {}).get(name) or {}).get("value") or ""
        if value.isdigit():
            return kind, int(value)
    return None


def set_disc_tmdb(con, h, found):
    """Keep a disc's TMDB id (find_tmdb's), for Help TheDiscDB."""
    with con:
        con.execute("UPDATE discs SET tmdb=? WHERE hash=?", ("%s/%d" % found if found else None, h))


def disc_imdb_id(row):
    """A library disc's IMDb id (what TheDiscDB's form asks for, and Plex): as stored, else your answer's tag
    ("{imdb-tt0241527}"); "" if neither."""
    keys = row.keys() if hasattr(row, "keys") else row
    got = row["imdb_id"] if "imdb_id" in keys else None
    if not got:
        m = re.search(r"\{imdb-(tt\d+)\}", (row["truth"] if "truth" in keys else "") or "")
        got = m.group(1) if m else ""
    return got or ""


def strip_tags(text):
    """Your answer without its machine tags: "Hercules (1997) {imdb-tt0119282}" -> "Hercules (1997)"."""
    return " ".join(re.sub(r"\{imdb-tt\d+\}|\{films:[^}]*\}|\{extras:[^}]*\}", " ", text or "").split())


CREDITS_LEAD = 15            # (a credits winner ahead of the next candidate by this at least: probable, is_probable)
CREDITS_FLOOR = 90           # (and scoring this at least)
CREDITS_CLOSE_BONUS = 20     # (a candidate the search found that the credits' close films hold too)
CREDITS_CLOSE_SCORE = 50     # (a close film nothing else found: listed, never probable on the credits alone)


def credits_seen(rep, answer, con):
    """What the film's own credits say (credits.Scan's answer, read by scan.Scan.credits) put with the candidates
    found otherwise. A winner (its MPA card's number, or its end or opening credits, clearly) goes first, far
    enough ahead to be probable. No winner: its close films, those the search found too raised (the label's
    guess and the credits agreeing), the rest listed below them, the better known first; never a winner on that
    alone."""
    cands = [dict(c) for c in rep.get("candidates") or []]
    by_id = {c.get("imdb_id"): c for c in cands if c.get("imdb_id")}
    how = answer.get("why") or answer.get("by") or "its credits"
    win = answer.get("winner")
    if win:
        c = by_id.get(win["imdb_id"]) or imdb_by_id(con, win["imdb_id"])
        if c is None:
            return
        others = [x for x in cands if x.get("imdb_id") != win["imdb_id"]]
        top = max((x["score"] for x in others), default=0)
        found = c["score"] if win["imdb_id"] in by_id else 0          # (imdb_by_id's own 100 not counted)
        c = dict(c, score=round(max(CREDITS_FLOOR, top + CREDITS_LEAD, found), 1), why=how)
        rep["candidates"] = [c] + others
        rep["credits_named"] = {"imdb_id": c["imdb_id"], "by": answer.get("by"), "number": answer.get("number")}
        return
    close = [f for f in answer.get("window") or [] if f.get("imdb_id")]
    if not close:
        return
    for k, f in enumerate(close):
        c = by_id.get(f["imdb_id"])
        if c is not None:
            c["score"] = round(c["score"] + CREDITS_CLOSE_BONUS, 1)
            c["why"] = "%s; among the %d close films its credits name" % (c.get("why") or "", len(close))
            continue
        c = imdb_by_id(con, f["imdb_id"])
        if c is not None:
            c.update(score=CREDITS_CLOSE_SCORE - k, why="its credits name it among %d close films" % len(close))
            cands.append(c)
            by_id[c["imdb_id"]] = c
    rep["candidates"] = sorted(cands, key=lambda c: -c["score"])
    rep["credits_named"] = {"close": [f["imdb_id"] for f in close], "by": answer.get("by")}


DIALOGUE_AGAINST = 30.0     # (off a film's score when its subtitles are another film's: below the next guess, still listed)


def dialogue_against(cands, films):
    """The candidates, those of films (imdb ids) whose subtitles aren't what's said on the disc put lower, the best
    first. Lowered, not dropped: a wrong subtitle file can't take the right film off the list."""
    out = [dict(c, score=round(c["score"] - DIALOGUE_AGAINST, 1),
                why="; ".join(x for x in (c.get("why"), "its subtitles aren't what's said on the disc") if x))
           if c.get("imdb_id") in films else c for c in cands]
    return sorted(out, key=lambda c: -c["score"])


CREDITS_FILM_TYPES = {"movie", "tvMovie"}   # (a second film its credits name: a feature, not a video or special --
                                            #  Rudolph's documentary of its makers isn't the disc's second film)
CREDITS_FILMS_SCORE = 95.0


def credits_films(titles, per_title, cands):
    """A disc's films as each title's own credits name them (scan.Scan.credits read them a title at a time:
    {title id: credits.Scan's answer}): two or more different films, the disc's films (a collection candidate,
    films_on_disc), with a film the scan already had for a title it didn't read (In the Navy, named by its menus,
    and Hold That Ghost, by its credits). A second film only a feature (CREDITS_FILM_TYPES), as long as its title
    (SEVERAL_FILMS_FIT), of its own video. None otherwise."""
    if not per_title:
        return None
    by_id = {t["id"]: t for t in titles}
    named = [(by_id[tid], a["winner"]) for tid, a in per_title.items() if tid in by_id and (a or {}).get("winner")]
    fits = lambda t, f: not f.get("runtime") or abs(f["runtime"] - t["duration"] / 60) <= SEVERAL_FILMS_FIT
    pairs = [(t, f) for t, f in named if f.get("type") in CREDITS_FILM_TYPES and fits(t, f)]
    top = cands[0] if cands and cands[0].get("kind") == "movie" and is_probable(cands) else None
    if top and top.get("imdb_id") not in {f["imdb_id"] for _, f in pairs}:
        read = {t["id"] for t, _ in pairs} | set(per_title)
        rest = [t for t in apart_titles(titles) if t["id"] not in read and fits(t, top)]
        if rest:
            pairs.append((min(rest, key=lambda t: abs((top.get("runtime") or 0) - t["duration"] / 60)), top))
    films = {}
    for t, f in sorted(pairs, key=lambda p: p[0]["duration"], reverse=True):
        films.setdefault(f["imdb_id"], (t, f))
    pairs = without_tv_extras(list(films.values()))
    if len(pairs) < 2 or any(max(shared_video(a, b)[0], shared_video(b, a)[0]) >= SEVERAL_FILMS_SHARED
                             for (a, _), (b, _) in itertools.combinations(pairs, 2)):
        return None
    return films_on_disc(titles, pairs, "%d films, each named by its own title's credits or the scan" % len(pairs),
                         CREDITS_FILMS_SCORE)


def credits_confirm(top, per_title):
    """Each title read naming the film the disc's answer pairs with it (a collection or double feature: The Little
    Drummer Boy & Cricket on the Hearth, each special's opening its own title): its films confirmed, title by title
    -- not "no one film" with both close, which brought each film near the pair. The titles confirmed, [title id],
    else []: one title naming another's film, or none named."""
    if not top or not per_title or top.get("kind") != "collection":
        return []
    film_of = {it.get("title_id"): it.get("imdb_id") for it in top.get("items") or [] if it.get("imdb_id")}
    named = {tid: ((a or {}).get("winner") or {}).get("imdb_id") for tid, a in per_title.items()}
    if not named or any(not iid or film_of.get(tid) != iid for tid, iid in named.items()):
        return []
    return sorted(named, key=lambda x: _title_num({"id": x}))


def credits_cuts(titles, per_title):
    """One film its credits name on two or more titles of different lengths: its cuts, confirmed (the scan only
    supposes them). {"imdb_id", "name", "titles": [title ids]} or None."""
    by_id = {t["id"]: t for t in titles}
    seen = {}
    for tid, a in (per_title or {}).items():
        w = (a or {}).get("winner")
        if w and tid in by_id:
            seen.setdefault((w["imdb_id"], w["name"]), []).append(tid)
    for (iid, name), tids in seen.items():
        if len(tids) >= 2 and len({round(by_id[t]["duration"]) for t in tids}) >= 2:
            return {"imdb_id": iid, "name": name, "titles": sorted(tids, key=lambda x: _title_num(by_id[x]))}
    return None


def is_probable(c):
    return bool(c) and (len(c) == 1 or c[0]["score"] - c[1]["score"] >= 15) and c[0]["score"] >= 60


def status(rep, key):
    if rep.get("personal_hit"):
        return "identified (your case files)"
    if rep["discdb"]["hit"]:
        return "identified (TheDiscDB)"
    c = rep.get("candidates") or []
    if is_probable(c):
        return "probable: %s (%s) [%s]" % (c[0]["name"], c[0]["year"], c[0].get("source", ""))
    if adopt_guess(c):
        return "best guess: %s (%s) [%s]; check it" % (c[0]["name"], c[0]["year"], c[0].get("source", ""))
    if c:
        return "candidates found; confirm one"
    if rep.get("imdb_note") and rep.get("search_queries"):
        return "unidentified; have search terms (%s)" % rep["imdb_note"]
    if rep.get("search_queries") and not c:
        return "unidentified; search terms found no confident match"
    if rep.get("cover") and rep["cover"].get("image"):
        return "unidentified; the cover art likely shows the title (save it with --out DIR)" if not rep["cover"].get("saved") \
            else "unidentified; cover art saved - the title is likely on it (%s)" % rep["cover"]["image"]
    if rep.get("cover") and rep["cover"].get("found") and not rep["cover"].get("image"):
        return "unidentified; the disc carries its cover art, but it couldn't be decoded"
    if (rep.get("label_parsed") or {}).get("placeholder"):
        return ("unidentified; the label %s is the authoring tool's default, not a title: enter it yourself"
                % rep["label_parsed"]["raw"])
    return "unidentified; needs a label or manual search"


# --------------------------------------------------------------------------
# library: one SQLite file records every disc you scan
# --------------------------------------------------------------------------
# discs/titles are the shipped feature: your confirmed truths identify a disc
# instantly next time, and a TV set's other discs are recognised by the files they share with
# one you confirmed (find_siblings: a hint for the show and season, never an answer of its own).
# evidence (IFO/playlist/metadata/cover bytes) is a dev/test aid, stored only with
# --keep-evidence, so --corpus can re-parse every disc after a code change.

SAMPLE_FILE = "sample.json"          # format of a disc materialized for re-parsing
EVIDENCE_MAX_FILE = 5 * 1024 * 1024
LIBRARY_SCHEMA = """
CREATE TABLE IF NOT EXISTS discs (
    hash TEXT PRIMARY KEY, format TEXT, label TEXT, mastered TEXT, provider TEXT, kind TEXT,
    stream_files TEXT, newest_mtime REAL, root_entries TEXT,
    status TEXT, best_guess TEXT, identified_by TEXT, imdb_id TEXT,
    truth TEXT, notes TEXT, first_seen TEXT, last_seen TEXT, tool_version TEXT);
CREATE TABLE IF NOT EXISTS titles (
    hash TEXT, title_id TEXT, role TEXT, duration REAL, chapters INT, episode_index INT,
    note TEXT, name TEXT, clips TEXT, PRIMARY KEY (hash, title_id));
CREATE TABLE IF NOT EXISTS evidence (hash TEXT, path TEXT, data BLOB, PRIMARY KEY (hash, path));
CREATE TABLE IF NOT EXISTS labels (
    hash TEXT, title_id TEXT, type TEXT, title TEXT, season INT, episode INT, updated TEXT, source TEXT,
    PRIMARY KEY (hash, title_id));
CREATE TABLE IF NOT EXISTS suggested (
    hash TEXT, title_id TEXT, type TEXT, title TEXT, season INT, episode INT, at TEXT,
    PRIMARY KEY (hash, title_id));
CREATE TABLE IF NOT EXISTS credits (imdb_id TEXT, person TEXT, character TEXT, job TEXT, source TEXT);
CREATE INDEX IF NOT EXISTS ix_credits_film ON credits(imdb_id);
CREATE TABLE IF NOT EXISTS credits_fetched (imdb_id TEXT PRIMARY KEY, source TEXT, fetched TEXT);
CREATE TABLE IF NOT EXISTS film_language (imdb_id TEXT PRIMARY KEY, lang TEXT, fetched TEXT);
CREATE TABLE IF NOT EXISTS clip_prints (hash TEXT, clip TEXT, encode TEXT, file TEXT, plain INT, seconds REAL,
    PRIMARY KEY (hash, clip));
CREATE INDEX IF NOT EXISTS ix_clip_prints_encode ON clip_prints(encode);
CREATE TABLE IF NOT EXISTS drive_profiles (drive TEXT, kind TEXT, speed REAL, slope REAL, rips INT, updated TEXT,
    PRIMARY KEY (drive, kind));
"""
# credits: the people of the films your discs are (cast, the characters they play, crew), from
# the IMDb credits index or TMDB, once a film's identified; credits_fetched: whose are in (even
# none). Searchable later, and words for reading their menus ("Hogarth Hughes").
# titles: rewritten at every scan of the disc (tracks: its video / audio / subtitle tracks, JSON).
# drive_profiles: each drive's speed by kind of disc, as its rips showed it (drive_profiles.py): a rip's time left
# told from it before any ripping.
# clip_prints: each Blu-ray clip's fingerprint from its clip info (clip_print), rewritten with the titles: the same
# clip on another disc found by it (seen_elsewhere), its label carried over.
# labels: what you say a title is (TheDiscDB's types and names); kept across rescans, used by
# submission packets and to find what TheDiscDB could label better.
DISCDB_ITEM_TYPES = (Type.MAIN_MOVIE, Type.EPISODE, Type.EXTRA, Type.FEATURETTE, Type.DELETED_SCENE, Type.TRAILER, Type.INTERVIEW,
                     Type.SHORT, Type.MUSIC, Type.SCENE, Type.OTHER)
# Disc Detective's own: an ad for something else ("coming soon to DVD", other releases'
# previews). Not ripped unless ticked; TheDiscDB files these as trailers, so packets say Trailer.
LABEL_TYPES = DISCDB_ITEM_TYPES + (Type.PROMO, Type.MENU)
# Other (logos, warnings) goes with the promos: not an extra, so not ripped unless ticked
LABEL_ROLES = {Type.MAIN_MOVIE: Role.FEATURE, Type.EPISODE: Role.EPISODE, Type.PROMO: Role.PROMO, Type.OTHER: Role.PROMO,
               Type.MENU: Role.MENU}  # the rest: extras


def label_role(kind, scan_role=None):
    """What a title labelled kind is to the rip. An extra the scan read as a play-all of other
    titles ("Deleted Scenes - Play All") stays a play-all: its scenes are ripped on their own."""
    role = LABEL_ROLES.get(kind, Role.EXTRA)
    return Role.PLAY_ALL if role == Role.EXTRA and scan_role == Role.PLAY_ALL else role


def labelled_episodes(labels):
    """Your labels' episodes with a season and number: {title_id: (season, episode, title)}."""
    return {tid: (_int(my.get("season")), episode_value(my.get("episode")), my.get("title"))
            for tid, my in (labels or {}).items()
            if my.get("type") == Type.EPISODE and _int(my.get("season")) is not None and episode_numbers(my.get("episode"))}


def labels_over_guess(rep):
    """The scan's guessed names, minus the ones no title should carry: a duplicate (the same video
    as another title, after your labels said which copy counts) needs no name of its own, nor a
    title you've labelled (your label names it). A label calling the scan's film the film and naming nothing keeps
    the scan's name: it adds nothing, and the name has the film's edition (The Hobbit's extended Blu-ray, its menu
    files' MainMovie: "{edition-Extended Edition}"). Recomputed from the scan's names each time, so
    clearing a label brings a guess back. Returns the names dropped."""
    if "scan_plex_names" not in rep:
        rep["scan_plex_names"] = list(rep.get("plex_names") or [])
    roles = {t["id"]: t.get("role") for t in rep.get("titles") or []}
    mine = rep.get("labels") or {}
    agrees = lambda src, lab: lab.get("type") == Type.MAIN_MOVIE and not lab.get("title") and roles.get(src) == Role.FEATURE
    keep, dropped = [], []
    for n in rep["scan_plex_names"]:
        src = n.partition(" -> ")[0].strip()
        lab = mine.get(src) or {}
        if roles.get(src) in (Role.DUPLICATE, Role.SEGMENT, Role.PROMO) or (lab.get("type") and not agrees(src, lab)):
            dropped.append(n)
        else:
            keep.append(n)
    rep["plex_names"] = keep
    return dropped


def apply_labels(titles, labels):
    """Your labels decide what a title is: MainMovie the film, Episode an episode, Promo (or Other)
    an ad, anything else an extra (a play-all stays one: label_role). The scan's reading is kept as "scan_role", so clearing a label puts
    it back. A title you labelled that the scan had as a copy of another ("same video as Title
    4") becomes the one that counts, and the other becomes its copy. Returns the titles changed."""
    by_id = {t["id"]: t for t in titles}
    for t in titles:                                   # start from the scan's own reading
        if "scan_role" in t:
            t["role"], t["note"] = t.pop("scan_role"), t.pop("scan_note", t.get("note"))
    changed = []
    for tid, my in (labels or {}).items():
        t = by_id.get(tid)
        if not t or not my.get("type"):
            continue
        role = label_role(my["type"], t["role"])
        if t["role"] == Role.DUPLICATE:
            m = re.search(r"same video as (.+?)\s*$", t.get("note") or "")
            twin = by_id.get(m.group(1)) if m else None
            if twin and twin["id"] not in labels:
                twin["scan_role"], twin["scan_note"] = twin["role"], twin.get("note")
                twin["role"], twin["note"] = Role.DUPLICATE, "same video as %s" % tid
                changed.append(twin)
                # (its other copies: copies of this one now, as a copy the menus play is -- Order of the
                # Phoenix's 00060, its scene buttons' way in, else a copy of a copy: an extra)
                for x in titles:
                    if x is not t and x is not twin and x["role"] == Role.DUPLICATE and \
                            x.get("note") == "same video as %s" % twin["id"]:
                        if "scan_role" not in x:
                            x["scan_role"], x["scan_note"] = x["role"], x.get("note")
                        x["note"] = "same video as %s" % tid
                        changed.append(x)
        if t["role"] != role:
            t["scan_role"], t["scan_note"] = t["role"], t.get("note")
            t["role"], t["note"] = role, my.get("note") or (
                "from the menus: %s" if my.get("source") == LABEL_MENUS else
                "as on another disc: %s" if my.get("source") == LABEL_SEEN else "your label: %s") % my["type"]
            changed.append(t)
    # what a named title plays in pieces, each a title of its own no menu names (Muppets from Space's
    # "Pepe's Pick Up Pointers (Versions 1, 2 & 3)", its three versions; reached only through it, as a
    # Play All's parts are): pieces of it, not ripped twice. Whatever's named wins: the whole named and
    # its pieces not, the whole's; every piece named too, each its own and the whole their Play All. Not
    # episodes: a show's Play All is one, its episodes named in its order
    labels = labels or {}
    named = {tid for tid, my in labels.items() if my.get("type") and my["type"] != Type.EPISODE and tid in by_id}
    for whole, parts in sorted(title_wholes(titles, named).items()):
        t = by_id[whole]
        if all(pid in labels for pid in parts):
            if t["role"] == Role.EXTRA:
                t.setdefault("scan_role", Role.EXTRA)
                t.setdefault("scan_note", t.get("note"))
                t["role"], t["note"] = Role.PLAY_ALL, "plays %s (each named)" % ", ".join(parts)
                changed.append(t)
            continue
        title = (labels[whole].get("title") or "").strip()
        for k, pid in enumerate(parts, 1):
            p = by_id[pid]
            # (not one set aside already: a bumper before several extras, the first one's)
            if pid not in labels and p["role"] in (Role.JUNK, Role.EXTRA, None) and p.get("episode_index") is None and \
                    "scan_role" not in p:
                p["scan_role"], p["scan_note"] = p["role"], p.get("note")
                p["role"], p["note"] = Role.SEGMENT, "part %d of %d of %s%s, which plays it whole" % (
                    k, len(parts), whole, " (%s)" % title if title else "")
                changed.append(p)
    return changed


def default_library():
    return env("DB") or os.path.join(data_home(), "library.sqlite")


def library_open(path):
    import sqlite3
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(LIBRARY_SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(titles)")}
    if "clips" not in cols:                       # libraries made before clips were recorded
        con.execute("ALTER TABLE titles ADD COLUMN clips TEXT")
    if "tracks" not in cols:                      # ... and before tracks were
        con.execute("ALTER TABLE titles ADD COLUMN tracks TEXT")
    if "tmdb" not in {r[1] for r in con.execute("PRAGMA table_info(discs)")}:     # ... and before TMDB ids were
        con.execute("ALTER TABLE discs ADD COLUMN tmdb TEXT")
    if "source" not in {r[1] for r in con.execute("PRAGMA table_info(labels)")}:  # ... and before a label's source
        con.execute("ALTER TABLE labels ADD COLUMN source TEXT")                  # was (those all yours: none)
    tmdb_credits_expire(con)
    return con


def tmdb_credits_expire(con, now=None):
    """Forget credits fetched from TMDB over TMDB_KEEP_DAYS ago (their terms); film_credits
    fetches them again when next needed. Returns how many films' credits went."""
    cutoff = ((now or _dt.datetime.now()) - _dt.timedelta(days=TMDB_KEEP_DAYS)).isoformat(timespec="seconds")
    old = [r[0] for r in con.execute("SELECT imdb_id FROM credits_fetched WHERE source='tmdb' AND fetched < ?",
                                     (cutoff,))]
    if old:
        con.executemany("DELETE FROM credits WHERE imdb_id=? AND source='tmdb'", [(i,) for i in old])
        con.executemany("DELETE FROM credits_fetched WHERE imdb_id=?", [(i,) for i in old])
        con.commit()
        logger.info(i18n.log("TMDB: credits of {count} film(s) over {days} days old removed", count=len(old), days=TMDB_KEEP_DAYS))
    return len(old)


def title_tracks(t):
    """A scanned title's tracks, as stored: {"video": {codec, height, aspect, ...}, "audio": [{lang,
    codec, channels, kind}], "subs": [{lang, kind}]}; None when the scan read none."""
    vi = {k: v for k, v in (t.get("video_info") or {}).items() if k not in ("audio", "subs")}
    audio, subs = t.get("audio") or [], t.get("subs") or []
    if not (vi or audio or subs):
        return None
    return json.dumps({"video": vi, "audio": audio, "subs": subs}, separators=(",", ":"))


def get_labels(con, h):
    """Your labels for a disc's titles: {title_id: {"type", "title", "season", "episode"}}, "title" its name alone;
    one saved with a description (kinds.join_title) has "description" too, and "text": the two as stored, what the
    title box shows and saves. One the scan saved, not you, has "source" too: what it read it from (LABEL_MENUS)."""
    out = {}
    for r in con.execute("SELECT * FROM labels WHERE hash=?", (h,)):
        name, description = title_parts(r["title"])
        out[r["title_id"]] = {"type": r["type"], "title": name if r["title"] is not None else None,
                              "season": r["season"], "episode": r["episode"]}
        if r["source"]:
            out[r["title_id"]]["source"] = r["source"]
        if description:
            out[r["title_id"]].update(description=description, text=r["title"])
    return out


def set_suggested(con, h, title_id, edit=None):
    """A title's edit you've submitted on TheDiscDB (edit: its type, title, season, episode), kept with the date, till
    TheDiscDB's own data has it; edit None: not submitted after all."""
    with con:
        if edit is None:
            con.execute("DELETE FROM suggested WHERE hash=? AND title_id=?", (h, title_id))
        else:
            con.execute("INSERT OR REPLACE INTO suggested VALUES (?,?,?,?,?,?,?)",
                        (h, title_id, edit.get("type"), edit.get("title"), _int(edit.get("season")),
                         episode_value(edit.get("episode")), now_iso()))


SUGGESTED_DAYS = 30        # submitted this long ago and still not in TheDiscDB's data: worth a look on the site


LABEL_MENUS = "menus"      # a label's source: read off the disc's menu files, exactly (the scan's, not yours)
LABEL_SEEN = "seen"        # ... or another disc's label for the very same clips (seen_elsewhere): the scan's too
LABEL_SCANS = (LABEL_MENUS, LABEL_SEEN)        # the scan's sources: a later scan may put them right, never yours
CLIP_PRINT_VARIED = 3      # keyframe gaps of this many lengths or more: a pattern of its own (scene cuts), not
                           # just a length (a still, a loop: every gap alike)
SEEN_SLACK = 1.0           # seconds two titles of the same clips may differ by (their in and out points)


def clip_print(data):
    """A Blu-ray clip's fingerprint, from its clip info (CLPI) alone -- no video read: {"encode": its keyframes'
    timing (the gaps between them, an encoder's own: the same however the disc packs it), "file": that and where
    each sits in the file (the same file), "plain": whether its gaps are too alike to say more than its length
    (CLIP_PRINT_VARIED), "seconds"}. Disney's "Magic in HD" the same encode on Robin Hood, Toy Story and WALL-E;
    its Disney Movie Rewards ad the same file on Finding Nemo and Robin Hood. None for a clip with no keyframe map."""
    try:
        eps = clpi_entry_points(data)
    except (ValueError, IndexError, struct.error):
        return None
    if len(eps) < 2:
        return None
    gaps = [round((b[0] - a[0]) * 90000) for a, b in zip(eps, eps[1:])]
    steps = [b[1] - a[1] for a, b in zip(eps, eps[1:])]
    sha = lambda x: hashlib.sha1(repr(x).encode()).hexdigest()[:20]
    # (the last gap left out of plainness: a clip's end falls where it falls)
    return {"encode": sha(gaps), "file": sha((gaps, steps)), "plain": len(set(gaps[:-1])) < CLIP_PRINT_VARIED,
            "seconds": round(eps[-1][0] - eps[0][0], 3)}


def record_clip_prints(con, h, base, titles):
    """Each clip of a Blu-ray's titles fingerprinted (clip_print) and kept for the disc h (base: its BDMV folder),
    the disc's earlier ones replaced. How many were kept."""
    clips = sorted({c for t in titles or [] for c in re.findall(r"\d{5}", str(t.get("clip_list") or ""))})
    folder = find_child(base, "CLIPINF") if base else None
    if not clips or not folder:
        return 0
    try:
        names = {f.upper(): f for f in os.listdir(folder)}
    except OSError:
        return 0
    rows = []
    for c in clips:
        try:
            p = clip_print(read_file(os.path.join(folder, names[c + ".CLPI"])))
        except (OSError, KeyError):
            continue
        if p:
            rows.append((h, c, p["encode"], p["file"], int(p["plain"]), p["seconds"]))
    con.execute("DELETE FROM clip_prints WHERE hash=?", (h,))
    con.executemany("INSERT INTO clip_prints VALUES (?,?,?,?,?,?)", rows)
    return len(rows)


def _seen_discs(con, h):
    """This disc's clip prints ({clip: its row}) and, for each other disc sharing any of their encodes, its prints
    and its titles: (mine, [(other hash, {clip: row}, {title id: row})])."""
    mine = {r["clip"]: r for r in con.execute("SELECT * FROM clip_prints WHERE hash=?", (h,))}
    if not mine:
        return mine, []
    encodes = sorted({r["encode"] for r in mine.values()})
    theirs = {}                                         # (other disc: {its clip: its row}, where any encode's ours)
    for k in range(0, len(encodes), 500):
        chunk = encodes[k:k + 500]
        for r in con.execute("SELECT * FROM clip_prints WHERE hash != ? AND encode IN (%s)" % ",".join("?" * len(chunk)),
                             [h] + chunk):
            theirs.setdefault(r["hash"], {})[r["clip"]] = r
    return mine, [(other, prints, {r["title_id"]: r for r in con.execute(
        "SELECT title_id, role, note, duration, clips FROM titles WHERE hash=?", (other,))})
        for other, prints in sorted(theirs.items())]


def _same_title(mine, prints, t, r, files_only=False):
    """Whether this disc's title t is the other disc's title r (its titles row), clip for clip: each clip the same
    file, or the same encode saying more than a length (not "plain"; files_only: the same file only), in order,
    their lengths agreeing (SEEN_SLACK)."""
    ours = re.findall(r"\d{5}", str(t.get("clip_list") or ""))
    cl = re.findall(r"\d{5}", str(r["clips"] or "")) if r else []
    if not ours or len(cl) != len(ours) or abs((r["duration"] or 0) - (t.get("duration") or 0)) > SEEN_SLACK:
        return False
    same = lambda a, b: a is not None and b is not None and (a["file"] == b["file"] or (
        not files_only and a["encode"] == b["encode"] and not a["plain"] and not b["plain"]))
    return all(same(mine.get(a), prints.get(b)) for a, b in zip(ours, cl))


def seen_elsewhere(con, h, titles):
    """This disc's titles that are another disc's labelled title, clip for clip (clip_prints, _same_title): {title
    id: (the label, the other disc's hash, its title id)}. Two clips are the same where their files are (one file
    packed the same way), or their encodes are and say more than a length (not "plain"); two titles where their
    clips are, in order, and their lengths agree (SEEN_SLACK: a playlist of the same clips cut otherwise isn't).
    Only a label you gave or the menus read (not one itself seen elsewhere: a slip isn't passed on and on)."""
    mine, others = _seen_discs(con, h)
    out = {}
    for other, prints, rows in others:
        labels = get_labels(con, other)
        if not labels:
            continue
        for t in titles or []:
            if t["id"] in out:
                continue
            for tid, lab in sorted(labels.items()):
                if lab.get("source") not in (None, LABEL_MENUS) or not (lab.get("type") or lab.get("title")):
                    continue
                if _same_title(mine, prints, t, rows.get(tid)):
                    out[t["id"]] = (lab, other, tid)
                    break
    return out


MENU_OWN_NOTE = "the menu's own"      # how a note starts where a disc's menu files said a title is theirs (Role.MENU)
# a title's note where another disc's menu files said so (the user's words, 2026-12-10): the other's hash and title
RECLASSIFIED_NOTE = "reclassified as menu content due to %s %s"


def menus_own_elsewhere(con, h, titles):
    """This disc's titles that are, file for file (_same_title, files only), a title another disc's menu files
    called their own (Role.MENU; an older scan's: junk, its note saying so) -- Toy Story 3's audio set-up, Toy
    Story's "maximizerSpeaker": {title id: (the other disc's hash, its title id, its note)}. Not from a disc
    where it was only seen elsewhere in turn (its note RECLASSIFIED_NOTE's, or an older scan's "on another disc")."""
    mine, others = _seen_discs(con, h)
    out = {}
    for other, prints, rows in others:
        for tid, r in sorted(rows.items()):
            note = r["note"] or ""
            if not (r["role"] in (Role.MENU, Role.JUNK) and note.startswith(MENU_OWN_NOTE)) or "another disc" in note:
                continue
            for t in titles or []:
                if t["id"] not in out and _same_title(mine, prints, t, r, files_only=True):
                    out[t["id"]] = (other, tid, note)
    return out


def set_label(con, h, title_id, type_=None, title=None, season=None, episode=None, source=None):
    """Label one title (TheDiscDB's terms); no type and no title clears it. title: its name, with its description
    after the mark if it has one (kinds.join_title), as the title box has it. source: None, yours; else what the
    scan read it from (LABEL_MENUS), a label a later scan may read better and put right, never one of yours."""
    title = join_title(*title_parts(title)) if title else title
    with con:
        if not (type_ or (title or "").strip()):
            con.execute("DELETE FROM labels WHERE hash=? AND title_id=?", (h, title_id))
        else:
            con.execute("INSERT OR REPLACE INTO labels (hash, title_id, type, title, season, episode, updated, source) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (h, title_id, type_ or None, (title or "").strip() or None, _int(season), episode_value(episode),
                         now_iso(), source))


def now_iso():
    return _dt.datetime.now().isoformat(timespec="seconds")


def load_sample(root):
    """A disc materialized from the library (or an old sample folder) for re-parsing."""
    path = os.path.join(root, SAMPLE_FILE)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def collect_evidence(root, fmt, base):
    """Small identifying files worth keeping for re-parsing (never video)."""
    found = []

    def grab(src_dir, rel_dir, patterns):
        if not src_dir or not os.path.isdir(src_dir):
            return
        for pat in patterns:
            for f in sorted(glob.glob(os.path.join(src_dir, pat))):
                if os.path.isfile(f) and os.path.getsize(f) <= EVIDENCE_MAX_FILE:
                    found.append((os.path.join(rel_dir, os.path.basename(f)).replace("\\", "/"), f))

    if fmt == "DVD":
        grab(base, "VIDEO_TS", ["*.IFO", "*.ifo"])
        grab(find_child(root, "JACKET_P"), "JACKET_P", ["*"])
    else:
        grab(base, "BDMV", ["index.bdmv", "MovieObject.bdmv"])
        grab(find_child(base, "PLAYLIST"), "BDMV/PLAYLIST", ["*.mpls", "*.MPLS"])
        grab(find_child(base, "CLIPINF"), "BDMV/CLIPINF", ["*.clpi", "*.CLPI"])
        jar = find_child(base, "JAR")             # authoring playlist names (PLsInfo.txt)
        for d in sorted(glob.glob(os.path.join(jar, "*"))) if jar else []:
            if os.path.isdir(d):
                grab(d, "BDMV/JAR/" + os.path.basename(d), ["PLsInfo.txt"])
        meta = find_child(base, "META")
        for sub in (os.listdir(meta) if meta else []):
            grab(os.path.join(meta, sub), "BDMV/META/" + sub, ["*"])
    seen, out = set(), []
    for rel, f in found:
        if rel.lower() not in seen:
            seen.add(rel.lower())
            out.append((rel, f))
    return out


def record_disc(con, rep, fp, root, fmt, base, keep_evidence):
    """Upsert the disc and its titles; never overwrites your truth/notes."""
    try:
        root_entries = sorted(os.listdir(root))
    except OSError:
        root_entries = []
    top = (rep.get("candidates") or [{}])[0] if is_probable(rep.get("candidates")) else {}
    row = {
        "hash": fp["hash"], "format": fmt, "label": rep.get("label"), "mastered": rep.get("mastered"),
        "provider": rep.get("provider"), "kind": rep.get("kind"),
        "stream_files": json.dumps([list(x) for x in fp["files"]]), "newest_mtime": fp.get("newest_mtime"),
        "root_entries": json.dumps(root_entries), "status": rep.get("status"),
        "best_guess": rep.get("best_guess"), "identified_by": rep.get("identified_by"),
        "imdb_id": top.get("imdb_id"), "now": now_iso(), "tool_version": VERSION,
    }
    with con:
        con.execute("""
            INSERT INTO discs (hash, format, label, mastered, provider, kind, stream_files, newest_mtime,
                               root_entries, status, best_guess, identified_by, imdb_id,
                               first_seen, last_seen, tool_version)
            VALUES (:hash, :format, :label, :mastered, :provider, :kind, :stream_files, :newest_mtime,
                    :root_entries, :status, :best_guess, :identified_by, :imdb_id, :now, :now, :tool_version)
            ON CONFLICT(hash) DO UPDATE SET
                format=excluded.format, label=COALESCE(excluded.label, discs.label),
                mastered=excluded.mastered, provider=excluded.provider, kind=excluded.kind,
                stream_files=excluded.stream_files, newest_mtime=excluded.newest_mtime,
                root_entries=excluded.root_entries, status=excluded.status,
                best_guess=excluded.best_guess, identified_by=excluded.identified_by,
                imdb_id=COALESCE(excluded.imdb_id, discs.imdb_id),
                last_seen=excluded.last_seen, tool_version=excluded.tool_version""", row)
        names = {}
        for n in rep.get("plex_names") or []:
            if " -> " in n:
                src, _, name = n.partition(" -> ")
                names[src.strip()] = name.strip()
        con.execute("DELETE FROM titles WHERE hash=?", (fp["hash"],))
        if fmt == "Blu-ray":
            record_clip_prints(con, fp["hash"], base, rep.get("titles"))
        con.executemany("INSERT INTO titles (hash, title_id, role, duration, chapters, episode_index, note, "
                        "name, clips, tracks) VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (fp["hash"], t["id"], t.get("scan_role", t["role"]), t["duration"], t["chapters"], t.get("episode_index"),
             t.get("scan_note", t.get("note")) or None, names.get(t["id"]), t.get("clip_list"), title_tracks(t))
            for t in rep.get("titles") or []])
        stored = 0
        if keep_evidence:
            for rel, f in collect_evidence(root, fmt, base):
                try:
                    data = read_file(f)
                except OSError:
                    continue
                con.execute("INSERT OR REPLACE INTO evidence VALUES (?,?,?)", (fp["hash"], rel, data))
                stored += 1
    return stored


def episodes_before(con, show, season, disc, own_hash):
    """How many episodes the earlier discs of this set hold, from your library: every disc
    1..disc-1 of the same show and season has to be there (confirmed or scanned), else None.
    A double-length episode counts twice, as on the disc itself."""
    if con is None or not show or not season or not disc or disc <= 1:
        return None
    found = {}
    for r in con.execute("SELECT hash, truth, best_guess FROM discs WHERE hash != ?", (own_hash,)):
        t = parse_truth(r["truth"] or r["best_guess"] or "")
        if t.get("disc") and t["disc"] < disc and (t.get("season") or season) == season \
                and t.get("title") and name_score(show, t["title"], False) >= 0.9:
            found.setdefault(t["disc"], r["hash"])
    if set(found) != set(range(1, disc)):
        return None
    total = 0
    for h in found.values():
        mine = labelled_episodes(get_labels(con, h))
        if mine:                                  # you numbered that disc's episodes: count them
            total += len({(s, n) for s, e, _ in mine.values() for n in episode_numbers(e)})
            continue
        lens = [x[0] for x in con.execute("SELECT duration FROM titles WHERE hash=? AND role='episode'", (h,))]
        if not lens:
            return None
        typ = sorted(lens)[(len(lens) - 1) // 2]
        total += sum(2 if x >= 1.7 * typ else 1 for x in lens)
    return total


def personal_lookup(con, h):
    r = con.execute("SELECT truth, notes, last_seen FROM discs WHERE hash=? AND truth IS NOT NULL "
                    "AND truth != ''", (h,)).fetchone()
    return {"truth": r["truth"], "notes": r["notes"] or "", "saved": r["last_seen"]} if r else None


def find_siblings(con, fp, own_hash):
    """Discs sharing exact multi-MB file sizes (reused menus, logos, trailers) come from the
    same authoring family - usually the same box set. Same mastering day backs it up."""
    if con is None:
        return []
    mine = {sz for _, sz in fp["files"] if sz >= 1_000_000 and not is_split_size(sz)}
    day = lambda t: _dt.datetime.fromtimestamp(t, _dt.timezone.utc).date() if t else None
    my_day = day(fp.get("newest_mtime"))
    out = []
    for r in con.execute("SELECT hash, label, truth, best_guess, stream_files, newest_mtime FROM discs "
                         "WHERE hash != ?", (own_hash,)):
        theirs = {sz for _, sz in json.loads(r["stream_files"] or "[]")
                  if sz >= 1_000_000 and not is_split_size(sz)}
        shared = mine & theirs
        if not shared:
            continue
        same_day = bool(my_day and my_day == day(r["newest_mtime"]))
        if len(shared) >= 2 or same_day:
            out.append({"hash": r["hash"], "known_as": r["truth"] or r["best_guess"], "label": r["label"],
                        "confirmed": bool(r["truth"]),
                        "shared_files": len(shared), "same_mastering_day": same_day})
    out.sort(key=lambda x: (-x["shared_files"], not x["same_mastering_day"]))
    return out[:5]


def materialize(con, h, dest):
    """Rebuild a disc's evidence as a folder the parser can read (no video needed)."""
    d = con.execute("SELECT * FROM discs WHERE hash=?", (h,)).fetchone()
    os.makedirs(dest, exist_ok=True)
    for r in con.execute("SELECT path, data FROM evidence WHERE hash=?", (h,)):
        p = os.path.join(dest, *r["path"].split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(r["data"])
    info = {"format": d["format"], "content_hash": h, "label": d["label"], "truth": d["truth"],
            "stream_files": json.loads(d["stream_files"] or "[]"), "newest_mtime": d["newest_mtime"]}
    with open(os.path.join(dest, SAMPLE_FILE), "w", encoding="utf-8") as fh:
        json.dump(info, fh)
    return dest


def resolve_hash(con, prefix):
    rows = con.execute("SELECT hash FROM discs WHERE hash LIKE ?", (prefix.upper() + "%",)).fetchall()
    if len(rows) != 1:
        raise SystemExit(ui_n("{prefix} matches {n} disc in the library", "{prefix} matches {n} discs in the library",
                              len(rows), prefix=prefix))
    return rows[0]["hash"]


def truth_for(cand, season=None, disc=None):
    """How a chosen match is written as your answer: "Title (Year)", "S1 D2" for TV, and the
    exact IMDb entry when known ("{imdb-tt0119282}"), so the right one of several is used."""
    t = "%s (%s)" % (cand["name"], cand["year"]) if cand.get("year") else cand["name"]
    if cand.get("kind") == "tv" or season:
        # (season 0 is one: where Plex keeps specials)
        t += "".join(" %s%s" % (k, v) for k, v in (("S", season), ("D", disc)) if v or (k == "S" and v == 0))
    if cand.get("imdb_id"):
        t += " {imdb-%s}" % cand["imdb_id"]
    return t


def truth_for_collection(name, films, extras=None):
    """A short-film disc as your answer: its name plus which title is which film.
    films: [(title_id, imdb_id)]; extras: {title id: imdb id}, whose film each extra is (its
    menu says, on a disc of several films: they rip with that film)."""
    name = strip_tags(name).replace("{", "(").replace("}", ")")
    ids = {i for _, i in films}
    extras = {t: i for t, i in (extras or {}).items() if i in ids and t not in dict(films)}
    tail = " {extras:%s}" % "|".join("%s=%s" % e for e in sorted(extras.items(), key=lambda e: _natural(e[0])))
    return "%s {films:%s}" % (name, "|".join("%s=%s" % f for f in films)) + (tail if extras else "")


def collection_from_ids(con, films, titles, name, extras=None):
    """Rebuild a collection candidate from your answer's exact pairing (no search)."""
    byid = {t["id"]: t for t in titles}
    items = []
    for tid, iid in films:
        t, c = byid.get(tid), imdb_by_id(con, iid)
        if t and c:
            items.append({"title_id": tid, "imdb_id": c["imdb_id"], "name": c["name"], "year": c["year"],
                          "runtime": c.get("runtime"), "disc_minutes": round(t["duration"] / 60, 1)})
    if not items:
        return None
    matched = {it["title_id"]: byid[it["title_id"]] for it in items}
    versions, unmatched = [], []
    for t in sorted((t for t in titles if t.get("role") in (Role.EPISODE, Role.VERSION, Role.FEATURE)), key=_title_num):
        if t["id"] in matched:
            continue
        twin = next((m for m in matched.values() if abs(m["duration"] - t["duration"]) <= 1.5), None)
        (versions.append({"title_id": t["id"], "same_as": twin["id"]}) if twin else unmatched.append(t["id"]))
    return {"kind": "collection", "imdb_id": None, "name": strip_tags(name), "year": min(i["year"] or 9999 for i in items),
            "type": "collection", "score": 100.0, "why": "your answer (exact IMDb entries)", "source": "IMDb",
            "items": items, "versions": versions, "unmatched": unmatched,
            "extras": {t: i for t, i in (extras or {}).items() if any(it["imdb_id"] == i for it in items)}}


def imdb_by_id(con, imdb_id):
    """The candidate for one exact IMDb entry (an answer you picked)."""
    n = _int((imdb_id or "")[2:])
    r = con.execute("SELECT t.id, t.type, t.title, t.year, t.runtime, COALESCE(r.votes, 0) FROM titles t "
                    "LEFT JOIN ratings r ON r.id = t.id WHERE t.id = ?", (n,)).fetchone() if n else None
    if not r:
        return None
    return {"kind": "tv" if r[1] in IMDB_TV_TYPES else "movie", "imdb_id": tt(r[0]), "_n": r[0], "name": r[2],
            "year": r[3], "type": r[1], "runtime": r[4], "score": 100.0, "why": "your answer (exact IMDb entry)",
            "source": "IMDb"}


def imdb_lookup(con, text, limit=8):
    """Type-ahead for "Enter it myself": films, TV and shorts whose title matches what was typed,
    closest name first, then the best known."""
    text = (text or "").strip().strip("*\"'\u201c\u201d. ")
    m = re.match(r"^(.*?)\s*\((\d{4})(?:[\u2013-]\d{0,4})?\)$", text)   # "Title (Year)", as an AI answers
    want_year = int(m.group(2)) if m else None
    text = m.group(1).strip() if m else text
    if len(text) < 2:
        return []
    rows = imdb_search(con, text, True, IMDB_KEEP_TYPES + IMDB_SHORT_TYPES, limit=60)
    out = []
    for (n, ttype, title, year, end_year, runtime, votes) in rows:
        out.append({"kind": "tv" if ttype in IMDB_TV_TYPES else "movie", "imdb_id": tt(n), "name": title,
                    "year": year, "type": ttype, "runtime": runtime, "votes": votes,
                    "_rank": (bool(want_year) and year == want_year, name_score(text, title, True) >= 0.85, votes)})
    out.sort(key=lambda c: c["_rank"], reverse=True)
    for c in out:
        c.pop("_rank")
    return out[:limit]


def set_truth(db_path, h, truth):
    """Save (or with truth=None, forget) your answer for a disc. The disc must have been scanned."""
    con = library_open(db_path)
    try:
        with con:
            con.execute("UPDATE discs SET truth=? WHERE hash=?", (truth or None, h))
    finally:
        con.close()
    logger.info(i18n.log("answer for {disc}: {truth}", disc=h[:8], truth=truth or i18n.log("(forgotten)")))


SETTABLE_FIELDS = ("truth", "notes")   # (the discs table's columns set_field may write: a column name can't be a ? value)


def set_field(con, prefix, field, value):
    """One disc's (a fingerprint's prefix) truth or notes set (--set-truth, --set-notes)."""
    if field not in SETTABLE_FIELDS:
        raise ValueError("not a field that can be set: %r" % (field,))
    h = resolve_hash(con, prefix)
    with con:
        con.execute("UPDATE discs SET %s=? WHERE hash=?" % field, (value or None, h))
    print("%s %s = %r" % (h[:8], field, value))


def list_library(con):
    rows = con.execute("SELECT d.*, (SELECT COUNT(*) FROM evidence e WHERE e.hash=d.hash) AS ev "
                       "FROM discs d ORDER BY last_seen DESC").fetchall()
    print("%-8s  %-7s  %-24s  %-34s  %-7s  %s" % (ui("hash"), ui("format"), ui("label"), ui("truth / best guess"),
                                                   ui("evid."), ui("last seen")))
    print("-" * 110)
    for r in rows:
        shown = ("* " + r["truth"]) if r["truth"] else (r["best_guess"] or "-")
        print("%-8s  %-7s  %-24s  %-34s  %-7s  %s" % (r["hash"][:8], r["format"], (r["label"] or "")[:24],
              shown[:34], r["ev"] or "-", (r["last_seen"] or "")[:16]))
    print("\n" + ui_n('{n} disc (* = confirmed truth). Set one with --set-truth HASH "Title (Year)"',
                      '{n} discs (* = confirmed truth). Set one with --set-truth HASH "Title (Year)"', len(rows)))


SUBMIT_NEEDS = {"scan": N_("a scan"), "check": N_("the film checked"), "confirm": N_("the film confirmed"),
                "lab": N_("a lab report"), "lab-old": N_("a fresh lab report"), "lab-short": N_("a clean reading"),
                "film": N_("the film labelled"), "episodes": (N_("{n} episode labelled"), N_("{n} episodes labelled")),
                "extras": (N_("{n} extra labelled"), N_("{n} extras labelled"))}


def submit_words(key, missing):
    """A need of SUBMIT_NEEDS's, in the interface's words, its count filled in (missing: {key: how many})."""
    w = SUBMIT_NEEDS[key]
    return ui_n(w[0], w[1], missing[key]) if isinstance(w, tuple) else ui(w)


def copy_of(t, ours):
    """The title a copy of ours copies (the scan's "same video as 00100.mpls", else the same clips as another's),
    or None: not a copy."""
    if t.get("role") != Role.DUPLICATE:
        return None
    m = re.match(r"same video as (\S+)", t.get("note") or "")
    if m and any(x["title_id"] == m.group(1) for x in ours):
        return m.group(1)
    return next((x["title_id"] for x in ours if x is not t and x.get("role") != Role.DUPLICATE and t.get("clips")
                 and x.get("clips") == t["clips"]), None)


def stood_for(ours, listed, picked=()):
    """Our list translated to MakeMKV's: {listed title id: the title of ours it's ripped and labelled as}, for each
    title MakeMKV leaves out (it keeps one of a disc's duplicates, not always the one the scan keeps) that a listed
    twin stands in for -- a title picked (ids asked for by name) by its twin either way, else the title a listed copy
    copies (copy_of). ours: the scan's titles; listed: the ids MakeMKV lists, in its order (the first twin stands in).
    Never stands one in for a title MakeMKV lists, nor for one picked by a title picked too. The one home of this
    translation: rips (plan.plan_rip) and submissions (carried_labels) alike.

    Examples: Batman Begins 4K, MakeMKV lists 00033.mpls, a copy of the film 00020.mpls, and not 00020: {00033:
    00020}; Gladiator 4K, 00416.mpls asked for, MakeMKV listing only its original 00391.mpls: {00391: 00416}."""
    by_id = {t["title_id"]: t for t in ours}
    shown = set(listed)
    hidden = [i for i in picked if i in by_id and i not in shown]
    twins = lambda a, b: copy_of(by_id[a], ours) == b or copy_of(by_id[b], ours) == a
    out, taken = {}, set()
    for tid in listed:
        if tid not in by_id or tid in picked:
            continue
        twin = next((h for h in hidden if twins(tid, h)), None)
        was = copy_of(by_id[tid], ours)
        if twin:
            hidden.remove(twin)
            out[tid] = twin
        elif was and was not in shown and was not in taken:
            taken.add(was)
            out[tid] = was
    return out


def carried_labels(ours, mine, listed):
    """Your labels as MakeMKV's list has the titles (listed: the ids it lists, in its order): a copy it lists in place
    of the title it copies (stood_for) carries that title's label, as the title everyone's MakeMKV rips. {title id:
    label}, plus {copy: the title it carries} for the notes."""
    out, carried = dict(mine), {}
    if listed is None:
        return out, carried
    for tid, was in stood_for(ours, listed).items():
        if tid not in mine and was in mine:
            out[tid] = mine[was]
            carried[tid] = was
    return out, carried


def submission_labels(ours, mine, listed=None):
    """What a disc's labels lack for a submission: {"film"|"episodes"|"extras": how many titles}, and how many of
    its extras are unlabelled though not needed. ours: its titles (stored rows), mine: your labels, listed: the
    title ids MakeMKV lists (None: all of ours; a copy it lists in place of its title carries that one's label:
    carried_labels). Needed: the film and its versions, every episode (season and number), or on a disc of nothing
    but extras (a bonus disc, as the scan or your labels have it) each extra of IMPROVE_MIN or more. Never:
    play-alls, copies, pieces, promos, short clips."""
    mine = carried_labels(ours, mine, listed)[0]

    def role(t):
        my = mine.get(t["title_id"])
        return LABEL_ROLES.get(my["type"], Role.EXTRA) if my and my["type"] else t["role"]

    def done(t):
        # (TheDiscDB's form needs a title: a type alone isn't a label there; the film's is the disc's answer)
        my = mine.get(t["title_id"]) or {}
        named = bool(my.get("title")) or my.get("type") == Type.MAIN_MOVIE
        if role(t) == Role.EPISODE:
            return named and my.get("season") is not None and my.get("episode") is not None
        return named
    ts = [t for t in ours if listed is None or t["title_id"] in listed]
    main = [t for t in ts if role(t) in (Role.FEATURE, Role.VERSION, Role.EPISODE)]
    extras = [t for t in ts if role(t) == Role.EXTRA and ((t["duration"] or 0) >= IMPROVE_MIN or t["title_id"] in mine)]
    missing = {}
    for t in (main or extras):
        if not done(t):
            k = "episodes" if role(t) == Role.EPISODE else "film" if main else "extras"
            missing[k] = missing.get(k, 0) + 1
    return missing, 0 if not main else sum(1 for t in extras if not done(t))


def submission_candidates(con, index=None, online=False):
    """Discs in your library that TheDiscDB doesn't have yet. Ready to submit (ready "ready"): the film confirmed
    by you, the lab's reading of every title (none read short) and the titles labelled that need it
    (submission_labels). The others say what they need (ready "needs", needs [SUBMIT_NEEDS keys]): probable answers
    and best guesses first. Unidentified discs are left out (a submission needs the title). Each row: hash, format,
    label, title, ready, needs, why, labelled (titles you've labelled), missing ({need: how many titles}),
    open_extras (unlabelled, not needed), mastered, imdb_id, tmdb."""
    rows = con.execute("SELECT d.*, (SELECT COUNT(*) FROM titles t WHERE t.hash=d.hash) AS n_titles "
                       "FROM discs d ORDER BY last_seen DESC").fetchall()
    out = []
    for r in rows:
        status = r["status"] or ""
        if status.startswith("identified (TheDiscDB)"):
            continue                                  # TheDiscDB knew it when you scanned it
        if index is not None and index_hit(index, r["hash"]):
            continue                                  # added since
        if online:
            try:
                if discdb_online(r["hash"]):
                    continue
            except Exception:
                pass                                  # can't tell: keep it on the list
        needs = []
        if r["truth"]:
            rank, title = 0, r["truth"]
        elif status.startswith(("probable", "identified")):
            rank, title = 1, r["best_guess"]
            needs.append("check")
        elif r["best_guess"] and status.startswith("best guess"):
            rank, title = 2, r["best_guess"]
            needs.append("confirm")
        else:
            continue
        if not r["n_titles"]:
            needs.insert(0, "scan")
        log = makemkv_log_store(r["hash"])
        ours = [dict(t, id=t["title_id"]) for t in con.execute("SELECT * FROM titles WHERE hash=?", (r["hash"],))]
        listed = None
        if not os.path.exists(log):
            needs.append("lab-old" if os.path.exists(makemkv_old_log_store(r["hash"])) else "lab")
        elif ours:
            with open(log, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            if lab_short_titles(text, ours, r["format"]):
                needs.append("lab-short")      # a dirty or damaged disc: not a reading to share
            pairs = map_makemkv(parse_makemkv_log(text)["titles"], ours, r["format"])
            listed = [t["title_id"] for t, _ in pairs.values() if t]
        mine = get_labels(con, r["hash"])
        missing, open_extras = submission_labels(ours, mine, listed) if ours else ({}, 0)
        needs += [k for k in ("film", "episodes", "extras") if k in missing]
        labelled = len(mine)
        if needs:
            why = ui("needs {what}", what=ui(", ").join(submit_words(n, missing) for n in needs))
        elif open_extras:
            why = ui_n("confirmed by you, {n} title labelled ({extras}), lab report on file",
                       "confirmed by you, {n} titles labelled ({extras}), lab report on file", labelled,
                       extras=ui_n("{n} extra not", "{n} extras not", open_extras))
        else:
            why = ui_n("confirmed by you, {n} title labelled, lab report on file",
                       "confirmed by you, {n} titles labelled, lab report on file", labelled)
        out.append({"hash": r["hash"], "format": r["format"], "label": r["label"], "title": strip_tags(title or ""),
                    "ready": "needs" if needs else "ready", "needs": needs, "why": why, "rank": rank,
                    "labelled": labelled, "missing": missing, "open_extras": open_extras, "mastered": r["mastered"], "makemkv_log": os.path.exists(log),
                    "imdb_id": disc_imdb_id(r), "tmdb": disc_tmdb(r), "last_seen": r["last_seen"]})
    out.sort(key=lambda x: (bool(x["needs"]), x["rank"], len(x["needs"]), x["title"].lower()))
    return out


def list_submission_candidates(con, index=None, online=False):
    rows = submission_candidates(con, index, online)
    if not rows:
        print(ui("Every identified disc in your case files is in TheDiscDB already (or nothing's identified yet)."))
        return rows
    print("%-8s  %-7s  %-26s  %-36s  %s" % (ui("hash"), ui("format"), ui("label"), ui("title"), ui("status")))
    print("-" * 110)
    for r in rows:
        print("%-8s  %-7s  %-26s  %-36s  %s" % (r["hash"][:8], r["format"] or "", (r["label"] or "")[:26],
              r["title"][:36], ui("ready") if not r["needs"] else r["why"]))
    ready = sum(1 for r in rows if not r["needs"])
    print("\n" + ui_n("{n} disc not in TheDiscDB yet, {ready} ready to submit (confirmed, a lab report, titles labelled).",
                      "{n} discs not in TheDiscDB yet, {ready} ready to submit (confirmed, a lab report, titles labelled).",
                      len(rows), ready=ready))
    print(ui("Build a submission packet with --packet HASH (needs MakeMKV, or --makemkv-log FILE)."
             " Submitting needs a GitHub account: https://thediscdb.com/contribute"))
    return rows


def discdb_slug(text):
    """thediscdb.com's address slugs: "Indiana Jones and the Raiders of the Lost Ark 1981" ->
    indiana-jones-and-the-raiders-of-the-lost-ark-1981."""
    t = re.sub(r"['\u2019]", "", (text or "").lower())
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def discdb_page(hit):
    """The disc's page on thediscdb.com (its "Suggest edits" link is there), or None."""
    if not (hit and hit.get("title") and hit.get("slug") and hit.get("disc")):
        return None
    kind = "series" if str(hit.get("type") or "").lower() in ("series", "tv", "show") else "movie"
    name = "%s %s" % (hit["title"], hit["year"]) if hit.get("year") else hit["title"]
    return "https://thediscdb.com/%s/%s/releases/%s/discs/%s" % (
        kind, discdb_slug(name), hit["slug"], discdb_slug(hit["disc"]))


IMPROVE_MIN = 120          # titles shorter than this (logos, menus, warnings) aren't worth labelling


def improvement_candidates(con, index=None, online=False):
    """Discs TheDiscDB has, but with titles it hasn't labelled that your scan found: the main
    movie, episodes, or extras over two minutes (worth labelling; the scan finds them, it doesn't
    know their names). A single-clip playlist whose clip is part of the
    film (a 4K disc's seamless-branching pieces: Gladiator's 00356.mpls is the film's first
    17 minutes) is a piece of the film, not an extra, and is left out. Each row's edits: your labels to suggest
    there, one per title (TheDiscDB's own source name and length, your type and name, fix: it has another label,
    url: its form there, Edit Disc Item); a disc with none has only titles the scan found, to label first."""
    out = []
    for r in con.execute("SELECT * FROM discs ORDER BY last_seen DESC").fetchall():
        hit = index_hit(index, r["hash"]) if index is not None else None
        if online and (hit or index is None):     # the site has the newest labels
            try:
                hit = discdb_online(r["hash"]) or hit
            except Exception:
                pass
        if not hit:
            continue
        items = {str(t.get("source") or "").lower(): t.get("item") or {} for t in hit.get("titles") or []}
        ours = [dict(t) for t in con.execute("SELECT * FROM titles WHERE hash=?", (r["hash"],))]
        film_clips = set()
        for t in ours:
            if t["role"] in (Role.FEATURE, Role.VERSION, Role.DUPLICATE, Role.PLAY_ALL) and t["clips"] and "," in t["clips"]:
                film_clips.update(t["clips"].split(","))
        def labelled(it):
            return bool(it.get("title") or it.get("type"))
        # clips TheDiscDB already names (as a clip, or inside a playlist it labels): an extra that
        # plays one is a play-all of named scenes, a scene with an intro, or another language's copy
        named_clips = {k[:-5] for k, it in items.items() if k.endswith(".m2ts") and labelled(it)}
        for t in ours:
            if t["clips"] and labelled(items.get(t["title_id"].lower()) or {}):
                named_clips.update(t["clips"].split(","))
        missing = {Role.FEATURE: [], Role.EPISODE: [], Role.EXTRA: []}
        has_main = any(it.get("type") == Type.MAIN_MOVIE for it in items.values())
        mine = get_labels(con, r["hash"])
        yours, differs, edits = [], [], []
        srcs = {str(t.get("source") or "").lower(): t for t in hit.get("titles") or []}
        page = discdb_page(hit)
        film = parse_truth(r["truth"] or "")["title"]
        for tid, my in mine.items():             # your labels: ones TheDiscDB lacks, or has otherwise
            t = next((x for x in ours if x["title_id"] == tid), None)
            if not t:
                continue
            clips = (t["clips"] or "").split(",") if t["clips"] else []
            keys = [tid.lower()] + ([clips[0].lower() + ".m2ts"] if len(clips) == 1 else [])
            m2 = re.fullmatch(r"Title (\d+)", tid)
            if m2:
                keys += ["%02d" % int(m2.group(1)), m2.group(1)]
            item = next((items[k] for k in keys if items.get(k)), {})
            kind, name = discdb_label(my["type"], my["title"])         # (yours as TheDiscDB would have it)
            if not labelled(item):
                yours.append(tid)
            elif (kind and kind != item.get("type")) or \
                    (name and norm_title(name) != norm_title(item.get("title") or "")):
                differs.append(tid)
            else:
                continue
            # the edit to suggest, on the title's own page there (by its name there: 00001.m2ts, not our playlist)
            key = next((k for k in keys if k in srcs), None)
            # (no name, the film's none either, no answer confirmed: not one their form takes)
            if key and (name or (kind == Type.MAIN_MOVIE and film)):
                src = str(srcs[key].get("source"))
                edits.append({"our_title": tid, "source": src, "duration": srcs[key].get("duration"),
                              "type": kind, "title": name or (film if kind == Type.MAIN_MOVIE else None),
                              "season": my["season"], "episode": my["episode"], "fix": tid in differs,
                              "was": {"type": item.get("type"), "title": item.get("title")},
                              "url": page + "/" + src.replace(".", "/") + "/edit" if page and "." in src else page})
        for t in ours:
            role = {Role.VERSION: Role.FEATURE}.get(t["role"], t["role"])
            if role not in missing or (t["duration"] or 0) < IMPROVE_MIN:
                continue
            if role == Role.FEATURE and has_main:
                continue          # TheDiscDB names the film; our other "features" may be its maximizers
            clips = (t["clips"] or "").split(",") if t["clips"] else []
            if role == Role.EXTRA and len(clips) == 1 and clips[0] in film_clips:
                continue                              # a piece of the film
            if role == Role.EXTRA and named_clips.intersection(clips):
                continue                              # plays something TheDiscDB already names
            tid = t["title_id"]
            keys = [tid.lower()]
            if len(clips) == 1:
                keys.append(clips[0].lower() + ".m2ts")
            m = re.fullmatch(r"Title (\d+)", tid)
            if m:                                     # TheDiscDB numbers DVD titles "01"
                keys += ["%02d" % int(m.group(1)), m.group(1)]
            item = next((items[k] for k in keys if items.get(k)), {})
            if not labelled(item):
                missing[role].append(tid)
        for tid in yours:                         # labelled by you: missing there even if short
            role = next((x["role"] for x in ours if x["title_id"] == tid), Role.EXTRA)
            bucket = {Role.FEATURE: Role.FEATURE, Role.VERSION: Role.FEATURE, Role.EPISODE: Role.EPISODE}.get(role, Role.EXTRA)
            if tid not in missing[bucket]:
                missing[bucket].append(tid)
        # (what you've submitted there: an edit as it is now, the date it went; a record no edit is left for, it
        # in TheDiscDB's data now (approved) or your label changed back, dropped)
        sent = {x["title_id"]: x for x in con.execute("SELECT * FROM suggested WHERE hash=?", (r["hash"],))}
        for e in edits:
            x = sent.pop(e["our_title"], None)
            same = x and (x["type"], x["title"], x["season"], episode_value(x["episode"])) == (
                e["type"], e["title"], _int(e["season"]), episode_value(e["episode"]))
            e["submitted"] = x["at"] if same else None
            e["stale"] = bool(same and x["at"] and
                              (_dt.datetime.now() - _dt.datetime.fromisoformat(x["at"])).days >= SUGGESTED_DAYS)
        if sent:
            with con:
                con.executemany("DELETE FROM suggested WHERE hash=? AND title_id=?", [(r["hash"], t) for t in sent])
        n = sum(len(v) for v in missing.values())
        if not n and not differs:
            continue
        what = []
        if missing[Role.FEATURE]:
            what.append(ui("the main movie") if len(missing[Role.FEATURE]) == 1 else
                        ui("{n} versions of the film", n=len(missing["feature"])))
        if missing[Role.EPISODE]:
            what.append(ui_n("{n} episode", "{n} episodes", len(missing["episode"])))
        if missing[Role.EXTRA]:
            what.append(ui_n("{n} extra", "{n} extras", len(missing["extra"])))
        if yours:
            what.append(ui("{n} labelled by you", n=len(yours)))
        if differs:
            what.append(ui("{n} where your label differs", n=len(differs)))
        out.append({"hash": r["hash"], "format": r["format"], "label": r["label"],
                    "title": strip_tags(r["truth"] or r["best_guess"] or hit.get("title") or "").split(" | ")[0],
                    "release": hit.get("release"), "disc": hit.get("disc"), "unlabelled": n,
                    "page": page, "yours": yours, "differs": differs, "edits": edits,
                    "what": ui(", ").join(what), "titles": missing, "imdb_id": disc_imdb_id(r), "tmdb": disc_tmdb(r),
                    "labelled": sum(1 for it in items.values() if labelled(it))})
    out.sort(key=lambda x: (bool(x["edits"]) and all(e["submitted"] for e in x["edits"]), -len(x["yours"]) - len(x["differs"]), -len(x["titles"][Role.FEATURE]) - len(x["titles"][Role.EPISODE]),
                            -x["unlabelled"], x["title"].lower()))
    return out


def list_improvement_candidates(con, index=None, online=False):
    rows = improvement_candidates(con, index, online)
    if not rows:
        print(ui("Nothing to improve: TheDiscDB labels every title your scans found worth labelling."))
        return rows
    print("%-8s  %-7s  %-34s  %-30s  %s" % (ui("hash"), ui("format"), ui("title"), ui("TheDiscDB disc"),
                                             ui("unlabelled there")))
    print("-" * 110)
    for r in rows:
        print("%-8s  %-7s  %-34s  %-30s  %s" % (r["hash"][:8], r["format"] or "", r["title"][:34],
              ("%s, %s" % (r["disc"], r["release"]) if r["disc"] else r["release"] or "")[:30], r["what"]))
    print("\n" + ui_n("{n} disc TheDiscDB has, with titles worth labelling that it hasn't labelled yet.",
                      "{n} discs TheDiscDB has, with titles worth labelling that it hasn't labelled yet.", len(rows)))
    print(ui("Watch them, then suggest the labels on the disc's page on thediscdb.com"
             " (Suggest edits; needs a GitHub account)."))
    return rows


def import_samples(con, folder):
    """Bring old sample folders (sample.json + files) into the library."""
    n = 0
    for name in sorted(os.listdir(folder)):
        d = os.path.join(folder, name)
        smp = load_sample(d)
        if not smp:
            continue
        h = smp.get("content_hash") or content_hash(sz for _, sz in smp["stream_files"])
        with con:
            con.execute("""INSERT INTO discs (hash, format, label, stream_files, newest_mtime, root_entries,
                           best_guess, status, truth, notes, first_seen, last_seen, tool_version)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(hash) DO UPDATE SET truth=COALESCE(discs.truth, excluded.truth),
                           notes=COALESCE(discs.notes, excluded.notes), label=COALESCE(discs.label, excluded.label)""",
                        (h, smp["format"], smp.get("label"), json.dumps(smp["stream_files"]),
                         smp.get("newest_mtime"), json.dumps(smp.get("root_entries", [])),
                         smp.get("last_guess"), smp.get("last_status"), smp.get("truth"),
                         smp.get("notes") or None, smp.get("saved") or now_iso(), smp.get("saved") or now_iso(),
                         smp.get("tool_version")))
            for dirpath, _, files in os.walk(d):
                for fn in files:
                    if fn == SAMPLE_FILE:
                        continue
                    p = os.path.join(dirpath, fn)
                    rel = os.path.relpath(p, d).replace(os.sep, "/")
                    con.execute("INSERT OR REPLACE INTO evidence VALUES (?,?,?)", (h, rel, read_file(p)))
        n += 1
    print(ui_n("imported {n} disc from {folder}", "imported {n} discs from {folder}", n, folder=folder))


def corpus_summary(con, args):
    """Re-parse every disc that has stored evidence and score it against its truth."""
    import tempfile
    # Discs without evidence still re-test the fingerprint, database and label steps.
    hashes = [r["hash"] for r in con.execute("SELECT hash FROM discs ORDER BY hash")]
    rows = []
    with tempfile.TemporaryDirectory(prefix="disc_corpus_") as tmp:
        for h in hashes:
            d = materialize(con, h, os.path.join(tmp, h))
            a = argparse.Namespace(**vars(args))
            a.label, a.no_record, a.keep_evidence, a.no_art = None, True, False, True
            a.tmp_out = getattr(a, "tmp_out", None) or os.path.join(tmp, h + "_out")
            try:
                rep = identify(d, a)
            except Exception as exc:
                rows.append((h[:8], "?", "", "error", str(exc)[:34], "", None, "ERROR", None))
                continue
            truth = rep.get("truth")
            guess = rep.get("best_guess") or ""
            verdict = truth_verdict(guess, truth) if truth else "-"
            if verdict == "WRONG" and "unconfirmed" in (rep.get("identified_by") or ""):
                verdict = "missed"          # it only echoed the label back; it never claimed an answer
            # notes "features: Title 1" (or "features: 00099.mpls, 00100.mpls"): what the rip plan
            # should treat as the film(s); checks the structure reading, not just the name
            notes = (con.execute("SELECT notes FROM discs WHERE hash=?", (h,)).fetchone() or [None])[0] or ""
            want = re.search(r"features?:\s*([^;\n]+)", notes, re.I)
            plan = None
            if want:
                # "features: A, B" (two films); "A|B" = either copy will do (same video)
                groups = [{y.strip() for y in x.split("|")} for x in want.group(1).split(",") if x.strip()]
                got = sorted(t["id"] for t in rep.get("titles") or [] if t["role"] == Role.FEATURE)
                ok = len(got) == len(groups) and all(g & set(got) for g in groups)
                plan = "plan ok" if ok else "plan WRONG (%s)" % ", ".join(got)
            rows.append((h[:8], rep["format"], (rep.get("label") or "")[:22], rep["kind"],
                         guess[:34], rep["identified_by"], truth, verdict, plan))
    p = print
    p("%-8s  %-7s  %-22s  %-6s  %-34s  %-28s  %s" % ("hash", "format", "label", "kind", "best guess", "identified by", "truth check"))
    p("-" * 128)
    for r in rows:
        p("%-8s  %-7s  %-22s  %-6s  %-34s  %-28s  %s%s" % (r[0], r[1], r[2], r[3], r[4], r[5], r[7] if r[6] else "-",
                                                         ", " + r[8] if r[8] else ""))
    by = {}
    for r in rows:
        by[r[5]] = by.get(r[5], 0) + 1
    p("")
    p("%d discs. By signal: %s" % (len(rows), ", ".join("%s %d" % kv for kv in sorted(by.items(), key=lambda kv: -kv[1]))))
    scored = [r for r in rows if r[6]]
    if scored:
        p("Truth check: %d ok, %d partial, %d wrong, %d missed (of %d with a recorded truth)" % (
            sum(r[7] == "ok" for r in scored), sum(r[7] == "partial" for r in scored),
            sum(r[7] == "WRONG" for r in scored), sum(r[7] == "missed" for r in scored), len(scored)))
    planned = [r for r in rows if r[8]]
    if planned:
        p("Rip plan check: %d ok, %d wrong (of %d with expected features in their notes)" % (
            sum(r[8] == "plan ok" for r in planned), sum(r[8] != "plan ok" for r in planned), len(planned)))
    if not rows:
        p("The library is empty. Scan discs (with --keep-evidence for full re-parsing) to build a corpus.")


# --------------------------------------------------------------------------
# TheDiscDB submission packet
# --------------------------------------------------------------------------
# TheDiscDB has no submission API: contributions go through its web form (with its
# own TMDB search) and are reviewed. The packet makes that form quick: the MakeMKV
# log it asks for, and what goes in each page of the form (submission_steps), every
# MakeMKV title pre-labeled, with where to find what needs the box (UPC, cover, date).

MAKEMKV_CANDIDATES = [
    r"C:\Program Files (x86)\MakeMKV\makemkvcon64.exe",
    r"C:\Program Files (x86)\MakeMKV\makemkvcon.exe",
    r"C:\Program Files\MakeMKV\makemkvcon64.exe",
    r"C:\Program Files\MakeMKV\makemkvcon.exe",
    "/Applications/MakeMKV.app/Contents/MacOS/makemkvcon",
    "/usr/bin/makemkvcon", "/usr/local/bin/makemkvcon",
]
DISCDB_TYPES = {Role.FEATURE: Type.MAIN_MOVIE, Role.EPISODE: Type.EPISODE, Role.EXTRA: Type.EXTRA, Role.VERSION: Type.MAIN_MOVIE}


def find_makemkvcon():
    for name in ("makemkvcon64", "makemkvcon"):
        p = shutil.which(name)
        if p:
            return p
    return next((p for p in MAKEMKV_CANDIDATES if os.path.isfile(p)), None)


def run_makemkv(drive="disc:0"):
    """MakeMKV's reading of the disc in drive, with no minimum length (as the app's every run: makemkv.py)."""
    exe = find_makemkvcon()
    if not exe:
        raise SystemExit("makemkvcon not found; pass --makemkv-log FILE with a saved log instead")
    if status_hook:
        logger.info(i18n.log("running {exe} -r info {drive}", exe=exe, drive=drive))
        step("lab")
    else:                                # the command line: say plainly what's happening
        log(Said("running {program} -r info {drive} (MakeMKV reads the disc; this can take a minute) ...",
                 program=exe, drive=drive))
    if re.fullmatch(r"[A-Za-z]:[\\/]?", drive):
        drive = "dev:%s" % drive[:2].upper()            # a drive letter: MakeMKV's own name for it
    # --noscan: MakeMKV opens only this drive, not every drive in the machine (makemkv.MAKEMKV_SWITCHES' words:
    # that module imports this one)
    out = subprocess.run([exe, "-r", "--noscan", "--minlength=0", "info", drive], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=900, **NO_CONSOLE)
    if "TINFO:" not in out.stdout:
        raise SystemExit("MakeMKV returned no titles (is the disc in %s?)" % drive)
    return reading_without_serials(out.stdout)


def reading_without_serials(text):
    """MakeMKV's reading with each drive's serial number taken off its drive line (DRV:): the drive's name ends at
    its firmware ("BD-RE PIONEER BD-RW  BDR-XD07U 1.03", drive_profiles.without_serial), its spacing kept; every other
    line as it was. Readings are kept and sent in TheDiscDB packets, and a serial is nobody's business."""
    import csv
    from .drive_profiles import without_serial
    out = []
    for line in text.splitlines(keepends=True):
        if line.startswith("DRV:"):
            try:
                name = next(csv.reader([line[4:]]))[4]
            except (csv.Error, StopIteration, IndexError):
                name = ""
            if name and without_serial(name) != " ".join(name.split()):
                line = line.replace('"%s"' % name, '"%s"' % name.rstrip().rsplit(None, 1)[0], 1)
        out.append(line)
    return "".join(out)


def parse_makemkv_log(text):
    """MakeMKV robot-mode output ('makemkvcon -r info') -> disc name + titles."""
    import csv
    disc, titles = {}, {}
    for line in text.splitlines():
        tag, _, rest = line.partition(":")
        if tag not in ("CINFO", "TINFO"):
            continue
        try:
            fields = next(csv.reader([rest]))
        except (csv.Error, StopIteration):
            continue
        if tag == "CINFO" and len(fields) >= 3:
            disc[int(fields[0])] = fields[2]
        elif tag == "TINFO" and len(fields) >= 4:
            t = titles.setdefault(int(fields[0]), {"index": int(fields[0])})
            t[int(fields[1])] = fields[3]
    out = []
    for i in sorted(titles):
        t = titles[i]
        dur = t.get(9, "")
        parts = [int(x) for x in dur.split(":")] if re.fullmatch(r"\d+:\d\d:\d\d", dur or "") else None
        out.append({
            "index": i, "name": t.get(2, ""), "chapters": _int(t.get(8)),
            "duration": parts[0] * 3600 + parts[1] * 60 + parts[2] if parts else None, "duration_text": dur,
            "size": t.get(10, ""), "bytes": _int(t.get(11)), "source": t.get(16, ""),
            "dvd_title": _int(t.get(24)), "segment_count": _int(t.get(25)), "segments": t.get(26, ""),
            "output": t.get(27, ""),
        })
    return {"disc_name": disc.get(2, ""), "volume": disc.get(32, ""), "titles": out}


# A read the disc itself refused: a damaged or dirty stretch, not a file missing or a lock. Windows' codes (CRC,
# seek, sector not found, read fault, device hardware, I/O device), else POSIX's EIO. Copy protection's refusals
# ("access denied") aren't among them: a protected disc gives those where it reads fine with its key.
DISC_READ_ERRORS = {23, 25, 27, 30, 483, 1117} if os.name == "nt" else {5}


def disc_read_error(exc=None, code=None):
    """Whether an error (an OSError, or its system code) says the disc wouldn't read there: DISC_READ_ERRORS. The code
    from the error, or from its words where it isn't kept (hdmv-menus': "Data error (cyclic redundancy check). (os
    error 23)")."""
    if code is None and exc is not None:
        code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
        m = re.search(r"\(os error (\d+)\)", str(exc)) if code is None else None
        code = int(m.group(1)) if m else code
    return code in DISC_READ_ERRORS


def unreadable_titles(rep, short=()):
    """What of each title the disc wouldn't give (rep's "unreadable": its menus' reading's, its own reads', each
    {"file", "what", "error", "titles"}; short: lab_short_titles', MakeMKV's reading well short): {title id:
    [{"what": "video" (its own video) or "short" (MakeMKV read it short),
    "file", "error", "seconds"}]}. For a warning by the title. A menu's stream (a pop-up's clip) isn't the title's: its
    rip never reads it, so it's left out (the log has it; the menus were read as far as they would)."""
    out = {}
    for u in rep.get("unreadable") or []:
        if u.get("what") == "menu":
            continue
        for tid in u.get("titles") or []:
            out.setdefault(tid, []).append({"what": u.get("what") or "video", "file": u.get("file"), "error": u.get("error")})
    for s in short or ():
        out.setdefault(s["id"], []).append({"what": "short", "seconds": s.get("seconds")})
    return out


# A title MakeMKV reads this much short of the disc's own word on its length: part of it couldn't be
# read. Of 242 titles on 46 discs, one is over 1.6% short, by 5.2% (Galavant S2's scratched episode).
# MakeMKV's own messages won't do: "corrupt" and read errors come with protected discs that rip fine.
LAB_SHORT_SECONDS = 30
LAB_SHORT_SHARE = 0.03


def lab_short_titles(log_text, titles, fmt):
    """The titles of a scan (rep's) that MakeMKV's reading has well short: [{"id", "seconds": how
    much, "length": the disc's word}]. Only titles sure to be the same one, not copies or play-alls."""
    ours = [{"title_id": t["id"], "role": t.get("role"), "duration": t.get("duration"),
             "clips": t.get("clip_list") or t.get("clips")} for t in titles or []]
    out = []
    mk = parse_makemkv_log(log_text or "")["titles"]
    pairs = map_makemkv(mk, ours, fmt)
    for m in mk:
        t, how = pairs.get(m["index"], (None, None))
        if not t or how not in ("source", "clip") or not m["duration"] or not t["duration"] or \
                t["role"] in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE, Role.PLAY_ALL, Role.SEGMENT):
            continue
        short = t["duration"] - m["duration"]
        if short >= LAB_SHORT_SECONDS and short >= LAB_SHORT_SHARE * t["duration"]:
            out.append({"id": t["title_id"], "seconds": round(short), "length": t["duration"]})
    return out


def map_makemkv(mk_titles, our_titles, fmt):
    """Pair each MakeMKV title with our classified title: Blu-ray by source file,
    DVD by original title number, then by duration as a fallback."""
    ours = {t["title_id"]: t for t in our_titles}
    used, pairs = set(), {}
    for m in mk_titles:
        key = None
        if fmt == "Blu-ray" and m["source"]:
            if m["source"] in ours:
                key = m["source"]
            elif m["source"].lower().endswith(".m2ts"):
                clip = m["source"][:-5]
                # (short ones too: asked for with no minimum length, a short extra's playlist is
                # listed as its stream file, and its length alone couldn't tell it from the others)
                single = [t for t in our_titles if (t.get("clips") or "") == clip
                          and t["role"] != Role.LOOP and t["title_id"] not in used]
                key = single[0]["title_id"] if single else None
        elif fmt == "DVD" and m["dvd_title"]:
            key = "Title %d" % m["dvd_title"] if ("Title %d" % m["dvd_title"]) in ours else None
        if key and key not in used:
            pairs[m["index"]] = (ours[key], "source" if key == m["source"] or fmt == "DVD" else "clip")
            used.add(key)
    for m in mk_titles:
        if m["index"] in pairs or m["duration"] is None:
            continue
        best = None
        for t in our_titles:
            if t["title_id"] in used or t["role"] in (Role.JUNK, Role.MENU, Role.LOOP, Role.DUPLICATE, Role.PLAY_ALL, Role.SEGMENT):
                continue
            d = abs((t["duration"] or 0) - m["duration"])
            if d <= 2 and (best is None or d < best[0]):
                best = (d, t)
        if best:
            pairs[m["index"]] = (best[1], "duration")
            used.add(best[1]["title_id"])
    return pairs


def _episode_parts(name):
    m = re.search(r" - s(\d+)e(\d+) - (.+?)\.mkv$", name or "", re.I)
    return (int(m.group(1)), int(m.group(2)), m.group(3)) if m else (None, None, None)


def title_wholes(titles, wholes):
    """The titles of wholes (title ids) that play nothing but other titles, each piece's only clip, back
    to back and as long as they are together: {whole: [its pieces, in the order it plays them]}. Two
    pieces or more, no piece twice (a clip repeated: a loop, not pieces). A piece may be in more than one
    whole (a studio's bumper before each of several extras). titles: {"id", "clips" or "clip_list",
    "duration"}."""
    clips = lambda t: [c for c in re.split(r"[,\s]+", t.get("clip_list") or t.get("clips") or "") if c]
    single = {}
    for t in titles:
        cs = clips(t)
        if len(cs) == 1:
            single.setdefault(cs[0], t)
    out = {}
    for t in titles:
        cs = clips(t)
        if t["id"] not in wholes or len(cs) < 2 or len(set(cs)) < len(cs) or not all(c in single for c in cs):
            continue
        parts = [single[c] for c in cs]
        together, mine = sum(p.get("duration") or 0 for p in parts), t.get("duration") or 0
        # (or a little less, each piece from a little in: PLAY_ALL_TRIM -- Toy Story's Trailers, 268 s of 280)
        if abs(together - mine) <= 1.0 or 0 <= together - mine <= PLAY_ALL_TRIM * together:
            out[t["id"]] = [p["id"] for p in parts]
    return out


def title_pieces(titles, wholes):
    """Titles that are pieces of one of wholes (title_wholes): {piece: (whole, k, of)}, its first whole's
    (Muppets from Space's "Pepe's Pick Up Pointers (Versions 1, 2 & 3)": its three versions, a title each)."""
    out = {}
    for whole, parts in title_wholes(titles, wholes).items():
        for k, pid in enumerate(parts, 1):
            out.setdefault(pid, (whole, k, len(parts)))
    return out


def packet_labels(con, h, log_text):
    """What a TheDiscDB packet says of each title MakeMKV lists (log_text, its reading): (disc row, our titles,
    MakeMKV's reading parsed, the disc's answer parsed, [entry]). Only your labels go in (sent: it has a type or a
    name); the rest go in blank, as TheDiscDB's submitters leave titles they haven't checked, their note saying
    why (a play-all, a copy, a piece, a short clip, or not labelled yet). A copy MakeMKV lists in place of the title
    it copies carries that title's label (carried_labels); a clip it lists that one of our titles plays alone
    (the film's 00000.m2ts, besides its 00100.mpls) is a copy of that title."""
    d = con.execute("SELECT * FROM discs WHERE hash=?", (h,)).fetchone()
    our = [dict(r) for r in con.execute("SELECT * FROM titles WHERE hash=?", (h,))]
    if not our:
        raise SystemExit("no titles recorded for %s yet - scan the disc once first" % h[:8])
    mk = parse_makemkv_log(log_text)
    if not mk["titles"]:
        raise SystemExit("the MakeMKV log has no titles")
    pairs = map_makemkv(mk["titles"], our, d["format"])
    pt = parse_truth(d["truth"] or d["best_guess"] or "")
    listed = [t["title_id"] for t, _ in pairs.values() if t]
    mine, carried = carried_labels(our, get_labels(con, h), listed)
    # (pieces of a title you've named: left unlabelled, as TheDiscDB's are, its copies)
    pieces = title_pieces([dict(t, id=t["title_id"]) for t in our],
                          {tid for tid, my in mine.items() if my.get("title")})
    labels = []
    for m in mk["titles"]:
        t, how = pairs.get(m["index"], (None, None))
        role = t["role"] if t else None
        entry = {"makemkv_title": m["index"], "output_file": m["output"], "source": m["source"] or m["dvd_title"],
                 "duration": m["duration_text"], "chapters": m["chapters"], "size": m["size"],
                 "segment_count": m.get("segment_count"), "segments": m.get("segments", ""),
                 "our_title": t["title_id"] if t else None, "role": role, "matched_by": how,
                 "type": None, "title": None, "description": None, "season": None, "episode": None, "sent": False,
                 "note": ""}
        if role in (Role.FEATURE, Role.VERSION, Role.EPISODE, Role.EXTRA):
            entry["note"] = "not labelled: leave it blank"
        elif role in (Role.PLAY_ALL, Role.DUPLICATE, Role.JUNK, Role.MENU, Role.LOOP, Role.SEGMENT):
            entry["note"] = "leave unlabeled (%s)" % ("a piece of the film" if role == Role.SEGMENT else role)
        elif not t and plays_alone(our, m["source"]):
            entry["note"] = "leave unlabeled (a copy of %s)" % plays_alone(our, m["source"])
        elif not t and (m["duration"] or 0) < JUNK_MAX:
            entry["note"] = "leave unlabeled (short clip)"
        elif not t:
            entry["note"] = "no match in this disc's scan - check the log is from this disc"
        my = mine.get(t["title_id"]) if t else None
        piece = pieces.get(t["title_id"]) if t and not my else None
        if piece:                                # (named, it would be ripped twice by those who go by TheDiscDB's names)
            entry["note"] = "leave unlabeled (part %d of %d of %s, which plays it whole)" % (piece[1], piece[2], piece[0])
        if my and my["type"] == Type.MENU:       # (the menu's own: nothing TheDiscDB files)
            entry["note"] = "leave unlabeled (the menu's own, your label says)"
        elif my:                                 # what you said this title is, in TheDiscDB's terms
            kind, name = discdb_label(my["type"], my["title"])
            # (or what the disc's menu files said, saved by the scan: not looked over by you yet)
            whose = "read off its menus" if my.get("source") == LABEL_MENUS else \
                "as labelled on another disc of yours" if my.get("source") == LABEL_SEEN else "your label"
            if my.get("source") == LABEL_MENUS:
                entry["from_menus"] = True
            entry.update(type=kind, title=name or (pt["title"] if kind == Type.MAIN_MOVIE else None),
                         description=my.get("description") or None, season=my["season"], episode=my["episode"],
                         note=("%s for %s (MakeMKV lists this copy of it instead)" % (whose, carried[t["title_id"]])
                               if t["title_id"] in carried else whose) +
                         (" (a promo: TheDiscDB files those as Trailer)" if my["type"] == Type.PROMO else ""))
            # (a type with no name isn't one TheDiscDB's form takes: left out, till it has one)
            entry["sent"] = bool(entry["title"])
            if entry["type"] and not entry["title"]:
                entry["unnamed"] = True
                entry["note"] = "your label has no name: left out (TheDiscDB needs a title)"
        labels.append(entry)
    return d, our, mk, pt, labels


def discdb_label(kind, title):
    """A label in TheDiscDB's terms, for what goes there (a packet, a suggested edit) and nowhere else: a Promo
    is a Trailer there, named by what it's for alone, as their other films' trailers are ("Previews - Daddy Day
    Care" -> "Daddy Day Care"; menus.ad_own). (kind, title)."""
    if kind != Type.PROMO:
        return kind, title
    from . import menus
    return Type.TRAILER, menus.ad_own(title)


COVER_CLEAN = 0.9         # how sure RapidOCR must be of a cover banner's line for its edition to count


def banner_edition(lines, least=COVER_CLEAN):
    """An edition on a cover's banner, from its lines of text ([(text, box, how sure)]), top to bottom: only a
    line read cleanly (least) and made of packaging words alone (packaging: "WIDESCREEN SPECIAL EDITION"), or
    two such lines one above the other ("SPECIAL" / "EDITION"); a name in it (a film's, a person's) and it isn't
    one. (text it was read from, the edition), or None."""
    clean = [t.strip() for t, _, sure in lines or [] if sure >= least and t.strip()]
    for k, text in enumerate(clean):
        for t in (text, " ".join(clean[k:k + 2]) if k + 1 < len(clean) else None):
            if t and packaging(t) and edition_in(t):
                return t, edition_in(t)
    return None


def release_edition(root, label=None, cover=True):
    """The edition a disc names itself, for TheDiscDB's release name, worked out as the disc's verified for
    submission (root: the drive, or a backup folder of it; not stored). In order: its own name (a DVD's
    InterActual disc.id or text data, a Blu-ray's metadata titles and menu project name); its volume label
    (label: the one recorded, for a backup folder, which has none); a banner on its cover, cleanly read and
    of edition words alone (banner_edition: RapidOCR's, the only reading that says how sure it is). A title's
    edition (The Iron Giant's Signature Edition button) is that title's, not the disc's: not looked at here.
    {"name", "from", "text"}, or None."""
    fmt, base = detect_format(root)
    if not fmt:
        return None
    meta = None
    if fmt == "DVD":
        names = [n for n in (interactual_name(root), dvd_text_name(base)) if n]
    else:
        from . import bdmenus
        meta = read_bd_meta(base)
        names = meta["names"] + bdmenus.menu_file_titles(root)
    for text, where in [(n, "its own name") for n in names] + [(volume_label(root) or label, "its volume label")]:
        if edition_in(text):
            return {"name": edition_in(text), "from": where, "text": text}
    if not cover:
        return None
    import tempfile
    try:
        from PIL import Image
        from . import menus
        with tempfile.TemporaryDirectory(prefix="disc_detective_") as tmp:
            c = extract_cover(root, fmt, tmp, meta)
            if not c or not c.get("image"):
                return None
            with Image.open(c["image"]) as im:
                lines = menus.rapid_lines(im.convert("RGB"))
    except Exception as exc:                  # (a cover's a nicety: never stops a submission)
        logger.info(i18n.log("cover banner: {error}", error=exc))
        return None
    found = banner_edition(sorted(lines or [], key=lambda x: x[1][1]))
    return {"name": found[1], "from": "its cover", "text": found[0]} if found else None


def plays_alone(our, source):
    """The title of ours that plays a clip MakeMKV lists on its own (00000.m2ts: 00100.mpls, if that plays only
    it), or None."""
    m = re.fullmatch(r"(\d+)\.m2ts", str(source or ""), re.I)
    if not m:
        return None
    return next((t["title_id"] for t in our if (t.get("clips") or "") == m.group(1)), None)


def build_packet(con, prefix, log_text, out_dir, log_name=None, every_title=True, root=None, find_edition=False):
    """A TheDiscDB submission packet: the one file their form takes, MakeMKV's log, in out_dir; and what's to go in
    their form, page by page (submission_steps), for the guide (packet_labels: your labels, the rest blank).
    every_title: the log was read with no minimum length, as TheDiscDB's are; one that wasn't is written, but the
    guide says to build it again. root: where the disc is (its drive, or a backup folder), for their scan;
    find_edition: the edition it names itself read from it there (release_edition), for the release's name."""
    h = resolve_hash(con, prefix)
    d, our, mk, pt, labels = packet_labels(con, h, log_text)
    truth = d["truth"] or d["best_guess"] or ""
    # part of a title not read: a dirty or damaged disc, and this reading isn't one to share
    short = lab_short_titles(log_text, [dict(t, id=t["title_id"]) for t in our], d["format"])
    by_title = {s["id"]: s for s in short}
    for l in labels:
        s = by_title.get(l["our_title"])
        if s:
            l["note"] = ("%s; " % l["note"] if l["note"] else "") + "read %d seconds short: part of it couldn't be read" % s["seconds"]
    matched = sum(1 for l in labels if l["our_title"])
    real = [l for l, m in zip(labels, mk["titles"]) if (m["duration"] or 0) >= JUNK_MAX]
    real_matched = sum(1 for l in real if l["our_title"])
    os.makedirs(out_dir, exist_ok=True)
    disc_no = pt["disc"] or 1
    log_file = log_name or "disc%02d.txt" % disc_no
    with open(os.path.join(out_dir, log_file), "w", encoding="utf-8", newline="") as fh:
        fh.write(reading_without_serials(log_text))     # (a reading given or kept before 2026-12-19 may have one)
    # (an older packet's other files: the guide has what they said now)
    edition = None
    if root and find_edition:
        try:
            edition = release_edition(root, d["label"])
        except OSError as exc:                # (unreadable: the guide does without)
            logger.info(i18n.log("edition of {disc}: {error}", disc=h[:8], error=exc))
    for old in ("labels.json", "checklist.md", "disc%02d-summary.txt" % disc_no):
        if os.path.exists(os.path.join(out_dir, old)):
            os.remove(os.path.join(out_dir, old))
    packet = {"content_hash": h, "format": d["format"], "label": d["label"], "truth": truth,
              "imdb_id": d["imdb_id"], "mastered": d["mastered"], "makemkv_disc_name": mk["disc_name"],
              "makemkv_log": log_file, "log_path": os.path.abspath(os.path.join(out_dir, log_file)),
              "matched": matched, "makemkv_titles": len(labels), "real_titles": len(real), "real_matched": real_matched,
              "labels": labels, "read_short": short, "every_title": every_title, "tmdb": disc_tmdb(d), "root": root,
              "edition": edition}
    packet["steps"] = submission_steps(packet, pt)
    return packet


def clean_asin(text):
    """An ASIN as typed or pasted (its listing's address will do: amazon.com/dp/B002CAWNHE?...): "B002CAWNHE", or
    None."""
    m = re.search(r"(?:/dp/|/gp/product/|^)([A-Z0-9]{10})(?:[/?#]|$)", (text or "").strip(), re.I)
    return m.group(1).upper() if m else None


def clean_upc(text):
    """A UPC/EAN as typed (spaces, dashes): its 12 or 13 digits, as their form takes it, or None."""
    d = re.sub(r"[\s\-]", "", text or "")
    return d if re.fullmatch(r"\d{12,13}", d) else None


def release_date(text):
    """A release date as typed or copied ("August 18, 2009", "Aug 18, 2009", "2009-08-18", "08/18/2009"): a date,
    or None."""
    t = re.sub(r"\s+", " ", re.sub(r"\s*,\s*", ", ", (text or "").strip()))
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%d %B %Y", "%d %b %Y"):
        try:
            return _dt.datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def submission_steps(pk, pt):
    """What goes in TheDiscDB's contribute form, a step per page of it, in its order: [{"head", "warn": [lines that
    stop the submission], "notes": [lines], "links": [(text, url)], "fields": [(the form's name for it, what to
    put, a note, what to copy for it: a field typed in or a path for its picker, None for one of its drop-downs)],
    "file": a file to upload, "titles": [(their Playlist number, type, name, season/episode)], "after": [lines
    under the rest], "inputs": [(key, name, note): boxes for what's found first, the edition's ASIN, UPC and date,
    kept in pk["release"]]}]. The app's guide shows them a page at a time; packet_checklist as text. pt: the disc's
    answer parsed (parse_truth), else read from the packet's.
    The words are the interface's, save each step's head (English, which it's known by: shown through ui()) and
    their form's own names for its fields and types, as thediscdb.com writes them."""
    pt = pt or parse_truth(pk.get("truth") or "")
    medium = {"Blu-ray": "Blu-ray", "DVD": "DVD"}.get(pk.get("format"), pk.get("format") or "Blu-ray")
    mastered = pk.get("mastered")
    steps = []

    def step(head, **kw):
        steps.append(dict({"head": head, "warn": [], "notes": [], "links": [], "fields": [], "file": None,
                           "titles": [], "after": []}, **kw))
    warn = []
    if pk.get("read_short"):
        shorts = ", ".join(ui_n("{title}, {n} second short", "{title}, {n} seconds short", s["seconds"], title=s["id"])
                           for s in pk["read_short"])
        warn.append(ui_n("Don't submit this reading yet: MakeMKV couldn't read all of this title ({titles}). Clean the "
                         "disc, scan it again so the lab reads it again, then build this again; still short, another "
                         "drive or copy may do better.",
                         "Don't submit this reading yet: MakeMKV couldn't read all of these titles ({titles}). Clean the "
                         "disc, scan it again so the lab reads it again, then build this again; still short, another "
                         "drive or copy may do better.", len(pk["read_short"]), titles=shorts))
    if not pk.get("every_title", True):
        warn.append(ui("This log is an older reading of MakeMKV's, at its minimum length, so titles shorter than that "
                       "aren't in it. TheDiscDB's list every title: put the disc in the drive and build this again."))
    film = pt["title"] or ""
    # (the edition the disc names itself, "Special Edition": the release's name, and what to look for)
    ed = (pk.get("edition") or {}).get("name")
    # the edition's details, found first and typed in (the guide's boxes: pk["release"]), then given back below in
    # their form's terms, the release's name made from them
    rel = pk.get("release") or {}
    asin, upc, date = clean_asin(rel.get("asin")), clean_upc(rel.get("upc")), release_date(rel.get("date"))
    notes = [ui("Sign in with GitHub, then Contribute."),
             ui("Have the disc in the drive, or a backup folder of the whole disc: their form scans it as you add "
                "it, its file list and AACS key file, not its video.") if medium == "Blu-ray" else
             ui("Have the disc in the drive, or a backup folder of the whole disc: their form scans it as you add "
                "it, its file list and IFO files, not its video."),
             ui("First, find this edition's Amazon listing, and type in its ASIN, UPC and release date: the guide "
                "makes the rest of their release page from them.")]
    if ed:
        notes.append(ui("The disc calls itself the {edition} ({where}: \"{words}\"): look for that edition.",
                        edition=ed, where=pk["edition"]["from"], words=pk["edition"]["text"]))
    if ed and mastered:
        after = ui("Several editions listed? Its name or cover says {edition}. It came out on or after the disc's "
                   "mastering date ({date}), and its runtime and studio match the disc.", edition=ed, date=mastered)
    elif ed:
        after = ui("Several editions listed? Its name or cover says {edition}. It came out on or after the disc's "
                   "mastering date, and its runtime and studio match the disc.", edition=ed)
    elif mastered:
        after = ui("Several editions listed? It came out on or after the disc's mastering date ({date}), and its "
                   "runtime and studio match the disc.", date=mastered)
    else:
        after = ui("Several editions listed? It came out on or after the disc's mastering date, and its runtime and "
                   "studio match the disc.")
    step(N_("Before you start"), warn=warn, notes=notes,
         links=[(ui("Find the edition on Amazon"), "https://www.amazon.com/s?k=%s&i=movies-tv" % urllib.parse.quote_plus(
                     " ".join(x for x in (film, ed, medium) if x))),
                ("Blu-ray.com", "https://www.blu-ray.com/search/?quicksearch=1&quicksearch_country=all"
                                "&quicksearch_keyword=%s&section=%s" % (urllib.parse.quote_plus(film),
                                                                         "bluraymovies" if medium == "Blu-ray"
                                                                         else "dvdmovies")),
                ("thediscdb.com/contribute", "https://thediscdb.com/contribute")],
         inputs=[("asin", "ASIN", ui("Amazon's id for it, in the listing's address: amazon.com/dp/B002CAWNHE")),
                 # (their form won't take it blank, nor anything but 12 or 13 digits: no box to tick, as the ASIN has)
                 ("upc", "UPC/EAN", ui("the barcode's number: the back of the case, or the listing's picture of it; "
                                       "the disc never carries it. Their form can't be sent without it")),
                 ("date", "Release Date",
                  ui("this edition's street date, not the film's: search its UPC (Blu-ray.com, shops) (on or after "
                     "{date}, the disc's mastering)", date=mastered) if mastered else
                  ui("this edition's street date, not the film's: search its UPC (Blu-ray.com, shops)"))],
         after=[after])
    tmdb = pk.get("tmdb")
    search = "%s%s" % (pt["title"] or "?", " (%s)" % pt["year"] if pt["year"] else "")
    # (its TMDB id only where it's known: otherwise their search, by the title, finds it as well)
    fields = [("TMDB ID", str(tmdb[1]), ui("a series: Switch to Series search first") if tmdb[0] == "tv" else "",
               str(tmdb[1]))] if tmdb else []
    fields += [("Search for", search, ui("IMDb {id}, to confirm the right one", id=pk["imdb_id"]) if pk.get("imdb_id") else "",
               search)]
    if pt["season"]:
        fields.append(("Season", str(pt["season"]), ui("disc {number}", number=pt["disc"] or "?"), str(pt["season"])))
    step(N_("Identify the release"), notes=[ui("Their form searches TMDB for the film or series.")], fields=fields)
    # (the release's name: its street date's year, then its edition or format, as theirs are; their form makes the
    # slug from it, putting the date's year first when the title hasn't got it)
    year = str(date.year) if date else (pk["mastered"][:4] if pk.get("mastered") else "YYYY")
    release = "%s %s" % (year, ed or medium)
    when = date and "%s %d, %d" % (date.strftime("%B"), date.day, date.year)    # (as Amazon writes it: their box reads it)
    if date:
        title_note = ui("its release year and the edition's name, as the disc gives it") if ed else \
            ui("its release year and format")
    else:
        title_note = ui("its street date's year and the edition's name, as the disc gives it") if ed else \
            ui("the edition's name: its street date's year and format, or what its cover calls it "
               "(\"2009 Special Edition\", \"2017 4K UHD - German\")")
    if mastered and not date:          # (the year's a guess from the mastering date, till the street date's in)
        title_note = ui("{note}; {year} is the year the disc was mastered: use the street date's if it's later",
                        note=title_note, year=year)
    step(N_("Release details"),
         fields=[("ASIN (required)", asin or "", "" if asin else ui("Amazon's id: type it in Before you start. None? "
                                                                    "Tick \"This release doesn't have an ASIN\""), asin),
                 ("UPC/EAN (required)", upc or "", "" if upc else ui("12 or 13 digits: type it in Before you start. "
                                                                     "Not found: wait to submit"), upc),
                 ("Release Date (required)", when or "", "" if when else ui("type it in Before you start"), when),
                 ("Front Image (required)", "", ui("this edition's cover, banners and all, not the film's poster "
                                                   "(TheDiscDB has that from TMDB); Back Image: the back (optional)"),
                  None),
                 ("Release Title (required)", release, title_note, release),
                 ("Release Slug (required)", discdb_slug(release).replace("yyyy", "YYYY"),
                  ui("their form makes it from the title: check it's this"), None),
                 ("Locale", "", ui("the edition's language and country (en-us, en-gb, de...)"), None),
                 ("Region Code", "",
                  ui("as the case says: a Blu-ray's is a letter, A, B or C, or ABC (region-free); the form's 1 is a DVD's")
                  if medium == "Blu-ray" else
                  ui("as the case says: a DVD's is a number, 1 (US and Canada) to 8, or 0 (region-free)"), None)])
    # (a set's disc by its number; one disc alone by its format, as most of theirs are: "DVD", 244 of 429 film DVDs)
    disc_name = "Disc %s" % pt["disc"] if pt.get("disc") else medium
    step(N_("Add the disc"),
         fields=[("Select Disc Root Folder", pk.get("root") or "",
                  ui("the drive itself, or the backup's folder, not the {folder} inside it",
                     folder="BDMV" if medium == "Blu-ray" else "VIDEO_TS"), pk.get("root")),
                 ("Disc Format", medium, ui("their scan picks it"), None),
                 ("Disc Title", disc_name, ui("what sets this disc apart, not the film's name, shown already "
                                              "(\"Disc 1\", \"Special Features\" in a set; both films' names on a "
                                              "double feature)"), disc_name),
                 ("Disc Slug", discdb_slug(disc_name), ui("the disc title in lower case, hyphens for spaces"),
                  discdb_slug(disc_name))])
    step(N_("Disc log"), fields=[("Manual Upload", pk["makemkv_log"],
                                  ui("MakeMKV's reading of every title (disc name \"{name}\"): no need to run their "
                                     "PowerShell or Bash command, which reads the disc again for the same log",
                                     name=pk["makemkv_disc_name"]),
                                  pk.get("log_path"))],
         file=pk.get("log_path"),
         after=[ui("Next, optional: Scan Disc in Browser, their test of reading a disc without MakeMKV; "
                   "or Skip and identify.")])
    sent = [l for l in pk["labels"] if l.get("sent", l["type"] or l["title"])]
    notes = [ui("Identify each title as below, by their Playlist column; Description is optional: what a title holds "
                "when its name doesn't say (\"Trailers for ...\").")]
    if pk["real_titles"] and pk["real_matched"] < pk["real_titles"] / 2:
        warn = [ui("Fewer than half the titles matched this disc's scan: make sure the log is from this disc.")]
    else:
        warn = []
    after = []
    if any(l["role"] == Role.EPISODE for l in pk["labels"]):
        after.append(ui("Episode order follows the disc's play-all; episode numbers assume the same number of episodes "
                        "on every disc of the season. Check them against the case."))
    unnamed = [l for l in pk["labels"] if l.get("unnamed")]
    if unnamed:
        after.append(ui("Not here yet, as they have no name (their form needs one): {titles}. Name them in Edit titles "
                        "and build this again.",
                        titles=", ".join("%s (%s)" % (l["our_title"], l["type"]) for l in unnamed)))
    read = [l for l in sent if l.get("from_menus")]
    if read:
        after.append(ui("Read off the disc's menus, not looked over by you: {titles}. Worth a look in Edit titles "
                        "(each one's menu button is there) before you submit.",
                        titles=", ".join(str(l["our_title"]) for l in read)))
    if len(sent) < len(pk["labels"]):
        k = len(pk["labels"]) - len(sent)
        after.append(ui_n("Leave the other {n} title blank (play-alls, copies, pieces, short clips and titles not "
                          "labelled yet).",
                          "Leave the other {n} titles blank (play-alls, copies, pieces, short clips and titles not "
                          "labelled yet).", k))
    step(N_("Identify the titles"), warn=warn, notes=notes, after=after,
         titles=[("%02d" % l["source"] if isinstance(l["source"], int) else str(l["source"] or ""),
                  l["type"] or "", l["title"] or "",
                  (naming.episode_code(int(l["season"]), episode_numbers(l["episode"])) or "") if l["season"] and l["episode"]
                  else "") for l in sent],
         # (the words a menu prints under a title's button: their form's optional Description, beside each)
         descriptions=[l.get("description") or "" for l in sent])
    step(N_("Review and submit"), notes=[ui("Submit For Review. It's listed under My Contributions; a reviewer's "
                                            "questions come under its Messages.")])
    return steps


def packet_checklist(pk, pt=None):
    """The submission's steps (submission_steps) as text, for the command line."""
    steps = pk.get("steps") or submission_steps(pk, pt)
    L = [ui("TheDiscDB submission: {disc}", disc=pk["truth"] or ui("unconfirmed disc")), ""]
    for i, s in enumerate(steps):
        L.append("## %s" % ui(s["head"]) if not i else "## %d. %s" % (i, ui(s["head"])))
        L += [ui("WARNING: {warning}", warning=w) for w in s["warn"]] + s["notes"]
        L += ["%s: %s" % (t, u) for t, u in s["links"]]
        for name, value, note, _ in s["fields"]:
            L.append("- [ ] %s%s%s" % (name, ": **%s**" % value if value else "", " (%s)" % note if note else ""))
        L += ["- [ ] " + ui("Find its {name} ({note})", name=name, note=note) for _, name, note in s.get("inputs", [])]
        if s["file"]:
            L.append("  (%s)" % s["file"])
        if s["titles"]:
            said = s.get("descriptions") or []
            if any(said):
                L.append("| %s | %s | %s | S/E | %s |" % (ui("Playlist"), ui("Type"), ui("Name"), ui("Description")))
                L.append("|---|---|---|---|---|")
                L += ["| %s | %s | %s | %s | %s |" % (src, kind, name.replace("|", "/"), se, (said[k] if k < len(said) else "").replace("|", "/"))
                      for k, (src, kind, name, se) in enumerate(s["titles"])]
            else:
                L.append("| %s | %s | %s | S/E |" % (ui("Playlist"), ui("Type"), ui("Name")))
                L.append("|---|---|---|---|")
                L += ["| %s | %s | %s | %s |" % (src, kind, name.replace("|", "/"), se) for src, kind, name, se in s["titles"]]
        L += s["after"] + [""]
    return "\n".join(L)


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

# a title's role in the command line's report, in the interface's words
ROLE_WORDS = {Role.FEATURE: N_("feature"), Role.EPISODE: N_("episode"), Role.VERSION: N_("version"), Role.EXTRA: N_("extra"),
              Role.PLAY_ALL: N_("play-all"), Role.DUPLICATE: N_("duplicate"), Role.SEGMENT: N_("segment"), Role.PROMO: N_("promo"),
              Role.DECOY: N_("decoy"), Role.JUNK: N_("junk"), Role.MENU: N_("menu"), Role.LOOP: N_("loop"), Role.LONGEST: N_("longest"),
              Role.PART: N_("part")}


def _pad(label, width):
    """A label translated, then padded: the report's columns line up in any language."""
    text = ui(label)
    return text + " " * max(1, width - len(text))


def label_said(t, my):
    """A title's note in the report with its label's name: 'from the menus: Extra "Arabian Nights"' for the bare
    note a label leaves ("from the menus: Extra"), else after the scan's own note; the note alone with no name, or
    one it already says (a Play All the menus call "Song Selection")."""
    note = t.get("note") or ""
    if not my or not my.get("title") or not my.get("type") or my["title"] in note:
        return note
    if my.get("source") == LABEL_MENUS:
        said = ui('from the menus: {type} "{title}"', type=my["type"], title=my["title"])
    elif my.get("source") == LABEL_SEEN:
        said = ui('as on another disc: {type} "{title}"', type=my["type"], title=my["title"])
    else:
        said = ui('your label: {type} "{title}"', type=my["type"], title=my["title"])
    bare = ("from the menus: %s", "as on another disc: %s", "your label: %s")
    if not note or any(note == b % my["type"] for b in bare):
        return said
    return note + " -- " + said


def print_report(rep):
    p = print
    top = lambda label, value: p(_pad(label, 14) + value)        # the case's lines, at the top
    more = lambda value: p(" " * 14 + value)
    fact = lambda label, value: p("  " + _pad(label, 12) + value)  # Disc facts
    p("=" * 72)
    p("%s  [%s]" % (rep["path"], rep["format"]))
    p(ui("STATUS: {status}", status=rep["status"]))
    if rep.get("best_guess"):
        p(ui("GUESS:  {guess}  [{source}]", guess=rep["best_guess"], source=rep["identified_by"]))
    p("=" * 72)
    top(N_("Fingerprint"), ui_n("{hash}  ({n} stream file)", "{hash}  ({n} stream files)", rep["stream_files"],
                               hash=rep["content_hash"]))
    if rep.get("personal_hit"):
        ph = rep["personal_hit"]
        top(N_("Case files"), ui("HIT: {truth}", truth=ph["truth"]) + (("  (%s)" % ph["notes"]) if ph.get("notes") else ""))
    db = rep["discdb"]
    if db["hit"]:
        h = db["hit"]
        top("TheDiscDB", ui("HIT via {source}", source=h["source"]))
        more("%s | %s | %s" % (h.get("title"), h.get("release"), h.get("disc")))
        named = [t for t in h["titles"] if (t.get("item") or {}).get("title")]
        for t in named[:25]:
            it = t["item"]
            se = " S%sE%s" % (it.get("season"), it.get("episode")) if it.get("episode") else ""
            p("                %-12s %8s  %-9s %s%s" % (t["source"], t["duration"], it.get("type") or "",
                                                     it.get("title"), se))
    else:
        top("TheDiscDB", ui("not found"))
        for n in db["near"]:
            more(ui("near match: {path} ({shared} of {total} large files identical)", path=n["path"],
                    shared=n["shared_large_files"], total=n["of"]))
    for e in db["errors"]:
        more(ui("note: {error}", error=e))

    p("")
    p(ui("Disc facts"))
    fact(N_("label"), rep["label"] or ui("(unknown; pass --label)"))
    lp = rep.get("label_parsed")
    if lp:
        bits = [ui("query '{query}'", query=lp.get("query"))]
        words = {"season": N_("season {value}"), "disc": N_("disc {value}"), "side": N_("side {value}"),
                 "year": N_("year {value}")}
        for k in ("season", "disc", "side", "year"):
            if lp.get(k):
                bits.append(ui(words[k], value=lp[k]))
        if lp.get("maybe_truncated"):
            bits.append(ui("possibly truncated, prefix search"))
        p(" " * 14 + "-> " + ", ".join(bits))
    if rep.get("provider"):
        fact(N_("provider"), rep["provider"])
    if rep.get("bd_meta") and (rep["bd_meta"]["names"] or rep["bd_meta"]["toc"]):
        fact(N_("BD meta"), "; ".join(rep["bd_meta"]["names"][:2]))
        for num, name in rep["bd_meta"]["toc"][:12]:
            more(ui("title {number}: {name}", number=num, name=name))
    fact(N_("mastered"), rep["mastered"] or "?")
    f = rep["facts"]
    kind = rep["kind"]
    if kind == "tv":
        fact(N_("looks like"), ui_n("TV: {n} episode of ~{minutes} min", "TV: {n} episodes of ~{minutes} min",
                                    f.get("episode_count", 0), minutes=f.get("episode_minutes", 0)))
    elif kind == "movie":
        fact(N_("looks like"), ui("movie: ~{minutes} min feature", minutes=f.get("feature_minutes", 0)))
    else:
        fact(N_("looks like"), ui("unknown"))
    if f.get("commentary_flagged"):
        fact(N_("commentary"), ui("flagged in audio track attributes"))
    po = rep.get("playlist_obfuscation")
    if isinstance(po, dict):
        fact(N_("protection"), (ui_n("{n} decoy title; using {title}", "{n} decoy titles; using {title}", po["decoys"],
                                     title=po["picked"]) if po["sure"] else
                                ui_n("{n} decoy title; guessing {title}", "{n} decoy titles; guessing {title}",
                                     po["decoys"], title=po["picked"])))
    elif po:
        fact(N_("warning"), ui("many feature-length playlists: possible playlist obfuscation"))
    for u in rep.get("unreadable") or []:     # (the disc had read errors there)
        fact(N_("warning"), ui("the disc had read errors in {file} ({titles})", file=u["file"],
                               titles=", ".join(u.get("titles") or []) or ui("no title of its own")))
    if rep.get("cover"):
        c = rep["cover"]
        where = c.get("image") if c.get("saved") else ui("found (save it with --out DIR)")
        fact(N_("cover art"), "%s%s" % (where or c.get("found"), (" (" + c["note"] + ")") if c.get("note") else ""))
    if rep.get("art"):
        a = rep["art"]
        fact(N_("picture"), ui("{what} from {source}: {image}", what=a["what"], source=a["source"], image=a["image"]))
        if a.get("credit"):
            more(a["credit"])
    if not rep.get("art") and rep.get("art_note"):
        fact(N_("picture"), rep["art_note"])
    for e in rep.get("art_errors") or []:
        fact(N_("picture"), "(%s)" % e)
    if rep.get("cover_ocr"):
        fact(N_("cover OCR"), " / ".join(x for x in rep["cover_ocr"] if x not in (rep.get("menu_ocr") or [])))
    if rep.get("menu_ocr"):
        fact(N_("menu OCR"), " / ".join(rep["menu_ocr"]))
    elif rep.get("cover") and rep["cover"].get("image"):
        fact(N_("cover OCR"), ui("no confident text (stylized artwork); view the image"))
    if rep.get("structure_error"):
        fact(N_("structure"), ui("could not parse: {error}", error=rep["structure_error"]))

    shown = without_lost_copies([t for t in rep["titles"] if t["role"] not in (Role.JUNK, Role.MENU, Role.LOOP)])
    loops = [t for t in rep["titles"] if t["role"] == Role.LOOP]
    junk = len(rep["titles"]) - len(shown)
    if shown:
        p("")
        hidden = ui_n("{n} short menu/logo clip hidden", "{n} short menu/logo clips hidden", junk - len(loops))
        if loops:
            hidden += ", " + ui_n("{n} menu loop hidden", "{n} menu loops hidden", len(loops))
        p(ui("Titles ({count} shown, {hidden})", count=len(shown), hidden=hidden))
        for t in sorted(shown, key=lambda t: ({Role.FEATURE: 0, Role.EPISODE: 1, Role.VERSION: 2, Role.PLAY_ALL: 3,
                                                Role.DUPLICATE: 4, Role.EXTRA: 5, Role.SEGMENT: 7}.get(t["role"], 6),
                                               t.get("episode_index", 0), _natural(t["id"]))):
            tracks = ""
            if t["audio"]:
                tracks = " " + ui("audio {tracks}", tracks=",".join((a["lang"] or "?") + ("*" if a["kind"] == "commentary"
                                                                                         else "") for a in t["audio"]))
            note = label_said(t, (rep.get("labels") or {}).get(t["id"]))
            role = ui("episode {number}", number=t["episode_index"]) if t.get("episode_index") else \
                ui(ROLE_WORDS[t["role"]]) if t["role"] in ROLE_WORDS else t["role"]
            p("  %-10s %-14s %8s %3d %s  %-18s%s%s" % (role, t["id"], hms(t["duration"]), t["chapters"], ui("ch"),
                                                       t.get("video") or "", tracks,
                                                       ("  - " + note) if note else ""))
    if rep.get("candidates"):
        p("")
        p(ui("Candidates"))
        for c in rep["candidates"]:
            ident = c.get("imdb_id") or ("tmdb-%s" % c["tmdb_id"] if c.get("tmdb_id") else "")
            p("  %5.1f  %-5s %s (%s) %s  [%s: %s]" % (c["score"], c["kind"], c["name"], c["year"], ident,
                                                    c.get("source", ""), c["why"]))
    if rep.get("episode_guess", {}).get("guess"):
        g = rep["episode_guess"]
        p("  " + ui("episode guess: {episodes}", episodes=", ".join(g["guess"])))
        p("  (%s)" % g["note"])
    elif rep.get("episode_guess", {}).get("note"):
        p("  " + ui("episodes: {note}", note=rep["episode_guess"]["note"]))
    elif rep.get("search_queries") and not rep.get("candidates") and not rep["discdb"]["hit"]:
        p("")
        p(ui("Search terms: {terms}", terms=" | ".join(q for q in rep["search_queries"] if q)))
    if rep.get("plex_names"):
        p("")
        p(ui("Plex naming"))
        for n in rep["plex_names"][:12]:
            p("  " + n)
    if rep.get("candidates_error"):
        p("  " + ui("lookup error: {error}", error=rep["candidates_error"]))
    if rep.get("recorded"):
        n = rep.get("evidence_stored")
        if rep.get("personal_hit"):
            p(ui_n("Updated in your case files with {n} evidence file ({path})",
                   "Updated in your case files with {n} evidence files ({path})", n, path=rep.get("library_path")) if n else
              ui("Updated in your case files ({path})", path=rep.get("library_path")))
        else:
            p(ui_n("Recorded in your case files with {n} evidence file ({path})",
                   "Recorded in your case files with {n} evidence files ({path})", n, path=rep.get("library_path")) if n else
              ui("Recorded in your case files ({path})", path=rep.get("library_path")))
            p(ui("Once you know what it is: --set-truth {hash} \"Title (Year)\"  or  \"Show S1 D2\"",
                 hash=rep["content_hash"][:8]))
    p("")


def commands_help():
    """The commands, for --help (docs/API.md has their answers)."""
    return ui("""commands (disc-detective COMMAND ..., docs/API.md has each one's answer):
  a disc's steps   scan DISC (the default), identify, menus, detect, credits; makemkv DISC; rip DISC --to DIR
  case files       case DISC, answer DISC "Title (Year)" | --forget, label DISC TITLE --type T --name N | --clear
  the data         data-info, data-update, data-refresh, film-credits IMDB_ID, find TEXT, posters IMDB_ID...,
                   episode SERIES SEASON EPISODE
  TheDiscDB        discdb-lists, tmdb-id DISC, packet DISC, packet-labels DISC, suggested DISC TITLE
  the drives       drives [--probe] [--models], disc-check PATH HASH, reading DISC
  the program      version [--check], tools, key-test tmdb|gemini, ask-ai IMAGE
  front ends       serve: these commands as JSON lines on stdin, their events on stdout""")


def make_parser():
    ap = argparse.ArgumentParser(prog="disc-detective", description=__doc__, epilog=commands_help(),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", help=ui("disc root(s) or full-disc backup folder(s)"))
    ap.add_argument("--db", default=default_library(),
                    help=ui("library database (default ~/.disc_detective/library.sqlite)"))
    ap.add_argument("--no-record", action="store_true", help=ui("don't record this scan in the library"))
    ap.add_argument("--keep-evidence", action="store_true",
                    help=ui("dev/test: also store IFOs, playlists and cover art so --corpus can re-parse the disc"))
    ap.add_argument("--corpus", action="store_true", help=ui("dev/test: re-parse every disc with stored evidence and score it"))
    ap.add_argument("--list", action="store_true", help=ui("list the discs in the library"))
    ap.add_argument("--to-submit", action="store_true",
                    help=ui("list the discs in your library that TheDiscDB doesn't have yet (submission candidates)"))
    ap.add_argument("--to-improve", action="store_true",
                    help=ui("list discs TheDiscDB has whose titles your scans can label better"))
    ap.add_argument("--set-truth", nargs=2, metavar=("HASH", "TRUTH"), help=ui('confirm a disc, e.g. 3EBA9FFF "Psych S1 D2"'))
    ap.add_argument("--set-notes", nargs=2, metavar=("HASH", "NOTES"), help=ui("attach notes to a disc"))
    ap.add_argument("--import-samples", metavar="DIR", help=ui("import old sample folders into the library"))
    ap.add_argument("--discdb-dir", help=ui("where the downloaded TheDiscDB index lives (default ~/.disc_detective/discdb)"))
    ap.add_argument("--discdb-update", action="store_true", help=ui("re-download the TheDiscDB index now"))
    ap.add_argument("--update-data", action="store_true", help=ui("download/refresh IMDb and TheDiscDB data now and exit"))
    ap.add_argument("--no-discdb-online", action="store_true",
                    help=ui("don't query thediscdb.com; use the downloaded index only"))
    ap.add_argument("--build-discdb-index", metavar="REPO",
                    help=ui("publisher: build the slim index from a TheDiscDB/data checkout and exit"))
    ap.add_argument("--index-out", default=DISCDB_INDEX_DB, help=ui("output file for --build-discdb-index"))
    ap.add_argument("--commit", help=ui("TheDiscDB/data commit recorded in the index (--build-discdb-index)"))
    ap.add_argument("--packet", metavar="HASH", help=ui("build a TheDiscDB submission packet for a disc in the library"))
    ap.add_argument("--makemkv-log", metavar="FILE", help=ui("saved 'makemkvcon -r info disc:0' output for --packet"))
    ap.add_argument("--makemkv-drive", default="disc:0",
                    help=ui("drive for MakeMKV when no log is given: a letter (E:) or MakeMKV's disc:N (default disc:0)"))
    ap.add_argument("--packet-dir", metavar="DIR", help=ui("where to write the packet (default thediscdb_<hash>)"))
    ap.add_argument("--discdb-repo", default=env("DISCDB"),
                    help=ui("local clone of github.com/TheDiscDb/data: offline lookup and posters "
                         "(or env DISC_DETECTIVE_DISCDB)"))
    ap.add_argument("--offline", action="store_true", help=ui("skip online lookups"))
    ap.add_argument("--no-tvmaze", action="store_true", help=ui("don't look up episode lists on TVmaze"))
    ap.add_argument("--tvmaze-dir", help=ui("where TVmaze answers are cached (default ~/.disc_detective/tvmaze)"))
    ap.add_argument("--episode-order", choices=("aired", "dvd"), default="aired",
                    help=ui("name episode files in aired order (Plex's default) or DVD order"))
    ap.add_argument("--imdb-dir", default=default_imdb_dir(),
                    help=ui("where IMDb datasets and the local index live (default ~/.disc_detective/imdb)"))
    ap.add_argument("--imdb-update", action="store_true", help=ui("re-download the IMDb datasets now"))
    ap.add_argument("--no-imdb", action="store_true", help=ui("don't use IMDb"))
    ap.add_argument("--tmdb-key", help=ui("optional TMDB API key, used when IMDb isn't confident (or env TMDB_API_KEY)"))
    ap.add_argument("--gemini-key", help=ui("optional Gemini API key: when nothing confident is found and the disc "
                                         "has pictures, Gemini looks at them (or env GEMINI_API_KEY)"))
    ap.add_argument("--subdl-key", help=ui("optional SubDL API key: a film or show the scan suspects is checked by its "
                                        "dialogue, the disc's subtitles against SubDL's (or env SUBDL_API_KEY)"))
    ap.add_argument("--label", help=ui("override the volume label"))
    ap.add_argument("--out", help=ui("save extracted cover art to this folder"))
    ap.add_argument("--no-cover", action="store_true", help=ui("skip cover art extraction"))
    ap.add_argument("--no-art", action="store_true", help=ui("don't look up a poster / box art"))
    ap.add_argument("--art-dir", help=ui("artwork cache (default: 'art' beside the library)"))
    ap.add_argument("--json", action="store_true", help=ui("print JSON instead of a report"))
    ap.add_argument("--events", action="store_true",
                    help=ui("print the scan's progress as JSON lines on stdout (\"api\": 1), its report in the last"))
    ap.add_argument("--steps", type=_scan_steps, metavar="STEPS",
                    help=ui("the scan's optional steps to run, comma-separated: menus (a look at a DVD's menus in VLC "
                            "when nothing names the disc), detect (Detect titles), dialogue (what's said compared with "
                            "the suspected film's subtitles, with a SubDL key), credits (its rating card and credits "
                            "read when nothing names it for sure). Default: all. The disc's own files are always read"))
    ap.add_argument("--skip", type=_scan_steps, default=(), metavar="STEPS", help=ui("optional steps to leave out"))
    ap.add_argument("--detect-when", choices=("uncertain", "unknown"), default="uncertain",
                    help=ui("Detect titles during a scan when the film isn't certain (default), or on every disc "
                            "whose titles aren't known yet"))
    ap.add_argument("--detect-formats", type=_disc_formats, default=("DVD", "Blu-ray"), metavar="FORMATS",
                    help=ui("the formats Detect titles runs on during a scan, comma-separated: dvd, bluray (default both)"))
    ap.add_argument("--every-title", action="store_true",
                    help=ui("Detect titles reads menus for copies and Play Alls too (slower: a picture for every title)"))
    ap.add_argument("--vlc", help=ui("VLC's folder (default: where it's installed)"))
    ap.add_argument("--ffmpeg", metavar="FILE", help=ui("FFmpeg's program, used instead of the one found (empty: the "
                                                        "one found)"))
    ap.add_argument("--tesseract", metavar="FILE", help=ui("Tesseract's program, used instead of the one found "
                                                           "(empty: the one found)"))
    ap.add_argument("--state", metavar="FILE",
                    help=ui("an earlier step's report (from --save): this disc's, its steps aren't run again and its "
                            "guesses and stakeout are built on; another disc's isn't used"))
    ap.add_argument("--save", metavar="FILE", help=ui("write this step's report here, for a later step's --state"))
    ap.add_argument("--to", metavar="DIR", help=ui("rip: the folder the files go in, as Plex has them"))
    ap.add_argument("--titles", type=lambda t: [w.strip() for w in t.split(",") if w.strip()], metavar="IDS",
                    help=ui("rip: just these titles, comma-separated (00034.mpls, Title 3); default: the feature or "
                            "the episodes"))
    ap.add_argument("--extras", action="store_true", help=ui("rip: the extras too"))
    ap.add_argument("--original-language", action="store_true",
                    help=ui("rip: a film or show in its original language by default, not this computer's"))
    ap.add_argument("--makemkvcon", metavar="FILE", help=ui("MakeMKV's command-line tool (default: where it's installed)"))
    ap.add_argument("--menus-again", action="store_true",
                    help=ui("scan: read the disc's menus again for its name, even when it's named (Detect titles "
                            "found several films)"))
    ap.add_argument("--no-follow-up", action="store_true",
                    help=ui("detect: don't scan again when the titles settle the show or find several films; the "
                            "report says what's next (follow_up)"))
    ap.add_argument("--notes", action="store_true",
                    help=ui("serve: send the log's lines to the client as note events, instead of the log files"))
    ap.add_argument("--work", metavar="DIR",
                    help=ui("keep the menus' pictures here, for a later step to read (default: a folder gone when "
                            "the command ends)"))
    # (your case files' commands: cases.py)
    ap.add_argument("--forget", action="store_true", help=ui("answer: forget your answer for the disc"))
    ap.add_argument("--type", help=ui("label: the title's type, TheDiscDB's word (MainMovie, Episode, Extra, "
                                      "DeletedScene, Trailer...)"))
    ap.add_argument("--name", help=ui("label: the title's name"))
    ap.add_argument("--season", help=ui("label: an episode's season"))
    ap.add_argument("--episode", help=ui("label: an episode's number (or numbers: 1-2)"))
    ap.add_argument("--clear", action="store_true", help=ui("label: remove your label for the title"))
    # (the data's, TheDiscDB's and the drives' commands: services.py)
    ap.add_argument("--data", type=_data_kinds, metavar="KINDS",
                    help=ui("data-update: which data, comma-separated: imdb, discdb (default both)"))
    ap.add_argument("--force", action="store_true", help=ui("data-update: download it again even if it's current"))
    ap.add_argument("--probe", action="store_true",
                    help=ui("drives: ask each drive whether it has a disc and what it's called"))
    ap.add_argument("--models", action="store_true", help=ui("drives: each drive's make and model"))
    ap.add_argument("--check", action="store_true", help=ui("version: ask GitHub for a newer one first"))
    return ap


def _data_kinds(text):
    """--data: imdb, discdb."""
    got = tuple(w.strip().lower() for w in text.split(",") if w.strip())
    bad = [w for w in got if w not in ("imdb", "discdb")]
    if bad:
        raise argparse.ArgumentTypeError(ui("no such data: {kinds} (imdb, discdb)", kinds=", ".join(bad)))
    return got


# the commands: the first word (disc-detective detect E: ...); none, a scan
STEP_COMMANDS = ("scan", "identify", "menus", "detect", "credits")
CASE_COMMANDS = ("case", "answer", "label")     # (your case files', cases.py: no drive read)
SERVICE_COMMANDS = ("data-info", "data-update", "data-refresh", "film-credits", "find", "posters", "episode",
                    "discdb-lists", "tmdb-id", "packet", "packet-labels", "suggested", "drives", "disc-check",
                    "reading", "version", "tools", "key-test", "ask-ai")
# (the data's, TheDiscDB's and the drives': services.py; no drive taken for a read)
COMMANDS = STEP_COMMANDS + ("makemkv", "rip") + CASE_COMMANDS + SERVICE_COMMANDS + ("serve",)
DISC_COMMANDS = STEP_COMMANDS[1:] + ("makemkv", "rip") + CASE_COMMANDS      # (a disc named first, always)


def read_state(path):
    """A state file (--state, a --save's): the report it holds."""
    with open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    if not isinstance(state, dict) or not state.get("content_hash"):
        raise SystemExit(ui("{path} isn't a disc's report (from --save)", path=path))
    state.pop("api", None)
    return state


def write_state(path, rep):
    """A report kept for a later step (--save): JSON, with the API's version."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        json.dump(dict(rep, api=CLI_API), fh, indent=1, default=str)
    os.replace(tmp, path)


SCAN_STEPS = ("menus", "detect", "dialogue", "credits")     # (a scan's steps that can be left out; identifying it always runs)


def _scan_steps(text):
    """--steps/--skip: a comma-separated list of SCAN_STEPS."""
    got = tuple(w.strip().lower() for w in text.split(",") if w.strip())
    bad = [w for w in got if w not in SCAN_STEPS]
    if bad:
        raise argparse.ArgumentTypeError(ui("no such step: {steps} (the steps: {known})", steps=", ".join(bad),
                                            known=", ".join(SCAN_STEPS)))
    return got


def _disc_formats(text):
    """--detect-formats: dvd, bluray."""
    names = {"dvd": "DVD", "bluray": "Blu-ray", "blu-ray": "Blu-ray", "bd": "Blu-ray"}
    got = tuple(w.strip().lower() for w in text.split(",") if w.strip())
    bad = [w for w in got if w not in names]
    if bad:
        raise argparse.ArgumentTypeError(ui("no such format: {formats} (dvd, bluray)", formats=", ".join(bad)))
    return tuple(dict.fromkeys(names[w] for w in got))


def scan_steps(args):
    """The optional steps a scan runs (args: the command line's): --steps (default all), less --skip."""
    steps = getattr(args, "steps", None)
    return set(SCAN_STEPS if steps is None else steps) - set(getattr(args, "skip", None) or ())


def cli_args(argv):
    """The command line's settings from its words (a front end's, the GUI's settings put as a command line: one way
    in for every client)."""
    args = make_parser().parse_intermixed_args(list(argv))
    args.db = os.path.abspath(args.db)
    hide_secrets(args.tmdb_key, args.gemini_key, args.subdl_key)
    return args


def default_args(**overrides):
    """Settings as the command line would set them, for other front ends (the GUI)."""
    args = make_parser().parse_args([])
    for k, v in overrides.items():
        setattr(args, k, v)
    args.db = os.path.abspath(args.db)
    return args


def makemkv_log_store(h):
    """MakeMKV's reading of a disc, kept for its rips and TheDiscDB packets: every title, with no minimum length
    (TheDiscDB's logs list them all: Heat's Blu-ray, 32 titles, 19 under 2 minutes)."""
    return os.path.join(os.path.dirname(default_library()), "makemkv_logs", "%s-all.txt" % h)


def makemkv_old_log_store(h):
    """A reading kept before 2026-11-11, at MakeMKV's minimum length: its shortest titles left out, and the others
    numbered differently, so no rip takes it. A packet does, with the disc out of the drive, and says so."""
    return os.path.join(os.path.dirname(makemkv_log_store(h)), "%s.txt" % h)


def main():
    ap = make_parser()
    argv = sys.argv[1:]
    command = "scan"
    if argv[:1] and argv[0] in COMMANDS:     # (disc-detective scan E: ..., the same as disc-detective E: ...)
        command, argv = argv[0], argv[1:]
    args = ap.parse_intermixed_args(argv)     # (a disc's words after options too: label E: --db x "Title 3")
    hide_secrets(args.tmdb_key, args.gemini_key, args.subdl_key)
    args.command = command
    if command in DISC_COMMANDS and not args.paths:
        ap.error(ui("{command} needs a disc: disc-detective {command} E:", command=command))
    if (args.state or args.save) and len(args.paths) > 1:
        ap.error(ui("--state and --save are for one disc at a time"))
    if command == "rip" and not args.to:
        ap.error(ui("rip needs a folder for the files: --to DIR"))
    if args.build_discdb_index:
        discdb_build_index(args.build_discdb_index, os.path.abspath(args.index_out), args.commit, log=log)
        return
    try:
        logs = setup_logging()
    except OSError:
        logs = None                           # read-only home: run without log files
    logger.info(i18n.log("disc-detective {version}: {arguments}", version=VERSION, arguments=shown_cli(sys.argv[1:])))
    try:
        _main(args, ap)
    except SystemExit:
        raise
    except Exception as exc:
        # the traceback to errors.log; the terminal gets what went wrong and where the details are
        logger.exception(i18n.log("command failed"))
        said = ui("command failed: {error}: {detail}", error=type(exc).__name__, detail=exc)
        if logs:
            said += "\n" + ui("Details are in {path}", path=os.path.join(logs, "errors.log"))
        print(said, file=sys.stderr)
        sys.exit(1)


CLI_API = 1          # (the shape of --json's and --events' output: jobs.API)
# what a scan's end says to the shell: done 0, failed 1, bad arguments 2 (argparse's)
# 5: a rip done with some of its titles not ripped; 6: the disc isn't the report's; 7: a disc your case files don't have
EXIT_CODES = {"failed": 1, "stopped": 1, "bad-request": 2, "disc-removed": 3, "drive-busy": 4, "partly": 5,
              "other-disc": 6, "unknown-disc": 7, "cancelled": 130}


class CommandRefused(Exception):
    """A command that can't start (its tool missing): what to tell, and its exit code's name (EXIT_CODES)."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


def use_tools(args):
    """The copies of FFmpeg and Tesseract a command was given (--ffmpeg, --tesseract) used from now on, in this
    process (tools.choose): an empty one, the one found again. Neither given: as they were. tools doesn't choose
    (it tells of copies typed in Settings, not yet saved)."""
    if getattr(args, "command", None) == "tools":
        return
    ffmpeg, tesseract = getattr(args, "ffmpeg", None), getattr(args, "tesseract", None)
    if ffmpeg is not None or tesseract is not None:
        from . import tools
        now = dict(tools.chosen())
        now.update({k: v for k, v in (("ffmpeg", ffmpeg), ("tesseract", tesseract)) if v is not None})
        tools.choose(now)


def command_job(path, args, state=None, unlocked=None, disc_gone=None):
    """One command on one disc as a jobs.Job, not started (args.command: a step of the scan, scan.COMMANDS;
    makemkv; rip): the command line's and serve's alike. What it knows of an earlier step is handed in: state (a
    report: --state's, or serve's request's), --makemkv-log (MakeMKV's reading). unlocked: a Blu-ray's unlock kept
    across commands ({(path, fingerprint): the disc}: serve's). Its answer: a step's report (--save writes it),
    MakeMKV's reading, or the rip's (ripping.rip). CommandRefused when it can't start."""
    from . import jobs
    from . import menus
    from . import scan as scan_mod
    command = getattr(args, "command", None) or "scan"
    if command in CASE_COMMANDS:
        from . import cases
        return cases.job(args)
    use_tools(args)
    if command in SERVICE_COMMANDS:
        from . import services
        return services.job(args, state)
    if state is None and getattr(args, "state", None):
        state = read_state(args.state)
    if getattr(args, "work", None):
        menus.use_work_dir(args.work)
    exe = None
    if command in ("makemkv", "rip"):
        exe = getattr(args, "makemkvcon", None) or find_makemkvcon()
        if not exe:
            raise CommandRefused(ui("MakeMKV's command-line tool (makemkvcon) wasn't found: install MakeMKV, or give "
                                    "it (--makemkvcon)"), "no-makemkv")

    def scanner(job):
        return scan_mod.Scan(args, events=job.emit, disc_gone=job.disc_gone, stop=job.stop, unlocked=unlocked)

    def work(job):
        from . import ripping
        if command == "makemkv":
            return ripping.makemkv_read(path, exe, job, save=args.makemkv_log)
        if command == "rip":
            rep = state
            if rep is None:              # (alone: the disc identified first, no step that's left out)
                rep = scanner(job).command("identify", path, args)
            return ripping.rip(path, rep, args.to, exe, job, extras=args.extras,
                               selected=set(args.titles) if args.titles else None, reading_file=args.makemkv_log,
                               library=args.db, **({"original": True} if args.original_language else {}))
        rep = scanner(job).command(command, path, args, state)
        if getattr(args, "save", None):
            write_state(args.save, rep)
        return rep
    return jobs.Job(command, work, drive=path, disc_gone=disc_gone)


def job_exit_code(job):
    """What a command's job says to the shell (EXIT_CODES; 0 when done)."""
    if job.error:
        return EXIT_CODES.get(job.error["code"], 1)
    got = job.result
    if job.kind == "rip" and got:
        if got.get("removed"):
            return EXIT_CODES["disc-removed"]
        if got.get("cancelled"):
            return EXIT_CODES["cancelled"]
        if len(got["files"]) < got["planned"]:
            return EXIT_CODES["partly"]
    if job.stop.is_set():
        return EXIT_CODES["cancelled"]
    return 0


def cli_command(path, args):
    """One command on one disc from the command line (command_job, its thread watched here): its answer and its
    exit code. --events: each event a JSON line on stdout, the answer in the last; otherwise the lines on stderr,
    as ever. Ctrl+C calls it off (cancelled, 130); twice, it's left at once."""
    try:
        job = command_job(path, args)
    except CommandRefused as exc:
        print(str(exc), file=sys.stderr)
        return None, EXIT_CODES.get(exc.code, EXIT_CODES["failed"])
    if args.events:
        job.on(lambda ev: print(json.dumps(ev, default=str), flush=True))
    else:
        job.on(_said_on_stderr)
    job.start()
    asked = False
    while True:
        try:
            if job.wait(0.2):
                break
        except KeyboardInterrupt:
            if asked:
                print(ui("called off"), file=sys.stderr, flush=True)
                return None, EXIT_CODES["cancelled"]
            asked = True
            print(ui("calling it off (Ctrl+C again to leave at once)..."), file=sys.stderr, flush=True)
            job.cancel()
    return (None if job.error else job.result), job_exit_code(job)


def print_rip(got):
    """A rip's answer, for someone reading: each file, and what didn't rip."""
    for f in got["files"]:
        print(f)
    print(ui_n("{ripped} of {n} title ripped", "{ripped} of {n} titles ripped", got["planned"], ripped=len(got["files"])),
          file=sys.stderr)
    for t in got["missing"]:
        print(ui("not ripped: {title} (MakeMKV doesn't list it)", title=t), file=sys.stderr)
    for f in got["failed"]:
        print(ui("not ripped: {title} ({why})", title=f["title_id"], why=f["why"]), file=sys.stderr)
    if got.get("problem"):
        print(ui("MakeMKV says: {problem}", problem=got["problem"]["message"]), file=sys.stderr)
    for sh in got.get("short") or []:
        print(ui_n("{title} reads {n} second short: compare it", "{title} reads {n} seconds short: compare it",
                   sh["seconds"], title=sh["id"]), file=sys.stderr)


def _said_on_stderr(ev):
    """A scan's events, for someone reading (no --events): its lines and notices on stderr, what stopped it."""
    kind = ev.get("event")
    if kind == "status" and not ev.get("key"):          # (core.log's lines, as the command line always showed them)
        print(ev.get("text"), file=sys.stderr, flush=True)
    elif kind == "notice":
        words = {"sting": ui("setting up our own playlists for titles MakeMKV doesn't list"),
                 "renumbered": ui("MakeMKV numbers the titles differently now: reading the disc again"),
                 "unsupported": ui("Detect titles couldn't read this disc's menus (the log has why)"),
                 "no-vlc": ui("Detect titles needs VLC for a DVD's menus: install it, or give its folder (--vlc)"),
                 "no-makemkv": ui("Detect titles needs MakeMKV to open a Blu-ray: install it"),
                 "no-reader": ui("Detect titles needs RapidOCR, which isn't working here (the log has why)"),
                 "no-menu": ui("no menu answered on this disc"),
                 "other-disc": ui("the state handed in is another disc's: not used")}
        print(words.get(ev.get("what"), ev.get("what")), file=sys.stderr, flush=True)
    elif kind == "notice" and ev.get("what") in ("sting", "renumbered"):
        pass
    elif kind == "error":
        print(ui("it stopped: {error}", error=ev.get("message")), file=sys.stderr, flush=True)


def _main(args, ap):
    import tempfile
    if getattr(args, "command", None) == "serve":   # (commands as JSON lines on stdin, events on stdout: serve.py)
        from . import serve
        sys.exit(serve.main(args))
    if args.offline:
        args.tmdb_key = None
        os.environ.pop("TMDB_API_KEY", None)
    if args.update_data:
        for k, v in update_data(args, force=True, log=log).items():
            log(Said("{what}: {result}", what=k, result=v))
        return
    args.db = os.path.abspath(args.db)
    if args.command in SERVICE_COMMANDS:  # (the data's, TheDiscDB's, the drives': their answer as JSON)
        got, code = cli_command(args.paths[0] if args.paths else "", args)
        if got is not None and not args.events:
            print(json.dumps(dict(got, api=CLI_API), indent=2, default=str))
        if code:
            sys.exit(code)
        return
    if args.command in CASE_COMMANDS:     # (your case files' commands: one disc, its words after it)
        from . import cases
        got, code = cli_command(args.paths[0], args)
        if got is not None:
            if args.json or args.events:
                if not args.events:
                    print(json.dumps(dict(got, api=CLI_API), indent=2, default=str))
            elif args.command == "case":
                cases.print_case(got)
            elif args.command == "answer":
                print(ui("{disc}: your answer is {truth}", disc=got["hash"][:8], truth=got["truth"]) if got["truth"]
                      else ui("{disc}: your answer forgotten", disc=got["hash"][:8]))
            else:
                print(ui("{disc} {title}: labelled {label}", disc=got["hash"][:8], title=got["title_id"],
                         label=", ".join(str(w) for w in (got["label"] or {}).values() if w) or ui("(none)")))
        if code:
            sys.exit(code)
        return
    args.library = library_open(args.db)
    try:
        if args.import_samples:
            import_samples(args.library, args.import_samples)
        if args.set_truth:
            set_field(args.library, args.set_truth[0], "truth", args.set_truth[1])
        if args.set_notes:
            set_field(args.library, args.set_notes[0], "notes", args.set_notes[1])
        if args.list:
            list_library(args.library)
        if args.to_submit or args.to_improve:
            index = discdb_index_open(args.discdb_dir or default_discdb_dir(), allow_download=not args.offline)
            online = not args.offline and not args.no_discdb_online
            if args.to_submit:
                list_submission_candidates(args.library, index, online)
            if args.to_improve:
                if args.to_submit:
                    print()
                list_improvement_candidates(args.library, index, online)
        if args.packet:
            h = resolve_hash(args.library, args.packet)
            stored, old = makemkv_log_store(h), makemkv_old_log_store(h)
            every = True
            if args.makemkv_log:                 # (yours: taken as read with no minimum, as TheDiscDB asks)
                with open(args.makemkv_log, encoding="utf-8", errors="replace") as fh:
                    log_text = fh.read()
            elif os.path.exists(stored):
                log(Said("using MakeMKV's saved reading of this disc"))
                with open(stored, encoding="utf-8", errors="replace") as fh:
                    log_text = fh.read()
            else:
                try:
                    log_text = run_makemkv(args.makemkv_drive)
                except SystemExit:
                    if not os.path.exists(old):
                        raise
                    log(Said("MakeMKV couldn't read the disc: using an older saved reading, which leaves out its shortest titles"),
                        "bad")
                    with open(old, encoding="utf-8", errors="replace") as fh:
                        log_text = fh.read()
                    every = False
                else:
                    label = args.library.execute("SELECT label FROM discs WHERE hash=?", (h,)).fetchone()[0]
                    mk = parse_makemkv_log(log_text)
                    if label and label in (mk["volume"], mk["disc_name"]):   # (this disc's: kept for next time)
                        os.makedirs(os.path.dirname(stored), exist_ok=True)
                        with open(stored, "w", encoding="utf-8", newline="") as fh:
                            fh.write(log_text)
            out_dir = args.packet_dir or "thediscdb_%s" % h[:8]
            pk = build_packet(args.library, h, log_text, out_dir, every_title=every)
            print(ui_n("Log written to {path}: {matched} of {n} title over 2 minutes matched to the scan",
                       "Log written to {path}: {matched} of {n} titles over 2 minutes matched to the scan",
                       pk["real_titles"], path=pk["log_path"], matched=pk["real_matched"]))
            print()
            print(packet_checklist(pk))
            for s in pk["read_short"]:
                print(ui_n("WARNING: {title} read {n} second short: a dirty or damaged disc? Don't submit this reading yet",
                           "WARNING: {title} read {n} seconds short: a dirty or damaged disc? Don't submit this reading yet",
                           s["seconds"], title=s["id"]))
        with tempfile.TemporaryDirectory(prefix="disc_detective_") as tmp:
            args.tmp_out = tmp
            if args.corpus:
                corpus_summary(args.library, args)
            reports, worst = [], 0
            for path in args.paths:
                a = argparse.Namespace(**vars(args))
                if len(args.paths) > 1 and args.out:
                    a.out = os.path.join(args.out, re.sub(r"[^\w.-]+", "_", path).strip("_") or "disc")
                rep, code = cli_command(path, a)
                worst = worst or code
                if rep is None:
                    continue
                if args.command == "makemkv":
                    if not (args.events or args.makemkv_log):
                        print(rep)
                    continue
                if args.command == "rip":
                    if args.json and not args.events:
                        print(json.dumps(dict(rep, api=CLI_API), indent=2, default=str))
                    elif not args.events:
                        print_rip(rep)
                    continue
                reports.append(rep)
                if not (args.json or args.events):
                    print_report(rep)
            if args.json and reports and not args.events:
                out = [dict(r, api=CLI_API) for r in reports]
                print(json.dumps(out if len(out) > 1 else out[0], indent=2, default=str))
            if worst:
                sys.exit(worst)
        if not (args.paths or args.corpus or args.list or args.set_truth or args.set_notes
                or args.import_samples or args.packet or args.to_submit or args.to_improve):
            ap.error(ui("give a disc path, or one of --list, --to-submit, --to-improve, --corpus, --set-truth, "
                        "--import-samples, --packet"))
    finally:
        args.library.close()


if __name__ == "__main__":
    main()
