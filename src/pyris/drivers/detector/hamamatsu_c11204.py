"""Silicon detectors (SiPM, MPPC) in place of PMTs, each with a Hamamatsu C11204-01 as its supply on a COM port: the C12332 board with an
S13360 of the UCLA 2P Miniscope, for example.

Protocol of the C11204-01's command reference: 38400 baud, 8 bits, even parity. STX, three letters, hexadecimal data, ETX, checksum (low byte of the sum from
STX to ETX, two hexadecimal digits), CR. The answer repeats the letters in lower case; hxx and a number is an error.

The gain of such a detector is its voltage above breakdown, a few volts. So 0 % is detectors.lowest_v and 100 % is highest_v, both from the sheet that came
with this very detector, at 25 °C. Breakdown moves with the temperature. The supply can correct that itself, but only for a voltage that is stored in it,
and nothing says whether and how often it can store. So pyRIS sends the voltage for the present temperature (HBV, not stored), with the factors that are in the supply.

The supply switches its output on as soon as it has power. pyRIS switches it off when it connects; before that, room light reaches a detector with voltage.

Not tried on hardware. CHECK on the first one, in the dark:
- whether the C12332 board shows a COM port on this computer, and which detector has which
- the voltage at the detector at 0 and 100 %, and at another temperature
- which factors count above the reference temperature: read here as those that the reference calls the high side
"""

from __future__ import annotations

import time

from ...engine.device import Wire
from ...engine.twophoton.devices import Detector, do_all

VOLT, KELVIN_V = 1.812e-3, 1.907e-5  # for each count: of the output, and of the voltage of the temperature sensor
SQUARE, STRAIGHT = 1.507e-3, 5.225e-2  # for each count of the temperature factors
SUPPLY_V = (40.0, 90.0)  # what a C11204-01 can give
SENSIBLE_C = (-10.0, 60.0)
MOST_CORRECTION_V = 5.0  # for the temperature: about 2 V are usual (54 mV for each °C). More means that the factors in the supply are wrong
STEP_V = 0.01  # a smaller correction is not sent


def frame(command: str, data: str = "") -> bytes:
    body = b"\x02" + (command + data).encode("ascii") + b"\x03"
    return body + b"%02X\r" % (sum(body) & 0xFF)


def celsius(count: int) -> float:
    return (count * KELVIN_V - 1.035) / -5.5e-3


def signed(text: str) -> int:
    n = int(text, 16)
    return n - 0x10000 if n & 0x8000 else n


class Supply:
    def __init__(self, port: str):
        import serial
        self.name = port
        self.port = serial.Serial(port, 38400, bytesize=8, parity="E", stopbits=1, timeout=0.5, write_timeout=0.5)

    def ask(self, command: str, data: str = "") -> str:
        """The data of the answer."""
        self.port.reset_input_buffer()
        self.port.write(frame(command, data))
        answer = self.port.read_until(b"\r")
        text = answer[1:4].decode("ascii", "replace")
        if len(answer) < 8 or answer[-1:] != b"\r" or answer[:1] != b"\x02" or answer[-4:-3] != b"\x03" or b"%02X" % (sum(answer[:-3]) & 0xFF) != answer[-3:-1].upper():
            raise RuntimeError(f"the detector supply on {self.name} gave no proper answer to {command}: {answer!r}")
        data = answer[4:-4].decode("ascii", "replace")
        if text != command.lower():
            raise RuntimeError(f"the detector supply on {self.name} refused {command}: {text} {data}")
        return data

    def close(self) -> None:
        self.port.close()


