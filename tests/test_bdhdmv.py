"""A Blu-ray's HDMV menus through the hdmv-menus library (bdhdmv), on a stand-in for the library: a disc of
a pop-up menu with a bar and a page of extras, as Order of the Phoenix's."""
import os
import re
import sys
import types

import pytest

from disc_detective import bdhdmv, menus

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


class Picture:
    def __init__(self, width, height, x=0, y=0, colour=(200, 190, 150, 255)):
        self.width, self.height, self.x, self.y, self.colour = width, height, x, y, colour

    def to_pil(self):
        return Image.new("RGBA", (self.width, self.height), self.colour)


# (a disc's root that's no drive's: a disc left in E: had its playlists read by _playlist_marks)
DISC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_disc_here") + os.sep

def button(bid, x, y):
    return {"id": bid, "x": x, "y": y, "commands": []}


BAR = {"id": 0, "groups": [{"default": 4, "buttons": [button(4, 0, 950), button(5, 600, 950), button(6, 1100, 950)]}]}
EXTRAS = {"id": 2, "groups": [{"default": 25, "buttons": [button(25, 735, 300)]}, {"default": 4, "buttons": [button(40, 0, 340)]},
                              {"default": 1, "buttons": [button(1, 700, 940)]}]}
SCENES = {"id": 3, "groups": [{"default": 7, "buttons": [button(7, 300, 700), button(8, 500, 700)]}]}
NAMES = {(0, 6): "SPECIAL FEATURES", (0, 4): "LANGUAGES", (0, 5): "SCENE SELECTIONS", (2, 25): "The Explosion of Decrees",
         (2, 40): "Play All", (2, 1): "", (3, 7): "1", (3, 8): "2"}
LINKS = [{"page": 0, "button": 6, "outcome": {"kind": "page", "page": 2, "button": 38}},
         {"page": 0, "button": 4, "outcome": {"kind": "page", "page": 1, "button": 76}},
         {"page": 0, "button": 5, "outcome": {"kind": "page", "page": 3, "button": 7}},
         {"page": 2, "button": 25, "outcome": {"kind": "play", "playlist": 83, "mark": None, "title": 25}},
         {"page": 2, "button": 40, "outcome": {"kind": "play", "playlist": 89, "mark": None, "title": 34}},
         {"page": 2, "button": 1, "outcome": {"kind": "ended"}},
         {"page": 3, "button": 7, "outcome": {"kind": "play", "playlist": 60, "mark": 0, "title": 1}},
         {"page": 3, "button": 8, "outcome": {"kind": "play", "playlist": 60, "mark": 1, "title": 1}}]
# each button's picture a width of its own: its name, known by it
WIDTHS = {k: 200 + 10 * i for i, k in enumerate(NAMES)}
TITLES = [{"id": "00060.mpls", "duration": 8294.0}, {"id": "00083.mpls", "duration": 117.4}, {"id": "00089.mpls", "duration": 3790.6}]


class Menu:
    composition = {"width": 1920, "height": 1080}
    pages = [BAR, EXTRAS, SCENES]

    def buttons(self, page):
        return [b for g in page["groups"] for b in g["buttons"]]

    def draw(self, page, selected=None, background=(0, 0, 0, 0)):
        return Picture(1920, 1080)

    def button_image(self, page, b, state="normal"):
        key = (page["id"], b["id"])
        return Picture(WIDTHS[key], 40, b["x"], b["y"]) if NAMES.get(key) else None


def read_name(img):
    """The stand-in's OCR: a button's name, by its picture's width."""
    return next(NAMES[k] for k, w in WIDTHS.items() if w == img.width)


def stream(clip, lang="eng"):
    return {"clip": clip, "pid": 0x1400, "lang": lang, "playlists": ["00060"]}


class Disc:
    """The library's stand-in: its crawl plan (Disc.crawl) of the menus in `shown`, each title's buttons
    ranked as the library does (one starting its title first, then as the menus and buttons come)."""
    read, plans = [], []
    shown = []                          # [(clip, its menu, its links, the way there)]
    unreadable = []                     # (the plan's menu streams that couldn't be decoded, hdmv-menus 0.1.5 on)

    def __init__(self, root, aacs=None):
        self.root, self.aacs = root, aacs

    def crawl(self, scope="titles"):
        Disc.plans.append(scope)
        out, ranked = [], {}
        for mi, (clip, menu, links, path) in enumerate(Disc.shown):
            out.append({"stream": stream(clip), "path": path, "reached": True, "links": links})
            for bi, x in enumerate(links):
                o = x["outcome"]
                if o["kind"] == "play":
                    place = {"clip": clip, "pid": 0x1400, "page": x["page"], "button": x["button"], "item": None, "mark": o["mark"]}
                    ranked.setdefault(o["playlist"], []).append(((bool(o["mark"]), mi, bi), place))
        titles = [{"playlist": t, "buttons": [p for _, p in sorted(v, key=lambda kv: kv[0])]} for t, v in sorted(ranked.items())]
        return dict({"scope": scope, "menus": out, "titles": titles}, **({"unreadable": Disc.unreadable} if Disc.unreadable else {}))

    def menu(self, clip, pid=0x1400):
        Disc.read.append(clip)
        return next(m for c, m, _, _ in Disc.shown if c == clip)

    traced = []                         # (what the first play does, event by event: Disc.trace)

    def trace(self):
        return list(Disc.traced)


@pytest.fixture
def library(monkeypatch):
    Disc.read, Disc.plans, Disc.traced, Disc.unreadable = [], [], [], []
    Disc.shown = [("00072", Menu(), LINKS, ["first play", "plays 00060"])]
    monkeypatch.setitem(sys.modules, "hdmv_menus", types.SimpleNamespace(Disc=Disc))
    monkeypatch.setattr(menus, "page_headings", lambda image, rects, size, names=(), lines=None: (None, False))
    # (no OCR of the stand-in pages: RapidOCR read each one whole, half a minute a test)
    monkeypatch.setattr(menus, "_page_lines", lambda *a, **k: [])
    monkeypatch.setattr(menus, "page_text", lambda *a, **k: "")
    return Disc


def counting(names):
    """A stand-in reader that counts the buttons it reads."""
    def read(img):
        names.append(read_name(img))
        return names[-1]
    return read


