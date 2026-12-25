"""File names: where a rip saves each title and what it's called, in Plex's form (its films, shows, seasons, editions,
parts and extras folders), and those names read back. The one place a name's form lives: plain strings and values
in, a path out; never decides what a title is (which cut, which part, which episode: the callers' readers do, in
core and plan) and never looks at the disc or the files.

Later, other media servers (Jellyfin, Emby): a setting picks a format here, beside Plex's (temp/ROADMAP.md).
"""
import os
import re

from .kinds import Type

# Plex's folders for a film's or show's extras, by type ("Other" for the rest)
OTHER = "Other"
EXTRA_FOLDERS = {Type.FEATURETTE: "Featurettes", Type.DELETED_SCENE: "Deleted Scenes", Type.TRAILER: "Trailers",
                 Type.INTERVIEW: "Interviews", "BehindTheScenes": "Behind The Scenes", Type.SHORT: "Shorts",
                 Type.SCENE: "Scenes"}

# Plex's ending for an extra saved beside its episode ("-other" for the rest)
EXTRA_SUFFIXES = {Type.FEATURETTE: "featurette", Type.DELETED_SCENE: "deleted", Type.TRAILER: "trailer", Type.INTERVIEW: "interview",
                  "BehindTheScenes": "behindthescenes", Type.SHORT: "short", Type.SCENE: "scene"}
OTHER_SUFFIX = "other"

NAME_LINE = "%-14s -> %s"     # a scan's name for a title, as its report lists it ("00001.mpls     -> Film/Film.mkv")
NAME_ARROW = " -> "


def clean(s):
    """A name as a file or folder can hold it: a colon becomes " - ", characters Windows refuses are dropped."""
    return re.sub(r'[<>"/\\|?*]', "", re.sub(r"\s*:\s*", " - ", s or "")).strip()


def described(name, description):
    """An extra's file name with the words its menu prints under it, in brackets, as Plex shows it ("Sc. 22 (Big
    Mike talks to Herd)": the user's, 2026-11-17, tried in Plex): no full stop at its end; none, the name alone."""
    said = clean(description).rstrip(" .")
    return "%s (%s)" % (name, said) if name and said else name


def film_folder(name, year, imdb_id):
    """A film's or show's Plex folder with the IMDb id Plex's agents match on: "Hercules (1997) {imdb-tt0119282}"."""
    return "%s (%s) {imdb-%s}" % (clean(name), year or "", imdb_id)


def film_show(name, year):
    """A film's or show's name as its files begin: "Hercules (1997)"."""
    return "%s (%s)" % (clean(name), year or "")


def has_imdb(base):
    """Whether a folder (film_folder's) names its IMDb entry: an edition needs one to be told apart."""
    return "{imdb-" in base


def plain_film_file(name, year):
    """A film not on IMDb: a plain folder of its name, its file named alike ("Film (1950)/Film (1950).mkv")."""
    safe = clean(name)
    folder = "%s (%s)" % (safe, year) if year else safe
    return "%s/%s.mkv" % (folder, folder)


# a part ending, as a label gives it: "pt" or "part", then a number, a number word or a Roman numeral ("- pt1",
# ", Part Two", ": part II"); written back in one form on rip (part_ending)
PART_NUMBERS = {w: n for n, ws in enumerate((("1", "one", "i"), ("2", "two", "ii"), ("3", "three", "iii"),
                                              ("4", "four", "iv"), ("5", "five", "v"), ("6", "six", "vi"),
                                              ("7", "seven", "vii"), ("8", "eight", "viii")), 1) for w in ws}
PART_TAIL = re.compile(r"(?:^|\s*[-\u2013\u2014,:]\s*|\s+)(?:pt|part)\.?\s*(%s)\s*$"
                       % "|".join(sorted(PART_NUMBERS, key=len, reverse=True)), re.I)


