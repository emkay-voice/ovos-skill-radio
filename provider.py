"""What a provider of radio is. A provider is a small package of its own: a class with this contract and the entry point
"ovos.radio.provider". The radio skill (ovos-skill-radio) finds it, and has no stations of its own.

    [project.entry-points."ovos.radio.provider"]
    dr = "ovos_radio_provider_dr:DRProvider"

A radio catalogue (Radio Browser, through ovos-media-provider-pyradios) knows a station's name and address. A provider
knows its programmes too: what is on, and when. Each source has its own terms, which is why each is a package of its own:
one with something to accept says it in `terms`, and is off until the user has turned it on.

Nothing here knows about OpenVoiceOS or the screen. Times are seconds since 1970.
"""
import html
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ovos_broadcast_guide import key, unpack

ENTRY_POINT = "ovos.radio.provider"


@dataclass
class Station:
    id: str                       # its own within the provider: "p1"
    name: str                     # as it is shown: "P1"
    sender: str                   # who sends it: "DR"
    url: str = ""                 # the stream, http(s); "" when it can't be played here
    says: List[str] = field(default_factory=list)    # what else one can call it, small letters: ["dr p1"]
    site: str = ""                # the station's own page
    main: bool = True             # False: only found by searching for it in the control panel, until the user adds it
    logo: str = ""                # the address of its logo, https; best on a dark ground. Else a list's or the catalogue's, else its first letter


@dataclass
class Programme:
    start: int
    title: str
    end: Optional[int] = None     # not known: None
    about: str = ""               # a sentence or two
    url: str = ""                 # a recording of it (latest())


class RadioProvider:
    """Subclass this. `settings` is a dict that is kept between starts; call `save()` after changing it. `bus` is OVOS'
    messagebus, for a control panel page of the provider's own; it may be None."""

    name = ""
    title = ""
    #: why this source may be used, in English, for the README and the panel
    why = ""
    #: what the user must accept before it is used, {"en-US": "…", "da-DK": "…"}; {}: nothing, and the provider is on
    terms: Dict[str, str] = {}
    #: how many days programmes() is asked for at a time: 7 when one file holds the week, 1 when there is one a day
    days = 1
    #: False: the source doesn't let other web pages read it, so in a browser it isn't tried (there the house lends it)
    browser = True
    #: True: the source changes once or twice a day, so asking once a day is enough
    steady = False
    #: the countries whose stations it knows the programmes of, but not the addresses: ("GB", "IE"). The skill then asks
    #: lend() about the stations the user has added from there
    lends: Tuple[str, ...] = ()
    #: {station: the address of its logo}, when the list with the programmes has them too: set it in programmes() or lend(),
    #: with the ids they were asked about. read_logos() finds them in XMLTV
    logos: Dict[str, str] = {}

    def __init__(self, bus=None, settings=None, save=lambda: None):
        self.bus, self.settings, self.save = bus, settings if settings is not None else {}, save

    def stations(self, lang: str, country: str) -> List[Station]:
        """The stations for someone here ("da-DK", "DK"), in order. It must not ask the net."""
        raise NotImplementedError

    def programmes(self, start: float, end: float, stations: List[str]) -> Dict[str, List[Programme]]:
        """{station's id: what it sends from `start` to `end`, in order}. It may give more stations and more time than
        asked for. The skill keeps the answer and asks a few times a day at most. No answer from the source: raise."""
        return {}

    def lend(self, start: float, end: float, stations: Dict[str, str]) -> Dict[str, List[Programme]]:
        """programmes() for the user's own stations, {station: its name as the user or a catalogue wrote it}. Leave out a
        station you aren't sure of: another one's programmes are worse than none."""
        return {}

    def known(self, country: str) -> List[str]:
        """The names of the stations it can lend programmes to, the best known first for someone in that country. The
        control panel suggests a few of them and finds the others by name. It must not ask the net."""
        return []

    def recognise(self, stations: Dict[str, str]) -> Dict[str, str]:
        """{station: which of known() it is} of {station: its name in a catalogue}. Leave out one you aren't sure of."""
        names = {key(n): n for n in self.known("")}
        return {s: names[key(n)] for s, n in stations.items() if key(n) in names}

    def latest(self, words: str, lang: str) -> Optional[Programme]:
        """The newest recording of a programme by its name, one that may be played (`url`): "play the latest …"."""
        return None

    def shutdown(self):
        pass


def fetch(address, timeout=30, **headers):
    """The bytes at an address, or an error."""
    import requests
    answer = requests.get(address, timeout=timeout, headers=headers or None)
    answer.raise_for_status()
    return answer.content


def good_logo(address) -> bool:
    return bool(re.match(r"https://[^\s\"'<>]+$", str(address or "")))


def read_logos(blob) -> Dict[str, str]:
    """{key of a station's name: the address of its logo} in an XMLTV list, where the stations come before the programmes."""
    head, found = bytes(unpack(blob)).partition(b"<programme")[0].decode("utf-8", "replace"), {}
    for station in re.findall(r"<channel\b.*?</channel>", head, re.S):
        logo = re.search(r"""<icon[^>]*\bsrc=["']([^"']+)""", station)
        if logo and good_logo(html.unescape(logo[1])):
            for name in re.findall(r"<display-name[^>]*>([^<]+)<", station):
                found.setdefault(key(html.unescape(name)), html.unescape(logo[1]))
    return found


def fits(station) -> str:
    """"" for a station that can be used, else what is wrong with it."""
    if not (station.id and station.name):
        return "it has no id or name"
    if not station.sender.strip():
        return "it doesn't say who sends it (sender)"
    if station.url and not station.url.startswith(("https://", "http://")):
        return "its address must start with https:// or http://"
    return ""
