"""The rip plan: which of a disc's titles MakeMKV rips, and where each one goes, named as Plex has them (its
films, shows, editions and extras folders). Plain data in, plain data out: no window in it, the same plan for the
app, the command line and any front end (the user's, 2026-11-29).
"""
import os
import re

from . import core as di
from .kinds import Role, Type, pip_of
from .scan import menu_title_id

RIP_ROLES = (Role.FEATURE, Role.EPISODE)


EXTRA_FOLDERS = {Type.FEATURETTE: "Featurettes", Type.DELETED_SCENE: "Deleted Scenes", Type.TRAILER: "Trailers",
                 Type.INTERVIEW: "Interviews", "BehindTheScenes": "Behind The Scenes", Type.SHORT: "Shorts",
                 Type.SCENE: "Scenes"}


# Plex's ending for an extra saved beside its episode ("-other" for the rest)
EXTRA_SUFFIXES = {Type.FEATURETTE: "featurette", Type.DELETED_SCENE: "deleted", Type.TRAILER: "trailer", Type.INTERVIEW: "interview",
                  "BehindTheScenes": "behindthescenes", Type.SHORT: "short", Type.SCENE: "scene"}


def clean(s):
    return re.sub(r'[<>"/\\|?*]', "", re.sub(r"\s*:\s*", " - ", s or "")).strip()


def described(name, description):
    """An extra's file name with the words its menu prints under it, in brackets, as Plex shows it ("Sc. 22 (Big
    Mike talks to Herd)": the user's, 2026-11-17, tried in Plex): no full stop at its end; none, the name alone."""
    said = clean(description).rstrip(" .")
    return "%s (%s)" % (name, said) if name and said else name


def episode_dest(base, show, season, episode, title):
    """Where a rip saves an episode, or several in one title: Plex's "s01e01-e02". (Two names joined
    with a slash, as a menu has them, would make a folder of the first.)"""
    code = di._ep_code(int(season), di.episode_numbers(episode)).lower()
    return "%s/Season %02d/%s - %s - %s.mkv" % (base, int(season), show, code,
                                                clean(re.sub(r"\s*/\s*", " & ", title or "")))


def collection_extras(rep, cand):
    """Whose film each extra of a disc of several films is, {title id: imdb id}: your answer's,
    and this session's Detect titles' (the film's menu it's on)."""
    by_title = {it["title_id"]: it["imdb_id"] for it in cand.get("items") or []}
    found = {menu_title_id(e["title"]): by_title[menu_title_id(e["film"])]
             for e in (rep.get("menu_found") or {}).get("extras") or []
             if e.get("film") and menu_title_id(e["film"]) in by_title}
    return dict(found, **(cand.get("extras") or {}))


def all_labels(rep):
    """Your labels, over what Detect titles read from the disc's menus (kept for this scan only)."""
    return dict(rep.get("detected") or {}, **(rep.get("labels") or {}))


def linked_episode(item):
    """The episode numbers a label ties an extra to, or None."""
    if item.get("type") in (Type.EPISODE, Type.MAIN_MOVIE) or not str(item.get("season")).isdigit():
        return None
    return di.episode_numbers(item.get("episode")) or None


def extra_dest(item, name, episodes, base, season):
    """Where a rip saves an extra, at the level Plex shows it: beside the episode it's tied to; else
    in its type's folder under the disc's season (season: None or 0, a disc of no one season), else
    under the show. One tied to an episode with no file known keeps its code, under that season."""
    numbers = linked_episode(item)
    if numbers:
        home = episodes.get((int(item["season"]), numbers[0]))
        if home:
            return linked_dest(home, name, item.get("type"))
        name = "%s - %s" % (di._ep_code(int(item["season"]), numbers).lower(), name)
        season = int(item["season"])
    level = "%s/Season %02d" % (base, season) if season else base
    return "%s/%s/%s.mkv" % (level, EXTRA_FOLDERS.get(item.get("type"), "Other"), name)


def episode_files(mine, known, names, base, show):
    """Where a rip saves each episode this disc knows of, ripped this time or not: {(season, number):
    its path}. Your labels and the menus' first, then TheDiscDB's, then the scan's guess."""
    out = {}

    def add(season, numbers, dest):
        for n in numbers:
            out.setdefault((season, n), dest)
    for item in list(mine.values()) + list(known.values()):
        numbers = di.episode_numbers(item.get("episode"))
        if item.get("type") == Type.EPISODE and numbers and str(item.get("season")).isdigit():
            add(int(item["season"]), numbers, episode_dest(base, show, item["season"], item["episode"], item.get("title")))
    for dest in names.values():
        code = re.search(r"\bs(\d+)e(\d+)((?:-e\d+)*)", dest, re.I)
        if code:
            add(int(code.group(1)), [int(code.group(2))] + [int(x) for x in re.findall(r"\d+", code.group(3))], dest)
    return out


