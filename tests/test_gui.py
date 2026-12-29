"""The app, driven headlessly: first-run download, Settings, a scan, the rip plan."""
import os
import re
import time
from types import SimpleNamespace

import pytest

tk = pytest.importorskip("tkinter")
from disc_detective import app as dd_app
from disc_detective import drives as dd_drives, core, menus  # noqa: E402
from disc_detective import scan as dd_scan  # noqa: E402
from disc_detective import naming, plan  # noqa: E402
import fixtures  # noqa: E402

pytestmark = pytest.mark.gui


def scanner_of(app):
    """The scan's steps (scan.Scan) with the window's settings and its events, as serve runs them for it."""
    return dd_scan.Scan(app.scan_args(), events=app.scan_events(), disc_gone=app.disc_gone, stop=app.detect_stop)


def app_options(monkeypatch, offline=False, label=None):
    """The app's settings with these too: in its own reads (core.default_args) and in the commands it asks of serve
    (app.settings_cli, the scan's words)."""
    orig, orig_cli = core.default_args, dd_app.settings_cli
    more = dict({"offline": True} if offline else {}, **({"label": label} if label else {}))
    words = (["--offline"] if offline else []) + (["--label", label] if label else [])
    monkeypatch.setattr(core, "default_args", lambda **kw: orig(**dict(kw, **more)))
    monkeypatch.setattr(dd_app, "settings_cli", lambda settings: orig_cli(settings) + words)


def tiny_png(path, width=40, height=60):
    """A small grey PNG (a poster), written by hand: Tk's own PNG writer can hang under pytest's output capture
    (Python 3.14 on Windows, a test run alone: "called Tcl_Close on channel with refCount > 0" when it times out)."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + b"\x80\x80\x80" * width for _ in range(height))
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return str(path)


def shown_title(app):
    """The title as shown: the name, and the year beside it in its own label."""
    return (app.title_lbl.cget("text") + " " + app.year_lbl.cget("text")).strip()


@pytest.fixture
def gui(monkeypatch, tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("+0+0")
    monkeypatch.setattr(dd_app, "SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.setattr(dd_drives, "optical_drives", lambda: [])
    monkeypatch.setattr(dd_app.App, "MIN_STATUS_MS", 0)      # the story plays instantly in tests
    monkeypatch.setattr(dd_app.App, "refresh_credits", lambda self: None)     # (1.1 GB from the real IMDb otherwise)
    # a real message box waits for a click forever (on Windows the tests open real windows)
    for name in ("showerror", "showwarning", "showinfo"):
        monkeypatch.setattr(dd_app.messagebox, name, lambda *a, **k: None)
    for name in ("askyesno", "askokcancel", "askyesnocancel", "askquestion", "askretrycancel"):
        monkeypatch.setattr(dd_app.messagebox, name, lambda *a, **k: True)
    # likewise a native popup menu (Windows tracks it until clicked) and the file pickers;
    # the menu's entries are still built, so tests can read them
    monkeypatch.setattr(tk.Menu, "tk_popup", lambda self, *a, **k: None)
    monkeypatch.setattr(dd_app.ThemedMenu, "headless", True)
    for name in ("askdirectory", "askopenfilename", "asksaveasfilename"):
        monkeypatch.setattr(dd_app.filedialog, name, lambda *a, **k: "")
    made = {}
    for cls in (dd_app.FirstRunDialog, dd_app.SettingsDialog):
        orig = cls.__init__

        def init(self, *a, _o=orig, _n=cls.__name__, **k):
            _o(self, *a, **k)
            made[_n] = self
        monkeypatch.setattr(cls, "__init__", init)

    def pump(cond, secs=30):
        t = time.time()
        while time.time() - t < secs:
            root.update()
            time.sleep(0.02)
            if cond():
                return True
        return False
    yield root, made, pump
    import gc
    made.clear()
    gc.collect()            # free Tk objects here, on the main thread: freed later from a worker
    root.destroy()          # thread, Tcl aborts the whole test run
    gc.collect()


def test_first_run_then_settings(gui, github, tmp_path, monkeypatch):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", str(tmp_path / "imdb"))
    app = dd_app.App(root)
    assert pump(lambda: "FirstRunDialog" in made, 5)
    fr = made["FirstRunDialog"]
    assert sorted(fr.missing) == ["discdb", "imdb"]
    fr.start()
    assert pump(lambda: "Ready" in fr.prog.text.cget("text") or "Couldn't" in fr.prog.text.cget("text"), 60)
    assert "Ready" in fr.prog.text.cget("text")
    app.open_settings()
    sd = made["SettingsDialog"]
    assert "2 discs" in sd.status["discdb"].cget("text") and "titles" in sd.status["imdb"].cget("text")
    monkeypatch.setattr(core, "tmdb_get", lambda key, path, **p: {})
    sd.key.set("abc123")
    sd.test_key()
    assert pump(lambda: "works" in sd.key_note.cget("text"), 5)
    from disc_detective import subdl
    monkeypatch.setattr(subdl, "key_works", lambda key: None)
    sd.skey.set("subdl123")
    sd.test_subdl()
    assert pump(lambda: "works" in sd.skey_note.cget("text"), 5)
    assert sd.order.get() == "aired"                 # Plex's default
    sd.order.set("dvd")
    sd.update("discdb")
    assert pump(lambda: "Up to date" in sd.prog.text.cget("text"))
    sd.close()
    args = app.scan_args()
    assert args.tmdb_key == "abc123" and not args.no_art and not args.no_discdb_online   # (no choice in those)
    assert args.episode_order == "dvd"
    assert dd_app.load_settings()["tmdb_key"] == "abc123"
    assert args.subdl_key == "subdl123" and "--subdl-key" in app.engine_words()


def test_scan_shows_the_answer_and_plan(gui, tmp_path, imdb_dir, monkeypatch):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True)
    disc = fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED"))
    app = dd_app.App(root)
    app.source.set(disc)
    app.source_changed()
    app.outdir.set(str(tmp_path / "Rips"))
    app.scan()
    assert pump(lambda: app.rep is not None and not app.busy, 60), app.status.cget("text")
    assert shown_title(app).startswith("Justified")
    assert app.plan_lbl.cget("text") == "Will rip 4 episodes (S01E01–S01E04)"
    assert app.standing_lbl.cget("text") == "Case closed" and app.status.cget("text") == ""
    plan = dd_app.plan_rip(app.rep, dd_app.preview_titles(app.rep), False)
    assert [p["dest"].split("/")[-1] for p in plan][0].startswith("Justified (2010) - s01e01 - Fire in the Hole")
    if app.rep.get("art"):
        # (packed as the scan ends; drawn on the next update -- if the window itself is: on a CI runner's desktop it
        # now and then isn't, and the column wasn't either, the same commit passing in another run, 2026-12-03. Again
        # on Windows 3.9, 2026-12-14, passing in the push run of the same commit: the message says which part failed)
        assert pump(lambda: app.pic_col.winfo_manager() == "pack" and
                    (app.pic_col.winfo_ismapped() or not root.winfo_ismapped()), 5), \
            "picture column: managed by %r, mapped %s; window mapped %s, viewable %s; art %r" % (
                app.pic_col.winfo_manager(), app.pic_col.winfo_ismapped(), root.winfo_ismapped(),
                root.winfo_viewable(), {k: app.rep["art"].get(k) for k in ("source", "image")})


def test_a_picture_that_wont_load_at_first_is_shown_once_it_does(gui, tmp_path, monkeypatch):
    """A Windows CI run, 2026-12-14: the scan's picture was written and in the report, but its column never shown --
    the file not loading just then (held a moment, a virus scan likely) and never tried again. Now it's tried again
    shortly, and why it didn't load is logged; one that never loads stops after PICTURE_TRIES, its column not shown."""
    root, made, pump = gui
    app_options(monkeypatch, offline=True)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    png = tiny_png(str(tmp_path / "ABC_disc.png"))
    real, calls = dd_app.th.scaled_photo, []

    def held_at_first(path, fails=1):
        calls.append(path)
        if len(calls) <= fails:
            raise dd_app.tk.TclError("couldn't open %s: permission denied" % path)
        return real(path)

    monkeypatch.setattr(dd_app.th, "scaled_photo", held_at_first)
    app.rep = rep = {"art": {"image": png, "source": "disc"}}
    app.show_picture(rep)
    assert app.pic_col.winfo_manager() == ""
    assert pump(lambda: app.pic_col.winfo_manager() == "pack", 5)
    assert len(calls) == 2

    calls.clear()
    monkeypatch.setattr(dd_app.th, "scaled_photo", lambda path: held_at_first(path, fails=99))
    app.rep = rep = {"art": {"image": png, "source": "disc"}}
    app.show_picture(rep)
    pump(lambda: False, (dd_app.PICTURE_TRIES + 1) * dd_app.PICTURE_RETRY_MS / 1000)
    assert len(calls) == dd_app.PICTURE_TRIES and app.pic_col.winfo_manager() == ""


def test_choose_another_match_and_forget_it(gui, tmp_path, imdb_dir, monkeypatch):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True)
    disc = fixtures.make_reel_movie_bluray(str(tmp_path / "CHICKEN_RUN"))
    app = dd_app.App(root)
    app.source.set(disc)
    app.source_changed()

    def scan():
        app.rep = None
        app.scan()
        assert pump(lambda: app.rep is not None and not app.busy, 60), app.status.cget("text")
    scan()
    assert shown_title(app).startswith("Chicken Run (2000)")
    assert app.plan_lbl.cget("text").startswith("Will rip the feature")
    assert app.match_btn.winfo_ismapped() and app.match_btn.cget("text") == "Not right?"
    assert app.confirm_btn.winfo_ismapped() and not app.confirmed_lbl.winfo_ismapped()
    app.match_menu()
    labels = [app.match_popup.entrycget(i, "label") for i in range(app.match_popup.index("end") + 1)
              if app.match_popup.type(i) == "command"]
    app.match_popup.unpost()
    assert labels == ["Enter it myself…"]          # one confident match: nothing else to offer; no "yes" in here
    app.choose({"kind": "movie", "name": "Chicken Run: Dawn of the Nugget", "year": 2023})   # saves + rescans
    assert pump(lambda: app.rep is not None and not app.busy and app.rep.get("personal_hit"), 60)
    assert shown_title(app).startswith("Chicken Run: Dawn of the Nugget (2023)")
    assert app.confirmed_lbl.winfo_ismapped() and not app.confirm_btn.winfo_ismapped()
    app.use_answer(None)                                  # "Forget my answer"
    assert pump(lambda: app.rep is not None and not app.busy and not app.rep.get("personal_hit"), 60)
    assert shown_title(app).startswith("Chicken Run (2000)")
    app.confirm()                                         # ✓ That's right
    assert pump(lambda: app.rep is not None and not app.busy and app.rep.get("personal_hit"), 60)
    assert app.rep["personal_hit"]["truth"].startswith("Chicken Run (2000) {imdb-tt")
    assert app.confirmed_lbl.winfo_ismapped() and shown_title(app) == "Chicken Run (2000)"


def test_type_the_answer_in(gui, tmp_path, monkeypatch):
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    got = []
    monkeypatch.setattr(app, "use_answer", got.append)
    d = dd_app.MatchDialog(root, app, title="Justified", year=2010, tv=True, season=1, disc=None)
    d.disc.set("2")
    d.ok()
    d2 = dd_app.MatchDialog(root, app, title="", year=None)
    d2.ok()                                               # no title: stays open and says so
    assert "Enter the title" in d2.note.cget("text")
    d2.title.set("Hercules")
    d2.year.set("1997")
    d2.ok()
    assert got == ["Justified (2010) S1 D2", "Hercules (1997)"]
    # a show with no season to give (a whole series' bonus disc), typed in or picked from the results
    got.clear()
    d3 = dd_app.MatchDialog(root, app, title="Psych", year=2006, tv=True)
    d3.ok()
    d4 = dd_app.MatchDialog(root, app, title="Psych", year=2006, tv=True,
                            picked={"name": "Psych", "year": 2006, "imdb_id": "tt0491738", "kind": "tv"})
    d4.ok()
    d5 = dd_app.MatchDialog(root, app, title="Psych", year=2006, tv=True, season=0,
                            picked={"name": "Psych", "year": 2006, "imdb_id": "tt0491738", "kind": "tv"})
    d5.ok()
    assert got == ["Psych (2006)", "Psych (2006) {imdb-tt0491738}", "Psych (2006) S0 {imdb-tt0491738}"]
    assert core.parse_truth(got[2])["season"] == 0 and core.parse_truth(got[1])["season"] is None
    # nonsense for a season still isn't one
    d6 = dd_app.MatchDialog(root, app, title="Psych", year=2006, tv=True)
    d6.season.set("two")
    d6.ok()
    assert "should be a number" in d6.note.cget("text") and len(got) == 3
    d6.close()


def test_enter_it_myself_as_several_films(gui, monkeypatch):
    """Enter it myself… > Multi-film: a list of the disc's films, not tied to titles yet. It starts
    from the films the scan suspects; Add a film… searches for one more, Remove takes one out.
    Use this matches each film to a title by length and saves it as your answer, no more asked
    (a mix-up is put right in Edit titles: each film's title, FILM)."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    opened, searches = [], []
    monkeypatch.setattr(app, "use_answer", opened.append)
    app.rep = {"kind": "movie", "titles": [{"id": "Title 1", "role": "junk", "duration": 30},
                                           {"id": "Title 3", "role": "feature", "duration": 5862},
                                           {"id": "Title 5", "role": "extra", "duration": 5396},
                                           {"id": "Title 7", "role": "extra", "duration": 4500}],
               "candidates": [{"kind": "movie", "name": "Rush Hour", "year": 1998, "imdb_id": "tt0120812",
                               "runtime": 98, "score": 58}]}
    d = dd_app.MatchDialog(root, app, title="Rush Hour", year=1998, multi=True)
    root.update()
    assert not d.results.winfo_ismapped() and d.film_box.winfo_ismapped()
    assert [c["name"] for c in d.films] == ["Rush Hour"]          # the one the scan suspects
    d.ok()                                                        # one film isn't several
    assert "at least two" in d.note.cget("text") and not opened
    real = dd_app.MatchDialog
    monkeypatch.setattr(dd_app, "MatchDialog", lambda root, app, on_pick=None, **kw: searches.append(on_pick))
    d.add_film()
    searches[-1]({"imdb_id": "tt0266915", "name": "Rush Hour 2", "year": 2001, "runtime": 90, "kind": "movie"})
    searches[-1]({"imdb_id": "tt0293564", "name": "Rush Hour 3", "year": 2007, "runtime": 91, "kind": "movie"})
    searches[-1]({"imdb_id": "tt0293564", "name": "Rush Hour 3", "year": 2007, "runtime": 91, "kind": "movie"})
    assert [c["name"] for c in d.films] == ["Rush Hour", "Rush Hour 2", "Rush Hour 3"]   # no doubles
    d.remove_film(2)                                              # a mistake
    monkeypatch.setattr(dd_app, "MatchDialog", real)
    d.ok()
    assert not d.top.winfo_exists()
    assert opened == ["Rush Hour & Rush Hour 2 {films:Title 3=tt0120812|Title 5=tt0266915}"]


def test_multi_film_has_a_place_for_each_feature(gui, monkeypatch):
    """Two features on the disc (October Collections: 90 and 102 minutes), taken for one film:
    Multi-film starts with a place for each, the film the scan found in one, the other to search
    for. Use this waits for both; Search… fills its own row, Change… replaces a film."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    opened, searches = [], []
    monkeypatch.setattr(app, "use_answer", opened.append)
    app.rep = {"kind": "movie", "titles": [{"id": "Title 1", "role": "feature", "duration": 5386},
                                           {"id": "Title 2", "role": "version", "duration": 6120}],
               "candidates": [{"kind": "movie", "name": "You Wish!", "year": 2003, "imdb_id": "tt0346176",
                               "runtime": 90, "score": 80}]}
    d = dd_app.MatchDialog(root, app, multi=True)
    assert [c and c["name"] for c in d.films] == ["You Wish!", None]
    rows = [w.cget("text") for w in d.film_list.winfo_children() if w.winfo_class() in ("TLabel", "TButton")]
    assert "Film 2: not chosen yet" in rows and "Search…" in rows and "Change…" in rows
    d.ok()
    assert "Search for each film" in d.note.cget("text") and not opened
    monkeypatch.setattr(dd_app, "MatchDialog", lambda root, app, on_pick=None, **kw: searches.append(on_pick))
    d.add_film(1)
    searches[-1]({"imdb_id": "tt2", "name": "Second Film", "year": 2004, "runtime": 102, "kind": "movie"})
    d.add_film(0)                                                 # not You Wish! after all
    searches[-1]({"imdb_id": "tt1", "name": "First Film", "year": 2005, "runtime": 89, "kind": "movie"})
    assert [c["name"] for c in d.films] == ["First Film", "Second Film"]
    d.ok()
    assert opened == ["First Film & Second Film {films:Title 1=tt1|Title 2=tt2}"]


def test_type_ahead_picks_an_exact_imdb_entry(gui, imdb_dir, monkeypatch, tmp_path):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    png = tiny_png(tmp_path / "p.png")
    asked = []
    monkeypatch.setattr(core, "thumbs_for", lambda cands, args: asked.append(len(cands)) or
                        {c["imdb_id"]: png for c in cands})
    app = dd_app.App(root)
    got = []
    monkeypatch.setattr(app, "use_answer", got.append)
    d = dd_app.MatchDialog(root, app, title="")
    d.title.set("Hercul")
    assert pump(lambda: len(d.results.get_children()) >= 4, 5)
    rows = {iid: d.results.item(iid, "text") for iid in d.results.get_children()}
    assert pump(lambda: all(d.results.item(i, "image") for i in rows), 5)      # posters filled in
    assert asked
    iid = next(i for i, t in rows.items() if "Hercules (1998)" in t)
    d.results.selection_set(iid)
    d.pick()
    assert d.tv() and d.picked["kind"] == "tv" and d.pick_lbl.cget("text").startswith("Using IMDb tt")
    d.season.set("1")
    d.ok()
    assert got[0].startswith("Hercules (1998) S1 {imdb-tt")


def test_menu_shows_posters_beside_guesses(gui, tmp_path, monkeypatch):
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    png = tiny_png(tmp_path / "p.png")
    app = dd_app.App(root)
    app.rep = {"content_hash": "B" * 32, "label_parsed": {}, "kind": "movie", "best_guess": "Hercules (1997)",
               "candidates": [{"kind": "movie", "name": "Hercules", "year": 1997, "score": 70, "imdb_id": "tt1", "thumb": png},
                              {"kind": "movie", "name": "Hercules", "year": 2014, "score": 65, "imdb_id": "tt2", "thumb": png},
                              {"kind": "tv", "name": "Hercules", "year": 1998, "score": 50, "imdb_id": "tt3"}]}
    app.match_menu()
    m = app.match_popup
    entries = [(m.entrycget(i, "label"), m.entrycget(i, "image")) for i in range(m.index("end") + 1)
               if m.type(i) == "command"]
    m.unpost()
    assert not any(l.startswith("✓") for l, _ in entries)               # confirming is its own button now
    assert not any("(1997)" in l for l, _ in entries)                   # the guess in use isn't an "other"
    with_img = [l for l, img in entries if img]
    assert any("(2014)" in l for l in with_img)
    assert any("(1998)" in l for l, img in entries if not img)       # no poster: still listed


def test_title_is_clean_and_details_go_underneath():
    rep = {"content_hash": "ABCDEF0123456789" * 2, "kind": "movie", "label": "HERCULES", "mastered": "2000-05",
           "best_guess": "Hercules (1997) {imdb-tt0119282}", "personal_hit": {"truth": "Hercules (1997) {imdb-tt0119282}"},
           "match": {"name": "Hercules", "year": 1997, "kind": "movie", "imdb_id": "tt0119282", "sure": True}}
    assert dd_app.display_title(rep) == "Hercules (1997)"
    d = dict(dd_app.detail_rows(rep))
    assert d == {"IMDb": "tt0119282", "Disc label": "HERCULES", "Mastered": "2000-05", "Fingerprint": "ABCDEF01"}
    tv = {"content_hash": "0" * 32, "kind": "tv", "match": {"name": "Psych", "year": 2006, "kind": "tv",
                                                          "season": 1, "disc": 2}}
    assert dd_app.display_title(tv) == "Psych (2006)  ·  Season 1, Disc 2"
    # (a show of only one season: no season said, a disc number still; its episodes' source, not the season's why)
    one = {"content_hash": "0" * 32, "kind": "tv", "match": {"name": "Merlin", "year": 1998, "kind": "tv",
                                                           "season": 1, "disc": None, "seasons": 1},
           "episode_guess": {"source": "TVmaze aired order", "guess": ["S01E01 Part 1", "S01E02 Part 2"],
                             "note": "season 1: the show has only one season; TVmaze aired order, named in aired order"}}
    assert dd_app.display_title(one) == "Merlin (1998)"
    assert dict(dd_app.detail_rows(one))["Episodes"] == "TVmaze aired order, named in aired order"
    assert dd_app.display_title(dict(one, match=dict(one["match"], disc=2))) == "Merlin (1998)  ·  Disc 2"
    many = dict(one, match=dict(one["match"], seasons=5), episode_guess=dict(
        one["episode_guess"], note="season 1: the only season out when the disc was mastered (2010-10); TVmaze aired order"))
    assert dd_app.display_title(many) == "Merlin (1998)  ·  Season 1"
    assert dict(dd_app.detail_rows(many))["Episodes"].startswith("season 1: the only season out")
    assert dd_app.display_title({"content_hash": "0" * 32, "best_guess": "Some Label (unconfirmed) | x"}) == "Some Label (unconfirmed)"


def test_short_film_disc_confirm_and_fix_titles(gui, tmp_path, imdb_dir, monkeypatch):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True, label="WALLACE_AND_GROMIT")
    disc = fixtures.make_shorts_bluray(str(tmp_path / "WALLACE_AND_GROMIT"))
    app = dd_app.App(root)
    app.source.set(disc)
    app.source_changed()

    def wait(cond):
        assert pump(lambda: app.rep is not None and not app.busy and cond(), 60), app.status.cget("text")
    app.scan()
    wait(lambda: True)
    assert shown_title(app) == "Wallace & Gromit Collection"
    assert app.plan_lbl.cget("text") == "Will rip 3 films"
    assert app.confirm_btn.winfo_ismapped()                         # collections can be confirmed now
    app.match_menu()
    labels = [app.match_popup.entrycget(i, "label") for i in range(app.match_popup.index("end") + 1)
              if app.match_popup.type(i) == "command"]
    app.match_popup.unpost()
    assert "It's one film or TV show instead…" in labels
    scans = []
    app.scan = lambda: scans.append(1)                              # (an instance attribute: del restores)
    app.confirm()                                                   # ✓ That's right: saved, no rescan
    del app.scan
    root.update()
    assert not scans and app.rep.get("personal_hit")
    assert app.standing_full == "Saved to your case files"
    assert app.rep["kind"] == "collection" and app.confirmed_lbl.winfo_ismapped()
    # Edit titles: which film each title is (FILM): give one another's film (they swap), make
    # one not a film, and rename the collection
    d = dd_app.TitlesDialog(root, app, app.rep["content_hash"], "Wallace & Gromit", rep=app.rep)
    assert d.collection and "FILM" in d.cols
    assert set(d.films) >= {"00001.mpls", "00002.mpls", "00003.mpls"}
    shave, trousers = dict(d.films["00003.mpls"]), dict(d.films["00002.mpls"])
    d.set_film("00002.mpls", shave)
    assert d.films["00002.mpls"] == shave and d.films["00003.mpls"] == trousers    # swapped
    texts = [w.cget("text") for w in d.film_cells["00002.mpls"].winfo_children()]
    assert texts[0].endswith("A Close Shave (1995)") and texts[1] == "Change…"
    d.vars["00003.mpls"]["type"].set("Extra")                      # not a film after all
    assert "00003.mpls" not in d.films and not d.film_cells["00003.mpls"].winfo_children()
    d.coll_name.set("Wallace & Gromit: Three Amazing Adventures")   # the name is editable too
    d.save()
    app.rep = None
    wait(lambda: app.rep.get("personal_hit"))
    items = {i["title_id"]: i["name"] for i in app.rep["candidates"][0]["items"]}
    assert items == {"00001.mpls": "A Grand Day Out", "00002.mpls": "Wallace & Gromit: A Close Shave"}
    assert shown_title(app) == "Wallace & Gromit: Three Amazing Adventures"
    assert app.plan_lbl.cget("text") == "Will rip 2 films"


def test_picking_one_film_for_a_title(gui, imdb_dir, monkeypatch):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    monkeypatch.setattr(core, "thumbs_for", lambda cands, args: {})
    app = dd_app.App(root)
    got = []
    d = dd_app.MatchDialog(root, app, title="", on_pick=got.append)
    assert not d.tv_row.winfo_ismapped()
    d.ok()
    assert "Pick one" in d.note.cget("text") and not got                 # typing alone isn't enough here
    d.title.set("Wrong Trousers")
    assert pump(lambda: len(d.results.get_children()) >= 1, 5)
    d.results.selection_set("0")
    d.pick()
    d.ok()
    assert got and got[0]["name"].endswith("The Wrong Trousers") and got[0]["imdb_id"].startswith("tt")


def test_long_title_list_scrolls_and_keeps_the_buttons_on_screen(gui, tmp_path, imdb_dir, monkeypatch):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True)
    app = dd_app.App(root)
    app.extras.set(True)                     # (extras in the lists, as they are when ripped)
    app.source.set(fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED")))
    app.source_changed()
    app.scan()
    assert pump(lambda: app.rep is not None and not app.busy, 60)
    app.rep["titles"] += [{"id": "%05d.mpls" % (500 + i), "role": "extra", "duration": 120 + i, "audio": []}
                          for i in range(90)]                           # a disc with lots of extras
    picker = dd_app.TitlePicker(root, app)
    root.update()
    top, screen = picker.top, root.winfo_screenheight()
    assert picker.area.scrolls() and picker.area.bar.winfo_ismapped()
    assert top.winfo_height() <= screen
    ok = [w for f in top.winfo_children() for w in f.winfo_children()
          if w.winfo_class() == "TButton" and w.cget("text") == "OK"]
    assert ok and ok[0].winfo_ismapped() and ok[0].winfo_rooty() + ok[0].winfo_height() <= screen
    # the wheel scrolls the list with the pointer over a row, not just over the scrollbar
    row = [w for w in picker.area.inner.winfo_children() if w.winfo_class() == "TLabel"][10]
    assert picker.area.canvas.yview()[0] == 0
    row.event_generate("<MouseWheel>", delta=-120)
    root.update()
    assert picker.area.canvas.yview()[0] > 0
    row.event_generate("<MouseWheel>", delta=120)
    root.update()
    assert picker.area.canvas.yview()[0] == 0
    # a trackpad (Windows precision touchpad) sends many small deltas: they add up
    for _ in range(8):
        row.event_generate("<MouseWheel>", delta=-15)
    root.update()
    assert picker.area.canvas.yview()[0] > 0
    picker.area.canvas.yview_moveto(0)
    root.update()
    # Tk 9 trackpads send <TouchpadScroll> (vertical step in the low 16 bits of %D), measured
    # on Windows: 65347 is -189 (down the page), 268 is up; Tk 8.6 can't generate it, so fake one
    assert dd_app.ScrollArea.touch_dy(65347) == -189 and dd_app.ScrollArea.touch_dy(268) == 268
    assert dd_app.ScrollArea.touch_dy((5 << 16) | 0) == 0                 # sideways only
    fake = type("E", (), {"widget": row, "delta": 65347, "x_root": 0, "y_root": 0})()
    dd_app.ScrollArea._dispatch_touch(fake)
    root.update()
    assert picker.area.canvas.yview()[0] > 0
    picker.area.canvas.yview_moveto(0)
    root.update()
    # Windows may deliver the wheel to the focused widget elsewhere: the pointer decides. What's
    # under it is asked of the screen, so keep the list in front of any other program's window
    top.attributes("-topmost", True)
    top.lift()
    root.update()
    x, y = row.winfo_rootx() + 5, row.winfo_rooty() + 5
    assert str(row.winfo_containing(x, y) or "").startswith(str(picker.area)), \
        "another window covers the test's window (a desktop in use): run the GUI tests again"
    ok[0].event_generate("<MouseWheel>", delta=-120, rootx=x, rooty=y, x=0, y=0)
    root.update()
    assert picker.area.canvas.yview()[0] > 0
    picker.top.destroy()
    small = dd_app.ScrollArea(root)                                      # short lists don't scroll
    ttk_label = dd_app.ttk.Label(small.inner, text="one row")
    ttk_label.pack()
    small.pack()
    root.update()
    assert not small.scrolls() and not small.bar.winfo_ismapped()
    # scrolled to the end, then rows taken away (Show more unticked): back within the rows left,
    # not blank past their end
    long = dd_app.ScrollArea(root)
    rows = [dd_app.ttk.Label(long.inner, text="row %d" % i) for i in range(400)]
    for w in rows:
        w.pack()
    long.pack()
    root.update()
    long.canvas.yview_moveto(1.0)
    root.update()
    for w in rows[200:]:
        w.destroy()
    long.fit()                                  # (as the lists do after a refill)
    root.update()
    assert long.scrolls()
    # (the last rows in view: within a scroll step of the end)
    assert 0 < long.canvas.canvasy(0) <= long.inner.winfo_reqheight() - long.max_h + 20



def test_ticked_version_is_an_edition():
    rep = {"format": "DVD", "content_hash": "8" * 32, "plex_names": [], "discdb": {"hit": None},
           "candidates": [{"kind": "movie", "name": "Film", "year": 1999, "imdb_id": "tt0000009", "score": 99}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 5400, "video": "NTSC 16:9"},
                      {"id": "Title 2", "role": "version", "duration": 5400, "video": "NTSC 4:3",
                       "edition": "Fullscreen"}]}
    rep["plex_names"] = ["Title 1        -> Film (1999) {imdb-tt0000009}/Film (1999).mkv"]
    plan = dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)
    assert [p["title_id"] for p in plan] == ["Title 1"]                    # widescreen only by default
    both = dd_app.plan_rip(rep, dd_app.preview_titles(rep), False, selected={"Title 1", "Title 2"})
    assert [p["dest"] for p in both] == ["Film (1999) {imdb-tt0000009}/Film (1999).mkv",
                                         "Film (1999) {imdb-tt0000009}/Film (1999) {edition-Fullscreen}.mkv"]
    # a picture-in-picture mode (Maximum Movie Mode) ticked by hand: an extra, never a Plex edition of the film
    rep["titles"][1].update(edition="Picture-in-Picture", note="Title 1 with picture-in-picture extras (62% the same video, +22 min)")
    assert dd_app.plan_rip(rep, dd_app.preview_titles(rep), False, selected={"Title 2"})[0]["dest"] == \
        "Film (1999) {imdb-tt0000009}/Other/Film (1999) - Picture-in-Picture.mkv"
    assert dd_app.pip_of(rep["titles"][1]) == "Title 1" and dd_app.pip_of(rep["titles"][0]) is None
    # Rush Hour 3: both copies labelled the main film (Fullscreen, Widescreen), so both features:
    # the fullscreen one is still left for you to tick; a film only on disc in 4:3 is ripped
    wide = {"standard": "NTSC", "aspect": "16:9", "letterboxed": False}
    rep["titles"] = [{"id": "Title 1", "role": "feature", "duration": 5442, "video_info": dict(wide, aspect="4:3")},
                     {"id": "Title 20", "role": "feature", "duration": 5442, "video_info": wide}]
    rep["plex_names"] = []
    assert [p["title_id"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)] == ["Title 20"]
    rep["titles"][1]["video_info"] = dict(wide, aspect="4:3")
    assert len(dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)) == 2
    # the better picture whatever the shape: a 4K copy over its 1080p one; two cuts in one
    # picture (The Iron Giant's editions) are both kept, and so are copies far apart in length
    hd = {"height": 1080, "aspect": "16:9"}
    rep["titles"] = [{"id": "00800.mpls", "role": "feature", "duration": 5376, "video_info": dict(hd, height=2160, hdr=True)},
                     {"id": "00801.mpls", "role": "feature", "duration": 5376, "video_info": hd}]
    assert [p["title_id"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)] == ["00800.mpls"]
    rep["titles"][0]["video_info"] = hd
    assert len(dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)) == 2
    rep["titles"][1].update(duration=8000, video_info=dict(hd, aspect="4:3"))
    assert len(dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)) == 2


