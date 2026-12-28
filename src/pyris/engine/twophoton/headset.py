"""The hologram in a VR headset (Meta Quest 3): this computer offers one page, the browser of the headset opens it, loads the stack once and draws it itself
(WebXR, headset.html). So no app has to be installed on the headset, nothing goes to a server elsewhere, and this computer needs no graphics card.

The points are sent as they are, and the headset puts contrast and colours on them. So these change at once, here and there: what somebody sets in the headset comes
back as a wish (take_wishes), the window does it, and both show the same again.

There can be marks in it as well, which are answered, moved and added there (Marks; used by quests/vr.py). Of wishes only the newest counts, but nothing that was done to a
mark may be lost or done twice: so each such edit has a number, comes in order, and is sent again until it was taken.

A browser gives a page the headset only over an encrypted connection. The certificate for it is made here, once for each computer: nobody else vouches for
it, so the headset warns the first time. Who opens the page needs the code that the window shows.

Raw data come first: while `waits` is set nothing is calculated or sent, and what was being sent is broken off. The headset asks again by itself.
"""

from __future__ import annotations

import base64
import datetime
import json
import math
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
import zlib
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from ..savefile import replace
from .hologram import CLOUDY_UM, FADE, PART, WAYS

PORT = 8443  # the first one that is tried. Always the same, so that the headset and the firewall ask only once
PORTS = 10
LONGEST = 384  # points along the longest side in the headset
MOST = 16_000_000  # points: 16 MB in its memory for one channel, 64 for four. Half as many from the fifth channel on
CHANNELS = 8  # at once
BARS = 64  # of a histogram
WISH = 8192  # bytes, more is nothing that the page sends
EDITS = 40  # at a time
EDIT = "said", "add", "move", "kind", "choice", "back", "done", "skip"
KINDS = 8  # of marks, at most
BLOCK = 4  # points along a block; what is empty is skipped a block at a time. With 8 noise leaves hardly one empty
WRONG = 10  # codes, then a new one is needed
SEEN_S = 5.0  # the headset asks every second; after so long without a question it is gone
QUIET_S = 20  # a connection that says nothing for so long is closed
SENT = 1 << 18  # bytes at a time
PAGE = Path(__file__).with_name("headset.html")


class Waits(Exception):
    """Something is being recorded."""


@dataclass(frozen=True)
class Channel:
    key: str
    name: str
    scene: object  # render.Scene
    colors: object  # (r, g, b), or [256, 3] from the lower limit to the upper one, with the gamma
    limits: tuple  # from 0 to 1
    gamma: float = 1.0
    auto: bool = True  # the limits are those of Auto contrast
    shape: bool = False  # what was found, from solid.scenes, and nobody sets its contrast. In the way "solid" only such channels are drawn, if there are any

    @property
    def table(self) -> np.ndarray:
        color = np.asarray(self.colors, np.float32)
        if color.ndim == 1:
            color = np.arange(256)[:, None] / 255 * color
        return np.rint(color).astype(np.uint8)


@dataclass(frozen=True)
class Marks:
    """Places are x, y, z as parts of the stack."""
    key: str  # of what they are marks. An edit belongs to one
    ones: tuple = ()  # (number, (x, y, z), answer: 1 it is one, 0 it is none, -1 cannot tell, -2 not asked yet; whether it was added; its place in kinds, or below 0)
    low: tuple = (0.0, 0.0, 0.0)  # between these two corners one can be set
    high: tuple = (1.0, 1.0, 1.0)
    title: str = "Marks"
    words: str = ""
    open: bool = True  # something can be done
    done: int = 0  # number of the last edit that is in it
    kinds: tuple = ()  # (name, path of a drawing as in SVG, 64 wide and 116 high) of what one of them can be
    choices: tuple = ()  # (key, name, whether it is on): how it is made, to be switched on and off


@dataclass(frozen=True)
class Shown:
    """What the window shows."""
    channels: tuple  # those that are ticked
    look: object  # hologram.Look
    by_depth: object  # 256 colours from the top of the stack to its bottom, or None
    turn: object  # 3 x 3, the side from which it is seen
    name: str = ""
    done: int = 0  # number of the last wish that is in it

    marks: Marks | None = None
    ways: tuple = ()  # (one of WAYS, words): those that can be chosen, if not all of them
    choices: tuple = ()  # (key, name, whether it is on): how the images are made, to be switched on and off
    words: str = ""  # what is being calculated

    @property
    def tables(self) -> bytes:
        """[channel, 256, 3], then the colours by depth, if there are any."""
        rows = [c.table for c in self.channels[:CHANNELS]] + ([] if self.by_depth is None else [np.asarray(self.by_depth).astype(np.uint8)])
        return b"".join(row.tobytes() for row in rows)

    def same_points(self, other) -> bool:
        """Only then does the headset not need new ones."""
        return other is not None and len(self.channels) == len(other.channels) and all(a.scene is b.scene for a, b in zip(self.channels, other.channels))


