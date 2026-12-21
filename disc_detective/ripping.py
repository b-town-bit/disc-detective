"""Ripping, with no window in it: MakeMKV's reading of a disc's titles (makemkv_read) and the rip of a plan's titles
(rip), each as a jobs.Job's work -- the app and the command line run the same (the user's, 2026-11-29). What a step
knows of an earlier one is handed to it: the scan's report (its state), MakeMKV's reading as a file.

The rip's events (jobs.Job.emit, beside the job's own):
  progress  {"stage": "rip", "k", "n", "fraction", "file", "seconds_left"}: title k of n, how far it's got
  notice    {"what": "sting"}: our own playlists made for titles MakeMKV doesn't list;
            {"what": "renumbered"}: MakeMKV numbers the titles differently now: read again
  found     {"what": "file", "path", "title_id"}: a title ripped and in its place
Its answer: {"files", "planned", "missing" (asked for, not listed by MakeMKV), "failed" ([{"title_id", "why"}]),
"problem" ({"kind": "sting"|"makemkv", "message"} or None), "short" (titles MakeMKV reads well short), "cancelled",
"removed" (the disc taken out: the rest not ripped)}.
"""
import collections
import os
import shutil
import sqlite3
import time

from . import core as di
from . import drive_profiles
from . import i18n
from . import jobs
from . import layers
from .layers import folded
from . import makemkv
from .plan import plan_rip, preview_titles, rip_path


def makemkv_read(drive, exe, job=None, save=None):
    """MakeMKV's reading of the disc in drive (its robot-mode text, every title), saved to save if given. job: its
    cancel() stops MakeMKV."""
    mkv = makemkv.Rip(exe, (lambda: job.stop.is_set()) if job else (lambda: False))
    if job is not None:
        job.stoppers.append(mkv.stop)
    di.logger.info(i18n.log("MakeMKV reads {drive}", drive=drive))
    try:
        reading = mkv.read_titles(makemkv.makemkv_source(drive))
    except RuntimeError:
        if job is not None:
            job.check()                     # (called off, MakeMKV stopped: not a reading gone wrong)
        raise
    if job is not None:
        job.check()
    if save:
        os.makedirs(os.path.dirname(os.path.abspath(save)) or ".", exist_ok=True)
        with open(save, "w", encoding="utf-8", newline="") as fh:
            fh.write(reading)
    return reading


def reading_from(path):
    """MakeMKV's reading kept in path, if it holds any titles, else None."""
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return text if di.parse_makemkv_log(text)["titles"] else None


PROGRESS_EVERY = 0.5                # (seconds between a rip's progress events, at least)


# A disc spun at one speed is read faster further out, as fast as the radius: its speed squared grows in step with
# how much has been read (Serenity's film in the Pioneer: 5.4, 8.4, 14.2, 21.2 at 2, 13, 33, 58% done), and falls
# the same way on a layer read from the edge in (a two-layer disc's second, at 62% there; a 4K disc's three layers
# turn twice). Its time left follows that curve (test_a_rips_time_left_follows_the_discs_speed_curve), folded where
# the drive and Windows say a title changes layer (layers.turns_in; test_a_rips_time_left_turns_where_its_title_changes_layer)
CURVE_AFTER = 90        # seconds of a title's ripping before its speed curve is fitted (till then: RATE_WINDOW's speed)
CURVE_WINDOW = 300      # seconds of a title's ripping its curve is fitted over
CURVE_STEP = 30         # seconds each speed in the fit is measured over
CURVE_SLICES = 50       # pieces a title's time left is added up in
# a Blu-ray's data runs from 24 mm out to 58 mm: at one spin, its edge read 58/24 times as fast as its start
OUTER_SPEEDUP = 58 / 24


def speeds(trace):
    """A title's speeds from its trace [(seconds ripping it, fraction done)], oldest first: [(fraction, fraction a
    second over the CURVE_STEP before)], one for each point at least CURVE_STEP in; none moving backwards."""
    out, j = [], 0
    for t, f in trace:
        while j + 1 < len(trace) and trace[j + 1][0] <= t - CURVE_STEP:
            j += 1
        t0, f0 = trace[j]
        if t - t0 >= CURVE_STEP and f > f0:
            out.append((f, (f - f0) / (t - t0)))
    return out


