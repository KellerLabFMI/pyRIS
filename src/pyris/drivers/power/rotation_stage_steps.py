"""Wave plate on an AllMotion rotation stage in front of a polariser, turned in steps (engine/twophoton/plate.py): only its COM port has to be known.

Commands as in rotation_stage.py, and those of the lab's LabVIEW program (Iris, D_allMotionRotStage.vi): /1P<counts>R turns forwards and /1D<counts>R back,
/1z<counts>R calls the present place so. P0 and D0 would turn without an end and are never sent.

Not yet run on a rig. CHECK there: that the counter (/1?8) goes on by as many counts as it was told to turn (pyRIS refuses marks if not), that it counts on
after pyRIS was closed, and that it is at 0 after its power was off."""

from ...engine.device import Wire
from ...engine.twophoton.plate import StepPlate
from .rotation_stage import RotationStage


class RotationStageSteps(StepPlate, RotationStage):
    driver, title = "rotation_stage_steps", "Wave plate on a rotation stage, turned in steps"
    wiring = (Wire("power.com_port", "COM port of the rotation stage", "com"),)

    def open(self):
        self.need(self.d, "power", "com_port")
        self._open_port()
        try:
            self.begin()
            self.label = f"rotation stage in steps ({self.d['com_port']}), at {self.wanted}"
        except Exception:
            self.port.close()
            self.port = None
            raise
        self.connected = True

    def still(self):
        return self.ready

    def _step(self, n):
        self._ask(f"{'P' if n > 0 else 'D'}{abs(n)}R")

    def _number(self, n):
        self._ask(f"z{n}R")
