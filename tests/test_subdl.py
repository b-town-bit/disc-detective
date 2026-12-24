"""SubDL's subtitles found and fetched (subdl.py), its answers made up: nothing asked of the site."""
import io
import json
import urllib.error
import urllib.parse
import zipfile

import pytest

from disc_detective import subdl

KEY = "sekret-key-123"


@pytest.fixture
def site(monkeypatch):
    """SubDL standing in: answers(query) or answers(path) -> bytes or an exception; what's asked kept."""
    asked = []

    def serve(answers):
        def urlopen(req, timeout=None):
            parts = urllib.parse.urlsplit(req.full_url)
            query = dict(urllib.parse.parse_qsl(parts.query))
            asked.append((parts.netloc, parts.path, query))
            got = answers(parts.path, query)
            if isinstance(got, Exception):
                raise got
            return io.BytesIO(got if isinstance(got, bytes) else json.dumps(got).encode())
        monkeypatch.setattr(subdl.urllib.request, "urlopen", urlopen)
        return asked
    return serve


def zipped(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name.replace("__", "/") + ".srt", data)
        z.writestr("readme.txt", "visit us")
    return out.getvalue()


def test_a_film_is_found_by_imdb_then_tmdb_then_its_name_and_year(site):
    """Emma. (2020) has no IMDb id at SubDL: by TMDB's, or its name -- a film of that year only."""
    emma = {"imdb_id": "tt9214832", "tmdb_id": 556678, "name": "Emma.", "year": 2020}
    has = {"results": [{"year": 2020}], "subtitles": [{"url": "/subtitle/1-2.zip"}]}
    none = {"status": False, "error": "can't find movie or tv"}
    asked = site(lambda path, q: has if "tmdb_id" in q else none)
    assert subdl.listed(KEY, emma) == has["subtitles"]
    assert [sorted(set(q) & {"imdb_id", "tmdb_id", "film_name"}) for _h, _p, q in asked] == [["imdb_id"], ["tmdb_id"]]
    site(lambda path, q: has if "film_name" in q else none)
    assert subdl.listed(KEY, dict(emma, tmdb_id=None)) == has["subtitles"]
    site(lambda path, q: dict(has, results=[{"year": 1996}]) if "film_name" in q else none)
    assert subdl.listed(KEY, dict(emma, tmdb_id=None)) == []


def test_a_zips_subtitle_files_are_read_in_memory_with_the_key_in_the_link(site):
    """The key as SubDL's own links have it (as a header alone it met a browser check, 403); old files Western
    European; what isn't a subtitle file left out."""
    data = zipped(a="caf\u00e9".encode("cp1252"), sub__b="caf\u00e9".encode("utf-8-sig"))
    asked = site(lambda path, q: data)
    assert subdl.download(KEY, {"url": "/subtitle/12-34.zip?api_key=other"}) == {"a.srt": "caf\u00e9", "b.srt": "caf\u00e9"}
    assert asked == [("dl.subdl.com", "/subtitle/12-34.zip", {"api_key": KEY})]
    site(lambda path, q: b"Rar!\x1a\x07")
    assert subdl.download(KEY, {"url": "/subtitle/12-34.zip"}) == {}
    del asked[:]
    assert subdl.download(KEY, {"url": "https://elsewhere.example/x.zip"}) == {} and not asked


def test_a_refusal_says_why_and_never_the_key(site):
    """The day's allowance used up, or a wrong key: SubDL's own words; the address, key and all, in none of it."""
    import traceback
    body = io.BytesIO(json.dumps({"error": "daily_limit", "message": "Daily Limit"}).encode())
    site(lambda path, q: urllib.error.HTTPError("https://api.subdl.com/?api_key=" + KEY, 429, "x", {}, body))
    with pytest.raises(subdl.Refused) as got:
        subdl.listed(KEY, {"imdb_id": "tt1"})
    assert str(got.value) == "HTTP 429: Daily Limit"
    assert KEY not in "".join(traceback.format_exception(got.type, got.value, got.tb))
    site(lambda path, q: b"<html>")
    with pytest.raises(subdl.Refused):
        subdl.key_works(KEY)


@pytest.mark.parametrize("name, episodes", [
    ("Friends.S06E01.720p.BluRay.x264-PSYCHD.srt", (1,)), ("Friends S06E15-16 NTSC DD5.1 x264 MMI.srt", (15, 16)),
    ("friends.s6e24e25.srt", (24, 25)), ("Friends - 6x09 - The One.srt", (9,)), ("Friends.S05E01.srt", ()),
    ("Show.S06E01.1080p.srt", (1,)), ("Show S06E05 - 24 Hours.srt", (5,)), ("16x09.srt", ()), ("notes.srt", ())])
def test_a_files_name_says_its_episodes(name, episodes):
    """As the season packs on SubDL name them; a resolution or a number in the title isn't an episode."""
    assert subdl.file_episodes(name, 6) == episodes