def test_rip_preferences_in_settings(gui, monkeypatch):
    """Settings > Disc > Ripping: Include extras is the rip menu's own tick (either one
    changes both, remembered). No Prefer widescreen: the better picture is always the default."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    d = dd_app.SettingsDialog(root, app)
    assert not app.extras.get() and not hasattr(d, "wide")
    ticks = {w.cget("text"): w for w in made_widgets(d.top) if w.winfo_class() == "TCheckbutton"}
    ticks["Include extras by default"].invoke()
    assert app.extras.get() and dd_app.load_settings()["extras"]
    assert "Prefer widescreen" not in ticks
    # (foreign films in their original language: off by default, the rip menu's too)
    assert not app.original.get()
    ticks["Foreign films and shows in their original language"].invoke()
    assert app.original.get() and dd_app.load_settings()["original_language"]
    assert "Foreign films and shows in their original language" in [e["label"] for e in app.rip_btn.menu.entries]
    d.close()


def test_settings_are_on_the_tab_they_belong_to(gui, monkeypatch):
    """Disc Scan has what shapes a scan and its titles; Integrations the programs and keys."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    d = dd_app.SettingsDialog(root, app)
    tabs = {d.tabs.tab(t, "text"): " | ".join(str(w.cget("text")) for w in made_widgets(d.tabs.nametowidget(t))
                                             if w.winfo_class() in ("TLabel", "TCheckbutton", "TRadiobutton"))
            for t in d.tabs.tabs()}
    assert list(tabs) == ["DISC", "DATA", "INTEGRATIONS"]
    on = lambda tab, *texts: [t for t in texts if t not in tabs[tab] or any(t in v for k, v in tabs.items() if k != tab)]
    assert not on("DISC", "Include extras by default", "from a DVD's menus", "from a Blu-ray's menus",
                  "During a scan", "copies and Play Alls", "aired order")
    assert not on("INTEGRATIONS", "MakeMKV", "TMDB key", "Gemini key", "Posters", "AI Assistance")
    assert "VLC | " in tabs["INTEGRATIONS"]        # (its heading: Detect titles' words say what it's for)
    assert "IMDb" in tabs["DATA"] and "IMDb credits" not in " | ".join(tabs.values())       # (part of IMDb's data)
    every = " | ".join(tabs.values())
    assert "thediscdb.com when scanning" not in every and "Show posters" not in every   # (they just happen)
    d.close()


def test_extras_are_in_the_title_lists_only_when_theyre_ripped(gui, tmp_path, monkeypatch):
    """Include extras on: in sight. Off: under Show more with the promos, in both lists, and not waiting to be
    confirmed, there to browse. A tick you've made stays in sight."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "6" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000},
                      {"id": "Title 3", "role": "extra", "duration": 300},
                      {"id": "Title 4", "role": "promo", "duration": 200}], "labels": {}}
    app.rep = rep
    assert not app.extras.get()                                       # (off until you say)
    picker = dd_app.TitlePicker(root, app)
    assert set(picker.vars) == {"Title 1"}
    assert picker.more.cget("text") == "Show 2 more: extras, duplicates, play-alls, promos and pieces of the film"
    picker.show_all.set(True)
    picker.refill()
    assert set(picker.vars) == {"Title 1", "Title 3", "Title 4"}
    picker.vars["Title 3"].set(True)
    picker.show_all.set(False)
    picker.refill()
    assert "Title 3" in picker.vars                                   # (ticked: stays)
    picker.top.destroy()
    # a picture-in-picture mode nobody's named (Maximum Movie Mode, the user's 2026-12-07): with the extras, not up
    # with the film's cuts -- under Show more while extras aren't ripped, after the extras when they are
    rep["titles"].append({"id": "Title 2", "role": "version", "duration": 7300, "edition": "Picture-in-Picture",
                          "note": "Title 1 with picture-in-picture extras (62% the same video, +22 min)"})
    picker = dd_app.TitlePicker(root, app)
    assert set(picker.vars) == {"Title 1"}
    picker.show_all.set(True)
    picker.refill()
    assert [t["id"] for t in picker.rows][:3] == ["Title 1", "Title 2", "Title 3"]
    assert picker.what(picker.rows[1]) == "Picture-in-picture mode of Title 1"
    picker.top.destroy()
    rep["titles"].pop()
    app.extras.set(True)
    picker = dd_app.TitlePicker(root, app)
    assert set(picker.vars) == {"Title 1", "Title 3"}
    assert picker.more.cget("text") == "Show 1 more: duplicates, play-alls, promos and pieces of the film"
    picker.top.destroy()
    # Edit titles: even one the menus have a word on
    rep.update(staked_out=True, detected={"Title 3": {"type": "Extra", "title": "Making Of", "season": "", "episode": ""}})
    assert app.titles_waiting() == ["Title 3"]
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert "Title 3" in d.vars and d.heads["CONFIRM?"].cget("text") == "CONFIRM?"
    d.close()
    app.extras.set(False)
    assert app.titles_waiting() == []
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert set(d.vars) == {"Title 1"} and d.heads["CONFIRM?"].cget("text") == ""
    d.show_all.set(True)
    d.refill()
    assert "Title 3" in d.vars and d.heads["CONFIRM?"].cget("text") == "CONFIRM?"
    d.close()
    # an ad the menus named, though it waits to be confirmed: under Show more, not counted, after the
    # extras there; and what's down as an extra by the menus, though the scan took it for an ad, is one
    rep["detected"].update({"Title 4": {"type": "Promo", "title": "Previews", "season": "", "episode": ""}})
    rep["titles"].append({"id": "Title 5", "role": "promo", "duration": 250})
    rep["detected"]["Title 5"] = {"type": "Featurette", "title": "On Set", "season": "", "episode": ""}
    assert app.titles_waiting() == []
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert set(d.vars) == {"Title 1"}
    d.show_all.set(True)
    d.refill()
    assert [t for t in d.vars] == ["Title 1", "Title 3", "Title 5", "Title 4"]
    d.close()
    app.extras.set(True)
    assert sorted(app.titles_waiting()) == ["Title 3", "Title 5"]
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert [t for t in d.vars] == ["Title 1", "Title 3", "Title 5"]
    d.close()
    # a copy and a Play All, nothing to change on either: last of all, under the ads
    rep["titles"] += [{"id": "Title 6", "role": "duplicate", "duration": 6000, "note": "same video as Title 1"},
                      {"id": "Title 7", "role": "play-all", "duration": 500, "note": "plays Title 3, Title 5"}]
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_all.set(True)
    d.refill()
    assert d.shown[-3] == "Title 4" and set(d.shown[-2:]) == {"Title 6", "Title 7"}
    d.close()


def test_imdb_credits_are_part_of_imdbs_data(tmp_path, monkeypatch):
    built = []
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: None)
    monkeypatch.setattr(core, "imdb_credits_build", lambda d, log=None: built.append(d))
    current = {"built": "2026-11-01", "current": True, "people": 1, "mb": 1}
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: current)
    monkeypatch.setattr(core, "imdb_index_info", lambda d: {"built": "2026-11-01", "titles": 1, "current": True})
    args = SimpleNamespace(imdb_dir="imdb")
    core.update_data(args, ["imdb"])
    assert not built                                   # (up to date)
    core.update_data(args, ["imdb"], force=True)
    assert built == ["imdb"]                           # (Update now: both)
    built.clear()
    core.update_data(args, [])
    assert not built
    # a scan refreshed the IMDb index: the credits follow, out of the way, at the next launch (data-refresh, which the
    # app asks serve for)
    from disc_detective import services
    from disc_detective import credits as dd_credits
    monkeypatch.setattr(dd_credits, "mpa_stale", lambda d: False)
    assert services.data_refresh(args, []) == {"credits": False, "mpa": False}
    monkeypatch.setattr(core, "imdb_index_info", lambda d: {"built": "2026-12-01", "titles": 1, "current": True})
    assert core.imdb_credits_stale("imdb")
    assert services.data_refresh(args, [])["credits"]
    assert built == ["imdb"]
    built.clear()

    def fails(d, log=None):
        built.append("tried")
        raise OSError("no connection")
    monkeypatch.setattr(core, "imdb_credits_build", fails)
    assert not services.data_refresh(args, [])["credits"]      # (logged: never a problem for the app)
    assert built == ["tried"]


def test_first_run_offers_imdb_when_only_its_credits_are_missing(tmp_path, monkeypatch):
    """Not fetched behind your back when there are none yet: 1.1 GB is asked for."""
    asked, refreshed = [], []
    monkeypatch.setattr(core, "imdb_index_info", lambda d: {"built": "2026-11-01", "titles": 1, "current": True})
    monkeypatch.setattr(core, "discdb_index_info", lambda d: {"built": "2026-11-01", "discs": 1})
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: None)
    monkeypatch.setattr(dd_app, "FirstRunDialog", lambda root, app, missing: asked.append(missing))
    # (what data there is, as serve's data-info says)
    app = SimpleNamespace(root=None, settings={}, refresh_credits=lambda: refreshed.append(1),
                          data_info=lambda: {"discdb": core.discdb_index_info("d"), "imdb": core.imdb_index_info("i"),
                                             "credits": core.imdb_credits_info("i")})
    dd_app.App.maybe_first_run(app)
    assert asked == [["imdb"]] and not refreshed
    asked.clear()
    app.settings["skip_first_run"] = True
    dd_app.App.maybe_first_run(app)
    assert not asked and not refreshed
    monkeypatch.setattr(core, "imdb_credits_info", lambda d: {"built": "2026-11-01", "current": True})
    app.settings.clear()
    dd_app.App.maybe_first_run(app)
    assert not asked and len(refreshed) == 1


def test_nothing_clicked_shows_a_focus_outline(gui):
    root, made, pump = gui
    from disc_detective import theme
    layout = [("a.tab", {"sticky": "nswe", "children": [("a.focus", {"side": "top", "children": [("a.label", {"sticky": ""})]})]})]
    assert theme._without_focus(layout) == [("a.tab", {"sticky": "nswe", "children": [("a.label", {"sticky": ""})]})]
    theme.setup(root)
    style = tk.ttk.Style(root)
    for name in ("TNotebook.Tab", "TCheckbutton", "TRadiobutton", "Item"):
        assert "focus" not in str(style.layout(name)).lower(), name


def made_widgets(w):
    for c in w.winfo_children():
        yield c
        yield from made_widgets(c)


def on_screen(pump, *widgets):
    """Wait until each widget is drawn, as before anyone clicks it: macOS drops events sent to a window not yet shown
    (a dialog just opened) or to a list on a notebook tab behind another."""
    assert pump(lambda: all(w.winfo_viewable() for w in widgets), 10)


def to_tab(d, key, pump):
    """Help TheDiscDB's tab for one of its lists brought forward, as a click on it would, and drawn."""
    d.tabs.select(d.lists[key]["page"])
    on_screen(pump, d.lists[key]["tv"])


def test_a_discdb_hit_needs_no_confirming(gui, monkeypatch):
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    cand = {"kind": "movie", "name": "WALL·E", "year": 2008, "imdb_id": "tt0910970", "score": 145}
    rep = {"candidates": [cand], "match": {"name": "WALL·E"}, "personal_hit": None,
           "discdb": {"hit": {"title": "WALL·E", "titles": []}}}
    app.show_match_button(rep)
    root.update()
    assert app.confirmed_lbl.winfo_ismapped() and app.confirmed_lbl.cget("text") == "TheDiscDB"
    assert not app.confirm_btn.winfo_ismapped() and app.match_btn.cget("text") == "Not right?"
    rep["discdb"] = {"hit": None}                                     # an IMDb match still asks
    app.show_match_button(rep)
    root.update()
    assert app.confirm_btn.winfo_ismapped() and not app.confirmed_lbl.winfo_ismapped()


def test_without_makemkv_rip_is_greyed_but_the_menu_works(gui, tmp_path, imdb_dir, monkeypatch):
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True)
    monkeypatch.setattr(dd_app.App, "makemkv_exe", lambda self: None)
    app = dd_app.App(root)
    app.source.set(fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED")))
    app.source_changed()
    app.scan()
    assert pump(lambda: app.rep is not None and not app.busy, 60)
    assert str(app.rip_btn.button.cget("state")) == "disabled"
    assert str(app.rip_btn.arrow.cget("state")) == "normal"          # Titles still opens
    assert "install MakeMKV" in app.rip_note.cget("text")
    monkeypatch.setattr(dd_app.App, "makemkv_exe", lambda self: "/usr/bin/makemkvcon")
    app.show_plan_summary()
    assert str(app.rip_btn.button.cget("state")) == "normal"


def test_fallback_never_picks_a_menu_loop():
    rep = {"format": "Blu-ray", "content_hash": "7" * 32, "plex_names": [], "discdb": {"hit": None}, "candidates": [],
           "label": "X", "titles": [{"id": "00020.mpls", "role": "loop", "duration": 14356, "video": ""},
                                    {"id": "00705.mpls", "role": "extra", "duration": 1132, "video": ""}]}
    plan = dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)
    assert [p["title_id"] for p in plan] == ["00705.mpls"]


def test_discdb_row_names_the_disc_before_its_set():
    rows = dict(dd_app.detail_rows({"discdb": {"hit": {"disc": "Main Movie Blu-ray",
                                                       "release": "Ultimate Collector's Edition 4K"}}}))
    assert rows["TheDiscDB"] == "Main Movie Blu-ray, in the Ultimate Collector's Edition 4K release"


def test_plan_lists_dvd_ordered_episodes_as_they_are():
    plan = [{"role": "episode", "dest": "Firefly (2002)/Season 01/Firefly (2002) - s01e%02d - x.mkv" % n}
            for n in (11, 1, 2)]
    assert "(S01E11, S01E01, S01E02)" in dd_app.describe_plan(plan, False)
    plan = [{"role": "episode", "dest": "S/Season 01/S - s01e%02d - x.mkv" % n} for n in (5, 6, 7)]
    assert "(S01E05–S01E07)" in dd_app.describe_plan(plan, False)


def test_enter_it_myself_with_nothing_identified(gui, monkeypatch):
    """A disc with a placeholder label (LOGICAL_VOLUME_ID): no guess at all, best_guess None."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.rep = {"content_hash": "0" * 32, "candidates": [], "best_guess": None, "kind": "movie",
               "label_parsed": {"raw": "LOGICAL_VOLUME_ID", "query": "", "placeholder": True}}
    app.match_menu()
    m = app.match_popup
    i = next(i for i in range(m.index("end") + 1) if m.type(i) == "command"
             and m.entrycget(i, "label") == "Enter it myself…")
    before = set(root.winfo_children())
    m.invoke(i)                                         # opened the dialog, no AttributeError
    new = [w for w in root.winfo_children() if w not in before]
    assert new
    for w in new:
        w.destroy()


def test_status_story_and_case_notes(gui, tmp_path, imdb_dir, monkeypatch):
    """Each step stays on the status line for a while, the verdict comes last, and the case notes
    window shows the technical side (DEBUG detail included) of the same scan."""
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True)
    monkeypatch.setattr(dd_app.App, "MIN_STATUS_MS", 30)
    old_level = core.logger.level
    core.logger.setLevel(10)                          # as setup_logging leaves it: DEBUG reaches the app
    try:
        disc = fixtures.make_reel_movie_bluray(str(tmp_path / "CHICKEN_RUN"))
        app = dd_app.App(root)
        shown = []
        real = app.set_status
        monkeypatch.setattr(app, "set_status", lambda text, tone="info": (shown.append(text), real(text, tone)))
        app.source.set(disc)
        app.source_changed()
        app.scan()
        assert pump(lambda: app.rep is not None and not app.busy, 60), app.status.cget("text")
        steps = [x for x in shown if x.endswith("\u2026")]
        assert steps[0] == "Arriving at the scene\u2026" and "Dusting for fingerprints\u2026" in steps
        assert app.standing_lbl.cget("text") == "Case closed" and shown[-1] == ""    # the verdict after the story
        app.open_notes()
        text = app.notes_win.text.get("1.0", "end")
        assert "step: fingerprint" in text and "candidate" in text and "---- scan of" in text
        assert not text.startswith("\n")
        app.scan()                                    # a second scan: a blank line before its divider
        assert pump(lambda: not app.busy and app.rep is not None, 60)
        text = app.notes_win.text.get("1.0", "end")
        lines = text.split("\n")
        i = [k for k, x in enumerate(lines) if "---- scan of" in x]
        assert len(i) >= 2 and lines[i[-1] - 1] == ""
        app.notes_win.top.destroy()
        app.scan()                                    # scanned with the notes closed: only that scan
        assert pump(lambda: not app.busy and app.rep is not None, 60)
        app.open_notes()
        text = app.notes_win.text.get("1.0", "end")
        assert text.count("---- scan of") == 1 and text.startswith(text.split("\n")[0]) and "---- scan of" in text.split("\n")[0]
        app.notes_win.top.destroy()
    finally:
        core.logger.setLevel(old_level)


def test_a_films_special_features_disc_rips_its_extras():
    """MY FAIR LADY DISC 2: the film's extras disc. Nothing on it is the film (TheDiscDB names
    the 58-minute making-of an extra), and its extras are what to rip, under TheDiscDB's names."""
    hit = {"title": "My Fair Lady", "year": 1964, "type": "movie", "titles": [
        {"source": "00000.mpls", "item": {"title": "More Loverly Than Ever: The Making of My Fair Lady",
                                          "type": "Extra"}},
        {"source": "00030.mpls", "item": {"title": "Alternate Audrey Hepburn Vocals: Show Me",
                                          "type": "DeletedScene"}},
        {"source": "00028.mpls", "item": {}}]}
    titles = [{"id": "00000.mpls", "role": "feature", "duration": 3478, "video": ""},
              {"id": "00030.mpls", "role": "episode", "duration": 168, "video": "", "episode_index": 1},
              {"id": "00016.mpls", "role": "loop", "duration": 1218, "video": ""}]
    assert core.discdb_extras_disc(titles, hit)
    assert [t["role"] for t in titles] == ["extra", "extra", "loop"]
    assert titles[0]["note"].startswith("TheDiscDB: More Loverly")
    rep = {"content_hash": "B9C6C324" + "0" * 24, "format": "Blu-ray", "kind": "movie", "extras_disc": True,
           "discdb": {"hit": hit}, "candidates": [], "best_guess": "My Fair Lady | Blu-ray", "titles": titles}
    plan = dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)            # extras on by default here
    assert sorted(p["title_id"] for p in plan) == ["00000.mpls", "00030.mpls"]
    assert dd_app.describe_plan(plan, False) == "Will rip 2 special features"
    assert any("Deleted Scenes/Alternate Audrey Hepburn Vocals - Show Me" in p["dest"] for p in plan)
    # a disc with the film on it is left alone
    assert not core.discdb_extras_disc([{"id": "00800.mpls", "role": "feature", "duration": 9000}],
                                       dict(hit, titles=hit["titles"] + [{"source": "00800.mpls",
                                                                           "item": {"type": "MainMovie"}}]))


def test_a_second_copy_of_a_film_gets_an_edition(tmp_path):
    """Disc 2 of a set is the same film in full screen: its file is already there from disc 1, so
    it's named as Plex's other edition of the film, not 'Film (2).mkv'. Extras just get a (2)."""
    folder = tmp_path / "Swiss Family Robinson (1960) {imdb-tt0054357}"
    folder.mkdir()
    film = folder / "Swiss Family Robinson (1960).mkv"
    film.write_bytes(b"")
    rep = {"format": "DVD", "titles": [{"id": "Title 1", "duration": 7572, "role": "feature",
                                        "video_info": {"aspect": "4:3"}}]}
    item = {"title_id": "Title 1", "role": "feature"}
    assert plan.rip_path(str(film), item, rep) == str(folder / "Swiss Family Robinson (1960) {edition-Fullscreen}.mkv")
    rep["titles"][0]["video_info"] = {"aspect": "16:9"}
    assert plan.rip_path(str(film), item, rep).endswith("{edition-Widescreen}.mkv")
    rep["format"], rep["titles"][0]["video_info"] = "Blu-ray", {"height": 2160, "aspect": "16:9"}
    assert plan.rip_path(str(film), item, rep).endswith("{edition-4K}.mkv")
    extra = folder / "Other" / "Making Of.mkv"
    extra.parent.mkdir()
    extra.write_bytes(b"")
    assert plan.rip_path(str(extra), {"title_id": "Title 4", "role": "extra"}, rep).endswith("Making Of (2).mkv")
    new = folder / "Nothing There Yet.mkv"
    assert plan.rip_path(str(new), item, rep) == str(new)          # free names are left alone


def test_collection_strip_columns_line_up(gui, monkeypatch):
    """Each film in a collection's strip is as wide as the others, whatever its name's length and
    whether it has a poster, so a long first name doesn't push the rest along."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    items = [{"title_id": "Title %d" % k, "name": n, "year": y, "imdb_id": None}
             for k, (n, y) in enumerate([("Kung Fu Panda: Secrets of the Scroll", 2016),
                                         ("Kung Fu Panda: Secrets of the Masters", 2011),
                                         ("Kung Fu Panda: Secrets of the Furious Five", 2008)], 53)]
    app.rep = {"content_hash": "0" * 32, "kind": "collection",
               "candidates": [{"kind": "collection", "score": 90, "items": items}]}
    plan = [{"title_id": it["title_id"], "role": "feature", "length": "0:25:00", "dest": "x/y.mkv"} for it in items]
    app.show_rip_films(plan)
    root.update()
    cells = app.strip.winfo_children()
    assert len(cells) == 3 and app.films_box.winfo_manager()
    widths = {c.winfo_width() for c in cells}
    xs = [c.winfo_x() for c in cells]
    assert xs == sorted(xs) and len({xs[1] - xs[0], xs[2] - xs[1]}) == 1     # evenly spaced columns
    assert max(widths) <= dd_app.di.ART_THUMB[0] + 26 + 2                       # about a poster wide
    app.show_rip_films(plan[1:])                         # only the titles being ripped
    root.update()
    assert len(app.strip.winfo_children()) == 2
    app.show_rip_films([])
    assert not app.films_box.winfo_manager()


def test_rip_films_lists_what_is_ripped():
    """A short-film disc: the ticked films, a second copy marked; extras aren't listed (the summary
    counts them). Any other disc: nothing (the picture already says it)."""
    items = [{"title_id": "Title 2", "name": "Wallace & Gromit: A Grand Day Out", "year": 1989, "art": {"image": "a.png"}},
             {"title_id": "Title 6", "name": "Wallace & Gromit: A Close Shave", "year": 1995}]
    rep = {"candidates": [{"kind": "collection", "score": 90, "items": items,
                           "versions": [{"title_id": "Title 7", "same_as": "Title 6"}]}]}
    plan = [{"title_id": "Title 2", "dest": "a/A.mkv", "length": "0:24:29"},
            {"title_id": "Title 7", "dest": "b/B.mkv", "length": "0:31:02"},
            {"title_id": "Title 16", "dest": "a/Other/Cracking Contraptions.mkv", "length": "0:23:48"}]
    got = dd_app.rip_films(rep, plan)
    assert [(e["name"], e["image"]) for e in got] == [
        ("A Grand Day Out (1989)", "a.png"), ("A Close Shave (1995) \u00b7 copy", None)]
    assert dd_app.rip_films({"extras_disc": True, "candidates": []}, plan) == []
    assert dd_app.rip_films({"kind": "movie", "candidates": [{"kind": "movie", "score": 90}]}, plan) == []


def test_a_bonus_disc_has_no_include_extras_option(gui, monkeypatch):
    """A bonus disc's extras are what it rips, so the Rip menu doesn't offer to include them."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    labels = lambda: [e["label"] for e in app.rip_btn.menu.entries]
    app._build_rip_menu()
    assert "Include extras" in labels()
    app.rep = {"content_hash": "0" * 32, "extras_disc": True}
    app._build_rip_menu()
    assert "Include extras" not in labels() and "Choose titles…" in labels()


def test_a_box_sets_bonus_disc_is_titled_by_its_set():
    """A box set's bonus disc: the set is the title and the disc's name sits under it; a film's
    disc keeps the film as its title. Either way the ID card says which set and which disc."""
    bs = {"title": "Indiana Jones 4-Movie Collection", "year": 2021, "disc": "Indiana Jones Bonus Disc",
          "number": 5, "count": 5}
    rep = {"content_hash": "D466AB14" + "0" * 24, "kind": "movie", "extras_disc": True, "boxset": bs,
           "match": {"name": "Indiana Jones and the Raiders of the Lost Ark", "year": 1981, "kind": "movie",
                     "imdb_id": "tt0082971"},
           "discdb": {"hit": {"disc": "Indiana Jones Bonus Disc", "release": "2021 UHD"}}}
    assert dd_app.display_title(rep) == "Indiana Jones 4-Movie Collection (2021)"
    assert ("Box set", "Indiana Jones 4-Movie Collection (2021) \u00b7 disc 5 of 5") in dd_app.detail_rows(rep)
    film = dict(rep, extras_disc=False, boxset=dict(bs, disc="Indiana Jones and the Raiders of the Lost Ark", number=1))
    assert dd_app.display_title(film) == "Indiana Jones and the Raiders of the Lost Ark (1981)"
    assert ("Box set", "Indiana Jones 4-Movie Collection (2021) \u00b7 disc 1 of 5") in dd_app.detail_rows(film)
    art = {"source": "TheDiscDB", "what": "box set cover", "ref": "TheDiscDB \u00b7 Indiana Jones 4-Movie Collection"}
    assert dd_app.picture_source(rep, art) == "VERIFIED TheDiscDB ASSET Indiana Jones 4-Movie Collection"
    # the line under the picture: where it's from, and the film's id there
    assert dd_app.picture_source(rep, {"source": "TMDB", "ref": "TMDb ID #11943"}) == "VERIFIED TMDb ASSET #11943"
    assert dd_app.picture_source(rep, {"source": "TheDiscDB", "what": "poster"}) == "VERIFIED TheDiscDB ASSET"
    assert dd_app.picture_source(rep, {"source": "disc"}) == "VERIFIED Disc Art ASSET"


def test_choosing_no_titles_rips_nothing():
    """Every title unticked in Titles: the plan is empty (not the longest title as a
    fallback), and the summary says so."""
    rep = {"content_hash": "0" * 32, "format": "DVD", "kind": "movie", "candidates": [], "best_guess": "Film",
           "titles": [{"id": "Title 1", "role": "feature", "duration": 5400, "video": ""},
                      {"id": "Title 2", "role": "extra", "duration": 600, "video": ""}]}
    mk = dd_app.preview_titles(rep)
    assert dd_app.plan_rip(rep, mk, False, set()) == []
    assert dd_app.describe_plan([], True) == "No titles chosen to rip"
    assert len(dd_app.plan_rip(rep, mk, False)) == 1                 # the default still picks the film


