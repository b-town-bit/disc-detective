"""The menu tree (menutree): one form for every disc's menus, the way to each page and title worked out from it."""
from disc_detective import bdfiles, menutree


def hocus():
    """Hocus Pocus's Blu-ray, as its layout files have it: the main menu, Bonus Features, a page of its own for
    the trivia edition (its button only "Play"), an audio page; a pop-up no button opens."""
    t = menutree.new("test")
    t["root"] = "MM"
    menutree.add_button(t, "MM", "MM/PLAY", {"plays": 409, "chapter": None}, words="Play")
    menutree.add_button(t, "MM", "MM/BF", {"opens": "BF"}, words="Bonus Features")
    menutree.add_button(t, "MM", "MM/SU", {"opens": "AO"}, words="Set Up")
    menutree.add_button(t, "BF", "BF/1", {"opens": "TR"}, words="We Love Hocus Pocus: Trivia And Treats Edition")
    menutree.add_button(t, "BF", "BF/2", {"plays": 131, "chapter": 0}, words="Original Production Featurette")
    menutree.add_button(t, "BF", "BF/back", {"opens": "MM"}, words="Back")
    menutree.add_button(t, "TR", "TR/1", {"plays": 130, "chapter": 0}, words="Play")
    menutree.add_button(t, "AO", "AO/1", {"sets": "audio"}, words="English")
    menutree.add_button(t, "PU", "PU/menu", {"does": "other"}, words="Menu")
    menutree.add_button(t, "SS", "SS/5", {"plays": 100, "chapter": 4}, words="Scene 5")
    return t


def test_each_page_and_title_has_its_way_from_the_main_menu():
    t = hocus()
    ways = menutree.page_ways(t)
    assert ways == {"MM": [], "BF": ["MM/BF"], "AO": ["MM/SU"], "TR": ["MM/BF", "BF/1"]}   # (the pop-up not reached)
    titles = menutree.title_ways(t)
    assert titles == {409: ["MM/PLAY"], 131: ["MM/BF", "BF/2"], 130: ["MM/BF", "BF/1", "TR/1"]}   # (a scene not)
    # (the words on the way, the button playing it left off: the picture window's "Main Menu › ..." line)
    assert menutree.trail(t, titles[130]) == ["Bonus Features", "We Love Hocus Pocus: Trivia And Treats Edition"]
    assert menutree.trail(t, titles[409]) == []
    # a page's heading: the button opening it, unless the page has a name of its own
    assert menutree.heading(t, "TR") == "We Love Hocus Pocus: Trivia And Treats Edition"
    menutree.add_page(t, "BF", name="Bonus Material")
    assert menutree.heading(t, "BF") == "Bonus Material" and menutree.heading(t, "MM") is None


def test_words_are_read_off_pictures_only_where_needed():
    t = hocus()
    t["buttons"]["MM/BF"].update(words=None, picture="bf.png")
    t["buttons"]["BF/1"].update(words=None, picture=None)          # (no picture: left out, not guessed)
    read = []
    got = menutree.trail(t, ["MM/BF", "BF/1", "TR/1"], lambda pic: read.append(pic) or " Bonus\nFeatures ")
    assert got == ["Bonus Features"] and read == ["bf.png"]
    menutree.trail(t, ["MM/BF", "TR/1"], lambda pic: read.append(pic) or "again")
    assert read == ["bf.png"]                                       # (read once)


def test_each_titles_place_comes_from_one_shared_step():
    """Every reader names its titles by title_places (before 2026-12-14 each of the four BD-J readers worked out
    ways and trails its own way): the page and button playing it, its picture, the words on its way, and whether
    every step had words -- the code-table reader keeps only whole trails."""
    t = hocus()
    t["buttons"]["TR/1"]["picture"] = "play.png"
    places = menutree.title_places(t)
    assert set(places) == {409, 131, 130}                            # (a scene's chapter not a title)
    assert places[130] == {"page": "TR", "button": "TR/1", "picture": "play.png", "whole": True,
                           "trail": ["Bonus Features", "We Love Hocus Pocus: Trivia And Treats Edition"]}
    assert places[409]["trail"] == [] and places[409]["whole"]
    t["buttons"]["BF/1"].update(words=None, picture="trivia.png")    # (a step with no words read: not whole)
    places = menutree.title_places(t)
    assert places[130]["trail"] == ["Bonus Features"] and not places[130]["whole"]
    assert menutree.title_places(t, lambda pic: "Trivia")[130] == dict(places[130], trail=["Bonus Features", "Trivia"],
                                                                         whole=True)
    assert menutree.title_places(None) == {}


