"""A Blu-ray's HDMV menus from its own files, nothing played: the hdmv-menus library (when installed) runs
the disc's programs to find every menu it can reach and what each button does; here each page is drawn,
each button's words read off its own picture, and the whole put in the DVD crawl's shape (menus.crawl's
"pages"), so one set of rules names the titles (menus.menu_titles). Replaces the VLC crawl for a disc whose
menus are HDMV, when the library is there; the crawl stays for when it isn't.

Decryption: the user's own MakeMKV library (libmmbd, the libaacs interface), as VLC uses it here; this
ships, fetches and searches for nothing else."""
import json
import os
import re

from . import bdmenus, i18n, menus

SIZE = (720, 480)               # the pages' size as the rules and Edit titles have them (a DVD's)
BACKGROUND = (0, 0, 0, 255)     # what a page and a button are drawn over, to read and to show


def available():
    """Whether the hdmv-menus library is installed."""
    try:
        import hdmv_menus  # noqa: F401
        return True
    except ImportError:
        return False


def aacs_library():
    """The user's libaacs-compatible library (MakeMKV's libmmbd, where MakeMKV or VLC keeps it: bdmenus.mmbd_library,
    Linux's and macOS's places too), or None."""
    return bdmenus.mmbd_library()


def encrypted(root):
    """Whether a Blu-ray (a drive, or a copy of its folders) is encrypted: not when its BDMV folder has no AACS one
    beside it, as MakeMKV's decrypted backup hasn't -- the decryption library won't open that ("couldn't open the
    disc": Chuck S2 D2's, 2026-12-03). Anything not seen so: encrypted, as a disc is."""
    from . import core
    return not (core.find_child(root, "BDMV") and core.find_child(root, "AACS") is None)


def aacs_for(root):
    """The decryption library to open this Blu-ray with (aacs_library), or None when it isn't encrypted."""
    return aacs_library() if encrypted(root) else None


CLEAR = (0, 0, 0, 0)            # a page drawn over nothing: laid over its video's still, the picture Edit titles shows
PHOTO_AT = 3                    # seconds into the menu's video for its still: past a fade from black
PHOTO_BYTES = 16 << 20          # of its clip read for it: about 4 seconds of HD video (Harry Potter 1's: 0.8 s a still)
DARK = 12                       # a still this dark on average (0-255): black, or nearly: a later frame taken
MENU_PAGE_SECONDS = 120         # a menu page's playlist, as long as this at most (Harry Potter 1's: 34 s and less)
MENU_PAGE_BLANK = 2             # seconds: a playlist this short only sets a menu going (Harry Potter 1's 00027: 0 s)


def menu_video(cm, model, titles=()):
    """The clip whose video shows under a menu (plan["menus"]'s cm): the menu's own, when it's in the video's clip
    ("multiplexed"); else the first clip of what plays while it shows, its way there ending "plays N" (a pop-up
    over the film, a menu over a loop of its own: Harry Potter 1's 00030, over 00027's 00026), as the scan has it
    (its titles' clip_list: every playlist's). None: nothing known to show under it."""
    if model == "multiplexed":
        return cm["stream"]["clip"]
    steps = cm.get("path") or []
    hit = re.fullmatch(r"plays (\d+)", steps[-1]) if steps else None
    if not hit:
        return None
    pl = "%05d.mpls" % int(hit.group(1))
    known = next((t for t in titles if t.get("id") == pl), None)
    clips = [c for c in ((known or {}).get("clip_list") or "").split(",") if c]
    return clips[0] if clips else None


def unreadable_menus(plan, title_for, log=print):
    """The menu streams the disc itself wouldn't give (a crawl plan's "unreadable", hdmv-menus 0.1.5 on: a damaged or
    dirty stretch, core.disc_read_error; not a clip missing): [{"file", "what": "menu", "error", "titles": those whose
    menu it is, by the playlists naming it}] (Hitch's film's pop-up, 00039, a CRC error: 00034.mpls). Each told in
    the log."""
    from .core import disc_read_error
    out = []
    for u in plan.get("unreadable") or []:
        if u.get("kind") != "read" or not disc_read_error(code=u.get("os_error")):
            continue
        tids = [t for t in (title_for(int(p)) for p in u.get("playlists") or [] if str(p).isdigit()) if t]
        out.append({"file": "%s.m2ts" % u["clip"], "what": "menu", "error": u.get("error") or "", "titles": tids})
        log(i18n.log("hdmv-menus: the disc wouldn't read {file}, the menu of {titles}: {error}", file=out[-1]["file"],
                     titles=", ".join(tids) or "-", error=out[-1]["error"]))
    return out


def unreadable_clips(refused, titles):
    """Clips the disc itself wouldn't give (video_still's refused: [(clip, error)]), as unreadable_menus has them, what
    "video": the titles playing each one (their clip_list)."""
    out = []
    for clip, error in refused:
        tids = [t["id"] for t in titles if clip in (t.get("clip_list") or t.get("clips") or "").split(",")]
        out.append({"file": "%s.m2ts" % clip, "what": "video", "error": error, "titles": tids})
    return out


def video_still(disc, root, clip, log=print, refused=None):
    """A frame of a clip's video, as RGB (Pillow), for a menu page's photo; None if there's no way to one. The
    clip's first PHOTO_BYTES read off the disc as it's open already (hdmv-menus' read_clip: decrypted with the
    user's own library, as the menus were; nothing fetched or shipped), into a temporary file OpenCV decodes, and
    deleted at once; with a library too old for read_clip, the file itself, for an unencrypted copy (a decrypted
    backup) only. PHOTO_AT seconds in, past a fade from black; later, if that's dark, as far as the bytes go.
    refused: a list the disc's own refusal is added to (core.disc_read_error: a damaged or dirty stretch), as
    (clip, error)."""
    import tempfile
    from PIL import Image, ImageStat
    try:
        import cv2
    except ImportError:
        return None
    try:
        if hasattr(disc, "read_clip"):
            data = disc.read_clip(clip, 0, PHOTO_BYTES)
        else:
            path = os.path.join(root, "BDMV", "STREAM", "%s.m2ts" % clip)
            with open(path, "rb") as fh:
                data = fh.read(6144)
                # (a transport stream's first unit, its copy bits set: encrypted; AACS leaves the first 16
                # bytes of a unit, its header and the packet's sync byte, as they are)
                if len(data) > 4 and data[4] == 0x47 and data[0] & 0xC0:
                    return None
                data += fh.read(PHOTO_BYTES - len(data))
    except (OSError, RuntimeError, ValueError) as exc:
        log(i18n.log("hdmv-menus: no still of clip {clip}: {error}", clip=clip, error=exc))
        from .core import disc_read_error
        if refused is not None and isinstance(exc, OSError) and disc_read_error(exc):
            refused.append((clip, str(exc)))
        return None
    if not data:
        return None
    dark = lambda im: sum(ImageStat.Stat(im.convert("L")).mean) < DARK
    fd, path = tempfile.mkstemp(prefix="dd_still_", suffix=".m2ts")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        del data
        cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
        try:
            fps = cap.get(cv2.CAP_PROP_FPS) or 24
            if not 1 <= fps <= 120:
                fps = 24
            got, n = None, 0
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                n += 1
                if n >= PHOTO_AT * fps:
                    got = frame
                    if not dark(Image.fromarray(frame[:, :, ::-1])):
                        break
                elif got is None or n % 8 == 0:
                    got = frame                 # (a short clip: the last frame there is)
        finally:
            cap.release()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return Image.fromarray(got[:, :, ::-1]).convert("RGB") if got is not None else None


