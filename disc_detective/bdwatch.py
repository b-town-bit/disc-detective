"""A Blu-ray title played to see what it is (Edit titles' play link): in ffplay by playlist (watch_playlist) or
clip (watch_clip, ClipWatch), else VLC (watch_vlc), with the audio a player would pick (audio_stream); a playlist's
clips as straight pieces of their files (straight_pieces); an encrypted clip read through the user's own libmmbd
(mmbd_library, Aacs) where installed -- nothing fetched, nothing shipped."""
import os
import re
import struct

from . import tools
from .bdmodel import PIECE_BUMPER


# ---- a title played to see what it is (Edit titles' play link): ffmpeg's ffplay, the playlist by
# its own number (no VLC: no title list to look up, no minute-long floor), MakeMKV's libmmbd
# decrypting (libbluray in ffmpeg finds it on the search path) ----

FFPLAY_GLOBS = (r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\*FFmpeg*\*\bin\ffplay.exe",
                r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffplay.exe",
                r"C:\ffmpeg\bin\ffplay.exe", r"%ProgramFiles%\ffmpeg\bin\ffplay.exe",
                r"%USERPROFILE%\scoop\apps\ffmpeg\current\bin\ffplay.exe",
                r"C:\ProgramData\chocolatey\bin\ffplay.exe")


def find_ffplay(setting=None):
    """ffmpeg's player, ffplay: the setting (the file, or its folder), the search path, or where
    ffmpeg installs (WinGet, scoop, chocolatey, C:\\ffmpeg); None without it."""
    import glob
    if setting:
        p = os.path.join(setting, "ffplay.exe") if os.path.isdir(setting) else setting
        if os.path.isfile(p):
            return p
    p = tools.which("ffplay")
    if p:
        return p
    for g in FFPLAY_GLOBS:
        hits = sorted(glob.glob(os.path.expandvars(g)))
        if hits:
            return hits[-1]
    return None


def decryption_dirs():
    """The folders holding MakeMKV's libmmbd (its AACS / BD+ in libbluray's place): MakeMKV's own,
    and VLC's, where it's often copied."""
    from . import core, menus
    dirs = []
    exe = core.find_makemkvcon()
    for d in ([os.path.dirname(exe)] if exe else []) + [r"C:\Program Files (x86)\MakeMKV", r"C:\Program Files\MakeMKV",
                                                         menus.find_vlc(None) or ""]:
        if d and d not in dirs and any(os.path.isfile(os.path.join(d, n)) for n in ("libmmbd.dll", "libmmbd64.dll")):
            dirs.append(d)
    return dirs


WATCH_MIN_HEIGHT = 720      # a standard-definition title's window at least this tall (480 lines: too small)


def watch_size(video):
    """The window to watch a title in (video: the scan's video_info): an SD one, 480 or 576 lines,
    at WATCH_MIN_HEIGHT and its own shape (960 x 720 for 4:3, 1280 x 720 for 16:9); None for an HD
    one (its own size) or one whose picture isn't known."""
    v = video or {}
    if not v.get("height") or v["height"] >= WATCH_MIN_HEIGHT:
        return None
    wide = v.get("aspect") == "16:9"
    return (round(WATCH_MIN_HEIGHT * (16 / 9 if wide else 4 / 3)), WATCH_MIN_HEIGHT)


def watch_vlc(folder, source, title, audio=None):
    """Plays a title of a Blu-ray in VLC's own window, by VLC's number for it, as a stakeout saw it.
    One window at a time, as menus.watch_title's (audio: the language to hear it in, its too). False if
    there's no VLC player to open."""
    import subprocess
    from . import menus
    exe = menus.vlc_player(folder) if folder else None
    if not exe:
        return False
    menus.stop_watching()
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(decryption_dirs() + [env.get("PATH", "")])
    root = source.replace("\\", "/").rstrip("/")
    menus._watching = subprocess.Popen([exe] + menus.vlc_audio(audio) + ["bluray:///%s/#%d" % (root, title)], env=env,
                                       close_fds=True)
    return True


# A Blu-ray's main video is stream 0x1011, by the format's rules; ffplay's own pick can be the picture-in-picture one
# (0x1B00): WALL-E's BURN-E clip carries its storyboards there, and its preview showed only them (2026-12-03).
MAIN_VIDEO = "i:0x1011"