def _png(path, w=40, h=60):
    import struct
    import zlib
    raw = b"".join(b"\x00" + b"".join(bytes((x * 6 % 256, y * 4 % 256, 90)) for x in range(w)) for y in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


def test_ask_an_ai_about_the_discs_picture(gui, tmp_path, monkeypatch):
    """No key needed: the disc's pictures, a question to copy, and the AI's answer looked up."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    pics = [{"image": _png(str(tmp_path / "a.png")), "full": _png(str(tmp_path / "a_full.png"), 80, 120)},
            {"image": _png(str(tmp_path / "b.png")), "full": _png(str(tmp_path / "b_full.png"), 80, 120)}]
    app.rep = {"content_hash": "0" * 32, "candidates": [], "best_guess": None, "kind": "movie", "format": "DVD",
               "label": "DVD_VIDEO", "mastered": "2001-05", "facts": {"feature_minutes": 93},
               "label_parsed": {"raw": "DVD_VIDEO", "query": "", "placeholder": True}, "disc_images": pics}
    app.match_menu()
    m = app.match_popup
    labels = [m.entrycget(i, "label") for i in range(m.index("end") + 1) if m.type(i) == "command"]
    assert "Ask an AI about the disc's picture…" in labels
    d = dd_app.AskAIDialog(root, app)
    assert "93 minutes" in d.question and "DVD_VIDEO" not in d.question     # a placeholder label is no clue
    assert d.count.cget("text") == "1 of 2"
    d.show(1)
    assert d.count.cget("text") == "2 of 2" and d.current() is pics[1]
    d.copy_question()
    assert root.clipboard_get() == d.question
    opened = []
    monkeypatch.setattr(dd_app.webbrowser, "open", lambda u: opened.append(u))
    d.open_site("ChatGPT", dd_app.AI_SITES[0][1])
    assert opened[-1].startswith("https://chatgpt.com/?q=This%20picture")       # the question, filled in
    # with a Gemini key in Settings, it can be asked from here
    app.settings["gemini_key"] = "k"
    monkeypatch.setattr(core, "gemini_ask", lambda key, q, image=None, **kw:
                        ('{"title": "The Swan Princess", "year": 1994, "kind": "film"}', "m"))
    d2 = dd_app.AskAIDialog(root, app)
    d2.ask_gemini()
    assert pump(lambda: d2.answer.get() == "The Swan Princess (1994)", 5)
    d2.top.destroy()
    seen = {}
    monkeypatch.setattr(dd_app.MatchDialog, "__init__", lambda self, *a, **k: seen.update(k))
    d.answer.set("**The Swan Princess (1994)**")
    d.look_up()
    assert seen["title"] == "The Swan Princess" and seen["year"] == 1994


def test_the_bundled_fonts_and_disc_facts(gui):
    """The app's own typefaces load for the app (where the system lets a program add fonts),
    and the toolbar says what the disc is from its size."""
    from disc_detective import theme
    if os.name == "nt" or theme.ctypes_fontconfig_available():
        assert theme.SERIF == "Detective Serif" and theme.MONO == "Courier Prime" and theme.SANS == "Inter"
    assert core.medium_text({"format": "DVD", "content_bytes": 7_300_000_000}) == ("DVD", "Dual Layer", "7.30 GB")
    assert core.medium_text({"format": "Blu-ray", "content_bytes": 46_200_000_000,
                             "titles": [{"video_info": {"height": 2160}}]})[:2] == ("4K UHD Blu-ray", "Dual Layer")
    assert dd_app.split_title("Psych (2006)  ·  Season 1") == ("Psych", "(2006)  ·  Season 1")
    assert dd_app.audio_summary({"titles": [{"id": "Title 1", "audio": [
        {"lang": "en", "codec": "AC3", "channels": 6}, {"lang": "en", "codec": "AC3", "channels": 2, "kind": "commentary"}]}]},
        [{"title_id": "Title 1"}]) == "English (AC3 5.1)  •  English commentary (AC3 2.0)"


def test_themed_menu_shows_and_picks(gui, monkeypatch):
    """The app's own drop-down: shown in its colours, a click on an entry runs it and closes it."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.ThemedMenu, "headless", False)
    picked, var = [], tk.StringVar(value="b")
    m = dd_app.ThemedMenu(root)
    m.add_command(label="Header:", state="disabled")
    m.add_radiobutton(label="A", value="a", variable=var)
    m.add_radiobutton(label="B", value="b", variable=var)
    m.add_separator()
    m.add_command(label="Do it", command=lambda: picked.append(1))
    assert m.index("end") == 4 and m.type(3) == "separator" and m.entrycget(4, "label") == "Do it"
    m.tk_popup(10, 10)
    root.update()
    assert m.top is not None and m.top.winfo_ismapped()
    m.invoke(0)                                       # a header does nothing
    assert m.top is not None and not picked
    m.invoke(1)
    assert var.get() == "a" and m.top is None         # chosen, and closed
    m.tk_popup(10, 10)
    m.invoke(4)
    assert picked == [1] and m.top is None
    m.delete(0, "end")
    assert m.index("end") is None


def test_help_thediscdb_lists_your_discs(gui, tmp_path, monkeypatch):
    """Settings > Help TheDiscDB: the library's discs TheDiscDB is missing, in a list to pick from."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    db = str(tmp_path / "lib.sqlite")
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, status, best_guess, truth, first_seen, last_seen) "
                    "VALUES (?, 'DVD', 'ARSENIC', 'probable: x', 'Arsenic and Old Lace (1944)', "
                    "'Arsenic and Old Lace (1944) {imdb-tt0036613}', '2026', '2026')", ("9B9067B7" + "0" * 24,))
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, 'Title 1', 'feature', 7080)",
                    ("9B9067B7" + "0" * 24,))
    core.set_label(con, "9B9067B7" + "0" * 24, "Title 1", "MainMovie", "Arsenic and Old Lace")
    con.close()
    (tmp_path / "lab.txt").write_text('TINFO:0,9,0,"1:58:00"\nTINFO:0,24,0,"1"\nTINFO:0,27,0,"t00.mkv"\n')
    monkeypatch.setattr(dd_app.di, "makemkv_log_store", lambda h: str(tmp_path / "lab.txt"))
    orig = app.scan_args

    def args():
        a = orig()
        a.db, a.discdb_dir, a.no_discdb_online = db, str(tmp_path / "none"), True
        return a
    monkeypatch.setattr(app, "scan_args", args)
    d = dd_app.HelpDiscDBDialog(root, app)
    assert pump(lambda: "Up to date" in d.status.cget("text"), 20)
    tv = d.lists["submit"]["tv"]
    assert [tv.item(i)["values"][0] for i in tv.get_children()] == ["Arsenic and Old Lace (1944)"]
    assert d.tabs.tab(0, "text") == "READY TO SUBMIT (1)"
    tv.selection_set(tv.get_children()[0])
    root.update()
    assert str(d.packet_btn.cget("state")) == "normal" and "Confirmed by you" in d.lists["submit"]["note"].cget("text")
    # no TMDB column, no TMDB or edition buttons, no link out: those are in the guide, on their form's pages
    assert not any(hasattr(d, b) for b in ("tmdb_btn", "edition_btn", "copy_s"))
    assert not any(w.winfo_class() == "TLabel" and "contribute" in str(w.cget("text")) for w in made_widgets(d.top))
    # its TMDB id, which TheDiscDB's form can find the film by: not known and no TMDB key, nothing of TMDB's, only
    # what to search their form for (it finds the film itself)
    asked, opened = [], []
    monkeypatch.setattr(dd_app.di, "find_tmdb", lambda imdb, key=None: (asked.append(imdb), ("movie", 212))[1])
    monkeypatch.setattr(dd_app.webbrowser, "open", opened.append)
    # (the edition the disc names itself, read from it as it's verified: the release's name in the guide)
    monkeypatch.setattr(dd_app.di, "release_edition", lambda root, label=None, cover=True: {
        "name": "Special Edition", "from": "its own name", "text": "Arsenic (Special Edition)"})
    d.packet_work(d.current("submit"), "E:\\")
    assert pump(lambda: getattr(d, "guide", None) is not None, 10)
    g = d.guide
    g.show(2)
    assert "YYYY Special Edition" in [w.cget("text") for w in made_widgets(g.page) if w.winfo_class() == "TLabel"]
    monkeypatch.setattr(dd_app.di, "release_edition", lambda root, label=None, cover=True: None)
    g.top.destroy()
    d.guide = None
    d.packet_work(d.current("submit"), "E:\\")
    assert pump(lambda: getattr(d, "guide", None) is not None, 10)
    g = d.guide
    g.show(1)
    assert g.head.cget("text") == "Identify the release"
    labels = [w.cget("text") for w in made_widgets(g.page) if w.winfo_class() == "TLabel"]
    assert "Search for" in labels and "TMDB ID" not in labels and not g.find_tmdb
    g.top.destroy()
    # with a TMDB key: found from its IMDb id in the guide, kept, shown and copied; one nobody knows, TMDB's search
    monkeypatch.setenv("TMDB_API_KEY", "k")
    d.guide = None
    d.packet_work(d.current("submit"), "E:\\")
    assert pump(lambda: getattr(d, "guide", None) is not None, 10)
    g = d.guide
    g.show(1)
    on_screen(pump, g.tmdb_link)
    g.tmdb_link.event_generate("<Button-1>")
    assert pump(lambda: "Copied: 212" in g.status.cget("text"), 10)
    assert asked == ["tt0036613"] and root.clipboard_get() == "212"
    assert "212" in [w.cget("text") for w in made_widgets(g.page) if w.winfo_class() == "TLabel"]
    con = core.library_open(db)
    assert con.execute("SELECT tmdb FROM discs").fetchone()[0] == "movie/212"
    con.close()
    g.pk["tmdb"] = None
    g.steps = core.submission_steps(g.pk, None)
    g.show(1)
    monkeypatch.setattr(dd_app.di, "find_tmdb", lambda imdb, key=None: None)
    on_screen(pump, g.tmdb_link)
    g.tmdb_link.event_generate("<Button-1>")
    assert pump(lambda: "doesn't know" in g.status.cget("text"), 10)
    assert opened and opened[-1].startswith("https://www.themoviedb.org/search?query=Arsenic")
    # the edition's details their form asks for (ASIN, UPC, date): its Amazon listing found before you start, and
    # what it says typed in there
    g.show(0)
    amazon = next(w for w in made_widgets(g.page) if w.winfo_class() == "TLabel"
                  and w.cget("text") == "Find the edition on Amazon")
    on_screen(pump, amazon)
    amazon.event_generate("<Button-1>")
    assert opened[-1].startswith("https://www.amazon.com/s?k=Arsenic+and+Old+Lace") and "(1944)" not in opened[-1]
    copies = lambda: [getattr(w, "copies", None) for w in made_widgets(g.page) if hasattr(w, "copies")]
    g.show(2)
    assert copies() == ["YYYY DVD"]                     # (nothing typed in yet: only the title, its year unknown)
    g.show(0)
    g.boxes["upc"][0].set("4339632266")                 # (too short: said so)
    root.update()
    assert g.boxes["upc"][1].cget("text") == "12 or 13 digits"
    g.boxes["asin"][0].set("https://www.amazon.com/dp/B000I0RNDS?th=1")
    g.boxes["upc"][0].set("0 25192 08712 4")
    g.boxes["date"][0].set("2006-08-29")
    root.update()
    assert g.boxes["date"][1].cget("text") == "✓ August 29, 2006"
    g.show(2)
    # a copy icon beside each value their form has typed in, in its terms; none beside the slug (their form makes
    # it from the title) or a drop-down's
    assert copies() == ["B000I0RNDS", "025192087124", "August 29, 2006", "2006 DVD"]
    g.show(0)                                           # (kept, going back)
    assert g.boxes["asin"][0].get() == "https://www.amazon.com/dp/B000I0RNDS?th=1"
    g.top.destroy()                                     # (and Submit again: still there, while this window's open)
    d.guide = None
    d.packet_work(d.current("submit"), "E:\\")
    assert pump(lambda: getattr(d, "guide", None) is not None, 10)
    g = d.guide
    assert g.boxes["date"][0].get() == "2006-08-29"
    # on a screen scaled up (150%, 200%...), its notes wrap at the width meant, scaled once, not twice
    g.top.destroy()
    monkeypatch.setattr(dd_app.th, "SCALE", 2.0)
    dd_app.th._install_scaling()
    g = d.guide = dd_app.SubmitGuide(root, d.guide.pk)
    for page in (0, 2, 3):
        g.show(page)
        root.update()
        wraps = {int(str(w.cget("wraplength")) or 0) for w in made_widgets(g.page) if w.winfo_class() == "TLabel"}
        assert max(wraps) <= 2 * dd_app.SubmitGuide.WRAP
        assert g.top.winfo_reqwidth() < 2 * (dd_app.SubmitGuide.WRAP + 200)
    g.top.destroy()
    monkeypatch.setattr(dd_app.th, "SCALE", 1.0)
    g = d.guide = dd_app.SubmitGuide(root, g.pk)
    g.show(3)
    assert copies() == ["E:\\", "DVD", "dvd"]
    g.top.destroy()
    # the disc's name takes the room the others leave it, they as wide as their contents, the last at the right edge;
    # no sideways scroll, and no volume label
    root.update()
    cols = tv["columns"]
    assert cols == ("title", "format", "labelled") and not str(tv.cget("xscrollcommand"))
    assert abs(sum(tv.column(c, "width") for c in cols) - tv.winfo_width()) <= 4
    assert tv.column("format", "width") < tv.column("title", "width")
    assert tv.set(tv.get_children()[0], "title") == "Arsenic and Old Lace (1944)"
    # a name too long for it: cut short, the whole of it under the pointer
    iid = tv.get_children()[0]
    d.lists["submit"]["full"][iid] = ("A Very Long Title " * 12,) + tuple(d.lists["submit"]["full"][iid][1:])
    dd_app.fit_first(tv, d.lists["submit"]["full"])
    assert tv.set(iid, "title").endswith("…") and d.cell_tip("submit", iid, "title") == "A Very Long Title " * 12
    assert d.cell_tip("submit", iid, "format") == ""
    d.top.destroy()


def test_needs_more_info_until_a_disc_is_read_and_labelled(gui, tmp_path, monkeypatch):
    """A confirmed disc TheDiscDB lacks waits under Needs more info, saying what to do, until the lab has read every
    title and you've labelled some; then it's Ready to submit, and its packet is built from that reading (no MakeMKV
    run, the disc needn't be in the drive)."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    db = str(tmp_path / "lib.sqlite")
    h = "9B9067B7" + "0" * 24
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, status, best_guess, truth, first_seen, last_seen) "
                    "VALUES (?, 'DVD', 'ARSENIC', 'x', 'Arsenic and Old Lace (1944)', 'Arsenic and Old Lace (1944)', "
                    "'2026', '2026')", (h,))
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, 'Title 1', 'feature', 7080)", (h,))
    con.close()
    orig = app.scan_args

    def args():
        a = orig()
        a.db, a.discdb_dir, a.no_discdb_online = db, str(tmp_path / "none"), True
        return a
    monkeypatch.setattr(app, "scan_args", args)
    logs = tmp_path / "makemkv_logs"
    monkeypatch.setattr(dd_app.di, "makemkv_log_store", lambda h: str(logs / ("%s-all.txt" % h)))
    monkeypatch.setattr(dd_app.di, "makemkv_old_log_store", lambda h: str(logs / ("%s.txt" % h)))
    monkeypatch.setattr(dd_app.os, "startfile", lambda p: None, raising=False)
    monkeypatch.setattr(dd_app.subprocess, "Popen", lambda *a, **k: None)
    runs = []
    monkeypatch.setattr(dd_app.subprocess, "run", lambda cmd, **kw: runs.append(cmd))
    d = dd_app.HelpDiscDBDialog(root, app)
    assert pump(lambda: "Up to date" in d.status.cget("text"), 20)
    assert [d.tabs.tab(i, "text") for i in range(3)] == [
        "READY TO SUBMIT (0)", "NEEDS MORE INFO (1)", "READY TO UPDATE (0)"]
    tv = d.lists["needs"]["tv"]
    assert tv.item(tv.get_children()[0])["values"][2] == "Lab report, film labelled"
    to_tab(d, "needs", pump)
    tv.selection_set(tv.get_children()[0])
    root.update()
    note = d.lists["needs"]["note"].cget("text")
    assert note.startswith("To do: Put the disc in the drive and scan it with MakeMKV linked")
    assert note.endswith("; then label the film in Edit titles.")
    assert not hasattr(d, "label_n")                 # (a title can't be checked without the disc: Edit titles)
    # read by the lab and labelled: ready, and its packet from that reading
    logs.mkdir()
    (logs / ("%s-all.txt" % h)).write_text('CINFO:2,0,"ARSENIC"\nTINFO:0,9,0,"1:58:00"\nTINFO:0,24,0,"1"\n'
                                          'TINFO:0,27,0,"t00.mkv"\n')
    con = core.library_open(db)
    core.set_label(con, h, "Title 1", "MainMovie", "Arsenic and Old Lace")
    con.close()
    d.load(online=False)
    assert pump(lambda: d.tabs.tab(0, "text") == "READY TO SUBMIT (1)", 20)
    tv = d.lists["submit"]["tv"]
    to_tab(d, "submit", pump)
    tv.selection_set(tv.get_children()[0])
    root.update()
    assert "1 title labelled, lab report on file" in d.lists["submit"]["note"].cget("text")
    assert "have it in the drive" in d.lists["submit"]["note"].cget("text")
    # TheDiscDB's form scans the disc as it's added: no disc in a drive, and no backup of it, no packet
    in_drive = {"E:\\": None}
    monkeypatch.setattr(dd_app.di, "release_edition", lambda root, label=None, cover=True: None)   # (not E:'s own)
    monkeypatch.setattr(dd_drives, "optical_drives", lambda: list(in_drive))
    monkeypatch.setattr(dd_app.di, "same_disc", lambda root, hh: in_drive.get(root) == hh or root == "C:/backup")
    asked = []
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)
    d.build_packet()
    assert pump(lambda: "Put the disc in the drive" in d.status.cget("text"), 10) and asked
    # a backup folder of the whole disc will do; another disc's folder won't
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(dd_app.filedialog, "askdirectory", lambda **k: "C:/elsewhere")
    d.build_packet()
    assert pump(lambda: "isn't this disc" in d.status.cget("text"), 10)
    monkeypatch.setattr(dd_app.filedialog, "askdirectory", lambda **k: "C:/backup")
    d.build_packet()
    assert pump(lambda: "Log ready" in d.status.cget("text"), 10)
    assert d.guide.pk["root"] == os.path.normpath("C:/backup")
    d.guide.top.destroy()
    # the disc in the drive: no questions
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)
    in_drive["E:\\"] = h
    asked.clear()
    d.status.config(text="")
    d.build_packet()
    assert pump(lambda: "Log ready" in d.status.cget("text"), 10)
    assert not runs and not asked
    # the packet: the log their form takes, nothing else; their form walked through a page at a time
    g = d.guide
    assert os.listdir(os.path.dirname(g.pk["log_path"])) == ["disc01.txt"]
    texts = lambda: [w.cget("text") for w in made_widgets(g.page) if w.winfo_class() == "TLabel"]
    assert g.head.cget("text") == "Before you start" and str(g.back_btn.cget("state")) == "disabled"
    heads = [g.head.cget("text")]
    while g.next_btn.cget("text") == "Next":
        g.next_btn.invoke()
        root.update()
        heads.append(g.head.cget("text"))
        if heads[-1] == "Add the disc":
            assert "E:\\" in texts()
        if heads[-1] == "Identify the titles":
            assert "Arsenic and Old Lace" in texts() and "MainMovie" in texts()
            name = next(w for w in made_widgets(g.page) if getattr(w, "copies", None) == "Arsenic and Old Lace")
            on_screen(pump, name)
            name.event_generate("<Button-1>")
            assert root.clipboard_get() == "Arsenic and Old Lace" and "Copied" in g.status.cget("text")
    assert heads == ["Before you start", "Identify the release", "Release details", "Add the disc", "Disc log",
                     "Identify the titles", "Review and submit"]
    assert g.count.cget("text") == "Step 6 of 6"
    g.back_btn.invoke()
    assert g.head.cget("text") == "Identify the titles"
    g.show(len(g.steps) - 1)
    g.next_btn.invoke()                                # Done
    assert not g.top.winfo_exists()
    d.top.destroy()


def test_could_be_labelled_lists_your_edits_title_by_title(gui, tmp_path, monkeypatch):
    """A disc TheDiscDB has, with labels of yours it lacks: Ready to update, its Suggest edits listing each title by
    its name there, with its page (opened) and its name (copied). One with only titles the scan found TheDiscDB
    leaves blank: under Needs more info, to label first."""
    import json
    import sqlite3
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    db = str(tmp_path / "lib.sqlite")
    yours, found = "H" * 32, "J" * 32
    con = core.library_open(db)
    with con:
        for h, name in ((yours, "Harry Potter and the Half-Blood Prince (2009)"), (found, "Holes (2003)")):
            con.execute("INSERT INTO discs (hash, format, label, status, truth, first_seen, last_seen) VALUES "
                        "(?, 'Blu-ray', 'X', 'identified (TheDiscDB)', ?, '2026', '2026')", (h, name))
            con.execute("INSERT INTO titles (hash, title_id, role, duration, clips) VALUES (?, '00200.mpls', 'extra', 207, '00001')", (h,))
    core.set_label(con, yours, "00200.mpls", "Featurette", "Close-Up with the Cast")
    con.close()
    index_dir = tmp_path / "discdb"
    index_dir.mkdir()
    index = sqlite3.connect(str(index_dir / "discdb_index.sqlite"))
    index.executescript(core.DISCDB_INDEX_SCHEMA)
    for h, title, slug in ((yours, "Harry Potter and the Half-Blood Prince", "2009-special-edition"), (found, "Holes", "dvd")):
        index.execute("INSERT INTO discs (hash, kind, title, year, release, slug, disc, titles) VALUES "
                      "(?, 'Movie', ?, 2009, 'Special Edition', ?, 'Movie', ?)",
                      (h, title, slug, json.dumps([{"source": "00001.m2ts", "duration": "0:03:27", "item": {}}])))
    index.commit()
    index.close()
    monkeypatch.setattr(dd_app.di, "discdb_index_open", lambda d, allow_download=False: (
        lambda c: (setattr(c, "row_factory", sqlite3.Row), c)[1])(sqlite3.connect(str(index_dir / "discdb_index.sqlite"))))
    orig = app.scan_args

    def args():
        a = orig()
        a.db, a.discdb_dir, a.no_discdb_online = db, str(index_dir), True
        return a
    monkeypatch.setattr(app, "scan_args", args)
    opened = []
    monkeypatch.setattr(dd_app.webbrowser, "open", opened.append)
    d = dd_app.HelpDiscDBDialog(root, app)
    assert pump(lambda: "Up to date" in d.status.cget("text"), 20)
    assert d.tabs.tab(2, "text") == "READY TO UPDATE (1)" and d.tabs.tab(1, "text") == "NEEDS MORE INFO (1)"
    tv = d.lists["needs"]["tv"]
    assert tv.get_children() == (found,) and tv.item(found)["values"][2] == "1 title labelled"
    to_tab(d, "needs", pump)
    tv.selection_set(found)
    root.update()
    assert "label the titles TheDiscDB leaves blank in Edit titles" in d.lists["needs"]["note"].cget("text")
    tv = d.lists["improve"]["tv"]
    assert tv.get_children() == (yours,) and tv.item(yours)["values"][2] == "1 new"
    to_tab(d, "improve", pump)
    tv.selection_set(yours)
    root.update()
    d.edits_btn.invoke()
    e = d.edits_dialog
    root.update()
    assert e.tv.item("0")["values"][:4] == ["00001.m2ts", "0:03:27", "Featurette", "Close-Up with the Cast"]
    e.open()                                                    # (its form: a link, thediscdb.com's)
    assert opened == ["https://thediscdb.com/movie/harry-potter-and-the-half-blood-prince-2009/releases/"
                      "2009-special-edition/discs/movie/00001/m2ts/edit"]
    assert e.form_link.winfo_manager() == "pack"
    e.copy_btn.invoke()
    assert root.clipboard_get() == "Close-Up with the Cast"
    # marked submitted: kept with the date, not counted as to do; TheDiscDB's data with it later: gone, and its record
    assert e.mark_btn.cget("text") == "Mark submitted"
    e.mark_btn.invoke()
    assert e.mark_btn.cget("text") == "Not submitted" and e.tv.item("0")["values"][5].startswith("submitted ")
    assert pump(lambda: d.lists["improve"]["tv"].exists(yours) and
                d.lists["improve"]["tv"].item(yours)["values"][2] == "1 submitted", 10)
    con = core.library_open(db)
    assert [tuple(x) for x in con.execute("SELECT type, title FROM suggested")] == [("Featurette", "Close-Up with the Cast")]
    con.close()
    e.top.destroy()
    index = sqlite3.connect(str(index_dir / "discdb_index.sqlite"))
    index.execute("UPDATE discs SET titles=? WHERE hash=?", (json.dumps([{"source": "00001.m2ts", "duration": "0:03:27",
                  "item": {"type": "Featurette", "title": "Close-Up with the Cast"}}]), yours))
    index.commit()
    index.close()
    d.load(online=False)
    assert pump(lambda: d.tabs.tab(2, "text") == "READY TO UPDATE (0)", 10)
    con = core.library_open(db)
    assert con.execute("SELECT COUNT(*) FROM suggested").fetchone()[0] == 0
    con.close()
    d.top.destroy()


def test_label_titles_saves_your_labels(gui, tmp_path, monkeypatch):
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.extras.set(True)                     # (extras in the lists, as they are when ripped)
    db = str(tmp_path / "lib.sqlite")
    h = "L" * 32
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, first_seen, last_seen) VALUES (?, 'DVD', 'X', '2026', '2026')", (h,))
        con.execute("INSERT INTO titles (hash, title_id, role, duration, tracks) VALUES (?, 'Title 4', 'extra', 420, ?)",
                    (h, '{"video":{"aspect":"16:9"},"audio":[{"lang":"en","codec":"AC3","channels":6}],"subs":[]}'))
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, 'Title 9', 'junk', 5)", (h,))
    con.close()
    orig = app.scan_args

    def args():
        a = orig()
        a.db, a.discdb_dir = db, str(tmp_path / "none")
        return a
    monkeypatch.setattr(app, "scan_args", args)
    saved = []
    d = dd_app.TitlesDialog(root, app, h, "A Disc", on_save=lambda: saved.append(1))
    assert list(d.vars) == ["Title 4"]                          # logos and menus aren't listed
    assert d.state["Title 4"]["type"] == "Extra" and not d.changed("Title 4")     # our guess: not saved as it is
    assert not d.found()                                        # nothing found by the menus to confirm
    assert not d.episode_boxes["Title 4"][0].winfo_manager()    # no season and number for an extra
    # the wheel over a dropdown scrolls the list: it doesn't change the type (nor make it yours)
    kind = [w for w in d.area.inner.winfo_children() if w.winfo_class() == "TCombobox"][0]
    for delta in (-120, 120, -120):
        kind.event_generate("<MouseWheel>", delta=delta)
    root.update()
    assert d.state["Title 4"]["type"] == "Extra" and not d.changed("Title 4")
    d.vars["Title 4"]["type"].set("Featurette")
    d.vars["Title 4"]["title"].set("Making Of")
    assert d.changed("Title 4")                                 # changed: it'll be saved
    d.save()
    assert saved and core.get_labels(core.library_open(db), h)["Title 4"]["title"] == "Making Of"
    # a saved title cleared: its type and name emptied
    d = dd_app.TitlesDialog(root, app, h, "A Disc")
    assert d.state["Title 4"]["type"] == "Featurette"
    d.vars["Title 4"]["type"].set("")
    d.vars["Title 4"]["title"].set("")
    d.save()
    assert core.get_labels(core.library_open(db), h) == {}
    assert dd_app.tracks_text('{"video":{"aspect":"16:9"},"audio":[{"lang":"en","codec":"AC3","channels":6}],'
                              '"subs":[{"lang":"en"}]}') == "16:9  ·  English AC3 5.1  ·  1 subtitle"


def test_help_thediscdbs_titles_are_edit_titles_makemkvs_only(gui, tmp_path, monkeypatch):
    """Help TheDiscDB's Label titles: the titles as Edit titles has them (yours applied: Muppets from Space's
    outtake, 23 s, the scan's "junk", an extra you named), those MakeMKV's saved reading has only (not one it
    hasn't, nor a short clip nobody named), to look over: nothing to change but by a row's pencil; no
    Detect titles, nothing to watch."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    db = str(tmp_path / "lib.sqlite")
    h = "M" * 32
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, first_seen, last_seen) VALUES (?, 'Blu-ray', 'X', '2026', '2026')", (h,))
        for tid, role, secs in (("00004.mpls", "feature", 5292), ("00745.mpls", "junk", 23), ("00749.mpls", "junk", 8),
                                ("00300.mpls", "junk", 5)):
            con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?,?,?,?)", (h, tid, role, secs))
    con.close()
    core.set_label(core.library_open(db), h, "00745.mpls", "Extra", "Cardshark Serenade")
    orig = app.scan_args

    def args():
        a = orig()
        a.db, a.discdb_dir = db, str(tmp_path / "none")
        return a
    monkeypatch.setattr(app, "scan_args", args)
    d = dd_app.TitlesDialog(root, app, h, "Muppets")
    assert list(d.vars) == ["00004.mpls"]                       # (no reading saved: as before, the longer ones)
    d.close()
    log = ['CINFO:2,0,"Muppets"']
    for i, (tid, t) in enumerate((("00004.mpls", "1:28:12"), ("00745.mpls", "0:00:23"), ("00749.mpls", "0:00:08"))):
        log += ['TINFO:%d,9,0,"%s"' % (i, t), 'TINFO:%d,16,0,"%s"' % (i, tid), 'TINFO:%d,27,0,"t%02d.mkv"' % (i, i)]
    os.makedirs(os.path.dirname(core.makemkv_log_store(h)), exist_ok=True)
    with open(core.makemkv_log_store(h), "w", encoding="utf-8") as fh:
        fh.write("\n".join(log))
    con = core.library_open(db)
    with con:          # (a feature MakeMKV doesn't list: not the packet's, so not here)
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, '00800.mpls', 'extra', 900)", (h,))
    con.close()
    core.set_label(core.library_open(db), h, "00004.mpls", "MainMovie", "Muppets from Space")
    with open(core.makemkv_log_store(h), "a", encoding="utf-8") as fh:     # (a play-all MakeMKV lists: never here)
        fh.write('\nTINFO:3,9,0,"0:06:06"\nTINFO:3,16,0,"00664.mpls"\nTINFO:3,27,0,"t03.mkv"\n')
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, '00664.mpls', 'play-all', 366)", (h,))
    con.close()
    d = dd_app.TitlesDialog(root, app, h, "Muppets", review=True)
    # in view, what the packet labels; under Show more, what it leaves blank (not the play-all)
    assert sorted(t["id"] for t in d.rows) == ["00004.mpls", "00745.mpls", "00749.mpls"]
    assert d.sent == {"00004.mpls", "00745.mpls"} and sorted(d.shown) == ["00004.mpls", "00745.mpls"]
    assert d.detect_btn is None and d.top.title() == "Titles for TheDiscDB"
    assert d.more.cget("text") == "Show 1 more: titles that go in blank"
    d.show_all.set(True)
    d.refill()
    assert not d.vars                                           # (nothing to change as it is)
    texts = [w.cget("text") for w in d.area.inner.winfo_children() if w.winfo_class() == "TLabel"]
    assert "Cardshark Serenade" in texts and "MainMovie" in texts and d.shown[-1] == "00749.mpls"
    pencils = [w for w in d.area.inner.winfo_children()
               if w.grid_info().get("column") == d.cols[""] and w.grid_info().get("row") > 0]
    assert len(pencils) == 2                                    # (one that goes in blank: labelled with the disc in)
    d.unlock("00745.mpls")                                      # (its pencil: its type and name to put right)
    assert list(d.vars) == ["00745.mpls"] and d.vars["00745.mpls"]["title"].get() == "Cardshark Serenade"
    d.vars["00745.mpls"]["title"].set("Card Shark Serenade")
    d.save()
    assert core.get_labels(core.library_open(db), h)["00745.mpls"]["title"] == "Card Shark Serenade"


def test_an_episodes_name_comes_from_its_season_and_number(gui, tmp_path, monkeypatch):
    """Titles: give an episode its season and number and the name is filled in (from
    TVmaze or IMDb); a name you type yourself stays."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    db = str(tmp_path / "lib.sqlite")
    h = "P" * 32
    con = core.library_open(db)
    with con:
        con.execute("INSERT INTO discs (hash, format, label, kind, imdb_id, truth, first_seen, last_seen) VALUES "
                    "(?, 'DVD', 'PSYCH', 'tv', 'tt0491738', 'Psych (2006) S1 D2', '2026', '2026')", (h,))
        for n in (1, 2):
            con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?, ?, 'episode', 2600)",
                        (h, "Title %d" % n))
    con.close()
    orig = app.scan_args

    def args():
        a = orig()
        a.db, a.discdb_dir = db, str(tmp_path / "none")
        return a
    monkeypatch.setattr(app, "scan_args", args)
    asked = []
    monkeypatch.setattr(core, "episode_name", lambda series, s, e, order="aired", **kw: asked.append(series) or
                        {("1", "3"): "Speak Now or Forever Hold Your Piece"}.get((str(s), str(e))))
    d = dd_app.TitlesDialog(root, app, h, "Psych")
    v = d.vars["Title 1"]
    assert d.episode_boxes["Title 1"][0].winfo_manager()        # an episode: its season and number
    v["season"].set("1")
    v["episode"].set("3")
    d.fill_episode("Title 1")
    assert pump(lambda: v["title"].get() == "Speak Now or Forever Hold Your Piece", 5)
    assert v["type"].get() == "Episode" and asked[0] == "tt0491738"
    w = d.vars["Title 2"]
    w["title"].set("My Own Name")
    w["season"].set("1")
    w["episode"].set("3")
    d.fill_episode("Title 2")
    root.update()
    assert w["title"].get() == "My Own Name"                     # yours stays
    w["title"].set("")                                         # a deleted scene of the same episode
    w["type"].set("DeletedScene")
    d.fill_episode("Title 2")
    assert pump(lambda: w["title"].get() == "Speak Now or Forever Hold Your Piece Deleted Scene", 5)
    d.save()
    labels = core.get_labels(core.library_open(db), h)
    assert labels["Title 1"] == {"type": "Episode", "title": "Speak Now or Forever Hold Your Piece", "season": 1, "episode": 3}
    assert labels["Title 2"]["type"] == "DeletedScene"


def test_your_labels_shape_the_rip_plan():
    """Psych S1 D1: you labelled the international pilot an Extra and a deleted scene, so they
    rip as extras under your names; an unlabelled episode keeps the app's own name."""
    rep = {"content_hash": "1" * 32, "format": "DVD", "kind": "tv", "best_guess": "Psych (2006) S1 D1",
           "candidates": [{"kind": "tv", "name": "Psych", "year": 2006, "imdb_id": "tt0491738", "score": 90}],
           "titles": [{"id": "Title 1", "role": "episode", "duration": 3965, "episode_index": 1},
                      {"id": "Title 2", "role": "episode", "duration": 3965, "episode_index": 2},
                      {"id": "Title 4", "role": "extra", "duration": 461}],
           "plex_names": ["Title 1 -> Psych (2006) {imdb-tt0491738}/Season 01/Psych - s01e01 - Pilot.mkv",
                          "Title 2 -> Psych (2006) {imdb-tt0491738}/Season 01/Psych - s01e02 - Spellingg Bee.mkv"],
           "labels": {"Title 2": {"type": "Extra", "title": "International Pilot", "season": 1, "episode": 1},
                      "Title 4": {"type": "DeletedScene", "title": "Shawn's Lies", "season": None, "episode": None}}}
    plan = {p["title_id"]: p for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), True)}
    assert plan["Title 1"]["dest"].endswith("Season 01/Psych - s01e01 - Pilot.mkv")
    assert (plan["Title 2"]["role"], plan["Title 2"]["dest"]) == ("extra", "Psych (2006) {imdb-tt0491738}/Season 01/Psych - s01e01 - Pilot - International Pilot-other.mkv")
    assert plan["Title 4"]["dest"] == "Psych (2006) {imdb-tt0491738}/Deleted Scenes/Shawn's Lies.mkv"
    no_extras = dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)
    assert [p["title_id"] for p in no_extras] == ["Title 1"]       # your Extra isn't ripped as an episode
    rep["labels"] = {"Title 4": {"type": "Episode", "title": "Bonus Episode", "season": 1, "episode": 9}}
    p4 = {p["title_id"]: p for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)}["Title 4"]
    assert p4["dest"].endswith("Season 01/Psych (2006) - s01e09 - Bonus Episode.mkv")


def test_play_alls_and_others_stay_out_of_the_rip_once_labelled():
    """Deleted Scenes: Play All labelled a DeletedScene stays a play-all (its scenes rip on their
    own); a title labelled Other (or TheDiscDB's Other: a logo, a warning) is left out like a
    promo, extras or not. Ticked by hand, each saves under its label."""
    rep = {"content_hash": "4" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)",
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000},
                      {"id": "Title 2", "role": "play-all", "duration": 600},
                      {"id": "Title 3", "role": "extra", "duration": 300},
                      {"id": "Title 4", "role": "extra", "duration": 300},
                      {"id": "Title 5", "role": "extra", "duration": 200},
                      {"id": "Title 6", "role": "extra", "duration": 20}],
           "labels": {"Title 2": {"type": "DeletedScene", "title": "Deleted Scenes - Play All"},
                      "Title 3": {"type": "DeletedScene", "title": "Alternate Ending"},
                      "Title 4": {"type": "DeletedScene", "title": "Extended Opening"},
                      "Title 5": {"type": "Other", "title": "Disclaimer"}},
           "discdb": {"hit": {"titles": [{"source": "06", "item": {"type": "Other", "title": "studio logo"}}]}}}
    core.discdb_promos(rep["titles"], rep["discdb"]["hit"])
    core.apply_labels(rep["titles"], rep["labels"])
    roles = {t["id"]: t["role"] for t in rep["titles"]}
    assert roles == {"Title 1": "feature", "Title 2": "play-all", "Title 3": "extra", "Title 4": "extra",
                     "Title 5": "promo", "Title 6": "promo"}
    plan = {p["title_id"]: p["dest"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), True)}
    assert set(plan) == {"Title 1", "Title 3", "Title 4"}
    ticked = {p["title_id"]: p["dest"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), True,
                                                                selected={"Title 2", "Title 5"})}
    assert ticked == {"Title 2": "Film (2001) {imdb-tt0000001}/Deleted Scenes/Deleted Scenes - Play All.mkv",
                      "Title 5": "Film (2001) {imdb-tt0000001}/Other/Disclaimer.mkv"}
    core.apply_labels(rep["titles"], {})                # cleared: the scan's reading back
    assert rep["titles"][1]["role"] == "play-all" and rep["titles"][4]["role"] == "extra"


def test_detected_titles_shape_the_rip_plan_under_your_labels():
    """Detect titles (the menus) named two extras and set the rest aside as promos; your own
    label still wins, and what TheDiscDB names stays as TheDiscDB has it."""
    from disc_detective import menus
    rep = {"content_hash": "3" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)",
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000},
                      {"id": "Title 5", "role": "extra", "duration": 361},
                      {"id": "Title 6", "role": "extra", "duration": 325},
                      {"id": "Title 9", "role": "extra", "duration": 52},
                      {"id": "Title 10", "role": "extra", "duration": 637},
                      {"id": "Title 11", "role": "extra", "duration": 316}],
           "labels": {"Title 11": {"type": "Interview", "title": "My Own Name"}},
           "discdb": {"hit": {"titles": [{"source": "09", "item": {"type": "Trailer", "title": "Teaser"}}]}}}
    assert dd_scan.discdb_named(rep) == {"Title 9"}
    found = {"feature": 1, "extras": [{"title": 10, "name": "An Invitation to Film"},
                                      {"title": 11, "name": "Menu Name"}], "promos": []}
    rep["detected"] = menus.detected_labels(found, rep["titles"], keep=set(rep["labels"]) | dd_scan.discdb_named(rep))
    core.apply_labels(rep["titles"], dd_app.all_labels(rep))
    roles = {t["id"]: t["role"] for t in rep["titles"]}
    assert roles == {"Title 1": "feature", "Title 5": "promo", "Title 6": "promo", "Title 9": "extra",
                     "Title 10": "extra", "Title 11": "extra"}
    plan = {p["title_id"]: p["dest"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), True)}
    assert set(plan) == {"Title 1", "Title 9", "Title 10", "Title 11"}
    assert plan["Title 10"].endswith("/Other/An Invitation to Film.mkv")
    assert plan["Title 11"].endswith("/Interviews/My Own Name.mkv")              # yours, not the menu's
    assert [p["title_id"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)] == ["Title 1"]


