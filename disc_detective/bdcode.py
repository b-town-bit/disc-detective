"""A table of playlists by role compiled into the menu's Java code (The Sorcerer's Apprentice's and Toy Story 2's
Blu-rays: "15 250 'vam'" in a class's static setup, no names), read from its class files (bdjclass): the table
(code_table), its language list, pages, buttons, labels and links found in the code, button pictures matched to
playlists by running time, and each playlist named (code_names, code_table_film)."""
import os
import re
import struct

from .bdfiles import _class_name, class_chain, nothing_read
from .bdmodel import _played_ads, language_copies, menus_nice, model_entries, playlist_pieces, playlist_readers, playlists
from .bdsheets import READ_SCALE, _sheet_piece
from .i18n import N_log

READER = N_log("its code's table of its playlists")


# ---- the same table of playlists by role, compiled into the menu's code (The Sorcerer's Apprentice's and Toy
# Story 2's Blu-rays: "15 250 'vam'" in a class's static setup, no names), read from its class files (bdjclass) ----

CODE_FILM_ROLE = "feature"        # (the disc's own word for its film, in its table: not our Role)


CODE_EXTRA_ROLES = ("vam",)         # (value-added material: the extras)


CODE_AD_ROLES = ("trailer",)        # (what its Sneak Peeks button plays: The Sorcerer's Apprentice's 275, 300)


def code_table(root, languages=None, audio=None):
    """The table of the disc's playlists by role in its menu's code, or []: [(playlist, role)] in the code's order,
    from the method with the most rows naming a "feature" among them -- each row its index, a playlist the disc
    has and a one-word role ("0 23 'topMenu'", "1 800 'feature'"). languages, a dict given: filled with each row's
    language where it names one ({playlist: "Hungarian"}: a field of the menu's language list, _language_list --
    Toy Story's six features, one per dub: "150 'feature' bu.a bk.a bp.a bp.b" -- English -- "36 'feature' bu.a
    bk.w bp.a bp.b"). audio, a dict given: filled with the audio stream the row's language plays in, its number
    in the playlist ({36: 5}: the row's audio set, _audio_sets, its entry in that language -- Toy Story's Dutch
    and Flemish both "nld" in the playlist, 4 and 6 by the menu's)."""
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
        have = {int(f[:5]) for f in os.listdir(os.path.join(root, "BDMV", "PLAYLIST"))
                if f.lower().endswith(".mpls") and f[:5].isdigit()}
    except OSError:
        return []
    best, best_seq, methods, numbered, said_roles = [], [], [], [], {}
    for f in jars:
        for cls, name, seq in bdjclass.jar_methods(os.path.join(jar, f)):
            if languages is not None and name == "<clinit>":
                methods.append((cls, name, seq))
            said_roles.update(_role_words(seq))
            rows = [(seq[k - 1][1], seq[k][1], k) for k in range(2, len(seq))
                    if seq[k][0] == "str" and seq[k - 1][0] == "int" and seq[k - 2][0] == "int"
                    and seq[k - 1][1] in have and re.fullmatch(r"[a-z][A-Za-z0-9]{1,30}", seq[k][1])]
            if len(rows) >= 3 and any(kind == CODE_FILM_ROLE for _, kind, _ in rows) and len(rows) > len(best):
                best, best_seq = rows, seq
            rows = _numbered_rows(seq, have)
            if rows:
                numbered.append((rows, seq))
    # (its roles numbers, not words: Finding Nemo's "2 800 1", "23 256 3" -- the words its code's own checks say,
    # the film's the one role all of whose playlists are a film's length. The longest table naming a film: another
    # method's run of numbers may be longer and name none -- GotG2's, Little Mermaid's "3 0", "3 0", ...)
    for rows, seq in sorted(numbered, key=lambda x: -len(x[0])) if not best else ():
        kinds = _number_roles(root, rows, said_roles)
        rows = [(num, kinds[role], k) for num, role, k in rows]
        if any(kind == CODE_FILM_ROLE for _, kind, _ in rows):
            best, best_seq = rows, seq
            break
    if languages is not None and best:
        names = dict(_language_list(methods)[1])
        ends = [k - 2 for _, _, k in best[1:]] + [len(best_seq)]
        sets = _audio_sets(best_seq, names)
        for (num, _kind, k), end in zip(best, ends):
            # (the row's own fields, up to the next row's index and playlist: one of them the language list's,
            # another its audio set)
            fields = [v for op, v in best_seq[k + 1:end] if op == "get"]
            said = next((names[v] for v in fields if v in names), None)
            if said:
                languages[num] = said
                stream = next((n for v in fields for n, lang in sets.get(v, ()) if lang == said), None)
                if audio is not None and stream:
                    audio[num] = stream
    return [(num, kind) for num, kind, _ in best]


CODE_ROWS_MIN = 3          # rows in a table of playlists by role, its roles numbers (_numbered_rows)


CODE_ROW_FIELDS = 12       # a row's own fields at most, before the next row (Finding Nemo's four)


_ROLE_SAID_RE = re.compile(r"There (?:is|are) no (.+?) (?:Playlists?|cards?|) ?specified")


def _numbered_rows(seq, have):
    """A table of playlists whose roles are numbers, as a method sets it up (code_table's; Finding Nemo's: "0 20 2
    bl.a be.a ...", "1 11 5 ...", "2 800 1 ..."): each row its index, one more than the last's from 0, a playlist
    the disc has (have) and its role, a number. [(playlist, role, where its role is)] -- the longest such run in
    seq, [] for none of CODE_ROWS_MIN rows."""
    best = []
    for start in range(len(seq) - 2):
        if seq[start] != ("int", 0):
            continue
        row = lambda j, i: j + 2 < len(seq) and seq[j] == ("int", i) and seq[j + 1][0] == seq[j + 2][0] == "int" \
            and seq[j + 1][1] in have and 0 <= seq[j + 2][1] < 256
        rows, k = [], start
        while k is not None and row(k, len(rows)):
            rows.append((seq[k + 1][1], seq[k + 2][1], k + 2))
            # (the next row a few of this one's own fields on: its language, its audio and subtitle sets)
            k = next((j for j in range(k + 3, min(len(seq), k + 3 + CODE_ROW_FIELDS)) if row(j, len(rows))), None)
        if len(rows) > len(best):
            best = rows
    return best if len(best) >= CODE_ROWS_MIN else []


def _role_words(seq):
    """The words a menu's code has for its playlists' roles where they're numbers: its check for each, the number
    then what it says when there's none -- Finding Nemo's "3 ... 'There are no Vam Playlists specified'": {3:
    "vam"}. {number: word, lower case, spaces gone}."""
    out = {}
    for k in range(2, len(seq)):
        if seq[k][0] == "str" and seq[k - 2][0] == "int":
            m = _ROLE_SAID_RE.fullmatch(str(seq[k][1]))
            if m:
                out.setdefault(seq[k - 2][1], re.sub(r"\W+", "", m.group(1)).lower())
    return out


def _number_roles(root, rows, said):
    """Each role number of a table (_numbered_rows') as a word: the code's own (said: _role_words'), else the film's
    (CODE_FILM_ROLE) for the one role none says all of whose playlists are a film's length and none a loop (a
    menu's background, hours of its few clips: Finding Nemo's top menu, 2), else "role<number>"."""
    from . import core
    playlist = playlists(root)

    def title(num):
        """A playlist as core's branching checks take it: {"duration", "segments"}; None when unreadable."""
        p = playlist(num)
        if p is None:
            return None
        return {"duration": p.get("duration") or 0, "segments": tuple(tuple(x[:3]) for x in p["items"])}

    def film_long(num):
        """True for a playlist of a film's length that isn't a loop (a menu's background: a few clips, repeated)."""
        p = playlist(num)
        if p is None:
            return False
        counts = {}
        for c, *_ in p["items"]:
            counts[c] = counts.get(c, 0) + 1
        top = max(counts.values()) if counts else 0
        return (p.get("duration") or 0) >= core.FEATURE_MIN and not (top >= 4 and top * 2 >= len(p["items"]))
    roles = {}
    for num, role, _k in rows:
        roles.setdefault(role, []).append(num)
    films = [role for role, nums in roles.items() if role not in said and all(film_long(n) for n in nums)]
    if len(films) > 1:
        # (several, each a cut of one film branching from the others -- Beauty and the Beast's 25th anniversary
        # Blu-ray: 800 the original, 801 the special edition, roles 1 and 63; all the film's, the scan telling them
        # apart; else none)
        cuts = {role: [title(n) for n in roles[role]] for role in films}
        branch = lambda role: all(t and core.branched_film(t, [o for r in films if r != role for o in cuts[r] if o])
                                  for t in cuts[role])
        if not all(branch(role) for role in films):
            films = []
    return {role: said.get(role) or (CODE_FILM_ROLE if role in films else "role%d" % role) for role in roles}


def _audio_sets(seq, names):
    """The audio sets a menu's table keeps beside its rows ({field: [(stream number, language)]}), each a count,
    then per stream its index, its number in the playlist, its language (a field of the language list) and its
    coding ("org.bluray.ti.CodingType.DOLBY_AC3_AUDIO"), kept in a field: Toy Story's "bp.a", "0 1 English ...
    DTS_AUDIO", "1 2 English RNIB ... DOLBY_AC3_AUDIO", ... A set with any entry not audio isn't one (the
    subtitles' beside them)."""
    sets, start = {}, 0
    for k, (op, field) in enumerate(seq):
        if op != "put":
            continue
        part, start = seq[start:k], k + 1
        heads = [j for j in range(2, len(part)) if part[j][0] == "get" and part[j][1] in names
                 and part[j - 1][0] == "int" and part[j - 2][0] == "int"]
        if not heads:
            continue
        ends = heads[1:] + [len(part)]
        entries = []
        for j, end in zip(heads, ends):
            if not any(o == "get" and "CodingType" in str(v) and str(v).endswith("AUDIO") for o, v in part[j:end]):
                entries = []
                break
            entries.append((part[j - 1][1], names[part[j][1]]))
        if entries:
            sets[field] = entries
    return sets


