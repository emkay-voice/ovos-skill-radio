# Copyright 2026 emkay-voice
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The skill's stations, for OCP: "play P1".

OCP loads these MediaProviders (opm.media.provider) and asks them: "radio" for a station, "radio-recordings" for "play the
latest episode of …". The skill knows both, so it is asked in turn: directly when it runs in the same process, else over the
bus. This is the only place that speaks mediavocab: a station is a Work (RADIO), and its address a Release that goes on and
on (StreamMode.CONTINUOUS); a recording is a PODCAST, ON_DEMAND.
"""
import re
import threading
import uuid
import weakref
from typing import ClassVar

from mediavocab import MediaType, Release, StreamMode, Work
from ovos_broadcast_guide import key, norm
from ovos_bus_client.message import Message
from ovos_plugin_manager.templates.media_provider import MediaProvider
from ovos_utils.log import LOG

from . import own
from .speakers import address

NAME, RECORDINGS = "radio", "radio-recordings"
FIND = "ovos.radio.find"
#: seconds: for the skill's answer over the bus. A recording is looked for on the net
ANSWER = 5
#: those that may find the same station as we do. The house's own (peer) also lends music, which has a length
CATALOGUES = ("pyradios", "my-radio", "radio-browser", "tunein", "peer")

_skill = None                    # the skill in this process, as long as it lives
_bus, _lock = None, threading.Lock()
_names = {}                      # {address: the names its station goes by}, of what was found lately


def running(skill):
    """The skill has started here, or stopped (None)."""
    global _skill
    _skill = weakref.ref(skill) if skill is not None else None


def _client():
    """OCP keeps no bus for its providers."""
    global _bus
    with _lock:
        if _bus is None:
            from ovos_bus_client import MessageBusClient
            bus = MessageBusClient()
            bus.run_in_thread()
            if not bus.connected_event.wait(ANSWER):
                bus.close()
                return None
            _bus = bus
        return _bus


def _ask(question):
    """The skill's answer from another process. Two searches at once have the same reply, so each knows its own."""
    bus = _client()
    if bus is None:
        return []
    question.context["asked"] = mine = uuid.uuid4().hex
    done, got = threading.Event(), []

    def answered(reply):
        if (reply.context or {}).get("asked") == mine:
            got.append(reply)
            done.set()
    bus.on(FIND + ".response", answered)
    try:
        bus.emit(question)
        done.wait(ANSWER)
    finally:
        bus.remove(FIND + ".response", answered)
    return got[0].data.get("stations") or [] if got else []


def _find(phrase, lang, session_id, **what):
    question = Message(FIND, {"phrase": phrase, "lang": lang, **what}, {"session": {"session_id": session_id or "default", "lang": lang}})
    skill = _skill() if _skill else None
    return skill.find(question) if skill else [] if own.BROWSER else _ask(question)


def _release(found, name, kind, mode):
    """What the skill found, in mediavocab. `extra`: the name that OCP shows under the title."""
    return Release(work=Work(title=found["name"], media_type=kind, extra={"artist": found["sender"]}), uri=found["uri"],
                   platform=name, stream_mode=mode, match_confidence=found["alike"])


class RadioMediaProvider(MediaProvider):
    """A station by its name. Anything else, "play the radio" too, is for others."""
    name: ClassVar[str] = NAME
    SERVED_MEDIA: ClassVar[set] = {MediaType.RADIO}

    def __init__(self, config=None):
        super().__init__(config)
        one_of_each()

    def _asked(self, signals, playback):
        """What was said, when it can be for us."""
        ours = signals.medium in (None, MediaType.GENERIC, *self.SERVED_MEDIA) and (not playback or "audio" in playback)
        return (signals.title or "") if ours else ""

    def search(self, signals, lang="en-us", *, supported_playback_types=None, blocked_genres=None, region=None, session_id=None):
        phrase = self._asked(signals, supported_playback_types)
        found = _find(phrase, lang, session_id) if phrase else []
        if len(_names) > 200:
            _names.clear()
        _names.update({address(s["uri"]): {norm(n) for n in s["names"]} for s in found})
        return [_release(s, NAME, MediaType.RADIO, StreamMode.CONTINUOUS) for s in found]


class RecordingsMediaProvider(RadioMediaProvider):
    """"The latest episode of Brinkmanns briks", of a radio provider that may play recordings."""
    name: ClassVar[str] = RECORDINGS
    SERVED_MEDIA: ClassVar[set] = {MediaType.PODCAST}

    def search(self, signals, lang="en-us", *, supported_playback_types=None, blocked_genres=None, region=None, session_id=None):
        phrase = self._asked(signals, supported_playback_types)
        found = _find(phrase, lang, session_id, recording=True) if phrase else []
        return [_release(r, RECORDINGS, MediaType.PODCAST, StreamMode.ON_DEMAND) for r in found]


# -- a station that others find too -----------------------------------------------------------------------------------

def once(results):
    """OCP's results without the stations that we have found and a catalogue has found again: the same address, or the
    same name at another address ("DR P1 (AAC)"), or a longer name at the same place ("Danmarks Radio P1")."""
    ours = {address(r["uri"]) for r in results if r["skill_id"] == NAME}
    names = set().union(*(_names.get(a, ()) for a in ours))
    keys, places = {key(n) for n in names}, {a.partition("/")[0] for a in ours}

    def again(r):
        if r["skill_id"] not in CATALOGUES or r["skill_id"] == "peer" and (r.get("length") or 0) > 0:
            return False
        there, title = address(r["uri"]), re.sub(r"\(.*?\)", "", r.get("title") or "")
        return there in ours or key(title) in keys or there.partition("/")[0] in places and norm(title).endswith(tuple(f" {n}" for n in names))
    return [r for r in results if not again(r)]


def one_of_each():
    """OCP takes the same address only once from a skill and a provider, but not from two providers. Until it does, its
    results pass by here."""
    try:
        from ocp_pipeline.opm import OCPPipelineMatcher
        merge = OCPPipelineMatcher._merge_provider_results.__func__
    except (ImportError, AttributeError):
        return
    if getattr(merge, "_one_of_each", False):
        return

    def merge_once(cls, bus_results, provider_results):
        try:
            provider_results = once(provider_results)
        except Exception as e:  # noqa: BLE001 - twice is better than not at all
            LOG.warning(f"radio: {type(e).__name__}: {e}")
        return merge(cls, bus_results, provider_results)
    merge_once._one_of_each = True
    OCPPipelineMatcher._merge_provider_results = classmethod(merge_once)
