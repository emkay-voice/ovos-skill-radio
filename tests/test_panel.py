"""The control panel's page: providers with terms, the catalogue, the user's own."""
import pytest
import json

from conftest import H, NOON, ask, say

XML = """<tv><channel id="1"><display-name>My FM</display-name></channel>
<programme channel="1" start="20261227113000 +0000" stop="20261227130000 +0000"><title>Breakfast</title></programme></tv>""".encode()


def test_terms_come_first(skill):
    assert "terms/t1" not in skill._lineup()
    items = {i["id"]: i for i in ask(skill, "providers")["items"]}
    assert items["terms"] == {"id": "terms", "name": "With terms", "about": "Read this", "on": False, "ask": True, "can": False}
    assert items["public"]["on"] and items["public"]["about"] == "free"
    assert ask(skill, "provider.turn", id="terms") == {"on": True} and "terms/t1" in skill._lineup()
    assert ask(skill, "provider.turn", id="terms") == {"on": False} and "terms/t1" not in skill._lineup()
    assert ask(skill, "provider.turn", id="public") == {"on": False} and not skill._lineup()
    skill.handle_now(say("what is on the radio"))
    assert "turn on a provider" in skill.said[0]
    assert "error" in ask(skill, "provider.turn", id="x")


def test_stations(skill):
    skill._refresh()
    items = ask(skill, "stations")["items"]
    assert [(i["name"], i["now"], i["on"]) for i in items] == [("P1", "The long talk", True), ("P2", "A concert", True), ("P4 København", "–", False)]
    assert ask(skill, "station.turn", id="public/p4") == {"on": True} and ask(skill, "station.turn", id="public/p1") == {"on": False}
    skill.handle_list(say("list"))
    assert skill.said == ["I know these stations: P2 and P4 København."]
    assert ask(skill, "play", id="public/p1") == {"playing": "public/p1"} and skill.played[0]["uri"].endswith("p1.mp3")


def test_the_catalogue(skill):
    answer = [{"name": " P1 ", "url_resolved": "https://a.example.org/1", "countrycode": "DK", "codec": "MP3", "bitrate": 128}, {"name": "", "url": "https://x"}]
    skill._fetch = lambda address: json.dumps(answer).encode() if "name=p%201" in address else b"[]"
    assert ask(skill, "find", name="p 1") == {"found": 1}
    assert ask(skill, "found")["items"] == [{"id": "https://a.example.org/1", "name": "P1", "more": "DK, MP3, 128 kbit/s"}]
    assert ask(skill, "found.add", id="https://a.example.org/1") == {"added": 1} and ask(skill, "found.add", id="https://a.example.org/1") == {"added": 0}
    skill.handle_on(say("what is on p1"))         # the user's own P1 has the programmes of the provider's
    assert skill.said == ["P1: The long talk, until 14:00. At 14:00: News."]
    assert ask(skill, "find", name="zzz") == {"error": "radio.own_none"}
    assert ask(skill, "own.remove", id="p1") == {"removed": True}


def test_own_stations_and_an_own_guide(skill):
    files = {"https://e.org/list.m3u": b"#EXTM3U\n#EXTINF:-1,My FM\nhttps://e.org/fm\n#EXTINF:-1 x=\"1\",Other\nhttp://e.org/other\n",
             "https://e.org/one.m3u": b"http://e.org/one.mp3\n", "https://e.org/guide.xml": XML}
    skill._fetch = lambda address: files[address]
    assert ask(skill, "own.add", link="ftp://x", name="x") == {"error": "radio.own_bad"} == ask(skill, "own.add", link="https://e.org/a.mp3")
    assert ask(skill, "own.add", link="https://e.org/no.m3u") == {"error": "radio.own_failed"}
    assert ask(skill, "own.add", link="https://e.org/list.m3u") == {"added": 2}
    assert ask(skill, "own.add", link="https://e.org/one.m3u", name="One") == {"added": 1}
    assert [o["url"] for o in ask(skill, "own.list")["items"]] == ["https://e.org/fm", "http://e.org/other", "http://e.org/one.mp3"]
    assert ask(skill, "settings.save", xmltv="http://e.org/guide.xml") == {"error": "radio.own_bad"}
    assert ask(skill, "settings.save", xmltv="https://e.org/guide.xml") == {"saved": True} and ask(skill, "settings") == {"xmltv": "https://e.org/guide.xml"}
    skill.handle_on(say("what is on my fm"))
    assert skill.said == ["My FM: Breakfast, until 14:00."]
    assert NOON + H                                # 14:00 in Copenhagen


def test_new_names_are_learned(skill):
    learned = []
    skill.intent_service.register_padatious_intent = lambda name, file, lang: learned.append(open(file, encoding="utf-8").read())
    skill._set("own", [{"id": "x", "name": "Radio X2", "url": "https://e.org/x"}])
    skill._teach()
    skill._teach()
    lines = learned[0].splitlines()
    assert len(learned) == 1 and "radio x2|radio x 2|p1|p 1" in lines[0] and "p4" not in lines[0] and "{N}" not in learned[0]
    assert [line for line in lines if "p4 københavn" in line] == lines[-2:]      # not in the guide: only the plainest


@pytest.mark.parametrize("name, said", [("BBC Radio 4 (128k)", "BBC Radio 4"), ("Classic FM HD", "Classic FM"), ("Jazz 128 kbps - MP3", "Jazz"),
                                        ("P4 København", "P4 København"), ("Radio 24", "Radio 24"), ("(128k)", "(128k)"), ("HD", "HD")])
def test_a_catalogues_names_as_they_are_said(name, said):
    from ovos_skill_radio import own
    assert own.clean(name) == said


def test_a_station_is_known_by_the_name_one_says(skill):
    skill._found = [{"name": "BBC Radio 4 (128k)", "url": "https://e.org/4", "more": "", "country": "GB"}]
    ask(skill, "found.add", id="https://e.org/4")
    assert skill._get("own")[-1]["name"] == "BBC Radio 4"
    skill._add([{"name": "Classic FM HD", "url": "https://e.org/c"}])             # one added before this
    names = skill._names(skill._lineup())
    assert "bbc radio 4" in names and "classic fm" in names and "classic fm hd" in names