def test_only_an_encrypted_blu_ray_is_opened_with_the_decryption_library(tmp_path, monkeypatch):
    """A disc or an encrypted backup (its AACS folder): opened with your MakeMKV's library. MakeMKV's decrypted backup
    has no AACS folder, and that library refused it ("couldn't open the disc": Chuck S2 D2's, its menus and credits
    unread); opened without, it reads."""
    monkeypatch.setattr(bdhdmv, "aacs_library", lambda: "libmmbd64.dll")
    (tmp_path / "enc" / "AACS").mkdir(parents=True)
    (tmp_path / "dec" / "BDMV").mkdir(parents=True)
    assert bdhdmv.encrypted(str(tmp_path / "enc")) and bdhdmv.aacs_for(str(tmp_path / "enc")) == "libmmbd64.dll"
    assert not bdhdmv.encrypted(str(tmp_path / "dec")) and bdhdmv.aacs_for(str(tmp_path / "dec")) is None


def test_a_reads_steps_are_timed_in_the_log(library, tmp_path):
    """Where a slow scan's time went, the user's: the disc opened and unlocked, its menus worked out, its menus loaded
    -- each a line in the log with its seconds."""
    said = []
    bdhdmv.read(DISC, TITLES, str(tmp_path), log=said.append, aacs="libaacs.dll", read_words=counting([]))
    for start in ("hdmv-menus: the disc opened and unlocked in ", "hdmv-menus: its menus worked out in ",
                  "hdmv-menus: its menus loaded in "):
        line = next((m for m in said if m.startswith(start)), None)
        assert line is not None and re.search(r"\d+\.\d s", line), start


def test_a_discs_hdmv_menus_named_by_their_buttons_and_what_they_play(library, tmp_path):
    seen, told = [], []
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=counting(seen),
                      progress=lambda *a: told.append(a))
    assert library.plans == ["titles"]
    # how far along, as a DVD's crawl tells it: the titles sought settled, all by the end; then the search over
    counts = [t[1:] for t in told if t[0] == "titles"]
    assert counts and counts[-1][0] == counts[-1][1] and all(0 <= k <= n for k, n in counts)
    assert told.index(("finish",)) > max(i for i, t in enumerate(told) if t[0] == "titles")
    # (a quick crawl: each title's best button, then, the user's, every other button on a page read whose title no
    # button's read surely yet -- the second scene too, the film's only reading a scene number; and the buttons on the
    # way to those pages, the bar's, for the way there in the menus' words -- not Languages)
    assert sorted(seen) == ["1", "2", "Play All", "SCENE SELECTIONS", "SPECIAL FEATURES", "The Explosion of Decrees"]
    found = got["found"]
    assert found["feature"] == "00060.mpls"                     # (the film the scene buttons point into)
    assert [(e["title"], e["name"]) for e in found["extras"]] == [("00083.mpls", "The Explosion of Decrees")]
    assert found["play_alls"] == ["00089.mpls"] and not found.get("features")
    extras = next(p for p in got["pages"] if p["page"] == 2)
    assert extras["route"] == [{"page": 0, "program": 1, "button": 6}]    # (Special Features leads there)
    assert [b["n"] for b in extras["buttons"]] == [25, 40]                # (decoration left out)
    played = next(b for b in extras["buttons"] if b["n"] == 25)
    assert played["plays"] == {"title": "00083.mpls", "chapter": 1, "seconds": 117.4, "engine": True}
    assert played["rect"] == [276, 133, 276 + round(WIDTHS[(2, 25)] * 0.375), 151]   # (on the 720x480 page)
    scenes = next(p for p in got["pages"] if p["page"] == 3)
    assert [(b["plays"]["chapter"], b["text"]) for b in scenes["buttons"]] == [(1, "1"), (2, "2")]
    bar = next(p for p in got["pages"] if p["page"] == 0)       # (the bar: kept for the way to the pages it leads to)
    assert sorted(b["text"] for b in bar["buttons"]) == ["SCENE SELECTIONS", "SPECIAL FEATURES"]
    pics = menus.title_pictures(got, str(tmp_path))
    assert pics["00083.mpls"]["page_trail"] == ["SPECIAL FEATURES"]          # (the way there, as a DVD's says it)
    assert (tmp_path / "crawl.json").exists() and (tmp_path / extras["image"]).exists()


def test_a_full_crawl_reads_every_title_button_and_the_way_to_each_page(library, tmp_path):
    seen = []
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=counting(seen),
                      scope="language")
    assert library.plans == ["language"]
    # (2 on the bar leading to a page, 2 extras, the first scene: not Languages, its page not one of the
    # menu's, nor a film's scene further in, its words its scene's)
    assert sorted(seen) == ["1", "Play All", "SCENE SELECTIONS", "SPECIAL FEATURES", "The Explosion of Decrees"]
    assert [e["title"] for e in got["found"]["extras"]] == ["00083.mpls"]


def test_a_title_whose_button_reads_nothing_is_read_off_its_next(library, tmp_path):
    """The same extras page shown again (Order of the Phoenix's 00035): its button for a title the first's
    couldn't be read off is."""
    class Blank(Menu):
        def button_image(self, page, b, state="normal"):
            return Picture(999, 40, b["x"], b["y"]) if (page["id"], b["id"]) == (2, 25) else super().button_image(page, b, state)
    library.shown = [("00072", Blank(), LINKS, ["a"]), ("00035", Menu(), LINKS, ["a", "b"])]
    NAMES[(9, 9)], WIDTHS[(9, 9)] = "", 999
    seen = []
    try:
        got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=counting(seen))
    finally:
        del NAMES[(9, 9)], WIDTHS[(9, 9)]
    # (a Play All's words name nothing: its next button read too, as Chuck's first episode needed)
    assert seen.count("The Explosion of Decrees") == 1 and seen.count("") == 1 and seen.count("Play All") == 2
    assert [(e["title"], e["name"]) for e in got["found"]["extras"]] == [("00083.mpls", "The Explosion of Decrees")]


def test_a_menu_over_its_video_left_out(library, tmp_path):
    """Order of the Phoenix's editing game: its art in the video, the disc's files only its highlights:
    no words, and none for what it plays anywhere else."""
    class Game(Menu):
        pages = [{"id": 0, "groups": [{"default": 0, "buttons": [button(0, 500, 600)]}]}]

        def button_image(self, page, b, state="normal"):
            return Picture(999, 40, b["x"], b["y"])           # (a box of colour: no words)
    game = [{"page": 0, "button": 0, "outcome": {"kind": "play", "playlist": 119, "mark": None, "title": 9}}]
    library.shown.append(("00135", Game(), game, ["y"]))
    NAMES[(0, 0)], WIDTHS[(0, 0)] = "", 999
    try:
        got = bdhdmv.read(DISC, TITLES + [{"id": "00119.mpls", "duration": 10.0}], str(tmp_path), log=lambda m: None,
                          aacs="libaacs.dll", read_words=read_name)
    finally:
        del NAMES[(0, 0)], WIDTHS[(0, 0)]
    assert sorted({p["menu"] for p in got["pages"]}) == ["00072"]
    assert [e["title"] for e in got["found"]["extras"]] == ["00083.mpls"]


