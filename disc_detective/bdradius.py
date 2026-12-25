"""The "radius" BD-J framework's menus, from their compiled code: the menu tree of a disc whose menu project
(bluray-project.bin, bdsony.menu_project) names its titles -- Sony's (Muppets from Space), Universal's (Emma (2020)),
Disney's own build of it too. Found by structure only: the class names are scrambled per disc; the framework's
callbacks keep their names, as it calls them by name:
- a page's class names its page in its life-cycle methods (outtakesMenu_onInit, firstTierMenu_onLoad), the page's
  name a string constant the code sets up (bd.fF = "outtakesMenu");
- a button's handler is <button>_onOK in its page's class or a class it extends: it plays a title (the title's id
  handed on: "SF_Total_Recoil") or opens a page (that page's constant read);
- a page's buttons are listed, in order, in the method listing the most of them (Emma's page-order class; Muppets'
  page tables of words, whose ids are its title buttons' names);
- the words: a table of each title's id then words (Universal's: "SF_02_GagReel", "Gag Reel"); Sony's page tables
  (words before ids) fill the rest in bdsony._project_read.
Reads files only; never guesses a link the code doesn't state."""
import os
import re
import zipfile

from .bdfiles import _class_name, class_chain, nothing_read
from .bdmodel import _joined_lines
from .i18n import N_log

READER = N_log("its menu code's button handlers")

HANDLER = "_onOK("       # a button's handler's name, after the button's (kept: the framework calls it by name)
LIFE_RE = re.compile(r"(\w+?)_on(?:Init|Load|Activate|Focus|Unload)\(")    # a page's own callbacks, its name first
LISTED_MIN = 2           # a page's buttons, at least, a method lists for it to be the page's order
TOP_MENU = "firstTierMenu"   # the framework's own name for its main menu (Sony's, Universal's, Disney's alike)
WORDS_MIN = 2            # id-and-words pairs, at least, for a method to be the words table


