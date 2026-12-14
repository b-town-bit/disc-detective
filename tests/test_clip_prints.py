"""Clip fingerprints: the same Blu-ray clip on another disc of yours, found by its keyframe timing, its label
carried over (core.clip_print, record_clip_prints, seen_elsewhere; scan.Scan.seen_before)."""
import types

from disc_detective import core, scan
from disc_detective.kinds import Type


def _eps(gaps, packets=None):
    """Entry points from keyframe gaps (90 kHz) and packet counts between them."""
    t, o, out = 0, 0, [(0.0, 0)]
    for k, g in enumerate(gaps):
        t += g
        o += (packets[k] if packets else 1000) * 192
        out.append((t / 90000.0, o))
    return out


TRAILER = [90112, 97792, 86528, 90112, 82432, 90112, 75264, 90112]     # (scene cuts: gaps of many lengths)
STILL = [90112] * 8                                                    # (a still or a loop: every gap alike)


def _prints(monkeypatch, maps):
    """clpi_entry_points answering from maps: {file bytes: entry points}."""
    monkeypatch.setattr(core, "clpi_entry_points", lambda data: maps[data])


def test_a_clips_print_says_its_encode_and_its_file(monkeypatch):
    """The keyframe gaps the encode's own; where each keyframe sits in the file, the packing's. Gaps all alike
    (a still, a loop) say only a length: plain. No keyframe map, no print."""
    _prints(monkeypatch, {b"a": _eps(TRAILER), b"b": _eps(TRAILER, [900 + k for k in range(8)]),
                          b"c": _eps(STILL), b"d": [(0.0, 0)]})
    a, b, c = core.clip_print(b"a"), core.clip_print(b"b"), core.clip_print(b"c")
    assert a["encode"] == b["encode"] and a["file"] != b["file"] and not a["plain"]
    assert c["plain"] and c["encode"] != a["encode"]
    assert a["seconds"] == round(sum(TRAILER) / 90000.0, 3)
    assert core.clip_print(b"d") is None
    monkeypatch.setattr(core, "clpi_entry_points", lambda data: (_ for _ in ()).throw(ValueError("not a CLPI")))
    assert core.clip_print(b"x") is None


def _disc(tmp_path, name, clips):
    """A Blu-ray folder whose CLIPINF holds these clips' info files: {clip: file bytes}."""
    folder = tmp_path / name / "BDMV" / "CLIPINF"
    folder.mkdir(parents=True)
    for c, data in clips.items():
        (folder / (c + ".clpi")).write_bytes(data)
    return str(tmp_path / name / "BDMV")


def _titles(con, h, rows):
    con.executemany("INSERT INTO titles (hash, title_id, role, duration, chapters, clips) VALUES (?,?,?,?,1,?)",
                    [(h, tid, "extra", dur, clips) for tid, dur, clips in rows])


