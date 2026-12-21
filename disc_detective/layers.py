"""Where a disc's layers turn, and where in a title each turn falls: the rip's time left (ripping._Eta) follows the
drive's speed, which rises across a layer read from the middle out and falls across the next, read from the edge back
in (one-way paths: every two-layer film disc we've met). A title crossing a turn slows from that point.

The drive says where each layer ends (a DVD's physical format, a Blu-ray's disc information); Windows says where a
title's files sit. Only on Windows so far: elsewhere, or when the drive won't say, no turns (the speed curve as seen).
Reads a few sectors' worth of answers from the drive: done before MakeMKV opens the disc, never while it reads.

Checked on three discs in the Pioneer BDR-XD07U (temp/reader_outputs/rip_traces/README.md): Enchanted's DVD film turns
at 50.7% (its speed turned at ~52%), Serenity's Blu-ray film at 63.2% (~62%), Batman Begins 4K's at 50.8% (read at one
speed throughout in 4K: no turn to see)."""
import glob
import logging
import os
import struct
import sys

from . import i18n

logger = logging.getLogger("disc_detective")

SECTOR = 2048                           # bytes in a disc's sector: a UDF file system's block too
DVD_FIRST_SECTOR = 0x30000              # a DVD's first data sector's physical number (logical 0)
DI_UNIT = 64                            # bytes in each of a Blu-ray's disc information units, one per layer
STRUCTURE_BYTES = 4100                  # the most a disc structure answer is asked for (a 4-byte header first)
MEDIA_DVD, MEDIA_BD = 0, 1              # READ DISC STRUCTURE's media types
# sectors in a full layer, by format: a single-layer DVD's 4.7 GB, a Blu-ray's 25 GB (a disc's own layers, if bigger:
# layer_size). Where a title sits on a layer is told against it (ripping's places: the radius it's read at)
LAYER_SECTORS = {"DVD": 2295104, "Blu-ray": 12219392}
SPOTS = 20                              # points along a title its place on the disc is told by (spots)


def dvd_turns(answer):
    """The logical sectors a DVD's layers end at, but the last: [layer 0's end] for a two-layer disc on one path out
    and back, [] for one layer. None for two layers each read outward (parallel paths: no turn back in), or an answer
    too short. answer: READ DISC STRUCTURE's (DVD, format 0), its 4-byte header first."""
    if len(answer) < 4 + 16:
        return None
    d = answer[4:]
    if (d[2] >> 5) & 3 == 0:
        return []
    if not d[2] & 0x10:                 # (parallel track paths)
        return None
    end_l0 = int.from_bytes(d[12:16], "big")
    return [end_l0 - DVD_FIRST_SECTOR + 1]


def bd_turns(answer):
    """The logical sectors a Blu-ray's layers end at, but the last ([] for one layer): each layer's size from its
    disc information unit ("DI", its data zone's first and last physical sectors), added up. None when no unit reads.
    answer: READ DISC STRUCTURE's (Blu-ray, format 0), its 4-byte header first.

    Example: Serenity, two units of 10,731,871 sectors: [10731871]."""
    sizes, at = [], 4
    while at + DI_UNIT <= len(answer) and answer[at:at + 2] == b"DI":
        first, last = struct.unpack(">II", answer[at + 24:at + 32])
        if last < first:
            break
        sizes.append(last - first + 1)
        at += DI_UNIT
    if not sizes:
        return None
    ends, total = [], 0
    for size in sizes[:-1]:
        total += size
        ends.append(total)
    return ends


def title_turns(runs, ends):
    """The fractions of a title's sectors at which it crosses into the next layer, in order, each strictly between 0
    and 1. runs: its files' pieces on the disc, in playing order, [(first sector, sectors)]; ends: the sectors layers
    end at (dvd_turns / bd_turns)."""
    total = sum(n for _x, n in runs)
    if total <= 0:
        return []
    out = []
    for end in ends:
        before = sum(min(n, max(0, end - first)) for first, n in runs)
        if 0 < before < total:
            out.append(before / total)
    return out


def title_files(root, title, shared=False):
    """The files a title of a scan plays, in order, as paths under the disc's root, or [] when that can't be said: a
    Blu-ray playlist's clips (its clip_list), a DVD title's title set's VOBs when it's that set's only title (a set's
    titles share its VOBs: which part is whose, unread). title: a scan's title ({"id", "clip_list" or "group"});
    shared: its title set has other titles."""
    clips = [c for c in (title.get("clip_list") or "").replace(",", " ").split() if c]
    if clips:
        return [os.path.join(root, "BDMV", "STREAM", c + ".m2ts") for c in clips]
    group = (title.get("group") or "").split()
    if len(group) == 2 and group[0] == "VTS" and group[1].isdigit() and not shared:
        n = int(group[1])
        return sorted(glob.glob(os.path.join(root, "VIDEO_TS", "VTS_%02d_[1-9].VOB" % n)))
    return []


