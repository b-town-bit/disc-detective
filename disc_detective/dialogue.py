"""What's said in a title, read off the disc's own English subtitles, and whether a subtitle file says the same: a film
the scan suspects confirmed, a show's titles told apart by episode.

A disc's subtitles are pictures: a Blu-ray's are taken from its clip (one stream's packets, decoded here), a DVD's are
drawn by the user's own VLC over a blacked-out picture, played fast. About WORDS_WANTED words, read line by line from
where the suspected film's own subtitles say it talks most, else from the title's middle, then elsewhere (spots). Two texts are compared by the runs of three words they share, never by time: a PAL
disc plays 4% fast, another cut moves everything. Time only places a matched title in its file afterwards: one part of
its film or episode (part_of) when its words sit at a steady shift from the file's start or end.

Measured (temp/reader_outputs/subtitle_check/README.md): the right film or episode 61-100%, any other 18% at most,
from 100 words on; across Blu-ray, NTSC and PAL (the lowest: a file worded its own way). Nothing here knows where a file came from (subdl.py's, for now)."""
import ctypes
import re
import statistics
import struct
import time

from . import i18n
from . import naming

RUN = 3                                 # words in a run
WORDS_WANTED = 100                      # words read of a title: enough to tell, whatever the stretch
WORDS_LEAST = 40                        # fewer than this read: nothing said about the title
SAME, OTHER = 0.50, 0.20                # share of the disc's runs a file has: the same dialogue; another's altogether
SPOTS = (1 / 2, 1 / 3, 2 / 3, 1 / 6)    # of the way through a title: where words are looked for, in turn
SPOT_MOST = 120.0                       # s of the title looked through at each: quiet there, the next one
HINT_BEFORE, HINT_AFTER = 60.0, 120.0   # s about a place a file must talk through for it to be the hint: another cut, or
                                        # a runtime a little off, still lands in talk
HINT_FROM, HINT_TO = 0.10, 0.85         # of the way through: no opening song, no credits'

LIT = 60                                # (of 255: a subtitle's text and outline, not the black behind)
LINE_LEAST = 12                         # px: a lower row of lit pixels isn't a line of text
LINE_MARGIN = 8                         # px left around a line for the reader
SOUNDS = re.compile(r"\([^)]*\)|\[[^\]]*\]")          # (what's heard, not said: "(GIGGLES)", "[Honks]")
SPEAKER = re.compile(r"^[ \t]*-?[ \t]*[A-Z][A-Z0-9#.'’ ]*[A-Z0-9]:(?!\d)", re.M)   # ("COLT: You mean that" - capitals
                                        # only: "Remember: four strands of rope." is said)
FILLERS = frozenset("yeah yep yup yah nope nah oh ooh ah aah uh um umm uhh ugh er erm hmm hm mm mmm huh hey wow whoa ow okay "
                    "ok gosh ha haha".split())           # (one file writes them, another leaves them out)
SPELLED_OUT = {"gonna": ("going", "to"), "wanna": ("want", "to"), "gotta": ("got", "to")}   # (only these: with every short
                                        # form, "I'm" to "I am", other episodes grew alike too, 8% to 13%)


# ---- the words, compared --------------------------------------------------------------------------------------

def words(text):
    """A text's words, those files agree on: lower case, no tags, no sounds in brackets, no speaker's name starting a line
    (SPEAKER), no punctuation ("don't": dont), no FILLERS, "gonna" as "going to" (SPELLED_OUT)."""
    text = SPEAKER.sub(" ", SOUNDS.sub(" ", re.sub(r"<[^>]+>|\{[^}]+\}", "", text)))
    found = re.findall(r"[a-z0-9]+", re.sub(r"['’‘]", "", text).lower())
    return [w for word in found if word not in FILLERS for w in SPELLED_OUT.get(word, (word,))]


def file_words(srt):
    """A subtitle file's words, its numbers and times left out. srt: the file's text (.srt)."""
    lines = [ln for ln in srt.replace("\r", "\n").split("\n") if "-->" not in ln and not ln.strip().isdigit()]
    return words("\n".join(lines))


CUE = re.compile(r"(\d+):(\d\d):(\d\d)[,.]\d+ *-->[^\n]*\n(.*?)(?=\n\s*\n|\Z)", re.S)   # (a cue: its start, its text)


