"""A station on a speaker in the house. The house here is a few answers on the bus, as ovos-PHAL-plugin-media-output and
ovos-PHAL-plugin-home give them."""
import pytest
from conftest import find
from ovos_bus_client.message import Message
from ovos_bus_client.session import Session

from ovos_skill_radio.speakers import in_a_room

KITCHEN = {"id": "ha:kitchen", "name": "Kitchen speaker", "room": "Kitchen", "state": "idle"}
LIVING = {"id": "cast:living", "name": "Big one", "room": "Living", "state": "idle"}
TV = {"id": "cast:tv", "name": "TV", "room": "Attic", "state": "idle", "video": True, "tv": True}
GONE = {"id": "ha:gone", "name": "Old", "room": "Hall", "state": "unavailable"}
URL = "https://a.example.org/p1.mp3"


class House:
    def __init__(self, bus):
        self.bus, self.outputs, self.sites, self.asked, self.player = bus, [], {}, [], False
        self.state = {}                          # what a speaker tells of itself
        for kind in ("get", "play", "state", "stop", "pause", "resume"):
            bus.on("ovos.media.output." + kind, lambda m, k=kind: self.output(k, m))
        bus.on("ovos.home.site.get", lambda m: bus.emit(m.response({"ok": True, "room": self.sites.get(m.data["site_id"], "")})))
        bus.on("mycroft.audio.is_alive", lambda m: self.player and bus.emit(m.response({"status": True})))

    def output(self, kind, message):
        if kind == "get":
            self.bus.emit(message.response({"ok": True, "outputs": self.outputs}))
            return
        self.asked.append((kind, message.data))
        room, id_ = message.data.get("room"), message.data.get("output")
        there = next((o for o in self.outputs if o["id"] == id_ or room and room.startswith(o["room"].lower())
                      or o["room"] == room), None)
        self.bus.emit(message.response({"ok": True, "output": there, **self.state} if there else {"ok": False, "error": {"code": "no_room", "message": room}}))

    def has(self, skill, *outputs):
        self.outputs = list(outputs)
        self.bus.emit(Message("ovos.media.output.changed", {"outputs": self.outputs}))


@pytest.fixture
def house(skill):
    house = House(skill.bus)
    skill.speak = lambda text, *a, **k: skill.said.append(text)
    lineup = skill._lineup()
    lineup["public/p1"].url = URL
    skill._lineup = lambda: lineup
    return house


def found(skill, phrase, session="default"):
    return [r.uri for r in find(skill, phrase, session)]


def knows_rooms(skill, yes=True, session="default"):
    """What the media player here can play, as ovos-media tells it."""
    skill.bus.emit(Message("ovos.common_play.list_backends.response", {"browser": {"supported_uris": ["https"]}, **({
        "house-room": {"supported_uris": ["house-room", "house-room//"]}} if yes else {})}, {"session": Session(session).serialize()}))


def player_starts(skill, uri, context=None):
    skill.bus.emit(Message("ovos.common_play.play", {"media": {"uri": uri, "title": "P1", "skill_id": "radio"}}, context))


def timer(skill, name):
    return [fn for n, fn in skill.later if n == name][-1]


def nobody(uri=URL, site="", session="default"):
    """OCP found no player where one talks from."""
    return Message("mycroft.audio.service.play", {"tracks": [uri], "utterance": "p1"}, {"session": Session(session, site_id=site or "unknown").serialize()})


def said_to_the_house(skill, **where):
    """... and no audio service answers here either."""
    skill._heard = ("", 0)
    skill.bus.emit(nobody(**where))
    timer(skill, "mycroft.audio.is_alive")()


