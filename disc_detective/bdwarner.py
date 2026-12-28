"""Warner Bros.' BD-J menus, from their plain menu files (BDMV/JAR, menu_base.prop and the button picture
sheets): a film's extras (wb_film) and a TV disc's episodes and extras (wb_menu), each page and button on the menu
tree (_wb_tree), and the header's title to search by (wb_title). Example: Arrow S1 D1 lists episodes, playlists and
extras in plain text; Harry Potter 6's extras."""
import os
import re

from .bdfiles import nothing_read
from .bdmodel import model_entries, playlist_pieces, playlist_readers, playlists
from .bdsheets import _sheet_reader
from .i18n import N_log

READER_TV = N_log("Warner's menu files (TV)")
READER_FILM = N_log("Warner's menu files")


WB_HEADER_READ = 4096                    # bytes: the top of menu_base.prop, where its header comment sits


WB_HEADER_TAIL = re.compile(r"\s+-\s+.*$")                           # " - BD01 Menu Config", " - English"


WB_HEADER_CODE = re.compile(r"\b[A-Z]+\d+\b")                        # the studio's codes: DIM1, BD01, HP6


WB_HEADER_WORDS = re.compile(r"\b(?:disc|menu|config|base)\b", re.I)  # what the file is, not the film


def wb_title(root):
    """The name Warner's menu file gives itself in its header comment, its film's as a rule (menu_base.prop's first
    line, "## Lord of the Rings, The Fellowship of the Ring DIM1 - BD01 Menu Config ##"): "Lord of the Rings, The
    Fellowship of the Ring"; None without one, or one saying only what the file is (Arrow's "MENU_BASE", HP6's
    "HP6 - Domestic English"). As project_title, a name to search by. The English menu's (_wb_folders); only a
    comment heading the file, never a line further in."""
    folder, _shared = _wb_folders(root)
    if not folder:
        return None
    try:
        with open(os.path.join(folder, "menu_base.prop"), "rb") as fh:
            top = fh.read(WB_HEADER_READ).decode("latin1")
    except OSError:
        return None
    for line in top.splitlines():
        if not line.strip():
            continue
        if not line.lstrip().startswith("#"):
            return None                        # (past its header: a setting, not the file's name)
        text = line.strip("#*=-_ \t\r").replace("_", " ")
        if not re.search(r"[A-Za-z]", text):
            continue                           # (a rule of #s)
        text = WB_HEADER_WORDS.sub(" ", WB_HEADER_CODE.sub(" ", WB_HEADER_TAIL.sub("", text)))
        text = re.sub(r"\s+", " ", text).strip(" ,-")
        return text if re.search(r"[A-Za-z]{3}", text) else None
    return None


def _props(path):
    """A menu file's lines ("episode01.playlistNumber=51") as {"episode01": {"playlistNumber": "51"}}."""
    out = {}
    with open(path, encoding="latin1") as fh:
        for line in fh:
            m = re.match(r"\s*(\w+)\.(\w+)=(.*)$", line.rstrip())
            if m:
                out.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    return out


# (a picture of the English menu: "_eng" then "_", a digit or the end of its name, either case -- The Hobbit Appendices'
# German folder sorts first: test_warners_english_menu_is_found_whatever_its_case; never "spoken_english" buttons)
ENGLISH_SHEET = re.compile(r"_eng(?=[_.\d,]|$)", re.I | re.M)


def _wb_folders(root):
    """Warner's BD-J framework (com.wb.bdj; Arrow S1 D1's): the folder of its English menu files, whose
    images.txt names its sheets, or the first with any; and the one with its states.prop. (None, None)."""
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        folders = [os.path.join(jar, f) for f in sorted(os.listdir(jar))]
    except OSError:
        return None, None
    menus_at = [f for f in folders if os.path.isfile(os.path.join(f, "menu_base.prop"))]
    states = next((f for f in folders if os.path.isfile(os.path.join(f, "states.prop"))), None)

    def english(folder):
        """True when a Warner menu folder's images.txt names English pictures (Arrow's "s1_eng_1", The Hobbit's
        "composite_HOBBIT_BDX1_ENG_1"); False without one."""
        try:
            with open(os.path.join(folder, "images.txt"), encoding="latin1") as fh:
                return bool(ENGLISH_SHEET.search(fh.read()))
        except OSError:
            return False
    return next((f for f in menus_at if english(f)), menus_at[0] if menus_at else None), states