def cues(srt):
    """A subtitle file's cues: [(start, s; how many words)]."""
    return [(int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]), len(words(m[4]))) for m in CUE.finditer(srt.replace("\r\n", "\n"))]


def timed_words(srt):
    """A subtitle file's words with their cue's start: [(s, word)]."""
    return [(int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]), w) for m in CUE.finditer(srt.replace("\r\n", "\n"))
            for w in words(m[4])]


def talkative(srt, runtime):
    """How far through a film (0 to 1) its subtitle file talks most, HINT_BEFORE to HINT_AFTER around: where to read its
    disc. A share of its runtime (s), not a time: a PAL disc plays 4% faster than its files. None for a file with no
    times in that stretch."""
    said = cues(srt)
    at = [t for t, _count in said if HINT_FROM * runtime <= t <= HINT_TO * runtime]
    if not at:
        return None
    return max(at, key=lambda t: sum(n for c, n in said if t - HINT_BEFORE <= c <= t + HINT_AFTER)) / runtime


def spots(duration, hint=None):
    """Where in a title (s) to look for its words, in turn: the hint (0 to 1) first, then SPOTS, but one whose stretch
    (SPOT_MOST) runs into another's before it."""
    out = []
    for share_in in ([hint] if hint is not None else []) + list(SPOTS):
        t = share_in * duration
        if all(abs(t - other) >= SPOT_MOST for other in out):
            out.append(t)
    return out or [duration / 2]


def runs(ws):
    """The runs of RUN words in a list of words, each once."""
    return {tuple(ws[k:k + RUN]) for k in range(len(ws) - RUN + 1)}


def share(said, file_said):
    """How much of what's said on the disc a file says too: the share of its runs, 0 to 1 (0 for none said)."""
    mine = runs(said)
    return len(mine & runs(file_said)) / len(mine) if mine else 0.0


# ---- where in a file a title falls: a part of its film or episode ---------------------------------------------

PLACED_LEAST = 5                        # runs a file says once, needed to place a title in it
PART_MOST = 0.70                        # of a file's length: a title longer is the whole film (another cut of it maybe)
PART_EDGE = 300.0                       # s a part may be off its file's start or end: recaps, intros, credits of its own
PAL_FAST = 25 / 23.976 - 1              # how much shorter a PAL disc plays than the film's file


class Said(list):
    """Words read off a title, in order, and beside them (times) the title's time, s, each was read at: a picture's,
    BLOCK_S or so. A plain list of words is read the same everywhere, only never placed in a file (placed)."""

    def __init__(self):
        super().__init__()
        self.times = []

    def add(self, ws, t):
        """ws read at t s into the title."""
        self.extend(ws)
        self.times += [t] * len(ws)

    def join(self, other):
        """Another read's words and times, after these."""
        self.extend(other)
        self.times += other.times


def placed(said, timed):
    """Where a title's words fall in a file: the file's time less the title's (s), the median over the runs they share
    that the file says once; None when the words have no times (a plain list) or fewer than PLACED_LEAST such runs.
    timed: the file's timed_words. The same all through a title that's one part of its film (Psych's musical, second
    half: 42:05 at every stretch)."""
    times = getattr(said, "times", None)
    if not times:
        return None
    at = {}
    for k in range(len(timed) - RUN + 1):
        r = tuple(w for _t, w in timed[k:k + RUN])
        at[r] = None if r in at else timed[k][0]
    shifts = [at[r] - times[k] for k in range(len(said) - RUN + 1) for r in [tuple(said[k:k + RUN])]
              if at.get(r) is not None]
    return statistics.median(shifts) if len(shifts) >= PLACED_LEAST else None


def part_of(shift, duration, file_end):
    """Which part of its film or episode a title is, by where its words fall in the whole one's file: 1 when it starts
    where the file does; the last (2 of 2, 3 of 3) when it ends where the file does; None when it's longer than
    PART_MOST of the file (the whole thing), or neither (another cut: its words drift from the file's clock, Fellowship
    theatrical's land 15 min into the extended file at its middle, and end 15 short). shift: placed's; duration: the
    title's, s; file_end: the file's last cue, s. PART_EDGE (and a PAL disc's speed) allowed either way."""
    if shift is None or duration > PART_MOST * file_end:
        return None
    edge = PART_EDGE + PAL_FAST * duration
    if abs(shift) <= edge:
        return 1
    if abs(shift + duration - file_end) <= edge:
        return max(2, round(file_end / duration))
    return None