def test_what_the_menus_found_is_saved_once_confirmed(gui, tmp_path, monkeypatch):
    """Edit titles: a row Detect titles filled is saved only once confirmed (ticked for you
    when you give it a type or name); the table is locked while a stakeout is under way."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.extras.set(True)                     # (extras in the lists, as they are when ripped)
    app.settings["menu_detect"] = True
    rep = {"content_hash": "6" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title %d" % n, "role": "extra", "duration": 300 + n} for n in (1, 2, 3, 4)] +
                     [{"id": "Title 5", "role": "promo", "duration": 120}, {"id": "Title 6", "role": "promo", "duration": 90}],
           "labels": {"Title 6": {"type": "Promo", "title": None}},
           "detected": {"Title 1": {"type": "MainMovie", "title": None}, "Title 2": {"type": "Extra", "title": "Making Of"},
                        "Title 3": {"type": "Extra", "title": None}, "Title 5": {"type": "Promo", "title": None},
                        "Title 6": {"type": "Promo", "title": None}}}
    app.rep = rep
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    # an extra the menus couldn't name (Title 3) isn't found: the scan's guess, no Confirm? box
    # (Title 6, a promo you saved, isn't the menus' to offer again: it stays tucked away)
    assert sorted(d.found()) == ["Title 1", "Title 2", "Title 5"]
    assert "Title 6" not in d.vars
    assert d.state["Title 3"]["from"] == "scan"
    # in view: the film, then the extras (ripped); an ad, though it's to confirm, waits under Show more
    assert list(d.vars) == ["Title 1", "Title 2", "Title 3", "Title 4"]
    boxes = lambda: [w for w in d.area.inner.winfo_children() if w.winfo_class() == "TCheckbutton"]
    assert len(boxes()) == 2                                    # a Confirm? box only on what the menus found
    d.show_all.set(True)
    d.refill()
    assert list(d.vars)[:4] == ["Title 1", "Title 2", "Title 3", "Title 4"] and set(d.vars) >= {"Title 5", "Title 6"}
    assert len(boxes()) == 3                                    # (the ad's, there)
    d.vars["Title 3"]["title"].set("Bloopers")                  # changed: saved, no confirming needed
    d.vars["Title 2"]["title"].set("Making Of Film")
    assert d.state["Title 2"]["ok"]                             # yours now: confirmed for you
    d.vars["Title 1"]["type"].set("")
    assert not d.state["Title 1"]["ok"]                         # emptied: not confirmed
    d.vars["Title 4"]["type"].set("DeletedScene")              # a film's deleted scene: no season or episode
    assert all(not w.winfo_manager() for w in d.episode_boxes["Title 4"])
    d.vars["Title 4"]["type"].set("Episode")
    assert all(w.winfo_manager() for w in d.episode_boxes["Title 4"])
    d.vars["Title 4"]["type"].set("Extra")
    d.vars["Title 4"]["title"].set("Trailer")                   # not the menus': saved as it's changed
    # a stakeout: hands off the table till it's back
    monkeypatch.setattr(app, "detect_titles", lambda: setattr(app, "busy", True))
    d.detect()
    entries = [w for w in d.area.inner.winfo_children() if w.winfo_class() == "TEntry"]
    assert d.locked and all(str(w.cget("state")) == "disabled" for w in entries)
    assert str(d.save_btn.cget("state")) == "disabled"
    app.busy = False
    d.detected()
    assert not d.locked and d.state["Title 3"]["title"] == "Bloopers"        # your change kept
    d.save()
    labels = core.get_labels(core.library_open(app.scan_args().db), rep["content_hash"])
    assert {k: (v["type"], v["title"]) for k, v in labels.items()} == {
        "Title 2": ("Extra", "Making Of Film"), "Title 3": ("Extra", "Bloopers"),
        "Title 4": ("Extra", "Trailer")}                        # Title 1 (the film, unconfirmed): left be


def test_a_window_is_kept_above_the_taskbar(gui, monkeypatch):
    """A window whose bottom would sit under the taskbar (the work area ends above it) is moved
    up, its title bar still on the screen; one that fits stays where it is."""
    import tkinter as tk
    root, made, pump = gui
    monkeypatch.setattr(dd_app, "work_area", lambda w: (0, 0, 1200, 600))
    top = tk.Toplevel(root)
    tk.Frame(top, width=300, height=400).pack()
    top.geometry("+100+400")
    pump(lambda: top.winfo_ismapped(), 5)
    dd_app.keep_on_screen(top)
    pump(lambda: top.winfo_rooty() + top.winfo_height() <= 600, 5)
    assert top.winfo_rooty() + top.winfo_height() <= 600 and top.winfo_rooty() >= 0
    x, y = top.winfo_rootx(), top.winfo_rooty()
    dd_app.keep_on_screen(top)                                  # fits now: not moved again
    root.update()
    assert (top.winfo_rootx(), top.winfo_rooty()) == (x, y)
    top.destroy()


def test_an_extras_disc_has_no_main_movie():
    # (The Fellowship of the Ring's: its longest title a 41-minute documentary)
    found = {"feature": 1, "feature_name": "A Passage to Middle-earth", "extras": [{"title": 3, "name": "Quest for the Ring", "seconds": 1000, "kind": None}],
             "promos": []}
    titles = lambda: [{"id": "Title 1", "role": "extra", "duration": 2502}, {"id": "Title 3", "role": "extra", "duration": 1000}]
    labels = dd_app.detected_for({"titles": titles(), "labels": {}, "extras_disc": True}, found)
    assert (labels["Title 1"]["type"], labels["Title 1"]["title"]) == ("Extra", "A Passage to Middle-earth")
    assert labels["Title 3"]["title"] == "Quest for the Ring"
    # (a film's disc: its feature, as ever)
    labels = dd_app.detected_for({"titles": titles(), "labels": {}}, found)
    assert labels["Title 1"]["type"] == "MainMovie"


def test_several_episodes_in_one_title_as_a_file_and_in_order():
    dest = naming.episode_dest("Show (2011)", "Show (2011)", 1, [1, 2], "Pilot / Last Baby Proofing Standing")
    assert dest == "Show (2011)/Season 01/Show (2011) - s01e01-e02 - Pilot & Last Baby Proofing Standing.mkv"
    assert naming.episode_dest("S", "S", "1", [3], "Grandparents Day") == "S/Season 01/S - s01e03 - Grandparents Day.mkv"
    # TheDiscDB's form too, as the scan's guesses have them
    got = dd_app.scan_names({"plex_names": ["Title 4 -> S/Season 01/S - s01e01-e02 - Two.mkv", "Title 5 -> S/Season 01/S - s01e03 - One.mkv"]})
    assert got["Title 4"] == {"season": 1, "episode": "1-2", "title": "Two"} and got["Title 5"]["episode"] == 3
    rows = {"Title 5": {"type": "Episode", "season": "1", "episode": "3"}, "Title 4": {"type": "Episode", "season": "1", "episode": "1-2"}}
    assert sorted(rows, key=lambda t: dd_app.found_order(t, rows[t], {})) == ["Title 4", "Title 5"]


def test_the_lab_says_when_a_title_reads_short_and_looks_again_once(gui, tmp_path, monkeypatch):
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    store = tmp_path / "log.txt"
    log = 'TINFO:0,9,0,"0:20:21"\nTINFO:0,24,0,"7"\n'
    store.write_text(log, encoding="utf-8")
    monkeypatch.setattr(core, "makemkv_log_store", lambda h: str(store))
    monkeypatch.setattr(app, "makemkv_exe", lambda: "makemkvcon")
    ran = []
    monkeypatch.setattr(app, "run_bg", lambda *a: ran.append(a))
    rep = {"content_hash": "A" * 32, "format": "DVD", "kind": "tv", "candidates": [],
           "titles": [{"id": "Title 7", "role": "episode", "duration": 1287}]}
    app.rep = rep
    app.prescan(rep)                            # short, on file: a fresh look, in case it's been cleaned
    assert len(ran) == 1
    job = ran[0][-1]
    job.update(ok=True)
    job["done"].set()
    app._prescan_over(job)
    assert app.bg_lbl.cget("text") == "Lab: Title 7 reads 66 seconds short: check the disc"
    app.prescan(rep)                            # still short: said, not read again
    assert len(ran) == 1 and app.bg_lbl.cget("text").startswith("Lab: Title 7")
    app.lab_again.clear()                       # (it went out of the drive)
    app.prescan(rep)
    assert len(ran) == 2
    job2 = ran[1][-1]
    store.write_text(log.replace("0:20:21", "0:21:27"), encoding="utf-8")   # cleaned: it reads whole
    job2.update(ok=True)
    job2["done"].set()
    app._prescan_over(job2)
    assert app.bg_lbl.cget("text") == "Lab report filed"
    app.prescan(rep)
    assert len(ran) == 2 and app.bg_lbl.cget("text") == "Lab report on file"
    # the rip's outcome says so
    app.rip_short = [{"id": "Title 7", "seconds": 66, "length": 1287}]
    app.cancelled = False
    app.rip_done(["x"], 1, None)
    assert "Title 7 reads 66 seconds short" in app.standing_full
    app.rip_short = []
    app.rep = None


def test_the_copy_whose_button_was_read_is_the_one_to_confirm():
    # (Psych S6 D3's commentaries: title 6's button read on its episode's page, title 5's page not looked at)
    def rep():
        return {"titles": [{"id": "Title 5", "role": "extra", "duration": 192},
                           {"id": "Title 6", "role": "duplicate", "duration": 192, "note": "same video as Title 5"},
                           {"id": "Title 13", "role": "episode", "duration": 2580}], "labels": {}}
    found = {"tv": True, "episodes": [{"title": 13, "season": 6, "episode": 9, "name": "Neil Simon's Lover's Retreat",
                                       "read": "9. Neil Simon's", "by": "name"}],
             "extras": [{"title": 6, "name": "Neil Simon's Lover's Retreat Video Commentary", "seconds": 192, "kind": None,
                         "season": 6, "episode": 9, "place": [2, 4]}]}
    r = rep()
    labels = dd_app.detected_for(r, found)
    by = {t["id"]: t for t in r["titles"]}
    assert labels["Title 6"]["title"] == "Neil Simon's Lover's Retreat Video Commentary" and "Title 5" not in labels
    assert by["Title 6"]["role"] == "extra" and (by["Title 5"]["role"], by["Title 5"]["note"]) == ("duplicate", "same video as Title 6")
    assert [t["id"] for t in core.without_lost_copies(r["titles"])] == ["Title 5", "Title 6", "Title 13"]
    # both read (Read menus for copies...): as the scan has it, the name on the title it kept
    r = rep()
    both = dict(found, extras=found["extras"] + [{"title": 5, "name": "Neil Simon's Lover's Retreat Video Commentary And More", "seconds": 192,
                                                  "kind": None}])
    labels = dd_app.detected_for(r, both)
    assert "Title 6" not in labels and labels["Title 5"]["title"].endswith("And More") and r["titles"][0]["role"] == "extra"
    # yours stays yours
    r = rep()
    r["labels"] = {"Title 5": {"type": "Extra", "title": "Mine"}}
    dd_app.detected_for(r, found)
    assert r["titles"][0]["role"] == "extra" and r["titles"][1]["role"] == "duplicate"
    # a film's disc: its page passed by, that title's button has no words, so its copy's the one
    r = {"titles": [{"id": "Title 5", "role": "extra", "duration": 192},
                    {"id": "Title 6", "role": "duplicate", "duration": 192, "note": "same video as Title 5"}], "labels": {}}
    core.prefer_played(r, {"Title 5", "Title 6"}, {"Title 5"})
    assert r["titles"][0]["role"] == "duplicate" and r["titles"][1]["role"] == "extra"
    # neither read, or the original alone: as the scan has it
    r = {"titles": [{"id": "Title 5", "role": "extra", "duration": 192},
                    {"id": "Title 6", "role": "duplicate", "duration": 192, "note": "same video as Title 5"}], "labels": {}}
    core.prefer_played(r, {"Title 5", "Title 6"}, {"Title 5", "Title 6"})
    assert r["titles"][0]["role"] == "extra"
    core.prefer_played(r, {"Title 5"})
    assert r["titles"][0]["role"] == "extra"


def test_a_copy_is_shown_as_one(gui, tmp_path, monkeypatch):
    """Edit titles: a title the scan found the same video as another is shown as its copy, with
    nothing to fill in (labelling the other is what counts)."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "9" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000},
                      {"id": "Title 10", "role": "duplicate", "duration": 147, "note": "same video as Title 17"},
                      {"id": "Title 17", "role": "promo", "duration": 147}], "labels": {}}
    app.rep = rep
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_all.set(True)
    d.refill()
    texts = [w.cget("text") for w in d.area.inner.winfo_children() if w.winfo_class() == "TLabel"]
    assert "Copy of Title 17" in texts and "Title 10" not in d.vars and "Title 17" in d.vars
    d.save()
    assert core.get_labels(core.library_open(app.scan_args().db), rep["content_hash"]) == {}
    d.close()
    # a play-all likewise: what it plays, nothing to fill in (The Iron Giant's deleted scenes)
    rep["titles"] += [{"id": "Title 15", "role": "play-all", "duration": 600, "note": "plays Title 16, Title 17, Title 18, Title 20"}]
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_all.set(True)
    d.refill()
    texts = [w.cget("text") for w in d.area.inner.winfo_children() if w.winfo_class() == "TLabel"]
    assert "Play-all of Titles 16–18, 20" in texts and "Title 15" not in d.vars
    assert dd_app.play_all_text("length equals Title 3") == "Play-all of Title 3"
    # (named by its menus where they name it: its page's heading, scan.name_play_alls)
    assert dd_app.play_all_text('plays Title 6, Title 7 -- the menus call it "Story With Intro" (Extra)') == \
        "Play-all: Story With Intro (Titles 6–7)"
    assert dd_app.play_all_text('plays 00250.mpls -- the menus call it "Deleted Scenes" (DeletedScene)') == "Play-all: Deleted Scenes"
    assert dd_app.play_all_named('plays 00250.mpls -- the menus call it "Deleted Scenes" (DeletedScene)') == \
        ("Deleted Scenes", "DeletedScene")
    d.save()
    assert core.get_labels(core.library_open(app.scan_args().db), rep["content_hash"]) == {}
    d.close()
    # the play-all's edit link brings in its type and name, where it is, to put it right all the same;
    # a row with values has a clear link, gone once they're cleared
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_all.set(True)
    d.refill()
    where = d.shown.index("Title 15")
    d.unlock("Title 15")
    assert "Title 15" in d.vars and d.shown.index("Title 15") == where
    assert not d.vars["Title 15"]["type"].get()          # (no name from its menus: nothing brought in)
    d.vars["Title 15"]["type"].set("DeletedScene")
    d.vars["Title 15"]["title"].set("Deleted Scenes")
    assert d.clear_links["Title 15"].winfo_manager() == "grid"
    d.clear_row("Title 15")
    assert all(not d.vars["Title 15"][k].get() for k in ("type", "title", "season", "episode"))
    assert not d.clear_links["Title 15"].winfo_manager()
    d.vars["Title 15"]["type"].set("DeletedScene")
    d.save()
    assert core.get_labels(core.library_open(app.scan_args().db), rep["content_hash"])["Title 15"]["type"] == "DeletedScene"
    d.close()
    # (TheDiscDB naming three or more titles otherwise than the menus, the scan says: a warning to look)
    rep["discdb_disagrees"] = ["Title 15", "Title 3", "Title 4"]
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert d.discdb_note.cget("text") == "TheDiscDB names 3 titles otherwise than this disc's menus (Title 15, Title 3, Title 4). " \
        "The menus' names are used: worth a look, and maybe corrections for TheDiscDB."
    # (and by each such title, a warning saying both names)
    assert not d.differ_icons
    d.close()
    del rep["discdb_disagrees"]
    rep["discdb_differs"] = {"Title 1": {"ours": {"type": "Extra", "title": "Love Letters"},
                                          "theirs": {"type": "Short", "title": "Ye Olden Days"}}}
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert list(d.differ_icons) == ["Title 1"] and d.discdb_note is None
    assert dd_app.discdb_tip(rep["discdb_differs"]["Title 1"]) == "TheDiscDB names this title Short “Ye Olden Days”, "         "but the disc's menus say Extra “Love Letters”. The menus' name is used: TheDiscDB may need a correction."
    # (Detect titles reading the button, its name now TheDiscDB's: the warning goes -- Kung Fu Panda 3's 00330, its
    # scan's name the table's "Gallery Auto")
    rep["discdb_disagrees"] = ["Title 1", "Title 3", "Title 4"]
    d.close()
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    dd_app.took_discdb_word(rep, {"discdb_differs": {}, "titles": rep["titles"]})
    assert "discdb_differs" not in rep and "discdb_disagrees" not in rep
    d.detected()
    assert not d.differ_icons and d.discdb_note is None
    d.close()
    # (one still differing: kept, the rest gone)
    rep["discdb_differs"] = {"Title 1": {"ours": {"type": "Extra", "title": "Love Letters"},
                                          "theirs": {"type": "Short", "title": "Ye Olden Days"}}}
    dd_app.took_discdb_word(rep, {"discdb_differs": dict(rep["discdb_differs"])})
    assert list(rep["discdb_differs"]) == ["Title 1"]
    del rep["discdb_differs"]
    # (the film in a language its menus offer that isn't watched here, a dub: under Show more with the rest)
    # -- a greyed row at the bottom, as a copy's, its pencil bringing in the film by its language's name
    rep["titles"].append({"id": "Title 30", "role": "version", "duration": 5000, "note": "the film in Hungarian (its menu's code says)",
                          "spoken": {"language": "Hungarian", "code": "hu", "audio": None, "dub": True}})
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert "Title 30" not in d.shown
    d.show_all.set(True)
    d.refill()
    rows = {t["id"]: t for t in d.rows}
    assert "Title 30" not in d.vars and all(d.inert(rows[x]) for x in d.shown[d.shown.index("Title 30"):])
    texts = [w.cget("text") for w in d.area.inner.winfo_children() if w.winfo_class() == "TLabel"]
    assert "The film in Hungarian" in texts
    d.unlock("Title 30")
    assert (d.vars["Title 30"]["type"].get(), d.vars["Title 30"]["title"].get()) == ("MainMovie", "Hungarian")
    d.close(ask=False)
    rep["titles"].pop()
    # (an ad in another language, a copy of one in the film's -- Finding Nemo's Sneak Peeks: a copy of that one, the
    # one shown where that's a copy itself; its pencil an ad, not the film)
    rep["titles"] += [{"id": "Title 32", "role": "promo", "duration": 85, "note": ""},
                      {"id": "Title 33", "role": "duplicate", "duration": 85, "note": "same video as Title 32"},
                      {"id": "Title 34", "role": "promo", "duration": 85, "note": "",
                       "spoken": {"language": "Canadian French", "code": "fr", "audio": 1, "dub": True,
                                  "copy_of": "Title 33"}}]
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_all.set(True)
    d.refill()
    texts = [w.cget("text") for w in d.area.inner.winfo_children() if w.winfo_class() == "TLabel"]
    assert "Copy of Title 32 in Canadian French" in texts and not any("The film in Canadian" in x for x in texts), (texts, d.shown)
    d.unlock("Title 34")
    assert d.vars["Title 34"]["type"].get() == "Promo"
    d.close(ask=False)
    del rep["titles"][-3:]
    # (a picture-in-picture mode nobody names -- Maximum Movie Mode, Deathly Hallows Part 1's 00200, the user's
    # 2026-12-07: blank and up with the film before -- a greyed row under Show more as a copy's, its pencil an extra)
    rep["titles"].append({"id": "Title 31", "role": "version", "duration": 6300, "edition": "Picture-in-Picture",
                          "note": "Title 1 with picture-in-picture extras (62% the same video, +22 min)"})
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert "Title 31" not in d.shown
    d.show_all.set(True)
    d.refill()
    rows = {t["id"]: t for t in d.rows}
    assert "Title 31" not in d.vars and all(d.inert(rows[x]) for x in d.shown[d.shown.index("Title 31"):])
    texts = [w.cget("text") for w in d.area.inner.winfo_children() if w.winfo_class() == "TLabel"]
    assert "Picture-in-picture mode of Title 1" in texts
    d.unlock("Title 31")
    assert (d.vars["Title 31"]["type"].get(), d.vars["Title 31"]["title"].get()) == ("Extra", "")
    d.close(ask=False)
    rep["titles"].pop()
    # (its track line its own audio, by the menus' name for it: what its rip plays first)
    tracks = {"video": {"height": 1080}, "audio": [{"lang": "en", "codec": "DTS-HD MA", "channels": 6},
                                                   {"lang": "nl", "codec": "AC3", "channels": 6}], "subs": []}
    assert dd_app.tracks_text(tracks) == "1080p  ·  English DTS-HD MA 5.1 +1"
    assert dd_app.tracks_text(tracks, {"language": "Flemish", "audio": 1}) == "1080p  ·  Flemish AC3 5.1 +1"
    # a play-all its menus name (its page's heading: scan.name_play_alls): its edit link brings in their type and
    # name, saved as yours on Save
    rep["titles"] += [{"id": "Title 25", "role": "play-all", "duration": 500,
                       "note": 'plays Title 26, Title 27 -- the menus call it "Deleted Scenes" (DeletedScene)'}]
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_all.set(True)
    d.refill()
    texts = [w.cget("text") for w in d.area.inner.winfo_children() if w.winfo_class() == "TLabel"]
    assert "Play-all: Deleted Scenes (Titles 26–27)" in texts and "Title 25" not in d.vars
    d.unlock("Title 25")
    assert (d.vars["Title 25"]["type"].get(), d.vars["Title 25"]["title"].get()) == ("DeletedScene", "Deleted Scenes")
    d.save()
    got = core.get_labels(core.library_open(app.scan_args().db), rep["content_hash"])["Title 25"]
    assert (got["type"], got["title"]) == ("DeletedScene", "Deleted Scenes")
    d.close()


def test_a_long_name_in_a_list_of_titles_is_cut_short_with_the_whole_in_a_tooltip(gui, tmp_path, monkeypatch):
    """The Lion King's deleted scenes' Play All, named by its heading and button (147 characters), stretched Edit
    titles past the screen: a name past INERT_MOST (PICKED_MOST in Choose titles) is cut short with an ellipsis,
    its whole in a tooltip; a short one as it is, with none."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    tips = []
    real = dd_app.th.Tooltip
    monkeypatch.setattr(dd_app.th, "Tooltip", lambda widget, text, *a, **kw: tips.append((widget, text)) or real(widget, text, *a, **kw))
    app = dd_app.App(root)
    long = "Deleted & Alternate Scenes With Introductions By Co-Directors Roger Allers And Rob Minkoff " * 2
    rep = {"content_hash": "8" * 32, "format": "Blu-ray", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000},
                      {"id": "Title 2", "role": "play-all", "duration": 600,
                       "note": 'plays Title 3, Title 4 -- the menus call it "%s" (DeletedScene)' % long.strip()},
                      {"id": "Title 3", "role": "extra", "duration": 300}, {"id": "Title 4", "role": "extra", "duration": 300}],
           "labels": {}}
    app.rep = rep
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_all.set(True)
    d.refill()
    whole = dd_app.play_all_text(rep["titles"][1]["note"])
    [lbl] = [w for w, t in tips if w.winfo_exists() and w.cget("width") and int(w.cget("width")) == dd_app.INERT_MOST]
    pump(lambda: str(lbl.cget("text")).endswith("…"))
    assert [t() for w, t in tips if w is lbl] == [whole]
    assert str(lbl.cget("text")).endswith("…") and len(str(lbl.cget("text"))) < len(whole)
    d.close(ask=False)
    short = dd_app.capped_label(root, "Deleted Scenes", "TLabel", dd_app.INERT_MOST)
    assert str(short.cget("width")) in ("", "0") and short.cget("text") == "Deleted Scenes"


def test_the_menu_button_that_plays_a_title(gui, tmp_path, monkeypatch):
    """Edit titles: a title a menu button plays (Detect titles saw the page) has a picture beside
    it; clicked, the page shows with the button outlined and what was read on it."""
    from PIL import Image
    from disc_detective import theme as th
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    page = str(tmp_path / "page_1_3_1.png")
    Image.new("RGB", (720, 480), (20, 20, 60)).save(page)
    found = {"feature": 1, "extras": [{"title": 2, "name": "Making Of"}], "promos": [],
             "pictures": {1: {"image": page, "rect": [10, 10, 200, 40], "text": ""},
                          2: {"image": page, "rect": [10, 50, 200, 80], "text": "Making Of"},
                          3: {"image": str(tmp_path / "gone.png"), "rect": [0, 0, 1, 1], "text": ""},
                          4: {"image": page, "rect": [10, 90, 200, 120], "text": "Odette Reads", "page_from": "Jean-Bob",
                              "page_trail": ["Bonus Features", "Odette's Friends", "Jean-Bob"]}}}
    rep = {"content_hash": "8" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title %d" % n, "role": "extra", "duration": 300 + n} for n in (1, 2, 3, 4)],
           "labels": {}, "menu_found": found}
    app.rep = rep
    app.edit_titles()
    d = app.titles_dialog
    assert sorted(d.pictures) == ["Title 1", "Title 2", "Title 4"]    # (a picture no longer there: none)
    # a page deeper in: the way to it from the main menu, in place of a heading
    d.show_picture("Title 4")
    v = d.viewer
    assert pump(lambda: v.path.winfo_width() > 100 and str(v.path.cget("text")) == v.trail)
    assert not hasattr(v, "head") and v.path.winfo_manager() and v.path.cget("style") == "DeskFind.TLabel"
    # (the words as read set apart the same way, not the line round them)
    assert v.words.cget("style") == "DeskFind.TLabel" and v.said.cget("style") == "DeskSub.TLabel"
    assert v.said.cget("text") == "Detect titles read it as " and v.words.cget("text") == "Odette Reads"
    assert v.trail == "Main Menu › Bonus Features › Odette's Friends › Jean-Bob"
    assert str(v.path.cget("text")) == v.trail                   # (room for it all: no ellipsis)
    # too long for the window: cut short, the whole on hover
    v.trail = "Main Menu › " + " › ".join(["A Very Long Menu Name"] * 12)
    dd_app.fit_label(v.path, v.trail, "DeskFind.TLabel")
    assert str(v.path.cget("text")).endswith("…") and v.path.winfo_reqwidth() <= v.top.winfo_width() + th.px(40)
    d.show_picture("Title 2")
    v = d.viewer
    # (the menu it's on, the first here; the button's own words on the picture link's hover)
    assert v.alive() and v.trail == "Main Menu" and pump(lambda: str(v.path.cget("text")) == "Main Menu")
    assert d.button_title("Title 2") == "Making Of" and d.button_title("Title 1") == ""
    assert "Making Of" in v.words.cget("text") and v.photo is not None
    d.show_picture("Title 1")
    assert d.viewer is v and "couldn't read" in v.read.cget("text")      # one window, reused
    assert dd_app.menu_name("Yearbook Character Clips") == "Yearbook Character Clips Menu"
    assert dd_app.menu_name("SPECIAL FEATURES") == "Special Features Menu" and dd_app.menu_name("Bonus Menu") == "Bonus Menu"
    # a photo of the page beside its picture (a Blu-ray's, over its video): that one shown, the picture kept
    red = lambda: v.photo.get(5, 5)
    assert red()[2] > red()[0]                                  # (the picture's navy)
    Image.new("RGB", (720, 480), (200, 30, 30)).save(menus.photo_of(page))
    d.show_picture("Title 1")
    assert red()[0] > red()[2]                                  # (the photo's red, dimmed round the button)
    # the guide to the types (TYPE's help): every type in the list, one window
    assert {t for t, _, _ in dd_app.TypeGuide.TYPES} == set(core.LABEL_TYPES)
    d.heads["TYPE"].event_generate("<Button-1>")
    guide = d.guide
    assert guide.alive()
    d.show_types()
    assert d.guide is guide
    d.close()
    assert not v.alive() and not guide.alive()


def test_redrawing_the_details_keeps_the_layout(gui, monkeypatch):
    """The details card, redrawn (Detect titles' answer relabels the disc), stays above the
    status strip that sits just over the rip card: nothing on the desk moves about."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "7" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)",
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000}], "facts": {}}
    app.scan_done(rep, None)
    app.set_status("Still a mystery: Choose the match to say what it is")
    row = lambda: app.rip_card.master.pack_slaves()
    before = row()
    assert before.index(app.details_card) < before.index(app.status_strip) < before.index(app.rip_card)
    shown = app.details.winfo_children()
    app.relabel()
    assert row() == before
    assert app.details.winfo_children() == shown                # nothing on it changed: not redrawn
    rep["label"] = "ANOTHER_DISC"
    app.show_details(rep)                                       # changed: redrawn, in the same place
    assert row() == before and app.details.winfo_children() != shown
    assert any(str(w.cget("text")) == "ANOTHER_DISC" for w in app.details.winfo_children() if w.winfo_class() == "TLabel")


def test_a_known_disc_shows_at_once_rip_waiting_for_the_scan(gui, monkeypatch):
    """Mulan BD, 2026-12-11: TheDiscDB knew it from the start, yet it showed 47 s later. A known disc shown as
    soon as the scan says so ("identified", scan_shown) while the rest runs: Rip and Edit titles wait for the
    scan's answer, a light by Rip says why; its answer (scan_done) opens them."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    monkeypatch.setattr(dd_app.App, "makemkv_exe", lambda self: "makemkvcon.exe")
    app = dd_app.App(root)
    rep = {"content_hash": "8" * 32, "format": "Blu-ray", "kind": "movie", "best_guess": "Mulan (1998)",
           "status": "identified (TheDiscDB)", "discdb": {"hit": {"title": "Mulan", "year": 1998}},
           "candidates": [{"kind": "movie", "name": "Mulan", "year": 1998, "imdb_id": "tt0120762", "score": 100}],
           "titles": [{"id": "00800.mpls", "role": "feature", "duration": 5270}], "facts": {}}
    app.set_busy(True)                                          # (a scan under way)
    app.scan_shown(dict(rep))
    root.update()
    assert app.title_lbl.cget("text") == "Mulan"
    assert str(app.rip_btn.button.cget("state")) == "disabled" and str(app.rip_btn.arrow.cget("state")) == "disabled"
    assert app.bg_box.winfo_manager() and str(app.bg_lbl.cget("text")).startswith("Finishing the scan")
    app.edit_titles()
    assert app.titles_dialog is None or not app.titles_dialog.alive()
    app.scan_done(dict(rep), None)
    root.update()
    assert str(app.rip_btn.button.cget("state")) == "normal" and not app.bg_box.winfo_manager()
    app.edit_titles()
    assert app.titles_dialog is not None and app.titles_dialog.alive()
    app.titles_dialog.close()


def test_the_fingerprint_shows_whole_on_hover_and_copies_whole(gui, monkeypatch):
    """The card shows a fingerprint's first 8 characters; it's the whole one that names the disc (on TheDiscDB, in
    your case files), so that's the one on hover and the one copied."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    full = "C5993CC7FF62E0471F3C1A871B271A7E"
    rep = {"content_hash": full, "format": "Blu-ray", "kind": "movie", "best_guess": "Film (2001)",
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "00000.mpls", "role": "feature", "duration": 6000}], "facts": {}}
    app.scan_done(rep, None)
    root.update()
    shown, copy = app.fingerprint_tips
    assert shown.widget.cget("text") == "C5993CC7"
    for tip, said in ((shown, full), (copy, "Copy the whole fingerprint")):
        tip.show()
        root.update()
        assert [w.cget("text") for w in tip.tip.winfo_children()[0].winfo_children()] == [said]
        tip.hide()
    copy.widget.event_generate("<Button-1>")
    copy.widget.event_generate("<ButtonRelease-1>")
    root.update()
    assert root.clipboard_get() == full