def test_reading_says_each_stage_and_counts_down_the_buttons(library, tmp_path):
    told = []
    bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=read_name,
                progress=lambda *a: told.append(a), scope="language")
    # (the stages a DVD's crawl tells too, menus.CRAWL_STAGES: the disc opened, the crawl begun, each page)
    assert told[:2] == [("setup",), ("start",)]
    reads = [t for t in told if t[0] == "page"]
    # (each page questioned, its buttons read: the bar, the extras, the scenes)
    assert [(k, n) for _, k, n in reads] == [(1, 3), (2, 3), (3, 3)]
    assert {t[0] for t in told} <= set(menus.CRAWL_STAGES)


def test_time_left_in_words():
    from disc_detective.app import time_left
    assert (time_left(None), time_left(20), time_left(170)) == ("", "under a minute left", "about 3 min left")


def test_a_buttons_name_is_what_its_highlight_recolours_else_its_tallest_lettering():
    heading = ("ADDITIONAL FOOTAGE", (0, 0, 300, 40), 0.9)
    name = ("Additional Scenes", (10, 50, 250, 75), 0.9)
    words = ("Take a thrilling look back through the previous movies", (10, 80, 290, 95), 0.9)
    lit = Image.new("L", (300, 100), 0)
    lit.paste(255, (10, 50, 250, 75))                         # (only the name changes when selected)
    assert bdhdmv.name_lines([heading, name, words], lit) == ["Additional Scenes"]
    assert bdhdmv.name_lines([heading, name, words]) == ["ADDITIONAL FOOTAGE"]   # (no highlight: its tallest)
    assert bdhdmv.name_lines([name, words]) == ["Additional Scenes"]


def test_no_library_no_reading(monkeypatch):
    monkeypatch.setitem(sys.modules, "hdmv_menus", None)
    assert not bdhdmv.available()
    assert bdhdmv.read(DISC, TITLES, ".", log=lambda m: None) is None


def test_a_film_less_than_half_the_features_length_or_a_play_all_is_no_film_of_its_own():
    """Order of the Phoenix: its Focus Points Play All (an hour) and a 44-minute documentary, each the one
    button on its page playing it, beside its 138-minute film: no double feature."""
    page = lambda n, buttons: {"domain": "bd", "page": n, "program": 1, "route": [], "heading": "", "buttons": buttons}
    play = lambda n, t, s, text: {"n": n, "rect": [0, 0, 1, 1], "text": text, "plays": {"title": t, "chapter": 1, "seconds": s}}
    out = {"pages": [page(0, [play(1, "00060.mpls", 8294, "Play Movie")] + [play(9 + i, "00060.mpls", 8294, "%d" % i) for i in range(3)]),
                     page(1, [play(2, "00030.mpls", 2635, "The Hidden Secrets of Harry Potter")]),
                     page(2, [play(3, "00089.mpls", 3790, "Play All")])]}
    found = menus.menu_titles(out)
    assert found["feature"] == "00060.mpls" and not found.get("features")
    assert [e["title"] for e in found["extras"]] == ["00030.mpls"] and found["play_alls"] == ["00089.mpls"]


def test_what_plays_before_the_first_menu_is_its_opening():
    """The first play's warnings and previews, before the playlist carrying the menu; nothing after a press."""
    title_for = lambda n: "%05d.mpls" % n if n in (35, 38, 39, 60) else None
    plan = [{"reached": True, "path": ["first play", "plays 00035", "plays 00038", "plays 00039", "plays 00060"]},
            {"reached": True, "path": ["first play", "plays 00035", "00072 page 2 button 35", "plays 00032"]}]
    assert bdhdmv._opening(plan, title_for) == ["00035.mpls", "00038.mpls", "00039.mpls"]
    assert bdhdmv._opening(plan[1:], title_for) == ["00035.mpls"]
    assert bdhdmv._opening([], title_for) == []


def test_a_buttons_name_read_off_its_page_first():
    """Its own lines of the page read whole (the middle of each in its box), sure enough: no reading of
    the button alone. Its page's other lines, a heading over it, aren't its."""
    pic = Picture(300, 60, x=100, y=200)
    page = [("Harry and Cho Under the Mistletoe", (110, 210, 380, 240), 0.97), ("Behind the Story", (100, 100, 300, 130), 0.99)]
    assert bdhdmv.button_words(pic, page=page) == ("Harry and Cho Under the Mistletoe", 0.97, [])


def test_a_buttons_name_lines_on_its_page_are_what_its_highlight_changes():
    """Order of the Phoenix: "Additional Footage" over "Additional Scenes", both in its button's box: only
    the name, which its highlight recolours, is the button's; the heading is the page's. No highlight to go
    by: its tallest lettering."""
    class Lit(Picture):
        def to_pil(self):
            img = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            img.paste((255, 255, 255, 255), (0, 50, 200, 80))         # (the name's line, lit)
            return img
    pic, selected = Picture(300, 100, x=100, y=200, colour=(0, 0, 0, 0)), Lit(300, 100, x=100, y=200)
    lines = [("ADDITIONAL FOOTAGE", (100, 200, 400, 245), 0.9), ("Additional Scenes", (100, 252, 300, 278), 0.97),
             ("Spend a day", (600, 600, 700, 620), 0.9)]
    assert bdhdmv.name_boxes(pic, selected, lines) == [(100, 252, 300, 278)]
    assert bdhdmv.name_boxes(pic, None, lines) == [(100, 200, 400, 245)]


def test_a_play_all_the_scan_knows_stays_one(library, tmp_path):
    """A Play All whose clips have buttons of their own (00083, by its own button): read with its page all the same
    (the user's: every button on a page read, then filtered), it stays a Play All -- the menus name its clips."""
    seen = []
    clips = {"00060.mpls": "00060", "00083.mpls": "00083", "00089.mpls": "00083,00084,00085"}
    titles = [dict(t, role="play-all" if t["id"] == "00089.mpls" else t.get("role"), clip_list=clips[t["id"]]) for t in TITLES]
    got = bdhdmv.read(DISC, titles, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=counting(seen))
    assert "Play All" in seen
    assert got["found"]["play_alls"] == ["00089.mpls"] and [e["title"] for e in got["found"]["extras"]] == ["00083.mpls"]


