"""The public guides of whole countries: whose programme is whose, and that they are read once and only when needed."""
import datetime
import gzip

import pytest
from conftest import NOON, H

from ovos_skill_radio import guides, own


def stamp(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def xml(**channels):
    """{id: name}; each sends "<name> now" and "<name> next"."""
    out = "<tv>" + "".join(f'<channel id="{i}">\n<display-name>{n}</display-name></channel>' for i, n in channels.items())
    for i, n in channels.items():
        for start, what in ((NOON - H, "now"), (NOON + H, "next")):
            out += f'<programme start="{stamp(start)}" stop="{stamp(start + 2 * H)}" channel="{i}"><title>{n} {what}</title><desc>About</desc></programme>\n'
    return gzip.compress((out + "</tv>").encode())


FILE = xml(a="BBC Radio 4 FM", b="BBC Radio 4 LW", c="Heart Radio", d="Arts &amp; Talk", e="GB News HD", f="RTÉ Radio 1", g="LBC")


@pytest.mark.parametrize("name, theirs", [
    ("BBC Radio 4 (128k)", "BBC Radio 4 FM"), ("BBC RADIO 4 LW", "BBC Radio 4 LW"), ("Heart UK", "Heart Radio"), ("Heart London 106.2 [AAC]", "Heart Radio"),
    ("LBC Radio", "LBC"), ("GB News", None), ("BBC Radio 4 Extra", None), ("Heart 80s", None), ("Radio", None), ("", None)])
def test_whose_programmes(name, theirs):
    names = ["BBC Radio 4 FM", "BBC Radio 4 LW", "Heart Radio", "LBC", "GB News HD"]
    assert guides.match({"x": name}, names) == ({theirs: ["x"]} if theirs else {})


@pytest.fixture
def abroad(skill, monkeypatch):
    """Two British stations, an Irish and a Swedish P1, all found in the catalogue."""
    skill.fetched = []
    skill._fetch = lambda a: skill.fetched.append(a) or FILE
    skill._add([{"name": "BBC Radio 4", "url": "https://e.org/4", "country": "GB"}, {"name": "Heart UK", "url": "https://e.org/h", "country": "GB"},
                {"name": "RTÉ Radio 1", "url": "https://e.org/r", "country": "IE"}, {"name": "LBC", "url": "https://e.org/l", "country": "SE"}])
    return skill


def titles(skill, id_, **more):
    return [r[2] for r in (skill._programmes(NOON, NOON + 3 * H, **more) or {}).get(id_) or []]


def test_a_station_gets_its_countrys_programmes(abroad):
    assert titles(abroad, "own/bbc-radio-4", ask=False) == [] and not abroad.fetched      # nobody has asked
    assert titles(abroad, "own/bbc-radio-4") == ["BBC Radio 4 FM now", "BBC Radio 4 FM next"]
    assert titles(abroad, "own/heart-uk")[0] == "Heart Radio now" and titles(abroad, "own/rté-radio-1")[0] == "RTÉ Radio 1 now"
    assert titles(abroad, "own/lbc") == []                                                # not from there, whatever its name is
    assert len([a for a in abroad.fetched if "Freeview" in a]) == 1                       # one file, read once
    abroad._now = lambda: NOON + 10 * H
    titles(abroad, "own/heart-uk")
    assert len([a for a in abroad.fetched if "Freeview" in a]) == 1                       # and not again the same day


def test_they_can_be_turned_off(abroad):
    abroad.settings["guides"] = False
    assert titles(abroad, "own/bbc-radio-4") == [] and not abroad.fetched


def test_no_country_is_here(skill, monkeypatch):
    skill._add([{"name": "LBC", "url": "https://e.org/l"}])
    assert skill._by_guide() == {}
    monkeypatch.setattr(type(skill), "_country", lambda self: "GB")
    assert skill._by_guide() == {"guide:GB": {"own/lbc": "LBC"}}


def test_the_catalogue_says_where_from():
    told = b'[{"name": "LBC", "url": "https://e.org/l", "countrycode": "gb"}]'
    assert own.look_up("lbc", lambda a: told)[0]["country"] == "GB"


def test_the_screen_says_whose_guide(abroad):
    abroad._programmes(NOON, NOON + H)
    pages = []
    abroad.gui.show_html = lambda page, **k: pages.append(page)
    lineup = abroad._lineup()
    abroad._show("x", [("own/heart-uk", lineup["own/heart-uk"], [[NOON, None, "t", ""]])], NOON)
    assert "Freeview-EPG" in pages[0]
