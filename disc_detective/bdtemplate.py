"""A menu template kept in plain text files (Spider-Man's Blu-ray: streams.xml, template.xml and
dictionary.txt in a JAR folder), found by its files' shape, not by whose it is: its pages, buttons and their words on
the menu tree, each playlist named from it (template_film)."""
import os
import re

from .bdfiles import TEMPLATE_FILES, _plain_text, _template_folder, nothing_read
from .bdmodel import model_entries, playlist_pieces, playlist_readers, playlists
from .i18n import N_log

READER = N_log("a menu template")


def _dictionary(path):
    """dictionary.txt: {key: its English text} (the column headed eng, else the first after the keys)."""
    import csv
    import io
    rows = list(csv.reader(io.StringIO(_plain_text(path)), delimiter="\t"))
    if not rows:
        return {}
    head = [h.strip().lower() for h in rows[0]]
    col = next((i for i, h in enumerate(head) if i and h in ("eng", "en", "english")), 1)
    return {r[0].strip(): " ".join(r[col].split()) for r in rows[1:] if len(r) > col and r[0].strip() and r[col].strip()}


def _children(block):
    """A template block's elements without attributes (a language's own lists, menu-language="jpn", left
    out): [(tag, inside)], in order."""
    return re.findall(r"<(\w+)>(.*?)</\1>", block, re.S)


def template_film(root):
    """A film disc's titles as a menu template's plain text files have them (Spider-Man's Blu-ray): (entries,
    texts), the shape of menu_project() and menu_texts(), for project_labels. streams.xml names each video's
    playlist (<feature>, and <added-value>: "<behind_3>00308</behind_3>"); template.xml each page's buttons,
    their texts' keys (<button-text>) and, in the same order, what each does (<button>: "#behind_3" plays that
    video, "AV_2" opens the page of that name under <menus>); dictionary.txt each key's words ("SPIDER
    WRANGLER"). Each entry carries the words of the button that opens its page ("under": "Behind the Scenes
    of Spider-Man", menutree.heading); no running time (seconds None). ([], {}) for another kind of disc.
    The pages and buttons: its menu tree (_template_tree); the titles each button with words playing a video, in
    the menu's order, the film left out, each with its way from the main menu ("trail": ["Special Features",
    "TV Spots"]) where the tree has one."""
    from . import menutree
    got = _template_tree(root)
    if not got:
        return [], {}
    tree, feature = got
    places = menutree.title_places(tree)      # (each title's way from the main menu: "Special Features › ...")
    titles = []
    for num, buttons in menutree.played(tree).items():
        said = [b for b in buttons if tree["buttons"][b]["words"]]
        if num == feature or not said:
            continue
        btn = tree["buttons"][said[0]]
        play_all = bool(re.fullmatch(r"play\s*all", btn["words"], re.I))
        # (under: the words of the button opening its page, the shared heading's -- before 2026-12-14 the reader's own
        # walk, which took a wordless opener's from the page above it; no disc seen has one)
        titles.append({"num": num, "kind": "extra", "words": btn["words"],
                       "under": menutree.heading(tree, btn["page"]) or "", "whole": play_all, "text_whole": True,
                       "name": ("SF_Play_All_" if play_all else "SF_") + btn["video"],
                       **({"trail": places[num]["trail"]} if places.get(num, {}).get("trail") else {})})
    pl = playlists(root)
    clips, length = playlist_readers(root, pl)
    return model_entries({"film": {"num": feature}, "titles": titles}, clips, length=length,
                         pieces=playlist_pieces(root, pl))


TEMPLATE_DEPTH = 6        # (pages nested deeper than this under <menus> not followed: a loop's guard)


