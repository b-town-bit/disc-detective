"""A TV Blu-ray's episode page read and pressed, on a pretend VLC that behaves as Chuck's menu does."""
import json
import os
import sys
import types

import fixtures
import pytest

from disc_detective import bdcrawl, bdmenus, bdsheets, bdwarner, core, menus, naming

W = [(72, 282), (376, 282), (72, 305), (376, 305), (72, 328), (376, 328)]
NAMES = ["Chuck Versus the Fat Lady", "Chuck Versus the Gravitron", "Chuck Versus the Sensei", "Chuck Versus the DeLorean",
         "Chuck Versus Santa Claus", "Chuck Versus the Third Dimension"]
CLIPS = ["00016", "00007", "00008", "00018", "00001", "00006"]
LENGTH = 2500.0
ITEMS = [(c, i * LENGTH, LENGTH) for i, c in enumerate(CLIPS)]
TITLES = [{"id": "00001.mpls", "clip_list": ",".join(CLIPS), "duration": 6 * LENGTH}] + \
         [{"id": "%s.m2ts" % c, "clip_list": c, "duration": LENGTH} for c in CLIPS]
BAR_LINES = [("LANGUAGES", (190, 405, 300, 430), 0.9), ("EPISODES", (345, 405, 445, 430), 0.9), ("SPECIAL", (495, 395, 580, 415), 0.9)]


# Order of the Phoenix's list: rows 13 pixels apart, and a button of two lines
PHOENIX = [("Play All", (85, 177, 136, 194)), ("Dementors at Little Whinging", (85, 190, 248, 207)),
           ("Grimmauld Place", (87, 206, 180, 220)), ("Harry Potter:", (492, 108, 582, 128)), ("The Magic of Editing", (494, 123, 625, 140))]
PHOENIX_LINES = [(t, b, 0.9) for t, b in PHOENIX]


# the special features page: a Play All, then two columns of scenes with a line under each
SCENES = [("Chuck Versus the Fat Lady Sc. 8-10", "Chuck with Jill, Sarah and Casey.", 72, 97, 64.564),
          ("Chuck Versus the Gravitron Sc. 25", "Awesome talks with Ellie.", 72, 174, 112.446),
          ("Chuck Versus Santa Claus Sc. 13", "Casey and Sarah running toward Buy More.", 376, 54, 11.345)]
SCENE_TITLES = [{"id": "00010.mpls", "clip_list": "00022", "duration": 64.564}, {"id": "00014.mpls", "clip_list": "00025", "duration": 112.446},
                {"id": "00017.mpls", "clip_list": "00027", "duration": 11.345}, {"id": "00040.mpls", "clip_list": "00022,00025,00027", "duration": 188.4}]


LOW_SCENE = [("Chuck Versus Santa Claus Sc. 24", "Extended Emmett scene after robbery.", 376, 100, 30.5)]
LOW_TITLES = [{"id": "00010.mpls", "clip_list": "00022", "duration": 64.564}, {"id": "00014.mpls", "clip_list": "00025", "duration": 112.446},
              {"id": "00017.mpls", "clip_list": "00027", "duration": 11.345}, {"id": "00018.mpls", "clip_list": "00028", "duration": 30.5},
              {"id": "00040.mpls", "clip_list": "00022,00025,00027,00028", "duration": 218.9}]



def line(text, x, y, width=260):
    return (text, (x, y, x + width, y + 21), 0.95)


def readings_of(pressed):
    """Episode and extra readings as menus.tv_titles gives them, for the namer's tests: each title's number and name,
    its length, an extra's own kind (what VLC's Blu-ray crawl handed on, till it was removed)."""
    out = []
    for p in pressed:
        number = "%d) " % p["number"] if p.get("number") is not None else ""
        out.append({"title": p["title"], "text": number + p["name"], "seconds": p["seconds"], "bonus": False, "kind": None,
                    "page": ["bd", 0, 0], "rect": [round(x) for x in p["box"]], "place": [p["order"]], "image": p.get("image"),
                    "switch": False, "only_kind": False, "only_cut": False, "commentaries": False})
        if p.get("extra"):
            out[-1].update(bonus=True, kind=p.get("kind"), own_name=True)
    return out

def tall(text, x, y, width=190):
    return (text, (x, y, x + width, y + 28), 0.95)


def dvd_page(monkeypatch, lines):
    from PIL import Image
    monkeypatch.setattr(menus, "_page_lines", lambda image, scale=1: lines)
    return Image.new("RGB", (720, 480), (20, 20, 60))


def test_a_dvds_heading_line_is_the_one_with_the_signs_outside_its_buttons(monkeypatch):
    lines = [tall("DELETED AND EXTENDED SCENES", 100, 40, 400), line("Pilot", 100, 120), line("Bonus scene", 100, 160), line("Main menu", 100, 300)]
    page = dvd_page(monkeypatch, lines)
    assert menus.page_heading_line(page, [(90, 110, 400, 150), (90, 150, 400, 190), (90, 290, 400, 330)]) == "DELETED AND EXTENDED SCENES"
    # the same line inside a button is that button's
    assert menus.page_heading_line(page, [(90, 30, 520, 80), (90, 110, 400, 150), (90, 150, 400, 190), (90, 290, 400, 330)]) is None


def test_a_dvds_page_with_no_reading_has_no_heading_line(monkeypatch):
    assert menus.page_heading_line(dvd_page(monkeypatch, None), []) is None


def test_a_pages_type_goes_by_its_heading_line_then_all_its_other_words():
    """Over the saved DVD pages: "eS iN Les" over a page whose heading line says deleted scenes; and
    "Theatrical Trailers", no taller than the rest, kept by its words."""
    assert menus.page_kind({"heading": "eS iN Les", "heading_line": "DELETED AND EXTENDED SCENES"}) == "DeletedScene"
    assert menus.page_kind({"heading": "Theatrical Trailers", "heading_line": None}) == "Trailer"
    assert menus.page_kind({"heading": "Theatrical Trailers"}) == "Trailer"          # (a crawl saved before)
    assert menus.page_kind({"heading": "Bonus Features", "heading_line": "Bonus Features"}) is None


PLAIN = [line("First Date", 84, 100), line("Morgan and Herd", 84, 130), line("Tyler arrives", 84, 240), line("The Long Goodbye", 400, 100)]


def test_the_buttons_spacing_says_where_one_name_stops_and_the_next_starts():
    """3 Ninjas: Knuckle Up's trailers: a tight list, buttons 37 apart, its first name three lines long."""
    row = lambda text, y, h=34: (text, (160, y, 460, y + h), 0.99)
    lines = [row("ROUGHNECKS:", 118), row("STARSHIP TROOPERS CHRONICLES-", 144), row("THE PLUTO CAMPAIGN", 173),
             row("BUDDY", 208), row("BEVERLY HILLS NINJA", 245), row("THE KARATE KID", 281), row("JUMANJI", 316)]
    rects = [[141, y, 161, y + 26] for y in (122, 210, 248, 282, 318)]
    assert menus._button_pitch(rects) == pytest.approx(37)
    assert [b[0] for b in menus._blocks(lines, menus._button_pitch(rects))] == [
        "ROUGHNECKS: STARSHIP TROOPERS CHRONICLES- THE PLUTO CAMPAIGN", "BUDDY", "BEVERLY HILLS NINJA", "THE KARATE KID", "JUMANJI"]
    assert len(menus._blocks(lines)) == 1                     # (no buttons to go by: as near as they are, one)
    # too few to say, or side by side: nothing to go by
    assert menus._button_pitch(rects[:2]) is None
    assert menus._button_pitch([[10 + 200 * i, 100, 30 + 200 * i, 120] for i in range(4)]) is None
    assert menus._button_pitch([[100, y, 400, y + 20] for y in (100, 140, 180)]) is None    # (wide buttons have their own words)
    # a name far off stays apart, the buttons wide apart or not
    assert len(menus._blocks([row("ONE", 100), row("TWO", 400)], 500)) == 2


def test_a_list_pairs_each_button_with_the_name_starting_by_it_however_long(monkeypatch):
    """Knuckle Up's Roughnecks: three lines, its middle far from its button, but it starts where the others do."""
    from PIL import Image
    row = lambda text, y, width=300: (text, (160, y, 160 + width, y + 34), 0.99)
    lines = [row("BONUS TRAILERS", 37, 258), row("ROUGHNECKS:", 118, 128), row("STARSHIP TROOPERS CHRONICLES-", 144, 330),
             row("THE PLUTO CAMPAIGN", 173, 220), row("BUDDY", 208, 63), row("BEVERLY HILLS NINJA", 245, 200),
             row("THE KARATE KID", 281, 146), row("JUMANJI", 316, 89)]
    monkeypatch.setattr(menus, "_page_lines", lambda image, scale=1: lines)
    rects = [[141, y, 161, y + 26] for y in (122, 210, 248, 282, 318)]
    names = menus._tiny_labels(Image.new("RGB", (720, 480)), rects)
    assert [names.get(tuple(r)) for r in rects] == ["ROUGHNECKS: STARSHIP TROOPERS CHRONICLES- THE PLUTO CAMPAIGN", "BUDDY",
                                                    "BEVERLY HILLS NINJA", "THE KARATE KID", "JUMANJI"]


def test_a_trailer_kept_among_the_menus_is_noted_as_not_rippable():
    """Knuckle Up's Jumanji: no title has it, so it's a line in the case notes, not a row in a list."""
    structure = {"vmgm": [{"pgc": 6, "buttons": [], "cells": [{"seconds": 171.3}, {"seconds": 1.3}]},
                          {"pgc": 2, "buttons": [], "cells": [{"seconds": 10.0}]},
                          {"pgc": 3, "buttons": [{"n": 1}], "cells": [{"seconds": 90.0}]}]}
    jump = lambda pgc: {"op": "menu", "domain": "vmgm", "pgc": pgc}
    jumanji = {"n": 1, "text": "JUMANJI", "cmd": jump(6)}
    page = {"buttons": [jumanji,
                        {"n": 2, "text": "A LOGO", "cmd": jump(2)},                       # (too short to be anything)
                        {"n": 3, "text": "ANOTHER MENU", "cmd": jump(3)},                 # (a menu: it has buttons)
                        {"n": 4, "text": "", "cmd": jump(6)},                             # (no words to go by)
                        {"n": 5, "text": "TRAILER", "cmd": jump(6), "plays": {"title": 2}},
                        {"n": 6, "text": "MAIN MENU", "cmd": jump(6)},                    # (only says where it goes)
                        {"n": 7, "text": "BUDDY", "cmd": {"op": "link_tail_page"}}]}
    found = menus.menu_only([page], structure)
    assert found == [(jumanji, pytest.approx(172.6))] and jumanji["menu_only"] == 173
    words = menus.crawl_text({"pages": [{"domain": 1, "page": 9, "program": 1, "image": "p.png", "buttons": [jumanji]}]})
    assert "plays from the disc's menu (2:53): not a title, not rippable" in words
    # nothing plays it, so nothing's found for it
    assert menus.menu_titles({"pages": [{"domain": 1, "page": 9, "program": 1, "route": [], "buttons": [jumanji]}]})["extras"] == []


