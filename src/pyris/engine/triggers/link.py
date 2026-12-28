"""What another computer records, so that it can start something here: the traces of its auxiliary recorder, and the newest values of everything else (live.py).

    programs of computer A -> Giver ==network==> Taker -> triggers of computer B

A gives (traces.give), off unless it is switched on; B names A (traces.from). Nothing can be changed at A through this: B only gets samples. The reader of A lays each block
ready and goes on, whatever the network does; a computer that does not keep up is let go, and connects again by itself. Several programs of a computer take the first free
port of three; whoever asks tries all three.

Both computers get the same start trigger, so a time from the start of the recording means the same moment on both, but for the two clocks, which can differ by about 0.1 s after an hour.

Each message: two lengths (4 bytes each), JSON, raw samples (float32, all traces of the first moment, then of the next). First comes {"place", "program"}: what A is called in its setup, and
a number of the program.
Of a recorder {"names", "about", "rate"}, then {"first", "since"} with samples. Of the other sources {"live": number, "title", "kind", "signals"} with each change, and as long as
B wants them {"row": number, "age": s of each row} with values. B sends {"ping": number, "wants": yes or no} now and then and gets the number back: that tells how long the network takes.
"""

from __future__ import annotations

import json
import re
import socket
import struct
import threading
import time
from collections import deque

import numpy as np

from .. import foreign
from .live import Hub, Signal
from .live import hub as own_hub

SIZES = struct.Struct(">II")
MOST_JSON, MOST_RAW = 1_000_000, 64_000_000
MOST_ASKED = 1000  # bytes of what a computer that takes the data sends at once: only pings
MOST_CLIENTS = 32  # connections at the same time. The thread that reads the board lays each block ready for all of them
MOST_KEPT = 125_000_000  # samples of all traces of another computer that are kept to be shown: 500 MB
WAITING_S = 2.0  # so much may wait for one computer before it is let go
PING_S, SILENT_S, AGAIN_S = 1.0, 5.0, 2.0
BREATH_S = 0.02  # after each ping of a computer: however quickly it asks, the recorder has its time
GONE_S = 30.0  # a computer that has not asked for so long is let go: it was switched off
SHOWN_S = 60.0
TOLD_S = 60.0  # what is said about the connections of a computer is not repeated before
PORTS = 3  # programs of one computer that can give something
MOST_WAITING = 500  # messages: a computer that does not keep up gets no values of the other sources until it does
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


def _receive(sock, most_json: int = MOST_JSON, most_raw: int = MOST_RAW) -> tuple[dict, bytes]:
    a, b = SIZES.unpack(_get(sock, SIZES.size))
    if a > most_json or b > most_raw:
        raise ConnectionError("this is not pyRIS")
    words = json.loads(_get(sock, a))
    if not isinstance(words, dict):
        raise ConnectionError("this is not pyRIS")
    return words, _get(sock, b)


def address(text: str, port: int) -> tuple[str, int]:
    """name or name:port"""
    name, _, given = str(text).strip().rpartition(":")
    return (name, int(given)) if name and given.isdigit() else (str(text).strip(), int(port))