def linked_dest(episode_file, name, kind):
    """An extra Plex shows under its episode: beside it, the episode's whole file name, the extra's
    own, then Plex's ending for its type. Plex doesn't take a dash in the extra's name, so none's
    kept ("Sc. 8-10 - Chuck with Jill": "Sc. 8 to 10 Chuck with Jill"), nor the episode's name
    again ("Pilot Deleted Scene": "Deleted Scene"), the file's saying that already."""
    def plain(text):
        text = re.sub(r"(?<=\d)\s*[-\u2013\u2014]\s*(?=\d)", " to ", text)
        return re.sub(r"\s+", " ", re.sub(r"[-\u2013\u2014]", " ", text)).strip()
    stem = episode_file[:-len(".mkv")]
    words = plain(name)
    episode = re.search(r"\bs\d+e\d+(?:-e\d+)* - (.+)$", stem, re.I)
    opening = plain(episode.group(1)) + " " if episode else None
    if opening and words.lower().startswith(opening.lower()) and words[len(opening):].strip():
        words = words[len(opening):].strip()
    return "%s - %s-%s.mkv" % (stem, words, EXTRA_SUFFIXES.get(kind, "other"))


def plan_rip(rep, mk_titles, include_extras, selected=None, original=False):
    """Which MakeMKV titles to rip and what to call them (Plex layout). Of the film's copies in
    other pictures, the best by default (higher resolution, then HDR, then widescreen: a
    fullscreen copy is left out); the others are yours to tick. One language by default (core.rip_language:
    this computer's, or with original the film's own): the film's version in it ticked (the rest there to tick).
    The rips as MakeMKV makes them, every audio track and subtitle in them: which plays is the player's choice.
    A copy MakeMKV lists in place of the title it copies is ripped as that title (stand_ins); the longest title
    stands in for the film only when the scan has nothing to rip."""
    ours = [{"title_id": t["id"], "role": t["role"], "duration": t["duration"],
             "clips": t.get("clip_list"), "episode_index": t.get("episode_index"), "edition": t.get("edition"),
             "note": t.get("note"),
             "interactive": t.get("interactive"), "special_name": t.get("special_name"),
             "video_info": t.get("video_info"), "spoken": t.get("spoken"), "audio": t.get("audio")}
            for t in rep.get("titles") or []]
    lang = di.rip_language(rep, original)
    pairs = stand_ins(di.map_makemkv(mk_titles, ours, rep["format"]), ours, selected or ())
    names = {}
    for n in rep.get("plex_names") or []:
        src, _x, name = n.partition(" -> ")
        names[src.strip()] = name.strip()
    # TheDiscDB knows exactly what each title is: real extra names, exact episodes.
    hit = (rep.get("discdb") or {}).get("hit") or {}
    known = {str(t.get("source") or "").lower(): t.get("item") or {} for t in hit.get("titles") or []}
    cand = (rep.get("candidates") or [None])[0] if di.adopt_guess(rep.get("candidates")) else None
    if cand and cand.get("kind") == "collection" and cand.get("items"):
        first = cand["items"][0]        # extras of a short-film disc go with the first film
        base = "%s (%s) {imdb-%s}" % (clean(first["name"]), first.get("year") or "", first["imdb_id"])
        show = "%s (%s)" % (clean(first["name"]), first.get("year") or "")
    elif cand and cand.get("imdb_id"):
        base = "%s (%s) {imdb-%s}" % (clean(cand["name"]), cand.get("year") or "", cand["imdb_id"])
        show = "%s (%s)" % (clean(cand["name"]), cand.get("year") or "")
    else:
        guess = (rep.get("best_guess") or rep.get("label") or "Disc %s" % rep["content_hash"][:8]).split(" | ")[0]
        base = show = clean(guess) or "Disc"
    # a film's special-features disc has nothing but extras: those are what to rip
    roles = RIP_ROLES + ((Role.EXTRA,) if include_extras or rep.get("extras_disc") else ())
    mine = all_labels(rep)                   # your labels (Edit titles): they win over TheDiscDB's
    homes = extras_homes(rep, cand)
    if cand and cand.get("kind") == "collection":
        # each film of the set in its own folder (your label on it drops the scan's name for it:
        # Rush Hour & Rush Hour 2, both labelled, went into Rush Hour's)
        for it in cand.get("items") or []:
            if it.get("imdb_id"):
                homes[it["title_id"]] = ("%s (%s) {imdb-%s}" % (clean(it["name"]), it.get("year") or "", it["imdb_id"]),
                                         "%s (%s)" % (clean(it["name"]), it.get("year") or ""))
    base0, show0 = base, show
    episodes = episode_files(mine, known, names, base, show)
    # the disc's season, as far as it's said, not worked out (a bonus disc has none, or season 0)
    season_level = None if rep.get("season_note") else (rep.get("match") or {}).get("season")
    plan = []
    for m in mk_titles:
        t, _x = pairs.get(m["index"], (None, None))
        base, show = homes.get(t["title_id"], (base0, show0)) if t else (base0, show0)
        item = known.get((m["source"] or "").lower()) or {}
        if not item and t and t.get("clips") and "," not in t["clips"]:
            item = known.get(t["clips"].lower() + ".m2ts") or {}      # playlist of one clip
        if not item and m.get("dvd_title"):                         # TheDiscDB numbers DVD titles "01"
            item = known.get("%02d" % m["dvd_title"]) or known.get(str(m["dvd_title"])) or {}
        role = t["role"] if t else di.LABEL_ROLES.get(item.get("type"), Role.EXTRA) if item else None
        my = mine.get(t["title_id"]) if t else None
        if my and (my.get("type") or my.get("title")):
            item = dict(item, **{k: v for k, v in my.items() if v not in (None, "")})        # (season 0's a season)
            if my.get("type"):
                role = di.label_role(my["type"], t["role"] if t else None)
        if selected is not None:
            if not t or t["title_id"] not in selected:
                continue
        elif t and di.language_aside(t, rep, lang):  # the film in another language than the plan's: only if ticked
            continue
        elif (role not in roles and not in_language(t, role)) or (t and t.get("interactive")):   # a menu game: if ticked
            continue
        if role == Role.EPISODE and str(item.get("season")).isdigit() and di.episode_numbers(item.get("episode")):
            dest = episode_dest(base, show, item["season"], item["episode"], item.get("title"))
        elif role in (Role.PLAY_ALL, Role.PROMO) and item.get("title") and item.get("type") not in (None, "", Type.PROMO):
            # ticked by hand, but labelled (yours, or TheDiscDB's): saved as the label says
            dest = extra_dest(item, described(clean(item["title"]), item.get("description")), episodes, base, season_level)
        elif t and t["title_id"] in names and not (my and role == Role.EXTRA):
            dest = names[t["title_id"]]
        elif role == Role.EXTRA:
            label = described(clean(item.get("title")), item.get("description")) or clean((t or {}).get("special_name")) or \
                "%s - %s" % (show, (t["title_id"] if t else m["source"]).replace(".", "_"))
            dest = extra_dest(item, label, episodes, base, season_level)
        elif role == Role.EPISODE:
            dest = "%s/Episode %02d.mkv" % (base, (t or {}).get("episode_index") or m["index"])
        elif role in (Role.FEATURE, Role.VERSION, Role.LONGEST) and my and \
                (edition_label(my, base, show) or label_part(my, show)) and \
                not (cand and cand.get("kind") == "collection"):    # (a collection's: its films' names)
            # your label's name for a cut of the film: its Plex edition (The Iron Giant's
            # "Signature Edition" and "Original Edition", one folder, a version picker in Plex); its part
            # yours ("Extended Edition - pt1"), else the scan's (the dialogue's)
            dest = di.film_file(base, show, edition_label(my, base, show),
                                label_part(my, show) or scan_part(rep, t["title_id"]))
        elif role in (Role.FEATURE, Role.LONGEST):     # (a label naming the film itself keeps the scan's part)
            dest = di.film_file(base, show, part=scan_part(rep, t["title_id"]) if t else None)
        elif role == Role.VERSION and pip_of(t):
            # a picture-in-picture mode ticked by hand: an extra, never a Plex edition of the film
            dest = "%s/Other/%s - Picture-in-Picture.mkv" % (base, show)
        elif role == Role.VERSION and t and t.get("edition") and "{imdb-" in base:
            # a ticked widescreen / full-screen / 4K copy: another Plex edition of the same film
            dest = "%s/%s {edition-%s}.mkv" % (base, show, clean(t["edition"]))
        else:   # hand-picked play-alls, alternate versions, duplicates
            dest = "%s/Other/%s - %s.mkv" % (base, show, (t["title_id"] if t else m["source"]).replace(".", "_"))
        plan.append({"mk": m["index"], "title_id": t["title_id"] if t else m["source"], "role": role,
                     "length": m["duration_text"], "dest": dest, "full": fullscreen(t, item),
                     "picture": (t or {}).get("video_info"), "seconds": m.get("duration") or (t or {}).get("duration") or 0,
                     "bytes": m.get("bytes") or 0})
    copies = [p for p in plan if p["role"] in (Role.FEATURE, Role.VERSION, Role.LONGEST)]
    if selected is None and len(copies) > 1:
        # the better picture, by default: a copy of about the same length (the same film) in a
        # better one leaves this one for you to tick (Rush Hour 3's fullscreen; a 4K disc's 1080p
        # copy). Cuts in one picture are both kept (The Iron Giant's editions)
        rank = lambda p: (di.video_rank(p["picture"]), not p["full"])
        near = lambda a, b: min(a["seconds"], b["seconds"]) > 0 and \
            max(a["seconds"], b["seconds"]) <= 1.15 * min(a["seconds"], b["seconds"])
        worse = [p for p in copies if any(q is not p and near(p, q) and rank(q) > rank(p) for q in copies)]
        plan = [p for p in plan if p not in worse]
    for p in plan:     # (its length and size, "seconds" and "bytes", kept: the rip's time left weighs titles by them)
        del p["full"], p["picture"]
    # nothing classified to rip: the longest title (never a loop). Not when the scan has the film or episodes and
    # MakeMKV doesn't list them: they're missing, and the longest title left an extra (Batman Begins 4K's 00009 was
    # named the film; test_a_film_makemkv_doesnt_list_isnt_replaced_by_an_extra)
    if not plan and mk_titles and selected is None and not any(t["role"] in roles for t in ours):
        ok = lambda t: t.get("role") not in (Role.LOOP, Role.JUNK, Role.MENU, Role.DUPLICATE, Role.DECOY, Role.PLAY_ALL, Role.SEGMENT) \
            and not di.language_aside(t, rep, lang)
        real = [x for x in mk_titles if ok(pairs.get(x["index"], (None, None))[0] or {})] or mk_titles
        m = max(real, key=lambda x: x["duration"] or 0)
        plan.append({"mk": m["index"], "title_id": m["source"] or "title %d" % m["index"], "role": Role.LONGEST,
                     "length": m["duration_text"], "dest": "%s/%s.mkv" % (base0, show0), "seconds": m["duration"] or 0,
                     "bytes": m.get("bytes") or 0})
    return plan