def page_to_read_again(tmp_path, buttons):
    from PIL import Image
    Image.new("RGB", (720, 480)).save(tmp_path / "p.png")
    return [{"page": 9, "image": "p.png", "buttons": buttons}]


def button(n, text, title, rect=(100, 100, 300, 140)):
    return {"n": n, "text": text, "rect": list(rect), "plays": {"title": title, "chapter": 1}}


def lines_at(*found):
    """A page's lines, each in the first button's area."""
    return [(t, (120, 110, 280, 130), sure) for t, sure in found]


def test_a_button_with_no_sure_words_is_read_again(monkeypatch, tmp_path):
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: pytest.fail("the page's lines were enough"))
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(("BLOOPERS", 0.97)))
    b = button(1, "", 61)
    assert [c[3] for c in menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})] == ["BLOOPERS"]
    assert b["text"] == "BLOOPERS"


def test_the_search_goes_on_to_the_next_way_until_one_is_sure(monkeypatch, tmp_path):
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "_heading_boxes", lambda image, rect, others, frame_size: [])
    seen = []
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: seen.append(scale) or lines_at(("PART", 0.85)))
    monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: seen.append("grey") or lines_at(("TRAILER", 0.99)))
    b = button(1, "", 3)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    assert seen == [1, 2, "grey"] and b["text"] == "TRAILER"
    # none sure: the surest above the least; none above it, or a scrap: nothing
    monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: lines_at(("WEAK", 0.81)))
    b = button(1, "", 3)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    assert b["text"] == "PART"
    for found in (("JUNK", 0.65), ("w", 0.99)):
        monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(found))
        monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: lines_at(found))
        b = button(1, "", 3)
        assert not menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
        assert b["text"] == ""


def test_a_second_reading_never_loses_words_nor_beats_a_surer_one(monkeypatch, tmp_path):
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(("STUART LITTLE", 1.0)))
    monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: [])
    b = button(1, "STUART LITTLE 2", 13)
    assert not menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={"STUART LITTLE 2": 0.85})
    assert b["text"] == "STUART LITTLE 2"
    # the same length, surer: put right
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(("CLOSE SHAVE", 0.93)))
    b = button(1, "CLOSE HAVE", 3)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={"CLOSE HAVE": 0.85})
    assert b["text"] == "CLOSE SHAVE"


def test_a_headings_line_dipping_into_a_button_is_left_out_of_every_second_reading(monkeypatch, tmp_path):
    """Enchanted's "Fantasy / Comes To Life", over its Happy Working Song button."""
    heading = ("Comes To Life", (120, 102, 280, 118), 0.99)
    name = ("Happy Working Song", (120, 120, 280, 136), 0.98)
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "_heading_boxes", lambda image, rect, others, frame_size: [heading[1]])
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: [heading, name])
    b = button(1, "", 38)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    assert b["text"] == "Happy Working Song"
    # (the area alone, read at twice the size: its lines' places, back on the page)
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: [])
    crop = lambda q: tuple(2 * (v - o) for v, o in zip(q, (96, 96, 96, 96)))
    monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: [(heading[0], crop(heading[1]), 0.99), (name[0], crop(name[1]), 0.98)])
    b = button(1, "", 38)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    assert b["text"] == "Happy Working Song"


def slanted_lines(point, rows):
    """Lines whose slants run to point (x, y): each 100 px wide, centred at (cx, cy)."""
    import math
    out = []
    for cx, cy in rows:
        a = math.atan2(point[1] - cy, point[0] - cx)
        dx, dy = 50 * math.cos(a), 50 * math.sin(a)
        out.append(("WORD", ((cx - dx, cy - dy - 6), (cx + dx, cy + dy - 6), (cx + dx, cy + dy + 6), (cx - dx, cy - dy + 6)), 0.99))
    return out


def test_a_picture_of_a_screen_at_an_angle_is_known_by_its_lines_slants(monkeypatch):
    """Spider-Man's Oscorp pages: a monitor seen from its left, its lines +2 degrees at the top, -8 below."""
    from PIL import Image
    pic = Image.new("RGB", (720, 480))
    rows = [(x, y) for x in (200, 330, 450) for y in (90, 170, 250, 350)]
    monkeypatch.setattr(menus, "_page_corners", lambda image: slanted_lines((2400, 160), rows))
    vx, vy = menus._keystone(pic)
    assert abs(vx - 2400) < 1 and abs(vy - 160) < 1
    # level lines, or lines all at one slant (a turned picture, not one at an angle): none
    monkeypatch.setattr(menus, "_page_corners", lambda image: slanted_lines((10 ** 9, 0), rows))
    assert menus._keystone(pic) is None
    monkeypatch.setattr(menus, "_page_corners", lambda image: slanted_lines((10 ** 9, 10 ** 8), rows))
    assert menus._keystone(pic) is None
    # slants that run to no one point: none (a menu's own tilted lettering)
    lines = slanted_lines((2400, 160), rows)
    lines[0], lines[5] = slanted_lines((300, -2000), [rows[0]])[0], slanted_lines((-900, 2500), [rows[5]])[0]
    monkeypatch.setattr(menus, "_page_corners", lambda image: lines)
    assert menus._keystone(pic) is None
    # too few lines, or lines too short to judge by
    monkeypatch.setattr(menus, "_page_corners", lambda image: slanted_lines((2400, 160), rows[:3]))
    assert menus._keystone(pic) is None


def test_an_area_made_level_is_put_back_on_the_page_where_it_was():
    from PIL import Image
    pic = Image.new("RGB", (720, 480))
    box = (400, 300, 480, 340)
    flat, spot = menus._flattened(pic, box, (2400, 160))
    # twice the size, about
    assert 1.6 < (flat.width * flat.height / ((box[2] - box[0]) * (box[3] - box[1]))) ** 0.5 < 2.4
    x, y = spot(flat.width / 2, flat.height / 2)
    assert box[0] < x < box[2] and box[1] < y < box[3]
    # its corners: no further out than the box's own (the box is all there)
    for u, v in ((0, 0), (flat.width, 0), (flat.width, flat.height), (0, flat.height)):
        x, y = spot(u, v)
        assert box[0] - 12 < x < box[2] + 12 and box[1] - 12 < y < box[3] + 12


def test_a_button_on_a_screen_at_an_angle_is_read_last_made_level(monkeypatch, tmp_path):
    """Spider-Man's "Changing Kids Cutdown" (read as "22"): only on a page _keystone takes for one."""
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "_heading_boxes", lambda image, rect, others, frame_size: [])
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(("22", 0.57)))
    sizes = []

    def rapid(image, least=None, corners=None):
        sizes.append(image.size)
        return [("Changing Kids Cutdown", (4, 4, image.width - 4, image.height - 4), 0.96)] if len(sizes) == 2 else []
    monkeypatch.setattr(menus, "rapid_lines", rapid)
    monkeypatch.setattr(menus, "_keystone", lambda pic: None)
    b = button(1, "22", 23)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={"22": 0.57})
    assert b["text"] == "22" and len(sizes) == 1            # (no screen at an angle: only the grey reading)
    sizes.clear()
    monkeypatch.setattr(menus, "_keystone", lambda pic: (2400, 160))
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={"22": 0.57})
    assert b["text"] == "Changing Kids Cutdown" and len(sizes) == 2


def test_a_sure_reading_that_left_a_line_out_doesnt_end_the_search(monkeypatch, tmp_path):
    """Spider-Man's Stan Lee's Mutants, Monsters & Marvels: MONSTERS read at 0.77 once (left out, the rest
    sure), all four lines sure on a later reading."""
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "_heading_boxes", lambda image, rect, others, frame_size: [])
    readings = {1: [("STAN LEE'S", 0.95), ("MUTANTS,", 0.94), ("MONSTERS", 0.77), ("&MARVELS", 0.99)],
                2: [("STAN LEE'S", 1.0), ("MUTANTS,", 0.93), ("MONSTERS", 0.94), ("&MARVELS", 0.99)]}
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(*readings[scale]))
    monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: pytest.fail("a whole sure reading ends it"))
    b = button(3, "", 10)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    assert b["text"] == "STAN LEE'S MUTANTS, MONSTERS &MARVELS"
    # a speck read unsure (under RapidOCR's own least) is no line left out
    readings[1][2] = ("MONSTERS", 0.95)
    readings[1].append((".", 0.3))
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(*readings[1]) if scale == 1 else pytest.fail("it was sure"))
    b = button(3, "", 10)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    assert b["text"] == "STAN LEE'S MUTANTS, MONSTERS &MARVELS"


def test_a_second_reading_is_rid_of_stray_symbols_as_a_first_is(monkeypatch, tmp_path):
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "_heading_boxes", lambda image, rect, others, frame_size: [])
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(('THEATRICAL TRAILER*', 0.99)))
    b = button(1, "TheatriCAl TrAiler", 4)
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={"TheatriCAl TrAiler": 0.84})
    assert b["text"] == "THEATRICAL TRAILER"
    # (nothing's changed that the symbols alone made look new)
    b = button(1, "Theatrical Trailer", 4)
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: lines_at(('Theatrical Trailer*', 0.99)))
    assert not menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={"Theatrical Trailer": 0.84})


def test_only_a_title_not_yet_surely_named_is_read_again(monkeypatch, tmp_path):
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: pytest.fail("nothing to read again"))
    sure = {"BLOOPERS": 0.99}
    other = button(2, "BLOOPERS", 61, (100, 200, 300, 240))
    scene = {"n": 3, "text": "", "rect": [100, 300, 300, 340], "plays": {"title": 5, "chapter": 4}}     # (a scene's)
    place = {"n": 4, "text": "", "rect": [100, 400, 300, 440]}                                         # (a setting's)
    menus.read_again(page_to_read_again(tmp_path, [button(1, "", 61), other, scene, place]), str(tmp_path), log=lambda s: None, sure=sure)