def speed_curve(points):
    """The line speed squared makes against fraction done, (a, b) for a + b * fraction, fitted (least squares) to
    points [(fraction, speed)]; None when they don't spread along the fraction."""
    if len(points) < 2:
        return None
    n = len(points)
    mx = sum(f for f, _ in points) / n
    my = sum(v * v for _, v in points) / n
    sxx = sum((f - mx) ** 2 for f, _ in points)
    if sxx <= 0:
        return None
    b = sum((f - mx) * (v * v - my) for f, v in points) / sxx
    return my - b * mx, b


# The time left shown falls at most FALLS_AT_MOST seconds a second, and rises at most RISES_AT_MOST: a fit's short
# swing (Batman 4K's first minutes told 40 min of 58; Gladiator's after a layer change, 3-4 min short) is followed
# only that fast, a real change still is. Free at each title's start: one ending is news, not a swing
# (Serenity's 20 extras; test_a_rips_time_left_eases_past_a_short_swing)
FALLS_AT_MOST = 1.5
RISES_AT_MOST = 1.0


def eased(shown, estimate, seconds):
    """The time left to show now: estimate, kept within what shown (told seconds ago) could fall to at
    FALLS_AT_MOST a second, or rise to at RISES_AT_MOST. None shown yet: estimate as it is."""
    if shown is None:
        return estimate
    return min(max(estimate, shown - FALLS_AT_MOST * seconds), shown + RISES_AT_MOST * seconds)


def curve_seconds(curve, fraction, slowest, turns=()):
    """Seconds a title takes from fraction to its end along curve (speed_curve's, fitted over folded fractions), its
    speed kept between the slowest seen and OUTER_SPEEDUP times that: no disc's edge is read faster than that.
    turns: where it crosses into the next layer (folded); none known, a turn can't be seen coming."""
    a, b = curve
    lo, hi = slowest * slowest, (slowest * OUTER_SPEEDUP) ** 2
    step = (1 - fraction) / CURVE_SLICES
    mids = (folded(fraction + step * (k + 0.5), turns) for k in range(CURVE_SLICES))
    return sum(step / min(max(a + b * x, lo), hi) ** 0.5 for x in mids)


def placed(plan, layer):
    """Whether every one of plan's titles has its bytes (MakeMKV's) and its place on the disc (layers.spots), and the
    disc its layer size (layer): only then are titles timed by where they sit (_Places)."""
    return bool(plan and layer and all(p.get("bytes") and p.get("spots") for p in plan))


def sizes(plan, layer=None):
    """Each of plan's titles' size, as its time left weighs it: its bytes (MakeMKV's) when every title's place is known
    too (placed), else its seconds; at least 1. Bytes alone mislead: a drive reads bytes as fast as the radius they sit
    at, and Enchanted's DVD extras (the middle) told its film (out to the edge) 75% too long; seconds happened to fit
    there (test_a_rips_time_left_times_later_titles_by_where_they_sit)."""
    key = "bytes" if placed(plan, layer) else "seconds"
    return [max(1.0, float(p.get(key) or 0)) for p in plan]


# A title's speed by where it sits: the speed curve's physics across titles (speed squared growing in step with how far
# out on its layer it's read), fitted to stretches of ripping (_Places.add) together with the drive's profile
# (drive_profiles), the profile as PRIOR_SPOTS points spread across a layer, counting as PROFILE_SECONDS of ripping in
# all. Stretches set the level at once, but the slope only once they spread across the disc: a film's first minutes,
# a few percent of a layer, fitted alone told Batman 4K's outer half 1.7x as fast on a drive reading 4K at one speed
# (test_a_places_slope_waits_for_stretches_spread_across_the_disc); a film's fast first seconds alone told Enchanted's
# 21% short. With no profile: stretches at least PLACES_SPREAD of a layer apart fit freely, else the radius's slope
# (OUTER_SPEEDUP across a layer). PLACES_SPREAD also says when a rip's measured slope is kept (measured)
PLACES_SPREAD = 0.05
PROFILE_SECONDS = 60
PRIOR_SPOTS = 5
# The title ripping: along its place (its line's shape), at the pace of its last PACE_WINDOW seconds against what the
# line said of them, once it has that many past its first CURVE_STEP (PACE_AFTER: a minute's pace swung Batman's 1-2
# min). Its own speed curve, fitted to its first minutes, took the drive
# spinning up (Batman 4K: 8.5 MB/s, then 18) and a layer change as speed still rising: 2-3 min short for minutes
# (test_a_titles_time_left_keeps_to_its_place_past_the_drive_spinning_up)
PACE_WINDOW = 120
PACE_AFTER = CURVE_STEP + PACE_WINDOW
# The rip standing still this long is the drive retrying a damaged spot (a stall), not its speed: a title's ripping
# clock (_Eta._ripping) skips it, so the time left holds through it and the pace after it is the drive's
# (test_a_stall_holds_the_time_left_and_leaves_the_pace_alone), and a stretch with one is left out of the place fit
# (and the profile). The Dark Knight Rises' Blu-ray stalled 35-46 s at a time early in its film (MakeMKV's read
# errors): fitted, its line read 3 MB/s at the centre, the film told 9 min long, then 5 short
# (test_a_stalled_stretch_isnt_the_drives_speed); in its pace, the time left climbed through each stall
STALL_SECONDS = 10


