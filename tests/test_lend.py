"""A provider that lends the user's own stations their programmes: whose, when, and only when it is turned on."""
import pytest
from conftest import NOON, H
from ovos_bus_client.message import Message

from ovos_media_provider_radio.provider import Programme, RadioProvider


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
    skill.lender = Freeview()
    skill.providers_here["freeview"] = type("Entry", (), {"load": lambda self: lambda **k: skill.lender})()
    skill.radio.load_providers()
    skill.panel._add([{"name": "BBC Radio 4", "url": "https://e.org/4", "country": "GB"}, {"name": "RTÉ", "url": "https://e.org/r", "country": "IE"},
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
    abroad.radio.set("accepted", ["freeview"])
    abroad.radio.set("own", [{"id": "lbc", "name": "LBC", "url": "https://e.org/l"}])
    assert abroad._by_lender() == {}
    monkeypatch.setattr(type(abroad.radio), "country", staticmethod(lambda lang: "GB"))
    assert abroad._by_lender() == {"lend:freeview": {"own/lbc": "LBC"}}


def test_the_screen_says_whose_guide(abroad):
    pages = []
    abroad.radio.set("accepted", ["freeview"])
    abroad.gui.show_html = lambda page, **k: pages.append(page)
    abroad._show("x", [("own/bbc-radio-4", abroad._lineup()["own/bbc-radio-4"], [[NOON, None, "t", ""]])], NOON)
    assert "Freeview-EPG" in pages[0]