def part_tail(text, film=None):
    """A name and the part of its film its ending gives (PART_TAIL): "Extended Edition - part 1" -> ("Extended
    Edition", 1), "pt2" -> ("", 2); no ending -> (text, None). Never a part the film's own name ends in (film:
    "Harry Potter and the Deathly Hallows: Part 1" -- its "Part 1" is its name, not half a disc's)."""
    m = PART_TAIL.search(text or "")
    if not m:
        return text, None
    part = PART_NUMBERS[m.group(1).lower()]
    own = PART_TAIL.search(film or "")
    if own and PART_NUMBERS[own.group(1).lower()] == part:
        return text, None
    return text[:m.start()].strip(), part


def part_ending(part):
    """Plex's ending for one part of a film or episode (" - pt1"), "" for none: Plex stacks the parts as one."""
    return " - pt%d" % part if part else ""


def film_file(base, show, edition=None, part=None):
    """A film's file in Plex's form: its folder, name, edition tag, then part ending ("Film (2001) {imdb-...}/Film
    (2001) {edition-Extended Edition} - pt1.mkv", which Plex stacks as one film of that edition). Edition and part
    stay plain values up to here: another media server's form would be another of these."""
    return "%s/%s%s%s.mkv" % (base, show, " {edition-%s}" % edition if edition else "", part_ending(part))


def edition_of(name):
    """The Plex edition a name carries ("{edition-Extended Edition}" -> "Extended Edition"), or None."""
    m = re.search(r"\{edition-([^}]*)\}", name or "")
    return m.group(1) if m else None


def with_edition(path, edition):
    """A film's path with a Plex edition added, before its part ending (film_file's order): "Film (2001).mkv" ->
    "Film (2001) {edition-4K}.mkv"."""
    stem, ext = os.path.splitext(path)
    name, part = part_tail(stem)
    return "%s {edition-%s}%s%s" % (name, edition, part_ending(part), ext)


def episode_code(season, numbers):
    """An episode's code, several joined: (1, [1, 2]) -> "S01E01-E02"; None when there are no numbers."""
    numbers = sorted(n for n in numbers if n is not None)
    if not numbers:
        return None
    return "S%02dE%02d" % (season, numbers[0]) + "".join("-E%02d" % n for n in numbers[1:])


def season_folder(base, season):
    """A show's season folder: "Show (2011) {imdb-...}/Season 01"."""
    return "%s/Season %02d" % (base, season)


def episode_file(base, show, season, code, title):
    """An episode's file (title already clean): "Show (2011) {imdb-...}/Season 01/Show (2011) - s01e01 - Pilot.mkv"."""
    return "%s/%s - %s - %s.mkv" % (season_folder(base, season), show, code.lower(), title)


def episode_title(title):
    """An episode's name as its file holds it: two names joined with a slash, as a menu has them, joined with " & "
    (a slash would make a folder of the first: "Pilot / Last Baby" -> "Pilot & Last Baby"), then clean."""
    return clean(re.sub(r"\s*/\s*", " & ", title or ""))


def episode_dest(base, show, season, numbers, title):
    """Where a rip saves an episode, or several in one title (numbers): Plex's "s01e01-e02"."""
    return episode_file(base, show, int(season), episode_code(int(season), numbers), episode_title(title))


EPISODE_CODE = re.compile(r"\bs(\d+)e(\d+)((?:-e\d+)*)", re.I)     # episode_code's form, read back
EPISODE_NAME = re.compile(r" - (.+?)\.\w+$")                          # episode_file's name after the code


def episode_in(dest):
    """The season, episode numbers and name a file's name gives (episode_file's: "... - s01e01-e02 - Pilot.mkv" ->
    (1, [1, 2], "Pilot")), or None. The code is found anywhere; the name is what follows it up to the file's ending,
    "" when there's none. The one reader of our episode names (rip plans and Edit titles alike)."""
    code = EPISODE_CODE.search(dest or "")
    if not code:
        return None
    name = EPISODE_NAME.match(dest, code.end())
    return (int(code.group(1)), [int(code.group(2))] + [int(x) for x in re.findall(r"\d+", code.group(3))],
            name.group(1) if name else "")


def unnamed_episode(base, number):
    """An episode nothing names, by its place on the disc: "Show/Episode 03.mkv"."""
    return "%s/Episode %02d.mkv" % (base, number)


