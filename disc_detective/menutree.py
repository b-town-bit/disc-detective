"""A disc's menus as one tree, whatever reads them (decided 2026-12-09, ROADMAP "Menu tree as the shared target"):
its pages, each with its buttons, each button with its picture and what it does. Each reader fills in what its
disc's files state (an XML layout all of it; a code table pages, buttons, pictures and some actions); what follows
from the tree -- the way to each page and title, a title's heading -- is worked out here, once, for every disc.

The form (plain dicts, so it saves and logs as JSON):

    {"source": the reader that filled it ("its menu's XML layout"),
     "root": the main menu's page id,
     "pages": {page id: {"name": its heading's words or None, "buttons": [button id, ...]}},
     "buttons": {button id: {"page": page id, or None where the files don't say, "picture": a picture (PIL, or the reader's own key to one: read
                                                    turns it into words) or None, "words": its words or None,
                             "action": {"plays": playlist number, "chapter": n or None}
                                     | {"opens": page id}
                                     | {"sets": "audio" | "subtitles" | "language" | ...}
                                     | {"does": "other"}}}},
     "notes": {playlist number: [{"from": what said it ("authors' note", "name table"), "text": its words as
                                  the files have them, "section": the kind the files give it, or None}]}}

A tree may be partial -- the user's, 2026-12-14: every menu reader fills one, "even stuff that doesn't fill it out all
the way yet": a button whose page isn't known (page None: on no page, reached by no way -- a menu project that
names what its buttons play and nothing of its pages), a page or button with no picture or words, a button with no
action known. coverage() and missing() say which parts a reader left out.

A page may say how its reader came to it ("by": the button pressed, on the page before): a crawl, which went
through the menus, knows the way it took (way_in), where a reader of files only knows what each button opens.

"notes" is optional: what the disc's files say of a title beside its button (Enchanted's streams.xml comments,
Thor: The Dark World's table of names), never its name -- a reading's spelling and letter case put right by them
(menunotes.hinted). "spellings" is optional too: the words the disc's files spell out anywhere (names of notes,
pictures, pages: Enchanted's), handed to a button picture's reading to put it right by (menus.read_picture's own).
"popups" is optional: the pages the remote's pop-up key opens over a playlist, no button opening them (The Great
Mouse Detective's PU over the film, its "onPopUpOn=showMenu,PU") -- ways start there too, after the root's.
A reader may keep its own keys beside these (a crawl's pages' "state"); nothing here reads them.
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
    """A button on a page (its id unique in the tree), what it does (action: see the form), its picture, its words.
    page None: its page not known, the button kept on none."""
    if page is not None:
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
    from it left out. The fewest presses, the menu's own order breaking ties. With a root, a page reached only from a
    pop-up ("popups": see the form) its way from there, a pop-up's own []."""
    root = tree.get("root")
    if root not in tree["pages"]:
        return {}
    starts = [root] + [p for p in tree.get("popups") or [] if p in tree["pages"] and p != root]
    ways, todo = {p: [] for p in starts}, deque(starts)
    while todo:
        page = todo.popleft()
        for b in tree["pages"][page]["buttons"]:
            to = (tree["buttons"][b]["action"] or {}).get("opens")
            if to in tree["pages"] and to not in ways:
                ways[to] = ways[page] + [b]
                todo.append(to)
    return ways


WAY_IN_MAX = 40           # presses followed back on a stated way in: a loop's guard


def way_in(tree, page):
    """The way its reader came to a page, by each page's "by" (see the form): [button ids pressed, the first
    furthest back], as far back as it's stated -- up to a page with none (the first menu, or one whose way in
    isn't known), or short of a page already passed (a loop: its press left out). [] for a page with none."""
    steps, seen, cur = [], {page}, page
    while len(steps) < WAY_IN_MAX:
        by = (tree["pages"].get(cur) or {}).get("by")
        btn = tree["buttons"].get(by) if by else None
        if btn is None or btn["page"] in seen:
            break
        steps.append(by)
        cur = btn["page"]
        seen.add(cur)
    return steps[::-1]


