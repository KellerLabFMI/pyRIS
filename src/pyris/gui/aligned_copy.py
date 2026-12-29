"""In the data viewer: a copy of a widefield recording with all cameras the same way round (engine/aligned.py). Its button is beside "Align channels"."""

from __future__ import annotations

from ..engine.aligned import OF, Aligned
from .copy_line import CopyLine


class AlignedCopy(CopyLine):
    MAKE = "Save aligned copy"
    TIP = ("Writes a second recording beside this one, with all channels as they are seen here: flipped, and laid on the first one if they are aligned. "
           "The recorded files are not changed")
    LINE = False
    _rec, _fits = None, False
    NOTHING = "All channels are seen as they were recorded, so a copy would be the same"

    def _look_at(self, rec) -> None:
        self._rec = rec
        self._fits = self.page.has_other_cameras() and OF not in rec.movies[0].info

    def offered(self) -> bool:
        return self._fits

    def _make(self):
        page = self.page
        return Aligned(self._rec, page.flips_shown(), page.player.records(), self._waits)

    def lies_changed(self) -> None:
        """The channels were flipped or aligned: another copy can be made."""
        if self.job is not None and not self.job.running():
            self.job = None
            self.status.clear()
        self._show_button()

    def _show_button(self) -> None:
        super()._show_button()
        if self.job is None:
            same = not self.offered() or not any(any(f) for f in self.page.flips_shown()) and not self._rec.alignment
            self.button.setEnabled(not same)
            self.button.setToolTip(self.NOTHING if same else self.TIP)
        else:
            self.button.setEnabled(True)