def test_a_tiny_button_is_read_again_by_its_plate_or_not_at_all(monkeypatch, tmp_path):
    monkeypatch.setattr(menus, "_page_lines", lambda pic, scale=1: [("STAN LEE'S", (180, 320, 320, 340), 0.99)])
    monkeypatch.setattr(menus, "rapid_lines", lambda *a, **k: [])
    monkeypatch.setattr(menus, "plates", lambda pic: [])
    b = button(3, "", 10, (307, 314, 323, 342))
    assert not menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    monkeypatch.setattr(menus, "plates", lambda pic: [(171, 309, 336, 381)])
    menus.read_again(page_to_read_again(tmp_path, [b]), str(tmp_path), log=lambda s: None, sure={})
    assert b["text"] == "STAN LEE'S"


def test_a_button_no_arrow_reaches_is_no_way_to_go():
    """Spider-Man's music videos page: its hidden button 4 leads to the main menu, but no arrow goes to it."""
    b = lambda n, up, down, left, right, to, **kw: dict({"n": n, "up": up, "down": down, "left": left, "right": right, "auto": False, "to": to}, **kw)
    hidden = b(4, 3, 2, 4, 1, "main")
    buttons = [b(1, 3, 2, 2, 1, None), b(2, 1, 3, 2, 1, None), b(3, 2, 1, 3, 3, None), hidden]
    assert not menus._can_select(buttons, hidden)
    assert all(menus._can_select(buttons, x) for x in buttons[:3])
    # no arrows set on the page, a page of one, or only an auto-action button leading to it: as they stand
    plain = [dict(x, up=0, down=0, left=0, right=0) for x in buttons]
    assert menus._can_select(plain, plain[3]) and menus._can_select([hidden], hidden)
    auto = [dict(buttons[0], up=4, auto=True), dict(buttons[1], up=1, down=1, left=2, right=1), hidden]
    assert not menus._can_select(auto, hidden)


def test_routes_go_round_a_button_no_arrow_reaches(monkeypatch):
    start, music, main = (1, 1, 1), (1, 2, 1), (1, 3, 1)
    arrows = lambda n, **kw: dict({"n": n, "up": 0, "down": 0, "left": 0, "right": 0, "auto": False}, **kw)
    buttons = {start: [arrows(1, down=2), arrows(2, up=1)],
               music: [arrows(1, down=2), arrows(2, up=1), arrows(3)],
               main: [arrows(1)]}
    goes = {(start, 1): music, (music, 3): main}
    monkeypatch.setattr(menus, "_state_buttons", lambda pages, st: buttons.get(st, []))
    monkeypatch.setattr(menus, "_goes", lambda pages, st, b, learned=None, known=None: goes.get((st, b["n"])))
    routes = menus._routes({}, start)
    assert music in routes and main not in routes
    goes[(music, 2)] = main
    assert menus._routes({}, start)[main] == [(start, 1), (music, 2)]


def test_art_read_as_text_is_no_heading():
    """3 Ninjas: Knuckle Up's Bonus Trailers: its throwing stars, read as "***", the tallest thing on the page."""
    art, head = tall("***", 84, 60, 240), tall("BONUS TRAILERS", 84, 60, 240)
    assert not menus.several_headings([art, head], [art, head] + PLAIN)
    assert menus.best_heading([art], [art] + PLAIN) is None
    assert menus.best_heading([art, head], [art, head] + PLAIN) == "BONUS TRAILERS"


def test_one_heading_or_none_naming_a_type_is_not_several():
    assert not menus.several_headings([tall("DELETED SCENES", 84, 60, 240)], [tall("DELETED SCENES", 84, 60, 240)] + PLAIN)
    lines = [tall("DECLASSIFIED SCENES", 84, 60, 240), tall("ONLINE", 400, 200, 100)]
    assert not menus.several_headings(lines, lines + PLAIN)


def test_menu_options_beside_their_markers_are_no_headings():
    """Spider-Man's TRAILERS and TV SPOTS, each button's box a small marker beside its words."""
    lines = [tall("MARKETING", 304, 66, 200), tall("TRAILERS", 207, 229, 150), tall("TV SPOTS", 208, 340, 150)]
    assert menus.several_headings(lines, lines + PLAIN)
    assert not menus.several_headings(lines, lines + PLAIN, names=["TRAILERS", "TRAILERS MUSIC VIDEOS TV SPOTS", "TV SPOTS"])


def test_scenes_on_a_page_of_no_known_kind_still_go_with_their_episodes():
    made = {"title": "00018.mpls", "number": None, "name": "Chuck Versus The Ex Sc. 51 - Sexual Harassment Seminar", "seconds": 90, "box": (0, 0, 1, 1),
            "order": 100, "image": None, "extra": True, "kind": None}
    ep = {"title": "00020.m2ts", "number": 6, "name": "Chuck Versus the Ex", "seconds": LENGTH, "box": (0, 0, 1, 1), "order": 4, "image": None}
    tv = {"readings": readings_of([ep, made]), "promos": [], "promo_said": {}, "play_alls": [], "opening": []}
    extra = menus.tv_found(tv, {0: {"season": 2, "number": 6, "name": "Chuck Versus the Ex", "score": 1.0, "by": "name"}})["extras"][0]
    assert (extra["season"], extra["episode"], extra["name"]) == (2, 6, "Sc. 51 - Sexual Harassment Seminar")
    assert extra["kind"] == "DeletedScene"


def found_for(name, kind=None):
    made = {"title": "00018.mpls", "number": None, "name": name, "seconds": 90, "box": (0, 0, 1, 1),
            "order": 100, "image": None, "extra": True, "kind": kind}
    ep = {"title": "00020.m2ts", "number": 6, "name": "Chuck Versus the Ex", "seconds": LENGTH, "box": (0, 0, 1, 1), "order": 4, "image": None}
    tv = {"readings": readings_of([ep, made]), "promos": [], "promo_said": {}, "play_alls": [], "opening": []}
    return menus.tv_found(tv, {0: {"season": 2, "number": 6, "name": "Chuck Versus the Ex", "score": 1.0, "by": "name"}})["extras"][0]


def test_a_scenes_number_and_its_episode_make_a_deleted_scene_however_its_written():
    for rest in ("Sc. 8-10 - Chuck", "Sc. 12,13", "Sc.9-3 - Emmett", "Scene 4", "Sc. B 29-30", "SC. 51"):
        extra = found_for("Chuck Versus the Ex - " + rest)
        assert extra["kind"] == "DeletedScene" and extra["episode"] == 6, rest


def test_the_word_scene_with_its_episode_is_only_linked():
    for rest in ("Emmett scene after robbery", "Two Scenes", "Behind the Scenes", "Scene Selection", "Outtake Sc. 4", "Bloopers"):
        extra = found_for("Chuck Versus the Ex - " + rest)
        assert extra["kind"] is None and extra["episode"] == 6, rest


def test_the_scene_type_is_never_given_by_the_menus():
    assert "Scene" not in {found_for("Chuck Versus the Ex " + r)["kind"] for r in ("Sc. 4", "Scene 4", "A scene", "Inside the Episode")}


def test_an_episodes_extra_with_no_scene_number_stays_a_plain_extra():
    for rest in ("Inside the Episode", "Scenery of Burbank", "Science Fair", "Commentary"):
        extra = found_for("Chuck Versus the Ex - " + rest)
        assert extra["kind"] is None and extra["episode"] == 6, rest


def test_a_scene_number_with_no_episode_is_one_sign_and_says_nothing():
    extra = found_for("Sc. 12 - Someone at a party")
    assert extra["kind"] is None and "episode" not in extra


def test_a_pages_word_for_its_titles_stands_over_the_scene_number():
    assert found_for("Chuck Versus the Ex Sc. 51", "Featurette")["kind"] == "Featurette"


def test_an_address_goes_to_the_back_of_a_dvds_search():
    assert menus.SKIP_RE.search("Visit www.example.com") and menus.SKIP_RE.search("example.net")
    assert not menus.SKIP_RE.search("Dr. Com")


def test_scenes_keep_their_own_names_under_their_episode(monkeypatch, tmp_path):
    made = {"title": "00017.mpls", "number": None, "name": "Chuck Versus Santa Claus Sc. 13 - Casey and Sarah", "seconds": 11.3, "box": (0, 0, 1, 1),
            "order": 100, "image": None, "extra": True, "kind": "DeletedScene"}
    ep = {"title": "00001.m2ts", "number": 11, "name": "Chuck Versus Santa Claus", "seconds": LENGTH, "box": (0, 0, 1, 1), "order": 4, "image": None}
    tv = {"readings": readings_of([ep, made]), "promos": [], "promo_said": {}, "play_alls": [], "opening": []}
    found = menus.tv_found(tv, {0: {"season": 2, "number": 11, "name": "Chuck Versus Santa Claus", "score": 1.0, "by": "name"}})
    assert [e["episode"] for e in found["episodes"]] == [11]
    extra = found["extras"][0]
    assert extra["kind"] == "DeletedScene" and (extra["season"], extra["episode"]) == (2, 11)
    assert extra["name"] == "Sc. 13 - Casey and Sarah"
    labels = menus.detected_tv_labels(found, [{"id": "00017.mpls", "role": "extra"}])["00017.mpls"]
    assert (labels["title"], labels["season"], labels["episode"]) == ("Sc. 13 - Casey and Sarah", 2, 11)


EPISODES = [{"season": 2, "episode": n, "name": "Chuck Versus " + x} for n, x in (
    (7, "the Fat Lady"), (8, "the Gravitron"), (9, "the Sensei"), (10, "the DeLorean"), (11, "Santa Claus"), (12, "the Third Dimension"))]


def test_a_scenes_name_opens_with_its_episode_whichever_it_is():
    for name, episode, rest in (("Chuck Versus the Fat Lady Sc. 12,13 - Chuck talks to Emmett, then Casey", 7, "Sc. 12,13 - Chuck talks to Emmett, then Casey"),
                                ("Chuck Versus the Gravitron Sc. 25 - Awesome talks with Ellie", 8, "Sc. 25 - Awesome talks with Ellie"),
                                ("Chuck Versus the DeLorean Sc. 59 - Morgan and Ellie", 10, "Sc. 59 - Morgan and Ellie"),
                                ("Chuck Versus the Third Dimension Sc. 8 - Tyler Arrives", 12, "Sc. 8 - Tyler Arrives"),
                                ("Chuck Versus the Gravtron Sc. 58 - Big Mike", 8, "Sc. 58 - Big Mike")):       # (a misreading)
        got = menus._episode_opening(name, EPISODES)
        assert (got[0]["episode"], got[1]) == (episode, rest)


