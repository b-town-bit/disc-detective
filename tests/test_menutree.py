"""The menu tree (menutree): one form for every disc's menus, the way to each page and title worked out from it."""
from disc_detective import menutree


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
