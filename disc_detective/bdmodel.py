"""The middle piece every Blu-ray menu-file reader fills and the namer that reads it: the disc's playlists and
their pieces, a menu model's entries made into titles (model_entries: names, kinds, ads, language copies), the words
a menu's setting buttons and playlist names use, and the menu project's labels (project_labels: what each playlist
is called and what kind of title it is, from the model alone). Knows no menu family's files."""
import os
import re
import struct

from .i18n import N_log
from .kinds import Role, Type

READER = N_log("the menu files' titles")


LENGTH_FIT = 0.02        # a name's running time within this of its playlist's (and 2 s) is its


TABLE_FIT = 5.0          # seconds: a runtime on a button this near its playlist's length is its (or 2% of it)


_NAME_NOISE = {"text", "pos", "title", "the", "and", "of", "pu", "bpu", "eng", "en", "n", "s", "a"}


def _words_of(name):
    """A name's words, lower case: "BuzzMission" -> {"buzz", "mission"}; "buzz_logs_text" -> {"buzz", "logs"}."""
    parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name or "")
    return {p.lower() for p in parts} - _NAME_NOISE


PAGE_SETTINGS = {"audio": "audio", "subtitle": "subtitles", "language": "language"}   # a page's word -> its setting


def _page_setting(word):
    """The setting a page named by this word sets ("audio", "subtitles" -> "subtitles"), or None."""
    w = (word or "").lower()
    return next((setting for start, setting in PAGE_SETTINGS.items() if w.startswith(start)), None)


def language_copies(titles, pl_dir, spoken=None, playlist=None):
    """A menu's extras with each one's copies in other languages ("copies": [{"num", "language"}], model_entries'):
    a copy the same clip lengths, one for one in order, with no audio language in common, and no words of its own
    but its original's -- Aladdin's Song Selection: 720 to 727 French and Spanish, 710 to 717 English, each song
    its own clips. The original the one in the film's language (spoken: "English"), else the first. Its language
    its audio's ("French, Spanish": one copy for the menus' two). titles: model_entries' titles, copies taken out.
    playlist: a playlists() already made for this reading, shared (else pl_dir's read here)."""
    from . import core
    code = core.language_code(spoken)
    playlist = playlist or _playlists_in(pl_dir)

    def read(num):
        """A playlist's clip lengths (whole seconds) and its audio languages, in order: (lengths, languages);
        None when it can't be read."""
        p = playlist(num)
        if p is None:
            return None
        langs = [a.get("lang") for a in p["video"].get("audio") or [] if a.get("lang")]
        return tuple(round((b - a) / 45000) for _c, a, b in p["items"]), list(dict.fromkeys(langs))
    seen = {t["num"]: read(t["num"]) for t in titles if t["kind"] == "extra"}
    gone, copies = set(), {}
    for t in titles:
        mine = seen.get(t["num"])
        if not mine or t["num"] in gone or not mine[0] or (code and code not in mine[1]):
            continue
        for u in titles:
            theirs = seen.get(u["num"])
            if u is t or u["num"] in gone or u["num"] in copies or not theirs or theirs[0] != mine[0] or \
                    set(theirs[1]) & set(mine[1]) or not theirs[1] or (u.get("words") or t.get("words")) != t.get("words"):
                continue
            names = [core.LANG_NAMES.get(c) for c in theirs[1]]
            if all(names):
                gone.add(u["num"])
                copies.setdefault(t["num"], []).append({"num": u["num"], "language": ", ".join(names)})
    return [dict(t, copies=(t.get("copies") or []) + copies[t["num"]]) if t["num"] in copies else t
            for t in titles if t["num"] not in gone]


# ---- the middle piece: what any menu's files say, in one shape (a menu model), made into the menu project's
# entries for project_labels -- each reader only finds it (code_table_film, layout_film) ----

