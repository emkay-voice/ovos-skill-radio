# Copyright 2026 emkay-voice
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A radio guide one can ask, and the stations to go with it. It has no stations of its own: they come from providers
(small packages, see provider.py), from the user, and from the house. Playing them is OVOS' media player's (OCP), which
finds them through media.py.

A sentence with "radio" or a station's name in it is ours. "When is Brinkmanns briks?" may be about anything, so that is
answered through common query, and only when there is such a programme. See README.md.
"""
import datetime
import html
import json
import re
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path

from ovos_broadcast_guide import (after, asked, clock, country, day_said, key, midnight, named, norm, on_between, on_now, read_xmltv,
                                  said_as, search, strip_days, sure, window)
from ovos_bus_client.message import Message, dig_for_message
from ovos_bus_client.session import SessionManager
from ovos_spec_tools import expand
from ovos_utils import classproperty
from ovos_utils.ocp import MediaEntry, MediaType, PlaybackType
from ovos_utils.process_utils import RuntimeRequirements
from ovos_workshop.decorators import common_query, intent_handler
from ovos_workshop.skills.ovos import OVOSSkill

from . import media, own
from .programmes import Kept
from .provider import ENTRY_POINT, Programme, RadioProvider, Station, fetch, fits, good_logo, read_logos
from .speakers import MARK, Speakers, address, in_a_room, marked

BUS = "ovos.radio."
#: what the skill in the house is asked by the one on an Emkay (lent by ovos-PHAL-plugin-peers)
HOUSE = BUS + "guide."
#: the programmes of so many stations in one message: what goes between two devices must stay small
PORTION = 4
#: the house's programmes are asked for again when they are older than this (seconds)
HOUSE_STALE = 4 * 3600
DEFAULTS = {
    "off": [],              # providers the user has turned off
    "accepted": [],         # providers with terms, that the user has read and turned on
    "providers": {},        # each provider's own settings
    "own": [],              # the user's own stations: {"id", "name", "url"}, and "country" when it was found in the catalogue
    "shown": {},            # {"provider/station": one of the user's or not}, where the user has chosen
    "xmltv": "",            # an XMLTV address of the user's own
}
OWN, XMLTV, LEND = "own", "xmltv", "lend:"
#: seconds before new stations' names are learned, and before the programmes are fetched the first time
LEARN, FIRST = 1, 30
WEEK = 7 * 86400
#: the hours meant by a day alone, "on Friday"
DAY = (6, 24 - 1 / 60)
#: shorter programmes than this are left out when a day is told: the news every hour (seconds)
SHORT = 12 * 60
#: more stations than this aren't all said
SAY_MOST = 6
#: seconds before the catalogue is asked for logos, and how late a page may still get them
LOOK, LATE = 0.5, 20
#: logos are looked for again when they are older than this (seconds), and sooner when there was none
LOGO, NO_LOGO = 30 * 86400, 7 * 86400
#: a title said on so many stations at once is told once: a regional station's shared programmes
MOST_SAID = 4
#: the control panel: letters before it searches, how many it finds, and how many a provider's stations are suggested
LETTERS, MOST_FOUND, MOST_SUGGESTED = 2, 20, 6
#: the control panel waits about this long for an answer (seconds)
PATIENCE = 6
KNOWN = "known:"
#: media providers whose every result is a radio station
STATIONS = (media.NAME, "pyradios", "my-radio", "radio-browser", "tunein")


def installed_providers():
    from importlib.metadata import entry_points
    return {e.name: e for e in entry_points(group=ENTRY_POINT)}


class Listing(RadioProvider):
    """The user's own programme guide, an XMLTV file: the programmes of the stations in it, by name."""
    days = 7

    def __init__(self, address, names, get):
        super().__init__()
        self.address, self.names, self.get = address, names, get

    def programmes(self, start, end, stations):
        """`names`: {key: station}"""
        blob = self.get(self.address)
        _, found = read_xmltv(blob, set(self.names))
        self.logos = {self.names[k]: logo for k, logo in read_logos(blob).items() if k in self.names}
        return {self.names[key(name)]: [Programme(r[0], r[2], r[1], r[3]) for r in sorted(rows, key=lambda r: r[0]) if start - 86400 < r[0] < end]
                for name, rows in found.items()}


class Lent(RadioProvider):
    """What a provider lends the user's own stations, `names` {station: its name}."""

    def __init__(self, provider, names):
        super().__init__()
        self.provider, self.names = provider, names
        self.days, self.steady, self.browser = provider.days, provider.steady, provider.browser

    def programmes(self, start, end, stations):
        told = self.provider.lend(start, end, {s: self.names[s] for s in stations})
        self.logos = self.provider.logos
        return told


