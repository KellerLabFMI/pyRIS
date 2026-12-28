"""A VR headset with a browser that knows WebXR (Meta Quest 3): it opens one page of this computer (engine/person/headset.html), gets the whole plan of the stimuli before the first trial, draws and sounds them by its
own clock, and tells when it has shown each. So a network that stutters delays no picture. No app has to be installed on it.

The connection, the certificate and the way over a USB cable are those of the hologram (engine/twophoton/headset.py). The clocks of both are compared again and again: the quickest question and answer of the last ones
counts, and the clock is off by half of the time that it took at most.

Not yet run on a headset, only in a browser with an imitated one. CHECK there with a light sensor in front of one lens, and with its audio output at an input of the amplifier, how long after its marker a trial
is really there.
"""

from __future__ import annotations

import base64
import gzip
import json
import math
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from ...engine import person
from ...engine.person.device import RunsItself
from ...engine.person.walk import HEAD, Walk
from ...engine.vr.replica import NUMBERS

PAGE = Path(person.__file__).with_name("headset.html")
THERE = ("page", "vr", "hidden")  # only the page is open; it is worn; the menu of the headset is in front of it, or it was taken off
MOST = 65536  # bytes of what the page tells
GONE_S = 3.0


def told_in(data: bytes) -> dict:
    """What the page tells: {"there", "run", "shown": [(trial, when) or (number, when, name of an event)], "walked": [[when, walk.HEAD]], "look": what one eye sees just now, "off_ms", "hz", "late"}.
    ValueError: it is not that."""
    said = json.loads(data)

    def number(value, low=0.0, high=1e12):
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError("no number")
        return value
    if not isinstance(said, dict) or said.get("there") not in THERE or not isinstance(said.get("shown"), list) or len(said["shown"]) > 500:
        raise ValueError("not told")
    shown = []
    for one in said["shown"]:
        if not isinstance(one, list) or len(one) not in (2, 3) or type(one[0]) is not int or (len(one) == 3 and not (isinstance(one[2], str) and one[2].isprintable() and 0 < len(one[2]) <= 200)):
            raise ValueError("no trial")
        shown.append((int(number(one[0], 0, 1e6)), float(number(one[1])), *one[2:]))
    walked = said.get("walked", [])
    if not isinstance(walked, list) or len(walked) > 500 or not all(isinstance(row, list) and len(row) == len(HEAD) for row in walked):
        raise ValueError("no way")
    walked = [[float(number(x, -1e9)) for x in row] for row in walked]
    look = said.get("look")
    if look is not None:
        if not isinstance(look, dict):
            raise ValueError("no picture")
        look = {k: v for k, v in look.items() if k in NUMBERS and k != "spots" or k == "noise"}
        for k, v in look.items():
            many = v if isinstance(v, list) else [int(v) if isinstance(v, bool) else v]
            if len(many) != NUMBERS.get(k, 1):
                raise ValueError("no picture")
            look[k] = tuple(float(number(x, -1e9)) for x in many) if isinstance(v, list) else number(many[0], -1e9)
    if type(said.get("run")) is not int or type(said.get("has")) is not int:
        raise ValueError("no run")
    return {"there": said["there"], "run": said["run"], "has": said["has"], "shown": shown, "walked": walked, "look": look, "off_ms": number(said.get("off_ms", 0)), "hz": number(said.get("hz", 0)), "late": int(number(said.get("late", 0)))}


def page_text() -> str:
    """The page, with the shaders and the patterns of the walls in it."""
    from ...engine.vr import scene
    from ...engine.vr.device import patterns
    from ...engine.vr.glsl import translate
    out = PAGE.read_text(encoding="utf-8")
    for name, file in (("field", PAGE.with_name("field.py")), ("scene", Path(scene.__file__))):
        out = out.replace(f"/*{name}*/", json.dumps(translate(file.read_text(encoding="utf-8"), file.name, browser=True)))
    # width, height, layers (0: a flat one), does it repeat along both, grey values. Without values: filled later
    walls = {name: [p.shape[-1], p.shape[-2], p.shape[0] if p.ndim == 3 else 0, repeats, None if name == "noise" else base64.b64encode(p.tobytes()).decode()] for name, (p, repeats) in patterns().items()
             if name != "calibration"}  # the calibration image is for the screens of the animals, and large
    return out.replace("/*patterns*/", json.dumps(walls))


