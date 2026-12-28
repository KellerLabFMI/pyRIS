"""The CRONUS-3P of Light Conversion and its attenuator, against an imitation of the web service of Light Composer. No real laser was tried."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from test_common_hardware import cfg_of

from pyris import drivers
from pyris.drivers.imaging_laser import cronus_3p

SN = "C3PV2-Virtual"


class Composer:
    def __init__(self):
        self.asked, self.refuse, self.stuck = [], None, False
        self.laser = {"Wavelength": 1300.0, "GDD": -1000.0, "IsBeamReady": True, "IsWavelengthSet": True, "IsBeamEmitted": False}
        self.open, self.target, self.actual, self.raw = False, 40.0, 40.0, None
        me = self

        class Handler(BaseHTTPRequestHandler):
            def _do(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                code, answer = me.answer(self.command, self.path, json.loads(body) if body else None)
                text = b"" if answer is None else answer.encode() if isinstance(answer, str) else json.dumps(answer).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)

            do_GET = do_PUT = do_POST = _do

            def log_message(self, *_):
                pass
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def address(self):
        return f"127.0.0.1:{self.server.server_port}"

    def answer(self, method, path, body):
        if self.refuse:
            return self.refuse, None
        if not path.startswith(f"/{SN}/v1/"):
            return 404, None
        path = path.removeprefix(f"/{SN}/v1/")
        self.asked.append((method, path, body))
        match method, path:
            case "GET", "Main/Info":
                return 200, {"ApplicationVersion": "3.1"}
            case "GET", "Ch1":
                return 200, self.raw or self.laser
            case "GET", "Ch1/Ranges":
                far = self.laser["Wavelength"] > 1500
                return 200, {"WavelengthRange": {"Min": 1250.0, "Max": 1750.0}, "GDDRange": {"Min": -12000.0 if far else -4500.0, "Max": 3500.0 if far else 500.0}}
            case "GET", "Ch1/IsOutputEnabled":
                return 200, self.open
            case "POST", "Ch1/EnableOutput":
                self.open = not self.stuck
            case "POST", "Ch1/DisableOutput":
                self.open = self.stuck and self.open
            case "PUT", "Ch1/Wavelength":
                self.laser.update(Wavelength=body["Wavelength"], IsWavelengthSet=False)
            case "PUT", "Ch1/GDD":
                self.laser["GDD"] = body["GDD"]
            case "GET", "Ch1/ActualAttenuatorPercentage":
                return 200, self.actual
            case "PUT", "Ch1/TargetAttenuatorPercentage":
                self.target = body["AttenuatorPercentage"]
            case _:
                return 404, None
        return 200, None


@pytest.fixture
def composer():
    c = Composer()
    yield c
    c.server.shutdown()
    c.server.server_close()


def cfg(composer, **more):
    return cfg_of("imaging_laser", "cronus-3p", serial=SN, address=composer.address, **more)


def laser_of(composer, **more):
    return drivers.connect(cfg(composer, **more), "imaging_laser")[0]


def test_it_is_tuned_and_its_output_opened_and_closed(composer):
    laser = laser_of(composer)
    assert laser.status() == {"wavelength_nm": 1300, "shutter": False, "ready": True, "output_w": None, "text": "Ready"}
    assert (laser.d["min_nm"], laser.d["max_nm"]) == (1250, 1750)  # the laser's own limit is narrower
    assert not any(method != "GET" for method, *_ in composer.asked)  # connecting changes nothing
    laser.set_wavelength(1700)
    assert ("PUT", "Ch1/Wavelength", {"Wavelength": 1700.0}) in composer.asked and laser.status()["text"] == "Tuning" and not laser.status()["ready"]
    with pytest.raises(ValueError, match="1250 to 1750"):
        laser.set_wavelength(1800)
    laser.set_shutter(True)
    assert composer.open and laser.status()["shutter"]
    laser.close()
    assert not composer.open


def test_an_output_that_does_not_close_is_said(composer, monkeypatch):
    monkeypatch.setattr(cronus_3p.Cronus3P, "SHUTTER_S", 0.1)
    laser = laser_of(composer)
    laser.set_shutter(True)
    composer.stuck = True
    with pytest.raises(RuntimeError, match="did not close"):
        laser.set_shutter(False)


def test_dispersion_with_the_limits_at_the_wavelength(composer):
    assert "dispersion" not in laser_of(composer).status()  # only if it is wanted
    laser = laser_of(composer, dispersion=True)
    assert laser.status()["dispersion"] == {"value": -1000, "lo": -4500, "hi": 500, "unit": "fs²", "curve": None, "can_follow": False}
    laser.set_dispersion(-2000)
    assert composer.laser["GDD"] == -2000
    with pytest.raises(ValueError, match="-4500 to 500"):
        laser.set_dispersion(1000)
    laser.set_wavelength(1700)
    laser.set_dispersion(3000)
    assert composer.laser["GDD"] == 3000


def test_unknown_answers_are_refused_not_guessed(composer):
    laser = laser_of(composer)
    composer.raw = {**composer.laser, "IsBeamReady": "yes"}
    with pytest.raises(RuntimeError, match="'yes' for IsBeamReady"):
        laser.status()
    composer.raw = '{"Wavelength": 1300.0, "IsBeamReady": true, "IsWavelengthSet": true, "Power": -INF}'  # as it writes it
    assert laser.status()["ready"]
    composer.raw = "no JSON"
    with pytest.raises(RuntimeError, match="cannot be read"):
        laser.status()


def test_what_is_wrong_is_said_in_words(composer):
    with pytest.raises(RuntimeError, match="imaging_laser.serial"):
        drivers.connect(cfg_of("imaging_laser", "cronus-3p", address=composer.address), "imaging_laser")
    composer.refuse = 403
    with pytest.raises(RuntimeError, match="Allow the control from this computer"):
        laser_of(composer)
    composer.refuse = None
    with pytest.raises(RuntimeError, match="Is OTHER the serial number"):
        drivers.connect(cfg_of("imaging_laser", "cronus-3p", serial="OTHER", address=composer.address), "imaging_laser")
    with pytest.raises(RuntimeError, match="Is it open"):
        drivers.connect(cfg_of("imaging_laser", "cronus-3p", serial=SN, address="127.0.0.1:9"), "imaging_laser")
    for bad in ("http://x", "a/b", "x y"):
        with pytest.raises((RuntimeError, ValueError), match="no address"):
            drivers.connect(cfg_of("imaging_laser", "cronus-3p", serial=SN, address=bad), "imaging_laser")


def test_its_attenuator_as_laser_power(composer):
    c = cfg(composer)
    c["hardware"]["power"] = "cronus-3p-attenuator"
    power = drivers.connect(c, "power")[0]
    assert composer.target == 0 and not power.arrived()  # it goes to no light first
    composer.actual = 0.05
    assert power.arrived()
    with pytest.raises(ValueError, match="never run a real Attenuator in the CRONUS-3P, so at most 5 %"):
        power.set_percent(12.5)
    power.set_percent(4.5)
    assert composer.target == 4.5 and not power.status()["arrived"]
    composer.actual = 4.4
    assert power.status() == {"percent": 4.5, "arrived": True, "second": 0.0}
    power.close()
    assert composer.target == 0


@pytest.mark.parametrize("device", ["cronus-3p", "opera-f", "spirit-nopa", "orpheus-f", "white-dwarf"])
def test_lasers_for_three_photons_say_so(device):
    from pyris.engine.twophoton.settings import photons
    settings = drivers.devices("imaging_laser")[device].settings["imaging_laser"]
    assert settings["photons"] == 3 and photons({"imaging_laser": settings}) == 3