LANGUAGE_LIST_MIN = 20      # names in a menu's language list ("English", "French", "Spanish", "Dutch", ...)


def _language_list(methods):
    """The menu's list of languages, as its code keeps it (methods: bdjclass's): the static initializer keeping the
    most names in fields one after another ("'English' -> bk.a", "'French' -> bk.b", ...: Disney's framework's, 50
    or more, its order the language numbers its text tables give -- Toy Story 3's "FEATURE_DUT 801 feature true 3":
    Dutch, the fourth). ([names], [(field, name)]), ([], []) for none of LANGUAGE_LIST_MIN or more names."""
    best = []
    for cls, name, seq in methods:
        if name != "<clinit>":
            continue
        kept = [(seq[k][1], seq[k - 1][1]) for k in range(1, len(seq))
                if seq[k][0] == "put" and seq[k - 1][0] == "str" and re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][A-Za-z]*)*", seq[k - 1][1])]
        if len(kept) > len(best):
            best = kept
    return ([n for _, n in best], best) if len(best) >= LANGUAGE_LIST_MIN else ([], [])


def menu_languages(root):
    """The menu's language list (_language_list), from its .jar files: [names], index = language number."""
    import zipfile
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
        methods = [m for f in jars for m in bdjclass.jar_methods(os.path.join(jar, f)) if m[1] == "<clinit>"]
    except (OSError, zipfile.BadZipFile):
        return []
    return _language_list(methods)[0]


BUTTON_PLACE = 32          # whole numbers: a button's place after its pictures, at most (Thor's "216 596 100 12";


                           # its Deleted Scenes' On, a place a state: 22)
CODE_TIME_FIT = 0.12      # of a runtime (or 3 s): a button's runtime this near its playlist's length is its


def _code_sheets(methods):
    """The menu's button pictures where the code places them on its picture sheets, its English ones (a class
    naming "GBR_ENComposite1.png" ... and, in its biggest method, each picture's name and box, then the field it is
    kept in: "'tb_outtakes_n' 1161 670 186 24 -> hk.bz", the sheets one after another, each starting again at 0 0):
    ({name: (sheet file, x, y, w, h)}, {field: name})."""
    sets = {}
    for cls, _name, seq in methods:
        files = [v for k, v in seq if k == "str" and re.search(r"Composite\d*\.png$", v, re.I)]
        if len(files) >= 1:
            sets.setdefault(cls, [])
            sets[cls] += [f for f in files if f not in sets[cls]]
    english = [c for c, fs in sets.items() if any(re.search(r"(?i)(^|_)(en|eng|english)(_|composite)", f) for f in fs)]
    if not english:
        return {}, {}
    cls = english[0]
    files = sets[cls]
    best = []
    for c, _name, seq in methods:
        if c != cls:
            continue
        groups = [(seq[i][1], [seq[i + j][1] for j in range(1, 5)],
                   seq[i + 5][1] if i + 5 < len(seq) and seq[i + 5][0] == "put" else None)
                  for i in range(len(seq) - 4)
                  if seq[i][0] == "str" and all(seq[i + j][0] == "int" for j in range(1, 5)) and re.fullmatch(r"\w+", seq[i][1])]
        if len(groups) > len(best):
            best = groups
    out, fields, sheet, placed = {}, {}, 0, False
    for name, (x, y, w, h), field in best:
        if (x, y) == (0, 0) and placed and w > 0:
            sheet += 1
        if w <= 0 or h <= 0:
            continue
        placed = True
        if sheet < len(files):
            out.setdefault(name, (files[sheet], x, y, w, h))
            if field:
                fields.setdefault(field, name)
    for c, _name, seq in methods:                       # (a picture kept in a second field too: "hk.eI = hk.dZ")
        if c == cls:
            for (k0, a), (k1, b) in zip(seq, seq[1:]):
                if k0 == "get" and k1 == "put" and a in fields:
                    fields.setdefault(b, fields[a])
    return out, fields


def _code_pages(methods, fields):
    """Each menu page's buttons, top to bottom as its class sets them up, by the picture field each shows: "9 0 0
    hk.bJ 893 253 1" (nine buttons, the first hk.bJ's), "1 0 hk.df 846 334 1", ... (on a page of columns each
    button's column second: The Sorcerer's Apprentice's "2 1 gp.O 476 737 2") -> [(its class, [picture name,
    ...], {button: its panel's picture})], pages of two buttons or more, some of whose pictures are known (fields:
    _code_sheets'); one not, None (Toy Story 2's Design page, one of its 34 another class's). A button's panel: a
    picture the page shows beside it, set up after them by its place ("0 gn.a gp.X 945 606 6": The Sorcerer's
    Apprentice's, "Runtime: 12:51" and what it is)."""
    pages = []
    for cls, _name, seq in methods:
        seq = [x for x in seq if x[0] != "str"]
        for start in range(len(seq) - 6):
            if seq[start][0] != "int" or not 2 <= seq[start][1] <= 99 or seq[start + 1:start + 3] != [("int", 0), ("int", 0)]:
                continue
            n, rows, j = seq[start][1], [], start + 3
            for k in range(n):
                # (each after the first its place and its column: "1 0", or on a page of columns "2 1", "3 1")
                head = [] if k == 0 else [("int", k), seq[j + 1] if j + 1 < len(seq) and seq[j + 1][0] == "int"
                                          and 0 <= seq[j + 1][1] < n else None]
                at = seq[j:j + len(head) + 4]
                if len(at) < len(head) + 4 or at[:len(head)] != head or at[len(head)][0] != "get" or \
                        at[len(head) + 1][0] != "int" or at[len(head) + 2][0] != "int":
                    break
                rows.append(fields.get(at[len(head)][1]))
                j += len(head) + 4
            if len(rows) == n and any(rows):
                panels, shown = {}, {f for f, name in fields.items() if name in rows}
                for t in range(j, len(seq) - 3):
                    if seq[t][0] == "get" and seq[t][1] in fields and seq[t][1] not in shown and \
                            seq[t + 1][0] == seq[t + 2][0] == "int":
                        before = [x for x in seq[max(j, t - 2):t] if x[0] == "int"]
                        if before and 0 <= before[-1][1] < n:
                            panels.setdefault(before[-1][1], fields[seq[t][1]])
                pages.append((_class_name(cls), rows, panels))
                break
    # (a class with both, the one showing more pictures, each counted once: Winter Soldier's Deleted Scenes, its
    # buttons by state -- On, Off, its scenes -- over its tabs, "Deleted Scenes" three times)
    distinct = lambda rows: len({r for r in rows if r})
    at = {cls: k for k, (cls, _rows, _panels) in enumerate(pages)}
    for page in _state_pages(methods, fields):
        if page[0] not in at:
            pages.append(page)
        elif distinct(page[1]) > distinct(pages[at[page[0]]][1]):
            pages[at[page[0]]] = page
    return pages


NUMBER_BEFORE_GROUP = 2  # a count-first page's button: its number this many ops before its pictures ("0 0 2 0 ...")


COUNT_REACH = 2          # its count: among this many ops before the first button's number ("1 5")


def _state_pages(methods, fields):
    """Menu pages that set up each button as its pictures by state, then how many buttons there are: Finding Nemo's
    Bonus Features, "3 0 hf.o 1 hf.p 2 hf.n" (three states: en_bf_knick_nor, _sel, _act), "3 0 hf.an ...", ...
    then "9" and their places -> [(its class, [each button's first picture, its normal one], {})], as
    _code_pages', pages of two buttons or more, some of whose pictures are known (fields: _code_sheets'). Or each
    button its place after its pictures, the page's buttons listed later by their order -- Thor's Featurettes, "3 0
    button_featurettes01_n 1 ..._s 2 ..._a 216 596 100 12", "3 0 button_featurettes02_n ...", then its "buttons",
    "7 0 1 2 3 4 5 6". Or counted first, each button its number just before its pictures -- Sorcerer's
    Apprentice's main menu, "1 5" (one row of five), "0 0 2 0 ..AOM_PlayMovie_N 1 .._A 389 946 1", "1 0 2 0 ..."."""
    pages = []
    for cls, _name, seq in methods:
        seq = [x for x in seq if x[0] != "str"]
        ints = [v if k == "int" else None for k, v in seq]

        def listed(after):
            """The page's buttons listed after `after` by their order: n, then 0 .. n-1 (n two or more; its list
            counting its other buttons too, not its lights: Thor's Deleted Scenes, 14 for its 11 scenes, Play All
            and its commentary's On and Off)."""
            # (a count past the method's end is no list's, its numbers never made: Serenity's code has 2147483647,
            # a list of which took 30 GB; test_a_huge_number_in_a_menus_code_is_no_list_of_buttons)
            return any(n is not None and 2 <= n < len(ints) - i and ints[i + 1:i + 1 + n] == list(range(n))
                       for i, n in enumerate(ints[after:], after))

        def next_group(k):
            """The next button's set-up at k, or after its place there: whole numbers (Thor's "216 596 100 12", or
            one a state: "3 0 243 1 243 2 243"), up to BUTTON_PLACE of them, and a picture beside it with its place
            (First Avenger's "image_iconExtras 211 566 100 12"), one."""
            pictures = 0
            for at in range(k, min(len(seq), k + BUTTON_PLACE + 1)):
                if group(at):
                    return at
                if ints[at] is None:
                    pictures += 1
                    if seq[at][0] != "get" or pictures > 1:
                        return None
            return None

        def group(j):
            """The button set up at j: (its first picture's field, where the next starts), or None."""
            if j >= len(seq) or seq[j][0] != "int" or not 2 <= seq[j][1] <= 4:
                return None
            states = seq[j][1]
            at = seq[j + 1:j + 1 + 2 * states]
            if len(at) < 2 * states or any(at[2 * s] != ("int", s) or at[2 * s + 1][0] != "get" for s in range(states)):
                return None
            return at[1][1], j + 1 + 2 * states
        best, j = [], 0
        while j < len(seq):
            rows, k, numbered, start = [], j, True, j           # (start: the first button's place)
            while group(k):
                numbered = numbered and k >= NUMBER_BEFORE_GROUP and ints[k - NUMBER_BEFORE_GROUP] == len(rows)
                field, k = group(k)
                rows.append(fields.get(field))
                # (counted first, each numbered: Sorcerer's Apprentice's main menu)
                counted = ints[max(0, start - NUMBER_BEFORE_GROUP - COUNT_REACH):start - NUMBER_BEFORE_GROUP]
                if numbered and len(rows) >= 2 and len(rows) in counted and any(rows) and len(rows) > len(best):
                    best = list(rows)
                # (counted straight after, Finding Nemo's: a page of its own, whatever follows -- Winter Soldier's
                # main menu, its places after)
                if k < len(seq) and seq[k] == ("int", len(rows)) and len(rows) >= 2 and any(rows) and len(rows) > len(best):
                    best = list(rows)
                k = next_group(k) or k
            if len(rows) >= 2 and listed(k) and any(rows) and len(rows) > len(best):
                best = rows
            j = k if rows else j + 1
        if best:
            pages.append((_class_name(cls), best, {}))
    return pages


