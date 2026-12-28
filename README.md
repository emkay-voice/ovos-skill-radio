# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-skill-radio/main/icon.png' card_color='#1B5E20' width='50' height='50' style='vertical-align:bottom'/> Radio

A radio guide you can ask: what is on, when a programme is on and on which station – and then hear it. The stations and
their programmes come from *providers* you install, or from what you add yourself. Made for [Emkay](https://emkay.ai),
works on any OpenVoiceOS.

This is an alpha.

## Examples

- "What is on the radio?", "what is on the radio tonight?"
- "What is on P1?", "what is on P1 tomorrow?", "what is on P1 at 20?"
- "When is Brinkmanns briks on the radio?" – or just "when is Brinkmanns briks?"
- "Play P1", "play KEXP"
- "Play P1 in the living room" – when there is a speaker
- "What radio programme is this?", "what comes next on the radio?"
- "Play the latest episode of Brinkmanns briks" – when a provider has recordings
- "Which radio stations do you know?"

On a screen you get the whole guide, with the stations' logos. "Which radio stations do you know?" shows all of yours, and what is on them
now. Tap a station to hear it.

## Providers, and why there are any

A radio catalogue, like Radio Browser through
[ovos-media-provider-pyradios](https://github.com/OpenVoiceOS/ovos-media-provider-pyradios), knows a station's **name and
address**. That is enough to play it. A provider for this skill knows its **programmes** too: what is on now, and when
something is on.

| | Finds and plays a station | Knows its programmes |
|---|---|---|
| Radio Browser (pyradios) | yes, thousands of them | no |
| [My radio](https://github.com/emkay-voice/ovos-media-provider-my-radio) | "play the radio" plays yours | no |
| a provider for this skill | yes, its own | yes |

They work side by side, and you need none of them to use another.

**Each source has its own terms.** Few broadcasters publish their programmes as open data. Some say nothing about it, some
let you use them under conditions, some keep the rights. That is why every source is a small package of its own, and why
none of them is in the skill. A provider with something to accept is **off until you turn it on**: the control panel shows
its terms first, and you judge yourself whether it is all right for you.

| Provider | Stations | |
|---|---|---|
| [ovos-radio-provider-dr](https://github.com/emkay-voice/ovos-radio-provider-dr) | Danmarks Radio, P1 to P8 | you turn it on yourself |
| [ovos-radio-provider-freeview](https://github.com/emkay-voice/ovos-radio-provider-freeview) | none of its own: programmes for the British and Irish stations you add | you turn it on yourself |
| [ovos-radio-provider-rnz](https://github.com/emkay-voice/ovos-radio-provider-rnz) | RNZ National and RNZ Concert, New Zealand | you turn it on yourself |
| [ovos-radio-provider-ebc](https://github.com/emkay-voice/ovos-radio-provider-ebc) | Rádio MEC and Rádio Nacional, Brazil | you turn it on yourself |
| [ovos-radio-provider-camara](https://github.com/emkay-voice/ovos-radio-provider-camara) | Rádio Câmara, the radio of Brazil's Chamber of Deputies | you turn it on yourself |
| [ovos-radio-provider-fro](https://github.com/emkay-voice/ovos-radio-provider-fro) | Radio FRO, the free radio of Linz, Austria | you turn it on yourself |
| [ovos-radio-provider-kexp](https://github.com/emkay-voice/ovos-radio-provider-kexp) | KEXP, Seattle | you turn it on yourself |

To make one: [docs/providers.md](https://github.com/emkay-voice/ovos-skill-radio/blob/main/docs/providers.md).

## Your own stations and your own guide

In the control panel, under *Library → Radio*, your stations are at the top: those you have added, and the main ones of the providers you
have turned on. "What is on the radio?" is about them, and only their names are learned.

- **Find a station:** one search looks in your providers and at [radio-browser.info](https://www.radio-browser.info). Those marked *with
  programmes* come first. Regional stations, such as DR's P4 and P5, are found here.
- **Suggestions:** a provider that knows programmes but not addresses suggests a few stations when you turn it on. *Add* finds the address at
  radio-browser.info, only among stations from the provider's countries.
- **Add one by its address**, or a list of them (M3U), under *Advanced*.
- **Your own radio guide:** the address of an XMLTV file. The stations in it are matched by name.

A station of your own with the same name as one in a guide, "P1" or "DR P1", gets its programmes. A provider can also lend
programmes to the stations you add from its country: a station found at Radio Browser says where it is from, so P1 is never taken for
another country's P1.

## Without the control panel

The settings are in `~/.config/mycroft/skills/ovos-skill-radio.emkay-voice/settings.json`:

| Setting | Default | What it does |
|---|---|---|
| `own` | `[]` | Your own stations: `{"id": …, "name": …, "url": …}`. `id` is a short name of your own, different for each, `name` is what you say, and `url` is the stream's address. Add `"country": "GB"` when the station is from another country than your device, and `"logo": "https://…"` for a logo of your own choice |
| `xmltv` | `""` | The address of your own radio guide (XMLTV), starting with `https://` |
| `shown` | `{}` | Which of the providers' stations are among yours, where you want something else than the start: `{"dr/p4kbh": true}`, with the provider's name and the station's |
| `off` | `[]` | Providers that are turned off, by name |
| `accepted` | `[]` | Providers with terms that you have read and accept, by name. They are off until they stand here |
| `providers` | `{}` | Each provider's own settings, by its name. None of ours has any |

For example, a station of your own:

```json
{
  "own": [
    {
      "id": "garden-radio",
      "name": "Garden Radio",
      "url": "https://radio.example.org/garden.mp3"
    }
  ]
}
```

OpenVoiceOS makes the file the first time the skill runs: add your line inside its `{ }` and keep the rest. Restart OpenVoiceOS afterwards.

**Providers.** All of ours have something to accept first, so how to turn one on stands in its own README, next to the terms:
[dr](https://github.com/emkay-voice/ovos-radio-provider-dr#without-the-control-panel),
[freeview](https://github.com/emkay-voice/ovos-radio-provider-freeview#without-the-control-panel),
[rnz](https://github.com/emkay-voice/ovos-radio-provider-rnz#without-the-control-panel),
[ebc](https://github.com/emkay-voice/ovos-radio-provider-ebc#without-the-control-panel),
[camara](https://github.com/emkay-voice/ovos-radio-provider-camara#without-the-control-panel),
[fro](https://github.com/emkay-voice/ovos-radio-provider-fro#without-the-control-panel) and
[kexp](https://github.com/emkay-voice/ovos-radio-provider-kexp#without-the-control-panel). One without terms is on when it is
installed: write its name in `off` to turn it off.

## How it is played

Everything goes through OpenVoiceOS' media player (OCP): "play P1", the buttons on the screen, and recordings. So "pause",
"stop" and the volume are the same as for music, and My radio (0.1.2 or newer) remembers the station. The skill never plays anything itself.

Every station of a provider that is on, and every one of your own, can be played by its name, also those that are not among yours in the
control panel. Any other station is the catalogues' to find, when you have one of them. Say the name in full: "play BBC Radio 4", not "play
BBC 4".

The skill is an ordinary skill. The package has two small media providers beside it (`media.py`, entry points
`opm.media.provider`), that OCP asks: `radio` finds a station by its name, and `radio-recordings` "the latest episode of …". They are on
when the skill is installed. A station that pyradios or another catalogue finds too is there once.

To keep the guide but not let the skill find stations for "play …", write this in `~/.config/mycroft/mycroft.conf` and restart OpenVoiceOS
(`radio-recordings` is turned off the same way):

```json
{
  "media_providers": {
    "radio": {
      "enabled": false
    }
  }
}
```

## In another room

"Play P1 in the living room" plays on a speaker there, when the house has some
([ovos-PHAL-plugin-media-output](https://github.com/emkay-voice/ovos-PHAL-plugin-media-output)), here or lent by the house. The speaker
fetches the station's own address itself. "Stop", "pause" and "what radio programme is this?" are about that station, as when it plays here.
If the speaker says yes and is silent all the same, you are told after ten seconds.

"Pause" needs a player that knows rooms: [ovos-media-provider-peer](https://github.com/emkay-voice/ovos-media-provider-peer)'s `house-room`
(0.2.0 or newer), which Emkay has. With another player "stop" works, and "pause" doesn't. The same goes for an Emkay that thinks in the house.

Without a room it plays where you talk from. Do you talk to something with no player of its own, such as the house itself or a voice device of
Home Assistant's, it plays on the speaker in the room that device stands in
([ovos-PHAL-plugin-home](https://github.com/emkay-voice/ovos-PHAL-plugin-home) knows which). Is the room not known, it is the only room with a
speaker, or you are asked which one. A television is only used when you name its room.

## Questions it leaves alone

"When is Christmas?" and "when is the bus?" look just like "when is Brinkmanns briks?". So the skill only takes a sentence
that says "radio" or the name of a station. The others it answers through common query, together with every other skill, and
only when it knows a programme of that name.

## In a browser, and in the house

Emkay in a browser can't read every source: a website must allow other pages to read it. With an Emkay Home, the radio skill in
the house reads them instead, and your Emkays borrow its guide through
[ovos-PHAL-plugin-peers](https://github.com/emkay-voice/ovos-PHAL-plugin-peers). Your own stations are not passed on.

## Privacy

The guide is read a few times a day at most and kept on the device; then the source sees the device's internet address, but
not what you ask. Only when you ask for the latest episode of something, that is looked up at the source. A station you hear sees the address too. A search at radio-browser.info sends the name you typed.

**Logos** are fetched when they are shown, from where they are: the station's own address, the one in the guide with its programmes, or the
one radio-browser.info has. So that site sees the device's internet address. For a station with no logo of its own or in a guide,
radio-browser.info is asked once a month at most, with the station's name. Without a logo you see the first letter.

When Emkay keeps to the device ("local only"), nothing is read, shown from the net or played.

## Languages

ca-ES, da-DK, de-DE, en-US, es-ES, eu-ES, fr-FR, gl-ES, it-IT, nb-NO, nl-NL, pt-BR, pt-PT, sv-SE. Everything except English and Danish
is machine translated and not checked by native speakers – corrections are very welcome.

## Category

**Media**

## Tags

#radio #radioguide #music #news #emkay

## Questions and ideas

Ask, share an idea or show what you made in [Store & Skills](https://github.com/orgs/emkay-voice/discussions/categories/store-skills) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-skill-radio/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen. That is the skill; the
programmes and what is sent belong to the stations.