def _weighted_line(points):
    """(a, b) for a + b * x, least squares over points [(x, y, weight)], b at least 0 (no disc reads slower further
    out); b 0 when they don't spread along x."""
    w = sum(c for _x, _y, c in points)
    mx = sum(x * c for x, _y, c in points) / w
    my = sum(y * c for _x, y, c in points) / w
    sxx = sum(c * (x - mx) ** 2 for x, _y, c in points)
    b = max(0.0, sum(c * (x - mx) * (y - my) for x, y, c in points) / sxx) if sxx > 0 else 0.0
    return my - b * mx, b


class _Places:
    """Seconds each of plan's titles takes to rip, from where it sits (its spots: layers.spots) and its bytes, at the
    speed each place is read at: the drive's profile's (drive_profiles: speed, slope) till stretches of ripping say
    (add, fit); None with neither. layer: sectors in a layer (layers.layer_size)."""

    def __init__(self, plan, layer, profile=None):
        self.bytes = [float(p["bytes"]) for p in plan]
        self.spots = [p["spots"] for p in plan]
        self.layer = float(layer)
        self.profile = profile
        self.pieces = []                # [(place, bytes, seconds)]: stretches ripped (add)
        self.line = None                # (a, b): speed squared (bytes a second) = a + b * place
        self.slowest = None             # the slowest stretch's speed squared: the line held between it and OUTER_SPEEDUP's
        self.fit()

    def add(self, j, start, end, seconds):
        """A stretch of title j ripped, from fraction start to end, in seconds: its speed, at its middle's place."""
        spots = self.spots[j]
        place = spots[min(len(spots) - 1, int(len(spots) * (start + end) / 2))]
        self.pieces.append((place, (end - start) * self.bytes[j], seconds))

    def fit(self, prior=True):
        """The line from the stretches ripped (weighed by their seconds) and, if prior, the profile's spread across a
        layer (PRIOR_SPOTS); returns whether the stretches spread enough to show its slope themselves (PLACES_SPREAD)."""
        points = [(x, (got / spent) ** 2, spent) for x, got, spent in self.pieces if spent > 0 and got > 0]
        start = self.profile["speed"] ** 2 if self.profile and prior else None
        if not points:
            self.line, self.slowest = ((start, start * self.profile["slope"]) if start else None), None
            return False
        self.slowest = min(y for _x, y, _c in points)
        free = max(x for x, _y, _c in points) - min(x for x, _y, _c in points) >= PLACES_SPREAD * self.layer
        if start:
            spots = [self.layer * k / (PRIOR_SPOTS - 1) for k in range(PRIOR_SPOTS)]
            rel = self.profile["slope"]
            self.line = _weighted_line(points + [(x, start * (1 + rel * x), PROFILE_SECONDS / PRIOR_SPOTS) for x in spots])
            return free
        if free:
            self.line = _weighted_line(points)
            return True
        rel = self.profile["slope"] if self.profile else (OUTER_SPEEDUP ** 2 - 1) / self.layer
        a = sum(c * y * (1 + rel * x) for x, y, c in points) / sum(c * (1 + rel * x) ** 2 for x, _y, c in points)
        self.line = (a, rel * a)
        return False

    def measured(self):
        """What the stretches ripped say of the drive, the profile left out: {"speed" (at a layer's start), "slope"
        (None: too close together to show it)}; None for none ripped."""
        free = self.fit(prior=False)
        if not self.line:
            self.fit()
            return None
        a, b = self.line
        # (a line starting below nothing: the slowest stretch's speed, its slope not to be trusted)
        got = {"speed": (a if a > 0 else self.slowest) ** 0.5, "slope": b / a if free and a > 0 else None}
        self.fit()
        return got

    def seconds(self, j, fraction=0.0):
        """Seconds title j takes from fraction to its end, at the line's speed at each of its spots, kept between the
        slowest stretch's and OUTER_SPEEDUP times that, as along a title's curve (curve_seconds): a line fitted to a few
        titles can dip below nothing near the middle (Serenity's extras told one 2.8 million minutes so; easing hid it,
        test_a_places_speed_stays_between_the_slowest_and_the_edges). The profile's line alone: as it is. The spot
        fraction falls in counts for what's left of it: counted whole, up to 1/SPOTS of the title too much (Batman 4K
        told 3 min long; test_a_titles_part_way_spot_counts_for_what_is_left_of_it)."""
        a, b = self.line
        lo, hi = (self.slowest, self.slowest * OUTER_SPEEDUP ** 2) if self.slowest else (a, float("inf"))
        spots = self.spots[j]
        share = self.bytes[j] / len(spots)
        at = len(spots) * fraction
        first = int(at)
        return sum(share * (first + 1 - at if k == first else 1) / min(max(a + b * x, lo), hi) ** 0.5
                   for k, x in enumerate(spots) if k >= first)


