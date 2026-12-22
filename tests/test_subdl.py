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