def test_a_marker_button_named_by_the_words_beside_it():
    """Chuck's episode pop-up: each button only a ">>" marker, shown when it's selected (no picture
    otherwise); its episode's name printed beside it. The page's lines read whole: each marker given the
    name the page's layout puts by it, the DVD's way (Spider-Man's lamps); the heading no one's."""
    class Markers(Menu):
        composition = {"width": 1920, "height": 1080}

        def button_image(self, page, b, state="normal"):
            return Picture(48, 36, b["x"], b["y"]) if state == "selected" else None
    page = {"id": 1, "groups": [{"default": 1, "buttons": [button(i, 200, 300 + 90 * i) for i in (1, 2, 3)]}]}
    lines = [("EPISODES", (200, 120, 600, 190), 0.99)] + \
            [("Chuck Versus the %s" % n, (270, 300 + 90 * i, 900, 336 + 90 * i), 0.97)
             for i, n in ((1, "Intersect"), (2, "Helicopter"), (3, "Tango"))]
    got = bdhdmv.beside_names(Markers(), page, lines)
    assert [got[i][0] for i in (1, 2, 3)] == ["Chuck Versus the Intersect", "Chuck Versus the Helicopter", "Chuck Versus the Tango"]
    assert bdhdmv._box(Markers(), page, button(1, 200, 390)) == [75, 173, 93, 189]


def test_a_marker_named_by_the_line_level_with_its_highlight():
    """Chuck S3 D1: the first episode's marker box as tall as its row and the page's heading over it; its
    name the line level with its ">>", not "EPISODES". The name's own button, which does nothing, owns no name."""
    class Lit(Picture):
        def to_pil(self):
            img = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            img.paste((255, 255, 255, 255), (60, 95, 120, 125))       # (">>", low in its box)
            return img

    class Row(Menu):
        composition = {"width": 1920, "height": 1080}

        def button_image(self, page, b, state="normal"):
            if b["id"] == 31:                                         # (the name's own, the heading in it too)
                return Picture(837, 131, 147, 554)
            return Lit(147, 131, 0, 554) if state == "selected" else Picture(147, 131, 0, 554, colour=(0, 0, 0, 0))
    page = {"id": 4, "groups": [{"default": 11, "buttons": [button(11, 0, 554), button(31, 147, 554)]}]}
    lines = [("EPISODES", (150, 564, 410, 617), 0.99), ("1) Chuck Versus the Pink Slip", (144, 639, 808, 679), 0.96)]
    assert bdhdmv.beside_names(Row(), page, lines, ids={11})[11][0] == "1) Chuck Versus the Pink Slip"


def test_a_page_is_named_the_dvds_way_off_its_drawing(library, tmp_path, monkeypatch):
    """With RapidOCR (no stand-in reader), a button's name is menus.name_button's, as a DVD's is: the page
    drawn whole and read once, the lines whose middle is in the button's box; and where it was read is
    what its picture outlines (on the 720x480 page)."""
    page_lines = [("The Explosion of Decrees", (745, 305, 925, 335), 0.99), ("Play All", (5, 345, 150, 375), 0.99),
                  ("SPECIAL FEATURES", (1105, 955, 1300, 985), 0.99)]
    monkeypatch.setattr(menus, "rapid_lines", lambda img, least=None, corners=None: page_lines if img.size == (1920, 1080) else [])
    monkeypatch.setattr(menus, "plate_words", lambda *a, **k: {})
    monkeypatch.setattr(menus, "button_text", lambda *a, **k: "")
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll")
    button = next(b for p in got["pages"] for b in p["buttons"] if b["n"] == 25)
    assert button["text"] == "The Explosion of Decrees"
    assert button["words"] == [round(745 * 720 / 1920), round(305 * 480 / 1080), round(925 * 720 / 1920), round(335 * 480 / 1080)]


def test_a_shows_play_all_order_is_what_its_buttons_play_in_a_row(library, tmp_path):
    """A show's disc: what each button's play goes on to (the library's "then") gives its episodes' order
    by its Play All, as a DVD's program does (core.play_titles_order): Chuck's PLAY ALL plays its first
    episode's own playlist and goes on to the next."""
    titles = [{"id": "00060.mpls", "duration": 8294.0}, {"id": "00083.mpls", "duration": 2600.0, "role": "episode"},
              {"id": "00089.mpls", "duration": 2610.0, "role": "episode"}]
    links = [dict(x) for x in LINKS]
    links[4] = dict(links[4], then=[83])                 # (the Play All: 00089, then 00083)
    library.shown = [("00072", Menu(), links, ["first play", "plays 00060"])]
    got = bdhdmv.read(DISC, titles, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=read_name, tv=True)
    assert got["tv"]["play_order"]["order"] == ["00089.mpls", "00083.mpls"]



def test_a_first_play_gone_on_to_java_is_a_bd_j_disc(library, tmp_path):
    """No HDMV menu reached, the first play going on to a Java title (Enchanted's: two intros, then title
    1, its JAR 00000; an HDMV menu stream of its own elsewhere): its menus are BD-J, menus.Unsupported,
    not a crawl's to try. Reaching nothing, nor Java: nothing (None), as before."""
    library.shown = []
    library.traced = [{"kind": "play", "playlist": 100}, {"kind": "play", "playlist": 28},
                      {"kind": "bdj", "title": 1, "jar": "00000"}]
    logged = []
    with pytest.raises(menus.Unsupported):
        bdhdmv.read(DISC, TITLES, str(tmp_path), log=logged.append, aacs="libaacs.dll", read_words=read_name)
    assert any("goes on to Java (title 1, JAR 00000)" in m for m in logged)
    library.traced = [{"kind": "play", "playlist": 100}, {"kind": "ended"}]
    assert bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=read_name) is None



def test_a_button_read_is_pictured_selected(library, tmp_path):
    """Each button read that plays a title gets a picture of its own: the page drawn with it selected, as a
    player shows it, a button hidden as the page opens among them (a group shows one at a time, its default
    first: Prisoner of Azkaban's RESUME MOVIE, 69, under the default 77); its title's picture is that one."""
    group = {"id": 2, "groups": [{"default": 77, "buttons": [button(77, 700, 940), button(69, 700, 940)]},
                                 {"default": 25, "buttons": [button(25, 735, 300)]}]}
    drawn = []

    class Grouped(Menu):
        pages = [group]

        def draw(self, page, selected=None, background=(0, 0, 0, 0)):
            drawn.append(selected)
            return Picture(1920, 1080)

        def button_image(self, page, b, state="normal"):
            if b["id"] in (69, 77):
                return Picture(400, 60, b["x"], b["y"])
            return Picture(WIDTHS[(2, 25)], 40, b["x"], b["y"])
    links = [{"page": 2, "button": 69, "outcome": {"kind": "play", "playlist": 60, "mark": None, "title": 1}},
             {"page": 2, "button": 77, "outcome": {"kind": "play", "playlist": 60, "mark": None, "title": 1}},
             {"page": 2, "button": 25, "outcome": {"kind": "play", "playlist": 83, "mark": None, "title": 25}}]
    library.shown = [("00095", Grouped(), links, ["first play", "plays 00060"])]
    reader = lambda img: "RESUME MOVIE" if img.width == 400 else "The Explosion of Decrees"
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=reader)
    b69 = next(b for p in got["pages"] for b in p["buttons"] if b["n"] == 69)
    assert b69["picture"] == "hdmv_00095_p2_b69.png" and (tmp_path / b69["picture"]).exists() and 69 in drawn
    b25 = next(b for p in got["pages"] for b in p["buttons"] if b["n"] == 25)
    assert b25["picture"] == "hdmv_00095_p2_b25.png" and 25 in drawn
    assert not any("picture" in b for p in got["pages"] for b in p["buttons"] if b["n"] == 77)    # (not read)
    pic = got["found"]["pictures"]["00060.mpls"]
    assert pic["image"].endswith("hdmv_00095_p2_b69.png") and pic["text"] == "RESUME MOVIE"