LABEL_PLACE_MIN = 16      # a label's place on the page, x and y each at least this (a state's count, "5 0", isn't)


SETTING_WORDS_RE = re.compile(r"\s*(?:on|off|yes|no|none)\s*", re.I)     # (a setting's button: never a title's name)


PLAY_PART_RE = re.compile(r"\s*play\s+part\s*(\d+)\s*", re.I)            # ("Play Part 1": what it's part of not said)


PLAY_ALL_ALONE_RE = re.compile(r"\s*play\s*all\s*", re.I)                # ("Play All": what it plays not said)


def _page_labels(methods, fields, pages):
    """Each page's labels: pictures its class places on it ("1 0 button_featurettes01_a 698 832 0": a picture, then
    its x and y), none of its buttons' (pages: _code_pages', each page's buttons' first pictures; a picture is a
    button's when it shares its name but for its state, "_n", "_s", "_a"). {page class: [picture name, ...]}, in the
    order placed: its heading among them (Thor: The Dark World's "image_headerFeaturettes"), and what stands beside
    its buttons -- "A Brother's Journey: Thor & Loki" over its Play Part 1 and Play Part 2. Never a button."""
    stem = lambda name: re.sub(r"_[a-z]{1,3}$", "", name or "")
    out = {}
    for cls, rows, _panels in pages:
        mine = {stem(r) for r in rows if r}
        for c, _name, seq in methods:
            if _class_name(c) != cls:
                continue
            seq = [x for x in seq if x[0] != "str"]
            for t in range(len(seq) - 2):
                name = fields.get(seq[t][1]) if seq[t][0] == "get" else None
                if not name or stem(name) in mine or name in out.get(cls, ()):
                    continue
                if all(k == "int" and v >= LABEL_PLACE_MIN for k, v in seq[t + 1:t + 3]):
                    out.setdefault(cls, []).append(name)
    return out


def button_words(text, labels, heading, page=()):
    """A button's words (as read) as the title it plays is named by them. labels: the words of its page's labels
    (_page_labels'), heading: its page's, page: its page's buttons' words. A setting's words name no title, "" (On, Off: Thor: The Dark World's
    deleted scenes' Play All, played by its commentary's Off). "Play Part 1" says what it is part of by the page's
    one label beside it, its heading's aside: "A Brother's Journey: Thor & Loki Part 1"; a "Play All" on a page of
    parts plays what that label names, "A Brother's Journey: Thor & Loki" (its parts, 00211 and 00212, not the
    page's featurettes) -- on a page of none, a label is another's (Thor's deleted scenes, its commentary's); no
    such label, as read. Else as read."""
    from . import menus
    if SETTING_WORDS_RE.fullmatch(text or ""):
        return ""
    part = PLAY_PART_RE.fullmatch(text or "")
    plain = lambda t: re.sub(r"[^a-z0-9]", "", (t or "").lower())
    own = [w for w in labels if plain(w) and plain(w) != plain(heading) and not menus.PLAY_ALL_RE.search(w)]
    if part and len(own) == 1:
        return "%s Part %s" % (menus.nice_name(own[0]), part.group(1))
    parts = any(PLAY_PART_RE.fullmatch(w or "") for w in page)
    if PLAY_ALL_ALONE_RE.fullmatch(text or "") and len(own) == 1 and parts:
        return menus.nice_name(own[0])
    return text


def _language_lists(methods, names, have, lone=()):
    """Methods returning a list of playlists for each of the menu's languages (Finding Nemo's Sneak Peeks: "be.aa
    ... 5 0 278 1 267 2 268 3 261 4 270" -- Canadian French's -- "be.X ... 5 0 279 ...", then "7 0 277 1 267 ...",
    the one for any other language): [(its class, its name, {language, None for the rest: [playlist, ...]})].
    names: the language list's fields (_language_list's), have: the disc's playlists. Each list how many, then
    each its place and playlist. Or one list for every language, when it's two or more of lone's (the table's
    extras), no other: Robin Hood's Sneak Peeks, "7 0 260 1 261 ... 6 266" ({None: [...]})."""
    out = []
    for cls, name, seq in methods:
        lists, lang, i = {}, None, 0
        while i < len(seq):
            kind, v = seq[i]
            if kind == "get" and v in names:
                lang = names[v]
            elif kind == "int" and 1 <= v <= 99:
                at = seq[i + 1:i + 1 + 2 * v]
                if len(at) == 2 * v and all(at[2 * j] == ("int", j) and at[2 * j + 1][0] == "int" and
                                            at[2 * j + 1][1] in have for j in range(v)):
                    lists.setdefault(lang, [at[2 * j + 1][1] for j in range(v)])
                    lang, i = None, i + 1 + 2 * v
                    continue
            i += 1
        if len(lists) >= 2 and any(lang for lang in lists) or \
                list(lists) == [None] and len(lists[None]) >= 2 and set(lists[None]) <= set(lone):
            out.append((_class_name(cls), name, lists))
    return out


def _code_played_lists(methods, parents, controllers, lists):
    """Which button plays which language list (_language_lists'), as the code says: a case of a page's class's
    button switch calling the list's method, or a method that does (Finding Nemo's main menu: "case 4: ga.ar()",
    ga.ar calling "ga.e(...)", the disc's class's e, ga a class it extends) -> {(page class, button's place): the
    lists}, on each page its class drives (controllers: _code_controllers', a page or a set of them: Mulan's Blu-ray
    main menus, two, a class's). methods: bdjclass's, calls kept."""
    owners = {}                                         # ((class, method): the lists, by each class it extends)
    for cls, name, found in lists:
        for c in class_chain(cls, parents):
            owners.setdefault((c, name), found)
    calls = {}
    for cls, name, seq in methods:
        calls[(_class_name(cls), name)] = [v for k, v in seq if k == "call"]

    def target(v):
        head = v.split("(")[0]
        return head.rsplit(".", 1)[0].replace("/", "."), v[len(head.rsplit(".", 1)[0]) + 1:]

    def reach(v, depth):
        """The language lists a call v reaches: its own method's (owners), else the first a method it calls
        reaches, up to depth calls on; None when none does."""
        key = target(v)
        if key in owners:
            return owners[key]
        if depth:
            for w in calls.get(key, ()):
                got = reach(w, depth - 1)
                if got:
                    return got
        return None
    out = {}
    for cls, _name, seq in methods:
        own = _class_name(cls)
        if own not in controllers:
            continue
        case = None
        for kind, v in seq:
            if kind == "case":
                case = v
            elif kind == "call" and isinstance(case, int):
                driven = controllers[own] if isinstance(controllers[own], set) else {controllers[own]}
                if all((page, case) in out for page in driven):
                    continue
                got = reach(v, 1)
                if got:
                    for page in sorted(driven):
                        out.setdefault((page, case), got)
    return out