def find_root(tree, pages=None):
    """The root a reader not told which page is the main menu sets, the one rule for every reader: of the candidates,
    the one the most pages are reached from, the first of those alike. pages: the ones its files point to (a
    layout's backdrop pages, a code table's first pages made) -- one of them the root even reaching no other page;
    None: every page no button opens, and None with none reaching another (no page guessed)."""
    opened = {(b["action"] or {}).get("opens") for b in tree["buttons"].values()}
    best, most = None, 0 if pages is not None else 1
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


def played(tree):
    """Every playlist any button plays from its start, reached from the root or not, a page known or not: {playlist:
    [button ids, in the tree's order]} -- what a partial tree still says is on the menus; title_ways the ones a way
    reaches. A scene (a chapter past the first) isn't its own title."""
    out = {}
    for b, btn in tree["buttons"].items():
        act = btn["action"] or {}
        if "plays" in act and act.get("chapter") in (None, 0):
            out.setdefault(act["plays"], []).append(b)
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


def step_names(tree, steps, read=None):
    """The names of the pages a run of presses passes (steps: button ids, in order; read: as trail's): each
    button's words that name a page (menus._names_a_page: words, not a Next, a Back, an arrow), a name twice
    running once -- every reader's trail alike (one rule since 2026-12-14: the crawl's; the file readers' had
    kept every worded step, no saved trail differing). A button not in the tree, or with no words, left out."""
    from .menus import _names_a_page
    read_words(tree, steps, read)
    names = []
    for b in steps:
        name = " ".join(((tree["buttons"].get(b) or {}).get("words") or "").split())
        if _names_a_page(name) and (not names or names[-1] != name):
            names.append(name)
    return names


def trail(tree, way, read=None):
    """The names of the pages on a way to a title, the button playing it left off (step_names): ["Bonus Features",
    "We Love Hocus Pocus: Trivia And Treats Edition"] -- for the picture window's "Main Menu › …" line."""
    return step_names(tree, list(way[:-1]), read)


def title_places(tree, read=None):
    """Where each title sits in the tree, for every reader to name it by (one step, not one per reader): {playlist:
    {"page": the page of the button playing it, "button": that button's id, "picture": its picture, "trail": the
    words on its way there (trail; read: as trail's, None reading nothing), "whole": True where every button on
    the way has words, a Next's too}} -- each playlist title_ways reaches, none other. {} for no tree.

    Example: Hocus Pocus's 130: page "TR", trail ["Bonus Features", "We Love Hocus Pocus: Trivia And Treats
    Edition"], whole."""
    if not tree:
        return {}
    out = {}
    for num, way in title_ways(tree).items():
        names = trail(tree, way, read)
        btn = tree["buttons"][way[-1]]
        out[num] = {"page": btn["page"], "button": way[-1], "picture": btn["picture"], "trail": names,
                    "whole": all(tree["buttons"][b]["words"] for b in way[:-1])}
    return out


ACTIONS = ("plays", "opens", "sets", "does")


def coverage(tree):
    """How much of the tree its reader filled -- each part counted, to tell what a layout's files give and what
    full support still needs: {"pages", "buttons", "plays", "opens", "sets", "does" (buttons by action; "none" for
    a button with none known), "loose" (buttons whose page isn't known), "root" (its id or None), "reached" (pages
    reached from the root), "pictures", "words" (buttons with each), "played" (playlists any button plays: played),
    "titles" (those a way from the root reaches)}."""
    out = {"pages": len(tree["pages"]), "buttons": len(tree["buttons"]), "root": tree.get("root"),
           "reached": len(page_ways(tree)), "titles": len(title_ways(tree)), "played": len(played(tree)),
           "loose": sum(b["page"] is None for b in tree["buttons"].values()),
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
    "button pages" (some buttons on no known page), "actions" (no button known to play or open), "root", "ways" (no
    title reached from the root), "all ways" (some, not every title played), "pictures". [] for a full tree."""
    gaps = []
    if not cov["pages"]:
        gaps.append("pages")
    if not cov["buttons"]:
        gaps.append("buttons")
    if cov["loose"]:
        gaps.append("button pages")
    if not (cov["plays"] or cov["opens"]):
        gaps.append("actions")
    if cov["root"] is None:
        gaps.append("root")
    if not cov["titles"]:
        gaps.append("ways")
    elif cov["titles"] < cov["played"]:
        gaps.append("all ways")
    if not cov["pictures"] and not cov["words"]:
        gaps.append("pictures")
    return gaps