def names(items):
    return [i["release_name"] for i in items]


def test_files_are_fetched_in_the_order_their_names_make_worth_it():
    """SubDL's own order put bad files first (2026-12-22, names from coverage.json): WALL·E's first is a commentary,
    Aladdin's list has Return of Jafar, Now You See Me 2's a lone CD1, Batman v Superman's the extras' lines. Those go after the rest; otherwise SubDL's
    order stands. Nothing dropped."""
    wall_e = [{"release_name": "WALL-E.2008.1080p.BluRay.x265-YAWNTiC_eng Commentary"},
              {"release_name": "WALL-E.2008.1080p.BluRay.x265-YAWNTiC_eng"},
              {"release_name": "WALL-E.2008.1080p.BluRay.x265-YAWNTiC_eng SDH", "hi": True}]
    assert names(subdl.ranked(wall_e, {"year": 2008})) == [wall_e[1]["release_name"], wall_e[2]["release_name"],
                                                           wall_e[0]["release_name"]]
    aladdin = [{"release_name": "Aladdin and the Return of Jafar (1994) [BluRay] [1080p] [YTS.AM]"},
               {"release_name": "Aladdin.1992.WEB-DL.DSNP"}, {"release_name": "Disney.Alladin.DVDRIP.XviD-RevoTT"}]
    assert names(subdl.ranked(aladdin, {"year": 1992}))[-1].startswith("Aladdin and the Return of Jafar")
    extras = [{"release_name": "BluRay EXTRAS"}, {"release_name": "Batman.v.Superman.Dawn.of.Justice.2016.1080p"}]
    assert names(subdl.ranked(extras, {"year": 2016}))[0] == extras[1]["release_name"]
    halves = [{"release_name": "Now.You.See.Me.2.2016.BDRip.XviD.CD1"}, {"release_name": "Now.You.See.Me.2.2016.BDRip.x264-SPARKS"}]
    assert names(subdl.ranked(halves, {"year": 2016})) == [halves[1]["release_name"], halves[0]["release_name"]]
    assert len(subdl.ranked(wall_e + aladdin, {"year": 2008})) == 6
    # a hearing-impaired file keeps its place: a disc's own English track is often one (Pocahontas' HI "DVD.US.Retail"
    # matched 100%, the plain file after it 87%; library run 2026-12-23)
    pocahontas = [{"release_name": "Pocahontas (1995) 10th.Anniversary.Edition.DVD.US.Retail", "hi": True},
                  {"release_name": "Pocahontas.1995.1080p.BluRay.x265-RARBG.en"}]
    assert names(subdl.ranked(pocahontas, {"year": 1995})) == names(pocahontas)
    runner = [{"release_name": "Blade.Runner.2049.1080p.BluRay"}, {"release_name": "Blade Runner 2049 2017 WEB-DL"}]
    assert subdl.score(runner[0], {"name": "Blade Runner 2049", "year": 2017}) == 0


def test_the_discs_cut_is_fetched_first_else_the_film_as_shown():
    """Fellowship's list starts with extended files: for a disc of the extended cut (its edition known) those first; a
    disc whose cut isn't known is most likely the film as shown, so a plain file first. A cut said another way ("EE",
    "director's cut" for "Director's Cut") is the same cut."""
    fotr = [{"release_name": "The Lord of the Rings - The Fellowship of the Ring 2001 EE (1080p x265 10bit Joy)"},
            {"release_name": "The.Lord.of.the.Rings.The.Fellowship.of.the.Ring.2001.EXTENDED.2160p.UHD.BluRay.x265"},
            {"release_name": "The.Lord.of.the.Rings.The.Fellowship.of.the.Ring.2001.WEBRip.Amazon"}]
    assert names(subdl.ranked(fotr, {"year": 2001}, {"cut": "Extended Edition"}))[:2] == names(fotr[:2])
    assert names(subdl.ranked(fotr, {"year": 2001}))[0] == fotr[2]["release_name"]
    giant = [{"release_name": "The Iron Giant Signature Edition 1999 1080p WEB-DL DD5.1 H.264-HogHug"},
             {"release_name": "The.iron.giant.1999.directors.cut.bluray.ac3.x264-etrg-1"},
             {"release_name": "The.Iron.Giant.1999.1080p.BluRay.H264.AAC-RARBG"}]
    assert names(subdl.ranked(giant, {"year": 1999}, {"cut": "Director's Cut"}))[0] == giant[1]["release_name"]
    assert subdl.cut_mark("Theatrical Edition") == "theatrical" and subdl.cut_mark("Special Edition") is None


