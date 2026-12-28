"""What's said on a disc, read and compared with subtitle files (dialogue.py). Made-up streams, players and words: no
disc, no RapidOCR, no SubDL."""
import struct

import pytest

np = pytest.importorskip("numpy")

from disc_detective import dialogue, menus


SAID = ("the quick brown fox jumps over a lazy dog while seven grey owls watch from the old barn roof and nobody in the "
        "village ever asks why the miller keeps a lantern burning until the last cart has crossed the river bridge at "
        "midnight").split()
OTHER = ("we never meant to sail this far north but the captain swore his map was true and so the crew followed him "
         "past the ice into a green bay where no ship had ever dropped its anchor before that long summer").split()


def srt(ws, start=60, step=2.0):
    """A subtitle file saying ws, five words a cue."""
    cues = []
    for k in range(0, len(ws), 5):
        t = start + step * k / 5
        at = "%02d:%02d:%02d,000" % (t // 3600, t % 3600 // 60, t % 60)
        cues.append("%d\n%s --> %s\n<i>%s</i>\n" % (k // 5 + 1, at, at, " ".join(ws[k:k + 5]).capitalize() + "."))
    return "\n".join(cues)


# ---- the words ------------------------------------------------------------------------------------------------

def test_words_are_what_is_said_without_its_dressing():
    """Tags, sounds in brackets, cue numbers, times and punctuation aren't dialogue; files differ in all of them."""
    assert dialogue.words("<i>Don’t</i> [Honks] go, (GIGGLES) Larry! {\\an8}No.") == ["dont", "go", "larry", "no"]
    assert dialogue.file_words("1\r\n00:00:01,000 --> 00:00:02,000\r\nLarry.\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\n"
                               "- 7 days?\r\n") == ["larry", "7", "days"]


def test_fillers_and_gonna_dont_tell_two_files_apart():
    """Friends S6 disc 21 (2026-12-21): episode 3 at 61%, its file writing "gonna" for "going to" and other "yeah"s and
    "oh"s than the disc; 68% without them."""
    disc = dialogue.words("Oh, okay. I'm gonna tell her we've gotta go. Yeah, you wanna come?")
    file = dialogue.words("I'm going to tell her, uh, we've got to go. You want to come, huh?")
    assert disc == file and dialogue.share(disc, file) == 1.0
    assert dialogue.words("No. Yes, well, you know.") == ["no", "yes", "well", "you", "know"]    # (said, not filler)


def test_a_speakers_name_isnt_a_word_said():
    """The Plex subtitle cache (2026-12-22): 97 of 974 files name speakers ("COLT: You mean that, Rocky?"), as hearing-
    impaired files do and disc tracks mostly don't; their names made runs the disc never says. Only capitals at a line's
    start: "Remember: four strands of rope." is said, and so are times ("At 10:30")."""
    disc = dialogue.words("You mean that, Rocky?\nI do.")
    assert dialogue.words("COLT: You mean that, Rocky?\n- MAN #2: I do.") == disc
    assert dialogue.words("NARRATOR:\nYou mean that, Rocky?\nDR. O'NEIL: I do.") == disc
    assert dialogue.words("Remember: four strands of rope.")[0] == "remember"
    assert dialogue.words("WAIT: AT 10:30") == ["at", "10", "30"]
    assert dialogue.words("Run! STOP: now") == ["run", "stop", "now"]       # (not a line's start: said)


def test_a_share_goes_by_runs_of_words_not_by_time():
    """Friends' UK disc plays 4% faster than SubDL's files (PAL), Night at the Museum 2's DVD file splits its lines
    otherwise and runs a second apart: neither matters."""
    assert dialogue.share(SAID, dialogue.file_words(srt(SAID))) == 1.0
    assert dialogue.share(SAID, dialogue.file_words(srt(SAID, start=300, step=1.92))) == 1.0
    assert dialogue.share(SAID, dialogue.file_words(srt(OTHER))) < dialogue.OTHER
    assert dialogue.share([], SAID) == 0.0


# ---- where it's read ------------------------------------------------------------------------------------------

def test_a_file_says_where_its_film_talks():
    """Cast Away: long stretches with nothing said, the middle among them (the user's, 2026-12-21). Where its file
    talks most, as a share of the runtime -- a PAL disc's 4% cancels -- and never its opening or credits, however
    full of words."""
    film = srt(SAID * 6, start=60, step=0.5) + "\n\n" + srt(SAID, start=900) + "\n\n" + srt(SAID * 3, start=4800) + \
        "\n\n" + srt(SAID * 6, start=5900, step=0.5)
    assert dialogue.talkative(film, 6000) == pytest.approx(4830 / 6000, abs=0.01)
    assert dialogue.talkative(film.replace("\n", "\r\n"), 6000) == dialogue.talkative(film, 6000)
    assert dialogue.talkative(srt(SAID, start=10), 6000) is None and dialogue.talkative("", 6000) is None


def test_the_spots_are_the_hint_then_others_apart():
    assert dialogue.spots(6000) == [3000, 2000, 4000, 1000]
    assert dialogue.spots(6000, 0.8) == [4800, 3000, 2000, 4000, 1000]
    assert dialogue.spots(6000, 0.51) == [3060, 2000, 4000, 1000]           # (the middle is in the hint's stretch)
    assert dialogue.spots(200) == [100]                                      # (a short title: one stretch is all of it)


def test_a_title_is_read_where_its_likeliest_film_talks():
    """The first film's file, fetched for comparing anyway, says where: by its own runtime, not the disc's."""
    whole = srt(SAID, step=30)                  # (lines to the film's end: a file that can stand for it, unfit)
    c = check_of({"Title 1": SAID}, {"tt1078912": [whole]})
    c.film(title(1), [dict(MUSEUM[1], runtime=5)])
    assert c.reader.hint == pytest.approx(dialogue.talkative(whole, 300))
    c = check_of({"Title 1": SAID}, packs=[{(1,): srt(SAID)}])               # (an episode: which file is its, not known)
    c.episodes(FRIENDS, 6, [title(1)])
    assert c.reader.hint is None


# ---- a Blu-ray's subtitle stream ------------------------------------------------------------------------------

def packets(units, pid):
    """A clip's packets (192 bytes) carrying each of units (bytes: a subtitle stream's segments) as one PES unit."""
    out = b""
    for unit in units:
        left, first = b"\0\0\1\xbd\0\0\x80\x80\x05" + bytes(5) + unit, True
        while left:
            head = bytes([0x47, (0x40 if first else 0) | pid >> 8, pid & 0xFF])
            if len(left) >= 184:
                body, left = head + b"\x10" + left[:184], left[184:]
            else:                       # (the last: padded by an adaptation field)
                pad = 183 - len(left)
                body, left = head + b"\x30" + bytes([pad]) + (b"\0" + b"\xff" * (pad - 1) if pad else b"") + left, b""
            out, first = out + bytes(4) + body, False
    return out


def segment(kind, body):
    return bytes([kind]) + struct.pack(">H", len(body)) + body


def subtitle(width, height, rows):
    """A screen's segments: one object of colour 1 (light), rows its run-length data."""
    screen = struct.pack(">HHBHBBBB", 1920, 1080, 16, 0, 0x80, 0, 0, 1) + struct.pack(">HBBHH", 0, 0, 0, 0, 0)
    drawn = struct.pack(">HBB", 0, 0, 0xC0) + (len(rows) + 4).to_bytes(3, "big") + struct.pack(">HH", width, height) + rows
    return [segment(0x16, screen), segment(0x14, b"\0\0" + bytes([1, 235, 128, 128, 255])), segment(0x15, drawn), segment(0x80, b"")]


CLEARED = [segment(0x16, struct.pack(">HHBHBBBB", 1920, 1080, 16, 0, 0, 0, 0, 0)), segment(0x80, b"")]


def test_a_blu_rays_subtitles_are_taken_from_its_clips_packets():
    """One stream's pictures out of a clip's packets, another stream's among them, the stretch starting mid-packet; a
    screen that only clears the last isn't a picture. Harry Potter 7's clips read this way, no FFmpeg."""
    row = b"\0\x02\x01\x01\0\0"                 # (two dark, two light, the row's end)
    long_row = b"\0\x84\x01" + b"\0\0"          # (a run of four in colour 1)
    data = packets(subtitle(4, 2, row + long_row), 0x1200) + packets([b"\x55" * 400], 0x1011) + packets(CLEARED, 0x1200)
    got = list(dialogue.stream_pictures(dialogue.stream_packets(b"\x12\x47\x99" + data, 0x1200)))
    assert [g.tolist() for g in got] == [[[0, 0, 235, 235], [235, 235, 235, 235]]]
    assert list(dialogue.stream_pictures(dialogue.stream_packets(data, 0x1201))) == []


def test_a_subtitle_cut_off_by_the_end_of_a_read_is_left_for_the_next():
    """Read BLOCK_S at a time: a subtitle whose packets go on in the next stretch is whole once that's read too."""
    data = packets(subtitle(4, 1, b"\0\x84\x01\0\0"), 7)
    half = dialogue.stream_packets(data[:2 * 192], 7)
    assert list(dialogue.stream_pictures(half)) == []
    assert len(list(dialogue.stream_pictures(half + dialogue.stream_packets(data[2 * 192:], 7)))) == 1


def test_a_subtitles_lines_are_cut_at_its_empty_rows():
    pic = np.zeros((100, 200), np.uint8)
    pic[10:30, 50:150] = 200
    pic[50:70, 20:180] = 200
    pic[90:93, 5:9] = 200                       # (a speck: no line)
    assert [ln.shape for ln in dialogue.line_pictures(pic)] == [(36, 115), (36, 175)]


class Clips:
    """A source as credits.DiscSource: a film of one clip, an entry point a second, 1000 bytes apart."""
    dur, maps = 600.0, {"00001": [(k, k * 1000) for k in range(601)]}

    def __init__(self):
        self.asked, self.disc = [], self

    def where(self, t):
        return "00001", int(t) * 1000, 0.0, 0

    def read_clip(self, clip, start, size):
        self.asked.append((start, size))
        return b"block"


def test_a_blu_ray_is_read_from_the_middle_until_there_are_words_enough(monkeypatch):
    """Each stretch follows the last on the disc, and reading stops at WORDS_WANTED; the English track with words, not
    one that has only a few signs."""
    clips = Clips()
    monkeypatch.setattr(dialogue, "stream_packets", lambda data, pid: b"p" if pid == 2 else b"")
    monkeypatch.setattr(dialogue, "stream_pictures", lambda kept: list(kept))
    monkeypatch.setattr(dialogue, "read_picture", lambda p: ["word"] * 40)
    got = dialogue.BlurayReader(lambda t: clips).read({"id": "x"}, [{"pid": 1}, {"pid": 2}])
    assert len(got) == 120
    assert clips.asked == [(300000, 15000), (315000, 15000), (330000, 15000)]


def test_a_quiet_spot_is_left_for_the_next_and_its_words_kept(monkeypatch):
    """Nothing said for SPOT_MOST from the middle (Cast Away's island): on to the next spot, what little was read
    added to it, not six minutes of silence read through."""
    clips = Clips()
    monkeypatch.setattr(dialogue, "SPOT_MOST", 30.0)
    monkeypatch.setattr(dialogue, "stream_packets", lambda data, pid: b"p")
    monkeypatch.setattr(dialogue, "stream_pictures", lambda kept: list(kept))
    monkeypatch.setattr(dialogue, "read_picture", lambda p: ["word"] * (5 if clips.asked[-1][0] >= 300000 else 45))
    got = dialogue.BlurayReader(lambda t: clips).read({"id": "x"}, [{"pid": 1}])
    assert len(got) == 100
    assert [at for at, _size in clips.asked] == [300000, 315000, 200000, 215000]
    clips.asked.clear()
    dialogue.BlurayReader(lambda t: clips).read({"id": "x"}, [{"pid": 1}], hint=0.25)
    assert clips.asked[0][0] == 150000


# ---- a DVD's, drawn by VLC ------------------------------------------------------------------------------------

class Player:
    """VLC with a DVD's title playing: a subtitle showing where a seek lands stays up, later ones over it, till the
    track's turned off (as VLC did on Friends season 6, disc 21, title 5)."""

    def __init__(self, folder, highlight=False):
        self.lib, self.mp = self, 1
        self.frames, self.at, self.stuck, self.track, self.opened, self.closed, self.cue = 0, 0, None, 5, [], False, 0

    def __getattr__(self, name):                # (libvlc's calls: those that matter below)
        if name.startswith("libvlc_"):
            def call(*a):
                pass
            self.__dict__[name] = call
            return call
        raise AttributeError(name)

    def open(self, mrl, options=()):
        self.opened.append((mrl, options))
        self.title = int(mrl.split("#")[1])
        self.lib.libvlc_media_player_set_title = lambda mp, n: setattr(self, "title", n)
        self.lib.libvlc_video_get_spu = lambda mp: self.track
        self.lib.libvlc_video_set_spu = self.set_spu

    def set_spu(self, mp, track):
        self.track = track
        if track < 0:
            self.stuck = None

    def state(self):
        self.frames += 1
        self.cue += 1
        return {"title": self.title, "time_ms": 2000 + self.cue * 100, "frames": self.frames}

    def dark(self, on, level=0):
        self.is_dark = on

    def settle(self, n=3, limit=1.5):
        return True

    def seek(self, ms):
        self.cue, self.stuck = 0, 99

    def frame(self):
        from PIL import Image
        a = np.zeros((480, 720), np.uint8)
        a[400:420, 5 * (self.cue % 100):5 * (self.cue % 100) + 60] = 200
        if self.stuck:
            a[300:320, :300] = 200
        return Image.fromarray(a)

    def close(self):
        self.closed = True


def test_a_dvds_subtitle_stuck_by_the_seek_is_cleared(monkeypatch):
    """Friends season 6, disc 21, title 5: the line on screen where the seek landed stayed, every later one drawn over
    it, and the title matched no episode (18%). The subtitles turned off and on after the seek: only each line."""
    monkeypatch.setattr(menus, "Vlc", Player)
    monkeypatch.setattr(dialogue, "DVD_SETTLE", 0)
    read = []
    monkeypatch.setattr(dialogue, "read_picture", lambda p: read.append(p) or ["word"] * 6)
    reader = dialogue.DvdReader("E:\\", "vlc")
    assert len(reader.read({"id": "Title 5", "duration": 1282.6}, [{"lang": "en"}])) >= dialogue.WORDS_WANTED
    assert read and not any(p[300:320].any() for p in read)
    vlc = reader.vlc
    assert vlc.track == 5 and vlc.is_dark and vlc.opened[0][0].endswith("#5")
    reader.read({"id": "Title 6", "duration": 1284}, [{"lang": "en"}])       # (the same player: the disc opened once)
    assert reader.vlc is vlc and vlc.title == 6 and len(vlc.opened) == 1
    reader.close()
    assert vlc.closed


# ---- the check ------------------------------------------------------------------------------------------------

class Reader:
    def __init__(self, said):
        self.said, self.read_titles = said, []

    def read(self, title, tracks, check=None, hint=None):
        self.read_titles.append(title["id"])
        self.hint = hint
        return self.said[title["id"]]

    def close(self):
        pass


def title(n):
    return {"id": "Title %d" % n, "duration": 1300, "subs": [{"lang": "en", "kind": ""}]}


MUSEUM = [{"imdb_id": "tt0477347", "name": "Night at the Museum"}, {"imdb_id": "tt1078912", "name": "Night at the Museum 2"}]


def check_of(said, films=None, packs=(), fetched=None):
    def film_files(film):
        for f in (films or {}).get(film["imdb_id"], []):
            if fetched is not None:
                fetched.append(film["imdb_id"])
            yield f if isinstance(f, str) else srt(f)
    return dialogue.Check(Reader(said), film_files, lambda show, season: iter(packs), lambda line: None)


def test_a_film_is_the_one_whose_subtitles_say_the_same():
    """The second film told from the first (100% and 5% on the disc); each title read once, each film's files fetched
    once, however often it's asked; a film two files say isn't it is ruled out, one file alone rules nothing out."""
    fetched = []
    c = check_of({"Title 1": SAID}, {"tt0477347": [OTHER, OTHER, OTHER], "tt1078912": [SAID, OTHER]}, fetched=fetched)
    assert c.film(title(1), MUSEUM) == (MUSEUM[1], 1.0)
    assert c.film(title(1), MUSEUM) == (MUSEUM[1], 1.0) and c.reader.read_titles == ["Title 1"]
    assert fetched == ["tt0477347"] * dialogue.FILES_TRIED + ["tt1078912"]
    assert c.ruled_out() == {"tt0477347"}
    one = check_of({"Title 1": SAID}, {"tt0477347": [OTHER]})
    assert one.film(title(1), MUSEUM) == (None, None) and one.ruled_out() == set()


def test_a_bad_first_file_doesnt_lose_the_film():
    c = check_of({"Title 1": SAID}, {"tt1078912": [OTHER, SAID]})
    assert c.film(title(1), MUSEUM[1:]) == (MUSEUM[1], 1.0) and c.ruled_out() == set()


def test_too_few_words_tell_nothing():
    """A silent film, or a title with no English subtitles: no film named, none ruled out, and no file fetched but the
    one that says where to read (none at all with no subtitles to read)."""
    fetched = []
    c = check_of({"Title 1": SAID[:20]}, {"tt0477347": [OTHER, OTHER]}, fetched=fetched)
    assert c.film(title(1), MUSEUM) == (None, None) and not c.ruled_out() and fetched == ["tt0477347"]
    del fetched[:]
    dutch = dict(title(1), subs=[{"lang": "nl"}, {"lang": "en", "kind": "director's comments"}])
    c = check_of({"Title 1": SAID}, {"tt0477347": [SAID]}, fetched=fetched)
    assert c.film(dutch, MUSEUM) == (None, None) and c.reader.read_titles == [] and not fetched


FRIENDS = {"imdb_id": "tt0108778", "name": "Friends"}


def spoken(n):
    """An episode's words: no run shared with another's."""
    return ["%s%d" % (w, n) for w in SAID]


def test_a_shows_titles_are_told_apart_by_episode_whatever_their_order():
    """Titles out of episode order (Chuck's Blu-rays): each its own, by what's said in it."""
    pack = {(n,): srt(spoken(n)) for n in range(1, 7)}
    c = check_of({"Title 1": spoken(5), "Title 2": spoken(2), "Title 3": spoken(3)}, packs=[pack])
    got = c.episodes(FRIENDS, 6, [title(1), title(2), title(3)])
    assert {tid: numbers for tid, (numbers, _share) in got.items()} == {"Title 1": (5,), "Title 2": (2,), "Title 3": (3,)}


def test_another_shows_subtitles_end_it_at_the_first_title():
    """Nothing in the season's files is what the first title says: the wrong show or season, the rest not read."""
    c = check_of({"Title 1": OTHER, "Title 2": OTHER}, packs=[{(1,): srt(spoken(1))}])
    assert c.episodes(FRIENDS, 6, [title(1), title(2)]) == {} and c.reader.read_titles == ["Title 1"]


def test_two_titles_the_same_episode_are_neither():
    c = check_of({"Title 1": spoken(1), "Title 2": spoken(1), "Title 3": spoken(2)},
                 packs=[{(1,): srt(spoken(1)), (2,): srt(spoken(2))}])
    assert list(c.episodes(FRIENDS, 6, [title(1), title(2), title(3)])) == ["Title 3"]


def test_a_title_not_told_goes_by_its_place_among_those_told():
    """Friends season 6, disc 21: its titles guessed as episodes 20 to 25 from the disc's number, told as 1 to 6. One
    not told is the one between its neighbours, never its old guess; out of order, or alone, nothing's filled in."""
    order = ["Title %d" % n for n in range(3, 9)]
    name = lambda numbers: "Name %d" % numbers[0]
    picks = {tid: (k + 1,) for k, tid in enumerate(order)}
    whole = dialogue.episode_guess(order, picks, 6, name)
    assert whole["guess"][2] == "S06E03 Name 3" and whole["source"] == "dialogue" and "each title's" in whole["note"]
    some = dialogue.episode_guess(order, {k: v for k, v in picks.items() if k != "Title 5"}, 6, name)
    assert some["guess"] == whole["guess"] and "5 of 6" in some["note"]
    assert dialogue.episode_guess(order, {"Title 3": (1,), "Title 4": (5,)}, 6, name) is None
    assert dialogue.episode_guess(order, {"Title 3": (1,)}, 6, name) is None
    assert dialogue.episode_guess(order, {}, 6, name) is None
    double = dialogue.episode_guess(["Title 1"], {"Title 1": (15, 16)}, 6, name)
    assert double["guess"] == ["S06E15-E16 Name 15"]


# ---- a part of a film or episode, by where its words fall --------------------------------------------------------

WHOLE = ["w%d" % k for k in range(2600)]       # (an 86-minute episode's words, none twice: five a cue, every 10 s)
WHOLE_END = 10.0 * (len(WHOLE) // 5 - 1)


def read_at(start, shift, n=100):
    """n of WHOLE's words from its start'th, read as a title would: each at its cue's time in the file less shift."""
    said = dialogue.Said()
    for k in range(start, start + n):
        said.add([WHOLE[k]], 10.0 * (k // 5) - shift)
    return said


def test_a_title_is_placed_as_a_part_by_where_its_words_fall():
    """Psych's musical: one episode, 86 min in its subtitle files, two 44-minute titles on the disc; the second's words
    all 42:05 later in the file than in the title. A part starts or ends where its file does, whatever stretch was
    read, on a PAL disc too; a title most of the file long is the whole (another cut), and one whose words land in
    neither place is another cut (Fellowship theatrical in the extended file: 15 min in at its middle) -- never parts."""
    timed = dialogue.timed_words(srt(WHOLE, start=0, step=10.0))
    half = WHOLE_END / 2
    assert dialogue.part_of(dialogue.placed(read_at(300, 0.0), timed), half, WHOLE_END) == 1
    assert dialogue.part_of(dialogue.placed(read_at(1500, half), timed), half, WHOLE_END) == 2
    assert dialogue.part_of(dialogue.placed(read_at(2400, half), timed), half, WHOLE_END) == 2
    pal = dialogue.Said()
    for k in range(1500, 1600):              # (a PAL disc: the title's clock 4% fast against the file's)
        pal.add([WHOLE[k]], (10.0 * (k // 5) - half) / (1 + dialogue.PAL_FAST))
    assert dialogue.part_of(dialogue.placed(pal, timed), half / (1 + dialogue.PAL_FAST), WHOLE_END) == 2
    assert dialogue.part_of(dialogue.placed(read_at(1300, 900.0), timed), 0.85 * WHOLE_END, WHOLE_END) is None
    assert dialogue.part_of(dialogue.placed(read_at(1300, 900.0), timed), 0.6 * WHOLE_END, WHOLE_END) is None
    assert dialogue.placed(list(read_at(300, 0.0)), timed) is None        # (words with no times: never placed)


def test_an_episode_in_two_titles_is_both_its_parts():
    """Psych season 7: the musical (episode 15 in every database, its subtitles one 86-minute file) ripped as two titles.
    Both matched episode 15 and the "no episode twice" rule named neither; told apart by where their words fall, they're
    its parts 1 and 2, and named so ("- pt1", "- pt2", Plex's way), the next title the next episode."""
    half = WHOLE_END / 2
    t1, t2 = dict(title(1), duration=half), dict(title(2), duration=half)
    c = check_of({"Title 1": read_at(300, 0.0), "Title 2": read_at(1500, half)}, packs=[{(15,): srt(WHOLE, start=0, step=10.0)}])
    got = c.episodes(FRIENDS, 7, [t1, t2])
    assert {tid: numbers for tid, (numbers, _share) in got.items()} == {"Title 1": (15,), "Title 2": (15,)}
    assert c.parts == {"Title 1": 1, "Title 2": 2}
    order = ["Title 1", "Title 2", "Title 3", "Title 4"]
    picks = {"Title 1": (14,), "Title 2": (15,), "Title 3": (15,)}
    guess = dialogue.episode_guess(order, picks, 7, lambda numbers: "Name %d" % numbers[0], {"Title 2": 1, "Title 3": 2})
    assert guess["guess"] == ["S07E14 Name 14", "S07E15 Name 15 - pt1", "S07E15 Name 15 - pt2", "S07E16 Name 16"]


def test_a_files_episode_range_is_cut_to_the_episodes_the_season_lists():
    """Psych season 7, run on the user's two halves of the musical (2026-12-28): one of its subtitle files is named
    "S07E15-16", so both halves matched episodes (15, 16), but the databases list E15 alone, and they were named
    "S07E15-E16" with no name. Numbers the season doesn't list are dropped; a real double episode (both listed) keeps
    its range, a lone number is never looked up, and a range nothing is known of stays as it was."""
    listed = {14, 15}
    asked = []
    known = lambda n: asked.append(n) or n in listed
    picks = {"Title 2": (15, 16), "Title 3": (15, 16), "Title 1": (14,)}
    assert dialogue.listed_only(picks, known) == {"Title 2": (15,), "Title 3": (15,), "Title 1": (14,)}
    assert 14 not in asked
    assert dialogue.listed_only({"Title 1": (14, 15)}, known) == {"Title 1": (14, 15)}
    assert dialogue.listed_only({"Title 1": (21, 22)}, known) == {"Title 1": (21, 22)}


def test_two_titles_one_part_of_an_episode_are_still_neither():
    """Two titles whose words both fall at the episode's start are copies, not its parts: neither named."""
    half = WHOLE_END / 2
    t1, t2 = dict(title(1), duration=half), dict(title(2), duration=half)
    c = check_of({"Title 1": read_at(300, 0.0), "Title 2": read_at(400, 0.0)}, packs=[{(15,): srt(WHOLE, start=0, step=10.0)}])
    assert c.episodes(FRIENDS, 7, [t1, t2]) == {}


def test_the_words_read_carry_the_title_time_they_were_read_at(monkeypatch):
    """A Blu-ray's words carry the time of the stretch they were read in, a DVD's the player's when the subtitle was
    drawn: what places a title in its file (placed)."""
    clips = Clips()
    monkeypatch.setattr(dialogue, "stream_packets", lambda data, pid: b"p")
    monkeypatch.setattr(dialogue, "stream_pictures", lambda kept: list(kept))
    monkeypatch.setattr(dialogue, "read_picture", lambda p: ["word"] * 40)
    got = dialogue.BlurayReader(lambda t: clips).read({"id": "x"}, [{"pid": 1}])
    assert got.times == [300.0] * 40 + [315.0] * 40 + [330.0] * 40
    monkeypatch.setattr(menus, "Vlc", Player)
    monkeypatch.setattr(dialogue, "DVD_SETTLE", 0)
    monkeypatch.setattr(dialogue, "read_picture", lambda p: ["word"] * 6)
    reader = dialogue.DvdReader("E:\\", "vlc")
    got = reader.read({"id": "Title 5", "duration": 1282.6}, [{"lang": "en"}])
    assert len(got.times) == len(got) and got.times == sorted(got.times) and 2.0 < got.times[0] < got.times[-1] < 60.0
    reader.close()


def test_a_file_that_cant_stand_for_the_film_isnt_one_of_its_votes():
    """Files the Plex cache showed bad by their own text (2026-12-22): one ending early (Now You See Me 2's CD1,
    The Dark Knight Rises' prologue), one with lines in few stretches (Taken 3's forced lines), one in another
    language. Set aside, logged: none is one of FILES_TRIED's votes, so it can't rule a film out, and a file after it
    is fetched instead -- FILES_EXTRA more at most (downloads are scarce)."""
    runtime = 3600.0
    whole = srt(SAID * 6, step=110)                                  # (lines to the end, every stretch)
    assert dialogue.unfit(whole, runtime) is None
    assert "ends" in dialogue.unfit(srt(SAID * 6, step=20), runtime)  # (all said by 20 min: a part)
    thin = "".join("%d\n00:%02d:00,000 --> 00:%02d:02,000\nYou know what I mean.\n\n" % (k, 5 * k, 5 * k) for k in (1, 11))
    assert "only" in dialogue.unfit(thin + srt(SAID, start=3500), runtime)
    assert dialogue.unfit(srt(("ich weiss nicht was soll es bedeuten dass ich so traurig bin " * 5).split()), runtime) \
        == "not English"
    assert dialogue.unfit(srt(SAID)) is None                         # (no running time known: the language only)
    film = dict(MUSEUM[1], runtime=60)
    fetched, log = [], []
    c = check_of({"Title 1": SAID}, {"tt1078912": [srt(SAID), whole]}, fetched=fetched)
    c.log = log.append
    assert c.film(title(1), [film]) == (film, 1.0) and len(fetched) == 2
    assert any("set aside" in line for line in log)
    other = srt(OTHER * 6, step=110)
    c = check_of({"Title 1": SAID}, {"tt1078912": [srt(SAID), other, srt(SAID), other, whole]}, fetched=fetched)
    del fetched[:]
    assert c.film(title(1), [film]) == (None, None)
    assert len(fetched) == dialogue.FILES_TRIED + dialogue.FILES_EXTRA and c.ruled_out() == set()