def _code_switches(methods, playlists, length=None, tied=()):
    """Each button switch that plays a playlist for a button (Finding Nemo's Bonus Features: "case 0: 254 ga.n",
    "case 1: 256 ...", "case 2:" its Cine-Explore, none): [(its class, {button's place: playlist}, {playlist: its
    copies})], two or more buttons playing one of playlists each, or one and another playing none of them, or one
    and two or more doing something else -- one other enough where the code ties its class to a page (tied: the
    pages' controllers, _code_controllers': Mulan's Blu-ray Storyboard page, 301 its first button, its second
    opening the comparison's page). A case
    playing one of several as long as each other (length: a playlist's running time, by its number), by the menu's
    language, plays the first, the rest its copies -- Aladdin's Sing-Along, "730 if English, else 731"; its Song
    Selection, each song's case its English and French-Spanish playlists. methods: bdjclass's, its calls kept."""
    out = []
    for cls, _name, seq in methods:
        cases, case, active = {}, None, set()
        for kind, v in seq:
            if kind == "case":
                case = v
                cases.setdefault(case, [])
            elif case is not None and kind == "int" and v in playlists and v not in cases[case]:
                cases[case].append(v)
            elif case is not None and kind == "call":
                active.add(case)
        plays, copies = {}, {}
        for c, nums in cases.items():
            if not isinstance(c, int) or not nums:
                continue
            if len(nums) == 1:
                plays[c] = nums[0]
            elif length is not None and all(length(n) and abs(length(n) - length(nums[0])) <= 1.0 for n in nums):
                plays[c], copies[nums[0]] = nums[0], nums[1:]
        # (one playing a playlist, two or more others doing something else -- opening a page: Winter Soldier's
        # Bonus Features, its third button 215, the rest pages)
        acts = sum(1 for c in cases if isinstance(c, int) and c not in plays and c in active)
        if len(plays) >= 2 or (plays and copies and len(cases) >= 2) or \
                (len(plays) == 1 and acts >= (1 if _class_name(cls) in tied else 2)):
            out.append((_class_name(cls), plays, copies))
    return out


