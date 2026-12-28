"""Light Conversion CRONUS-3P, a tuneable laser for three-photon imaging, over the web service of its program Light Composer.

Light Composer runs on the computer of the laser and has to be open. It answers there at port 35120 (RestServicesPort in its Main.json), under
http://<address>/<serial number of the laser>/v1/. The commands are those of the maker's Python package lightcon 1.7 (module cronus3p, MIT), which is not
needed here: this file sends the same requests with Python's own library. The laser is never switched on or off from here, only tuned, its output opened
and closed, and with imaging_laser.dispersion its dispersion (GDD, fs²) set.

The maker warns that a script can by mistake run a laser in another room. So the serial number has to be entered; it is part of every request, and no other
laser answers to it. Light Composer has to allow the control from another computer.

A laser can have several outputs, called channels (imaging_laser.channel, 1 is the first). pyRIS touches only this one.

Its pulse picker is not set here. If it lets only every second pulse through, fewer pulses reach the sample than its output RA tells: see docs/three-photon.md.

Not yet run with a laser. CHECK there: the form of the ranges in the answer to Ch1/Ranges (here Min and Max, as in the older version of the service), that
the output is closed when pyRIS says so, and what the laser does with its dispersion when the wavelength changes.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.request

from ...engine.device import Wire
from ...engine.twophoton.devices import ImagingLaser

PORT = 35120
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # the laser is in the lab: never over the proxy of the institute


class LightComposer:
    """The web service, for one laser."""

    ANSWER_S = 3.0

    def __init__(self, address, serial):
        address, serial = str(address or "127.0.0.1").strip(), str(serial).strip()
        if not re.fullmatch(r"[\w.-]+(:\d+)?", address):
            raise ValueError(f"{address!r} is no address of a computer, such as 127.0.0.1 or 192.168.1.20")
        if not re.fullmatch(r"[\w-]+", serial):
            raise ValueError(f"{serial!r} is no serial number of a laser")
        self.address = address if ":" in address else f"{address}:{PORT}"
        self.serial, self.root = serial, f"http://{self.address}/{serial}/v1/"

    def ask(self, method, path, body=None):
        """What it answers, None if that is nothing. A command is sent once: if no answer comes, it may have been done."""
        data = None if method == "GET" else b"" if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.root + path, data=data, method=method, headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with _DIRECT.open(request, timeout=self.ANSWER_S) as answer:
                text = answer.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            why = {403: ". Allow the control from this computer in Light Composer", 404: f". Is {self.serial} the serial number of the laser?"}.get(error.code, "")
            raise RuntimeError(f"Light Composer refused {path} ({error.code}){why}") from None
        except (OSError, http.client.HTTPException) as error:
            raise RuntimeError(f"Light Composer does not answer at {self.address} ({getattr(error, 'reason', error)}). Is it open?") from None
        try:
            return json.loads(re.sub(r":\s*[+-]?INF\b", ":null", text)) if text.strip() else None  # it writes INF, which JSON does not have
        except ValueError:
            raise RuntimeError(f"Light Composer gave an answer to {path} that cannot be read: {text[:80]!r}") from None

    def number(self, path) -> float:
        return as_number(self.ask("GET", path), path)


def as_number(value, what) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RuntimeError(f"the laser gave {value!r} for {what}")
    return float(value)


def yes_or_no(value, what) -> bool:
    if not isinstance(value, bool):
        raise RuntimeError(f"the laser gave {value!r} for {what}")
    return value


def both_ends(value, what) -> tuple[float, float]:
    if isinstance(value, dict):
        value = {str(k).lower(): v for k, v in value.items()}
        value = [value.get("min"), value.get("max")]
    if not isinstance(value, list) or len(value) != 2:
        raise RuntimeError(f"the laser gave {value!r} for {what}")
    lo, hi = (as_number(v, what) for v in value)
    return min(lo, hi), max(lo, hi)


class Cronus3P(ImagingLaser):
    driver, title = "cronus_3p", "Light Conversion CRONUS-3P"
    network = True
    note = "Its program Light Composer has to be open, and to allow the control from this computer."
    wiring = (Wire("imaging_laser.serial", "Serial number of the laser", "serial", hint="As Light Composer shows it"),
              Wire("imaging_laser.address", "Computer with Light Composer", "text", needed=False, hint="Its address in the network. Empty: this computer"),
              Wire("imaging_laser.channel", "Number of its output", "number", needed=False, start=True, hint="1 is the first"))
    SHUTTER_S = 5.0
    service, number, beam = None, 1, "Ch1"
    _ranges_at = None  # (wavelength, ranges)

    def open(self):
        self.need(self.d, "imaging_laser", "serial")
        self.service = LightComposer(self.d.get("address"), self.d["serial"])
        self.number = int(self.d.get("channel") or 1)
        self.beam = f"Ch{self.number}"
        info = self.service.ask("GET", "Main/Info")
        if not isinstance(info, dict):
            raise RuntimeError(f"Light Composer gave {info!r} instead of what it knows of the laser")
        lo, hi = both_ends(self._ranges().get("WavelengthRange"), "the range of its wavelength")
        self.d = {**self.d, "min_nm": max(lo, float(self.d["min_nm"] or lo)), "max_nm": min(hi, float(self.d["max_nm"] or hi))}
        self.status()
        self.label = f"CRONUS-3P {self.d['serial']}, output {self.number}"
        self.connected = True

    def _ranges(self) -> dict:
        got = self.service.ask("GET", f"{self.beam}/Ranges")
        if not isinstance(got, dict):
            raise RuntimeError(f"the laser gave {got!r} for the ranges of output {self.number}")
        return got

    def _write_wavelength(self, nm):
        self.service.ask("PUT", f"{self.beam}/Wavelength", {"Wavelength": float(nm)})

    def _is_open(self) -> bool:
        return yes_or_no(self.service.ask("GET", f"{self.beam}/IsOutputEnabled"), "whether its output is open")

    def _write_shutter(self, is_open):
        self.service.ask("POST", f"{self.beam}/{'EnableOutput' if is_open else 'DisableOutput'}")
        end = time.monotonic() + self.SHUTTER_S
        while self._is_open() != bool(is_open):
            if time.monotonic() > end:
                raise RuntimeError(f"The output of the laser did not {'open' if is_open else 'close'}.")
            time.sleep(0.05)

    # ---- dispersion
    def dispersion(self):
        return self._dispersion(self.service.ask("GET", self.beam)) if self.d["dispersion"] else None

    def _dispersion(self, state) -> dict:
        nm = as_number(state.get("Wavelength"), "its wavelength")
        if self._ranges_at is None or abs(self._ranges_at[0] - nm) > 0.5:  # it depends on the wavelength
            self._ranges_at = nm, both_ends(self._ranges().get("GDDRange"), "the range of its dispersion")
        lo, hi = self._ranges_at[1]
        return {"value": as_number(state.get("GDD"), "its dispersion"), "lo": lo, "hi": hi, "unit": "fs²", "curve": None, "can_follow": False}

    def _write_dispersion(self, value):
        self.service.ask("PUT", f"{self.beam}/GDD", {"GDD": float(value)})

    def status(self):
        state = self.service.ask("GET", self.beam)
        if not isinstance(state, dict):
            raise RuntimeError(f"the laser gave {state!r} for the state of output {self.number}")
        there, ready = (yes_or_no(state.get(k), k) for k in ("IsWavelengthSet", "IsBeamReady"))
        return {**({"dispersion": self._dispersion(state)} if self.d["dispersion"] else {}), "wavelength_nm": as_number(state.get("Wavelength"), "its wavelength"),
                "shutter": self._is_open(), "ready": there and ready, "output_w": None, "text": "Ready" if there and ready else "Not ready" if there else "Tuning"}