def title_name(show, title_id):
    """A title nothing names, by its id: "Film (2001) - 00012_mpls"."""
    return "%s - %s" % (show, title_id.replace(".", "_"))


def other_file(base, name):
    """An extra of no type Plex knows, in its Other folder."""
    return "%s/%s/%s.mkv" % (base, OTHER, name)


def extra_dest(item, name, numbers, episodes, base, season):
    """Where a rip saves an extra, at the level Plex shows it: beside the episode it's tied to (numbers, its label's
    episodes, or None); else in its type's folder under the disc's season (season: None or 0, a disc of no one
    season), else under the show. One tied to an episode with no file known keeps its code, under that season."""
    if numbers:
        home = episodes.get((int(item["season"]), numbers[0]))
        if home:
            return linked_dest(home, name, item.get("type"))
        name = "%s - %s" % (episode_code(int(item["season"]), numbers).lower(), name)
        season = int(item["season"])
    level = season_folder(base, season) if season else base
    return "%s/%s/%s.mkv" % (level, EXTRA_FOLDERS.get(item.get("type"), OTHER), name)


def linked_dest(episode_file, name, kind):
    """An extra Plex shows under its episode: beside it, the episode's whole file name, the extra's
    own, then Plex's ending for its type. Plex doesn't take a dash in the extra's name, so none's
    kept ("Sc. 8-10 - Chuck with Jill": "Sc. 8 to 10 Chuck with Jill"), nor the episode's name
    again ("Pilot Deleted Scene": "Deleted Scene"), the file's saying that already."""
    def plain(text):
        text = re.sub(r"(?<=\d)\s*[-\u2013\u2014]\s*(?=\d)", " to ", text)
        return re.sub(r"\s+", " ", re.sub(r"[-\u2013\u2014]", " ", text)).strip()
    stem = episode_file[:-len(".mkv")]
    words = plain(name)
    episode = re.search(r"\bs\d+e\d+(?:-e\d+)* - (.+)$", stem, re.I)
    opening = plain(episode.group(1)) + " " if episode else None
    if opening and words.lower().startswith(opening.lower()) and words[len(opening):].strip():
        words = words[len(opening):].strip()
    return "%s - %s-%s.mkv" % (stem, words, EXTRA_SUFFIXES.get(kind, OTHER_SUFFIX))


def name_line(source, dest):
    """A scan's name for a title as its report lists it (NAME_LINE)."""
    return NAME_LINE % (source, dest)


def name_lines(names):
    """A report's names as (title id, name) pairs, in order (a line with no title id: ("<the line>", ""))."""
    for n in names or []:
        src, _x, dest = n.partition(NAME_ARROW)
        yield src.strip(), dest.strip()


def plex_names(cand, season=None, episode_guess=None, sources=None, editions=None, part=None):
    """Plex-style names with the IMDb id hint Plex's agents understand. editions: {source: edition}, each named
    {edition-...}, one folder (Plex's version picker). part: which part of its film a movie disc's lone feature is
    (core.film_part), named "- pt1" after any edition, Plex's own way, so its parts stack as one film ("{edition-Extended
    Edition} - pt1"); never with several features (a disc of several cuts holds whole films)."""
    if not cand or not cand.get("imdb_id"):
        return None
    base = film_folder(cand["name"], cand.get("year"), cand["imdb_id"])
    sources = list(sources or [])
    tag = lambda i, dest: name_line(sources[i], dest) if i < len(sources) else dest
    show = film_show(cand["name"], cand.get("year"))
    if cand["kind"] == "movie":
        pt = part if len(sources) <= 1 else None
        if editions:          # one folder, one file per edition: Plex shows them as versions of the film
            return [tag(i, film_file(base, show, clean(editions[src]), pt)) for i, src in enumerate(sources)]
        return [tag(0, film_file(base, show, part=pt))]
    names = []
    for i, g in enumerate((episode_guess or {}).get("guess", [])):
        code, _, title = g.partition(" ")
        names.append(tag(i, episode_file(base, show, season or 0, code, episode_title(title))))
    return names or [(season_folder(base, season) if season is not None else base) + "/"]