REAL_STILL = bdhdmv.video_still          # (conftest stands it in for every test: no real drive read for a still)


def test_a_menus_photo_is_of_the_video_that_shows_under_it():
    """A menu in its video's clip: that clip; one of its own (preloaded): the first clip of what plays while it
    shows, its way there's last play, as the scan lists it (Harry Potter 1's 00030 over 00027's 00026); else
    nothing to photograph it over."""
    own = {"stream": {"clip": "00098", "playlists": ["00080"]}, "path": ["first play"]}
    assert bdhdmv.menu_video(own, "multiplexed") == "00098"
    titles = [{"id": "00027.mpls", "clip_list": "00026"}]
    loose = {"stream": {"clip": "00030", "playlists": []}, "path": ["first play", "plays 00027"]}
    assert bdhdmv.menu_video(loose, "preloaded", titles) == "00026"
    assert bdhdmv.menu_video(loose, "preloaded", []) is None              # (not in the scan: none)
    assert bdhdmv.menu_video({"stream": {"clip": "x"}, "path": ["first play"]}, "preloaded", titles) is None


def test_each_kept_page_is_photographed_over_its_menus_video(library, tmp_path, monkeypatch):
    """Taking photos for evidence: once the names are read, one still of each menu's video (asked for once, of
    the disc as it's open), the page drawn over it, and each button read drawn selected over it, saved beside the
    pictures read (menus.photo_of); those stay the drawing over black, as they were read."""
    asked = []

    def still(disc, root, clip, log=print, refused=None):
        asked.append((root, clip))
        return Image.new("RGB", (1920, 1080), (180, 20, 20))

    class SeeThrough(Menu):                       # (a page with nothing drawn on it: all video)
        composition = {"width": 1920, "height": 1080, "stream_model": "multiplexed"}

        def draw(self, page, selected=None, background=(0, 0, 0, 0)):
            return Picture(1920, 1080, colour=tuple(background))
    monkeypatch.setattr(bdhdmv, "video_still", still)
    library.shown = [("00072", SeeThrough(), LINKS, ["first play", "plays 00060"])]
    told, said = [], []
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=said.append, aacs="libaacs.dll", read_words=read_name,
                      progress=lambda *a: told.append(a), scope="language")
    assert asked == [(DISC, "00072")] and ("photos",) in told
    # (the log: how many to take, then how many were, and how long it took)
    assert "hdmv-menus: capturing 1 still" in said
    assert any(re.fullmatch(r"hdmv-menus: captured 1 still in \d+\.\d s", m) for m in said)
    assert told.index(("photos",)) > max(i for i, t in enumerate(told) if t[0] == "page")      # (the names read first)
    for p in got["pages"]:
        shot = tmp_path / os.path.basename(menus.photo_of(p["image"]))
        with Image.open(shot) as im, Image.open(tmp_path / p["image"]) as read:
            assert im.size == bdhdmv.SIZE and im.getpixel((5, 5)) == (180, 20, 20)
            assert read.getpixel((5, 5)) == (0, 0, 0)                   # (the one read: over black)
    lit = [b["picture"] for p in got["pages"] for b in p["buttons"] if b.get("picture")]
    assert lit and all((tmp_path / os.path.basename(menus.photo_of(x))).exists() for x in lit)


def test_no_still_no_photo(library, tmp_path):
    """Nothing to decode (a library too old for read_clip, an encrypted disc): the pages as they were, no photos."""
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=read_name)
    assert got["pages"] and not [f for f in os.listdir(tmp_path) if f.endswith("-photo.png")]


def clip_video(path, fps=10, dark=30, light=20):
    """A short video file, for the stand-in disc's clip: `dark` frames of black, then `light` of a colour."""
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (64, 36))
    for i in range(dark + light):
        out.write(np.zeros((36, 64, 3), np.uint8) if i < dark else np.full((36, 64, 3), (160, 120, 90), np.uint8))
    out.release()
    return path.read_bytes()


def test_a_still_is_a_frame_past_a_fade_from_black_off_the_open_disc(tmp_path):
    """The clip's first bytes from the disc as it's open (read_clip: no second unlocking), a frame PHOTO_AT
    seconds in decoded by OpenCV, a later one if that's black; the temporary file gone after."""
    data = clip_video(tmp_path / "v.avi")
    asked = []

    class Open:
        def read_clip(self, clip, offset, length):
            asked.append((clip, offset, length))
            return data
    import tempfile
    before = set(os.listdir(tempfile.gettempdir()))
    im = REAL_STILL(Open(), DISC, "00098", log=lambda m: None)
    assert asked == [("00098", 0, bdhdmv.PHOTO_BYTES)]
    r, g, b = im.getpixel((10, 10))
    assert abs(r - 90) < 25 and abs(b - 160) < 25                        # (OpenCV's BGR, made RGB)
    assert not [f for f in set(os.listdir(tempfile.gettempdir())) - before if f.startswith("dd_still_")]


def test_without_read_clip_an_encrypted_clip_gives_no_still(tmp_path):
    """An older library: the clip's own file, for an unencrypted copy only; an encrypted one (its first unit's
    copy bits set) isn't read further."""
    stream = tmp_path / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    (stream / "00098.m2ts").write_bytes(bytes([0xC0, 0, 0, 0, 0x47]) + bytes(6139))
    assert REAL_STILL(object(), str(tmp_path), "00098", log=lambda m: None) is None
    (stream / "00099.m2ts").write_bytes(clip_video(tmp_path / "v.avi"))
    assert REAL_STILL(object(), str(tmp_path), "00099", log=lambda m: None) is not None