def test_the_names_chuck_s2_d1_read_go_with_their_episodes():
    eps = [{"season": 2, "episode": n, "name": x} for n, x in (
        (1, "Chuck Versus the First Date"), (2, "Chuck Versus the Seduction"), (3, "Chuck Versus the Break-Up"),
        (4, "Chuck Versus the Cougars"), (5, "Chuck Versus Tom Sawyer"), (6, "Chuck Versus the Ex"))]
    for name, episode, rest in (("Chuck Versus Tom Sawyer Sc.9-3 - Emmett interviews Chuck", 5, "Sc.9-3 - Emmett interviews Chuck"),
                                ("Chuck Versus The Ex Sc. 10 - Chuck gets prepped for date/mission", 6, "Sc. 10 - Chuck gets prepped for date/mission"),
                                ("Chuck Versus the Break-Up Sc. 4 - Morgan Date-Crashes", 3, "Sc. 4 - Morgan Date-Crashes"),
                                ("Chuck Versus the First Date Sc. 34 - Sarah and Casey in Orange Drange", 1, "Sc. 34 - Sarah and Casey in Orange Drange")):
        got = menus._episode_opening(name, eps)
        assert (got[0]["episode"], got[1]) == (episode, rest)


def test_most_of_an_episodes_name_isnt_its_name():
    """Chuck S2 D1, E1 not pressed: "Chuck Versus the" fitted "Chuck Versus the Ex" and took its scenes."""
    eps = [{"season": 2, "episode": n, "name": x} for n, x in (
        (2, "Chuck Versus the Seduction"), (3, "Chuck Versus the Break-Up"), (6, "Chuck Versus the Ex"))]
    assert menus._episode_opening("Chuck Versus the First Date Sc. 26 - Morgan speaks to Herd", eps) is None
    assert menus._episode_opening("Chuck Versus the Ex Sc. 51", eps)[0]["episode"] == 6


def test_a_scene_naming_no_episode_of_the_disc_keeps_its_whole_name():
    assert menus._episode_opening("Chuck Versus the Tooth Sc. 4 - Morgan", EPISODES) is None
    assert menus._episode_opening("Chuck Versus Santa Claus", EPISODES) is None          # (nothing left to call it)


def chuck_rep(labels):
    return {"content_hash": "4" * 32, "format": "Blu-ray", "kind": "tv", "best_guess": "Chuck (2007) S2 D2",
            "candidates": [{"kind": "tv", "name": "Chuck", "year": 2007, "imdb_id": "tt0934814", "score": 90}],
            "titles": [{"id": "00016.m2ts", "role": "episode", "duration": 2520, "episode_index": 1},
                       {"id": "00010.mpls", "role": "extra", "duration": 64},
                       {"id": "00014.mpls", "role": "extra", "duration": 112}],
            "labels": labels}


def test_a_linked_scene_sits_beside_its_episode_named_as_plex_wants():
    from disc_detective import app
    rep = chuck_rep({"00016.m2ts": {"type": "Episode", "title": "Chuck Versus the Fat Lady", "season": 2, "episode": 7},
                     "00010.mpls": {"type": "DeletedScene", "title": "Sc. 8-10 - Chuck with Jill", "season": 2, "episode": 7}})
    plan = {p["title_id"]: p["dest"] for p in app.plan_rip(rep, app.preview_titles(rep), True)}
    episode = "Chuck (2007) {imdb-tt0934814}/Season 02/Chuck (2007) - s02e07 - Chuck Versus the Fat Lady"
    assert plan["00016.m2ts"] == episode + ".mkv"
    assert plan["00010.mpls"] == episode + " - Sc. 8 to 10 Chuck with Jill-deleted.mkv"


def test_a_scene_finds_its_episodes_file_though_that_isnt_ripped_this_time():
    from disc_detective import app
    rep = chuck_rep({"00016.m2ts": {"type": "Episode", "title": "Chuck Versus the Fat Lady", "season": 2, "episode": 7},
                     "00010.mpls": {"type": "DeletedScene", "title": "Sc. 8", "season": 2, "episode": 7}})
    plan = app.plan_rip(rep, app.preview_titles(rep), True, selected={"00010.mpls"})
    assert [p["dest"] for p in plan] == ["Chuck (2007) {imdb-tt0934814}/Season 02/Chuck (2007) - s02e07 - Chuck Versus the Fat Lady - Sc. 8-deleted.mkv"]


def test_a_scene_goes_by_the_scans_name_for_its_episode_with_no_label_on_that():
    from disc_detective import app
    rep = chuck_rep({"00010.mpls": {"type": "DeletedScene", "title": "Sc. 8", "season": 2, "episode": 7}})
    rep["plex_names"] = ["00016.m2ts -> Chuck (2007) {imdb-tt0934814}/Season 02/Chuck (2007) - s02e07 - The Guess.mkv"]
    plan = {p["title_id"]: p["dest"] for p in app.plan_rip(rep, app.preview_titles(rep), True)}
    assert plan["00010.mpls"] == "Chuck (2007) {imdb-tt0934814}/Season 02/Chuck (2007) - s02e07 - The Guess - Sc. 8-deleted.mkv"


def test_a_scene_whose_episode_has_no_file_here_keeps_the_code_under_that_season():
    from disc_detective import app
    rep = chuck_rep({"00010.mpls": {"type": "DeletedScene", "title": "Sc. 8", "season": 2, "episode": 7}})
    plan = {p["title_id"]: p["dest"] for p in app.plan_rip(rep, app.preview_titles(rep), True)}
    assert plan["00010.mpls"] == "Chuck (2007) {imdb-tt0934814}/Season 02/Deleted Scenes/s02e07 - Sc. 8.mkv"


def test_a_scene_tied_to_no_episode_stays_in_the_shared_folder():
    from disc_detective import app
    rep = chuck_rep({"00010.mpls": {"type": "DeletedScene", "title": "Shawn's Lies"}})
    plan = {p["title_id"]: p["dest"] for p in app.plan_rip(rep, app.preview_titles(rep), True)}
    assert plan["00010.mpls"] == "Chuck (2007) {imdb-tt0934814}/Deleted Scenes/Shawn's Lies.mkv"


def test_any_extra_tied_to_an_episode_takes_its_types_ending_beside_it():
    file = "Psych (2006)/Season 08/Psych (2006) - s08e05 - A Nightmare on State Street.mkv"
    stem = file[:-4]
    assert naming.linked_dest(file, "Inside the Episode", "Featurette") == stem + " - Inside the Episode-featurette.mkv"
    assert naming.linked_dest(file, "Audio Commentary", "Extra") == stem + " - Audio Commentary-other.mkv"
    assert naming.linked_dest(file, "A Nightmare on State Street - Director's Cut", None) == stem + " - Director's Cut-other.mkv"
    assert naming.linked_dest(file, "A Nightmare on State Street Deleted Scene", "DeletedScene") == stem + " - Deleted Scene-deleted.mkv"
    assert naming.linked_dest(file, "A Nightmare on State Street", "DeletedScene") == stem + " - A Nightmare on State Street-deleted.mkv"


def level(season=None, note=None, label=None):
    from disc_detective import app
    rep = chuck_rep({"00010.mpls": label or {"type": "Featurette", "title": "Declassified"}})
    rep["match"] = {"kind": "tv", "season": season}
    if note:
        rep["season_note"] = note
    return {p["title_id"]: p["dest"] for p in app.plan_rip(rep, app.preview_titles(rep), True)}["00010.mpls"]


SHOW = "Chuck (2007) {imdb-tt0934814}"


def test_an_extra_of_a_seasons_disc_goes_under_that_season():
    assert level(season=2) == SHOW + "/Season 02/Featurettes/Declassified.mkv"
    assert level(season=2, label={"type": "Extra", "title": "Gag Reel"}) == SHOW + "/Season 02/Other/Gag Reel.mkv"


def test_an_extra_of_a_disc_of_no_season_goes_under_the_show():
    assert level(season=None) == SHOW + "/Featurettes/Declassified.mkv"
    assert level(season=0) == SHOW + "/Featurettes/Declassified.mkv"


def test_a_season_only_worked_out_doesnt_place_an_extra():
    assert level(season=1, note="assumed: the label has a disc number but no season") == SHOW + "/Featurettes/Declassified.mkv"


def test_season_0s_own_episodes_take_their_extras_beside_them():
    from disc_detective import app
    rep = chuck_rep({"00016.m2ts": {"type": "Episode", "title": "Special", "season": 0, "episode": 2},
                     "00010.mpls": {"type": "Interview", "title": "The Cast", "season": 0, "episode": 2}})
    plan = {p["title_id"]: p["dest"] for p in app.plan_rip(rep, app.preview_titles(rep), True)}
    assert plan["00010.mpls"] == SHOW + "/Season 00/Chuck (2007) - s00e02 - Special - The Cast-interview.mkv"


def test_a_film_has_no_season_to_go_under():
    from disc_detective import app
    rep = {"content_hash": "5" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)",
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "match": {"kind": "movie", "season": None},
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000}, {"id": "Title 2", "role": "extra", "duration": 300}],
           "labels": {"Title 2": {"type": "Featurette", "title": "Making Of"}}}
    plan = {p["title_id"]: p["dest"] for p in app.plan_rip(rep, app.preview_titles(rep), True)}
    assert plan["Title 2"] == "Film (2001) {imdb-tt0000001}/Featurettes/Making Of.mkv"


def test_a_blu_rays_episodes_become_labels_under_its_own_ids():
    pressed = [{"title": "00018.m2ts", "number": 10, "name": "Chuck Versus the DeLorean", "seconds": LENGTH, "box": (0, 0, 1, 1),
                "order": 3, "image": None}]
    tv = {"readings": readings_of(pressed), "promos": [], "promo_said": {}, "play_alls": [], "opening": []}
    found = menus.tv_found(tv, {0: {"season": 2, "number": 10, "name": "Chuck Versus the DeLorean", "score": 1.0, "by": "name"}})
    labels = menus.detected_tv_labels(found, TITLES)
    assert labels["00018.m2ts"]["episode"] == 10 and labels["00018.m2ts"]["title"] == "Chuck Versus the DeLorean"
    assert "00018.m2ts" in menus.found_tv_text(found)