def _wb_groups(props, picture):     # (here beside Warner's other readers until they move out: planned cleanup)
    """Warner's buttons listed together: {image name (_own_image's): the image names of the objects listed beside
    it under one object (its "children"), pictures as tall as its, itself too}. A page's buttons, not its other
    pieces: Arrow's episode buttons (85 px) apart from the disc badge and scissors beside them."""
    out = {}
    for holder in props.values():
        mine = {}
        for child in (holder.get("children") or "").split(","):
            name = _own_image(props.get(child) or {})
            image = picture(name) if name else None
            if image is not None:
                mine.setdefault(image.height, []).append(name)
        for names in mine.values():
            for name in names:
                out.setdefault(name, tuple(names))
    return out


def _own_image(o):
    """A Warner menu button's image, as it looks selected, where it has one ("images=nor,sel,sel"; HP6's "image=")."""
    names = (o.get("images") or o.get("image") or "").split(",")
    return names[1] if len(names) > 1 else names[0]


_PLAY_EC = re.compile(r"ecController\.playEC,(\w+),(\d+)$")     # (Enter plays a clip: its state, its playlist)


_OPEN_MENU = re.compile(r"menuController\.activateMenu,(\w+)$")    # (Enter opens a page: its object)


_OPEN_PROP = re.compile(r"(\w+)(?:,|$)")      # (the older form's "activateMenu=special_features_popup,UP,38": its page)


_WB_ROOT = "root"       # (the object both forms' menu bar is: HP6's TopMenu, HP7 part 1's RootMenu)


_WB_HELPER = "com.wb.bdj.menu.SpecialFeatureClipButtonHelper"      # (the older form's clip button)


_WB_STREAM = re.compile(r"(\d+),(\d+)$")                           # (its videoStream: playlist, running time)


WB_PAGE_HOPS = 8        # parents climbed to find a button's page: a loop's guard


NAME_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")      # a CamelCase name's words: SFAudio -> SF, Audio


def _named_words(words, props, is_word=None):
    """A picture-to-words reader (_sheet_reader's words) whose readings have two words joined where the object
    showing that picture is named as one (menus.joined_as_spelt, the dictionary is_word: The Matrix's "WHO A",
    named "whoa" -> WHOA; "TheMatrixTVSpots" gives The, Matrix, TV, Spots, NAME_WORDS). Never more: the names are
    authors' (Deathly Hallows part 1's "HagridsMotorbike"), not spellings to fix a reading by. A picture two objects
    of different names show: neither name used. The reader as it is without a dictionary."""
    if is_word is None:
        return words
    from . import menus
    names = {}
    for o in props.values():
        pic = _own_image(o)
        if pic and o.get("name"):
            names[pic] = o["name"] if names.get(pic, o["name"]) == o["name"] else None
    return lambda picture: menus.joined_as_spelt(words(picture), is_word, NAME_WORDS.findall(names.get(picture) or ""))