def test_a_playlist_that_brings_up_a_menu_is_a_menu_page_and_names_the_pages_after_it(library, tmp_path, monkeypatch):
    """Harry Potter 1's yearbook: "Yearbook Character Clips" plays 00090, whose clip is the yearbook's first page,
    a menu always on screen; its arrow plays 00080, the next page's. Short, one chapter, their clips menus of
    their own: menu pages, not extras, their buttons leading there as a Next does; the clips on the pages (63 s,
    no menu in their clips) the extras. Each page reached from the one before (its route carried on across
    menus), so a page's name is the button that leads there, past the arrow."""
    yb_names = {("00031", 2, 1): "Play Movie", ("00031", 2, 6): "Yearbook Character Clips", ("00118", 0, 1): "Harry Potter",
                ("00098", 0, 1): "Ron Weasley"}
    widths = {k: 300 + 10 * i for i, k in enumerate(yb_names)}

    class Paged(Menu):
        def __init__(self, clip, page, buttons):
            self.clip, self.pages = clip, [{"id": page, "groups": [{"default": buttons[0][0],
                                                                   "buttons": [button(b, x, y) for b, x, y in buttons]}]}]
            self.composition = {"width": 1920, "height": 1080, "ui_model": "always-on", "stream_model": "multiplexed"}

        def button_image(self, page, b, state="normal"):
            key = (self.clip, page["id"], b["id"])
            return Picture(widths[key], 40, b["x"], b["y"]) if key in yb_names else None
    main = Paged("00031", 2, [(1, 100, 100), (6, 100, 300)])
    first = Paged("00118", 0, [(1, 300, 300), (5, 200, 900)])
    second = Paged("00098", 0, [(1, 300, 300)])
    play = lambda page, b, pl: {"page": page, "button": b, "outcome": {"kind": "play", "playlist": pl, "mark": None, "title": 2}}
    # (00108: a Back button laid over the 63 s clip 00083 while it plays, in a clip of its own: not a menu page)
    overlay = Paged("00108", 0, [(1, 100, 900)])
    own = {"00031": ["00000"], "00118": ["00090"], "00098": ["00080"], "00108": ["00083"]}
    monkeypatch.setattr(sys.modules[__name__], "stream",
                        lambda clip, lang="eng": {"clip": clip, "pid": 0x1400, "lang": lang, "playlists": own[clip]})
    library.shown = [("00031", main, [play(2, 1, 0), play(2, 6, 90)], ["first play"]),
                     ("00118", first, [play(0, 1, 83), play(0, 5, 80)], ["first play", "00031 page 2 button 6", "plays 00090"]),
                     ("00098", second, [play(0, 1, 85)], ["first play", "00031 page 2 button 6", "plays 00090",
                                                         "00118 page 0 button 5", "plays 00080"]),
                     ("00108", overlay, [], ["first play", "00031 page 2 button 6", "plays 00090",
                                             "00118 page 0 button 1", "plays 00083"])]
    titles = [{"id": "00000.mpls", "duration": 9000.0, "chapters": 30, "clip_list": "00001"},
              {"id": "00090.mpls", "duration": 32.0, "chapters": 1, "clip_list": "00118"},
              {"id": "00080.mpls", "duration": 34.0, "chapters": 1, "clip_list": "00098"},
              {"id": "00083.mpls", "duration": 63.3, "chapters": 1, "clip_list": "00107"},
              {"id": "00085.mpls", "duration": 63.1, "chapters": 1, "clip_list": "00110"}]
    reader = lambda img: next(yb_names[k] for k, w in widths.items() if w == img.width)
    got = bdhdmv.read(DISC, titles, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=reader)
    buttons = {(p["menu"], b["n"]): b for p in got["pages"] for b in p["buttons"]}
    assert "plays" not in buttons[("00031", 6)] and buttons[("00031", 6)]["goes_to"]["page"] == 0
    assert buttons[("00031", 6)]["text"] == "Yearbook Character Clips"          # (read: it names what's after it)
    assert "plays" not in buttons[("00118", 5)] and buttons[("00118", 5)]["goes_to"]["program"] != buttons[("00031", 6)]["goes_to"]["program"]
    plays = {b["plays"]["title"] for b in buttons.values() if b.get("plays")}
    assert plays == {"00000.mpls", "00083.mpls", "00085.mpls"}          # (the film, and the clips: not the menu pages)
    extras = {e["title"] for e in got["found"]["extras"]}
    assert {"00083.mpls", "00085.mpls"} <= extras and not extras & {"00090.mpls", "00080.mpls"}
    second_page = next(p for p in got["pages"] if p["menu"] == "00098")
    assert [r["button"] for r in second_page["route"]] == [6, 5]
    pics = menus.title_pictures(got, str(tmp_path))
    assert pics["00083.mpls"]["page_from"] == "Yearbook Character Clips"
    assert pics["00085.mpls"]["page_from"] == "Yearbook Character Clips"          # (past the arrow)
    # the way there from the main menu, as a DVD's has it
    assert pics["00085.mpls"]["page_trail"][-1] == "Yearbook Character Clips"


def test_a_longer_title_ending_in_a_menu_is_still_a_title(library, tmp_path, monkeypatch):
    """A clip carrying a menu of its own, but long: a programme with a menu at its end, not a menu page; its
    button plays it (Order of the Phoenix's Play All, 00089, an hour)."""
    class Ending(Menu):
        composition = {"width": 1920, "height": 1080, "ui_model": "always-on", "stream_model": "multiplexed"}
    monkeypatch.setattr(sys.modules[__name__], "stream",
                        lambda clip, lang="eng": {"clip": clip, "pid": 0x1400, "lang": lang, "playlists": ["00089"]})
    library.shown = [("00072", Ending(), LINKS, ["first play", "plays 00060"])]
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=read_name,
                      scope="language")
    assert any((b.get("plays") or {}).get("title") == "00089.mpls" for p in got["pages"] for b in p["buttons"])


