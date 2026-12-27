"""SpikeGadgets: the Main Control Unit (MCU) with a headstage of Intan chips at its cable, and the Environmental Control Unit (ECU) if one is connected to it.

pyRIS talks to the MCU itself, over Ethernet. Trodes, the maker's program, is not needed and has to be closed. One packet comes for each sample:

  0x55, one byte with the digital inputs of the MCU, 32 bytes of the ECU if there is one, others of the headstage (its motion sensors), number of the sample
  (32 bits), then the electrodes with 16 bits each: the first of every group of 32, the second of every group, and so on

Names of the inputs, all on the clock of the headstage:

  H1-1 to H1-1024   the electrodes. H1-1 is hardware channel 0 of Trodes. 0.195 uV for 1, as the chips give it (a spike goes down)
  TTL1 to TTL6      digital inputs 1 to 6 of the MCU; TTL7 and TTL8 are its sockets Aux 1 and Aux 2
  TTL9 to TTL16     digital inputs 1 to 8 of the ECU
  ADC1 to ADC8      analog inputs of the ECU, -10 to 10 V. The maker does not publish how many volts 1 is, so it has to be measured and entered

The headstage keeps the settings that Trodes gave it (sampling rate, automatic settling, sensors). pyRIS reads them and changes none.

Follows Trodes 2.8.5 (bitbucket.org/mkarlsso/trodes; ethernetSourceThread.cpp, abstractTrodesSource.cpp, hardwaresettings.h, configuration.cpp, DeviceProfiles.xml;
GPL-3.0 or later, Copyright (C) 2012 Mattias Karlsson), written new in Python. Not yet run with a real one. CHECK there:
  - the same signal recorded with Trodes and with pyRIS: size, sign, and the order of the electrodes, with a known signal at one of them
  - the start trigger at digital input 1 of the MCU is TTL1; a pulse at input 1 of the ECU is TTL9
  - a known voltage at an analog input of the ECU, for the number that has to be entered
  - an hour without lost samples, with the network card set as the maker says
  - the headstage unplugged while listening, and the network cable: a message, not a program that stands still
  - Stop and Listen again; the program ended in the Task Manager and started again; Trodes afterwards

Not possible: headstages with Neuropixels probes, the USB socket of the MCU, loggers without a cable. Left out: impedances (Trodes only takes the first electrode
out of the data, and it is not known where the others are then), and current through the electrodes.
"""

from __future__ import annotations

import errno
import select
import socket
import struct
import time
from dataclasses import dataclass

import numpy as np

from ...engine.device import Wire
from ..counted import LONGEST_GAP_S, CountedBoard

ADDRESS = "192.168.0.254"  # of the MCU, as it is delivered
CONTROL, DATA = 8100, 8200  # ports
START, STOP, START_ECU, HEADSTAGE, CONTROLLER = 0x61, 0x62, 0x64, 0x81, 0x83  # commands; the last two are also the first byte of the answers
SYNC, SILENT = 0x55, 0x40  # first byte of a packet; in the second one: the headstage does not answer
ECU_BYTES, ECU_ANALOG = 32, 10  # of a packet; where its analog inputs begin
GROUP = 32  # electrodes
BIT = 0.195  # uV
RATES = (20000, 30000)
ANSWER_S, NO_DATA_S = 1.5, 3.0
SILENT_S = 1.0  # so long after its last sign the headstage counts as not answering, so that a loose contact is told once and not again and again
MEMORY = 64 << 20  # bytes that Windows keeps for us, about 1 s of 1024 electrodes: the program may stand still that long
BIGGEST = 9000  # bytes of a packet
LOOK = 50  # packets, to see what is in them
INTAN = ((300, 310), (400, 410), (1200, 1210), (1500, 1510), (2300, 2310), (3100, 3110), (3500, 3510))  # types of headstages with these chips
PROBES = ((1800, 1810), (3800, 3810), (3900, 3910), (4000, 4410))  # and with Neuropixels
DOCKS = (1700, 1799)  # control units that only read out loggers


def within(number: int, ranges) -> bool:
    return any(a <= number <= b for a, b in ranges)