def _key(name):
    """An id to compare by: letters and digits, small ("SF_Excuse Me_Pepe" -> "sfexcusemepepe")."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _word_fit(text, ident):
    """How much of a text is in an id: the share of its words of 3+ letters found in the id's letters ("Gag Reel" in
    SF_02_GagReel: 1.0; "Deleted Scenes: Miss Smith" in SF_DS_01_MissSmith: 0.5); 0 for a text with no such word."""
    words = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    key = _key(ident)
    return sum(w in key for w in words) / len(words) if words else 0


def _constants(methods):
    """Each string constant a class sets up: {"class.field": the string} (a static field put right after its
    string: bd.fF = "outtakesMenu")."""
    out = {}
    for _cls, _name, seq in methods:
        for (k1, v1), (k2, v2) in zip(seq, seq[1:]):
            if k1 == "str" and k2 == "put":
                out.setdefault(v2, v1)
    return out


def _page_classes(methods, parents, names):
    """The class showing each page: {page name: class}. A page: a name of names (the code's string constants) a
    class's life-cycle methods carry (outtakesMenu_onInit). Only a class the code makes (new) counts -- a template's
    unused copies are never made -- and of a class and one it extends, both naming the page, the one extending
    (Muppets' bk extends js, both firstTierMenu's). A page still named by two classes (copies side by side: Disney's
    Winter Soldier 4K) is left out: which is shown, the code doesn't say."""
    made = {v for _c, _n, seq in methods for kind, v in seq if kind == "new"}
    naming = {}
    for cls, name, _seq in methods:
        m = LIFE_RE.match(name)
        if m and m.group(1) in names and _class_name(cls) in made:
            naming.setdefault(m.group(1), set()).add(_class_name(cls))
    out = {}
    for page, classes in naming.items():
        own = [c for c in classes if not any(c != o and c in class_chain(o, parents) for o in classes)]
        if len(own) == 1:
            out[page] = own[0]
    return out


def _handlers(cls, parents, bodies):
    """A page class's button handlers, its own and those of the classes it extends (its own first, one per button):
    {button: the handler's (class, name) key in bodies}, in the code's order."""
    out = {}
    for c in class_chain(cls, parents):
        for (owner, name) in bodies:
            if owner == c and name.endswith(HANDLER):
                out.setdefault(name[:-len(HANDLER)], (owner, name))
    return out


def _action(handler, bodies, consts, pages, ids, depth=1):
    """What a button's handler does: {"plays": playlist number} for the first title id it hands on that's the disc's
    (ids: its key -> playlist), {"opens": page} for a shown page's name it reads (pages); a handler it calls in its
    own class followed once; None for anything else (a setting, the film's own player, a page not shown: a
    template's leftover, Emma's Extended Scenes)."""
    cls = handler[0]
    for kind, v in bodies.get(handler, ()):
        if kind == "str" and _key(v) in ids:
            return {"plays": int(ids[_key(v)][:5]), "chapter": None}
        if kind == "get" and consts.get(v) in pages:
            return {"opens": consts[v]}
        if kind == "call" and depth and HANDLER in v and v.split(".")[0] == cls:
            got = _action((cls, v.split(".", 1)[1].split("(")[0] + "("), bodies, consts, pages, ids, depth - 1)
            if got:
                return got
    return None


def _listed(methods, buttons, ids, elsewhere):
    """A page's buttons in their order: the strings of the method listing the most of them (at least LISTED_MIN),
    of those alike the one naming the fewest other titles (ids' keys), never one naming a title another page's
    handler plays and this page's don't (elsewhere's keys; a title on two pages is fine: Emma's main menu shows her
    extras too) -- a page's own list, not the disc's words table naming every title (Emma's) --
    in its order, each once, other strings it lists too (a title's id with no handler of its own: Muppets'
    SF_Expectorating, in its outtakes page's table); [] for none."""
    best, most = [], (LISTED_MIN - 1, 0)
    for _cls, _name, seq in methods:
        strs = [v for kind, v in seq if kind == "str"]
        if {_key(s) for s in strs} & elsewhere:
            continue
        score = (len(set(strs) & buttons), -len({_key(s) for s in strs if s not in buttons} & ids))
        if score[0] >= LISTED_MIN and score > most:
            best, most = strs, score
    return list(dict.fromkeys(best))


def _words_table(methods, ids):
    """The titles' words as the code lists them, each id then its words: {id: words}, from the method with the most
    such pairs whose words are in their ids (_word_fit) -- more so than the other way round, words then id (Sony's
    order, bdsony.button_texts); {} for none of WORDS_MIN pairs."""
    best, most = {}, 0.0
    for _cls, _name, seq in methods:
        strs = [v for kind, v in seq if kind == "str"]
        after = {a: b for a, b in zip(strs, strs[1:]) if _key(a) in ids and _key(b) not in ids and b.strip()}
        before = {b: a for a, b in zip(strs, strs[1:]) if _key(b) in ids and _key(a) not in ids and a.strip()}
        fit_after = sum(_word_fit(t, i) for i, t in after.items())
        fit_before = sum(_word_fit(t, i) for i, t in before.items())
        if len(after) >= WORDS_MIN and fit_after > fit_before and fit_after > most:
            best, most = after, fit_after
    return best


def _handled(cls, ctx):
    """What a page class's handlers do: {button: action} for each doing something (_action), in the code's order.
    ctx: the jar's methods, parents, bodies, consts, shown pages and ids."""
    handlers = _handlers(cls, ctx["parents"], ctx["bodies"])
    acts = {b: _action(h, ctx["bodies"], ctx["consts"], ctx["pages"], ctx["ids"]) for b, h in handlers.items()}
    return {b: a for b, a in acts.items() if a}


def _page_buttons(acts, elsewhere, ctx):
    """One page's buttons in order: [(button, action)], each a handler doing something (acts: _handled) or a title
    id the page's list names with no handler (plays it). With a list (_listed; elsewhere: the keys of titles other
    pages' handlers play), only what it lists: a handler it doesn't is a template's leftover (Emma's
    "playfeaturemenu" on its extras page); with none, every handler, in the code's order."""
    acts = dict(acts)
    order = _listed(ctx["methods"], set(acts), set(ctx["ids"]), elsewhere)
    if not order:
        return list(acts.items())
    for name in order:                        # (a title listed on the page, played with no handler of its own)
        if name not in acts and _key(name) in ctx["ids"]:
            acts[name] = {"plays": int(ctx["ids"][_key(name)][:5]), "chapter": None}
    return [(b, acts[b]) for b in order if b in acts]


def radius_tree(root, entries):
    """A radius menu's pages as a menu tree (menutree), or None for another kind of menu (no shown page with button
    handlers in its code). entries: menu_project()'s, the titles' ids and playlists. Each shown page
    (_page_classes) a page by its name; its buttons in their listed order (_page_buttons), with the words table's
    words where it has them (none elsewhere: bdsony._project_read adds Sony's page tables'); the
    root the framework's main menu (TOP_MENU) where shown, else by the shared rule (menutree.find_root) -- not the
    resume pop-up opening it (Muppets' resumeMenu). Never a link or title the code doesn't state.

    Example: Emma's specialFeaturesMenu: Deleted Scenes (opens extrasmenu_Deletedscenes), Gag Reel ...; Muppets'
    firstTierMenu's tm_ExtrasButton opens extrasMenu, its Outtakes button outtakesMenu."""
    from . import bdjclass, menutree
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = [os.path.join(jar, f) for f in sorted(os.listdir(jar)) if f.lower().endswith(".jar")]
    except OSError:
        return nothing_read(READER, N_log("no BDMV/JAR folder"))
    ids = {_key(e["name"]): e["playlist"] for e in entries}
    for path in jars:
        try:
            methods = bdjclass.jar_methods(path, calls=True)
            parents = bdjclass.jar_parents(path)
        except (OSError, zipfile.BadZipFile):
            continue
        consts = _constants(methods)
        shown = _page_classes(methods, parents, set(consts.values()))
        bodies = {(_class_name(cls), name.split("(")[0] + "("): seq for cls, name, seq in methods}
        ctx = {"methods": methods, "parents": parents, "bodies": bodies, "consts": consts, "pages": set(shown),
               "ids": ids}
        acts = {page: _handled(cls, ctx) for page, cls in shown.items()}
        plays = {page: {_key(b) for b, a in got.items() if "plays" in a} for page, got in acts.items()}
        pages = {page: _page_buttons(got, set().union(*(k for p, k in plays.items() if p != page)) - plays[page], ctx)
                 for page, got in acts.items()}
        if not any(pages.values()):
            continue
        words = {_key(i): w for i, w in _words_table(methods, ids).items()}
        tree = menutree.new("its menu code's button handlers")
        for page, buttons in pages.items():
            menutree.add_page(tree, page)
            for name, action in buttons:
                text = words.get(_key(name))
                menutree.add_button(tree, page, "%s/%s" % (page, name), action,
                                    words=_joined_lines(text) if text else None)
        menutree.find_root(tree, [TOP_MENU] if TOP_MENU in pages else None)
        return tree
    return nothing_read(READER, N_log("no shown page with button handlers in its code"))
