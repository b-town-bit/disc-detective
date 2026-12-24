"""Sony Pictures' BD-J framework ("radius", Muppets from Space's Blu-ray): its menu project
(BDMV/JAR/<folder>/bluray-project.bin: each playlist by name, number, frame rate and running time; menu_project), the
project's own title (project_title), and the menus' words in its Java code, a table per page (menu_texts), on the menu
tree (_project_tree). The names are the menus' own words, exact: no picture to read."""
import os
import re
import struct

from .bdfiles import _u16, _u32, nothing_read
from .bdmodel import _joined_lines
from .i18n import N_log

READER = N_log("Sony's menu project")


PROJECT_NAMES = ("bluray-project.bin", "bluray_project.bin")   # (the second Winter Soldier's 4K's)


ENTRY_RE = re.compile(rb"(?:F?PL_|SF_|TMPL )[ -~]{2,60}")


def project_title(root):
    """The name a menu project gives itself, its film's as a rule (Sony's: "Muppets_From_Space"
    first in bluray-project.bin): "Muppets From Space"; None without one. For a disc whose
    label says nothing (LOGICAL_VOLUME_ID) or in shorthand (HP4), a name to search by."""
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        folders = sorted(os.listdir(jar))
    except OSError:
        return None
    for f in folders:
        for name in PROJECT_NAMES:
            try:
                with open(os.path.join(jar, f, name), "rb") as fh:
                    d = fh.read(256)
            except OSError:
                continue
            n = _u16(d, 0) if len(d) >= 2 else 0
            text = d[2:2 + n].decode("ascii", "replace") if 2 < n < 120 else ""
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_ '&:.,!-]+", text) and re.search(r"[A-Za-z]{3}", text):
                return re.sub(r"\s+", " ", text.replace("_", " ")).strip()
    return None


PROJECT_PAD = 2          # bytes: the zero before an entry's playlist number in the second layout (Winter Soldier 4K)


PROJECT_WORD_MAX = 8     # letters: the short word after its number there ("2D"), at most


PROJECT_ENTRY_TAIL = 12  # bytes after its name or word: playlist number, frame rate, running time


def menu_project(root):
    """The playlists a disc's menu project names (Sony's BD-J framework: bluray-project.bin
    under BDMV/JAR): [{"name": "SF_Cardshark_Serenade", "playlist": "00745.mpls", "fps", "seconds"}],
    in the file's order, each playlist once (its first name). [] for a disc without one. An entry's
    playlist number may have a zero before it and a short word after it, before its frame rate (Winter
    Soldier's 4K, bluray_project.bin: "FPL_MainFeature" 0 800 "2D" 23.976 8154.1)."""
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        folders = sorted(os.listdir(jar))
    except OSError:
        return nothing_read(READER, N_log("no BDMV/JAR folder")) or []
    out, seen, found = [], set(), False
    for f in folders:
        for name in PROJECT_NAMES:
            path = os.path.join(jar, f, name)
            try:
                with open(path, "rb") as fh:
                    d = fh.read()
            except OSError:
                continue
            found = True
            for m in ENTRY_RE.finditer(d):
                i = m.end()
                if i + 12 > len(d):
                    continue
                if _u32(d, i) == 0 and i + PROJECT_PAD + PROJECT_ENTRY_TAIL <= len(d):
                    i += PROJECT_PAD            # (a two-byte zero first: Winter Soldier's 4K's)
                pid = _u32(d, i)
                n = _u16(d, i + 4)
                if 0 < n <= PROJECT_WORD_MAX and i + 2 + n + PROJECT_ENTRY_TAIL <= len(d) and \
                        re.fullmatch(rb"[ -~]+", d[i + 6:i + 6 + n]):
                    i += 2 + n                  # (its word, after its length: "2D")
                fps, secs = struct.unpack(">f", d[i + 4:i + 8])[0], struct.unpack(">f", d[i + 8:i + 12])[0]
                # (a name followed by a playlist's number, a video frame rate and a time: an entry)
                if not (0 < pid < 100000 and 20 <= fps <= 61 and 0 < secs < 200000):
                    continue
                pl = "%05d.mpls" % pid
                if pl in seen:
                    continue
                seen.add(pl)
                out.append({"name": m.group().decode("ascii"), "playlist": pl, "fps": round(fps, 3),
                            "seconds": round(secs, 1)})
    if not out:
        nothing_read(READER, N_log("its project file names no playlist") if found else N_log("no project file"),
                     theirs=found)
    return out


# ---- the menus' own words, in their Java code (Sony's framework: a table per menu page and
# language, each button's text and the title it plays) ----