def test_the_apps_own_labelling_takes_a_blu_rays_ids():
    pytest.importorskip("tkinter")
    from disc_detective import app, scan
    found = {"tv": True, "episodes": [{"title": "00018.m2ts", "season": 2, "episode": 10, "name": "Chuck Versus the DeLorean",
                                       "read": "10) Chuck Versus the DeLorean", "by": "name"}],
             "extras": [], "promos": [], "play_alls": [], "suspects": 6}
    rep = {"titles": [dict(t, role="episode", kind="tv") for t in TITLES], "kind": "tv", "format": "Blu-ray", "content_hash": "AB"}
    assert scan.menu_played(found) == {"00018.m2ts"} and app.menu_title_id(3) == "Title 3" and app.menu_title_id("3") == "Title 3"
    assert app.detected_for(rep, found)["00018.m2ts"]["episode"] == 10
    assert app.films_by_menus(rep, found) is None
    assert app.suspect_report(found) == "The suspects named 1 episode"


def wb_disc(tmp_path):
    """A disc with Warner's BD-J menu files, as Arrow's has them: made up, in their layout."""
    tmp_path.mkdir(exist_ok=True)
    jar = tmp_path / "BDMV" / "JAR"
    menu, shared = jar / "04518", jar / "15631"
    menu.mkdir(parents=True)
    shared.mkdir()
    (menu / "images.txt").write_text("# sheets\nep_1_sel,composite_show_eng_1.png,0,0,10,10\n", encoding="latin1")
    (menu / "menu_base.prop").write_text("""
episode01.type=EpisodeButton
episode01.discName=SHOW_S3_D1
episode01.playlistNumber=51
episode01.episodeStringName=1
episode01.images=ep_1_nor,ep_1_sel
episode01scis.type=MenuButton
episode01scis.onEnterPressed=ecController.playEC,ec_d1,201
episode02.type=EpisodeButton
episode02.discName=SHOW_S3_D1
episode02.playlistNumber=71
episode02.episodeStringName=2
episode03.type=EpisodeButton
episode03.discName=SHOW_S3_D2
episode03.playlistNumber=51
episode03.episodeStringName=3
sf.type=Button
sf.onEnterPressed=menuController.activateMenu,sfpage
sfpage.children=btn1,btn2,other
btn1.type=Button
btn1.onEnterPressed=ecController.playEC,ec_d1,201
btn2.type=Button
btn2.onEnterPressed=ecController.playEC,ec_d1,202
other.type=Button
other.onEnterPressed=ecController.playEC,ec_d2,203
""", encoding="latin1")
    (shared / "states.prop").write_text("ec_d1.discName=SHOW_S3_D1\nec_d2.discName=SHOW_S3_D2\n", encoding="latin1")
    return str(tmp_path)


def test_warners_menu_files_say_which_episode_each_playlist_is(tmp_path):
    root = wb_disc(tmp_path)
    menu = bdmenus.wb_menu(root, "SHOW_S3_D1")
    assert menu["season"] == 3
    assert [(e["number"], e["num"]) for e in menu["episodes"]] == [(1, 51), (2, 71)]
    assert {x["num"]: x["of_episode"] for x in menu["titles"]} == {201: 1, 202: None}   # (not disc 2's)
    assert bdmenus.wb_menu(root, "SHOW_S3_D2")["episodes"][0]["number"] == 3
    assert bdmenus.wb_menu(root, "SOME_OTHER_DISC") is None
    assert bdmenus.wb_menu(str(tmp_path / "nothing"), "SHOW_S3_D1") is None


def test_a_disc_without_those_files_is_left_to_the_crawl(tmp_path):
    assert bdcrawl.from_files(str(tmp_path), "SHOW_S3_D1", [], read=lambda image: "") is None


ORDERS = {"aired": [{"season": 3, "number": 1, "name": "Pilot Light"}, {"season": 3, "number": 2, "name": "Second Wind"}]}
FILE_TITLES = [{"id": "00051.mpls", "duration": 2500}, {"id": "00071.mpls", "duration": 2500},
               {"id": "00201.mpls", "duration": 300}, {"id": "00202.mpls", "duration": 400}]


def test_a_tv_discs_extras_get_their_way_from_the_menu_files_as_a_crawled_page_would(tmp_path, monkeypatch):
    """Arrow's Blu-rays (Warner's menu files, nothing played): an extra's button showed in Edit titles with no way
    there, though menu_base.prop has the whole tree (wb_film's extras had theirs since 2026-12-14). Now wb_menu gives
    each extra its way from the menu bar (menutree.title_places), its reading carries it (page_trail), Edit titles'
    picture shows it as a crawled page's (tv_pictures: page_from its last step) and the namer has it (trail)."""
    root = wb_disc(tmp_path)
    prop = os.path.join(root, "BDMV", "JAR", "04518", "menu_base.prop")
    with open(prop, "a", encoding="latin1") as fh:
        fh.write("root.children=sf\nsf.images=sf_nor,sf_sel\nbtn2.images=b2_nor,b2_sel\n")
    said = {"sf_sel": "SPECIAL FEATURES", "b2_sel": "Gag Reel"}
    monkeypatch.setattr(bdwarner, "_sheet_reader", lambda folder, read, groups=None: (
        lambda name: said.get(name, ""), lambda name: None))
    menu = bdmenus.wb_menu(root, "SHOW_S3_D1", read=lambda image: "")
    trail = {t["num"]: t.get("trail") for t in menu["titles"]}
    assert trail[202] and trail[202][-1].lower() == "special features"
    raw = bdcrawl.model_readings(menu, FILE_TITLES)
    reading = next(r for r in raw["tv"]["readings"] if r["title"] == "00202.mpls")
    assert reading["page_trail"] == trail[202]
    reading.update(image="button_00202_mpls.png", rect=[0, 0, 40, 10])
    shown = menus.tv_pictures(raw["tv"], str(tmp_path))["00202.mpls"]
    assert shown["page_trail"] == trail[202] and shown["page_from"] == trail[202][-1]
    found = menus.tv_found(raw["tv"])
    assert next(e for e in found["extras"] if e["title"] == "00202.mpls")["trail"] == trail[202]


def test_episodes_by_their_files_number_are_named_from_the_shows_list(tmp_path):
    """No words read at all (no OCR installed): still every episode, its extra linked."""
    raw = bdcrawl.from_files(wb_disc(tmp_path), "SHOW_S3_D1", FILE_TITLES, read=lambda image: "")
    tv = raw["tv"]
    got = core.numbered_episodes(tv["readings"], ORDERS, tv["season"])
    assert {p["number"]: (p["name"], p["by"]) for p in got["picks"].values()} == {1: ("Pilot Light", "disc"), 2: ("Second Wind", "disc")}
    found = menus.tv_found(tv, got["picks"])
    assert [(e["title"], e["episode"], e["name"]) for e in found["episodes"]] == [("00051.mpls", 1, "Pilot Light"), ("00071.mpls", 2, "Second Wind")]
    scene = next(e for e in found["extras"] if e["title"] == "00201.mpls")
    assert (scene["episode"], scene["kind"], scene["name"]) == (1, "DeletedScene", "Pilot Light Deleted Scenes")
    labels = menus.detected_tv_labels(found, [dict(t, role="episode") for t in FILE_TITLES])
    assert labels["00051.mpls"]["note"] == "the disc's menu files"
    assert labels["00201.mpls"]["type"] == "DeletedScene" and labels["00201.mpls"]["episode"] == 1


def test_a_tv_menus_card_is_not_one_of_its_extras(tmp_path):
    """Its episodes as a film's menus have the film; an extra a few seconds long the menu's own card."""
    root, cards = wb_disc(tmp_path), [dict(t, duration=8) if t["id"] == "00202.mpls" else t for t in FILE_TITLES]
    tv = bdcrawl.from_files(root, "SHOW_S3_D1", cards, read=lambda image: "Info")["tv"]
    assert [r["title"] for r in tv["readings"]] == ["00051.mpls", "00071.mpls", "00201.mpls"]
    model ={"episodes": [{"num": 51, "number": 1, "words": "Pilot Light"}],
             "titles": [{"num": 201, "kind": "extra", "words": "Gag Reel", "under": "Bonus"}]}
    tv = bdcrawl.model_readings(model, FILE_TITLES)["tv"]
    assert [(r["title"], r["text"], r["bonus"]) for r in tv["readings"]] == [("00051.mpls", "1) Pilot Light", False),
                                                                           ("00201.mpls", "Gag Reel", True)]
    assert bdcrawl.model_readings({"episodes": [{"num": 99, "number": 1}]}, FILE_TITLES, log=lambda m: None) is None


def test_names_read_off_the_menu_check_it_is_the_right_show():
    read = lambda n, text: {"number": n, "text": "%d) %s" % (n, text), "seconds": 2500}
    agree = [read(1, "Pilot Light"), read(2, "Second Wind")]
    assert core.numbered_episodes(agree, ORDERS, 3)
    wrong = [read(1, "Something Else Entirely"), read(2, "Another Name Altogether")]
    assert core.numbered_episodes(wrong, ORDERS, 3) is None              # (for a search by name to take over)
    assert core.numbered_episodes(agree, ORDERS, 9) is None              # (no such season)
    assert core.numbered_episodes([read(7, "Pilot Light")], ORDERS, 3) is None


def test_a_shows_extra_its_menus_dont_list_is_other_and_an_episode_isnt():
    found = {"episodes": [{"title": "a", "season": 1, "episode": 1, "name": "Pilot", "read": "1) Pilot", "by": "disc"}],
             "extras": [{"title": "b", "name": "Deleted", "seconds": 60, "kind": "DeletedScene"}],
             "played": ["a", "b", "unread"]}
    titles = [{"id": "a", "role": "episode"}, {"id": "b", "role": "extra"}, {"id": "warning", "role": "extra"},
              {"id": "unlisted", "role": "episode"}, {"id": "logo", "role": "junk"}, {"id": "mine", "role": "extra"},
              {"id": "unread", "role": "extra"}]
    labels = menus.detected_tv_labels(found, titles, keep={"mine"})
    assert labels["warning"]["type"] == "Other" and labels["warning"]["note"] == menus.NOT_IN_MENUS
    assert labels["b"]["type"] == "DeletedScene"
    assert not {"unlisted", "logo", "mine", "unread"} & set(labels)     # ("unread": a button plays it, its words not read)
    assert menus.detected_tv_labels(dict(found, episodes=[]), [{"id": "warning", "role": "extra"}]) == {}    # (the menus unread)
    assert "warning" not in menus.detected_tv_labels(dict(found, played=None), titles)        # (a stakeout saved before)
    assert "warning" not in menus.detected_tv_labels(dict(found, extras=[]), titles)          # (its extras' page not found)


