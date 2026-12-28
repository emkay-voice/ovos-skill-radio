"""A station on a speaker in the house: "play P1 in the living room".

The speakers are ovos-PHAL-plugin-media-output's, on this device or lent by the house. They fetch the station's own address
themselves. Where it plays:

1. a room is said: there, or nowhere;
2. nothing said, and what one talks to has a player: there, as any music. That is the media player's, not ours;
3. nothing said and no player (the house itself, or a voice device of Home Assistant's): the speaker in the room one talks
   from, when the home knows which (`ovos.home.site.get`);
4. else the only room with a speaker; with more, one is asked which.

A room is said to the media player as an address. One that knows rooms (ovos-media-provider-peer's, on every Emkay) gets
`house-room////:…`, and tells the speaker to play, pause and stop itself. Any other gets the station's own address with a mark
at the end (MARK); then we stop that player, and the speaker is ours.
"""
import json
import time
from urllib.parse import quote, unquote, urlsplit

from ovos_broadcast_guide import norm
from ovos_bus_client.message import Message
from ovos_bus_client.session import SessionManager
from ovos_utils.ocp import PlayerState

from . import own

OUTPUT = "ovos.media.output."
SITE = "ovos.home.site.get"
AUDIO = "mycroft.audio.is_alive"
#: at the end of a station's address: which station it is, and the room it is for
MARK = "#radio="
#: an address for a media player that knows rooms, then {"room", "uri", "title", "artist"} as JSON, quoted
ROOM = "house-room"
PLAYERS = "ovos.common_play.list_backends"
#: the letters a room may have more when it is said: "stuen" is "Stue", "køkkenet" is "Køkken"
ENDING = 4
#: seconds: before a player here that has begun is stopped, for an answer from the speakers, from the home and from a player
BEGUN, ANSWER, QUICK = 0.3, 8, 1
#: seconds: a player that knows rooms has asked the speaker by then; and the speaker is heard by then
ASKED, HEARD = 20, 10
#: the media player here is up by then (seconds)
STARTED = 15
#: a speaker that has just been told to play isn't silent yet (seconds)
STARTING = 20


def same_room(said, name):
    said, name = norm(said), norm(name)
    return bool(name) and (said == name or len(name) >= 3 and said.startswith(name) and len(said) - len(name) <= ENDING and " " not in said[len(name):])


def marked(uri):
    """(the station's id, the room) of an address of ours, else ("", "")."""
    if MARK not in (uri or ""):
        return "", ""
    id_, _, room = uri.rpartition(MARK)[2].partition("@")
    return unquote(id_), unquote(room)


def in_a_room(uri):
    """What is in an address for a player that knows rooms, else {}."""
    if not (uri or "").startswith((ROOM + ":", ROOM + "//")):
        return {}
    try:
        what = json.loads(unquote(uri[len(ROOM):].lstrip("/").lstrip(":")))
    except ValueError:
        return {}
    return what if isinstance(what, dict) else {}


def address(uri):
    """The address of the station itself, and the same for http and https."""
    uri = in_a_room(uri).get("uri") or (uri or "").partition(MARK)[0]
    return uri.partition("://")[2].rstrip("/") or uri