def playlists(root):
    """A disc's playlists, each read and parsed once however many ask (a reader's clips, lengths, pieces, ads and
    copies): by its number, core.parse_mpls's dict, or None for one that can't be read. Made for one reading of a
    disc's menus, never kept past it: another disc in the same drive has other playlists. (Toy Story's code table
    opened each playlist up to three times, 506 opens: file_reader_timing.)"""
    return _playlists_in(os.path.join(root, "BDMV", "PLAYLIST"))


def _playlists_in(pl_dir):
    """playlists() of a PLAYLIST folder itself."""
    from . import core
    read_pl = {}

    def playlist(num):
        """Playlist num's parsed file (core.parse_mpls), each read once; None when missing or unreadable."""
        if num not in read_pl:
            try:
                with open(os.path.join(pl_dir, "%05d.mpls" % num), "rb") as fh:
                    read_pl[num] = core.parse_mpls(fh.read())
            except (OSError, ValueError, KeyError, IndexError, struct.error):
                read_pl[num] = None
        return read_pl[num]
    return playlist


def playlist_readers(root, playlist=None):
    """A disc's playlists' clips and lengths: (clips, length) -- by its number, its clips ["00016"] and its running
    time, s (0 for one not read). playlist: a playlists() already made for this reading, shared."""
    playlist = playlist or playlists(root)
    return (lambda num: [c for c, *_ in (playlist(num) or {}).get("items") or []],
            lambda num: (playlist(num) or {}).get("duration") or 0)


def playlist_pieces(root, playlist=None):
    """A disc's playlists' pieces: by its number, [(clip, in, out)] -- which part of each clip it plays (45 kHz
    ticks); [] for one not read. playlist: a playlists() already made for this reading, shared."""
    playlist = playlist or playlists(root)
    return lambda num: [tuple(x[:3]) for x in (playlist(num) or {}).get("items") or []]


MENU_CARD_MAX = 10       # s: a title a button plays shorter than this is a card, not an extra (core.PART_MIN)


PIECE_BUMPER = 2         # s: a piece this short in a playlist is a bumper or a gap, not a piece of what it plays


