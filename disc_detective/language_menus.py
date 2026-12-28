"""Language menus: a page that plays one scene in several languages (Harry Potter 1's Blu-ray, "Around the World:
Multilanguage Clip"), its buttons named by the language each title speaks where their own words don't read.

RapidOCR's English model reads Latin letters only, so 日本語, 中文, Ελληνικά and עברית come back as nothing or as
junk ("Sphere", "Aags"). A title's audio tracks say its language, so the button is named from them, but only on a page
whose other buttons already read as the languages their titles speak. Several signs together, never one alone.
"""
import re
import unicodedata

from . import core as di

# each language as it calls itself, as language menus print it (di.LANG_NAMES has the English names)
OWN_NAMES = {"en": "English", "es": "Español", "fr": "Français", "de": "Deutsch", "it": "Italiano", "ja": "日本語",
             "pt": "Português", "nl": "Nederlands", "zh": "中文", "ko": "한국어", "ru": "Русский", "pl": "Polski",
             "sv": "Svenska", "da": "Dansk", "no": "Norsk", "fi": "Suomi", "cs": "Čeština", "hu": "Magyar",
             "tr": "Türkçe", "th": "ไทย", "hi": "हिन्दी", "ar": "العربية", "he": "עברית", "el": "Ελληνικά",
             "ro": "Română", "uk": "Українська", "sk": "Slovenčina", "sl": "Slovenščina", "hr": "Hrvatski",
             "bg": "Български", "is": "Íslenska", "ca": "Català", "id": "Bahasa Indonesia", "ms": "Bahasa Melayu",
             "vi": "Tiếng Việt", "ta": "தமிழ்", "te": "తెలుగు"}
# other ways menus name a language ("in Slovak": Harry Potter 1's Slovensky button)
OTHER_FORMS = {"Slovensky": "sk", "Česky": "cs", "Castellano": "es", "Hellenika": "el"}
LANGUAGE_PEERS = 2      # buttons on one page read as the language their title speaks: then it's a language page
SAME_SCENE = 3          # seconds: a language page's titles are one scene, each as long as the others


def _key(text):
    """text as names are compared: lower case, no accents, letters only ("Español" and "Espanol" both "espanol")."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))
    return re.sub(r"[\W\d_]+", "", plain.lower())


NAME_CODES = {_key(n): code for names in (di.LANG_NAMES, OWN_NAMES) for code, n in names.items()}
NAME_CODES.update({_key(n): code for n, code in OTHER_FORMS.items()})


def language_named(name):
    """The language a button's name is (a code: "Deutsch", "German" -> "de"), or None: the whole name, nothing more."""
    return NAME_CODES.get(_key(name)) if name else None


def own_name(code):
    """A language's name as it calls itself (OWN_NAMES), else its English one, else None."""
    return OWN_NAMES.get(code) or di.LANG_NAMES.get(code)


def lone_language(langs):
    """The one language a title's audio speaks (codes, as scanned), or None: none, or more than one."""
    found = {x for x in langs or () if x}
    return found.pop() if len(found) == 1 else None


def name_language_buttons(found, spoken):
    """found (menus.menu_titles()) with a language page's buttons named by the language their title speaks.

    spoken: a title as found has it -> its audio languages (codes). A page is a language page when at least
    LANGUAGE_PEERS of its buttons read as a language name (English or its own) that their title alone speaks. On one,
    a button whose name isn't a language, whose title is as long as those (SAME_SCENE) and alone speaks a language no
    button of the page names, is named in that language's own words; a read one missing only its accents gets them
    ("Espanol" Español). What was read is kept ("read"), to show. Nothing else changes; as found with no such page.

    Example: Harry Potter 1's Blu-ray, 00009 read "Aags" speaks Japanese only: 日本語.
    """
    extras = list((found or {}).get("extras") or [])
    pages = {}
    for k, e in enumerate(extras):
        if e.get("page"):
            pages.setdefault(tuple(e["page"]), []).append(k)
    for ks in pages.values():
        for k, name in _page_names(extras, ks, spoken).items():
            e = extras[k]
            extras[k] = dict(e, name=name, read=e.get("read") or e["name"]) if e.get("name") else dict(e, name=name)
    return dict(found, extras=extras) if found and extras != list(found.get("extras") or []) else found


def _page_names(extras, ks, spoken):
    """{extra's place: new name} for one page's extras (places ks), as name_language_buttons promises; {} if it's
    not a language page."""
    own = {k: lone_language(spoken(extras[k]["title"])) for k in ks}
    said = {k: language_named(extras[k].get("name")) for k in ks}
    peers = [k for k in ks if said[k] and said[k] == own[k]]
    if len(peers) < LANGUAGE_PEERS:
        return {}
    lengths = sorted(extras[k].get("seconds") or 0 for k in peers)
    middle = lengths[len(lengths) // 2]
    named, out = {c for c in said.values() if c}, {}
    for k in ks:
        code = own[k]
        if k in peers:
            spelt = own_name(code)
            if spelt != extras[k]["name"] and _key(spelt) == _key(extras[k]["name"]):
                out[k] = spelt
        elif code and not said[k] and code not in named and own_name(code) and \
                abs((extras[k].get("seconds") or 0) - middle) <= SAME_SCENE:
            out[k] = own_name(code)
            named.add(code)
    return out
