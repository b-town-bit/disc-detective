"""The packaged build's parts that can be checked without building: its self-check, and the licences it gathers."""
import os
import sys

import pytest

from disc_detective import selfcheck

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_self_check_passes_from_source():
    """What a build's --self-check asks, asked of this copy: modules, files, RapidOCR reading the app's own font,
    OpenCV decoding, a window drawn (where RapidOCR and OpenCV are installed: Python 3.14 or older)."""
    pytest.importorskip("rapidocr")
    pytest.importorskip("cv2")
    got = {c["name"]: c for c in selfcheck.run()}
    failed = {n: c["said"] for n, c in got.items() if c["required"] and not c["ok"]}
    assert not failed
    assert "DETECTIVE" in got["rapidocr"]["said"].upper()


def test_the_self_check_loads_every_module():
    """The 0.5 build check (2026-12-14): the self-check loaded 21 modules, but the app had 27 -- bdjclass, credits,
    menunotes and menutree, new since 0.4, only imported inside functions. A build leaving one out would pass its
    self-check and fail on the first Java-menu disc or credits scan. Its list names every module in the package."""
    here = os.path.join(os.path.dirname(selfcheck.__file__))
    own = {f[:-3] for f in os.listdir(here) if f.endswith(".py") and not f.startswith("_")} - {"selfcheck"}
    assert own <= set(selfcheck.MODULES), sorted(own - set(selfcheck.MODULES))


def test_the_self_check_reports_a_failure(monkeypatch, tmp_path):
    """A required check that fails: the report says so, with why, and the exit code is 1 (the build stops)."""
    def broken():
        raise AssertionError("read ''")
    monkeypatch.setattr(selfcheck, "CHECKS", (("rapidocr", broken, True), ("windows_ocr", lambda: "n/a", False)))
    report = tmp_path / "r.json"
    assert selfcheck.main([str(report)]) == 1
    import json
    got = json.loads(report.read_text(encoding="utf-8"))
    assert got["ok"] is False and got["checks"][0]["said"].startswith("AssertionError: read ''")


@pytest.mark.skipif(sys.version_info < (3, 11), reason="the build reads pyproject.toml with tomllib (3.11+)")
def test_the_build_gathers_each_bundled_packages_licence(tmp_path):
    """Every package the build carries, its licence files copied (one with none of its own: the text of the licence
    it names), Python's own, and a list; the app's own build tools (PyInstaller's helpers) aren't carried."""
    pytest.importorskip("rapidocr")
    pytest.importorskip("packaging")
    sys.path.insert(0, os.path.join(ROOT, "release"))
    try:
        import build
    finally:
        sys.path.pop(0)
    if not any(d.metadata["Name"].lower() == "pyinstaller" for d in _installed()):
        pytest.skip("PyInstaller isn't installed here")
    names = {build._key(d.metadata["Name"]) for d in build.bundled_packages()}
    assert {"pillow", "rapidocr", "onnxruntime", "hdmv-menus", "numpy", "opencv-python-headless"} <= names
    assert "pyinstaller" in names and not names & {"altgraph", "pefile", "setuptools", "pyinstaller-hooks-contrib"}
    rows = build.gather_licences(str(tmp_path / "licenses"))
    assert rows[0][0] == "Python" and os.path.isfile(tmp_path / "licenses" / "python" / "LICENSE.txt")
    for n in names:
        assert os.listdir(tmp_path / "licenses" / n), n
    listed = (tmp_path / "licenses" / "README.txt").read_text(encoding="utf-8")
    assert "rapidocr" in listed and "Apache-2.0" in listed


def test_the_zip_keeps_symbolic_links_as_links(tmp_path):
    """Linux and macOS builds link each library to one copy: the zip stores the link, not a second copy, and a linked
    folder too (the macOS build was 534 MB unzipped, over half of it twice)."""
    sys.path.insert(0, os.path.join(ROOT, "release"))
    try:
        import build
    finally:
        sys.path.pop(0)
    import stat
    import zipfile
    top = tmp_path / "Disc Detective"
    (top / "libs").mkdir(parents=True)
    (top / "libs" / "big.so").write_bytes(b"x" * 1000)
    try:
        os.symlink(os.path.join("libs", "big.so"), top / "big.so")
        os.symlink("libs", top / "linked", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this system won't make symbolic links here (Windows without Developer Mode)")
    zp = tmp_path / "out.zip"
    assert build.zip_folder(str(top), str(zp)) < 1100
    with zipfile.ZipFile(zp) as z:
        got = {i.filename: i for i in z.infolist()}
        assert set(got) == {"Disc Detective/libs/big.so", "Disc Detective/big.so", "Disc Detective/linked"}
        for link, target in (("big.so", "libs/big.so"), ("linked", "libs")):
            info = got["Disc Detective/" + link]
            assert stat.S_ISLNK(info.external_attr >> 16)
            assert z.read(info).decode().replace("\\", "/") == target


def _installed():
    import importlib.metadata as md
    return list(md.distributions())


def test_a_release_tag_must_match_the_version(monkeypatch):
    """A release tag's build stops when the version still says otherwise (main between releases is "0.4.dev0"):
    zips calling themselves a dev copy, About never finding them older than the release. Builds of a branch or a
    pull request, and the TheDiscDB index's tag, aren't held to it."""
    sys.path.insert(0, os.path.join(ROOT, "release"))
    try:
        import build
    finally:
        sys.path.pop(0)
    monkeypatch.setattr(build, "VERSION", "0.4.dev0")
    wrong = build.tag_mismatch({"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.4"})
    assert "v0.4" in wrong and "0.4.dev0" in wrong
    monkeypatch.setattr(build, "VERSION", "0.4")
    assert build.tag_mismatch({"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.4"}) is None
    assert build.tag_mismatch({"GITHUB_REF_TYPE": "branch", "GITHUB_REF_NAME": "main"}) is None
    assert build.tag_mismatch({"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "discdb-index"}) is None
    assert build.tag_mismatch({}) is None