def _wb_tree(props):
    """Warner's BD-J menu (menu_base.prop's objects, _props) as a menu tree (menutree): a page each object a button
    opens; a button each object whose Enter opens a page ("onEnterPressed=menuController.activateMenu,focus_Menu")
    or plays a clip ("ecController.playEC,ec,201": HP7 part 1's featurettes, Arrow's extras), each older clip
    button (SpecialFeatureClipButtonHelper, "videoStream=200,206000000000": Half-Blood Prince's) and each object
    the older form says opens a page ("special_features.activateMenu=special_features_popup,UP,38"; a button that
    also plays keeps playing), by its object's name, in the file's order. The object named root (the menu bar) is
    a page and the tree's root. A button's page the nearest page among the objects listing it as a child,
    climbing; None where none is (partial). Its picture its image's name (_own_image: the sheet reader reads it).
    Each button keeps its object ("object": its properties) and a played clip its state ("state": "ec"). Never
    guesses a link the file doesn't state.

    Example: HP7 part 1's button_lastdays plays 00201 on the page focus_Menu that button_focusPt opens, from
    sf_Menu that the root's sfeatures opens."""
    from . import menutree
    def opens(o):
        m = _OPEN_MENU.match(o.get("onEnterPressed") or "") or _OPEN_PROP.match(o.get("activateMenu") or "")
        return m.group(1) if m and m.group(1) in props else None
    root = _WB_ROOT if _WB_ROOT in props else None
    opened = {p for o in props.values() for p in [opens(o)] if p} | ({root} if root else set())
    parent = {}                     # (each object's parent: the nearest that lists it among its children)
    for page, o in props.items():
        pending, seen = [x for x in (o.get("children") or "").split(",") if x], set()
        while pending:
            child = pending.pop()
            if child not in seen:
                seen.add(child)
                parent.setdefault(child, page)
                pending.extend(x for x in (props.get(child, {}).get("children") or "").split(",") if x)

    def page_of(name):
        """The opened page a button sits on: its nearest parent that is one, up to WB_PAGE_HOPS; None for none."""
        at, hops = parent.get(name), 0
        while at and hops < WB_PAGE_HOPS:
            if at in opened:
                return at
            at, hops = parent.get(at), hops + 1
        return None
    tree = menutree.new("Warner's menu_base.prop")
    for name, o in props.items():
        enter = o.get("onEnterPressed") or ""
        play = _PLAY_EC.match(enter)
        stream = _WB_STREAM.match(o.get("videoStream") or "") if (o.get("class") or "").startswith(_WB_HELPER) else None
        # (Enter opening a page first, then a clip played, then the older form's page: HP6's inmovie_on plays the
        # film and names mmm_popup too -- test_warners_menu_file_fills_the_menu_tree_from_its_root...)
        if _OPEN_MENU.match(enter):
            action = {"opens": opens(o)}
        elif play or stream:
            action = {"plays": int((play or stream).group(2 if play else 1)), "chapter": None}
        elif opens(o):
            action = {"opens": opens(o)}
        else:
            continue
        page = page_of(name)
        btn = menutree.add_button(tree, page, name, action, picture=_own_image(o) or None)
        btn["object"] = o
        if play:
            btn["state"] = play.group(1)
    for page in opened:
        menutree.add_page(tree, page)
    if root:
        tree["root"] = root
    return tree


def _wb_pressed(props, own, words, leave=lambda name: False, tree=None):
    """The buttons of Warner's newer form whose Enter plays a clip ("onEnterPressed=ecController.playEC,ec,201":
    HP7 part 1's featurettes, Arrow's extras), each playlist once, from its menu tree (_wb_tree; tree: one made
    already): [{"object", "playlist" ("00201.mpls"), "read": its art's words, "under": the words of the button
    opening its page (menutree.heading), "button": its image's name}]. own(state): whether a clip of that state
    counts (a box set's discs share one menu: each its own); leave(object): not listed."""
    from . import menutree
    tree = tree or _wb_tree(props)
    out, listed = [], set()
    for name, btn in tree["buttons"].items():
        num = (btn["action"] or {}).get("plays")
        if "state" not in btn or not own(btn["state"]) or leave(name) or num in listed:
            continue
        listed.add(num)
        # (under: the words read off its page's opener, the first opening it -- before 2026-12-14 the last; no disc
        # seen has two; a button on no known page none)
        under = (menutree.heading(tree, btn["page"], words) or "") if btn["page"] is not None else ""
        out.append({"object": name, "playlist": "%05d.mpls" % num, "read": words(btn["picture"] or ""),
                    "under": under, "button": btn["picture"]})
    return out


# (selected, a button shows this box; the form naming its playlist too: Five Armies Appendices', "...PlaylistMenu,
# minimenu_01,203,0")
_PREVIEW_BOX = re.compile(r"previewBoxController\.displayPreview(?:Playlist)?Menu,(\w+)")
HAS_LETTER = re.compile(r"[^\W\d_]")              # (a reading with no letter -- "04:31:11", "1" -- names nothing)
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")
_MONTH = "(?:%s)" % "|".join(m.replace("o", "[o0]") for m in MONTHS)    # (an o read as a zero: "Oct0Ber")
# (a box's dates under its title: months, then a year -- "September - October 2011", "May & July 2011")
BOX_DATES = re.compile(r"\b%s\b(?:\W+%s\b)*\W+(?:19|20)\d\d\b" % (_MONTH, _MONTH), re.I)
BOX_TITLE_WORDS = 8     # a box's title is at most this many words before its dates
PLACE_WORDS = {"btn", "button", "root"}     # (the framework's words for where an object is: no name)
MIN_NAME_LETTERS = 4    # an object name's word this long or longer can name its title ("sf", "vid", "01" can't)


