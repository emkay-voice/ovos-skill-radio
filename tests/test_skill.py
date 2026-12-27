"""What one can ask, and how it is played."""
import json

import pytest
from conftest import H, NOON, ask, say
from ovos_bus_client.message import Message
from ovos_skill_radio import own
from ovos_utils.ocp import MediaType, PlaybackType


def test_now(skill):
    skill.handle_now(say("what is on the radio"))
    assert skill.said == ["P1: The long talk, until 14:00. P2: A concert, until 18:00."]
    assert "The good hour" in skill.pages[0] and 'data-station="public/p1"' in skill.pages[0] and "P4" not in skill.pages[0]


def test_a_day(skill):
    skill.handle_now(say("what is on the radio tonight"))
    assert skill.said == ["Tonight. P1 at 20:00: Evening <music>. P2 at 20:00: Jazz."]
    assert "Evening &lt;music&gt;" in skill.pages[0]


def test_one_station(skill):
    skill.handle_on(say("what is on p1"))
    skill.handle_on(say("what is on P 1 tonight"))
    skill.handle_on(say("what is on p4 københavn"))
    skill.handle_on(say("what is on p1 tomorrow"))
    assert skill.said == ["P1: The long talk, until 14:00. At 14:00: News.", "Tonight. At 20:00: Evening <music>.",
                          "At 15:00: Local radio.", "Tomorrow. At 20:00: The good hour: Again."]


@pytest.mark.parametrize("words, answer", [
    ("what is on p1 at 14", "P1 at 14:00: News."), ("what is on p1 at 8 pm", "P1 at 20:00: Evening <music>."), ("what is on p1 at 8", "P1 at 20:00: Evening <music>."),
    ("what is on p2 at 20:30", "P2 at 20:00: Jazz."), ("what is on p1 tomorrow at 20", "P1 at 20:00: The good hour: Again."),
    ("what is on p1 at 3", "P1 at 14:03: The good hour: On time.")])
def test_a_time(skill, words, answer):
    if words.endswith("at 3"):                    # 15:00: nothing then, and it says so
        answer = "I don't know of anything on then."
    skill.handle_on(say(words))
    assert skill.said == [answer]


def test_when(skill):
    skill.handle_when(say("when is the good hour on the radio", programme="the good hour"))
    skill.handle_when(say("when is the long talk on the radio", programme="the long talk"))
    skill.handle_when(say("when is the good hour on tomorrow", programme="the good hour on tomorrow"))
    skill.handle_when(say("when is nothing", programme="nothing"))
    assert skill.said == ["The good hour: On time is on P1, 14:03. The good hour: Again is on P1, tomorrow 20:00.", "The long talk is on P1 now, until 14:00.",
                          "The good hour: Again is on P1, tomorrow 20:00.", "I can't find nothing on the radio in the coming days."]


def test_common_query_answers_only_what_it_knows_and_never_asks_the_net(skill):
    asked = skill.providers_here["public"].provider.asked
    assert skill.answer_when("when is the good hour", "en-US") == (None, 0) and asked == []
    skill._refresh()
    before = len(asked)
    answer, sure = skill.answer_when("when is the good hour?", "en-US")
    assert answer.startswith("The good hour: On time is on P1, 14:03.") and sure == 0.9
    for other in ("when is christmas", "when is the meeting", "when is good friday", "who is the good hour", "when is the news"):
        assert skill.answer_when(other, "en-US") == (None, 0), other
    assert len(asked) == before


def test_the_sources_are_asked_seldom(skill):
    asked = skill.providers_here["public"].provider.asked
    for _ in range(3):
        skill.handle_on(say("what is on p1"))
    assert asked == [-13]                          # one page: today's
    skill._refresh()
    assert len(asked) == 8
    skill._now = lambda: NOON + 7 * H
    skill.handle_on(say("what is on p1"))
    assert len(asked) == 9                         # today's again after six hours, the rest later


def test_offline(skill):
    skill.providers_here["public"].provider.broken = True
    skill.handle_now(say("what is on the radio"))
    skill.handle_on(say("what is on p1"))
    assert "don't know any radio programmes" in skill.said[0] and skill.said[1] == "I don't know the programmes of P1."
    assert len(skill.providers_here["public"].provider.asked) == 1     # and is left alone for a while


def test_play_by_name(skill):
    found = {p: [e for e in skill.search_radio(p, MediaType.GENERIC)] for p in ("p1", "p 1", "radio p2", "p4 københavn", "p3", "some music", "p")}
    assert [e.title for e in found["p1"]] == [e.title for e in found["p 1"]] == ["P1"] and found["radio p2"][0].title == "P2"
    assert found["p4 københavn"][0].uri == "https://radio.example.org/p4.mp3" and not found["p3"] and not found["some music"] and not found["p"]
    e = found["p1"][0]
    assert e.playback == PlaybackType.AUDIO and e.media_type == MediaType.RADIO and e.match_confidence == 100
    assert not list(skill.search_radio("p1", MediaType.MOVIE))


