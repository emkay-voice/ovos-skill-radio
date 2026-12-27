"""A provider that lends the user's own stations their programmes: whose, when, and only when it is turned on."""
import json

import pytest
from conftest import NOON, H
from ovos_bus_client.message import Message

from ovos_skill_radio import own
from ovos_skill_radio.provider import Programme, RadioProvider


class Freeview(RadioProvider):
    name, title, days, steady, lends, terms = "freeview", "Freeview-EPG", 7, True, ("GB", "IE"), {"en-US": "Read this"}

    def __init__(self):
        super().__init__()
        self.asked = []

    def stations(self, lang, country):
        return []

    def known(self, country):
        return ["RTÉ", "BBC Radio 4"] + [f"Station {i}" for i in range(9)] if country == "IE" else ["BBC Radio 4", "RTÉ"] + [f"Station {i}" for i in range(9)]

    def lend(self, start, end, stations):
        self.asked.append(stations)
        return {s: [Programme(NOON - H, n + " now", NOON + H)] for s, n in stations.items() if n != "Unknown"}


def ask(skill, name, /, **data):
    answers = []
    skill.bus.on(f"ovos.radio.{name}.response", lambda m: answers.append(m.data))
    skill.bus.emit(Message(f"ovos.radio.{name}", data))
    return answers[-1]


@pytest.fixture
def abroad(skill):
    skill.lender = skill._providers["freeview"] = Freeview()
    skill._add([{"name": "BBC Radio 4", "url": "https://e.org/4", "country": "GB"}, {"name": "RTÉ", "url": "https://e.org/r", "country": "IE"},
                {"name": "Unknown", "url": "https://e.org/u", "country": "GB"}, {"name": "LBC", "url": "https://e.org/l", "country": "SE"}])
    return skill


def titles(skill, id_, **more):
    return [r[2] for r in (skill._programmes(NOON, NOON + 3 * H, **more) or {}).get(id_) or []]


def test_not_before_the_terms_are_read(abroad):
    assert titles(abroad, "own/bbc-radio-4") == [] and not abroad.lender.asked
    row = next(r for r in ask(abroad, "providers")["items"] if r["id"] == "freeview")
    assert row["about"] == "Read this" and row["ask"] and not row["on"]


def test_a_station_gets_its_countrys_programmes(abroad):
    ask(abroad, "provider.turn", id="freeview")
    assert titles(abroad, "own/bbc-radio-4", ask=False) == [] and not abroad.lender.asked                # nobody has asked
    assert titles(abroad, "own/bbc-radio-4") == ["BBC Radio 4 now"] and titles(abroad, "own/rté") == ["RTÉ now"]
    assert titles(abroad, "own/lbc") == titles(abroad, "own/unknown") == []
    assert abroad.lender.asked == [{"own/bbc-radio-4": "BBC Radio 4", "own/rté": "RTÉ", "own/unknown": "Unknown"}]     # once, and not about LBC
    abroad._now = lambda: NOON + 10 * H
    assert titles(abroad, "own/rté") and len(abroad.lender.asked) == 1                                     # it is steady
    ask(abroad, "provider.turn", id="freeview")
    assert titles(abroad, "own/bbc-radio-4") == []                                                        # off again


def test_no_country_is_here(abroad, monkeypatch):
    abroad.settings["accepted"] = ["freeview"]
    abroad.settings["own"] = [{"id": "lbc", "name": "LBC", "url": "https://e.org/l"}]
    assert abroad._by_lender() == {}
    monkeypatch.setattr(type(abroad), "_country", lambda self: "GB")
    assert abroad._by_lender() == {"lend:freeview": {"own/lbc": "LBC"}}


def test_the_catalogue_says_where_from():
    told = b'[{"name": "LBC", "url": "https://e.org/l", "countrycode": "gb"}]'
    assert own.look_up("lbc", lambda a: told)[0]["country"] == "GB"


def test_the_screen_says_whose_guide(abroad):
    abroad.settings["accepted"], pages = ["freeview"], []
    abroad.gui.show_html = lambda page, **k: pages.append(page)
    abroad._show("x", [("own/bbc-radio-4", abroad._lineup()["own/bbc-radio-4"], [[NOON, None, "t", ""]])], NOON)
    assert "Freeview-EPG" in pages[0]


@pytest.fixture
def suggesting(skill):
    skill.lender = skill._providers["freeview"] = Freeview()
    skill.asked = []

    def fetch(address, **k):
        skill.asked.append(address)
        land = address.rpartition("countrycode=")[2] if "countrycode" in address else ""
        told = [("BBC Radio 4 Extra", "https://e.org/x", "GB"), ("BBC Radio 4 (64k)", "http://e.org/64", "GB"), ("BBC Radio 4 (128k)", "https://e.org/128", "GB"),
                ("BBC Radio 4", "https://elsewhere.org/4", "RU"), ("RTÉ", "https://e.org/r", "IE")]
        return json.dumps([{"name": n, "url": u, "countrycode": c} for n, u, c in told
                           if (c == land if land else "radio%204" in address and "4" in n)]).encode()
    skill._fetch = fetch
    return skill


def names(answer):
    return [i["name"] for i in answer["items"]]


def test_a_few_are_suggested_when_it_is_turned_on(suggesting):
    assert ask(suggesting, "suggestions")["items"] == []
    ask(suggesting, "provider.turn", id="freeview")
    first = ask(suggesting, "suggestions")["items"]
    assert [i["name"] for i in first] == ["BBC Radio 4", "RTÉ", "Station 0", "Station 1", "Station 2", "Station 3"] and first[0]["more"] == "Freeview-EPG"
    assert not suggesting.asked                      # nobody has asked the net
    assert ask(suggesting, "station.add", id=first[0]["id"]) == {"added": 1}
    assert suggesting._get("own") == [{"id": "bbc-radio-4", "name": "BBC Radio 4", "url": "https://e.org/128", "country": "GB"}]      # https, and that station
    assert names(ask(suggesting, "suggestions")) == ["RTÉ", "Station 0", "Station 1", "Station 2", "Station 3"]                       # no other instead of it
    assert ask(suggesting, "station.add", id=first[1]["id"]) == {"added": 1} and suggesting._get("own")[-1]["country"] == "IE"
    assert ask(suggesting, "station.add", id=first[2]["id"]) == {"error": "radio.own_none"} == ask(suggesting, "station.add", id="known:freeview/Made up")
    ask(suggesting, "provider.turn", id="freeview")
    assert ask(suggesting, "suggestions")["items"] == []


def test_the_search_knows_what_it_can_lend_to(suggesting):
    assert not any("with programmes" in i["more"] for i in ask(suggesting, "search", search="radio 4")["items"])       # it is off
    ask(suggesting, "provider.turn", id="freeview")
    items = ask(suggesting, "search", search="radio 4")["items"]
    assert [(i["name"], "with programmes" in i["more"]) for i in items] == [("BBC Radio 4", True), ("BBC Radio 4 Extra", False), ("BBC Radio 4", False)]
    assert items[2]["more"].startswith("RU")         # another country's: listed, but without programmes
    assert names(ask(suggesting, "search", search="station 7")) == ["Station 7"]
