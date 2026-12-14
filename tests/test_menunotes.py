"""What a disc's files say of its titles beside their buttons (menunotes; the menu tree's "notes"), and how a
button's reading is put right by them, never named by them."""
from disc_detective import bdmenus, menunotes, menutree


def test_a_titles_notes_put_its_reading_right_never_naming_it():
    """Enchanted's streams.xml comments ("<DS_1>00008</DS_1><!-- Lock Hair -->") and Thor: The Dark World's table
    of names in its code ("Exclusive_Look_Captain_America_The_Winter_Soldier") said what each title is, but only
    went into a bag of words for the whole disc. Kept per title in the tree, they put that title's reading right:
    a misread word by theirs (Enchanted's "Happy Working Sog", "That's how You Rhow"), a word in a mix of cases
    in theirs; a reading lettered in capitals left to be recased as a whole. Never a word added or dropped."""
    assert menunotes.hinted("Happy Working Sog", ["Happy Working Song"]) == "Happy Working Song"
    assert menunotes.hinted("THOR AND FRIGGA Discuss Lokl", ["Thor_And_Frigga_Discuss_Loki"]) == \
        "THOR AND FRIGGA Discuss Loki"
    assert menunotes.hinted("The Story of a BrotheR's Journey Home", ["Brothers_Journey"]) == \
        "The Story of a Brother's Journey Home"
    # (lettered in capitals: its case settled as a whole later, nice_name)
    assert menunotes.hinted("SCorING ThOr: The DArk World WITH BRIAN TYLER",
                            ["Scoring_Thor_The_Dark_World_with_Brian_Tyler"]) == \
        "SCorING ThOr: The DArk World WITH BRIAN TYLER"
    # (the authors' shorthand: never the name, no words added)
    assert menunotes.hinted("5. Nathaniel's Revelation", ["Nathaniel"]) == "5. Nathaniel's Revelation"
    assert menunotes.hinted("Gag Reel", []) == "Gag Reel" and menunotes.hinted(None, ["Gag_Reel"]) is None

    tree = menutree.new("test")
    menutree.add_note(tree, 213, "Exclusive_Look_Captain_America_The_Winter_Soldier", menunotes.NAME_TABLE,
                      "Featurette")
    menutree.add_note(tree, 213, "Exclusive_Look_Captain_America_The_Winter_Soldier", menunotes.NAME_TABLE,
                      "Featurette")
    assert menutree.notes(tree, 213) == ["Exclusive_Look_Captain_America_The_Winter_Soldier"]
    assert menutree.notes(tree, 214) == [] and menutree.notes(None, 213) == []


def test_a_table_of_names_in_a_menus_code_is_found_by_its_layout():
    """Thor: The Dark World's class ki: for each title a number, a new object, its section and its typed name. Its
    rows are the disc's playlists; a table of US states ("1 new ar 'Alaska' 'AK'", on Thor's and WALL-E's BD-Live
    jars) isn't one: no names joined by underscores."""
    seq = [("int", 213), ("new", "dv"), ("str", "Featurette"), ("str", "Exclusive_Look_Captain_America"),
           ("call", "dv.<init>"), ("int", 215), ("new", "dv"), ("str", "Deleted Scenes"), ("str", "Play_All"),
           ("int", 999), ("new", "dv"), ("str", "Bonus"), ("str", "Not_On_The_Disc")]
    assert menunotes._table_rows(seq, {213, 215}) == [(213, "Featurette", "Exclusive_Look_Captain_America"),
                                                      (215, "Deleted Scenes", "Play_All")]
    assert menunotes._typed("A_Brothers_Journey_Thor_Loki_Play All") == "A Brothers Journey Thor Loki Play All"


def test_model_entries_hand_each_titles_notes_to_its_reading():
    """The one step every menu-file reader's titles go through (bdmenus.model_entries) puts each title's reading
    right by its notes, whichever reader gave them."""
    titles = [{"num": 5, "kind": "extra", "words": "Happy Working Sog", "notes": ["Happy Working Song"]},
              {"num": 6, "kind": "extra", "words": "Gag Reel"}]
    _entries, texts = bdmenus.model_entries({"film": {"num": 1}, "titles": titles}, lambda num: ["%05d" % num])
    assert texts == {"00005.mpls": "Happy Working Song", "00006.mpls": "Gag Reel"}