def _template_tree(root):
    """A menu template's pages as a menu tree (menutree), with its film's playlist number: (tree, feature), or None
    without the template's files or a <feature>. Each page of template.xml with button words a page (a top one by
    its tag, "root" the main menu; one under a page's <menus> by its path, "special_features/AV_2"); its buttons
    in order, each with its words (dictionary.txt, by its <button-text> key) and, where its <button> list says, what
    it does: "#behind_3" plays that video (streams.xml), "AV_2" opens that subpage. A page with no <button> list
    (the main menu's, fixed by the framework): its buttons' words, each opening the top page its key names
    (_template_link), any other no action. A button playing a video keeps its video's key ("video"). Never guesses
    an action the files don't state.

    Example: Spider-Man's special_features, its 8th button "Behind the Scenes of Spider-Man" opening
    special_features/AV_2."""
    from . import menus, menutree
    folder = _template_folder(root)
    if not folder:
        return nothing_read(READER, N_log("no streams.xml, template.xml and dictionary.txt together"))
    try:
        streams, template = (_plain_text(os.path.join(folder, n)) for n in TEMPLATE_FILES[:2])
        words = _dictionary(os.path.join(folder, "dictionary.txt"))
    except (OSError, UnicodeError):
        return nothing_read(READER, N_log("its template files couldn't be read"), theirs=True)
    feature = re.search(r"<feature>\s*(\d{5})\s*</feature>", streams)
    if not feature:
        return nothing_read(READER, N_log("streams.xml names no <feature>"), theirs=True)
    added = re.search(r"<added-value>(.*?)</added-value>", streams, re.S)
    videos = {k: int(v) for k, v in re.findall(r"<(\w+)>\s*(\d{5})\s*</\1>", added.group(1))} if added else {}
    tree = menutree.new("its menu template's files")

    def walk(page, block, depth=0):
        """Add a template page (block: its XML) and its subpages under <menus> to the tree, each once: its buttons
        in order, each with its words and the link its <button> list states."""
        subs = re.search(r"<menus>(.*)</menus>", block, re.S)
        own = block[:subs.start()] + block[subs.end():] if subs else block
        pages = dict(_children(subs.group(1))) if subs else {}
        keys = re.search(r"<button-text>([^<]*)</button-text>", own)
        does = re.search(r"<button>([^<]*)</button>", own)
        if page in tree["pages"]:
            return
        menutree.add_page(tree, page)       # (one with no button words a page all the same: Spider-Man's trivia GAME)
        if not keys:
            return
        acts = [a.strip() for a in does.group(1).split(",")] if does else []
        for i, key in enumerate(k.strip() for k in keys.group(1).split(",")):
            act = acts[i] if i < len(acts) else None
            said = menus.nice_name(words.get(key) or "") or None
            button = "%s/%d" % (page, i)
            if act and act.startswith("#") and act[1:] in videos:
                menutree.add_button(tree, page, button, {"plays": videos[act[1:]], "chapter": None},
                                    words=said)["video"] = act[1:]
            elif act in pages and depth < TEMPLATE_DEPTH:
                sub = "%s/%s" % (page, act)
                menutree.add_button(tree, page, button, {"opens": sub}, words=said)
                walk(sub, pages[act], depth + 1)       # (its buttons next, in the menu's order)
            else:
                btn = menutree.add_button(tree, page, button, None, words=said)
                if not does:
                    btn["key"] = key        # (a framework's fixed button: linked by its key below, _template_link)
    for _tag, block in _children(re.sub(r"^\s*<\?xml[^>]*\?>", "", template.strip())):
        for tag, page in _children(block) or [(None, block)]:
            if "<button-text>" in page:
                walk(tag, page)
    _template_link(tree)
    tree["root"] = "root" if "root" in tree["pages"] else None
    return tree, int(feature.group(1))


def _template_link(tree):
    """A menu template's fixed buttons -- a page with no <button> list, its buttons the framework's (Spider-Man's main
    menu: Play Movie, Main Menu, Languages, Scene Selections, Special Features) -- each opening the top page its
    key names, where one does: "Special Features" special_features, "Languages" language (a last "s" either way).
    Any other left with no action (Play Movie's, Scene Selections' are the framework's own). Since 2026-12-14
    (test_a_menu_templates_fixed_buttons_open_the_pages_their_keys_name)."""
    tops = {p for p in tree["pages"] if "/" not in p}
    for btn in tree["buttons"].values():
        if btn["action"] is not None or "key" not in btn:
            continue
        name = re.sub(r"\W+", "_", btn["key"].lower()).strip("_")
        page = next((x for x in (name, name[:-1] if name.endswith("s") else name + "s") if x in tops), None)
        if page and page != btn["page"]:
            btn["action"] = {"opens": page}