def test_detect_titles_button(gui, tmp_path, monkeypatch):
    """Detect titles (Edit titles) shows only when switched on, for a film DVD; its news and
    answer show there, the answer reshapes the plan, and an answer of nothing changes nothing."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.extras.set(True)                     # (extras in the lists, as they are when ripped)
    rep = {"content_hash": "4" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000},
                      {"id": "Title 2", "role": "extra", "duration": 300},
                      {"id": "Title 3", "role": "extra", "duration": 200}]}
    app.rep = rep
    menu = app.rip_btn.menu
    labels = lambda: [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
                      if menu.type(i) != "separator"]
    app.settings["menu_detect"] = False
    app._build_rip_menu()
    assert not app.can_detect() and labels()[labels().index("Choose titles…") + 1] == "Edit titles…"
    assert "Detect titles" not in labels()                     # it's in Edit titles
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert d.detect_btn is None                                 # switched off: not offered
    d.top.destroy()
    app.show_plan_summary()
    assert not app.vlc_lbl.winfo_manager()                     # VLC means nothing to a rip without it
    app.settings["menu_detect"] = True
    app._build_rip_menu()
    app.show_plan_summary()
    assert app.vlc_lbl.winfo_manager() and app.vlc_lbl.cget("text") in ("VLC linked", "VLC not found")
    assert app.engine_lbl.cget("text") in ("MakeMKV linked", "MakeMKV not found")
    assert app.can_detect()
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert d.detect_btn is not None and d.state["Title 2"]["from"] == "scan"
    assert d.detect_btn.cget("text") == "Detect titles"
    app.edit_titles()
    assert app.titles_dialog is d                               # one Edit titles at a time
    assert app.can_detect.__func__(type("A", (), {"settings": app.settings, "rep": dict(rep, kind="tv")})())
    # while it works, its news shows in Edit titles, not the main window
    app.show_plan_summary()
    app.detecting = True
    app.set_status("Interrogating suspect…")
    assert d.news_lbl.cget("text") == "Interrogating suspect…" and app.status.cget("text") != "Interrogating suspect…"
    app.detect_done(rep, {"feature": None, "extras": [], "promos": []}, None)
    assert "detected" not in rep and d.news_lbl.cget("text") == "The stakeout turned up nothing: titles unchanged"
    app.detect_done(rep, {"feature": 1, "extras": [{"title": 3, "name": "Making Of"}], "promos": []}, None)
    assert {t["id"]: t["role"] for t in rep["titles"]} == {"Title 1": "feature", "Title 2": "promo", "Title 3": "extra"}
    assert d.news_lbl.cget("text") == "The suspects named the film and 1 extra"
    assert d.news_dot.itemcget(1, "fill") == dd_app.th.GREEN_DOT
    # the rows not yours take the menus' word (an ad now: under Show more, though it's to confirm)
    assert pump(lambda: d.state["Title 2"]["from"] == "menus", 5)
    assert d.state["Title 2"]["type"] == "Promo" and d.state["Title 3"]["title"] == "Making Of"
    assert list(d.vars) == ["Title 1", "Title 3"] and not d.state["Title 3"]["ok"]
    d.close()
    # with Edit titles closed, the outcome goes to the footer, and the strip folds away
    app.show_plan_summary()
    app.set_status("Interrogating suspect…")
    order = app.rip_card.master.pack_slaves()
    assert order.index(app.status_strip) == order.index(app.rip_card) - 1
    app.detect_done(rep, {"feature": 1, "extras": [{"title": 3, "name": "Making Of"}], "promos": []}, None)
    assert app.standing_full == "The suspects named the film and 1 extra"
    assert app.case_dot.itemcget(1, "fill") == dd_app.th.GREEN_DOT
    assert not app.status_strip.winfo_manager()
    # the same disc scanned again (an answer saved: Enchanted): what the menus said still holds;
    # another disc starts clean
    fresh = lambda h: dict(rep, content_hash=h, titles=[dict(t, role=r) for t, r in
                                                        zip(rep["titles"], ("feature", "extra", "extra"))])
    again = {k: v for k, v in fresh(rep["content_hash"]).items() if k not in ("detected", "menu_found")}
    app.scan_done(again, None)
    assert again["detected"]["Title 3"]["type"] == "Extra" and again["detected"]["Title 2"]["type"] == "Promo"
    assert {t["id"]: t["role"] for t in again["titles"]} == {"Title 1": "feature", "Title 2": "promo", "Title 3": "extra"}
    other = {k: v for k, v in fresh("5" * 32).items() if k not in ("detected", "menu_found")}
    app.scan_done(other, None)
    assert "detected" not in other
    # too long for the room the footer's links leave: an ellipsis, and the whole on hover
    app.set_outcome("The suspects named the film and 3 extras " + "and a great deal more besides " * 8, dd_app.th.GREEN_DOT)
    root.update()
    shown = app.standing_lbl.cget("text")
    assert shown.endswith("…") and len(shown) < len(app.standing_full)
    assert app.standing_lbl.winfo_x() + app.standing_lbl.winfo_width() <= app.standing_lbl.master.winfo_width()


def test_suspect_report_and_a_breathing_light(gui, monkeypatch):
    """Detect titles' answer counts every extra (a film's own trailer too) and its suspects;
    the status light breathes while something's under way, and stops when it's done."""
    line = dd_app.suspect_line
    assert line("questioning", 1, 1) == "Questioning suspect…"
    assert line("questioning", 3, 3) == "Questioning suspect 3…"                # caught up: no "of 3"
    assert line("interrogating", 2, 5) == "Interrogating suspect 2 of 5…"
    report = dd_app.suspect_report
    assert report({"feature": 1, "extras": [{}, {}, {}], "suspects": 4}) == "The suspects named the film and 3 extras"
    assert report({"feature": 1, "extras": [], "suspects": 1}) == "The suspect named the film"
    assert report({"feature": None, "extras": [{}], "suspects": 1}) == "The suspect named 1 extra"
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.show_progress(True, indeterminate=True)
    app.set_status("Interrogating suspect 2 of 4…")
    assert app.status_dot._pulse                               # breathing
    app.show_progress(False)
    app.set_status("The suspects named the film and 3 extras", "good")
    assert not app.status_dot._pulse                           # done: a steady green
    assert app.status_dot.itemcget(1, "fill") == dd_app.th.GREEN_DOT
    # the light is what the message is, said with it, never read from its words (a translation changes them)
    fill = lambda: app.status_dot.itemcget(1, "fill")
    app.set_status("Case closed: scan failed, couldn't")          # (words that once picked a colour: none now)
    assert fill() == dd_app.th.BRASS_400
    app.set_status("Überprüfung fehlgeschlagen", "bad")
    assert fill() == dd_app.th.WAX
    app.show_progress(True)                                     # (the strip shown again: its light kept)
    assert fill() == dd_app.th.WAX
    app.show_progress(False)
    assert fill() == dd_app.th.WAX
    app.story_reset()
    app.tell("Abbruch…", "warn")                                # (queued: its tone goes with it)
    assert app.status.cget("text") == "Abbruch…" and fill() == dd_app.th.AMBER_DOT
    app.story_reset()


def test_makemkv_reads_a_confirmed_disc_ahead(gui, tmp_path, monkeypatch):
    """With MakeMKV linked, a disc you confirm has its title list read in the background and
    saved (for the rip, and TheDiscDB packets without the disc); once saved, never again.
    MakeMKV opens only that drive (--noscan, dev:E:). A rip waits for the lab; a stakeout or a
    new scan has it step aside, and starts once MakeMKV has quit and the drive has settled."""
    import threading
    root, made, pump = gui
    monkeypatch.setattr(core, "same_disc", lambda root, h: True)      # (a made-up disc: its fingerprint not asked)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app._drives = ["E:"]                      # (a drive the app knows: its light never looks at the real E:)
    app.source.set("E:")
    store = lambda h: str(tmp_path / "makemkv_logs" / ("%s.txt" % h))
    monkeypatch.setattr(dd_app.di, "makemkv_log_store", store)
    monkeypatch.setattr(app, "makemkv_exe", lambda: "makemkvcon64.exe")
    release = threading.Event()
    runs = []

    class FakeMakeMKV:                        # 'makemkvcon -r info': one 1:45:56 title
        def __init__(self, cmd, **kw):
            runs.append(cmd)
            self.stdout = self.lines()

        def lines(self):                      # (its messages, once the lab's let go)
            release.wait(5)
            yield from ['CINFO:2,0,"FATHER_OF_THE_BRIDE_2"\n', 'TINFO:0,9,0,"1:45:56"\n', 'TINFO:0,24,0,"1"\n']

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

        def terminate(self):
            release.set()

        kill = terminate
    monkeypatch.setattr(dd_app.subprocess, "Popen", FakeMakeMKV)

    def settle(job):
        assert job["done"].wait(5)
        assert pump(lambda: app.mkv_scan is not job, 5)
    rep = app.rep = {"content_hash": "6" * 32, "format": "DVD"}
    app.prescan(rep)
    job = app.mkv_scan
    assert job and pump(lambda: runs, 5)
    assert runs[-1][1:] == ["-r", "--noscan", "--minlength=0", "info", "dev:E:"]   # this drive, every title
    # the rip card's lab light: it breathes while the lab works, then says it's done
    assert app.bg_box.winfo_manager() and app.bg_lbl.cget("text") == "The lab is examining the disc…"
    assert app.bg_dot._pulse
    # a rip waits for the lab's reading (it needs it)
    waited = threading.Event()
    threading.Thread(target=lambda: (app.wait_for_lab(job), waited.set()), daemon=True).start()
    assert not waited.wait(0.3)
    release.set()
    assert waited.wait(5)
    settle(job)
    assert app.mkv_scan is None and "1:45:56" in open(store(rep["content_hash"])).read()
    assert app.bg_lbl.cget("text") == "Lab report filed" and not app.bg_dot._pulse
    assert app.bg_dot.itemcget(1, "fill") == dd_app.th.GREEN_DOT
    app.prescan(rep)                                           # read already: not again
    assert app.mkv_scan is None and len(runs) == 1 and app.bg_lbl.cget("text") == "Lab report on file"
    known = {"content_hash": "8" * 32, "format": "DVD", "discdb": {"hit": {"titles": []}}}
    app.prescan(known)                                         # TheDiscDB has it: no packet needed, no read
    assert app.mkv_scan is None and len(runs) == 1
    release.clear()
    other = app.rep = {"content_hash": "7" * 32, "format": "DVD"}
    app.prescan(other)
    job = app.mkv_scan
    assert pump(lambda: job["req"] and len(runs) == 2, 5)      # (asked of serve, MakeMKV started)
    # a stakeout (or a new scan) has the lab step aside: MakeMKV quits, the drive settles, then
    # the drive's theirs; a stopped reading saves nothing
    monkeypatch.setattr(app, "DRIVE_SETTLE", 0.2)
    stopped = app.stop_prescan("The lab waits out the stakeout…")
    assert stopped is job and app.mkv_scan is None
    assert app.bg_lbl.cget("text") == "The lab waits out the stakeout…" and not app.bg_dot._pulse
    t = time.time()
    app.wait_for_lab(stopped)
    assert job["done"].is_set() and time.time() - t >= 0.2
    pump(lambda: True, 0.2)
    assert not os.path.exists(store(other["content_hash"]))
    assert app.bg_lbl.cget("text") == "The lab waits out the stakeout…"      # not "couldn't read": stopped
    assert app.stop_prescan() is None
    assert dd_app.makemkv_source("E:\\") == "dev:E:" and dd_app.makemkv_source(str(tmp_path)).startswith("file:")


def test_open_makemkv_beside_the_rip_folder(gui, tmp_path, monkeypatch):
    """Rip ▾ > Open MakeMKV, under Open rip folder, when MakeMKV's window is there; greyed out
    while the drive's in use (its window reads the disc as it opens)."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    (tmp_path / "makemkvcon64.exe").write_bytes(b"")
    (tmp_path / "makemkv.exe").write_bytes(b"")
    monkeypatch.setattr(app, "makemkv_exe", lambda: str(tmp_path / "makemkvcon64.exe"))
    assert app.makemkv_app() == str(tmp_path / "makemkv.exe")
    menu = app.rip_btn.menu
    entries = lambda: {menu.entrycget(i, "label"): menu.entrycget(i, "state")
                       for i in range(menu.index("end") + 1) if menu.type(i) != "separator"}
    app._build_rip_menu()
    labels = list(entries())
    assert labels[labels.index("Open rip folder") + 1] == "Open MakeMKV" and entries()["Open MakeMKV"] == "normal"
    app.mkv_scan = {"hash": "x"}                               # the lab has the drive
    app._build_rip_menu()
    assert entries()["Open MakeMKV"] == "disabled"
    app.mkv_scan = None
    monkeypatch.setattr(app, "makemkv_exe", lambda: None)      # no MakeMKV: no entry
    app._build_rip_menu()
    assert "Open MakeMKV" not in entries()


def test_rip_outcome_goes_to_the_footer(gui, tmp_path, monkeypatch):
    """A rip's light breathes while it rips; its outcome lands in the footer (green, amber or
    red) and the status strip folds away."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    errors = []
    monkeypatch.setattr(dd_app.messagebox, "showerror", lambda *a: errors.append(a))
    app = dd_app.App(root)
    app.rep = {"content_hash": "5" * 32}
    app.show_progress(True)
    dd_app.th.pulse_dot(app.rip_dot, dd_app.th.BRASS_600, dd_app.th.CARD)
    app.set_status("Bagging the evidence, 1 of 3: Film.mkv")
    files = [str(tmp_path / ("%d.mkv" % i)) for i in range(3)]
    app.rip_done(files, 3, None)
    assert app.standing_full == "Evidence bagged: 3 of 3 titles ripped"
    assert app.case_dot.itemcget(1, "fill") == dd_app.th.GREEN_DOT
    assert not app.status_strip.winfo_manager() and not app.rip_dot._pulse
    app.rip_done(files[:2], 3, None)
    assert app.case_dot.itemcget(1, "fill") == dd_app.th.AMBER_DOT        # one didn't make it
    app.cancelled = True
    app.rip_done(files[:1], 3, None)
    assert app.standing_full == "Rip called off after 1 of 3 titles"
    app.cancelled = False
    app.rip_done([], 0, "RuntimeError: MakeMKV found no titles")
    assert app.case_dot.itemcget(1, "fill") == dd_app.th.WAX and errors


def test_promos_and_repeats_stay_out_of_the_way(gui, monkeypatch):
    """A promo isn't ripped, even with extras on; Titles hides duplicates, play-alls and
    promos until you ask to see them, and keeps ticks you made on hidden rows."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.extras.set(True)                     # (extras in the lists, as they are when ripped)
    rep = {"content_hash": "2" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)",
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000},
                      {"id": "Title 2", "role": "duplicate", "duration": 6000, "note": "same video as Title 1"},
                      {"id": "Title 3", "role": "extra", "duration": 300},
                      {"id": "Title 4", "role": "extra", "duration": 200}],
           "labels": {"Title 4": {"type": "Promo", "title": "Coming Soon to DVD"}}}
    core.apply_labels(rep["titles"], rep["labels"])
    assert [p["title_id"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), True)] == ["Title 1", "Title 3"]
    app.rep = rep
    picker = dd_app.TitlePicker(root, app)
    root.update()
    assert set(picker.vars) == {"Title 1", "Title 3"}
    picker.show_all.set(True)
    picker.refill()
    assert set(picker.vars) == {"Title 1", "Title 2", "Title 3", "Title 4"}
    picker.vars["Title 4"].set(True)
    picker.show_all.set(False)
    picker.refill()
    assert "Title 4" in picker.vars                                 # ticked, so still shown
    assert picker.what(rep["titles"][3]) == "Promo: Coming Soon to DVD"    # what it is, by your label
    assert picker.what(rep["titles"][1]) == "Copy of Title 1"
    picker.ok()
    assert app.selected == {"Title 1", "Title 3", "Title 4"}


def test_choose_titles_names_titles_as_edit_titles_does(gui, monkeypatch):
    """The Iron Giant: both cuts named by the menus, a play-all by what it plays, and the
    deleted scenes by type and name, the same words as Edit titles'."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "4" * 32, "format": "DVD", "kind": "movie", "best_guess": "The Iron Giant (1999)",
           "candidates": [{"kind": "movie", "name": "The Iron Giant", "year": 1999, "imdb_id": "tt0129167", "score": 90}],
           "titles": [{"id": "Title 1", "role": "feature", "duration": 5200},
                      {"id": "Title 2", "role": "version", "duration": 5160},
                      {"id": "Title 15", "role": "play-all", "duration": 600, "note": "plays Title 16, Title 17"},
                      {"id": "Title 16", "role": "extra", "duration": 60},
                      {"id": "Title 17", "role": "extra", "duration": 60}],
           "detected": {"Title 1": {"type": "MainMovie", "title": "Signature Edition"},
                        "Title 2": {"type": "MainMovie", "title": "Original Edition"},
                        "Title 16": {"type": "DeletedScene", "title": "Campfire"}},
           "labels": {}}
    app.rep = rep
    picker = dd_app.TitlePicker(root, app)
    what = {t["id"]: picker.what(t) for t in rep["titles"]}
    assert what["Title 1"] == "Feature: Signature Edition" and what["Title 2"] == "Feature: Original Edition"
    assert what["Title 15"] == "Play-all of Titles 16–17"
    assert what["Title 16"] == "Deleted Scene: Campfire"           # (in plain words, not TheDiscDB's)
    assert what["Title 17"] == "Extra"                       # nothing named it: the scan's word
    picker.top.destroy()


def test_choose_titles_shows_episode_numbers_and_ads_from_thediscdb(gui, monkeypatch):
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "3" * 32, "format": "DVD", "kind": "tv", "best_guess": "Psych (2006) S1 D1",
           "candidates": [{"kind": "tv", "name": "Psych", "year": 2006, "imdb_id": "tt0491738", "score": 90}],
           "titles": [{"id": "Title 5", "role": "extra", "duration": 2600},
                      {"id": "Title 9", "role": "episode", "duration": 2600, "episode_index": 1},
                      {"id": "Title 1", "role": "episode", "duration": 2600, "episode_index": 2}],
           "plex_names": ["Title 1 -> Psych (2006) {imdb-tt0491738}/Season 01/Psych - s01e02 - The Spelling Bee.mkv",
                          "Title 9 -> Psych (2006) {imdb-tt0491738}/Season 01/Psych - s01e04 - Woman Seeking.mkv"],
           "labels": {"Title 5": {"type": "Episode", "title": "Speak Now", "season": 1, "episode": 3}}}
    core.apply_labels(rep["titles"], rep["labels"])
    app.rep = rep
    picker = dd_app.TitlePicker(root, app)
    root.update()
    texts = [w.cget("text") for w in picker.area.inner.winfo_children() if isinstance(w, dd_app.ttk.Label)]
    # their numbers in the season, and their names (as Edit titles has them)
    assert "Episode 2: The Spelling Bee" in texts and "Episode 3: Speak Now" in texts
    assert [t["id"] for t in picker.rows] == ["Title 1", "Title 5", "Title 9"]   # E2, E3 (yours), E4
    picker.names["Title 1"] = "Psych - s01e09-e10 - Two Parter.mkv"
    assert picker.episode_text({"id": "Title 1"}) == "Episode 9-10"
    # Edit titles (Rip ▾): the scan's guesses, and yours
    app.edit_titles()
    edit = app.titles_dialog
    st = edit.state
    # the scan's guesses, by the names it would save them as; yours as you left it
    assert (st["Title 1"]["season"], st["Title 1"]["episode"], st["Title 1"]["title"]) == ("1", "2", "The Spelling Bee")
    assert st["Title 1"]["from"] == "scan" and not st["Title 1"]["ok"]
    assert st["Title 5"]["from"] == "yours" and st["Title 5"]["episode"] == "3"
    assert not edit.found()                                     # no stakeout: nothing to confirm
    edit.close()
    picker.top.destroy()
    # TheDiscDB's "Trailer" that is an ad for other releases is a promo; this film's trailer isn't
    titles = [{"id": "Title 7", "role": "extra"}, {"id": "Title 8", "role": "extra"}]
    hit = {"titles": [{"source": "07", "item": {"type": "Trailer", "title": "Previews - The Smurfs"}},
                      {"source": "08", "item": {"type": "Trailer", "title": "Theatrical Trailer"}}]}
    assert [t["id"] for t in core.discdb_promos(titles, hit)] == ["Title 7"]
    assert [t["role"] for t in titles] == ["promo", "extra"]


def test_a_4k_discs_film_says_so():
    """The Dark Knight Rises 4K: its film is 2160p HDR10, so the facts say 4K and HDR10;
    a 4K disc's 1080p extras, or a Blu-ray's film, don't make it 4K."""
    rep = {"titles": [{"id": "00020.mpls", "role": "feature", "video_info": {"codec": "HEVC", "height": 2160, "hdr": "HDR10"}},
                      {"id": "00100.mpls", "role": "extra", "video_info": {"codec": "AVC", "height": 1080}}]}
    assert dd_app.picture_format(rep) == (True, "HDR10")
    rep["titles"][0]["video_info"] = {"codec": "AVC", "height": 1080}
    rep["titles"][1]["video_info"] = {"codec": "HEVC", "height": 2160}
    assert dd_app.picture_format(rep) == (False, None)


def test_the_themed_scrollbar():
    """The study's scrollbar: a pill sized to the view's share, at its place along the bar;
    wider and full brass under the pointer; dragging it, clicking beside it and the wheel over it
    ask its command what a ttk.Scrollbar would."""
    from disc_detective import theme as th
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        asked = []
        bar = th.ScrollBar(root, command=lambda *a: asked.append(a), bg=th.VELLUM_100)
        bar.place(x=0, y=0, width=th.px(16), height=400)
        root.update()
        bar.set(0.25, 0.5)
        start, n = bar._span()
        gap = th.px(bar.GAP)
        assert abs(n - round((400 - 2 * gap) * 0.25)) <= 1
        assert abs(start - (gap + round((400 - 2 * gap - n) * 0.25 / 0.75))) <= 1
        assert bar.get() == (0.25, 0.5)
        rest = bar._imgs.copy()
        bar._hover(True)                                     # under the pointer: the wider, brass one
        assert set(bar._imgs) - set(rest)
        assert max(k[0] for k in bar._imgs) == th.px(bar.WIDE)
        ev = lambda y, **kw: type("E", (), dict({"x": 3, "y": y}, **kw))()
        bar._press(ev(start + 5))                            # taken hold of, and dragged to the end
        bar._move(ev(400))
        assert asked[-1][0] == "moveto" and abs(asked[-1][1] - 0.75) < 0.01
        bar._release(ev(start + 5))
        bar._press(ev(2))                                    # above it: a page up
        assert asked[-1] == ("scroll", -1, "pages")
        bar._wheel(ev(0, delta=-120, num=None))              # the wheel: 3 rows down
        assert asked[-1] == ("scroll", 3, "units")
        bar.set(0.0, 1.0)                                    # everything in view: no thumb
        assert bar._span() is None and bar.itemcget(bar._thumb, "state") == "hidden"
    finally:
        root.destroy()


def test_a_menu_picture_shows_the_words_read_on_demand(tmp_path):
    """Edit titles' menu picture: the button's area as a gold dashed box, the rest dimmed; the
    words its name was read from outlined only while the pointer is on the gold box, or after a
    click on it (another click hides them). Nothing read: just the box, pointing or not."""
    from PIL import Image
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        path = str(tmp_path / "page.png")
        Image.new("RGB", (720, 480), (40, 60, 90)).save(path)
        v = dd_app.MenuPicture(root)
        # (only a button, a disc's own image of it: as it is, no box to point at)
        small = str(tmp_path / "button.png")
        Image.new("RGB", (120, 40), (40, 60, 90)).save(small)
        v.show("00051.mpls", {"image": small, "rect": [0, 0, 120, 40], "button": [0, 0, 120, 40], "text": "Pilot", "alone": True})
        root.update()
        assert v.photo.width() == 120 and "Pilot" in v.words.cget("text") and not v.photos
        # a name put right: the name as a link; pointed at or clicked, what it was read as
        v.show("00052.mpls", {"image": small, "rect": [0, 0, 120, 40], "button": [0, 0, 120, 40], "text": "Meville's Cactus",
                              "alone": True, "read_as": "Meville's Cactus", "name": "Neville's Cactus"})
        root.update()
        assert v.fixed.winfo_manager() and v.fixed.cget("text") == "Neville's Cactus"     # (bold, no quotes)
        assert v.fix_text == "Read as “Meville's Cactus”, corrected to “Neville's Cactus”"
        assert not v.fix_note.winfo_manager()
        v.fixed.event_generate("<Button-1>")
        assert v.fix_note.winfo_manager() and v.fix_note.cget("text") == v.fix_text + "."
        v.fixed.event_generate("<Button-1>")
        assert not v.fix_note.winfo_manager()
        v.show("Title 30", {"image": path, "rect": [186, 297, 291, 340], "button": [66, 275, 375, 364],
                            "text": "DELETED SCENES"})
        root.update()
        ev = lambda x, y: type("E", (), {"x": x, "y": y})()
        x0, y0, x1, y1 = v.hot
        on, off = ev((x0 + x1) / 2, (y0 + y1) / 2), ev(x0 - 5, y0 - 5)
        assert v.photo is v.photos[0]                              # (just the box)
        v._pointer(on)
        assert v.photo is v.photos[1]                              # pointing at it: the words too
        v._pointer(off)
        assert v.photo is v.photos[0]
        v._click(on)
        v._pointer(off)
        assert v.photo is v.photos[1]                              # clicked: they stay
        v._click(on)
        assert v.photo is v.photos[0]
        assert "point at it" in v.read.cget("text")
        v.show("Title 44", {"image": path, "rect": [385, 382, 622, 456], "button": [385, 382, 622, 456], "text": ""})
        v._pointer(ev(*v.hot[:2]))
        assert v.photo is v.photos[0] and "point at it" not in v.read.cget("text")
        # a setting on the same page pressed first (WALL-E's commentary "ON"): it's ringed and numbered on the picture
        # as it is, pointing or not, and the help says to press them in order; without one, nothing of the kind
        plain = {"image": path, "rect": [295, 274, 425, 287], "button": [222, 268, 471, 292], "text": "Garbage Airlock"}
        v.show("Title 83", plain)
        root.update()
        k = v.photos[0].width() / 720
        on_ring = (round(322 * k), round(206 * k))       # (where ON's ring goes, by its left edge: plain menu now)
        before, said_before = v.photos[0].get(*on_ring), "in order" in v.read.cget("text")
        v.show("Title 82", dict(plain, pressed=[{"rect": [322, 194, 350, 218]}]))
        root.update()
        assert "Press the numbered buttons in order" in v.read.cget("text") and not said_before
        near = [v.photos[0].get(on_ring[0] - d, on_ring[1]) for d in range(0, round(12 * k))]
        assert any(px != before for px in near) and v.photos[1].get(*on_ring) == v.photos[0].get(*on_ring)
    finally:
        root.destroy()


def test_a_menu_picture_shows_its_button_lit_as_the_disc_draws_it(tmp_path):
    """The Iron Giant's Deleted Scenes: the crawl drew each button lit from the disc's subpicture (a glow over its
    icon); the picture shows the title's button that way, the rest as it was. A highlight file gone: as before."""
    from PIL import Image
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        path, glow = str(tmp_path / "page.png"), str(tmp_path / "page_lit3.png")
        Image.new("RGB", (720, 480), (40, 60, 90)).save(path)
        hl = Image.new("RGBA", (720, 480), (0, 0, 0, 0))
        hl.paste((120, 140, 150, 255), (150, 210, 180, 250))
        hl.save(glow)
        v = dd_app.MenuPicture(root)
        pic = {"image": path, "rect": [190, 215, 280, 245], "button": [144, 207, 279, 255], "text": "Campfire"}
        v.show("Title 17", pic)
        root.update()
        k = v.photos[0].width() / 720
        icon = (round(165 * k), round(230 * k))
        before = v.photos[0].get(*icon)
        v.show("Title 17", dict(pic, highlight=glow))
        root.update()
        assert v.photos[0].get(*icon) != before and v.photos[0].get(*icon)[0] > before[0]
        v.show("Title 17", dict(pic, highlight=str(tmp_path / "gone.png")))
        root.update()
        assert v.photos[0].get(*icon) == before
    finally:
        root.destroy()


def test_a_menu_pictures_description_has_its_own_wrapped_line(tmp_path):
    """A title's description, read under its name (Order of the Phoenix's run long), shown on a line of its own under
    the name, wrapped, never on the name's line running off the window; none, no such line."""
    from PIL import Image
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        path = str(tmp_path / "page.png")
        Image.new("RGB", (720, 480), (40, 60, 90)).save(path)
        v = dd_app.MenuPicture(root)
        said = ("Director David Yates and Editor Mark Day show us what a difference a good edit makes and allow you "
                "to edit a scene.")
        v.show("00032.mpls", {"image": path, "rect": [400, 100, 600, 200], "button": [400, 100, 600, 200],
                              "text": "Harry Potter: The Magic of Editing", "description": said})
        root.update()
        assert v.words.cget("text") == "Harry Potter: The Magic of Editing"
        assert v.described.winfo_manager() and v.described.cget("text") == said and int(str(v.described.cget("wraplength"))) == 640
        v.show("00033.mpls", {"image": path, "rect": [400, 100, 600, 200], "button": [400, 100, 600, 200], "text": "Additional Scenes"})
        root.update()
        assert not v.described.winfo_manager()
    finally:
        root.destroy()


def test_edit_titles_puts_episodes_first_then_extras_as_the_menus_have_them():
    rows = {"Title 30": {"type": "Promo"},
            "Title 21": {"type": "Extra"},
            "Title 22": {"type": "DeletedScene", "season": "6", "episode": "9"},
            "Title 5": {"type": "Extra", "season": "6", "episode": "9"},
            "Title 40": {"type": "Extra"},
            "Title 16": {"type": "Episode", "season": "6", "episode": "12"},
            "Title 13": {"type": "Episode", "season": "6", "episode": "9"},
            "Title 2": {"type": "MainMovie"}}
    detected = {"Title 21": {"place": [3, 3]}, "Title 22": {"place": [3, 1, 2]}, "Title 5": {"place": [3, 4, 1]}}
    got = sorted(rows, key=lambda t: dd_app.found_order(t, rows[t], detected))
    assert got == ["Title 2", "Title 13", "Title 16", "Title 22", "Title 21", "Title 5", "Title 40", "Title 30"]
    # a film's extras and ads as its menus have them, whatever their numbers
    rows = {"Title 3": {"type": "Extra"}, "Title 9": {"type": "Trailer"}, "Title 4": {"type": "Promo"},
            "Title 8": {"type": "Promo"}, "Title 1": {"type": "MainMovie"}}
    detected = {"Title 3": {"place": [2, 5]}, "Title 9": {"place": [2, 1, 3]},
                "Title 8": {"place": [3, 1]}, "Title 4": {"place": [3, 2]}}
    got = sorted(rows, key=lambda t: dd_app.found_order(t, rows[t], detected))
    assert got == ["Title 1", "Title 3", "Title 9", "Title 8", "Title 4"]
    # by type first, wherever the menus have them: deleted scenes before extras
    rows = {"Title 5": {"type": "Extra"}, "Title 6": {"type": "DeletedScene"}, "Title 7": {"type": "DeletedScene"}}
    detected = {"Title 5": {"place": [1]}, "Title 6": {"place": [9, 2]}, "Title 7": {"place": [9, 1]}}
    got = sorted(rows, key=lambda t: dd_app.found_order(t, rows[t], detected))
    assert got == ["Title 7", "Title 6", "Title 5"]


def test_the_progress_bar_keeps_the_pictures_on_screen():
    """The brass progress bar's sliding run takes a new width each frame: its pictures' cache
    drops the least lately used past its size, never the trough on screen (emptied all at once,
    it blinked out every few seconds)."""
    from disc_detective import theme as th
    cache = {}
    for n in range(100):
        th._cached(cache, "trough", lambda: "trough")       # (used every frame)
        th._cached(cache, ("fill", n), lambda n=n: n)
        assert "trough" in cache and len(cache) <= 40
    assert ("fill", 99) in cache and ("fill", 0) not in cache


def test_the_menus_put_a_double_features_films_right():
    """Paired by length the wrong way round, the films' own menus put it right: the corrected
    pairing becomes the disc's answer. Already right, or headings unclear: nothing to do."""
    items = [{"title_id": "Title 2", "imdb_id": "tt0059221", "name": "The Ghost and Mr. Chicken"},
             {"title_id": "Title 1", "imdb_id": "tt0062190", "name": "The Reluctant Astronaut"}]
    rep = {"candidates": [{"kind": "collection", "name": "The Ghost and Mr. Chicken & The Reluctant Astronaut",
                           "score": 95, "items": items}]}
    found = {"features": [{"title": 1, "name": "The Ghost and Chicken"}, {"title": 2, "name": "RELUCTAT ASTRONAUT"}]}
    assert dd_app.films_by_menus(rep, found) ==         "The Ghost and Mr. Chicken & The Reluctant Astronaut {films:Title 1=tt0059221|Title 2=tt0062190}"
    items[0]["title_id"], items[1]["title_id"] = "Title 1", "Title 2"
    assert dd_app.films_by_menus(rep, found) is None
    assert dd_app.films_by_menus(rep, {"features": [{"title": 1, "name": ""}, {"title": 2, "name": ""}]}) is None


def test_a_discs_short_films_put_right_by_their_buttons():
    """Wallace & Gromit: three short films played off one Shorts page (no menu of their own), the
    answer a collection of them by release order: The Wrong Trousers on title 3, which the menu
    calls A Close Shave; its Wrong Trousers plays title 7 (title 6's twin). The buttons' names pair
    them, each title a film; the gadget shorts beside them (2 minutes) stay extras."""
    items = [{"title_id": "Title 2", "imdb_id": "tt0104361", "name": "Wallace & Gromit: A Grand Day Out", "runtime": 23},
             {"title_id": "Title 3", "imdb_id": "tt0108598", "name": "Wallace & Gromit: The Wrong Trousers", "runtime": 30},
             {"title_id": "Title 6", "imdb_id": "tt0112691", "name": "Wallace & Gromit: A Close Shave", "runtime": 31}]
    titles = [{"id": "Title %d" % n, "duration": d, "role": r} for n, d, r in
              ((1, 3392, "play-all"), (2, 1469, "feature"), (3, 1923, "feature"), (6, 1862, "feature"),
               (7, 1862, "duplicate"), (17, 106, "extra"))]
    titles[4]["note"] = "same video as Title 6"
    rep = {"candidates": [{"kind": "collection", "name": "Wallace & Gromit Collection", "score": 95, "items": items}],
           "titles": titles}
    found = {"feature": 1, "extras": [{"title": 2, "name": "A Grand Day Out"}, {"title": 3, "name": "Close Have"},
                                      {"title": 7, "name": "The Rong Trrousers"}, {"title": 17, "name": "The Soccamatic"}]}
    assert dd_app.films_by_menus(rep, found) == \
        "Wallace & Gromit Collection {films:Title 2=tt0104361|Title 3=tt0112691|Title 7=tt0108598}"
    labels = dd_app.detected_for(rep, found)
    assert [t for t, l in sorted(labels.items()) if l["type"] == "MainMovie"] == ["Title 2", "Title 3", "Title 7"]
    assert labels["Title 17"]["type"] == "Extra" and "Title 1" not in labels
    # not a collection's answer (a film, a TV disc): the menus' word as it was
    rep["candidates"][0]["kind"] = "movie"
    assert dd_app.short_films(rep, found) == {} and dd_app.films_by_menus(rep, found) is None