def _names_something(parts):
    """Whether a button object's name, in words (NAME_WORDS: "root_sf01" Root, Sf, 01), says what it plays: a word of
    MIN_NAME_LETTERS letters or more besides the framework's PLACE_WORDS -- "Lastdays", "Newzealand" do; The Hobbit
    Appendices' "root_sf01", its bonus disc's "btn_vid01" only number their buttons."""
    return any(p.isalpha() and len(p) >= MIN_NAME_LETTERS and p.lower() not in PLACE_WORDS for p in parts)


def _box_pictures(props):
    """Each preview box a button shows when selected ("onFocused=previewBoxController.displayPreviewMenu,
    minimenu_07", or displayPreviewPlaylistMenu), by its object: its own picture, the one image among its children's no other box shows -- the
    Appendices' "mm_sf07_desc_png"; its frame and pointer are every box's. A box with no one such image left out."""
    from collections import Counter
    boxes = {m.group(1) for o in props.values() for m in [_PREVIEW_BOX.match(o.get("onFocused") or "")]
             if m and m.group(1) in props}
    shown = {box: {_own_image(props.get(c) or {}) for c in (props[box].get("children") or "").split(",") if c} - {""}
             for box in boxes}
    uses = Counter(image for images in shown.values() for image in images)
    own = {box: [image for image in images if uses[image] == 1] for box, images in shown.items()}
    return {box: images[0] for box, images in own.items() if len(images) == 1}


def box_title(text):
    """A preview box's title, as read: its words before the dates under it ("The Misty Mountains September - October
    2011 The Company is soaked..." -> "The Misty Mountains"); "" when no dates follow within BOX_TITLE_WORDS words (a
    box of a description alone: "1 DAYS UNTIL 1ST DAY OF SHOOT Our journey begins..."). The dates: month names,
    then a year (BOX_DATES), so a title's own "May" or "March" isn't taken for them."""
    m = BOX_DATES.search(text or "")
    title = text[:m.start()].strip(" -\u2013\u2014,") if m else ""
    return title if HAS_LETTER.search(title) and len(title.split()) <= BOX_TITLE_WORDS else ""


def _button_words(b, props, boxes, words):
    """A clip button's words (_wb_pressed's) and the picture they're from: its own picture's reading where it has a
    letter; else, where its selected box has a title (box_title), that: The Hobbit Appendices' English buttons are an
    arrow and a running time, each feature's title only in its box. ("", its picture) for neither."""
    if HAS_LETTER.search(b["read"] or ""):
        return b["read"], b["button"]
    m = _PREVIEW_BOX.match((props.get(b["object"]) or {}).get("onFocused") or "")
    box = boxes.get(m.group(1)) if m else None
    title = box_title(words(box)) if box else ""
    return (title, box) if title else ("", b["button"])


WB_TICKS = 1e9          # a Warner menu file's running times, in these a second ("206000000000": 206 s)