def layout(drive, titles, fmt):
    """Where the disc in drive has its layers end and its titles sit: {"ends": the sectors its layers end at but the
    last (dvd_turns / bd_turns), "runs": {title id: its files' pieces on the disc, in playing order, [(first sector,
    sectors)], "own": {the ids of those whose files are theirs alone}} for the titles given (a scan's) whose files
    can be said (title_files: a DVD title sharing its title set, the set's: near enough for where it sits, not for where
    it turns); None when it can't be read (then why's logged). drive: the disc's root ("E:/"); fmt: "DVD" or "Blu-ray". Never raises: where things sit
    refines the time left, a rip doesn't need it."""
    if sys.platform != "win32":
        logger.info(i18n.log("layer turns: not read on this system"))
        return None
    try:
        from . import layers_win as win
        if not win.disc_drive(drive):
            logger.info(i18n.log("layer turns: {drive} isn't a disc drive", drive=drive))
            return None
        answer = win.disc_structure(drive, MEDIA_DVD if fmt == "DVD" else MEDIA_BD, STRUCTURE_BYTES)
        ends = dvd_turns(answer) if fmt == "DVD" else bd_turns(answer)
        if ends is None:
            logger.info(i18n.log("layer turns: the drive's answer doesn't say where its layers end"))
            return None
        groups = {}
        for t in titles:
            groups[t.get("group")] = groups.get(t.get("group"), 0) + 1
        runs, own = {}, set()
        for t in titles:
            files = title_files(drive, t)
            if files:
                runs[t["id"]] = [run for f in files for run in win.file_runs(f)]
                if title_files(drive, t, shared=groups.get(t.get("group"), 0) > 1):
                    own.add(t["id"])
        return {"ends": ends, "runs": runs, "own": own}
    except OSError as exc:
        logger.info(i18n.log("layer turns: not read ({error})", error=exc))
        return None


def turns_in(lay):
    """{title id: [fractions where it turns]} from layout's lay (None: not read), only titles crossing a layer's end."""
    if not lay or not lay["ends"]:
        return {}
    out = {}
    for tid, runs in lay["runs"].items():
        if tid not in lay["own"]:       # (a title set's other titles' sectors among its own: where it turns unknown)
            continue
        at = title_turns(runs, lay["ends"])
        if at:
            out[tid] = at
    crossing = ", ".join("%s %s" % (k, ", ".join("%.1f%%" % (f * 100) for f in v)) for k, v in out.items())
    logger.info(i18n.log("layer turns: layers end at sectors {ends}; titles crossing one: {titles}",
                         ends=", ".join(map(str, lay["ends"])), titles=crossing or "-"))
    return out


def folded(at, turns=()):
    """Where along its layers a point is, at (a title's fraction done, or a disc's sector): at itself till the first
    turn (where it crosses into a layer read the other way: title_turns' fractions, or layout's ends), then back as far
    as it's gone on, and so on: the measure the drive's speed goes by, as the disc's radius does (Serenity's film at
    80%, its turn at 63.2%: 46.4%)."""
    pos, last, way = 0.0, 0.0, 1
    for turn in turns:
        if at <= turn:
            break
        pos += way * (turn - last)
        last, way = turn, -way
    return pos + way * (at - last)


def spots(runs, ends, n=SPOTS):
    """Where a title sits, as n points spread evenly along its sectors (runs: layout's, in playing order), each folded
    at the layers' ends (folded: how far out from the layer's start it is, the radius it's read at going with it); []
    for no sectors."""
    total = sum(count for _x, count in runs)
    out = []
    for k in range(n if total > 0 else 0):
        at = (k + 0.5) / n * total
        for first, count in runs:
            if at < count:
                out.append(folded(first + at, ends))
                break
            at -= count
    return out


def layer_size(fmt, ends):
    """Sectors in one of the disc's layers, for telling where a title sits on it (spots): the format's full layer
    (LAYER_SECTORS), or the disc's biggest known one if bigger (a 4K disc's); None for a format not known."""
    sizes = [b - a for a, b in zip([0] + list(ends), ends)]
    nominal = LAYER_SECTORS.get(fmt)
    return max([nominal] + sizes) if nominal else None
