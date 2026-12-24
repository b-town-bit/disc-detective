"""A menu named in streams.xml's notes, its button pictures on sprite sheets in the code's order (Enchanted's
Blu-ray): pages, buttons, what each plays or opens on the menu tree, and each playlist's name (streams_film)."""
import os
import re

from .bdfiles import _class_name, _jar_calls, _plain_text, content_files, nothing_read, pages_made
from .bdmodel import _page_setting, _words_of, model_entries, playlist_pieces, playlist_readers, playlists
from .bdsheets import _sheet_piece
from .i18n import N_log

READER = N_log("a menu template's notes")


_STREAM_NAMED_RE = re.compile(r"<(\w+)>\s*(\d{5})\s*</\1>[ \t]*<!--(.*?)-->")


def _streams_files(root):
    """Each streams.xml under BDMV/JAR, its text with what's commented out left out but the authors' notes on a
    line's end kept ("<DS_1>00008</DS_1><!-- Lock Hair -->"): [(its path under JAR, text)]."""
    jar = os.path.join(root, "BDMV", "JAR")
    out = []
    for rel in content_files(root):
        if rel.rsplit("/", 1)[-1].lower() != "streams.xml":
            continue
        try:
            with open(os.path.join(jar, rel), "rb") as fh:
                text = fh.read().decode("utf-8", "disc_detective_cp1252").lstrip("﻿")
        except OSError:
            continue
        # (a comment holding a tag is something switched off -- "<!-- <start>00100</start> -->" -- not a note)
        out.append((rel, re.sub(r"<!--(?:(?!-->).)*<(?:(?!-->).)*-->", "", text, flags=re.S)))
    return out


MENU_PAGE_RE = re.compile(r"(Menu\w+)\.xml")     # a streams.xml menu's page file: MenuDeleted.xml


MENU_PAGE_PREFIX = "Menu"                          # its pages' names start so; the rest names the page (Deleted)


SPRITE_INDEX_FIELDS = 5                            # a sprite index line: name, x, y, w, h


STRING_APPEND_INT = "java.lang.StringBuffer.append(I)Ljava/lang/StringBuffer;"


KEY_APPEND_REACH = 3                               # ops after a key's prefix its button's number is appended within


def _streams_menu_folder(base, text):
    """The folder of a streams.xml menu's pages (base: streams.xml's folder; text: its text): the language folder
    of the film's first audio ("engPCM": eng), else the first folder holding Menu*.xml pages; None without one."""
    try:
        langs = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)) and
                       any(MENU_PAGE_RE.fullmatch(f) for f in os.listdir(os.path.join(base, d))))
    except OSError:
        return None
    if not langs:
        return None
    first = re.search(r"<audio-streams>\s*([a-z]{3})", text)
    return os.path.join(base, first.group(1) if first and first.group(1) in langs else langs[0])


def _sprite_spots(folder):
    """Each picture on the folder's sprite sheets, by its index files (Eng1.txt beside Eng1.png: "name,x,y,w,h"):
    {picture name: (sheet path, (left, top, right, bottom))}, its first place kept; empty boxes left out."""
    spots = {}
    for f in sorted(os.listdir(folder)):
        sheet = os.path.join(folder, f[:-len(".txt")] + ".png")
        if not f.lower().endswith(".txt") or not os.path.exists(sheet):
            continue
        for line in _plain_text(os.path.join(folder, f)).splitlines():
            parts = [x.strip() for x in line.split(",")]
            if len(parts) != SPRITE_INDEX_FIELDS or not all(x.isdigit() for x in parts[1:]):
                continue
            x, y, w, h = map(int, parts[1:])
            if w and h:
                spots.setdefault(parts[0], (sheet, (x, y, x + w, y + h)))
    return spots


def _streams_pages(folder):
    """The folder's pages: {page name: [(widget id, its picture's name or None)]}, each page's buttons its biggest
    widget group's, in order; switched-off (commented) widgets left out, a file that isn't XML skipped."""
    import xml.etree.ElementTree as ET
    pages = {}
    for f in sorted(os.listdir(folder)):
        m = MENU_PAGE_RE.fullmatch(f)
        if not m:
            continue
        body = re.sub(r"<!--.*?-->", "", _plain_text(os.path.join(folder, f)), flags=re.S)
        try:
            doc = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", body.strip()))
        except ET.ParseError:
            continue
        group = max(doc.iter("group"), key=lambda g: len(g.findall("widget")), default=None)
        widgets = group.findall("widget") if group is not None else []
        if widgets:
            pages[m.group(1)] = [(w.get("id"), _widget_picture(w)) for w in widgets]
    return pages