def audio_stream(audio, tracks=None):
    """ffplay's -ast for the audio stream with this PID (audio): "i:0x1101". A TrueHD track's own AC3 core instead
    (ffmpeg reads the PID as two streams, the TrueHD and its core, and plays the TrueHD at less than half speed, its
    sound adrift: Finding Nemo's 7.1, 2026-12-07; the core keeps up), picked by its place among the audio streams
    ("a:1"): ffmpeg lists them by PID, each TrueHD followed by its core. tracks: the title's audio (core's "audio":
    codec and pid each), in any order. None without a PID."""
    if not audio:
        return None
    tracks = sorted((a for a in tracks or [] if a.get("pid")), key=lambda a: a["pid"])
    track = next((a for a in tracks if a["pid"] == audio), None)
    if not track or track.get("codec") != "TrueHD":
        return "i:0x%X" % audio
    before = sum(1 + (a.get("codec") == "TrueHD") for a in tracks if a["pid"] < audio)
    return "a:%d" % (before + 1)


def watch_playlist(source, playlist, ffplay, title=None, video=None, audio=None, forced=None, tracks=None, on_fail=None):
    """Plays one playlist of a Blu-ray (a drive or a folder) in ffplay's window of its own, to see
    what it is: by its number ("00745.mpls": 745), its menus left alone, its subtitles off (the
    first, ffplay's pick: German, on Muppets from Space), an SD picture big enough to see
    (watch_size). One window at a time (menus.watch_title's: the one before closed first, and
    before the drive is needed). audio: the PID of the audio stream to play (a dub's own: app.spoken_pid), else
    the title's first, as a player picks (tracks: its audio, core's; a TrueHD one's AC3 core: audio_stream), else
    ffplay's pick. forced: the PID of the subtitles in this computer's language (app.forced_pid), only their forced
    lines shown, as a player with subtitles off shows them (signs, a line in another language); else none.
    False without ffplay. A playlist starting partway into a clip (straight_pieces: Robin Hood's songs, deep in the
    film's clip; The Lion King's song selections, whose sound ffplay can't open through the bluray: input): its
    pieces read straight (watch_clip's, on_fail told if the disc can't be opened), its outcome ("opening",
    "playing", "library", "file"). Else True."""
    import subprocess
    from . import menus
    if not ffplay:
        return False
    # (its audio as a player picks it: the PID asked for, else the title's first -- in the part read straight too,
    # not ffplay's own pick, Robin Hood's songs in Spanish)
    audio = audio_stream(audio or next((a.get("pid") for a in tracks or []), None), tracks)
    pieces = straight_pieces(source, playlist)
    if pieces:
        return watch_clip(source, pieces[0][0], ffplay, title=title or playlist, video=video, on_fail=on_fail,
                          pieces=pieces, audio=audio, forced=forced)
    menus.stop_watching()
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(decryption_dirs() + [env.get("PATH", "")])
    num = int(re.match(r"\d+", os.path.basename(playlist)).group())
    root = source.rstrip("\\/") if re.fullmatch(r"[A-Za-z]:[\\/]?", source) else source
    flags = 0x08000000 if os.name == "nt" else 0           # (CREATE_NO_WINDOW: its picture, no console)
    size = watch_size(video)
    menus._watching = subprocess.Popen(
        [ffplay, "-hide_banner", "-loglevel", "error", "-window_title", title or playlist, "-vst", MAIN_VIDEO]
        + (["-sst", "i:0x%X" % forced, "-forced_subs_only", "1"] if forced else ["-sn"])
        + (["-ast", audio] if audio else [])
        + (["-x", str(size[0]), "-y", str(size[1])] if size else [])
        + ["-playlist", str(num), "-i", "bluray:" + root], env=env, creationflags=flags, close_fds=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


# ---- an episode only a Play All plays (Chuck Season 2's): its own clip, played whole ----
# ffmpeg's bluray: input can't seek into such a Play All (every clip in it starts its clock at the same time: -ss
# finds no frame past the first clip, -chapter is ignored), but each episode is a clip of its own: its file, read
# in aligned units, decrypted by the user's own MakeMKV (libmmbd's libaacs functions), piped into ffplay. A
# Blu-ray scan needs MakeMKV anyway: nothing fetched, nothing shipped (the user's, 2026-11-16).

UNIT = 6144                 # an aligned unit: 32 source packets, AACS decrypts one at a time


ENCRYPTED = 0xC0            # the first byte's copy permission bits: set, the unit is encrypted


MMBD_NAMES = {"nt": ("libmmbd64.dll", "libmmbd.dll"), "darwin": ("libmmbd.dylib",), "posix": ("libmmbd.so.0", "libmmbd.so")}


MMBD_DIRS = {"darwin": ("/Applications/MakeMKV.app/Contents/lib",), "posix": ("/usr/lib", "/usr/local/lib", "/usr/lib/x86_64-linux-gnu")}


# (macOS and Linux names and places as MakeMKV installs them: untested)


def mmbd_library(system=None):
    """MakeMKV's libmmbd, as installed with it: the file (the 64-bit one for a 64-bit Python), or None. Linux and
    macOS: its usual places, and beside makemkvcon wherever it is (its lib folder: MakeMKV.app/Contents/lib from
    Contents/MacOS, /usr/local/lib from /usr/local/bin). system: "nt", "darwin" or "posix" (this one's, if None)."""
    import sys
    from . import core
    system = system or ("nt" if os.name == "nt" else ("darwin" if sys.platform == "darwin" else "posix"))
    names = MMBD_NAMES[system]
    if system == "nt":
        names = names[:1] if sys.maxsize > 2 ** 32 else names[1:]
        dirs = decryption_dirs()
    else:
        exe = core.find_makemkvcon()
        here = os.path.dirname(exe) if exe else None
        dirs = list(MMBD_DIRS[system]) + ([here, os.path.join(os.path.dirname(here), "lib")] if here else [])
    for d in dirs:
        for n in names:
            if os.path.isfile(os.path.join(d, n)):
                return os.path.join(d, n)
    return None


def clip_path(source, clip):
    """A clip's file on a Blu-ray (a drive or a folder): "00016.m2ts" (or "00016") -> BDMV/STREAM/00016.m2ts."""
    from . import core
    bdmv = core.find_child(source, "BDMV") or os.path.join(source, "BDMV")
    stream = core.find_child(bdmv, "STREAM") or os.path.join(bdmv, "STREAM")
    return os.path.join(stream, os.path.splitext(os.path.basename(clip))[0] + ".m2ts")


def clip_encrypted(path, units=16):
    """True if a clip's first aligned units are encrypted (a disc's), False if not (a decrypted backup's)."""
    with open(path, "rb") as fh:
        for _ in range(units):
            u = fh.read(UNIT)
            if len(u) < UNIT:
                break
            if u[0] & ENCRYPTED:
                return True
    return False


class Aacs:
    """libaacs's functions in MakeMKV's libmmbd, through ctypes: a disc opened, its units decrypted in place."""

    def __init__(self, library, root):
        """Open a disc with the user's own MakeMKV library (libmmbd, AACS calls) to decrypt its clips for a
        preview. Raises OSError when the library can't open it. Ships no keys or library of its own."""
        import ctypes
        if os.name == "nt":
            os.add_dll_directory(os.path.dirname(library))
        self._c = ctypes
        lib = self._lib = ctypes.CDLL(library)
        lib.aacs_open2.restype = ctypes.c_void_p
        lib.aacs_open2.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]
        lib.aacs_decrypt_unit.restype = ctypes.c_int
        lib.aacs_decrypt_unit.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lib.aacs_close.argtypes = [ctypes.c_void_p]
        err = ctypes.c_int(0)
        self._h = lib.aacs_open2(os.fsencode(root), None, ctypes.byref(err))
        if not self._h:
            raise OSError("MakeMKV's library couldn't open the disc (error %d)" % err.value)
        self._buf = ctypes.create_string_buffer(UNIT)

    def decrypt(self, unit):
        """An aligned unit (UNIT bytes) of a clip, decrypted. Raises OSError when the library can't."""
        self._c.memmove(self._buf, unit, UNIT)
        if self._lib.aacs_decrypt_unit(self._h, self._buf) != 1:
            raise OSError("MakeMKV's library couldn't decrypt the clip")
        return self._buf.raw

    def close(self):
        """Let go of the disc; safe to call twice."""
        h, self._h = self._h, None
        if h:
            self._lib.aacs_close(h)