class RadioSkill(Speakers, OVOSSkill):

    @classproperty
    def runtime_requirements(self):
        return RuntimeRequirements(
            internet_before_load=False, network_before_load=False,
            requires_internet=True, requires_network=True,
            no_internet_fallback=False, no_network_fallback=False)

    def __init__(self, *args, **kwargs):
        self._now = time.time                    # the tests use their own
        self._fetch = fetch
        self._providers = {}                     # name -> provider
        self._kept = None                        # programmes.Kept
        self._house = {}                         # what the house told: {"made", "stations": [...], "programmes": {id: rows}}
        self._to_ask = []                        # its stations whose programmes are not asked for yet
        self._on_air = None                      # the station the media player plays: its id, or None
        self._on_air_name = ""
        self._icons = {}                         # logos from the catalogue: {a station's address: {"logo": its address or "", "at": when}}
        self._page = ("", 0.0)                   # what we have shown last, and when
        self._found = {}                         # what searches in the catalogue have found: {id: station}
        self._local_only = False
        self._timers = {}
        self._taught = {}                        # {intent: the sentences learned}
        super().__init__(*args, **kwargs)

    # -- providers and stations -------------------------------------------------------------

    def initialize(self):
        self._kept = Kept(Path(self.file_system.path) / "programmes.json", lambda: self._now())
        self._house, self._icons = self._read("house.json"), self._read("logos.json")
        self._start_speakers()
        self.add_event("ovos.common_play.play", self.handle_play)
        self.add_event(media.FIND, self.handle_find)
        for msg_type in ("ovos.common_play.stop", "mycroft.stop"):
            self.add_event(msg_type, self.handle_stopped)
        for msg_type in ("ovos.local_only.changed", "ovos.local_only.status.response"):
            self.add_event(msg_type, self.handle_local_only)
        for msg_type in ("mycroft.skills.install.complete", "ovos.skills.install.complete", "ovos.pip.install.complete",
                         "ovos.pip.uninstall.complete"):
            self.add_event(msg_type, self.handle_installed)
        self.add_event("ovos.peers.changed", lambda m: self._later("house", LEARN, self._ask_house))
        for kind, handler in (("stations", self.handle_house_stations), ("programmes", self.handle_house_programmes),
                              ("stations.response", self.handle_house_told), ("programmes.response", self.handle_house_programmes_told)):
            self.add_event(HOUSE + kind, handler)
        self.gui.register_handler("play", self.handle_screen_play)
        for msg_type, handler in (("stations", self.panel_stations), ("play", self.panel_play), ("station.turn", self.panel_shown),
                                  ("providers", self.panel_providers), ("provider.turn", self.panel_turn),
                                  ("search", self.panel_search), ("suggestions", self.panel_suggestions), ("station.add", self.panel_add),
                                  ("own.add", self.panel_own_add), ("own.remove", self.panel_own_remove),
                                  ("settings", self.panel_settings), ("settings.save", self.panel_settings_save)):
            self.add_event(BUS + msg_type, handler)
        self._load_providers()
        media.running(self)
        self._teach()
        self.bus.emit(Message("ovos.local_only.status"))
        self._later("house", LEARN, self._ask_house)
        if not own.BROWSER:                      # there one thing happens at a time, and it is asked when it is needed
            self._later("first", FIRST, self._refresh)

    def _read(self, name):
        """A file of ours, or {}."""
        try:
            return json.loads((Path(self.file_system.path) / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, name, what):
        try:
            (Path(self.file_system.path) / name).write_text(json.dumps(what, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def _load_providers(self):
        """The providers installed now; those here already stay as they are."""
        have = installed_providers()
        for name in [n for n in self._providers if n not in have]:
            self._providers.pop(name).shutdown()
        for name, entry in have.items():
            if name in self._providers:
                continue
            try:
                kept = dict(self._get("providers").get(name) or {})
                self._providers[name] = entry.load()(bus=self.bus, settings=kept, save=lambda n=name, k=kept: self._set(
                    "providers", {**self._get("providers"), n: dict(k)}))
            except Exception as e:  # noqa: BLE001 - one bad provider must not take the radio with it
                self.log.error(f"provider {name} can't be loaded: {e}")

    def _is_on(self, name):
        return name in self._get("accepted") if self._providers[name].terms else name not in self._get("off")

    def _later(self, name, seconds, fn):
        """One timer of each name: more changes at once are answered together."""
        if name in self._timers:
            self._timers[name].cancel()
        timer = threading.Timer(seconds, fn)
        timer.daemon = True
        self._timers[name] = timer
        timer.start()
        return timer

    def _changed(self):
        """There are other stations than before. Learning their names can take a while, so the answer goes first."""
        self._later("learn", LEARN, self._teach)
        if not own.BROWSER:
            self._later("first", 2 * LEARN, self._refresh)

    def _refresh(self):
        """Have the week ready, so that "when is …?" can be answered at once."""
        if not self._local_only:
            self._programmes(self._now(), self._now() + WEEK)

    def _today(self):
        """What is on now. A source asked lately isn't asked again."""
        self._programmes(self._now(), self._now() + 1)

    def handle_installed(self, message):
        before = set(self._providers)
        self._load_providers()
        if set(self._providers) != before:
            self._changed()

    def shutdown(self):
        media.running(None)
        for timer in self._timers.values():
            timer.cancel()
        for provider in self._providers.values():
            provider.shutdown()

    def _get(self, name):
        return self.settings.get(name, DEFAULTS[name])

    def _set(self, name, value):
        self.settings[name] = value
        self.settings.store()

    def _country(self):
        """Where the device is, as "DK"."""
        return country(self.location, self.lang)

    def _lineup(self):
        """{"provider/station": Station}, in order: the user's own first, then the providers', then what only the house has."""
        out = {f"{OWN}/{o['id']}": Station(o["id"], o["name"], self._texts()["screen"]["own"], o["url"], [own.clean(o["name"])], logo=o.get("logo") or "") for o in self._get("own")}
        for name, provider in self._providers.items():
            if not self._is_on(name):
                continue
            try:
                for station in provider.stations(self.lang, self._country()):
                    wrong = fits(station)
                    if wrong:
                        self.log.warning(f"station {station.id!r} of {name} is left out: {wrong}")
                    else:
                        out[f"{name}/{station.id}"] = station
            except Exception as e:  # noqa: BLE001
                self.log.error(f"provider {name} has no stations now: {e}")
        for s in self._house.get("stations") or []:
            if s["id"] not in out:
                out[s["id"]] = Station(s["id"], s["name"], s["sender"], s.get("url") or "", s.get("says") or [], logo=s.get("logo") or "", main=s.get("main", True))
        return out

    def _shown(self, lineup):
        """The user's stations: those "what is on the radio" is about, and whose names are learned. A provider's main ones are
        among them from the start."""
        chosen = self._get("shown")
        return [id_ for id_, s in lineup.items() if chosen.get(id_, s.main)]

    def _names(self, lineup):
        """{what one can say: id}"""
        out = {}
        for id_, s in lineup.items():
            for name in [s.name, *s.says]:
                for said in said_as(name):
                    out.setdefault(said, id_)
        return out

    # -- the programmes -----------------------------------------------------------------------

    def _programmes(self, start, end, ask=True):
        """{"provider/station": rows}, or None when nobody has any. `ask` False: only what is on the device."""
        ask, zone, lineup, out, nobody = ask and not self._local_only, self._zone(), self._lineup(), {}, True
        sources = {n: p for n, p in self._providers.items() if self._is_on(n)}
        if self._get("xmltv"):
            sources[XMLTV] = Listing(self._get("xmltv"), {key(n): id_ for n, id_ in self._names(lineup).items()}, self._fetch)
        lent = self._by_lender()
        for name, stations in lent.items():
            sources[name] = Lent(self._providers[name[len(LEND):]], stations)
        for name, provider in sources.items():
            whole = name == XMLTV or name in lent       # it speaks of the stations by their whole id
            wanted = list(provider.names) if name in lent else list(lineup) if whole else [id_.partition("/")[2] for id_ in lineup if id_.startswith(name + "/")]
            rows = self._kept.rows(name, provider, wanted, start, end, zone, ask and (provider.browser or not own.BROWSER))
            if rows is None:
                if ask and self._kept.error:
                    self.log.warning(self._kept.error)
                    self._kept.error = ""
                continue
            nobody = False
            for station, found in rows.items():
                id_ = station if whole else f"{name}/{station}"
                if name not in lent or id_ in wanted and not out.get(id_):      # the user's own guide goes first
                    out[id_] = found
        for id_, rows in (self._house.get("programmes") or {}).items():
            nobody = False
            if not out.get(id_):
                out[id_] = rows
        if ask and self._house and self._now() - self._house.get("made", 0) > HOUSE_STALE:
            self._ask_house()                    # for the next time
        self._borrow(lineup, out)
        return None if nobody else out

    def _by_lender(self):
        """{"lend:freeview": {station: its name}}: the user's own stations from the countries a provider lends programmes
        to. The catalogue says where a station is from; one added by its address is thought to be from here."""
        out = {}
        for name, provider in self._providers.items():
            theirs = {f"{OWN}/{o['id']}": o["name"] for o in self._get("own") if (o.get("country") or self._country()) in provider.lends}
            if theirs and self._is_on(name):
                out[LEND + name] = theirs
        return out

    def _borrow(self, lineup, out):
        """A station of the user's own has the programmes of the one of the same name: "DR P1" added from the catalogue."""
        by_name = {}
        for id_ in out:
            for name in ([lineup[id_].name, *lineup[id_].says] if id_ in lineup else []):
                by_name.setdefault(key(name), id_)
        for id_, s in lineup.items():
            if id_ not in out and key(s.name) in by_name:
                out[id_] = out[by_name[key(s.name)]]

    # -- the logos --------------------------------------------------------------------------------

    def _logo(self, id_, station):
        """The address of a station's logo: its own, that of the list with its programmes, or the catalogue's."""
        if self._local_only:                     # they come from the net
            return ""
        return next((a for a in (station.logo, self._listed_logo(id_), self._favicon(id_, station)) if good_logo(a)), "")

    def _listed_logo(self, id_):
        name, _, station = id_.partition("/")
        return next((a for a in (self._kept.logo(XMLTV, id_), *(self._kept.logo(LEND + n, id_) for n in self._providers), self._kept.logo(name, station)) if a), "")

    def _own_entry(self, id_):
        return next((o for o in self._get("own") if f"{OWN}/{o['id']}" == id_), {})

    def _favicon(self, id_, station):
        return self._own_entry(id_).get("favicon") or (self._icons.get(address(station.url)) or {}).get("logo") or ""

    def _find_logos(self, stations):
        """Ask the catalogue for those that have none, once in a while. True when there are new ones. `stations`: {id: station}"""
        new = False
        for id_, s in stations.items():
            kept = self._icons.get(address(s.url)) or {}
            if self._local_only or not s.url or any(good_logo(a) for a in (s.logo, self._listed_logo(id_), self._own_entry(id_).get("favicon"))) or \
                    kept and self._now() - kept["at"] < (LOGO if kept["logo"] else NO_LOGO):
                continue
            # "DR P1", for there are more called P1
            name = next((n for n in s.says if key(s.sender) in key(n) and key(s.name) in key(n)), s.name)
            try:
                logo = own.favicon(name, self._ask_catalogue, self._own_entry(id_).get("country") or "")
            except Exception as e:  # noqa: BLE001 - offline, or no answer: another time
                self.log.info(f"no logos from the catalogue: {type(e).__name__}: {e}")
                break
            self._icons[address(s.url)] = {"logo": logo, "at": self._now()}
            new = new or bool(logo)
            self._write("logos.json", self._icons)
        return new

    # -- the house -------------------------------------------------------------------------------

    def _ask_house(self):
        """An Emkay in a browser can't read every source; the radio skill in the house can. The answers come when they
        come, and are kept."""
        if own.BROWSER and not self._local_only:
            self.bus.emit(Message(HOUSE + "stations", {}, {"skill_id": self.skill_id}))

    def handle_house_stations(self, message):
        """An Emkay asks which stations there are here (or peers, whether anybody answers). In a browser nobody does, so
        there it is the house that is asked."""
        if not own.BROWSER:
            self._reply(message, stations=[
                {"id": id_, "name": s.name, "sender": s.sender, "url": s.url, "says": s.says, "main": s.main, "logo": self._logo(id_, s)}
                for id_, s in self._lineup().items() if not id_.startswith(OWN + "/")])

    def handle_house_programmes(self, message):
        """... and what a few of them send, for the coming week."""
        if own.BROWSER:
            return
        wanted = [i for i in (message.data or {}).get("stations") or [] if not str(i).startswith(OWN + "/")][:PORTION]
        rows, since = self._programmes(self._now(), self._now() + WEEK) or {}, self._now() - 3600
        self._reply(message, programmes={id_: [r[:3] for r in rows.get(id_) or [] if (r[1] or r[0] + 3600) > since] for id_ in wanted})

    def handle_house_told(self, message):
        """The house's stations: remember them, and ask for their programmes a few at a time."""
        stations = (message.data or {}).get("stations")
        if not own.BROWSER or stations is None:
            return
        before = [s["id"] for s in self._house.get("stations") or []]
        ids = [s["id"] for s in stations]
        self._house = {"made": self._now(), "stations": stations,
                       "programmes": {i: r for i, r in (self._house.get("programmes") or {}).items() if i in ids}}
        shown = self._shown(self._lineup())
        self._to_ask = sorted(ids, key=lambda i: i not in shown)
        self._ask_more()
        if ids != before:
            self._later("learn", LEARN, self._teach)

    def _ask_more(self):
        now, self._to_ask = self._to_ask[:PORTION], self._to_ask[PORTION:]
        if now:
            self.bus.emit(Message(HOUSE + "programmes", {"stations": now}, {"skill_id": self.skill_id}))

    def handle_house_programmes_told(self, message):
        programmes = (message.data or {}).get("programmes")
        if not own.BROWSER or programmes is None:
            return
        self._house.setdefault("programmes", {}).update({id_: [[*r[:3], ""] for r in rows] for id_, rows in programmes.items()})
        self._write("house.json", self._house)
        self._ask_more()

    # -- texts -----------------------------------------------------------------------------------

    def _json(self, name, lang=None):
        folder = Path(__file__).parent / "locale" / (lang or self.lang)
        return json.loads(((folder if folder.is_dir() else folder.parent / "en-US") / name).read_text(encoding="utf-8"))

    def _texts(self, lang=None):
        return self._json("radio.json", lang)

    def _say(self, name, **values):
        self.speak(self._texts()["say"][name].format(**values))

    def _teach(self):
        """The sentences with a station's name in them: they are written when the stations are known. Only the user's own
        choice is learned, for every sentence is learned with every name."""
        lineup = self._lineup()
        shown = set(self._shown(lineup))
        try:
            lines = json.loads((Path(__file__).parent / "locale" / self.lang / "sentences.json").read_text(encoding="utf-8"))["on"]
        except OSError:
            return
        names = [n for n, id_ in self._names(lineup).items() if id_ in shown]
        text = "\n".join(line.replace("{N}", "(" + "|".join(names) + ")") for line in lines) if names else ""
        known = self._taught.get("on")
        if text == (known or ""):
            return
        if known:
            self.intent_service.remove_intent("on.intent")
        if not text:
            self._taught["on"] = text
            return
        file = Path(self.file_system.path) / f"{self.lang}.on.intent"
        file.write_text(text + "\n", encoding="utf-8")
        topic = f"{self.skill_id}:on.intent"
        try:
            from ovos_workshop.skills.ovos import canonical_intent_topic
            topic = canonical_intent_topic(topic)
        except ImportError:
            pass
        self.intent_service.register_padatious_intent(topic, str(file), self.lang)
        if known is None:
            self.add_event(topic, self.handle_on, "mycroft.skill.handler", activation=True, is_intent=True)
        self._taught["on"] = text

    def _hour12(self):
        return self.config_core.get("time_format", "full") == "half"

    def _zone(self):
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(((self.location or {}).get("timezone") or {}).get("code") or "UTC")
        except Exception:  # noqa: BLE001 - no time zones on the device
            return datetime.timezone.utc

    def _clock(self, when):
        return clock(when, self._zone(), self._hour12())

    # -- through OCP -----------------------------------------------------------------------------

    def find(self, message):
        """"Play P1": the stations of that name that can be played, for media.py. "Play P1 in the living room": they are
        for a speaker there."""
        said, lineup = norm(message.data.get("phrase") or ""), self._lineup()
        if not said or self._local_only:
            return []
        if message.data.get("recording"):
            words = self._latest_of(said)
            title, p = self._recording(words) if words else ("", None)
            return [{"name": p.title, "sender": title, "alike": 1.0, "names": [p.title], "uri": p.url}] if p else []
        for what, room in [(said, ""), *self._rooms_in(said)]:
            best = self._called(what, lineup)
            if best:
                names = {id_: {lineup[id_].name, *lineup[id_].says} for id_ in best}
                return [{"name": lineup[id_].name, "sender": lineup[id_].sender, "alike": alike, "names": sorted(names[id_]),
                         "uri": self._there(message, id_, lineup[id_], room) if room else lineup[id_].url} for id_, alike in best.items()]
        return []

    def handle_find(self, message):
        """OCP runs in another process."""
        self._reply(message, stations=self.find(message))

    def _called(self, said, lineup):
        """{station: how alike} of those that can be played and are called so."""
        best, words = {}, sorted((norm(v) for v in self._voc()), key=len, reverse=True)
        bare = next((said[len(w):].strip() for w in words if said.startswith(w + " ")), said)
        for name, id_ in self._names(lineup).items():
            alike = max(float(x == name) if len(name) < 5 else SequenceMatcher(None, x, name).ratio() for x in {said, bare})
            if lineup[id_].url and alike >= 0.9 and alike > best.get(id_, 0):
                best[id_] = alike
        return best

    def _latest_of(self, said):
        """The programme in "the latest episode of Brinkmanns briks", as latest.intent has it. OCP has taken "play" off."""
        for line in self._file("latest.intent"):
            rest = re.sub(r"^(\([^)]*\)|\S+)\s+", "", line)
            for sentence in expand(rest.replace("{programme}", "PROGRAMME")):
                m = re.fullmatch(norm(sentence).replace("programme", "(.+)"), said)
                if m:
                    return strip_days(m[1], self._texts()["days"])
        return ""

    def _recording(self, words):
        """(who has it, the latest edition), or ("", None)."""
        for name, provider in self._providers.items():
            if self._is_on(name):
                try:
                    p = provider.latest(words, self.lang)
                except Exception as e:  # noqa: BLE001
                    self.log.warning(f"no recordings from {name}: {e}")
                    continue
                if p and own.good(p.url):
                    return provider.title or name, p
        return "", None

    def _file(self, name):
        folder = Path(__file__).parent / "locale" / self.lang
        file = (folder if folder.is_dir() else folder.parent / "en-US") / name
        return [line for line in file.read_text(encoding="utf-8").splitlines() if line]

    def _voc(self):
        return self._file("radio.voc")

    def _start(self, message, url, title, by="", kind=MediaType.RADIO):
        """What is chosen by a button or an intent: straight to the player. `message` is what asked for it."""
        entry = MediaEntry(uri=url, title=title, artist=by, match_confidence=100, skill_id=media.NAME if kind == MediaType.RADIO else media.RECORDINGS, media_type=kind,
                           playback=PlaybackType.AUDIO).as_dict
        self.bus.emit(message.forward("ovos.common_play.play", {"media": entry, "disambiguation": [entry], "playlist": [entry]}))

    def _play(self, id_, message=None):
        s = self._lineup().get(id_)
        if not s or not s.url or self._local_only:
            return False
        self._start(message or Message(""), s.url, s.name, s.sender)
        return True

    def handle_play(self, message):
        """The media player starts something: is it a station we know, whoever found it?"""
        playing = message.data.get("media") or {}
        lineup, uri, title = self._lineup(), playing.get("uri") or "", playing.get("title") or ""
        if MARK in uri:                          # for a room: it is on the air when a speaker has said yes
            if marked(uri)[0] in lineup:
                self._for_a_room(message, uri)
            return
        there = in_a_room(uri)
        uri = there.get("uri") or uri
        # OCP stamps what it plays with the question's media type, not the station's
        self._on_air_name = title if playing.get("media_type") == MediaType.RADIO or playing.get("skill_id") in STATIONS else ""
        self._on_air = next((id_ for id_, s in lineup.items() if s.url and s.url == uri), None) or \
            {key(n): id_ for n, id_ in reversed(self._names(lineup).items())}.get(key(re.sub(r"\(.*?\)", "", title)))      # "DR P1 (AAC)"
        self._player_took_it(message, self._on_air, there.get("room") if self._on_air else "")

    def handle_stopped(self, message):
        if self._away and not self._away["here"]:        # in a room, and only the one who asked for it stops it from elsewhere
            if SessionManager.get(message).session_id == self._away["session"]:
                self._come_home()
            return
        self._away = self._on_air = None         # the player here tells the speaker itself
        self._on_air_name = ""

    def handle_screen_play(self, message):
        self._play((message.data or {}).get("station"))

    def handle_local_only(self, message):
        """Emkay's "local only": nothing may leave the device."""
        self._local_only = bool(message.data.get("enabled"))

    # -- what is on ----------------------------------------------------------------------------------

    def _have(self, start, end):
        """The programmes, or None after having said why there are none."""
        lineup = self._lineup()
        if not lineup:
            self._say("no_guide" if any(p.terms for p in self._providers.values()) else "no_stations")
            return None
        found = self._programmes(start, end)
        if not found:
            self._say("local_only" if self._local_only else "no_guide")
            return None
        return found

    def _hour(self, utterance, station=""):
        """The time in "what is on P1 at 8", or None. `station`: its name, which may have a number in it."""
        said = norm(utterance).replace(norm(station), " ") if station else norm(utterance)
        m = re.search(r"\b([01]?\d|2[0-3])(?: ([0-5]\d))?\b", said)
        if not m:
            return None
        hour, zone = int(m[1]) + int(m[2] or 0) / 60, self._zone()
        words, day = self._texts()["days"], datetime.datetime.fromtimestamp(self._now(), zone).date()
        _, _, other = window(utterance, words, self._now(), zone, DAY)
        if re.search(r"\bp ?m\b", said) or hour < 12 and any(f" {norm(w)} " in f" {said} " for w in [*words["tonight"], *words["evening"]]):
            hour = hour % 12 + 12
        if other and other not in words["tonight"]:
            start, _, _ = window(utterance, words, self._now(), zone, DAY)
            return midnight(datetime.datetime.fromtimestamp(start, zone).date(), zone, hour)
        for d, h in ((0, hour), (0, hour + 12 if hour < 12 else hour), (1, hour)):      # the next time it is that late
            when = midnight(day + datetime.timedelta(days=d), zone, h)
            if when > self._now():
                break
        return when

    def _one(self, id_, station, rows, when, now):
        """What is on one station at a time, as a sentence."""
        say, r = self._texts()["say"], on_now(rows, when)
        if not r:
            return ""
        if when > now:
            return say["station_at"].format(station=station.name, time=self._clock(r[0]), title=r[2])
        return say["until"].format(station=station.name, title=r[2], time=self._clock(r[1])) if r[1] else \
            say["is_on"].format(station=station.name, title=r[2])

    @staticmethod
    def _told(rows, start):
        """What is told of a day: not the news every hour, nor what had begun long before, unless there is nothing else."""
        long = [r for r in rows if (r[1] or r[0] + 3600) - r[0] >= SHORT]
        return [r for r in long if r[0] >= start - SHORT] or long

    @intent_handler("now.intent")
    def handle_now(self, message):
        """"What is on the radio tonight?": the chosen stations, one thing from each, and everything on the screen."""
        now, zone, texts = self._now(), self._zone(), self._texts()
        start, end, day = window(message.data.get("utterance"), texts["days"], now, zone, DAY)
        found = self._have(start, end)
        if found is None:
            return
        lineup = self._lineup()
        shown = [id_ for id_ in self._shown(lineup) if found.get(id_)] or [id_ for id_ in lineup if found.get(id_)]
        parts, titles = [], set()
        for id_ in shown:
            rows = on_between(found[id_], start, end)
            r = on_now(rows, start) if not day else next(iter(self._told(rows, start)), None)
            if r and r[2] not in titles and len(parts) < MOST_SAID:
                titles.add(r[2])
                parts.append(self._one(id_, lineup[id_], rows, start if not day else max(r[0], start), now if not day else now - 1))
        if not parts:
            self._say("nothing_on")
            return
        heading = day[:1].upper() + day[1:] if day else texts["screen"]["now"]
        self._show(heading, [(id_, lineup[id_], on_between(found[id_], start, end if day else start + 4 * 3600)) for id_ in shown], now)
        self.speak(" ".join(([heading + "."] if day else []) + parts))

    def handle_on(self, message):
        """"What is on P1?", "… tonight", "… at 8"."""
        utterance, now, zone, texts = message.data.get("utterance"), self._now(), self._zone(), self._texts()
        lineup = self._lineup()
        names = self._names(lineup)
        name = named(utterance, names)
        if not name:
            self.handle_now(message)
            return
        id_ = names[name]
        station, say = lineup[id_], texts["say"]
        when = self._hour(utterance, name)
        start, end, day = window(utterance, texts["days"], now, zone, DAY)
        found = self._programmes(start, max(end, when or 0) + 3600)
        rows = (found or {}).get(id_)
        if not rows:
            self._say("local_only" if self._local_only and not found else "unknown", station=station.name)
            return
        if when is not None:
            self.speak(self._one(id_, station, rows, when, now) or say["nothing_on"])
            return
        if day:
            told = self._told(on_between(rows, start, end), start)
            self._show(f"{station.name}, {day}", [(id_, station, on_between(rows, start, end))], now)
            self.speak(" ".join([day[:1].upper() + day[1:] + "."] + [say["then"].format(time=self._clock(r[0]), title=r[2]) for r in told[:MOST_SAID]])
                       if told else say["nothing_on"])
            return
        coming = after(rows, now)
        parts = [self._one(id_, station, rows, now, now), say["then"].format(time=self._clock(coming[0]), title=coming[2]) if coming else ""]
        self._show(station.name, [(id_, station, on_between(rows, now, now + 8 * 3600))], now)
        self.speak(" ".join(p for p in parts if p) or say["nothing_on"])

    def _this(self):
        """(station, rows) of what plays, or None after having said why not."""
        lineup = self._lineup()
        if self._on_air not in lineup:
            self._say("unknown" if self._on_air_name else "not_playing", station=self._on_air_name)
            return None
        rows = (self._programmes(self._now(), self._now() + 3600) or {}).get(self._on_air)
        if not rows:
            self._say("unknown", station=lineup[self._on_air].name)
            return None
        return lineup[self._on_air], rows

    @intent_handler("this.intent")
    def handle_this(self, message):
        """"What radio programme is this?" """
        playing = self._this()
        if playing:
            self.speak(self._one(self._on_air, *playing, self._now(), self._now()) or self._texts()["say"]["nothing_on"])

    @intent_handler("after.intent")
    def handle_after(self, message):
        playing = self._this()
        if playing:
            r, say = after(playing[1], self._now()), self._texts()["say"]
            self.speak(say["then"].format(time=self._clock(r[0]), title=r[2]) if r else say["nothing_on"])

    # -- when is … -----------------------------------------------------------------------------------------

    def _when(self, words, utterance, ask=True, least=0.0):
        """(the answer, how sure), or (None, 0). The next one, and the one after when it is another edition."""
        now, zone, texts, lineup = self._now(), self._zone(), self._texts(), self._lineup()
        found = self._programmes(now, now + WEEK, ask) or {}
        order = [i for i in self._shown(lineup) if i in found] + [i for i in lineup if i in found and i not in self._shown(lineup)]
        hits = [h for h in search({i: found[i] for i in order}, words, now) if sure(words, h[0][2]) >= least]
        start, _, day = window(utterance, texts["days"], now, zone, DAY)
        if day:
            date = datetime.datetime.fromtimestamp(start, zone).date()
            hits = [h for h in hits if datetime.datetime.fromtimestamp(h[0][0], zone).date() == date]
        hits.sort(key=lambda h: (h[0][0], order.index(h[1])))
        parts, told = [], set()
        for r, id_ in hits:
            if r[0] in told or r[2] in told or len(parts) == 2:
                continue
            told |= {r[0], r[2]}
            if r[0] <= now and r[1]:
                parts.append(texts["say"]["now_when"].format(title=r[2], station=lineup[id_].name, time=self._clock(r[1])))
            else:
                at = f"{day_said(r[0], texts['days'], now, zone)} {self._clock(r[0])}".strip()
                parts.append(texts["say"]["when"].format(title=r[2], station=lineup[id_].name, time=at))
        return (" ".join(parts), max(sure(words, h[0][2]) for h in hits)) if parts else (None, 0)

    @intent_handler("when.intent")
    def handle_when(self, message):
        """"When is Brinkmanns briks on the radio?" """
        words = strip_days(message.data.get("programme"), self._texts()["days"])
        if self._have(self._now(), self._now() + WEEK) is None:
            return
        answer, _ = self._when(words, message.data.get("utterance"))
        self.speak(answer or self._texts()["say"]["not_found"].format(title=words))

    @common_query()
    def answer_when(self, phrase, lang):
        """"When is Brinkmanns briks?": nobody said radio, so only when there is such a programme, and only from what is
        on the device already: others are waiting to answer too."""
        texts = self._texts()
        words = asked(phrase, self._json("sentences.json")["asked"], texts["days"])
        return self._when(words, phrase, ask=False, least=0.7) if words else (None, 0)

    @intent_handler("latest.intent")
    def handle_latest(self, message):
        """"Listen to the latest episode of Brinkmanns briks": a provider that may play recordings has it. OCP takes what
        begins with "play", and asks media.py."""
        words = strip_days(message.data.get("programme"), self._texts()["days"])
        if self._local_only:
            self._say("local_only")
            return
        title, p = self._recording(words)
        if p:
            self._start(message, p.url, p.title, title, MediaType.PODCAST)
        else:
            self._say("no_latest", title=words)

    @intent_handler("list.intent")
    def handle_list(self, message):
        lineup, texts = self._lineup(), self._texts()
        ids = self._shown(lineup)
        names = [lineup[i].name for i in ids]
        if not names:
            self._say("no_stations")
            return
        now = self._now()
        found = self._programmes(now, now + 1, ask=False) or {}
        self._show_stations({i: lineup[i] for i in ids}, found, now)
        said = names[:SAY_MOST]
        listed = said[0] if len(said) == 1 else ", ".join(said[:-1]) + f" {texts['say']['and']} " + said[-1]
        self._say("list_many" if len(names) > SAY_MOST else "list", count=len(names), list=listed)
        more = self._programmes(now, now + 1) or {}          # that may take a while
        if any(on_now(more.get(i) or [], now) and not on_now(found.get(i) or [], now) for i in ids):
            self._show_stations({i: lineup[i] for i in ids}, more, now)

    # -- the screen -----------------------------------------------------------------------------------------

    def _show(self, heading, stations, now):
        """The stations and what they send. Tap one to hear it."""
        def line(r):
            return f"<p{' class=on' if r[0] <= now else ''}><b>{self._clock(r[0])}</b> {html.escape(r[2])}</p>"
        lent = [self._providers[name[len(LEND):]].title for name, theirs in self._by_lender().items() if any(id_ in theirs and rows for id_, _, rows in stations)]
        senders = ", ".join(dict.fromkeys([s.sender for _, s, _ in stations] + lent))
        self._put(heading, [(id_, s, "".join(line(r) for r in rows[:9])) for id_, s, rows in stations if rows], senders)

    def _show_stations(self, stations, found, now):
        """All of them, and what is on now."""
        def about(id_, s):
            r = on_now(found.get(id_) or [], now)
            return (f"<p class=on>{html.escape(r[2])}</p>" if r else "") + f"<p><i>{html.escape(s.sender)}</i></p>"
        self._put(self._texts()["screen"]["stations"], [(id_, s, about(id_, s)) for id_, s in stations.items()], "")

    def _put(self, heading, sections, source):
        """`sections`: [(id, station, what stands under its name)]. Logos nobody has asked for yet come a little later."""
        def section(id_, s, body):
            tap = f" data-station=\"{html.escape(id_)}\"" if s.url else ""
            return (f"<section{tap}><h2><span class=logo data-letter=\"{html.escape(s.name[:1].upper())}\"><!--LOGO {html.escape(id_)}--></span>"
                    f"{html.escape(s.name)}</h2>{body}</section>")
        page = (Path(__file__).parent / "guide.html").read_text(encoding="utf-8").replace("<!--HEADING-->", html.escape(heading)) \
            .replace("<!--SOURCE-->", html.escape(source)).replace("<!--ROWS-->", "".join(section(*x) for x in sections))
        stations, message = {id_: s for id_, s, _ in sections}, dig_for_message()
        self._page = (page, time.monotonic())
        self.gui.show_html(self._with_logos(page, stations), override_idle=60)
        self._later("logos", LOOK, lambda: self._more_logos(message, page, stations))

    def _with_logos(self, page, stations):
        for id_, s in stations.items():
            logo = self._logo(id_, s)
            page = page.replace(f"<!--LOGO {html.escape(id_)}-->", f'<img src="{html.escape(logo)}" alt="" onerror="this.remove()">' if logo else "")
        return page

    def _more_logos(self, message, page, stations):
        """`message` is looked for by the screen: it belongs to the one who asked."""
        if self._find_logos(stations) and self._page[0] == page and time.monotonic() - self._page[1] < LATE:
            self.gui.show_html(self._with_logos(page, stations), override_idle=60)

    # -- the control panel ----------------------------------------------------------------------------------

    def _reply(self, message, **data):
        self.bus.emit(message.response(data))

    def panel_stations(self, message):
        """The user's stations, and no others."""
        lineup, now, items = self._lineup(), self._now(), []
        found, says = self._programmes(now, now + 1, ask=False) or {}, self._texts()["screen"]["on_now"]
        for id_ in self._shown(lineup):
            s, r, mine = lineup[id_], on_now(found.get(id_) or [], now), id_.startswith(OWN + "/")
            items.append({"id": id_, "name": s.name, "sender": s.sender, "now": says.format(what=r[2]) if r else "", "plays": bool(s.url), "own": mine, "given": not mine})
        self._reply(message, items=items)
        if own.BROWSER:                          # nothing is asked for beforehand there: have today's for the page's next look
            self._later("today", LEARN, self._today)

    def panel_play(self, message):
        id_ = (message.data or {}).get("id")
        self._reply(message, **({"playing": id_} if self._play(id_) else {"error": "radio.own_failed"}))

    def panel_shown(self, message):
        """Takes a provider's station out, or puts it back."""
        id_, lineup = (message.data or {}).get("id"), self._lineup()
        on = id_ not in self._shown(lineup)
        self._set("shown", {**self._get("shown"), id_: on})
        self._changed()
        self._reply(message, on=on)

    def panel_providers(self, message):
        items = []
        for name, p in self._providers.items():
            terms, on = p.terms.get(self.lang) or p.terms.get("en-US") or "", self._is_on(name)
            closed = own.BROWSER and not p.browser and not self._house.get("programmes")
            about = " ".join(x for x in (terms or p.why, self._texts()["screen"]["no_browser"] if closed else "") if x)
            items.append({"id": name, "name": p.title or name, "about": about, "on": on, "ask": bool(terms) and not on, "can": not terms and not on})
        self._reply(message, items=items)

    def panel_turn(self, message):
        name = (message.data or {}).get("id")
        if name not in self._providers:
            self._reply(message, error="unknown provider")
            return
        on, where = not self._is_on(name), "accepted" if self._providers[name].terms else "off"
        have = [n for n in self._get(where) if n != name]
        self._set(where, have + [name] if on == (where == "accepted") else have)
        if not on:
            self._kept.forget(name)
            self._kept.forget(LEND + name)
        self._changed()
        self._reply(message, on=on)

    def _lenders(self):
        """{name: provider} of those that are on and know which stations they lend programmes to."""
        return {n: p for n, p in self._providers.items() if p.lends and self._is_on(n) and p.known(self._country())}

    def _recognised(self, provider, stations):
        """{station's id: which of the provider's known it is}, for [{"id", "name", "country"}]: only from its countries."""
        return provider.recognise({s["id"]: own.clean(s["name"]) for s in stations if (s.get("country") or self._country()) in provider.lends})

    def _row(self, id_, name, about, chosen, said=""):
        """A station as the control panel lists it. The panel shows only rows with what was typed in them, so the name it was
        found by is there too."""
        more = [str(a) for a in about if a] + [self._texts()["screen"]["chosen"]] * chosen
        if said and said.lower() not in " · ".join([name, *more]).lower():
            more.append(said)
        return {"id": id_, "name": name, "more": " · ".join(more), "can": not chosen}

    def panel_search(self, message):
        """One search in the providers' stations and in the catalogue; those with programmes come first."""
        said = " ".join(str((message.data or {}).get("search") or "").split())[:60]
        want, lineup, has = norm(said), self._lineup(), self._texts()["screen"]["programmes"]
        if len(said) < LETTERS or not want:
            self._reply(message, items=[])
            return
        shown, first, rest, listed = set(self._shown(lineup)), [], [], set()
        for id_, s in sorted(lineup.items(), key=lambda i: not i[1].main):
            if any(want in norm(n) for n in [s.name, *s.says, s.sender]):
                mine = id_.startswith(OWN + "/")
                (rest if mine else first).append(self._row(id_, s.name, [s.sender, "" if mine else has], id_ in shown, said))
        lenders = self._lenders()
        for name, p in lenders.items():
            have = set(self._recognised(p, self._get("own")).values())
            for known in p.known(self._country()):
                if want in norm(known):
                    listed.add((name, known))
                    first.append(self._row(f"{KNOWN}{name}/{known}", known, [p.title, has], known in have, said))
        failed = False
        try:
            found = [] if self._local_only else own.look_up(said, self._ask_catalogue)
        except Exception as e:  # noqa: BLE001
            self.log.warning(f"no answer from the catalogue: {type(e).__name__}: {e}")
            found, failed = [], True
        here = {s.url for s in lineup.values()}
        # some names go on and on with words to be found by: what was asked for must be in the part that is shown
        found = [f for f in found if f["url"] not in here and want in norm(f["name"])]
        known = [(n, id_, k) for n, p in lenders.items() for id_, k in self._recognised(p, found).items()]
        covered, lent = {id_ for n, id_, k in known if (n, k) in listed}, {id_ for _, id_, _ in known}
        self._found = {**(self._found if len(self._found) < 500 else {}), **{f["id"]: f for f in found}}
        for f in found:
            if f["id"] not in covered:           # that station is listed already, once
                (first if f["id"] in lent else rest).append(self._row(f["id"], f["name"], [f["more"], has if f["id"] in lent else ""], False))
        items = (first + rest)[:MOST_FOUND]
        self._reply(message, **({"items": items} if items else {"error": "radio.own_failed" if failed else "radio.own_none"}))

    def _ask_catalogue(self, address):
        return self._fetch(address, timeout=PATIENCE)

    def panel_suggestions(self, message):
        """A few of the stations a provider can lend programmes to, never the whole list: the rest are found by searching.
        One that is added isn't replaced by another."""
        each = [[(n, p, known) for known in p.known(self._country())[:MOST_SUGGESTED]] for n, p in self._lenders().items()]
        turns = [row[i] for i in range(MOST_SUGGESTED) for row in each if i < len(row)][:MOST_SUGGESTED]
        have = {n: set(self._recognised(p, self._get("own")).values()) for n, p, _ in turns}
        self._reply(message, items=[self._row(f"{KNOWN}{n}/{known}", known, [p.title], False) for n, p, known in turns if known not in have[n]])

    def _address_of(self, provider, known):
        """A station a provider knows by name, with an address: the most used in the catalogue that surely is that one and
        comes from the provider's countries, rather one on https. None when there is no such."""
        for land in provider.lends:
            found = [f for f in own.look_up(known, self._ask_catalogue, land) if f["country"] == land]
            sure_ = self._recognised(provider, found)
            found = sorted((f for f in found if sure_.get(f["id"]) == known), key=lambda f: not f["url"].startswith("https://"))
            if found:
                return {**found[0], "name": known}
        return None

    def panel_add(self, message):
        """Adds what the search or a suggestion showed."""
        id_, lineup = str((message.data or {}).get("id") or ""), self._lineup()
        if id_ in lineup:
            self._set("shown", {**self._get("shown"), id_: True})
            self._changed()
            self._reply(message, added=1)
            return
        station = self._found.get(id_)
        if station:
            station = {**station, "name": own.clean(station["name"])}
        elif id_.startswith(KNOWN) and not self._local_only:
            name, _, known = id_[len(KNOWN):].partition("/")
            provider = self._lenders().get(name)
            try:
                station = self._address_of(provider, known) if provider and known in provider.known(self._country()) else None
            except Exception as e:  # noqa: BLE001
                self.log.warning(f"no answer from the catalogue: {type(e).__name__}: {e}")
                self._reply(message, error="radio.own_failed")
                return
        self._reply(message, **({"added": self._add([station])} if station else {"error": "radio.own_none"}))

    def _add(self, stations):
        have = list(self._get("own"))
        for s in stations:
            if s["url"] not in [h["url"] for h in have]:
                have.append({"id": own.slug(s["name"], {h["id"] for h in have}), "name": s["name"], "url": s["url"],
                             **{k: s[k] for k in ("country", "favicon") if s.get(k)}})
        added = len(have) - len(self._get("own"))
        self._set("own", have)
        ids = {f"{OWN}/{h['id']}" for h in have if h["url"] in [x["url"] for x in stations]}
        if ids & set(self._get("shown")):        # taken out before, and added again
            self._set("shown", {i: on for i, on in self._get("shown").items() if i not in ids})
        self._changed()
        return added

    def panel_own_add(self, message):
        d = message.data or {}
        address, name = str(d.get("link") or "").strip(), " ".join(str(d.get("name") or "").split())[:80]
        if not own.good(address) or not name and not own.is_list(address):
            self._reply(message, error="radio.own_bad")
            return
        found = [{"name": name, "url": address}]
        if own.is_list(address):
            try:
                text = self._fetch(address).decode("utf-8", "replace")
            except Exception as e:  # noqa: BLE001
                self.log.warning(f"no answer from the list: {type(e).__name__}")     # its address may hold a password
                self._reply(message, error="radio.own_failed")
                return
            listed = own.read_list(text)
            if len(listed) > 1 or not name:
                found = listed
            else:                                # a station's own .m3u is one stream, often without a name
                url = next((x.strip() for x in text.splitlines() if own.good(x.strip())), "")
                found = [{"name": name, "url": url}] if url else []
        self._reply(message, **({"added": self._add(found)} if found else {"error": "radio.own_none"}))

    def panel_own_remove(self, message):
        gone, before = str((message.data or {}).get("id") or ""), self._get("own")
        self._set("own", [o for o in before if f"{OWN}/{o['id']}" != gone])
        self._set("shown", {i: on for i, on in self._get("shown").items() if i != gone})
        self._changed()
        self._reply(message, removed=len(self._get("own")) < len(before))

    def panel_settings(self, message):
        self._reply(message, xmltv=self._get("xmltv"))

    def panel_settings_save(self, message):
        address = str((message.data or {}).get("xmltv") or "").strip()
        if address and not re.match(r"^https://[^\s\"'<>]+$", address):
            self._reply(message, error="radio.own_bad")
            return
        self._kept.forget(XMLTV)
        self._set("xmltv", address)
        self._changed()
        self._reply(message, saved=True)