class Speakers:
    """The part of the skill that knows the house's speakers."""

    def _start_speakers(self):
        self._outputs = []                       # the speakers, as the house tells of them
        self._away = None                        # what plays on one: {"output", "name", "station", "since", "here", "session"}
        self._asks = {}                          # questions still open: {type: (what to do with the answer, the message)}
        self._heard = ("", 0.0)                  # the last address nobody here could play, and when
        self._knows_rooms = False                # whether the media player here does
        self._expected = None                    # what it was given for a room: (station's id, room, the message, when)
        self.add_event(OUTPUT + "changed", self.handle_speakers)
        for asked in (SITE, AUDIO, *(OUTPUT + kind for kind in ("get", "play", "state", "stop", "pause", "resume"))):
            self.add_event(asked + ".response", lambda m, a=asked: self._answered(a, m))
        for msg_type in ("mycroft.audio.service.play", "ovos.audio.service.play"):
            self.add_event(msg_type, self.handle_nobody_plays)
        for service in ("mycroft.audio.service.", "ovos.audio.service."):
            for kind in ("stop", "pause", "resume"):
                self.add_event(service + kind, lambda m, k=kind: self._control(k, m))
        self.add_event(PLAYERS + ".response", self.handle_players)
        self._later("players", STARTED, lambda: self.bus.emit(Message(PLAYERS)))
        self._ask(OUTPUT + "get", {}, lambda answer, message: self._know(answer))

    # -- asking: the answer isn't waited for, since in a browser nothing else would run --------------------

    def _ask(self, asked, data, then=None, message=None, wait=ANSWER):
        """`then(answer, message)` gets the answer, or None when there is none. `message` is what somebody said: what is
        spoken later must find its way back to them."""
        self._asks[asked] = (then, message)
        self._later(asked, wait, lambda: self._answered(asked, None))
        self.bus.emit(Message(asked, data, {"skill_id": self.skill_id}))

    def _answered(self, asked, answer):
        then, message = self._asks.pop(asked, (None, None))
        timer = self._timers.pop(asked, None)
        if timer:
            timer.cancel()
        if then:
            then(answer.data or {} if answer else None, message)
        elif answer and asked == OUTPUT + "play" and self._expected:      # the player asked, not we
            (id_, room, message, when), self._expected = self._expected, None
            if time.monotonic() - when < ASKED:
                self._speaker_said(answer.data or {}, message, id_, room, here=True)

    def _know(self, answer):
        if answer and answer.get("outputs") is not None:
            self._outputs = [o for o in answer["outputs"] if o.get("id")]

    def _usable(self):
        """The speakers one could be sent to without being asked for: a television isn't one."""
        return [o for o in self._outputs if o.get("state") != "unavailable" and not o.get("tv") and not o.get("video")]

    # -- the room -----------------------------------------------------------------------------------------------

    def _rooms_in(self, said):
        """"p1 i stuen" -> [("p1", "stuen")]: what may be a station, and what may be the room. A word like "in" stands
        between them, or it is a room the house has a speaker in."""
        if not self._outputs or self._local_only:
            return []
        words, found = said.split(), []
        before = [norm(w) for w in sorted(self._texts()["in"], key=len, reverse=True)]
        for i in range(len(words) - 1, 0, -1):            # "in the" before "in"
            what, room = " ".join(words[:i]), " ".join(words[i:])
            word = next((w for w in before if what.endswith(f" {w}")), None)
            if word:
                found.append((what[:-len(word) - 1], room))
            elif any(same_room(room, o.get("room")) for o in self._outputs) and room.split()[0] not in before:
                found.append((what, room))
        return found

    def _bare_room(self, said):
        """"in the kitchen" -> "kitchen"."""
        said = norm(said)
        for word in sorted((norm(w) for w in self._texts()["in"]), key=len, reverse=True):
            if said.startswith(f"{word} "):
                return said[len(word) + 1:]
        return said

    def handle_players(self, message):
        """The media player here tells what it can play: OCP asks it too."""
        if own.BROWSER or SessionManager.get(message).session_id == "default":
            self._knows_rooms = any(ROOM in str(p.get("supported_uris")) for p in (message.data or {}).values() if isinstance(p, dict))

    def _there(self, message, id_, station, room):
        """The address of a station in a room. Somebody else's player, one that thinks here, may not know rooms."""
        here = own.BROWSER or SessionManager.get(message).session_id == "default"
        if here and not self._knows_rooms:
            self.bus.emit(Message(PLAYERS))      # for the next time: it may have started after us
        if not here or not self._knows_rooms:
            return f"{station.url}{MARK}{quote(id_, safe='/')}@{quote(room)}"
        what = {"room": room, "uri": station.url, "title": station.name, "artist": station.sender}
        return f"{ROOM}////:" + quote(json.dumps(what, ensure_ascii=False, separators=(",", ":")), safe="")

    # -- it is to play ------------------------------------------------------------------------------------------

    def _player_took_it(self, message, id_, room):
        """The media player starts something. A room: it asks the speaker, and we tell what came of it."""
        if self._away and self._away["here"] and not room:       # it goes from one of its players to another, and forgets the speaker
            self._ask(OUTPUT + "stop", {"output": self._away["output"]})
            self._away = None
        self._expected = (id_, room, message, time.monotonic()) if room else None

    def _for_a_room(self, message, uri):
        """A media player got an address that is for a room, and plays it where it is: here, or on the Emkay one talks to."""
        def begun():
            id_, room = marked(uri)
            self.bus.emit(message.forward("ovos.common_play.stop", {}))
            self._send(message, id_, room=room)
        self._later("begun", BEGUN, begun)

    def handle_nobody_plays(self, message):
        """OCP has found no player where one talks from, and hands the address to the audio service. Is there none here
        either, a station of ours goes to a speaker."""
        tracks = message.data.get("tracks") or message.data.get("uris") or []
        uri = next(iter([tracks] if isinstance(tracks, str) else tracks), "")
        uri = uri if isinstance(uri, str) else next(iter(uri or []), "")
        if (uri, True) == (self._heard[0], time.monotonic() - self._heard[1] < 2):     # the same, under its other name
            return
        id_, room = marked(uri)
        id_ = id_ or next((i for i, s in self._lineup().items() if s.url and s.url == uri), "")
        if not id_ or self._local_only:
            return
        self._heard = (uri, time.monotonic())
        if room:
            self.bus.emit(message.forward("mycroft.audio.service.stop", {"by": self.skill_id}))
            self._send(message, id_, room=room)
            return
        self._ask(AUDIO, {}, lambda answer, m: None if answer is not None else self._where(m, id_), message, QUICK)

    def _where(self, message, id_):
        """Nobody said where, and nothing plays here."""
        site = str(((message.context or {}).get("session") or {}).get("site_id") or "")

        def told(answer, message):
            self._ask(OUTPUT + "get", {}, lambda got, m: self._choose(got, m, id_, (answer or {}).get("room") or ""), message)
        self._ask(SITE, {"site_id": site}, told, message, QUICK)

    def _choose(self, answer, message, id_, room):
        self._know(answer)
        speakers = self._usable()
        rooms = list(dict.fromkeys(o["room"] for o in speakers if o.get("room")))
        room = next((r for r in rooms if norm(r) == norm(room)), "") if room else ""
        if room or len(rooms) == 1:
            self._send(message, id_, room=room or rooms[0])
        elif len(rooms) > 1:
            said = self._which(message, rooms)
            if said:
                self._send(message, id_, room=self._bare_room(said))
        elif len(speakers) == 1:
            self._send(message, id_, output=speakers[0]["id"])
        else:
            self._say_to(message, "no_speaker")

    def _which(self, message, rooms):
        """Asks once. OCP brought us here and no intent of ours, so the session is told that we can take an answer."""
        session = SessionManager.get(message)
        if hasattr(session, "add_converse_handler"):
            session.add_converse_handler(self.skill_id)
            message.context["session"] = session.serialize()
        said = ", ".join(rooms[:-1]) + f" {self._texts()['or']} " + rooms[-1]
        return self.get_response("which_room", {"rooms": said}, num_retries=0, message=message)

    def _say_to(self, message, name, **values):
        """`message` is looked for by speak(): the one who asked is the one to hear it."""
        self._say(name, **values)

    def _send(self, message, id_, room="", output=""):
        """To a speaker, which fetches the station's address itself."""
        station = self._lineup().get(id_)
        if self._local_only or not station or not station.url:
            self._say_to(message, "local_only" if self._local_only else "no_speaker")
            return
        what = {"uri": station.url, "title": station.name, "artist": station.sender, **({"output": output} if output else {"room": room})}
        if urlsplit(station.url).path.endswith(".m3u8"):
            what["mime"] = "application/vnd.apple.mpegurl"

        self._ask(OUTPUT + "play", {k: v for k, v in what.items() if v}, lambda answer, m: self._speaker_said(answer, m, id_, room), message)

    def _speaker_said(self, answer, message, id_, room, here=False):
        """What the speaker said to it. `here`: the media player on this device asked it, and tells it to stop too."""
        station = self._lineup().get(id_)
        if not answer or answer.get("ok") is False or not station:
            code = ((answer or {}).get("error") or {}).get("code") or "no_room"
            self._say_to(message, "no_speaker" if code in ("no_room", "not_found") else "speaker_failed")
            return
        there, session = answer.get("output") or {}, SessionManager.get(message)
        if self._away and self._away["output"] != there.get("id"):
            self._ask(OUTPUT + "stop", {"output": self._away["output"]})
        self._away = away = {"output": there.get("id") or "", "name": there.get("room") or there.get("name") or room, "station": id_,
                             "since": self._now(), "here": here, "session": session.session_id}
        self._on_air, self._on_air_name = id_, station.name
        if not here and hasattr(session, "activate_skill"):      # OCP has nothing playing there: "stop" is for us
            session.activate_skill(self.skill_id)
            message.context["session"] = session.serialize()
        self._say_to(message, "on_speaker", station=station.name, speaker=away["name"])
        self._later("heard", HEARD, lambda: self._is_it_heard(message, away))

    def _is_it_heard(self, message, away):
        """A speaker can say yes, and be silent all the same: it can't reach the station."""
        def told(answer, message):
            if self._away is away and answer and answer.get("ok") is not False and answer.get("state") == "idle":
                self._say_to(message, "silent", station=self._on_air_name, speaker=away["name"])
        if self._away is away:
            self._ask(OUTPUT + "state", {"output": away["output"]}, told, message)

    # -- while it plays there ---------------------------------------------------------------------------------------

    def handle_speakers(self, message):
        """The speakers changed. When ours fell silent, somebody has turned it off."""
        self._know(message.data or {})
        away = self._away
        if not away or self._now() < away["since"] + STARTING:
            return
        ours = next((o for o in self._outputs if o["id"] == away["output"]), None)
        if ours is None or ours.get("state") in ("idle", "unavailable"):
            self._come_home(tell=False)

    def _come_home(self, tell=True):
        """It no longer plays there. `tell`: stop it."""
        away, self._away = self._away, None
        if not away:
            return False
        if tell:
            self._ask(OUTPUT + "stop", {"output": away["output"]})
        self._on_air, self._on_air_name = None, ""
        if away["here"]:
            self._player_stopped()
        return True

    def _player_stopped(self):
        self.bus.emit(Message("ovos.common_play.player.state", {"state": PlayerState.STOPPED}))

    def _control(self, kind, message):
        """OCP found no player where one talks from, and tells the audio service: "pause", "resume" and "stop"."""
        away = self._away
        if away and not away["here"] and (message.data or {}).get("by") != self.skill_id and \
                SessionManager.get(message).session_id == away["session"]:
            if kind == "stop":
                self._come_home()
            else:
                self._ask(OUTPUT + kind, {"output": away["output"]})

    def can_stop(self, message=None) -> bool:
        return bool(self._away) and not self._away["here"]

    def stop(self):
        return self.can_stop() and self._come_home()