def test_a_room_is_found_in_what_was_said(skill, house):
    assert found(skill, "p1 in the living") == []                    # no speakers in the house: not ours
    house.has(skill, KITCHEN, LIVING)
    there = f"{URL}#radio=public/p1@"
    assert found(skill, "p1") == [URL]
    assert found(skill, "p1 in the livingroom") == [there + "livingroom"]
    assert found(skill, "radio p1 in the kitchen") == [there + "kitchen"]
    assert found(skill, "p1 kitchen") == [there + "kitchen"]         # a room with a speaker needs no "in the"
    assert found(skill, "p1 in the guest room") == [there + "guest%20room"]         # that there is none is told afterwards
    assert found(skill, "p1 tomorrow") == found(skill, "something in the kitchen") == []
    skill._local_only = True
    assert found(skill, "p1 in the kitchen") == []


def test_the_address_the_player_gets(skill, house):
    house.has(skill, KITCHEN)
    marked = f"{URL}#radio=public/p1@kitchen"
    assert found(skill, "p1 in the kitchen") == [marked] and any(m.msg_type == "ovos.common_play.list_backends" for m in skill.sent)
    knows_rooms(skill, session="tablet")         # somebody else's player
    assert found(skill, "p1 in the kitchen") == [marked]
    knows_rooms(skill)
    uri, = found(skill, "p1 in the kitchen")
    assert in_a_room(uri) == {"room": "kitchen", "uri": URL, "title": "P1", "artist": "The Public"} and uri.startswith("house-room////:")
    assert found(skill, "p1 in the kitchen", session="tablet") == [marked]
    knows_rooms(skill, False)
    assert found(skill, "p1 in the kitchen") == [marked]


def test_the_player_knows_rooms(skill, house):
    """An Emkay, that borrows the house's speakers: its player asks the speaker itself, and we tell."""
    house.has(skill, KITCHEN, LIVING)
    knows_rooms(skill)
    player_starts(skill, found(skill, "p1 in the kitchen")[0])
    assert house.asked == [] and skill._on_air == "public/p1"
    skill.bus.emit(Message("ovos.media.output.play", {"room": "kitchen", "uri": URL}, {"source": "house-room"}))
    assert skill.said == ["P1 is playing in Kitchen."] and [k for k, _ in house.asked] == ["play"]
    assert not skill.can_stop() and not skill.stop()                 # that is the player's, and "pause" too
    player_starts(skill, found(skill, "p1 in the living")[0])          # it moves: off in the kitchen
    skill.bus.emit(Message("ovos.media.output.play", {"room": "living", "uri": URL}, {"source": "house-room"}))
    assert house.asked[-1] == ("stop", {"output": "ha:kitchen"}) and skill.said.pop() == "P1 is playing in Living."
    count = len(house.asked)
    skill.bus.emit(Message("ovos.common_play.stop"))
    assert skill._on_air is skill._away is None and len(house.asked) == count
    player_starts(skill, found(skill, "p1 in the kitchen")[0])
    skill.bus.emit(Message("ovos.media.output.play", {"room": "kitchen", "uri": URL}, {"source": "house-room"}))
    player_starts(skill, "https://e.org/song.mp3")
    assert house.asked[-1] == ("stop", {"output": "ha:kitchen"}) and skill._away is None
    skill.said.pop()
    player_starts(skill, found(skill, "p1 in the garage")[0])
    skill.bus.emit(Message("ovos.media.output.play", {"room": "garage", "uri": URL}, {"source": "house-room"}))
    assert skill.said[-1] == "I don't know of a speaker there."
    skill.bus.emit(Message("ovos.media.output.play", {"room": "kitchen", "uri": URL}, {"source": "somebody"}))
    assert len(skill.said) == 2                  # not ours to tell


def test_a_player_that_does_not_know_rooms(skill, house):
    """Here, or on an Emkay when this is the house: it is stopped, and the speaker is ours."""
    house.has(skill, KITCHEN, LIVING)
    session = {"session": Session("tablet").serialize(), "destination": ["tablet"]}
    player_starts(skill, found(skill, "p1 in the kitchen", "tablet")[0], session)
    assert house.asked == [] and skill._on_air is None
    timer(skill, "begun")()
    stops = [m for m in skill.sent if m.msg_type == "ovos.common_play.stop"]
    assert stops[0].context["destination"] == ["tablet"] and skill.said == ["P1 is playing in Kitchen."]
    assert house.asked == [("play", {"room": "kitchen", "uri": URL, "title": "P1", "artist": "The Public"})]
    skill.bus.emit(Message("ovos.common_play.stop", {}, {"session": Session("another").serialize()}))
    assert skill.can_stop()                      # somebody else's music
    skill.bus.emit(Message("ovos.common_play.stop", {}, session))
    assert house.asked[-1] == ("stop", {"output": "ha:kitchen"}) and not skill.can_stop() and skill._on_air is None