# ---- a line of text, read -------------------------------------------------------------------------------------

def line_pictures(picture):
    """A subtitle's lines, each its own picture, top to bottom: cut at its empty rows. picture: an array, light text
    on black (0-255)."""
    import numpy as np
    lit = picture > LIT
    rows = np.concatenate([[False], lit.any(axis=1), [False]]).astype(np.int8)
    edges = np.flatnonzero(np.diff(rows))
    for top, end in zip(edges[::2], edges[1::2]):
        if end - top >= LINE_LEAST:
            cols = np.flatnonzero(lit[top:end].any(axis=0))
            yield picture[max(0, top - LINE_MARGIN):end + LINE_MARGIN, max(0, cols[0] - LINE_MARGIN):cols[-1] + LINE_MARGIN]


def read_picture(picture):
    """The words of one subtitle's picture. Raises NoReader when RapidOCR isn't installed."""
    from . import menus
    got = []
    for line in line_pictures(picture):
        text = menus.rapid_line(line)
        if text is None:
            raise menus.NoReader("RapidOCR isn't installed")
        got.append(text)
    return words("\n".join(got))          # (by lines: a speaker's name starts one)


# ---- a Blu-ray's subtitles, from its clip ---------------------------------------------------------------------

PACKET, SYNC_AT = 192, 4                # (a clip's packets: 4 bytes of time, then a 188-byte transport packet)
PALETTE, OBJECT, SCREEN, END = 0x14, 0x15, 0x16, 0x80       # (a subtitle stream's segments)
BLOCK_S = 15.0                          # s of the film read at a time


def stream_packets(data, pid):
    """The transport packets (188 bytes each, together) of one stream in a stretch of a clip."""
    import numpy as np
    start = next((s for s in range(PACKET) if data[s + SYNC_AT:s + SYNC_AT + 1] == b"\x47" and
                  data[s + PACKET + SYNC_AT:s + PACKET + SYNC_AT + 1] == b"\x47"), None)
    if start is None:
        return b""
    count = (len(data) - start) // PACKET
    a = np.frombuffer(data, np.uint8, count * PACKET, start).reshape(count, PACKET)[:, SYNC_AT:]
    return a[(a[:, 0] == 0x47) & (((a[:, 1] & 0x1F).astype(int) << 8 | a[:, 2]) == pid)].tobytes()


def segments(packets):
    """The subtitle segments, (kind, body), in one stream's packets (stream_packets'); one cut off at either end left
    out."""
    units, unit = [], None
    for at in range(0, len(packets), 188):
        p = packets[at:at + 188]
        if not p[3] & 0x10:             # (no payload)
            continue
        body = p[5 + p[4]:] if p[3] & 0x20 else p[4:]
        if p[1] & 0x40:                 # (a unit starts: the one before is whole)
            if unit is not None:
                units.append(bytes(unit))
            unit = bytearray(body)
        elif unit is not None:
            unit += body
    if unit is not None:
        units.append(bytes(unit))
    for u in units:
        if u[:3] != b"\0\0\1" or len(u) < 9:
            continue
        body = u[9 + u[8]:]
        while len(body) >= 3:
            size = body[1] << 8 | body[2]
            if len(body) < 3 + size:
                break
            yield body[0], body[3:3 + size]
            body = body[3 + size:]


def _unpacked(data, width, height, light):
    """A subtitle object's run-length bitmap as an array, each colour at its light (0-255)."""
    import numpy as np
    out, row, k = np.zeros((height, width), np.uint8), [], 0
    y = 0
    while k < len(data) and y < height:
        colour, count, k = data[k], 1, k + 1
        if not colour:
            if k >= len(data):
                break
            flags, k = data[k], k + 1
            if not flags:               # (the row's end)
                out[y, :min(width, len(row))] = row[:width]
                row, y = [], y + 1
                continue
            count = flags & 0x3F
            if flags & 0x40:
                count, k = count << 8 | (data[k] if k < len(data) else 0), k + 1
            if flags & 0x80:
                colour, k = data[k] if k < len(data) else 0, k + 1
        row += [light.get(colour, 0)] * min(count, width)
    return out