def _widget_picture(widget):
    """A widget's picture's name (its first <ref>), or None."""
    ref = widget.find(".//ref")
    return (ref.text or "").strip() if ref is not None else None


def _picture_words(name):
    """The words of a picture's name, its file ending left off: "X_tmt3_en_credits_nor.png" -> {"x", "tmt",
    "credits", "nor"} (_words_of)."""
    return _words_of(re.sub(r"\.\w+$", "", name or ""))


def _case_keys(seq, keys, count):
    """Buttons a page's switch plays by key: {button: key} -- a case (its button, below count) naming a key."""
    out, case = {}, None
    for kind, v in seq:
        if kind == "case":
            case = v
        elif kind == "str" and v in keys and isinstance(case, int) and case < count:
            out.setdefault(case, v)
    return out


def _numbered_keys(seq, keys, count):
    """Buttons played by a key's prefix and the button's number ("DS_" + n): {button: key}, for each button below
    count whose key the menu has."""
    out = {}
    for k, (kind, v) in enumerate(seq[:-1]):
        if kind == "str" and v.endswith("_") and ("call", STRING_APPEND_INT) in seq[k + 1:k + 1 + KEY_APPEND_REACH]:
            out.update({i: v + str(i) for i in range(count) if v + str(i) in keys and i not in out})
    return out


def _lone_key(seq, keys, notes, buttons):
    """A page with no switch naming one key alone: {button: key} for the one button whose picture's name shares a
    word with the key's note (D-Files' "credits": "DFiles Credits"); {} otherwise."""
    if any(kind == "case" for kind, _v in seq):
        return {}
    named = {v for kind, v in seq if kind == "str" and v in keys}
    if len(named) != 1:
        return {}
    key = named.pop()
    hits = [i for i, (_wid, pic) in enumerate(buttons) if _picture_words(pic) & _words_of(notes.get(key, ""))]
    return {hits[0]: key} if len(hits) == 1 else {}


def _streams_plays(calls, pages, keys, notes):
    """What each button plays, as the menu's code says: {(page, button): playlist}. Each page's class is the one
    made with its name; its code links a button to an added-value key by a switch's case (_case_keys), a prefix and
    the button's number (_numbered_keys), or one key alone (_lone_key). A link the code doesn't make is left out."""
    made = pages_made(calls, pages)
    plays = {}
    for cls, _meth, seq in calls:
        page = made.get(_class_name(cls))
        if not page:
            continue
        count = len(pages[page])
        for found in (_case_keys(seq, keys, count), _numbered_keys(seq, keys, count),
                      _lone_key(seq, keys, notes, pages[page])):
            for i, key in found.items():
                plays.setdefault((page, i), int(keys[key]))
    return plays


def _page_word(page):
    """A streams.xml menu page's own word, lower case: "MenuDFiles" -> "dfiles"."""
    return page[len(MENU_PAGE_PREFIX):].lower()


def _streams_opens(pages, page, i):
    """The page a button opens by naming it: its widget id, or a word of its picture's name, that is another
    page's own word ("bonus" -> MenuBonus, "ENCH_tmt2_en_dFiles_nor.png" -> MenuDFiles); None."""
    wid, pic = pages[page][i]
    said = {t.lower() for t in re.split(r"[_.]", pic or "")} | ({wid.lower()} if wid and wid != pic else set())
    return next((p for p in pages if p != page and _page_word(p) in said), None)


def _streams_action(pages, plays, page, i):
    """A button's action in menutree's form: what the code says it plays, else the page it names, else the setting
    its page is named for; None when nothing says."""
    if (page, i) in plays:
        return {"plays": plays[(page, i)], "chapter": None}
    to = _streams_opens(pages, page, i)
    if to:
        return {"opens": to}
    setting = _page_setting(_page_word(page))
    return {"sets": setting} if setting else None


