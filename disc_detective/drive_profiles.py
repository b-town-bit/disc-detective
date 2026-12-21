"""Each drive's speed as its rips have shown it, kept in the library (its drive_profiles table): one profile per drive
(model and firmware, as MakeMKV names it) and kind of disc (DVD, Blu-ray, 4K). A rip's time left is told from it
before any ripping (ripping._Places: each title timed along where it sits), and the profile moves toward what each
rip measured (learned). A drive never seen starts from DEFAULTS.

A profile: speed (bytes a second read at a layer's start), slope (how speed squared grows a sector further out, as a
share of the start's: 0 for a drive reading at one speed), rips (how many it's learned from). Never MakeMKV's wait
to open the disc before each title: that's the disc's, not the drive's (60 s on Muppets from Space, 100 on Enchanted,
in one drive), timed afresh each rip (ripping._Eta).

The shape holds across discs of a kind in one drive: Enchanted's DVD line timed Muppets from Space's film at 511 s
(ripped in 520) before any of it was read (temp/reader_outputs/rip_traces/README.md)."""
import csv
import datetime
import logging
import re

from . import i18n

logger = logging.getLogger("disc_detective")

# The Pioneer BDR-XD07U's, measured 2026-12-19 with each title's spin-up left out (rip_traces' results "measured":
# Enchanted and Muppets from Space's DVDs 4.7-4.9 MB/s, Serenity's Blu-ray 12.0, Gladiator and Batman Begins' 4K
# 17.7-18.0 flat): where a drive never seen starts
DEFAULTS = {
    "DVD": {"speed": 4.8e6, "slope": 2.2e-6},
    "Blu-ray": {"speed": 12.0e6, "slope": 3.8e-7},
    "4K": {"speed": 17.8e6, "slope": 0.0},
}
UHD_HEIGHT = 2160                       # a 4K disc's titles' picture height
# A rip moves the profile toward what it measured by its share of LEARN_SECONDS of ripping, at most LEARN_MOST: a
# 6-s extra barely, a film half way; no one rip (a dirty disc) takes it over
LEARN_SECONDS = 600
LEARN_MOST = 0.5


def drive_name(reading, drive):
    """The drive's model and firmware as MakeMKV's reading names the drive at that letter ("BD-RE PIONEER BD-RW
    BDR-XD07U 1.03"), its serial number left off (never kept or logged); None when the reading doesn't list it (a
    reading kept from another drive)."""
    want = (drive or "").rstrip("\\/").upper()
    for line in (reading or "").splitlines():
        if not line.startswith("DRV:"):
            continue
        try:
            fields = next(csv.reader([line[4:]]))
        except (csv.Error, StopIteration):
            continue
        if len(fields) >= 7 and fields[4] and fields[6].rstrip("\\/").upper() == want:
            return without_serial(fields[4])
    return None


def without_serial(name):
    """A drive's name without the serial number MakeMKV puts after its firmware: the last word, when the one before
    it is a firmware revision (a few characters with a digit: "1.03", "1.00 ").

    Example: "BD-RE PIONEER BD-RW  BDR-XD07U 1.03 SN0123456789" -> "BD-RE PIONEER BD-RW BDR-XD07U 1.03"."""
    words = name.split()
    if len(words) >= 3 and len(words[-2]) <= 4 and re.search(r"\d", words[-2]) and len(words[-1]) >= 6:
        words = words[:-1]
    return " ".join(words)


def disc_kind(rep):
    """"DVD", "Blu-ray" or "4K" (a Blu-ray whose titles are UHD_HEIGHT lines high) for a scan's report; None for
    anything else."""
    fmt = rep.get("format")
    if fmt == "DVD":
        return "DVD"
    if fmt != "Blu-ray":
        return None
    tall = any(((t.get("video_info") or {}).get("height") or 0) >= UHD_HEIGHT for t in rep.get("titles") or [])
    return "4K" if tall else "Blu-ray"


def load(con, name, kind):
    """The profile of drive name for kind of disc: the library's (con), else DEFAULTS' (rips 0); None for a kind
    with no defaults."""
    if kind not in DEFAULTS:
        return None
    if con is not None and name:
        row = con.execute("SELECT speed, slope, rips FROM drive_profiles WHERE drive=? AND kind=?",
                          (name, kind)).fetchone()
        if row:
            return {"speed": row[0], "slope": row[1], "rips": row[2]}
    return dict(DEFAULTS[kind], rips=0)


def learned(profile, measured):
    """profile moved toward measured ({"speed", "slope" (None: not seen, kept), "seconds": of ripping}) by its share
    (LEARN_SECONDS, LEARN_MOST); rips one more."""
    share = min(LEARN_MOST, measured["seconds"] / (measured["seconds"] + LEARN_SECONDS))
    toward = lambda old, new, w: old if new is None else old + (new - old) * w
    return {"speed": toward(profile["speed"], measured.get("speed"), share),
            "slope": toward(profile["slope"], measured.get("slope"), share),
            "rips": profile.get("rips", 0) + 1}


def save(con, name, kind, profile):
    """Keep drive name's profile for kind of disc in the library (con)."""
    con.execute("INSERT OR REPLACE INTO drive_profiles (drive, kind, speed, slope, rips, updated) "
                "VALUES (?, ?, ?, ?, ?, ?)", (name, kind, profile["speed"], profile["slope"], profile["rips"],
                                              datetime.datetime.now().isoformat(timespec="seconds")))
    con.commit()
    logger.info(i18n.log("drive profile for {drive} ({kind}) learned from {rips} rips: {speed} MB/s at the centre",
                         drive=name, kind=kind, rips=profile["rips"], speed="%.1f" % (profile["speed"] / 1e6)))