def _bdjo_started(root):
    """The classes the disc's titles start (its BDJO files' each xlet's): {"title.MulanXletUSASingleFeature", ...}
    -- dotted class names, as the code names them; set() with none read."""
    out = set()
    try:
        names = [f for f in os.listdir(os.path.join(root, "BDMV", "BDJO")) if f.lower().endswith(".bdjo")]
    except OSError:
        return out
    for f in names:
        try:
            with open(os.path.join(root, "BDMV", "BDJO", f), "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        for m in re.finditer(rb"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+", data):
            name = m.group().decode("ascii", "replace")
            if not re.fullmatch(r"\d+(\.\d+)*", name):
                out.add(name)
    return out


def _code_dispatch(methods, parents, started, pages=()):
    """The code's calls on a method its class only declares, read as the version the disc runs: the classes the
    started xlets make (started: _bdjo_started's) that extend it, theirs or one they inherit -- Mulan's Blu-ray,
    "al.d()" (its pages' maker, declared) the US single-feature set's "fs.d" (its main menu, no Choose button),
    "al.h()" the "cg.h" fs inherits. Several started versions (a language's each: Mulan's "il" for one, "fs" for
    the rest), the one making a page of the menu's pictures (pages: _code_pages' classes, its English pictures'),
    one alone; else as it is. A call its class or one it extends defines, as it is. methods: bdjclass's, calls
    kept -> methods, calls rewritten."""
    bodies = {(_class_name(cls), name): seq for cls, name, seq in methods}
    defined = set(bodies)

    chosen = set()
    for cls, _name, seq in methods:
        if _class_name(cls) in started:
            chosen.update(v for k, v in seq if k == "new")
    if not chosen:
        return methods
    cache = {}

    def runs(v):
        """The method a call v really runs: as it is when its class or one it extends defines it; else the one
        definition among the started classes that extend it (two: the one making a page), named "class.method"."""
        if v not in cache:
            cls = v.split("(")[0].rsplit(".", 1)[0]
            name = v[len(cls) + 1:]
            cache[v] = v
            if not any((c, name) in defined for c in class_chain(cls, parents)):
                got = {next((c for c in class_chain(k, parents) if (c, name) in defined), None)
                       for k in chosen if cls in class_chain(k, parents)[1:]}
                got.discard(None)
                if len(got) > 1:
                    got = {c for c in got if set(_made_classes(bodies[(c, name)])) & set(pages)}
                if len(got) == 1:
                    cache[v] = "%s.%s" % (got.pop(), name)
        return cache[v]
    return [(cls, name, [(k, runs(v)) if k == "call" and "(" in v else (k, v) for k, v in seq])
            for cls, name, seq in methods]


def _code_controllers(methods, parents, pages, every=False):
    """What drives each menu page, as the code says: ({class: the page it's made with}, {field: the class kept
    in it}). A class made (new jn) with a page got from a method (gj.d) whose own class, or one extending it (dj),
    makes nothing but that page (dj.d: new ir) is that page's -- Toy Story 2's "ex.d = new jn(..., gj.d(), 2)", its
    Bonus Features page; or made by such a method given the page ("ex.p = gj.c(..., gj.i(), 5)", gn.c making its
    Sneak Peeks list, a name the main menu's maker shares; Toy Story's "aa.b = ji.c(aa.a, 5)", dd.c making its gi).
    Each kept in the field it's put in next. every: each class's every page, a set (Mulan's Blu-ray, one class
    driving its two main menus), not only those driving one."""
    makes, made_by = {}, {}                             # (class, method) -> the page, or the other class, it makes
    init = lambda v, cls: v.startswith(cls + ".<init>(")
    for cls, name, seq in methods:
        # (nothing but the one class made, its arguments got by calls: Toy Story's "new gi; ji.o(); gi.<init>"; after
        # a check or two, yes or no -- Guardians of the Galaxy's "hq.bt(); new az; az.<init>(...)")
        # (or one of two by a check, none a page: Guardians' main menu, "new as" or "new ch", each that page's)
        made = _made_classes(seq)
        if len(made) == 1 and made[0] in pages:
            makes[(_class_name(cls), name)] = {made[0]}
        elif made and not set(made) & set(pages):
            made_by[(_class_name(cls), name)] = set(made)

    under, made_under = {}, {}                          # (class, method) -> made by it or an extension's
    for src, dst in ((makes, under), (made_by, made_under)):
        for (cls, name), made in src.items():
            for c in class_chain(cls, parents):
                dst.setdefault((c, name), set()).update(made)

    def look(table, key):
        """What a call's method makes, the method its class's own or one it inherits (Guardians' "hx.m()", bm's m
        making its main menu, hx extending it)."""
        for c in class_chain(key[0], parents):
            if (c, key[1]) in table:
                return table[(c, key[1])]
        return set()
    links, fields = {}, {}
    for _cls, _name, seq in methods:
        making = []                                     # (class being made, the pages its making got)
        got_here = set()                                # (the pages got since the last value kept)
        last = None                                     # (the class just made, to be kept)
        for kind, v in seq:
            if kind == "put":
                if last:
                    fields.setdefault(v, last)
                got_here, last = set(), None
            elif kind == "new":
                making.append((v, set()))
            elif kind == "call" and making and init(v, making[-1][0]):
                cls, got = making.pop()
                if len(got) == 1:
                    links.setdefault(cls, set()).update(got)
                last = cls
            elif kind == "call" and "." in v.split("(")[0]:
                key = (v.split("(")[0].rsplit(".", 1)[0], v[len(v.split("(")[0].rsplit(".", 1)[0]) + 1:])
                made_here = look(made_under, key)
                if len(got_here) == 1:
                    for made in made_here:
                        links.setdefault(made, set()).update(got_here)
                if len(made_here) == 1:
                    last = next(iter(made_here))
                if made_here:
                    # (its page used: the next maker's the one got after it -- Finding Nemo's "dp.a(); dp.e(...,
                    # page, -1); dp.b(); dp.c(..., page, 1)", one after another, nothing kept between)
                    got_here = set()
                pages_got = look(under, key)
                got_here |= pages_got
                if making:
                    making[-1][1].update(pages_got)
    if every:
        return {cls: set(got) for cls, got in links.items()}, fields
    return {cls: next(iter(got)) for cls, got in links.items() if len(got) == 1}, fields


def _made_classes(seq):
    """The classes a method makes and does nothing else: each "new X", the calls and numbers giving its arguments, X's <init>
    -- one, or one of several by a check or two, yes or no (Guardians of the Galaxy's main menu, "hq.bt(); new as
    ... or new ch ..."); [] for a method doing more."""
    init = lambda v, cls: v.startswith(cls + ".<init>(")
    seq = [x for x in seq if x[0] not in ("oget", "oput")]
    made, i = [], 0
    while i < len(seq):
        if seq[i][0] == "call" and seq[i][1].endswith(")Z"):
            i += 1
            continue
        if seq[i][0] != "new":
            return []
        cls, j = seq[i][1], i + 1
        # (its arguments got by calls, or given: Winter Soldier's main menu, "new cs(..., he.a(), -1)")
        while j < len(seq) and (seq[j][0] == "int" or seq[j][0] == "call" and not init(seq[j][1], cls)):
            j += 1
        if j >= len(seq) or seq[j][0] != "call":
            return []
        made.append(cls)
        i = j + 1
    return made


def _call_key(v):
    """A call's (class, method with its type): "hx.b(Lhq;Ljz;Lju;I)Ljz;" -> ("hx", "b(Lhq;Ljz;Lju;I)Ljz;")."""
    cls = v.split("(")[0].rsplit(".", 1)[0]
    return cls, v[len(cls) + 1:]


def _flags_after_place(v):
    """How many plain values a call takes after its last number -- its place, flags after it (Little Mermaid's
    makers: "dl.f(hb, gl.b, page, 3, false)", "(..IZ)" -> 1); None with no number among them."""
    args = re.findall(r"\[*(?:L[^;]*;|[ZBCSIJFD])", v[v.index("(") + 1:v.index(")")]) if "(" in v else []
    last = max((k for k, a in enumerate(args) if a == "I"), default=None)
    return None if last is None else len(args) - 1 - last


def _code_links(methods, controllers, pages=()):
    """Which button opens which page, as the code building the menu says: each page made by a maker given the
    page it's under and its button's place there, kept in a field of its own -- Guardians of the Galaxy's "in.k =
    hx.b(this, in.j, hx.f(), 1)", Bonus Features, the main menu's second button; "in.p = hx.c(this, in.k, hx.d(),
    1)", Deleted & Extended Scenes, Bonus Features' second -> ({page: (its opener's page, the button's place)},
    [the root: a page made under none, place -1]); flags after its place passed over (Little Mermaid's "dl.f(hb,
    gl.b, page, 3, false)"). Or a maker given nothing, the page it's under and its place in
    its own making -- Thor: The Dark World's "kk.i = kk.i()", "kk.i(): new dz(.., kk.e, kk.k(), 1)" (the field
    read straight or by a getter of it, "kk.s(): return kk.a"); or made where it's kept, its fields the class's own
    -- Sorcerer's Apprentice's "da.c = new fv(.., da.a, fh.k(), 2)". A page the menu makes at two places, by a check (a
    button shown or not: Civil War's Scene Selection, 2 or 1), the higher: its pictures the full menu's. Each page
    by the page its maker is given, got by a method making that page alone (Mulan's Blu-ray, "x.b = al.a(.., fs.d(),
    -1)", fs.d its main menu: one class driving several pages there), else by the class driving it (controllers:
    _code_controllers'), else its field ("in.j": Guardians' main menu, its pictures not known). methods:
    bdjclass's, calls and own fields kept; pages: the menu's page classes (_code_pages')."""
    makes, inner, reads = {}, {}, {}                    # (maker: its classes; maker: (what it reads, place))
    for cls, name, seq in methods:
        key = (_class_name(cls), name)
        made = _made_classes(seq)
        if made:
            makes[key] = made
            init = next((i for i, (k, v) in enumerate(seq) if k == "call" and v.startswith(made[0] + ".<init>(")),
                        None)
            if len(made) == 1 and init and seq[init - 1][0] == "int":
                inner[key] = (seq[:init - 1], seq[init - 1][1])
        if len(seq) == 1 and seq[0][0] in ("oget", "get"):
            reads[key] = seq[0][1]                      # (a getter of a field)
    for c in controllers:                               # (a page's controller made where it's kept: "new fv(..)")
        for _cls, _name, seq in methods:
            for k, v in seq:
                if k == "call" and v.startswith(c + ".<init>("):
                    makes.setdefault(_call_key(v), [c])
    getters = {}                                        # (a method making one page and nothing else: that page)
    for cls, name, seq in methods:
        made = _made_classes(seq)
        if len(made) == 1 and made[0] in pages:
            getters[(_class_name(cls), name)] = made[0]
    held, made_at = {}, {}                              # (field: its page; field: (what its maker read, place))
    for _cls, _name, seq in methods:
        start = 0
        for i, (kind, v) in enumerate(seq):
            if kind not in ("oput", "put"):
                continue
            key = _call_key(seq[i - 1][1]) if i and seq[i - 1][0] == "call" else None
            if key in makes:
                before = seq[start:i - 1]
                skip = _flags_after_place(seq[i - 1][1]) or 0
                place = before[-1 - skip][1] if len(before) > skip and all(
                    x[0] == "int" for x in before[len(before) - 1 - skip:]) else None
                before = before[:len(before) - skip] if skip else before
                if place is None and not before and key in inner:
                    before, place = inner[key]
                given = {getters[_call_key(x[1])] for x in before if x[0] == "call" and _call_key(x[1]) in getters}
                held.setdefault(v, given.pop() if len(given) == 1 else
                                next((controllers[c] for c in makes[key] if c in controllers), v))
                if place is not None and (v not in made_at or place > made_at[v][1]):
                    made_at[v] = (before, place)
            start = i + 1

    def parent_of(before):
        got = [reads.get(_call_key(x[1])) if x[0] == "call" else x[1] for x in before
               if x[0] in ("oget", "get", "call")]
        return next((f for f in reversed(got) if f in held), None)
    links, roots = {}, []
    for field, (before, place) in made_at.items():
        parent = parent_of(before)
        if place < 0:
            roots.append(held[field])
        elif parent in held and held[parent] != held[field]:
            links.setdefault(held[field], (held[parent], place))
    return links, roots


def _code_actions(methods, found, playlists, parents=None):
    """What each button does, as a menu's table of actions says (Thor's, First Avenger's): its pages made by number
    ("8 new af", "9 new cu": a page of the menu by its place in it), a controller made with a page got by its
    number ("new bt(..., 8, ...)") and kept in a field, then that field's table -- how many, then each button's
    place and its action made: "6 0 new ci(6) 1 new eb(250) 2 new dr(e.c) ...", a playlist it plays or another
    controller's page it opens -> ({page: {its row: playlist}}, {page: (its opener's page, its row)}, the main
    menu: the page numbered 0, or None, {page: its rows that are buttons, the table's}). A table as long as the page's buttons by place; shorter, its last ones
    (the rows before it a label or a light: Thor's Deleted Scenes, its commentary's On and Off lights). A page
    number with two pages (with a BD-Live button and without) the one as long as its table. A controller given
    two pages, its own the first (Thor's main menu, "new bc(page 0, its pop-up's page 1, 4)"). Or a page's button
    switch, its controller's class's or one it extends (parents: {class: the class it extends}), each case showing
    another controller (Thor's main menu: "case 3: show(bj.o)", its Extras) opening that one's page, the button at
    the case's place. found: _code_pages'; methods: bdjclass's, calls and own fields kept; playlists: the extras'."""
    rows = {cls: r for cls, r, _panels in found}
    numbered = {}                                       # (a page's number: its classes)
    for _cls, _name, seq in methods:
        for (k0, v0), (k1, v1) in zip(seq, seq[1:]):
            if k0 == "int" and k1 == "new" and v1 in rows and v1 not in numbered.setdefault(v0, []):
                numbered[v0].append(v1)
    getters = {}                                        # ((class, method): the number of the page it gets)
    for cls, name, seq in methods:
        ints = [v for k, v in seq if k == "int"]
        if len(ints) == 1 and ints[0] in numbered and seq[0][0] == "new" and seq[-1][0] == "call" and \
                seq[-1][1].startswith(seq[0][1] + ".<init>("):
            getters[(_class_name(cls), name)] = ints[0]
    held, held_as = {}, {}                              # (field: the number of its controller's page; its class)
    for _cls, _name, seq in methods:
        made = []                                       # (the classes being made: where each starts)
        for i, (kind, v) in enumerate(seq):
            if kind == "new":
                made.append(i)
            elif kind == "oput" and made and seq[i - 1][0] == "call" and \
                    seq[i - 1][1].startswith(seq[made[-1]][1] + ".<init>("):
                start = made.pop()
                got = [getters[_call_key(x[1])] for x in seq[start:i - 1]
                       if x[0] == "call" and _call_key(x[1]) in getters]
                if got and v not in held:
                    held[v], held_as[v] = got[0], seq[start][1]
    tables = []                                         # (page number, [each button's action])
    for _cls, _name, seq in methods:
        for i in range(len(seq) - 2):
            if seq[i][0] != "oget" or seq[i][1] not in held or seq[i + 1][0] != "int" or not 1 <= seq[i + 1][1] <= 99:
                continue
            n, at, acts = seq[i + 1][1], i + 2, []
            while len(acts) < n and at + 1 < len(seq) and seq[at] == ("int", len(acts)) and seq[at + 1][0] == "new":
                end = next((j for j in range(at + 2, len(seq)) if seq[j][0] == "call" and
                            seq[j][1].startswith(seq[at + 1][1] + ".<init>(")), None)
                if end is None:
                    break
                args = seq[at + 2:end]
                act = next(({"plays": v} for k, v in args if k == "int" and v in playlists), None) or \
                    next(({"opens": held[v]} for k, v in args if k == "oget" and v in held), None)
                acts.append(act)
                at = end + 1
            if len(acts) == n:
                tables.append((held[seq[i][1]], acts))

    def page_of(number, n=None):
        """The page numbered so: the one as long as n, else the first."""
        pages = numbered.get(number) or [None]
        return next((p for p in pages if n is not None and len(rows[p]) == n), pages[0])
    plays, openers, buttons = {}, {}, {}
    for number, acts in tables:
        page = page_of(number, len(acts))
        if page is None or len(acts) > len(rows[page]):
            continue
        offset = len(rows[page]) - len(acts)
        buttons.setdefault(page, set()).update(range(offset, len(rows[page])))
        for a, act in enumerate(acts):
            if act and "plays" in act:
                plays.setdefault(page, {}).setdefault(offset + a, act["plays"])
            elif act and page_of(act["opens"]) not in (None, page):
                child = page_of(act["opens"], next((len(x) for num, x in tables if num == act["opens"]), None))
                openers.setdefault(child, (page, offset + a))

    for cls, _name, seq in methods:
        shows, case = {}, None                          # (each case: the controllers it shows)
        for k, v in seq:
            if k == "case":
                case = v
            elif k == "oget" and isinstance(case, int) and v in held:
                shows.setdefault(case, set()).add(held[v])
        if not shows:
            continue
        for field, number in held.items():
            if _class_name(cls) not in class_chain(held_as[field], parents):
                continue
            page = page_of(number)
            for case, numbers in shows.items():
                child = page_of(next(iter(numbers))) if len(numbers) == 1 else None
                if child not in (None, page) and case < len(rows[page]):
                    openers.setdefault(child, (page, case))
    return plays, openers, page_of(0), buttons


def _code_openers(methods, controllers, fields):
    """Which button opens which page, as the code says: each case of a page's class's button switch that hands on
    one other page's class (Toy Story 2's main menu: "case 5: ... ex.p", its Sneak Peeks) -> {page class: (its
    opener's page class, the button's place on that page)}."""
    out = {}
    for cls, _name, seq in methods:
        own = _class_name(cls)
        if own not in controllers:
            continue
        case, got = None, {}
        for kind, v in seq + [("case", None)]:
            if kind == "case":
                if case is not None and len(set(got.get(case, ()))) == 1:
                    child = got[case][0]
                    if controllers.get(child) and child != own:
                        out.setdefault(controllers[child], (controllers[own], case))
                case = v
            elif kind == "get" and case is not None and v in fields and fields[v] in controllers:
                got.setdefault(case, []).append(fields[v])
    return out


def _runtime_words(said):
    """A button's words and the runtime it shows: "Toys! (6:37)" -> ("Toys!", 397); no runtime: (words, None). The
    word saying it's a runtime left out too ("A Model Student Runtime: 1:13")."""
    # (a dash ending a line before a capital a separator, its space lost to the reading: Finding Nemo's "Finding
    # Nemo -" / "A Filmmakers' Roundtable" read "Finding Nemo-")
    said = re.sub(r"(?<=\w)-[ \t]*\n\s*(?=[A-Z0-9])", " - ", said or "")
    flat = re.sub(r"\s*\bRun\s*time\b\s*:?", " ", " ".join(said.split()), flags=re.I).strip()
    m = re.search(r"\(?\s*(\d{0,2}):([0-5]\d)\s*\)?", flat)
    if not m:                                           # (a runtime misread, "(3:": left out too)
        return re.sub(r"\s*\(\s*[\d:.]*\s*\)?\s*$", "", flat), None
    return (flat[:m.start()] + flat[m.end():]).strip(" -"), int(m.group(1) or 0) * 60 + int(m.group(2))


def _fits(button, playlist, lengths):
    """A button's runtime near its playlist's length (CODE_TIME_FIT, or 3 s)."""
    return (button[1] is not None and lengths.get(playlist) is not None and
            abs(lengths[playlist] - button[1]) <= max(3.0, CODE_TIME_FIT * button[1]))


def _fit_chain(buttons, playlists, lengths):
    """The most buttons whose runtime fits a playlist's length, both in order: [(button, playlist)]."""
    n, m = len(buttons), len(playlists)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1],
                             best[i + 1][j + 1] + _fits(buttons[i], playlists[j], lengths))
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if _fits(buttons[i], playlists[j], lengths) and best[i][j] == best[i + 1][j + 1] + 1:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def _by_code(buttons, playlists, lengths):
    """A page the code ties to its order list, its buttons ([(words, runtime)]) paired with the list's playlists by
    place, both in the code's order: [(button, playlist)], or None where the page's runtimes don't bear it out. The
    runtimes check it: _align's runs (fits a steady distance apart, not a runtime alike by chance) at least half the
    buttons showing one, and the anchors the rest is paired between. Between two anchors (or before the first,
    after the last) the buttons and playlists left pair in order; more buttons than playlists, the ones showing no
    runtime and not a Play All if that evens them, else the ones nearest the anchor at the page's start or end (The
    Sorcerer's Apprentice's Timon & Pumbaa, no runtime, before its Info button), else left unpaired. A button so
    paired whose runtime is off its playlist's kept (the menu's slip: Toy Story 2's "Sneak Peek: The Characters"
    shows 4:00, its 309 runs 3:13, as the user timed it), unless it fits another of the list's playlists no button
    of its own bears out (two titles' places switched, the code's order in doubt): left unpaired. A playlist with no
    button left: None. No runtimes on the page at all: _in_order's, None if it pairs none."""
    n, m = len(buttons), len(playlists)
    timed = sum(1 for b in buttons if b[1] is not None)
    if not timed:
        return _in_order(buttons, playlists) or None
    chain, sure = _align(buttons, playlists, lengths)
    if not chain or 2 * sure < timed:
        return None
    pairs, marks = [], [(-1, -1)] + chain + [(n, m)]
    for (i0, j0), (i1, j1) in zip(marks, marks[1:]):
        if i1 < n:
            pairs.append((i1, j1))
        left = list(range(j0 + 1, j1))
        if not left:
            continue
        rows = list(range(i0 + 1, i1))
        if len(rows) > len(left):
            bare = [r for r in rows if buttons[r][1] is None and not re.fullmatch(r"(?i)play\s*all", buttons[r][0])]
            if len(bare) == len(left):
                rows = bare
            elif i0 < 0:
                rows = rows[-len(left):]
            elif i1 == n:
                rows = rows[:len(left)]
            else:
                continue                                # (which buttons are its playlists' unclear: unnamed)
        if len(rows) < len(left):
            return None
        pairs.extend(zip(rows, left))
    borne = {j for i, j in pairs if _fits(buttons[i], playlists[j], lengths)}
    return sorted((i, j) for i, j in pairs if buttons[i][1] is None or j in borne or
                  not any(_fits(buttons[i], playlists[o], lengths) for o in range(m) if o != j and o not in borne))


