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
- "Play the latest episode of Genstart", "play Genstart from the 23rd of December" – when a provider has recordings. Is there none from
  that day, it tells which is nearest
- "Which radio stations do you know?"

On a screen you get the whole guide, with the stations' logos. "Which radio stations do you know?" shows all of yours, and what is on them
now. Tap a station to hear it.

## The stations

The stations are [ovos-media-provider-radio](https://github.com/emkay-voice/ovos-media-provider-radio)'s, which comes with this skill and plays
them: "play P1". They come from *providers*, one small package for each broadcaster or source, and from you. The control panel's
page is there too, under *Library → Radio*: your stations, a search, the providers and their terms, and your own guide (XMLTV).

A radio catalogue knows a station's name and address. A provider knows its **programmes** too: what is on now, and when something is on.
That is what this skill tells about. [The list of providers, and why there are
any](https://github.com/emkay-voice/ovos-media-provider-radio#providers-and-why-there-are-any).

## Without the control panel

The skill has no settings of its own. The stations, the providers you have accepted and the address of your own guide are in
`~/.config/mycroft/media_providers/radio.json`:
[how to write it](https://github.com/emkay-voice/ovos-media-provider-radio#without-the-control-panel).

## How it is played

Everything goes through OpenVoiceOS' media player (OCP): "play P1", a tap on the screen, and recordings. So "pause", "stop" and the volume
are the same as for music. The skill never plays anything itself.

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
not what you ask. Only when you ask for the latest episode of something, or the one from a day, that is looked up at the source. A station you hear sees the address too.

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