def stand_ins(pairs, ours, picked=()):
    """pairs (map_makemkv's: {MakeMKV's number: (our title, how)}) with each listed twin paired as the title of ours it
    stands in for (core.stood_for: our list translated to MakeMKV's), so it's ripped and named as that title."""
    by_id = {t["title_id"]: t for t in ours}
    stands = di.stood_for(ours, [t["title_id"] for t, _x in pairs.values()], picked)
    return {number: (by_id[stands[t["title_id"]]] if t["title_id"] in stands else t, how)
            for number, (t, how) in pairs.items()}


def in_language(t, role):
    """Whether a title is the film in one of the languages its menus offer it in (its "spoken": scan.film_languages),
    not set aside (core.language_aside, checked first): the version in the plan's language, ripped as the film is
    though the scan has it as a version -- Toy Story's Hungarian, with original languages preferred."""
    return bool(t and t.get("spoken") and role in (Role.FEATURE, Role.VERSION, Role.LONGEST))


def edition_label(my, base, show):
    """The edition your label names a film's title with ("Signature Edition"), or "": none for a
    label naming the film itself ("The Iron Giant"), or a film with no IMDb folder to put it in. Its
    part ending (label_part: "Extended Edition - pt1") isn't the edition's, and braces typed in it
    ("{edition-Extended}") aren't kept: the plan writes Plex's tag itself."""
    name = re.sub(r"\{\s*edition-|[{}]", "", di.part_tail(clean(my.get("title")), film_of(show))[0], flags=re.I).strip()
    if my.get("type") != Type.MAIN_MOVIE or not name or "{imdb-" not in base:
        return ""
    plain = lambda s: re.sub(r"[^a-z0-9]", "", re.sub(r"\(\d{4}\)", "", s.lower()))
    return "" if plain(name) == plain(show) else name