def _align(buttons, playlists, lengths):
    """A page's buttons ([(words, runtime)]) to its order list's playlists, in order: ([(button, playlist)], how
    sure). The buttons whose runtime fits a playlist's length (CODE_TIME_FIT), the most such in order; of those, runs
    of two or more a button's place and its playlist's place keep the same distance apart (a page starting with a
    Play All its list leaves out: Toy Story 2's Publicity; a section's heading moving the rest down one: its Design
    page's Galleries, 3-D Visualization and Colour), each with every button between its first and last (a runtime
    misread or off: Pinocchio's "(2:5)", Jessie's Gag's 1:00 for 1:10), the last run to the end where one button
    and one playlist are left (Baseball Woody's 0:19 for 22 s). How sure: the fits in those runs."""
    n, m = len(buttons), len(playlists)
    pairs = _fit_chain(buttons, playlists, lengths)
    runs = []                                           # (fits a place apart the same: [gap, first row, last row, fits])
    for i, j in pairs:
        if runs and runs[-1][0] == i - j:
            runs[-1][2], runs[-1][3] = i, runs[-1][3] + 1
        else:
            runs.append([i - j, i, i, 1])
    kept = []
    for run in runs:
        if run[3] < 2:
            continue                                    # (one fit alone: a runtime alike by chance)
        if kept and kept[-1][0] == run[0]:
            kept[-1][2], kept[-1][3] = run[2], kept[-1][3] + run[3]
        else:
            kept.append(run)
    if kept and kept[-1][2] + 1 == n - 1 and kept[-1][2] + 1 - kept[-1][0] == m - 1:
        kept[-1][2] += 1                                # (the last button the last playlist, the one left on both)
    return [(i, i - gap) for gap, first, last, _n in kept for i in range(first, last + 1) if 0 <= i - gap < m], \
        sum(run[3] for run in kept)


def _menu_jar(jar, jars):
    """The menu's own jar among a disc's (jars, under jar): the one whose code names the most button pictures, as
    (its file, pictures, fields, methods) (_code_sheets'); None when none names any. Each jar's class names its own,
    shortened -- "bm" one class in Guardians of the Galaxy's menu, another in its BD-Live jar: taken together, one
    stood for both."""
    from . import bdjclass
    best = None
    for f in jars:
        methods = bdjclass.jar_methods(os.path.join(jar, f))
        pictures, fields = _code_sheets(methods)
        if pictures and (best is None or len(pictures) > len(best[1])):
            best = (f, pictures, fields, methods)
    return best


def _acting_cases(calls):
    """Each class's switch cases that do something -- call, push a number or read a field: {class: {case}}. They're
    buttons, never a section's heading, whatever they do (opening a page, playing the film a way: Robin Hood's
    "Disney Song Selection", "Sing Along With The Movie")."""
    acting = {}
    for cls, _name, seq in calls:
        case = None
        for kind, v in seq:
            if kind == "case":
                case = v
            elif isinstance(case, int) and kind in ("call", "int", "get"):
                acting.setdefault(_class_name(cls), set()).add(case)
    return acting


def _order_lists(calls, methods, vams, lengths, controllers):
    """The code's lists of extras' playlists, each once, in its order: (lists, owners, keyed). lists: each a list
    of playlist numbers -- a button switch's (_code_switches, each button its own playlist: keyed, {its place in the
    list: the button's place}), then a method that only lists numbers, two or more of them extras' and not a
    switch's own; owners: the class each is in. Example: Toy Story's Sneak Peeks switch, a playlist two buttons play
    (its Play All starting the reel at the first, then the first's own button) keyed to the later one."""
    lists, owners, keyed, switched = [], [], {}, {}
    for cls, plays, copies in _code_switches(calls, vams, lengths.get, controllers):
        nums = sorted(set(plays.values()), key=lambda n: min(c for c, p in plays.items() if p == n))
        switched.setdefault(cls, set()).update(nums, *copies.values())
        if nums not in lists:
            keyed[len(lists)] = {nums.index(p): c for c, p in sorted(plays.items())}
            lists.append(nums)
            owners.append(cls)
    for cls, _name, seq in methods:
        seq = [x for x in seq if x[0] not in ("get", "put")]
        if len(seq) >= 2 and all(k == "int" for k, _ in seq):
            nums = list(dict.fromkeys(v for _, v in seq if v in vams))
            # (the switch's own playlists, as a list of numbers: its buttons known already -- Aladdin's fn, "730, 731")
            if set(nums) <= switched.get(_class_name(cls), set()):
                continue
            if len(nums) >= 2 and len(nums) >= len(seq) - 2 and nums not in lists:
                lists.append(nums)
                owners.append(_class_name(cls))
    return lists, owners, keyed