class ClipWatch:
    """A clip played whole in ffplay's window, decrypted as it's read (Aacs), from a thread: opening the disc first
    (MakeMKV's library takes 12-17 s), ffplay's window after. Stands in for its Popen in menus._watching: poll()
    None while playing or opening, kill() stops it all and closes the disc. failed: why it stopped short, if it did
    (on_fail told, from its thread). part: (from, to), the bytes of it to play, else all of it; pieces: [(path,
    (from, to))], several clips' parts read one after another in their place (straight_pieces'); library None: a
    decrypted folder's clip, nothing to open."""

    def __init__(self, command, path, root, library, on_fail=None, opener=Aacs, popen=None, part=None, pieces=None):
        """A player (command) fed a clip's pieces through its stdin from a thread, decrypting with library when
        given; nothing runs until start(). pieces: [(clip path, (start, stop) bytes)], else path's part."""
        import subprocess
        import threading
        self.command, self.root, self.library = command, root, library
        self.pieces = list(pieces) if pieces else [(path, part or (0, None))]
        self.on_fail, self.opener = on_fail, opener
        self.popen = popen or subprocess.Popen
        self.proc, self.failed, self._stop = None, None, threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        """Start feeding the player; returns self."""
        self._thread.start()
        return self

    def _run(self):
        """The feeding thread: open the library, start the player, feed each piece until done or stopped; a
        failure (unless
        stopped) kept in failed and handed to on_fail."""
        import subprocess
        aacs = None
        try:
            aacs = self.opener(self.library, self.root) if self.library else None
            if self._stop.is_set():
                return
            flags = 0x08000000 if os.name == "nt" else 0       # (CREATE_NO_WINDOW: its picture, no console)
            self.proc = self.popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
            for path, (start, stop) in self.pieces:
                if not self._feed(path, start, stop, aacs):
                    break
            try:
                self.proc.stdin.close()
            except OSError:
                pass
        except OSError as exc:
            if not self._stop.is_set():
                self.failed = str(exc)
                if self.on_fail:
                    self.on_fail(self.failed)
        finally:
            if aacs is not None:
                aacs.close()

    def _feed(self, path, start, stop, aacs):
        """One clip's units from start to stop (None: its end) into the player, decrypted as they come. False once
        the player's gone, it's stopped or a unit can't be read: nothing more to feed."""
        with open(path, "rb") as fh:
            fh.seek(start)
            at = start
            while stop is None or at < stop:
                if self._stop.is_set() or self.proc.poll() is not None:
                    return False
                unit = fh.read(UNIT)
                at += len(unit)
                if len(unit) < UNIT:
                    return True             # (the clip's end)
                if unit[0] & ENCRYPTED:
                    if aacs is None:
                        return False
                    unit = aacs.decrypt(unit)
                try:
                    self.proc.stdin.write(unit)
                except OSError:             # (its window closed)
                    return False
        return True

    def poll(self):
        """None while feeding or playing, else the player's exit code (0 when it never started)."""
        if self._thread.is_alive():
            return None
        return self.proc.poll() if self.proc is not None else 0

    def kill(self):
        """Stop feeding, end the player if still running, and wait up to 5 s for the thread."""
        self._stop.set()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        self._thread.join(timeout=5)


