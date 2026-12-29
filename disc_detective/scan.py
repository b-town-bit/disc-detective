"""The scan: a disc identified, step by step, with nothing of a window in it -- the app and the command line run
the same steps (the user's, 2026-11-28: all the program's work behind a plain interface, any front end on top).

Scan(args).run(drive) is the whole of it: the disc identified (core.identify), then what its program, its
menus and its credits say. Each step is a method of its own, under a plain name. What a front end gives it, all
optional: the command line's settings (core.cli_args: a front end puts its own settings as a command line, the
scan reads no settings of its own -- the user's, 2026-11-29), events(event, **data) for what it tells as it goes (jobs.Job.emit: "step", "progress" for a crawl's stages,
menus.CRAWL_STAGES, "notice" for a word the user should see -- "unsupported": the stakeout couldn't go ahead),
disc_gone(drive) to ask the drive whether its disc was taken out, and stop (a threading.Event: set, a stakeout is
called off, and the scan at its next step: jobs.Cancelled).

What one run knows of an earlier one is handed to it, never looked up (the user's, 2026-11-29): a state, the report
an earlier step gave (--state FILE). The same disc's: its stakeout kept, its guesses built on; another disc's:
not used. Each step runs alone too (Scan.command: identify, menus, detect, credits), doing first what it needs.
"""
import argparse
import collections
import contextlib
import os
import re
import threading
import time

from . import core as di
from . import i18n
from . import language_menus
from . import naming
from .kinds import Role, Type, join_title


def anchored_titles(rep, number=False):
    """The disc's main movies and episodes, for the menus' search and pictures (the user's, 2026-11-19): {title:
    "main" or "episode"}, each one's button nearest the first menu read and shown. By its label where it has one
    (yours, TheDiscDB's: MainMovie, Episode), else by the scan (the film and its other cuts; a show's episodes).
    number: a DVD crawl's keys, its title numbers ("Title 3": 3); else the titles' own ids ("00030.mpls")."""
    labels = rep.get("labels") or {}
    out = {}
    for t in rep.get("titles") or []:
        kind = (labels.get(t["id"]) or {}).get("type")
        if kind:
            got = "main" if kind == Type.MAIN_MOVIE else "episode" if kind == Type.EPISODE else None
        else:
            got = "main" if t.get("role") in (Role.FEATURE, Role.VERSION) else "episode" if t.get("role") == Role.EPISODE else None
        if not got:
            continue
        key = t["id"]
        if number:
            m = re.match(r"Title (\d+)$", str(key))
            if not m:
                continue
            key = int(m.group(1))
        out[key] = got
    return out


def menu_data(root, content_hash, vlc, log, t0=None, oldest=None):
    """A DVD's menu data (menus.read_structure): as read before (kept by content hash), else read
    off the disc (VLC unlocking the drive first, when it's there) and kept for next time. oldest:
    the earliest kept version that will do (saved_structure)."""
    from . import menus
    t0 = time.time() if t0 is None else t0
    structure = menus.saved_structure(content_hash, oldest=oldest)
    if structure is not None:        # (read on an earlier scan or stakeout: the same disc, the same data)
        log(i18n.log("the disc's menu data, as read before: {count} menu pages (set up in {seconds:.0f} s)", count=len(menus._pages(structure)), seconds=time.time() - t0))
        return structure
    structure = menus.read_structure(root, vlc, log=log)
    log(i18n.log("the disc's menu data read: {count} menu pages (set up in {seconds:.0f} s)", count=len(menus._pages(structure)), seconds=time.time() - t0))
    try:
        menus.save_structure(content_hash, structure)
    except OSError as e:
        log(i18n.log("couldn't keep the disc's menu data for next time ({error})", error=e))
    return structure


def menus_meant(titles, entries, texts, crops):
    """A Blu-ray's menu files' entries, button words (texts) and pictures (crops), each playlist as the title it
    means (di.menus_mean: a playlist split in parts, its main part, "00800.mpls(1)"), every reader's at once.
    As they were on a disc with nothing split."""
    meant = di.menus_mean(titles)
    if not meant:
        return entries, texts, crops
    to = lambda pl: di.menu_title(pl, meant)
    entries = [dict(e, playlist=to(e["playlist"]), **({"copy_of": to(e["copy_of"])} if e.get("copy_of") else {}))
               for e in entries]
    texts = {to(k): v for k, v in texts.items()} if texts is not None else None
    crops.update({to(k): crops.pop(k) for k in list(crops) if to(k) != k})
    return entries, texts, crops


def save_menu_label(con, h, mine, tid, lab):
    """A title's label as the disc's menu files say it for certain (lab: its "type", "title", "description",
    "season", "episode"), saved as the menus' (di.LABEL_MENUS), not yours: a title you've labelled is left be; one
    the menus labelled before put right where they read it otherwise now (a reader since improved: The Sorcerer's
    Apprentice's "Blu-rayTM3D"). mine (your labels and the menus', as get_labels has them) brought up to date. True
    where it was saved."""
    old = mine.get(tid)
    if old and old.get("source") not in di.LABEL_SCANS:
        return False                                    # (yours)
    new = {"type": lab["type"], "title": lab.get("title"), "season": lab.get("season"), "episode": lab.get("episode"),
           "source": di.LABEL_MENUS}
    if lab.get("description"):
        new.update(description=lab["description"], text=join_title(lab.get("title"), lab["description"]))
    said = lambda x: (x.get("type"), x.get("title") or None, x.get("description") or None,
                      str(x["season"]) if x.get("season") is not None else None,
                      str(x["episode"]) if x.get("episode") is not None else None)
    if old and said(old) == said(new):
        return False                                    # (as they said before)
    di.set_label(con, h, tid, lab["type"], join_title(lab.get("title"), lab.get("description")), lab.get("season"),
                 lab.get("episode"), source=di.LABEL_MENUS)
    mine[tid] = new
    return True


def button_pictures(crops, texts, content_hash, trails=None):
    """A Blu-ray's menu files' button pictures, as read ({"00251.mpls": a picture}), saved with the disc's menu
    pictures (menus.menu_dir) for Edit titles, as the menus' crawl's are: {title id: {"image", "rect", "button",
    "text", "alone", "page_trail"?}} -- page_trail its way there from the main menu where the menu tree knows it
    (trails: {title id: ["Bonus Features", ...]}), the picture window's "Main Menu › …" line. {} where none could
    be saved."""
    from . import menus
    if not crops or not content_hash:
        return {}
    out_dir, out = menus.menu_dir(content_hash), {}
    for tid, image in sorted(crops.items()):
        name = "button_%s.png" % tid.replace(".", "_")
        try:
            os.makedirs(out_dir, exist_ok=True)
            image.save(os.path.join(out_dir, name))
        except (OSError, ValueError):
            continue
        box = [0, 0, image.width, image.height]
        out[tid] = {"image": os.path.join(out_dir, name), "rect": box, "button": box, "text": texts.get(tid) or "",
                    "alone": True, **({"page_trail": trails[tid]} if (trails or {}).get(tid) else {})}
    return out


def menu_title_id(n):
    """A title as the menus' answer has it, as a scan's id: a DVD's number, a Blu-ray's id as it is."""
    return n if isinstance(n, str) and not n.isdigit() else "Title %d" % int(n)


def menu_title_number(tid):
    """A scan's id as the menus' answer has it: a DVD's number, a Blu-ray's id as it is."""
    m = re.fullmatch(r"Title (\d+)", tid)
    return int(m.group(1)) if m else tid


def menu_played(found):
    """The titles a disc's menu buttons play (menu_titles()), as title ids."""
    found = found or {}
    nums = {found.get("feature")} | {f["title"] for f in found.get("features") or []} | \
        {e["title"] for e in found.get("extras") or []} | set(found.get("promos") or []) | \
        set(found.get("play_alls") or []) | {e["title"] for e in found.get("episodes") or []}
    return {menu_title_id(n) for n in nums if n}


def menu_unread(found):
    """Of those, the extras whose buttons' words weren't read (a page passed by, its title known by
    another way, or its copy's), as title ids."""
    return {menu_title_id(e["title"]) for e in (found or {}).get("extras") or [] if not e.get("name")}


PLAY_ALL_FIT = 0.05     # a Play All the scan didn't see is as long as its page's titles, to this
PLAY_ALL_NAME = ' -- the menus call it "%s" (%s)'  # (a Play All's name and type, after its note: app.play_all_named)


def name_play_alls(titles, names):
    """Each play-all's type and name as its menus give them ({title id: (type, name)}: the one namer's, its page's
    heading in "Play All"'s place -- menus.play_all_names), after its note, for its row in Edit titles: "Play All"
    alone says nothing of what it plays (the user's, 2026-12-05); its edit link brings them in. A title that isn't
    a play-all, or has no name, as it is; a name said before replaced."""
    for t in titles:
        kind, name = names.get(t["id"]) or (None, None)
        if name and t.get("role") == Role.PLAY_ALL:
            note = re.sub(r' -- the menus call it ".*"( \(\w+\))?$', "", t.get("note") or "")
            t["note"] = note + PLAY_ALL_NAME % (name, kind or "Extra")


INTRO_PARTS_MIN = 3     # a named Play All's pieces, at least, for its one unnamed one to be its intro


def intro_pieces(titles, named):
    """A Play All its menus name whose pieces are each named (named: ids with a name, the menus' or yours) but one,
    its first or last and the shortest of them: its intro (or its outro), no button its own -- Toy Story's "Story
    With Intro", 00285 before its three named storyreels: a piece of it, aside, as any. titles changed in place."""
    by = {t["id"]: t for t in titles}
    for whole in titles:
        if whole.get("role") != Role.PLAY_ALL or ' -- the menus call it "' not in (whole.get("note") or ""):
            continue
        parts = [by.get(p) for p in whole.get("parts") or ()]
        if len(parts) < INTRO_PARTS_MIN or not all(parts):
            continue
        bare = [p for p in parts if p["id"] not in named]
        if len(bare) != 1 or bare[0].get("role") not in (Role.EXTRA, None):
            continue
        p, k = bare[0], parts.index(bare[0])
        if k in (0, len(parts) - 1) and p.get("duration", 0) < min(q.get("duration", 0) for q in parts if q is not p):
            p["role"], p["note"] = Role.SEGMENT, "part %d of %d of %s, which plays it whole" % (k + 1, len(parts), whole["id"])


FILM_ONLY_ROLES = (Role.FEATURE, Role.VERSION, Role.DUPLICATE, Role.LOOP, Role.JUNK, Role.MENU, Role.DECOY, Role.SEGMENT)


def film_only(titles):
    """Whether a disc holds its film and nothing else to name: a feature, and every other title the film again (a
    copy, a dub, a piece of it), the menu's loop, or too short to be an extra (core.JUNK_MAX) -- Mulan's 4K disc,
    its extras on the Blu-ray in its case: its menus' silence not a menu not read."""
    titles = titles or []
    return any(t.get("role") == Role.FEATURE for t in titles) and all(
        t.get("role") in FILM_ONLY_ROLES and (t.get("role") != Role.JUNK or (t.get("duration") or 0) < di.JUNK_MAX)
        for t in titles)


def listed_extras(titles, entries):
    """The menus' extras (bdmenus' entries: "SF_" names, not a Play All nor ads) that the scan took for junk by their
    length: extras -- Aladdin's 85-second "Arabian Nights" in Song Selection, its copy in French and Spanish too;
    one whose name wasn't read ("unnamed") yours to name. A card the menus' own (bdmenus.MENU_CARD_MAX), as it was.
    titles changed in place."""
    from . import bdmenus
    by = {t["id"]: t for t in titles}
    for e in entries:
        name = e.get("name") or ""
        if not name.startswith("SF_") or re.search(r"(?i)sneak_peeks|play_all", name) or e.get("played") or \
                e.get("machinery") or (e.get("under") and bdmenus.menus_ad_text(e["under"])):
            continue
        t = by.get(e.get("playlist"))
        if t and t.get("role") == Role.JUNK and (t.get("duration") or 0) >= bdmenus.MENU_CARD_MAX:
            t["role"], t["note"] = Role.EXTRA, "its menu's code lists it among the extras" if e.get("unnamed") else \
                "its menus list it among the extras"


def film_languages(rep, entries):
    """The film in each language a Blu-ray's menus offer it in (bdmenus' entries with "spoken": its language and
    the audio stream the menu plays it with), on its title as "spoken" ({language, code, audio: its place in the
    title's audio, dub}): to preview it, rip it with its own audio first, and keep the film in languages not
    watched here under Show more (core.foreign_dub). The menus' film the feature, the rest versions of it -- Toy
    Story's six features: 00150 English, the scan's pick 00035 Flemish -- the name it'd be saved as moving with
    it (as program_seen's); its pieces (as_movie's parts) the film's pieces. rep's titles changed in place."""
    by = {t["id"]: t for t in rep.get("titles") or []}
    was ={tid for tid, t in by.items() if t.get("role") == Role.FEATURE}
    film = None
    for e in entries:
        t = by.get(e.get("playlist"))
        if not t or not e.get("spoken"):
            continue
        code, audio = di.language_code(e["spoken"]), t.get("audio") or []
        if e.get("audio") and 0 < e["audio"] <= len(audio):
            place = e["audio"] - 1                  # (the menu's own: Dutch and Flemish both "nl" on Toy Story)
        else:
            mine = [k for k, a in enumerate(audio) if code and a.get("lang") == code]
            place = mine[0] if len(mine) == 1 else None
        dub = bool(e.get("language"))
        t["spoken"] = {"language": e["spoken"], "code": code, "audio": place, "dub": dub,
                       **({"copy_of": e["copy_of"]} if e.get("copy_of") else {})}   # (an ad's: the one it's a copy of)
        # (an ad in a language, not the film: aside as its dubs are, as it was -- Finding Nemo's Sneak Peeks)
        if t.get("role") in (Role.DUPLICATE, Role.LOOP, Role.DECOY) or not e.get("name", "").startswith("FPL_"):
            continue
        if dub:
            t["role"], t["note"] = Role.VERSION, "the film in %s (its menu's code says)" % e["spoken"]
        elif e.get("name") == "FPL_MainFeature":
            film = t["id"]
            if t.get("role") != Role.FEATURE:
                t["role"], t["note"] = Role.FEATURE, "the film (its menu's code says)"
    film_named(rep, was, film)
    if film:
        # (the scan's pieces of its pick, pieces of the film as it is now, aside as any: "part 2 of 12 of 00150.mpls")
        di.repoint_film_pieces(rep.get("titles") or [], film)


def film_named(rep, was, film):
    """The name the scan gave its pick for the film (was: the titles that were the feature), the film's own, moved
    to the film as it is now (film: its id), where one feature gave way to it and the film had none."""
    by = {t["id"]: t for t in rep.get("titles") or []}
    gone = [tid for tid in was if tid in by and by[tid].get("role") != Role.FEATURE]
    named = {n.partition(" -> ")[0].strip() for n in rep.get("plex_names") or []}
    if film and len(gone) == 1 and film not in named:
        for key in ("plex_names", "scan_plex_names"):
            if rep.get(key):
                rep[key] = ["%-14s -> %s" % (film, n.partition(" -> ")[2]) if n.partition(" -> ")[0].strip() == gone[0]
                            else n for n in rep[key]]


CARD_FRAMES = 30        # a version's own piece read at most this many frames (its title card: every 2 s of 52)
CARD_STEP = 2.0         # (s) between them at least
CARD_SHORT = 60         # (s) a piece this long at most read first in its run (a title card, a dub's card)

