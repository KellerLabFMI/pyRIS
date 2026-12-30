"""Bonsai (bonsai-rx.org), through the messages of its package Bonsai.Osc: OSC over TCP. pyRIS is the server, Bonsai connects to it with CreateTcpClient.

    pyRIS -> Bonsai   /pyris/recording/start, name, stop, /pyris/trigger/<name>, /pyris/value/<source>/<name>
    Bonsai -> pyRIS   /bonsai/value/<name>, /bonsai/event/<name>, /bonsai/note

All messages: docs/bonsai.md. OSC knows no password, so only the computers that are named in the settings may connect. Whatever comes only becomes a trace or a line in a file.
What a slow Bonsai does not take is left out: of a value only the newest one waits, and nothing here waits for the network but the threads of the connection.

Tried with the TCP blocks of Bonsai.Osc 2.9.3 on one Linux computer (Mono, without Bonsai's window). Not yet with Bonsai on Windows, nor between two computers.
"""

from __future__ import annotations

import math
import socket
import threading
import time
from collections import deque

from ...engine.device import Wire
from ...engine.triggers import osc
from ...engine.triggers.outside import Came, Exchange

LOCAL = ("localhost", "127.0.0.1", "::1")
MOST_CLIENTS = 4
MOST_WAITING = 2000  # messages about recordings and triggers for one client
MOST_PER_S = 2000  # messages from one client: a quicker one has to wait, so that it does not take the time of a recording
AGAIN_S = 60.0  # a refused computer is told so often