def test_titles_seen_on_another_disc_take_its_label(tmp_path, monkeypatch):
    """Finding Nemo's Disney Movie Rewards ad (00882, labelled Promo) is Robin Hood's 00890, the same file: Robin
    Hood's title of it gets that label. The same encode packed otherwise counts (Magic in HD); a still's the same
    length doesn't, nor a title of the same clip cut to another length, nor a label itself seen elsewhere, nor a
    disc's own titles."""
    _prints(monkeypatch, {b"ad": _eps(TRAILER), b"ad2": _eps(TRAILER), b"intro": _eps(TRAILER[::-1]),
                          b"intro2": _eps(TRAILER[::-1], [800] * 8), b"still": _eps(STILL),
                          b"still2": _eps(STILL, [700] * 8)})
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    nemo, robin = "A" * 32, "B" * 32
    _titles(con, nemo, [("00272.mpls", 20.0, "00882"), ("00011.mpls", 24.7, "00011"), ("00300.mpls", 6.0, "00300"),
                        ("00301.mpls", 20.0, "00301")])
    _titles(con, robin, [("00260.mpls", 20.0, "00890"), ("00011.mpls", 24.7, "00011"), ("00300.mpls", 6.0, "00300"),
                         ("00261.mpls", 12.0, "00890")])
    with con:
        assert core.record_clip_prints(con, nemo, _disc(tmp_path, "nemo", {"00882": b"ad", "00011": b"intro",
                                                                          "00300": b"still", "00301": b"ad"}),
                                       [{"clip_list": c} for c in ("00882", "00011", "00300", "00301", "00999")]) == 4
        core.record_clip_prints(con, robin, _disc(tmp_path, "robin", {"00890": b"ad2", "00011": b"intro2",
                                                                      "00300": b"still2"}),
                                [{"clip_list": c} for c in ("00890", "00011", "00300")])
    core.set_label(con, nemo, "00272.mpls", Type.PROMO, "Disney Movie Rewards")
    core.set_label(con, nemo, "00011.mpls", Type.OTHER, "Magic in HD", source=core.LABEL_MENUS)
    core.set_label(con, nemo, "00300.mpls", Type.OTHER, "Still")
    titles = [{"id": tid, "duration": dur, "clip_list": c} for tid, dur, c in
              (("00260.mpls", 20.0, "00890"), ("00011.mpls", 24.7, "00011"), ("00300.mpls", 6.0, "00300"),
               ("00261.mpls", 12.0, "00890"))]
    found = core.seen_elsewhere(con, robin, titles)
    assert {tid: (lab["type"], lab["title"], other[:1], their) for tid, (lab, other, their) in found.items()} == {
        "00260.mpls": (Type.PROMO, "Disney Movie Rewards", "A", "00272.mpls"),
        "00011.mpls": (Type.OTHER, "Magic in HD", "A", "00011.mpls")}
    # (a label only seen elsewhere isn't passed on again)
    core.set_label(con, nemo, "00272.mpls", Type.PROMO, "Disney Movie Rewards", source=core.LABEL_SEEN)
    assert "00260.mpls" not in core.seen_elsewhere(con, robin, titles)
    # (the disc's prints replaced on its next scan)
    with con:
        core.record_clip_prints(con, robin, _disc(tmp_path, "robin2", {"00890": b"ad2"}), [{"clip_list": "00890"}])
    assert [r[0] for r in con.execute("SELECT clip FROM clip_prints WHERE hash=?", (robin,))] == ["00890"]
    con.close()


def test_the_scan_labels_titles_seen_on_another_disc(tmp_path, monkeypatch, caplog):
    """The scan's step: a title nothing names gets the other disc's label, as the scan's (LABEL_SEEN), its role
    following it (a Promo an ad); yours and the menus' stay; an earlier one brought up to date; a DVD skipped.
    Logged as the user put it (2026-12-10): the title, its label, the other disc's hash and title."""
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    h = "C" * 32
    lab = lambda kind, name, source=None: dict({"type": kind, "title": name, "season": None, "episode": None},
                                               **({"source": source} if source else {}))
    monkeypatch.setattr(core, "seen_elsewhere", lambda con_, h_, titles: {
        "00260.mpls": (lab(Type.PROMO, "Disney Movie Rewards"), "A" * 32, "00272.mpls"),
        "00261.mpls": (lab(Type.PROMO, "Planes"), "A" * 32, "00269.mpls"),
        "00262.mpls": (lab(Type.PROMO, "Planes"), "A" * 32, "00270.mpls"),
        "00263.mpls": (lab(Type.PROMO, "Peter Pan"), "A" * 32, "00263.mpls")})
    rep = {"format": "Blu-ray", "content_hash": h,
           "titles": [{"id": "0026%d.mpls" % k, "role": "extra", "duration": 60.0} for k in range(4)],
           "labels": {"00261.mpls": lab(Type.EXTRA, "My Own"), "00262.mpls": lab(Type.PROMO, "Planes!", core.LABEL_MENUS),
                      "00263.mpls": lab(Type.PROMO, "Old Name", core.LABEL_SEEN)}}
    args = types.SimpleNamespace(library=con)
    with caplog.at_level("INFO", logger=core.logger.name):
        scan.Scan.seen_before(args, rep)
    assert "00260.mpls labelled Promo Disney Movie Rewards from AAAAAAAA 00272.mpls" in caplog.text
    saved = core.get_labels(con, h)
    assert saved["00260.mpls"]["title"] == "Disney Movie Rewards" and saved["00260.mpls"]["source"] == core.LABEL_SEEN
    assert saved["00263.mpls"]["title"] == "Peter Pan"
    assert "00261.mpls" not in saved and "00262.mpls" not in saved       # (yours and the menus': not touched)
    assert rep["labels"]["00261.mpls"]["title"] == "My Own" and rep["labels"]["00262.mpls"]["title"] == "Planes!"
    assert rep["labels"]["00260.mpls"]["source"] == core.LABEL_SEEN
    assert next(t for t in rep["titles"] if t["id"] == "00260.mpls")["role"] == "promo"
    # (the menus reading it later: their word replaces one only seen elsewhere)
    mine = core.get_labels(con, h)
    assert scan.save_menu_label(con, h, mine, "00260.mpls", {"type": Type.PROMO, "title": "Rewards"})
    assert core.get_labels(con, h)["00260.mpls"]["source"] == core.LABEL_MENUS
    dvd = {"format": "DVD", "content_hash": "D" * 32, "titles": [{"id": "Title 1", "role": "extra", "duration": 9.0}]}
    scan.Scan.seen_before(args, dvd)
    assert "labels" not in dvd
    con.close()


