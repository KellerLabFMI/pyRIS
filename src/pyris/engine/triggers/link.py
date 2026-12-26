"""The traces of the auxiliary recorder of another computer, so that they can start something here.

    recorder of computer A -> Giver ==network==> Taker -> triggers of computer B

A gives (traces.give), off unless it is switched on; B names A (traces.from). Nothing can be changed at A through this: B only gets samples. The reader of A lays each block
ready and goes on, whatever the network does; a computer that does not keep up is let go, and connects again by itself.

Both computers get the same start trigger, so a time from the start of the recording means the same moment on both, but for the two clocks, which can differ by about 0.1 s after an hour.

Each message: two lengths (4 bytes each), JSON, raw samples (float32, all traces of the first moment, then of the next). First comes {"names", "about", "rate"}, then
{"first", "since"} with samples. B sends {"ping": number} now and then and gets it back: that tells how long the network takes.
"""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
from collections import deque

import numpy as np

SIZES = struct.Struct(">II")
MOST_JSON, MOST_RAW = 1_000_000, 64_000_000
WAITING_S = 2.0  # so much may wait for one computer before it is let go
PING_S, SILENT_S, AGAIN_S = 1.0, 5.0, 2.0
SHOWN_S = 60.0
ABOUT = ("description", "values", "key")


def _send(sock, words: dict, samples=None) -> None:
    text, raw = json.dumps(words).encode(), b"" if samples is None else np.asarray(samples, "<f4").tobytes()
    sock.sendall(SIZES.pack(len(text), len(raw)) + text + raw)


def _get(sock, n: int) -> bytes:
    out = bytearray()
    while len(out) < n:
        part = sock.recv(n - len(out))
        if not part:
            raise ConnectionError("the other computer has ended the connection")
        out += part
    return bytes(out)


def _receive(sock) -> tuple[dict, bytes]:
    a, b = SIZES.unpack(_get(sock, SIZES.size))
    if a > MOST_JSON or b > MOST_RAW:
        raise ConnectionError("this is not the auxiliary recorder of pyRIS")
    words = json.loads(_get(sock, a))
    if not isinstance(words, dict):
        raise ConnectionError("this is not the auxiliary recorder of pyRIS")
    return words, _get(sock, b)


def address(text: str, port: int) -> tuple[str, int]:
    """name or name:port"""
    name, _, given = str(text).strip().rpartition(":")
    return (name, int(given)) if name and given.isdigit() else (str(text).strip(), int(port))


# ---------------------------------------------------------------------- the computer with the recorder
class _Client:
    def __init__(self, sock, said):
        self.sock, self._blocks, self._new = sock, deque(), threading.Event()
        self.over = False
        self._lock = threading.Lock()  # samples and answers are sent by two threads
        for work, name in ((self._give, "give traces"), (self._answer, "answer pings")):
            threading.Thread(target=work, args=(said,), name=name, daemon=True).start()

    def lay(self, item) -> None:
        """Never waits."""
        self._blocks.append(item)
        self._new.set()

    @property
    def waiting(self) -> int:
        return sum(len(b) for _, b in list(self._blocks) if b is not None)

    def _give(self, said) -> None:
        try:
            while not self.over:
                self._new.wait()
                self._new.clear()
                while self._blocks and not self.over:
                    words, block = self._blocks.popleft()
                    with self._lock:
                        _send(self.sock, words, block)
        except OSError:
            pass
        finally:
            self.end()

    def _answer(self, said) -> None:
        try:
            while not self.over:
                words, _ = _receive(self.sock)
                with self._lock:
                    _send(self.sock, {"pong": words.get("ping")})
        except (OSError, ValueError):
            pass
        finally:
            self.end()

    def end(self) -> None:
        if not self.over:
            self.over = True
            self._new.set()
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.sock.close()