def stream_pictures(packets):
    """The subtitles in one stream's packets as pictures (arrays, light text on black), in order. A screen that only
    clears the one before isn't one."""
    light, objects, shown = {}, {}, 0
    for kind, seg in segments(packets):
        if kind == PALETTE:
            for k in range(2, len(seg) - 4, 5):     # (index, brightness, two of colour, opacity)
                light[seg[k]] = seg[k + 1] * seg[k + 4] // 255
        elif kind == OBJECT and len(seg) > 4:
            number = seg[0] << 8 | seg[1]
            if seg[3] & 0x80 and len(seg) >= 11:    # (its first part: its size, then its data)
                objects[number] = [struct.unpack(">HH", seg[7:11]), bytearray(seg[11:])]
            elif number in objects:
                objects[number][1] += seg[4:]
        elif kind == SCREEN and len(seg) >= 11:
            shown, objects = seg[10], {} if seg[7] else objects
        elif kind == END and shown and objects:
            for (width, height), data in objects.values():
                yield _unpacked(bytes(data), width, height, light)
            objects = {}


class BlurayReader:
    """A Blu-ray's titles' words, read off the disc unlocked already (source: a title -> its credits.DiscSource, which
    knows a time's place in its clips)."""

    def __init__(self, source):
        self.source = source

    def read(self, title, tracks, check=None, hint=None):
        """About WORDS_WANTED words said in a title, from its spots in turn: of the first of its English tracks to have
        them (a track of a few signs never does), else of the one with the most. tracks: core's subs ({"pid"}). A Said:
        each word's time that of the stretch (BLOCK_S) it was read in."""
        src = self.source(title)
        pids = [t["pid"] for t in tracks if t.get("pid")]
        said = {p: Said() for p in pids}
        for start in spots(src.dur, hint) if pids else []:
            if self._read_on(src, start, said, check):
                break
        return next((ws for ws in said.values() if len(ws) >= WORDS_WANTED), None) or \
            max(said.values(), key=len, default=Said())

    @staticmethod
    def _read_on(src, t, said, check):
        """The clip read on from a time, BLOCK_S at a time for SPOT_MOST, each track's words added to said ({pid:
        Said}). Whether one has WORDS_WANTED: reading stops there."""
        kept, done, until = dict.fromkeys(said, b""), dict.fromkeys(said, 0), min(src.dur, t + SPOT_MOST)
        while t < until:
            if check:
                check()
            clip, start, _on, _end = src.where(t)
            later, end, _on, _end = src.where(min(t + BLOCK_S, src.dur))
            if later != clip or end <= start:       # (the clip ends in this stretch: to its last entry point)
                end = max((at for _time, at in src.maps[clip]), default=start)
            data = src.disc.read_clip(clip, start, end - start) if end > start else b""
            for p in said:
                kept[p] += stream_packets(data, p)
                pictures = list(stream_pictures(kept[p]))
                for picture in pictures[done[p]:]:
                    said[p].add(read_picture(picture), t)
                done[p] = len(pictures)
                if len(said[p]) >= WORDS_WANTED:
                    return True
            t += BLOCK_S
        return False

    def close(self):
        """Nothing of its own open: the disc is the scan's."""


# ---- a DVD's subtitles, drawn by VLC --------------------------------------------------------------------------

DVD_SPEED = 8.0                         # times as fast as it plays (the same words as at 4: Friends, 2026-12-21)
DVD_OPEN_WAIT = 60.0                    # s for a title to be playing: the disc unlocked first
DVD_START = 1000                        # ms played of a title before it's sought in: sooner, VLC forgets the seek
DVD_SETTLE = 0.5                        # s after a seek before what's drawn is the new place's
DVD_STALL = 10.0                        # s more than a stretch should take to play before it's given up
DVD_BATCH = 20                          # subtitles gathered before they're read: about WORDS_WANTED words
CHANGED = 50                            # pixels changed: another subtitle, not the same one redrawn


