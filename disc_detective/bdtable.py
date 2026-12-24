"""A table of the disc's playlists by name and role in plain text (Toy Story 3's Blu-ray: Playlist.prp, its
menus in Menus.prp): pages and buttons on the menu tree, each playlist named from the table and its buttons' pictures
(table_film)."""
import os
import re
import struct

from .bdcode import CODE_AD_ROLES, CODE_EXTRA_ROLES, CODE_FILM_ROLE, menu_languages
from .bdfiles import (_class_name, _jar_calls, _named_makes, _plain_text, class_chain, content_files, nothing_read,
                      pages_made)
from .bdmodel import TABLE_FIT, _words_of, model_entries, playlist_pieces, playlist_readers, playlists
from .bdsheets import READ_SCALE, _sheet_piece
from .i18n import N_log

READER = N_log("a table of its playlists")


# ---- a table of the disc's playlists, each by name and role, in plain text (Toy Story 3's Blu-ray: Playlist.prp,
# "Playlist.7 = FEATURE_ENG 800 feature true 0 0 0"), with its menus' pages listing their buttons' pictures
# (Menus.prp) and where each sits on the picture sheets (Regions.prp), a folder per menu language ----

_TABLE_ROW_RE = re.compile(r"^\s*Playlist\.\d+\s*=\s*(\S+)\s+(\d{1,5})\s+(\w+)\s+(?:true|false)\s+(-?\d+)", re.M | re.I)


_RUNTIME_RE = re.compile(r"\b(\d{1,2}):([0-5]\d)\s*$")


def _prp(path):
    """A .prp file's "key = value" lines: {key: value} ("#" a comment)."""
    out = {}
    for line in _plain_text(path).splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _table_file(root):
    """The file under BDMV/JAR whose lines list the disc's playlists by name, number and role ("Playlist.7 =
    FEATURE_ENG 800 feature ..."): one naming a feature among at least three; or None."""
    jar = os.path.join(root, "BDMV", "JAR")
    for rel in content_files(root):
        path = os.path.join(jar, rel)
        try:
            rows = _TABLE_ROW_RE.findall(_plain_text(path))
        except OSError:
            continue
        if len(rows) >= 3 and any(r[2].lower() == CODE_FILM_ROLE for r in rows):
            return path
    return None