def test_each_title_gets_its_own_buttons_picture_from_the_menus_sheets(tmp_path):
    from PIL import Image
    root = wb_disc(tmp_path / "disc")
    Image.new("RGBA", (40, 30), (200, 200, 200, 255)).save(os.path.join(root, "BDMV", "JAR", "04518", "composite_show_eng_1.png"))
    out = str(tmp_path / "out")
    raw = bdcrawl.from_files(root, "SHOW_S3_D1", FILE_TITLES, read=lambda image: "Pilot Light", out_dir=out)
    pics = menus.tv_pictures(raw["tv"], out)
    assert set(pics) == {"00051.mpls"}                     # (the one button with an image on the sheet, here)
    pic = pics["00051.mpls"]
    assert pic["alone"] and pic["text"] == "Pilot Light" and pic["rect"] == [0, 0, 10, 10]
    assert Image.open(pic["image"]).size == (10, 10)
    assert bdcrawl.from_files(root, "SHOW_S3_D1", FILE_TITLES, read=lambda image: "")["tv"]["readings"][0]["image"] is None
    tv = bdcrawl.from_files(root, "SHOW_S3_D1", FILE_TITLES, read=lambda image: "01 Pilot Light")["tv"]
    assert tv["readings"][0]["text"] == "1) Pilot Light"         # (its number on the button once, not twice)


def test_a_shows_menu_files_read_without_their_pictures(tmp_path):
    """2026-12-22: a scan with Detect titles off reads a show's Warner menu files' plain words, its episodes by
    their numbers, no picture opened, read or saved (pictures=False), whatever read and out_dir say."""
    out = tmp_path / "pictures"
    raw = bdcrawl.from_files(wb_disc(tmp_path), "SHOW_S3_D1", FILE_TITLES, out_dir=str(out), pictures=False,
                             read=lambda image: pytest.fail("a picture read with pictures off"))
    assert [r["number"] for r in raw["tv"]["readings"] if r.get("number")] and not out.exists()



def test_an_episodes_number_comes_off_its_words_with_its_icons_edge(tmp_path):
    """Arrow S1 D3's episode buttons show their number inside a TV icon, its edge read on as "13]" or "170"
    (before 2026-12-15 "] Betrayal" was left); a number that's a word anywhere comes off as before."""
    from PIL import Image
    root = wb_disc(tmp_path / "disc")
    Image.new("RGBA", (40, 30), (200, 200, 200, 255)).save(os.path.join(root, "BDMV", "JAR", "04518", "composite_show_eng_1.png"))
    for said in ("1] Pilot Light", "10 Pilot Light", "Pilot 1 Light", "01 Pilot Light"):
        menu = bdmenus.wb_menu(root, "SHOW_S3_D1", read=lambda image, said=said: said)
        assert menu["episodes"][0]["words"] == "Pilot Light", said


def icon_button(width, bars, icon=True, height=40):
    """A made-up button picture as Warner's sheets hold them, on black: a round icon at its left (HP7 Part 2's play
    icon, Arrow's TV) and its "words", white bars of the widths given."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (width, height), (0, 0, 0))
    d = ImageDraw.Draw(im)
    if icon:
        d.ellipse((4, 4, 34, 34), outline=(255, 255, 255), width=3)
        d.polygon([(14, 11), (14, 27), (27, 19)], fill=(255, 255, 255))
    x = 44
    for w in bars:
        d.rectangle((x, 12 + w % 5, x + w, 28), fill=(255, 255, 255))
        x += w + 6
    return im


def test_an_icon_every_button_of_a_page_begins_with_isnt_read(tmp_path):
    """HP7 Part 2's Focus Points buttons (2026-12-23) each begin with the same round play icon, part of the picture,
    read as "0", "O" or "①" ("0 Neville's Stand"); Arrow's TV icon as "13]" or "170". The icon the buttons listed
    together all begin with is blanked before reading (icons.shared_mark); a button of another size beside them
    (Arrow's scissors) and a page of too few buttons are read as they are."""
    from PIL import Image
    root = wb_disc(tmp_path / "disc")
    folder = os.path.join(root, "BDMV", "JAR", "04518")
    pics = [icon_button(150, (30, 20)), icon_button(170, (50, 40, 12)), icon_button(130, (22,)),
            icon_button(60, (8,), height=30)]
    sheet = Image.new("RGB", (200, sum(p.height for p in pics)))
    lines, y = ["# sheets"], 0
    for k, p in enumerate(pics, 1):
        sheet.paste(p, (0, y))
        lines.append("b%d_sel,sheet.png,0,%d,%d,%d" % (k, y, p.width, y + p.height))
        y += p.height
    sheet.save(os.path.join(folder, "sheet.png"))
    with open(os.path.join(folder, "images.txt"), "w", encoding="latin1") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(folder, "menu_base.prop"), "a", encoding="latin1") as fh:
        fh.write("".join("btn%d.images=b%d_nor,b%d_sel\n" % (k, k, k) for k in (1, 2)) + "other.images=b4_nor,b4_sel\n"
                 "sfpage.children=btn1,btn2,btn3,other\nbtn3.type=Button\nbtn3.onEnterPressed=ecController.playEC,ec_d1,204\n"
                 "btn3.images=b3_nor,b3_sel\n")
    # (the reading says whether the icon's ring is still there, at its place at twice the size)
    read = lambda image: ("ICON " if image.getpixel((8, 38))[0] > 128 else "") + "words"
    titles = {t["num"]: t["words"] for t in bdmenus.wb_menu(root, "SHOW_S3_D1", read)["titles"]}
    assert titles == {201: "words", 202: "words", 204: "words"}
    words, _picture = bdsheets._sheet_reader(folder, read, lambda picture: {"b1_sel": ("b1_sel", "b2_sel")})
    assert words("b1_sel") == "ICON words"           # (two buttons: too few to tell an icon by)
    words, _picture = bdsheets._sheet_reader(folder, read, lambda picture: bdwarner._wb_groups(
        bdwarner._props(os.path.join(folder, "menu_base.prop")), picture))
    assert words("b4_sel") == "ICON words"           # (beside them, but of another size: the scissors)


def test_a_scissor_buttons_episode_holds_with_a_picture_too():
    """A button's own picture gives it a rect: not a reason to look for the episode above it instead."""
    plain = dict(page=["bd", 0, 0], image="b.png", switch=False, only_cut=False, commentaries=False)
    tv = {"readings": [dict(plain, title="e", text="1) Pilot", number=1, seconds=2500, bonus=False, kind=None, only_kind=False,
                            rect=[0, 0, 150, 85], place=[1]),
                       dict(plain, title="s", text="Deleted Scenes", seconds=120, bonus=True, kind="DeletedScene", only_kind=True,
                            of_episode=1, rect=[0, 0, 150, 85], place=[100])]}
    picks = {0: {"season": 1, "number": 1, "name": "Pilot", "score": 1.0, "by": "disc"}}
    scene = menus.tv_found(tv, picks)["extras"][0]
    assert (scene["season"], scene["episode"], scene["name"]) == (1, 1, "Pilot Deleted Scenes")


def test_a_title_left_out_of_the_menus_reads_as_other_with_nothing_to_confirm():
    from disc_detective import app
    detected = {"00007.mpls": {"type": "Other", "title": None, "note": app.NOT_IN_MENUS}}
    word, source = app.title_word({"id": "00007.mpls", "role": "promo"}, {}, {}, detected, {})
    assert (word["type"], source) == ("Other", "scan")
    assert app.NOT_IN_MENUS == menus.NOT_IN_MENUS


def Wanting(mode, on=True):
    """The scan's say on when to ask a disc's menus, as these settings have it."""
    return fixtures.settings_scan({"menu_detect": on, "detect_in_scan": mode})


def test_the_scan_only_crawls_a_dvd_as_the_setting_says():
    fresh = {"format": "Blu-ray", "path": "E:\\", "kind": "movie", "status": "unidentified", "candidates": []}
    mine = dict(fresh, status="identified (your case files)", personal_hit=True, kind="tv", labels={"a": {}}, match={"season": 1})
    assert not Wanting("unknown").menus_wanted(mine)
    assert not Wanting("unknown").stakeout_in_scan(dict(mine, format="DVD"), "vlc")
    assert Wanting("unknown").stakeout_in_scan(dict(fresh, format="DVD"), "vlc") and not Wanting("unknown").stakeout_in_scan(fresh, "vlc")


def test_during_a_scan_goes_by_each_formats_own_switch(monkeypatch):
    """During a scan only runs ahead what Detect titles would, on any Blu-ray, film or show, of any style. A Blu-ray's
    menus are read from its files alone (the hdmv-menus library, MakeMKV's own to open it), VLC or no VLC; a DVD's
    by VLC."""
    from disc_detective import bdhdmv
    monkeypatch.setattr(bdhdmv, "available", lambda: True)
    monkeypatch.setattr(bdhdmv, "aacs_library", lambda: "libmmbd64.dll")
    disc = {"path": "E:\\", "status": "unidentified", "candidates": []}

    def wanting(mode, dvd=False, blu=False):
        return fixtures.settings_scan({"detect_in_scan": mode, "menu_detect": dvd, "bluray_menus": blu})
    for kind in ("tv", "movie"):
        film = dict(disc, format="Blu-ray", kind=kind)
        assert wanting("unknown", blu=True).stakeout_in_scan(film, "vlc") and wanting("weak", blu=True).stakeout_in_scan(film, "vlc")
        assert wanting("unknown", blu=True).stakeout_in_scan(film, None)            # (no VLC: none needed)
        assert not wanting("unknown", dvd=True).stakeout_in_scan(film, "vlc")       # (the DVD switch says nothing of it)
        assert not wanting("never", blu=True).stakeout_in_scan(film, "vlc")
    dvd = dict(disc, format="DVD", kind="movie")
    assert wanting("unknown", dvd=True).stakeout_in_scan(dvd, "vlc")
    assert not wanting("unknown", dvd=True).stakeout_in_scan(dvd, None)            # (a DVD: VLC's)
    assert not wanting("unknown", blu=True).stakeout_in_scan(dvd, "vlc")            # (nor the Blu-ray switch of a DVD)
    known = dict(disc, format="Blu-ray", kind="tv", personal_hit=True, labels={"a": {}}, match={"season": 1}, status="identified (your case files)")
    assert not wanting("unknown", blu=True).stakeout_in_scan(known, "vlc")          # (its titles known: no call to)
    film = dict(disc, format="Blu-ray", kind="movie")
    monkeypatch.setattr(bdhdmv, "aacs_library", lambda: None)
    assert not wanting("unknown", blu=True).stakeout_in_scan(film, "vlc")           # (nothing to open it with, VLC or not)
    monkeypatch.setattr(bdhdmv, "aacs_library", lambda: "libmmbd64.dll")
    monkeypatch.setattr(bdhdmv, "available", lambda: False)
    assert not wanting("unknown", blu=True).stakeout_in_scan(film, "vlc")           # (no hdmv-menus: nothing to read it)