def model_entries(model, clips, read=None, crops=None, length=None, pieces=None):
    """A disc's menus as its files say, in one shape, made into (entries, texts), the shape of menu_project() and
    menu_texts(), for project_labels; ([], {}) with nothing but the film (and none of the menu's own). model:
      "film": {"num", "spoken"?, "audio"?, "seconds"?} (or None) -- the film, its language and the audio stream (from 1) the
        menu plays, its running time as the files give it;
      "versions": [{"num", "language", "spoken"?, "audio"?}] -- the film in the menu's other languages;
      "ready": [entry] -- entries a reader made itself (Finding Nemo's played ads);
      "titles": [{"num", "kind": "extra" or "ad", "words"?, "picture"?, "under"?, "played"?, "copies"?}] -- what its
        buttons play: its button's words (or its picture, read: read), the words of the button opening its page
        (under), each copy in another language ({"num", "language"}: the same button in that language's menu).
        As the reader has it, too: its own entry name ("name": "SF_The_Millennium_Bridge", a name for the namer
        where its words aren't read), running time and frame rate ("seconds", "fps"), the runtime its button shows
        where the code links it ("shown": a check, said in its note where it's off), its words its authors' notes
        ("named"), whether it's a Play All ("whole": its own reading, not its clips'), and a Play All's words kept
        as its name ("text_whole");
      each title's "notes" too, where its files say something of it beside its button (menutree's notes' texts:
        its reading put right by them, menunotes.hinted);
      "machinery": [(num, word)] -- the menu's own: its logo, a warning, a card, set-up pictures, its menu.
    clips: a playlist's clips, by its number. An extra whose clips are all other extras', two or more of them whole
    in it, or its button saying "Play All", the menus' Play All (Toy Story 2's 378: 375, 376 and 377 back to back);
    an extra with no words or name of its own, yours to name. pieces: a playlist's pieces, by its number
    (playlist_pieces'): another extra whole in it only when each of its pieces is one of this one's (no bumpers:
    Robin Hood's songs, each its own part of the film's clip, none another's Play All). length: a playlist's running time, by its number: a
    title shorter than MENU_CARD_MAX the menu's own card (The Great Mouse Detective's 8-second "Info"). crops: each
    named title's button picture ({"00251.mpls": image})."""
    from . import menunotes
    entries, texts = [], {}
    pl = lambda num: "%05d.mpls" % num
    film = model.get("film")
    if film:                     # (none named: its extras alone, as Enchanted's notes would give them without one)
        entries.append(dict({"name": "FPL_MainFeature", "playlist": pl(film["num"]), "fps": None,
                             "seconds": film.get("seconds")}, **{k: film[k] for k in ("spoken", "audio") if film.get(k)}))
    for v in model.get("versions") or ():
        entries.append(dict({"name": "FPL_Feature_%05d" % v["num"], "playlist": pl(v["num"]), "fps": None,
                             "seconds": None, "language": v["language"]},
                            **{k: v[k] for k in ("spoken", "audio") if v.get(k)}))
    entries.extend(model.get("ready") or ())
    machinery = list(model.get("machinery") or ())
    titles = []
    for t in model.get("titles") or ():
        if length is not None and t["kind"] == "extra" and 0 < (length(t["num"]) or 0) < MENU_CARD_MAX:
            # (a card, however its button reads -- "Info": the menu's own, its copies too)
            machinery += [(t["num"], "card")] + [(c["num"], "card") for c in t.get("copies") or ()]
            continue
        titles.append(t)
    for t in titles:
        if not t.get("words") and t.get("picture") is not None and read:
            t["words"] = read(t["picture"]) or None
        # (put right by what the files say of it beside its button: menutree's notes -- test_a_titles_notes_put_its_
        # reading_right_never_naming_it)
        t["words"] = menunotes.hinted(t.get("words"), t.get("notes"))
        if t.get("picture") is not None and crops is not None and menus_nice(t.get("words")):
            crops[pl(t["num"])] = t["picture"]
    of = {t["num"]: clips(t["num"]) for t in titles if t["kind"] == "extra"}
    unders = {t["num"]: t.get("under") for t in titles}
    own_fields = lambda t: {k: t[k] for k in ("seconds", "fps", "shown", "trail") if k in t}
    for t in titles:
        num = t["num"]
        if t["kind"] == "ad":
            entries.append(dict({"name": t.get("name") or "SF_Sneak_Peeks_%05d" % num, "playlist": pl(num), "fps": None,
                                 "seconds": None}, **own_fields(t),
                                **({"under": t["under"]} if t.get("under") else {}),
                                **({"played": True} if t.get("played") else {})))
            continue
        own = of[num]
        name = menus_nice(t.get("words"))      # (a "Play": named by its page in the namer, menus.name_extras)
        if "whole" in t:
            whole = bool(t["whole"])
        else:
            # (a Play All: all its clips other extras', two or more of them whole in it -- 3-D Visualization's, some
            # of its pieces two clips; or its button says so, more words or not: Toy Story's "Play All With Intro")
            others = [cs for o, cs in of.items() if o != num and cs]
            if pieces is not None:
                main = lambda o: {p for p in pieces(o) if p[2] - p[1] > PIECE_BUMPER * 45000}
                inside = sum(1 for o, cs in of.items() if o != num and cs and main(o) and main(o) <= set(pieces(num)))
            else:
                inside = sum(1 for cs in others if set(cs) <= set(own))
            whole = len(own) > 1 and set(own) <= {c for cs in others for c in cs} and inside >= 2
            whole = whole or bool(name and menus_play_all(name))
        if name and (not whole or t.get("text_whole")):
            texts[pl(num)] = name
        heading = menus_nice(t.get("under"))
        # (no button of its own, a Play All its page's list leaves out -- Toy Story 2's Publicity: the heading its
        # pieces, the extras whose clips it plays, all share)
        shared = {unders.get(o) for o, cs in of.items() if o != num and cs and set(cs) <= set(own)} if whole else set()
        heading = heading or (menus_nice(shared.pop()) if len(shared) == 1 else "")
        entries.append(dict({"name": t.get("name") or ("SF_Play_All_%05d" if whole else "SF_Extra_%05d") % num,
                             "playlist": pl(num), "fps": None, "seconds": None}, **own_fields(t),
                            **({} if whole or name or t.get("name") else {"unnamed": True}),
                            **({"named": t["words"] if t["named"] is True else t["named"]} if t.get("named") else {}),
                            # (a Play All's button words, for the namer with its heading: "Story With Intro")
                            **({"said": t["words"]} if whole and t.get("words") and not t.get("text_whole") else {}),
                            # (the button opening its page: "Sneak Peeks" its ads, "Deleted Scenes" its kind)
                            **({"under": heading} if heading else {})))
        for c in t.get("copies") or ():
            # (the same button in another language's menu, its own playlist: that title in that language, aside as
            # the film's dubs are)
            entries.append(dict(entries[-1], name=("SF_Play_All_%05d" if whole else "SF_Extra_%05d") % c["num"], playlist=pl(c["num"]),
                                spoken=c["language"], language=c["language"], copy_of=pl(num)))
            if name and not whole:
                texts[pl(c["num"])] = name
    # (a film and the menu's own, no titles looked for: kept -- The Dark Knight's onQ table, its Japanese copy's film
    # and a 6-minute warning; test_a_film_and_the_menus_own_alone_are_kept)
    if len(entries) < 2 and (model.get("titles") or not (film and machinery)):
        if model.get("titles"):
            # (the reader found titles, none kept: say why -- Enchanted's copy, its playlists cut to 1 s, every
            # title a card; test_titles_a_reader_found_but_none_kept_are_logged_with_why)
            from .bdfiles import nothing_read
            found = len(model["titles"])
            cards = sum(1 for _num, word in machinery if word == "card")
            why = (N_log("every title found ({found}) shorter than a menu card ({seconds} s)") if cards >= found else
                   N_log("too few titles kept to read the menus by ({found} found)"))
            nothing_read(READER, why, theirs=True, found=found, seconds=MENU_CARD_MAX)
        return [], texts
    have = {e["playlist"] for e in entries}
    for num, word in machinery:
        # (never an extra; the scan's, as it is)
        if pl(num) not in have:
            have.add(pl(num))
            entries.append({"name": "TMPL_%05d" % num, "playlist": pl(num), "fps": None, "seconds": None,
                            "machinery": word})
    return entries, texts