# ---------------------------------------------------------------------- the computer with the recorder
class _Client:
    def __init__(self, sock, asked):
        """asked(client): it says whether it wants the values of the other sources now."""
        self.sock, self._blocks, self._new = sock, deque(), threading.Event()
        self.over = self.wants = False
        self.heard = time.monotonic()  # when it asked last
        self.told: dict = {}  # number of a source -> its version, of which it knows the signals
        self._asked = asked
        self._lock = threading.Lock()  # samples and answers are sent by two threads
        for work, name in ((self._give, "give traces"), (self._answer, "answer pings")):
            threading.Thread(target=work, name=name, daemon=True).start()

    def lay(self, item) -> None:
        """Never waits."""
        self._blocks.append(item)
        self._new.set()

    @property
    def waiting(self) -> int:
        return sum(len(b) for words, b in list(self._blocks) if "first" in words)

    @property
    def behind(self) -> bool:
        return len(self._blocks) > MOST_WAITING

    def _give(self) -> None:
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

    def _answer(self) -> None:
        try:
            while not self.over:
                words, _ = _receive(self.sock, MOST_ASKED, 0)
                with self._lock:
                    _send(self.sock, {"pong": words.get("ping")})
                self.wants = bool(words.get("wants"))
                self._asked(self)
                self.heard = time.monotonic()
                time.sleep(BREATH_S)
        except (OSError, ValueError, RecursionError):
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
    """Gives the blocks of the recorder, and the newest values of everything else in this program, to the computers that ask."""

    def __init__(self, port: int, said=lambda words, level="INFO": None, place: str = "", hub: Hub = own_hub):
        """port: the first of PORTS that it may use; 0: any. place: what this computer is called in its setup."""
        self._said, self._clients, self._head = said, [], None
        self._closed, self._told = False, {}  # told: when it was last said of a computer that it takes the data, or was refused
        self._place, self._hub = place, hub
        self._rate = 1.0
        self._lock = threading.Lock()
        self._socket = self._open(port)
        hub.givers.append(self)
        self.port = self._socket.getsockname()[1]
        threading.Thread(target=self._accept, name="traces for others", daemon=True).start()

    @staticmethod
    def _open(port: int):
        for k in range(PORTS):
            try:
                return socket.create_server(("", port + k if port else 0))
            except OSError:
                if k == PORTS - 1:
                    raise

    def _accept(self) -> None:
        while not self._closed:
            try:
                sock, (name, *_) = self._socket.accept()
            except OSError:  # closed, or a computer that has gone again at once
                if not self._closed:
                    time.sleep(0.1)
                continue
            with self._lock:
                gone = [c for c in self._clients if time.monotonic() - c.heard > GONE_S]
                self._clients = [c for c in self._clients if not c.over and c not in gone]
                full = len(self._clients) >= MOST_CLIENTS
            for c in gone:
                c.end()
            if full:
                sock.close()
                self._say(name, f"More than {MOST_CLIENTS} connections to the data that are given here (Settings, Triggers). The last one was refused.", "WARN")
                continue
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # a small block goes at once
            except OSError:
                sock.close()
                continue
            client = _Client(sock, self._asked)
            client.lay(({"place": self._place, "program": self._hub.program}, None))
            with self._lock:
                if self._head is not None:
                    client.lay((self._head, None))
                self._clients.append(client)
            self._say(name, "Another computer takes what is recorded here for its triggers.")

    def _say(self, name: str, words: str, level: str = "INFO") -> None:
        """Not again for each connection: they can come quickly."""
        now = time.monotonic()
        self._told = {k: at for k, at in self._told.items() if now - at < TOLD_S}
        if (name, level) not in self._told and len(self._told) < MOST_CLIENTS:
            self._told[name, level] = now
            self._said(words, level)

    def _asked(self, client) -> None:
        """In the thread of this client, about once a second."""
        if client.wants:
            self._hub.want(far=True)
        self._hub.look()
        with self._lock:
            for s in self._hub.own() if self._hub.givers[:1] == [self] else ():
                self._tell(client, s)

    @staticmethod
    def _tell(client, s) -> None:
        """With the lock: which signals this source has, if the client does not know that yet."""
        if client.told.get(id(s)) != s.version and s.signals:
            client.told[id(s)] = s.version
            client.lay(({"live": id(s), "title": s.title, "kind": s.kind, "signals": [[x.name[len(s.title):], x.what, x.unit] for x in s.signals]}, None))

    def give_live(self, s, rows, true_at) -> None:
        """What is new of a source of this program. In the thread of the Hub. Returns at once."""
        if self._hub.givers[:1] != [self]:
            return  # two in one program: only one gives them, or they would come twice
        now, rows = time.perf_counter(), np.asarray(rows, np.float32)
        age = None if true_at is None else [round(a, 6) if a == a else None for a in (now - np.asarray(true_at, float)).tolist()]
        with self._lock:
            for c in self._clients:
                if c.wants and not c.over and not c.behind:
                    self._tell(c, s)
                    c.lay(({"row": id(s), "age": age}, rows))

    @property
    def asked(self) -> bool:
        """Somebody takes something now."""
        return any(not c.over for c in self._clients)

    def state(self) -> tuple[str, str]:
        """(status kind, words) for the settings."""
        return "ok", "Another computer takes the data." if self.asked else "No computer has asked for the data yet."

    def begin(self, channels, rate: float) -> None:
        """A new start of listening: the samples are counted from 0."""
        with self._lock:
            self._rate = rate
            self._head = {"names": [c["name"] for c in channels], "about": [{k: str(c.get(k) or "") for k in ABOUT} for c in channels], "rate": rate}
            for c in self._clients:
                c.lay((self._head, None))

    def give(self, block, first: int, since: int | None) -> None:
        """In the thread that reads the board. Returns at once."""
        slow: list = []
        with self._lock:
            for c in self._clients:
                if c.waiting > WAITING_S * self._rate:
                    slow.append(c)
                    threading.Thread(target=c.end, daemon=True).start()
                    self._said("The computer that takes what is recorded here does not keep up. It has to connect again.", "WARN")
                elif not c.over:
                    c.lay(({"first": first, "since": since}, block))
            self._clients = [c for c in self._clients if not c.over and c not in slow]

    def close(self) -> None:
        self._closed = True
        if self in self._hub.givers:
            self._hub.givers.remove(self)
        try:
            self._socket.shutdown(socket.SHUT_RDWR)  # on Linux only this ends the waiting for the next computer, and frees the port
        except OSError:
            pass
        self._socket.close()
        with self._lock:
            clients, self._clients = self._clients, []
        for c in clients:
            c.end()


