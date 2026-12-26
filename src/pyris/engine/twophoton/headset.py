"""The hologram in a VR headset (Meta Quest 3): this computer offers one page, the browser of the headset opens it, loads the stack once and draws it itself
(WebXR, headset.html). So no app has to be installed on the headset, nothing goes to a server elsewhere, and this computer needs no graphics card.

A browser gives a page the headset only over an encrypted connection. The certificate for it is made here, once for each computer: nobody else vouches for
it, so the headset warns the first time. Who opens the page needs the code that the window shows.

Raw data come first: while `waits` is set nothing is calculated or sent, and what was being sent is broken off. The headset asks again by itself.
"""

from __future__ import annotations

import datetime
import json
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

from .hologram import CLOUDY_UM, FADE, PART

PORT = 8443  # the first one that is tried. Always the same, so that the headset and the firewall ask only once
PORTS = 10
LONGEST = 384  # points along the longest side in the headset
MOST = 16_000_000  # points: 64 MB in its memory
BLOCK = 8  # points along a block; what is empty is skipped a block at a time
WRONG = 10  # codes, then a new one is needed
SEEN_S = 5.0  # the headset asks every second; after so long without a question it is gone
QUIET_S = 20  # a connection that says nothing for so long is closed
SENT = 1 << 18  # bytes at a time
PAGE = Path(__file__).with_name("headset.html")


class Waits(Exception):
    """Something is being recorded."""


@dataclass(frozen=True)
class Shown:
    """What the window shows. colors and limits as for hologram.draw."""
    scenes: tuple
    look: object  # hologram.Look
    colors: tuple
    by_depth: object
    limits: tuple
    turn: object  # 3 x 3, the side from which it is seen
    name: str = ""

    def same_volume(self, other) -> bool:
        """Only then does the headset not need new points."""
        def alike(a, b):
            return a is b or a is not None and b is not None and np.array_equal(a, b)
        return (other is not None and len(self.scenes) == len(other.scenes) and all(a is b for a, b in zip(self.scenes, other.scenes))
                and self.limits == other.limits and all(map(alike, self.colors, other.colors)) and alike(self.by_depth, other.by_depth))


def volume(shown: Shown, go_on=lambda: None) -> tuple[np.ndarray, np.ndarray]:
    """uint8 [z, y, x, 4]: the colours of all channels together, and how much light there is. And the largest values in and around each block of it.
    go_on: called again and again, may raise Waits."""
    first = shown.scenes[0]
    full = np.maximum(1, np.rint(first.extent_um[::-1] / first.cube_um)).astype(int)  # x, y, z
    part = min(1.0, LONGEST / full.max(), (MOST / full.prod()) ** (1 / 3))
    n = np.maximum(1, np.floor(full * part)).astype(int)
    out = np.zeros((int(n.prod()), 4), np.uint8)
    for scene, color, (low, high) in zip(shown.scenes, shown.colors, shown.limits, strict=True):
        if color is None:
            continue
        light = np.zeros(len(out), np.uint8)
        begin = int(np.searchsorted(scene.values, max(1, round(low * 255))))
        for a in range(begin, len(scene.points), PART):  # the darkest first: a brighter one at the same place replaces it
            go_on()
            at = np.clip(((scene.points[a:a + PART] + full / 2) * (n / full)).astype(np.int32), 0, n - 1)
            of = np.clip((scene.values[a:a + PART] / 255 - low) / max(high - low, 1e-3), 0, 1)
            light[(at[:, 2] * n[1] + at[:, 1]) * n[0] + at[:, 0]] = np.rint(of * 255)
        there = np.flatnonzero(light)
        color = np.asarray(color, np.float32)
        table = np.arange(256)[:, None] / 255 * color if color.ndim == 1 else color
        for a in range(0, len(there), PART):
            go_on()
            k = there[a:a + PART]
            rgb = table[light[k]]
            if shown.by_depth is not None:
                deep = k // (n[0] * n[1]) * 255 // max(n[2] - 1, 1)
                rgb = rgb.max(1, keepdims=True) / 255 * np.asarray(shown.by_depth, np.float32)[deep]
            out[k, :3] = np.minimum(255, out[k, :3] + rgb)
            out[k, 3] = np.maximum(out[k, 3], light[k])
    out = out.reshape(*n[::-1], 4)
    return out, _blocks(out, go_on)


