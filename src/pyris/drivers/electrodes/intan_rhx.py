"""The recording and the stimulation/recording controllers of Intan (RHD, RHS), through RHX, Intan's own program.

RHX runs on the same computer, talks to the controller and hands the signals out over TCP. pyRIS tells it what to send and starts and stops it. It has two
sockets: one for commands in plain words, one for the samples:

  4 bytes 0x2ef07a08, then 128 times: number of the sample (32 bits) and 16 bits for each signal: port by port the electrodes that were asked for (each
  one's wide band, then its unfiltered signal), the analog inputs, then one word with all digital inputs

Names of the inputs:

  A1-1 to H1-128   the electrodes at the ports A to H. A1-1 is A-000 of RHX, so each number is one higher than there. 0.195 uV for 1
  A1-1dc           the same without a filter, only from a controller for stimulation. 19.23 mV for 1
  ADC1 to ADC8     ANALOG-IN-1 to 8, -10.24 to 10.24 V, 0.3125 mV for 1. Without the I/O expander there are 2
  TTL1 to TTL16    DIGITAL-IN-01 to 16

RHX adds nothing to the wide band except its notch filter, which pyRIS switches off. Its display filters are not in it.

Written after the source of RHX 3.5.2 (github.com/Intan-Technologies/Intan-RHX, GPL-3.0 or later, Copyright (c) 2020-2026 Intan Technologies;
tcpdataoutputthread.cpp, commandparser.cpp, tcpdisplay.cpp, tcpcommunicator.cpp), no code taken over. Not yet run with a real controller. RHX can also make signals
itself ("demonstration mode"): the whole way through TCP can be tried with that. CHECK with a real one:
  - the same signal recorded by RHX into its own file and by pyRIS: size, sign, order of the electrodes, analog and digital inputs
  - an hour with all electrodes at 30 kHz: no lost samples
  - Stop and Listen again; pyRIS ended in the Task Manager and started again; RHX closed while listening: a message, not a program that stands still
"""

from __future__ import annotations

import re
import socket
import time

import numpy as np

from ..counted import CountedBoard

MAGIC, FRAMES = 0x2EF07A08, 128  # each block begins with the first and has so many samples
BIT = {"amp": 0.195, "dc": 19.23, "adc": 0.3125e-3}  # uV, mV, V
ZERO = {"amp": 32768, "adc": 32768, "dc": 512}
PORTS = "ABCDEFGH"
ANSWER_S, NO_DATA_S = 10.0, 3.0  # RHX may be busy with its window
QUIET_S = 0.2  # so long without a sample: RHX has stopped
MEMORY = 16 << 20  # bytes that the system keeps for us
AT_ONCE = 900  # bytes of commands in one go: RHX takes what is there as whole commands, so they must not be cut in two on their way
OLD = "ControllerRecordUSB2"  # the USB interface board, before the controllers