def _table_links(root, menus_prp, names, lang, built=None):
    """Which row of the playlist table each page's button plays, as the menu's code says (Toy Story 3's): {button
    picture: row name}. Three steps of the code, found by their shape, its names scrambled:
    - a list switch whose cases name rows ("case 1: 'BuzzMission'"), or a row's name less its language number,
      the menu's added (case 0: "DayNight" + language: DayNight0 in English, DayNight3 in Dutch);
    - a relay calling that switch's method on its class, or one it extends ("jh.p(I)" calls "fi.b(I)", gu's own);
    - a page's button switch handing the relay an item ("case 1: 0, jh.p"), its class made with its page's name
      ("new hw('BonusMenu', ...)"), its buttons that page's in Menus.prp's order ("BonusMenu.2 = button 2
      bf_scroll01_title_pos": case 0). menus_prp: the language's Menus.prp text; names: the table's row names;
    lang: the menu's language number; built: a set given, each row name the code builds from its language number
    put in it ("DayNight0"). {} where the code says nothing so."""
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
        calls, parents = [], {}
        for f in jars:
            calls += bdjclass.jar_methods(os.path.join(jar, f), calls=True)
            parents.update(bdjclass.jar_parents(os.path.join(jar, f)))
    except (OSError, ValueError, struct.error, IndexError):
        return {}
    names = set(names)

    def row(text):
        """The row a string names: itself, or with the menu's language number after it; else None."""
        if text in names:
            return text
        if text + str(lang) in names:
            if built is not None:
                built.add(text + str(lang))
            return text + str(lang)
        return None

    def cases(seq):
        """A switch's method body by case: {case value: the steps after it, to the next case}; steps before the
        first case left out."""
        out, case = {}, None
        for x in seq:
            if x[0] == "case":
                case = x[1]
                out.setdefault(case, [])
            elif case is not None:
                out[case].append(x)
        return out
    bodies = {"%s.%s" % (_class_name(cls), meth): seq for cls, meth, seq in calls}

    def says(ops):
        """The row a case's own strings name, else one a method it calls names (Day & Night's case 0, "gr.b": its
        "DayNight" + language there)."""
        own = next((row(v) for k, v in ops if k == "str" and row(v)), None)
        return own or next((row(v) for k, c in ops if k == "call" and c in bodies
                            for kk, v in bodies[c] if kk == "str" and row(v)), None)
    lists = {}                                          # ("gu", "b(I)V") -> {item: row name}
    for cls, meth, seq in calls:
        named = {c: says(ops) for c, ops in cases(seq).items()}
        named = {c: n for c, n in named.items() if n and isinstance(c, int)}
        if len(named) >= 2:
            lists[(_class_name(cls), meth)] = named

    relays = {}                                         # "jh.p(I)V" -> the list it reaches
    for cls, meth, seq in calls:
        for (lcls, lmeth), items in lists.items():
            if any(k == "call" and v.rsplit(".", 1)[0] in class_chain(lcls, parents) and v.rsplit(".", 1)[1] == lmeth
                   for k, v in seq):
                relays["%s.%s" % (_class_name(cls), meth)] = items
    made = pages_made(calls)                            # a class -> the page name it's made with
    out = {}
    for cls, _meth, seq in calls:
        page = made.get(_class_name(cls))
        if not page:
            continue
        plays = {}
        for c, ops in cases(seq).items():
            item = next((v for k, v in ops if k == "int"), None)
            relay = next((relays[v] for k, v in ops if k == "call" and v in relays), None)
            if isinstance(c, int) and relay is not None and item in relay:
                plays[c] = relay[item]
        if not plays:
            continue
        buttons = [m.group(2) for m in sorted(re.finditer(r"^\s*%s\.(\d+)\s*=\s*button\s+\d+\s+(\w+)" % re.escape(page),
                                                           menus_prp, re.M), key=lambda m: int(m.group(1)))]
        for c, name in plays.items():
            if 0 <= c < len(buttons):
                out.setdefault(buttons[c], name)
    return out


def _table_tree(root, menus_prp, links, cut, playlists):
    """A playlist table's menu (Toy Story 3's) as a menu tree (menutree), or None: its pages and their buttons as
    its language's Menus.prp lists them ("BonusMenu.4 = button 4 bf_scroll03_title_pos", in its numbers' order;
    each picture cut off its sheet: cut, _table_pictures'), what each plays its code's link (links: {picture: row
    name}, _table_links'; playlists: {row name: playlist}), the pages each opens as the code building them says:
    a page made with its name, its parent page's field and the parent's button opening it, counted among that
    page's buttons ("new hw('BonusMenu', gr.c, 2)": MainMenu's third button; the method making the most of the
    file's pages). The root the first page made with no parent."""
    from . import menutree
    pages = {}
    for m in sorted(re.finditer(r"^\s*(\w+)\.(\d+)\s*=\s*button\s+\d+\s+(\w+)", menus_prp, re.M),
                    key=lambda m: int(m.group(2))):
        pages.setdefault(m.group(1), []).append(m.group(3))
    if not pages:
        return None
    best, best_order = {}, []
    for _cls, _meth, seq in _jar_calls(root):
        field_of, made, order = {}, {}, []      # a field -> its page; a page -> (parent page, button); pages made
        for _made_cls, name, args, after in _named_makes(seq, pages):
            if name in made:
                continue
            parent = next((field_of[f] for kind, f in reversed(args) if kind == "get" and f in field_of), None)
            place = next((n for kind, n in reversed(args) if kind == "int"), None)
            made[name] = (parent, place) if parent and isinstance(place, int) and place >= 0 else (None, None)
            order.append(name)
            if after and after[0] == "put":
                field_of[after[1]] = name
        if len(made) > len(best):
            best, best_order = made, order
    opens = {(parent, place): page for page, (parent, place) in best.items() if parent}
    tree = menutree.new("its playlist table's menu files")
    for page, buttons in pages.items():
        menutree.add_page(tree, page)
        for i, pic in enumerate(buttons):
            row = links.get(pic)
            if (page, i) in opens:
                act = {"opens": opens[(page, i)]}
            elif row in playlists:
                act = {"plays": playlists[row], "chapter": None}
            else:
                act = None
            menutree.add_button(tree, page, "%s/%d" % (page, i), act, picture=cut.get(pic))
    tree["root"] = next((p for p in best_order if best[p][0] is None), None)
    if tree["root"] is None:
        menutree.find_root(tree)
    return tree