def test_a_blu_rays_crawl_in_a_scan_feeds_the_search(monkeypatch):
    """The crawl's readings named and settled as a DVD's are: what it says changes the answer."""
    from disc_detective import bdhdmv, scan
    monkeypatch.setattr(bdhdmv, "available", lambda: True)            # (a Blu-ray's menus read from its files:
    monkeypatch.setattr(bdhdmv, "aacs_library", lambda: "libmmbd.so")  # the library, MakeMKV's to open it)
    a = fixtures.settings_scan({"bluray_menus": True, "detect_in_scan": "unknown"})
    raw = {"tv": {"readings": []}, "pages": [], "found": {}}
    a.menu_files = lambda rep, pictures=True: None
    a.stakeout = lambda rep, vlc: raw
    a.menus_witness = lambda drive, args, rep, staked=False: rep
    a.name_titles = lambda got, rep: {"episodes": [], "settles": {"answer": "Show"}}
    settled = []
    a.settle_by_menus = lambda drive, args, rep, got: settled.append(got) or dict(rep, settled=True)
    monkeypatch.setattr(menus, "find_vlc", lambda setting=None: "vlc")
    monkeypatch.setattr(menus, "feature_phrases", lambda *args: [])
    monkeypatch.setattr(core, "word_checker", lambda *args: None)
    rep = {"format": "Blu-ray", "path": "E:\\", "content_hash": "AB", "kind": "tv", "status": "unidentified",
           "candidates": []}
    got = a.menus("E:\\", types.SimpleNamespace(), dict(rep))
    assert settled == [raw] and got["settled"] and got["staked_out"] and got["menu_raw"] is raw
    # the switch off: the scan as it was (no state handed in: nothing staked out before)
    a.options.detect_formats = ("DVD",)       # (as settings_cli puts a Blu-ray's switch off)
    settled[:] = []
    a.stakeout = lambda rep, vlc: pytest.fail("no crawl with the switch off")
    got = a.menus("E:\\", types.SimpleNamespace(), dict(rep))
    assert not settled and "menu_raw" not in got


def test_a_blu_rays_menu_files_are_part_of_any_scan_whatever_the_settings(monkeypatch, tmp_path):
    """Nothing played, nothing to wait for: better results for free, every setting off."""
    from disc_detective import scan
    a = scan.Scan()
    asked = []
    a.menu_files = lambda rep, pictures=True: asked.append(rep) or {"tv": {"readings": []}}
    a.menus_witness = lambda drive, args, rep, staked=False: rep
    a.name_titles = lambda raw, rep: {"episodes": []}
    a.settle_by_menus = lambda drive, args, rep, raw: rep
    monkeypatch.setattr(menus, "feature_phrases", lambda *args: [])
    monkeypatch.setattr(core, "word_checker", lambda *args: None)
    got = a.menus("E:\\", types.SimpleNamespace(), {"format": "Blu-ray", "path": "E:\\", "content_hash": "AB", "kind": "movie"})
    assert asked and got["menu_raw"] == {"tv": {"readings": []}} and got["menu_found"] == {"episodes": []}
    assert not got.get("staked_out")
    # Sony's menu project too (a folder of no menus: never the drive's real disc, whose readers would read it)
    read = []
    monkeypatch.setattr(bdmenus, "menu_project", lambda root: read.append(root) or [])
    scan.Scan().bd_menus(str(tmp_path), None, {"format": "Blu-ray", "kind": "movie"})
    assert read == [str(tmp_path)]
    # a saved sample or a DVD: no files to read
    assert scan.Scan.menu_files({"format": "Blu-ray", "path": "E:\\", "from_sample": True}) is None
    assert scan.Scan.menu_files({"format": "DVD", "path": "E:\\"}) is None


def test_the_menu_files_say_which_disc_of_the_set(tmp_path):
    root = wb_disc(tmp_path)
    (tmp_path / "BDMV" / "JAR" / "15631" / "disc_set.prop").write_text("SHOW_S3_D1.discNum=1\nSHOW_S3_D2.discNum=2\n", encoding="latin1")
    assert bdmenus.wb_menu(root, "SHOW_S3_D2")["disc"] == 2
    tv = bdcrawl.from_files(root, "SHOW_S3_D1", FILE_TITLES, read=lambda image: "")["tv"]
    assert tv["disc"] == 1


def test_the_disc_number_from_the_files_corrects_the_answer_but_not_yours():
    from disc_detective.scan import Scan
    got = {"season": 1, "picks": {0: {"by": "disc", "season": 1, "number": 1, "name": "Pilot"}}}
    match = {"name": "Show", "year": 2012, "imdb_id": "tt1", "season": 1, "disc": None}
    assert "S1 D2" in Scan.tv_settles({"match": match}, [], got, None, 2)["answer"]
    assert Scan.tv_settles({"match": dict(match, disc=2)}, [], got, None, 2) is None
    assert Scan.tv_settles({"match": dict(match, disc=1), "personal_hit": True}, [], got, None, 2) is None


def test_a_blu_ray_stakeout_says_so_when_rapidocr_cant_run(monkeypatch):
    from disc_detective.scan import Scan
    a = Scan()
    a.menu_files = lambda rep, pictures=True: None
    monkeypatch.setattr(menus, "rapid_missing", lambda: True)
    monkeypatch.setattr(bdmenus, "menu_style", lambda root: {"menu": "HDMV", "framework": None})
    with pytest.raises(menus.NoReader):
        a.stakeout({"format": "Blu-ray", "path": "E:\\", "content_hash": "AB", "titles": []}, "vlc")
    assert issubclass(menus.NoReader, menus.Lost)             # (never an error for a scan)


def test_an_unsupported_menu_style_is_logged_and_not_crawled(monkeypatch, caplog):
    from disc_detective.scan import Scan
    a = Scan(events=lambda event, **d: event != "notice" or pytest.fail("nothing to tell: no stakeout"))
    a.menu_files = lambda rep, pictures=True: None
    rep = {"format": "Blu-ray", "path": "E:\\", "content_hash": "AB", "titles": []}
    for style in ({"menu": "BD-J", "framework": "onQ"}, {"menu": "BD-J", "framework": None}, {"menu": None, "framework": None}):
        monkeypatch.setattr(bdmenus, "menu_style", lambda root: style)
        caplog.clear()
        with caplog.at_level("INFO", logger=core.logger.name), pytest.raises(menus.Unsupported):
            a.stakeout(rep, "vlc")
        assert "menus: menu style not yet supported" in caplog.text
    assert issubclass(menus.Unsupported, menus.Lost)


def test_a_scan_goes_on_after_an_unsupported_menu_style(monkeypatch, caplog):
    from disc_detective import bdhdmv, scan
    monkeypatch.setattr(bdhdmv, "available", lambda: True)            # (a Blu-ray's menus read from its files:
    monkeypatch.setattr(bdhdmv, "aacs_library", lambda: "libmmbd.so")  # the library, MakeMKV's to open it)
    told = []
    a = fixtures.settings_scan({"bluray_menus": True, "detect_in_scan": "unknown"}, notice=told.append)
    a.menu_files = lambda rep, pictures=True: None

    def unsupported(rep, vlc):
        raise menus.Unsupported("BD-J, onQ")
    a.stakeout = unsupported
    a.menus_witness = lambda drive, args, rep, staked=False: rep
    monkeypatch.setattr(menus, "find_vlc", lambda setting=None: "vlc")
    # (a Java menu none of our readers reads: never the drive's real disc)
    monkeypatch.setattr(bdmenus, "menu_style", lambda root: {"menu": "BD-J", "framework": "onQ"})
    monkeypatch.setattr(bdmenus, "files_read", lambda root, label=None: (0, None))
    rep = {"format": "Blu-ray", "path": "E:\\", "content_hash": "AB", "kind": "movie", "status": "unidentified", "candidates": []}
    with caplog.at_level("INFO", logger=core.logger.name):
        got = a.menus("E:\\", types.SimpleNamespace(), dict(rep))
    assert got["path"] == "E:\\" and "menu_raw" not in got
    assert "no menu answered" not in caplog.text
    assert told == ["unsupported"]


def test_a_java_menu_its_files_read_is_not_crawled_in_a_scan(monkeypatch, caplog):
    """The Dark Knight 4K (onQ): its playlist table read (bd_menus, after), but Detect titles in the scan still
    tried the crawl first and told the user it couldn't read the disc's menus. A Java menu whose files name its
    titles: no crawl tried, nothing to tell."""
    from disc_detective import bdhdmv
    monkeypatch.setattr(bdhdmv, "available", lambda: True)
    monkeypatch.setattr(bdhdmv, "aacs_library", lambda: "libmmbd.so")
    told = []
    a = fixtures.settings_scan({"bluray_menus": True, "detect_in_scan": "unknown"}, notice=told.append)
    a.menu_files = lambda rep, pictures=True: None
    a.stakeout = lambda rep, vlc: pytest.fail("its files read: no crawl to try")
    a.menus_witness = lambda drive, args, rep, staked=False: rep
    monkeypatch.setattr(menus, "find_vlc", lambda setting=None: "vlc")
    monkeypatch.setattr(bdmenus, "menu_style", lambda root: {"menu": "BD-J", "framework": "onQ"})
    monkeypatch.setattr(bdmenus, "files_read", lambda root, label=None: (1, "its onQ playlist table"))
    rep = {"format": "Blu-ray", "path": "E:\\", "content_hash": "AB", "kind": "movie", "status": "unidentified", "candidates": []}
    with caplog.at_level("INFO", logger=core.logger.name):
        got = a.menus("E:\\", types.SimpleNamespace(), dict(rep))
    assert told == [] and "menu_raw" not in got
    assert "its titles read from its files (its onQ playlist table): no crawl to try" in caplog.text
    # a show's disc: bd_menus reads films only, so the crawl is tried as before
    a.stakeout = lambda rep, vlc: (_ for _ in ()).throw(menus.Unsupported("BD-J, onQ"))
    a.menus("E:\\", types.SimpleNamespace(), dict(rep, kind="tv"))
    assert told == ["unsupported"]


