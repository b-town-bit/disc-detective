"""Each drive's speed as its rips showed it (drive_profiles.py), and the rip's time left told from it before any
ripping (ripping._Eta, _Places): modelled on the Pioneer BDR-XD07U's rips of Enchanted's and Muppets from Space's DVDs,
Serenity's Blu-ray and Gladiator's 4K (temp/reader_outputs/rip_traces)."""
import pytest

from disc_detective import core, drive_profiles, ripping

READING = ('DRV:0,0,999,0,"BD-RE PIONEER BD-RW  BDR-XD07U 1.03 SN0123456789","","E:"\n'
           'DRV:1,256,999,0,"","",""\n')


def test_a_drive_is_named_by_model_and_firmware_never_its_serial():
    """MakeMKV names the drive with its serial number last: the profile goes by model and firmware (a reflash is
    another drive), the serial never kept or logged. A reading kept from another drive names none for this one."""
    assert drive_profiles.drive_name(READING, "E:/") == "BD-RE PIONEER BD-RW BDR-XD07U 1.03"
    assert drive_profiles.drive_name(READING, "F:") is None
    assert drive_profiles.without_serial("HL-DT-ST BD-RE BU40N 1.03") == "HL-DT-ST BD-RE BU40N 1.03"


def test_a_makemkv_reading_keeps_no_drives_serial():
    """MakeMKV's readings were kept, and written whole into TheDiscDB packets, with the drive's serial number on its
    DRV line (found 2026-12-19): taken off, the rest of the reading untouched, a drive with none left alone."""
    reading = READING + 'DRV:2,2,999,1,"HL-DT-ST BD-RE BU40N 1.03","DISC","F:"\nTINFO:0,16,0,"00033.mpls"\n'
    clean = core.reading_without_serials(reading)
    assert "SN0123456789" not in clean
    assert clean.splitlines() == ['DRV:0,0,999,0,"BD-RE PIONEER BD-RW  BDR-XD07U 1.03","","E:"'] + reading.splitlines()[1:]
    assert drive_profiles.drive_name(clean, "E:") == "BD-RE PIONEER BD-RW BDR-XD07U 1.03"    # (its profile's the same)


def test_a_discs_kind_is_dvd_blu_ray_or_4k():
    """A 4K disc reads at another speed than a Blu-ray in the same drive (the Pioneer: flat 18.6 MB/s, against 13 at
    a Blu-ray's centre rising outward): its titles' height tells them apart."""
    assert drive_profiles.disc_kind({"format": "DVD"}) == "DVD"
    assert drive_profiles.disc_kind({"format": "Blu-ray", "titles": [{"video_info": {"height": 1080}}]}) == "Blu-ray"
    assert drive_profiles.disc_kind({"format": "Blu-ray", "titles": [{"video_info": {"height": 2160}}]}) == "4K"
    assert drive_profiles.disc_kind({"format": None}) is None


def test_a_drives_profile_starts_at_the_defaults_and_moves_toward_each_rip(tmp_path):
    """A drive never seen starts from the defaults; each rip moves it toward what it measured by how much it ripped
    (a film half way at most, a 6-s extra barely); a slope the rip couldn't show kept. Kept in the library, read back
    by the next rip. Never MakeMKV's opening of the disc: that's the disc's (timed each rip), not the drive's."""
    library = str(tmp_path / "library.sqlite")
    name = "BD-RE PIONEER BD-RW BDR-XD07U 1.03"
    start = ripping.profile_of(library, name, "DVD")
    assert start == dict(drive_profiles.DEFAULTS["DVD"], rips=0)
    film = {"speed": 6.0e6, "slope": None, "seconds": 600.0}
    ripping.learn(library, (name, "DVD"), start, film)
    after = ripping.profile_of(library, name, "DVD")
    assert after["speed"] == pytest.approx(start["speed"] + (6.0e6 - start["speed"]) * drive_profiles.LEARN_MOST)
    assert after["slope"] == start["slope"] and after["rips"] == 1
    assert "opening" not in after
    extra = drive_profiles.learned(after, {"speed": 20e6, "slope": 0.0, "seconds": 6.0})
    assert extra["speed"] - after["speed"] < 0.01 * (20e6 - after["speed"])
    assert ripping.profile_of(library, name, "4K") == dict(drive_profiles.DEFAULTS["4K"], rips=0)    # (its own kind)
    ripping.learn(None, (name, "DVD"), after, film)                       # (no library: nothing kept, no error)
    ripping.learn(library, (None, "DVD"), after, film)                    # (no drive name: nothing kept)
    con = core.library_open(library)
    assert con.execute("SELECT COUNT(*) FROM drive_profiles").fetchone()[0] == 1
    con.close()