def test_a_loop_a_menu_sits_on_is_the_menu_however_long(library, tmp_path, monkeypatch):
    """Hoodwinked: the main menu (00005, always on) over 00004, its 39 s clip twenty times (13 min, one chapter):
    the scan's loop. The pop-ups' Main Menu buttons play 00004: back to the menu, no extra of its own. A loop
    a button plays with no menu on it (Finding Nemo's Aquarium, 5 hours) stays a title."""
    from disc_detective.core import Role

    class Main(Menu):
        composition = {"width": 1920, "height": 1080, "ui_model": "always-on", "stream_model": "multiplexed"}

    class PopUp(Menu):
        composition = {"width": 1920, "height": 1080, "ui_model": "pop-up", "stream_model": "multiplexed"}
    play = lambda page, b, pl, title: {"page": page, "button": b, "outcome": {"kind": "play", "playlist": pl, "mark": None, "title": title}}
    own = {"00005": ["00004"], "00001": ["00001"], "00072": ["00060"]}
    monkeypatch.setattr(sys.modules[__name__], "stream",
                        lambda clip, lang="eng": {"clip": clip, "pid": 0x1400, "lang": lang, "playlists": own[clip]})
    library.shown = [("00005", Main(), [play(2, 25, 1, 1), play(2, 40, 83, 2)], ["first play", "plays 00004"]),
                     ("00001", PopUp(), [play(2, 25, 4, 0)], ["first play", "plays 00004", "00005 page 2 button 25",
                                                              "plays 00001"])]
    titles = [{"id": "00001.mpls", "duration": 4800.0, "chapters": 24, "clip_list": "00001"},
              {"id": "00004.mpls", "duration": 788.8, "chapters": 1, "clip_list": "00004", "role": Role.LOOP},
              {"id": "00083.mpls", "duration": 1100.0, "chapters": 1, "clip_list": "00083", "role": Role.LOOP}]
    logged = []
    got = bdhdmv.read(DISC, titles, str(tmp_path), log=logged.append, aacs="libaacs.dll", read_words=read_name)
    plays = {b["plays"]["title"] for p in got["pages"] for b in p["buttons"] if b.get("plays")}
    assert "00004.mpls" not in plays and "00004.mpls" not in {e["title"] for e in got["found"]["extras"]}
    assert "00083.mpls" in plays                # (the button's own loop, no menu on it: a title)
    assert any("00004 (menu 00005)" in m for m in logged)


def test_a_long_loop_under_the_first_menu_is_not_what_plays_under_it(library, tmp_path, monkeypatch):
    """Serenity: its first play brings up a language menu over 00998, one clip looped 242 times (4 hours): the
    scan's loop. It went in under_menu as a pop-up's film would, and menu_titles made it the Feature. A film a
    menu shows over (Chamber of Secrets' 00023, no loop) still goes in."""
    from disc_detective.core import Role

    class Main(Menu):
        composition = {"width": 1920, "height": 1080, "ui_model": "always-on", "stream_model": "multiplexed"}
    play = lambda page, b, pl, title: {"page": page, "button": b, "outcome": {"kind": "play", "playlist": pl, "mark": None, "title": title}}
    own = {"00285": ["00998"], "00157": ["00023"]}
    monkeypatch.setattr(sys.modules[__name__], "stream",
                        lambda clip, lang="eng": {"clip": clip, "pid": 0x1400, "lang": lang, "playlists": own[clip]})
    library.shown = [("00285", Main(), [play(2, 25, 60, 5)], ["first play", "plays 00998"]),
                     ("00157", Main(), [play(2, 25, 60, 5)], ["first play", "plays 00023"])]
    titles = [{"id": "00998.mpls", "duration": 14292.0, "chapters": 1, "clip_list": "00002", "role": Role.LOOP},
              {"id": "00023.mpls", "duration": 9656.0, "chapters": 30, "clip_list": "00023"},
              {"id": "00060.mpls", "duration": 28.0, "chapters": 1, "clip_list": "00060"}]
    got = bdhdmv.read(DISC, titles, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=read_name)
    assert [u["title"] for u in got["under_menu"]] == ["00023.mpls"]


def test_an_hdmv_menu_that_only_leads_to_java_is_bdj(library, tmp_path):
    """Serenity: its first play brings up an HDMV language menu; each language button plays a clip in that
    language (25-35 s), then jumps to a Java title, the disc's real main menu. Read as the disc's menus, the
    clips became 16 extras named by language and one of them the feature. A menu where some button plays a
    title and stays in HDMV is read as before."""
    java = lambda page, b, pl, title: {"page": page, "button": b, "java": {"title": title, "jar": "%05d" % (title - 24)},
                                       "outcome": {"kind": "play", "playlist": pl, "mark": None, "title": 5}}
    library.shown = [("00285", Menu(), [java(0, 1, 60, 25), java(0, 2, 61, 26), {"page": 0, "button": 3, "outcome": {"kind": "ended"}}],
                      ["first play", "plays 00097", "plays 00998"])]
    logged = []
    with pytest.raises(menus.Unsupported):
        bdhdmv.read(DISC, TITLES, str(tmp_path), log=logged.append, aacs="libaacs.dll", read_words=read_name)
    assert any("Java (titles 25, 26)" in m for m in logged)
    library.shown = [("00285", Menu(), [java(0, 1, 60, 25)] + LINKS, ["first play", "plays 00060"])]
    assert bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=read_name)


def test_a_jump_into_the_playing_play_all_at_an_episodes_clip_plays_that_episode(monkeypatch):
    """Chuck Season 2's pop-up episode buttons: each jumps to a mark in the Play All playing under it (00001), at its
    episode clip's first chapter; the scan lists each clip as a title of its own ("00016.m2ts"). A jump into a clip
    (a scene's mark), or a clip the scan doesn't list, stays as it was."""
    items = ["00016", "00007", "00008"]
    marks = [(1, 0)] * 7 + [(1, 1)] * 7 + [(1, 2)] * 7
    monkeypatch.setattr(bdhdmv, "_playlist_marks", lambda root, pl: (items, marks) if pl == 1 else None)
    titles = [{"id": "00001.mpls", "clip_list": "00016,00007,00008"}, {"id": "00016.m2ts"}, {"id": "00007.m2ts"}]
    jumps = {(4, 13): {"kind": "link", "mark": 0}, (4, 14): {"kind": "link", "mark": 7},
             (4, 15): {"kind": "link", "mark": 14}, (4, 16): {"kind": "link", "mark": 3}}
    got = bdhdmv.own_titles(DISC, jumps, titles, playing=1)
    assert (got[(4, 13)]["kind"], got[(4, 13)]["clip_title"]) == ("play", "00016.m2ts")
    assert got[(4, 14)]["clip_title"] == "00007.m2ts" and got[(4, 14)]["from_mark"] == {"kind": "link", "mark": 7}
    assert got[(4, 15)] == {"kind": "link", "mark": 14}         # (00008: no title of its own)
    assert got[(4, 16)] == {"kind": "link", "mark": 3}          # (a scene inside the first episode)
    assert bdhdmv.own_titles(DISC, jumps, titles) == jumps     # (nothing known to be playing: as they were)


