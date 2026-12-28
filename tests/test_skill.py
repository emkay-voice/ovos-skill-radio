"""What one can ask, and how it is played."""
import json

import pytest
from conftest import ask, find, H, LANGS, NOON, say
from ovos_broadcast_guide import norm
from ovos_bus_client.message import Message
from ovos_spec_tools import expand
from ovos_skill_radio import own
from ovos_skill_radio.provider import Station
from mediavocab import MediaType as MV, StreamMode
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
    found = {p: find(skill, p) for p in ("p1", "p 1", "radio p2", "p4 københavn", "p3", "some music", "p")}
    assert [r.work.title for r in found["p1"]] == [r.work.title for r in found["p 1"]] == ["P1"] and found["radio p2"][0].work.title == "P2"
    assert found["p4 københavn"][0].uri == "https://radio.example.org/p4.mp3" and not found["p3"] and not found["some music"] and not found["p"]
    r = found["p1"][0]
    assert r.work.media_type == MV.RADIO and r.work.episode is r.work.runtime is None and r.stream_mode == StreamMode.CONTINUOUS and r.match_confidence == 1
    assert find(skill, "p1", medium=MV.RADIO) and not find(skill, "p1", medium=MV.MOVIE) and not find(skill, "")


def test_play_the_latest(skill, monkeypatch):
    from mediavocab import Signals
    from ovos_skill_radio import media
    media.running(skill)
    ask_for = lambda said, lang, **k: media.RecordingsMediaProvider().search(Signals.as_query(title=said, **k), lang)      # noqa: E731
    r, = ask_for("the latest episode of the good hour", "en-US", medium=MV.PODCAST)
    assert (r.work.title, r.uri, r.stream_mode) == ("The good hour: Last week", "https://radio.example.org/rec.mp3", StreamMode.ON_DEMAND)
    assert not ask_for("the latest episode of x", "en-US") and not ask_for("the good hour", "en-US") and not find(skill, "the latest episode of the good hour")
    for lang in LANGS:                           # every language's sentences, without the word for "play"
        monkeypatch.setattr(type(skill), "lang", lang)
        first = expand(skill._file("latest.intent")[0].replace("{programme}", "Brinkmanns Briks"))[0].split(" ", 1)[1]
        assert skill._latest_of(norm(first)) == "brinkmanns briks", first


def test_ocp_in_another_process(skill, monkeypatch):
    from ovos_skill_radio import media
    monkeypatch.setattr(media, "_client", lambda: skill.bus)
    monkeypatch.setattr(media, "running", lambda s: None)
    monkeypatch.setattr(media, "_skill", None)
    assert [r.uri for r in find(skill, "p1")] == ["https://radio.example.org/p1.mp3"] and find(skill, "p7") == []


def test_a_station_comes_once(skill):
    """What a catalogue finds of the same stations is left out."""
    from ovos_skill_radio import media
    def row(who, title, uri, **more):
        return {"skill_id": who, "title": title, "uri": uri, **more}
    ours = [row("radio", r.work.title, r.uri) for r in find(skill, "p1")]
    others = [row("pyradios", "P1", "http://radio.example.org/p1.mp3/"), row("pyradios", "Public P1 (AAC)", "https://e.org/aac"), row("pyradios", "The Old Public P1", "https://radio.example.org/low"),
              row("peer", "P1", "https://house/1", length=-1)]
    stay = [row("pyradios", "P1 Dansk", "https://e.org/2"), row("pyradios", "Swedish P1", "https://e.org/3"), row("pyradios", "P1 Extra", "https://radio.example.org/x"), row("peer", "P1", "https://house/song", length=180000), row("other", "P1", "https://e.org/film")]
    assert media.once(others + ours + stay) == ours + stay
    assert media.once(others + stay) == others + stay        # not ours: OCP's own business
    assert [r["title"] for r in media.once([row("pyradios", "P2", "https://radio.example.org/p2.mp3")])] == ["P2"]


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
    assert not find(skill, "p1") and "error" in ask(skill, "play", id="public/p1")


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


def body(page):
    return page.split("</style>")[1].split("<script>")[0]


@pytest.fixture
def catalogue(skill):
    """radio-browser.info: a small picture, a drawing, and another station."""
    skill.asked = []

    def fetch(address, **k):
        skill.asked.append(address)
        return json.dumps([{"name": n, "url": f"https://e.org/{i}", "favicon": f} for i, (n, f) in enumerate(
            [("The Public P1", "https://e.org/favicon.ico"), ("The Public P1 (AAC)", "https://e.org/p1.svg"), ("P1", "https://e.org/other.svg"),
             ("The Public P1", "http://e.org/open.svg")])]).encode()
    skill._fetch = fetch
    skill._providers["public"].stations = lambda lang, country: [
        Station("p1", "P1", "The Public", "https://radio.example.org/p1.mp3", ["public p1", "the public p1"]),
        Station("p2", "P2", "The Public", "https://radio.example.org/p2.mp3", logo="https://e.org/p2.png"), Station("p3", "P3 <x>", "The Public")]
    return skill