def film_of(show):
    """A film's name from its Plex name ("Film (2001)" -> "Film")."""
    return re.sub(r"\s*\(\d{4}\)\s*$", "", show or "")


def label_part(my, show):
    """The part of its film your label gives a film's title, by its ending ("Extended Edition - part 1",
    "pt2": core.part_tail), never one the film's own name ends in (show: Deathly Hallows' "Part 1"), or None."""
    return di.part_tail(clean(my.get("title")), film_of(show))[1] if my.get("type") == Type.MAIN_MOVIE else None


def scan_part(rep, tid):
    """The part of its film the scan named a title (its guessed name's "- pt1": the dialogue's, core.plex_names),
    kept when your label names the title instead (core.labels_over_guess drops the guess), or None."""
    for n in rep.get("scan_plex_names") or rep.get("plex_names") or []:
        src, _x, dest = n.partition(" -> ")
        if src.strip() == tid:
            return di.part_tail(dest[:-len(".mkv")])[1]
    return None


FULLSCREEN_RE = re.compile(r"\bfull[\s-]*screen\b|\bpan[\s&-]*(?:and[\s-]*)?scan\b", re.I)


def fullscreen(t, item=None):
    """A copy of the film cropped to fill an old TV's screen: so labelled ("Fullscreen", "Pan &
    Scan"; yours, TheDiscDB's, or the edition the scan gave it), or a 4:3 picture, not letterboxed."""
    if FULLSCREEN_RE.search(" ".join(x or "" for x in ((item or {}).get("title"), (t or {}).get("edition")))):
        return True
    v = (t or {}).get("video_info") or {}
    return v.get("aspect") == "4:3" and not v.get("letterboxed")