class _ButtonWords:
    """A menu's button pictures read on demand (read: a picture to its words), each once: words(name) -> (words, the
    runtime in them: _runtime_words), ("", None) for no picture; each picture's piece kept in cut."""

    def __init__(self, jar, pictures, read):
        self.jar, self.pictures, self.read = jar, pictures, read
        self.sheets, self.said, self.cut = {}, {}, {}

    def __call__(self, name):
        if name is None:
            return "", None
        if name not in self.said:
            sheet, x, y, w, h = self.pictures[name]
            piece = _sheet_piece(self.sheets, os.path.join(self.jar, *_sheet_folder(self.jar, sheet)),
                                 (x, y, x + w, y + h))
            text = ""
            if piece is not None:
                self.cut[name] = piece
                text = self.read(piece.resize((w * READ_SCALE, h * READ_SCALE))) or ""
            self.said[name] = _runtime_words(text)
        return self.said[name]


def _shown(words, page):
    """A page's buttons as read, [(words, runtime)] (page: _code_pages' (class, rows, panels)); a button showing no
    runtime takes its panel's."""
    _cls, rows, panels = page
    out = []
    for i, name in enumerate(rows):
        said = words(name)
        if said[1] is None and i in panels:
            said = (said[0], words(panels[i])[1])
        out.append(said)
    return out


def _fit(page, nums, openers, shown, lengths, by_code=False):
    """A page's buttons paired with a list's playlists, less the buttons opening other pages (never a playlist: The
    Sorcerer's Apprentice's "Deleted Scenes" among its extras): by runtimes and order (_align: (pairs, how sure)),
    or by place, the runtimes a check (by_code, _by_code: pairs, None where they say the page isn't the list's).
    Pairs: [(button's place, list's place)]."""
    keep = [i for i in range(len(page[1])) if (page[0], i) not in set(openers.values())]
    said = [shown[i] for i in keep]
    if by_code:
        pairs = _by_code(said, nums, lengths)
        return None if pairs is None else [(keep[i], j) for i, j in pairs]
    pairs, sure = _align(said, nums, lengths)
    return [(keep[i], j) for i, j in pairs], sure


def _pair_by_code(lists, owners, keyed, linked, at, pages, fit):
    """Each list the code ties to its page (linked: owner -> page; at: page -> its index) paired with it: a switch's
    by each button's own playlist, the code's word; any other by place, its runtimes the check (fit, by_code). A
    page they don't bear out left unnamed, its list not tried elsewhere either. (chosen, dropped): chosen [(list,
    page, pairs)], dropped the lists given up."""
    chosen, dropped = [], set()
    for li, nums in enumerate(lists):
        k = at.get(linked.get(owners[li]))
        if k is None:
            continue
        if li in keyed:
            pairs = sorted((b, j) for j, b in keyed[li].items() if b < len(pages[k]))
            if pairs:
                chosen.append((li, k, pairs))
            else:
                dropped.add(li)
            continue
        pairs = fit(k, nums, by_code=True)
        if pairs is None:
            dropped.add(li)
            continue
        chosen.append((li, k, pairs))
    return chosen, dropped


def _pair_by_runtimes(lists, pages, keyed, chosen, dropped, fit):
    """The lists the code doesn't tie to a page, each tried on every page still free, the surest pairings first
    (at least 2 runtimes alike, or all of a shorter list's): [(list, page, pairs)], to add to chosen. A pairing as
    sure as another of the same list or page is left out, and a switch playing one playlist alone never pairs
    here (never a runtime alike by chance). A list fits its own page best, another's only by chance: Toy Story 2's
    Production list, six runtimes, over its Sneak Peeks list's three."""
    lists_done, pages_done = {li for li, _k, _p in chosen} | dropped, {k for _li, k, _p in chosen}
    tried = []
    for li, nums in enumerate(lists):
        for k, _page in enumerate(pages):
            if li in lists_done or k in pages_done or li in keyed and len(nums) == 1:
                continue
            pairs, sure = fit(k, nums)
            if sure >= min(2, len(nums)):
                tried.append((sure, li, k, pairs))
    tried.sort(key=lambda t: -t[0])
    out = []
    for score, li, k, pairs in tried:
        if li in lists_done or k in pages_done:
            continue
        if any(s2 == score and (l2 == li) != (k2 == k) and l2 not in lists_done and k2 not in pages_done
               for s2, l2, k2, _p in tried):
            continue
        lists_done.add(li)
        pages_done.add(k)
        out.append((li, k, pairs))
    return out


def _played_by_button(root, methods, calls, parents, found, at, words, vams):
    """Each button that plays a list per language (_code_played_lists: Finding Nemo's Sneak Peeks), by its words:
    {words: {language, None for the rest: [playlist number, ...]}}; a button read as nothing left out."""
    try:
        have = {int(f[:5]) for f in os.listdir(os.path.join(root, "BDMV", "PLAYLIST"))
                if f.lower().endswith(".mpls") and f[:5].isdigit()}
    except OSError:
        have = set()
    fields_of = dict(_language_list([m for m in methods if m[1] == "<clinit>"])[1])
    by_language = _language_lists(calls, fields_of, have, lone=vams)
    every = _code_controllers(calls, parents, {cls for cls, _rows, _panels in found}, every=True)[0]
    out = {}
    for (page, button), plays in _code_played_lists(calls, parents, every, by_language).items():
        k = at.get(page)
        rows = found[k][1] if k is not None else ()
        said = words(rows[button])[0] if k is not None and button < len(rows) else ""
        if said:
            out.setdefault(menus_nice(said), plays)
    return out


def _code_tree(found, openers, chosen, lists, roots, notes):
    """The menu as a tree (menutree): its pages, each button with its picture, the pages it opens (openers) and the
    playlist paired with it (chosen); its root the code's (roots) where it's a page; notes (menunotes.name_table's)
    on their titles. Never an action the code doesn't state."""
    from . import menutree
    tree = menutree.new("its menu's code")
    for cls, rows, _panels in found:
        for i, name in enumerate(rows):
            menutree.add_button(tree, cls, "%s/%d" % (cls, i), None, picture=name)
    for page, (by, i) in openers.items():
        button = "%s/%d" % (by, i)
        if button not in tree["buttons"]:
            menutree.add_button(tree, by, button, None)
        tree["buttons"][button]["action"] = tree["buttons"][button]["action"] or {"opens": page}
        menutree.add_page(tree, page)
    for li, k, pairs in chosen:
        for i, j in pairs:
            button = tree["buttons"]["%s/%d" % (found[k][0], i)]
            button["action"] = button["action"] or {"plays": lists[li][j], "chapter": None}
    menutree.find_root(tree, [p for p in roots if p in tree["pages"]] or None)
    for num, told in (notes or {}).items():
        for n in told:
            menutree.add_note(tree, num, n["text"], n["from"], n.get("section"))
    return tree


def _section_heads(shown, pairs, acting):
    """A page's section headings: buttons with words and no runtime, playing none of the list (pairs), not a
    button that acts (acting: a switch's cases that do something), each with a paired button between it and the
    next heading. Example: Toy Story 2's Design page, "GALLERIES", "3-D VISUALIZATION"."""
    playing = {i for i, _j in pairs}
    heads = [i for i in range(len(shown)) if i not in playing and shown[i][0] and shown[i][1] is None
             and any(r > i for r in playing) and i not in acting]
    return [i for i in heads if any(i < r < min([h for h in heads if h > i] or [len(shown)]) for r in playing)]


