"""Volume labels: season / disc / years / noise words / run-together words."""
import os

import pytest

from disc_detective.core import meta_title, parse_label, shorter_queries


@pytest.mark.parametrize("label, query, season, disc", [
    ("SMALLVILLE_SEASON_10_DISC_1", "Smallville", 10, 1),
    ("PRINCE_OF_EGYPT_UPB2", "Prince Of Egypt", None, None),
    ("AN_AMERICAN_TAIL_2", "An American Tail 2", None, None),
    ("WALLACE_AND_GROMIT", "Wallace And Gromit", None, None),
])
def test_labels(label, query, season, disc):
    p = parse_label(label)
    assert p["query"].lower() == query.lower()
    assert p["season"] == season and p["disc"] == disc


def test_the_end_of_a_discs_name_is_searched_without_it_too():
    """Fellowship of the Ring's extended UK Blu-ray, part 1 of 2 (2026-12-22): its name and label searched with
    "Ext Pt 1" on found nothing, and a "Ring" namesake won. A split disc may say "PT1", "PT. 1" or "Part One", and
    "Part 1" can be a film's own name (Deathly Hallows): the whole name is searched, and beside it the name with up to
    SHORTER_MOST words off its end, never ending on a small word."""
    assert shorter_queries(parse_label("FELLOWSHIP_OF_THE_RING_EXT_PT1")["query"]) == ["Fellowship Of The Ring"]
    assert shorter_queries("Fellowship Of The Ring Ext Pt1") == ["Fellowship Of The Ring Ext", "Fellowship Of The Ring"]
    p = parse_label(meta_title("THE LORD OF THE RINGS: THE FELLOWSHIP OF THE RING (EXT.) PT. 1"))
    assert p["query"] == "The Lord Of The Rings The Fellowship Of The Ring Ext Pt 1" and "part" not in p
    assert "The Lord Of The Rings The Fellowship Of The Ring" in shorter_queries(p["query"])
    assert shorter_queries("The Fellowship Of The Ring Part One")[-1] == "The Fellowship Of The Ring"
    assert parse_label("HARRY_POTTER_DEATHLY_HALLOWS_PART_1")["query"] == "Harry Potter Deathly Hallows 1"   # (its number kept)
    assert shorter_queries("Uncut Gems") == [] and shorter_queries("Psych") == []


def test_region_code_ends_the_title():
    """POCAHONTAS_USA_DES: what follows a region code is a release / edition code."""
    assert parse_label("Pocahontas_USA_DES")["query"] == "Pocahontas"
    assert parse_label("SHREK_UK_SE_D1")["query"] == "Shrek"
    assert parse_label("US")["query"] == "Us"                    # a region word on its own is the title


def test_short_trailing_code_is_only_a_fallback():
    p = parse_label("Pocahontas_DES")
    assert p["query"] == "Pocahontas Des" and p["short_query"] == "Pocahontas"
    assert parse_label("ICE_AGE_DS1")["query"] == "Ice Age"     # full query first; "Ice" only if nothing found
    assert parse_label("CARS_2").get("short_query") is None


def test_number_stuck_to_the_last_word():
    assert parse_label("SISTER_ACT2")["query"] == "Sister Act 2"
    assert parse_label("PRINCE_OF_EGYPT_UPB2")["query"] == "Prince Of Egypt"     # still a production code


def test_blu_ray_disc_number_and_trailing_codes():
    """PUSHING_DAISIES_S1_BD01_DIM1: BD01 is disc 1; what follows the season / disc marks is a code."""
    p = parse_label("PUSHING_DAISIES_S1_BD01_DIM1")
    assert (p["query"], p["season"], p["disc"]) == ("Pushing Daisies", 1, 1)
    p = parse_label("PUSHING_DAISIES_S1_BD01_DIM2")       # every disc of the set says BD01
    assert (p["query"], p["season"], p["disc"]) == ("Pushing Daisies", 1, 2)
    p = parse_label("STAR_TREK_TNG_S3_D2_WS")
    assert (p["query"], p["season"], p["disc"]) == ("Star Trek Tng", 3, 2)
    p = parse_label("PSYCH_S2_DVD3")
    assert (p["query"], p["season"], p["disc"]) == ("Psych", 2, 3)


def test_british_series_number_is_the_season():
    """SHERLOCK_SERIES_3_DISC_1 was read as "Sherlock Series" and found Sherlock Jr. (1924)."""
    p = parse_label("SHERLOCK_SERIES_3_DISC_1")
    assert (p["query"], p["season"], p["disc"]) == ("Sherlock", 3, 1)
    p = parse_label("DOCTOR_WHO_SERIES_1_D2")
    assert (p["query"], p["season"], p["disc"]) == ("Doctor Who", 1, 2)


@pytest.mark.parametrize("label,expected", [
    ("SHERLOCK_SERIES_THREE_DISC_1", ("Sherlock", 3, 1)),        # spelled-out number
    ("SMALLVILLE_SEASON_TWO_D3", ("Smallville", 2, 3)),
    ("SHERLOCK_SERIES_3", ("Sherlock", 3, None)),                 # the show's name comes first
    ("SERIES_7_THE_CONTENDERS", ("Series 7 The Contenders", None, None)),   # a film's title
    ("A_SERIES_OF_UNFORTUNATE_EVENTS", ("A Series Of Unfortunate Events", None, None)),
    ("THE_OFFICE_COMPLETE_SERIES_D4", ("The Office", None, 4)),
])
def test_series_means_season_only_on_a_tv_disc(label, expected):
    p = parse_label(label)
    assert (p["query"], p["season"], p["disc"]) == expected