def watch_clip(source, clip, ffplay, title=None, video=None, on_fail=None, pieces=None, audio=None, forced=None):
    """Plays one clip of a Blu-ray (a drive or a folder) whole in ffplay's window: an episode only a Play All plays
    ("00016.m2ts"); or a playlist's pieces read straight, one after another (pieces: [(clip, (from, to) bytes)],
    straight_pieces'), clip its first -- a playlist starting partway into a clip; audio, forced: its audio stream
    (ffplay's -ast: audio_stream's) and forced subtitles' PID, as watch_playlist picks them. A decrypted folder's file as it is (its window can seek); a disc's decrypted as it's read by
    the user's MakeMKV (ClipWatch: no seeking, the window after the disc's opened). One window at a time
    (menus._watching). "playing" (its window open), "opening" (the disc being opened, its window after: on_fail
    told if it can't be); else why not: "ffplay", "file" (no such clip), "library" (no MakeMKV)."""
    import subprocess
    from . import menus
    if not ffplay:
        return "ffplay"
    path = clip_path(source, clip)
    reads = [(clip_path(source, c), part) for c, part in pieces] if pieces else None
    menus.stop_watching()
    try:
        locked = clip_encrypted(path)
    except OSError:
        return "file"
    size = watch_size(video)
    head = [ffplay, "-hide_banner", "-loglevel", "error", "-window_title", title or clip, "-vst", MAIN_VIDEO] + \
        (["-sst", "i:0x%X" % forced, "-forced_subs_only", "1"] if forced else ["-sn"]) + \
        (["-ast", audio] if audio else []) + \
        (["-x", str(size[0]), "-y", str(size[1])] if size else [])
    flags = 0x08000000 if os.name == "nt" else 0
    if not locked and reads:
        menus._watching = ClipWatch(head + ["-f", "mpegts", "-i", "pipe:0"], path, None, None, on_fail, pieces=reads).start()
        return "playing"
    if not locked:
        menus._watching = subprocess.Popen(head + ["-i", path], creationflags=flags, close_fds=True,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "playing"
    library = mmbd_library()
    if not library:
        return "library"
    root = source if source.endswith(("\\", "/")) else source + os.sep
    menus._watching = ClipWatch(head + ["-f", "mpegts", "-i", "pipe:0"], path, root, library, on_fail, pieces=reads).start()
    return "opening"


PART_START = 1.0         # s: a playlist whose first piece starts this far into its clip is read straight (straight_pieces)


def straight_pieces(source, playlist):
    """The pieces a playlist plays, to read straight, when its first piece (bumpers aside: PIECE_BUMPER) starts
    partway into its clip (PART_START on): [("00905.m2ts", (from, to) bytes)], in order, whole aligned units, each
    from the entry point at or before its start to the first after its end. ffmpeg's bluray: input does badly by
    such a playlist: Robin Hood's songs, an hour into the film's clip, read the clip up to it; The Lion King's song
    selections, 33 s into the film's first clip, had no sound (ffmpeg found no settings for their audio there, so
    ffplay played none; read straight, it does -- test_a_playlist_starting_partway_into_a_clip_is_read_straight).
    A playlist's later part ("00091.mpls(1)": core.mpls_parts) is always read straight: ffmpeg would play the
    playlist from its start. Else None: played as a playlist."""
    from . import core
    bdmv = core.find_child(source, "BDMV") or os.path.join(source, "BDMV")
    num = int(re.match(r"\d+", os.path.basename(playlist)).group())
    info = core.find_child(bdmv, "CLIPINF") or os.path.join(bdmv, "CLIPINF")
    points = {}

    def entry_points(clip):
        """A clip's entry points (its CLPI file's), each clip read once."""
        if clip not in points:
            points[clip] = core.clpi_entry_points(core.read_file(os.path.join(info, clip + ".clpi")))
        return points[clip]
    try:
        whole = core.parse_mpls(core.read_file(os.path.join(core.find_child(bdmv, "PLAYLIST") or
                                                            os.path.join(bdmv, "PLAYLIST"), "%05d.mpls" % num)))
        part = (core.playlist_of(os.path.basename(playlist)) or (None, 0))[1]
        items = core.mpls_part(whole, part)["items"] if part else whole["items"]
        main = [x for x in items if x[2] - x[1] > PIECE_BUMPER * 45000]
        first = entry_points(main[0][0]) if main else None
        if not first or not part and main[0][1] / 45000 - first[0][0] < PART_START:
            return None
        return [(clip + ".m2ts", clip_part(entry_points(clip), t_in, t_out)) for clip, t_in, t_out in (x[:3] for x in main)]
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        return None


def clip_part(points, t_in, t_out):
    """The bytes of a clip a piece plays (t_in, t_out: 45 kHz ticks), by its entry points ((seconds, byte offset)):
    from the one at or before its start to the first after its end (None: the clip's end), whole aligned units."""
    start = max([o for p, o in points if p <= t_in / 45000] or [points[0][1]])
    stop = min([o for p, o in points if p > t_out / 45000] or [None], key=lambda o: o if o is not None else float("inf"))
    start -= start % UNIT
    return start, None if stop is None else stop + (-stop) % UNIT
