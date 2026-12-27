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


def names(items):
    return [i["name"] for i in items]


def test_only_the_users_stations_are_listed(skill):
    skill._refresh()
    items = ask(skill, "stations")["items"]
    assert [(i["name"], i["now"], i["own"], i["given"]) for i in items] == [("P1", "Now: The long talk", False, True), ("P2", "Now: A concert", False, True)]
    assert ask(skill, "station.turn", id="public/p1") == {"on": False} and ask(skill, "station.add", id="public/p4") == {"added": 1}
    assert names(ask(skill, "stations")["items"]) == ["P2", "P4 København"]
    skill.handle_list(say("list"))
    assert skill.said == ["I know these stations: P2 and P4 København."]
    assert ask(skill, "play", id="public/p1") == {"playing": "public/p1"} and skill.played[0]["uri"].endswith("p1.mp3")


CATALOGUE = [{"name": " P1 ", "url_resolved": "https://a.example.org/1", "countrycode": "DK", "codec": "MP3", "bitrate": 128}, {"name": "", "url": "https://x"},
             {"name": "TOP HITS " + "charts " * 12 + "p1", "url": "https://a.example.org/2"}]


def test_one_search_in_providers_and_catalogue(skill):
    asked = []
    skill._fetch = lambda address, **k: asked.append(address) or (json.dumps(CATALOGUE).encode() if "name=p1" in address else b"[]")
    items = ask(skill, "search", search="p1")["items"]
    assert [(i["name"], i["more"], i["can"]) for i in items] == [("P1", "The Public · with programmes · chosen", False), ("P1", "DK, MP3, 128 kbit/s", True)]
    assert ask(skill, "search", search=" p ")["items"] == [] == ask(skill, "search")["items"] and len(asked) == 1        # two letters at least
    assert names(ask(skill, "search", search="københavn")["items"]) == ["P4 København"]
    assert "public p1" in ask(skill, "search", search="Public P1")["items"][0]["more"].lower()                           # the panel shows only rows with it
    assert ask(skill, "station.add", id=items[1]["id"]) == {"added": 1} and ask(skill, "station.add", id=items[1]["id"]) == {"added": 0}
    assert [i["own"] for i in ask(skill, "stations")["items"]] == [True, False, False]
    skill.handle_on(say("what is on p1"))         # the user's own P1 has the programmes of the provider's
    assert skill.said == ["P1: The long talk, until 14:00. At 14:00: News."]
    assert ask(skill, "search", search="zzz") == {"error": "radio.own_none"} == ask(skill, "station.add", id="nothing")
    assert ask(skill, "own.remove", id="own/p1") == {"removed": True} and ask(skill, "own.remove", id="own/p1") == {"removed": False}


def test_the_providers_are_searched_without_the_catalogue(skill):
    def broken(address, **k):
        raise OSError("offline")
    skill._fetch = broken
    assert names(ask(skill, "search", search="p2")["items"]) == ["P2"]
    assert ask(skill, "search", search="zzz") == {"error": "radio.own_failed"}
    skill._local_only, skill._fetch = True, None
    assert names(ask(skill, "search", search="p2")["items"]) == ["P2"] and ask(skill, "search", search="zzz") == {"error": "radio.own_none"}


def test_own_stations_and_an_own_guide(skill):
    files = {"https://e.org/list.m3u": b"#EXTM3U\n#EXTINF:-1,My FM\nhttps://e.org/fm\n#EXTINF:-1 x=\"1\",Other\nhttp://e.org/other\n",
             "https://e.org/one.m3u": b"http://e.org/one.mp3\n", "https://e.org/guide.xml": XML}
    skill._fetch = lambda address: files[address]
    assert ask(skill, "own.add", link="ftp://x", name="x") == {"error": "radio.own_bad"} == ask(skill, "own.add", link="https://e.org/a.mp3")
    assert ask(skill, "own.add", link="https://e.org/no.m3u") == {"error": "radio.own_failed"}
    assert ask(skill, "own.add", link="https://e.org/list.m3u") == {"added": 2}
    assert ask(skill, "own.add", link="https://e.org/one.m3u", name="One") == {"added": 1}
    assert [o["url"] for o in skill._get("own")] == ["https://e.org/fm", "http://e.org/other", "http://e.org/one.mp3"]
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
    assert len(learned) == 1 and "radio x2|radio x 2|p1|p 1" in learned[0] and "{N}" not in learned[0]
    assert "p4" not in learned[0]                  # not the user's: only found by searching


def test_names_are_forgotten_with_the_last_station(skill):
    learned, gone, heard = [], [], []
    skill.intent_service.register_padatious_intent = lambda name, file, lang: learned.append(open(file, encoding="utf-8").read())
    skill.intent_service.remove_intent = gone.append
    skill.add_event = lambda *a, **k: heard.append(a[0])
    for turn in (True, False, False, True):
        skill._set("shown", {} if turn else {"public/p1": False, "public/p2": False})
        skill._teach()
    assert gone == ["on.intent"] and "p2" in learned[-1] and len(heard) <= 1


@pytest.mark.parametrize("name, said", [("BBC Radio 4 (128k)", "BBC Radio 4"), ("Classic FM HD", "Classic FM"), ("Jazz 128 kbps - MP3", "Jazz"),
                                        ("P4 København", "P4 København"), ("Radio 24", "Radio 24"), ("(128k)", "(128k)"), ("HD", "HD")])
def test_a_catalogues_names_as_they_are_said(name, said):
    from ovos_skill_radio import own
    assert own.clean(name) == said


def test_a_station_is_known_by_the_name_one_says(skill):
    skill._found = {"x": {"name": "BBC Radio 4 (128k)", "url": "https://e.org/4", "more": "", "country": "GB"}}
    ask(skill, "station.add", id="x")
    assert skill._get("own")[-1]["name"] == "BBC Radio 4"
    skill._add([{"name": "Classic FM HD", "url": "https://e.org/c"}])             # one added before this
    names = skill._names(skill._lineup())
    assert "bbc radio 4" in names and "classic fm" in names and "classic fm hd" in names


def test_in_a_browser(skill, monkeypatch):
    """Nothing is asked for beforehand there, so opening the page has today's programmes ready for its next look."""
    from ovos_skill_radio import own
    monkeypatch.setattr(own, "BROWSER", True)
    for p in skill._providers.values():
        p.browser = True
    skill.later.clear()
    assert {i["now"] for i in ask(skill, "stations")["items"]} == {""}            # not known is not shown as a dash
    dict(skill.later)["today"]()
    assert ask(skill, "stations")["items"][0]["now"] == "Now: The long talk"
    said = skill._texts()["screen"]["no_browser"]
    assert not any(said in i["about"] for i in ask(skill, "providers")["items"])
    for p in skill._providers.values():
        p.browser = False
    assert all(said in i["about"] for i in ask(skill, "providers")["items"])
    monkeypatch.setattr(own, "BROWSER", False)
    assert not any(said in i["about"] for i in ask(skill, "providers")["items"])
