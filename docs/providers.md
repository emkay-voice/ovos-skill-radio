# Making a provider

A provider is a Python package with an entry point in `ovos.radio.provider`. Call it `ovos-radio-provider-<name>`: one for a
broadcaster, or for a country's.

```toml
[project.entry-points."ovos.radio.provider"]
village = "ovos_radio_provider_village:VillageProvider"
```

```python
from ovos_skill_radio.provider import Programme, RadioProvider, Station, fetch


class VillageProvider(RadioProvider):
    name = "village"             # the same as the entry point
    title = "Our village"        # shown in the control panel
    why = "Our own station; the programmes are free to use."
    days = 7                     # one file holds the week

    def stations(self, lang, country):
        return [Station(id="fm", name="Village FM", sender="The village radio", url="https://radio.example.org/fm.mp3",
                        says=["the village radio"], site="https://radio.example.org")]

    def programmes(self, start, end, stations):
        rows = read(fetch("https://radio.example.org/week.json"))      # your own reading of it
        return {"fm": [Programme(start=r.start, end=r.end, title=r.title, about=r.about) for r in rows]}
```

- **Read the source's terms first**, and write in the README what they say and where they stand. When they keep rights, set
  conditions, or say nothing clear, put that in `terms`: `{"en-US": "…", "da-DK": "…"}`. The provider is then off until the user has
  read it and turned it on. When a source says no, don't make it.
- **Only what is public.** No keys taken from somebody's app, no login, no way around a block.
- **Times, titles and a line about it** are enough. Don't copy pictures and long texts, and don't put the programmes on the net again
  unless the source allows it.
- **`programmes()` is asked for `days` at a time** and the answer is kept: today's for six hours, later days' for twenty. You need no
  cache of your own. When there is no answer, raise the error; the source is then left alone for ten minutes.
- **`stations()` must not ask the net**; it is called often. A source that is only for one country gives `[]` in others.
- **`main=False`** is for regional stations, and for all but the first few when there are many: they are only found by searching in the
  control panel, and their names aren't learned, until the user adds them.
- **`lends`** is for a guide that knows a country's programmes and not the stations' addresses: `lends = ("GB", "IE")`. The user adds the
  stations, `lend(start, end, {station: name})` gives their programmes, and `stations()` gives `[]`. Leave out a station you aren't sure
  of. `known(country)` tells the names of the stations it has, the best known first and without asking the net: the control panel suggests
  up to six, finds the others when somebody searches, and looks the address up in the catalogue, only in the countries of `lends`.
  `recognise({station: name})` says which of them a catalogue's names are; without it they must be the same name.
  [ovos-radio-provider-freeview](https://github.com/emkay-voice/ovos-radio-provider-freeview) does it.
- **Logos.** A station can give its own: `logo="https://…/logo.png"`, best one that is seen on a dark ground. When the list with the
  programmes has them, set `self.logos = {station: address}` in `programmes()` or `lend()`; for XMLTV, `read_logos(blob)` in
  `ovos_skill_radio.provider` finds them by `key(name)`. Without either the skill looks for one at radio-browser.info, by the station's name,
  and else shows the first letter. Only https, and only when the source lets others show it.
- **`steady = True`** when the source changes once or twice a day: then it is asked once a day.
- **`latest()`** is for sources whose recordings may be played by others, for instance a podcast feed.
- **"Play …" is not your business.** The skill's own media providers ([media.py](https://github.com/emkay-voice/ovos-skill-radio/blob/main/media.py))
  give your stations and recordings to OpenVoiceOS' media player, found by `name` and `says`. A provider needs to know nothing of OCP or mediavocab.
- **In a browser** a source must allow other pages to read it (CORS), and a stream must be https. When the programmes
  can't be read there, set `browser = False`: they are then not tried, and the skill in the house lends them.

Times are seconds since 1970 (UTC). The whole contract is in
[provider.py](https://github.com/emkay-voice/ovos-skill-radio/blob/main/provider.py), and
[ovos-radio-provider-dr](https://github.com/emkay-voice/ovos-radio-provider-dr) is one to look at.