def test_the_app_tells_a_stakeout_that_couldnt_go_ahead():
    from disc_detective.app import App
    a = App.__new__(App)
    told = []
    a.tell = "tell"
    a.post = lambda fn, line: told.append(line)
    App._scan_notice(a, "unsupported")
    assert told == ["Could not go on Stakeout"]


def test_a_dvd_films_crawl_keeps_its_feature(monkeypatch):
    """A DVD's crawl has "tv" readings besides its pages, whatever the disc is: a film goes by its pages, its
    Play Movie the feature, not one more extra (3 Ninjas: Knuckle Up)."""
    from disc_detective import scan
    a = scan.Scan()
    a.args = lambda: types.SimpleNamespace(imdb_dir=None, offline=True, db=None, tmdb_key=None)
    monkeypatch.setattr(a, "name_episodes", lambda *args: pytest.fail("no episodes on a film"), raising=False)
    monkeypatch.setattr(core, "imdb_open", lambda *args, **kw: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(core, "library_open", lambda *args: types.SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(core, "film_credits", lambda *args, **kw: [])
    raw = {"tv": {"readings": [{"title": 1, "text": "PLAY MOVIE", "seconds": 5277, "bonus": True}]},
           "pages": [{"domain": 1, "page": 5, "program": 1}], "suspects": 1,
           "found": {"feature": 1, "feature_name": "", "extras": [], "promos": [], "promo_said": {}, "play_alls": [], "opening": []}}
    found = a.name_titles(raw, {"kind": "movie", "content_hash": "AB", "match": {"name": "Film", "imdb_id": "tt1"}})
    assert found["feature"] == 1


def test_a_title_id_is_a_dvds_number_or_a_blu_rays_own():
    from disc_detective import scan
    assert menus.title_id(5) == menus.title_id("5") == "Title 5" and menus.title_id("00800.mpls") == "00800.mpls"
    assert scan.menu_title_number("Title 5") == 5 and scan.menu_title_number("00800.mpls") == "00800.mpls"
    assert menus.found_text({"feature": "00800.mpls", "extras": [], "promos": []}) == "Feature:  title 00800.mpls"


def test_detect_titles_is_offered_by_each_formats_own_switch():
    from disc_detective import app
    App = app.App
    settings = {}
    can = lambda **rep: App.can_detect(type("A", (), {"settings": settings, "rep": dict(rep, path="E:\\")})())
    assert not can(format="Blu-ray", kind="tv") and not can(format="DVD", kind="tv")      # (off until you say)
    settings["bluray_menus"] = True
    assert can(format="Blu-ray", kind="tv") and can(format="Blu-ray", kind="movie") and not can(format="DVD", kind="movie")
    assert not can(format="Blu-ray", kind="tv", from_sample=True)
    settings.update(bluray_menus=False, menu_detect=True)
    assert not can(format="Blu-ray", kind="tv") and can(format="DVD", kind="movie") and can(format="DVD", kind="tv")
    assert not app.menus_on(settings, "4K") and not app.menus_on(settings, None)


def test_each_scan_of_a_blu_ray_logs_its_style(tmp_path, caplog):
    from disc_detective.scan import Scan
    root = wb_disc(tmp_path)
    with caplog.at_level("INFO", logger=core.logger.name):
        Scan.menu_style({"format": "Blu-ray", "kind": "tv", "path": root, "content_hash": "4C7D8D17" + "0" * 24, "label": "A_DISC"})
        assert "menus: BD-J, Warner  [4C7D8D17 A_DISC]" in caplog.text
        caplog.clear()
        Scan.menu_style({"format": "DVD", "path": root})
    assert "menus:" not in caplog.text
def test_rapidocr_really_reads_a_picture():
    """The real thing, models and all, on whichever Python this is (not on 3.15: no runtime for it yet)."""
    pytest.importorskip("onnxruntime")
    pytest.importorskip("rapidocr")
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (720, 240), (20, 30, 60))
    ImageDraw.Draw(image).text((40, 90), "DELETED SCENES", font=ImageFont.load_default(size=56), fill=(240, 240, 240))
    assert not menus.rapid_missing()
    words = " ".join(t for t, _, _ in menus.rapid_lines(image)).upper()
    assert "DELETED" in words and "SCENES" in words


def test_edit_titles_goes_by_type_then_menu_page_then_episode():
    from disc_detective import app
    word = lambda kind, ep=None: {"type": kind, "season": "1" if ep else "", "episode": str(ep) if ep else ""}
    rows = {"ep2": word("Episode", 2), "ep12": word("Episode", 12), "ep1": word("Episode", 1),
            "del5": word("DeletedScene", 5), "del1": word("DeletedScene", 1), "del3": word("DeletedScene", 3),
            "extra": word("Extra"), "linked": word("Extra", 4)}
    # (del3's on an earlier page than the others; ep12's button on an earlier page, which says nothing)
    detected = {"del5": {"place": [7, 1]}, "del1": {"place": [7, 2]}, "del3": {"place": [2, 9]}, "ep12": {"place": [1, 1]},
                "ep1": {"place": [9, 1]}, "ep2": {"place": [9, 2]}}
    order = sorted(rows, key=lambda t: app.found_order(t, rows[t], detected))
    assert order == ["ep1", "ep2", "ep12", "del3", "del1", "del5", "linked", "extra"]
    # (saved labels: no menu place to go by, the numbers still sort them)
    order = sorted(rows, key=lambda t: app.found_order(t, rows[t], {}))
    assert order == ["ep1", "ep2", "ep12", "del1", "del3", "del5", "linked", "extra"]
    # (nothing numbered: as the scan has them, then by title)
    plain = {"Title 10": word("Extra"), "Title 2": word("Extra")}
    assert sorted(plain, key=lambda t: app.found_order(t, plain[t], {})) == ["Title 2", "Title 10"]
    assert app.found_order("b", word("Episode"), {}, 1) < app.found_order("a", word("Episode"), {}, 2)


def test_a_reading_called_off_stops_at_its_next_step_and_doesnt_fall_back(monkeypatch):
    """Detect titles called off (App.stop_detect): the crawl's next step (its progress, its log) raises
    menus.Cancelled, on its own thread, whichever crawl it is; a Blu-ray's read from its files doesn't then
    fall back to VLC's crawl."""
    import threading
    from disc_detective import bdhdmv
    from disc_detective.scan import Scan
    stop = threading.Event()
    a = Scan(stop=stop)
    a.menu_files = lambda rep, pictures=True: None
    a.args = lambda: type("A", (), {"imdb_dir": None})()
    monkeypatch.setattr(bdmenus, "menu_style", lambda root: {"menu": "HDMV"})
    monkeypatch.setattr(bdmenus, "crawlable", lambda style: True)
    monkeypatch.setattr(menus, "rapid_missing", lambda: False)
    monkeypatch.setattr(bdhdmv, "available", lambda: True)

    def reading(root, titles, out, log, progress=None, **k):
        progress("setup")
        stop.set()                              # (called off while it opens the disc)
        progress("start")
        pytest.fail("went on after being called off")
    monkeypatch.setattr(bdhdmv, "read", reading)
    rep = {"format": "Blu-ray", "path": "E:\\", "content_hash": "AB", "titles": []}
    with pytest.raises(menus.Cancelled):
        a.stakeout(rep, "vlc")
    assert not issubclass(menus.Cancelled, menus.Lost)


def test_an_extras_description_is_in_its_file_name_in_brackets():
    """A deleted scene with the words its menu prints under it (Chuck S2 D3's "Sc. 22" / "Big Mike talks to Herd."):
    its file is named with them in brackets, no full stop, as Plex shows it -- beside its episode, its file name
    first, or in its season's Deleted Scenes folder by its own name alone. None, the name alone."""
    name = naming.described("Sc. 22", "Big Mike talks to Herd.")
    assert name == "Sc. 22 (Big Mike talks to Herd)"
    episode = "Chuck {imdb-tt0934814}/Season 02/Chuck - s02e14 - Chuck Versus the Best Friend.mkv"
    assert naming.linked_dest(episode, name, "DeletedScene") == \
        "Chuck {imdb-tt0934814}/Season 02/Chuck - s02e14 - Chuck Versus the Best Friend - Sc. 22 (Big Mike talks to Herd)-deleted.mkv"
    assert naming.extra_dest({"type": "DeletedScene"}, name, None, {}, "Chuck {imdb-tt0934814}", 2) == \
        "Chuck {imdb-tt0934814}/Season 02/Deleted Scenes/Sc. 22 (Big Mike talks to Herd).mkv"
    assert naming.described("Making Of", "") == "Making Of" and naming.described("Morgan", "Date-crashes: again.") == "Morgan (Date-crashes - again)"


def test_a_known_films_stakeout_reads_with_its_peoples_names(monkeypatch):
    """The stakeout's dictionary, a disc known already: its film's people's words with the titles' (Enchanted's
    "Nathaniel", no well-known title's word: a name, not a misreading to read again); a disc not known yet, the
    titles' alone, no credits asked for."""
    from disc_detective.scan import Scan
    asked = []
    monkeypatch.setattr(core, "word_checker", lambda d: lambda w: w.lower() in {"revelation"})
    monkeypatch.setattr(core, "library_open", lambda *args: types.SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(core, "film_credits", lambda con, imdb_id, *a, **kw: asked.append(imdb_id) or
                        [("Timothy Spall", "Nathaniel", "actor")])
    args = types.SimpleNamespace(imdb_dir="d", offline=True, db=None, tmdb_key=None)
    known = Scan.crawl_words({"match": {"name": "Enchanted", "imdb_id": "tt0461770"}}, args)
    assert known("Nathaniel") and known("Revelation") and known("spall") and not known("Revelat")
    assert asked == ["tt0461770"]
    fresh = Scan.crawl_words({"status": "unidentified"}, args)
    assert not fresh("Nathaniel") and fresh("Revelation") and asked == ["tt0461770"]
    monkeypatch.setattr(core, "word_checker", lambda d: None)
    assert Scan.crawl_words({"match": {"imdb_id": "tt0461770"}}, args) is None