class _Client:
    def __init__(self, sock, owner):
        self.sock, self._owner = sock, owner
        self._told: deque = deque(maxlen=MOST_WAITING)
        self._values: dict[str, tuple] = {}  # address -> (value, age, when it was laid here)
        self._new, self.over = threading.Event(), False
        self.left_out = 0

    def start(self) -> None:
        for work, name in ((self._send, "to Bonsai"), (self._receive, "from Bonsai")):
            threading.Thread(target=work, name=name, daemon=True).start()

    def tell(self, packet: bytes) -> None:
        if len(self._told) >= MOST_WAITING:
            self.left_out += 1
        self._told.append(packet)
        self._new.set()

    def show(self, address: str, value: float, age_s: float) -> None:
        self._values[address] = value, age_s, time.perf_counter()
        self._new.set()

    def _send(self) -> None:
        try:
            while not self.over:
                self._new.wait()
                self._new.clear()
                while (self._told or self._values) and not self.over:
                    for address in list(self._values):  # each in its turn, and what has happened before all of them
                        self._send_told()
                        value, age, laid = self._values.pop(address)
                        self.sock.sendall(osc.framed(osc.message(address, value, age + time.perf_counter() - laid)))
                    self._send_told()
        except OSError:
            pass
        finally:
            self.end()

    def _send_told(self) -> None:
        while self._told:
            self.sock.sendall(osc.framed(self._told.popleft()))

    def _get(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            piece = self.sock.recv(n - len(out))
            if not piece:
                raise ConnectionError
            out += piece
        return bytes(out)

    def _receive(self) -> None:
        since, n = time.perf_counter(), 0
        try:
            while not self.over:
                size, = osc.SIZE.unpack(self._get(osc.SIZE.size))
                if not 0 <= size <= osc.MOST_BYTES:
                    self._owner.said("What comes at the port for Bonsai is not OSC over TCP. The connection was ended.", "WARN")
                    return
                packet, at = self._get(size), time.perf_counter()
                n += self._owner.take(packet, at)
                if at - since > 1.0:
                    since, n = at, 0
                elif n >= MOST_PER_S:
                    self._owner.too_many()
                    time.sleep(max(0.0, since + 1.0 - time.perf_counter()))
                    since, n = time.perf_counter(), 0
        except OSError:
            pass
        finally:
            self.end()

    def end(self) -> None:
        if self.over:
            return
        self.over = True
        self._new.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
        self._owner.gone(self)


class Bonsai(Exchange):
    driver, title = "bonsai", "Bonsai"
    wiring = (Wire("bonsai.port", "Port for Bonsai", "number", start=True),)  # which computers may connect is private: Settings, Bonsai
    note = ("Bonsai connects to pyRIS with CreateTcpClient of its package Bonsai.Osc, so pyRIS has to be open first. It can only start what you have armed for it. "
            "It can not start a recording.")

    def __init__(self, cfg: dict, **more):
        super().__init__(cfg, **more)
        self.said = self._said
        self._clients: list[_Client] = []
        self._lock = threading.Lock()  # of the list of clients
        self._socket, self._closed = None, False
        self._refused: dict[str, float] = {}
        self._once: set[str] = set()

    @property
    def allowed(self) -> list[str]:
        """Without a name only this computer."""
        return [n for n in map(str.strip, str(self.cfg["bonsai"]["from"] or "").replace(",", ";").split(";")) if n] or ["localhost"]

    def open(self) -> str:
        port = int(self.cfg["bonsai"]["port"])
        only_here = all(n.lower() in LOCAL for n in self.allowed)
        try:
            self._socket = socket.create_server(("127.0.0.1" if only_here else "", port))
        except OSError as error:
            raise RuntimeError(f"port {port} for Bonsai cannot be opened: {error}. Is it used by another program? Choose another one in Settings, Bonsai") from error
        self.port = self._socket.getsockname()[1]
        return f"Bonsai can connect at port {self.port} from {', '.join(self.allowed)}"

    def start(self) -> None:
        threading.Thread(target=self._accept, name="wait for Bonsai", daemon=True).start()

    def _is_allowed(self, ip: str) -> bool:
        """The names are looked up each time: a computer can have got another number."""
        for name in self.allowed:
            try:
                if ip in {found[4][0] for found in socket.getaddrinfo(name, None, socket.AF_INET)}:
                    return True
            except OSError:
                continue  # not known in the network now
        return False

    def _accept(self) -> None:
        while not self._closed:
            try:
                sock, (ip, *_) = self._socket.accept()
            except OSError:
                if self._closed:
                    return
                time.sleep(0.1)
                continue
            if not self._is_allowed(ip) or len(self._clients) >= MOST_CLIENTS:
                sock.close()
                if time.monotonic() - self._refused.get(ip, -AGAIN_S) >= AGAIN_S:
                    self._refused[ip] = time.monotonic()
                    self.said("A computer that is not named in Settings, Bonsai, tried to connect. It was refused." if len(self._clients) < MOST_CLIENTS else
                              f"More than {MOST_CLIENTS} connections for Bonsai. The last one was refused.", "WARN")
                continue
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # a small message goes at once
            except OSError:  # it has gone again
                sock.close()
                continue
            client = _Client(sock, self)
            with self._lock:
                self._clients = [*self._clients, client]
            client.start()
            self.said("Bonsai is connected.")

    def gone(self, client) -> None:
        with self._lock:
            was, self._clients = self._clients, [c for c in self._clients if c is not client]
        if len(was) != len(self._clients) and not self._closed:
            self.said("Bonsai is not connected any more. No trigger comes from there. Its block does not connect again by itself: start the workflow anew.", "WARN")

    @property
    def connected(self) -> bool:
        return bool(self._clients)

    # ------------------------------------------------------------------ what comes
    def _say_once(self, words: str) -> None:
        if words not in self._once and len(self._once) < 20:
            self._once.add(words)
            self.said(words, "WARN")

    def too_many(self) -> None:
        self._say_once(f"Bonsai sends more than {MOST_PER_S} messages in a second. pyRIS takes no more than that, so they come later than they were sent.")

    def take(self, packet: bytes, at: float) -> int:
        """Returns the number of its messages."""
        try:
            messages = osc.read(packet)
        except ValueError as error:
            self._say_once(f"A message from Bonsai cannot be read: {error}.")
            return 1
        for address, values in messages:
            self._came(self._what(address, values, at))
        return max(1, len(messages))

    def _what(self, address: str, values: list, at: float) -> Came:
        cells = "from", address, osc.words(values)
        _, _, rest = address.partition("/bonsai/")
        kind, _, name = rest.partition("/") if address.startswith("/bonsai/") else ("", "", "")
        name = name.strip()
        if kind == "event" and name:
            return Came("event", name, 1.0, at, cells)
        if kind == "value" and name:
            number = next((float(v) for v in values if isinstance(v, (bool, int, float))), None)
            if number is not None:
                return Came("value", name, number if math.isfinite(number) else math.nan, at, cells)
            self._say_once(f"{address} from Bonsai has no number. It is only saved.")
        elif kind != "note":
            self._say_once(f"{address} from Bonsai is not known here. It is only saved.")
        return Came("note" if kind == "note" else "other", name, math.nan, at, cells)

    # ------------------------------------------------------------------ what goes
    def tell(self, address: str, *values) -> None:
        if clients := self._clients:
            packet = osc.message(address, *values)
            for c in clients:
                c.tell(packet)

    def show(self, address: str, value: float, age_s: float) -> None:
        for c in self._clients:
            c.show(address, value, age_s)

    def state(self) -> tuple[str, str]:
        clients = self._clients
        if not clients:
            return "idle", f"Bonsai is not connected. It can connect at port {self.port} from {', '.join(self.allowed)}"
        lost = sum(c.left_out for c in clients)
        return ("warning", f"Bonsai is connected, but does not keep up: {lost} messages were left out") if lost else ("ok", "Bonsai is connected")

    def close(self) -> None:
        self._closed = True
        if self._socket is not None:
            try:
                self._socket.shutdown(socket.SHUT_RDWR)  # on Linux only this ends the waiting for the next one
            except OSError:
                pass
            self._socket.close()
        for c in self._clients:
            c.end()
