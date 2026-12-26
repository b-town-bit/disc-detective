"""A TV Blu-ray's titles from its menu's own files, nothing played (bdmenus.wb_menu: Warner's BD-J menus list
each episode, playlist and extra in plain text -- Arrow Season 1 Disc 1): the readings a menu crawl gives, each
saying exactly which episode it is.

(VLC's crawl of a Blu-ray's pop-up menu, pressing its buttons and watching where playback landed, was here till
2026-11-17: the hdmv-menus library reads HDMV menus from the disc's files instead -- bdhdmv -- Chuck's discs, its
last, better so. In git's history if it's ever wanted.)"""
import os

from . import bdmenus, i18n, menus
from .kinds import Type


def from_files(root, label, titles, log=print, read=None, out_dir=None, pictures=True):
    """A TV disc's titles from its menu's own files (bdmenus.wb_menu), nothing played: what crawl gives,
    its readings saying exactly which episode each is. None for a disc with no such files. read: a
    picture to its words, for the extras' names and to check the episodes' (RapidOCR's, by default).
    out_dir: each title's own button saved there, to look at in Edit titles. pictures False: the files'
    plain words alone, no picture opened or read (a scan with Detect titles off), read and out_dir unused."""
    if not pictures:
        read, out_dir = None, None
    elif read is None:
        read = lambda image: " ".join(t for t, _, _ in (menus.rapid_lines(image) or []))
    model = bdmenus.wb_menu(root, label, read, pictures=bool(out_dir))
    return model_readings(model, titles, log, out_dir) if model else None


def model_readings(model, titles, log=print, out_dir=None):
    """A TV disc's menu model (bdmenus.wb_menu's: its episodes where a film's menus have the film) made into
    what crawl gives, its readings saying exactly which episode each is; None without an episode among the
    disc's titles. An extra shorter than bdmenus.MENU_CARD_MAX is the menu's own card, not read. out_dir: each
    title's button picture saved there, to look at in Edit titles."""
    lengths = {t["id"]: t.get("duration") for t in titles}
    from . import core
    meant = core.menus_mean(titles)                # (a playlist split in parts: the part it offers)
    pl = lambda num: core.menu_title("%05d.mpls" % num, meant)
    readings = []
    plain = dict(page=["bd", 0, 0], rect=None, image=None, switch=False, only_cut=False, commentaries=False)

    def button_picture(reading, entry):
        """The reading with its button's picture, saved, and what it says on it."""
        image = entry.get("picture") if out_dir else None
        if image is not None:
            name = "button_%s.png" % reading["title"].replace(".", "_")
            try:
                os.makedirs(out_dir, exist_ok=True)
                image.save(os.path.join(out_dir, name))
            except OSError:
                return reading
            reading.update(image=name, rect=[0, 0, image.width, image.height], alone=True, on_button=entry.get("words") or "")
        return reading
    for e in model.get("episodes") or ():
        if pl(e["num"]) not in lengths:
            log(i18n.log("the menu's episode {number} plays {playlist}, not among the disc's titles", number=e["number"], playlist=pl(e["num"])))
            continue
        readings.append(button_picture(dict(plain, title=pl(e["num"]), text=("%d) %s" % (e["number"], e.get("words") or "")).strip(),
                                            number=e["number"], seconds=lengths[pl(e["num"])], bonus=False, kind=None, only_kind=False,
                                            place=[e["number"]]), e))
    if not readings:
        return None
    for i, x in enumerate(model.get("titles") or ()):
        title = pl(x["num"])
        if title not in lengths or 0 < (lengths[title] or 0) < bdmenus.MENU_CARD_MAX:
            continue                            # (not the disc's, or a card: the menu's own)
        words, under, of = x.get("words") or "", x.get("under") or "", x.get("of_episode")
        kind = menus.heading_kind(under) or menus.heading_kind(words)
        if of is not None:                      # (an episode's own: its scissor button's)
            kind = kind or Type.DELETED_SCENE
            text = {Type.DELETED_SCENE: "Deleted Scenes"}.get(kind) or words or under
        else:
            text = words or under
        if text:
            # (its way from the menu bar, as the files give it: Edit titles shows it as a crawled page's -- tv_pictures)
            trail = {"page_trail": x["trail"]} if x.get("trail") else {}
            readings.append(button_picture(dict(plain, title=title, text=text, seconds=lengths[title], bonus=True, kind=kind,
                                                only_kind=of is not None, of_episode=of, place=[100 + i], **trail), x))
    log(i18n.log("the disc's menu files list {count} of its titles, nothing played", count=len(readings)))
    return {"tv": {"readings": readings, "exact": True, "season": model.get("season"), "disc": model.get("disc"),
                   "played": [r["title"] for r in readings], "promos": [], "promo_said": {}, "play_alls": [],
                   "opening": [], "commentary_versions": []}, "pages": [], "found": {}, "suspects": len(readings), "watch": {}}
