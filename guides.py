"""Public radio guides, one for a country: they lend the user's own stations their programmes. A station found in the
catalogue says which country it is from, so "P1" is never taken for another country's P1.

A new country is a line in GUIDES. The device reads the file itself, for its own use; nothing is passed on."""
import re

from ovos_broadcast_guide import key, norm, read_xmltv

from .provider import Programme, RadioProvider

FREEVIEW = ("https://raw.githubusercontent.com/dp247/Freeview-EPG/master/epg.xml", "Freeview-EPG")
#: country -> (address of an XMLTV file, whose it is)
GUIDES = {"GB": FREEVIEW, "IE": FREEVIEW}
#: words a catalogue puts into a name that say nothing about which station it is
NOTHING = {"fm", "am", "uk", "hd", "live", "online", "digital", "dab", "stream", "aac", "mp3", "hls", "high", "low", "quality", "the"}


def plain(name, *also):
    """"LBC 97.3 FM (128k)" is "lbc"."""
    name = re.sub(r"[(\[].*?[)\]]|\b\d{2,3}[.,]\d\b|\b\d+ ?k(?:bps|bit/s|b)?\b", " ", name or "", flags=re.I)
    return "".join(w for w in norm(name).split() if w not in NOTHING and w not in also)


def match(stations, names):
    """{a name in the guide: [stations]} for {station: its name}. The name as it is first, then without what differs from
    one catalogue to another."""
    found = {}
    ways = [(norm, norm), (plain, plain), (lambda n: plain(n, "radio"),) * 2, (lambda n: plain(n, "london"), plain),
            (lambda n: plain(n, "london", "radio"), lambda n: plain(n, "radio"))]
    names, keys = [n for n in names if not re.search(r"\b(?:HD|TV)\b", n)], []      # those are television
    for _, theirs in ways:
        known = {}
        for n in names:
            known.setdefault(theirs(n), n)
        keys.append(known)
    for station, name in stations.items():
        for (ours, _), known in zip(ways, keys):
            if ours(name) and ours(name) in known:
                found.setdefault(known[ours(name)], []).append(station)
                break
    return found


class CountryGuide(RadioProvider):
    """The programmes of `stations`, {station: its name}, in a country's guide."""
    days = 7
    steady = True                 # made twice a day, and big: once a day is enough

    def __init__(self, country, stations, get):
        super().__init__()
        self.address, self.title = GUIDES[country]
        self.names, self.get = stations, get

    def programmes(self, start, end, stations):
        blob = self.get(self.address)
        told = match({s: self.names[s] for s in stations}, read_xmltv(blob)[0])
        _, found = read_xmltv(blob, {key(n) for n in told}) if told else ([], {})
        out = {}
        for name, rows in found.items():
            rows = [Programme(r[0], r[2], r[1], r[3]) for r in sorted(rows, key=lambda r: r[0]) if start - 86400 < r[0] < end]
            out.update({s: rows for s in told.get(name, [])})
        return out