def points(shown: Shown, go_on=lambda: None) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """uint8 [z, y, x, channels] for each four channels: how bright each point is. And the largest values in and around each block of them. The graphics chip knows
    1, 2 or 4 channels, so one stays empty with three: the fewer it has to read, the more pictures it manages.
    go_on: called again and again, may raise Waits."""
    channels = shown.channels[:CHANNELS]
    if not channels:
        return [np.zeros((1, 1, 1, 1), np.uint8)], [np.zeros((1, 1, 1, 1), np.uint8)]
    first, many = channels[0].scene, (len(channels) + 3) // 4
    full = np.maximum(1, np.rint(first.extent_um[::-1] / first.cube_um)).astype(int)  # x, y, z
    part = min(1.0, LONGEST / full.max(), (MOST / many / full.prod()) ** (1 / 3))
    n = np.maximum(1, np.floor(full * part)).astype(int)
    out = [np.zeros((int(n.prod()), (1, 1, 2, 4, 4)[min(4, len(channels) - 4 * k)]), np.uint8) for k in range(many)]
    for c, channel in enumerate(channels):
        scene = channel.scene
        for a in range(0, len(scene.points), PART):  # the darkest first: a brighter one at the same place replaces it
            go_on()
            at = np.clip(((scene.points[a:a + PART] + full / 2) * (n / full)).astype(np.int32), 0, n - 1)
            out[c // 4][(at[:, 2] * n[1] + at[:, 1]) * n[0] + at[:, 0], c % 4] = scene.values[a:a + PART]
    out = [o.reshape(*n[::-1], -1) for o in out]
    return out, [_blocks(o, go_on) for o in out]


def _blocks(out: np.ndarray, go_on) -> np.ndarray:
    """A point is also seen half a point beside it, so each block knows its neighbours' outermost points."""
    for axis in range(3):
        go_on()
        size = out.shape[axis]
        starts = np.arange(0, size, BLOCK)
        a = np.moveaxis(out, axis, 0)
        out = np.moveaxis(np.stack([a[max(0, s - 1):s + BLOCK + 1].max(axis=0) for s in starts]), 0, axis)
    return np.ascontiguousarray(out)


def histogram(scene) -> list[int]:
    """0 to 100 for each bar. Roots, or nothing but the dark background would be seen."""
    many = np.sqrt(np.bincount(scene.values, minlength=256).reshape(BARS, -1).sum(axis=1))
    return np.rint(100 * many / max(many.max(), 1)).astype(int).tolist()


def about(shown: Shown) -> dict:
    """What the page needs beside the points, as numbers."""
    look = shown.look
    out = {"name": shown.name, "way": look.way, "depths": list(look.depths), "cut": None if look.cut is None else list(look.cut), "done": shown.done,
           "turn": np.asarray(shown.turn, float).ravel().tolist(), "by_depth": shown.by_depth is not None, "ways": [list(w) for w in shown.ways], "fade": FADE, "block": BLOCK,
           "channels": [{"key": c.key, "name": c.name, "low": float(c.limits[0]), "high": float(c.limits[1]), "gamma": float(c.gamma), "auto": bool(c.auto)} | ({"shape": True} if c.shape else {})
                        for c in shown.channels[:CHANNELS]]}
    if shown.choices:
        out |= {"choices": [list(c) for c in shown.choices], "words": shown.words}
    if shown.channels:
        first = shown.channels[0].scene
        out |= {"box": (first.extent_um[::-1] / first.cube_um).tolist(), "cube_um": float(first.cube_um), "z_drawn": float(first.z_drawn),
                "cloudy": float(first.cube_um / CLOUDY_UM)}
    if (m := shown.marks) is not None:
        out["marks"] = {"key": m.key, "ones": [[k, [round(float(v), 5) for v in at], int(said), bool(added), int(kind)] for k, at, said, added, kind in m.ones], "low": list(m.low),
                        "high": list(m.high), "title": m.title, "words": m.words, "open": m.open, "done": m.done,
                        "kinds": [list(k) for k in m.kinds], "choices": [list(c) for c in m.choices]}
    return out


def wish_in(data: bytes) -> dict:
    """{"done": number, "way": one of WAYS, "channels": {key: (low, high, gamma), None for Auto contrast}, "choices": {key: whether it is on}}, only what is wished.
    ValueError: it is not one."""
    said = json.loads(data)
    if not isinstance(said, dict) or type(said.get("done")) is not int:
        raise ValueError("no wish")
    out = {"done": said["done"]}
    if "way" in said:
        if said["way"] not in WAYS:
            raise ValueError("no such way")
        out["way"] = said["way"]
    if "choices" in said:
        choices = said["choices"]
        if not isinstance(choices, dict) or len(choices) > CHANNELS or not all(type(on) is bool for on in choices.values()):
            raise ValueError("no choices")
        out["choices"] = choices
    channels = said.get("channels", {})
    if not isinstance(channels, dict) or len(channels) > 4 * CHANNELS:
        raise ValueError("no channels")
    out["channels"] = {}
    for key, value in channels.items():
        if value is not None:
            if not isinstance(value, list) or len(value) != 3 or not all(type(v) in (int, float) and math.isfinite(v) for v in value):
                raise ValueError("no limits")
            low = min(max(float(value[0]), 0.0), 0.98)
            value = low, min(max(float(value[1]), low + 0.02), 1.0), min(max(float(value[2]), 0.1), 10.0)
        out["channels"][key] = value
    return out


def edits_in(data: bytes) -> list[dict]:
    """What was done to the marks, in this order: {"id": number, "of": key of the marks, "what": ...} and
    said: "mark", "answer" (1, 0, -1); add: "at" (x, y, z); move: "mark", "at"; kind: "mark", "kind" (its place in kinds, -1 not clear); choice: "key", "on"; done: "whole"; back, skip: nothing more. ValueError: it is not that."""
    said = json.loads(data)
    if not isinstance(said, list) or len(said) > EDITS:
        raise ValueError("no edits")
    out = []
    for e in said:
        if not isinstance(e, dict) or type(e.get("id")) is not int or not isinstance(e.get("of"), str) or e.get("what") not in EDIT:
            raise ValueError("no edit")
        one = {k: e[k] for k in ("id", "of", "what")}
        if e["what"] in ("said", "move", "kind"):
            if type(e.get("mark")) is not int or e["mark"] < 0:
                raise ValueError("no mark")
            one["mark"] = e["mark"]
        if e["what"] == "said":
            if type(e.get("answer")) is not int or e["answer"] not in (1, 0, -1):
                raise ValueError("no answer")
            one["answer"] = e["answer"]
        if e["what"] == "kind":
            if type(e.get("kind")) is not int or not -1 <= e["kind"] < KINDS:
                raise ValueError("no kind")
            one["kind"] = e["kind"]
        if e["what"] == "choice":
            if not isinstance(e.get("key"), str) or type(e.get("on")) is not bool:
                raise ValueError("no choice")
            one |= {"key": e["key"], "on": e["on"]}
        if e["what"] in ("add", "move"):
            at = e.get("at")
            if not isinstance(at, list) or len(at) != 3 or not all(type(v) in (int, float) and 0 <= v <= 1 for v in at):
                raise ValueError("no place")
            one["at"] = tuple(float(v) for v in at)
        if e["what"] == "done":
            if type(e.get("whole")) is not bool:
                raise ValueError("not said whether one is missing")
            one["whole"] = e["whole"]
        out.append(one)
    return out


# ---------------------------------------------------------------------- the connection
def own_folder() -> Path:
    """On this computer only, for this user: the key is not for the file server."""
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / ".local" / "share") / "pyRIS" / "headset"