def test_a_running_time_in_a_name_or_a_dvd_source_says_how_alike_a_file_is():
    """Some names give the running time of what they were timed to (Now You See Me 2's "(2.09.14 runtime)", Iron
    Giant's "[01.26.32, 2.53 GiB]", WALL·E's "1h.38m.25s"): one the disc's film runs (or at PAL speed) is that cut,
    fetched first (at the other speed, less: test_a_running_time_at_the_other_speed...). A file made from a DVD matched Blu-ray discs worse than Blu-ray or web ones (the Plex cache,
    2026-12-23): for a Blu-ray it goes after them; for a DVD it's as good as any."""
    assert subdl.runtime_in("Now.You.See.Me.2.2016.2160p.4K.BluRay.x265.10bit.AAC5.1-[YTS.MX] (2.09.14 runtime).en") == 7754
    assert subdl.runtime_in("The.Iron.Giant.1999.720p.WEB-DL.H264-CtrlHD [01.26.32, 2.53 GiB]") == 5192
    assert subdl.runtime_in("WALL-E(2008)CriterionUHDBluRay1h.38m.25sNo-SDH") == 5905
    assert subdl.runtime_in("Now.You.See.Me.2.2016.BDRip.x264.AC3.5.1-SPARKS") is None
    giant = [{"release_name": "The.Iron.Giant.1999.1080p.BluRay.H264.AAC-RARBG"},
             {"release_name": "The.Iron.Giant.1999.720p.WEB-DL.H264-CtrlHD [01.26.32, 2.53 GiB]"}]
    assert names(subdl.ranked(giant, {"year": 1999}, {"seconds": 5200}))[0] == giant[1]["release_name"]
    assert names(subdl.ranked(giant, {"year": 1999}, {"seconds": 5200 / (25 / 23.976)}))[0] == giant[1]["release_name"]
    assert names(subdl.ranked(giant, {"year": 1999}, {"seconds": 6000})) == names(giant)     # (another cut: no help)
    dvd = [{"release_name": "Aladdin.1992.DVDRip.XviD-Stealthmaster"}, {"release_name": "Aladdin.1992.WEB-DL.DSNP"}]
    assert names(subdl.ranked(dvd, {"year": 1992}, {"format": "Blu-ray"})) == names(dvd[::-1])
    assert names(subdl.ranked(dvd, {"year": 1992}, {"format": "DVD"})) == names(dvd)


def test_a_running_time_at_the_other_speed_counts_only_the_way_the_disc_plays_and_less_than_its_cut():
    """The Iron Giant Blu-ray's Signature Edition (1:29:59, film speed): SubDL's CtrlHD file says "[01.26.32]", the
    theatrical cut, which at PAL speed would be the Signature's length (the cuts are 3.7% apart, PAL 4.3%). It ranked
    first, above the files named "Signature", and was the theatrical (iron_giant_cuts, 2026-12-24). A length only at
    the other speed counts less than the disc's cut named, and only the way the disc's speed allows: a PAL copy's for
    a film-speed disc, the film's for a PAL disc; a name saying PAL makes a PAL copy's length count in full."""
    ctrl = "The.Iron.Giant.1999.720p.WEB-DL.H264-CtrlHD [01.26.32, 2.53 GiB]"
    giant = [{"release_name": ctrl}, {"release_name": "The.Iron.Giant.1999.1080p.BluRay.H264.AAC-RARBG"},
             {"release_name": "The Iron Giant Signature Edition 1999 1080p WEB-DL DD5.1 H.264-HogHug"}]
    signature = {"cut": "Signature Edition", "seconds": 5398.6, "pal": False, "format": "Blu-ray"}
    assert names(subdl.ranked(giant, {"year": 1999}, signature))[0] == giant[2]["release_name"]
    assert subdl.length_score(ctrl, signature) == subdl.OTHER_SPEED_SCORE
    assert subdl.length_score(ctrl, {"seconds": 5199.1}) == subdl.SAME_LENGTH_SCORE          # (the theatrical disc's)
    pal_dvd = "The.Iron.Giant.1999.PAL.DVD [01.26.32]"
    assert subdl.length_score(pal_dvd, signature) == subdl.SAME_LENGTH_SCORE                # (said so: a PAL copy's)
    assert subdl.length_score(ctrl, dict(signature, pal=True)) == 0                         # (a PAL disc runs shorter)
    film = "The.Iron.Giant.1999.1080p.BluRay [01.33.50]"                                   # (5630 s: 5399 at PAL speed)
    assert subdl.length_score(film, dict(signature, pal=True)) == subdl.OTHER_SPEED_SCORE
    assert subdl.length_score(film, signature) == 0
    assert subdl.length_score("The.Iron.Giant.1999.PAL [01.33.50]", dict(signature, pal=True)) == 0
    assert subdl.length_score(ctrl, dict(signature, pal=None)) == subdl.OTHER_SPEED_SCORE   # (speed unknown: either)
    assert subdl.length_score(film, dict(signature, pal=None)) == subdl.OTHER_SPEED_SCORE