def _table_pictures(folder, lang, read, crops=None):
    """The menu's button pictures in its language's folder (folder/<lang>/: Menus.prp's "button 4 bonus_text",
    "Recc0 = day_and_night_text"; Regions.prp's "region16=day_and_night_text,1,739,138,303,54" on its sheet
    "image1=EnglishComposite1.png"), each as read: {picture name: its words ("" without read)}. crops: a dict given,
    each picture read put in it too ({picture name: the picture, over black})."""
    place = os.path.join(folder, str(lang))
    try:
        menus_prp = _plain_text(os.path.join(place, "Menus.prp"))
        regions = _prp(os.path.join(place, "Regions.prp"))
    except OSError:
        return {}
    names = []
    for m in re.finditer(r"=\s*(?:button|buttonPart)\s+\d+\s+(\w+)|^\s*Recc\d+\s*=\s*(\w+)", menus_prp, re.M):
        n = m.group(1) or m.group(2)
        if n not in names and n != "empty":
            names.append(n)
    boxes = {}
    for k, v in regions.items():
        parts = v.split(",")
        if k.startswith("region") and len(parts) == 6 and all(p.strip().lstrip("-").isdigit() for p in parts[1:]):
            boxes[parts[0].strip()] = [int(p) for p in parts[1:]]
    out, sheets = {}, {}
    for n in names:
        said = ""
        if read and n in boxes:
            sheet, x, y, w, h = boxes[n]
            piece = _sheet_piece(sheets, os.path.join(place, regions.get("image%d" % sheet, "")), (x, y, x + w, y + h))
            if piece is not None:
                if crops is not None:
                    crops[n] = piece
                said = read(piece.resize((w * READ_SCALE, h * READ_SCALE))) or ""
        out[n] = said
    return out


def _table_film_row(root, rows, lang):
    """The film among a playlist table's rows, and its dubs: (film, versions, seen). film: the "feature" row in the
    menus' language (lang), else the first, {"num", "spoken": its row's language where the menu names it}; versions:
    each other "feature" row whose language the menu's list names (menu_languages), {"num", "language", "spoken"};
    seen: their playlist numbers. (None, [], set()) without a feature row.

    Example: Toy Story 3's "FEATURE_DUT 801 feature true 3": a Dutch version."""
    film, versions, seen = None, [], set()
    feature = (next((r for r in rows if r[2] == CODE_FILM_ROLE and r[3] == lang), None) or
               next((r for r in rows if r[2] == CODE_FILM_ROLE), None))
    if not feature:
        return film, versions, seen
    dubs = [r for r in rows if r[2] == CODE_FILM_ROLE and r[1] != feature[1]]
    names = menu_languages(root) if dubs else []
    film = dict({"num": feature[1]}, **({"spoken": names[feature[3]]} if 0 <= feature[3] < len(names) else {}))
    seen.add(feature[1])
    for _name, num, _role, lg in dubs:
        if 0 <= lg < len(names):
            seen.add(num)
            versions.append({"num": num, "language": names[lg], "spoken": names[lg]})
    return film, versions, seen


def _timed_pictures(pictures):
    """Each button picture whose words end in a runtime: {picture: (seconds, its words before the runtime)}; a
    picture with none left out. Example: "Toys! 6:37" -> (397, "Toys!")."""
    timed = {}
    for pic, said in pictures.items():
        lines = [ln.strip() for ln in said.splitlines() if ln.strip()] if "\n" in said else [said.strip()]
        m = _RUNTIME_RE.search(lines[-1]) if lines and lines[-1] else None
        if m:
            words = " ".join([*lines[:-1], lines[-1][:m.start()].strip()]).strip()
            timed[pic] = (int(m.group(1)) * 60 + int(m.group(2)), words)
    return timed


