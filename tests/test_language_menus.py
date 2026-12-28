"""A language page's unread buttons named by their titles' audio (disc_detective/language_menus.py)."""
from disc_detective import language_menus, scan

CLIP = 64.2     # (Harry Potter 1's Blu-ray: one scene, 64 s, in eight languages)
PAGE = ["bd", 2, 1]
# (what its buttons read as, and what each title speaks: Japanese, Chinese, Greek and Hebrew don't read)
HP1 = [("00007.mpls", "English", "en"), ("00008.mpls", "Slovensky", "sk"), ("00009.mpls", "Aags", "ja"),
       ("00010.mpls", "Sphere", "zh"), ("00011.mpls", "Espanol", "es"), ("00012.mpls", "EMλην", "el"),
       ("00013.mpls", "Deutsch", "de"), ("00014.mpls", None, "he")]


def found_of(rows, extra=()):
    extras = [{"title": t, "name": n, "page": PAGE, "seconds": CLIP} for t, n, _ in rows] + list(extra)
    return {"extras": extras}


def speaks(rows, more=None):
    langs = {t: [c] for t, _, c in rows}
    langs.update(more or {})
    return lambda t: langs.get(t, [])


def names(found):
    return {e["title"]: e["name"] for e in found["extras"]}


def test_a_language_pages_unread_buttons_are_named_by_their_titles_audio():
    """Harry Potter 1's Blu-ray: 日本語, 中文, Ελληνικά and עברית read as "Aags", "Sphere", "EMλην" and nothing
    (RapidOCR reads Latin letters only); the page's other buttons read as the languages their titles speak, and each
    title has one audio language, so those four are named by it. "Espanol" gets its accent; what was read is kept."""
    got = language_menus.name_language_buttons(found_of(HP1), speaks(HP1))
    assert names(got) == {"00007.mpls": "English", "00008.mpls": "Slovensky", "00009.mpls": "日本語",
                          "00010.mpls": "中文", "00011.mpls": "Español", "00012.mpls": "Ελληνικά",
                          "00013.mpls": "Deutsch", "00014.mpls": "עברית"}
    read = {e["title"]: e.get("read") for e in got["extras"]}
    assert read["00009.mpls"] == "Aags" and read["00011.mpls"] == "Espanol" and read["00014.mpls"] is None


def test_other_buttons_on_a_language_page_keep_their_names():
    """The same page's other extras (a deleted scene, a trailer) aren't renamed, even unread: their titles aren't as
    long as the language clips, or speak a language a button already names, or more than one."""
    other = [{"title": "00001.mpls", "name": "Sphere", "page": PAGE, "seconds": 984.0},
             {"title": "00015.mpls", "name": None, "page": PAGE, "seconds": CLIP},
             {"title": "00016.mpls", "name": "Junk", "page": PAGE, "seconds": CLIP}]
    got = language_menus.name_language_buttons(found_of(HP1, other), speaks(
        HP1, {"00001.mpls": ["pt"], "00015.mpls": ["en"], "00016.mpls": ["it", "fr"]}))
    assert {t: names(got)[t] for t in ("00001.mpls", "00015.mpls", "00016.mpls")} == \
        {"00001.mpls": "Sphere", "00015.mpls": None, "00016.mpls": "Junk"}


def test_no_language_page_without_two_buttons_reading_as_their_audio():
    """One button that happens to read as a language isn't a language page: nothing is renamed (as found). Nor are
    buttons read as languages their titles don't speak (a dub menu's audio isn't the language named)."""
    one = HP1[:1] + [("00009.mpls", "Aags", "ja")]
    assert language_menus.name_language_buttons(found_of(one), speaks(one)) == found_of(one)
    wrong = [("00007.mpls", "English", "fr"), ("00013.mpls", "Deutsch", "fr"), ("00009.mpls", "Aags", "ja")]
    assert names(language_menus.name_language_buttons(found_of(wrong), speaks(wrong)))["00009.mpls"] == "Aags"


def test_language_names_are_read_in_english_or_their_own_words():
    """A button's whole name is the language: its own name, its English one or another form ("Slovensky"), accents
    or none; a longer name isn't."""
    assert [language_menus.language_named(n) for n in ("Deutsch", "German", "Slovensky", "Espanol", "Ελληνικά",
                                                       "English Trailer", None)] == \
        ["de", "de", "sk", "es", "el", None, None]


def test_slovak_audio_is_read_as_slovak():
    """Harry Potter 1's Slovak clip says "slk"; the code table had no entry, so the title spoke "slk", no language."""
    from disc_detective import core
    assert core._bd_lang(b"slk") == "sk" and core.LANG_NAMES[core._bd_lang(b"slk")] == "Slovak"


def test_a_scans_labels_name_a_language_page_by_its_audio():
    """Through the scan's labelling (scan.detected_for), the unread Japanese clip is labelled 日本語."""
    titles = [{"id": t, "role": "extra", "duration": CLIP, "audio": [{"lang": c}]} for t, _, c in HP1]
    labels = scan.detected_for({"titles": titles, "labels": {}}, found_of(HP1))
    assert labels["00009.mpls"]["title"] == "日本語"
