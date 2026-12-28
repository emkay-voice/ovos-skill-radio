"""What the control panel changes, seen from the guide."""
from conftest import ask, say

from ovos_media_provider_radio import own

XML = """<tv><channel id="1"><display-name>My FM</display-name></channel>
<programme channel="1" start="20261227113000 +0000" stop="20261227130000 +0000"><title>Breakfast</title></programme></tv>""".encode()


def test_the_guide_without_providers(skill):
    ask(skill, "provider.turn", id="public")
    skill.handle_now(say("what is on the radio"))
    assert "turn on a provider" in skill.said[0]


def test_a_station_of_the_users_own_has_the_programmes_of_the_same_name(skill):
    skill.panel._add([{"name": "P1", "url": "https://a.example.org/1"}])
    skill.handle_on(say("what is on p1"))
    assert skill.said == ["P1: The long talk, until 14:00. At 14:00: News."]


def test_an_own_guide(skill):
    skill.panel._add([{"name": "My FM", "url": "https://e.org/fm"}])
    skill._fetch = lambda address: {"https://e.org/guide.xml": XML}[address]
    assert ask(skill, "settings.save", xmltv="https://e.org/guide.xml") == {"saved": True}
    skill.handle_on(say("what is on my fm"))
    assert skill.said == ["My FM: Breakfast, until 14:00."]
    ask(skill, "settings.save", xmltv="")
    assert "xmltv" not in str(skill._kept.kept)


def test_what_is_on_for_the_control_panel(skill):
    skill._refresh()
    assert [(i["name"], i["now"]) for i in ask(skill, "stations")["items"]] == [("P1", "Now: The long talk"), ("P2", "Now: A concert")]


def test_new_names_are_learned(skill):
    learned = []
    skill.intent_service.register_padatious_intent = lambda name, file, lang: learned.append(open(file, encoding="utf-8").read())
    skill.radio.set("own", [{"id": "x", "name": "Radio X2", "url": "https://e.org/x"}])
    skill._teach()
    skill._teach()
    assert len(learned) == 1 and "radio x2|radio x 2|p1|p 1" in learned[0] and "{N}" not in learned[0]
    assert "p4" not in learned[0]                  # not the user's: only found by searching


def test_names_are_forgotten_with_the_last_station(skill):
    learned, gone, heard = [], [], []
    skill.intent_service.register_padatious_intent = lambda name, file, lang: learned.append(open(file, encoding="utf-8").read())
    skill.intent_service.remove_intent = gone.append
    skill.add_event = lambda *a, **k: heard.append(a[0])
    for turn in (True, False, False, True):
        skill.radio.set("shown", {} if turn else {"public/p1": False, "public/p2": False})
        skill._teach()
    assert gone == ["on.intent"] and "p2" in learned[-1] and len(heard) <= 1


def test_in_a_browser(skill, monkeypatch):
    """Nothing is asked for beforehand there, so opening the page has today's programmes ready for its next look."""
    monkeypatch.setattr(own, "BROWSER", True)
    skill.later.clear()
    assert {i["now"] for i in ask(skill, "stations")["items"]} == {""}            # not known is not shown as a dash
    dict(skill.later)["today"]()
    assert ask(skill, "stations")["items"][0]["now"] == "Now: The long talk"