AD_COPY_FIT = 0.5          # s: an ad's copy in another language as long as it (Finding Nemo's 85.1 s each)


def _played_ads(played, film_lang, clips, table, playlist):
    """The ads a button plays one after another, a list per language (code_names' played: Finding Nemo's "Sneak
    Peeks", the button its Play All, no playlist of its own): {playlist number: its entry}, each under the
    button's words. The list for the film's language (film_lang; or the one for any other language) the ads'
    own; an ad in another language's list as long as one of those (AD_COPY_FIT), each the only such in both, that
    ad in that language ("spoken": aside as the film's dubs are) -- the same trailer, its title cards that
    language's, a clip of its own. One every list has is one copy for all. A playlist of the disc's table (table)
    playing the same clips as an ad that ad too (Finding Nemo's 274, played before the menu, its 277). playlist:
    the reading's playlists()."""
    from . import menus

    def secs(num):
        return (playlist(num) or {}).get("duration")
    near = lambda a, b: secs(a) is not None and secs(b) is not None and abs(secs(a) - secs(b)) <= AD_COPY_FIT
    out = {}
    for words, lists in played.items():
        if not menus._ad_text(words):
            continue
        main_key = None if None in lists else film_lang
        main = lists.get(main_key)
        if not main:
            continue
        shared = set.intersection(*(set(v) for v in lists.values()))
        spoken = {}
        for key, nums in lists.items():
            if key == main_key or not key:
                continue
            own = [p for p in nums if p not in shared and p not in main]
            mains = [m for m in main if m not in shared]
            for p in own:
                fits = [m for m in mains if near(m, p)]
                if len(fits) == 1 and [q for q in own if near(q, fits[0])] == [p]:
                    spoken[p] = {"spoken": key, "language": key, "copy_of": "%05d.mpls" % fits[0]}
                    if film_lang:
                        spoken.setdefault(fits[0], {"spoken": film_lang})
        for key in [main_key] + [k for k in lists if k != main_key]:
            for num in lists[key]:
                out.setdefault(num, {"name": "SF_Sneak_Peeks_%05d" % num, "playlist": "%05d.mpls" % num, "fps": None,
                                     "seconds": None, "under": words, "played": True, **spoken.get(num, {})})
    listed = set(out)
    for num in table:
        own = clips(num)
        twin = next((p for p in listed if own and clips(p) == own), None) if num not in out else None
        if twin is not None:
            out[num] = dict(out[twin], name="SF_Sneak_Peeks_%05d" % num, playlist="%05d.mpls" % num)
    for num in set(out) - listed:
        # (a copy's twin a copy of its original's twin: Finding Nemo's 275, before the menu, of 274, not 277)
        of = out[num].get("copy_of")
        mates = [q for q in set(out) - listed if of and clips(q) == clips(int(of[:5]))] if of else []
        if len(mates) == 1:
            out[num]["copy_of"] = "%05d.mpls" % mates[0]
    return out


