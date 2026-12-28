"""The user's own stations: an address, a list of them (M3U), or one found at radio-browser.info, the open catalogue."""
import hashlib
import json
import re
import sys
from urllib.parse import quote

from ovos_broadcast_guide import key

from .provider import good_logo

CATALOGUE = "https://all.api.radio-browser.info/json/stations/search?name={name}&limit=20&hidebroken=true&order=clickcount&reverse=true"
#: a page on https may not play from http
BROWSER = sys.platform == "emscripten"
#: at most this many stations from one list
MOST = 200


def good(address):
    return bool(re.match(r"^https://[^\s\"'<>]+$" if BROWSER else r"^https?://[^\s\"'<>]+$", address or ""))


def is_list(address):
    return bool(re.search(r"\.m3u(?:$|\?)", address or "", re.I))


def read_list(text):
    """[{"name", "url"}] of an M3U list."""
    found, name = [], ""
    for line in text.replace("\r", "").lstrip("\ufeff").split("\n"):
        line = line.strip()
        if line.startswith("#EXTINF"):
            name = line.rsplit(",", 1)[-1].strip()
        elif line and not line.startswith("#"):
            if name and good(line) and len(found) < MOST:
                found.append({"name": name[:80], "url": line})
            name = ""
    return found


def clean(name):
    """A catalogue's name as one would say it: "BBC Radio 4 (128k)" is "BBC Radio 4", "Classic FM HD" is "Classic FM"."""
    out = re.sub(r"[(\[][^)\]]*[)\]]|\b\d+ ?k(?:bps|bit/s|b)?\b", " ", name, flags=re.I)
    while (shorter := re.sub(r"[\s\-–|:,]+(?:HD|HQ|AAC\+?|MP3|HLS|FLAC|stream|online)?$", "", out, flags=re.I)) != out:
        out = shorter
    return " ".join(out.split()) or name


def slug(name, taken):
    """An id for a name, not used before."""
    base = re.sub(r"[^\w]+", "-", name.lower()).strip("-") or "station"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return out


def look_up(name, fetch, country=""):
    """[{"id", "name", "url", "more", "country"}] of the catalogue's stations with that name, the most used first; `country`:
    only those from there."""
    found = []
    for s in json.loads(fetch(CATALOGUE.format(name=quote(name)) + (f"&countrycode={country}" if country else ""))):
        url = (s.get("url_resolved") or s.get("url") or "").strip()
        title = " ".join((s.get("name") or "").split())[:80]
        if title and good(url) and url not in [f["url"] for f in found]:
            more = [s.get("countrycode"), s.get("codec"), f"{s['bitrate']} kbit/s" if s.get("bitrate") else ""]
            found.append({"id": hashlib.sha256(url.encode()).hexdigest()[:16], "name": title, "url": url, "more": ", ".join(str(m) for m in more if m),
                          "country": str(s.get("countrycode") or "").upper()[:2], "favicon": (s.get("favicon") or "").strip()})
    return found


def favicon(name, fetch, country=""):
    """The address of a logo the catalogue has for a station of just that name, or "". A drawing rather than the tiny picture
    of a web page."""
    found = [f["favicon"] for f in look_up(name, fetch, country) if key(clean(f["name"])) == key(clean(name)) and good_logo(f["favicon"])]
    return min(found, key=lambda a: (a.endswith(".ico"), not a.endswith(".svg")), default="")