def test_a_pages_other_buttons_are_read_unless_their_title_has_been_already(library, tmp_path):
    """Every button that does something on a page read is read too, the user's -- but not one whose title another
    button has already named surely: a second button for the same extra."""
    class Twice(Menu):
        pages = [BAR, {"id": 2, "groups": [{"default": 25, "buttons": [button(25, 735, 300), button(26, 735, 360)]},
                                           {"default": 4, "buttons": [button(40, 0, 340)]}]}, SCENES]
    NAMES[(2, 26)] = "The Explosion of Decrees, again"
    WIDTHS[(2, 26)] = 900
    try:
        links = LINKS + [{"page": 2, "button": 26, "outcome": {"kind": "play", "playlist": 83, "mark": None, "title": 25}}]
        library.shown = [("00072", Twice(), links, ["first play", "plays 00060"])]
        seen = []
        bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=counting(seen))
        assert "The Explosion of Decrees" in seen and "The Explosion of Decrees, again" not in seen
    finally:
        del NAMES[(2, 26)], WIDTHS[(2, 26)]


def test_a_button_no_one_can_get_to_is_never_read_for_its_title(library, tmp_path):
    """Hitch's Featurettes page: the Special Features tab bar drawn behind it, its GAG REEL among it but never
    selected there, no arrow leading to it. The library ranks it first for its title; read, it would name the title
    and leave the real button on the Special Features page unread -- and the write-up leaves it out (worth), the
    name lost with it. Only the buttons a viewer can get to are read."""
    arrows = lambda bid, x, y: dict(button(bid, x, y), neighbours={"up": bid, "down": bid, "left": bid, "right": bid})
    tabs = {"id": 4, "groups": [{"default": 9, "buttons": [arrows(9, 300, 500), arrows(21, 735, 300)]}]}

    class Tabbed(Menu):
        pages = [BAR, EXTRAS, SCENES, tabs]
    NAMES.update({(4, 9): "Play All, its own", (4, 21): "The Explosion of Decrees, its tab"})
    WIDTHS.update({(4, 9): 910, (4, 21): 920})
    try:
        # (its page read first: the library's first for both its titles, the Play All its own button there)
        links = [{"page": 4, "button": 21, "outcome": {"kind": "play", "playlist": 83, "mark": None, "title": 25}},
                 {"page": 4, "button": 9, "outcome": {"kind": "play", "playlist": 89, "mark": None, "title": 34}}] + LINKS
        library.shown = [("00072", Tabbed(), links, ["first play", "plays 00060"])]
        seen = []
        got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=lambda m: None, aacs="libaacs.dll", read_words=counting(seen))
        assert "The Explosion of Decrees, its tab" not in seen
        assert [(e["title"], e["name"]) for e in got["found"]["extras"]] == [("00083.mpls", "The Explosion of Decrees")]
    finally:
        for k in ((4, 9), (4, 21)):
            del NAMES[k], WIDTHS[k]


def test_a_tab_bar_drawn_behind_a_page_is_its_buttons_not_its_headings(monkeypatch):
    """Hitch's Featurettes page: the Special Features page's tabs (FEATURETTES, TRAILERS) still drawn, buttons
    never selected there, at the places the Special Features page's buttons are. Their words are a button's
    readings, never one of its headings -- or two of them naming a type would make a page of several headings."""
    class Tabbed(Menu):
        def button_image(self, page, b, state="normal"):
            return Picture(150, 40, b["x"], b["y"])
    page = {"id": 8, "groups": [{"default": 0, "buttons": [button(0, 700, 500), button(1, 700, 600)]},
                                {"default": 20, "buttons": [button(20, 0, 300), button(22, 0, 400)]}]}
    kept = [{"n": 0, "rect": [262, 222, 318, 240], "text": "THE DATING EXPERTS"},
            {"n": 1, "rect": [262, 267, 318, 284], "text": "DANCE STEPS MADE EASY"}]
    named = []
    monkeypatch.setattr(menus, "page_words", lambda image, rects, size, names=(), lines=None: (named.append(list(names)) or "", None, False))
    elsewhere = [([0, 133, 56, 151], "FEATURETTES"), ([0, 178, 56, 196], "TRAILERS"), ([300, 400, 350, 420], "GAG REEL")]
    bdhdmv.page_headings(Tabbed(), page, kept, Image.new("RGB", (1920, 1080)), [], elsewhere)
    assert named[0] == ["THE DATING EXPERTS", "DANCE STEPS MADE EASY", "FEATURETTES", "TRAILERS"]


def test_a_menu_stream_the_disc_wouldnt_read_is_told_with_the_titles_whose_menu_it_is(library, tmp_path):
    """Hitch's film's pop-up, in a clip on a damaged stretch (a CRC error): in the crawl, with the film it's the menu
    of, by the playlists naming it, for a warning by that title. A clip that isn't there is no damage: left out."""
    from disc_detective import core
    bad = min(core.DISC_READ_ERRORS)
    library.unreadable = [{"clip": "00039", "pid": 0x1400, "playlists": ["00060"], "kind": "read", "error": "Data error", "os_error": bad},
                          {"clip": "00040", "pid": 0x1400, "playlists": ["00083"], "kind": "read", "error": "not found", "os_error": 2},
                          {"clip": "00041", "pid": 0x1400, "playlists": ["00089"], "kind": "format", "error": "junk", "os_error": None}]
    said = []
    got = bdhdmv.read(DISC, TITLES, str(tmp_path), log=said.append, aacs="libaacs.dll", read_words=counting([]))
    assert got["unreadable"] == [{"file": "00039.m2ts", "what": "menu", "error": "Data error", "titles": ["00060.mpls"]}]
    assert any("00039.m2ts" in m and "00060.mpls" in m for m in said)
    # a still the disc wouldn't give: the titles playing that clip
    assert bdhdmv.unreadable_clips([("00060", "Data error")], [{"id": "00060.mpls", "clip_list": "00059,00060"}, {"id": "00083.mpls", "clip_list": "00083"}]) == \
        [{"file": "00060.m2ts", "what": "video", "error": "Data error", "titles": ["00060.mpls"]}]


def test_the_disc_refusing_a_still_is_told_not_a_file_missing(tmp_path):
    from disc_detective import core
    code = min(core.DISC_READ_ERRORS)

    class Refusing:
        def __init__(self, error):
            self.error = error

        def read_clip(self, clip, offset, length):
            raise self.error
    pytest.importorskip("cv2")
    refused = []
    assert REAL_STILL(Refusing(OSError("Data error (cyclic redundancy check). (os error %d)" % code)), str(tmp_path),
                              "00039", log=lambda m: None, refused=refused) is None
    assert REAL_STILL(Refusing(OSError("The system cannot find the file specified. (os error 2)")), str(tmp_path),
                              "00040", log=lambda m: None, refused=refused) is None
    assert [c for c, _ in refused] == ["00039"]