def _play_all_pieces(extras, in_play_all, clips):
    """The extras that are a Play All's piece: a row named on a "...PlayAll" line (in_play_all) whose playlist is
    only other extras' clips, more than one. Example: Toy Story 3's AllBonusVPC, Buzz's and Toys!' back to back;
    DayNight0 beside it there its own."""
    return {r[1] for r in extras if r[0] in in_play_all and len(clips[r[1]]) > 1 and
            set(clips[r[1]]) <= {c for o in extras if o[1] != r[1] for c in clips[o[1]]}}


def _names_by_link(root, rows, extras, lang, links, built, pictures, timed, pieces, ads):
    """Each extra a button's code link plays named by that button's words (links: {picture: row name}): (named,
    shown, copies). named: {playlist number: (words, picture)} -- its words before a runtime where it shows one;
    shown: {playlist number: its button's runtime}, a check on the link, not the link (a menu's timings can be far
    off); copies: a row the code builds by language (built) its other languages' rows, the same name with their
    language's number. Never a Play All's piece or an ad. Example: Toy Story 3's Bonus page, Day & Night's DayNight3
    and DayNight36, Dutch and Flemish copies."""
    by_name, named, shown, copies = {r[0]: r for r in extras}, {}, {}, {}
    for pic, row_name in links.items():
        r = by_name.get(row_name)
        if not (r and pic in pictures and r[1] not in pieces and r[0] not in ads and r[1] not in named):
            continue
        named[r[1]] = (timed[pic][1] if pic in timed else pictures[pic].strip(), pic)
        if pic in timed:
            shown[r[1]] = timed[pic][0]
        if row_name in built:
            prefix = row_name[:-len(str(lang))]
            languages = menu_languages(root)
            theirs = {}
            for o_name, o_num, _role, o_lg in rows:
                if o_lg != lang and o_num != r[1] and o_name == prefix + str(o_lg) and 0 <= o_lg < len(languages):
                    theirs.setdefault(o_num, []).append(languages[o_lg])
            copies[r[1]] = [{"num": n, "language": ", ".join(ls)} for n, ls in theirs.items()]
    return named, shown, copies


def _names_by_runtime(timed, extras, lengths, pieces, ads, named):
    """named with each picture no link used given to the extra whose playlist is nearest its runtime (within
    TABLE_FIT, or 2% of a long one), each extra once, and only with words; never a Play All's piece or an ad. A new
    dict; named is left as it is."""
    named = dict(named)
    used = set(named)
    for pic, (secs, words) in timed.items():
        if pic in {v[1] for v in named.values()}:
            continue
        near = [r for r in extras if lengths[r[1]] and r[1] not in pieces and
                abs(lengths[r[1]] - secs) <= max(TABLE_FIT, 0.02 * secs) and r[0] not in ads]
        near.sort(key=lambda r: abs(lengths[r[1]] - secs))
        if near and near[0][1] not in used and words:
            named[near[0][1]] = (words, pic)
            used.add(near[0][1])
    return named


def _names_by_picture_words(extras, pictures, timed, ads, pieces, named):
    """named with each extra still unnamed given the first unused picture sharing a word of its name with its row's
    ("buzz_logs_text", BuzzMission); never an ad or a Play All's piece (a word alone, "bonus", is any heading's). A
    new dict; named is left as it is."""
    named = dict(named)
    for r in extras:
        if r[1] in named or r[0] in ads or r[1] in pieces:
            continue
        pic = next((p for p in pictures if p not in {v[1] for v in named.values()} and _words_of(p) & _words_of(r[0])),
                   None)
        if pic:
            words = timed.get(pic, (None, pictures[pic].strip()))[1]
            named[r[1]] = (words or "", pic)
    return named


def _table_titles(extras, seen, named, ads, pieces, cut, shown, copies):
    """The menu model's titles of a playlist table's extras, each playlist once (seen: the film's and its dubs'
    already): an ad's "SF_Sneak_Peeks_<name>", any other an extra "SF_<name>" (a Play All's piece "SF_Play_All_",
    whole) with its button's words, picture, runtime shown and copies where known."""
    seen, titles = set(seen), []
    for name, num, _role, _lg in extras:
        if num in seen:
            continue
        seen.add(num)
        words, pic = named.get(num) or ("", None)
        if name in ads:
            titles.append({"num": num, "kind": "ad", "name": "SF_Sneak_Peeks_" + name})
            continue
        titles.append({"num": num, "kind": "extra", "name": ("SF_Play_All_" if num in pieces else "SF_") + name,
                       "words": words, "whole": num in pieces, "text_whole": True,
                       "picture": cut.get(pic) if pic is not None else None,
                       **({"shown": shown[num]} if num in shown else {}),
                       **({"copies": copies[num]} if copies.get(num) else {})})
    return titles