class _Eta:
    """Time left for a rip. Each title's place on the disc known (placed): told from the rip's start, each title along
    where it sits (_Places: the drive's profile's speed till stretches ripped say), the one ripping at its own pace
    once it's run PACE_AFTER (_pace). Else told once it has ripped a while (WARMUP): the title ripping
    along its curve, the rest, and that title till then, at the speed of the last RATE_WINDOW seconds of ripping (each
    title's share by its size: sizes). MakeMKV reads the disc again before each title (minutes on a protected one)
    before it says it's begun: that wait, timed on this rip's titles so far, is added once for each title still to
    come, so a rip of many short extras isn't told as nearly over. It's the disc's, not the drive's (60 s on Muppets
    from Space, 100 on Enchanted, in one drive), so nothing's told till the first is timed (test_a_rip_tells_nothing_
    while_makemkv_first_opens_the_disc). What it tells moves no faster than eased lets it, freely at each title's start.
    clock: time.time, unless a test's; profile: drive_profiles'."""

    WARMUP = 20                         # seconds of ripping before a time left is told
    # seconds of ripping its speed is taken over, the speed changing as it goes (the curve's, above): the speed since
    # the start told Serenity's film 60-180% too long for most of it (test_a_rips_time_left_follows_its_speed_now)
    RATE_WINDOW = 120

    def __init__(self, plan, clock=None, layer=None, profile=None):
        self.clock = clock or time.time
        self.sizes = sizes(plan, layer)
        self.places = _Places(plan, layer, profile) if placed(plan, layer) else None
        self.piece = None                      # [title, seconds ripping it, fraction, its stalls] where its stretch began
        self.moved = None                      # [title, when, fraction, last told it still there]: the rip's last move
        self.stalls = {}                       # {title: seconds it stood still in stalls (STALL_SECONDS)}
        self.turns = [sorted(p.get("turns") or ()) for p in plan]     # (layers.turns_in's: where each changes layer)
        self.total = sum(self.sizes) or 1.0
        self.waits = {}                 # {title: seconds before its ripping began (MakeMKV reading the disc)}
        self.ripped = {}                # {title: (its seconds ripped, seconds spent ripping them)}
        self.now = None                 # [title, when it started, when its ripping began or None]
        self.history = collections.deque()     # [(seconds spent ripping, seconds of the titles ripped)], each told
        self.trace = collections.deque()       # the title ripping's [(seconds ripping it, fraction)], CURVE_WINDOW's
        self.slowest = None                    # its slowest speed seen (fraction a second)
        self.shown = None                      # (the time left last told this title, and when: eased's)
        self.shown_at = None

    def done(self, i, fraction):
        """How much of the whole rip is done (by length), title i that far along."""
        return (sum(self.sizes[:i]) + self.sizes[i] * fraction) / self.total

    def left(self, i, fraction):
        """Seconds left, title i that far along (told from its start: fraction 0); None till it can be said."""
        now = self.clock()
        if self.now is None or self.now[0] != i:
            self.now = [i, now, None]
            self.trace.clear()
            self.slowest = self.shown = None
        if fraction > 0 and self.now[2] is None:
            self.now[2] = now
            self.waits[i] = now - self.now[1]
        if self.now[2] is not None:
            ripping = self._ripping(i, fraction, now)
            self.ripped[i] = (self.sizes[i] * fraction, ripping)
            while self.trace and self.trace[-1][0] > ripping:     # (a stall seen: its first seconds weren't ripping)
                self.trace.pop()
            self.trace.append((ripping, fraction))
            while self.trace[0][0] < self.trace[-1][0] - CURVE_WINDOW - CURVE_STEP:
                self.trace.popleft()
        if self.places:
            self._stretch(i, fraction)
            self.places.fit()
            if self.places.line:                # (None till MakeMKV's first opening's timed: the moving bar)
                return self._told(self._placed_left(i, fraction, now), now) if self.waits else None
        length = sum(x for x, _ in self.ripped.values())
        spent = sum(x for _, x in self.ripped.values())
        self.history.append((spent, length))
        # (from the latest point at least RATE_WINDOW back, the start if none: the others dropped)
        while len(self.history) > 1 and self.history[1][0] <= spent - self.RATE_WINDOW:
            self.history.popleft()
        then = self.history[0] if self.history[0][0] <= spent - self.RATE_WINDOW else (0.0, 0.0)
        if spent < self.WARMUP or length <= 0.01 * self.total or length <= then[1]:
            return None
        wait = sum(self.waits.values()) / len(self.waits) if self.waits else 0.0
        waits = wait * (len(self.sizes) - i - 1)
        if self.now[2] is None:         # (this title's own wait still going)
            waits += max(0.0, wait - (now - self.now[1]))
        rate = (length - then[1]) / (spent - then[0])
        later = sum(self.sizes[i + 1:]) / rate
        return self._told(self._title_left(i, fraction, rate) + later + waits, now)

    def _told(self, estimate, now):
        """estimate as told: eased from the last."""
        self.shown = eased(self.shown, estimate, now - (self.shown_at or now))
        self.shown_at = now
        return int(self.shown)

    def _placed_left(self, i, fraction, now):
        """Seconds left by where the titles sit (_Places), title i that far along: MakeMKV's opening for each title to
        come (and what's left of this one's), the titles after it along their places, this one along its place at its
        own pace (_pace)."""
        waits = self._waits(i, now)
        later = sum(self.places.seconds(j) for j in range(i + 1, len(self.sizes)))
        if fraction >= 1:
            return waits + later
        return self.places.seconds(i, fraction) * self._pace(i) + later + waits

    def _pace(self, i):
        """How much longer title i's last PACE_WINDOW seconds took than its place said (_Places.seconds), its first
        CURVE_STEP left out (the drive spinning up, as _stretch): 1 till it has ripped PACE_AFTER."""
        if not self.trace or self.trace[-1][0] < PACE_AFTER:
            return 1.0
        t1, f1 = self.trace[-1]
        t0, f0 = next(((t, f) for t, f in self.trace if t >= max(t1 - PACE_WINDOW, CURVE_STEP)), self.trace[-1])
        said = self.places.seconds(i, f0) - self.places.seconds(i, f1)
        return (t1 - t0) / said if f1 > f0 and t1 > t0 and said > 0 else 1.0

    def _waits(self, i, now):
        """Seconds of MakeMKV's opening still to come, title i the one at hand: this rip's titles' so far on average,
        for each title after it, and what's left of i's if its ripping hasn't begun."""
        timed = list(self.waits.values())
        wait = sum(timed) / len(timed)
        waits = wait * (len(self.sizes) - i - 1)
        if self.now[2] is None:
            waits += max(0.0, wait - (now - self.now[1]))
        return waits

    def _ripping(self, i, fraction, now):
        """Seconds title i has been ripping, its stalls left out: each time it's been told still at one fraction
        STALL_SECONDS or more (the drive retrying a damaged spot), counted in stalls (_stalled), not ripping. So the
        clock stands still while the rip does (back to the stall's start once it's seen): the time left holds, and the
        pace doesn't take a stall for the drive slowing. Only a fraction told again is still: a long wait between two
        moves moved. No stall: the seconds since its ripping began."""
        if self.moved is None or self.moved[0] != i:
            self.moved = [i, now, fraction, now]
        if fraction > self.moved[2]:
            self.stalls[i] = self._stalled(i)
            self.moved = [i, now, fraction, now]
        self.moved[3] = now
        return now - self.now[2] - self._stalled(i)

    def _stalled(self, i):
        """Seconds title i has stood still in stalls (_ripping), the one it may be in now counted."""
        still = self.moved[3] - self.moved[1] if self.moved and self.moved[0] == i else 0.0
        return self.stalls.get(i, 0.0) + (still if still >= STALL_SECONDS else 0.0)

    def _stretch(self, i, fraction):
        """Hand _Places a stretch of title i each CURVE_STEP seconds of its ripping (and the end of the title before),
        but its first: the drive spinning up after MakeMKV's opening (Batman 4K: 8.5 MB/s, then 18), which read as
        speed rising outward (test_a_titles_time_left_keeps_to_its_place_past_the_drive_spinning_up). A title over
        within it is handed whole at its end (_close_stretch). Never a stretch with a stall in it (_ripping): the
        drive reads slowly around a damaged spot too."""
        if self.now[2] is None:
            return
        if self.piece is None or self.piece[0] != i:
            self._close_stretch()
            self.piece = [i, 0.0, 0.0, 0.0]
        spent, stalls = self.ripped[i][1], self._stalled(i)
        if spent - self.piece[1] >= CURVE_STEP and fraction > self.piece[2]:
            if (self.piece[2] > 0 or fraction >= 1) and stalls == self.piece[3]:
                self.places.add(i, self.piece[2], fraction, spent - self.piece[1])
            self.piece = [i, spent, fraction, stalls]

    def _close_stretch(self):
        """The open stretch's end handed on: its title's last fraction and time (a short title's whole)."""
        if self.piece is None:
            return
        j, at, start, stalls = self.piece
        got, spent = self.ripped.get(j, (0.0, 0.0))
        end = got / self.sizes[j]
        if end > start and spent > at and self._stalled(j) == stalls:
            self.places.add(j, start, end, spent - at)
        self.piece = None

    def measured(self):
        """What this rip showed of the drive, for its profile (drive_profiles.learned): {"speed", "slope", "seconds"
        of ripping}; None when titles weren't timed by place or nothing ripped."""
        if not self.places:
            return None
        self._close_stretch()
        got = self.places.measured()
        if not got:
            return None
        return dict(got, seconds=sum(spent for _x, spent in self.ripped.values()))

    def _curve(self, i):
        """Title i's speed curve (speed_curve) once it has run CURVE_AFTER, else None; its slowest speed kept."""
        points = [(folded(f, self.turns[i]), v) for f, v in speeds(self.trace)]
        if points:
            least = min(v for _, v in points)
            self.slowest = least if self.slowest is None else min(self.slowest, least)
        return speed_curve(points) if self.trace and self.trace[-1][0] >= CURVE_AFTER else None

    def _title_left(self, i, fraction, rate):
        """Seconds left of title i, that far along: along its speed curve once it has run CURVE_AFTER, else at rate
        (its size's units a second)."""
        curve = self._curve(i)
        if fraction >= 1:
            return 0.0
        if curve is None:
            return self.sizes[i] * (1 - fraction) / rate
        return curve_seconds(curve, fraction, self.slowest, self.turns[i])