class IntanRHX(CountedBoard):
    driver, title = "intan_rhx", "Intan controller through RHX"
    note = ("Start RHX first, choose the sampling rate there, and press Connect under Network, Remote TCP Control, Commands. A1-1 is the electrode that RHX calls A-000. "
            "RHX must not record or run when pyRIS connects.")
    digital = 16
    source, stream = "Intan RHX", "TCP"

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["intan"]
        self.control = self.data = None
        self._running = False
        self.sends = FRAMES

    # ------------------------------------------------------------------ commands
    def _connect(self, port: int, silent: str) -> socket.socket:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, MEMORY)
        s.settimeout(NO_DATA_S)
        try:
            s.connect((str(self.wish["address"]).strip(), port))
        except OSError:
            s.close()
            raise RuntimeError(silent) from None
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return s

    def _ask(self, what: str) -> str:
        """The value of a setting. RHX answers a wish that it refused with words before that."""
        self._send(f"get {what};")
        name, said, until = what.rsplit(".", 1)[-1], "", time.monotonic() + ANSWER_S
        while time.monotonic() < until:
            self.control.settimeout(max(0.01, until - time.monotonic()))
            try:
                part = self.control.recv(65536)
            except TimeoutError:
                break
            except OSError as error:
                raise RuntimeError(f"The connection to RHX failed: {error}") from None
            if not part:
                raise RuntimeError("RHX has closed the connection.")
            said += part.decode("latin-1")
            if m := re.search(rf"Return: (?:[\w.-]*\.)?{re.escape(name)} (.*)$", said, re.IGNORECASE | re.DOTALL):
                if before := said[:m.start()].strip():
                    raise RuntimeError(f"RHX says: {before}")
                return m[1].strip()
            if "Unrecognized" in said:
                raise RuntimeError(f"RHX says: {said.strip()} ({what})")
        raise RuntimeError(f"RHX does not answer (asked for {what}). It said: {said.strip() or 'nothing'}")

    def _send(self, words: str) -> None:
        try:
            self.control.sendall(words.encode("latin-1"))
        except OSError as error:
            raise RuntimeError(f"The connection to RHX failed: {error}") from None

    def _tell(self, *commands: str) -> None:
        """Commands without an answer. RHX only speaks if it refuses one; the question after them shows whether it did."""
        part = ""
        for c in (*commands, ""):
            if part and (not c or len(part) + len(c) > AT_ONCE):
                self._send(part)
                self._ask("RunMode")
                part = ""
            part += f"{c};" if c else ""

    # ------------------------------------------------------------------ opening
    def open(self) -> str:
        self.no_lfp()
        try:
            return self._open()
        except BaseException:
            self.close()
            raise

    def _open(self) -> str:
        self.control = self._connect(int(self.wish["command_port"]), "RHX does not answer. Start it, open Network, Remote TCP Control, and press Connect under Commands.")
        if (mode := self._ask("RunMode")) != "Stop":
            raise RuntimeError(f"RHX is already running ({mode}). Stop it there first: pyRIS does not end what somebody else has started.")
        self.type = self._ask("Type")
        rate = float(self._ask("SampleRateHertz"))
        if rate != self.rate:
            raise RuntimeError(f"RHX takes {rate:g} samples per second, and {self.rate:g} is entered. Change it in Settings; in RHX it is chosen when that starts.")
        self._found = {p: int(self._ask(f"{p}.NumberAmplifierChannels")) for p in (PORTS[:4] if self.type != "ControllerRecordUSB3" else PORTS)}
        self._check()
        self.label = f"{self.title} ({self.type})"
        if self._ask("Synthetic").lower() == "true":
            self.label += ", demonstration: RHX makes these signals itself"
        self.check_identity(self.label)
        self._set_up()
        self._choose()
        return self.label

    def _check(self) -> None:
        for c, (kind, where, number) in zip(self.cfg["channels"], self.inputs):
            if kind == "adc":
                if self.type == OLD:
                    raise RuntimeError(f"Channel {c['name']}: the analog inputs of the old USB interface board (0 to 3.3 V, all 16 bits) do not fit into the file.")
                continue
            port = where[0] if len(where) == 2 and where[1] == "1" else ""
            if number > self._found.get(port, 0):
                there = ", ".join(f"{p}1-1 to {p}1-{n}" for p, n in self._found.items() if n) or "none"
                raise RuntimeError(f"Channel {c['name']}: there is no electrode {c['input']}. RHX has found: {there}. If a headstage is missing, press Rescan Ports there.")
            if kind == "dc" and self.type != "ControllerStimRecord":
                raise RuntimeError(f"Channel {c['name']}: only a controller for stimulation (RHS) has the unfiltered signal (dc).")

    def _set_up(self) -> None:
        e = self.cfg["electrodes"]
        dsp = float(e["dsp_hz"])
        self._tell("set NotchFilterFreqHertz None", "set TCPNumberDataBlocksPerWrite 1",
                   f"set DesiredLowerBandwidthHertz {float(e['low_hz']):.4f}", f"set DesiredUpperBandwidthHertz {float(e['high_hz']):.1f}",
                   *([f"set DesiredDSPCutoffFreqHertz {dsp:.4f}"] if dsp else []), f"set DSPEnabled {dsp > 0}")
        self._tell("execute UploadBandwidthSettings")
        self.band = tuple(float(self._ask(f"Actual{k}BandwidthHertz")) for k in ("Lower", "Upper"))
        self.dsp = float(self._ask("ActualDSPCutoffFreqHertz")) if dsp else 0.0

    def _name(self, kind: str, where: str, number: int) -> str:
        return f"ANALOG-IN-{number}" if kind == "adc" else f"{where[0]}-{number - 1:03d}"

    def _choose(self) -> None:
        """What RHX sends, and where each of our channels is in it."""
        self._tell("execute ClearAllDataOutputs")
        order, output = [], {"amp": "TCPDataOutputEnabled", "dc": "TCPDataOutputEnabledDC", "adc": "TCPDataOutputEnabled"}
        for kind, where, number in sorted(set(self.inputs), key=lambda i: (i[0] == "adc", i[1], i[2], i[0] == "dc")):
            name = self._name(kind, where, number)
            if kind != "adc" and (ref := self._ask(f"{name}.Reference")).lower() != "hardware":
                raise RuntimeError(f"RHX takes a reference ({ref}) off the electrode {name}. Set it to Hardware there, so that the file has what the headstage gives; "
                                   "pyRIS has a reference of its own for the display.")
            order.append((kind, where, number))
            self._tell(f"set {name}.{output[kind]} True")
        self._tell(f"set DIGITAL-IN-{'00' if self.type == OLD else '01'}.TCPDataOutputEnabled True")  # one of them brings the word with all
        self._columns = np.array([order.index(i) for i in self.inputs] + [len(order)])
        self._zero = np.array([ZERO[kind] for kind, _, _ in self.inputs], np.int32)
        self._sign = np.array([-1 if kind == "dc" else 1 for kind, _, _ in self.inputs], np.int32)
        self._block = np.dtype([("magic", "<u4"), ("rows", [("at", "<u4"), ("values", "<u2", (len(order) + 1,))], (FRAMES,))])
        status = "TCPWaveformDataSocket.Status"
        if self._ask(status) == "Connected":
            raise RuntimeError("Another program already gets the samples of RHX.")
        # listens again by itself after pyRIS has gone
        self._tell("set TCPCommandSocket.StatusOnClientDisconnect Pending", "set TCPWaveformDataSocket.StatusOnClientDisconnect Pending", f"set {status} Pending")
        self.data = self._connect(int(self.wish["data_port"]), f"RHX does not hand out its samples at port {self.wish['data_port']}. Look under Network, Remote TCP Control, "
                                  "Data Output.")
        until = time.monotonic() + ANSWER_S
        while self._ask(status) != "Connected":
            if time.monotonic() > until:
                raise RuntimeError("RHX does not take the connection for the samples.")
            time.sleep(0.05)

    def about(self) -> dict:
        return {"headstages": [f"port {p}: {n} electrodes" for p, n in self._found.items() if n], "electrodes": {f"{p}1": n for p, n in self._found.items() if n},
                "low_hz": self.band[0], "high_hz": self.band[1], "dsp_hz": self.dsp}

    def per_bit(self, channel) -> float:
        return BIT[self.inputs[[c["name"] for c in self.cfg["channels"]].index(channel["name"])][0]]

    # ------------------------------------------------------------------ samples
    def _empty(self) -> None:
        """Throw away what is still on its way, until nothing comes any more."""
        self.data.settimeout(QUIET_S)
        until = time.monotonic() + NO_DATA_S
        try:
            while self.data.recv(1 << 20) and time.monotonic() < until:
                pass
        except TimeoutError:
            pass
        except OSError as error:
            raise RuntimeError(f"The connection to RHX failed: {error}") from None

    def start(self) -> None:
        self._empty()
        self._running = True
        self._send("set RunMode Run;")
        self.begin(first=None)

    def _blocks(self, n: int) -> np.ndarray:
        raw = bytearray(n * self._block.itemsize)
        view, k = memoryview(raw), 0
        self.data.settimeout(NO_DATA_S)
        while k < len(raw):
            try:
                got = self.data.recv_into(view[k:])
            except TimeoutError:
                raise RuntimeError("No samples come from RHX any more. Was it stopped there?") from None
            except OSError as error:
                raise RuntimeError(f"The connection to RHX failed: {error}") from None
            if not got:
                raise RuntimeError("RHX has closed the connection.")
            k += got
        blocks = np.frombuffer(raw, self._block)
        if (blocks["magic"] != MAGIC).any():
            raise RuntimeError("What RHX sends is not built as expected. Was a signal added or taken away there while pyRIS was listening?")
        return blocks

    def read(self) -> np.ndarray:
        rows = self._blocks(max(1, self.due(self.now() - self._taken) // FRAMES))["rows"].reshape(-1)
        chosen = rows["values"][:, self._columns]
        out = np.empty(chosen.shape, np.int16)
        out[:, :-1] = np.clip((chosen[:, :-1].astype(np.int32) - self._zero) * self._sign, -32767, 32767)
        out[:, -1] = chosen[:, -1].view(np.int16)
        return self.in_order(rows["at"].astype(np.int64), out)

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self.ended()
        self._send("set RunMode Stop;")
        self._empty()  # RHX waits until its samples are taken, and answers only after that

    def close(self) -> None:
        try:
            self.stop()
            if self.data is not None:
                self._tell("execute ClearAllDataOutputs")
        finally:
            control, data, self.control, self.data = self.control, self.data, None, None
            for s in (data, control):
                if s is not None:
                    s.close()
