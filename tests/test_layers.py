"""Where a disc's layers turn and where in a title each turn falls (layers.py): the drive's answers and Windows'
file pieces as read from Enchanted's DVD, Serenity's Blu-ray and Batman Begins 4K in the Pioneer."""
import struct
import sys

import pytest

from disc_detective import layers


def dvd_answer(layer_count, one_way, end_l0):
    """READ DISC STRUCTURE's answer for a DVD (format 0): its header, then the layer descriptor's first 16 bytes."""
    kind = ((layer_count - 1) << 5) | (0x10 if one_way else 0)
    return bytes(4) + bytes([0x01, 0x0F, kind, 0]) + struct.pack(">III", 0x30000, 0xF6BF7F, end_l0)


def bd_answer(*layers_at):
    """READ DISC STRUCTURE's answer for a Blu-ray (format 0): its header, then a disc information unit for each
    layer, its data zone's first and last physical sectors at bytes 24-31."""
    units = b""
    for first, last in layers_at:
        unit = bytearray(layers.DI_UNIT)
        unit[0:2] = b"DI"
        unit[24:32] = struct.pack(">II", first, last)
        units += bytes(unit)
    return struct.pack(">HH", len(units) + 2, 0) + units


def test_a_dvds_layer_turn_is_where_its_layer_0_ends():
    """Enchanted's DVD: two layers, one path out and back; layer 0 ends at physical sector 0x22B7EF."""
    assert layers.dvd_turns(dvd_answer(2, True, 0x22B7EF)) == [2078704]
    assert layers.dvd_turns(dvd_answer(1, True, 0)) == []
    assert layers.dvd_turns(dvd_answer(2, False, 0x22B7EF)) is None      # (each layer read outward: no turn back)
    assert layers.dvd_turns(b"\0" * 8) is None


def test_a_blu_rays_layer_turns_add_up_its_layers():
    """Serenity's two units of 10,731,871 sectors; Batman Begins 4K's of 15,946,975; a third layer turns again."""
    assert layers.bd_turns(bd_answer((0x100000, 0xB3C15E), (0x14C3EA0, 0x1EFFFFE))) == [10731871]
    assert layers.bd_turns(bd_answer((0x100000, 0x10354DE), (0x2FCAB20, 0x3EFFFFE))) == [15946975]
    assert layers.bd_turns(bd_answer((0x100000, 0x10354DE), (0x2FCAB20, 0x3EFFFFE), (0x100000, 0x10354DE))) == [
        15946975, 31893950]
    assert layers.bd_turns(bd_answer((0x100000, 0xB3C15E))) == []
    assert layers.bd_turns(bytes(4)) is None


def test_a_titles_turn_is_its_share_on_the_layers_before():
    """Serenity's film: 00333.m2ts in two pieces, 10,442,880 sectors before the turn of 16,515,969 (63.2%, where its
    speed turned); Enchanted's: its VOBs from sector 652,411, 2,812,366 sectors (50.7%)."""
    serenity = [(287808, 10442880), (10731872, 6073089)]
    assert layers.title_turns(serenity, [10731871]) == [pytest.approx(0.6323, abs=1e-4)]
    assert layers.title_turns([(652411, 2812366)], [2078704]) == [pytest.approx(0.5072, abs=1e-4)]
    assert layers.title_turns([(287808, 1000)], [10731871]) == []       # (an extra all on layer 0)
    assert layers.title_turns([(10731872, 1000)], [10731871]) == []     # (all on layer 1: its curve falls of itself)
    assert layers.title_turns([], [10731871]) == []


def test_a_titles_place_is_spots_along_it_folded_at_the_layer_ends():
    """Where a title sits, for timing it by the speed its place is read at (ripping._Places): points along its
    sectors, folded back at each layer's end (Enchanted's layer 0 ends at 2,078,704: its film's last point, near the
    end of layer 1, sits back in the middle). Its layer told against a full one, or the disc's own if bigger."""
    assert layers.spots([(100, 20)], [], n=2) == [105, 115]
    assert layers.spots([(0, 100), (1000, 100)], [], n=4) == [25, 75, 1025, 1075]       # (by its pieces, in order)
    film = layers.spots([(652411, 2812366)], [2078704])
    assert film[0] == pytest.approx(722720, abs=1) and film[-1] < film[10] and film[-1] == pytest.approx(762940, abs=1)
    assert layers.spots([], [2078704]) == []
    assert layers.layer_size("DVD", [2078704]) == layers.LAYER_SECTORS["DVD"]
    assert layers.layer_size("Blu-ray", [16_000_000]) == 16_000_000                      # (a 4K disc's bigger layer)
    assert layers.layer_size(None, []) is None


def test_a_title_sharing_its_title_set_has_a_place_but_no_turns():
    """A DVD title set's titles share its VOBs (Enchanted's VTS 8: twelve): its sectors place each near enough for its
    speed, but where one of them crosses a layer's end can't be said from them."""
    lay = {"ends": [2078704], "runs": {"Title 14": [(2000000, 200000)], "Title 42": [(652411, 2812366)]},
           "own": {"Title 42"}}
    assert set(layers.turns_in(lay)) == {"Title 42"}
    assert layers.turns_in(None) == {}


def test_a_titles_files_are_its_clips_or_its_own_title_sets_vobs(tmp_path):
    """A Blu-ray playlist's clips in order; a DVD title's set's VOBs (not its menu VOB, _0), unless the set holds other
    titles too (which part is whose, unread)."""
    (tmp_path / "VIDEO_TS").mkdir()
    for name in ("VTS_12_0.VOB", "VTS_12_1.VOB", "VTS_12_2.VOB", "VTS_13_1.VOB"):
        (tmp_path / "VIDEO_TS" / name).write_bytes(b"")
    got = layers.title_files(str(tmp_path), {"id": "Title 42", "group": "VTS 12"})
    assert [p.replace("\\", "/").rsplit("/", 1)[1] for p in got] == ["VTS_12_1.VOB", "VTS_12_2.VOB"]
    assert layers.title_files(str(tmp_path), {"id": "Title 42", "group": "VTS 12"}, shared=True) == []
    got = layers.title_files("E:/", {"id": "00800.mpls", "clip_list": "00001,00002"})
    assert [p.replace("\\", "/") for p in got] == ["E:/BDMV/STREAM/00001.m2ts", "E:/BDMV/STREAM/00002.m2ts"]


def test_no_turns_off_windows_or_from_a_folder(tmp_path, monkeypatch):
    """Off Windows, or a disc copied to a folder (no drive to ask): no turns, the rip's time left as it was."""
    monkeypatch.setattr(layers.sys, "platform", "linux")
    assert layers.layout("E:/", [{"id": "00020.mpls", "clip_list": "00030"}], "Blu-ray") is None
    monkeypatch.undo()
    if sys.platform == "win32":
        assert layers.layout(str(tmp_path), [{"id": "00020.mpls", "clip_list": "00030"}], "Blu-ray") is None