def menus_play_all(text):
    """Whether a button's words say "Play All" (menus.PLAY_ALL_RE)."""
    from . import menus
    return bool(menus.PLAY_ALL_RE.search(text or ""))


def menus_ad_text(text):
    """Whether words are an ad's ("Sneak Peeks", "Next Preview": menus._ad_text)."""
    from . import menus
    return menus._ad_text(text)


def menus_nice(text):
    """A button's words as a name (menus.nice_name), "" for none."""
    from . import menus
    return menus.nice_name(" ".join((text or "").split())) if text else ""


def project_pieces(titles, labels):
    """Named titles that are pieces of another named one: {piece: whole}. A whole plays nothing
    but the pieces' own clips, each exactly (Muppets from Space's "This Elevator is Going Down":
    "This Elevator 1", "2" and "3" back to back; its Play All strings the pieces together, its
    menu lists the whole). Ripping both saves it twice: the pieces are pieces."""
    by = {t["id"]: t for t in titles}
    clips = lambda t: [c for c in re.split(r"[,\s]+", (t or {}).get("clip_list") or (t or {}).get("clips") or "") if c]
    single = {}                         # {its one clip: the named title that's only that}
    for tid in labels:
        cs = clips(by.get(tid))
        if len(cs) == 1:
            single.setdefault(cs[0], tid)
    out = {}
    for tid in labels:
        cs = clips(by.get(tid))
        parts = [single.get(c) for c in cs]
        if len(cs) < 2 or not all(parts) or tid in parts:
            continue
        # (and as long as they are together: the same stretch of each clip)
        if abs(sum(by[p].get("duration") or 0 for p in parts) - (by[tid].get("duration") or 0)) <= 1.0:
            for p in parts:
                out[p] = tid
    return out


def project_play_alls(titles, entries):
    """The titles the menu project calls a Play All ("SF_Play_All": Muppets from Space's outtakes,
    one after another), its running time its playlist's: play-alls, not extras of their own."""
    by = {t["id"]: t for t in titles}
    return [e["playlist"] for e in entries if re.search(r"play[ _]?all", e["name"], re.I) and e["playlist"] in by
            and (e["seconds"] is None or       # (a menu template's: no running time, its playlist by number)
                 abs((by[e["playlist"]].get("duration") or 0) - e["seconds"]) <= max(2.0, LENGTH_FIT * e["seconds"]))]


