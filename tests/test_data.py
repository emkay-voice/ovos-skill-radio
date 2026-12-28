"""Every language has every text."""
import re

import pytest
from conftest import LANGS, ROOT, load

FILES = ["controlpanel.json", "radio.json", "sentences.json", "skill.json", "radio.voc",
         *[f"{n}.intent" for n in ("after", "latest", "list", "now", "this", "when")], "which_room.dialog"]


def shape(x):
    return {k: shape(v) for k, v in x.items()} if isinstance(x, dict) else sorted(re.findall(r"{\w+}", x)) if isinstance(x, str) else None


@pytest.mark.parametrize("lang", LANGS)
def test_texts(lang):
    here, english = ROOT / "locale" / lang, ROOT / "locale" / "en-US"
    assert sorted(f.name for f in here.iterdir()) == sorted(FILES)
    for name in ("controlpanel.json", "radio.json"):
        assert shape(load(here / name)) == shape(load(english / name)), name
    days = load(here / "radio.json")["days"]
    assert len(days["weekdays"]) == 7 and days["tonight"] and days["tomorrow"]
    s = load(here / "sentences.json")
    assert all("{N}" in x for x in s["on"]) and "{when}" in s["on"][-1] and "{when}" not in s["on"][0] and all("{programme}" in x for x in s["asked"])
    assert len(s["on"]) <= 5


@pytest.mark.parametrize("lang", LANGS)
def test_no_sentence_takes_what_is_not_about_the_radio(lang):
    words = re.compile(r"r[aàá]di|irrat", re.I)
    for name in ("after", "list", "now", "this", "when"):
        for line in (ROOT / "locale" / lang / f"{name}.intent").read_text(encoding="utf-8").splitlines():
            assert words.search(line), line


def test_the_panel():
    page, texts = load(ROOT / "controlpanel.json"), load(ROOT / "locale/en-US/controlpanel.json")
    used = set(re.findall(r"'(radio\.\w+)'", str(page)))
    assert used <= set(texts) and page["bus"] == "ovos.radio."
    code, bus = (ROOT / "__init__.py").read_text(encoding="utf-8"), (ROOT / "docs/bus.yaml").read_text(encoding="utf-8")
    for message in re.findall(r"'(?:send|query)': 'ovos\.radio\.([\w.]+)'", str(page)):
        assert f'("{message}"' in code and f"ovos.radio.{message}:" in bus, message


def test_the_panel_takes_the_page():
    """A list's meta is a label: a bare "{field}" makes the control panel leave the whole page out."""
    for block in load(ROOT / "controlpanel.json")["blocks"]:
        if "meta" in block:
            assert not str(block["meta"]).startswith("{") or isinstance(block["meta"], dict), block["meta"]
