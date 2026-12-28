"""The programmes the providers have told of, kept on the device so they are asked as seldom as possible."""
import datetime
import json
from pathlib import Path

from ovos_broadcast_guide import midnight

#: asked again when older than this (seconds): what is on today can change, next week matters less
TODAY, LATER = 6 * 3600, 20 * 3600
#: after no answer, the source is left alone this long (seconds)
AGAIN = 600
#: a station's day may begin at 5 or 6 in the morning; what is on before that stands in the day before (hours)
NIGHT = 7


class Kept:
    """{provider: {day: {"made": when, "rows": {station: [[start, end, title, about], …]}, "logos": {station: address}}}}, in a file."""

    def __init__(self, file, now):
        self.file, self.now, self.failed, self.error = Path(file), now, {}, ""
        try:
            self.kept = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.kept = {}

    def _days(self, provider, start, end, zone):
        """The days to have, each the first of the provider's own number of them."""
        first = datetime.datetime.fromtimestamp(start, zone)
        day = first.date() - datetime.timedelta(days=first.hour < NIGHT)
        last = datetime.datetime.fromtimestamp(end, zone).date()
        if provider.days > 1:
            return [datetime.datetime.fromtimestamp(self.now(), zone).date()]
        return [day + datetime.timedelta(days=i) for i in range((last - day).days + 1)]

    def rows(self, name, provider, wanted, start, end, zone, ask=True):
        """{station: rows}, and None when the provider has nothing to tell and didn't answer. `ask` False: only what is
        here already."""
        have, now, answered = self.kept.setdefault(name, {}), self.now(), False
        today = datetime.datetime.fromtimestamp(now, zone).date()
        for day in self._days(provider, start, end, zone) if ask else ():
            kept = have.get(str(day))
            if kept and now - kept["made"] < (TODAY if day <= today and not provider.steady else LATER) and set(wanted) <= set(kept["asked"]):
                answered = True
                continue
            if now - self.failed.get((name, day), 0) < AGAIN:
                continue
            try:
                told = provider.programmes(midnight(day, zone), midnight(day + datetime.timedelta(days=provider.days), zone), list(wanted))
            except Exception as e:  # noqa: BLE001 - offline, or no answer: what is here is still true
                self.failed[(name, day)] = now
                self.error = f"no programmes from {name} for {day}: {type(e).__name__}: {e}"[:300]
                continue
            answered = True
            have[str(day)] = {"made": now, "asked": sorted(wanted), "rows": {
                s: [[int(p.start), int(p.end) if p.end else None, p.title, p.about[:300]] for p in programmes] for s, programmes in told.items()},
                "logos": dict(provider.logos)}
        for day in [d for d in have if d < str(today - datetime.timedelta(days=1 + provider.days))]:
            have.pop(day)
        if ask and answered:
            self._save()
        out = {}
        for day in sorted(have):
            for station, rows in have[day]["rows"].items():
                if rows:                         # a later answer is right about its own days
                    out[station] = [r for r in out.get(station, []) if r[0] < rows[0][0]] + rows
        if not out and not answered:
            return None
        return out

    def logo(self, name, station):
        """The address of the logo in the newest list of a provider's, or ""."""
        days = self.kept.get(name) or {}
        return next((logo for d in sorted(days, reverse=True) if (logo := (days[d].get("logos") or {}).get(station))), "")

    def keep(self, names):
        """Forget all the others."""
        gone = [n for n in self.kept if n not in names]
        for name in gone:
            self.kept.pop(name)
        if gone:
            self._save()

    def _save(self):
        try:
            self.file.write_text(json.dumps(self.kept, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