def later(skill, name):
    return [fn for n, fn in skill.later if n == name][-1]()


def test_the_page_of_stations(catalogue):
    skill = catalogue
    skill.handle_list(say("which radio stations do you know"))
    assert skill.said == ["I know these stations: P1, P2 and P3 <x>."] and len(skill.pages) == 2       # what is on now had to be asked for
    page = body(skill.pages[1])
    assert "Radio stations" in page and '<section data-station="public/p1">' in page and "The long talk" in page and "The Public" in page
    assert 'data-letter="P"></span>P1' in page and '<img src="https://e.org/p2.png"' in page and "<section><h2>" in page and "P3 &lt;x&gt;" in page
    assert not skill.asked
    later(skill, "logos")
    assert '<img src="https://e.org/p1.svg"' in skill.pages[2] and len(skill.asked) == 1 and "The%20Public%20P1" not in skill.asked[0]
    assert "the%20public%20p1" in skill.asked[0]                 # and not "P1", for there are more
    later(skill, "logos")
    skill.handle_list(say("which radio stations do you know"))
    assert len(skill.asked) == 1 and "p1.svg" in skill.pages[-1]                                        # it is kept
    skill._now = lambda: NOON + 40 * 86400
    skill._find_logos(skill._lineup())
    assert len(skill.asked) == 2


def test_many_stations(skill):
    skill._add([{"name": f"Station {i}", "url": f"https://e.org/{i}"} for i in range(6)])
    skill.handle_list(say("which radio stations do you know"))
    assert skill.said == ["I know 8 stations. Among them Station 0, Station 1, Station 2, Station 3, Station 4 and Station 5."]
    assert skill.pages[0].count("<section") == 8


def test_a_later_page_is_left_alone(catalogue):
    skill = catalogue
    skill.handle_list(say("which radio stations do you know"))
    look = [fn for n, fn in skill.later if n == "logos"][-1]
    skill.handle_now(say("what is on the radio"))
    shown = len(skill.pages)
    look()
    assert len(skill.pages) == shown and "p1.svg" in skill._logo("public/p1", skill._lineup()["public/p1"])


def test_no_logos_when_it_keeps_to_the_device(catalogue):
    skill = catalogue
    assert skill._logo("public/p2", skill._lineup()["public/p2"])
    skill._local_only = True
    skill.handle_list(say("which radio stations do you know"))
    later(skill, "logos")
    assert "<img" not in body(skill.pages[-1]) and not skill.asked


def test_whose_logo_goes_first(catalogue):
    skill = catalogue
    skill.settings["own"] = [{"id": "x", "name": "Village", "url": "https://e.org/v", "favicon": "https://e.org/cat.png"}]
    skill.settings["xmltv"] = "https://e.org/guide.xml"
    logo = lambda: skill._logo("own/x", skill._lineup()["own/x"])                                       # noqa: E731
    assert logo() == "https://e.org/cat.png"
    skill._fetch = lambda a, **k: b"""<tv><channel id="v"><display-name>Village</display-name><icon src="https://e.org/list.png?a=1&amp;b=2"/></channel>
        <channel id="p"><display-name>P1</display-name><icon src="http://e.org/p1.png"/></channel>
        <programme channel="v" start="20261227110000 +0000" stop="20261227130000 +0000"><title>T</title><icon src="https://e.org/film.png"/></programme></tv>"""
    skill._programmes(NOON, NOON + H)
    assert logo() == "https://e.org/list.png?a=1&b=2" and not skill._listed_logo("public/p1")
    skill.settings["own"][0]["logo"] = "https://e.org/mine.png"
    assert logo() == "https://e.org/mine.png"
    skill.settings["own"][0]["logo"] = "https://e.org/x\" onerror=\"alert(1)"
    assert logo() == "https://e.org/list.png?a=1&b=2"


def test_the_house_lends_the_logos(catalogue, monkeypatch):
    told = ask(catalogue, "guide.stations")["stations"]
    assert {s["id"]: s["logo"] for s in told} == {"public/p1": "", "public/p2": "https://e.org/p2.png", "public/p3": ""}
    monkeypatch.setattr(own, "BROWSER", True)
    monkeypatch.setattr(catalogue, "_providers", {})
    catalogue.handle_house_told(Message("x", {"stations": told}))
    assert catalogue._lineup()["public/p2"].logo == "https://e.org/p2.png"


def test_older_providers_still_fit():
    """They may give the fields by their place: new ones go last."""
    s = Station("p4", "P4", "DR", "https://e.org/p4.mp3", ["dr p4"], "https://e.org", False)
    assert not s.main and not s.logo
