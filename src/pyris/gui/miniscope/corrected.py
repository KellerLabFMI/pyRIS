"""The line of a miniscope recording in the data viewer: a copy of it without movement and background (engine/miniscope/corrected.py)."""

from __future__ import annotations

from ..copy_line import CopyLine


class CorrectedCopy(CopyLine):
    MAKE = "Corrected copy"
    TIP = ("Writes a second movie, as large as this one, without movement of the brain and uneven light from out of focus. "
           "The recorded file is not changed")
    _movie = None

    def _look_at(self, rec) -> None:
        self._movie = None
        if any("Focus" in m.info and "LED_percent" in m.info for m in rec.movies):
            from ...engine.miniscope.corrected import fits, path_of
            self._movie = next((m for m in rec.movies if fits(m) and not path_of(m).exists()), None)
        self._records = rec.records

    def offered(self) -> bool:
        return self._movie is not None

    def _make(self):
        from ...engine.miniscope.corrected import Copy
        return Copy(self._movie, self._records, self._waits)

    def _written(self, job, name: str) -> tuple[str, str]:
        bad = f" In {job.unclear} of {job.total} images the place was not clear: they lie as the one before." if job.unclear else ""
        return "warning" if job.unclear > job.total / 10 else "ok", f"{name} is written.{bad}"