def _joined_lines(text):
    """A menu text's lines as one ("Expectorating\\nExtraterrestrials": "Expectorating Extraterrestrials"), a line
    ending "-" run on; a space kept inside quotes dropped ('"Shining Star "': '"Shining Star"')."""
    joined = ""
    for x in (x.strip() for x in text.split("\n") if x.strip()):
        joined = joined + x if joined.endswith("-") or not joined else joined + " " + x
    return re.sub(r'"\s*([^"]*?)\s*"', r'"\1"', joined)


def nice(name):
    """A project name as a title: "SF_Cardshark_Serenade" -> "Cardshark Serenade"."""
    rest = re.sub(r"^(?:F?PL_|SF_)", "", name)
    rest = re.sub(r"\s+", " ", rest.replace("_", " ")).strip()
    return rest


def project_labels(titles, entries, film=None, known_film=None, texts=None):
    """The menu project's word on each title (the shape of core.get_labels: {"00745.mpls":
    {"type", "title", "note"}}), as Detect titles' labels are for a DVD: waiting for you in Edit
    titles. Only a name whose running time is its playlist's (LENGTH_FIT). The film
    ("FPL_MainFeature") a main movie (its region copies, the scan's duplicates, left be); a menu
    template, a Play All: nothing (the scan has them); "Previews", or a film other than this
    one (known_film: core.known_film; film, this disc's film's name): an ad; a trailer of this
    film: Trailer; the rest extras by their names (Muppets from Space's 26 outtakes, which the
    scan, by length alone, took for junk)."""
    from collections import Counter
    from . import menus
    from .core import AD_RE
    by = {t["id"]: t for t in titles}
    plain = lambda s: " ".join(re.findall(r"[a-z0-9]+", (s or "").lower()))
    # (another film's name isn't enough: Muppets from Space's outtakes are called "Eyes Wide Shut"
    # and "The Return". Its ads are at a film's frame rate, its own extras not: Smurfs, Zoo at
    # 23.976 among outtakes at 29.97. All at one rate: no ads by name)
    rates = Counter(e["fps"] for e in entries if e["name"].startswith("SF_"))
    usual = rates.most_common(1)[0][0] if rates else None
    out, extras = {}, []
    for e in entries:
        t = by.get(e["playlist"])
        if not t:
            continue
        # a name whose running time isn't its playlist's: not trusted, but for an ad (hidden, never ripped
        # unless ticked: Muppets from Space's "SF_Previews", 197 s for its two previews' 116) and a trailer
        # whose time in the project can't be one (its "SF_Teaser_Trailer", 1 s for 59): yours to confirm
        # (no running time given -- a menu template's, its playlist by number -- nothing to doubt)
        off = e["seconds"] is not None and abs((t.get("duration") or 0) - e["seconds"]) > max(2.0, LENGTH_FIT * e["seconds"])
        if off and not (AD_RE.search(nice(e["name"])) or
                        (e["seconds"] < BROKEN_LENGTH and re.search(r"\btrailer\b|\bteaser\b", nice(e["name"]), re.I))):
            continue
        # (the menu's own words when its code has them, texts: menu_texts(); else the project's name)
        name, word = nice(e["name"]), "the menus' project names it \"%s\"" % e["name"]
        exact = bool((texts or {}).get(e["playlist"])) and not off    # (its button's words, its playlist: known)
        if exact:
            name, word = texts[e["playlist"]], ("its menu files call it \"%s\"" if e.get("named") else
                                                "its menu button reads \"%s\"") % texts[e["playlist"]]
        if off:
            word += " (%s s in the project, %s s on the disc: worth a look)" % (_secs(e["seconds"]), _secs(t.get("duration")))
        # (the button its code links to it showing another runtime: its name kept, the runtime the menu's slip, said --
        # a runtime only ever a check on a link)
        if e.get("shown") and t.get("duration") and abs(t["duration"] - e["shown"]) > max(TABLE_FIT, 0.02 * e["shown"]):
            word += " (its button shows %d:%02d, it runs %d:%02d: worth a look)" % (
                *divmod(int(e["shown"]), 60), *divmod(int(round(t["duration"])), 60))
        # (a Play All in one word too: The Hobbit Appendices' "root_playall")
        if e["name"].startswith("TMPL") or re.search(r"\bmenu\b|\bplay ?all\b|\bbackground|\bbckgrnd", name, re.I):
            continue
        if e["name"].startswith("FPL_"):
            if e.get("language"):
                # (the film in another of the menu's languages: named by it, the menus' word, by the one namer --
                # "Hungarian"; a copy the scan found of another title, too: what it is, its language)
                kind, name, _why = menus.name_extras([{"key": t["id"], "language": e["language"]}], film)[t["id"]]
                out[t["id"]] = {"type": kind, "title": name, "exact": True,
                                "note": "its menu's code lists it as the film in %s" % e["language"]}
            elif t.get("role") not in (Role.DUPLICATE, Role.LOOP):
                out[t["id"]] = {"type": Type.MAIN_MOVIE, "title": None, "note": word, "exact": True}
            continue
        if e.get("unnamed"):
            # (an extra by the menu's own table, its name not known: yours to name, as an extra)
            out[t["id"]] = {"type": Type.EXTRA, "title": None, "note": "its menu's code lists it among the extras"}
            continue
        if e.get("under") and menus._ad_text(e["under"]):
            # (on a page its menus open as ads -- "Sneak Peeks": "Toy Story 3"; the menus' word, as
            # its button's is: saved as theirs, not a judgement left in Edit titles. One a button plays among
            # others, no button of its own (Finding Nemo's): "Sneak Peeks", its own name not known)
            if e.get("played") and not exact:
                out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"said": e["under"]}),
                                "note": "its menu's \"%s\" button plays it, one after another" % e["under"]}
                continue
            out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"said": e["under"], "own": name}),
                            "note": "%s, under \"%s\"" % (word, e["under"]), **({"exact": True} if exact else {})}
            continue
        if AD_RE.search(name) or re.fullmatch(r"SPHE|Sony.*", name):
            # (named as any disc's ads are: menus.ad_name)
            out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"said": name}), "note": word}
            continue
        trailer = menus.title_kind(name)[0] == Type.TRAILER
        other = known_film(name) if known_film and not trailer and usual and e["fps"] != usual else None
        if other and not (film and (plain(film) in plain(other) or plain(other) in plain(film))):
            out[t["id"]] = {"type": Type.PROMO, "title": menus.ad_name({"own": other}), "note": word + ": another film, an ad"}
            continue
        extras.append({"key": t["id"], "name": name, "note": word, "exact": exact,
                       **({"names_film": known_film(name)} if trailer and known_film else {}),
                       # (its page's heading, where the files give it: its kind, the way there -- "TV Spots")
                       **({"kind": menus.heading_kind(e["under"]), "via": e["under"]} if e.get("under") else {}),
                       # (the way to its page, else its page alone: to name it by where its name says too little)
                       **({"trail": e.get("trail") or [e["under"]]} if e.get("trail") or e.get("under") else {})})
    # what each is, and what it's called: the one namer's, as on any disc (menus.name_extras): "Music Video:
    # “Shining Star” by ..." Music, its name what follows; another film's trailer an ad, a judgement, not exact
    said = {e["key"]: e for e in extras}
    for key, (kind, title, why) in menus.name_extras(extras, film).items():
        out[key] = {"type": kind, "title": title, "note": menus.with_why(said[key]["note"], why),
                    **({"exact": said[key]["exact"]} if kind != Type.PROMO else {})}
    # (what the menus offer names it, as on any disc, the user's: a title no button plays, all of whose clip is in
    # one a button does -- the menus' run of them, a Play All -- is that one's piece, not labelled: Muppets from
    # Space's previews, Smurfs and Zoo, offered only as "Previews" one after the other)
    if texts:
        from .core import title_pieces
        for piece in title_pieces(titles, set(texts)):
            if piece not in texts:
                out.pop(piece, None)
    return out


BROKEN_LENGTH = 2.0     # seconds: a running time in a menu project this short is no trailer's


def _secs(x):
    return ("%.1f" % (x or 0)).rstrip("0").rstrip(".")
