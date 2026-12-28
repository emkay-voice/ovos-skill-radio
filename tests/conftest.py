"""Shared fixtures. The package is installed (pip install -e .), so it is imported as ovos_skill_radio."""
import itertools
import json
import os
import tempfile
from pathlib import Path

# keep the tests' configuration and data out of the user's folders
_TMP = tempfile.mkdtemp(prefix="radio-tests-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(_TMP, "config")
os.environ["XDG_DATA_HOME"] = os.path.join(_TMP, "data")

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
#: Emkay's languages (emkay-voice/design's languages.json) have every text
LANGS = ["ca-ES", "da-DK", "de-DE", "en-US", "es-ES", "eu-ES", "fr-FR", "gl-ES", "it-IT", "nb-NO", "nl-NL", "pt-BR", "pt-PT", "sv-SE"]
#: 27 December 2026, 12:00 UTC, a Sunday; 13:00 in Copenhagen
NOON, H = 1798372800, 3600
_ids = itertools.count(1)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class Entry:
    def __init__(self, provider):
        self.provider = provider

    def load(self):
        return self.provider


def make_providers():
    from ovos_media_provider_radio.provider import Programme, RadioProvider, Station

    class Public(RadioProvider):
        name, title, why, days = "public", "Public", "free", 1
        asked, broken = [], False

        def stations(self, lang, country):
            return [Station("p1", "P1", "The Public", "https://radio.example.org/p1.mp3", ["public p1"]),
                    Station("p2", "P2", "The Public", "https://radio.example.org/p2.mp3"),
                    Station("p4", "P4 København", "The Public", "https://radio.example.org/p4.mp3", ["p4"], main=False),
                    Station("bad", "Bad", "")]

        def programmes(self, start, end, stations):
            type(self).asked.append((start - NOON) // H)
            if self.broken:
                raise OSError("offline")
            if not start <= NOON < end:
                return {"p1": [Programme(int(start) + 20 * H, "The good hour: Again", int(start) + 21 * H)]}
            return {"p1": [Programme(NOON - H, "The long talk", NOON + H, "About it"), Programme(NOON + H, "News", NOON + H + 180),
                           Programme(NOON + H + 180, "The good hour: On time", NOON + 2 * H), Programme(NOON + 7 * H, "Evening <music>", NOON + 9 * H)],
                    "p2": [Programme(NOON - H, "A concert", NOON + 5 * H), Programme(NOON + 7 * H, "Jazz", NOON + 8 * H)],
                    "p4": [Programme(NOON + 2 * H, "Local radio", NOON + 3 * H)]}

        def recordings(self, words, lang, day=None):
            return [Programme(NOON - 7 * 86400, "The good hour: Last week", url="https://radio.example.org/rec.mp3")] if words == "the good hour" else []

    class Terms(RadioProvider):
        name, title, terms = "terms", "With terms", {"en-US": "Read this", "da-DK": "Læs det her"}

        def stations(self, lang, country):
            return [Station("t1", "T1", "Terms", "https://radio.example.org/t1.mp3")]

    Public.asked = []
    return {"public": Entry(Public), "terms": Entry(Terms)}


@pytest.fixture
def skill(monkeypatch, tmp_path):
    import ovos_media_provider_radio as package
    import ovos_skill_radio
    from ovos_media_provider_radio import stations
    from ovos_utils.fakebus import FakeBus
    from ovos_bus_client.message import Message
    providers = make_providers()
    monkeypatch.setattr(stations, "installed_providers", lambda: dict(providers))
    monkeypatch.setattr(stations, "get_xdg_config_save_path", lambda: str(tmp_path))
    monkeypatch.setattr(stations.Stations, "country", staticmethod(lambda lang: "DK"))
    monkeypatch.setattr(stations, "_here", None)
    monkeypatch.setattr(package, "_panel", None)
    Skill = ovos_skill_radio.RadioSkill
    Skill.__del__ = lambda self: None
    monkeypatch.setattr(Skill, "location", {"timezone": {"code": "Europe/Copenhagen"}, "city": {"state": {"country": {"code": "DK"}}}})
    monkeypatch.setattr(Skill, "_hour12", lambda self: False)
    monkeypatch.setattr(Skill, "_later", lambda self, name, seconds, fn: self.later.append((name, fn)))
    Skill.later = []
    bus = FakeBus()
    sent = []
    bus.on("message", lambda m: sent.append(Message.deserialize(m) if isinstance(m, str) else m))
    package.attach(bus)
    s = Skill(bus=bus, skill_id=f"ovos-skill-radio.test{next(_ids)}")
    s.radio, s.panel, s.providers_here, s.sent = stations.here(), package._panel, providers, sent
    s.said, s.pages, s.played = [], [], []
    s.speak = lambda text, *a, **k: s.said.append(text)
    s.gui.show_html = lambda page, **k: s.pages.append(page)
    bus.on("ovos.common_play.play", lambda m: s.played.append(m.data["media"]))
    s._now = lambda: NOON
    yield s
    s.shutdown()


def say(utterance, **data):
    from ovos_bus_client.message import Message
    return Message("intent", {"utterance": utterance, **data})


def ask(skill, what, /, **data):
    """The control panel asks; the answer's data."""
    from ovos_bus_client.message import Message
    skill.sent.clear()
    skill.bus.emit(Message(f"ovos.radio.{what}", data))
    return next(m.data for m in skill.sent if m.msg_type == f"ovos.radio.{what}.response")