def _class_strings(b):
    """The string constants each method of a Java class file loads, in order (ldc, ldc_w):
    [[...], ...]. [] for what isn't a class file this reads."""
    if b[:4] != b"\xca\xfe\xba\xbe":
        return []
    n, o, pool, i = _u16(b, 8), 10, {}, 1
    while i < n:
        tag = b[o]
        if tag == 1:
            ln = _u16(b, o + 1)
            pool[i] = ("utf8", b[o + 3:o + 3 + ln].decode("utf-8", "replace"))
            o += 3 + ln
        elif tag in (3, 4):
            o += 5
        elif tag in (5, 6):
            o += 9
            i += 1
        elif tag in (7, 8, 16, 19, 20):
            pool[i] = ("string", _u16(b, o + 1)) if tag == 8 else None
            o += 3
        elif tag in (9, 10, 11, 12, 17, 18):
            o += 5
        elif tag == 15:
            o += 4
        else:
            return []
        i += 1
    o += 6
    o += 2 + 2 * _u16(b, o)                       # (its interfaces)

    def members(o, codes):
        """Walk a class file's members (fields or methods) at offset o, putting each Code attribute's bytes in
        codes; returns the offset after them."""
        count = _u16(b, o)
        o += 2
        for _ in range(count):
            na = _u16(b, o + 6)
            o += 8
            for _ in range(na):
                an, al = _u16(b, o), _u32(b, o + 2)
                if (pool.get(an) or ("", ""))[1] == "Code":
                    codes.append(b[o + 14:o + 14 + _u32(b, o + 10)])
                o += 6 + al
        return o
    codes = []
    o = members(o, [])                            # fields (no code)
    members(o, codes)
    out = []
    for code in codes:
        seq = []
        for k in range(len(code) - 1):
            idx = code[k + 1] if code[k] == 0x12 else _u16(code, k + 1) if code[k] == 0x13 and k + 2 < len(code) else None
            e = pool.get(idx) if idx else None
            if e and e[0] == "string" and (pool.get(e[1]) or ("",))[0] == "utf8":
                seq.append(pool[e[1]][1])
        out.append(seq)
    return out


MENU_ID_RE = re.compile(r"^(?:F?PL_|SF_)")


MENU_NOISE_RE = re.compile(r"^(?:font\d*|text_\d+|[a-z0-9]+(?:_[a-z0-9]+)+|[a-z]{1,8}\d*)$")


def button_texts(seq):
    """A menu page's buttons, from the strings its code loads: [(text, the title id it plays)],
    in the page's order. Each button's text comes once per state (normal, selected...), then
    the id of what it plays ("Cardshark Serenade" ... "SF_Cardshark_Serenade"); the id last
    before the next text is its."""
    pairs, text = [], None
    for s in seq:
        if MENU_ID_RE.match(s):
            if text is not None:
                if pairs and pairs[-1][0] == text:
                    pairs[-1] = (text, s)
                else:
                    pairs.append((text, s))
        elif s.strip() and not MENU_NOISE_RE.match(s):
            text = s
    return pairs


def _key(name):
    """A title id to compare by: "SF_Excuse Me_Pepe" and "SF_ExcuseMe_Pepe" alike."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def menu_texts(root, entries):
    """The menus' own words for the titles a menu project names (entries: menu_project()),
    {playlist: text}, from the menu application's Java code (BDMV/JAR/*.jar): the page tables
    whose ids are this disc's (another film's left in the framework aren't), each id one
    text; of a page's languages, the one whose words are most its ids' (English, on Muppets
    from Space: "Expectorating\\nExtraterrestrials" for SF_Expectorating). Lines joined:
    "Expectorating Extraterrestrials". {} when there's none. Read off the menu tree (_project_tree): each title
    its first button's words."""
    tree = _project_tree(root, entries)
    out = {}
    for page in tree["pages"].values():
        for b in page["buttons"]:
            btn = tree["buttons"][b]
            out.setdefault("%05d.mpls" % btn["action"]["plays"], btn["words"])
    return out


def _project_tree(root, entries):
    """A menu project's pages as a menu tree (menutree), partial: each page table in the menu application's Java code
    (BDMV/JAR/*.jar) naming this disc's titles (entries: menu_project()) a page, by its jar, class and method
    ("00000.jar:a/b.class#3"); its buttons in order, each the title it plays and its words, lines joined. Of a
    page's languages, the one whose words are most its ids' (menu_texts). No links between pages, no root, no
    pictures: the code's tables say none. An empty tree when there's none."""
    import zipfile
    from . import menutree
    tree = menutree.new("its menu project's code")
    ids = {_key(e["name"]): e["playlist"] for e in entries}
    named = {e["playlist"]: e["name"] for e in entries}
    jar = os.path.join(root, "BDMV", "JAR")
    try:
        jars = [os.path.join(jar, f) for f in sorted(os.listdir(jar)) if f.lower().endswith(".jar")]
    except OSError:
        return tree
    words = lambda s: set(re.findall(r"[a-z0-9]{3,}", s.lower().replace("_", " ")))
    best = {}                                      # {the page's ids, as a set: (how English it is, {playlist: text}, its id)}
    for path in jars:
        try:
            z = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile):
            continue
        for name in z.namelist():
            if not name.endswith(".class"):
                continue
            try:
                seqs = _class_strings(z.read(name))
            except (ValueError, IndexError, struct.error):
                continue
            for k, seq in enumerate(seqs):
                pairs = [(t, ids[_key(i)]) for t, i in button_texts(seq) if _key(i) in ids]
                plays = [p for _, p in pairs]
                if len(pairs) < 2 or len(set(plays)) != len(plays):      # (each title once: else unsure)
                    continue
                fit = sum(len(words(t) & words(named[p])) for t, p in pairs) / len(pairs)
                page = frozenset(plays)
                if page not in best or fit > best[page][0]:
                    best[page] = (fit, {p: t for t, p in pairs}, "%s:%s#%d" % (os.path.basename(path), name, k))
    for fit, texts, page in best.values():
        if fit <= 0:
            continue
        menutree.add_page(tree, page)
        for i, (p, t) in enumerate(texts.items()):
            menutree.add_button(tree, page, "%s/%d" % (page, i), {"plays": int(p[:5]), "chapter": None},
                                words=_joined_lines(t))
    return tree