def test_a_pop_up_is_a_way_in_of_its_own_after_the_root():
    """A page the remote's pop-up key opens ("popups") starts ways of its own, after the root's: The Great Mouse
    Detective's pop-up Menus button plays 50, no button on the main menu opening its page (before 2026-12-14 that
    title reached by no way, coverage's "all ways" gap). A page both reach keeps the root's way."""
    tree = menutree.new("test")
    menutree.add_button(tree, "MM", "MM/BF", {"opens": "BF"})
    menutree.add_button(tree, "BF", "BF/1", {"plays": 130, "chapter": None})
    menutree.add_button(tree, "PU", "PU/Menus", {"plays": 50, "chapter": None})
    menutree.add_button(tree, "PU", "PU/BF", {"opens": "BF"})
    tree["root"] = "MM"
    assert menutree.title_ways(tree) == {130: ["MM/BF", "BF/1"]}
    assert menutree.missing(menutree.coverage(tree)) == ["all ways", "pictures"]
    tree["popups"] = ["PU", "no such page"]
    assert menutree.page_ways(tree) == {"MM": [], "PU": [], "BF": ["MM/BF"]}
    assert menutree.title_ways(tree) == {130: ["MM/BF", "BF/1"], 50: ["PU/Menus"]}
    assert menutree.missing(menutree.coverage(tree)) == ["pictures"]
    tree["root"] = None             # (no root, no ways: a pop-up alone isn't the menu)
    assert menutree.page_ways(tree) == {}


def test_a_partial_tree_keeps_what_its_files_say_and_names_what_they_dont():
    """Every reader fills the tree, even one whose files give only part of it (the user, 2026-12-14): Sony's menu
    project names what its buttons play and nothing of its pages -- buttons on no page, no pictures. What they play
    still counts (played); the checklist names the parts left out."""
    sony = menutree.new("test")
    menutree.add_button(sony, None, "project/1", {"plays": 1, "chapter": None})
    menutree.add_button(sony, None, "project/2", {"plays": 40, "chapter": 0})
    menutree.add_button(sony, None, "project/3", {"plays": 40, "chapter": 3})      # (a scene: not its own title)
    assert sony["pages"] == {} and sony["buttons"]["project/1"]["page"] is None
    assert menutree.played(sony) == {1: ["project/1"], 40: ["project/2"]}
    assert menutree.title_places(sony) == {} and menutree.heading(sony, "anything") is None
    cov = menutree.coverage(sony)
    assert (cov["buttons"], cov["loose"], cov["plays"], cov["played"], cov["titles"]) == (3, 3, 3, 2, 0)
    assert menutree.missing(cov) == ["pages", "button pages", "root", "ways", "pictures"]

    # (most of a tree known, one page's way in not: Toy Story 3's scrolling list, its other extras on no linked page)
    t = hocus()
    menutree.add_button(t, "LIST", "LIST/1", {"plays": 150, "chapter": 0}, picture="list.png")
    assert 150 in menutree.played(t) and 150 not in menutree.title_places(t)
    assert menutree.missing(menutree.coverage(t)) == ["all ways"]


def test_every_readers_trail_names_pages_the_same_way():
    """One rule for every trail (since 2026-12-14: the crawl's, the file readers' kept every worded step): a Next,
    a Back, an arrow names no page and is left out, a name twice running kept once -- but a way through a Next is
    still read whole (the code-table reader keeps only whole trails)."""
    t = hocus()
    menutree.add_button(t, "TR", "TR/next", {"opens": "TR2"}, words="Next")
    menutree.add_button(t, "TR2", "TR2/again", {"opens": "TR3"}, words=" We Love Hocus Pocus:\nTrivia And Treats Edition")
    menutree.add_button(t, "TR3", "TR3/1", {"plays": 140, "chapter": 0}, words="Play")
    place = menutree.title_places(t)[140]
    assert place["trail"] == ["Bonus Features", "We Love Hocus Pocus: Trivia And Treats Edition"] and place["whole"]
    assert menutree.step_names(t, ["MM/BF", "nowhere", "TR/next"]) == ["Bonus Features"]


def test_a_crawls_way_in_is_the_one_it_took_as_far_back_as_known():
    """A crawl knows how it reached each page ("by": its route's last press): the way in follows those back to the
    first menu, or to a page whose way in isn't known; round a loop, short of the page it came back to."""
    t = menutree.new("test")
    menutree.add_button(t, "MM", "MM/BF", {"opens": "BF"}, words="Bonus Features")
    menutree.add_button(t, "BF", "BF/next", {"opens": "BF2"}, words="Next")
    menutree.add_button(t, "BF2", "BF2/back", {"opens": "BF"}, words="Back")
    t["pages"]["BF"]["by"], t["pages"]["BF2"]["by"] = "MM/BF", "BF/next"
    assert menutree.way_in(t, "BF2") == ["MM/BF", "BF/next"] and menutree.way_in(t, "MM") == []
    t["pages"]["BF"]["by"] = "BF2/back"                                     # (a loop: BF from BF2, BF2 from BF)
    assert menutree.way_in(t, "BF2") == ["BF/next"]