def test_the_scan_runs_the_discs_program(monkeypatch):
    """A DVD's scan runs its program (no VLC pressing anything): its menu data kept from before,
    else read off the disc and kept; its map on the scan. A Blu-ray, or a program that can't be
    read, leaves the scan as it was."""
    import types
    from disc_detective import menus
    kept, read = {}, []
    monkeypatch.setattr(menus, "saved_structure", lambda h, home=None, oldest=None: kept.get(h))
    monkeypatch.setattr(menus, "save_structure", lambda h, s, home=None: kept.__setitem__(h, s))
    monkeypatch.setattr(menus, "read_structure", lambda root, vlc, log=print: read.append(root) or {"vmgm": []})
    monkeypatch.setattr(menus, "_pages", lambda s: {})
    monkeypatch.setattr(menus, "find_vlc", lambda folder=None: None)
    pmap = {"plays": {7: [{"page": [7, 26, 1], "button": 4, "chapter": 1}]}, "chains": {}, "chained": [6], "opening": []}
    monkeypatch.setattr(menus, "program_map", lambda root, s: pmap)
    app = dd_scan.Scan()
    app.gone_check = lambda drive: (lambda *a: None)
    rep = {"format": "DVD", "content_hash": "A" * 32,
           "titles": [{"id": "Title 6", "role": "feature", "note": ""},
                      {"id": "Title 7", "role": "duplicate", "note": "same video as Title 6"}]}
    assert app.program_map("E:", rep) is pmap and read == ["E:"] and "A" * 32 in kept
    assert app.program_map("E:", rep) is pmap and read == ["E:"]        # (kept: not read again)
    app.program_seen(rep, pmap)
    assert [t["role"] for t in rep["titles"]] == ["duplicate", "feature"]
    assert app.program_map("E:", dict(rep, format="Blu-ray")) is None
    monkeypatch.setattr(menus, "program_map", lambda root, s: (_ for _ in ()).throw(OSError("no disc")))
    assert app.program_map("E:", rep) is None                            # (never fails the scan)


def test_enchanteds_titles_are_named_by_their_buttons_not_the_authors_notes(monkeypatch, tmp_path):
    """Enchanted (the user's, 2026-12-10): its streams.xml notes ("Lock Hair") are only a dictionary to put readings
    right by; its titles are named by their buttons' words ("A Lock Of Prince Edward's Hair"), saved as the menus'
    labels as any reader's are, a note's label an earlier scan saved put right by them. The scan hands the reader
    its read and a place for the button pictures."""
    import types
    from disc_detective import bdmenus, plan
    monkeypatch.setattr(bdmenus, "menu_project", lambda root: [])
    monkeypatch.setattr(bdmenus, "template_film", lambda root: ([], {}))
    monkeypatch.setattr(bdmenus, "wb_film", lambda root, read, crops, is_word=None: ([], {}))
    entries = [{"name": "FPL_MainFeature", "playlist": "00001.mpls", "fps": None, "seconds": None},
               {"name": "SF_DS_1", "playlist": "00008.mpls", "fps": None, "seconds": None},
               {"name": "SF_B_0", "playlist": "00002.mpls", "fps": None, "seconds": None}]
    given = []

    def streams(root, read=None, crops=None):
        given.append((callable(read), crops is not None))
        return entries, {"00008.mpls": "A Lock Of Prince Edward's Hair", "00002.mpls": "Bloopers"}
    monkeypatch.setattr(bdmenus, "streams_film", streams)
    monkeypatch.setattr(bdmenus, "project_pieces", lambda titles, labels: {})
    monkeypatch.setattr(bdmenus, "project_play_alls", lambda titles, entries: [])
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: types.SimpleNamespace(close=lambda: None))
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    h = "F7B687EB" + "0" * 24
    core.set_label(con, h, "00008.mpls", "Extra", "Lock Hair", source=core.LABEL_MENUS)      # (an earlier scan's)
    args = types.SimpleNamespace(library=con, imdb_dir=str(tmp_path))
    hit = {"titles": [{"source": "00001.mpls", "item": {"type": "MainMovie", "title": "Enchanted"}},
                      {"source": "00008.m2ts", "item": {"type": "DeletedScene", "title": "A Lock Of Prince Edward's Hair"}},
                      {"source": "00002.m2ts", "item": {"type": "Extra", "title": "Bloopers"}}]}
    rep = {"format": "Blu-ray", "content_hash": h, "kind": "movie", "candidates": [], "best_guess": "Enchanted (2007)",
           "discdb": {"hit": hit}, "labels": core.get_labels(con, h),
           "titles": [{"id": "00001.mpls", "role": "feature", "duration": 7113, "clip_list": "00001"},
                      {"id": "00008.mpls", "role": "extra", "duration": 90, "clip_list": "00008"},
                      {"id": "00002.mpls", "role": "extra", "duration": 200, "clip_list": "00002"}]}
    dd_scan.Scan().bd_menus("E:\\", args, rep)
    assert given == [(True, True)]          # (the scan hands the reader its OCR and a place for button pictures)
    saved = core.get_labels(con, h)
    assert saved["00008.mpls"]["title"] == "A Lock Of Prince Edward's Hair"     # (the note's label put right)
    names = plan.all_labels(rep)
    assert names["00008.mpls"]["title"] == "A Lock Of Prince Edward's Hair"
    assert names["00002.mpls"]["title"] == "Bloopers" and not rep.get("staked_out")
    con.close()


def test_a_blu_rays_menus_own_words_are_saved_as_known(monkeypatch, tmp_path):
    """Muppets from Space's Blu-ray: a title named by its menu button's own words (its code),
    linked to its playlist by the menu project, is known: saved as your labels are (TheDiscDB's
    submission takes them too), nothing to confirm. What rests on a judgement (an ad by its
    frame rate, a project's shorthand) waits for you; a title you'd labelled stays yours."""
    import types
    from disc_detective import bdmenus
    monkeypatch.setattr(bdmenus, "menu_project", lambda root: [{"name": "x", "playlist": "p", "fps": 1, "seconds": 1}])
    monkeypatch.setattr(bdmenus, "project_film", lambda root, entries: (entries, {}))
    monkeypatch.setattr(bdmenus, "project_pieces", lambda titles, labels: {})
    monkeypatch.setattr(bdmenus, "project_play_alls", lambda titles, entries: [])
    labels = {"00004.mpls": {"type": "MainMovie", "title": None, "exact": True},
              "00745.mpls": {"type": "Extra", "title": "Cardshark Serenade", "exact": True},
              "00751.mpls": {"type": "Extra", "title": "Eyes Wide Shut", "exact": True},
              "00802.mpls": {"type": "Promo", "title": "Previews - Smurfs"},
              "00002.mpls": {"type": "Extra", "title": "Easter Egg", "exact": False},
              "00803.mpls": {"type": "Promo", "title": "Previews"}}
    monkeypatch.setattr(bdmenus, "project_labels", lambda *a, **k: dict(labels))
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: types.SimpleNamespace(close=lambda: None))
    con = core.library_open(str(tmp_path / "lib.sqlite"))
    h = "D8A7ED9A" + "0" * 24
    core.set_label(con, h, "00751.mpls", "Extra", "Eyes Wide Shut (mine)")            # yours: stays
    args = types.SimpleNamespace(library=con, imdb_dir=str(tmp_path))
    rep = {"format": "Blu-ray", "content_hash": h, "kind": "movie", "candidates": [],
           "labels": core.get_labels(con, h), "titles": [{"id": k, "role": "extra"} for k in labels]}
    rep["titles"][-1].update(role="duplicate", note="same video as 00802.mpls")
    dd_scan.Scan().bd_menus("E:\\", args, rep)
    saved = core.get_labels(con, h)
    assert sorted(saved) == ["00004.mpls", "00745.mpls", "00751.mpls"]
    assert saved["00745.mpls"]["title"] == "Cardshark Serenade" and saved["00751.mpls"]["title"] == "Eyes Wide Shut (mine)"
    assert rep["labels"] == saved and rep["staked_out"]            # (the ad and the shorthand wait for you)
    assert {k for k in rep["detected"] if k not in saved} == {"00802.mpls", "00002.mpls"}
    # (a copy the scan knows -- the same video as another title, Finding Nemo's 277 of 274 -- a copy still, its
    # menus' uncertain word not waiting for you)
    assert "00803.mpls" not in rep["detected"]


def test_a_menu_projects_whole_or_its_pieces_whichever_has_buttons(monkeypatch, tmp_path):
    """A Sony menu project naming a whole and its pieces: the pieces with no button words of their own
    (Muppets from Space's "This Elevator 1, 2, 3") set aside for the whole; each with its button's
    words, each its own and the whole their Play All."""
    import types
    from disc_detective import bdmenus
    monkeypatch.setattr(bdmenus, "menu_project", lambda root: [{"name": "x", "playlist": "p", "fps": 1, "seconds": 1}])
    monkeypatch.setattr(bdmenus, "project_film", lambda root, entries: (entries, {}))
    monkeypatch.setattr(bdmenus, "project_play_alls", lambda titles, entries: [])
    monkeypatch.setattr(core, "imdb_open", lambda *a, **k: types.SimpleNamespace(close=lambda: None))
    t = lambda pid, clips, secs: {"id": pid, "clip_list": clips, "duration": secs, "role": "junk"}

    def run(exact):
        labels = {"00746.mpls": {"type": "Extra", "title": "This Elevator", "exact": True},
                  "00809.mpls": {"type": "Extra", "title": "This Elevator 1", "exact": exact},
                  "00808.mpls": {"type": "Extra", "title": "This Elevator 2", "exact": exact}}
        monkeypatch.setattr(bdmenus, "project_labels", lambda *a, **k: dict(labels))
        rep = {"format": "Blu-ray", "content_hash": "D" * 32, "kind": "movie", "candidates": [], "labels": {},
               "titles": [t("00746.mpls", "00554,00553", 26.1), t("00809.mpls", "00554", 11.2), t("00808.mpls", "00553", 14.9)]}
        con = core.library_open(str(tmp_path / ("lib%d.sqlite" % exact)))
        with con:
            for x in rep["titles"]:
                con.execute("INSERT INTO titles (hash, title_id, role, duration) VALUES (?,?,?,?)",
                            (rep["content_hash"], x["id"], x["role"], x["duration"]))
        args = types.SimpleNamespace(library=con, imdb_dir=str(tmp_path))
        dd_scan.Scan().bd_menus("E:\\", args, rep)
        stored = dict(con.execute("SELECT title_id, role FROM titles").fetchall())
        assert stored == {x["id"]: x["role"] for x in rep["titles"]}      # (in your case files too)
        return {x["id"]: x["role"] for x in rep["titles"]}, set(rep["detected"])
    roles, named = run(False)
    assert roles["00809.mpls"] == roles["00808.mpls"] == "segment" and named == {"00746.mpls"}
    roles, named = run(True)
    assert roles["00746.mpls"] == "play-all" and named == {"00809.mpls", "00808.mpls"}


def test_a_menus_play_alls_put_the_scan_right():
    """Wallace & Gromit's Play Alls, as their pages have them: the Shorts' title 1 holds 2 and 3
    (the disc goes on to 7's twin after it), so it plays 2, 3 and 7; the Cracking Contraptions'
    title 16, taken for an extra (its pieces not lining up with its parts'), plays its page's
    titles, as long as they are together. Not where the menus and the scan disagree."""
    from disc_detective import menus
    btn = lambda n, text, title, secs: {"n": n, "rect": [0, 0, 50, 20], "text": text,
                                        "plays": {"title": title, "chapter": 1, "seconds": secs}}
    page = lambda n, buttons: {"domain": 7, "page": n, "program": 1, "heading": "", "route": [], "buttons": buttons}
    out = {"pages": [page(26, [btn(1, "Play All", 1, 3392), btn(2, "A Grand Day Out", 2, 1469),
                               btn(3, "Close Shave", 3, 1923), btn(4, "The Wrong Trousers", 7, 1862)]),
                     page(33, [btn(1, "Play All", 16, 1429)] + [btn(n, "Gadget %d" % n, 15 + n, 140) for n in (2, 3, 4)])],
           "chapters": {}, "reader": "rapidocr"}
    found = menus.menu_titles(out)
    assert found["play_all_parts"] == {1: [2, 3, 7], 16: [17, 18, 19]}
    titles = [{"id": "Title %d" % n, "duration": d, "role": r, "note": note} for n, d, r, note in
              ((1, 3392, "play-all", "plays Title 2, Title 3"), (2, 1469, "feature", ""), (3, 1923, "feature", ""),
               (7, 1862, "duplicate", "same video as Title 6"), (16, 425, "extra", "episode-length"),
               (17, 140, "junk", ""), (18, 140, "extra", ""), (19, 140, "extra", ""))]
    dd_scan.menu_play_alls(titles, found)
    assert [(t["role"], t["note"]) for t in titles if t["id"] in ("Title 1", "Title 16")] == \
        [("play-all", "plays Title 2, Title 3, Title 7"), ("play-all", "plays Title 17, Title 18, Title 19")]
    # a Play All whose page leaves out a title the scan saw in it, or not as long as its page's: as it was
    titles[4].update(role="extra", duration=900, note="episode-length")
    titles[0]["note"] = "plays Title 2, Title 5"
    dd_scan.menu_play_alls(titles, found)
    assert titles[0]["note"] == "plays Title 2, Title 5" and titles[4]["role"] == "extra"


def test_a_double_features_extras_rip_with_their_own_film():
    """The Shakiest Gun in the West's trailer sits on its own menu: it rips into that film's
    folder, not the first film's. Kept in your answer ({extras:...}), so it holds next time."""
    items = [{"title_id": "Title 1", "imdb_id": "tt0064606", "name": "The Love God?", "year": 1969},
             {"title_id": "Title 2", "imdb_id": "tt0063591", "name": "The Shakiest Gun in the West", "year": 1968}]
    truth = core.truth_for_collection("The Love God? & The Shakiest Gun in the West",
                                      [("Title 1", "tt0064606"), ("Title 2", "tt0063591")], {"Title 3": "tt0063591"})
    assert truth.endswith("{extras:Title 3=tt0063591}")
    assert core.parse_truth(truth)["extras"] == {"Title 3": "tt0063591"}
    assert core.strip_tags(truth) == "The Love God? & The Shakiest Gun in the West"
    cand = {"kind": "collection", "name": "The Love God? & The Shakiest Gun in the West", "score": 100,
            "items": items, "extras": {"Title 3": "tt0063591"}}
    rep = {"format": "DVD", "content_hash": "1" * 32, "discdb": {"hit": None}, "candidates": [cand],
           "plex_names": [], "titles": [{"id": "Title 1", "role": "feature", "duration": 6033},
                                        {"id": "Title 2", "role": "feature", "duration": 6158},
                                        {"id": "Title 3", "role": "extra", "duration": 156},
                                        {"id": "Title 4", "role": "extra", "duration": 90}]}
    plan = {p["title_id"]: p["dest"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), True)}
    assert plan["Title 3"].startswith("The Shakiest Gun in the West (1968) {imdb-tt0063591}/")
    assert plan["Title 4"].startswith("The Love God (1969) {imdb-tt0064606}/") or         plan["Title 4"].startswith("The Love God? (1969)")                  # (unknown: the first film's)
    # Detect titles on a disc you've answered for: the trailer's film, found on its menu, is kept
    cand.pop("extras")
    rep["personal_hit"] = {"truth": "x"}
    found = {"features": [{"title": 1, "name": "The Love God"}, {"title": 2, "name": "The Shakiest Gun in the West"}],
             "extras": [{"title": 3, "name": "Trailer", "film": 2}]}
    assert dd_app.films_by_menus(rep, found) == truth
    cand["extras"] = {"Title 3": "tt0063591"}
    assert dd_app.films_by_menus(rep, found) is None                     # nothing new


def test_each_labelled_film_rips_to_its_own_folder_and_edition():
    """Your labels on a double feature's films drop the scan's names for them: each still rips
    into its own film's folder (Rush Hour 2 isn't Rush Hour). A film's cuts you named ("Signature
    Edition", "Original Edition": The Iron Giant) are its Plex editions; a label naming the film
    itself isn't one."""
    items = [{"title_id": "Title 3", "imdb_id": "tt0120812", "name": "Rush Hour", "year": 1998},
             {"title_id": "Title 5", "imdb_id": "tt0266915", "name": "Rush Hour 2", "year": 2001}]
    rep = {"format": "DVD", "content_hash": "2" * 32, "discdb": {"hit": None}, "plex_names": [],
           "candidates": [{"kind": "collection", "name": "Rush Hour & Rush Hour 2", "score": 100, "items": items}],
           "labels": {"Title 3": {"type": "MainMovie", "title": "Rush Hour"},
                      "Title 5": {"type": "MainMovie", "title": "Rush Hour 2"}},
           "titles": [{"id": "Title 3", "role": "feature", "duration": 5862},
                      {"id": "Title 5", "role": "feature", "duration": 5396}]}
    plan = {p["title_id"]: p["dest"] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)}
    assert plan == {"Title 3": "Rush Hour (1998) {imdb-tt0120812}/Rush Hour (1998).mkv",
                    "Title 5": "Rush Hour 2 (2001) {imdb-tt0266915}/Rush Hour 2 (2001).mkv"}
    rep.update(candidates=[{"kind": "movie", "name": "The Iron Giant", "year": 1999, "imdb_id": "tt0129167", "score": 100}],
               labels={"Title 1": {"type": "MainMovie", "title": "Signature Edition"},
                       "Title 2": {"type": "MainMovie", "title": "Original Edition"}},
               titles=[{"id": "Title 1", "role": "feature", "duration": 5372},
                       {"id": "Title 2", "role": "feature", "duration": 5176}])
    plan = {p["title_id"]: p["dest"].split("/")[-1] for p in dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)}
    assert plan == {"Title 1": "The Iron Giant (1999) {edition-Signature Edition}.mkv",
                    "Title 2": "The Iron Giant (1999) {edition-Original Edition}.mkv"}
    rep["labels"]["Title 1"]["title"] = "The Iron Giant"
    assert dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)[0]["dest"].endswith("/The Iron Giant (1999).mkv")


def test_a_labels_part_follows_its_edition():
    """LotR UK extended part 1 (2026-12-23), labelled "Extended Edition - pt1": the part is no piece of the edition's
    name; it goes after the edition, Plex's order, so the two discs stack as one edition. Braces typed in a label
    aren't doubled. A label naming the film itself keeps the scan's part (the dialogue's), with no edition."""
    lotr = {"kind": "movie", "name": "The Lord of the Rings: The Fellowship of the Ring", "year": 2001,
            "imdb_id": "tt0120737", "score": 100}
    film = "The Lord of the Rings - The Fellowship of the Ring (2001)"
    rep = {"format": "Blu-ray", "content_hash": "3" * 32, "discdb": {"hit": None}, "candidates": [lotr],
           "plex_names": [], "scan_plex_names": ["00100.mpls      -> %s {imdb-tt0120737}/%s - pt1.mkv" % (film, film)],
           "labels": {"00100.mpls": {"type": "MainMovie", "title": "Extended Edition - pt1"}},
           "titles": [{"id": "00100.mpls", "role": "feature", "duration": 6600}]}
    dest = lambda: dd_app.plan_rip(rep, dd_app.preview_titles(rep), False)[0]["dest"].split("/")[-1]
    assert dest() == film + " {edition-Extended Edition} - pt1.mkv"
    rep["labels"]["00100.mpls"]["title"] = "{edition-Extended Edition}"
    assert dest() == film + " {edition-Extended Edition} - pt1.mkv"
    rep["labels"]["00100.mpls"]["title"] = "Extended Edition - part 2"      # (any way of writing it: Plex's on rip)
    assert dest() == film + " {edition-Extended Edition} - pt2.mkv"
    rep["labels"]["00100.mpls"]["title"] = "The Lord of the Rings: The Fellowship of the Ring"
    assert dest() == film + " - pt1.mkv"
    # a film whose own name ends in a part: that's its name, no part of a disc
    hp = "Harry Potter and the Deathly Hallows - Part 1 (2010)"
    rep.update(candidates=[{"kind": "movie", "name": "Harry Potter and the Deathly Hallows: Part 1", "year": 2010,
                            "imdb_id": "tt0926084", "score": 100}], scan_plex_names=[],
               labels={"00100.mpls": {"type": "MainMovie", "title": "Harry Potter and the Deathly Hallows: Part 1"}})
    assert dest() == hp + ".mkv"


def test_a_shows_long_episodes_are_no_second_film():
    """Merlin (1998)'s two 91-minute parts were counted apart while the disc still looked like a film; the disc is
    a show's, so no second film is looked for or reported ("a second feature we couldn't name")."""
    film = {"kind": "movie", "name": "In the Navy", "score": 99, "imdb_id": "tt1"}
    rep = {"format": "DVD", "status": "probable: ...", "films_apart": 2, "candidates": [film], "discdb": {"hit": None}}
    assert dd_scan.Scan.more_films(rep)
    show = dict(rep, kind="tv", candidates=[dict(film, kind="tv", name="Merlin", imdb_id="tt0130414")])
    assert not dd_scan.Scan.more_films(show)


def test_a_guess_for_a_disc_of_two_films_asks_the_menus(gui, monkeypatch):
    """Abbott and Costello: the label names the pair, so a guess at one of their films; the disc
    has two films' worth of video. Its menus are read and the disc looked at again: kept when
    that makes it the two films, else the guess stands. A sure match is asked about too (In the
    Navy, sure, with Hold That Ghost beside it): it stands unless the menus make it two films, and
    then you're told there seems to be another film. Your answer isn't second-guessed; nor are
    cuts of one film (one film's video)."""
    from disc_detective import menus
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(menus, "find_vlc", lambda d=None: "vlc")
    read = []
    monkeypatch.setattr(menus, "menu_phrases", lambda drive, vlc, h, log=None, is_word=None: read.append(h) or ["OneNight TROPICS"])
    film = {"kind": "movie", "name": "Abbott and Costello Meet Frankenstein", "score": 84, "imdb_id": "tt1"}
    rep = {"format": "DVD", "content_hash": "E00F", "status": "best guess: ...", "films_apart": 2,
           "candidates": [film, dict(film, name="Hollywood", score=80.6, imdb_id="tt2")], "discdb": {"hit": None}}
    pair = {"kind": "collection", "name": "One Night in the Tropics & Buck Privates", "score": 95, "items": []}
    args = SimpleNamespace()
    witness = scanner_of(app).menus_witness
    monkeypatch.setattr(core, "identify", lambda drive, args: {"candidates": [pair], "status": "best guess: x"})
    assert witness("E:\\", args, rep)["candidates"][0] is pair and read == ["E00F"]
    monkeypatch.setattr(core, "identify", lambda drive, args: {"candidates": rep["candidates"], "status": "best guess: x"})
    got = witness("E:\\", args, rep)
    assert got is rep and got["more_films"]                                       # nothing better: the guess stands
    read.clear()
    sure = dict(rep, candidates=[dict(film, score=99)])
    got = witness("E:\\", args, sure)
    assert got is sure and read == ["E00F"] and got["more_films"]                 # asked; it stands, another film?
    monkeypatch.setattr(core, "identify", lambda drive, args: {"candidates": [pair], "status": "best guess: x"})
    assert witness("E:\\", args, dict(sure))["candidates"][0] is pair  # the menus make it two films
    read.clear()
    mine = dict(sure, personal_hit={"truth": "In the Navy (1941)"})
    mine.pop("more_films")
    assert witness("E:\\", args, mine) is mine and not read and not mine.get("more_films")
    one = dict(rep, films_apart=1)
    one.pop("more_films")
    assert witness("E:\\", args, one) is one and not read and not one.get("more_films")   # cuts
    # Detect titles finds two films on a disc named as one: it's identified again, from the menus
    scans = []
    monkeypatch.setattr(app, "scan", lambda: scans.append(app._menus_again))
    app.rep = sure
    app.detect_done(sure, {"feature": 2, "features": [{"title": 1, "name": "IN THE NAVY"}, {"title": 2, "name": ""}],
                           "extras": [], "promos": []}, None)
    assert scans == ["E00F"]


def test_a_drive_that_doesnt_answer(gui, monkeypatch):
    """A USB drive stuck after a read: Windows lists it, but asking it anything waits. The app
    opens without waiting on it; the drive shows "Drive not ready", greyed out, Scan with it; it's
    asked again now and then, and once it answers it's back, its disc named."""
    import threading
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    monkeypatch.setattr(dd_app.App, "DRIVE_WAIT", 0.2)
    monkeypatch.setattr(dd_app.App, "DRIVE_RECHECK", 100)
    monkeypatch.setattr(dd_drives, "optical_drives", lambda: ["E:\\"])
    monkeypatch.setattr(core, "volume_label", lambda d: "ABBOTT_AND_COSTELLO")
    stuck, asked = threading.Event(), []
    real = os.path.isdir

    def isdir(p):
        if p == "E:\\":
            asked.append(p)
            stuck.wait(10)
            return True
        return real(p)
    monkeypatch.setattr(os.path, "isdir", isdir)
    try:
        t0 = time.time()
        app = dd_app.App(root)
        assert time.time() - t0 < 2                                  # opened without waiting on it
        assert pump(lambda: app.drive_busy(), 5)
        assert str(app.scan_btn.cget("state")) == "disabled" and "Drive not ready" in app.drive_btn.cget("text")
        assert app.drive_light() == "busy"                          # red
        m = app.drive_menu
        assert m.entrycget(0, "label").endswith("Drive not ready") and m.entrycget(0, "state") == "disabled"
        app.scan()                                                   # (Scan anyway: it says to wait)
        assert "isn't ready" in app.status.cget("text")
        pump(lambda: False, 0.5)
        assert len(asked) == 1                                       # still stuck: not asked again on top
        stuck.set()
        assert pump(lambda: app._drive_state.get("E:\\") == ("ready", "ABBOTT_AND_COSTELLO"), 5)
        assert str(app.scan_btn.cget("state")) == "normal" and "Drive not ready" not in app.drive_btn.cget("text")
        assert m.entrycget(0, "label").endswith("ABBOTT_AND_COSTELLO")
        assert app.drive_light() == "ready"                         # green: a disc in it, free
        app.set_busy(True)                                           # the app reads it: gold, breathing
        assert app.drive_light() == "reading" and app._drive_pulse
        shown = set()
        pump(lambda: shown.add(str(app.drive_btn.cget("image"))) and False, 1)
        assert len(shown) > 2                                        # (its shades in turn)
        app.set_busy(False)
        assert app.drive_light() == "ready" and not app._drive_pulse
    finally:
        stuck.set()


def test_drive_names_are_kept(gui, monkeypatch):
    """Each drive's make and model, once found, is kept: the next start shows it at once, whether
    or not the drives (or Windows' device inventory) answer then; a drive found since is added."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    monkeypatch.setattr(dd_app.App, "check_drives", lambda self, drives: None)
    monkeypatch.setattr(dd_drives, "optical_drives", lambda: ["E:\\"])
    dd_app.save_settings({"drive_models": {"E:": "PIONEER BD-RW BDR-XD07U"}})     # (found last time)
    monkeypatch.setattr(dd_drives, "drive_models", lambda drives=None: {})          # nothing answers now
    app = dd_app.App(root)
    assert "PIONEER BD-RW BDR-XD07U" in app.drive_btn.cget("text")
    app._drive_models_found({"D:": "HL-DT-ST BD-RE BU40N"})
    assert dd_app.load_settings()["drive_models"] == {"E:": "PIONEER BD-RW BDR-XD07U", "D:": "HL-DT-ST BD-RE BU40N"}


def navy_and_ghost(first="Title 1"):
    """In the Navy and Hold That Ghost, paired by length, In the Navy as first (a title id)."""
    other = "Title 2" if first == "Title 1" else "Title 1"
    items = [{"title_id": first, "imdb_id": "tt0033754", "name": "In the Navy", "year": 1941},
             {"title_id": other, "imdb_id": "tt0033723", "name": "Hold That Ghost", "year": 1941}]
    items.sort(key=lambda it: it["title_id"])
    return {"content_hash": "05CBCD4B" + "0" * 24, "format": "DVD", "kind": "collection", "labels": {},
            "titles": [{"id": "Title 1", "role": "feature", "duration": 5130}, {"id": "Title 2", "role": "feature", "duration": 5154},
                       {"id": "Title 3", "role": "extra", "duration": 98}, {"id": "Title 4", "role": "extra", "duration": 188}],
            "candidates": [{"kind": "collection", "name": " & ".join(it["name"] for it in items), "score": 95,
                            "items": items}],
            "menu_found": {"features": [{"title": 1, "name": "BUD ABBOTT LOU COSTELLO IN THE NAVY"},
                                        {"title": 2, "name": "BUD ABBOTT LOU COSTELLO"}],
                           "extras": [{"title": 3, "name": "Theatrical Trailer", "film": 2},
                                      {"title": 4, "name": "Theatrical Trailer", "film": 1}]}}


def test_a_double_features_name_follows_its_films_order():
    """Paired the wrong way round by length, put right by the films' menus: a name made of the
    films' names follows them ("Hold That Ghost & In the Navy" becomes "In the Navy & Hold That
    Ghost"); a name you gave it stays."""
    rep = navy_and_ghost(first="Title 2")
    assert rep["candidates"][0]["name"] == "Hold That Ghost & In the Navy"
    truth = dd_app.films_by_menus(rep, rep["menu_found"])
    assert truth.startswith("In the Navy & Hold That Ghost {films:Title 1=tt0033754|Title 2=tt0033723}")
    rep["candidates"][0]["name"] = "Abbott and Costello Double Feature"
    assert dd_app.films_by_menus(rep, rep["menu_found"]).startswith("Abbott and Costello Double Feature {films:")


def test_edit_titles_shows_each_films_extras_and_follows_a_rescan(gui, monkeypatch):
    """Edit titles on a double feature: each extra says whose film it is, under FILM (its film's
    menu; no choosing); a film corrected here, its extras go with it (they're its title's); films
    swapped here, a name made of theirs follows; rescanned while open (Detect titles put the films
    right), it shows the disc as the new scan has it."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.extras.set(True)                     # (extras in the lists, as they are when ripped)
    rep = navy_and_ghost(first="Title 2")
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Abbott and Costello", rep=rep)
    words = lambda tid: [w.cget("text") for w in d.film_cells[tid].winfo_children()]
    # the extras' films, as their menus say: title 3's on title 2's film's menu (In the Navy, here)
    assert words("Title 3") == ["In the Navy"] and words("Title 4") == ["Hold That Ghost"]
    # Detect titles run with the window open: the extras' films as it says, then and there
    rep["menu_found"]["extras"][0]["film"] = 1                  # (title 3 now on title 1's film's menu)
    d.detected()
    assert words("Title 3") == ["Hold That Ghost"]
    rep["menu_found"]["extras"][0]["film"] = 2
    d.detected()
    assert d.coll_name.get() == "Hold That Ghost & In the Navy"
    # title 2's film corrected: its extra (title 3, on its menu) goes with the film it is now
    saved_was = dict(d.films["Title 2"])
    d.set_film("Title 2", {"imdb_id": "tt0036004", "name": "Hit the Ice", "year": 1943})
    assert words("Title 3") == ["Hit the Ice"] and words("Title 4") == ["Hold That Ghost"]
    assert "{extras:Title 3=tt0036004|Title 4=tt0033723}" in d.films_answer()
    d.set_film("Title 2", saved_was)
    d.coll_name.set("Hold That Ghost & In the Navy")
    d.set_film("Title 1", d.films["Title 2"])                       # swapped by hand
    assert d.coll_name.get() == "In the Navy & Hold That Ghost"
    d.coll_name.set("Bud and Lou")                                  # named by you: kept from now on
    d.set_film("Title 1", d.films["Title 2"])
    assert d.coll_name.get() == "Bud and Lou"
    app.rep = rep
    fixed = navy_and_ghost(first="Title 1")
    app.titles_dialog = d
    d.rescanned(fixed)
    assert d.films["Title 1"]["name"] == "In the Navy" and d.coll_name.get() == "In the Navy & Hold That Ghost"
    assert words("Title 1")[0].startswith("In the Navy") and words("Title 4") == ["In the Navy"]
    d.close()


def test_a_cleared_row_takes_a_rescans_word_before_saving(gui, monkeypatch, tmp_path):
    """Toy Story 2's 00307: a label cleared in Edit titles, the disc rescanned with it open -- the row stayed blank
    until saved and reopened. Now an emptied row takes the scan's word (the menus', not the label cleared) then and
    there, saved on Save; a row you typed in keeps your words."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "7" * 32, "format": "Blu-ray", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "00800.mpls", "role": "feature", "duration": 6000},
                      {"id": "00307.mpls", "role": "extra", "duration": 600},
                      {"id": "00308.mpls", "role": "extra", "duration": 600}],
           "labels": {"00307.mpls": {"type": "Extra", "title": "Celebrating Our Friend Joe Ranft"},
                      "00308.mpls": {"type": "Extra", "title": "Old Name"}},
           "detected": {"00307.mpls": {"type": "Extra", "title": "Celebrating Our Friend Joe RanFt", "note": "from the menus"},
                        "00308.mpls": {"type": "Extra", "title": "Menu Name", "note": "from the menus"}}}
    app.rep = rep
    app.extras.set(True)
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert d.state["00307.mpls"]["title"] == "Celebrating Our Friend Joe Ranft"
    d.clear_row("00307.mpls")
    d.vars["00308.mpls"]["title"].set("Typed Here")
    d.rescanned(dict(rep))
    assert (d.state["00307.mpls"]["type"], d.state["00307.mpls"]["title"]) == ("Extra", "Celebrating Our Friend Joe RanFt")
    assert d.vars["00307.mpls"]["title"].get() == "Celebrating Our Friend Joe RanFt"
    assert d.state["00308.mpls"]["title"] == "Typed Here"                  # (typed in: yours, kept)
    assert d.changed("00307.mpls")                                         # (saved on Save, the label cleared going)
    d.close(ask=False)