def photo(picture, still):
    """A page (or a button lit) as a player shows it: the menu's drawing (its see-through parts and all) over its
    video's still, the still made the drawing's size; RGB, SIZE."""
    from PIL import Image
    drawing = picture.to_pil()
    back = still.convert("RGBA").resize(drawing.size, Image.LANCZOS)
    back.alpha_composite(drawing)
    return back.convert("RGB").resize(SIZE, Image.LANCZOS)


def _rgb(picture):
    """A picture (hdmv_menus.Picture) over the background, as an RGB Pillow image."""
    from PIL import Image
    img = picture.to_pil()
    back = Image.new("RGBA", img.size, BACKGROUND)
    back.alpha_composite(img)
    return back.convert("RGB")


# (a button's name's lines, and the ways to read its picture alone: the DVD's and the Blu-ray's alike)
NAME_SHARE, LIT_SHARE = menus.NAME_SHARE, menus.LIT_SHARE
name_lines, _share = menus.name_lines, menus._share


def _lit(picture, selected):
    """A button's picture over the background, and where its highlight changes it (a mask, white; None
    without a selected picture its size)."""
    img = _rgb(picture)
    if selected is not None and (selected.width, selected.height) == (picture.width, picture.height):
        return img, menus._diff_mask(img, _rgb(selected))
    return img, None


def name_boxes(picture, selected, lines):
    """Of a page's lines (read whole: [(text, box, sure)], its own pixels), a button's name's boxes: in
    its box, and what its highlight changes; without a highlight to go by, its tallest lettering
    (name_lines). Its box's other lines, a heading over its name, a description under it, are the
    page's (Order of the Phoenix's "Additional Footage" over "Additional Scenes")."""
    if picture is None or not lines:
        return []
    x0, y0 = picture.x, picture.y
    mine = [(t, (a - x0, b - y0, c - x0, d - y0), sure, (a, b, c, d)) for t, (a, b, c, d), sure in lines
            if x0 <= (a + c) / 2 <= x0 + picture.width and y0 <= (b + d) / 2 <= y0 + picture.height]
    _, lit = _lit(picture, selected)
    if lit is not None:
        changed = [x[3] for x in mine if _share(lit, x[1]) >= LIT_SHARE]
        if changed:
            return changed
    names = name_lines([x[:3] for x in mine])
    return [x[3] for x in mine if x[0] in names]


def _box(menu, page, b):
    """A button's box on the 720x480 page, by its picture: its normal one, else its selected (a marker
    shown only when it's selected); None with neither."""
    pic = menu.button_image(page, b) or menu.button_image(page, b, "selected")
    if pic is None:
        return None
    sx, sy = SIZE[0] / menu.composition["width"], SIZE[1] / menu.composition["height"]
    return [round(pic.x * sx), round(pic.y * sy), round((pic.x + pic.width) * sx), round((pic.y + pic.height) * sy)]


def beside_names(menu, page, lines, ids=None):
    """{button id: (name, its box on the 720x480 page, how sure)}: buttons too small to hold their names,
    a marker or a pointer (Chuck's ">>"), each given the name beside it as the page's layout has them:
    the DVD's way (menus._tiny_names), off the page's lines read whole (its own pixels). ids: the
    buttons that do something (play, or turn a page); the rest, decoration, own no name: on Chuck's
    episode page each name is a button of its own that does nothing, beside the marker that plays it."""
    from PIL import Image
    if not lines:
        return {}
    rects = {b["id"]: tuple(r) for b in menu.buttons(page) for r in [_box(menu, page, b)]
             if r and (ids is None or b["id"] in ids)}
    w, h = menu.composition["width"], menu.composition["height"]
    frame = Image.new("RGB", (w, h))                    # (its size, for the scale)
    # (the buttons with no words in their boxes: those to name from beside them, whatever their width)
    sx, sy = w / SIZE[0], h / SIZE[1]
    holds = lambda r: any(r[0] * sx <= (a + c) / 2 <= r[2] * sx and r[1] * sy <= (b + d) / 2 <= r[3] * sy
                          for _, (a, b, c, d), _ in lines)
    empty = [list(r) for r in rects.values() if not holds(r)]
    found = menus._tiny_names(frame, [list(r) for r in rects.values()], SIZE, lines=lines, empty=empty)
    out = {bid: found[r] for bid, r in rects.items() if r in found}
    # first, where its highlight shows: the line level with it, nearest beside it (Chuck's ">>", in a
    # box as tall as its row and the page's heading over it: the episode's name, not "EPISODES")
    others = [(r[0] * sx, r[1] * sy, r[2] * sx, r[3] * sy) for r in rects.values() if holds(r)]
    for b in menu.buttons(page):
        r = rects.get(b["id"])
        if r is None or list(r) not in empty:
            continue
        pic, sel = menu.button_image(page, b), menu.button_image(page, b, "selected")
        if pic is None or sel is None:
            continue
        _, lit = _lit(pic, sel)
        lit_box = lit.getbbox() if lit is not None else None
        if not lit_box:
            continue
        hit = menus.level_name((lit_box[0] + pic.x, lit_box[1] + pic.y, lit_box[2] + pic.x, lit_box[3] + pic.y), lines, others)
        if hit:
            t, (a, bb, c, d), sure = hit
            out[b["id"]] = (t, (a / sx, bb / sy, c / sx, d / sy), sure)
    return out


def button_words(picture, read=None, selected=None, page=None, is_word=None):
    """A button's name: name_lines' (selected: its picture selected, for the lines its highlight
    changes), with how sure RapidOCR was of it (its least sure line's; None when read some other way,
    or nothing was). First its own lines of its page's reading (page: [(text, box, sure)], the page's
    pixels, read once at its own size): read in the page, as it shows ("Harry and Cho Under the
    Mistletoe"; alone, "Undr"). Then, while under menus.READ_CONFIDENT, its picture alone (nothing
    behind it), another way each time (_ways); the surest kept; the others' words too, surest first,
    for when the surest isn't words (The Choreography of Magic, surest as "Iagic"): (words, sure,
    others). is_word: a dictionary; a page's reading with a word of four letters or more that isn't
    one has its button read alone too, however sure ("The Mmirror Explosion": alone, "Mirror")."""
    if picture is None:
        return "", None, []
    img, lit = _lit(picture, selected)
    x0, y0 = picture.x, picture.y
    if read is not None:                # (another reader's: the button's picture, all it was given)
        return menus.Words(read(img), (x0, y0, x0 + picture.width, y0 + picture.height)), None, []
    tried = []

    def take(lines, mask, scale=1):
        """Keep a page's reading of a button's name (its lines under mask, the page's place in pixels) in tried;
        True when it's sure enough to stop (READ_CONFIDENT)."""
        names = name_lines(lines, mask)
        kept = [b for t, b, _ in lines if t in names]
        sure = min((c for t, _, c in lines if t in names), default=None)
        if sure is not None:            # (and where: its name's lines, on the page, its pixels)
            where = (x0 + min(b[0] for b in kept) / scale, y0 + min(b[1] for b in kept) / scale,
                     x0 + max(b[2] for b in kept) / scale, y0 + max(b[3] for b in kept) / scale)
            tried.append((menus.Words(re.sub(r"\s+", " ", " ".join(names)).strip(), where), sure))
        return sure is not None and sure >= menus.READ_CONFIDENT
    if page is not None:                # (the page's lines whose middle is in its box, in its own pixels)
        mine = [(t, (a - x0, b - y0, c - x0, d - y0), sure) for t, (a, b, c, d), sure in page
                if x0 <= (a + c) / 2 <= x0 + picture.width and y0 <= (b + d) / 2 <= y0 + picture.height]
        doubt = is_word is not None and any(
            len(w) >= 4 and w.lower() not in menus.EXTRAS_VOCAB and not is_word(w)
            for t, _, _ in mine for w in re.findall(r"[A-Za-z]+", t))
        if take(mine, lit) and not doubt:
            return tried[0][0], tried[0][1], []
    tried += menus.read_alone(img, lit, (x0, y0))
    if not tried:
        return "", None, []
    tried.sort(key=lambda x: -x[1])
    others = [t for t, _ in tried[1:] if t and t != tried[0][0]]
    return tried[0][0], tried[0][1], list(dict.fromkeys(others))