def certificate(folder: Path) -> Path:
    """The file with key and certificate. It is made when there is none, or when it is about to end."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    path, now = folder / "certificate.pem", datetime.datetime.now(datetime.timezone.utc)
    try:
        if x509.load_pem_x509_certificate(path.read_bytes()).not_valid_after_utc > now + datetime.timedelta(days=7):
            return path
    except (OSError, ValueError):
        pass
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "pyRIS")])  # not the name of the computer
    made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("pyris.local")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True).sign(key, hashes.SHA256()))
    folder.mkdir(parents=True, exist_ok=True)
    text = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    new = path.with_suffix(f".{os.getpid()}.new")
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(text + made.public_bytes(serialization.Encoding.PEM))
    replace(new, path)
    return path


def addresses() -> list[str]:
    """Of this computer in its networks, the one that leads outside first."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # an address that belongs to nobody. Nothing is sent
            found.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if not a.startswith(("127.", "169.254.", "0."))]


def _adb(*what) -> subprocess.CompletedProcess:
    return subprocess.run([shutil.which("adb") or "adb", *what], capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def by_cable(port: int) -> str:
    """Leads this port of the headset at the USB cable to this computer: there the page is https://localhost:port, without any network. Empty: done, else
    what is missing. Takes some seconds. The headset has to be in developer mode, and adb (Android SDK Platform-Tools) installed here."""
    try:
        listed = [line.split() for line in _adb("devices").stdout.splitlines()[1:] if line.strip()]
        if not listed:
            return "No headset was found at the cable. Is it switched on, and in developer mode? Some cables can only charge."
        ready = [name for name, state, *_ in listed if state == "device"]
        if not ready:
            return "The headset has not allowed this computer yet. Put it on, answer Allow USB debugging, then try again."
        if len(ready) > 1:
            return "More than one device is at the cables of this computer. Leave only the headset."
        done = _adb("-s", ready[0], "reverse", f"tcp:{port}", f"tcp:{port}")
        return "" if done.returncode == 0 else f"The headset refused the connection: {done.stderr.strip()}"
    except FileNotFoundError:
        return "The program adb is missing on this computer (Android SDK Platform-Tools)."
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return f"The headset at the cable did not answer: {error}"


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = os.name != "nt"  # on Windows it would let two programs share a port

    def handle_error(self, request, client_address):
        """A headset that went away, or a program that does not speak TLS."""


class Offer:
    """The page, as long as it is open. show() and waits are set by the window; everything else happens in threads of its own."""

    def __init__(self, style: dict | None = None, folder: Path | None = None, host: str = "", port: int = PORT):
        """style: names and values of the colours of the page."""
        self.code = f"{secrets.randbelow(10 ** 6):06d}"
        self.waits, self.wrong, self.seen, self.has = False, 0, 0.0, -1  # seen: when the headset last asked; has: which points it shows
        self._shown, self._number, self._closed = None, 0, False
        self._tables, self._look, self._wishes = b"", 0, None  # the colours, their number
        self._edits, self._last_edit = [], 0  # that nobody has taken yet; number of the newest one that came
        self._lock, self._making = threading.Lock(), threading.Lock()
        self._made = None  # (number, what they are, the points compressed)
        page = PAGE.read_text(encoding="utf-8")
        for name, value in (style or {}).items():
            page = page.replace(f"/*{name}*/", value)
        self._page = page.encode()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certificate(folder or own_folder()))
        for k in range(PORTS):
            try:
                self._server = _Server((host, port + k if port else 0), self._handler(context))
                break
            except OSError:
                if k == PORTS - 1:
                    raise
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.2}, name="headset", daemon=True).start()

    def show(self, shown: Shown) -> None:
        tables = shown.tables
        with self._lock:
            if not shown.same_points(self._shown):
                self._number += 1
            if tables != self._tables:
                self._tables, self._look = tables, self._look + 1
            self._shown = shown

    def take_wishes(self) -> dict | None:
        """What was set in the headset since the last call, see wish_in."""
        with self._lock:
            wishes, self._wishes = self._wishes, None
        return wishes

    def take_edits(self) -> list[dict]:
        """What was done to the marks since the last call, see edits_in."""
        with self._lock:
            edits, self._edits = self._edits, []
        return edits

    def connected(self) -> bool:
        return time.monotonic() - self.seen < SEEN_S if self.seen else False

    def loaded(self) -> bool:
        """The headset has the points that the window shows."""
        return self.connected() and self.has == self._number

    def blocked(self) -> bool:
        return self.wrong >= WRONG

    def close(self) -> None:
        self._closed = True
        threading.Thread(target=lambda: (self._server.shutdown(), self._server.server_close()), daemon=True).start()

    # ------------------------------------------------------------------ in the threads of the server
    def _go_on(self):
        if self.waits or self._closed:
            raise Waits

    def _state(self, look: int) -> dict:
        """look: number of the colours that the page has."""
        with self._lock:
            shown, number, tables, newest = self._shown, self._number, self._tables, self._look
        if self.waits or shown is None:
            return {"waits": self.waits}
        return {"waits": False, "number": number, **about(shown), "look": newest, **({} if look == newest else {"tables": base64.b64encode(tables).decode()})}

    def _wish(self, data: bytes) -> bool:
        """False: not now."""
        new = wish_in(data)
        if self.waits:
            return False
        with self._lock:
            before = self._wishes or {"channels": {}}
            self._wishes = {**before, **new, "channels": before["channels"] | new["channels"]}
            if "choices" in before:
                self._wishes["choices"] = before["choices"] | new.get("choices", {})
        return True

    def _edit(self, data: bytes) -> bool:
        """False: not now. One that has come before, because the page did not hear that it was taken, is not taken again."""
        new = edits_in(data)
        if self.waits:
            return False
        with self._lock:
            for e in new:
                if e["id"] > self._last_edit:
                    self._edits.append(e)
                    self._last_edit = e["id"]
        return True

    def _points(self) -> tuple[dict, bytes]:
        """(what they are, all points and then the blocks, compressed). Made once for each change, however often it is asked for."""
        with self._making:
            with self._lock:
                shown, number = self._shown, self._number
            if shown is None:
                raise Waits
            if self._made is None or self._made[0] != number:
                self._made = None
                there, blocks = points(shown, self._go_on)
                pack, packed = zlib.compressobj(1, zlib.DEFLATED, 31), []
                for data in (*there, *blocks):
                    data = memoryview(data).cast("B")
                    for a in range(0, len(data), SENT * 4):
                        self._go_on()
                        packed.append(pack.compress(data[a:a + SENT * 4]))
                packed.append(pack.flush())
                what = {**about(shown), "number": number, "parts": [p.shape[3] for p in there], "size": [int(v) for v in there[0].shape[2::-1]],
                        "blocks": [int(v) for v in blocks[0].shape[2::-1]], "histograms": [histogram(c.scene) for c in shown.channels[:CHANNELS]]}
                self._made = number, what, b"".join(packed)
            return self._made[1], self._made[2]

    def _handler(offer, context):  # noqa: N805
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version, sys_version = "pyRIS", ""
            timeout = QUIET_S

            def setup(self):
                self.request.settimeout(self.timeout)
                self.request = context.wrap_socket(self.request, server_side=True)  # here, in a thread of its own: nobody else waits for it
                super().setup()

            def finish(self):
                try:
                    super().finish()
                finally:
                    self.request.close()

            def log_message(self, *_):
                pass

            def _head(self, status, kind, length, **more):
                self.send_response(status)
                for name, value in {"Content-Type": kind, "Content-Length": str(length), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                    "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", **more}.items():
                    self.send_header(name, value)
                self.end_headers()

            def _tell(self, status, what: dict):
                data = json.dumps(what).encode()
                self._head(status, "application/json", len(data))
                self.wfile.write(data)

            def _allowed(self) -> bool:
                with offer._lock:  # one after the other, so that each is counted before the next one is looked at
                    blocked = offer.blocked()
                    right = not blocked and secrets.compare_digest(self.headers.get("X-Code", "").encode(), offer.code.encode())
                    offer.wrong += not right and not blocked
                if not right:
                    self._tell(403, {"error": "blocked" if blocked else "code"})
                return right

            def do_GET(self):
                path, _, asked = self.path.partition("?")
                if path == "/":
                    self._head(200, "text/html; charset=utf-8", len(offer._page), **{
                        "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'"})
                    self.wfile.write(offer._page)
                elif path not in ("/state", "/points"):
                    self._head(404, "text/plain", 0)
                elif self._allowed():
                    offer.seen = time.monotonic()
                    if path == "/state":
                        has, _, look = asked.partition(".")
                        offer.has = int(has) if has.isdecimal() else -1
                        self._tell(200, offer._state(int(look) if look.isdecimal() else -1))
                    else:
                        self._send_points()

            def do_POST(self):
                length = self.headers.get("Content-Length", "")
                take = {"/wish": offer._wish, "/edits": offer._edit}.get(self.path)
                short = length.isdecimal() and int(length) <= WISH
                data = self.rfile.read(int(length)) if short else b""  # also for a wrong address: Windows throws the answer away if something was not read
                if take is None or not short:
                    self.close_connection = True  # what it still sends is not read
                    self._head(404, "text/plain", 0)
                    return
                if not self._allowed():
                    return
                offer.seen = time.monotonic()
                try:
                    now = take(data)
                except ValueError:
                    self._tell(400, {"error": "wish"})
                    return
                self._tell(200 if now else 503, {"waits": not now})

            def _send_points(self):
                try:
                    offer._go_on()
                    what, data = offer._points()
                except Waits:
                    self._tell(503, {"waits": True})
                    return
                self._head(200, "application/octet-stream", len(data), **{"Content-Encoding": "gzip", "X-About": json.dumps({**what, "name": "", "channels": [], "marks": None})})
                for a in range(0, len(data), SENT):
                    if offer.waits or offer._closed:
                        self.close_connection = True  # the page sees that something is missing, and asks again
                        return
                    self.wfile.write(data[a:a + SENT])
                    offer.seen = time.monotonic()
        return Handler
