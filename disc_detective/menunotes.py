"""What a disc's files say of its titles beside their buttons -- the menu tree's "notes" (menutree) -- and how a button's
reading is put right by them.

A note is never a title's name (the authors' shorthand: Enchanted's "Nathaniel" for "5. Nathaniel's Revelation"):
its words only check a reading, their spelling and letter case as typed (hinted). Notes come from:
  - a menu template's streams.xml, each video's comment ("<DS_1>00008</DS_1><!-- Lock Hair -->": bdmenus' reader);
  - a table of names in the menu's code (name_table: Thor: The Dark World's Blu-ray).
"""

import logging
import os
import re
import struct
import zipfile

from . import i18n

logger = logging.getLogger("disc_detective")

NAME_TABLE_ROWS = 3       # a table of names has at least this many rows (fewer: a few strings by chance)
NAME_TABLE = "name table"


def _typed(name):
    """A typed name's words, as the files spell them: underscores as spaces ("A_Brothers_Journey_Thor_Loki_Play
    All" -> "A Brothers Journey Thor Loki Play All")."""
    return " ".join(re.sub(r"_+", " ", name or "").split())


def _table_rows(seq, have):
    """A method's rows of a table of names: [(playlist number, section, name)] -- a number, a new object, then two
    strings, its section and its name ("213 new dv 'Featurette' 'Exclusive_Look_Captain_America_The_Winter_
    Soldier'"), the number one of the disc's playlists (have)."""
    rows = []
    for i in range(len(seq) - 3):
        (k0, num), (k1, _cls), (k2, section), (k3, name) = seq[i:i + 4]
        if k0 == "int" and k1 == "new" and k2 == k3 == "str" and num in have:
            rows.append((num, section, name))
    return rows


def name_table(root):
    """A menu's table of its titles' names in its code (BDMV/JAR/*.jar), by its layout alone: a method making, for
    NAME_TABLE_ROWS or more of the disc's playlists each, an object of its section and its typed name, most of
    those names words joined by underscores. {playlist number: [{"from", "text", "section"}]} (menutree's notes),
    {} for none. Never more than the files spell.

    Example: Thor: The Dark World's Blu-ray, class ki: 213 'Featurette' 'Exclusive_Look_Captain_America_The_
    Winter_Soldier'; 215 'Deleted Scenes' 'Play_All'. (A table of US states, "1 new ar 'Alaska' 'AK'", isn't one:
    no names joined so.)"""
    from . import bdjclass
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        have = {int(f[:5]) for f in os.listdir(os.path.join(root, "BDMV", "PLAYLIST"))
                if f.lower().endswith(".mpls") and f[:5].isdigit()}
        jars = sorted(f for f in os.listdir(jar) if f.lower().endswith(".jar"))
    except OSError:
        return {}
    best = []
    for f in jars:
        try:
            methods = bdjclass.jar_methods(os.path.join(jar, f), calls=True, own=True)
        except (OSError, ValueError, IndexError, struct.error, zipfile.BadZipFile) as exc:
            logger.info(i18n.log("menu notes: {jar} not read ({error})", jar=f, error=exc))
            continue
        for _cls, _name, seq in methods:
            rows = _table_rows(seq, have)
            joined = sum(1 for _n, _s, name in rows if "_" in name)
            if len(rows) >= NAME_TABLE_ROWS and 2 * joined >= len(rows) and len(rows) > len(best):
                best = rows
    out = {}
    for num, section, name in best:
        out.setdefault(num, []).append({"from": NAME_TABLE, "text": name, "section": section})
    return out


def _note_cased(words, forms):
    """A reading's words in a mix of cases (not CAPITALS, Capitalised or small) that its notes spell (forms: {letters,
    lower case: as typed}), in the notes' case: "BrotheR's" by "Brothers" -> "Brother's". The rest as read."""
    def fix(m):
        """A word's casing set right by the notes' spelling (forms): only for a word in mixed case whose
        letters the notes spell; all capitals, all small or capitalised words kept as they are."""
        w = m.group(0)
        form = forms.get(re.sub(r"[^a-z]", "", w.lower()))
        if not form or w.isupper() or w.islower() or w[1:].islower():
            return w
        return (w[0].upper() if form[0].isupper() else w[0].lower()) + w[1:].lower()
    return re.sub(r"[A-Za-z]+(?:['’][A-Za-z]+)*", fix, words)


def hinted(words, notes):
    """A button's words as read, put right by its title's notes (notes: their texts, menutree.notes'): a word
    misread a letter or two from one of theirs, theirs ("Lokl" by "Loki"); a word in a mix of cases that they spell,
    in their case ("a BrotheR's Journey Home" by "Brothers") -- unless the reading is lettered in capitals (menus.in_capitals): its
    case is settled as a whole then (menus.nice_name), never word by word. Otherwise as read: the notes never add
    or drop a word."""
    if not words or not notes:
        return words
    from . import menus
    typed = [_typed(n) for n in notes]
    forms = {w.lower(): w for t in typed for w in re.findall(r"[A-Za-z]{3,}", t)}
    spelled = menus.also_fix(words, typed, None, forms) or words
    return spelled if menus.in_capitals(spelled) else _note_cased(spelled, forms)