def test_a_menus_label_read_better_shows_at_once(gui, monkeypatch, tmp_path):
    """Thor: Ragnarok's 00713: a name the menus' files gave (saved as theirs, LABEL_MENUS), read better by Detect
    titles with Edit titles open -- the row kept the old reading ("GrandmasteR and ToPaz") until cleared by hand:
    the dialog still held the labels it opened with, Detect titles having put new ones on the case. Now the row
    follows the new reading, a rescan's too; one you typed stays."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    old = {"type": "DeletedScene", "title": "GrandmasteR and ToPaz", "source": "menus"}
    rep = {"content_hash": "7" * 32, "format": "Blu-ray", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "00800.mpls", "role": "feature", "duration": 6000},
                      {"id": "00713.mpls", "role": "extra", "duration": 600},
                      {"id": "00714.mpls", "role": "extra", "duration": 600}],
           "labels": {"00713.mpls": old, "00714.mpls": {"type": "DeletedScene", "title": "Mine"}},
           "detected": {"00713.mpls": dict(old, exact=True, note="from the menus")}}
    app.rep = rep
    app.extras.set(True)
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert d.state["00713.mpls"]["title"] == "GrandmasteR and ToPaz"
    new = dict(old, title="Grandmaster and Topaz")
    # (as Detect titles' answer from the disc's files puts it on the case: new labels, then the dialog told)
    rep["labels"] = {"00713.mpls": new, "00714.mpls": rep["labels"]["00714.mpls"]}
    rep["detected"] = {"00713.mpls": dict(new, exact=True, note="from the menus")}
    d.detected()
    assert d.state["00713.mpls"]["title"] == "Grandmaster and Topaz"
    assert d.state["00714.mpls"]["title"] == "Mine"
    newer = dict(old, title="Grandmaster & Topaz")                         # (and a rescan's, as before)
    d.rescanned(dict(rep, labels={"00713.mpls": newer, "00714.mpls": rep["labels"]["00714.mpls"]}))
    assert d.state["00713.mpls"]["title"] == "Grandmaster & Topaz"
    d.close(ask=False)


def test_a_rescan_keeps_what_the_menus_said(gui, monkeypatch, tmp_path):
    """Detect titles before confirming: it puts the films in order and the disc is looked at
    again; a scan clears the desk first, but what the menus found (the extras, their films, the
    menu pictures) carries over to the new case."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(app, "run_bg", lambda fn, *a: None)        # (the scan itself: below)
    app.source.set(str(tmp_path))
    before = navy_and_ghost(first="Title 2")
    app.rep = before
    app.scan()
    assert app.rep is None
    after = navy_and_ghost(first="Title 1")
    after.pop("menu_found")
    app.scan_done(after, None)
    assert app.rep is after and after["menu_found"] is before["menu_found"]
    assert after["detected"]["Title 4"]["type"] == "Trailer"            # the menus' extras, labelled


def test_detect_titles_during_the_scan(gui, monkeypatch):
    """Settings > Disc: Detect titles during a scan. "When the film isn't certain": a guess
    (or nothing named, or a second feature unnamed), not a sure film, yours or TheDiscDB's.
    "Every disc whose titles aren't known": a sure film too, unless TheDiscDB or your labels name
    its titles. The stakeout's pictures then help name the disc; its titles are named for the film
    the scan settles on, and wait for you in Edit titles."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.extras.set(True)                     # (extras in the lists, as they are when ripped)
    film = {"kind": "movie", "name": "Keep 'Em Flying", "score": 99, "imdb_id": "tt0033781"}
    sure = {"format": "DVD", "kind": "movie", "path": "E:\\", "content_hash": "676F", "status": "probable: x",
            "candidates": [film], "discdb": {"hit": None}, "labels": {}, "films_apart": 1}
    guess = dict(sure, status="best guess: x", candidates=[dict(film, score=70), dict(film, imdb_id="tt2", score=66)])
    ask = lambda rep: scanner_of(app).stakeout_in_scan(rep, "vlc")       # (a scan's options: the settings as it began)
    assert not ask(guess)                                                # Detect titles is off
    app.settings.update(menu_detect=True, detect_in_scan="weak")
    assert ask(guess) and not ask(sure) and not ask(dict(guess, personal_hit={"truth": "x"}))
    assert not ask(dict(guess, format="Blu-ray"))                       # (DVDs only, for now)
    app.settings["detect_in_scan"] = "unknown"
    assert ask(sure) and not ask(dict(sure, labels={"Title 1": {"type": "MainMovie"}}))
    assert not ask(dict(sure, discdb={"hit": {"titles": [{"source": "01"}]}}))
    app.settings["detect_in_scan"] = "never"
    assert not ask(guess)
    # the scan with it: the stakeout's pictures read for the name, its titles named for that film
    app.settings["detect_in_scan"] = "weak"
    from disc_detective import menus
    monkeypatch.setattr(menus, "find_vlc", lambda d=None: "vlc")
    scanner = scanner_of(app)
    calls = []
    raw = {"found": {"feature": 1, "extras": [], "promos": []}, "pages": [], "suspects": 2}
    monkeypatch.setattr(scanner, "stakeout", lambda rep, vlc: calls.append("stakeout") or raw)
    monkeypatch.setattr(scanner, "menus_witness", lambda drive, args, rep, staked=False: calls.append(("read", staked)) or rep)
    monkeypatch.setattr(scanner, "name_titles", lambda r, rep: dict(r["found"], named_for=rep["candidates"][0]["name"]))
    got = scanner.menus("E:\\", SimpleNamespace(), dict(guess))
    assert calls == ["stakeout", ("read", True)] and got["staked_out"] and got["menu_raw"] is raw
    assert got["menu_found"]["named_for"] == "Keep 'Em Flying"
    calls.clear()
    scanner.before = dict(got)                          # the same disc again, its state handed in: its stakeout kept
    again = scanner.menus("E:\\", SimpleNamespace(), dict(guess))
    assert "stakeout" not in calls and again["menu_raw"] is raw and again["staked_out"]
    # a disc with no menu to answer (Psych's bonus disc): no error, the scan goes on without one
    def no_menu(rep, vlc):
        raise menus.Lost("couldn't tell which menu VLC is on")
    monkeypatch.setattr(scanner, "stakeout", no_menu)
    scanner.before = None
    calls.clear()
    errors = []
    monkeypatch.setattr(core.logger, "exception", lambda *a, **k: errors.append(a))
    quiet = scanner.menus("E:\\", SimpleNamespace(), dict(guess))
    assert calls == [("read", False)] and not errors and "menu_raw" not in quiet and not quiet.get("staked_out")
    monkeypatch.setattr(scanner, "stakeout", lambda rep, vlc: raw)
    # what it named waits in Edit titles: the footer says so
    app._before = None
    titles = [{"id": "Title 1", "role": "feature", "duration": 5160}, {"id": "Title 3", "role": "extra", "duration": 100}]
    done = dict(got, titles=titles, menu_found={"feature": 1, "extras": [{"title": 3, "name": "Trailer"}],
                                                "promos": [], "suspects": 2})
    app.scan_done(done, None)
    root.update()
    assert app.confirm_tag.winfo_ismapped() and app.confirm_badge.cget("text") == "2 UNCONFIRMED"
    opened = []
    monkeypatch.setattr(app, "edit_titles", lambda: opened.append(1))
    app.confirm_badge.event_generate("<Button-1>")                        # a click: Edit titles
    assert opened
    app.set_outcome("Saved to your case files", dd_app.th.GREEN_DOT)       # (✓ That's right: the match saved)
    app.show_plan_summary()
    root.update()
    assert app.confirm_tag.winfo_ismapped()                               # still waiting: still there
    app.rep["labels"] = {"Title 1": {"type": "MainMovie"}}
    app.show_waiting()                                                    # one confirmed: one to go
    assert app.confirm_badge.cget("text") == "1 UNCONFIRMED"
    app.rep["titles"].append({"id": "Title 9", "role": "junk", "duration": 3})
    app.rep["detected"]["Title 9"] = {"type": "Promo", "title": None, "note": "the menus: nothing plays it"}
    app.show_waiting()                                                    # (one Edit titles doesn't list: not counted)
    assert app.confirm_badge.cget("text") == "1 UNCONFIRMED"
    app.rep["labels"]["Title 3"] = {"type": "Trailer"}
    app.show_waiting()                                                    # all confirmed in Edit titles: gone
    root.update()
    assert not app.confirm_tag.winfo_ismapped()


def test_the_menus_add_extras_films_without_a_new_scan(gui, monkeypatch):
    """Your answer for a double feature, and the menus say whose film each extra is: kept in the
    answer, the case as it is (no new scan: the lab, just started, isn't stopped for it). Films
    put in another order are looked at again."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    saved, scans = [], []
    monkeypatch.setattr(app, "save_answer", lambda h, truth: saved.append(truth))
    monkeypatch.setattr(app, "use_answer", scans.append)
    rep = navy_and_ghost(first="Title 1")
    rep["personal_hit"] = {"truth": "In the Navy & Hold That Ghost {films:Title 1=tt0033754|Title 2=tt0033723}"}
    answer = dd_app.films_by_menus(rep, rep["menu_found"])
    assert answer.endswith("{extras:Title 3=tt0033723|Title 4=tt0033754}")
    assert app.films_answer(rep, answer) is False and saved == [answer] and not scans
    assert rep["candidates"][0]["extras"] == {"Title 3": "tt0033723", "Title 4": "tt0033754"}
    assert dd_app.films_by_menus(rep, rep["menu_found"]) is None              # nothing new now
    flipped = navy_and_ghost(first="Title 2")
    flipped["personal_hit"] = {"truth": "x"}
    assert app.films_answer(flipped, dd_app.films_by_menus(flipped, flipped["menu_found"])) and scans


def test_a_disc_taken_out_clears_the_desk(gui, monkeypatch):
    """The case on the desk goes with its disc: taken out (the drive empty: its light grey), and the
    desk is blank again, saying nothing. Not while the app reads the drive itself. (Another disc put
    in its place: still_the_disc, before anything is done to it.)"""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    monkeypatch.setattr(dd_drives, "optical_drives", lambda: ["E:\\"])
    monkeypatch.setattr(dd_app.App, "check_drives", lambda self, drives: None)
    app = dd_app.App(root)
    assert app.source.get() == "E:\\" and str(app.scan_btn.cget("state")) == "disabled"   # (no word from it yet)
    case = lambda: dict(navy_and_ghost(), path="E:\\", status="best guess: x", label="ABBOTT_AND_COSTELLO")
    app.rep = case()
    app._drives_checked({"E:\\": ("ready", "ABBOTT_AND_COSTELLO", None)})
    assert app.rep is not None                                               # (a disc in: nothing asked of it)
    app.busy = True                                                          # (a scan reading it: not now)
    app._drives_checked({"E:\\": ("empty", None, None)})
    assert app.rep is not None
    app.busy = False
    app._drives_checked({"E:\\": ("empty", None, None)})
    assert app.rep is None and app.status.cget("text") == ""                # (done with it: nothing to say)
    app.source.set("E:\\")
    assert app.drive_light() == "none"                                       # the grey light: no disc
    assert not app.scan_ready()                                              # Scan off: nothing to scan
    app.set_busy(False)
    assert str(app.scan_btn.cget("state")) == "disabled"
    app._drives_checked({"E:\\": ("ready", "ABBOTT_AND_COSTELLO", "08C3A4B4")})   # a disc in: Scan on
    assert str(app.scan_btn.cget("state")) == "normal"
    app._drives_checked({"E:\\": ("busy", None, None)})                     # stuck: off again
    assert str(app.scan_btn.cget("state")) == "disabled"
    app._drives_checked({"E:\\": ("empty", None, None)})
    # the watcher: the source drive asked again while it's free, not while the app reads it
    asked = []
    monkeypatch.setattr(app, "check_drives", asked.append)
    app.source.set("E:\\")
    app._watch_asking = False
    app.watch_drive()
    assert asked == [["E:\\"]]
    app._watch_asking, app.busy = False, True
    app.watch_drive()
    assert len(asked) == 1
    app.busy = False


def test_a_disc_taken_out_mid_job_is_said_plainly(gui, monkeypatch):
    """Taken out mid-scan, mid-stakeout or mid-rip: no error to read, the job called off, saying
    the disc was taken out (and how much of a rip was done); the stakeout's VLC let go of."""
    from disc_detective import menus
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.scan_done(None, "OSError: [WinError 21] The device is not ready", gone=True)
    assert app.rep is None and app.standing_full == "The disc was removed: scan aborted"
    # the scan itself, a read failing for the disc taken out as its files are listed (Swan Princess, 2026-11-14):
    # in the log as that, not an error with its traceback for errors.log; a disc still in, an error as ever
    import logging
    logged = []
    handler = logging.Handler(logging.DEBUG)
    handler.emit = lambda rec: logged.append((rec.levelname, rec.getMessage()))
    core.logger.addHandler(handler)
    was = core.logger.level
    core.logger.setLevel(logging.DEBUG)
    try:
        monkeypatch.setattr(dd_app.di, "identify", lambda drive, args: (_ for _ in ()).throw(
            PermissionError(21, "The device is not ready", "E:\\VIDEO_TS")))
        from disc_detective import jobs
        for out, said in ((True, "The disc was removed: scan aborted"), (False, "Scan failed")):
            monkeypatch.setattr(app, "disc_gone", lambda drive, out=out: out)
            monkeypatch.setattr(jobs, "disc_gone", lambda drive, out=out: out)      # (serve's job asks too)
            del logged[:]
            app.standing_full = ""
            app._scan_worker("E:\\")
            assert pump(lambda: said in app.standing_full, 5)
            levels = [lvl for lvl, msg in logged if "scan of E:\\" in msg]
            assert levels == (["INFO"] if out else ["ERROR"]), logged
    finally:
        core.logger.removeHandler(handler)
        core.logger.setLevel(was)
    # taken out once the disc's been read (a step left out for it, the rest done): nothing shown of a disc that isn't
    # in, the scan called off; and so for one taken out as its answer waits its turn on the desk
    rep = {"path": "Z:\\", "format": "DVD", "content_hash": "A" * 32}
    monkeypatch.setattr(dd_app.di, "identify", lambda drive, args: dict(rep))
    for step in ("menu_style", "files_saved", "program_seen", "bd_menus"):
        monkeypatch.setattr(dd_scan.Scan, step, lambda *a, **k: None)
    monkeypatch.setattr(dd_scan.Scan, "program_map", lambda self, drive, r: None)
    monkeypatch.setattr(dd_scan.Scan, "menus", lambda self, drive, args, r: r)
    monkeypatch.setattr(app, "disc_gone", lambda drive: True)
    app.standing_full = ""
    app._scan_worker("Z:\\")
    assert pump(lambda: app.standing_full == "The disc was removed: scan aborted", 5) and app.rep is None
    app.standing_full = ""
    app._drives = ["Z:\\"]                                   # (a drive with no disc in it: Z: is nowhere)
    assert app.ejected("Z:\\") and not app.ejected("") and not app.ejected(os.getcwd())
    app.scan_done(dict(rep), None)
    assert app.rep is None and app.standing_full == "The disc was removed: scan aborted"
    app._drives = []
    app.scan_done(None, "OSError: [WinError 21] The device is not ready", gone=True)
    errors = []
    monkeypatch.setattr(dd_app.messagebox, "showerror", lambda *a, **k: errors.append(a))
    app.rip_done(["a.mkv"], 3, None, gone=True)
    assert app.standing_full == "The disc was removed: rip aborted (1 of 3 titles ripped)" and not errors
    closed = []
    fake = type("C", (), {"close": lambda self: closed.append(1)})()

    def lost(*a):
        menus._crawlers.append(fake)
        raise OSError("the device is not ready")
    monkeypatch.setattr(menus, "_crawl", lost)
    with pytest.raises(OSError):
        menus.crawl("E:\\", "vlc", {}, ".")
    assert closed == [1] and not menus._crawlers


def test_the_menus_put_a_guess_in_order_without_saving_it(gui, monkeypatch):
    """Detect titles' films put a guess's pairing right (their menus' headings): on the desk as it
    stands, not saved as your answer (a wrong guess mustn't become yours: Go to Mars & Mexicana);
    saved when you confirm it."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    saved, scans = [], []
    monkeypatch.setattr(app, "save_answer", lambda h, truth: saved.append(truth))
    monkeypatch.setattr(app, "use_answer", scans.append)
    rep = dict(navy_and_ghost(first="Title 2"), status="best guess: x", match={"name": "x"}, discdb={"hit": None})
    app.rep = rep
    answer = dd_app.films_by_menus(rep, rep["menu_found"])
    assert app.films_answer(rep, answer) is False and not saved and not scans
    assert [(i["title_id"], i["name"]) for i in rep["candidates"][0]["items"]] == [("Title 1", "In the Navy"),
                                                                                   ("Title 2", "Hold That Ghost")]
    assert rep["candidates"][0]["name"] == "In the Navy & Hold That Ghost"
    assert any("In the Navy (1941)" in n and n.startswith("Title 1") for n in rep["plex_names"])


def test_every_crawls_progress_reads_the_same_on_the_status_line(monkeypatch):
    """App._crawl_progress: what a crawl tells (menus.CRAWL_STAGES), a DVD's or a Blu-ray's, in the same
    words: the case files opened, the stakeout begun, each page a suspect questioned, each press one
    interrogated (a new round's joining those heard); posted, not told on the crawl's own thread."""
    from disc_detective import app as appmod
    told = []
    fake = type("A", (), {"post": lambda self, fn, *a: told.append(a[0]), "tell": None})()
    progress = appmod.App._crawl_progress(fake)
    for stage in [("setup",), ("start",), ("page", 1, 3), ("press", 1, 2), ("press", 2, 2), ("press", 1, 1), ("nothing",)]:
        progress(*stage)
    assert told[:3] == ["Opening the case files…", "Going on stakeout…", appmod.suspect_line("questioning", 1, 3)]
    assert told[3:] == [appmod.suspect_line("interrogating", k, n) for k, n in ((1, 2), (2, 2), (3, 3))]


def test_a_long_stakeouts_time_left_shows_beside_its_busy_bar(gui, monkeypatch):
    """App._crawl_estimate: the bar busy throughout; the time left, beside it, only once the stakeout has run
    two minutes, at the rate its titles have been settled since they were sought ("titles", k of n; never
    counted back though n grows); gone once they're found ("finish"). Edit titles' own, while it's up."""
    import time as _time
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.show_progress(True, indeterminate=True)
    now = _time.time()
    app._stakeout_t0, app._crawl_phase = now, None
    app._crawl_estimate(1, 4)
    app._crawl_estimate(2, 4)
    assert app.progress.cget("mode") == "indeterminate" and app.status_pct.cget("text") == ""   # (under two minutes)
    app._stakeout_t0, app._crawl_phase = now - 200, (now - 60, 0.25, 0.25)
    app._crawl_estimate(2, 4)                                         # (a quarter more in a minute: two to go)
    assert app.status_pct.cget("text") == "about 2 min left" and app.progress.cget("mode") == "indeterminate"
    app._crawl_estimate(2, 5)                                         # (a press found a way to one more: not back)
    assert app._crawl_phase[2] == 0.5
    app._crawl_estimate()
    assert app.status_pct.cget("text") == ""
    # Detect titles from Edit titles: beside its own bar
    rep = {"content_hash": "7" * 32, "format": "DVD", "kind": "movie", "best_guess": "Film (2001)", "path": "E:\\",
           "titles": [{"id": "Title 1", "role": "feature", "duration": 6000}], "labels": {}}
    app.rep = rep
    d = app.titles_dialog = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.show_status("Going on stakeout…")
    app._crawl_phase = (now - 60, 0.25, 0.25)
    app._crawl_estimate(3, 4)
    assert d.news_pct.cget("text") == "under a minute left" and d.news_bar.cget("mode") == "indeterminate"
    d.show_outcome("The suspects named the film", "#0a0")
    assert d.news_pct.cget("text") == ""
    d.close(ask=False)


def test_a_rip_shows_a_moving_bar_until_its_time_left_is_told(gui, monkeypatch):
    """Serenity's 6-s extra sat at an empty bar for 48 s while MakeMKV opened the disc (2026-12-19): with nothing done,
    or nothing to say yet (None: no time left told, the first ~20 s of ripping), the bar moves, no percentage; then it
    fills, its moving run stopped. A later title's opening keeps the share done."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.show_progress(True, indeterminate=True)
    app.show_share(0.0)
    assert app.progress.cget("mode") == "indeterminate" and app.progress._job is not None
    assert app.status_pct.cget("text") == ""
    app.show_share(None)                                  # (ripping, its time left not told yet: still moving)
    assert app.progress.cget("mode") == "indeterminate" and app.status_pct.cget("text") == ""
    app.show_share(0.25)
    assert app.progress.cget("mode") == "determinate" and app.progress._job is None
    assert app.status_pct.cget("text") == "25%"
    app.show_share(0.5)                                   # (a later title, MakeMKV opening it: still filled)
    assert app.progress.cget("mode") == "determinate" and app.status_pct.cget("text") == "50%"
    app.show_progress(False)


def test_a_rips_bar_moves_through_its_first_seconds_of_ripping(gui, tmp_path, monkeypatch):
    """The rip's own events (Serenity's extra, 2026-12-19): MakeMKV opening the disc (nothing done), then its first
    seconds of ripping with no time left told yet -- the bar moving through both, no percentage that would sit beside
    no time; the first time left told, the bar fills, percentage and time together. The status says MakeMKV's opening
    the disc while it is (each title's), then that the title's being ripped."""
    import threading
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.rep = {"content_hash": "A" * 32, "format": "Blu-ray", "kind": "movie", "path": "E:/", "best_guess": "Film",
               "titles": [], "labels": {}}
    monkeypatch.setattr(app, "still_the_disc", lambda rep: True)
    # (the drive watch's timer asks the real engine, which never answers here: a check left waiting hung the run)
    monkeypatch.setattr(app, "list_drives", lambda: [])
    heard, go = [], threading.Event()
    req = SimpleNamespace(cancel=lambda: None, wait=go.wait, error=None,
                          result={"files": [], "planned": 1, "problem": None})
    def request(cmd, state=None, on_event=None):
        # (the app's own lookups (its drive models, asked on a thread at its start) answered as failed: Linux CI's
        # reached here first on 3.9, and its empty listener was taken for the rip's)
        if cmd[0] != "rip":
            return SimpleNamespace(done=True, error={"message": "not in this test"}, result=None,
                                   cancel=lambda: None, wait=lambda timeout=None: True)
        heard.append(on_event)
        return req
    monkeypatch.setattr(app.engine, "request", request)
    app.show_progress(True, indeterminate=True)
    worker = threading.Thread(target=app._rip_worker, args=("makemkvcon", "E:/", str(tmp_path), app.rep,
                                                           {"extras": False, "selected": None, "prescan": None}))
    worker.start()
    try:                                                  # (the rip's end let go of even if a check fails)
        assert pump(lambda: heard, 5)
        step = lambda fraction, left: heard[0]({"event": "progress", "stage": "rip", "k": 1, "n": 1,
                                                "fraction": fraction, "file": "Extra.mkv", "seconds_left": left,
                                                "done": fraction})
        step(0.0, None)
        assert pump(lambda: app.status.cget("text").startswith("Opening the disc for evidence 1 of 1"), 5)
        step(0.4, None)                                   # (ripping, no time left yet)
        assert pump(lambda: app.status.cget("text") == "Bagging the evidence, 1 of 1: Extra.mkv", 5)
        assert app.progress.cget("mode") == "indeterminate" and app.status_pct.cget("text") == ""
        step(0.5, 30)
        assert pump(lambda: app.progress.cget("mode") == "determinate", 5)
        assert pump(lambda: app.status_pct.cget("text").startswith("50%"), 5)
    finally:
        go.set()
        worker.join(5)
        pump(lambda: False, 0.3)


def test_time_left_shows_for_rips_downloads_and_the_credits_and_the_labs_time_taken(gui, monkeypatch):
    """Beside the status bar: a rip's percentage (by length) and its time left (the engine's); a download's, from
    its rate; the credits' parts on the status line, the opening's time left beside the busy bar, gone once read.
    The lab's light says how long it's been examining the disc."""
    import time as _time
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.show_progress(True)
    app.progress.configure(value=400)
    app.show_left(190)
    assert app.status_pct.cget("text") == "40% · about 3 min left"
    app.show_left(None)
    assert app.status_pct.cget("text") == "40%"
    # a download: its rate since first seen
    now = [1000.0]
    app._pace = dd_app.Pace(clock=lambda: now[0])
    app._on_progress("IMDb", 100 * 2**20, 1000 * 2**20)
    assert app.status_pct.cget("text") == "10%"                     # (too soon to say)
    now[0] += 20
    app._on_progress("IMDb", 300 * 2**20, 1000 * 2**20)             # (200 MB in 20 s: 70 s to go)
    assert app.status_pct.cget("text") == "30% · about 1 min left"
    # the credits: a part told once a title, the opening's time left beside the busy bar
    app.show_progress(True, indeterminate=True)
    app.story_reset()
    told = []
    monkeypatch.setattr(app, "tell", lambda line, tone="info": told.append(line))
    app._credits_part = None
    app._credits_progress("card", 1, 2, None)
    app._credits_progress("opening", 1, 2, None)
    app._credits_progress("opening", 1, 2, 150)
    assert told == ["Reviewing the security footage: the rating card (title 1 of 2)…",
                    "Reviewing the security footage: the opening credits (title 1 of 2)…"]
    assert app.status_pct.cget("text") == "about 2 min left"
    app._credits_progress("done", 2, 2, None)
    assert app.status_pct.cget("text") == ""
    # the lab: how long it's been examining the disc, each second till its reading's over
    import threading
    job = {"stopped": False, "done": threading.Event()}
    app.mkv_scan = job
    app._lab_tick(job, _time.time() - 72)
    assert app.bg_lbl.cget("text") == "The lab is examining the disc… 1:12"
    app._lab_tick({"stopped": False, "done": threading.Event()}, _time.time() - 300)   # (another disc's: not shown)
    assert app.bg_lbl.cget("text") == "The lab is examining the disc… 1:12"
    job["done"].set()
    app._lab_tick(job, _time.time() - 400)                          # (over: its report says so instead)
    assert app.bg_lbl.cget("text") == "The lab is examining the disc… 1:12"
    app.mkv_scan = None


def test_closing_edit_titles_while_its_menus_are_read_asks_and_stops_the_reading(gui, tmp_path, monkeypatch):
    """Edit titles closed (Cancel, Escape, its close box) while Detect titles reads its disc's menus: asked
    first; no, it stays open and the reading goes on; yes, the reading is called off (its crawl stops at its
    next step) and the window closes. Save asks nothing: the reading goes on."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "7" * 32, "format": "Blu-ray", "kind": "movie", "best_guess": "Film (2001)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2001, "imdb_id": "tt0000001", "score": 90}],
           "titles": [{"id": "00001.mpls", "role": "feature", "duration": 6000}], "labels": {}}
    app.rep, app.detecting = rep, True
    asked = []
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda *a, **k: asked.append(a[1]) or False)
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.close()
    assert asked and "Stop it?" in asked[0] and d.alive() and not app.detect_stop.is_set()
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda *a, **k: True)
    d.close()
    assert not d.alive() and app.detect_stop.is_set()
    app.detect_stop.clear()
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    d.close(ask=False)                          # (Save's)
    assert not d.alive() and not app.detect_stop.is_set()
    app.detecting = False


SHOTS = os.environ.get("DISC_DETECTIVE_SCREENSHOTS")      # (read now: the isolation fixture clears the environment)


def screenshot(window, path, pump):
    """A window's picture as it's drawn on screen, saved (best effort: a system that won't let a program see the
    screen gives none)."""
    from PIL import ImageGrab
    pump(lambda: False, 0.5)                    # (drawn: the window mapped and its pictures loaded)
    window.update_idletasks()
    x, y = window.winfo_rootx(), window.winfo_rooty()
    box = (x, y, x + window.winfo_width(), y + window.winfo_height())
    try:
        try:
            picture = ImageGrab.grab(bbox=box, all_screens=True)
        except TypeError:                       # (an older Pillow: no all_screens)
            picture = ImageGrab.grab(bbox=box)
    except OSError as e:                        # (a hidden desktop's, temp/hidden_tests.py: no screen to see)
        pytest.skip("this system won't show the screen: %s" % e)
    picture.save(path)