def test_no_root_no_ways():
    t = hocus()
    t["root"] = None
    assert menutree.page_ways(t) == {} and menutree.title_ways(t) == {}


def test_coverage_counts_each_part_a_reader_filled_and_names_the_ones_left_empty():
    """Which parts of the form a layout's files give: a full tree none missing; a reader that knows only buttons
    and what they play (a code table) missing its pages' ways in, its root, and the pictures."""
    tree = menutree.new("test")
    menutree.add_button(tree, "main", "main/1", {"opens": "bonus"}, words="Bonus Features")
    menutree.add_button(tree, "main", "main/2", {"sets": "audio"}, picture=object())
    menutree.add_button(tree, "bonus", "bonus/1", {"plays": 31, "chapter": 0}, picture=object())
    tree["root"] = "main"
    cov = menutree.coverage(tree)
    assert (cov["pages"], cov["buttons"], cov["opens"], cov["sets"], cov["plays"], cov["none"]) == (2, 3, 1, 1, 1, 0)
    assert (cov["reached"], cov["titles"], cov["pictures"], cov["words"]) == (2, 1, 2, 1)
    assert menutree.missing(cov) == []

    bare = menutree.new("test")
    menutree.add_button(bare, "p", "p/1", {"plays": 31})
    assert menutree.missing(menutree.coverage(bare)) == ["root", "ways", "pictures"]
    assert menutree.missing(menutree.coverage(menutree.new("test"))) == ["pages", "buttons", "actions", "root",
                                                                       "ways", "pictures"]


def test_one_root_rule_a_page_the_files_point_to_stays_the_root_a_guess_never_made():
    """Every reader picks its root by one rule (menutree.find_root, 2026-12-24: the XML layout had its own copy):
    of the candidates, the one reaching the most pages, the first of those alike. Candidates the files point to (a
    layout's backdrop pages, a code table's first pages made) keep one even when it reaches no other page; with
    none given, every page no button opens is tried and nothing is guessed when none reaches another."""
    tree = menutree.new("test")
    menutree.add_button(tree, "main", "main/0", {"opens": "extras"})
    menutree.add_button(tree, "extras", "extras/0", {"plays": 5, "chapter": None})
    menutree.add_button(tree, "lone", "lone/0", {"plays": 6, "chapter": None})
    assert menutree.find_root(tree, ["lone", "main"]) == "main"         # (the one reaching the most)
    assert menutree.find_root(tree, ["lone"]) == "lone"                 # (stated: kept, reaching no other)
    assert menutree.find_root(tree) == "main"                           # (unstated: main reaches extras)
    flat = menutree.new("test")
    menutree.add_button(flat, "a", "a/0", {"plays": 1, "chapter": None})
    menutree.add_button(flat, "b", "b/0", {"plays": 2, "chapter": None})
    assert menutree.find_root(flat) is None and flat["root"] is None    # (no links: no page guessed)
    assert menutree.find_root(flat, ["b", "a"]) == "b"                  # (alike: the first)


def test_the_page_each_class_of_a_menus_code_is_made_for_is_read_one_way():
    """Which page each class of a menu's code is made for (bdfiles.pages_made, 2026-12-24: the streams and
    playlist-table readers each had their own copy): the name it's first made with, in the order the code makes
    them -- Toy Story 3's hw made with "BonusMenu"; names given, only those."""
    calls = [("a.class", "x()V", [("new", "hw"), ("str", "MainMenu"), ("call", "hw.<init>(Ljava/lang/String;)V"),
                                  ("new", "hw"), ("str", "Other"), ("call", "hw.<init>(Ljava/lang/String;)V")]),
             ("b.class", "y()V", [("new", "gr"), ("str", "BonusMenu"), ("int", 2), ("call", "gr.<init>(Ljava/lang/String;I)V"),
                                  ("new", "zz"), ("str", "NotAPage"), ("call", "zz.<init>(Ljava/lang/String;)V")])]
    assert bdfiles.pages_made(calls) == {"hw": "MainMenu", "gr": "BonusMenu", "zz": "NotAPage"}
    assert list(bdfiles.pages_made(calls, {"MainMenu", "BonusMenu"}).values()) == ["MainMenu", "BonusMenu"]