class Headset(RunsItself):
    driver, title = "headset", "VR headset (browser with WebXR)"
    note = ("The headset and this computer have to be in the same network, or be connected by a USB cable. Address and code are on the page Sensory stimuli. Some hospitals and institutes keep Wi-Fi and cable "
            "apart: then use the USB cable or a router of your own.")
    HOST, FOLDER = "", None  # for the tests

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._server = self._context = None
        self.code, self.wrong = "", 0
        self._lock = threading.Lock()
        self._run, self._start, self._plan = 0, 0.0, None  # number of what is to be shown, 0: nothing
        self._runs = 0
        self._seen, self._state = -math.inf, {"there": "page", "off_ms": 0.0, "hz": 0.0, "late": 0}
        self._known: set = set()
        self._told: list = []
        self._walked: list = []
        self._way_at = -math.inf  # time of the newest of all of them
        self._look = None
        self._cable = ""

    # ------------------------------------------------------------------ the page
    def open(self) -> str:
        from ...engine.twophoton import headset as link
        self._link = link
        self.code = f"{secrets.randbelow(10 ** 6):06d}"
        page = page_text().encode()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(link.certificate(self.FOLDER or link.own_folder()))
        for k in range(link.PORTS):
            try:
                self._server = link._Server((self.HOST, link.PORT + k), self._handler(page, context))
                break
            except OSError as error:
                if k == link.PORTS - 1:
                    raise RuntimeError(f"no port for the page of the headset is free: {error}") from None
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.2}, name="headset", daemon=True).start()
        self.label = f"{self.title}, port {self.port}"
        return self.label

    def address(self) -> dict:
        return {"addresses": [f"https://{a}:{self.port}" for a in self._link.addresses()], "port": self.port, "code": self.code} if self._server is not None else {}

    def do(self, what: str) -> str:
        if what == "code":
            with self._lock:
                self.code, self.wrong, self._seen = f"{secrets.randbelow(10 ** 6):06d}", 0, -math.inf
            return "The headset has to enter the new code."
        if what == "cable":
            self._cable = "Looking for the headset at the cable"

            def look():
                self._cable = self._link.by_cable(self.port) or f"Connected by cable. Open https://localhost:{self.port} in the headset"
            threading.Thread(target=look, name="headset cable", daemon=True).start()
        return ""

    def close(self) -> None:
        self.stop()
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()

    # ------------------------------------------------------------------ the stimuli
    @property
    def there(self) -> str:
        return self._state["there"] if time.monotonic() - self._seen < GONE_S else ""

    def words(self) -> tuple[str, str]:
        s, there = self._state, self.there
        if there == "vr":
            late = f", {s['late']} pictures late" if s["late"] else ""
            return "warning" if s["late"] or s["off_ms"] > 10 else "ok", f"In the headset, {s['hz']:.0f} Hz{late}. Its clock is known to {max(1, math.ceil(s['off_ms'])):.0f} ms"
        if self.wrong >= self._link.WRONG:
            return "error", "Too many wrong codes. Press New code"
        if there:
            return "warning", "The page is open. Press Begin on it, and wear the headset" if there == "page" else "The headset was taken off, or its menu is open"
        return "idle", self._cable or "No headset yet"

    def give(self, plan, starts_at: float) -> None:
        if self.there != "vr":
            raise RuntimeError("nobody is in the headset. Open the address in its browser, enter the code and press Begin.")
        s, w = plan.settings, plan.settings["world"]
        from ...engine.person.plan import dot_of
        from ...engine.person.settings import amplitude
        if isinstance(plan, Walk):
            r = w["reward"]
            what = {**plan.as_json(), **dot_of(s), **s["headset"], "panel": [w["panel_width_m"], w["panel_height_m"]], "ramp_ms": float(s["sound"]["ramp_ms"]), "pulse_ms": 0.0,
                    "tones": [[r["tone_hz"], r["tone_ms"]]] if r["tone_hz"] else [], "levels": [amplitude({**r, "name": "The tone at the target"}, s["sound"])] if r["tone_hz"] else []}
            self._give(what, starts_at)
            return
        levels = [amplitude(c, s["sound"]) if c["tone_hz"] else 0.0 for c in plan.conditions]
        what = {**plan.as_json(), **dot_of(s), "grey": float(s["grey"]), **s["headset"], "levels": levels, "ramp_ms": float(s["sound"]["ramp_ms"]), "pulse_ms": float(s["sound"]["pulse_ms"]) if s["sound"]["pulse"] == "right" else 0.0}
        self._give(what, starts_at)

    def _give(self, what: dict, starts_at: float) -> None:
        with self._lock:
            self._runs += 1
            self._run, self._start, self._plan = self._runs, starts_at, json.dumps(what)
            self._known, self._told, self._walked, self._way_at, self._look = set(), [], [], -math.inf, None

    def stop(self) -> None:
        with self._lock:
            self._run, self._plan = 0, None

    def told(self) -> list[tuple]:
        with self._lock:
            told, self._told = self._told, []
        return sorted(told)

    def walked(self) -> list[list[float]]:
        with self._lock:
            walked, self._walked = self._walked, []
        return walked

    def look(self) -> dict | None:
        return self._look

    def _hear(self, data: bytes) -> dict:
        """What the page tells, and the answer. In a thread of the server."""
        came = time.perf_counter()
        said = told_in(data)
        with self._lock:
            self._seen = time.monotonic()
            self._state = {k: said[k] for k in ("there", "off_ms", "hz", "late")}
            if said["run"] and said["run"] == self._run:
                for k, *more in said["shown"]:
                    if k not in self._known:
                        self._known.add(k)
                        self._told.append((k, *more))
                for row in said["walked"]:
                    if row[0] > self._way_at:  # those that were not confirmed come again
                        self._way_at = row[0]
                        self._walked.append(row)
                self._look = said["look"] or self._look
            out = {"run": self._run, "start": self._start}
            if self._run and said["has"] != self._run:
                out["plan"] = json.loads(self._plan)
        settings = self.cfg["person_stimuli"]
        out["rest"] = {"grey": float(settings["grey"])}
        out["now"] = (came + time.perf_counter()) / 2
        return out

    def _handler(self, page: bytes, context):
        screen, link, packed = self, self._link, gzip.compress(page)

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version, sys_version = "pyRIS", ""
            timeout = link.QUIET_S

            def setup(self):
                self.request.settimeout(self.timeout)
                self.request = context.wrap_socket(self.request, server_side=True)
                self.request.setsockopt(6, 1, 1)  # TCP_NODELAY: the clocks are compared with these answers
                super().setup()

            def finish(self):
                try:
                    super().finish()
                finally:
                    self.request.close()

            def log_message(self, *_):
                pass

            def _answer(self, status, kind, data: bytes, *more):
                head = [f"HTTP/1.1 {status} pyRIS", f"Content-Type: {kind}", f"Content-Length: {len(data)}", "Cache-Control: no-store", "X-Content-Type-Options: nosniff", "X-Frame-Options: DENY",
                        "Referrer-Policy: no-referrer", "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'", *more]
                if self.close_connection:
                    head.append("Connection: close")
                self.wfile.write("\r\n".join(head).encode() + b"\r\n\r\n" + data)

            def do_GET(self):
                if self.path == "/":
                    small = "gzip" in self.headers.get("Accept-Encoding", "")
                    self._answer(200, "text/html; charset=utf-8", *((packed, "Content-Encoding: gzip") if small else (page,)))
                else:
                    self._answer(404, "text/plain", b"")

            def do_POST(self):
                length = self.headers.get("Content-Length", "")
                short = length.isdecimal() and int(length) <= MOST
                data = self.rfile.read(int(length)) if short else b""  # also for a wrong address: Windows throws the answer away if something was not read
                if self.path != "/tell" or not short:
                    self.close_connection = True  # what it still sends is not read
                    self._answer(404, "text/plain", b"")
                    return
                with screen._lock:  # one after the other, so that each is counted before the next one is looked at
                    blocked = screen.wrong >= link.WRONG
                    right = not blocked and secrets.compare_digest(self.headers.get("X-Code", "").encode(), screen.code.encode())
                    screen.wrong += not right and not blocked
                if not right:
                    self._answer(403, "application/json", b'{"error": "blocked"}' if blocked else b'{"error": "code"}')
                else:
                    try:
                        answer = screen._hear(data)
                    except ValueError:
                        self._answer(400, "application/json", b"{}")
                        return
                    self._answer(200, "application/json", json.dumps(answer).encode())
        return Handler