class DvdReader:
    """A DVD's titles' words, by the user's own VLC (menus.Vlc: its decryption): one player, open for every title read.
    Nothing ripped. About 10 s a title, after 20 s to open the disc."""

    def __init__(self, root, vlc_dir):
        self.root, self.vlc_dir, self.vlc = root, vlc_dir, None

    def _play(self, number, check):
        """The title playing, subtitles in English over a black picture."""
        from . import menus
        t0 = time.time()
        if self.vlc is None:
            self.vlc = menus.Vlc(self.vlc_dir, highlight=True)       # (highlight: subtitles drawn at all)
            lib = self.vlc.lib
            lib.libvlc_media_player_set_rate.argtypes = [ctypes.c_void_p, ctypes.c_float]
            self.vlc.open("%s#%d" % (menus.dvd_mrl(self.root), number), [":sub-language=en"])
        else:
            self.vlc.lib.libvlc_media_player_set_rate(self.vlc.mp, 1.0)
            self.vlc.lib.libvlc_media_player_set_title(self.vlc.mp, number)
        while True:
            now = self.vlc.state()
            if now["title"] == number and now["time_ms"] >= DVD_START and self.vlc.frames:
                break
            if time.time() - t0 > DVD_OPEN_WAIT:
                raise OSError("VLC didn't play title %d" % number)
            if check:
                check()
            time.sleep(0.05)
        self.vlc.dark(True)

    def _clear(self):
        """What's on the screen taken off, the next subtitle drawn on black: one showing where a seek lands stays up
        for good, every later one drawn over it (test_a_dvds_subtitle_stuck_by_the_seek_is_cleared)."""
        lib, mp = self.vlc.lib, self.vlc.mp
        track = lib.libvlc_video_get_spu(mp)
        lib.libvlc_video_set_spu(mp, -1)
        self.vlc.settle()
        lib.libvlc_video_set_spu(mp, track)

    def read(self, title, tracks, check=None, hint=None):
        """About WORDS_WANTED words said in a title ("Title 3"), from its spots in turn. tracks: only that there are
        some, VLC picking the English one. A Said: each word's time the player's when its subtitle was drawn."""
        if not tracks:
            return Said()
        self._play(int(re.search(r"\d+", title["id"]).group()), check)
        said = Said()
        for start in spots(title["duration"], hint):
            said.join(self._read_on(start, min(title["duration"] - 1, start + SPOT_MOST), WORDS_WANTED - len(said), check))
            if len(said) >= WORDS_WANTED:
                break
        return said

    def _read_on(self, start, end, wanted, check):
        """The words said from start to end (s) of the title playing (a Said), stopping once there are as many as
        wanted."""
        import numpy as np
        v = self.vlc
        v.lib.libvlc_media_player_set_rate(v.mp, 1.0)
        v.seek(start * 1000)
        time.sleep(DVD_SETTLE)
        self._clear()
        v.lib.libvlc_media_player_set_rate(v.mp, DVD_SPEED)
        until, limit = end * 1000, time.time() + (end - start) / DVD_SPEED + DVD_STALL
        said, waiting, last, drawn = Said(), [], None, -1
        while len(said) < wanted:
            playing = v.state()["time_ms"]
            ended = playing >= until or time.time() > limit
            if v.frames != drawn and not ended:
                drawn, now = v.frames, np.asarray(v.frame().convert("L"))
                changed = last is None or (np.abs(now.astype(np.int16) - last) > LIT).sum() > CHANGED
                if changed and (now > LIT).any():
                    waiting.append((playing / 1000, now))
                last = now.astype(np.int16)
            elif not ended:
                time.sleep(0.002)
            if waiting and (ended or len(waiting) >= DVD_BATCH):
                for at, picture in waiting:
                    said.add(read_picture(picture), at)
                waiting = []
            if ended:
                break
            if check:
                check()
        return said

    def close(self):
        if self.vlc is not None:
            self.vlc.close()
            self.vlc = None


# ---- the check ------------------------------------------------------------------------------------------------

FILES_TRIED = 2                         # subtitle files tried for a film or season: the first may be a bad one
FILES_EXTRA = 1                         # files fetched past FILES_TRIED for those set aside (unfit): downloads are scarce

# A film's file that can't stand for its dialogue, by its own text (measured 2026-12-22 on the Plex cache's 348 files:
# none of the matched whole files turned away; temp/reader_outputs/subtitle_check/README.md, kinds.py)
REACH_LEAST = 0.8                       # of the film's running time its last line comes by: else a part (CD1, a prologue)
SPREAD_LEAST = 0.8                      # of its STRETCH-long stretches with a line: else thin (forced lines, lyrics)
STRETCH = 300.0                         # s
ENGLISH_LEAST = 0.2                     # of its words among the commonest English ones (COMMON): else another language
COMMON = frozenset("the you i to a and it of that is in what we me this he for my on your have do be no not are was just "
                   "with all so but know can here they get there go like right she him if out up".split())


