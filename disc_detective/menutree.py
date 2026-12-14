"""A disc's menus as one tree, whatever reads them (decided 2026-12-09, ROADMAP "Menu tree as the shared target"):
its pages, each with its buttons, each button with its picture and what it does. Each reader fills in what its
disc's files state (an XML layout all of it; a code table pages, buttons, pictures and some actions); what follows
from the tree -- the way to each page and title, a title's heading -- is worked out here, once, for every disc.

The form (plain dicts, so it saves and logs as JSON):

    {"source": the reader that filled it ("its menu's XML layout"),
     "root": the main menu's page id,
     "pages": {page id: {"name": its heading's words or None, "buttons": [button id, ...]}},
     "buttons": {button id: {"page": page id, "picture": a picture (PIL, or the reader's own key to one: read
                                                    turns it into words) or None, "words": its words or None,
                             "action": {"plays": playlist number, "chapter": n or None}
                                     | {"opens": page id}
                                     | {"sets": "audio" | "subtitles" | "language" | ...}
                                     | {"does": "other"}}}},
     "notes": {playlist number: [{"from": what said it ("authors' note", "name table"), "text": its words as
                                  the files have them, "section": the kind the files give it, or None}]}}

"notes" is optional: what the disc's files say of a title beside its button (Enchanted's streams.xml comments,
Thor: The Dark World's table of names), never its name -- a reading's spelling and letter case put right by them
(menunotes.hinted). A reader may keep its own keys beside these (the streams.xml reader's "own_words"); nothing
here reads them.
"""

from collections import deque


def new(source):
    """An empty tree, filled by source (a reader's name)."""
    return {"source": source, "root": None, "pages": {}, "buttons": {}}


def add_page(tree, page, name=None):
    """A page (its id), once; its name kept where given."""
    p = tree["pages"].setdefault(page, {"name": None, "buttons": []})
    if name and not p["name"]:
        p["name"] = name
    return p


def add_button(tree, page, button, action, picture=None, words=None):
    """A button on a page (its id unique in the tree), what it does (action: see the form), its picture, its words."""
    add_page(tree, page)["buttons"].append(button)
    tree["buttons"][button] = {"page": page, "picture": picture, "words": words, "action": action}
    return tree["buttons"][button]


def add_note(tree, playlist, text, said_by, section=None):
    """A note on a playlist (see the form's "notes"): what said_by (the files' part) says of it, once."""
    note = {"from": said_by, "text": text, "section": section}
    have = tree.setdefault("notes", {}).setdefault(playlist, [])
    if text and note not in have:
        have.append(note)


def notes(tree, playlist):
    """A playlist's notes' words, as the files have them ([] for none)."""
    return [n["text"] for n in ((tree or {}).get("notes") or {}).get(playlist, ())]


def page_ways(tree):
    """Each page's way from the root: {page id: [button ids pressed, in order]} -- the root's [], one not reached
    from it left out. The fewest presses, the menu's own order breaking ties."""
    root = tree.get("root")
    if root not in tree["pages"]:
        return {}
    ways, todo = {root: []}, deque([root])
    while todo:
        page = todo.popleft()
        for b in tree["pages"][page]["buttons"]:
            to = (tree["buttons"][b]["action"] or {}).get("opens")
            if to in tree["pages"] and to not in ways:
                ways[to] = ways[page] + [b]
                todo.append(to)
    return ways


def find_root(tree, pages=None):
    """The root a reader not told which page is the main menu sets: of pages (by default every page no button
    opens), the one the most pages are reached from, the first of those alike; None with none reaching another."""
    opened = {(b["action"] or {}).get("opens") for b in tree["buttons"].values()}
    best, most = None, 1
    for page in pages if pages is not None else [p for p in tree["pages"] if p not in opened]:
        tree["root"] = page
        n = len(page_ways(tree))
        if n > most:
            best, most = page, n
    tree["root"] = best
    return best


def title_ways(tree):
    """Each playlist a button plays from its start, its way from the root: {playlist: [button ids pressed, the
    last the one playing it]} -- by the fewest presses, then the menu's order; a scene (a chapter past the first)
    isn't its own title."""
    ways, out = page_ways(tree), {}
    for page in sorted(ways, key=lambda p: len(ways[p])):
        for b in tree["pages"][page]["buttons"]:
            act = tree["buttons"][b]["action"] or {}
            if "plays" in act and act.get("chapter") in (None, 0) and act["plays"] not in out:
                out[act["plays"]] = ways[page] + [b]
    return out


def heading(tree, page, read=None):
    """A page's heading: its own name, else the words of the button opening it on the way from the root, else of
    the first button anywhere opening it (a page the root's way doesn't reach: its maker's root not known); None.
    read: as trail's."""
    p = tree["pages"].get(page) or {}
    if p.get("name"):
        return p["name"]
    way = page_ways(tree).get(page)
    # (the root's way none: a Back button opening it no heading)
    opener = (way or [None])[-1] if way is not None else next(
        (b for b, btn in tree["buttons"].items() if (btn["action"] or {}).get("opens") == page), None)
    if opener is None:
        return None
    read_words(tree, [opener], read)
    return tree["buttons"][opener]["words"]


def read_words(tree, buttons, read):
    """Each of these buttons' words read off its picture (read: a picture to its words), where not known yet."""
    for b in buttons:
        btn = tree["buttons"].get(b)
        if btn and btn["words"] is None and btn["picture"] is not None and read:
            btn["words"] = (read(btn["picture"]) or "").strip() or None


def trail(tree, way, read=None):
    """The words of the buttons pressed on a way to a title, the button playing it left off: ["Bonus Features",
    "We Love Hocus Pocus: Trivia And Treats Edition"] -- as a crawl's page_trail, for the picture window's "Main
    Menu › …" line. A button with no words known (or read) left out."""
    steps = list(way[:-1])
    read_words(tree, steps, read)
    return [" ".join(tree["buttons"][b]["words"].split()) for b in steps if tree["buttons"][b]["words"]]


ACTIONS = ("plays", "opens", "sets", "does")


def coverage(tree):
    """How much of the tree its reader filled -- each part counted, to tell what a layout's files give and what
    full support still needs: {"pages", "buttons", "plays", "opens", "sets", "does" (buttons by action; "none" for
    a button with none known), "root" (its id or None), "reached" (pages reached from the root), "pictures",
    "words" (buttons with each), "titles" (playlists a button plays from the root's way)}."""
    out = {"pages": len(tree["pages"]), "buttons": len(tree["buttons"]), "root": tree.get("root"),
           "reached": len(page_ways(tree)), "titles": len(title_ways(tree)),
           "pictures": sum(b["picture"] is not None for b in tree["buttons"].values()),
           "words": sum(bool(b["words"]) for b in tree["buttons"].values())}
    for kind in ACTIONS + ("none",):
        out[kind] = 0
    for b in tree["buttons"].values():
        act = b["action"] or {}
        out[next((k for k in ACTIONS if k in act), "none")] += 1
    return out


def missing(cov):
    """The parts a coverage (coverage()) leaves empty, in the order support needs them: "pages", "buttons",
    "actions" (no button known to play or open), "root", "ways" (no title reached from the root), "pictures"."""
    gaps = []
    if not cov["pages"]:
        gaps.append("pages")
    if not cov["buttons"]:
        gaps.append("buttons")
    if not (cov["plays"] or cov["opens"]):
        gaps.append("actions")
    if cov["root"] is None:
        gaps.append("root")
    if not cov["titles"]:
        gaps.append("ways")
    if not cov["pictures"] and not cov["words"]:
        gaps.append("pictures")
    return gaps
