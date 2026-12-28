"""A USB mouse at the ball, read through NI-VISA (pyvisa) as VR_controller.vi does. It needs the driver for the mouse that
was made with NI's Driver Wizard: see "Installing mouse sensor driver" in the lab wiki.

Run with a Logitech G502 HERO. NI-VISA wakes only as often as the timer of Windows: engine/vrcontrol/process.py sets it to 1 ms.
"""

from __future__ import annotations

import ctypes

from ...engine.device import Wire
from ...engine.vrcontrol.device import Ball


class VisaMouse(Ball):
    driver, title = "visa_mouse", "USB mouse (NI-VISA)"
    wiring = (Wire("ball.resource", "VISA name of the sensor", "visa", hint="As in NI MAX"),)
    manager = sensor = None

    def open(self) -> str:
        import pyvisa
        from pyvisa import constants
        self._visa, self._c = pyvisa, constants
        name = str(self.cfg["ball"]["resource"]).strip()
        self.manager = pyvisa.ResourceManager()
        if not name:
            found = self.manager.list_resources("USB?*RAW")
            raise RuntimeError("no sensor is chosen (ball.resource). " +
                               (f"Connected are: {', '.join(found)}" if found else "None is connected."))
        self.sensor = self.manager.open_resource(name)
        self.sensor.enable_event(constants.EventType.usb_interrupt, constants.EventMechanism.queue)
        self.label = name
        return name

    def start(self) -> None:
        self.sensor.discard_events(self._c.EventType.usb_interrupt, self._c.EventMechanism.queue)

    def read(self, timeout_s: float) -> list[tuple[int, int]]:
        out, wait = [], max(1, round(1000 * timeout_s))
        while (report := self._report(wait)) is not None:
            out.append(self._counts(report))
            wait = 0  # then only what is there already
            if len(out) >= 50:
                break
        return out

    def _report(self, wait_ms: int):
        answer = self.sensor.wait_on_event(self._c.EventType.usb_interrupt, wait_ms, capture_timeout=True)
        if answer.timed_out:
            return None
        # answer.event.data would be simpler, but fails in pyvisa (it takes the size for a pair of values)
        size = int(answer.event.size)
        report = (ctypes.c_ubyte * size)()
        self.sensor.visalib.lib.viGetAttribute(answer.event.context, self._c.VI_ATTR_USB_RECV_INTR_DATA,
                                               ctypes.byref(report))
        return bytes(report)

    def close(self) -> None:
        sensor, self.sensor = self.sensor, None
        manager, self.manager = self.manager, None
        for thing in (sensor, manager):
            if thing is not None:
                thing.close()