def test_this_and_after(skill):
    skill.handle_this(say("what radio programme is this"))
    media = {"uri": "https://radio.example.org/p1.mp3", "title": "P1", "media_type": MediaType.RADIO}
    skill.bus.emit(Message("ovos.common_play.play", {"media": media}))
    skill.handle_this(say("what radio programme is this"))
    skill.handle_after(say("what comes next on the radio"))
    skill.bus.emit(Message("ovos.common_play.play", {"media": {"uri": "http://elsewhere/x", "title": "Public P1 (AAC)", "media_type": MediaType.GENERIC}}))
    skill.handle_this(say("what radio programme is this"))      # the same station, found by a catalogue
    skill.bus.emit(Message("ovos.common_play.play", {"media": {"uri": "http://elsewhere/y", "title": "Jazz FM", "media_type": 0, "skill_id": "pyradios"}}))
    skill.handle_this(say("what radio programme is this"))
    assert skill.said[0].startswith("I don't know that programme") and skill.said[1:] == [
        "P1: The long talk, until 14:00.", "At 14:00: News.", "P1: The long talk, until 14:00.", "I don't know the programmes of Jazz FM."]


def test_latest_through_the_media_player(skill):
    skill.handle_latest(say("play the latest episode of the good hour", programme="the good hour"))
    skill.handle_latest(say("play the latest episode of x", programme="x"))
    assert [(p["uri"], p["playback"], p["media_type"]) for p in skill.played] == [("https://radio.example.org/rec.mp3", PlaybackType.AUDIO, MediaType.PODCAST)]
    assert "episode of x" in skill.said[0]


def test_list(skill):
    skill.handle_list(say("which radio stations do you know"))
    assert skill.said == ["I know these stations: P1 and P2."]


def test_local_only(skill):
    skill.bus.emit(Message("ovos.local_only.changed", {"enabled": True}))
    skill.handle_now(say("what is on the radio"))
    assert "keeping to this device" in skill.said[0] and not skill.providers_here["public"].provider.asked
    assert not list(skill.search_radio("p1", MediaType.RADIO)) and "error" in ask(skill, "play", id="public/p1")


def test_a_browser_asks_the_house(skill, monkeypatch):
    monkeypatch.setattr(own, "BROWSER", True)
    station = {"name": "x", "sender": "DR", "url": "https://dr.example.org/1.mp3", "says": [], "main": True}
    skill.sent.clear()
    skill._ask_house()
    asked = [m for m in skill.sent if "guide" in m.msg_type]
    assert [m.msg_type for m in asked] == ["ovos.radio.guide.stations"]              # and it doesn't answer itself
    skill.bus.emit(Message("ovos.radio.guide.stations.response", {"ok": False, "error": {"code": "not_borrowed"}}))
    skill.bus.emit(Message("ovos.radio.guide.stations.response", {"stations": [
        {**station, "id": "dr/p1", "name": "DR P1", "says": ["dr one"]}, {**station, "id": "public/p2", "name": "P2"}, *[{**station, "id": f"dr/{i}", "name": f"R{i}"} for i in range(4)]]}))
    skill.bus.emit(Message("ovos.radio.guide.programmes.response", {"programmes": {"dr/p1": [[NOON - 60, NOON + 60, "From the house"]]}}))
    portions = [m.data["stations"] for m in skill.sent if m.msg_type == "ovos.radio.guide.programmes"]
    assert [len(p) for p in portions] == [4, 2] and portions[0][0] == "dr/p1"
    skill.handle_on(say("what is on dr one"))
    assert skill.said == ["DR P1: From the house, until 13:01."] and skill._lineup()["public/p2"].sender == "The Public"


def test_the_house_answers(skill):
    skill._set("own", [{"id": "mine", "name": "Mine", "url": "https://secret.example.org/?token=1"}])
    d = ask(skill, "guide.stations")
    assert [s["id"] for s in d["stations"]] == ["public/p1", "public/p2", "public/p4"] and "secret" not in json.dumps(d)
    assert not skill.providers_here["public"].provider.asked                        # a probe costs nothing
    d = ask(skill, "guide.programmes", stations=["public/p1", "own/mine", "nobody"])
    assert d["programmes"]["public/p1"][0] == [NOON - H, NOON + H, "The long talk"] and d["programmes"]["nobody"] == [] and len(d["programmes"]) == 2


def test_a_device_that_can_read_for_itself_asks_no_house(skill):
    skill.sent.clear()
    skill._ask_house()
    assert not skill.sent


def test_a_source_a_browser_cannot_read_is_not_tried_there(skill, monkeypatch):
    public = skill.providers_here["public"].provider
    monkeypatch.setattr(public, "browser", False)
    monkeypatch.setattr(own, "BROWSER", True)
    skill.handle_on(say("what is on p1"))
    assert not public.asked and skill.said == ["I don't know the programmes of P1."]
    monkeypatch.setattr(own, "BROWSER", False)
    skill.handle_on(say("what is on p1"))
    assert public.asked