def wb_film(root, read=None, crops=None, is_word=None):
    """A film disc's titles as Warner's BD-J framework's plain text files have them: (entries, texts), the shape of
    menu_project() and menu_texts(), for project_labels. The film is states.prop's main movie ("main_movie.
    streamIds=100", Half-Blood Prince's; "playlistIds=100", Deathly Hallows part 1's: FPL_MainFeature); none named,
    a bonus disc's (The Hobbit's), its special features alone, nothing taken for the film. Each special
    feature a button that plays a clip, in either of the framework's forms, as the file has it:
    - its helper a SpecialFeatureClipButton, "millennium.videoStream=200,206000000000" (Half-Blood Prince's), named
      "SF_The_Millennium_Bridge" from its name there;
    - its Enter playing it, "button_lastdays.onEnterPressed=ecController.playEC,ec,201" (Deathly Hallows part 1's,
      as Arrow's extras), named from its object ("SF_Lastdays"), with the words of the button opening its page
      (under: "FOCUS POINTS").
    texts: its button's art as read (a picture to its words) reads it ("The Millennium Bridge"; none without
    read). Each extra the words of the button opening its page (under) and its way from the menu bar (trail:
    menutree.title_places; read giving words). ([], {}) for another kind of disc. crops: a dict given, each named extra's button picture put in it
    ({"00201.mpls": the picture}). is_word: the dictionary, two words read apart joined by it and the button's
    object name (_named_words: "WHO A" Whoa)."""
    folder, shared = _wb_folders(root)
    if not folder:
        return nothing_read(READER_FILM, N_log("no menu_base.prop")) or ([], {})
    try:
        props = _props(os.path.join(folder, "menu_base.prop"))
        states = _props(os.path.join(shared, "states.prop")) if shared else {}
    except OSError:
        return nothing_read(READER_FILM, N_log("menu_base.prop couldn't be read"), theirs=True) or ([], {})
    words, picture = _sheet_reader(folder, read, lambda picture: _wb_groups(props, picture))
    words = _named_words(words, props, is_word)     # (The Matrix's Whoa read "WHO A": its object's name joins it)
    main = states.get("main_movie") or {}
    # (the film's playlists under whichever "...Ids" its file uses: Half-Blood Prince's streamIds, Deathly Hallows
    # part 1's playlistIds; the main movie's own, never another state's -- warnings and the menu's loop have theirs)
    ids = next((v for k, v in main.items() if k.endswith("Ids") and re.match(r"\d", v or "")), "")
    m = re.match(r"(\d+)", ids)
    # (no running time given -- Deathly Hallows part 1's has none -- none to doubt it by, not 0 s). No main movie:
    # a bonus disc, its extras alone (The Hobbit's: test_a_warner_bonus_disc_with_no_main_movie_has_its_extras_read);
    # a TV disc never gets here (the scan reads it with wb_menu)
    film = {"num": int(m.group(1)),
            "seconds": float(main["duration"]) / WB_TICKS if (main.get("duration") or "").isdigit() else None} if m else None
    titles, seen = [], {film["num"]} if film else set()
    pic = lambda name: picture(name) if (crops is not None and name) else None
    from . import menutree
    tree = _wb_tree(props)
    for btn in tree["buttons"].values():
        o = btn["object"]
        v = _WB_STREAM.match(o.get("videoStream") or "")
        if not v or not (o.get("class") or "").startswith(_WB_HELPER):
            continue
        num = int(v.group(1))
        if num in seen:
            continue
        seen.add(num)
        # ("DirectorDavidYatesReturns" -> SF_Director_David_Yates_Returns: nice() makes it words)
        parts = NAME_WORDS.findall(o.get("name") or "")
        titles.append({"num": num, "kind": "extra", "name": "SF_" + "_".join(parts), "seconds": int(v.group(2)) / WB_TICKS,
                       "words": words(_own_image(o)), "picture": pic(_own_image(o)), "whole": False,
                       "under": (menutree.heading(tree, btn["page"], words) or "") if btn["page"] is not None else ""})
    boxes = _box_pictures(props) if read else {}
    for b in _wb_pressed(props, lambda state: True, words, tree=tree):
        num = int(b["playlist"][:5])
        if num in seen:
            continue
        seen.add(num)
        parts = [p for p in NAME_WORDS.findall(re.sub(r"^button_?", "", b["object"], flags=re.I))
                 if p.lower() not in PLACE_WORDS]       # ("root_intro": Intro)
        said, shown = _button_words(b, props, boxes, words)
        # (as any menu's: "THE RETURN OF GRIPHOOK", The Return of Griphook; an object named only by its place,
        # "root_sf01", no name: yours to give, as an unread button's)
        titles.append({"num": num, "kind": "extra", "name": "SF_" + "_".join(p.capitalize() for p in parts)
                       if _names_something(parts) else None,
                       "words": said, "picture": pic(shown), "under": b["under"], "whole": False})
    if not film and not titles:
        # (no main movie and no button playing a clip: a TV disc's, Arrow's -- wb_menu's -- or none to read)
        return nothing_read(READER_FILM, N_log("no main movie in states.prop and no button playing a clip")) or ([], {})
    places = menutree.title_places(tree, words)      # (each title's way from the menu bar: "Special Features")
    for t in titles:
        if places.get(t["num"], {}).get("trail"):
            t["trail"] = places[t["num"]]["trail"]
    pl = playlists(root)
    clips, length = playlist_readers(root, pl)
    return model_entries({"film": film, "titles": titles}, clips, crops=crops, length=length,
                         pieces=playlist_pieces(root, pl))