@pytest.mark.skipif(not SHOTS, reason="set DISC_DETECTIVE_SCREENSHOTS to a folder for pictures of the windows")
def test_screenshots(gui, tmp_path, imdb_dir, monkeypatch):
    """Pictures of the main windows on this system (CI saves them for each one): how the app looks where nobody
    here can run it. The main window with a scanned disc, each Settings tab, Edit titles and the first-run offer."""
    root, made, pump = gui
    os.makedirs(SHOTS, exist_ok=True)
    shot = lambda w, name: screenshot(w, os.path.join(SHOTS, name + ".png"), pump)
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True)
    app = dd_app.App(root)
    shot(root, "1-main-empty")
    app.source.set(fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED")))
    app.source_changed()
    app.outdir.set(str(tmp_path / "Rips"))
    app.scan()
    assert pump(lambda: app.rep is not None and not app.busy, 60), app.status.cget("text")
    shot(root, "2-main-scanned")
    d = dd_app.SettingsDialog(root, app)
    for i, t in enumerate(d.tabs.tabs()):
        d.tabs.select(t)
        shot(d.top, "3-settings-%d-%s" % (i + 1, d.tabs.tab(t, "text").lower()))
    d.close()
    t = dd_app.TitlesDialog(root, app, app.rep["content_hash"], shown_title(app), rep=app.rep)
    shot(t.top, "4-edit-titles")
    t.close(ask=False)
    fr = dd_app.FirstRunDialog(root, app, ["discdb", "imdb"])
    shot(fr.top, "5-first-run")
    fr.top.destroy()
    about = dd_app.AboutDialog(root)
    shot(about.top, "6-about")
    about.top.destroy()
    assert len(os.listdir(SHOTS)) >= 6


class Marked:
    """A pretend translation: every string the interface translates comes back ‹marked›, so English that
    wasn't put through _() stands out."""
    def gettext(self, msg):
        return "‹%s›" % msg

    def ngettext(self, one, many, n):
        return self.gettext(one if n == 1 else many)


def test_every_window_speaks_the_interfaces_language(gui, monkeypatch):
    """The main window, Settings, About, Get disc data, Title types and Help TheDiscDB, in a pretend
    language: every word on them translated, save names that stay as they are (the app's, programs',
    sites', and the source's own credit lines, which their terms ask for word for word)."""
    from disc_detective import i18n
    root, made, pump = gui
    fake = lambda domain: Marked()
    fake.cache_clear = lambda: None
    monkeypatch.setattr(i18n, "_catalog", fake)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    keep = {dd_app.APP, "TheDiscDB", "IMDb", "MakeMKV", "VLC", "FFmpeg", "Tesseract", "thediscdb.com", "tvmaze.com",
            "themoviedb.org", "makemkv.com", "|", core.IMDB_CREDIT, core.TMDB_CREDIT}
    # (TheDiscDB's types and Plex's folders: the words those two go by)
    keep |= {kind for kind, what, folder in dd_app.TypeGuide.TYPES} | dd_app.TypeGuide.PLEX_FOLDERS

    def untranslated(top):
        texts = [str(w.cget("text")) for w in [top] + list(made_widgets(top))
                 if "text" in w.keys() and w.winfo_class() not in ("Text", "Entry", "TEntry")]
        texts += [w.tab(t, "text") for w in made_widgets(top) if w.winfo_class() == "TNotebook" for t in w.tabs()]
        texts += [top.title()] if top.winfo_class() in ("Tk", "Toplevel") else []
        out = []
        for text in texts:
            for c in (core.IMDB_CREDIT, core.TMDB_CREDIT):
                text = text.replace(c, "")
            text = re.sub(r"‹[^›]*›", "", text).strip()
            if re.search(r"[A-Za-z]{2,}", text) and text not in keep and not text.startswith("✓ "):   # (a path)
                out.append(text)
        return out

    assert untranslated(root) == []
    windows = [dd_app.SettingsDialog(root, app).top, dd_app.AboutDialog(root).top,
               dd_app.FirstRunDialog(root, app, ["discdb", "imdb"]).top, dd_app.TypeGuide(root).top]
    help_ = dd_app.HelpDiscDBDialog(root, app)
    assert pump(lambda: "‹" in help_.status.cget("text") and "Looking" not in help_.status.cget("text"), 20)
    for top in windows + [help_.top]:
        assert untranslated(top) == [], top.title()
        top.destroy()


def test_a_case_speaks_the_interfaces_language(gui, tmp_path, imdb_dir, monkeypatch):
    """A scanned TV Blu-ray, in a pretend language: the case card, its details and rip card, Choose titles
    and Edit titles say everything in it but the disc's own words (its show, titles, label, tracks)."""
    import json
    from disc_detective import i18n
    root, made, pump = gui
    monkeypatch.setenv("DISC_DETECTIVE_IMDB", imdb_dir)
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app_options(monkeypatch, offline=True)
    fake = lambda domain: Marked()
    fake.cache_clear = lambda: None
    monkeypatch.setattr(i18n, "_catalog", fake)
    app = dd_app.App(root)
    app.source.set(fixtures.make_tv_bluray(str(tmp_path / "JUSTIFIED")))
    app.source_changed()
    app.outdir.set(str(tmp_path / "Rips"))
    app.scan()
    assert pump(lambda: app.rep is not None and not app.busy, 60), app.status.cget("text")
    data = json.dumps(app.rep, ensure_ascii=False)
    assert app.case_lbl.cget("text").startswith("‹CASE FILE #")       # (the pretend language, in use)

    def untranslated(top):
        texts = [str(w.cget("text")) for w in [top] + list(made_widgets(top))
                 if "text" in w.keys() and w.winfo_class() not in ("Text", "Entry", "TEntry")]
        texts += [top.title()] if top.winfo_class() == "Toplevel" else []
        out = []
        for text in texts:
            while re.search("‹[^‹›]*›", text):      # (innermost first: a translated word in another)
                text = re.sub("‹[^‹›]*›", " ", text)
            text = text.strip(" ·••:()")
            words = [w for w in re.split(r"\s*[·••]\s*|\s{2,}", text) if re.search(r"[A-Za-z]{2,}", w)]
            out += [w for w in words if w not in data and w not in (dd_app.APP, "TheDiscDB", "MakeMKV", "VLC", "|")
                    and not re.search(r"[\\/]", w)]          # (a folder: yours)
        return " / ".join(out)

    assert untranslated(root) == ""
    picker = dd_app.TitlePicker(root, app)
    assert untranslated(picker.top) == ""
    picker.top.destroy()
    t = dd_app.TitlesDialog(root, app, app.rep["content_hash"], shown_title(app), rep=app.rep)
    assert untranslated(t.top) == ""
    t.close(ask=False)


def test_about_gives_the_notices_the_data_sources_ask_for(gui, monkeypatch):
    """IMDb's statement word for word, and TMDB's notice with its logo (each one's terms ask for them)."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    dd_app.App(root)                            # (as it's opened: the app's window, its styles set up)
    d = dd_app.AboutDialog(root)
    texts = " ".join(str(w.cget("text")) for w in made_widgets(d.top) if w.winfo_class() == "TLabel")
    assert core.IMDB_CREDIT in texts and core.TMDB_CREDIT in texts
    assert core.IMDB_CREDIT == "Information courtesy of IMDb (https://www.imdb.com). Used with permission."
    pictures = [w for w in made_widgets(d.top) if w.winfo_class() == "TLabel" and str(w.cget("image"))]
    shown = lambda w: str(d._logos[0]) in [str(x) for x in (w.cget("image") if isinstance(w.cget("image"), tuple) else [w.cget("image")])]
    assert any(shown(w) for w in pictures)      # (TMDB's logo, shown)
    assert d._logos[0].height() < d._icon.height() * 2 if d._icon else True    # (smaller than ours)
    d.top.destroy()


def test_a_disc_taken_out_mid_stakeout_ends_it_within_seconds(gui, tmp_path, monkeypatch):
    """A crawl waiting on its player (a Blu-ray's VLC, up to WAIT_PLAYING for the intros) is asked at each wait
    whether its disc is still in: taken out, the stakeout ends there and says so, not minutes later as "no menu"."""
    root, made, pump = gui
    from disc_detective import menus
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(dd_scan.Scan, "DISC_CHECK", 0.0)
    monkeypatch.setattr(core, "same_disc", lambda root, h: True)      # (the disc scanned, at first)
    monkeypatch.setattr(dd_scan, "menu_data", lambda *a, **k: {})
    out = {"in": True}
    monkeypatch.setattr(dd_app.App, "disc_gone", lambda self, d: not out["in"])
    from disc_detective import jobs
    monkeypatch.setattr(jobs, "disc_gone", lambda d: not out["in"])        # (serve's job asks the drive too)
    monkeypatch.setattr(menus, "find_vlc", lambda d=None: "vlc")
    waits = []

    def crawl(drive, vlc, structure, out_dir, progress=menus.no_progress, **kw):
        for i in range(1000):                    # (a player waiting: told at each wait)
            if i == 3:
                out["in"] = False                # (taken out)
            waits.append(i)
            progress("wait")
        raise menus.Lost("nothing started playing")
    monkeypatch.setattr(menus, "crawl", crawl)
    rep = {"content_hash": "8" * 32, "format": "DVD", "kind": "movie", "path": "E:\\", "titles": [], "labels": {}}
    app.rep = rep
    told = []
    monkeypatch.setattr(app, "detect_done", lambda rep, found, err: told.append(err))
    app._detect_worker(rep, "vlc")
    assert pump(lambda: told, 5)
    assert told == [app.GONE_STAKEOUT] and len(waits) <= 5


def test_detect_titles_reads_a_menu_project_again_with_no_stakeout(gui, monkeypatch):
    """Muppets from Space's Blu-ray (Sony's BD-J, its menus in its own files): Detect titles reads its
    menu project again and classifies its titles, in a moment, with no VLC and no crawl, and says
    so; not "Could not go on Stakeout"."""
    root, made, pump = gui
    from disc_detective import bdmenus, menus
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(core, "same_disc", lambda root, h: True)
    monkeypatch.setattr(bdmenus, "menu_project", lambda root: [{"name": "SF_Music_Video", "playlist": "00758.mpls"}])
    seen = []

    def bd_seen(self, drive, args, rep, pictures=True):
        seen.append(drive)
        rep["detected"] = {"00758.mpls": {"type": "Music", "title": "Shining Star", "note": "its menu button"}}
        return True                                             # (its files named titles: no crawl)
    monkeypatch.setattr(dd_scan.Scan, "bd_menus", bd_seen)
    monkeypatch.setattr(dd_scan.Scan, "stakeout", lambda self, rep, vlc: (_ for _ in ()).throw(menus.Unsupported("BD-J")))
    outcomes = []
    monkeypatch.setattr(app, "detect_outcome", lambda text, colour: outcomes.append(text))
    rep = {"content_hash": "D8A7ED9A" + "0" * 24, "format": "Blu-ray", "kind": "movie", "path": "E:\\", "bd_project": 41,
           "titles": [{"id": "00758.mpls", "role": "extra", "duration": 124.0}], "labels": {}}
    app.rep = rep
    assert dd_scan.Scan.reads_without_vlc(rep)                # (no VLC needed to ask)
    app._detect_worker(rep, None)
    assert pump(lambda: outcomes, 5)
    assert seen == ["E:\\"] and outcomes == ["The disc's own files name 1 of its titles"]
    assert rep["titles"][0]["role"] == "extra"                  # (relabelled: an extra, a Music one)


def test_a_title_a_bd_j_menu_doesnt_name_is_blank_and_last(gui, tmp_path, monkeypatch):
    """Edit titles on a disc whose own files named its titles (a BD-J menu's): one they don't name isn't in its menus,
    so no guess is put on it (its row blank) and it goes after the named ones, nothing to look into."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(app, "extras", SimpleNamespace(get=lambda: True))
    db = str(tmp_path / "lib.sqlite")
    orig = app.scan_args

    def args():
        a = orig()
        a.db, a.discdb_dir = db, str(tmp_path / "none")
        return a
    monkeypatch.setattr(app, "scan_args", args)
    rep = {"content_hash": "W" * 32, "format": "Blu-ray", "kind": "movie", "bd_project": 15, "from_sample": True,
           "titles": [{"id": "00001.mpls", "role": "extra", "duration": 131.0},
                      {"id": "00200.mpls", "role": "extra", "duration": 207.0},
                      {"id": "00201.mpls", "role": "extra", "duration": 116.0}],
           "labels": {"00200.mpls": {"type": "Extra", "title": "The Millennium Bridge", "season": None, "episode": None}},
           "detected": {"00201.mpls": {"type": "Extra", "title": "Shooting on Location", "note": "its menu button"}}}
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert d.shown == ["00200.mpls", "00201.mpls", "00001.mpls"]
    assert {k: d.state["00001.mpls"][k] for k in d.FIELDS} == {"type": "", "title": "", "season": "", "episode": ""}
    d.close()
    rep.pop("bd_project")                                       # (another disc: the scan's guess, as before)
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert d.state["00001.mpls"]["type"] == "Extra"
    d.close()


def test_a_disc_taken_out_during_the_scans_stakeout_ends_the_scan(gui, monkeypatch):
    """Detect titles run as part of a scan, its disc taken out: the scan ends there ("removed"), not carrying on
    without the menus as if they'd failed; called off with the disc still in, the scan goes on."""
    root, made, pump = gui
    from disc_detective import menus
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(dd_scan.Scan, "stakeout_in_scan", lambda self, rep, vlc: True)
    monkeypatch.setattr(dd_scan.Scan, "menu_files", lambda self, rep, pictures=True: None)
    monkeypatch.setattr(dd_scan.Scan, "files_instead", staticmethod(lambda rep: False))   # (never the real disc in E:)
    monkeypatch.setattr(dd_scan.Scan, "stakeout", lambda self, rep, vlc: (_ for _ in ()).throw(menus.Cancelled()))
    monkeypatch.setattr(dd_scan.Scan, "menus_witness", lambda self, drive, args, rep, staked=False: dict(rep, witnessed=True))
    rep = {"content_hash": "9" * 32, "format": "Blu-ray", "kind": "movie", "path": "E:\\", "titles": []}
    monkeypatch.setattr(dd_app.App, "disc_gone", lambda self, d: True)
    with pytest.raises(SystemExit):
        scanner_of(app).menus("E:\\", SimpleNamespace(), rep)
    monkeypatch.setattr(dd_app.App, "disc_gone", lambda self, d: False)
    assert scanner_of(app).menus("E:\\", SimpleNamespace(), rep).get("witnessed")


def test_another_disc_in_the_drive_isnt_ripped(gui, tmp_path, monkeypatch):
    """A rip asked for the case on the desk, another disc in the drive since its scan (its fingerprint taken
    again): nothing ripped, MakeMKV never started, and the desk blank, saying so."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    disc = fixtures.make_movie_bluray(str(tmp_path / "FILM"))
    app.rep = {"content_hash": "A" * 32, "format": "Blu-ray", "kind": "movie", "path": disc, "best_guess": "Film (2001)",
               "titles": [{"id": "00001.mpls", "role": "feature", "duration": 6000}], "labels": {}}
    started = []
    monkeypatch.setattr(dd_app.makemkv, "Rip", lambda *a, **k: started.append(a) or SimpleNamespace())
    monkeypatch.setattr(dd_app, "makemkv_source", lambda d: started.append(d) or d)
    app.busy = True
    app._rip_worker("makemkvcon", disc, str(tmp_path / "Rips"), app.rep, {"extras": False, "selected": None, "prescan": None})
    assert pump(lambda: app.rep is None, 5)
    assert app.status.cget("text") == app.OTHER_DISC and not app.busy
    assert all(not isinstance(x, str) or x != disc for x in started)          # (MakeMKV not asked)


def test_a_disc_taken_out_during_the_scans_program_step_ends_the_scan(gui, monkeypatch):
    """The scan's step reading a DVD's program (VLC unlocking the drive, half a minute) has its waits told: the
    disc taken out, the scan ends there, as any scan whose disc goes ("removed")."""
    root, made, pump = gui
    from disc_detective import menus
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(dd_scan.Scan, "DISC_CHECK", 0.0)
    out = {"in": True}
    monkeypatch.setattr(dd_app.App, "disc_gone", lambda self, d: not out["in"])

    def menu_data(*a, **k):
        for i in range(1000):                    # (VLC waiting on the drive)
            out["in"] = i < 2
            menus.pause(0)
    monkeypatch.setattr(dd_scan, "menu_data", menu_data)
    with pytest.raises(SystemExit):
        scanner_of(app).program_map("E:\\", {"format": "DVD", "content_hash": "B" * 32})
    out["in"] = True                            # (not after the step: nothing asked)
    menus.pause(0)


def test_icons_belong_to_the_tk_that_made_them():
    """A second Tk (each test's own, a window made again) gets its own icon pictures: one cached from a Tk
    that's gone is no picture to the next ("image pyimage2570 doesn't exist", on CI)."""
    from disc_detective import theme
    try:
        first = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    a = theme.icon("external")
    first.destroy()
    second = tk.Tk()
    try:
        b = theme.icon("external")
        if b is not None:
            assert b is not a
            tk.Label(second, image=b)            # (a picture of this Tk's)
    finally:
        second.destroy()


def test_settings_lists_the_programs_and_installs_one_after_asking(gui, monkeypatch):
    """Settings > Integrations > Programs: each tool where it was found, or what it's for and Install. Install asks
    first (its publisher and licence named): no, nothing runs; yes, its installer (winget's) runs, and then it's
    found. No winget: its download page instead."""
    root, made, pump = gui
    from disc_detective import tools
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    have = {"makemkv": "C:/MakeMKV/makemkvcon64.exe", "vlc": None, "ffmpeg": None, "tesseract": None}
    monkeypatch.setattr(tools, "find", lambda key, settings=None: have[key])
    monkeypatch.setattr(tools, "winget", lambda: "winget.exe")
    ran = []

    def install(key, log=None):
        ran.append(key)
        have[key] = "C:/%s/%s.exe" % (key, key)
        return True, "Successfully installed"
    monkeypatch.setattr(tools, "install", install)
    d = dd_app.SettingsDialog(root, app)
    note, btn = d.tool_rows["makemkv"][:2]
    assert d.tool_paths["makemkv"] == ("✓ C:/MakeMKV/makemkvcon64.exe", "C:/MakeMKV/makemkvcon64.exe")
    assert note.cget("text").startswith("✓ C:/") and not btn.winfo_manager()
    note, btn = d.tool_rows["vlc"][:2]
    assert "Not installed: plays DVD menus" in note.cget("text") and btn.cget("text") == "Install…"
    assert d.all_btn.winfo_manager()                                     # (two missing: all of them, after asking)
    assert "tesseract" not in d.tool_rows and d.missing_tools() == ["vlc", "ffmpeg"]   # (not listed: used if there)
    asked = []
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda title, text, **k: asked.append(text) or False)
    btn.invoke()
    assert asked and "VLC, from VideoLAN (GPL-2.0)" in asked[0] and not ran
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda title, text, **k: True)
    btn.invoke()
    assert pump(lambda: ran == ["vlc"] and d.installing is None, 5)
    assert d.tool_paths["vlc"][1] == "C:/vlc/vlc.exe"
    monkeypatch.setattr(tools, "winget", lambda: None)                  # (no winget: the download page)
    opened = []
    monkeypatch.setattr(dd_app.webbrowser, "open", opened.append)
    d.refresh_tools()
    assert d.tool_rows["ffmpeg"][1].cget("text") == "Download page" and not d.all_btn.winfo_manager()
    d.tool_rows["ffmpeg"][1].invoke()
    assert opened == [tools.BY_KEY["ffmpeg"]["page"]] and ran == ["vlc"]
    d.close()


def test_an_install_that_stopped_isnt_reported_installed(gui, monkeypatch):
    """The installer stopped partway (Tesseract's, exit code 2) and left its program behind: the installer's word
    counts, not the file being there. Not installed, saying why, Install offered again."""
    root, made, pump = gui
    from disc_detective import tools
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    have = {"makemkv": "C:/MakeMKV/makemkvcon64.exe", "vlc": "C:/VLC", "ffmpeg": None, "tesseract": None}
    monkeypatch.setattr(tools, "find", lambda key, settings=None: have[key])
    monkeypatch.setattr(tools, "winget", lambda: "winget.exe")
    monkeypatch.setattr(tools, "found_broken", lambda key: None)

    def install(key, log=None):
        have[key] = "C:/ffmpeg/bin/ffmpeg.exe"                         # (left behind: there, though broken)
        return False, "the installer stopped before it finished (exit code 2)"
    monkeypatch.setattr(tools, "install", install)
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda *a, **k: True)
    d = dd_app.SettingsDialog(root, app)
    d.tool_rows["ffmpeg"][1].invoke()
    assert pump(lambda: d.installing is None and "ffmpeg" in d.failed, 5)
    note, btn = d.tool_rows["ffmpeg"][:2]
    assert note.cget("text") == "Not installed: The installer stopped before it finished (exit code 2)."
    assert btn.winfo_manager() and btn.cget("text") == "Install…"
    d.close()


def test_a_program_of_your_own_is_set_with_find_and_cleared_with_automatic(gui, monkeypatch, tmp_path):
    """Programs, each one's row: Find… sets a copy of your own (saved, used from then on: FFmpeg's, wherever it's
    run); one that isn't there says so; Automatic goes back to the one found, or Install."""
    root, made, pump = gui
    from disc_detective import tools
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    monkeypatch.setattr(tools, "winget", lambda: "winget.exe")
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(tools, "runs", lambda name, path: True)
    mine = tmp_path / "ffmpeg.exe"
    mine.write_bytes(b"")
    d = dd_app.SettingsDialog(root, app)
    note, btn, pick, auto = d.tool_rows["ffmpeg"]
    assert note.cget("text").startswith("Not installed") and btn.winfo_manager() and not auto.winfo_manager()
    monkeypatch.setattr(dd_app.filedialog, "askopenfilename", lambda **k: str(mine))
    pick.invoke()
    assert d.tool_paths["ffmpeg"] == ("✓ %s" % mine, "Set by you: %s" % mine)
    assert not btn.winfo_manager() and auto.winfo_manager()
    assert dd_app.load_settings()["ffmpeg"] == str(mine) and tools.which("ffmpeg") == str(mine)
    mine.unlink()
    d.refresh_tools()
    assert note.cget("text") == "Not found where you set it: %s" % mine and "ffmpeg" not in d.tool_paths
    auto.invoke()
    assert note.cget("text").startswith("Not installed") and btn.winfo_manager() and not auto.winfo_manager()
    assert dd_app.load_settings()["ffmpeg"] == "" and tools.which("ffmpeg") is None
    d.close()


def test_a_long_program_path_is_one_line_its_whole_on_a_click(gui, monkeypatch):
    """A path too long for its row: ✓ and one line, ending in an ellipsis; hovering shows it all."""
    root, made, pump = gui
    from disc_detective import tools
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    long = "C:/Users/someone/AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0.2-full_build/bin/ffmpeg.exe"
    have = {"makemkv": "C:/MakeMKV/makemkvcon64.exe", "vlc": "C:/VLC", "ffmpeg": long, "tesseract": "C:/t.exe"}
    monkeypatch.setattr(tools, "find", lambda key, settings=None: have[key])
    monkeypatch.setattr(tools, "winget", lambda: "winget.exe")
    d = dd_app.SettingsDialog(root, app)
    note = d.tool_rows["ffmpeg"][0]
    assert pump(lambda: str(note.cget("text")).endswith("…"), 3)
    assert str(note.cget("text")).startswith("✓ C:/Users/") and "\n" not in str(note.cget("text"))
    assert d.tool_rows["makemkv"][0].cget("text") == "✓ C:/MakeMKV/makemkvcon64.exe"     # (short: whole)
    d.tool_tips["ffmpeg"].show()                 # (the pointer resting on it)
    tip = d.tool_tips["ffmpeg"].tip
    assert tip is not None
    labels = [w for w in tip.winfo_children()[0].winfo_children()]
    assert labels[0].cget("text") == long
    d.close()


def test_a_tool_whose_files_the_app_has_open_is_installed_after_a_restart(gui, monkeypatch):
    """Install, the app having the tool's files open (VLC's library, after Detect titles): its installer couldn't
    replace them, so a restart is offered. Yes: the install is kept for the next start, the app started again,
    this one closed. That next start waits for this one to close, then installs it, not asking again."""
    root, made, pump = gui
    from disc_detective import tools
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    have = {"makemkv": "C:/MakeMKV/makemkvcon64.exe", "vlc": "C:/VLC", "ffmpeg": "C:/ffmpeg.exe", "tesseract": "C:/t.exe"}
    monkeypatch.setattr(tools, "find", lambda key, settings=None: have[key])
    monkeypatch.setattr(tools, "winget", lambda: "winget.exe")
    monkeypatch.setattr(tools, "folders_of", lambda key, settings=None: ["C:/VLC"] if key == "vlc" else [])
    monkeypatch.setattr(tools, "loaded_from", lambda folder: ["C:/VLC/libvlc.dll"] if folder == "C:/VLC" else [])
    started, ran = [], []
    monkeypatch.setattr(dd_app.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    monkeypatch.setattr(tools, "install", lambda key, log=None: ran.append(key) or (True, "Successfully installed"))
    closing = []
    real_after = app.root.after
    monkeypatch.setattr(app.root, "after", lambda ms, fn=None, *a: closing.append(fn) if fn == app.root.destroy else None)
    asked = []
    monkeypatch.setattr(dd_app.messagebox, "askyesno", lambda title, text, **k: asked.append(text) or True)
    d = dd_app.SettingsDialog(root, app)
    d.get_tools(["vlc"])
    assert len(asked) == 2 and "VLC's files open" in asked[1]           # (agreed to, then the restart offered)
    assert started == [dd_app.relaunch_command()] and closing == [app.root.destroy] and not ran
    job = dd_app.load_settings()["install_on_start"]
    assert job == {"tools": ["vlc"], "after": os.getpid()}
    d.close()
    # (the next start: the settings as saved; its own window, so the polling the after-patch held back runs)
    monkeypatch.setattr(app.root, "after", real_after)
    alive = {"old": True}
    monkeypatch.setattr(tools, "still_running", lambda pid: alive["old"])
    app.settings = dd_app.load_settings()
    app.resume_installs()
    pump(lambda: False, 0.6)
    assert not ran                              # (the old one still closing: waited for)
    alive["old"] = False
    assert pump(lambda: ran == ["vlc"], 5)
    assert "install_on_start" not in dd_app.load_settings()


def test_a_piece_of_a_named_title_says_whose():
    """Edit titles and Choose titles: a piece of a named title says whose it is (as a copy does), not a
    blank type -- the film's own pieces too, the film built of them (Finding Nemo's: the user's, 2026-12-07,
    nothing to label there); a piece of no title named, and other titles, say nothing of it."""
    seg = lambda note: {"role": "segment", "note": note}
    assert dd_app.piece_text(seg("part 2 of 3 of 00753.mpls (Pepe's Pick Up Pointers), which plays it whole")) == \
        "Part 2 of 3 of 00753.mpls"
    assert dd_app.piece_text(seg("a piece of 00746.mpls (This Elevator), which plays it whole")) == "Piece of 00746.mpls"
    assert dd_app.piece_text(seg("a piece of the film")) == ""
    # (the film's own pieces, the film built of them -- Finding Nemo's 00820: greyed as a piece, nothing to label)
    assert dd_app.piece_text(seg("part of the film (one piece of 00800.mpls)")) == "Piece of 00800.mpls"
    assert dd_app.piece_text(seg("part 2 of 5 of 00800.mpls, which plays it whole")) == "Part 2 of 5 of 00800.mpls"
    assert dd_app.piece_text({"role": "junk", "note": "part 1 of 2 of 00001.mpls"}) == ""


def test_a_fields_instructions_a_line_a_part():
    """Under each field of the submit guide, its instructions in small print, a line for each part ("; ", ". "), each
    begun with a capital; never split inside brackets."""
    assert dd_app.hint_lines("the barcode's number: on the case; the disc never carries it. Their form needs it") == (
        "The barcode's number: on the case\nThe disc never carries it\nTheir form needs it")
    assert dd_app.hint_lines('what sets it apart ("Disc 1" in a set; both names on a double feature)') == (
        'What sets it apart ("Disc 1" in a set; both names on a double feature)')
    assert dd_app.hint_lines("amazon.com/dp/B002CAWNHE") == "Amazon.com/dp/B002CAWNHE"
    assert dd_app.hint_lines("") == ""


def test_a_newer_version_shows_on_the_about_link_and_inside(gui, monkeypatch):
    """No popup: a newer version seen (with the weekly index, or by opening About) puts an upgrade icon on the About
    link, highlighted; About says what's out and how to update, and looks again as it opens. Working offline, it
    doesn't look."""
    import json
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    monkeypatch.setattr(dd_app.di, "VERSION", "0.3")
    rel = {"version": "0.4", "url": "https://github.com/x/releases/tag/v0.4", "notes": "", "published": "2027-01-01",
           "assets": {}}
    with open(os.path.join(core.data_home(), core.UPDATE_FILE), "w", encoding="utf-8") as fh:
        json.dump({"checked": "2027-01-02", "release": rel}, fh)
    app = dd_app.App(root)
    assert str(app.about_link.cget("style")) == "FootLinkNew.TLabel" and app.update["version"] == "0.4"
    assert str(dd_app.th.icon("upgrade")) in str(app.about_link.cget("image"))
    # opened: says so, and looks again (still 0.4 the newest)
    looked = []
    monkeypatch.setattr(dd_app.di, "check_for_update", lambda: looked.append(1) or rel)
    opened = []
    monkeypatch.setattr(dd_app.webbrowser, "open", opened.append)
    app.about()
    texts = lambda: [str(w.cget("text")) for w in made_widgets(app.about_win.news) if w.winfo_class() == "TLabel"]
    assert pump(lambda: looked, 5)
    root.update()
    assert "  Version 0.4 is out (you have 0.3)" in texts() and any("git pull" in t for t in texts())
    link = next(w for w in made_widgets(app.about_win.news) if w.winfo_class() == "TLabel"
                and w.cget("text") == "What's new, and the downloads")
    link.event_generate("<Button-1>")
    assert opened == [rel["url"]]
    app.about_win.top.destroy()
    # updated since (this is 0.4 now): no icon, and About says it's the newest
    monkeypatch.setattr(dd_app.di, "VERSION", "0.4")
    app.about()
    assert pump(lambda: "You have the newest version." in texts(), 5)
    assert str(app.about_link.cget("style")) == "FootLink.TLabel"
    app.about_win.top.destroy()
    # GitHub out of reach: said so
    monkeypatch.setattr(dd_app.di, "check_for_update", lambda: (_ for _ in ()).throw(OSError("offline")))
    app.about()
    assert pump(lambda: "Couldn't reach GitHub to look for a newer version." in texts(), 5)
    app.about_win.top.destroy()
    # working offline: not looked for
    looked.clear()
    monkeypatch.setattr(dd_app.di, "check_for_update", lambda: looked.append(1) or rel)
    orig = app.scan_args
    monkeypatch.setattr(app, "scan_args", lambda: (lambda a: (setattr(a, "offline", True), a)[1])(orig()))
    app.about()
    root.update()
    assert "Working offline: not looking for a newer version." in texts() and not looked
    app.about_win.top.destroy()


def test_the_main_movies_and_episodes_anchored_for_the_menus_search():
    """anchored_titles: the disc's main movies and episodes, by their labels where they have one (MainMovie, Episode),
    else by the scan (the film and its other cuts; episodes); a DVD crawl's by title number."""
    rep = {"titles": [{"id": "Title 1", "role": "feature"}, {"id": "Title 2", "role": "version"},
                      {"id": "Title 3", "role": "extra"}, {"id": "Title 4", "role": "episode"},
                      {"id": "Title 5", "role": "feature"}],
           "labels": {"Title 3": {"type": "MainMovie"}, "Title 5": {"type": "Extra"}}}
    assert dd_scan.anchored_titles(rep, number=True) == {1: "main", 2: "main", 3: "main", 4: "episode"}
    bd = {"titles": [{"id": "00030.mpls", "role": "extra"}, {"id": "00059.mpls", "role": "feature"}], "labels": {}}
    assert dd_scan.anchored_titles(bd) == {"00059.mpls": "main"}


def test_titles_the_disc_wouldnt_read_all_of_are_marked(gui, monkeypatch, tmp_path):
    """Where the disc wouldn't read a title's video (a CRC error), and a title MakeMKV read short: a warning
    icon by each such title in Choose titles and Edit titles, its note saying the disc had read errors there; a READ
    ERRORS pill on the rip card (a click: Edit titles) only while such a title is being ripped. A menu's stream that
    wouldn't read (Hitch's film's pop-up menu) is the log's alone: the rip never reads it."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    rep = {"content_hash": "7" * 32, "format": "Blu-ray", "kind": "movie", "best_guess": "Film (2005)", "path": str(tmp_path),
           "candidates": [{"kind": "movie", "name": "Film", "year": 2005, "imdb_id": "tt0000002", "score": 90}],
           "titles": [{"id": "00034.mpls", "role": "feature", "duration": 7096},
                      {"id": "00009.mpls", "role": "extra", "duration": 229}], "labels": {},
           "unreadable": [{"file": "00038.m2ts", "what": "video", "error": "Data error (cyclic redundancy check). (os error 23)",
                           "titles": ["00034.mpls"]}]}
    monkeypatch.setattr(app, "lab_short", lambda r: [{"id": "00009.mpls", "seconds": 40}])
    app.extras.set(True)
    app.rep = rep
    app.show_plan_summary()                 # (the rip card shown, its pills with it)
    assert app.trouble_tag.winfo_manager() and "read errors" in app.trouble_note()   # (on the card)
    opened = []
    monkeypatch.setattr(app, "edit_titles", lambda: opened.append(1))
    on_screen(pump, app.trouble_badge)      # (drawn before it's clicked: macOS drops events to a widget not shown)
    app.trouble_badge.event_generate("<Button-1>")
    assert opened
    warning = str(dd_app.th.icon("warning"))

    def marked(top):
        out, todo = [], [top]
        while todo:
            w = todo.pop()
            todo.extend(w.winfo_children())
            img = w.cget("image") if isinstance(w, dd_app.ttk.Label) else ()
            if warning in [str(x) for x in (img if isinstance(img, (tuple, list)) else [img])]:
                out.append(w)
        return out
    picker = dd_app.TitlePicker(root, app)
    assert len(marked(picker.top)) == 2
    picker.top.destroy()
    d = dd_app.TitlesDialog(root, app, rep["content_hash"], "Film", rep=rep)
    assert len(marked(d.top)) == 2
    assert d.trouble["00034.mpls"][0]["what"] == "video"
    assert d.trouble["00009.mpls"][0]["what"] == "short"
    assert dd_app.trouble_tip(d.trouble["00034.mpls"]) == "The disc had read errors affecting this title. The log has the details."
    d.close()
    app.selected = {"00009.mpls"}         # (only the extra read short: still a title being ripped)
    app.show_waiting()
    assert app.trouble_tag.winfo_manager() and "1 title you're ripping" in app.trouble_note()
    monkeypatch.setattr(app, "lab_short", lambda r: [])     # (the film's video alone, the film not ripped: no pill)
    app.show_waiting()
    assert not app.trouble_tag.winfo_manager()
    app.selected = None
    app.extras.set(False)
    app.show_waiting()
    assert app.trouble_tag.winfo_manager()            # (the film ripped again)
    # (Hitch: only the film's pop-up menu wouldn't read, 00039; its rip never reads it: no pill, no icon, the log's)
    rep["unreadable"] = [{"file": "00039.m2ts", "what": "menu", "error": "Data error", "titles": ["00034.mpls"]}]
    app.show_waiting()
    assert not app.trouble_tag.winfo_manager()
    picker = dd_app.TitlePicker(root, app)
    assert not marked(picker.top)
    picker.top.destroy()


def test_a_scans_data_fetched_on_the_way_gives_back_the_busy_bar(gui, monkeypatch):
    """Data a scan downloads or builds as it goes (the IMDb index): its percentage on the bar while it's fetched,
    then the busy bar again for the scan's own steps -- not left at 100% to the end, the user's."""
    root, made, pump = gui
    monkeypatch.setattr(dd_app.App, "maybe_first_run", lambda self: None)
    app = dd_app.App(root)
    app.show_progress(True, indeterminate=True)
    app._on_progress("IMDb index", 50 * 2**20, 100 * 2**20)
    root.update()
    assert app.progress.cget("mode") == "determinate" and app.status_pct.cget("text") == "50%"
    app._on_progress("IMDb index", 80 * 2**20, 100 * 2**20)
    assert app.progress.cget("value") == 800
    app._on_progress("IMDb index", 100 * 2**20, 100 * 2**20)
    root.update()
    assert app.progress.cget("mode") == "indeterminate" and app.status_pct.cget("text") == ""