def test_placeholder_labels_are_no_label():
    """LOGICAL_VOLUME_ID, BDROM, DVD_VIDEO: the authoring tool's default, not a title."""
    for raw in ("LOGICAL_VOLUME_ID", "BDROM", "DVD_VIDEO", "Untitled", "NEW VOLUME", "DISC1"):
        p = parse_label(raw)
        assert p["placeholder"] and p["query"] == "", raw
    assert not parse_label("SHREK_2").get("placeholder")
    assert parse_label("DISC_OF_THE_DEAD")["query"]          # a placeholder word inside a title is fine


def test_disc_metadata_names_lose_the_format():
    """The Blu-ray's own title says "Miracle Blu-ray™": the film is "Miracle"."""
    from disc_detective.core import meta_title
    assert meta_title("Miracle Blu-ray™") == "Miracle"
    assert meta_title("Cars Blu-ray Disc") == "Cars"
    assert meta_title("Avatar 4K Ultra HD") == "Avatar"
    assert meta_title("Shrek®") == "Shrek"
    assert meta_title("Blu-ray™") == ""                 # only the format: no name at all
    assert meta_title("The Dark Knight") == "The Dark Knight"


def test_cover_art_that_wont_decode_says_so():
    from disc_detective.core import status
    rep = {"label_parsed": parse_label("DVD_VIDEO"), "candidates": [], "search_queries": [], "discdb": {"hit": None},
           "cover": {"found": "JACKET_P/J00___5L.MP2", "image": None, "note": "couldn't decode it"}}
    assert "couldn't be decoded" in status(rep, None)


def test_a_dvds_cover_still_is_read_without_ffmpeg(tmp_path, monkeypatch):
    """A DVD's JACKET_P still (an MPEG-2 frame in a program stream, named .MP2): decoded by OpenCV, which comes
    with RapidOCR; no ffmpeg installed."""
    pytest.importorskip("cv2")
    import shutil
    from disc_detective import core, tools
    monkeypatch.setattr(tools, "which", lambda name: None)
    jp = tmp_path / "DVD" / "JACKET_P"
    jp.mkdir(parents=True)
    shutil.copy(os.path.join(os.path.dirname(__file__), "data", "jacket_still.mp2"), jp / "J00___5L.MP2")
    got = core.extract_cover(str(tmp_path / "DVD"), "DVD", str(tmp_path / "out"))
    assert got["image"] and got["note"] == ""
    from PIL import Image
    with Image.open(got["image"]) as im:
        assert im.size == (720, 480)
        r, g, b = im.convert("RGB").getpixel((360, 240))[:3]
        assert r > 150 and g < 80 and b < 80                # (the still's red)


def test_cover_text_is_read_as_phrases(tmp_path):
    """A menu-sized cover still: the title phrase comes back on its own, apart from the blurb."""
    import shutil
    from disc_detective.core import ocr
    PIL = pytest.importorskip("PIL")
    if not shutil.which("tesseract"):
        pytest.skip("no tesseract")
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (720, 480), "white")
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.load_default(size=40)
    except TypeError:
        pytest.skip("Pillow too old for a sized default font")
    d.text((60, 80), "KICK BACK", fill="black", font=font)
    d.text((60, 300), "bigger kicks", fill="black", font=ImageFont.load_default(size=22))
    path = str(tmp_path / "cover.png")
    im.save(path)
    assert "KICK BACK" in (ocr(path) or [])


def test_cover_lines_as_phrases():
    """A reader's lines (RapidOCR's, Windows') as cover phrases: a title stacked line on line,
    overlapping as stylized titles do, is one phrase (The Swan Princess's "the", "wan" inside the
    S, "princess"), the biggest lettering first; a blurb apart, and lines it's unsure of, left out."""
    from disc_detective.core import ocr_phrases
    lines = [("bigger kicks!", (60, 300, 200, 322), 0.95),
             ("the", (676, 953, 1187, 1219), 0.87), ("wan", (713, 1090, 1931, 1598), 0.9),
             ("princess", (537, 1397, 1954, 1875), 0.84), ("~", (10, 10, 20, 20), 0.3)]
    assert ocr_phrases(lines) == ["the wan princess", "bigger kicks"]
    assert ocr_phrases([]) == []
    # a banner about the packaging, right over the title, isn't joined to it (Spider-Man's)
    spidey = [("WIDESCREEN SPECIAL EDITION", (215, 53, 504, 66), 0.99), ("SPIDER-MAN", (215, 73, 505, 96), 0.95)]
    assert ocr_phrases(spidey) == ["SPIDER-MAN"]
    # a quote stacked under a blurb: the block, and each of its lines of two words or more (the
    # title is in one: 3 Ninjas Kick Back's); one word alone isn't offered (The Swan Princess's)
    ninjas = [("KICK BACK", (272, 135, 378, 159), 1.0), ("TumTum, Colt and Rocky", (392, 324, 491, 338), 0.99),
              ("an all-new adventure.", (397, 344, 486, 357), 0.94), ('"3 NINJAS KICK BACK', (375, 361, 503, 378), 0.97)]
    got = ocr_phrases(ninjas)
    assert got[0] == "KICK BACK" and "3 NINJAS KICK BACK" in got and "TumTum Colt and Rocky" in got
    assert ocr_phrases(lines) == ["the wan princess", "bigger kicks"]
    # small words alone are no title to search (Fellowship's thumbnail, its logo read as "The" and "Ring")
    logo = [("Ring", (100, 200, 400, 260), 0.9), ("The", (100, 40, 160, 60), 0.9)]
    assert ocr_phrases(logo) == ["Ring"]
    from disc_detective.core import packaging
    assert packaging("2-DISC COLLECTOR'S EDITION") and packaging("15th Anniversary Special Edition")
    assert not packaging("The Movie") and not packaging("Special Features") and not packaging("SPIDER-MAN")