def unfit(srt, runtime=None):
    """Why a film's subtitle file can't stand for its dialogue (REACH_LEAST, SPREAD_LEAST, ENGLISH_LEAST), or None when
    it can. runtime: the film's (s); None: only its language is looked at. Only what the file itself shows: another
    film's file in English (Matrix Reloaded's "the-handmaiden-2016") passes, and the comparison tells."""
    ws = file_words(srt)
    if not ws or sum(w in COMMON for w in ws) / len(ws) < ENGLISH_LEAST:
        return i18n.log("not English")
    if not runtime:
        return None
    starts = [t for t, _n in cues(srt)]
    reach = max(starts, default=0) / runtime
    if reach < REACH_LEAST:
        return i18n.log("it ends {share:.0f}% of the way through the film", share=100 * reach)
    stretches = max(1, int(runtime // STRETCH))
    spread = len({int(t // STRETCH) for t in starts if t < runtime}) / stretches
    if spread < SPREAD_LEAST:
        return i18n.log("lines in only {share:.0f}% of the film", share=100 * spread)
    return None


def english(title):
    """A title's English subtitle tracks, commentary's left out."""
    return [s for s in title.get("subs") or [] if s.get("lang") == "en" and "comment" not in (s.get("kind") or "").lower()]


class Check:
    """A scan's dialogue checks: each title's words read once, each film's files fetched once, however often it's
    asked. reader: BlurayReader or DvdReader; film_files(film): its subtitle files' text, one at a time as asked for;
    season_files(show, season): each pack, {episode numbers: text}."""

    def __init__(self, reader, film_files, season_files, log):
        self.reader, self.film_files, self.season_files, self.log = reader, film_files, season_files, log
        self.said, self.judged, self.packs, self.files = {}, {}, {}, {}
        self.parts = {}               # (title id: which part of its film or episode it is, by where its words fall)

    def place(self, title, said, text, whole):
        """A title matched to a file (text): which part of its film or episode it is (part_of), kept in parts and
        logged when it's one; None when it's the whole. whole: what it matched, for the log."""
        timed = timed_words(text)
        shift = placed(said, timed) if timed else None
        part = part_of(shift, title.get("duration") or 0.0, max(t for t, _w in timed)) if shift is not None else None
        if part:
            self.parts[title["id"]] = part
            self.log(i18n.log("{title} is part {part} of {whole}: its words from {minutes:.0f} min into the subtitles",
                              title=title["id"], part=part, whole=whole, minutes=max(0.0, shift) / 60))
        return part

    def film_file(self, film, number):
        """A film's fit subtitle file by its number (0 the first that can stand for its dialogue: unfit), fetched the
        first time it's asked for; None past the last, or past FILES_TRIED + FILES_EXTRA fetched for it. A file set
        aside is logged with why, once."""
        texts, more, fetched = self.files.setdefault(film["imdb_id"], ([], iter(self.film_files(film)), [0]))
        runtime = 60.0 * film["runtime"] if film.get("runtime") else None
        while len(texts) <= number and fetched[0] < FILES_TRIED + FILES_EXTRA:
            text = next(more, None)
            if text is None:
                return None
            fetched[0] += 1
            why = unfit(text, runtime)
            if why:
                self.log(i18n.log("{film}'s subtitle file {number} set aside: {why}", film=film["name"],
                                  number=fetched[0], why=why))
            else:
                texts.append(text)
        return texts[number] if number < len(texts) else None

    def hint(self, title, film):
        """Where in a title to look for its words first: where the film it may be talks most (talkative), if it has a
        file. Only a hint: the words read there are compared with every film's whole file."""
        text = self.film_file(film, 0) if english(title) else None
        return talkative(text, 60.0 * film["runtime"] if film.get("runtime") else title["duration"]) if text else None

    def title_words(self, title, check=None, film=None):
        """What's said in a title, or None when too little could be read to tell (why, logged). film: what it may be,
        for where to read it (hint)."""
        if title["id"] not in self.said:
            tracks, hint, t0 = english(title), self.hint(title, film) if film else None, time.time()
            got = self.reader.read(title, tracks, check, hint) if tracks else []
            if not tracks:
                self.log(i18n.log("{title} has no English subtitles to read", title=title["id"]))
            else:
                self.log(i18n.log("{title}: {count} words read in {seconds:.0f} s, from {place:.0f}% of the way in",
                                  title=title["id"], count=len(got), seconds=time.time() - t0,
                                  place=100 * (SPOTS[0] if hint is None else hint)))
                if len(got) < WORDS_LEAST:
                    self.log(i18n.log("{title}: too few words to tell", title=title["id"]))
            self.said[title["id"]] = got if len(got) >= WORDS_LEAST else None
        return self.said[title["id"]]

    def film_share(self, title, film, check=None):
        """How much of a title's dialogue a film's subtitles have, the best of FILES_TRIED files (the first to be the
        SAME ends it, and the title placed in it: place); None when there's nothing to compare."""
        key = (title["id"], film["imdb_id"])
        if key not in self.judged:
            said, best, compared = self.title_words(title, check, film), None, 0
            while said and compared < FILES_TRIED and (best or 0.0) < SAME:
                text = self.film_file(film, compared)
                if text is None:
                    break
                best, compared = max(best or 0.0, share(said, file_words(text))), compared + 1
                self.log(i18n.log("{title} against {film}: no subtitles found", title=title["id"], film=film["name"])
                         if best is None else
                         i18n.log("{title} against {film}: {share:.0f}% the same", title=title["id"], film=film["name"],
                                  share=100 * best))
                if best >= SAME:
                    self.place(title, said, text, film["name"])
            self.judged[key] = (best, compared)
        return self.judged[key][0]

    def film(self, title, films, check=None):
        """The film a title's dialogue is, of those it may be: (film, share), or (None, None)."""
        for film in films:
            got = self.film_share(title, film, check)
            if got is not None and got >= SAME:
                return film, got
        return None, None

    def ruled_out(self):
        """The films (imdb ids) compared whose subtitles are another film's altogether, by FILES_TRIED files: one alone
        may be a bad file."""
        return {film for (_title, film), (got, compared) in self.judged.items()
                if compared >= FILES_TRIED and got < OTHER}

    def episodes(self, show, season, titles, check=None, told=None):
        """Which of a season's episodes each title is: {title id: (episode numbers, share)}, those told for sure only
        (no episode twice: two titles the same, neither -- unless they're its different parts, parts: Psych's musical,
        one episode in two titles). The first title matching none in any pack ends it: another show, another season or
        bad files."""
        key = (show["imdb_id"], season)
        if key not in self.packs:
            self.packs[key] = []
            for pack in self.season_files(show, season):
                self.packs[key].append({numbers: (file_words(text), text) for numbers, text in pack.items()})
                if len(self.packs[key]) >= FILES_TRIED:
                    break
        out, packs = {}, self.packs[key]
        if not packs:
            self.log(i18n.log("{show} season {season}: no subtitles found", show=show["name"], season=season))
        for k, title in enumerate(titles if packs else [], 1):
            if told:
                told(k, len(titles))
            said, best = self.title_words(title, check), (0.0, (), "")
            for pack in packs if said else []:
                best = max([best] + [(share(said, ws), numbers, text) for numbers, (ws, text) in pack.items()])
                if best[0] >= SAME:
                    break
            if best[0] >= SAME:
                out[title["id"]] = (best[1], best[0])
                self.log(i18n.log("{title} is episode {episode} ({share:.0f}% the same)", title=title["id"],
                                  episode="-".join(map(str, best[1])), share=100 * best[0]))
                self.place(title, said, best[2], i18n.log("episode {episode}", episode="-".join(map(str, best[1]))))
            elif said:
                self.log(i18n.log("{title} matches no episode of {show} season {season} (at most {share:.0f}%)",
                                  title=title["id"], show=show["name"], season=season, share=100 * best[0]))
                if not out:
                    break
        return {tid: got for tid, got in out.items() if told_apart(tid, out, self.parts)}

    def close(self):
        self.reader.close()


def told_apart(tid, out, parts):
    """Whether a title's episodes (out: Check.episodes' {title id: (numbers, share)}) are its alone: no other title
    matched any of them, or every title that did is a different part of it (parts: {title id: part})."""
    for n in out[tid][0]:
        sharing = [other for other, (numbers, _share) in out.items() if n in numbers]
        got = [parts.get(other) for other in sharing]
        if len(sharing) > 1 and (None in got or len(set(got)) < len(got)):
            return False
    return True


def subdl_check(reader, key, log, disc=None):
    """A Check whose files are SubDL's, by the user's key: a film's in the order worth downloading (subdl.ranked; disc:
    what's known of the disc, its cut, film's length and format); a season's packs of the whole season."""
    from . import subdl

    def film_files(film):
        for item in subdl.ranked(subdl.listed(key, film), film, disc):
            got = subdl.download(key, item)
            if got:
                yield "\n".join(got.values())       # (a film on two CDs: both halves)

    def season_files(show, season):
        for item in subdl.packs(subdl.listed(key, show, "tv", season)):
            pack = {}
            for name, text in subdl.download(key, item).items():
                numbers = subdl.file_episodes(name, season)
                if numbers:
                    pack.setdefault(numbers, text)
            if pack:
                yield pack
    return Check(reader, film_files, season_files, log)


def slots(order, picks, parts):
    """Each title's place among the disc's episodes, {title id: 0, 1, ...}: in disc order, a later part (parts) of the
    episode the title before it is (picks) sharing its place."""
    out, k = {}, -1
    for prev, tid in zip([None] + order, order):
        if not ((parts or {}).get(tid, 1) > 1 and prev is not None and picks.get(tid) and picks.get(tid) == picks.get(prev)):
            k += 1
        out[tid] = k
    return out


def gaps_filled(order, picks, parts=None):
    """Each title's episode numbers, {title id: numbers}: picks', and a title not in them by its place (slots: an
    episode's parts one place), when the told titles are in episode order all along the disc (each as far on as its
    place is), two of them at least. None when that isn't so, a title told is no episode title, or none is told."""
    if not picks or not set(picks) <= set(order):
        return None
    if len(picks) == len(order):
        return dict(picks)
    place = slots(order, picks, parts)
    offsets = {numbers[0] - place[tid] for tid in order for numbers in [picks.get(tid)] if numbers}
    if len(offsets) != 1 or len(picks) < 2 or any(len(numbers) > 1 for numbers in picks.values()):
        return None
    first = offsets.pop()
    return {tid: picks.get(tid) or (first + place[tid],) for tid in order} if first >= 1 else None


def listed_only(picks, known):
    """picks ({title id: episode numbers}, Check.episodes') with each title's numbers cut to those its season lists
    (known(n): the databases name episode n). A subtitle file's name may give a range the databases list as one
    episode: Psych's musical is "S07E15-16" in one of its files and E15 alone in IMDb and TVmaze, so its halves were
    named "S07E15-E16" with no name. A lone number, and a range none of whose numbers is listed (nothing to go by),
    are kept as they are."""
    def cut(numbers):
        return (tuple(n for n in numbers if known(n)) if len(numbers) > 1 else ()) or numbers
    return {tid: cut(numbers) for tid, numbers in picks.items()}


def episode_guess(order, picks, season, name, parts=None):
    """A show's disc's episodes (core's episode_guess) as the dialogue tells them, or None to leave them as guessed.
    order: the disc's episode titles' ids, in order; picks: {title id: episode numbers} (Check.episodes');
    name(numbers): an episode's name. A title the dialogue didn't tell goes by those around it (gaps_filled); one that
    can't leaves everything as it was: never two titles one episode (but its parts: {title id: part}, named "- pt1",
    Plex's own way, Check.parts), never a number of the old guess beside the new (Friends S6: disc 21 numbered from
    episode 20, its titles 1 to 6)."""
    every = gaps_filled(order, picks, parts)
    if every is None:
        return None
    out = ["%s %s%s" % (naming.episode_code(season, every[tid]), name(every[tid]) or "",
                        naming.part_ending((parts or {}).get(tid))) for tid in order]
    note = "each title's dialogue matches its episode" if len(picks) == len(order) else \
        "%d of %d titles' dialogue matches their episodes; the rest by their place among them" % (len(picks), len(order))
    return {"source": "dialogue", "guess": out, "note": note}