def _blocks(out: np.ndarray, go_on) -> np.ndarray:
    """A point is also seen half a point beside it, so each block knows its neighbours' outermost points."""
    for axis in range(3):
        go_on()
        size = out.shape[axis]
        starts = np.arange(0, size, BLOCK)
        a = np.moveaxis(out, axis, 0)
        out = np.moveaxis(np.stack([a[max(0, s - 1):s + BLOCK + 1].max(axis=0) for s in starts]), 0, axis)
    return np.ascontiguousarray(out)


def about(shown: Shown) -> dict:
    """What the page needs beside the points, as numbers."""
    first, look = shown.scenes[0], shown.look
    turn = np.asarray(shown.turn, float)
    return {"name": shown.name, "way": look.way, "depths": list(look.depths), "cut": None if look.cut is None else list(look.cut),
            "turn": turn.ravel().tolist(), "box": (first.extent_um[::-1] / first.cube_um).tolist(),
            "cube_um": float(first.cube_um), "z_drawn": float(first.z_drawn), "fade": FADE, "cloudy": float(first.cube_um / CLOUDY_UM), "block": BLOCK}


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
    os.replace(new, path)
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
        with self._lock:
            if not shown.same_volume(self._shown):
                self._number += 1
            self._shown = shown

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

    def _state(self) -> dict:
        with self._lock:
            shown, number = self._shown, self._number
        if self.waits or shown is None:
            return {"waits": self.waits}
        return {"waits": False, "number": number, **about(shown)}

    def _points(self) -> tuple[dict, bytes]:
        """(what they are, all points and then the blocks, compressed). Made once for each change, however often it is asked for."""
        with self._making:
            with self._lock:
                shown, number = self._shown, self._number
            if shown is None:
                raise Waits
            if self._made is None or self._made[0] != number:
                self._made = None
                points, blocks = volume(shown, self._go_on)
                pack, packed = zlib.compressobj(1, zlib.DEFLATED, 31), []
                for data in (points, blocks):
                    data = memoryview(data).cast("B")
                    for a in range(0, len(data), SENT * 4):
                        self._go_on()
                        packed.append(pack.compress(data[a:a + SENT * 4]))
                packed.append(pack.flush())
                what = {**about(shown), "number": number, "size": [int(v) for v in points.shape[2::-1]], "blocks": [int(v) for v in blocks.shape[2::-1]]}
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
                if offer.blocked():
                    self._tell(403, {"error": "blocked"})
                    return False
                if secrets.compare_digest(self.headers.get("X-Code", "").encode(), offer.code.encode()):
                    return True
                with offer._lock:
                    offer.wrong += 1
                self._tell(403, {"error": "code"})
                return False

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
                        offer.has = int(asked) if asked.isdecimal() else -1
                        self._tell(200, offer._state())
                    else:
                        self._send_points()

            def _send_points(self):
                try:
                    offer._go_on()
                    what, data = offer._points()
                except Waits:
                    self._tell(503, {"waits": True})
                    return
                self._head(200, "application/octet-stream", len(data), **{"Content-Encoding": "gzip", "X-About": json.dumps({**what, "name": ""})})
                for a in range(0, len(data), SENT):
                    if offer.waits or offer._closed:
                        self.close_connection = True  # the page sees that something is missing, and asks again
                        return
                    self.wfile.write(data[a:a + SENT])
                    offer.seen = time.monotonic()
        return Handler