def test_a_rip_tells_nothing_while_makemkv_first_opens_the_disc():
    """Muppets from Space's DVD (2026-12-19): its film starts at the disc's middle, its first 20 s read slowest, and
    timed from them it was told 2.8 min long, easing holding it there ~7 min. With the drive's profile, the time left's
    told as soon as the first title's ripping begins: each title along where it sits (Enchanted's line timed this
    film at 511 s; it took 520). MakeMKV's wait to open the disc before each title is the disc's own (60 s here, 100
    on Enchanted, in one drive): nothing's told while the first runs (the moving bar), then it's the wait for each
    title after."""
    film_at = [100_000 + 95_000 * k for k in range(20)]
    plan = [{"seconds": 5291, "bytes": 4.165e9, "spots": film_at}, {"seconds": 125, "bytes": 73e6, "spots": [2.06e6] * 20}]
    speed = lambda x: (5.0e6 ** 2 * (1 + 2.0e-6 * x)) ** 0.5
    ripping_s = sum(4.165e9 / 20 / speed(x) for x in film_at) + sum(73e6 / 20 / speed(2.06e6) for _ in range(20))
    now = [0.0]
    for opening in (60.0, 100.0):
        now[0] = 0.0
        eta = ripping._Eta(plan, clock=lambda: now[0], layer=2_295_104, profile={"speed": 5.0e6, "slope": 2.0e-6})
        assert eta.left(0, 0.0) is None
        now[0] = opening / 2
        assert eta.left(0, 0.0) is None                 # (still opening: the moving bar)
        now[0] = opening
        assert eta.left(0, 1e-6) == pytest.approx(ripping_s + opening, abs=2)   # (the extra's wait: this disc's)
    assert ripping._Eta(plan, clock=lambda: now[0]).left(0, 0.0) is None     # (no places: told after WARMUP, as before)


def test_a_single_film_shows_the_drives_slope_by_its_stretches():
    """A rip of one film teaches the profile its slope: its stretches of ripping (each CURVE_STEP) sit along the disc,
    the film's middle read faster than its start (Muppets' film: 5.2 MB/s near the centre, 10.8 near the edge). Too
    close together to show it (one short extra): the slope's not measured; the speed at the layer's start is, worked
    back from the extra's along the profile's slope."""
    plan = [{"seconds": 5000, "bytes": 4e9, "spots": [100_000 + 95_000 * k for k in range(20)]}]
    eta = ripping._Eta(plan, clock=lambda: now[0], layer=2_295_104, profile=dict(drive_profiles.DEFAULTS["DVD"]))
    now = [0.0]
    done, t = 0.0, 0.0
    eta.left(0, 0.0)
    while done < 1.0:                           # (the drive at 5 MB/s at sector 0, its speed squared 2e-6 a sector up)
        place = plan[0]["spots"][min(19, int(done * 20))]
        t += 1.0
        done = min(1.0, done + (25e12 * (1 + 2e-6 * place)) ** 0.5 / 4e9)
        now[0] = t
        eta.left(0, done)
    got = eta.measured()
    assert got["slope"] == pytest.approx(2e-6, rel=0.15) and got["speed"] == pytest.approx(5e6, rel=0.1)
    assert got["seconds"] == pytest.approx(t - 1, abs=1) and "opening" not in got
    short = ripping._Eta([{"seconds": 60, "bytes": 30e6, "spots": [2e6] * 20}], clock=lambda: now[0], layer=2_295_104,
                         profile={"speed": 4e6, "slope": 2e-6})
    now[0] = 0.0
    short.left(0, 0.0)
    for k in range(1, 61):                     # (6 s at 5 MB/s, told each 0.1 s: its ripping timed from the first)
        now[0] = k / 10
        short.left(0, k / 60)
    got = short.measured()
    assert got["slope"] is None and got["speed"] == pytest.approx(5e6 / (1 + 2e-6 * 2e6) ** 0.5, rel=0.03)