def profile_of(library, name, kind):
    """The drive's profile for this kind of disc (drive_profiles.load: the library's, else the defaults); None for a
    kind with none. Never raises: a library that can't be read leaves the defaults (why's logged)."""
    try:
        con = di.library_open(library) if library and name else None
    except (sqlite3.Error, OSError) as exc:
        di.logger.info(i18n.log("drive profile not read ({error})", error=exc))
        con = None
    try:
        return drive_profiles.load(con, name, kind)
    finally:
        if con is not None:
            con.close()


def learn(library, drive_at, profile, measured):
    """The drive's profile (drive_at: its name and kind of disc) moved toward what this rip measured, kept in the
    library; nothing without a library, a drive name, a profile or a measure. Never raises (why's logged)."""
    name, kind = drive_at
    if not (library and name and profile and measured):
        return
    try:
        con = di.library_open(library)
        try:
            drive_profiles.save(con, name, kind, drive_profiles.learned(profile, measured))
        finally:
            con.close()
    except (sqlite3.Error, OSError) as exc:
        di.logger.info(i18n.log("drive profile not kept ({error})", error=exc))


def rip(drive, rep, out, exe, job, extras=False, selected=None, reading_file=None, disc_gone=None, original=False,
        library=None):
    """The plan's titles ripped (plan.plan_rip: rep's titles, extras or not, or just those selected; original: a film
    in its original language by default, core.rip_language), each saved where
    Plex has it under out. reading_file: MakeMKV's reading of the disc, used if it holds one, else the disc read and
    the reading kept there. job: its events and cancel() (MakeMKV stopped). library: the library its time left's
    drive profile is kept in (drive_profiles: read before, learned from after; None: the defaults, nothing kept).
    The answer: see the module's word."""
    lang = {"original": True} if original else {}   # (plan_rip's: a film in its original language by default)
    disc_gone = disc_gone or job.disc_gone
    if rep.get("content_hash") and not di.same_disc(drive, rep["content_hash"]):
        raise jobs.OtherDisc(i18n.ui("the disc in {drive} isn't the one this report is of", drive=drive))
    mkv = makemkv.Rip(exe, lambda: job.stop.is_set())
    job.stoppers.append(mkv.stop)
    answer = {"files": [], "planned": 0, "missing": [], "failed": [], "problem": None, "short": [], "cancelled": False,
              "removed": False}
    undo = None
    try:
        source = makemkv.makemkv_source(drive)
        reading = reading_from(reading_file)
        if reading:
            di.logger.info(i18n.log("using MakeMKV's saved reading of the disc"))
        else:
            reading = mkv.read_titles(source)
            if reading_file:
                os.makedirs(os.path.dirname(os.path.abspath(reading_file)) or ".", exist_ok=True)
                with open(reading_file, "w", encoding="utf-8", newline="") as fh:
                    fh.write(reading)
        full = reading
        mk = di.parse_makemkv_log(reading)
        plan = plan_rip(rep, mk["titles"], extras, selected, **lang)
        # what you asked for, by the disc's own list, that MakeMKV doesn't list at all (with no minimum length,
        # every title it can reach): a sting for those
        wanted = {p["title_id"] for p in plan_rip(rep, preview_titles(rep), extras, selected, **lang)}
        missing = wanted - {p["title_id"] for p in plan}
        own = {}                           # our playlists, once there are any: {its file: the title}
        if missing and not job.stop.is_set():
            try:
                sting = mkv.sting(drive, missing, lambda: job.emit("notice", what="sting"))
                if sting:
                    source, own, undo = sting
                    reading = mkv.read_titles(source)
                    plan = plan_rip(rep, makemkv.named_titles(reading, own), extras, selected, **lang)
                    missing = wanted - {p["title_id"] for p in plan}
            except makemkv.STING_ERRORS as exc:
                # the rest of the rip goes ahead without them, from the disc as it was
                di.logger.warning(i18n.log("the sting fell through: {error}", error=exc))
                if undo:
                    undo()
                    undo = None
                source, own = makemkv.makemkv_source(drive), {}
                if not job.stop.is_set():
                    answer["problem"] = {"kind": "sting", "message": str(exc)}
        if missing:                        # (the answer says so: fewer ripped than asked for)
            di.logger.warning(i18n.log("MakeMKV doesn't list these, so they can't be ripped: {titles}",
                                       titles=", ".join(sorted(missing))))
        answer["missing"] = sorted(missing)
        answer["planned"] = len(plan) + len(missing)
        expected = makemkv.makemkv_added(reading)
        numbers = None                     # once read again: which number each title has now
        di.logger.info(i18n.log("rip {disc} from {drive} ({source}) into {folder}: {count} titles",
                                disc=(rep.get("content_hash") or "")[:8], drive=drive, source=source, folder=out,
                                count=len(plan)))
        ripping = {item["title_id"] for item in plan}
        answer["short"] = [s for s in di.lab_short_titles(full, rep.get("titles"), rep.get("format")) if s["id"] in ripping]
        for item in plan:
            di.logger.info("  " + i18n.log("MakeMKV title {number} ({title_id}, {length}) -> {dest}", number=item["mk"],
                                           title_id=item["title_id"], length=item["length"], dest=item["dest"]))
        # where each title changes layer, its speed turning there: read while the drive's idle (MakeMKV's reading
        # done, its ripping not begun)
        lay = layers.layout(drive, rep.get("titles") or [], rep.get("format"))
        turns = layers.turns_in(lay)
        for item in plan:
            item["turns"] = turns.get(item["title_id"], [])
            item["spots"] = layers.spots(lay["runs"].get(item["title_id"], []), lay["ends"]) if lay else []
        drive_at = drive_profiles.drive_name(full, drive), drive_profiles.disc_kind(rep)
        profile = profile_of(library, *drive_at)
        eta = _Eta(plan, layer=layers.layer_size(rep.get("format"), lay["ends"]) if lay else None, profile=profile)
        # One MakeMKV run per title: makemkvcon's mkv takes one title or "all", not a list, and each run rescans
        # the disc (minutes, on a protected one). A list is a requested MakeMKV feature
        # (forum.makemkv.com/forum/viewtopic.php?f=10&t=40891): once it's there, one run for the whole plan.
        for i, item in enumerate(plan):
            if job.stop.is_set():
                break
            number = item["mk"] if numbers is None else numbers.get(item["title_id"])
            if number is None:
                di.logger.warning(i18n.log("MakeMKV doesn't list {title_id} now: not ripped", title_id=item["title_id"]))
                answer["failed"].append({"title_id": item["title_id"], "why": "not-listed"})
                continue
            name = item["dest"].split("/")[-1]

            told = [0.0]

            def progress(fraction, i=i, name=name, told=told):
                # (MakeMKV says how far it's got many times a second: told twice a second at most, its start and
                # end always)
                now = time.time()
                if 0 < fraction < 1 and now - told[0] < PROGRESS_EVERY:
                    return
                told[0] = now
                job.emit("progress", stage="rip", k=i + 1, n=len(plan), fraction=round(fraction, 3), file=name,
                         seconds_left=eta.left(i, fraction), done=round(eta.done(i, fraction), 4))
            work = os.path.join(out, ".ripping_%s_%d" % ((rep.get("content_hash") or "")[:8], item["mk"]))
            shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work)
            # (its start told once its folder's made: a sleeping drive's 27 s waking for it isn't MakeMKV's opening,
            # which each later title waits for - Spider-Man's DVD into G:; test_a_titles_wait_is_makemkvs_not_its_folders)
            progress(0.0)
            ok = mkv.title(source, number, work, expected, progress=progress)
            if mkv.numbers_changed and numbers is None and not job.stop.is_set():
                # numbered differently from the reading the plan used (MakeMKV's minimum title length changed, or
                # this is a backup of the disc read): read again, once, and the same titles asked for by their new
                # numbers. The kept reading stays as it was: packets use it. A second difference stops the title.
                di.logger.warning(i18n.log("MakeMKV numbers this disc's titles differently from its saved reading: reading it again"))
                job.emit("notice", what="renumbered")
                fresh = mkv.read_titles(source)
                expected = makemkv.makemkv_added(fresh)
                again = plan_rip(rep, makemkv.named_titles(fresh, own), extras, selected, **lang)
                numbers = {p["title_id"]: p["mk"] for p in again}
                number = numbers.get(item["title_id"])
                if number is None:
                    di.logger.warning(i18n.log("MakeMKV doesn't list {title_id} now: not ripped", title_id=item["title_id"]))
                else:
                    shutil.rmtree(work, ignore_errors=True)
                    os.makedirs(work)
                    progress(0.0)
                    ok = mkv.title(source, number, work, expected, progress=progress)
            # (its folder gone: a failure like any other - test_a_rip_whose_work_folder_went_says_makemkv_failed_and_goes_on)
            files = [f for f in os.listdir(work) if f.lower().endswith(".mkv")] if os.path.isdir(work) else []
            if ok and files and not job.stop.is_set():
                dest = rip_path(os.path.join(out, *item["dest"].split("/")), item, rep)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(os.path.join(work, max(files, key=lambda f: os.path.getsize(os.path.join(work, f)))), dest)
                answer["files"].append(dest)
                di.logger.info("  " + i18n.log("ripped {dest}", dest=dest))
                job.emit("found", what="file", path=dest, title_id=item["title_id"])
            elif not job.stop.is_set():
                gone = disc_gone(drive)
                why = ("numbered differently from the reading" if mkv.numbers_changed else "no file written" if ok
                       else "MakeMKV reported a failure, exit code %s" % getattr(mkv, "exit_code", "?"))
                # (a disc taken out isn't a problem to report: the log has it, errors.log doesn't)
                (di.logger.info if gone else di.logger.warning)(
                    i18n.log("MakeMKV title {number} did not rip (the disc was removed)", number=number) if gone else
                    i18n.log("MakeMKV title {number} did not rip ({why})", number=number, why=why))
                if mkv.problem and not gone:
                    answer["problem"] = {"kind": "makemkv", "message": mkv.problem}
                if gone:                   # (taken out mid-rip: the rest would only fail too)
                    shutil.rmtree(work, ignore_errors=True)
                    di.logger.info(i18n.log("the disc was removed: rip aborted"))
                    answer["removed"] = True
                    return answer
                answer["failed"].append({"title_id": item["title_id"], "why": why})
            shutil.rmtree(work, ignore_errors=True)
        answer["cancelled"] = job.stop.is_set()
        di.logger.info((i18n.log("rip finished: {ripped} of {total} titles (cancelled)", ripped=len(answer["files"]),
                                 total=answer["planned"]) if answer["cancelled"] else
                        i18n.log("rip finished: {ripped} of {total} titles", ripped=len(answer["files"]),
                                 total=answer["planned"])))
        learn(library, drive_at, profile, eta.measured())
        return answer
    finally:
        if undo:
            try:
                undo()
            except OSError as exc:
                di.logger.warning(i18n.log("couldn't clean up after the sting: {error}", error=exc))