def test_no_player_at_all(skill, house):
    """OCP tells the audio service, and there is none."""
    house.has(skill, KITCHEN)
    uri, = found(skill, "p1 in the kitchen", "wall")
    skill.bus.emit(nobody(uri, session="wall"))
    for kind, session in (("pause", "wall"), ("resume", "wall"), ("stop", "another"), ("stop", "wall")):
        skill.bus.emit(Message(f"mycroft.audio.service.{kind}", {}, {"session": Session(session).serialize()}))
    assert [k for k, _ in house.asked] == ["play", "pause", "resume", "stop"] and skill._away is None


def test_the_speaker_says_yes_and_is_silent(skill, house):
    house.has(skill, KITCHEN)
    for state, more in (({"state": "playing"}, 0), ({}, 0), ({"state": "idle"}, 1)):
        skill.said.clear()
        house.state = state
        skill._heard = ("", 0)
        skill.bus.emit(nobody(found(skill, "p1 in the kitchen", "wall")[0], session="wall"))
        timer(skill, "heard")()
        assert skill.said == ["P1 is playing in Kitchen."] + ["The speaker was given P1, but it is silent: Kitchen."] * more
    skill.stop()
    timer(skill, "heard")()
    assert len(skill.said) == 2


def test_no_speaker_there(skill, house):
    house.has(skill, KITCHEN)
    skill.bus.emit(nobody(found(skill, "p1 in the garage")[0]))
    assert skill.said == ["I don't know of a speaker there."] and not skill.can_stop()


def test_nobody_said_where(skill, house):
    house.sites = {"wall": "Living", "cellar": "Cellar"}
    house.has(skill, KITCHEN, LIVING, TV, GONE)
    questions = []
    skill.get_response = lambda dialog, data=None, **k: questions.append((dialog, data["rooms"])) or "in the living"
    said_to_the_house(skill, site="wall")
    assert house.asked[-1][1]["room"] == "Living" and questions == []          # where one talks from
    said_to_the_house(skill, site="cellar")
    assert questions == [("which_room", "Kitchen or Living")] and house.asked[-1][1]["room"] == "living"
    count = len(house.asked)
    skill.get_response = lambda *a, **k: None
    said_to_the_house(skill)
    assert len(house.asked) == count                                           # no answer: nothing
    house.has(skill, KITCHEN, TV, GONE)
    said_to_the_house(skill)
    assert house.asked[-1][0] == "stop" and house.asked[-2][1]["room"] == "Kitchen"        # the only one, and off in the living room


def test_what_is_not_ours_to_place(skill, house):
    house.has(skill, KITCHEN)
    skill.bus.emit(nobody("https://e.org/song.mp3"))
    house.player = True                          # there is an audio service here
    skill.bus.emit(nobody())
    assert house.asked == []
    house.player = False
    house.has(skill)
    skill.bus.emit(nobody("https://e.org/other.mp3"))
    assert skill.said == []


def test_it_was_turned_off_there(skill, house):
    house.has(skill, KITCHEN)
    said_to_the_house(skill)
    assert skill.can_stop()
    house.has(skill, KITCHEN)                    # still starting
    assert skill.can_stop()
    now = skill._now()
    skill._now = lambda: now + 60
    house.has(skill, {**KITCHEN, "state": "playing"})
    assert skill.can_stop()
    house.has(skill, KITCHEN)
    assert not skill.can_stop() and "stop" not in [k for k, _ in house.asked]