# Words of a film's title cards and credits that say their language (credits.norm's: lower case, no accents; two
# letters or more): its small words, "presents", and the crew's jobs and a dub's credits as films' end credits give
# them, any film's. A version's own words (none of the others') counted against each; the language with the most,
# ahead of every other, is theirs: "presente", "un", "de" French over Spanish's "un", "de". A word two languages
# share counts for both.
LANGUAGE_WORDS = {
    "en": "the of and presents present by with from directed director produced producer producers executive written "
          "screenplay starring voices voice music composed score story based original special thanks edited editor "
          "editing supervising supervisor associate cast casting cinematography photography production design designer "
          "animation animators sound mixer mixing visual effects lighting technical characters artists dubbing "
          "translation translated recorded recording studio version english",
    "fr": "le la les du des de un une et presente presentent par avec realise realisateur realisation produit "
          "producteur producteurs executif scenario musique originale compose montage monteur photographie decors "
          "directeurs directeur artistiques artistique superviseur supervision animation animateurs son mixage effets "
          "visuels eclairage voix personnages histoire remerciements speciaux doublage adaptation francaise "
          "enregistrement traduction dialogues francais francaise francaises au aux est",
    "es": "el la los las del de un una presenta presentan pelicula por con dirigida dirigido direccion director "
          "producida producido productor productores ejecutivo guion musica compuesta montaje edicion fotografia "
          "diseno produccion supervisor animacion animadores sonido mezcla efectos visuales iluminacion camara voces "
          "personajes historia agradecimientos especiales doblaje traduccion adaptacion version espanol castellano "
          "grabacion estudio reparto al",
    "de": "der die das und ein eine von mit prasentiert prasentieren produziert regie regisseur produzent "
          "ausfuhrender drehbuch musik komponiert schnitt kamera aufsicht ton mischung effekte visuelle beleuchtung "
          "stimmen figuren geschichte dank besonderer synchronisation synchronregie dialogbuch deutsche fassung "
          "sprecher aufnahme im",
    "it": "il lo la gli le di del della un una presenta con regia regista prodotto produttore produttori esecutivo "
          "sceneggiatura musica musiche originale composta montaggio fotografia scenografia supervisore animazione "
          "animatori suono missaggio effetti visivi illuminazione voci personaggi storia ringraziamenti speciali "
          "doppiaggio dialoghi italiani edizione italiana direttore traduzione",
    "pt": "os as do da dos das de um uma apresenta filme por com realizacao realizado direcao dirigido produzido "
          "produtor produtores executivo argumento roteiro musica original composta montagem fotografia animacao "
          "animadores som mistura efeitos visuais iluminacao vozes personagens historia agradecimentos especiais "
          "dobragem dobrado dublagem versao portuguesa brasileira traducao gravacao",
    "nl": "de het een en van presenteert met door regie geregisseerd producent geproduceerd uitvoerend scenario muziek "
          "gecomponeerd montage productieontwerp animatie geluid effecten visuele belichting stemmen personages "
          "verhaal dank speciale nederlandse vlaamse versie vertaling nasynchronisatie opname",
    "sv": "en ett och av presenterar med regi regissor producent producerad exekutiv manus musik komponerad klippning "
          "ljud mixning effekter visuella roster rollfigurer berattelse tack sarskilt svensk oversattning dubbning "
          "inspelning",
    "da": "en et og af praesenterer med instruktor instrueret produceret manuskript musik komponeret klipning lyd "
          "effekter stemmer figurer historie tak saerlig dansk oversaettelse indspilning",
    "no": "og av med presenterer regi regissor produsent produsert manus musikk komponert klipping animasjon lyd "
          "effekter stemmer figurer historie takk spesiell norsk versjon oversettelse innspilling",
    "fi": "ja esittaa ohjaus ohjannut tuottaja tuottanut kasikirjoitus musiikki saveltanyt leikkaus kuvaus animaatio "
          "aani tehosteet aanet hahmot tarina kiitokset suomenkielinen versio kaannos dubbaus aanitys",
    "hu": "es bemutatja rendezte rendezo producer forgatokonyv zene zeneszerzo vago operator animacio hang hangmernok "
          "effektusok hangok szereplok tortenet koszonet kulonleges magyar szinkron szinkronrendezo forditas "
          "forditotta valtozat hangfelvetel",
    "pl": "przedstawia rezyseria rezyser producent wyprodukowal scenariusz muzyka montaz zdjecia animacja dzwiek "
          "efekty glosow glosy postacie historia podziekowania polska wersja jezykowa tlumaczenie udzial wystapili",
    "cs": "uvadi rezie reziser producent scenar hudba strih kamera animace zvuk efekty hlasy postavy pribeh "
          "podekovani ceska verze ceske zneni preklad dabing",
    "tr": "sunar yonetmen yapimci senaryo muzik kurgu animasyon ses efektler seslendirme karakterler hikaye "
          "tesekkurler turkce versiyon ceviri",
}
LANGUAGE_WORDS = {k: frozenset(v.split()) for k, v in LANGUAGE_WORDS.items()}
# A dub's own credits (its voices' studio, translator), any language's: a version whose own words have one is a dub,
# whatever language its card is written in (Toy Story's Hindi card is in English: "dub studio", "writer/translator")
DUB_WORDS = frozenset("""dub dubbing dubbed translator translation translated doublage traduction doblaje traduccion
    synchronisation synchronregie dialogbuch doppiaggio dobragem dublagem traducao nasynchronisatie vertaling vertaler
    dubbning oversattning oversaettelse oversettelse dubbaus kaannos szinkron szinkronrendezo forditas forditotta
    tlumaczenie dabing preklad seslendirme ceviri""".split())


# A language's regional name, its own words say (a card's "Vlaamse cast": Flemish), the audio track it goes with
# its language's: Toy Story's two Dutch tracks, one the Flemish dub's
REGION_WORDS = {"vlaamse": ("nl", "Flemish"), "vlaams": ("nl", "Flemish"), "quebecoise": ("fr", "Canadian French"),
                "quebecois": ("fr", "Canadian French"), "brasileira": ("pt", "Brazilian Portuguese"),
                "brasileiro": ("pt", "Brazilian Portuguese"), "latinoamericano": ("es", "Latin American Spanish"),
                "castellano": ("es", "Castilian Spanish")}


def text_language(words, among=None):
    """The language words are in (LANGUAGE_WORDS': the most of its words among them, ahead of every other
    language), and those words: ("fr", ["de", "presente", "un"]), or (None, []). among: the languages it can be
    (a version's audio tracks': a studio changing a film's pictures for a language dubs it too), else any."""
    words = set(words)
    hits = sorted(((sorted(words & w), lang) for lang, w in LANGUAGE_WORDS.items() if among is None or lang in among),
                  key=lambda x: -len(x[0]))
    if hits and hits[0][0] and (len(hits) < 2 or len(hits[0][0]) > len(hits[1][0])):
        return hits[0][1], hits[0][0]
    return None, []


def own_words(mine, others, slips=False):
    """A version's own words beside the others' at the same place (credits.norm's, two letters or more): none of
    theirs; slips, nor a misreading of one ("pictvres": pictures) -- for words that name no language, where a
    misreading would pass for another language's. Not for a language's words: "presente" is a slip from "presents"."""
    from . import credits
    return {w for w in mine if len(w) >= 2 and w not in others
            and not (slips and any(credits.word_like(w, x) for x in others if abs(len(x) - len(w)) <= 2))}


def card_spoken(t, code, words, main_code, region=None):
    """A version's "spoken" (film_languages' shape: {language, code, audio: its place in the title's audio, dub})
    for the language its own words are in (title_cards'; code None: another language, which isn't known; region:
    its regional name, REGION_WORDS'): its own audio its only track in it, or its first when that's in it, or the
    one a track's name says is the region's; a dub when another language than the film's (main_code)."""
    audio = t.get("audio") or []
    mine = [k for k, a in enumerate(audio) if code and a.get("lang") == code]
    named = [k for k in mine if region and region.lower() in (audio[k].get("name") or "").lower()]
    place = named[0] if len(named) == 1 else 0 if mine and mine[0] == 0 else mine[0] if len(mine) == 1 else None
    return {"language": region or (di.LANG_NAMES.get(code, code) if code else ""), "code": code, "audio": place,
            "dub": code is None or code != main_code, "words": list(words), **({"region": region} if region else {})}


def menu_languages(drive, rep):
    """The language each of a Blu-ray's playlists is in, as its menu's code's table of them says (bdmenus.code_table:
    Finding Nemo's 00802 "Canadian French", Toy Story's six), and the audio stream the menu plays it with, its
    number in the playlist: {"00802.mpls": ("Canadian French", 4)}. Read off its files in a moment, before anything
    is played (title_cards'); {} for none, or another kind of disc."""
    from . import bdmenus
    if rep.get("format") != "Blu-ray" or not rep.get("path"):
        return {}
    languages, audio = {}, {}
    try:
        bdmenus.code_table(drive, languages, audio)
    except Exception as exc:          # (a nicety: never fail a scan over it)
        di.logger.info(i18n.log("the disc's menu project couldn't be read ({name}: {error})", name=type(exc).__name__, error=exc))
        return {}
    return {"%05d.mpls" % num: (lang, audio.get(num)) for num, lang in languages.items()}


def unread_spoken(t):
    """A version's "spoken" while its own pieces aren't read (the credits scan off, title_cards'): another language,
    not known, where its own pieces play ("own_at") -- set aside, with the question."""
    return {"language": "", "code": None, "audio": None, "dub": True, "unread": True, "at": t.get("own_at") or 0}


def menu_play_alls(titles, found):
    """The menus' Play Alls (menu_titles' play_all_parts: the titles its page's other buttons
    play), what the scan says of them put right where they agree: a play-all whose page plays
    every title it holds and more (Wallace & Gromit's Shorts: title 1 holds 2 and 3, the disc going
    on to 7's twin after it), or a title the scan took for an extra as long as its page's titles
    together (a play-all whose pieces don't line up with its parts'). Changes titles' roles and
    notes; anything else stays as the scan has it."""
    by = {t["id"]: t for t in titles}
    for n, parts in ((found or {}).get("play_all_parts") or {}).items():
        t, ids = by.get(menu_title_id(n)), [menu_title_id(p) for p in parts]
        if not t or not all(i in by for i in ids):
            continue
        held = re.findall(r"Title \d+", t.get("note") or "") if t.get("role") == Role.PLAY_ALL else None
        total = sum(by[i].get("duration", 0) for i in ids)
        if held is not None and set(held) <= set(ids) and len(ids) > len(held) or \
                t.get("role") in (Role.EXTRA, None) and abs(total - t.get("duration", 0)) <= PLAY_ALL_FIT * total:
            t["role"], t["note"] = Role.PLAY_ALL, "plays " + ", ".join(ids)


NOT_IN_MENUS = "not in the disc's menus"       # (menus.NOT_IN_MENUS, without importing it at the start)


def naming_film(rep):
    """The disc's film, or its show, as the scan has it (its best guess): what the namer tells its own
    trailer from another's by (menus.name_extras), on every disc alike. None on a disc of several films
    (each one's trailer is the disc's own), or with no guess."""
    if rep.get("kind") == "collection":
        return None
    return di.parse_truth((rep.get("best_guess") or "").split(" | ")[0])["title"] or None


def detected_for(rep, found):
    """What the menus found (menus.menu_titles()) as labels for this scan's titles: the titles you
    or TheDiscDB named are left be (not those the menus' files named, saved: theirs to say again, read better).
    A language page's unread buttons are named by their titles' audio first (language_menus)."""
    from . import menus
    audio = {t["id"]: [a.get("lang") for a in t.get("audio") or []] for t in rep.get("titles") or []}
    found = language_menus.name_language_buttons(found, lambda n: audio.get(menu_title_id(n)) or [])
    keep = {tid for tid, lab in (rep.get("labels") or {}).items() if lab.get("source") != di.LABEL_MENUS} | discdb_named(rep)
    di.prefer_played(rep, menu_played(found), menu_unread(found), keep,
                     feature=menu_title_id(found["feature"]) if found.get("feature") else None)
    film = naming_film(rep)
    if found.get("tv"):
        return menus.detected_tv_labels(found, rep.get("titles") or [], keep=keep, film=film)
    menu_play_alls(rep.get("titles") or [], found)
    name_play_alls(rep.get("titles") or [], menus.play_all_names(
        {menu_title_id(n): said for n, said in (found.get("play_all_said") or {}).items()}, film))
    if rep.get("extras_disc") and found.get("feature"):
        # none of the film on it: its longest title is one more extra, named as its button has it
        # (The Fellowship of the Ring's special features: A Passage to Middle-earth, 41 minutes)
        longest = {"title": found["feature"], "name": found.get("feature_name") or None, "seconds": None, "kind": None}
        found = dict(found, feature=None, feature_name=None, extras=[longest] + list(found.get("extras") or []))
    # (a disc of short films: the ones its answer has, each a film, as a film's own menu makes it)
    cands = rep.get("candidates") or []
    shorts = short_films(rep, found)
    if shorts and di.adopt_guess(cands):
        films = {it["title_id"] for it in cands[0]["items"]}
        pairs = di.films_by_headings(cands[0]["items"], shorts) or {}
        films = set(pairs.values()) or films
        found = dict(found, features=[{"title": menu_title_number(t), "name": shorts.get(t) or ""}
                                      for t in sorted(films, key=di._natural)])
    return menus.detected_labels(found, rep.get("titles") or [], keep=keep, film=film)


def short_films(rep, found):
    """A disc of short films (Wallace & Gromit's: each played from a Shorts page, no menu of its
    own), its answer a collection of them by length: the buttons' names of the titles as long as
    one of its films ({title id: name}), to pair them as a film's menu heading does. Release order
    put The Wrong Trousers on title 3, which the menu calls A Close Shave. {} for a disc whose
    films have menus of their own (films_by_menus' headings), or no such answer."""
    cands = rep.get("candidates") or []
    top = cands[0] if cands and di.adopt_guess(cands) else None
    if not top or top.get("kind") != "collection" or found.get("features") or len(top.get("items") or []) < 2:
        return {}
    runtimes = [it.get("runtime") for it in top["items"] if it.get("runtime")]
    minutes = {t["id"]: t.get("duration", 0) / 60 for t in rep.get("titles") or []}
    return {menu_title_id(e["title"]): e["name"] for e in found.get("extras") or [] if e.get("name") and
            any(abs(minutes.get(menu_title_id(e["title"]), 0) - r) <= di.TITLE_FILM_FIT for r in runtimes)}


CREDITS_GUESSES = 6           # (the scan's likeliest guesses handed to the credits: an opening's title they name)


def credits_guesses(rep):
    """What the disc's thought to be already, for the credits (credits.Scan's candidates): the scan's likeliest
    films, a collection's own films among them, or its shows on a show's disc -- [{imdb_id, name, year, runtime}, type and tmdb_id if known],
    the likeliest first."""
    tv = rep.get("kind") == "tv"
    out = []
    for k, c in enumerate(rep.get("candidates") or []):
        # (the disc's own answer whatever its kind: Rudolph's, a film, on a disc its two long titles make a show's)
        for x in (c.get("items") or []) if c.get("kind") == "collection" else [c]:
            if x.get("imdb_id") and x.get("name") and (k == 0 or (c.get("kind") == "tv") == tv) and x["imdb_id"] not in                     {y["imdb_id"] for y in out}:
                out.append(dict({k: x.get(k) for k in ("imdb_id", "name", "year", "runtime")},
                                **{k: x[k] for k in ("type", "tmdb_id") if x.get(k)}))
    return out[:CREDITS_GUESSES]


def credits_together(answers):
    """The credits of each of a disc's films read (scan.Scan.credits: credits.Scan's answers) as one: one answer
    as it is; several naming the same film (its cuts), that film, the first's; several films (a double feature),
    no one winner, each film read close, the windows' others after them."""
    if len(answers) == 1:
        return answers[0]
    wins = [a["winner"] for a in answers if a.get("winner")]
    ids = {w["imdb_id"] for w in wins}
    if len(ids) == 1 and all(a.get("winner") or not a.get("window") or
                             any(f.get("imdb_id") in ids for f in a["window"]) for a in answers):
        return next(a for a in answers if a.get("winner"))   # (a cut that named none, the film among its close)
    close, seen = [], set()
    for f in wins + [f for a in answers for f in a.get("window") or []]:
        if f.get("imdb_id") and f["imdb_id"] not in seen:
            seen.add(f["imdb_id"])
            close.append(f)
    return {"winner": None, "window": close, "by": None, "why": None,
            "grabs": sum(a.get("grabs") or 0 for a in answers)}


def discdb_items(hit):
    """TheDiscDB's word on each title of a disc (its index hit): {source, lower case: item}."""
    return {str(t.get("source") or "").lower(): t.get("item") or {} for t in (hit or {}).get("titles") or []}


def discdb_item(items, t):
    """TheDiscDB's item for one of our titles: by its id ("Title 3", "03", "3") or its one clip."""
    tid = t["id"]
    keys = [tid.lower()] + ([t["clips"][0].lower() + ".m2ts"] if len(t.get("clips") or []) == 1 else [])
    m = re.fullmatch(r"Title (\d+)", tid)
    if m:
        keys += ["%02d" % int(m.group(1)), m.group(1)]
    return next((items[k] for k in keys if items.get(k)), {})


def found_by_menus(label):
    """Whether the menus' word on a title is worth having: the film, an ad, or an extra with its
    name read (an extra the menus couldn't name says nothing: the scan's guess stands)."""
    return bool(label) and (label.get("type") in (Type.MAIN_MOVIE, Type.PROMO) or bool((label.get("title") or "").strip()))


DISCDB_DISAGREE_MIN = 3     # titles TheDiscDB names otherwise than the disc's menus: worth a warning in Edit titles


def _plain_words(s, film=None):
    """A name's words, lower case, without its punctuation or the film's own name ("Pip's Adventure": pip, s,
    adventure)."""
    a, f = " ".join(re.findall(r"[a-z0-9]+", (s or "").lower())), " ".join(re.findall(r"[a-z0-9]+", (film or "").lower()))
    if f:
        a = re.sub(r"\b%s\b" % re.escape(f), " ", a)
    return a.split()


def _same_word(a, b):
    """Whether two plain words (lower case) are one word, or one the other's plural ("costume", "costumes")."""
    return a == b or a + "s" == b or b + "s" == a


def name_fit(short, long, film=None):
    """How well one name (short: the menu files' shorthand, "Lock Hair") is told by another (long: TheDiscDB's "A
    Lock Of Prince Edward's Hair"), the user's rule (2026-12-05): every word of it in the other, in order -- the
    word itself or its plural ("Costumes" in HP7 Part 2's "Deathly Hallows Costume Changes": _same_word), the start
    of one ("w/" for "With"), or a few run together ("DFiles": "D Files"). 3: the same words; 2: its words a run of
    the other's; 1: each found, apart; 0: not told."""
    a, b = _plain_words(short, film), _plain_words(long, film)
    if not a or not b:
        return 0
    if a == b:
        return 3
    if " %s " % " ".join(a) in " %s " % " ".join(b):
        return 2
    j = 0
    for w in a:
        while j < len(b):
            joined, k = "", j
            while k < len(b) and len(joined) < len(w):
                joined += b[k]
                k += 1
            if _same_word(b[j], w) or (len(w) < len(b[j]) and b[j].startswith(w)):
                j += 1
                break
            if k - j > 1 and joined == w:
                j = k
                break
            j += 1
        else:
            return 0
    return 1