def test_what_another_discs_menu_files_call_their_own_is_the_menus_own_here(tmp_path, monkeypatch, caplog):
    """Toy Story 3's audio set-up (00303) is, file for file, Toy Story's 00201, which Toy Story's menu files call
    their own ("maximizerSpeaker"): the menu's own here too (Role.MENU), its note naming where from. An older
    scan's word (junk, its note the menu's own) counts; the same encode only doesn't (an even still's length),
    nor a title only seen so elsewhere, nor one you labelled. Logged as the user put it (2026-12-10), unlike a label
    carried over: "reclassified as menu content due to" the other disc's hash and title."""
    _prints(monkeypatch, {b"setup": _eps(STILL), b"setup2": _eps(STILL), b"other": _eps(STILL, [600] * 8),
                          b"card": _eps(TRAILER)})
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    ts, ts3 = "A" * 32, "B" * 32
    own = "the menu's own \"maximizerSpeaker\", not an extra (its menu's code says)"
    con.executemany("INSERT INTO titles (hash, title_id, role, duration, chapters, note, clips) VALUES (?,?,?,?,1,?,?)",
                    [(ts, "00201.mpls", "menu", 420.0, own, "00368"),
                     (ts, "00202.mpls", "junk", 300.0, own.replace("Speaker", "Gamma"), "00376"),
                     (ts, "00203.mpls", "menu", 420.0, "the menu's own on another disc of yours (C's 1)", "00370")])
    with con:
        core.record_clip_prints(con, ts, _disc(tmp_path, "ts", {"00368": b"setup", "00376": b"card", "00370": b"setup"}),
                                [{"clip_list": c} for c in ("00368", "00376", "00370")])
        core.record_clip_prints(con, ts3, _disc(tmp_path, "ts3", {"00405": b"setup2", "00414": b"other",
                                                                  "00413": b"card", "00420": b"card"}),
                                [{"clip_list": c} for c in ("00405", "00414", "00413", "00420")])
    titles = [{"id": tid, "role": "extra", "duration": dur, "clip_list": c} for tid, dur, c in
              (("00303.mpls", 420.0, "00405"), ("00304.mpls", 420.0, "00414"), ("00306.mpls", 300.0, "00413"),
               ("00310.mpls", 300.0, "00420"))]
    found = core.menus_own_elsewhere(con, ts3, titles)
    assert {tid: their for tid, (_h, their, _n) in found.items()} == {"00303.mpls": "00201.mpls",
                                                                      "00306.mpls": "00202.mpls",
                                                                      "00310.mpls": "00202.mpls"}
    rep = {"format": "Blu-ray", "content_hash": ts3, "titles": titles,
           "labels": {"00306.mpls": {"type": Type.OTHER, "title": "Screen Calibration", "season": None, "episode": None}}}
    with caplog.at_level("INFO", logger=core.logger.name):
        scan.Scan.seen_before(types.SimpleNamespace(library=con), rep)
    assert "00303.mpls reclassified as menu content due to AAAAAAAA 00201.mpls" in caplog.text
    by = {t["id"]: t for t in rep["titles"]}
    # (its note as its log line, the user's, 2026-12-10: the other disc's hash, then its title)
    assert by["00303.mpls"]["role"] == "menu"
    assert by["00303.mpls"]["note"] == "reclassified as menu content due to AAAAAAAA 00201.mpls"
    assert by["00304.mpls"]["role"] == "extra" and by["00306.mpls"]["role"] == "extra"
    assert by["00310.mpls"]["role"] == "menu"
    con.close()
