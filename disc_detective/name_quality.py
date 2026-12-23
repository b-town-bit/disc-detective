"""How clean a title's name reads: what OCR leaves in a name that a name written by hand never has -- a button icon
read as a symbol or a lone letter before the words ("0 Neville's Stand", "(1) the Room of Requirement Set"), and
letter case mixed within a word or across the name ("O harry returns TO HOGWARTS"). Used to choose between two names
that already say the same; never judges what a name says, never changes one."""
import re

# (punctuation a name written by hand has; anything else a reading holds is a speck or an icon read as a symbol)
NAME_MARKS = set(" '\u2019&:,.!?-\u2013\u2014()/\"+#;")
LONE_WORDS = {"a", "i"}             # one-letter words a name may begin with ("A Lock of...", "I Am Not Waiting...")
MIXED_LEAST = 3                     # letters of a small-lettered word that marks a reading of mixed case ("harry")


def junk(name):
    """How many marks of a misreading a name holds (0: none): each symbol no hand-written name has (NAME_MARKS), a
    lone letter or digit before its words that isn't a word ("0 Aberforth Dumbledore"), each word with a capital
    after a small letter ("HArRy"; not McDonald), and a name mixing words in capitals with words in small letters
    (one mark: "O harry returns TO HOGWARTS"; DVD, TV, Roman numerals and small words aside).

    Example: "O harry returns TO HOGWARTS" 2, "Harry Returns to Hogwarts" 0."""
    from .menus import CASE_FORMS, ROMAN_RE, SMALL_WORDS
    words = (name or "").split()
    marks = sum(1 for c in name or "" if not c.isalnum() and c not in NAME_MARKS)
    if len(words) > 1 and len(words[0]) == 1 and words[0].isalnum() and words[0].lower() not in LONE_WORDS:
        marks += 1
    marks += sum(1 for w in words if re.search(r"[a-z][A-Z]", re.sub(r"^Ma?c(?=[A-Z])", "", w)))
    plain = [re.sub(r"[^A-Za-z]", "", w) for w in words]
    small = any(len(w) >= MIXED_LEAST and w.islower() and w not in SMALL_WORDS for w in plain)
    shouted = any(len(w) >= 2 and w.isupper() and w.lower() not in CASE_FORMS and not ROMAN_RE.fullmatch(w.lower())
                  for w in plain)
    return marks + (1 if small and shouted else 0)


def cleaner(name, other):
    """Whether name reads cleaner than other: fewer marks of a misreading (junk). A tie is not cleaner."""
    return junk(name) < junk(other)