def _streams_tree(root):
    """A streams.xml menu's pages as a menu tree (menutree), or None without Menu*.xml pages beside it.

    Pages and buttons: _streams_pages, in the film's language (_streams_menu_folder); pictures off the sprite
    sheets (_sprite_spots). A button plays what the code links it to (_streams_plays), else opens the page it
    names (_streams_opens), else, on a page named for a setting, sets it (_page_setting); any other button's
    action is unknown (None), never guessed. The root is the first page the code makes. Its "spellings": the
    words its files spell out (notes', pictures' and pages' names), to put readings right by.

    Example: Enchanted's Blu-ray, MenuDeleted's buttons playing DS_0 .. DS_6 ("DS_" + n)."""
    from . import menutree
    for rel, text in _streams_files(root):
        added = re.search(r"<added-value>(.*?)</added-value>", text, re.S)
        if not added:
            continue
        keys = dict(re.findall(r"<(\w+)>\s*(\d{5})\s*</\1>", added.group(1)))
        notes = {k: n for k, _num, n in _STREAM_NAMED_RE.findall(added.group(1))}
        folder = _streams_menu_folder(os.path.join(root, "BDMV", "JAR", os.path.dirname(rel)), text) if keys else None
        pages = _streams_pages(folder) if folder else {}
        if not pages:
            continue
        calls = _jar_calls(root)
        plays = _streams_plays(calls, pages, keys, notes)
        spots, sheets = _sprite_spots(folder), {}
        tree = menutree.new("its menu template's files")
        for page, buttons in pages.items():
            menutree.add_page(tree, page)
            for i, (_wid, pic) in enumerate(buttons):
                act = _streams_action(pages, plays, page, i)
                picture = _sheet_piece(sheets, *spots[pic]) if pic in spots else None
                menutree.add_button(tree, page, "%s/%d" % (page, i), act, picture=picture)
        order = list(pages_made(calls, pages).values())
        tree["root"] = order[0] if order else menutree.find_root(tree)
        for code, note in notes.items():
            if keys.get(code):
                menutree.add_note(tree, int(keys[code]), note.strip(), "authors' note")
        tree["spellings"] = sorted(set().union(
            *(_words_of(n) for n in notes.values()), *(_words_of(p) for p in pages),
            *(_picture_words(pic) | _words_of(wid or "") for buttons in pages.values() for wid, pic in buttons)))
        return tree
    return None


def streams_film(root, read=None, crops=None):
    """A film disc's titles as a menu template's streams.xml has them (Enchanted's Blu-ray: no template.xml or
    dictionary.txt to give its buttons' words): (entries, texts), the shape of menu_project() and menu_texts(), for
    project_labels. <feature> is the film; each video under <added-value> with its authors' note beside it
    ("<DS_1>00008</DS_1><!-- Lock Hair -->") an extra, named by its button's words as read (read), its way from the
    main menu by the menu tree (_streams_tree). The notes are never a name: only words, with the pages' and
    pictures' names, to put readings right by (the disc's own dictionary). An extra with no button: yours to name.
    No running time (seconds None). ([], {}) for another kind of disc, or one whose notes say nothing.
    read(image, own=()): a button picture's words, handed the words the disc's files spell (own).

    Example: Enchanted's 00012 (note "Nathaniel"): its button "5. Nathaniel's Revelation"."""
    titles, seen = [], set()
    feature = None
    files = _streams_files(root)
    for _rel, text in files:
        added = re.search(r"<added-value>(.*?)</added-value>", text, re.S)
        named = _STREAM_NAMED_RE.findall(added.group(1)) if added else []
        if not named:
            continue
        m = re.search(r"<feature>\s*(\d{5})\s*</feature>", text)
        if m and not feature:
            feature = int(m.group(1))
        for _code, num, note in named:
            if int(num) in seen or not note.strip() or int(num) == feature:
                continue
            seen.add(int(num))
            titles.append({"num": int(num), "kind": "extra"})
    if not titles:
        # (notes are optional: Spider-Man's streams.xml has none, its template reader names its titles)
        return nothing_read(READER, N_log("its streams.xml has no notes beside its videos") if files else
                            N_log("no streams.xml")) or ([], {})
    from . import menutree
    tree = _streams_tree(root)
    own_read = (lambda image: read(image, tree["spellings"])) if tree and read else None
    if tree:
        # (each title's button picture, read for its name and shown in Edit titles; its way from the main menu, by
        # its buttons' words: "Bonus Features > Deleted Scenes")
        places = menutree.title_places(tree, own_read)
        for t in titles:
            t["notes"] = menutree.notes(tree, t["num"])
            place = places.get(t["num"])
            if place:
                t["picture"] = place["picture"]
                if own_read:
                    t["trail"] = place["trail"]
    pl = playlists(root)
    clips, length = playlist_readers(root, pl)
    return model_entries({"film": {"num": feature} if feature else None, "titles": titles}, clips, own_read, crops,
                         length=length, pieces=playlist_pieces(root, pl))