class Giver:
    """Gives the blocks of the recorder to the computers that ask."""

    def __init__(self, port: int, said=lambda words, level="INFO": None):
        self._said, self._clients, self._head = said, [], None
        self._rate = 1.0
        self._lock = threading.Lock()
        self._socket = socket.create_server(("", port))
        self.port = self._socket.getsockname()[1]
        threading.Thread(target=self._accept, name="traces for others", daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                sock, (name, *_) = self._socket.accept()
            except OSError:
                return  # closed
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # a small block goes at once
            client = _Client(sock, self._said)
            with self._lock:
                if self._head is not None:
                    client.lay((self._head, None))
                self._clients.append(client)
            self._said("Another computer takes the traces of this recorder for its triggers.")

    @property
    def asked(self) -> bool:
        """Somebody takes them now."""
        return any(not c.over for c in self._clients)

    def begin(self, channels, rate: float) -> None:
        """A new start of listening: the samples are counted from 0."""
        with self._lock:
            self._rate = rate
            self._head = {"names": [c["name"] for c in channels], "about": [{k: str(c.get(k) or "") for k in ABOUT} for c in channels], "rate": rate}
            for c in self._clients:
                c.lay((self._head, None))

    def give(self, block, first: int, since: int | None) -> None:
        """In the thread that reads the board. Returns at once."""
        with self._lock:
            for c in self._clients:
                if c.waiting > WAITING_S * self._rate:
                    threading.Thread(target=c.end, daemon=True).start()
                    self._said("The computer that takes the traces of this recorder does not keep up. It has to connect again.", "WARN")
                    c.over = True
                elif not c.over:
                    c.lay(({"first": first, "since": since}, block))
            self._clients = [c for c in self._clients if not c.over]

    def close(self) -> None:
        self._socket.close()
        with self._lock:
            clients, self._clients = self._clients, []
        for c in clients:
            c.end()


# ---------------------------------------------------------------------- the computer that wants them
class Taker:
    """found(block, first, since) is called for each block, begun() before the first one after a new connection or a new start of listening there; both in a thread of its own."""

    def __init__(self, where: str, port: int, begun, found, said=lambda words, level="INFO": None):
        self.channels: list[dict] = []  # like cfg["channels"]; those of the last connection while there is none
        self.connected = False
        self.why = "Not connected yet."
        self.rate = 1.0
        self.network_s = 0.0  # one way, half of the time to there and back: the middle of the last ones
        self._times: deque = deque(maxlen=21)
        self._begun, self._found, self._said = begun, found, said
        self._where = address(where, port)
        self._ring, self._at, self._ring_lock = np.zeros((0, 0), np.float32), 0, threading.Lock()
        self._seen, self._seen_at = 0, 0.0
        self._over, self._sock = threading.Event(), None
        threading.Thread(target=self._run, name="traces of another computer", daemon=True).start()

    def _run(self) -> None:
        told = ""
        while not self._over.is_set():
            try:
                self._sock = socket.create_connection(self._where, timeout=SILENT_S)
                self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                threading.Thread(target=self._ping, args=(self._sock,), name="ping", daemon=True).start()
                self._take(self._sock)
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.why = f"The traces of the other computer do not come: {error}"
            finally:
                was, self.connected = self.connected, False
                if self._sock is not None:
                    self._sock.close()
            if not self._over.is_set() and (was or self.why != told):
                told = self.why
                self._said(f"{self.why}. pyRIS tries again.", "ERROR" if was else "WARN")
            self._over.wait(AGAIN_S)

    def _ping(self, sock) -> None:
        try:
            while not self._over.wait(PING_S if self._times else 0.05):
                _send(sock, {"ping": time.perf_counter()})
        except OSError:
            pass  # _take tells

    def _take(self, sock) -> None:
        while not self._over.is_set():
            words, raw = _receive(sock)
            if "pong" in words:
                self._times.append((time.perf_counter() - float(words["pong"])) / 2)
                self.network_s = sorted(self._times)[len(self._times) // 2]
            elif "names" in words:
                rate = float(words["rate"])
                channels = [{"name": str(n), **{k: str(a.get(k) or "") for k in ABOUT}} for n, a in zip(words["names"], words["about"])]
                if not channels or not 0 < rate <= 1e7:
                    raise ValueError("it has no traces")
                with self._ring_lock:
                    self.channels, self.rate = channels, rate
                    self._ring, self._at = np.full((round(SHOWN_S * min(rate, 1e5)), len(channels)), np.nan, np.float32), 0
                if not self.connected:
                    self.connected, self.why = True, ""
                    self._said(f"The traces of the other computer come: {len(channels)} with {rate:,.0f} samples per second.")
                self._begun()
            elif self.connected:
                block = np.frombuffer(raw, "<f4").reshape(-1, len(self.channels))
                first = int(words["first"])
                self._seen, self._seen_at = first + len(block), time.perf_counter()
                self._found(block, first, None if words["since"] is None else int(words["since"]))
                self._keep(block)

    def _keep(self, block) -> None:
        with self._ring_lock:
            n = len(self._ring)
            block = block[-n:]
            self._ring[(self._at + np.arange(len(block))) % n] = block
            self._at += len(block)

    def latest(self, seconds: float):
        """(time in s, 0 is now; volts [samples x traces])"""
        with self._ring_lock:
            n = min(len(self._ring), self._at, round(seconds * self.rate))
            v = self._ring[(self._at - n + np.arange(n)) % len(self._ring)] if n > 0 else np.zeros((0, len(self.channels)))
        return (np.arange(max(n, 0)) - n + 1) / self.rate, v

    def since(self, sample: int) -> float:
        """Seconds from this sample at the other computer until now, as far as it can be known here."""
        return (self._seen - sample) / self.rate + self.network_s + time.perf_counter() - self._seen_at

    def close(self) -> None:
        self._over.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