def page_headings(menu, page, buttons, drawn, lines, elsewhere=()):
    """A page's words that aren't its buttons', its heading line, whether it has several: (words, line,
    mixed), a DVD's way (menus.page_words), off its lines as it was read whole (lines: its own pixels, not
    read again). buttons: those the crawl kept (their names where they were read: "words"); a button not
    read, its name's lines by its highlight (name_boxes; the rest of its box is the page's). Its heading
    line among the lines the kept buttons don't hold (decoration's box may hold it: Chuck's first-row name
    button, "EPISODES" in it); its words, those no button on it holds, the bar's tabs' too ("SPECIAL
    FEATURES": the library can't tell what they do, "ended"; left in, every episode on the page is a bonus
    feature), its heading line always among them. elsewhere: [(box, words)], the buttons read on the menu's other
    pages: a button drawn here at one's place, never selected here, is that one (Hitch's Featurettes page, the
    Special Features tab bar behind it), its words a button's, not a heading."""
    sx, sy = SIZE[0] / drawn.width, SIZE[1] / drawn.height
    by = {x["id"]: x for x in menu.buttons(page)}
    kept = {b["n"] for b in buttons}

    def unread(b):
        x = by[b["n"]]
        boxes = name_boxes(menu.button_image(page, x), menu.button_image(page, x, "selected"), lines) if lines else []
        return [[a * sx, c * sy, e * sx, f * sy] for a, c, e, f in boxes]
    names = [b["text"] for b in buttons]
    at = lambda r, o: abs((r[0] + r[2]) - (o[0] + o[2])) <= 8 and abs((r[1] + r[3]) - (o[1] + o[3])) <= 8
    for x in menu.buttons(page):
        r = _box(menu, page, x) if x["id"] not in kept else None
        names += [t for o, t in elsewhere if r and t and at(r, o)]
    _, line, mixed = menus.page_words(drawn, menus.name_rects(buttons, unread), SIZE, names, lines=lines)
    rest = [{"n": x["id"], "rect": r} for x in menu.buttons(page) if x["id"] not in kept for r in [_box(menu, page, x)] if r]
    words = menus.page_words(drawn, [r for b in rest for r in (unread(b) or [b["rect"]])] + menus.name_rects(buttons, unread),
                             SIZE, names, lines=lines)[0]
    words = words if not line or line.lower() in words.lower() else ("%s %s" % (line, words)).strip()
    return words, line, mixed


def _keep_page(menu, page, acts, drawn, out_dir, image):
    """Test data (a developer's copy, menus.keeping_test_data): a page as it was read, so the naming
    can be tried again without the disc (temp/bench_bd.py): drawn at its own size, and every button's
    normal and selected pictures with their places, in out_dir/bd/ (acts: the ids of those that do
    something the crawl kept; the rest decoration)."""
    keep = os.path.join(out_dir, "bd")
    stem = os.path.splitext(image)[0]
    try:
        os.makedirs(keep, exist_ok=True)
        drawn.save(os.path.join(keep, stem + ".png"))
        info = {"size": [drawn.width, drawn.height], "buttons": []}
        for b in menu.buttons(page):
            entry = {"id": b["id"], "acts": b["id"] in acts}
            for state in ("normal", "selected"):
                pic = menu.button_image(page, b, state)
                if pic is not None:
                    name = "%s_b%d_%s.png" % (stem, b["id"], state)
                    _rgb(pic).save(os.path.join(keep, name))
                    entry[state] = {"image": name, "x": pic.x, "y": pic.y, "width": pic.width, "height": pic.height}
            info["buttons"].append(entry)
        with open(os.path.join(keep, stem + ".json"), "w", encoding="utf-8") as fh:
            json.dump(info, fh)
    except OSError:
        pass


def _routes(page_ids, links, first):
    """The way to each page of a menu from its first, by the buttons that turn to it: {page: [(page,
    button), ...]} (the menu's first page: [])."""
    goes = {}
    for x in links:
        o = x["outcome"]
        if o["kind"] == "page" and o.get("page") is not None and o["page"] != x["page"]:
            goes.setdefault(x["page"], []).append((x["button"], o["page"]))
    routes, queue = {first: []}, [first]
    while queue:
        here = queue.pop(0)
        for button, to in sorted(goes.get(here, [])):
            if to in page_ids and to not in routes:
                routes[to] = routes[here] + [(here, button)]
                queue.append(to)
    return routes


def _playlist_marks(root, playlist):
    """A playlist's clips and its marks, as a menu's PlayPL at a mark counts them: ([clip], [(kind, clip index)]),
    every mark in turn (kind 1: a chapter); None if it can't be read."""
    from . import core
    bdmv = core.find_child(root, "BDMV") or root
    folder = core.find_child(bdmv, "PLAYLIST") or os.path.join(bdmv, "PLAYLIST")
    try:
        with open(os.path.join(folder, "%05d.mpls" % playlist), "rb") as fh:
            data = fh.read()
        items = [clip for clip, _, _ in core.parse_mpls(data)["items"]]
        at = core.u32(data, 12)
        marks = [(data[at + 6 + i * 14 + 1], core.u16(data, at + 6 + i * 14 + 2)) for i in range(core.u16(data, at + 4))]
    except (OSError, ValueError, IndexError):
        return None
    return items, marks


def own_titles(root, outcomes, titles, playing=None):
    """Buttons that start a playlist at one of its clips' first chapter, where a title plays that clip alone: that
    title, from its start ({(page, button): outcome}, those rewritten, the first kept as "from_mark"). Chuck's
    episode buttons each start the Play All (00012) at an episode's first chapter -- marks 0, 7, 14...; each
    episode's clip is a title of its own too (00005.mpls). A mark inside a clip (a scene) stays, as does a clip no
    title plays alone and the scan doesn't list (a Play All with no episode titles: the clip says which episode).
    playing: the playlist under a pop-up menu, as its way there has it: a button jumping to a mark in it ("link",
    Chuck Season 2's episode buttons, into the Play All 00001) is read the same way -- the clip's own title,
    a playlist of it alone or the clip as the scan lists it ("00016.m2ts": "clip_title")."""
    alone = {}
    for t in titles:
        clips = [c for c in (t.get("clip_list") or "").split(",") if c]
        if len(clips) == 1 and t.get("id", "").endswith(".mpls"):
            alone.setdefault(clips[0], int(t["id"][:5]))
    listed = {t["id"] for t in titles if str(t.get("id", "")).endswith(".m2ts")}
    known = {}
    out = {}
    for key, o in outcomes.items():
        pl = o.get("playlist") if o.get("kind") == "play" else playing if o.get("kind") == "link" else None
        if o.get("mark") is None or pl is None:
            out[key] = o
            continue
        if pl not in known:
            known[pl] = _playlist_marks(root, pl)
        got = known[pl]
        if not got or o["mark"] >= len(got[1]):
            out[key] = o
            continue
        items, marks = got
        kind, item = marks[o["mark"]]
        first = next((k for k, (kd, it) in enumerate(marks) if kd == 1 and it == item), None)
        start = item < len(items) and first == o["mark"] and len(items) > 1
        title = alone.get(items[item]) if start else None
        if title is not None:
            out[key] = dict(o, kind="play", playlist=title, mark=None, from_mark=dict(o))
        elif start and o.get("kind") == "link" and "%s.m2ts" % items[item] in listed:
            out[key] = dict(o, kind="play", playlist=None, mark=None, clip_title="%s.m2ts" % items[item], from_mark=dict(o))
        else:
            out[key] = o
    return out