def wb_menu(root, label, read=None, pictures=False, is_word=None):
    """What Warner's BD-J framework's plain text files say of a TV disc (its menu covers the whole set), as a menu
    model with its episodes in the film's place: {"season", "disc", "episodes": [{"num", "number", "words",
    "picture"}], "titles": [{"num", "kind": "extra", "words", "under", "of_episode", "picture"}]}, or None for
    another kind of disc, or one its files don't list by this label. "words": a button's words as read (a picture
    to its words) reads them off the menu's sheets, its art ("" without read; an episode's without its number,
    nor what was read on with it at the start: "13] Betrayal", Betrayal);
    "under": the words of the button that leads to its page; "trail": the words on its way from the menu bar
    (menutree.title_places, as wb_film's; none where the tree doesn't reach it); "picture": its button's image
    (pictures), else None.
    A "scissor" button beside an episode ties a page's extra to that episode (of_episode). is_word: as wb_film's."""
    folder, shared = _wb_folders(root)
    if not folder or not label:
        return nothing_read(READER_TV, N_log("no menu_base.prop") if not folder else N_log("no disc label to match"))
    try:
        props = _props(os.path.join(folder, "menu_base.prop"))
        states = _props(os.path.join(shared, "states.prop")) if shared else {}
    except OSError:
        return nothing_read(READER_TV, N_log("menu_base.prop couldn't be read"), theirs=True)
    words, picture = _sheet_reader(folder, read, lambda picture: _wb_groups(props, picture))
    words = _named_words(words, props, is_word)     # (as a film's: its objects' names join split readings)
    pic = lambda name: picture(name) if (pictures and name) else None
    episodes = []
    for name, o in props.items():
        m = re.match(r"episode(\d+)$", name)
        if m and o.get("type") == "EpisodeButton" and o.get("discName") == label and (o.get("playlistNumber") or "").isdigit():
            number = int(o.get("episodeStringName") or m.group(1))
            # (its number off: as a word anywhere, and leading with the icon's edge read on it -- Arrow S1 D3's "13]
            # Betrayal"; test_an_episodes_number_comes_off_its_words_with_its_icons_edge)
            said = re.sub(r"^\W*0*%d\S*" % number, " ", words(_own_image(o)).strip())
            said = re.sub(r"\b0*%d\b" % number, " ", said)
            episodes.append({"num": int(o["playlistNumber"]), "number": number,
                             "words": re.sub(r"\s+", " ", said).strip(), "picture": pic(_own_image(o))})
    if not episodes:
        # (episode buttons, none for this label: something to look at; none at all: a film disc)
        listed = any(o.get("type") == "EpisodeButton" for o in props.values())
        return nothing_read(READER_TV, N_log("no episode button for the disc's label") if listed else
                            N_log("no episode buttons (a film disc)"), theirs=listed)
    own = {n for n, o in states.items() if o.get("discName") == label}
    pressed = lambda o: _PLAY_EC.match(o.get("onEnterPressed") or "")
    scissors = {}
    for name, o in props.items():
        m, e = pressed(o), re.match(r"episode(\d+)scis$", name)
        if m and e and m.group(1) in own:
            scissors[int(m.group(2))] = int(e.group(1))
    from . import menutree
    tree = _wb_tree(props)
    titles = [{"num": int(b["playlist"][:5]), "kind": "extra", "words": b["read"], "under": b["under"],
               "of_episode": scissors.get(int(b["playlist"][:5])), "picture": pic(b["button"])}
              for b in _wb_pressed(props, lambda state: state in own, words,
                                   leave=lambda name: re.match(r"episode\d+scis$", name), tree=tree)]
    listed = {t["num"] for t in titles}
    for num, number in scissors.items():
        if num not in listed:
            titles.append({"num": num, "kind": "extra", "words": "", "under": "", "of_episode": number, "picture": None})
    places = menutree.title_places(tree, words)      # (each extra's way from the menu bar: "Special Features")
    for t in titles:
        if places.get(t["num"], {}).get("trail"):
            t["trail"] = places[t["num"]]["trail"]
    season = re.search(r"_S(\d+)(?:_|$)", label, re.I)
    try:
        number = (_props(os.path.join(shared, "disc_set.prop")).get(label) or {}).get("discNum") if shared else None
    except OSError:
        number = None
    return {"season": int(season.group(1)) if season else None, "disc": int(number) if (number or "").isdigit() else None,
            "episodes": sorted(episodes, key=lambda e: e["number"]), "titles": titles}
