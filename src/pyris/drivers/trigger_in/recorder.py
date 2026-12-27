"""The start signal as the auxiliary recorder on the same computer has it on its trigger channel (Shutter): no wire of its own is needed.

The recorder reads its board in blocks (analog_in.block_ms), so a change is known a little later, but with the time of its edge on the board.
See engine/auxrec/start_signal.py. Not yet run beside a recorder with a real board.
"""

from __future__ import annotations

from ...engine.auxrec.start_signal import Hearer, name_for
from ...engine.behaviour.device import TriggerIn
from ...engine.device import Need
from ..needs import program


class RecorderTriggerIn(TriggerIn):
    driver, title = "recorder", "Auxiliary recorder on this computer"
    timed = True
    needs = (Need("The auxiliary recorder on this computer: tick it on the first page, or choose a start signal at an NI board.", program("auxrec")),)
    _hears = None

    def open(self) -> str:
        """The recorder may be started later."""
        self._hears = Hearer(name_for(self.cfg, False))
        return self.label

    def start(self) -> None:
        self._hears.start()

    def look(self) -> tuple[list, float, str, bool]:
        return self._hears.look()

    def close(self) -> None:
        self._hears = None