class HamamatsuC11204(Detector):
    driver, title = "hamamatsu_c11204", "Silicon detectors on Hamamatsu C11204 supplies"
    wiring = (
        Wire("detectors.*.com_port", "COM port of its supply", "com"),
        Wire("detectors.*.lowest_v", "Voltage at a gain of 0 % (V)", "number", hint="Breakdown voltage at 25 °C, from the sheet of this very detector"),
        Wire("detectors.*.highest_v", "Voltage at a gain of 100 % (V)", "number", hint="The most that this detector shall get at 25 °C. Refused above"),
    )

    def open(self):
        for k, d in enumerate(self.d):
            self.need(d, f"detectors.{k}", "com_port", "lowest_v", "highest_v")
            if not SUPPLY_V[0] <= float(d["lowest_v"]) < float(d["highest_v"]) <= SUPPLY_V[1]:
                raise RuntimeError(f"{d['name']}: the voltages have to rise from 0 to 100 % and lie within {SUPPLY_V[0]:g} to {SUPPLY_V[1]:g} V "
                                   f"(detectors.{k}.lowest_v, highest_v)")
        self.supplies, self.factors, self.sent = [], [], []
        try:
            for d in self.d:
                s = Supply(str(d["com_port"]))
                self.supplies.append(s)
                s.ask("HOF")
                data = s.ask("HRT")
                if len(data) != 24:
                    raise RuntimeError(f"the detector supply on {s.name} did not say its temperature factors: {data!r}")
                self.factors.append([signed(data[:4]), signed(data[4:8]), int(data[8:12], 16), int(data[12:16], 16), celsius(int(data[20:24], 16))])
                self.sent.append(None)
            self.connected = True
            self.all_off()
        except Exception:
            self.connected = False
            self._let_go()
            raise
        self.label = f"Hamamatsu C11204 on {', '.join(s.name for s in self.supplies)}"

    def _let_go(self):
        do_all(*(s.close for s in self.supplies))
        self.supplies = []

    def _state(self, k):
        """(is its output on, did it switch itself off, °C)"""
        data = self.supplies[k].ask("HPO")
        if len(data) != 20:
            raise RuntimeError(f"the detector supply on {self.supplies[k].name} did not say its state: {data!r}")
        t = celsius(int(data[16:20], 16))
        if not SENSIBLE_C[0] <= t <= SENSIBLE_C[1]:
            raise RuntimeError(f"{self.d[k]['name']}: its supply says {t:.0f} °C, which cannot be. Is the temperature sensor connected?")
        flags = int(data[:4], 16)
        return bool(flags & 1), bool(flags & 2), t

    def volts(self, k: int, percent: float, celsius_now: float) -> float:
        """The formula of the supply, with its own factors (above and below the reference temperature)."""
        low, high = float(self.d[k]["lowest_v"]), float(self.d[k]["highest_v"])
        square_hot, square_cold, hot, cold, middle = self.factors[k]
        off = celsius_now - middle
        square, straight = (square_hot, hot) if off > 0 else (square_cold, cold)
        more = (square * SQUARE * off ** 2 + straight * STRAIGHT * off) / 1000
        if not abs(more) <= MOST_CORRECTION_V:
            raise RuntimeError(f"{self.d[k]['name']}: its supply asks for {more:+.1f} V because of the temperature ({celsius_now:.0f} °C); up to "
                               f"{MOST_CORRECTION_V:g} V are allowed. The temperature factors in the supply look wrong.")
        return low + (high - low) * percent / 100 + more

    def _send(self, k, percent, t):
        v = self.volts(k, percent, t)
        if not SUPPLY_V[0] <= v <= SUPPLY_V[1]:
            raise RuntimeError(f"{self.d[k]['name']}: at {t:.0f} °C it would need {v:.1f} V, which its supply cannot give")
        if self.sent[k] is None or abs(v - self.sent[k]) >= STEP_V:
            self.supplies[k].ask("HBV", f"{round(v / VOLT):04X}")
            self.sent[k] = v

    def _write_gain(self, k, percent):
        self._send(k, percent, self._state(k)[2])

    def _write_on(self, k, on):
        _, tripped, t = self._state(k) if on else (False, False, 0.0)
        if tripped:
            raise RuntimeError(f"{self.d[k]['name']} was switched off by its supply: too much current. Look for light that reaches it, then switch "
                               "the supply off and on and connect it again.")
        if on:
            self._send(k, self.gain[k], t)  # never with the voltage that is stored in the supply
        self.supplies[k].ask("HON" if on else "HOF")

    def status(self):
        """Asked all the time: the voltage follows the temperature, and a supply that switched itself off is shown as off."""
        for k in range(len(self.supplies)):
            is_on, tripped, t = self._state(k)
            self.on[k] = is_on and not tripped
            self._send(k, self.gain[k], t)
        return super().status()

    def close(self):
        try:
            super().close()
        finally:
            self._let_go()