def _playing(cm):
    """The playlist playing under a menu (plan["menus"]'s cm), as its way there ends ("plays 1"), or None."""
    steps = cm.get("path") or []
    hit = re.fullmatch(r"plays (\d+)", steps[-1]) if steps else None
    return int(hit.group(1)) if hit else None


def _opening(plan_menus, title_for):
    """What a player plays from the first play before the first menu shows, nothing pressed (its
    warnings, its previews; the last, the playlist that carries the menu, not): a DVD's opening's like,
    each "plays" of the nearest menu's way there, while there's been no press. [title ids]"""
    out = []
    first = next((m for m in plan_menus if m["reached"] and m["path"][:1] == ["first play"]), None)
    for step in (first or {}).get("path", [])[1:-1]:
        hit = re.fullmatch(r"plays (\d+)", step)
        if not hit:
            break
        t = title_for(int(hit.group(1)))
        if t and t not in out:
            out.append(t)
    return out


def java_gateway(plan_menus):
    """The Java titles an HDMV menu only leads on to, or None: every button on the menus reached that plays
    something goes on to a Java (BD-J) title once it has played (the library's link "java", hdmv-menus 0.1.8
    on), so the disc's real menus are Java's. None when any such button doesn't, or none plays anything.

    Example: Serenity's language menu over its own loop -- each language plays a clip in it, then its Java
    main menu (title 26, JAR 00002, for one)."""
    playing = [x for m in plan_menus if m.get("reached") for x in m.get("links") or []
               if (x.get("outcome") or {}).get("kind") == "play"]
    if not playing or any(not x.get("java") for x in playing):
        return None
    return sorted({x["java"]["title"] for x in playing})


TRIES = menus.TITLE_TRIES       # a title's pages read at most (scope "titles"), while each reading fails
SCOPES = ("titles", "language", "all")