@dataclass(frozen=True)
class Headstage:
    type: int
    serial: int
    version: str
    electrodes: int
    rate: int
    settles: bool  # connects the electrodes to ground by itself when many are at the end of their range

    @classmethod
    def of(cls, answer: bytes) -> Headstage:
        kind, serial, minor, major, electrodes = struct.unpack_from("<HHBBH", answer, 1)
        return cls(kind, serial, f"{major}.{minor}", electrodes, struct.unpack_from("<H", answer, 20)[0], bool(answer[11] & 1))


@dataclass(frozen=True)
class Controller:
    model: int
    serial: int
    version: str
    ecu: bool

    @classmethod
    def of(cls, answer: bytes) -> Controller:
        model, serial, minor, major = struct.unpack_from("<HHBB", answer, 1)
        return cls(model, serial, f"{major}.{minor}", bool(answer[11] & 1))


def column(number: int, electrodes: int) -> int:
    """Where electrode `number` (from 1) is among those of a packet."""
    group, k = divmod(number - 1, GROUP)
    return k * (electrodes // GROUP) + group


class SpikeGadgets(CountedBoard):
    driver, title = "spikegadgets", "SpikeGadgets Main Control Unit"
    note = ("The Main Control Unit needs a network card of its own, with the address 192.168.0.2. Set the sampling rate of the headstage in Trodes, then close "
            "Trodes. After the first connection, the button Usual channels on the page Channels enters all electrodes of the headstage.")
    channels = tuple({"name": f"CH{k}", "input": f"H1-{k}", "units": "uV"} for k in range(1, GROUP + 1))  # every headstage has these
    digital = 16
    source, stream = "SpikeGadgets", "Headstage"
    wiring = (Wire("spikegadgets.adc_bit_v", "Volts for 1 at the analog inputs of the ECU", "number", needed=False,
                   hint="Only to record its analog inputs. Not published: measure a known voltage"),)

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["spikegadgets"]
        self.control = self.data = None
        self.headstage: Headstage | None = None
        self.controller: Controller | None = None
        self._running = False
        self._told: list[str] = []

    # ------------------------------------------------------------------ opening
    def open(self) -> str:
        for c, (kind, headstage, _) in zip(self.cfg["channels"], self.inputs):
            if kind not in ("amp", "adc") or kind == "amp" and headstage != "H1":
                raise RuntimeError(f"Channel {c['name']}: {c['input']} is no input of SpikeGadgets hardware. They are H1-1, H1-2 and so on, and ADC1 to ADC8.")
        self._connect()
        self._send(STOP)  # it may still be sending, to a program that was ended
        self.controller = Controller.of(self._ask(CONTROLLER, 17, "The Main Control Unit does not answer. Is it on, is its network cable in, and has the network "
                                                  f"card the address 192.168.0.2? The unit is looked for at {self._address}."))
        c = self.controller
        if within(c.model, (DOCKS,)):
            raise RuntimeError("This is a Logger Dock. It only reads out loggers and gives no signal while they record.")
        self.headstage = h = Headstage.of(self._ask(HEADSTAGE, 27, "The Main Control Unit has no headstage, or it does not answer."))
        self.label = f"{self.title} {c.serial}, version {c.version}"
        self.check_identity(self.label)
        self._check()
        self._look()
        self._told = [f"H1: {h.electrodes} electrodes, type {h.type}, serial number {h.serial}, version {h.version}",
                      "with an Environmental Control Unit" if c.ecu else "without an Environmental Control Unit"]
        if h.settles:
            self._told.append("automatic settling is on: the headstage itself cuts out large artefacts")
        if (got := self.data.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)) < MEMORY // 8:
            self._told.append(f"this computer keeps only {got // 1024} kB of the network for the program: samples may get lost")
        return self.label

    def _connect(self) -> None:
        self._address = str(self.wish["address"]).strip() or ADDRESS
        try:
            self.control = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.data = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.data.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.data.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, MEMORY)
            self.data.bind(("", DATA))  # not only at one network card: Windows would then not tell that Trodes has the port. See _look for who may send
            self.data.setblocking(False)
        except OSError as error:
            if error.errno in (errno.EADDRINUSE, errno.EACCES):
                raise RuntimeError(f"Another program gets the data of the Main Control Unit (port {DATA}). Close Trodes.") from None
            raise RuntimeError(f"The network of this computer cannot be used: {error}") from None

    def _send(self, *command: int) -> None:
        try:
            self.control.sendto(bytes(command), (self._address, CONTROL))
        except OSError as error:
            raise RuntimeError(f"The Main Control Unit cannot be reached at {self._address}: {error}") from None

    def _ask(self, command: int, size: int, silent: str) -> bytes:
        for _ in range(2):
            self._send(command)
            until = time.monotonic() + ANSWER_S
            while (left := until - time.monotonic()) > 0:
                self.control.settimeout(left)
                try:
                    answer, sender = self.control.recvfrom(BIGGEST)
                except TimeoutError:
                    break
                except ConnectionError:  # Windows tells so that nobody listens there; the unit may still be starting
                    time.sleep(0.05)
                    continue
                if sender[0] == self._address and len(answer) >= size and answer[0] == command:  # the others only say that a command has arrived
                    return answer
        raise RuntimeError(silent)

    def _check(self) -> None:
        h = self.headstage
        if within(h.type, PROBES):
            raise RuntimeError(f"The headstage (type {h.type}) is one for Neuropixels probes. pyRIS does not read these at a SpikeGadgets unit.")
        if not within(h.type, INTAN):
            raise RuntimeError(f"The headstage is of the type {h.type}, which pyRIS does not know. What its numbers mean would be a guess.")
        if h.electrodes < 1 or h.electrodes % GROUP:
            raise RuntimeError(f"The headstage says that it has {h.electrodes} electrodes. Always a multiple of {GROUP} is expected.")
        if h.rate not in RATES:
            raise RuntimeError(f"The headstage takes {h.rate} samples per second. pyRIS records with {' or '.join(map(str, RATES))}. Set it in Trodes.")
        if h.rate != self.rate:
            raise RuntimeError(f"The headstage takes {h.rate} samples per second, and {self.rate:g} is entered. Change it in Settings, or in the headstage with "
                               "Trodes.")
        for c, (kind, _, number) in zip(self.cfg["channels"], self.inputs):
            if kind == "amp" and number > h.electrodes:
                raise RuntimeError(f"Channel {c['name']}: there is no electrode {c['input']}. The headstage has {h.electrodes}.")
            if kind == "adc" and not self.controller.ecu:
                raise RuntimeError(f"Channel {c['name']}: analog inputs are those of the Environmental Control Unit, and none is connected.")
            if kind == "adc" and not self.wish["adc_bit_v"]:
                raise RuntimeError(f"Channel {c['name']}: the volts for 1 at the analog inputs of the Environmental Control Unit are not entered. The maker does "
                                   "not publish them: measure a known voltage.")

    def _look(self) -> None:
        """How long is a packet, and is everything where it should be? Told by the packets, because the headstage may add bytes of its own.
        From here on the system lets only packets of the unit through: nothing else in the network can get into a recording."""
        self._go()
        packets, until = [], time.monotonic() + NO_DATA_S
        try:
            while len(packets) < LOOK:
                if time.monotonic() > until:
                    raise RuntimeError("The Main Control Unit answers, but no data come. The firewall of this computer may hold them back: it has to let "
                                       f"pyRIS receive at the port {DATA}.")
                try:
                    packet, sender = self.data.recvfrom(BIGGEST + 1)
                except BlockingIOError:
                    select.select([self.data], [], [], 0.1)
                    continue
                if sender[0] == self._address:
                    if not packets:
                        self.data.connect(sender)
                    packets.append(packet)
        finally:
            self._halt()
        size = len(packets[-1])
        first = size - 4 - 2 * self.headstage.electrodes
        least = 2 + ECU_BYTES * self.controller.ecu
        good = [p for p in packets if len(p) == size and p[0] == SYNC]
        at = [struct.unpack_from("<I", p, first)[0] for p in good] if first >= least else []
        if size % 2 or len(at) < 0.8 * LOOK or np.mean(np.diff(np.array(at, np.int64)) == 1) < 0.8:
            raise RuntimeError(f"The packets of the Main Control Unit ({size} bytes) are not built as expected for {self.headstage.electrodes} electrodes "
                               f"{'with' if self.controller.ecu else 'without'} an Environmental Control Unit.")
        self._size, self._number = size, first
        n = self.headstage.electrodes
        self._columns = np.array([(ECU_ANALOG + 2 * (number - 1)) // 2 if kind == "adc" else (first + 4) // 2 + column(number, n)
                                  for kind, _, number in self.inputs])  # among the words of 16 bits of a packet

    def per_bit(self, channel) -> float:
        return float(self.wish["adc_bit_v"]) if channel["units"] == "V" else BIT

    def about(self) -> dict:
        """The band of the amplifiers is not told by the headstage."""
        return {"headstages": self._told, "electrodes": {"H1": self.headstage.electrodes}}

    # ------------------------------------------------------------------ samples
    def _empty(self) -> None:
        """Throw away what is still there from before."""
        try:
            while True:
                self.data.recv(BIGGEST + 1)
        except OSError:
            pass

    def _go(self) -> None:
        self._empty()
        self._running = True
        self._send(START_ECU if self.controller.ecu else START, 1)

    def _halt(self) -> None:
        self._running = False
        self._send(STOP)

    def start(self) -> None:
        most = max(self.block, self.due(1 << 30))
        self._raw = np.zeros((most, self._size + 2), np.uint8)  # 2 more, so that a longer packet is noticed
        self._rows = [memoryview(row) for row in self._raw]
        self._good, self._flag, self.silent = time.monotonic(), -np.inf, False
        self._go()
        self.begin(first=None)

    def _packets(self, n: int) -> np.ndarray:
        """So many packets of the right length [packets x bytes]."""
        k, take, rows, size = 0, self.data.recv_into, self._rows, self._size
        while k < n:
            try:
                if take(rows[k]) == size:
                    k += 1
                    continue
            except BlockingIOError:
                select.select([self.data], [], [], 0.05)
            except OSError as error:  # Windows: longer than the row
                if getattr(error, "winerror", None) != 10040:
                    raise RuntimeError(f"The network of the Main Control Unit failed: {error}") from None
            if time.monotonic() - self._good > NO_DATA_S:
                raise RuntimeError("No data come from the Main Control Unit any more.")
        return self._raw[:n]

    def read(self) -> np.ndarray:
        while True:
            raw = self._packets(self.due(self.now() - self._taken))
            at = raw[:, self._number:self._number + 4].copy().view("<u4")[:, 0].astype(np.int64)
            keep = self._in_order(raw[:, 0], at)
            if keep.any():
                break
            if time.monotonic() - self._good > NO_DATA_S:
                raise RuntimeError("What comes from the Main Control Unit makes no sense any more: the packets are not numbered in their order.")
        self._good = time.monotonic()
        if not keep.all():
            raw, at = raw[keep], at[keep]
        words = raw.view("<i2")
        out = np.empty((len(raw), len(self.inputs) + 1), np.int16)
        out[:, :-1] = words[:, self._columns]
        lines = raw[:, 1].astype(np.uint16)
        if self.controller.ecu:
            lines |= raw[:, 2].astype(np.uint16) << 8
        out[:, -1] = lines.view(np.int16)
        if (raw[:, 1] & SILENT).any():  # the unit goes on numbering samples, but what is in them is not measured
            self._flag = self._good
        self.silent = self._good - self._flag < SILENT_S
        return self.in_order(at, out)

    def _in_order(self, first: np.ndarray, at: np.ndarray) -> np.ndarray:
        """Which packets to keep. A damaged one is left out and then counts as lost: it must not end a recording."""
        good = first == SYNC
        begin = self._next if self._next is not None else int(at[np.argmax(good)])
        ahead = np.where(good, (at - begin) % (1 << 32), -1)
        ahead[ahead >= LONGEST_GAP_S * self.rate] = -1
        before = np.maximum.accumulate(np.concatenate([[-1], ahead[:-1]]))
        return ahead > before

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if not self._running:
            return
        self.ended()
        self._halt()

    def close(self) -> None:
        try:
            self.stop()
        finally:
            for s in (self.control, self.data):
                if s is not None:
                    s.close()
            self.control = self.data = None