def _names_agree(ours, theirs, film=None):
    """Whether two names for a title say the same, give or take how they're written (the user's, 2026-12-05: the
    menus' are the buttons' words, TheDiscDB's written by hand): the same words; one's words in the other's
    (TheDiscDB's section before them, "Toy Story Treats: Hobbies"); or close letter for letter ("Gallery: Woody",
    "Galleries: Woody"). The film's own name aside: "Toy Story (French)" and "Parisian French" agree."""
    import difflib
    plain = lambda s: " ".join(re.findall(r"[a-z0-9]+", (s or "").lower()))
    a, b, f = plain(ours), plain(theirs), plain(film)
    if f:
        a, b = re.sub(r"\b%s\b" % re.escape(f), " ", a).split(), re.sub(r"\b%s\b" % re.escape(f), " ", b).split()
        a, b = " ".join(a), " ".join(b)
    if a == b:
        return True
    if not a or not b:
        return False
    if collections.Counter(a.split()) == collections.Counter(b.split()):
        return True                              # (the same words in another order: "Sing-Along: Oo-De-Lally", Robin Hood's)
    if " %s " % a in " %s " % b or " %s " % b in " %s " % a:
        return True
    if name_fit(ours, theirs, film) or name_fit(theirs, ours, film):
        return True                              # (every word of one in the other: "Lock Hair", Enchanted's)
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def discdb_disagreements(rep, detail=False):
    """The titles TheDiscDB and this disc's menus name differently: [(title id, ours, theirs)], each a type and a
    name ("Extra Hobbies"; detail: each {"type", "title"}). The menus' word: saved from their files, or Detect titles' found. A disagreement: the film for one and not
    the other, or names that don't say the same (_names_agree); a name one side leaves out, or another type for an
    extra, not one. Toy Story's: 287 "Andy's New Toy Storyreel" ("The Chase" Storyreel), 00036 Hungarian (the film,
    to TheDiscDB)."""
    items = discdb_items((rep.get("discdb") or {}).get("hit"))
    if not items:
        return []
    ours = {tid: lab for tid, lab in (rep.get("detected") or {}).items() if found_by_menus(lab)}
    ours.update({tid: lab for tid, lab in (rep.get("labels") or {}).items() if lab.get("source") == di.LABEL_MENUS})
    film = naming_film(rep)
    out = []
    for t in rep.get("titles") or []:
        mine = ours.get(t["id"])
        if not mine or not mine.get("type"):
            continue
        # (its clips, as TheDiscDB keys most extras: "00349.m2ts" -- from its clip list, every one)
        theirs = discdb_item(items, dict(t, clips=re.findall(r"\d{5}", str(t.get("clip_list") or ""))))
        if not (theirs.get("type") or theirs.get("title")):
            continue
        main = lambda lab: lab.get("type") == Type.MAIN_MOVIE
        # (the film: its name aside, nothing more said -- a version or a dub its own word, "Hungarian")
        both = main(mine) and main(theirs)
        named = (mine.get("title") or "").strip() and (theirs.get("title") or "").strip()
        if both and not (mine.get("title") or "").strip():
            continue                    # (the film, the menus naming it no more than that: TheDiscDB's name its own)
        if main(mine) != main(theirs) or ((both or named) and not _names_agree(mine.get("title"), theirs.get("title"), film)) or \
                (named and not both and _fits_another(rep, items, t, mine.get("title"), theirs.get("title"), film)):
            if detail:
                out.append((t["id"], {"type": mine["type"], "title": (mine.get("title") or "").strip()},
                            {"type": theirs.get("type") or "", "title": (theirs.get("title") or "").strip()}))
            else:
                out.append((t["id"], "%s %s" % (mine["type"], mine.get("title") or ""), "%s %s" % (
                    theirs.get("type") or "", theirs.get("title") or "")))
    return out


def _fits_another(rep, items, t, name, theirs, film):
    """Whether the menus' name for a title fits another title's TheDiscDB name better than its own (name_fit):
    then its own only shares a word or two, a disagreement after all."""
    own = max(name_fit(name, theirs, film), name_fit(theirs, name, film))
    if own == 0 or own == 3:
        return False
    return any(x["id"] != t["id"] and name_fit(name, discdb_item(items, dict(x, clips=re.findall(
        r"\d{5}", str(x.get("clip_list") or "")))).get("title"), film) > own for x in rep.get("titles") or [])


def keep_cleaner_names(rep, con=None):
    """The menus' word on a title (rep["detected"], and rep["labels"] saved from them) given TheDiscDB's name for it
    where the two don't really conflict and TheDiscDB's reads cleaner (the user's, 2026-12-23: HP7 Part 2's icons
    read into "0 Neville's Stand" over TheDiscDB's "Neville's Stand"): the same type, names that say the same
    (_names_agree, fitting no other title better: _fits_another), TheDiscDB's adding no word of its own (a button's
    words are its name: Toy Story's "Professor Rex", not their "Toy Story Treats: Professor Rex"), and TheDiscDB's
    with fewer marks of a misreading (name_quality.cleaner). A real conflict or a tie: the menus' as they are; your
    own labels never touched. A saved
    label put right in the library too (con). What was read kept ("read"). The ids changed."""
    from . import name_quality
    items = discdb_items((rep.get("discdb") or {}).get("hit"))
    if not items:
        return []
    film, changed = naming_film(rep), []
    for t in rep.get("titles") or []:
        theirs = discdb_item(items, dict(t, clips=re.findall(r"\d{5}", str(t.get("clip_list") or ""))))
        name = (theirs.get("title") or "").strip()
        for where in ("detected", "labels"):
            lab = (rep.get(where) or {}).get(t["id"])
            if not lab or (where == "labels" and lab.get("source") != di.LABEL_MENUS):
                continue
            ours = (lab.get("title") or "").strip()
            if not (ours and name) or lab.get("type") != theirs.get("type") or \
                    not _names_agree(ours, name, film) or _fits_another(rep, items, t, ours, name, film) or \
                    not set(_plain_words(name, film)) <= set(_plain_words(ours, film)) or \
                    not name_quality.cleaner(name, ours):
                continue
            new = dict(lab, title=name, read=lab.get("read") or ours)
            if lab.get("description"):
                new["text"] = join_title(name, lab["description"])
            rep[where] = dict(rep[where], **{t["id"]: new})
            if where == "labels" and con is not None and rep.get("content_hash"):
                di.set_label(con, rep["content_hash"], t["id"], lab["type"], join_title(name, lab.get("description")),
                             lab.get("season"), lab.get("episode"), source=di.LABEL_MENUS)
            changed.append(t["id"])
    if changed:
        di.logger.info(i18n.log("TheDiscDB's names kept for {titles}: the same as the menus read, more cleanly",
                                titles=", ".join(sorted(set(changed)))))
    return sorted(set(changed))


# the scan's reading in TheDiscDB's terms (a copy, a play-all or a piece of the film has none)
ROLE_TYPES = {Role.FEATURE: Type.MAIN_MOVIE, Role.VERSION: Type.MAIN_MOVIE, Role.EPISODE: Type.EPISODE, Role.EXTRA: Type.EXTRA,
              Role.PROMO: Type.PROMO}


def title_word(t, mine, items, detected, guesses):
    """The best word on what a title is, and whose it is: yours, then TheDiscDB's, then the
    menus' (Detect titles), then the scan's guess. ({"type", "title", "season", "episode"}, source)
    Edit titles starts its rows from it; Choose titles shows it."""
    tid = t["id"]
    theirs = discdb_item(items, t)
    if mine.get(tid):
        return mine[tid], "yours"
    if theirs.get("type") or theirs.get("title"):
        return theirs, "discdb"
    if found_by_menus(detected.get(tid)):
        return detected[tid], "menus"
    if (detected.get(tid) or {}).get("note") == NOT_IN_MENUS:    # (no word from them: nothing to confirm)
        return detected[tid], "scan"
    return dict(guesses.get(tid) or {}, type=ROLE_TYPES.get(t["role"], "")), "scan"


def with_copies(titles, ids):
    """ids with their titles' copies and originals ("same video as ..."): a copy and its original one title, either
    way round. A set."""
    out = set(ids or ())
    for t in titles or []:
        m = re.match(r"same video as (.+?)\s*$", t.get("note") or "") if t.get("role") == Role.DUPLICATE else None
        if m and (t["id"] in out or m.group(1) in out):
            out |= {t["id"], m.group(1)}
    return out


def menu_named(rep):
    """What the menus name each title (Detect titles, a menu project), where it's worth having (found_by_menus): for
    identify to count a disc's films without those named as something else (core.not_films), and to tell which film
    is which (core.settle_items) by every button's name the menus read, labelled or not -- Wallace & Gromit's "Close
    S Have" on title 3, its Play All taken for the film. {title id: label}."""
    out = {}
    found = rep.get("menu_found") or {}
    lone = [{"title": found["feature"], "name": found.get("feature_name")}] if found.get("feature") is not None else []
    for e in lone + list(found.get("features") or []) + list(found.get("extras") or []):   # (a lone feature's too)
        if isinstance(e, dict) and e.get("title") is not None and (e.get("name") or "").strip():
            out[menu_title_id(e["title"])] = {"title": e["name"]}
    out.update({tid: lab for tid, lab in (rep.get("detected") or {}).items() if found_by_menus(lab)})
    return out


def discdb_named(rep):
    """The titles TheDiscDB names or types for this disc ("Title 3", or a Blu-ray's playlist)."""
    hit = (rep.get("discdb") or {}).get("hit") or {}
    out = set()
    for t in hit.get("titles") or []:
        item, src = t.get("item") or {}, str(t.get("source") or "")
        if item.get("title") or item.get("type"):
            out.add("Title %d" % int(src) if src.isdigit() else src)
    return out


COMMANDS = di.STEP_COMMANDS        # (scan, identify, menus, detect, credits)