def read(root, titles, out_dir, log=print, aacs=None, read_words=None, progress=None, tv=False, scope="titles",
         is_word=None, anchored=None, opener=None):
    """The disc's HDMV menus as a crawl's result (a DVD crawl's shape: its pages as a DVD's, "found" by the
    shared rules), nothing played. None when the library isn't installed or the disc has no HDMV menus.
    aacs: a libaacs-compatible library (MakeMKV's, by default); opener: the disc opened, when asked (the scan's, its unlock shared); read_words: a picture to its words
    (RapidOCR's, by default); progress: menus.CRAWL_STAGES, as a DVD's crawl tells them: "setup" (the disc
    opened, unlocked), "start", then "page", k, n for each menu page questioned. tv: a show's disc, whose scene buttons may name its
    episodes (a film's name only its scenes: not read, but in scope "titles", where they may be one).

    scope, the library's crawl plan (hdmv_menus.Disc.crawl): "titles", each title's best button read (the
    next only if its reading fails: TRIES at most), every button that plays one kept, read or not (a
    film's scenes say which is the film); "language", every menu reached in the player's language, each
    button that plays a title read, and each that turns to a page on the way to one (not each page's own
    tabs over again, nor the languages' going back to the first); "all", that of every menu, every
    language. is_word: a dictionary, for the readings worth a second look (button_words). anchored: {title id:
    "main" or "episode"}, in scope "titles" each one's button nearest the first menu read whatever else names it
    (menus.anchor_pages: an episode's not a Play All's starting at it, unless that's all), its picture there."""
    if not available():
        return None
    import time
    import hdmv_menus
    from PIL import Image
    tell = progress or (lambda *a: None)
    os.makedirs(out_dir, exist_ok=True)
    aacs = aacs or aacs_for(root)
    menus.readings_begin()              # (how sure of each reading: this stakeout's, as a DVD's)
    tell("setup")                       # (opening it: its files read, an encrypted disc unlocked)
    # (each step timed in the log, the user's: where a slow scan's time went -- Order of the Phoenix's opening)
    t_open = time.time()
    if opener is not None:              # (opener: the scan's disc, unlocked once a scan -- scan.Scan.bd_disc)
        disc = opener()
    else:
        disc = hdmv_menus.Disc(root, aacs=aacs)
        log(i18n.log("hdmv-menus: the disc opened and unlocked in {seconds:.1f} s", seconds=time.time() - t_open))
    tell("start")
    t_plan = time.time()
    plan = disc.crawl(scope)
    log(i18n.log("hdmv-menus: its menus worked out in {seconds:.1f} s ({count} menus)", seconds=time.time() - t_plan,
                 count=len(plan["menus"])))
    if not plan["menus"]:
        # (its first play gone on to a Java title: its menus are BD-J, an HDMV menu stream of its own
        # elsewhere notwithstanding; Enchanted's, two intros then title 1, its JAR 00000)
        java = next((e for e in disc.trace() if e.get("kind") == "bdj"), None)
        if java is not None:
            log(i18n.log("hdmv-menus: the first play goes on to Java (title {title}, JAR {jar}): BD-J menus", title=java.get("title"), jar=java.get("jar")))
            raise menus.Unsupported("BD-J (its first play goes on to Java)")
        log(i18n.log("hdmv-menus: no menu reached from the first play"))
        return None
    gone_on = java_gateway(plan["menus"])
    if gone_on:
        # (its HDMV menu only a way into Java menus: a language picker's buttons each a clip, then Java -- not
        # the disc's menus, its clips no extras; Serenity's. test_an_hdmv_menu_that_only_leads_to_java_is_bdj)
        log(i18n.log("hdmv-menus: every button that plays something goes on to Java (titles {titles}): BD-J menus",
                     titles=", ".join(map(str, gone_on))))
        raise menus.Unsupported("BD-J (its HDMV menu leads on to Java)")
    lengths = {t["id"]: t.get("duration") for t in titles}
    from . import core
    meant = core.menus_mean(titles)                # (a playlist split in parts: the part it offers)
    title_for = lambda playlist: (core.menu_title("%05d.mpls" % playlist, meant)
                                  if core.menu_title("%05d.mpls" % playlist, meant) in lengths else None)
    unreadable = unreadable_menus(plan, title_for, log)
    opening = _opening(plan["menus"], title_for)
    from .core import Role
    info = {t["id"]: t for t in titles}
    # (what plays while a menu shows, the first play let run, nothing pressed: a pop-up's film, the menu in
    # its own stream; Chamber of Secrets' 00023 under menu 00157. Never a loop the scan saw: that's the menu's
    # own background going round, however long -- Serenity's 00998 under its language menu, 4 hours;
    # test_a_long_loop_under_the_first_menu_is_not_what_plays_under_it)
    under_menu = []
    for m in plan["menus"]:
        steps = m.get("path") or []
        if m.get("reached") and steps[:1] == ["first play"] and not any(" button " in x for x in steps):
            hit = re.fullmatch(r"plays (\d+)", steps[-1]) if len(steps) > 1 else None
            t = title_for(int(hit.group(1))) if hit else None
            if t and info[t].get("role") != Role.LOOP and t not in [u["title"] for u in under_menu]:
                under_menu.append({"title": t, "seconds": lengths.get(t)})
    loaded = {}                         # (clip, pid): the menu, decoded, what its buttons do, its pages' routes
    t_menus = time.time()
    for n_menu, cm in enumerate(plan["menus"], 1):
        clip, pid = cm["stream"]["clip"], cm["stream"]["pid"]
        try:
            menu = disc.menu(clip, pid)
        except (OSError, ValueError, RuntimeError) as exc:
            log(i18n.log("hdmv-menus: menu {clip} unreadable: {error}", clip=clip, error=exc))
            continue
        log(i18n.log("hdmv-menus: menu {clip} ({lang}, {count} pages), {how}", clip=clip, lang=cm["stream"]["lang"], count=len(menu.pages), how=i18n.log("reached by {path}", path=" > ".join(cm["path"])) if cm["reached"] else i18n.log("not reached")))
        ids = [p["id"] for p in menu.pages]
        routes = _routes(set(ids), cm["links"], ids[0]) if ids else {}
        # (its depth: the presses on its way there, a menu inside menus; menus.menu_titles' nearest the root)
        loaded[(clip, pid)] = {"n": n_menu, "menu": menu, "routes": routes, "depth": sum(" button " in x for x in cm["path"]), "steps": {x for r in routes.values() for x in r},
                               "under": menu_video(cm, (menu.composition or {}).get("stream_model"), titles),
                               "first": ids[0] if ids else None, "cm": cm,
                               "outcome": own_titles(root, {(x["page"], x["button"]): x["outcome"] for x in cm["links"]}, titles,
                                                     playing=_playing(cm)),
                               "then": {(x["page"], x["button"]): x.get("then") or [] for x in cm["links"]}}
    log(i18n.log("hdmv-menus: its menus loaded in {seconds:.1f} s", seconds=time.time() - t_menus))
    # playlists that are menu pages, not titles: playing one brings up a menu of its own, over its video (Harry
    # Potter 1's yearbook: 00090, then 00080, 00081..., one for each page turned; 00027, under the special
    # features). Signs that add up: it names a menu that's always on screen (not a pop-up over a film: that's the
    # film's); that menu is in its own video's clip (00080's clip is menu 00098's), or it plays next to nothing
    # (00027: 0 s, the menu then shows); it's short; and it's one chapter. A clip with a menu laid over it while it
    # plays, a Back button (the yearbook's 63 s character clips: 00083 plays 00107, its menu's 00108), or a
    # title that ends in a menu, longer or in chapters: titles. Or, however long, the scan's seen it loop (the same
    # clip over and over): the menu's background, its video going round under it (Hoodwinked's 00004, 39 s twenty
    # times under menu 00005, the pop-ups' Main Menu buttons playing it). A loop no menu sits on (Finding Nemo's
    # Aquarium, a button's) is a title still. {playlist: the menu it brings up}
    menu_pages = {}
    for k, m in loaded.items():
        if ((m["menu"].composition or {}).get("ui_model") or "").lower().replace("_", "-") == "pop-up":
            continue
        for pl in m["cm"]["stream"].get("playlists") or []:
            t = title_for(int(pl)) if str(pl).isdigit() else None
            if not t:
                continue
            own = [c for c in (info[t].get("clip_list") or "").split(",") if c][:1] == [k[0]]
            seconds = lengths.get(t) or 0
            if (own or seconds <= MENU_PAGE_BLANK) and seconds <= MENU_PAGE_SECONDS and (info[t].get("chapters") or 1) <= 1 \
                    or info[t].get("role") == Role.LOOP:
                menu_pages.setdefault(int(pl), k)
    if menu_pages:
        log(i18n.log("hdmv-menus: menu pages, not titles: {pages}", pages=", ".join(
            "%05d (menu %s)" % (pl, k[0]) for pl, k in sorted(menu_pages.items()))))
    # and the button each such menu is brought up by, on the menu before (its way there's last press, then its
    # playlist): its pages' routes go on from there, as a DVD page's from the page before
    came_from = {}
    for k, m in loaded.items():
        steps = m["cm"].get("path") or []
        hit = re.fullmatch(r"plays (\d+)", steps[-1]) if steps else None
        press = next((x for x in reversed(steps[:-1]) if " button " in x), None) if hit else None
        pm = re.fullmatch(r"(\w+) page (\d+) button (\d+)", press or "")
        if hit and pm and menu_pages.get(int(hit.group(1))) == k:
            parent = next((q for q in loaded if q[0] == pm.group(1)), None)
            if parent is not None and parent != k:
                came_from[k] = (parent, int(pm.group(2)), int(pm.group(3)))

    # each page's buttons a viewer can get to (menus.reachable_buttons): from the button it opens on (its default, else
    # its first group's) and every button a command selects there, by the arrows
    reach = {}
    for k, m in loaded.items():
        seeds = {}
        for page in m["menu"].pages:
            first = page["default_selected"] if page.get("default_selected", 0xFFFF) != 0xFFFF else \
                next((g.get("default") for g in page.get("groups") or []), None)
            seeds.setdefault(page["id"], set()).add(first)
        for (page_id, _), o in m["outcome"].items():
            if o.get("kind") == "page" and o.get("button") is not None:
                seeds.setdefault(page_id if o.get("page") is None else o["page"], set()).add(o["button"])
        for page in m["menu"].pages:
            reach[(k, page["id"])] = menus.reachable_buttons(m["menu"].buttons(page), seeds.get(page["id"], set()))
    # the disc's start-up, as its first play runs it (Chuck: 00003, 00004, then the Play All): a button going through
    # all of it again restarts the disc -- no title of its own
    start_up = []
    for cm in plan["menus"]:
        steps = cm.get("path") or []
        if steps[:1] == ["first play"] and not any(" button " in x for x in steps):
            start_up = [int(x.split()[1]) for x in steps if re.fullmatch(r"plays \d+", x)]
            break

    def worth(m, page_id, b_id):
        """What a button does that's worth having: ("plays", title) or ("goes_to", page, its menu's number),
        else None; and whether a full crawl (not "titles") reads its words. Not a button no one can get to
        (reach), nor one that only restarts the disc (start_up)."""
        key = next((k for k, x in loaded.items() if x is m), None)
        if b_id not in reach.get((key, page_id), {b_id}):
            return None, False
        o = m["outcome"].get((page_id, b_id)) or {"kind": "ended"}
        if o["kind"] == "play" and len(start_up) >= 2 and \
                ([o.get("playlist")] + list(m["then"].get((page_id, b_id)) or []))[:len(start_up)] == start_up:
            return None, False
        if o["kind"] == "play" and o.get("clip_title"):      # (a jump to an episode's clip: own_titles)
            return ("plays", o["clip_title"]), True
        if o["kind"] == "play" and o.get("playlist") in menu_pages:       # (a menu page's playlist: its menu)
            to = loaded[menu_pages[o["playlist"]]]
            return ("goes_to", to["first"], to["n"]), True
        if o["kind"] == "play" and title_for(o["playlist"]):
            return ("plays", title_for(o["playlist"])), tv or not o.get("mark") or scope == "all"
        if o["kind"] == "page" and o.get("page") is not None and o["page"] != page_id and \
                ((page_id, b_id) in m["steps"] or scope == "all"):
            return ("goes_to", o["page"]), True
        return None, False              # (decoration, a language, a tab again, a link within the film)

    pages_of = {k: {p["id"]: p for p in m["menu"].pages} for k, m in loaded.items()}
    got, started = {}, time.time()      # (clip, pid, page, button): (its words, how sure, its other readings)
    count = {"pages": [], "total": 0}   # (the pages questioned so far, in turn; how many there are to be)
    seen = {}                           # (clip, pid, page): (drawn at its own size, its lines read)
    near = {}                           # (clip, pid, page): beside_names, worked out once
    beside = {}                         # (clip, pid, page, button): where its name was read (720x480)
    boxes = {}                          # (clip, pid, page): its buttons' boxes (720x480)

    def questioned(key):
        """A page drawn at its own size, and read once, whole (its lines: each button's first reading)."""
        if key not in seen:
            page = pages_of[key[:2]][key[2]]
            img = _rgb(loaded[key[:2]]["menu"].draw(page, background=BACKGROUND))
            corners = []                # (the lines' four corners: their slopes, for the text grouping)
            seen[key] = (img, (menus.rapid_lines(img, corners=corners) or []) if read_words is None else None, corners)
        return seen[key]

    def look(key):
        """A button's words (button_words), read once; its page told, the first time one of its buttons is."""
        if key not in got:
            m = loaded[key[:2]]
            page = pages_of[key[:2]][key[2]]
            b = next(x for x in m["menu"].buttons(page) if x["id"] == key[3])
            if key[:3] not in count["pages"]:
                count["pages"].append(key[:3])
                k = len(count["pages"])
                n = max(count["total"], k)
                tell("page", k, n)
            drawn, lines, corners = questioned(key[:3])
            menu = m["menu"]
            pic, sel = menu.button_image(page, b), menu.button_image(page, b, "selected")

            def near_it():
                """The words beside this button on its page (beside_names), each page worked out once (near); None for
                none."""
                if key[:3] not in near:
                    doing = {bid for (pid, bid), o in m["outcome"].items() if pid == key[2] and o["kind"] in ("play", "page")}
                    near[key[:3]] = beside_names(menu, page, lines, doing)
                return near[key[:3]].get(key[3])
            if lines == []:             # (no words on the whole page: its art in the video, nothing alone either)
                got[key] = ("", None, [])
            elif read_words is not None:     # (another reader's, the button's picture alone)
                got[key] = button_words(pic, read_words, sel)
            elif pic is None and sel is None:
                got[key] = ("", None, [])
            else:
                # the DVD's naming (menus.name_button), off the page as drawn: its own lines read whole, what
                # its highlight changes, its picture alone, the name beside it (beside_names: the line level
                # with its highlight first)
                own = pic or sel
                img, lit = _lit(own, sel if pic is not None else None)
                sx, sy = drawn.width / SIZE[0], drawn.height / SIZE[1]
                if key[:3] not in boxes:
                    # (and those of the buttons that do something: the page's text grouping goes by them, its
                    # decorations' boxes only joining lines -- Chamber of Secrets', 25 of 54)
                    doing = {bid for (pid, bid), o in m["outcome"].items() if pid == key[2] and o["kind"] in ("play", "page")}
                    boxes[key[:3]] = ([r for x in menu.buttons(page) for r in [_box(menu, page, x)] if r],
                                      [r for x in menu.buttons(page) if x["id"] in doing for r in [_box(menu, page, x)] if r])
                rect = _box(menu, page, b)
                every, acting = boxes[key[:3]]
                got[key] = menus.name_button(
                    drawn, rect, every, SIZE, lines=lines,
                    lit=(lit, (own.x, own.y)) if lit is not None else None,
                    alone=lambda: menus.read_alone(img, lit, (own.x, own.y), (sx, sy)),
                    beside=near_it, is_word=is_word, corners=corners, acting=acting + [rect] if rect not in acting else acting)
            # (where it was read, on the 720x480 page: what its picture outlines)
            where = menus.where_read(got[key][0])
            if where:
                beside[key] = where
        return got[key]


    if scope == "titles":
        # each title's buttons best first, as the library ranks them; the next read only while the
        # reading so far fails (no words, or not READ_CONFIDENT of them): the surest kept
        # (page by page, as each title's first button has it: a page questioned, then the next)
        # (a Play All the scan knows, none: what it plays says what it is; of copies of one video, one:
        # whichever's read is the one confirmed, the others its copies, as on a DVD)
        # (the scan's copies and Play Alls, as a DVD's crawl has them)
        play_alls, copies = menus._play_alls_of(titles, str), menus._copies_of(titles, str)
        video = {t["id"]: copies.get(t["id"], t["id"]) for t in titles}
        tries, videos = [], set()
        # (each title's buttons, the library's best first, by what they play as own_titles has it: Chuck's episode
        # buttons, the Play All at each episode's start, each its episode's own title). Not a button no one can get to,
        # left out of the write-up (worth): Hitch's Featurettes page, its tab bar's GAG REEL drawn but never selected
        # there, would name the title and so leave its own button on the Special Features page unread
        by_title = {}
        for t in plan["titles"]:
            for b in t["buttons"]:
                key = (b["clip"], b["pid"], b["page"], b["button"])
                if key[:2] not in loaded or worth(loaded[key[:2]], key[2], key[3])[0] is None:
                    continue
                o = loaded[key[:2]]["outcome"].get(key[2:]) or {}
                pl = o["playlist"] if o.get("kind") == "play" and o.get("playlist") is not None else t["playlist"]
                if key not in by_title.setdefault(pl, []):
                    by_title[pl].append(key)
        # (a Play All read only when none of its clips has a button of its own: then it's what the menus offer of
        # them, named and its clips its pieces, the user's -- Chuck's "Declassified Scenes", its five scenes)
        solo = {}
        for t in titles:
            clips = [c for c in (t.get("clip_list") or "").split(",") if c]
            if len(clips) == 1 and t["id"].endswith(".mpls"):
                solo.setdefault(clips[0], int(t["id"][:5]))
        offered = lambda tid: any(solo.get(c) in by_title for c in (info.get(tid, {}).get("clip_list") or "").split(",") if c)
        for pl, keys in by_title.items():
            tid = title_for(pl)
            if not tid or (tid in play_alls and offered(tid)) or video.get(tid, tid) in videos or pl in menu_pages:
                continue
            tries.append((video.get(tid, tid), keys[:TRIES]))
            videos.add(video.get(tid, tid))
        # (the titles only a jump into the playlist playing reaches, own_titles: a clip the scan lists, Chuck Season
        # 2's episodes, not in the library's plan)
        jumps = {}
        for k, m in loaded.items():
            for (page_id, b_id), o in m["outcome"].items():
                if o.get("clip_title") and worth(m, page_id, b_id)[0] is not None:
                    jumps.setdefault(o["clip_title"], []).append(k + (page_id, b_id))
        for tid, keys in sorted(jumps.items()):
            if video.get(tid, tid) not in videos:
                tries.append((video.get(tid, tid), keys[:TRIES]))
                videos.add(video.get(tid, tid))
        # the pages to read, a DVD's way (menus.plan_pages): the page naming the most titles still unnamed
        # first (no presses to get there: each page costs its reading), ties to the library's ranking (a
        # title's first button's page first), re-planned after each page; on a page, each of its titles'
        # buttons there read until one names it (menus.names_title, sure of it: another reading costs next to
        # nothing here); a title given up on after TRIES pages
        holds, best = {}, {}
        # (a button playing its title from the start, as a DVD's planner has them: a scene's names nothing)
        from_start = lambda key: not (loaded[key[:2]]["outcome"].get(key[2:]) or {}).get("mark")
        for vid, keys in tries:
            for i, key in enumerate(k for k in keys if from_start(k)):
                holds.setdefault(key[:3], {}).setdefault(vid, []).append(key)
                best[key[:3]] = min(best.get(key[:3], TRIES), i)
        order = sorted(holds, key=lambda pk: (loaded[pk[:2]]["n"], pk[2]))
        rank = lambda pk: best[pk] * len(order) + order.index(pk)
        found, tried, done = set(), {}, set()
        sought = {v for vs in holds.values() for v in vs}
        # (each main movie's and episode's button nearest the first menu, read whatever else names its title: the
        # user's, its picture there -- its menu's depth, then the presses on the way)
        anchor_keys = {}
        if anchored:
            presses = lambda key: (loaded[key[:2]]["depth"], len(loaded[key[:2]]["routes"].get(key[2], [])))
            cands = [(title_for(pl), key, presses(key), not from_start(key)) for pl, keys in by_title.items() for key in keys]
            for key in menus.anchor_pages(anchored, cands):
                anchor_keys.setdefault(key[:3], []).append(key)
        while True:
            left = {pk: {v for v in vs if v not in found and tried.get(v, 0) < TRIES} for pk, vs in holds.items()}
            todo = menus.plan_pages({pk: v for pk, v in left.items() if v}, {}, done, rank,
                                    must=[pk for pk in anchor_keys if pk not in done])
            count["total"] = len(count["pages"]) + len([pk for pk in todo if pk not in count["pages"]])
            # (the titles sought settled: named, given up on, or with no page left to read them on)
            waiting = {v for pk in todo for v in left[pk]}
            if sought:
                tell("titles", len(sought - waiting), len(sought))
            if not todo:
                break
            pk = todo[0]
            done.add(pk)
            for key in anchor_keys.get(pk, []):
                look(key)
            for vid in sorted(left.get(pk, ()), key=str):
                for key in holds[pk][vid]:
                    text, sure, _ = look(key)
                    if menus.names_title(text, sure, need_sure=True):
                        found.add(vid)
                        break
                else:
                    tried[vid] = tried.get(vid, 0) + 1
            # (and the page's other buttons that do something, the user's: read at next to no cost once its page is,
            # unique content found so, its title set aside after if it's one to ignore -- not a button no one can get
            # to, one restarting the disc, a decoration: worth's; nor one whose title's been read surely already, by
            # another button: a film's scenes once its Play read, Prisoner of Azkaban's second scene)
            m = loaded[pk[:2]]
            for b in m["menu"].buttons(pages_of[pk[:2]][pk[2]]):
                key = pk + (b["id"],)
                it = worth(m, pk[2], b["id"])[0]
                if key in got or it is None:
                    continue
                vid = video.get(it[1], it[1]) if it[0] == "plays" else None
                if vid is not None and vid in found:
                    continue
                text, sure, _ = look(key)
                if vid is not None and menus.names_title(text, sure, need_sure=True):
                    found.add(vid)
        for parent, page_id, b_id in came_from.values():
            if parent + (page_id, b_id) not in got and page_id in pages_of[parent]:
                look(parent + (page_id, b_id))
    else:
        wanted = [(k + (p["id"], b["id"])) for k, m in loaded.items() for p in m["menu"].pages for b in m["menu"].buttons(p)
                  if worth(m, p["id"], b["id"])[1]]
        count["total"] = len({key[:3] for key in wanted})
        for key in wanted:
            look(key)
    # the buttons on the way to every page (its route's), read too: the pages they're on written up with them, so a
    # title's picture says the way there in the menus' own words, as a DVD's does (menus.page_trail: Chuck's pop-up
    # bar's "Special Features" before "Declassified Scenes")
    for k, m in loaded.items():
        for page_id, b_id in sorted(m["steps"]):
            key = k + (page_id, b_id)
            if key not in got and page_id in pages_of[k] and worth(m, page_id, b_id)[0] is not None:
                look(key)
    tell("finish")                  # (the search for titles over: the pages written up, then their photos)
    # each page, its buttons that play a title or lead to a page, read or not
    pages, also = [], {}
    for key, m in sorted(loaded.items(), key=lambda kv: kv[1]["n"]):
        clip, menu, n_menu = key[0], m["menu"], m["n"]
        sx, sy = SIZE[0] / menu.composition["width"], SIZE[1] / menu.composition["height"]
        for page in menu.pages:
            buttons, read_here, scenes = [], 0, False
            for b in menu.buttons(page):
                it, _ = worth(m, page["id"], b["id"])
                if it is None:
                    continue
                o = m["outcome"][(page["id"], b["id"])]
                rect = _box(menu, page, b) or [0, 0, 0, 0]
                entry = {"n": b["id"], "rect": rect, "_b": b}
                # (its picture: the page drawn with it selected, the user's choice: the button read lit, as a player
                # shows it, a button hidden as the page opens too (a group shows one at a time, its default first:
                # Prisoner of Azkaban's "RESUME MOVIE", 69, under 77; Chuck's ">>"); nothing to it but a drawing)
                if it[0] == "plays" and menu.button_image(page, b, "selected") is not None:
                    entry["picture"] = "hdmv_%s_p%d_b%d.png" % (clip, page["id"], b["id"])
                if key + (page["id"], b["id"]) in beside:       # (where its name was read: what to outline)
                    entry["words"] = [round(v) for v in beside[key + (page["id"], b["id"])]]
                if it[0] == "plays":
                    entry["plays"] = {"title": it[1], "chapter": (o.get("mark") or 0) + 1, "seconds": lengths[it[1]], "engine": True}
                    # (the titles the disc goes on to after it, the button's: Hitch's PLAY MOVIE, 00010 then 00012, the film)
                    then = [title_for(pl) for pl in m["then"].get((page["id"], b["id"])) or [] if title_for(pl)]
                    if then:
                        entry["plays"]["then"] = then
                    scenes = scenes or bool(o.get("mark"))
                else:
                    entry["goes_to"] = {"page": it[1], "program": it[2] if len(it) > 2 else n_menu, "engine": True}
                text, how_sure, others = got.get(key + (page["id"], b["id"]), ("", None, []))
                read_here += (key + (page["id"], b["id"])) in got
                entry["text"] = str(text)
                if getattr(text, "heading", ""):      # (the heading over it: a Play All's name, menus.menu_titles)
                    entry["heading"] = text.heading
                if getattr(text, "description", ""):
                    entry["description"] = text.description
                    if getattr(text, "described", None):    # (where it was read: outlined with the name)
                        entry["description_words"] = list(text.described)
                if getattr(text, "shape", None):        # (its outline, following its lines' slant)
                    entry["shape"] = [list(p) for p in text.shape]
                if text and how_sure is not None:      # (another reader's too: noted as RapidOCR's are)
                    menus._note_sure(str(text), how_sure)
                if text and others:
                    also.setdefault(text, others)
                buttons.append(entry)
            # (a page with nothing read on it, in a quick crawl: kept only for its scenes, saying which is the film)
            if not buttons or (scope == "titles" and not read_here and not scenes):
                continue
            pages.append({"domain": "bd", "page": page["id"], "program": n_menu, "heading": "", "heading_line": None, "depth": m["depth"],
                          "mixed": False, "buttons": buttons, "menu": clip, "read": read_here,
                          "route": [{"page": p, "program": n_menu, "button": btn} for p, btn in m["routes"].get(page["id"], [])],
                          "image": "hdmv_%s_p%d.png" % (clip, page["id"]), "_page": page})
    # a menu brought up by a menu page's playlist: its pages' routes go on from the button that brought it up (and
    # that page's own route before it), as a DVD page's from the page before: what's above a page, its name from
    # the button that leads there (menus.page_from), the kinds a heading-less page holds
    at = {(p["menu"], p["program"], p["page"]): p for p in pages}
    done = set()

    def carried(k):
        """Give each page of menu k the route from the menu that loaded it -- that one's route first, then the
        button that loads it; nothing for a menu nothing loads. Each menu once (done)."""
        if k in done or k not in came_from:
            return
        done.add(k)
        parent, page_id, b_id = came_from[k]
        carried(parent)
        before = at.get((parent[0], loaded[parent]["n"], page_id))
        if before is None:
            return
        step = [{"page": page_id, "program": loaded[parent]["n"], "button": b_id}]
        for p in pages:
            if (p["menu"], p["program"]) == (k[0], loaded[k]["n"]):
                p["route"] = list(before.get("route") or []) + step + list(p.get("route") or [])
    for k in list(came_from):
        carried(k)
    # a page with no words read, whose titles have none anywhere: a menu drawn over its video, the art in
    # the film, the disc's files only its highlights (Order of the Phoenix's editing game): nothing to name
    # (words: letters, not a "?" read off a box of colour)
    worded = lambda t: bool(re.search(r"[A-Za-z]{2}", t or ""))
    named = {b["plays"]["title"] for p in pages for b in p["buttons"] if b.get("plays") and worded(b["text"])}
    # (not a page of scenes: numbers for words, but it says which title is the film)
    scenes = lambda p: any((b.get("plays") or {}).get("chapter", 1) > 1 for b in p["buttons"])
    for p in [p for p in pages if p["read"] and not scenes(p) and not any(worded(b["text"]) for b in p["buttons"])
              and not any(b.get("plays", {}).get("title") in named for b in p["buttons"])]:
        log(i18n.log("hdmv-menus: menu {menu} page {page}: no words on its buttons, left out", menu=p["menu"], page=p["page"]))
        pages.remove(p)
    # Taking photos for evidence: a still of the video under each kept page's menu (video_still), its drawing laid
    # over it, for Edit titles to show as a player would (menus.photo_of); the drawings over black stay as they
    # were, for the readings (read_again and the rest read them again)
    menu_of = {(p["menu"], p["program"]): next(k for k in loaded if k[0] == p["menu"] and loaded[k]["n"] == p["program"])
            for p in pages}
    under = {loaded[k]["under"] for k in menu_of.values()} - {None}
    stills = {}
    if under:
        tell("photos")
        t_photos = time.time()
        log(i18n.log_n("hdmv-menus: capturing {n} still", "hdmv-menus: capturing {n} stills", len(under)))
        refused = []
        for k in menu_of.values():
            clip = loaded[k]["under"]
            if clip is not None and clip not in stills:
                stills[clip] = video_still(disc, root, clip, log, refused=refused)
        unreadable += unreadable_clips(refused, titles)
        took = sum(v is not None for v in stills.values())
        seconds = time.time() - t_photos
        if took == len(stills):
            log(i18n.log_n("hdmv-menus: captured {n} still in {seconds:.1f} s", "hdmv-menus: captured {n} stills in {seconds:.1f} s",
                           took, seconds=seconds))
        elif hasattr(disc, "read_clip"):
            log(i18n.log_n("hdmv-menus: captured {took} of {n} still in {seconds:.1f} s",
                           "hdmv-menus: captured {took} of {n} stills in {seconds:.1f} s", len(stills), took=took, seconds=seconds))
        else:
            log(i18n.log_n("hdmv-menus: captured {took} of {n} still in {seconds:.1f} s (an encrypted disc's need hdmv-menus "
                           "0.1.2 or later)", "hdmv-menus: captured {took} of {n} stills in {seconds:.1f} s (an encrypted "
                           "disc's need hdmv-menus 0.1.2 or later)", len(stills), took=took, seconds=seconds))
    # (the buttons read on each menu's pages, where they are: a page's tab bar, its buttons' words)
    read_at = {}
    for p in pages:
        read_at.setdefault((p["menu"], p["program"]), []).extend((p["page"], b["rect"], b["text"]) for b in p["buttons"])
    for p in pages:
        k = menu_of[(p["menu"], p["program"])]
        page = p.pop("_page")
        still = stills.get(loaded[k]["under"])
        drawn = seen[k + (page["id"],)][0] if k + (page["id"],) in seen else \
            _rgb(loaded[k]["menu"].draw(page, background=BACKGROUND))
        drawn.resize(SIZE, Image.LANCZOS).save(os.path.join(out_dir, p["image"]))
        if still is not None:
            photo(loaded[k]["menu"].draw(page, background=CLEAR), still).save(
                menus.photo_of(os.path.join(out_dir, p["image"])))
        for b in p["buttons"]:                  # (and with each button read that plays a title selected)
            if b.get("picture") and b.get("text"):
                lit = _rgb(loaded[k]["menu"].draw(page, selected=b["n"], background=BACKGROUND))
                lit.resize(SIZE, Image.LANCZOS).save(os.path.join(out_dir, b["picture"]))
                if still is not None:
                    photo(loaded[k]["menu"].draw(page, selected=b["n"], background=CLEAR), still).save(
                        menus.photo_of(os.path.join(out_dir, b["picture"])))
            else:
                b.pop("picture", None)
        own = [b.pop("_b") for b in p["buttons"]]
        if menus.keeping_test_data():
            _keep_page(loaded[k]["menu"], page, {x["id"] for x in own}, drawn, out_dir, p["image"])
        if p.pop("read"):               # (its heading: only where its buttons were read)
            lines = seen[k + (page["id"],)][1] if k + (page["id"],) in seen else None
            p["heading"], p["heading_line"], p["mixed"] = page_headings(
                loaded[k]["menu"], page, p["buttons"], drawn, lines,
                [(r, t) for n, r, t in read_at[(p["menu"], p["program"])] if n != page["id"]])
    log(i18n.log("hdmv-menus: {scope} crawl, {count} buttons read in {seconds:.0f} s", scope=scope, count=len(got), seconds=time.time() - started))
    if not any(b.get("plays") for p in pages for b in p["buttons"]):
        log(i18n.log("hdmv-menus: no button plays one of the scan's titles"))
        return None
    # (each title's chapters, as the scan counted them: a "trailer" in several, an ad reel)
    chapters = {t["id"]: t["chapters"] for t in titles if t.get("chapters")}
    out = {"drive": root, "pages": pages, "chapters": chapters, "reader": "rapidocr", "source": "hdmv-menus",
           "scope": scope, "sure": menus.readings_sure(), "also": also, "opening": opening,
           "scan_play_alls": sorted(menus._play_alls_of(titles, str)), "under_menu": under_menu,
           # (every line of the pages read whole, and how sure: the disc's own words, menus.disc_words)
           "page_lines": {t: round(c, 3) for _, lines, _ in seen.values() for t, _, c in lines or []},
           "suspects": sum(1 for p in pages for b in p["buttons"] if b.get("plays")), "watch": {},
           **({"unreadable": unreadable} if unreadable else {})}
    # (a show's: its readings as a DVD's are (menus.tv_titles), Play Alls, ads, kinds and all: Chuck's
    # PLAY ALL plays its first episode's own playlist, which its own row names)
    out["tv"] = menus.tv_titles(out)
    if tv:
        # what plays on after what (each button's play and the library's "then"), and the scan's Play All
        # playlists: the order of the episodes, by a Play All, as a DVD's (core.play_titles_order)
        from . import core
        runs = [[t] + [x for x in (title_for(p) for p in link.get("then") or []) if x]
                for m in plan["menus"] for link in m.get("links") or []
                for o in [link["outcome"]] if o.get("kind") == "play"
                for t in [title_for(o["playlist"])] if t]
        out["tv"]["play_order"] = core.play_titles_order(titles, runs)
    out["found"] = dict(menus.menu_titles(out), reader="rapidocr")
    out["anchored"] = [[t, k] for t, k in sorted((anchored or {}).items(), key=lambda kv: str(kv[0]))]
    return menus.finish_crawl(out, out_dir)
