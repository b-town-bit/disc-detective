"""menu_titles on saved crawls of real discs, against what each disc's menus say, checked by hand.

  DISC_DETECTIVE_CRAWL_CASES  a folder of cases (default: temp/crawl_cases, when it exists): each a disc's crawl
                              ("crawl", as menus.crawl and bdhdmv.read save it) and "expect": the feature, and each
                              extra's [kind, name] -- every extra, so a title that's no extra is one too many.

The menu pictures stay out of the repo (the studios' art): the cases are local, like the layout cases."""
import glob
import json
import os

import pytest

from disc_detective import menus

pytestmark = pytest.mark.dev
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.environ.get("DISC_DETECTIVE_CRAWL_CASES") or os.path.join(HERE, "temp", "crawl_cases")
FILES = sorted(glob.glob(os.path.join(CASES, "*.json")))


@pytest.mark.skipif(not FILES, reason="no crawl cases (temp/crawl_cases)")
@pytest.mark.parametrize("path", FILES, ids=lambda p: os.path.splitext(os.path.basename(p))[0])
def test_crawl_case(path):
    case = json.load(open(path, encoding="utf-8"))
    found = menus.menu_titles(case["crawl"])
    assert found["feature"] == case["expect"]["feature"]
    assert {e["title"]: [e["kind"], e["name"]] for e in found["extras"]} == case["expect"]["extras"]