# ---------------------------------------------------------------------- the computer that wants them
class Taker:
    """One program of another computer. found(block, first, since) is called for each block of its recorder, begun() before the first one after a new connection or a new start
    of listening there; both in a thread of its own. The values of the other sources go to the Hub."""

    def __init__(self, where: str, port: int, begun, found, said=lambda words, level="INFO": None, hub: Hub = own_hub, failed=None, start: bool = True):
        """failed(taker, was connected): in place of a message, when it cannot be reached."""
        self.channels: list[dict] = []  # like cfg["channels"]; those of the last connection while there is none
        self.connected = False
        self.why = "Not connected yet."
        self.rate = 1.0
        self.network_s = 0.0  # one way, half of the time to there and back: the middle of the last ones
        self._times: deque = deque(maxlen=21)
        self._begun, self._found, self._said = begun, found, said
        self.name, self.place, self._hub, self._failed = where, "", hub, failed
        self.tried = False  # at least once
        self.own = False  # True: this port is that of this program itself
        self._series: dict = {}  # number of a source there -> Series
        self._made: set = set()  # all Series that came from it until now
        self._where = address(where, port)
        self._ring, self._at, self._ring_lock = np.zeros((0, 0), np.float32), 0, threading.Lock()
        self._seen, self._seen_at = 0, 0.0
        self._over, self._sock = threading.Event(), None
        if start:
            self.start()

    def start(self) -> None:
        threading.Thread(target=self._run, name="data of another computer", daemon=True).start()

    def _run(self) -> None:
        told = ""
        while not self._over.is_set():
            try:
                self._sock = socket.create_connection(self._where, timeout=SILENT_S)
                self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                threading.Thread(target=self._ping, args=(self._sock,), name="ping", daemon=True).start()
                self._take(self._sock)
            except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as error:
                self.why = f"What {self._where[0]} records does not come: {error}"
            finally:
                was, self.connected = self.connected, False
                if self._sock is not None:
                    self._sock.close()
                for s in self._series.values():
                    s.there = False
                self._series.clear()
                self.tried = True
            if self._failed is not None and not self._over.is_set():
                self._failed(self, was)
            elif not self._over.is_set() and (was or self.why != told):
                told = self.why
                self._said(f"{self.why}. pyRIS tries again.", "ERROR" if was else "WARN")
            self._over.wait(AGAIN_S)

    def _ping(self, sock) -> None:
        try:
            told, at = None, 0.0
            while not self._over.wait(0.05):
                if (wants := self._hub.wanted) != told or time.perf_counter() - at > (PING_S if self._times else 0):
                    told, at = wants, time.perf_counter()
                    _send(sock, {"ping": at, "wants": wants})
        except OSError:
            pass  # _take tells

    def _take(self, sock) -> None:
        while not self._over.is_set():
            words, raw = _receive(sock)
            if "place" in words:
                if words.get("program") == self._hub.program:
                    self.own = True
                    return self._over.set()
                self.place, self.why = foreign.words(words["place"]), ""
                self.connected = True
                self._said(f"{self.words()}: what it records can be used here.")
            elif "live" in words:
                self._live(words)
            elif "row" in words:
                self._row(words, raw)
            elif "pong" in words:
                self._times.append((time.perf_counter() - float(words["pong"])) / 2)
                self.network_s = sorted(self._times)[len(self._times) // 2]
            elif "names" in words:
                rate = float(words["rate"])
                channels = [{"name": foreign.words(n), **{k: foreign.words(a.get(k) or "") for k in ABOUT}} for n, a in zip(words["names"], words["about"])]
                if not channels or not 0 < rate <= 1e7:
                    raise ValueError("it has no traces")
                with self._ring_lock:
                    self.channels, self.rate = channels, rate
                    self._ring, self._at = np.full((max(1, min(round(SHOWN_S * min(rate, 1e5)), MOST_KEPT // len(channels))), len(channels)), np.nan, np.float32), 0
                self._begun()
            elif "first" in words and self.channels:
                block = np.frombuffer(raw, "<f4").reshape(-1, len(self.channels))
                first = int(words["first"])
                self._seen, self._seen_at = first + len(block), time.perf_counter()
                self._found(block, first, None if words["since"] is None else int(words["since"]))
                self._keep(block)

    def words(self) -> str:
        """The computer: Main (its name in the network)."""
        return f"{self.place} ({self._where[0]})" if self.place else self._where[0]

    def _live(self, words: dict) -> None:
        number, title = int(words["live"]), foreign.words(words["title"])
        if number not in self._series:
            self._series[number] = self._hub.far(title, str(words["kind"]), self.place or self._where[0])
        s = self._series[number]
        self._made.add(s)
        s.describe(Signal(s.title + foreign.words(name), foreign.words(what), foreign.words(unit)) for name, what, unit in words["signals"])

    def _row(self, words: dict, raw: bytes) -> None:
        if (s := self._series.get(int(words["row"]))) is not None:
            rows, now = np.frombuffer(raw, "<f4").reshape(-1, len(s.signals)), time.perf_counter()
            s.add(rows, None if words["age"] is None else now - self.network_s - np.array(words["age"], float), now)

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
        self._hub.drop(self._made)
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Others:
    """All computers whose data can be used here (traces.from): their names, with semicolons between them."""

    def __init__(self, names: str, port: int, begun, found, said, hub: Hub = own_hub):
        self._said, self._told = said, set()

        def taker(name, port):
            t = Taker(name, port, lambda: begun() if self.recorder is t else None, lambda *block: found(*block) if self.recorder is t else None, said, hub, self._failed, start=False)
            return t
        self.takers = [taker(name, p) for name in filter(None, map(str.strip, re.split(r"[;,]", str(names))))
                       for p in ((port,) if address(name, 0)[1] else range(port, port + PORTS))]
        for t in self.takers:
            t.start()

    @property
    def recorder(self) -> Taker | None:
        """The program with the auxiliary recorder; if there are several, the first one."""
        return next((t for t in list(self.takers) if t.channels), None)

    def of(self, name: str) -> list[Taker]:
        return [t for t in self.takers if t.name == name]

    def _failed(self, taker: Taker, was: bool) -> None:
        """Most of the ports of a computer have no program behind them: only a computer that gives nothing at all is told, once."""
        its = self.of(taker.name)
        if was:
            self._said(f"{taker.why}. pyRIS tries again.", "ERROR")
        elif taker.name not in self._told and all(t.tried for t in its) and not any(t.connected or t.own for t in its):
            self._said(f"{taker.why}. pyRIS tries again.", "WARN")
        else:
            return
        self._told.add(taker.name)

    def state(self) -> tuple[str, str]:
        """(status kind, words) for the settings."""
        good, bad = [], []
        for name in dict.fromkeys(t.name for t in self.takers):
            there = [t for t in self.of(name) if t.connected]
            good += [f"{t.words()}: the network takes {1000 * t.network_s:.2g} ms" for t in there[:1]]
            bad += [] if there else [f"No other program of {name} gives its data"] if any(t.own for t in self.of(name)) else [f"{name} does not answer. Is its data given there (Settings, Triggers), and does its firewall let the port through?"]
        return ("warning" if bad else "ok"), ". ".join([*bad, *good])

    def close(self) -> None:
        for t in self.takers:
            t.close()