def code_names(root, extras, read, crops=None, played=None, trails=None, menu=None, notes=None):
    """Names for the extras of a menu whose table is in its code (code_table_film's): each page's button pictures
    (_code_pages: Toy Story 2's Toy Box page, Outtakes to Autographed Pictures) read (read: a picture to its words),
    lined up with the code's order lists -- a method listing only extras' playlists, in the page's order ("350 351
    352 353 354") -- by their runtimes (_align). Each list's page the one the code drives it with
    (_code_controllers), else the one its runtimes fit surest. ({playlist number: its button's words}, {playlist
    number: the words of the button opening its page}: _code_openers', "Sneak Peeks", "Deleted Scenes"). crops: a dict
    given, each paired playlist's button picture put in it, as read ({playlist number: the picture, over black}).
    played: a dict given, each button playing a list per language filled in (_code_played_lists: Finding Nemo's
    Sneak Peeks) -- {its words: {language, None for the rest: [playlist number, ...]}}. trails: a dict given, each
    paired playlist's way there from the main menu put in it, its buttons' words (menutree.trail: {playlist
    number: ["Bonus Features", "Featurettes"]}), where every button on the way is read. The pages, their links and
    the pairs made into a menu tree (menutree), each page's heading and each title's way worked out there; menu: a
    dict given, filled with that tree; notes, what the files say of each title beside its button (menunotes.name_table
    's), put in it."""
    from . import bdjclass, menus, menutree
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
    except OSError:
        return {}, {}
    best = _menu_jar(jar, jars)
    if best is None:
        return {}, {}
    f, pictures, fields, methods = best
    parents = bdjclass.jar_parents(os.path.join(jar, f))
    found = _code_pages(methods, fields)
    # (a call on a method only declared, as the version the disc's started xlet runs: Mulan's "al.d()", "fs.d")
    own = _code_dispatch(bdjclass.jar_methods(os.path.join(jar, f), calls=True, own=True), parents,
                         _bdjo_started(root), {cls for cls, _rows, _panels in found})
    calls = [(cls, name, [x for x in seq if x[0] not in ("oget", "oput")]) for cls, name, seq in own]
    vams = set(extras)
    playlist = playlists(root)
    lengths = {num: p["duration"] for num in vams if (p := playlist(num)) is not None and "duration" in p}
    acting = _acting_cases(calls)
    controllers, kept = _code_controllers(calls, parents, {cls for cls, _rows, _panels in found})
    lists, owners, keyed = _order_lists(calls, methods, vams, lengths, controllers)
    words = _ButtonWords(jar, pictures, read)
    pages = [rows for _cls, rows, _panels in found]
    labels = _page_labels(methods, fields, found)
    linked = {cls: page for cls, page in controllers.items() if cls in owners}
    at = {cls: k for k, (cls, _rows, _panels) in enumerate(found)}
    openers = _code_openers(calls, controllers, kept)
    built, roots = _code_links(own, controllers, {cls for cls, _rows, _panels in found})
    for page, way_in in built.items():
        openers.setdefault(page, way_in)
    # (a table of actions, each page's buttons' own: what each plays, the code's word, as a switch's is)
    acted, acted_ways, first, acting_rows = _code_actions(own, found, vams, parents)
    for page, rows_acting in acting_rows.items():
        acting[("actions", page)] = rows_acting           # (buttons, each: never a section's heading)
    for page, plays in acted.items():
        nums = list(dict.fromkeys(plays[r] for r in sorted(plays)))
        if nums not in lists:
            keyed[len(lists)] = {nums.index(p): r for r, p in sorted(plays.items())}
            lists.append(nums)
            owners.append(("actions", page))
            linked[("actions", page)] = page
    for page, way_in in acted_ways.items():
        openers.setdefault(page, way_in)
    if first:
        roots.append(first)
    if played is not None:
        for said, plays in _played_by_button(root, methods, calls, parents, found, at, words, vams).items():
            played.setdefault(said, plays)
    shown_of = {}

    def shown_at(k):
        """Page k's buttons as read (_shown), each page read once it's asked for."""
        if k not in shown_of:
            shown_of[k] = _shown(words, found[k])
        return shown_of[k]
    fit = lambda k, nums, by_code=False: _fit(found[k], nums, openers, shown_at(k), lengths, by_code)
    chosen, dropped = _pair_by_code(lists, owners, keyed, linked, at, pages, fit)
    chosen += _pair_by_runtimes(lists, pages, keyed, chosen, dropped, fit)
    tree = _code_tree(found, openers, chosen, lists, roots, notes)
    said_by = lambda name: words(name)[0]
    # (the way to each title read only where its trail is asked for: trails)
    places = menutree.title_places(tree, said_by if trails is not None else None)
    if menu is not None:
        menu.update(tree)
    out, under = {}, {}
    for li, k, pairs in chosen:
        heading = menutree.heading(tree, found[k][0], said_by)
        # (a page of sections, each under a heading, names its titles by it, the sections' own names alike: Woody
        # in both)
        heads = _section_heads(shown_at(k), pairs, acting.get(owners[li], ()) if li in keyed else ())
        # (what the page as a whole shows: a numbered list's numbers, misread or not, dropped; a "1" read "I")
        texts = menus.page_numbers([words(name)[0] for name in pages[k]])
        # (paired by runtimes, two of its list's alike: which is which not known -- Aladdin's 730 and 731, both 1:30:41,
        # the page's first button the film's, not the list's -- no name; a switch's buttons, the code's own word, are)
        tied = set() if li in keyed else {n for n in lists[li] for o in lists[li] if o != n and n in lengths and
                                         o in lengths and abs(lengths[n] - lengths[o]) <= 1.0}
        for i, j in pairs:
            if lists[li][j] in tied:
                continue
            # (the words that name what it plays: a setting's none, a part's with the label beside it -- Thor: The
            # Dark World's 00215 and 00211; test_a_settings_button_names_nothing_and_a_part_takes_its_label)
            text = button_words(texts[i], [words(n)[0] for n in labels.get(found[k][0], ())], heading, texts)
            above = [h for h in heads if h < i]
            if text and above and len(heads) >= 2:
                head = words(pages[k][above[-1]])[0]
                text = "%s: %s" % (head.title() if head.isupper() else head, text)
            if text and lists[li][j] not in out:
                out[lists[li][j]] = text
            if heading:
                under.setdefault(lists[li][j], heading)
            place = places.get(lists[li][j])
            if trails is not None and place and place["whole"]:
                # (its way from the main menu, every button on it read: "Bonus Features › Featurettes"; one not
                # known -- a main menu whose pictures aren't -- none, never a way with a step left out)
                trails.setdefault(lists[li][j], place["trail"])
            if crops is not None and words.cut.get(pages[k][i]) is not None:
                crops.setdefault(lists[li][j], words.cut[pages[k][i]])
    return out, under


def _in_order(buttons, playlists):
    """A page whose buttons show no runtimes, its list's playlists in order: [(button, playlist)], when the two are
    as many, or the page one more, a Play All first (Toy Story 2's Sneak Peeks); else []."""
    if any(b[1] is not None for b in buttons):
        return []
    lead = len(buttons) - len(playlists)
    if lead == 1 and re.fullmatch(r"(?i)play\s*all", buttons[0][0]) or lead == 0:
        return [(i + lead, i) for i in range(len(playlists))]
    return []


def _sheet_folder(jar, sheet):
    """Where under BDMV/JAR a picture sheet the code names lies ("GBR_ENComposite1.png": 00001/...)."""
    for at, _dirs, files in os.walk(jar):
        if sheet in files:
            return os.path.relpath(os.path.join(at, sheet), jar).split(os.sep)
    return [sheet]


def code_table_film(root, read=None, crops=None):
    """A film disc's titles as the table of playlists in its menu's code has them (code_table): (entries, texts),
    the shape of menu_project() and menu_texts(), for project_labels. The first "feature" the film (the rest its
    dubs, the scan's); each "vam" an extra; each "trailer" an ad; a vam whose playlist is only other extras' clips
    the menus' Play All (Toy Story 2's 378: 375, 376 and 377 back to back). Intros, warnings, cards, the menu: the
    scan's. Each extra named by its button (code_names: read, a picture to its words, reads them), or unnamed,
    yours to name. ([], {}) for another kind of disc."""
    from . import menunotes
    languages, audio = {}, {}
    rows = code_table(root, languages, audio)
    if not rows:
        return nothing_read(READER, N_log("no playlist table in its menu code")) or ([], {})
    pl_dir, pl = os.path.join(root, "BDMV", "PLAYLIST"), playlists(root)
    clips, length = playlist_readers(root, pl)
    feature = next(num for num, kind in rows if kind == CODE_FILM_ROLE)
    # (its language, "spoken", and the audio stream the menu plays it with, its number in the playlist: a dub's
    # own, by the menu's, to preview and rip it with)
    spoken = lambda num: dict({"spoken": languages[num]} if languages.get(num) else {},
                              **({"audio": audio[num]} if audio.get(num) else {}))
    seen = {feature}
    # (the film in each of the menu's other languages: the dubs, its title cards and dub credits theirs -- Toy
    # Story's "Hungarian", English pictures till its last half minute)
    versions = []
    for num, kind in rows:
        if kind == CODE_FILM_ROLE and num not in seen and languages.get(num):
            seen.add(num)
            versions.append(dict({"num": num, "language": languages[num]}, **spoken(num)))
    extras = []
    for num, role in rows:
        if num not in seen and (role in CODE_EXTRA_ROLES or role in CODE_AD_ROLES):
            seen.add(num)
            extras.append((num, role))
    named, unders, cut, played, trails = {}, {}, {}, {}, {}
    # (what its code says of each title beside its button: its table of names, where it has one -- Thor: The Dark
    # World's; a reading's check, never its name)
    notes = menunotes.name_table(root)
    if read:
        try:
            named, unders = code_names(root, [num for num, role in extras if role in CODE_EXTRA_ROLES], read, cut,
                                       played, trails, notes=notes)
        except (OSError, ValueError, struct.error, IndexError):
            named, unders, cut, played, trails = {}, {}, {}, {}, {}
    if crops is not None:                               # (each title's button picture: "00251.mpls")
        crops.update(("%05d.mpls" % num, image) for num, image in cut.items())
    played_ads = _played_ads(played, languages.get(feature), clips, [num for num, _kind in rows], pl)
    ready = []
    for num, entry in played_ads.items():
        if num not in seen or num in {n for n, _role in extras}:
            seen.add(num)
            ready.append(entry)
    titles = [dict({"num": num, "kind": "ad" if role in CODE_AD_ROLES else "extra", "words": named.get(num),
                    "under": unders.get(num), "notes": [n["text"] for n in notes.get(num, ())]},
                   **({"trail": trails[num]} if trails.get(num) else {}))
              for num, role in extras if num not in played_ads]
    titles = language_copies(titles, pl_dir, languages.get(feature), pl)
    # (the menu's own: its logo, a warning, a card, its set-up pictures -- Toy Story's "maximizerGamma", five minutes
    # of a test pattern -- by the table's own word for it; or a role it has no word for, where it names its extras'
    # -- not one of them: Finding Nemo's audio set-up, 307 to 310, roles 38 and 39 of its numbered table)
    named_extras = any(role in CODE_EXTRA_ROLES for _num, role in rows)
    machinery = [(num, role) for num, role in rows if num not in seen and role != CODE_FILM_ROLE
                 and (named_extras or not re.fullmatch(r"role\d+", role))]
    return model_entries({"film": dict({"num": feature}, **spoken(feature)), "versions": versions, "ready": ready,
                          "titles": titles, "machinery": machinery}, clips, length=length,
                         pieces=playlist_pieces(root, pl))