def table_film(root, read=None, crops=None):
    """A film disc's titles as a table of its playlists has them (Toy Story 3's Blu-ray: Playlist.prp): (entries,
    texts), the shape of menu_project() and menu_texts(), for project_labels. Each row a playlist's name, number,
    role and language: the film the "feature" in the menus' first language (Disc.prp's Menu.default; the others its
    dubs, the scan's); each "vam" (value-added material) of that language an extra, by its name, and the
    "SneakPeeks" line's ads; a name in a "BonusPlayAll" line whose playlist is only other extras' clips a Play
    All's piece. A button's
    picture (read: a picture to its words, its art read) names its extra: its runtime ("Toys! 6:37") as its
    playlist's long (TABLE_FIT), else a word of its picture's name in the playlist's ("buzz_logs_text",
    BuzzMission). No running time kept (seconds None): a button's can be off. ([], {}) for another kind of disc.
    crops: a dict given, each named extra's button picture put in it ({"00251.mpls": the picture})."""
    path = _table_file(root)
    if not path:
        return nothing_read(READER, N_log("no file listing its playlists with a feature")) or ([], {})
    folder = os.path.dirname(path)
    try:
        prp = _prp(path)
        text = _plain_text(path)
        disc = _prp(os.path.join(folder, "Disc.prp")) if os.path.isfile(os.path.join(folder, "Disc.prp")) else {}
    except (OSError, UnicodeError):
        return nothing_read(READER, N_log("its playlist table couldn't be read"), theirs=True) or ([], {})
    lang = int(disc["Menu.default"]) if (disc.get("Menu.default") or "").lstrip("-").isdigit() else 0
    rows = [(name, int(num), role.lower(), int(lg)) for name, num, role, lg in _TABLE_ROW_RE.findall(text)]
    ads = set((prp.get("SneakPeeks") or "").split())
    in_play_all = {n for k, v in prp.items() if re.match(r"\w*PlayAll\b", k, re.I) for n in v.split()}
    pl = playlists(root)
    film, versions, seen = _table_film_row(root, rows, lang)
    extras = [r for r in rows if r[2] in CODE_EXTRA_ROLES + CODE_AD_ROLES and r[3] == lang and r[1] not in seen]
    cut = {}
    pictures = _table_pictures(folder, lang, read, cut)
    timed = _timed_pictures(pictures)
    read_pl = {r[1]: pl(r[1]) for r in extras}
    lengths = {n: (p or {}).get("duration") for n, p in read_pl.items()}
    clips = {n: [c for c, *_ in (p or {}).get("items") or []] for n, p in read_pl.items()}
    pieces = _play_all_pieces(extras, in_play_all, clips)
    try:
        menus_prp = _plain_text(os.path.join(folder, str(lang), "Menus.prp"))
    except OSError:
        menus_prp = ""
    built = set()
    links = _table_links(root, menus_prp, [r[0] for r in rows], lang, built)
    # (names: the code's link first, then a runtime on the button, then a word of its picture's name)
    named, shown, copies = _names_by_link(root, rows, extras, lang, links, built, pictures, timed, pieces, ads)
    named = _names_by_runtime(timed, extras, lengths, pieces, ads, named)
    named = _names_by_picture_words(extras, pictures, timed, ads, pieces, named)
    titles = _table_titles(extras, seen, named, ads, pieces, cut, shown, copies)
    # (each title's way from the main menu, by its buttons' words: "Bonus Features" -- its pictures cut where read)
    from . import menutree
    places = menutree.title_places(_table_tree(root, menus_prp, links, cut, {r[0]: r[1] for r in rows}), read)
    for t in titles:
        if read and t["num"] in places:
            t["trail"] = places[t["num"]]["trail"]
    clips_of, length = playlist_readers(root, pl)
    return model_entries({"film": film, "versions": versions, "titles": titles}, clips_of, crops=crops, length=length,
                         pieces=playlist_pieces(root, pl))