def extras_homes(rep, cand):
    """A disc of several films: each extra whose film is known (your answer's {extras:...}, else
    this session's Detect titles: the film's menu it's on) and that film's Plex folder and name,
    {title id: (folder, name)}. The rest go with the first film."""
    if not cand or cand.get("kind") != "collection" or not cand.get("items"):
        return {}
    by_imdb = {it["imdb_id"]: it for it in cand["items"]}
    by_title = {it["title_id"]: it for it in cand["items"]}
    owners = {tid: by_imdb[i] for tid, i in (cand.get("extras") or {}).items() if i in by_imdb}
    for e in (rep.get("menu_found") or {}).get("extras") or []:
        film = by_title.get(menu_title_id(e["film"])) if e.get("film") else None
        if film:
            owners.setdefault(menu_title_id(e["title"]), film)
    return {tid: ("%s (%s) {imdb-%s}" % (clean(it["name"]), it.get("year") or "", it["imdb_id"]),
                  "%s (%s)" % (clean(it["name"]), it.get("year") or "")) for tid, it in owners.items()}


def preview_titles(rep):
    """The disc's own titles in MakeMKV's shape, so the rip plan can be previewed before MakeMKV runs."""
    out = []
    for i, t in enumerate(rep.get("titles") or []):
        m = re.match(r"Title (\d+)$", t["id"])
        out.append({"index": i, "source": "" if m else t["id"], "dvd_title": int(m.group(1)) if m else None,
                    "duration": t["duration"], "duration_text": di.hms(t["duration"]),
                    "clips": t.get("clip_list")})
    return out


def own_edition(t, fmt):
    """What this copy of a film is, on its own (the copy already in the folder isn't known):
    3D, 4K, a DVD's Fullscreen / Widescreen, a Blu-ray's resolution, else its running time."""
    v = (t or {}).get("video_info") or {}
    if v.get("3d"):
        return "3D"
    if (v.get("height") or 0) >= 2160:
        return "4K"
    if fmt == "DVD" and v.get("aspect"):
        return "Widescreen" if v["aspect"] == "16:9" or v.get("letterboxed") else "Fullscreen"
    if v.get("height"):
        return "%dp" % v["height"]
    return "%d Minute Cut" % round(((t or {}).get("duration") or 0) / 60) if t else None


def rip_path(path, item, rep):
    """Where a ripped title goes. A film whose file is already there (its other version, from
    another disc of the set) gets a Plex edition saying what this one is, so Plex shows one film
    with a version picker; anything else that's taken gets a (2)."""
    if os.path.exists(path) and item.get("role") in (Role.FEATURE, Role.VERSION, Role.LONGEST) and "{edition-" not in path:
        t = next((x for x in rep.get("titles") or [] if x["id"] == item.get("title_id")), None)
        ed = own_edition(t, rep.get("format"))
        if ed:      # (before its part ending: Plex's order, core.film_file)
            stem, ext = os.path.splitext(path)
            name, part = di.part_tail(stem)
            path = "%s {edition-%s}%s%s" % (name, ed, " - pt%d" % part if part else "", ext)
    return unique_path(path)


def unique_path(path):
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists("%s (%d)%s" % (stem, n, ext)):
        n += 1
    return "%s (%d)%s" % (stem, n, ext)