class Scan:
    """A disc's scan, or one step of it (see the module's word). A Blu-ray's unlock is kept for the run it's
    opened in."""

    DISC_CHECK = 3.0          # seconds between asking a drive whether its disc is still in

    def __init__(self, args=None, events=None, disc_gone=None, stop=None, unlocked=None):
        self.options = args if args is not None else di.cli_args([])
        self.steps = di.scan_steps(self.options)
        self.forced = set()       # (steps run whatever the disc: the one a command asks for)
        self.events = events or (lambda event, **data: None)
        self.disc_gone = disc_gone or (lambda drive: False)
        self.stop = stop
        self.bd_open = None       # {(path, fingerprint): the Blu-ray unlocked}, during a run (bd_disc)
        self.unlocked = unlocked  # (serve's: the same, kept across its commands -- the 14 s unlock paid once a disc)
        self.before = None        # the state handed to this run, the same disc's (menus)
        self.talk = None          # (this run's dialogue.Check: what's said in its titles, the files compared)
        self.said_films = {}      # {title id: the film its dialogue is, as credits.Scan answers}, this run's
        self.menus_again = None   # a fingerprint: Detect titles found several films, the menus read again

    def args(self):
        """The command line's settings, a copy of its own for each use."""
        return argparse.Namespace(**vars(self.options))

    def progress(self, stage, k=0, n=0):
        """A crawl's stage, k of n (menus.CRAWL_STAGES)."""
        self.events("progress", stage=stage, k=k, n=n)

    def notice(self, what):
        """A word the user should see ("unsupported")."""
        self.events("notice", what=what)

    def step(self, name):
        """A step of the scan begun (identify, program, menus, detect, disc-menus, credits), told; called off, the
        scan ends here (jobs.Cancelled)."""
        self.check()
        self.events("step", step=name)

    def check(self):
        """Called off (stop set): jobs.Cancelled."""
        if self.stop is not None and self.stop.is_set():
            from . import jobs
            raise jobs.Cancelled()

    def vlc(self):
        """VLC's folder: the command line's (--vlc), else where it's installed; None without it."""
        from . import menus
        return menus.find_vlc(getattr(self.options, "vlc", None) or None)

    def run(self, drive, args=None, state=None, menus_again=None):
        """The disc in drive identified, every step: core.identify, then what its program says its menus do, its
        menus (a stakeout, as the steps say, or a first look), a Blu-ray's menu files (their plain words always,
        their button pictures read as Detect titles is set: reads_menus), and its credits. A disc your case files or TheDiscDB name is told as soon as it's identified
        (shown_early), the rest after. The report (core.identify's, the steps' word added). state: an earlier
        report, this disc's or not (a stakeout in it kept); menus_again: a fingerprint whose menus are to be read
        again (menus_witness). A disc taken out ends it (SystemExit, "the disc was removed")."""
        with self.session(args) as args:
            self.talk, self.said_films, args.dialogue_episodes, args.dialogue_against = None, {}, None, None
            rep = self.identify(drive, args, state)
            self.shown_early(rep)
            self.cover_words(rep)
            self.title_cards(drive, args, rep)
            # (--menus-again: Detect titles found several films, the menus read again for the name)
            self.menus_again = menus_again or (rep.get("content_hash") if getattr(args, "menus_again", False) else None)
            pmap = self.program_map(drive, rep)
            self.menu_style(rep)
            rep = self.menus(drive, args, rep)
            self.files_saved(args, rep)
            self.program_seen(rep, pmap)
            self.bd_menus(drive, args, rep, pictures=self.reads_menus(rep))
            self.seen_before(args, rep)
            # (a piece only one language's versions play in that language, as they are: its audio, its preview)
            di.pieces_spoken(rep.get("titles") or [])
            # (what's thought of already checked by what's said, sooner than any credits; again after them, for the
            #  close films they leave and the episodes)
            rep = self.credits(drive, args, self.dialogue(drive, args, rep))
            return self.dialogue(drive, args, rep)

    @staticmethod
    def known_disc(rep):
        """Whether your case files or TheDiscDB name the disc (its identity settled: no menu or credits will change
        it, only its titles' names)."""
        return bool(rep and (rep.get("personal_hit") or (rep.get("discdb") or {}).get("hit")))

    def shown_early(self, rep):
        """A known disc (known_disc) told as soon as it's identified: "identified", its report so far, for the app
        to show while the rest of the scan runs (its cover's words, menus, credits), Rip and Edit titles waiting
        for the answer ("done"). The user's, 2026-12-11: Mulan took 47 s to show, all of it work after its
        identity was settled. Nothing told for a disc still being worked out: its menus or credits may name it."""
        if self.known_disc(rep):
            self.events("identified", report=rep)

    @staticmethod
    def cover_words(rep):
        """The cover's words of a known disc, which core.identify leaves for after it's shown (cover_ocr_later):
        read now, kept on the report as any disc's. Never a reason for the scan to fail."""
        if not rep.pop("cover_ocr_later", False):
            return
        try:
            read = di.ocr(rep["cover"]["image"]) or []
        except Exception as exc:
            di.logger.info(i18n.log("the cover's words couldn't be read ({name}: {error})", name=type(exc).__name__, error=exc))
            return
        rep["cover_ocr"] = read + [ph for ph in rep.get("cover_ocr") or [] if ph not in read]
        rep.setdefault("facts", {})["cover_phrases"] = [ph[:60] for ph in rep["cover_ocr"]]

    def reads_menus(self, rep):
        """Whether the scan reads a Blu-ray's menu files' pictures (bd_menus, menu_files: their buttons' words by
        OCR): as Detect titles is set for the disc (menus_wanted), or Detect titles asked. Reading them takes as
        long as a crawl (the user's, 2026-12-11); the files' plain words are read in every scan, ~1 s (the user's,
        2026-12-22: file_reader_timing; test_menu_files_follow_detect_titles)."""
        return "detect" in self.forced or self.menus_wanted(rep)

    @contextlib.contextmanager
    def session(self, args=None):
        """A run's settings (args, a copy of the command line's), its case files open and a folder for its
        workings; the Blu-ray unlock kept across it (and a run within it: a step's scan again)."""
        import tempfile
        args = args or self.args()
        owner = self.bd_open is None
        if owner:
            self.bd_open = self.unlocked if self.unlocked is not None else {}
        if getattr(args, "in_session", False):   # (a run within a step's: its case files and folder, left open)
            yield args
            return
        args.library = di.library_open(args.db)
        args.in_session = True
        try:
            with tempfile.TemporaryDirectory(prefix="disc_detective_") as tmp:
                args.tmp_out = tmp
                yield args
        finally:
            args.in_session = False
            args.library.close()
            if owner:
                self.bd_open = None

    def identify(self, drive, args, state=None):
        """The disc identified (core.identify), the state handed in kept for the steps after it: its own, if it's
        this disc's."""
        self.step("identify")
        rep = di.identify(drive, args)
        self.film_language(args, rep)
        unsure = rep.get("unsure_titles") or {}
        if unsure:
            di.logger.info(i18n.log("{titles}: each as long as {films}, which is which unknown: settled by their menus "
                                    "and credits", titles=", ".join(sorted(unsure, key=lambda x: di._title_num({"id": x}))),
                                    films=" and ".join(sorted({n for v in unsure.values() for n in v}))))
        self.before = state if state and state.get("content_hash") == rep.get("content_hash") else None
        if state and self.before is None:
            di.logger.info(i18n.log("the state handed in is another disc's ({disc}): not used",
                                    disc=(state.get("content_hash") or "?")[:8]))
            self.notice("other-disc")
        self.events("found", what="match", status=rep.get("status"), best_guess=rep.get("best_guess"),
                    content_hash=rep.get("content_hash"), format=rep.get("format"), kind=rep.get("kind"))
        return rep

    def title_cards(self, drive, args, rep):
        """The film's versions that are it but for short pieces of their own (core.own_pieces: a title card,
        credits, a dub's card after them -- Finding Nemo's 00802 and 00803 beside 00800, Toy Story's six), each
        one's language its menu's code's table of playlists names (menu_languages: nothing read, the credits scan
        on or off -- Finding Nemo's), else read off those pieces (read_cards: the words only it shows there, their language), or
        another one, not known (words enough but no language's; a dub whose card is in the film's own language).
        Kept as its "spoken", as the menus' languages are (film_languages): in the rip plan's language the one
        kept, the rest under Show more; the film the one in its original language (TMDB's) where one is. Only
        where two languages are read, one of them known (the user's, 2026-12-07: then they're the film's language
        versions); else as they were. A Blu-ray's; read once a disc (its state's kept). Never a scan's failure."""
        if rep.get("from_sample") or not rep.get("path") or rep.get("format") not in ("Blu-ray", "DVD"):
            return
        by = {t["id"]: t for t in rep.get("titles") or []}
        groups = {}
        for t in by.values():
            if t.get("local_of") in by:
                groups.setdefault(t["local_of"], [by[t["local_of"]]]).append(t)
        kept = {t["id"]: t["spoken"] for t in (self.before or {}).get("titles") or [] if "words" in (t.get("spoken") or {})}
        orig_code = rep.get("original_language")
        said = menu_languages(drive, rep) if groups else {}
        for members in groups.values():
            # (its menu's code names each one's language: that, nothing read -- Finding Nemo's Canadian French)
            by_menu = all(m["id"] in said and di.language_code(said[m["id"]][0]) for m in members)
            if by_menu:
                named = {}
                for m in members:
                    lang = said[m["id"]][0]
                    code = di.language_code(lang)
                    named[m["id"]] = (code, [], False, None if lang == di.LANG_NAMES.get(code) else lang)
            elif any(m["id"] in kept for m in members):        # (read before, this disc's: as it was)
                named = {m["id"]: (kept[m["id"]]["code"], kept[m["id"]]["words"], kept[m["id"]].get("dubbed", False),
                                   kept[m["id"]].get("region")) for m in members if m["id"] in kept}
            elif "credits" not in self.steps or (rep.get("format") == "DVD" and not self.credits_vlc()):
                # (the credits scan off, or a DVD with no VLC to play it: nothing read, each version another
                # language, where its own pieces play)
                for m in members[1:]:
                    m["spoken"] = unread_spoken(m)
                    m["note"] = "another language at %s? (the film but for pieces of its own; not read)" % \
                        di.hms(m["spoken"]["at"])
                di.logger.info(i18n.log("{titles}: the film but for pieces of their own, another language's each; "
                                        "not read (the credits scan is off, or VLC isn't there for a DVD)",
                                        titles=", ".join(m["id"] for m in members)))
                continue
            else:
                try:
                    named = self.read_cards(drive, rep, members)
                except SystemExit:
                    raise
                except Exception as exc:          # (a nicety: never fail a scan over it)
                    di.logger.info(i18n.log("the versions' own pieces couldn't be read ({name}: {error})",
                                            name=type(exc).__name__, error=exc))
                    continue
                # (a dub's card in the film's own language, or in a language another version is in undubbed: the
                # dub's language isn't that one, nor known -- Toy Story's Hindi, credited in English)
                plain = {code for code, _, dub, _ in named.values() if code and not dub}
                named = {tid: (None if dub and (code == orig_code or code in plain) else code, words, dub, region)
                         for tid, (code, words, dub, region) in named.items()}
                # (one version's language unknown, one of their audio languages no version's: its -- Toy Story's
                # Hindi, its card in English; a studio dubs each version it makes)
                left = {a.get("lang") for m in members for a in m.get("audio") or [] if a.get("lang")} - \
                    {code for code, *_ in named.values() if code}
                unknown = [m for m in members if not (named.get(m["id"]) or (None,))[0]]
                if len(unknown) == 1 and len(left) == 1 and any(code for code, *_ in named.values()):
                    m, code = unknown[0], left.pop()
                    was = named.get(m["id"]) or (None, [], True, None)
                    named[m["id"]] = (code, list(was[1]) + ["(its only audio language left)"], True, None)
            ids = ", ".join(m["id"] for m in members)
            if len({code or "?" for code, *_ in named.values()}) < 2 or not any(code for code, *_ in named.values()):
                di.logger.info(i18n.log("{titles}: one film, its own title cards and credits each; no two languages "
                                        "read on them: left as versions", titles=ids))
                continue
            # (the film the one in its original language, TMDB's, where one is: Toy Story's English, not the longest)
            code_of = lambda m: (named.get(m["id"]) or (None,))[0]
            first = members[0]
            orig = next((m for m in members if orig_code and code_of(m) == orig_code and not named[m["id"]][2]), None)
            if orig is not None and orig is not first:
                first["role"], orig["role"] = Role.VERSION, Role.FEATURE
                orig["note"] = "the film (in its original language)"
                members = [orig] + [m for m in members if m is not orig]
                film_named(rep, {first["id"]}, orig["id"])
            main_code = code_of(members[0])
            for m in members:
                if m["id"] not in named:
                    continue
                code, words, dub, region = named[m["id"]]
                m["spoken"] = dict(card_spoken(m, code, words, main_code, region), dubbed=dub)
                language = m["spoken"]["language"] or "another language"
                if by_menu:
                    stream = said[m["id"]][1]
                    if stream and 0 < stream <= len(m.get("audio") or []):
                        m["spoken"]["audio"] = stream - 1        # (the menu's own: Toy Story's Dutch and Flemish)
                    m["spoken"]["menu"] = True
                    if m is not members[0]:
                        m["role"], m["note"] = Role.VERSION, "the film in %s (its menu's code says)" % language
                    di.logger.info(i18n.log("{title}: the film in {language} (its menu's code says)",
                                            title=m["id"], language=language))
                    continue
                if m is not members[0]:
                    m["role"] = Role.VERSION
                    m["note"] = "the film in %s (its own words: %s)" % (language, ", ".join(words))
                di.logger.info(i18n.log("{title}: the film in {language} (its own words: {words})",
                                        title=m["id"], language=language, words=", ".join(words)))

    def read_cards(self, drive, rep, members):
        """Each version's language (title_cards'), run by run where the versions differ (core.own_pieces': the
        film's places they take), shortest runs first (title cards before credits). A version's language its
        most particular pieces' (held by the fewest versions): Toy Story's Hungarian its dub's card, not the English
        opening it shares with the film and the Hindi; the film's own, nothing on its last piece but logos, the
        English opening. A piece's words those of no piece there the version hasn't (own_words), their language
        text_language's; a dub's credits (DUB_WORDS) mark it dubbed. Done once each has a language and its own pieces
        are read. A language only one of its audio tracks' (text_language's among). {title: (code, its own words,
        dubbed, region)}: code None, words enough on its own pieces but none."""
        # (the film's places where any differs, in runs: overlapping ones one -- Toy Story's Flemish ends in two
        # pieces, the English one in one, the Hungarian in the first of those two and its own. In each, each
        # version's pieces: its own where it has them (core.classify's [film's from, to, place, piece..., where it
        # plays, how long]), the film's elsewhere; (title, piece, where, how long) each)
        piece = lambda p: (tuple(p[3:6]), p[6], p[7])
        film_at = {p[2]: piece(p) for p in members[0].get("own_pieces") or ()}
        spans = sorted({(p[0], p[1]) for m in members[1:] for p in m.get("own_pieces") or ()})
        merged = []
        for a, b in spans:
            if merged and a < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        runs = {}
        for m in members:
            own = [p for p in m.get("own_pieces") or () if m is not members[0]]
            runs[m["id"]] = {}
            for a, b in merged:
                mine = [p for p in own if a <= p[0] and p[1] <= b]
                covered = {i for p in mine for i in range(p[0], p[1])}
                runs[m["id"]][a] = [(members[0],) + film_at[i] for i in range(a, b) if i not in covered and i in film_at] + \
                    [(m,) + piece(p) for p in mine]
        main_runs = runs[members[0]["id"]]
        holders = {}
        for m in members:
            for k, pieces in runs[m["id"]].items():
                for _, seg, _, _ in pieces:
                    holders.setdefault(seg, set()).add(m["id"])
        size = lambda pieces: sum(x[3] for x in pieces)
        order = sorted(main_runs, key=lambda k: min(size(runs[m["id"]][k]) for m in members))
        alone = {m["id"]: {x[1] for pieces in runs[m["id"]].values() for x in pieces if len(holders[x[1]]) == 1}
                 for m in members}
        readings = {m["id"]: [] for m in members}   # ((how many hold it, its language, dubbed, words, its run, region))
        check, read, sources = self.gone_check(drive), {}, {}

        def best(tid):
            said = sorted((r for r in readings[tid] if r[1] or r[2]), key=lambda r: (r[0], -len(r[3])))
            return said[0] if said else None

        def settled(tid):
            # (a language off a piece of its own: nothing can outweigh it; else every piece of its own read)
            b = best(tid)
            return b is not None and (b[0] == 1 and bool(b[1]) or alone[tid] <= set(read))
        di.logger.info(i18n.log("{titles}: the film but for pieces of their own; their language read off them",
                                titles=", ".join(m["id"] for m in members)))
        try:
            self.read_runs(rep, members, order, runs, holders, readings, read, sources, check, settled)
        finally:
            for src in sources.values():
                src.close()
            sources.clear()
        named = {}
        for m in members:
            r = best(m["id"]) or next((r for r in readings[m["id"]] if r[0] == 1), None)
            if r:
                named[m["id"]] = (r[1], r[3], r[2], r[5])
        return named

    def read_runs(self, rep, members, order, runs, holders, readings, read, sources, check, settled):
        """read_cards' reading, run by run (its order), each one's words beside the others' there (readings')."""
        for k in order:
            if all(settled(m["id"]) for m in members):
                break
            there = {}                          # (each piece in this run: whose title it's read off, where, how long)
            for m in members:
                for title, seg, start, secs in runs[m["id"]][k]:
                    there.setdefault(seg, (title, start, secs))
            if len(there) < 2:
                continue
            # (its short pieces first, its long ones only for a version still unsettled: Toy Story's dubs' cards
            # are read, not the three credits beside them)
            short = {seg for seg in there if there[seg][2] <= CARD_SHORT}
            for tier in (short, set(there) - short):
                if not tier or (tier is not short and all(settled(m["id"]) for m in members)):
                    continue
                for seg in sorted(tier):        # (in the disc's order)
                    if seg not in read:
                        read[seg] = self.piece_words(rep, there[seg][0], seg, there[seg][1], there[seg][2], sources, check)
                for m in members:
                    readings[m["id"]] = [r for r in readings[m["id"]] if r[4] != k]
                    mine = {x[1] for x in runs[m["id"]][k] if x[1] in read}
                    others = set().union(*[read[seg] for seg in there if seg not in mine and seg in read])
                    among = {a.get("lang") for a in m.get("audio") or [] if a.get("lang")} or None
                    for n in sorted({len(holders[seg]) for seg in mine}):
                        words = set().union(*[read[seg] for seg in mine if len(holders[seg]) == n])
                        code, hits = text_language(own_words(words, others), among)
                        dub = bool(own_words(words, others) & DUB_WORDS)
                        own = own_words(words, others, slips=True)
                        region = next((REGION_WORDS[w][1] for w in sorted(own_words(words, others))
                                       if w in REGION_WORDS and REGION_WORDS[w][0] == code), None)
                        if code or dub or (n == 1 and sum(1 for w in own if len(w) >= 3) >= 2):
                            readings[m["id"]].append((n, code, dub, hits[:8] if code else sorted(own)[:6], k, region))

    def piece_words(self, rep, m, seg, start, secs, sources, check):
        """The words read off one piece of a title (credits.norm's: where it plays, start, for secs), every CARD_STEP s
        or so (CARD_FRAMES at most): a Blu-ray's off the disc itself (credits.DiscSource), a DVD's played in VLC
        (credits.DvdSource: its decryption), each title opened once (sources)."""
        from . import credits
        src = sources.get(m["id"])
        if src is None:
            if rep.get("format") == "DVD":
                for other in list(sources):     # (one title played at a time: the drive's one reader, VLC's one player)
                    sources.pop(other).close()
                src = credits.DvdSource(rep["path"], m["id"], self.credits_vlc(),
                                        aspect=(m.get("video_info") or {}).get("aspect"), check=check)
            else:
                src = credits.DiscSource(rep["path"], m["id"], disc=self.bd_disc(rep), check=check)
            sources[m["id"]] = src
        step = max(CARD_STEP, secs / CARD_FRAMES)
        words, k = set(), 0
        while k * step < secs:
            f = src.frame(start + (k + 0.5) * step, small=True)
            if f is not None:
                words.update(w for r in credits.rows_of(f) for w in credits.norm(r))
            k += 1
        di.logger.info(i18n.log("{clip} ({seconds:.0f} s, {frames} frames): {count} words read",
                                clip=seg[0] if isinstance(seg[0], str) else "%s cell %d-%d" % (m["id"], seg[1], seg[2]),
                                seconds=secs, frames=k, count=len(words)))
        return words

    @staticmethod
    def film_language(args, rep):
        """The film's or show's original language, as TMDB has it (core.original_language: with your key, kept in
        your case files), as rep["original_language"] -- for the rip menu's "Foreign films and shows in their
        original language" (core.rip_language: anime in Japanese). A film or show identified, not a set; a nicety,
        never a scan's failure."""
        rep.pop("original_language", None)
        cand = (rep.get("candidates") or [None])[0]
        if not (cand and cand.get("kind") in ("movie", "tv") and cand.get("imdb_id") and di.adopt_guess(rep.get("candidates"))):
            return
        try:
            lang = di.original_language(getattr(args, "library", None), cand["imdb_id"],
                                        getattr(args, "tmdb_key", None) or os.environ.get("TMDB_API_KEY"),
                                        online=not getattr(args, "offline", False))
        except Exception as exc:          # (a nicety: never fail a scan over it)
            di.logger.info(i18n.log("the original language couldn't be looked up ({name}: {error})",
                                    name=type(exc).__name__, error=exc))
            return
        if lang:
            rep["original_language"] = lang
            di.logger.info(i18n.log("the original language: {language} (TMDB)", language=lang))

    def command(self, name, drive, args=None, state=None):
        """One command (COMMANDS): scan, every step; identify, no step that can be left out; menus, detect or
        credits alone, run whatever the disc, on the state handed in when it's this disc's (no step before it
        run again), else on the disc identified first. The report, saying whether its menus can be read with no
        VLC ("menus_without_vlc": reads_without_vlc's, for a front end's warnings)."""
        rep = self._command(name, drive, args, state)
        if isinstance(rep, dict):
            rep["menus_without_vlc"] = bool(self.reads_without_vlc(rep))
        return rep

    def _command(self, name, drive, args=None, state=None):
        if name in ("scan", "identify"):
            if name == "identify":
                self.steps = set()
            return self.run(drive, args, state)
        if name not in COMMANDS:
            raise ValueError("no such command: %s" % name)
        with self.session(args) as args:
            rep = state if state and state.get("content_hash") and di.same_disc(drive, state["content_hash"]) else None
            if rep is None:              # (identified first: the disc's own files read, no step that's left out)
                if state:
                    di.logger.info(i18n.log("the state handed in is another disc's ({disc}): not used",
                                            disc=(state.get("content_hash") or "?")[:8]))
                    self.notice("other-disc")
                steps, self.steps = self.steps, set()
                try:
                    rep = self.run(drive, args)
                finally:
                    self.steps = steps
            else:
                rep = dict(rep, path=drive)
                self.before = state
            self.steps.add(name)
            self.forced.add(name)
            if name == "credits":
                return self.credits(drive, args, rep)
            if name == "menus":
                return self.menus_witness(drive, args, rep)
            if self.bd_menus(drive, args, rep):
                # (Detect titles on a Blu-ray film whose menu files name its titles, whichever reader's -- Sony's menu
                # project, Mulan's code: named as the scan does, no menu crawled. None: the crawl, as any disc's)
                self.events("found", what="titles", detected=rep.get("detected") or {}, files=True)
                return rep
            return self.detect(drive, args, rep)

    def detect(self, drive, args, rep):
        """Detect titles: the disc's menus staked out (stakeout) and its titles named (name_titles), kept on the
        report for you to confirm (its "detected", over the scan's names; yours win). Its episodes settling the
        show, or several films found: the disc scanned again, the stakeout kept. What stopped it, a notice: no-vlc,
        no-makemkv, no-reader, unsupported, no-menu."""
        from . import menus
        vlc = self.vlc()
        if rep.get("format") == "Blu-ray":
            if not self.reads_without_vlc(rep) and self.menu_files(rep) is None:
                self.notice("no-makemkv")
                return rep
        elif not vlc:
            self.notice("no-vlc")
            return rep
        self.step("detect")
        di.step("stakeout")
        try:
            raw = self.stakeout(rep, vlc)
        except menus.Cancelled:
            if self.disc_gone(drive):
                raise SystemExit("the disc was removed")
            self.check()
            raise
        except menus.NoReader as exc:
            di.logger.warning("%s", exc)
            self.notice("no-reader")
            return rep
        except menus.NoVlc:
            self.notice("no-vlc")
            return rep
        except menus.Unsupported:
            self.notice("unsupported")
            return rep
        except menus.Lost as exc:        # (no menu answered: not an error, unless the disc went)
            if self.disc_gone(drive):
                raise SystemExit("the disc was removed")
            di.logger.info(i18n.log("no menu answered on this disc ({error})", error=exc))
            self.notice("no-menu")
            return rep
        rep = dict(rep, menu_raw=raw, unreadable=list(raw.get("unreadable") or []))
        found = self.name_titles(raw, rep)
        top = (rep.get("candidates") or [None])[0]
        several = len(found.get("features") or []) >= 2 and not rep.get("personal_hit") and \
            not (rep.get("discdb") or {}).get("hit") and not (top and top.get("kind") == "collection")
        follow = "scan-menus-again" if several else "scan" if found.get("settles") else None
        if follow and getattr(args, "no_follow_up", False):     # (the caller's to do: the app's answer first)
            rep["menu_found"] = found
            rep["follow_up"] = follow
            self.events("found", what="titles", detected=detected_for(rep, found), follow_up=follow)
            return rep
        if follow:
            # (the show or the season by its episodes, or several films: the disc identified again, the stakeout kept)
            steps, self.steps = self.steps, self.steps - {"detect", "credits"}
            try:
                return self.run(drive, args, state=rep, menus_again=rep["content_hash"] if several else None)
            finally:
                self.steps = steps
        rep["menu_found"] = found
        labels = detected_for(rep, found)
        if labels:
            rep["detected"] = labels
        # (a title counted as a film the menus name otherwise; titles whose films are unknown apart, their names read)
        self.recount_films(drive, args, rep)
        labels = rep.get("detected") or labels
        self.events("found", what="titles", detected=labels)
        return rep

    def credits_check(self, drive, title):
        """Asked before each frame the credits read (credits' sources): told as progress ("credits", the frames
        so far, the title), the scan called off or the disc taken out ending it there (gone_check)."""
        gone, n = self.gone_check(drive), [0]

        def check(*a):
            n[0] += 1
            self.events("progress", stage="credits", k=n[0], n=0, title=title["id"])
            gone()
        return check

    def gone_check(self, drive):
        """A scan step's progress (menus.waits_told's, off the Tk thread): the drive asked every
        DISC_CHECK whether its disc is still in; taken out, the scan ends there (SystemExit: "removed")."""
        asked = [time.time()]

        def check(stage=None, *a):
            self.check()
            if time.time() - asked[0] >= self.DISC_CHECK:
                asked[0] = time.time()
                if self.disc_gone(drive):
                    raise SystemExit("the disc was removed")
        return check

    def bd_disc(self, rep, log=None):
        """The Blu-ray in rep opened for reading (hdmv_menus.Disc: its files, an encrypted disc unlocked, about
        14 s), once a scan: its menus' step and its credits' share it, whichever comes first opening it. Kept by
        the disc's fingerprint, for this scan only (run's); outside a scan, opened afresh each time."""
        import hdmv_menus
        from . import bdhdmv
        kept = self.bd_open
        key = (rep.get("path"), rep.get("content_hash"))
        say = log or (lambda line: di.logger.info(line))
        if kept is not None and key in kept:
            say(i18n.log("the disc is already unlocked"))
            return kept[key]
        t0 = time.time()
        disc = hdmv_menus.Disc(rep["path"], aacs=bdhdmv.aacs_for(rep["path"]))
        say(i18n.log("the disc opened and unlocked in {seconds:.1f} s", seconds=time.time() - t0))
        if kept is not None:
            kept.clear()
            kept[key] = disc
        return disc

    def program_map(self, drive, rep):
        """What a DVD's program says its menus do (menus.program_map), off the Tk thread: its menu
        data as kept (a few seconds' read off the disc the first time, VLC unlocking the drive,
        then kept), the program run in memory. None for a Blu-ray, or a disc whose program can't
        be read (the scan goes on without it)."""
        from . import menus
        if not rep or rep.get("format") != "DVD" or not rep.get("content_hash"):
            return None
        self.step("program")
        di.step("routes")
        t0 = time.time()
        try:
            vlc = self.vlc()
            # (VLC's waits told: the disc taken out meanwhile ends the scan there, SystemExit, not minutes on)
            with menus.waits_told(self.gone_check(drive)):
                structure = menu_data(drive, rep["content_hash"], vlc, lambda m: di.logger.info(i18n.log("menus: {line}", line=m.strip())),
                                      oldest=2)
            pmap = menus.program_map(drive, structure) if structure else None
        except Exception as exc:          # (a nicety: never fail a scan over it)
            di.logger.info(i18n.log("the disc's program couldn't be read ({name}: {error})", name=type(exc).__name__, error=exc))
            return None
        if pmap:
            di.logger.info(i18n.log("the disc's program: {played} titles its buttons play, {chained} only a chain reaches, {first} before "
                           "the menu ({time:.1f} s)", played=len(pmap["plays"]), chained=len(pmap["chained"]), first=len(pmap["opening"]), time=time.time() - t0))
        return pmap

    def bd_menus(self, drive, args, rep, pictures=True):
        """A Blu-ray's menus as its own files name its titles (bdmenus: Sony's BD-J framework's
        menu project, Muppets from Space): the menus' word on each, waiting for you in Edit titles
        as Detect titles' is on a DVD. Read off the disc's files; no VLC, no Java. Whether its files named any
        titles. pictures: its buttons' pictures read too (OCR, as Detect titles is set: reads_menus); else the
        files' plain words alone (~1 s: file_reader_timing), naming only titles nothing has labelled yet -- the
        menus' earlier word, read off their pictures, is never put back to a plainer one."""
        from . import bdmenus
        if not rep or rep.get("format") != "Blu-ray" or rep.get("kind") == "tv":
            return False
        self.step("disc-menus")
        crops = {}                        # (each title's button picture, as read: to look at in Edit titles)
        from . import menus
        titles = None

        def read_words(image, own=()):
            # (every reader's button art read one way, a crawled button's: put right by the film's people, the
            # dictionary and the words the disc's own files spell -- own: Enchanted's notes, "Rarate" Karate)
            return menus.read_picture(image, list(names) + list(own), is_word, proper)
        read, cut = (read_words, crops) if pictures else (None, None)   # (no picture opened without them)
        try:
            titles, is_word, names = self.menu_dictionary(rep, args, lambda line: None) if pictures else (None, None, [])
            # (the film's proper names, its title's words its people have: Thor Ragnarok's small capitals read "thor";
            # the film as the namer has it, naming_film, as a crawled DVD's are put right by)
            proper = menus.film_name_words(naming_film(rep), names)
            # (a menu project: its titles, their words, pages and ways)
            entries, texts = bdmenus.project_film(drive, bdmenus.menu_project(drive))
            if not entries:               # (Warner's framework: its plain text files, its buttons' art read)
                entries, texts = bdmenus.wb_film(drive, read, cut, is_word=is_word)
            if not entries:               # (a menu template in plain text files: Spider-Man's)
                entries, texts = bdmenus.template_film(drive)
            if not entries:               # (a template's streams.xml alone, its buttons' art read: Enchanted's)
                entries, texts = bdmenus.streams_film(drive, read, cut)
            if not entries:               # (its menu laid out in XML, its buttons' art read: The Great Mouse Detective's)
                entries, texts = bdmenus.layout_film(drive, read, cut)
            if not entries:               # (a table of its playlists by name and role, its buttons' art read: Toy Story 3's)
                entries, texts = bdmenus.table_film(drive, read, cut)
            if not entries:               # (that table compiled into its code, its pages' button art read: Toy Story 2's)
                entries, texts = bdmenus.code_table_film(drive, read, cut)
            if not entries:               # (BD-Jive's scene and playlist database, its buttons' art read: Shrek Forever After's)
                entries, texts = bdmenus.jive_film(drive, read, cut)
            if not entries:               # (onQ's playlist table: the film and the menu's own by name, The Dark Knight 4K's)
                entries, texts = bdmenus.onq_film(drive, read, cut)
            if not entries:               # (menu elements built in code, its buttons' art read: Kung Fu Panda 3's)
                entries, texts = bdmenus.element_film(drive, read, cut)
            if not entries:               # (BD-Jive's layers, each slot's script read, its art read: Megamind's)
                entries, texts = bdmenus.layers_film(drive, read, cut)
            if not entries:
                di.logger.info(i18n.log("menus: no reader of menu files fits this disc"))
                return False
            entries, texts, crops = menus_meant(rep.get("titles") or [], entries, texts, crops)
            film = naming_film(rep)
            con = di.imdb_open(getattr(args, "imdb_dir", None) or di.default_imdb_dir(), allow_download=False,
                               log=lambda m: None)
            try:
                labels = bdmenus.project_labels(rep.get("titles") or [], entries, film,
                                                lambda n: di.known_film(con, n),
                                                texts)
            finally:
                con.close()
            if not pictures:              # (only what's unlabelled: test_plain_menu_files_never_undo_a_label)
                labels = {tid: lab for tid, lab in labels.items() if tid not in (rep.get("labels") or {})}
        except Exception as exc:          # (a nicety: never fail a scan over it)
            di.logger.info(i18n.log("the disc's menu project couldn't be read ({name}: {error})", name=type(exc).__name__, error=exc))
            return False
        finally:
            if titles is not None:
                titles.close()
        shown = button_pictures(crops, texts or {}, rep.get("content_hash"),
                                   {e["playlist"]: e["trail"] for e in entries if e.get("trail")})
        if shown:
            rep["menu_pictures"] = shown
        by = {t["id"]: t for t in rep.get("titles") or []}
        before = {tid: (t.get("role"), t.get("note")) for tid, t in by.items()}
        pieces = bdmenus.project_pieces(rep.get("titles") or [], labels)
        for whole in set(pieces.values()):
            parts = [p for p, w in pieces.items() if w == whole]
            if all((labels.get(p) or {}).get("exact") for p in parts):
                # (each piece a button of its own: each its own title, the whole their Play All)
                labels.pop(whole, None)
                by[whole]["role"], by[whole]["note"] = Role.PLAY_ALL, "plays %s (its menu's buttons play each)" % ", ".join(parts)
                for p in parts:
                    del pieces[p]
        for tid in [tid for tid, lab in labels.items() if not lab.get("exact") and (by.get(tid) or {}).get("role") == Role.DUPLICATE]:
            # (a copy the scan knows, the same video as another title, its menus' word not certain: a copy still,
            # under Show more, nothing waiting for you -- Finding Nemo's 277, its Sneak Peeks' 274 before the menu)
            labels.pop(tid)
        for piece, whole in pieces.items():
            # (a piece of another named title: not ripped twice, nor its label waiting for you)
            labels.pop(piece, None)
            by[piece]["role"] = Role.SEGMENT
            by[piece]["note"] = "a piece of %s (%s), which plays it whole" % (whole, (labels.get(whole) or {}).get("title"))
        for pid in bdmenus.project_play_alls(rep.get("titles") or [], entries):
            if by[pid].get("role") in (Role.EXTRA, Role.JUNK, None):
                by[pid]["role"], by[pid]["note"] = Role.PLAY_ALL, "the menus' Play All (its menu project says)"
        for e in entries:
            # (the menu's own -- a logo, a card, a set-up picture -- the scan took for an extra by its length: Toy
            # Story's five-minute "maximizerGamma", a test pattern)
            t = by.get(e["playlist"]) if e.get("machinery") else None
            was = (rep.get("labels") or {}).get(t["id"]) if t else None
            if was and was.get("source") == di.LABEL_MENUS and getattr(args, "library", None) is not None \
                    and rep.get("content_hash"):
                # (the menus' own earlier word on it, read better now: cleared -- never yours)
                di.set_label(args.library, rep["content_hash"], t["id"])
                rep["labels"] = {k: v for k, v in rep["labels"].items() if k != t["id"]}
                t.pop("scan_role", None)
                t.pop("scan_note", None)
                was = None
            if t and not was and t.get("role") in (Role.EXTRA, Role.JUNK, None):
                t["role"], t["note"] = Role.MENU, "the menu's own \"%s\", not an extra (its menu's files say)" % e["machinery"]
        listed_extras(rep.get("titles") or [], entries)
        # (each Play All's name by its page's heading, the one namer's, for its row: "Deleted Scenes", "Story With Intro")
        name_play_alls(rep.get("titles") or [], menus.play_all_names(
            {e["playlist"]: {"name": e.get("said") or "", "heading": e["under"]}
             for e in entries if e.get("under") and re.search(r"play[ _]?all", e["name"], re.I)}, film))
        intro_pieces(rep.get("titles") or [], set(labels) | set(rep.get("labels") or {}))
        film_languages(rep, entries)
        # (a name off its menu button, linked to its playlist through the project: known, not a
        # guess; saved as yours are, for TheDiscDB too. What rests on a judgement (an ad by its
        # frame rate, a project's own shorthand) waits for you in Edit titles)
        mine = dict(rep.get("labels") or {})
        saved = []
        con = getattr(args, "library", None)
        h = rep.get("content_hash")
        # (what the project made of the scan's titles, a Play All, a piece, in your case files too: the scan
        # recorded them before it was read. Help TheDiscDB's titles come from there)
        moved = [(t["role"], t.get("note"), h, tid) for tid, t in by.items() if (t.get("role"), t.get("note")) != before[tid]]
        if moved and con is not None and h:
            with con:
                con.executemany("UPDATE titles SET role=?, note=? WHERE hash=? AND title_id=?", moved)
        for tid, lab in sorted(labels.items()):
            if lab.get("exact") and con is not None and h and save_menu_label(con, h, mine, tid, dict(lab, season=None, episode=None)):
                saved.append(tid)
        if saved or mine != (rep.get("labels") or {}):
            rep["labels"] = mine
        if saved:
            di.logger.info(i18n.log("the disc's menu files name {count} of its titles: saved", count=len(saved)))
        waiting = {tid: lab for tid, lab in labels.items() if tid not in mine}
        if labels:
            rep["detected"], rep["bd_project"] = labels, len(entries)
            rep["staked_out"] = bool(waiting)          # (titles waiting for you, if any)
            di.logger.info(i18n.log("the disc's menu project names {count} of its titles ({entries} entries; {waiting} waiting for you)", count=len(labels), entries=len(entries), waiting=len(waiting)))
        self.recount_films(drive, args, rep)
        return bool(labels)

    @staticmethod
    def seen_before(args, rep):
        """A Blu-ray's titles that are, clip for clip, titles you or the menus labelled on another disc of yours
        (core.seen_elsewhere: the same files, or the same encodes -- Disney's ads and intros, shared by its discs of
        those years): that label saved for each as the scan's (LABEL_SEEN), where nothing else names it (yours,
        the menus'); one saved so before brought up to date. In a moment: the clips' info the scan read already."""
        con, h = getattr(args, "library", None), rep.get("content_hash")
        if con is None or not h or rep.get("format") != "Blu-ray":
            return
        try:
            found = di.seen_elsewhere(con, h, rep.get("titles"))
        except Exception as e:                      # (a nicety: never a scan lost over it)
            di.logger.info(i18n.log("couldn't look for these titles on your other discs ({error})", error=e))
            return
        mine = dict(rep.get("labels") or {})
        saved = []
        for tid, (lab, other, their_id) in sorted(found.items()):
            old = mine.get(tid)
            if old and old.get("source") != di.LABEL_SEEN:
                continue                            # (yours, or the menus' own word on it)
            new = {k: lab.get(k) for k in ("type", "title", "season", "episode")}
            new["source"] = di.LABEL_SEEN
            if lab.get("description"):
                new.update(description=lab["description"], text=lab.get("text"))
            if old and all(old.get(k) == new.get(k) for k in ("type", "title", "season", "episode", "description")):
                continue
            di.set_label(con, h, tid, new["type"], lab.get("text") or lab.get("title"), new["season"], new["episode"],
                         source=di.LABEL_SEEN)
            mine[tid] = new
            saved.append(tid)
            # (the user's form, 2026-12-10: "00250.mpls labelled Promo Disney Movie Rewards from 3D2D9347 00260.mpls")
            di.logger.info(i18n.log("{title} labelled {label} from {disc} {other_title}", title=tid,
                                    label=" ".join(x for x in (new["type"], new["title"]) if x), disc=other[:8],
                                    other_title=their_id))
        if saved:
            rep["labels"] = mine
            di.apply_labels(rep.get("titles") or [], mine)
        # (and what another disc's menu files call their own, file for file -- Toy Story 3's audio set-up, Toy
        # Story's "maximizerSpeaker": the menu's own here too, where nothing names it and its own menus said nothing)
        try:
            own = di.menus_own_elsewhere(con, h, rep.get("titles") or [])
        except Exception as e:
            di.logger.info(i18n.log("couldn't look for these titles on your other discs ({error})", error=e))
            return
        moved = []
        for t in rep.get("titles") or []:
            if t["id"] not in own or t["id"] in mine or t.get("role") not in (Role.EXTRA, Role.JUNK, None):
                continue
            other, their_id, note = own[t["id"]]
            t["role"], t["note"] = Role.MENU, di.RECLASSIFIED_NOTE % (other[:8], their_id)
            moved.append((t["role"], t["note"], h, t["id"]))
            # (the user's form, 2026-12-10, its note's words too, told apart from a label carried over: "00201.mpls
            # reclassified as menu content due to 3D2D9347 00251.mpls")
            di.logger.info(i18n.log("{title} reclassified as menu content due to {disc} {other_title}", title=t["id"],
                                    disc=other[:8], other_title=their_id))
        if moved:
            with con:
                con.executemany("UPDATE titles SET role=?, note=? WHERE hash=? AND title_id=?", moved)

    def recount_films(self, drive, args, rep):
        """A title counted as maybe one of the disc's films, named now as something else (by the menus, saved or
        waiting for you): the disc identified again, its films counted without it -- Spider-Man's E! special
        "Spider-Mania", its menu button an extra's, no second film. rep brought up to date in place. (And, the
        menus read, TheDiscDB's cleaner names kept where the two agree -- keep_cleaner_names -- and where TheDiscDB
        names titles otherwise: discdb_check.)"""
        keep_cleaner_names(rep, getattr(args, "library", None))
        self.discdb_check(rep)
        apart = set(rep.get("apart_ids") or [])
        others = di.not_films(dict(menu_named(rep), **(rep.get("labels") or {}))) if rep.get("films_apart", 0) >= 2 else set()
        # (and titles whose films were known but not which is which, the menus' words for them read now)
        unsure = with_copies(rep.get("titles"), rep.get("unsure_titles") or {})
        words = set(menu_named(rep)) | set(getattr(args, "title_phrases", None) or {})
        if apart & others:
            di.logger.info(i18n.log("{titles} named as not a film: its films counted again", titles=", ".join(sorted(apart & others))))
        elif unsure & words:
            di.logger.info(i18n.log("the menus' words for {titles}: which film each is, worked out again",
                                    titles=", ".join(sorted(unsure & words, key=lambda x: di._title_num({"id": x})))))
        else:
            return
        args.menu_named = menu_named(rep)
        try:
            again = di.identify(drive, args)
        finally:
            args.menu_named = None
        kept = {k: rep[k] for k in ("detected", "bd_project", "menu_pictures", "staked_out", "menu_raw", "menu_found", "unreadable",
                                    "discdb_disagrees", "discdb_differs")
                if k in rep and k not in again}
        # (each title's language as its menus play it: scan.film_languages', read once)
        spoken = {t["id"]: t["spoken"] for t in rep.get("titles") or [] if t.get("spoken")}
        rep.clear()
        rep.update(again, **kept)
        for t in rep.get("titles") or []:
            if t["id"] in spoken:
                t["spoken"] = spoken[t["id"]]
        self.film_language(args, rep)
        if rep.get("menu_raw"):           # (the menus' titles named for the film as it is now)
            rep["menu_found"] = self.name_titles(rep["menu_raw"], rep)
            rep["detected"] = detected_for(rep, rep["menu_found"]) or rep.get("detected")
            keep_cleaner_names(rep)           # (named again: TheDiscDB's cleaner names kept again)
        self.events("found", what="match", status=rep.get("status"), best_guess=rep.get("best_guess"),
                    content_hash=rep.get("content_hash"), format=rep.get("format"), kind=rep.get("kind"))

    @staticmethod
    def discdb_check(rep):
        """Where TheDiscDB names this disc's titles otherwise than its menus (discdb_disagreements): each in the log;
        DISCDB_DISAGREE_MIN or more, kept as rep["discdb_disagrees"] for Edit titles' warning (the user's,
        2026-12-05: worth checking, and maybe corrections for TheDiscDB)."""
        found = discdb_disagreements(rep, detail=True)
        said = lambda lab: ("%s %s" % (lab["type"], lab["title"])).strip()
        for tid, ours, theirs in found:
            di.logger.info(i18n.log("TheDiscDB names {title} otherwise than the menus: {theirs} (the menus: {ours})",
                                    title=tid, theirs=said(theirs), ours=said(ours)))
        if len(found) >= DISCDB_DISAGREE_MIN:
            rep["discdb_disagrees"] = [tid for tid, _, _ in found]
        else:
            rep.pop("discdb_disagrees", None)
        # (each one's names, however many: a warning by the title in Edit titles, both names on it)
        if found:
            rep["discdb_differs"] = {tid: {"ours": ours, "theirs": theirs} for tid, ours, theirs in found}
        else:
            rep.pop("discdb_differs", None)

    def program_seen(self, rep, pmap):
        """The program map on the scan (core.apply_program_map): the title each button plays the
        original of its copies, a play-all's chain whole."""
        if not rep or not pmap:
            return
        before = {t["id"]: t.get("role") for t in rep.get("titles") or []}
        for line in di.apply_program_map(rep, pmap) or []:
            di.logger.info(line)              # (the film put right, or a doubt: in the case notes)
        moved = [t["id"] for t in rep.get("titles") or [] if before.get(t["id"]) != t.get("role")]
        if moved:
            di.logger.info(i18n.log("the disc's program put these titles right: {titles}", titles=", ".join(moved)))

    def menus(self, drive, args, rep):
        """The disc's menus, as the scan uses them (off the Tk thread): a stakeout this session
        of the same disc, kept, its titles named for the film as it is now; else, as Settings say
        (Detect titles during a scan), a stakeout: its pictures read for the disc's name
        (menus_witness, reading those rather than a first look) and its titles named; else the
        first look of menus_witness alone."""
        from . import menus
        h = rep.get("content_hash")
        before = self.before if self.before is not None and self.before.get("content_hash") == h else None
        raw = (before or {}).get("menu_raw")
        plain = False
        if raw is None:                  # (a Blu-ray whose files list its menu, nothing played: its pictures read
            plain = not self.reads_menus(rep)       # as Detect titles is set, its plain words always)
            raw = self.menu_files(rep, pictures=not plain)
        if raw is not None:              # staked out already (the state's): kept (Detect titles makes a new one)
            args.title_phrases = menus.feature_phrases(raw, menus.menu_dir(h), di.word_checker(getattr(args, "imdb_dir", None)))
            # (files read without their pictures: no stakeout's pictures to read for the disc's name)
            rep = self.menus_witness(drive, args, rep, staked=not plain)
            rep["menu_raw"] = raw
            rep["unreadable"] = list(raw.get("unreadable") or [])   # (where the disc wouldn't read: core.unreadable_titles)
            rep["menu_found"] = self.name_titles(raw, rep)
            rep = self.settle_by_menus(drive, args, rep, raw)
            self.recount_films(drive, args, rep)      # (titles named otherwise, or told apart, by the menus' words)
            if before is not None and before.get("staked_out"):
                rep["staked_out"] = True          # (its titles still wait for you in Edit titles)
            return rep
        vlc = self.vlc()
        if not self.stakeout_in_scan(rep, vlc) or self.files_instead(rep):
            return self.menus_witness(drive, args, rep)
        self.step("detect")
        di.step("stakeout")
        try:
            raw = self.stakeout(rep, vlc)
        except menus.Cancelled:          # (its disc taken out: the scan ends there, as a disc gone mid-scan)
            if self.disc_gone(drive):
                raise SystemExit("the disc was removed")
            self.check()                 # (the scan called off: it ends here)
            return self.menus_witness(drive, args, rep)
        except menus.Unsupported:        # (why, in the log: the scan goes on)
            self.notice("unsupported")
            return self.menus_witness(drive, args, rep)
        except menus.Lost as exc:        # (no menu answered: Psych's bonus disc has none. Not an error)
            di.logger.info(i18n.log("no menu answered on this disc ({error}): the scan goes on without one", error=exc))
            return self.menus_witness(drive, args, rep)
        except Exception:
            di.logger.exception(i18n.log("reading the menus failed: the scan goes on without them"))
            return self.menus_witness(drive, args, rep)
        # each film's own menu, read apart (a disc of several films): what names each title
        args.title_phrases = menus.feature_phrases(raw, menus.menu_dir(h), di.word_checker(getattr(args, "imdb_dir", None)))
        rep = self.menus_witness(drive, args, rep, staked=True)   # (reads the stakeout's pictures, kept)
        rep["menu_raw"] = raw
        rep["unreadable"] = list(raw.get("unreadable") or [])       # (where the disc wouldn't read: core.unreadable_titles)
        rep["menu_found"] = self.name_titles(raw, rep)
        rep = self.settle_by_menus(drive, args, rep, raw)
        self.recount_films(drive, args, rep)          # (titles named otherwise, or told apart, by the menus' words)
        rep["staked_out"] = True
        return rep

    @staticmethod
    def menu_style(rep):
        """A Blu-ray's kind of menus, in the log (bdmenus.menu_style), the disc named: a line that
        stands alone, to count which discs have which."""
        if rep.get("format") != "Blu-ray" or rep.get("from_sample") or not rep.get("path"):
            return
        from . import bdmenus
        di.logger.info(i18n.log("menus: {style}  [{disc} {label}]", style=bdmenus.style_line(bdmenus.menu_style(rep["path"])), disc=(rep.get("content_hash") or "")[:8], label=rep.get("label") or i18n.log("no label")))
        # (whether its menus keep their content in files, and whether we read them: a disc that has them, in a
        # layout not read yet, is one to add support for)
        try:
            for line in bdmenus.files_lines(rep["path"], rep.get("label")):
                di.logger.info(i18n.log("menus: {line}", line=line))
        except Exception as exc:        # (a nicety: never fail a scan over it)
            di.logger.info(i18n.log("menus: the disc's menu files couldn't be looked at ({name}: {error})", name=type(exc).__name__, error=exc))
        if film_only(rep.get("titles")):
            di.logger.info(i18n.log("menus: nothing besides the film for them to name: no other title is long enough to be an extra"))

    @staticmethod
    def menu_files(rep, pictures=True):
        """A Blu-ray's titles from its menu's own files (bdcrawl.from_files), or None: not such a disc.
        Whatever the scan took it for: its episodes say it's a show. Off the Tk thread. No VLC, no Java,
        and never a reason for the scan to fail. pictures: its buttons' pictures read (OCR) and saved; else
        the files' plain words alone, no picture opened."""
        if rep.get("format") != "Blu-ray" or rep.get("from_sample") or not rep.get("path"):
            return None
        from . import bdcrawl
        try:
            from . import menus
            return bdcrawl.from_files(rep["path"], rep.get("label"), rep.get("titles") or [],
                                      lambda line: di.logger.info(i18n.log("menus: {line}", line=line.strip())),
                                      out_dir=menus.menu_dir(rep["content_hash"]) if pictures else None,
                                      pictures=pictures)
        except Exception:
            di.logger.exception(i18n.log("reading the disc's menu files failed"))
            return None

    @staticmethod
    def files_saved(args, rep):
        """What a disc's menu files say for certain, saved as a menu project file's is, with nothing to
        confirm: each title the files number and the show's list names, and those they tie to it, if
        the words on the menu agreed with that list or the show's already settled. Not a title only
        left out of them: that's for you to look at, Other for now. TheDiscDB's names kept where they say the same,
        more cleanly (keep_cleaner_names)."""
        tv = (rep.get("menu_raw") or {}).get("tv") or {}
        found = rep.get("menu_found") or {}
        con, h = getattr(args, "library", None), rep.get("content_hash")
        if not tv.get("exact") or not found.get("episodes") or con is None or not h:
            return
        if any(e.get("by") != "disc" for e in found["episodes"]):
            return
        read = any(re.sub(r"^\W*\d+\W*", "", r.get("text") or "") for r in tv["readings"] if r.get("number") is not None)
        if not (read or rep.get("personal_hit") or (rep.get("discdb") or {}).get("hit")):
            return
        mine = dict(rep.get("labels") or {})
        saved = 0
        for tid, lab in detected_for(rep, found).items():
            if lab.get("type") and lab["type"] != Type.OTHER and save_menu_label(con, h, mine, tid, lab):
                saved += 1
        if saved or mine != (rep.get("labels") or {}):
            rep["labels"] = mine
            di.logger.info(i18n.log("the disc's menu files settle {saved} of its titles: saved", saved=saved))
            keep_cleaner_names(rep, con)      # (saved after the menus' read: TheDiscDB's cleaner names kept here too)

    @staticmethod
    def files_instead(rep):
        """Whether a Blu-ray film's menus are left to its menu files (bd_menus reads them after menus): a menu no
        crawl can read (Java), whose files one of our readers names titles from. Logged when so; any failure is
        False (the crawl tries, as before). Never for a show: bd_menus reads films only.

        Example: The Dark Knight 4K, onQ: its table read, no "couldn't read this disc's menus" notice."""
        if rep.get("format") != "Blu-ray" or rep.get("kind") == "tv" or rep.get("from_sample") or not rep.get("path"):
            return False
        from . import bdmenus
        try:
            if bdmenus.crawlable(bdmenus.menu_style(rep["path"])):
                return False
            named, reader = bdmenus.files_read(rep["path"], rep.get("label"))
        except Exception:
            return False
        if named:
            di.logger.info(i18n.log("menus: a Java menu, its titles read from its files ({reader}): no crawl to try",
                                    reader=i18n.log(reader)))
        return bool(named)

    def stakeout_in_scan(self, rep, vlc):
        """Whether the scan goes on stakeout ahead of being asked: VLC to do it with (or a Blu-ray's menus
        read from its files, needing none), and its menus wanted."""
        # (a Blu-ray's menus read from its files alone, hdmv-menus' way: no VLC crawl to fall back to)
        able = self.reads_without_vlc(rep) if (rep or {}).get("format") == "Blu-ray" else bool(vlc)
        return able and self.menus_wanted(rep)

    @staticmethod
    def reads_without_vlc(rep):
        """Whether a disc's menus can be read with no VLC: a Blu-ray, the hdmv-menus library installed and
        MakeMKV's own library to open it with (its menus HDMV, or not, the stakeout itself sees)."""
        if not rep or rep.get("format") != "Blu-ray":
            return False
        if rep.get("bd_project"):            # (its menus in its own files: a menu project file)
            return True
        from . import bdhdmv
        return bdhdmv.available() and (bdhdmv.aacs_library() is not None or not bdhdmv.encrypted(rep["path"]))

    def menus_mode(self, rep):
        """When the scan runs Detect titles on a disc like this (--detect-when: "uncertain", "unknown"), or "never":
        not a step it runs (--steps, --skip), or not for its format (--detect-formats)."""
        o = self.options
        if "detect" not in self.steps or rep.get("format") not in (getattr(o, "detect_formats", None) or ()):
            return "never"
        return getattr(o, "detect_when", None) or "uncertain"

    def menus_wanted(self, rep):
        """Whether the scan asks a disc's menus (Settings > Disc, with Detect titles on): when
        the film isn't certain (not yours, not TheDiscDB's: unnamed, a guess, a second feature
        unnamed), or also on every disc whose titles aren't known (TheDiscDB's, your labels)."""
        mode = self.menus_mode(rep)
        if mode == "never" or rep.get("from_sample") or not rep.get("path"):
            return False
        hit = (rep.get("discdb") or {}).get("hit")
        weak = not rep.get("personal_hit") and not hit and (
            str(rep.get("status", "")).startswith("unidentified") or not di.is_probable(rep.get("candidates"))
            or self.more_films(rep))
        # (titles whose films are known but not which is which: their menus read to tell, however sure the disc)
        weak = weak or bool(rep.get("unsure_titles") and not rep.get("personal_hit") and not hit)
        known = bool(hit and hit.get("titles")) or bool(rep.get("labels"))
        # (a show's disc that doesn't say its season, yours too: its menus may)
        no_season = rep.get("kind") == "tv" and not known and not (rep.get("match") or {}).get("season")
        return weak or no_season or (mode == "unknown" and not known)

    def menus_witness(self, drive, args, rep, staked=False):
        """Nothing named the disc (a number for a label, no cover art), or only a guess for a disc
        of two films or more (Abbott and Costello's: the label names the pair, not the films): what
        its menus show, read (menus.menu_phrases: a kept stakeout's pictures, else a look in VLC),
        and the disc identified again with that as cover art. Rush Hour / Rush Hour 2's double
        feature: its menu's posters. The scan's answer as it was when the menus say nothing new
        (for a guess: unless they make it several films, or sure)."""
        from . import menus
        vlc = self.vlc() if "menus" in self.steps or staked else None     # (its look in VLC: the menus step)
        asked = self.menus_again == (rep or {}).get("content_hash") or "menus" in self.forced   # (several films)
        self.menus_again = None
        # (a Blu-ray's: its stakeout's pages only, drawn from its files, no VLC needed or looked through)
        blu = bool(rep) and rep.get("format") == "Blu-ray" and staked
        if not rep or not (blu or (vlc and rep.get("format") == "DVD")):
            return rep
        if blu:
            vlc = None
        unnamed = str(rep.get("status", "")).startswith("unidentified")
        several = not unnamed and self.more_films(rep)
        # (a stakeout just now: its pictures are there to read, for a guess too)
        guess = staked and not rep.get("personal_hit") and not (rep.get("discdb") or {}).get("hit") and \
            not di.is_probable(rep.get("candidates"))
        if not (unnamed or several or asked or guess):
            return rep
        self.step("menus")
        di.step("menus")
        phrases = menus.menu_phrases(drive, vlc, rep.get("content_hash"), log=di.logger.info,
                                     is_word=di.word_checker(getattr(args, "imdb_dir", None)))
        di.logger.info((i18n.log("the menus show: {phrases}", phrases=" / ".join(phrases)) if phrases else
                        i18n.log("the menus show: nothing to read")))
        if phrases:
            args.menu_phrases = phrases
            again = di.identify(drive, args)
            top = (again.get("candidates") or [None])[0]
            if unnamed or (top and top.get("kind") == "collection" and di.adopt_guess(again["candidates"])) or \
                    (not di.is_probable(rep.get("candidates")) and di.is_probable(again.get("candidates"))):
                if not str(again.get("status", "")).startswith("unidentified"):
                    di.logger.info(i18n.log("named by its menus: {guess}", guess=again.get("best_guess")))
                rep = again
            else:
                di.logger.info(i18n.log("the menus didn't name more films: the scan's answer stands"))
        if self.more_films(rep):
            rep["more_films"] = True
            di.logger.info(i18n.log("its titles are {films_apart} films' worth of video, one named: another film?", films_apart=rep["films_apart"]))
        return rep

    CREDITS_FORMATS = ("Blu-ray", "DVD")  # (a DVD's frames through your VLC: credits.DvdSource)

    def credits_wanted(self, rep):
        """Whether the scan reads the disc's own credits (Settings > Disc, "Use credits to help identify", on by
        default): a disc nothing has named for sure (not yours, not TheDiscDB's, no probable candidate) -- a
        film's or a show's -- or one film named whose titles hold another film's worth of video (more_films:
        In the Navy, and Hold That Ghost beside it). Not a disc of extras."""
        if "credits" not in self.steps or not rep or rep.get("from_sample") or not rep.get("path"):
            return False
        if rep.get("format") not in self.CREDITS_FORMATS or rep.get("extras_disc"):
            return False
        if rep.get("format") == "DVD" and not self.credits_vlc():
            return False
        if "credits" in self.forced:         # (asked for: whatever's named it)
            return True
        if rep.get("personal_hit") or (rep.get("discdb") or {}).get("hit"):
            return False
        if not di.is_probable(rep.get("candidates")):
            return True
        # (the film named for sure, another film's worth of video beside it: only while a title of it is unknown --
        # one the menus, the disc's files or you have named is classified already, as one you saved is)
        return (Scan.more_films(rep) or bool(rep.get("unsure_titles"))) and bool(Scan.credits_titles(rep))

    DIALOGUE_FILMS = 3        # films a title's dialogue is compared with, the likeliest first, each time it's asked

    @staticmethod
    def dialogue_key(args):
        return getattr(args, "subdl_key", None) or os.environ.get("SUBDL_API_KEY") or None

    def dialogue_wanted(self, args, rep):
        """Whether the scan compares what's said on the disc with subtitles (dialogue.py): with your SubDL key, online,
        a disc nothing has named for sure (as credits_wanted), or a show's whose episodes nothing has (episodes_due).
        Not a disc of extras."""
        if "dialogue" not in self.steps or not rep or rep.get("from_sample") or not rep.get("path") or \
                getattr(args, "offline", False) or not self.dialogue_key(args):
            return False
        if rep.get("format") not in self.CREDITS_FORMATS or rep.get("extras_disc") or self.known_disc(rep):
            return False
        if rep.get("format") == "DVD" and not self.vlc():
            return False
        return bool(rep.get("candidates")) and (not di.is_probable(rep["candidates"]) or bool(self.episodes_due(args, rep)))

    @staticmethod
    def episodes_due(args, rep):
        """A show's titles whose episodes are only guessed, by the disc's order, in that order: [] when its menus name
        every one, the season isn't known, or the names are wanted in DVD order (subtitles are numbered as aired)."""
        if rep.get("kind") != "tv" or not (rep.get("label_parsed") or {}).get("season") or \
                getattr(args, "episode_order", "aired") != "aired" or getattr(args, "dialogue_episodes", None):
            return []
        eps = sorted((t for t in rep.get("titles") or [] if t.get("role") == Role.EPISODE),
                     key=lambda t: t.get("episode_index") or 0)
        named = {tid for tid, lab in (rep.get("detected") or {}).items() if lab.get("episode") not in (None, "")}
        return [] if all(t["id"] in named for t in eps) else eps

    def dialogue_check(self, args, rep):
        """This run's dialogue.Check, made once: what's read and fetched kept for the next time it's asked."""
        from . import credits, dialogue
        if self.talk is None:
            reader = dialogue.DvdReader(rep["path"], self.vlc()) if rep.get("format") == "DVD" else \
                dialogue.BlurayReader(lambda t: credits.DiscSource(rep["path"], t["id"], disc=self.bd_disc(rep)))
            self.talk = dialogue.subdl_check(reader, self.dialogue_key(args),
                                             lambda line: di.logger.info(i18n.log("dialogue: {line}", line=line)),
                                             disc=self.disc_facts(rep))
        return self.talk

    @classmethod
    def disc_facts(cls, rep):
        """What's known of the disc that says which subtitle files to fetch first (subdl.score): its film's cut
        (disc_cut), running time and speed (its feature's, the longest: a film in parts is that part's;
        core.pal_speed) and format."""
        feats = [t for t in rep.get("titles") or [] if t.get("role") == Role.FEATURE]
        main = max(feats, key=lambda t: t.get("duration") or 0, default={})
        return {"cut": cls.disc_cut(rep), "seconds": main.get("duration") or None,
                "pal": di.pal_speed(main.get("video_info")), "format": rep.get("format")}

    @staticmethod
    def disc_cut(rep):
        """The cut of the film the disc is known to hold, as a name gives it ("Extended Edition"), or None: an edition
        the scan's names give its film (core.lone_cut's) or a film label of yours. Cut words only (core.cut_in): which
        subtitle files to fetch first (subdl.ranked)."""
        named = [e for e in map(naming.edition_of, rep.get("plex_names") or []) if e is not None]
        mine = [lab.get("title") for lab in (rep.get("labels") or {}).values() if lab.get("type") == Type.MAIN_MOVIE]
        return next(filter(None, map(di.cut_in, named + mine)), None)

    def dialogue(self, drive, args, rep):
        """What's said on the disc compared with the subtitles of what it's thought to be (dialogue_wanted): a film or
        show it matches is the disc's, identified again as the credits' answer is; then a show's titles told apart by
        episode. Never a reason for the scan to fail (a disc taken out still ends it)."""
        if not self.dialogue_wanted(args, rep):
            return rep
        from . import jobs, menus, subdl
        guesses = credits_guesses(rep)
        try:
            talk = self.dialogue_check(args, rep)
            asked = {iid for _tid, iid in talk.judged} | {iid for iid, _season in talk.packs}
            new = [g for g in guesses if g["imdb_id"] not in asked]
            if not new:                  # (the same films as last time: nothing more to compare)
                return rep
            self.step("dialogue")
            di.step("dialogue")
            check = self.gone_check(drive)
            try:
                return self.dialogue_show(drive, args, rep, talk, new, check) if rep.get("kind") == "tv" else \
                    self.dialogue_film(drive, args, rep, talk, new, check)
            finally:
                talk.close()                 # (the drive's one reader: free for the credits)
                self.events("progress", stage="dialogue", part="done", k=0, n=0)
        except (SystemExit, jobs.Cancelled, menus.Cancelled):
            raise
        except (menus.Lost, subdl.Refused, OSError, RuntimeError) as exc:     # (SubDL, the disc or VLC said no)
            di.logger.warning(i18n.log("the dialogue couldn't be compared ({error}): the scan goes on without it",
                                       error=exc))
        except Exception:
            di.logger.exception(i18n.log("comparing the dialogue failed: the scan goes on without it"))
        return rep

    def dialogue_film(self, drive, args, rep, talk, films, check):
        """The film's main title compared with each film it may be (films, DIALOGUE_FILMS of them)."""
        title = next(iter(self.credits_titles(rep)), None)
        if title is None:
            return rep
        self.events("progress", stage="dialogue", part="dialogue", k=1, n=1)
        film, same = talk.film(title, films[:self.DIALOGUE_FILMS], check)
        if film is None:
            args.dialogue_against = talk.ruled_out() or None
            # (the guess gone ahead with isn't it: what's left told, and what the credits go by)
            if (rep["candidates"][0].get("imdb_id")) in (args.dialogue_against or ()):
                return self.identified_again(drive, args, rep, None, None)
            return rep
        return self.dialogue_named(drive, args, rep, title, film, same)

    def dialogue_named(self, drive, args, rep, title, film, same):
        """The disc identified again as the film or show a title's dialogue is."""
        di.logger.info(i18n.log("the dialogue names {film} ({year}): {share:.0f}% of {title}'s words in its subtitles",
                                film=film["name"], year=film.get("year"), share=100 * same, title=title["id"]))
        answer = {"winner": dict(film, type=film.get("type") or "movie"), "window": [], "by": "dialogue", "grabs": 0,
                  "why": "what's said on the disc is in its subtitles (%.0f%%)" % (100 * same),
                  "part": self.talk.parts.get(title["id"]) if self.talk else None}   # (dialogue.part_of: film_part)
        self.said_films[title["id"]] = answer
        return self.identified_again(drive, args, rep, answer, {title["id"]: answer})

    def dialogue_show(self, drive, args, rep, talk, shows, check):
        """A show's titles told apart by episode, by the season's subtitles; the show itself, when it wasn't sure."""
        season, titles = (rep.get("label_parsed") or {}).get("season"), self.episodes_due(args, rep)
        told = lambda k, n: self.events("progress", stage="dialogue", part="dialogue", k=k, n=n)
        sure = di.is_probable(rep.get("candidates"))
        for show in shows[:1 if sure else self.DIALOGUE_FILMS] if titles else []:
            picks = talk.episodes(show, season, titles, check, told)
            if not picks:
                continue
            args.dialogue_episodes = {"show": show["imdb_id"], "season": season,
                                      "picks": {tid: numbers for tid, (numbers, _same) in picks.items()},
                                      "parts": {tid: talk.parts[tid] for tid in picks if tid in talk.parts}}
            title = next(t for t in titles if t["id"] in picks)
            if not sure:
                return self.dialogue_named(drive, args, rep, title, show, picks[title["id"]][1])
            return self.identified_again(drive, args, rep, None, None)
        return rep

    def credits_vlc(self):
        """VLC's folder, for a DVD's frames (its decryption, the film's sectors scrambled), or None."""
        return self.vlc()

    @staticmethod
    def credits_titles(rep):
        """The titles whose credits are read, in disc order, copies left out. A show's disc: its first episode
        (the show's the same on every one). A film's: each title whose type is MainMovie (title_word: yours,
        TheDiscDB's, the menus', else the scan's reading -- the film, or another cut of it); and, the disc holding
        another film's worth of video (more_films), each feature-length title of its own video (core.apart_titles)
        nothing has named (yours, TheDiscDB's, the menus': classified already); and the film named for sure, only
        those still unknown, but the one it fits when that's the only one (In the Navy and Hold That Ghost, 86
        minutes each: both read; The Matrix's 42-minute extra set, unnamed: read; had its menus named it, nothing)."""
        mine, items, detected = rep.get("labels") or {}, discdb_items((rep.get("discdb") or {}).get("hit")),             rep.get("detected") or {}
        titles = [t for t in rep.get("titles") or [] if t.get("role") not in (Role.DUPLICATE, Role.DECOY, Role.SEGMENT)]
        word = lambda t: title_word(t, mine, items, detected, {})
        typed = lambda t: word(t)[0].get("type")
        unknown = lambda t: word(t)[1] == "scan"    # (only the scan's own reading of it)
        if rep.get("kind") == "tv":
            return [t for t in titles if typed(t) == Type.EPISODE][:1]
        out, more = [t for t in titles if typed(t) == Type.MAIN_MOVIE], []
        if Scan.more_films(rep):
            ids = {t["id"] for t in out}
            apart = set(rep.get("apart_ids") or [t["id"] for t in di.apart_titles(titles)])   # (the report's own
            more = [t for t in titles if t["id"] in apart and t["id"] not in ids and unknown(t)]  # titles: no segments)
            out += more
            cands = rep.get("candidates") or []
            if di.is_probable(cands):
                top = cands[0] if cands[0].get("runtime") else None
                fit = [t for t in out if top and abs(top["runtime"] - t["duration"] / 60) <= di.SEVERAL_FILMS_FIT]
                if len(fit) == 1:              # (several as long as it: which is its, unknown -- all read)
                    out = [t for t in out if t is not fit[0]]
                out = [t for t in out if unknown(t)]
        # (a copy and its original one title: Wallace & Gromit's program makes Title 7 the original of Title 6, the
        # one paired -- the original read, a copy never)
        ids = with_copies(rep.get("titles"), rep.get("unsure_titles") or {})
        # (unsure whatever the menus called it -- their words told no film apart -- yours or TheDiscDB's word
        # settling it; and only those: never a title settled already in their place, Kung Fu Panda's Title 55 once
        # read for its two shorts the menus called ads)
        unsure = [t for t in titles if t["id"] in ids and word(t)[1] not in ("yours", "discdb")]
        if ids and di.is_probable(rep.get("candidates")):
            # (the disc's films known, not which title is which: those titles read, and only those -- Wallace &
            # Gromit's Title 3 and Title 6, The Wrong Trousers and A Close Shave each as long)
            keep = out if Scan.more_films(rep) else []
            out = keep + [t for t in unsure if t not in keep]
        order = {t["id"]: k for k, t in enumerate(rep.get("titles") or [])}
        # (the film's titles first, the others it may be after: the main answer sooner -- Legend's 51-minute
        #  documentary, three minutes of its own, read last)
        return sorted(out, key=lambda t: (t in more, order.get(t["id"], 0)))

    def credits(self, drive, args, rep):
        """The film's own credits read off the disc (credits.Scan: its MPA card, its end credits, its opening),
        when nothing else has named it for sure (credits_wanted), and the disc identified again with what they
        say (core.credits_seen): a winner first, or its close films raised and listed. What the menus said is
        kept. Off the Tk thread; never a reason for the scan to fail (a disc taken out still ends it)."""
        if not self.credits_wanted(rep):
            return rep
        titles = self.credits_titles(rep)
        if not titles and "credits" in self.forced:     # (asked for, nothing unknown: the film's own, as ever)
            titles = self.credits_titles(dict(rep, films_apart=0))
        if not titles:
            return rep
        if not di.imdb_credits_info(args.imdb_dir):
            di.logger.info(i18n.log("the film's credits weren't read: IMDb's credits aren't downloaded yet"))
            return rep
        want = "episode" if rep.get("kind") == "tv" else "film"     # (what each title's thought to be)
        guesses = credits_guesses(rep)
        words = [re.sub(r"[_.]+", " ", rep.get("label") or "")] + list(getattr(args, "menu_phrases", None) or []) + \
            [x.get("name") or "" for v in (rep.get("menu_found") or {}).values() if isinstance(v, list)
             for x in v if isinstance(x, dict)]                # (the disc's own words: its label's, its menus')
        from . import credits
        # (why it's read, the user's: a disc named for sure has its credits read only for a title nothing's named)
        listed = ", ".join(t["id"] for t in titles)
        unsure = rep.get("unsure_titles") or {}
        joined = with_copies(rep.get("titles"), unsure)       # (Title 7 read for Title 6, its very video)
        if "credits" in self.forced:
            di.logger.info(i18n.log("the credits asked for: {titles} read", titles=listed))
        elif di.is_probable(rep.get("candidates")) and unsure and all(t["id"] in joined for t in titles):
            films = sorted({n for alts in unsure.values() for n in alts} |
                           {it["name"] for it in (rep["candidates"][0].get("items") or []) if it["title_id"] in unsure})
            di.logger.info(i18n.log("{titles} could each be {films} (as long as each): their credits read to tell which",
                                    titles=listed, films=" or ".join(films)))
        elif di.is_probable(rep.get("candidates")) and rep.get("kind") != "tv":
            di.logger.info(i18n.log_n("an unknown title as long as a film found: {titles}; its credits read (another film?)",
                                      "unknown titles as long as a film found: {titles}; their credits read (another film?)",
                                      len(titles), titles=listed))
        else:
            di.logger.info(i18n.log("nothing named the disc for sure: the credits of {titles} read", titles=listed))
        self.step("credits")
        di.step("footage")
        t0 = time.time()
        say = lambda line: di.logger.info(i18n.log("credits: {line}", line=line))
        answers = []

        def trouble(title, src):
            """A title's reads the disc refused or gave slowly: on the report's unreadable (each file once a
            title), for the warning by it."""
            had = rep.setdefault("unreadable", [])
            for t in getattr(src, "trouble", None) or []:
                if not any(u.get("file") == t["file"] and title["id"] in (u.get("titles") or []) for u in had):
                    had.append({"file": t["file"], "what": "video", "error": t["error"], "titles": [title["id"]]})
        try:
            ix = credits.Index(args.imdb_dir)
            try:
                casts = credits.Casts(args.tmdb_key if not args.offline else None,
                                      os.path.join(args.imdb_dir, credits.CASTS_FILE))
                certs, disc = credits.mpa_load(args.imdb_dir), None
                if rep.get("format") != "DVD":        # (unlocked once a scan: the menus' step may have already)
                    disc = self.bd_disc(rep, say)
                for k, title in enumerate(titles, 1):
                    # (its parts and the opening's time left, for the status line: k of the titles read)
                    told = lambda part, seconds_left=None, k=k: self.events(
                        "progress", stage="credits", part=part, k=k, n=len(titles),
                        seconds_left=None if seconds_left is None else round(seconds_left))
                    if rep.get("format") == "DVD":     # (VLC plays it: its own decryption)
                        src = credits.DvdSource(rep["path"], title["id"], self.credits_vlc(),
                                                aspect=(title.get("video_info") or {}).get("aspect"),
                                                check=self.credits_check(drive, title))
                    else:
                        src = credits.DiscSource(rep["path"], title["id"], disc=disc,
                                                 check=self.credits_check(drive, title))
                    say(i18n.log("{title}:", title=title["id"]))
                    try:
                        reader = credits.Scan(ix, certs, casts, log=say, progress=told)
                        answers.append(reader.scan(src, want=want, candidates=guesses, words=words,
                                                   mastered=rep.get("mastered")))
                    except credits.Unreadable as exc:
                        # (the drive stuck on a damaged stretch: this title's reading stops, the scan goes on, and
                        # the title's marked -- its own video, what a rip reads)
                        di.logger.warning(i18n.log("the disc wouldn't read {title}'s video well enough for its credits "
                                                   "({error}): left", title=title["id"], error=exc))
                        answers.append({"winner": None, "window": [], "grabs": src.grabs, "unreadable": True})
                    finally:
                        src.close()
                        trouble(title, src)
            finally:
                ix.close()
                self.events("progress", stage="credits", part="done", k=len(titles), n=len(titles))
        except SystemExit:
            raise
        except (OSError, RuntimeError) as exc:         # (the disc, VLC or the decryption library said no: not a bug)
            di.logger.warning(i18n.log("reading the film's credits failed ({error}): the scan goes on without them",
                                       error=exc))
            if not answers:
                return rep
        except Exception:
            di.logger.exception(i18n.log("reading the film's credits failed: the scan goes on without them"))
            if not answers:
                return rep
        read = {}                            # (what of each title's credits was seen: none, likely an extra)
        for title, a in zip(titles, answers):
            seen = a.get("seen") or {}
            read[title["id"]] = seen
            if seen and not seen.get("any"):
                di.logger.info(i18n.log("{title} shows no credits at all (no rating card, no end crawl, no names): "
                                        "most likely an extra, not the film", title=title["id"]))
        rep["credits_read"] = read
        # (with a film its dialogue told on another title: a double feature's, one told each way)
        heard = {tid: a for tid, a in self.said_films.items() if tid not in {t["id"] for t in titles}}
        answer = credits_together(list(heard.values()) + answers)
        win, close = answer.get("winner"), answer.get("window") or []
        grabs = sum(a.get("grabs") or 0 for a in answers)     # (every title read, not just the one that named it)
        # (read only to tell which of the disc's known films each title is: each title's own answer, its words that
        # title's alone -- never the disc's, nor a film the disc is as a whole)
        each = bool(rep.get("unsure_titles")) and di.is_probable(rep.get("candidates")) and             all(t["id"] in with_copies(rep.get("titles"), rep["unsure_titles"]) for t in titles)
        # (several titles read, each naming a film of its own -- a double feature's: said a title at a time, not as
        # "no one film" -- Little Drummer Boy & Cricket on the Hearth, each special by its own opening)
        own = [(a.get("winner") or {}).get("imdb_id") for a in answers]
        several = len(answers) > 1 and all(own) and len(set(own)) == len(own)
        if each or several:
            for title, a in zip(titles, answers):
                named = (a.get("winner") or {}).get("name") or ((a.get("window") or [{}])[0] or {}).get("name")
                di.logger.info(i18n.log("{title}'s credits name {film}", title=title["id"], film=named or i18n.log("nothing")))
            di.logger.info(i18n.log("the credits read: {grabs} frames in {seconds:.0f} s", grabs=grabs,
                                    seconds=time.time() - t0))
        elif win:
            di.logger.info(i18n.log("the credits name {film} ({year}), by {how}: {grabs} frames in {seconds:.0f} s",
                                    film=win["name"], year=win.get("year"), how=answer.get("by"),
                                    grabs=grabs, seconds=time.time() - t0))
        elif close:
            di.logger.info(i18n.log("the credits name no one film; close: {films} ({grabs} frames in {seconds:.0f} s)",
                                    films=", ".join("%s (%s)" % (f["name"], f.get("year")) for f in close[:5]),
                                    grabs=grabs, seconds=time.time() - t0))
        else:
            di.logger.info(i18n.log("the credits named nothing ({grabs} frames in {seconds:.0f} s)",
                                    grabs=grabs, seconds=time.time() - t0))
        phrases = [ph for a in answers for ph in a.get("phrases") or []]
        if phrases:                          # (the opening's title, searched as a menu's words are)
            di.logger.info(i18n.log("the opening's title reads: {phrases}", phrases=" / ".join(phrases)))
        # (a title counted as maybe one of its films showing no credits at all: most likely an extra -- its films
        # counted again without it, whatever else the credits said)
        blank = {tid for tid, seen in read.items() if seen and not seen.get("any")} & set(rep.get("apart_ids") or [])
        if not (win or close or phrases or blank):
            return rep
        return self.identified_again(drive, args, rep, answer,       # (each title's own: several films)
                                     dict(heard, **{t["id"]: a for t, a in zip(titles, answers)}), [] if each else phrases)

    def identified_again(self, drive, args, rep, answer, per_title, phrases=()):
        """The disc identified again with what its own video says it is: answer, as credits.Scan gives it (the
        credits', or the dialogue's), each title's (per_title), and words to search by (phrases). What the menus said
        is kept, their titles named for the film as it is now."""
        args.credits_answer = answer
        args.credits_per_title = per_title
        shown = list(getattr(args, "menu_phrases", None) or [])
        args.menu_phrases = shown + [ph for ph in phrases if ph not in shown]
        args.menu_named = menu_named(rep)
        try:
            again = di.identify(drive, args)
        finally:
            args.credits_answer, args.credits_per_title, args.menu_phrases = None, None, shown or None
            args.menu_named = None
        cuts = again.get("credits_cuts")
        if cuts:
            di.logger.info(i18n.log("the credits name {film} on {titles}: its cuts", film=cuts["name"],
                                    titles=", ".join(cuts["titles"])))
        for k in ("menu_raw", "menu_found", "staked_out", "detected", "bd_project", "menu_pictures", "more_films",
                  "credits_read", "unreadable"):
            if k in rep and k not in again:
                again[k] = rep[k]
        if again.get("more_films") and not self.more_films(again):      # (the other film named now: a
            again.pop("more_films")                                        #  collection, no film left to add)
        if again.get("menu_raw"):           # (the menus' titles named for the film as it is now)
            again["menu_found"] = self.name_titles(again["menu_raw"], again)
        return again

    @staticmethod
    def more_films(rep):
        """A disc named as one film (not yours, not TheDiscDB's) whose feature-length titles are
        two films' worth of video or more: not cuts of it (they'd share their video), another film
        too (Abbott and Costello's In the Navy and Hold That Ghost, 85.5 and 85.9 minutes). Never a
        show's disc: its long titles are episodes (Merlin's two parts), counted apart before the scan
        found it a show."""
        cands = rep.get("candidates") or []
        return rep.get("kind") != "tv" and rep.get("films_apart", 0) >= 2 and not rep.get("personal_hit") and \
            not (rep.get("discdb") or {}).get("hit") and not (cands and cands[0].get("kind") == "collection")

    def stakeout(self, rep, vlc):
        """The stakeout itself (off the Tk thread): VLC plays the disc's menus, their buttons are
        pressed and read. What it finds as read, the film not known yet (menus.crawl's result:
        its pages and pictures, and what plays what); name_titles names the titles for a film."""
        from . import menus
        t0 = time.time()
        di.logger.info(i18n.log("menus: setting up the stakeout on {path}", path=rep["path"]))
        # (called off: Cancelled at the crawl's next step, on its own thread, whichever crawl it is; and so is
        # one whose disc was taken out, the drive asked every DISC_CHECK at those steps: a player waiting on a
        # disc that's gone took minutes to give up, WAIT_PLAYING)
        worker = threading.get_ident()
        asked = [time.time()]

        def check():
            if threading.get_ident() != worker:
                return
            stop = self.stop
            if stop is not None and stop.is_set():
                raise menus.Cancelled()
            if time.time() - asked[0] >= self.DISC_CHECK:
                asked[0] = time.time()
                if self.disc_gone(rep["path"]):
                    raise menus.Cancelled()

        def log(line):
            di.logger.info(i18n.log("menus: {line}", line=line.strip()))
            check()
        def progress(stage, k=0, n=0):
            check()
            self.progress(stage, k, n)
        root = rep["path"]
        if rep.get("format") == "Blu-ray":        # (its menus read from its own files, nothing played)
            from . import bdmenus
            raw = self.menu_files(rep)           # (unless its own files say)
            if raw is not None:
                return raw
            style = bdmenus.menu_style(root)
            if not bdmenus.crawlable(style):
                log(i18n.log("menu style not yet supported ({style})", style=bdmenus.style_line(style)))
                raise menus.Unsupported(bdmenus.style_line(style))
            if menus.rapid_missing():
                raise menus.NoReader("RapidOCR can't run here: pip install rapidocr onnxruntime, with a connection "
                                     "for its model the first time")
            # (HDMV menus read from the disc's own files by the hdmv-menus library: every menu, every button and
            # what it plays, nothing played. The one way: VLC's crawl of a Blu-ray's pop-up is gone, the user's,
            # 2026-11-17 -- Chuck's discs, its last, read better this way)
            from . import bdhdmv
            if not bdhdmv.available():
                raise menus.Unsupported("hdmv-menus isn't installed")
            try:
                got = bdhdmv.read(root, rep.get("titles") or [], menus.menu_dir(rep["content_hash"]), log, progress=progress,
                                  opener=lambda: self.bd_disc(rep, log),
                                  tv=rep.get("kind") == "tv",
                                  # (a quick crawl, each title's best button; every one, if Settings ask)
                                  scope="language" if getattr(self.options, "every_title", False) else "titles",
                                  is_word=self.crawl_words(rep, self.args()), anchored=anchored_titles(rep))
            except (menus.Cancelled, menus.Unsupported):
                raise                    # (called off; a Java menu after all)
            except Exception as exc:
                if self.disc_gone(root):         # (it failed for its disc taken out)
                    raise menus.Cancelled()
                if isinstance(exc, (OSError, RuntimeError)):    # (the disc or its decryption said no: not a bug)
                    di.logger.warning(i18n.log("reading the HDMV menus failed: {error}", error=exc))
                else:
                    di.logger.exception(i18n.log("reading the HDMV menus failed"))
                raise menus.Lost("reading the HDMV menus failed")
            if got is None:
                raise menus.Lost("no menu reached from the first play")
            return got
        progress("setup")                # (its menu data read, or the copy kept)
        structure = menu_data(root, rep["content_hash"], vlc, log, t0)
        out = menus.menu_dir(rep["content_hash"])
        log(i18n.log("reading the menus of {root} with VLC {vlc}", root=root, vlc=vlc))
        args = self.args()
        # (the IMDb index as a dictionary: which of Windows OCR's two readings has real words)
        result = menus.crawl(root, vlc, structure, out, log=log, is_word=self.crawl_words(rep, args),
                             tv=rep.get("kind") == "tv", every_title=bool(getattr(self.options, "every_title", False)),
                             progress=progress, anchored=anchored_titles(rep, number=True))
        result["suspects"] = sum(1 for p in result["pages"] for b in p["buttons"] if "chain" in b)
        return result

    def name_titles(self, raw, rep):
        """What a stakeout found (stakeout), its titles named for the disc's film as the scan has
        it (rep's match): misreadings put right by the film's people, junk made of the backdrop
        dropped, other films' trailers taken for ads. Off the Tk thread (IMDb, the film's credits).
        Run again, no drive needed, when the film changes."""
        from . import menus
        args = self.args()
        log = lambda line: di.logger.info(i18n.log("menus: {line}", line=line.strip()))
        titles, is_word, names = self.menu_dictionary(rep, args, log)
        if rep.get("kind") == "tv" or (raw.get("tv") or {}).get("exact"):
            return self.name_episodes(raw, rep, args, log, is_word, names, titles)
        found = raw["found"]
        match = rep.get("match") or {}
        # (and by the words read well elsewhere in the menus: "Iagic" by "Magic")
        ad_fix = self.ad_fix(rep, titles)
        found = menus.correct_names(found, names, is_word, ad_fix,
                                    seen=menus.disc_words(raw, is_word, names), film=naming_film(rep))
        found = menus.plain_names(found, is_word)
        # (a Play All is never the feature, the user's: the menus' main button playing a title the scan knows plays
        # others -- Wallace & Gromit's Play All of its shorts -- is its Play All)
        f = found.get("feature")
        role = {t["id"]: t.get("role") for t in rep.get("titles") or []}
        if f is not None and role.get(menu_title_id(f)) == Role.PLAY_ALL:
            found = dict(found, feature=None, feature_name=None,
                         play_alls=list(dict.fromkeys(list(found.get("play_alls") or []) + [f])))
        # the well-known films trailers are named for (Spider-Man's xXx, Mr. Deeds...): for the namer to judge
        # other films' trailers by (menus.name_extras, when labelled: detected_for)
        if titles is not None:
            found = menus.known_films(found, lambda n: di.known_film(titles, n), naming_film(rep), ad_fix)
        for line in menus.found_text(found).splitlines():
            log(line)
        return dict(found, suspects=raw.get("suspects", 0))

    @staticmethod
    def ad_fix(rep, titles):
        """How an ad's reading is put right as the film or show it's for, any disc's (core.title_fix: a reading and
        its other readings), or None without the IMDb index: up to a year past the disc's mastering, else its
        film's or show's year."""
        if titles is None:
            return None
        match = rep.get("match") or {}
        year = int(rep["mastered"][:4]) if str(rep.get("mastered") or "")[:4].isdigit() else match.get("year")
        return lambda t, also=(): di.title_fix(titles, t, year, also)

    @staticmethod
    def menu_dictionary(rep, args, log):
        """What a stakeout's readings are put right by, a film's or a show's: (the IMDb index, its words
        (is_word: the titles' words and the people's), the people in the disc's credits [names])."""
        try:                             # names OCR made up out of the backdrop: plain names
            titles = di.imdb_open(args.imdb_dir, allow_download=False, log=lambda m: None)
            is_word = di.title_words(titles)
        except Exception:
            titles = is_word = None
        names, people = Scan.film_people(rep, args)
        if is_word and people:
            log(i18n.log("the show's credits: {count} words of names", count=len(people)) if rep.get("kind") == "tv" else i18n.log("the film's credits: {count} words of names", count=len(people)))
            # (the spelling asked of the titles alone: core.title_words' spelt)
            is_word = (lambda known: lambda w, spelt=False: known(w, spelt=True) if spelt else
                       w.lower() in people or known(w))(is_word)
        return titles, is_word, names

    @staticmethod
    def film_people(rep, args):
        """The film's or show's people (its characters, cast and crew: extras are named after them, "Hogarth
        Hughes"): names no title has, words too; and names to put misreadings right by. ([names], {their words}),
        none for a disc not known yet."""
        match = rep.get("match") or {}
        if not match.get("imdb_id"):
            return [], set()
        lib = di.library_open(args.db)
        try:
            credits = di.film_credits(lib, match.get("imdb_id"), args.tmdb_key, args.imdb_dir,
                                      online=not args.offline)
        finally:
            lib.close()
        names = [x for r in credits for x in r[:2] if x]
        return names, {w for n in names for w in re.findall(r"[^\W\d_]{2,}", n.lower())}

    @staticmethod
    def crawl_words(rep, args):
        """The stakeout's dictionary (is_word, for any thread: di.word_checker), the film's or show's people's words
        with the titles' when the disc's known already -- "Nathaniel", Enchanted's, a word as the namer has it, not
        a misreading to read again (the user's). None without the IMDb index."""
        is_word = di.word_checker(args.imdb_dir)
        if is_word is None:
            return None
        try:
            people = Scan.film_people(rep, args)[1]
        except Exception:                # (the credits not to be had: the titles' words alone)
            di.logger.exception(i18n.log("the film's credits couldn't be read"))
            people = set()
        if not people:
            return is_word
        di.logger.info(i18n.log("the film's credits: {count} words of names", count=len(people)))
        return lambda w: w.lower() in people or is_word(w)

    def name_episodes(self, raw, rep, args, log, is_word=None, names=(), titles=None):
        """A TV disc's stakeout: the menus' words read against the show's episode list; the rest, its
        bonus features, put right as a film's extras are (menus.fix_tv_readings: by the show's people,
        the button's other readings, the disc's words; is_word, names, titles: menu_dictionary's), their
        trailers' well-known films looked up as a film's are (menus.known_films). Off the Tk thread (TVmaze)."""
        from . import menus
        tv = raw.get("tv") or menus.tv_titles(raw)
        # (in the order a Play All has them, where the disc has one)
        tv = dict(tv, readings=di.menu_play_order(tv["readings"], tv.get("play_order")))
        match = rep.get("match") or {}
        orders = di.show_episodes(match.get("imdb_id"), getattr(args, "tvmaze_dir", None),
                                  online=not args.offline, imdb_dir=args.imdb_dir)
        order = getattr(args, "episode_order", "aired")
        # (the disc's own files give each its number: the names only need fetching)
        got = di.numbered_episodes(tv["readings"], orders, tv.get("season") or match.get("season"), order) \
            if orders and tv.get("exact") else None
        got = got or (di.menu_episodes(tv["readings"], orders, match.get("season"), order) if orders else None)
        tv = menus.fix_tv_readings(tv, set((got or {}).get("picks") or {}), names, is_word, raw.get("also"),
                                   menus.disc_words(raw, is_word, names), raw.get("sure"), film=naming_film(rep))
        # (the titles the scan already has as episodes: what's too short for one, when the menus name none)
        found = menus.tv_found(tv, (got or {}).get("picks"),
                               [t.get("duration") for t in rep.get("titles") or [] if t.get("role") == Role.EPISODE])
        # (its ads' films, and its trailers' for other films, put right as a film's disc's are)
        ad_fix = self.ad_fix(rep, titles)
        found = menus.fix_promos(found, ad_fix)
        if titles is not None:
            found = menus.known_films(found, lambda n: di.known_film(titles, n), naming_film(rep), ad_fix)
        for line in menus.found_tv_text(found).splitlines():
            log(line)
        settles = self.tv_settles(rep, tv["readings"], got, args, tv.get("disc"))
        if settles:
            found["settles"] = settles
            log(i18n.log("the menus say: {settles}", settles=settles))
        return dict(found, suspects=raw.get("suspects", 0),
                    pictures=menus.tv_pictures(tv, menus.menu_dir(rep["content_hash"]),
                                               (raw.get("found") or {}).get("pictures"), pages=raw.get("pages")))

    @staticmethod
    def tv_settles(rep, readings, got, args, disc=None):
        """What the menus' episodes change in the scan's answer, or None: {"season": n}, your answer
        naming the show but no season; {"answer": a truth}, nothing confirmed (a show they name
        better than the scan's guess, or a season the guess hasn't or has wrong). Yours and
        TheDiscDB's show stands, whatever the menus read. disc: the number its menu's files give it.
        Never saved: it's asked for again each scan."""
        match = rep.get("match") or {}
        named = sum(1 for p in (got or {"picks": {}})["picks"].values() if p["by"] in ("name", "disc"))
        if rep.get("personal_hit") or (rep.get("discdb") or {}).get("hit"):
            return {"season": got["season"]} if got and not match.get("season") else None
        if got and named and match.get("imdb_id"):             # the scan's show it is
            if got["season"] == match.get("season") and (not disc or disc == match.get("disc")):
                return None
            return {"answer": di.truth_for(match, got["season"], disc or match.get("disc"))}
        try:
            con = di.imdb_open(args.imdb_dir, allow_download=False, log=lambda m: None)
            show = di.shows_by_episodes(con, readings)
        except Exception:
            di.logger.exception(i18n.log("searching IMDb's episodes for the menus' names failed"))
            return None
        if show and show["imdb_id"] != match.get("imdb_id"):
            return {"answer": di.truth_for(show, show["season"], disc)}
        if show and show["season"] != match.get("season"):
            return {"answer": di.truth_for(match, show["season"], disc or match.get("disc"))}
        return None

    def settle_by_menus(self, drive, args, rep, raw):
        """The disc identified again with what its menus' episodes settled, and its titles named for
        that. Off the Tk thread."""
        settles = (rep.get("menu_found") or {}).get("settles")
        if not settles:
            return rep
        di.step("menus")
        args.menu_answer, args.menu_season = settles.get("answer"), settles.get("season")
        again = di.identify(drive, args)
        args.menu_answer = args.menu_season = None
        again["menu_raw"] = raw
        again["menu_found"] = self.name_titles(raw, again)
        again["menu_found"].pop("settles", None)                # (once: it's been heard)
        return again
