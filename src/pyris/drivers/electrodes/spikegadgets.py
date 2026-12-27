"""SpikeGadgets: the Main Control Unit (MCU) with a headstage of Intan chips at its cable, and the Environmental Control Unit (ECU) if one is connected to it.

pyRIS talks to the MCU itself, over Ethernet. Trodes, the maker's program, is not needed and has to be closed. One packet comes for each sample:

  0x55, one byte with the digital inputs of the MCU, 32 bytes of the ECU if there is one, others of the headstage (its motion sensors), number of the sample
  (32 bits), then the electrodes with 16 bits each: the first of every group of 32, the second of every group, and so on

Names of the inputs, all on the clock of the headstage:

  H1-1 to H1-1024   the electrodes. H1-1 is hardware channel 0 of Trodes. 0.195 uV for 1, as the chips give it (a spike goes down)
  TTL1 to TTL6      digital inputs 1 to 6 of the MCU; TTL7 and TTL8 are its sockets Aux 1 and Aux 2
  TTL9 to TTL16     digital inputs 1 to 8 of the ECU
  ADC1 to ADC8      analog inputs of the ECU, -10 to 10 V. The maker does not publish how many volts 1 is, so it has to be measured and entered
  DIN9 to DIN32     digital inputs 9 to 32 of the ECU, each a channel of its own with 0 and 1
  ACCX, GYROX, MAGX and the same with Y and Z: motion sensors of the headstage, if they are on. A new value comes about 500 times per second and stays until the
                    next one. The maker gives no unit for the magnetometer
  P1-1 to P3-384    channels of up to three Neuropixels probes (1.0, 2.0) at their headstage, as Trodes has set them; P1-1lfp the LFP band of a 1.0. The gains are
                    counted in, the calibration files of imec are not. With a Pixie384 or Kodama, which have the chip of a 1.0 and other electrodes at it,
                    P1-1 to P1-384 are the channels of the chip

The headstage keeps the settings that Trodes gave it (sampling rate, automatic settling, sensors). pyRIS reads them and changes none.

Follows Trodes 2.8.5 (bitbucket.org/mkarlsso/trodes; ethernetSourceThread.cpp, abstractTrodesSource.cpp, hardwaresettings.h, configuration.cpp, DeviceProfiles.xml;
GPL-3.0 or later, Copyright (C) 2012 Mattias Karlsson), written new in Python. Not yet run with a real one. CHECK there:
  - the same signal recorded with Trodes and with pyRIS: size, sign, and the order of the electrodes, with a known signal at one of them
  - the start trigger at digital input 1 of the MCU is TTL1; a pulse at input 1 of the ECU is TTL9
  - a known voltage at an analog input of the ECU, for the number that has to be entered
  - an hour without lost samples, with the network card set as the maker says
  - the headstage unplugged while listening, and the network cable: a message, not a program that stands still
  - data come although pyRIS listens only at the network card of the unit: it has to send to the address from which it was asked
  - Trodes opened before pyRIS: the message names it. Trodes opened while pyRIS listens: its first command stops the unit, whoever has the port
  - Stop and Listen again; the program ended in the Task Manager and started again; Trodes afterwards

  - impedances: resistors of known size at the first and at another electrode. Trodes looks for the sine always at the place of the first electrode; pyRIS looks there
    and at the place of the electrode itself, and takes the larger one
  - Neuropixels probes: the order of the channels, the size of both bands, and which electrode each channel is
  - Pixie384, Kodama: a known signal at some electrodes, against the map of the maker's board
  - current, first with a resistor on an oscilloscope: its size at the smallest and the largest step, which phase comes first, each time, Stop in the middle of a
    train, the network cable pulled out in a train, the program ended in the Task Manager in a train (the unit plays a train to its end by itself), and that what is
    armed runs again after a Stop

Current: for each site one pattern in the unit, a train of equal pulses that ends by itself. Trodes puts bits into the samples of an electrode that gives current
(it is on, how many steps), so pyRIS sees every pulse; the samples of these electrodes are then no voltage. Loggers without a cable give no signal while they record;
their recordings are opened in the data viewer.
"""

from __future__ import annotations

import errno
import select
import socket
import struct
import time

import numpy as np

from ...engine.device import Wire
from ...engine.ephys.settings import input_of
from .. import rhd2000, udp_ports
from ..counted import LONGEST_GAP_S, CountedBoard
from ..spikegadgets import (CLEAR, CONTROLLER, DOCKS, GROUP, HEADSTAGE, IMPEDANCE, INTAN, PLACES, PROBE_1, PROBE_2, PROBE_2_INFO, PROBE_CHANNELS,
                            RUN_GROUP, SENSOR_BYTES, SENSORS, SLOTS, START, START_ECU, STIMULATES, STOP, STOP_SLOT, Controller, Headstage, Probe, action, column,
                            common_step, pattern, probe_column, stim_settings, summed, within)

ADDRESS = "192.168.0.254"  # of the MCU, as it is delivered
CONTROL, DATA = 8100, 8200  # ports
SYNC, SILENT = 0x55, 0x40  # first byte of a packet; in the second one: the headstage does not answer
ECU_AT, ECU_BYTES, ECU_ANALOG = 2, 32, 10  # its digital inputs begin at the first, its analog inputs at the last of these; its bytes of a packet
BIT = 0.195  # uV
RATES = (20000, 30000)
ANSWER_S, NO_DATA_S = 1.5, 3.0
SILENT_S = 1.0  # so long after its last sign the headstage counts as not answering, so that a loose contact is told once and not again and again
MEMORY = 64 << 20  # bytes that Windows keeps for us, about 1 s of 1024 electrodes: the program may stand still that long
BIGGEST = 9000  # bytes of a packet
LOOK = 50  # packets, to see what is in them
LFP_BYTES, LFP_PARTS = 64, 12  # of a probe 1.0 in a packet; so many packets have all its channels
TEST_HZ, TEST_PERIODS, SETTLE_S = 1000, 100, 0.1  # impedances: the unit has only this frequency; the time after a command is that of Trodes
MOST_TESTS = 150  # electrodes: more would take longer than the program waits
STIM_MODE, CURRENT_ON = 1, 2  # bits in the sample of an electrode that gives current: its number is then no voltage


class SpikeGadgets(CountedBoard):
    driver, title = "spikegadgets", "SpikeGadgets Main Control Unit"
    note = ("The Main Control Unit needs a network card of its own, with the address 192.168.0.2. Set the sampling rate of the headstage in Trodes, then close "
            "Trodes. After the first connection, the button Usual channels on the page Channels enters all electrodes of the headstage.")
    channels = tuple({"name": f"CH{k}", "input": f"H1-{k}", "units": "uV"} for k in range(1, GROUP + 1))  # every headstage has these
    digital, can_measure, can_stimulate = 16, True, True
    finds_shunts = False
    source, stream = "SpikeGadgets", "Headstage"
    ethernet = True
    wiring = (Wire("spikegadgets.adc_bit_v", "Volts for 1 at the analog inputs of the ECU", "number", needed=False,
                   hint="Only to record its analog inputs. Not published: measure a known voltage"),)

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["spikegadgets"]
        self.control = self.data = None
        self.headstage: Headstage | None = None
        self.controller: Controller | None = None
        self.probes: list[Probe] = []
        self._running = False
        self._used = SLOTS  # memories for a train that may have one. At first all: what Trodes has left there would start together with ours
        self._told: list[str] = []
        self._sites: list[tuple[int, ...]] = []  # columns of the electrodes of each site that is loaded
        self._stimulates = self._enabled = False  # is there a stimulator; is it on

    # ------------------------------------------------------------------ opening
    def open(self) -> str:
        for c, (kind, headstage, number) in zip(self.cfg["channels"], self.inputs):
            if kind == "dc" or kind in ("amp", "lfp") and headstage not in ("H1", "P1", "P2", "P3") or kind == "lfp" and headstage == "H1" or \
                    kind == "adc" and number > self.analog:
                raise RuntimeError(f"Channel {c['name']}: {c['input']} is no input of SpikeGadgets hardware. They are H1-1, H1-2 and so on, or P1-1 to P3-384 of "
                                   "Neuropixels probes; ADC1 to ADC8, DIN9 to DIN32, and ACCX, GYROX, MAGX (Y, Z).")
        self._connect()
        self._send(STOP)  # it may still be sending, to a program that was ended
        self.controller = Controller.of(self._ask(CONTROLLER, 17, "The Main Control Unit does not answer. Is it on, is its network cable in, and has the network "
                                                  f"card the address 192.168.0.2? The unit is looked for at {self._address}, from the address "
                                                  f"{self._own} of this computer." if self.ethernet else
                                                  "The Main Control Unit does not answer over USB. Is it on?"))
        c = self.controller
        if within(c.model, (DOCKS,)):
            raise RuntimeError("This is a Logger Dock. It only reads out loggers and gives no signal while they record.")
        self.headstage = h = Headstage.of(self._ask(HEADSTAGE, 27, "The Main Control Unit has no headstage, or it does not answer."))
        self.label = f"{self.title} {c.serial}, version {c.version}"
        self.check_identity(self.label)
        self._check()
        if h.measures:  # a program that was ended during a measurement has left it on
            self._send(IMPEDANCE, 0, 0, 0, 0)
        self._stimulates = within(h.type, STIMULATES)
        self.halt()  # likewise
        self._look()
        self._told = [f"H1: {h.electrodes} electrodes, type {h.type}, serial number {h.serial}, version {h.version}",
                      "with an Environmental Control Unit" if c.ecu else "without an Environmental Control Unit"]
        self._told += [f"P{k}: Neuropixels {p.generation}.0" + f", serial number {p.serial}, gains {p.ap_gain} and {p.lfp_gain} (LFP)" * bool(p.serial)
                       for k, p in enumerate(self.probes, 1)]
        if h.settles:
            self._told.append("automatic settling is on: the headstage itself cuts out large artefacts")
        self._told += self._warnings()
        return self.label

    def _warnings(self) -> list[str]:
        got = self.data.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
        return [f"this computer keeps only {got // 1024} kB of the network for the program: samples may get lost"] if got < MEMORY // 8 else []

    def _connect(self) -> None:
        self._address = str(self.wish["address"]).strip() or ADDRESS
        try:
            self._own = udp_ports.own_address(self._address, CONTROL)
            if program := udp_ports.program_at(self._own, DATA):  # only now, never while data come
                raise RuntimeError(f"Another program gets the data of the Main Control Unit (port {DATA}): {program}. Close it.")
            self.control = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.data = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.data.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.data.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, MEMORY)
            self.data.bind((self._own, DATA))  # only the network card of the unit. See _first_packets for who may send
            self.data.setblocking(False)
        except OSError as error:
            if error.errno in (errno.EADDRINUSE, errno.EACCES):
                raise RuntimeError(f"Another program gets the data of the Main Control Unit (port {DATA}). Close Trodes.") from None
            raise RuntimeError(f"The network of this computer cannot be used: {error}") from None

    def _send(self, *command: int) -> None:
        self._write(bytes(command))

    def _write(self, command: bytes) -> None:
        try:
            self.control.sendto(command, (self._address, CONTROL))
        except OSError as error:
            raise RuntimeError(f"The Main Control Unit cannot be reached at {self._address}: {error}") from None

    def _ask(self, command: int, size: int, silent: str, *more: int) -> bytes:
        for _ in range(2):
            self._send(command, *more)
            if (answer := self._answer(command, size)) is not None:
                return answer
        raise RuntimeError(silent)

    def _answer(self, command: int, size: int) -> bytes | None:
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
        return None

    def _find_probes(self) -> list[Probe]:
        """As Trodes has set them. pyRIS changes nothing in a probe."""
        found, generation = [], self.headstage.generation
        for place in range(PLACES if generation else 0):
            ask, size = (PROBE_1, 292) if generation == 1 else (PROBE_2, 695)
            probe = Probe.of(self._ask(ask, size, "The headstage does not tell how its Neuropixels probes are set.", place), generation)
            if probe is not None and generation == 2 and self._ask(PROBE_2_INFO, 16, "The headstage does not tell which probes it has.", place)[10:14] != b"NP20":
                probe = None
            if probe is not None:
                found.append(probe)
        if generation and not found:
            raise RuntimeError("The headstage has no Neuropixels probe that is switched on. Set the probes in Trodes, look at their signals there, then close Trodes.")
        return found

    def _check(self) -> None:
        h = self.headstage
        self.probes = self._find_probes()
        if not self.probes and not within(h.type, INTAN):
            raise RuntimeError(f"The headstage is of the type {h.type}, which pyRIS does not know. What its numbers mean would be a guess.")
        if self.probes and h.electrodes != PROBE_CHANNELS * len(self.probes):
            raise RuntimeError(f"The headstage says that it has {h.electrodes} channels, and {len(self.probes)} Neuropixels probes. Always {PROBE_CHANNELS} for each "
                               "are expected.")
        if h.electrodes < 1 or h.electrodes % GROUP:
            raise RuntimeError(f"The headstage says that it has {h.electrodes} electrodes. Always a multiple of {GROUP} is expected.")
        if h.rate not in RATES:
            raise RuntimeError(f"The headstage takes {h.rate} samples per second. pyRIS records with {' or '.join(map(str, RATES))}. Set it in Trodes.")
        if h.rate != self.rate:
            raise RuntimeError(f"The headstage takes {h.rate} samples per second, and {self.rate:g} is entered. Change it in Settings, or in the headstage with "
                               "Trodes.")
        for c, (kind, where, number) in zip(self.cfg["channels"], self.inputs):
            if kind in ("amp", "lfp"):
                there = {f"P{k}": PROBE_CHANNELS for k in range(1, len(self.probes) + 1)} or {"H1": h.electrodes}
                if number > there.get(where, 0):
                    raise RuntimeError(f"Channel {c['name']}: there is no electrode {c['input']}. The headstage has "
                                       + ", ".join(f"{w}-1 to {w}-{n}" for w, n in there.items()) + ".")
                if kind == "lfp" and h.generation != 1:
                    raise RuntimeError(f"Channel {c['name']}: a probe 2.0 has no LFP band of its own. It is in the other signal.")
            if kind in ("adc", "line") and not self.controller.ecu:
                raise RuntimeError(f"Channel {c['name']}: {c['input']} is an input of the Environmental Control Unit, and none is connected.")
            if kind in SENSORS and not h.sensors >> SENSORS[kind][1] & 1:
                raise RuntimeError(f"Channel {c['name']}: this motion sensor of the headstage is off. Switch it on in Trodes, Headstage Settings.")
            if kind == "adc" and not self.wish["adc_bit_v"]:
                raise RuntimeError(f"Channel {c['name']}: the volts for 1 at the analog inputs of the Environmental Control Unit are not entered. The maker does "
                                   "not publish them: measure a known voltage.")

    def _look(self) -> None:
        """How long is a packet, and is everything where it should be? Told by the packets, because the headstage may add bytes of its own."""
        self._go()
        try:
            packets = self._first_packets()
        finally:
            self._halt()
        size = len(packets[-1])
        first = size - 4 - 2 * self.headstage.electrodes
        self._sensors_at = ECU_AT + ECU_BYTES * self.controller.ecu
        self._lfp_at = first - 2 - LFP_BYTES * len(self.probes)
        least = self._sensors_at + SENSOR_BYTES * any(kind in SENSORS for kind, _, _ in self.inputs)
        if self.headstage.generation == 1:
            least += 2 + LFP_BYTES * len(self.probes)
        good = [p for p in packets if len(p) == size and p[0] == SYNC]
        at = [struct.unpack_from("<I", p, first)[0] for p in good] if first >= least else []
        if size % 2 or len(at) < 0.8 * LOOK or np.mean(np.diff(np.array(at, np.int64)) == 1) < 0.8:
            raise RuntimeError(f"The packets of the Main Control Unit ({size} bytes) are not built as expected for {self.headstage.electrodes} electrodes "
                               f"{'with' if self.controller.ecu else 'without'} an Environmental Control Unit.")
        self._size, self._number = size, first
        self._first = (first + 4) // 2  # sample, among the words of 16 bits of a packet
        words = {"amp": self._word, "adc": lambda _, number: (ECU_ANALOG + 2 * (number - 1)) // 2}
        self._direct = [(k, words[kind](where, number)) for k, (kind, where, number) in enumerate(self.inputs) if kind in words]
        self._to, self._columns = (list(x) for x in zip(*self._direct)) if self._direct else ([], [])
        if self._to == list(range(len(self.inputs))):
            self._to = slice(0, len(self.inputs))  # quicker
        self._lines = [(k, ECU_AT + (number - 1) // 8, (number - 1) % 8) for k, (kind, _, number) in enumerate(self.inputs) if kind == "line"]
        # Not in every packet: (column, the word that says what is in this packet, its bit, the word)
        self._slow = [(k, self._sensors_at // 2, SENSORS[kind][0], self._sensors_at // 2 + number) for k, (kind, _, number) in enumerate(self.inputs)
                      if kind in SENSORS]
        for k, (kind, where, number) in enumerate(self.inputs):
            if kind == "lfp":
                of, probes = int(where[1:]) - 1, len(self.probes)
                part, place = divmod(probe_column(of, number - 1, probes, 1), GROUP * probes)
                self._slow.append((k, self._lfp_at // 2, part, self._lfp_at // 2 + 1 + place))

    def _first_packets(self) -> list[bytes]:
        """From here on the system lets only packets of the unit through: nothing else in the network can get into a recording."""
        packets, until = [], time.monotonic() + NO_DATA_S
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
        return packets

    def _word(self, where: str, number: int) -> int:
        """Where the sample of an electrode is."""
        n = self.headstage
        return self._first + (probe_column(int(where[1:]) - 1, number - 1, len(self.probes), n.generation) if self.probes else column(number, n.electrodes))

    def per_bit(self, channel) -> float:
        kind, where, _ = self.inputs[[c["name"] for c in self.cfg["channels"]].index(channel["name"])]
        if where.startswith("P"):
            return self.probes[int(where[1:]) - 1].per_bit(kind == "lfp")
        return SENSORS[kind][2] if kind in SENSORS else 1.0 if kind == "line" else float(self.wish["adc_bit_v"]) if kind == "adc" else BIT

    def place(self, channel) -> dict:
        kind, where, number = input_of(channel)
        if not where.startswith("P"):
            return {}
        if self.headstage.bare:  # the maps of the maker's boards have this number
            return {"trodes_channel": probe_column(int(where[1:]) - 1, number - 1, len(self.probes), 1)}
        sites = self.probes[int(where[1:]) - 1].sites
        return {"electrode": sites[number - 1]} if sites and sites[number - 1] >= 0 else {}

    def about(self) -> dict:
        """The band of the amplifiers is not told by the headstage."""
        return {"headstages": self._told, "electrodes": {f"P{k}": PROBE_CHANNELS for k in range(1, len(self.probes) + 1)} or {"H1": self.headstage.electrodes}}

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
        self._held = np.zeros(len(self._slow), np.int16)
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
        out[:, self._to] = words[:, self._columns]
        for k, at_byte, bit in self._lines:
            out[:, k] = raw[:, at_byte] >> bit & 1
        for i, (k, flags, bit, word) in enumerate(self._slow):
            out[:, k] = self._hold(i, words[:, flags] >> bit & 1, words[:, word])
        lines = raw[:, 1].astype(np.uint16)
        if self.controller.ecu:
            lines |= raw[:, 2].astype(np.uint16) << 8
        out[:, -1] = lines.view(np.int16)
        if (raw[:, 1] & SILENT).any():  # the unit goes on numbering samples, but what is in them is not measured
            self._flag = self._good
        self.silent = self._good - self._flag < SILENT_S
        if not self._sites:
            self.current = self.weak = None
            return self.in_order(at, out)
        marks = np.zeros((len(raw), 1), np.int16)
        for site, electrodes in enumerate(self._sites):
            for word in electrodes:  # both bits: in the other samples the lowest one is part of the voltage
                marks[:, 0] |= ((words[:, word] & (STIM_MODE | CURRENT_ON)) == STIM_MODE | CURRENT_ON).astype(np.int16) << site
        out = self.in_order(at, np.concatenate([out, marks], axis=1))
        self.current = out[:, -1]
        self.weak = np.zeros_like(self.current)  # the unit does not say whether the voltage sufficed
        return out[:, :-1]

    def _hold(self, i: int, new: np.ndarray, values: np.ndarray) -> np.ndarray:
        """What does not come with every sample stays until the next one."""
        last = np.maximum.accumulate(np.where(new, np.arange(len(new)), -1))
        out = np.where(last >= 0, values[last], self._held[i])
        self._held[i] = out[-1]
        return out

    def _in_order(self, first: np.ndarray, at: np.ndarray) -> np.ndarray:
        """Which packets to keep. A damaged one is left out and then counts as lost: it must not end a recording."""
        good = first == SYNC
        begin = self._next if self._next is not None else int(at[np.argmax(good)])
        ahead = np.where(good, (at - begin) % (1 << 32), -1)
        ahead[ahead >= LONGEST_GAP_S * self.rate] = -1
        before = np.maximum.accumulate(np.concatenate([[-1], ahead[:-1]]))
        return ahead > before

    # ------------------------------------------------------------------ impedances
    def impedances(self, hz: float) -> tuple[dict, list]:
        """As Trodes measures them: the chip sends a sine to one electrode after the other, with three sizes. Of the sine
        only the size is known, not where it began: no phase, and what the chip has beside the electrode (14 pF) is still in it, a few percent below 1 MOhm."""
        wanted = [(c["input"], number) for c, (kind, _, number) in zip(self.cfg["channels"], self.inputs) if kind == "amp"]
        if self.probes or not self.headstage.measures:
            raise RuntimeError("The impedances of Neuropixels probes are measured in Trodes." if self.probes else
                               "This headstage does not say that it can measure impedances. A newer firmware of the maker may be needed.")
        if round(hz) != TEST_HZ:
            raise RuntimeError(f"A SpikeGadgets unit measures impedances at {TEST_HZ:,} Hz only. Enter this in Settings.")
        if len(wanted) > MOST_TESTS:
            raise RuntimeError(f"Impedances of at most {MOST_TESTS} electrodes can be measured at once. Take some off the page Channels for this.")
        period, first = round(self.rate / TEST_HZ), self._first
        n, skip = TEST_PERIODS * period, TEST_PERIODS // 2 * period  # the amplifiers have to settle
        wave = np.exp(-2j * np.pi * np.arange(skip, n) / period) * 2 / (n - skip) * BIT
        seen = np.zeros((2, len(wanted), len(rhd2000.SCALES)), complex)  # at the place of the electrode, and at the first place, where Trodes looks
        try:
            for e, (_, number) in enumerate(wanted):
                for k, (scale, _) in enumerate(rhd2000.SCALES):
                    self._send(IMPEDANCE, 1, scale, number - 1 & 0xFF, number - 1 >> 8)
                    time.sleep(SETTLE_S)
                    words = self._some(n)
                    for of, word in enumerate((self._word("H1", number), first)):
                        seen[of, e, k] = wave @ words[skip:, word]
        finally:
            self._send(IMPEDANCE, 0, 0, 0, 0)
            time.sleep(SETTLE_S)
        own, other = np.median(np.abs(seen).max(2), axis=1)
        found = {}
        for (name, _), x in zip(wanted, np.abs(seen[0 if own >= other else 1])):
            k = rhd2000.best(x)
            found[name] = 1e-6 * float(x[k]) / (2 * np.pi * TEST_HZ * rhd2000.SINE_V * rhd2000.SCALES[k][1]), None
        return found, []

    def _some(self, n: int) -> np.ndarray:
        """So many samples in a row, from a start of their own: the sine begins with it."""
        for _ in range(3):
            self.start()
            try:
                parts = []
                while sum(map(len, parts)) < n:
                    raw = self._packets(min(self.block, n - sum(map(len, parts))))
                    parts.append(raw.copy())
                    self._good = time.monotonic()
            finally:
                self.stop()
            raw = np.concatenate(parts)
            at = raw[:, self._number:self._number + 4].copy().view("<u4")[:, 0]
            if (raw[:, 0] == SYNC).all() and (np.diff(at) == 1).all():
                return raw.view("<i2").astype(float)
        raise RuntimeError("Samples got lost three times while the impedances were measured.")

    # ------------------------------------------------------------------ stimulation
    def load(self, programs) -> None:
        self.halt()
        self._sites = []
        if not programs:
            return
        if not self.ethernet:
            raise RuntimeError("The Main Control Unit takes stimulation only over Ethernet, not over USB.")
        if not self._stimulates:
            raise RuntimeError("This headstage cannot give current. It needs the maker's Stimulation Headstage Combiner Unit.")
        if not self.wish["stimulate"]:
            raise RuntimeError("Current from a SpikeGadgets headstage is not allowed (Settings, SpikeGadgets). Nobody has tried it with pyRIS: first look at it with "
                               "a resistor on an oscilloscope.")
        step, numbers, commands = common_step(programs), [], []
        for slot, p in enumerate(programs, 1):
            pair = [input_of({"name": e, "input": e}) for e in (p.electrode, p.back) if e]
            if missing := [n for _, where, n in pair if where != "H1" or n > self.headstage.electrodes]:
                raise RuntimeError(f"{p.name}: the headstage has no electrode {missing[0]}.")
            numbers.append([n - 1 for _, _, n in pair])
            commands.append(pattern(p, slot, step, numbers[-1][0], numbers[-1][1] if p.back else None))
        clear = [summed(bytes([CLEAR, slot])) for slot in range(self._used)]
        self._used = len(programs) + 1
        for command in (*clear, *(stim_settings(step), *commands) * 2):  # the unit does not say that a command has arrived. One that got lost would be another current
            self._write(command)
            time.sleep(0.005)  # as Trodes waits
        self._sites = [tuple(self._word("H1", n + 1) for n in pair) for pair in numbers]

    def switch(self, site, on) -> None:
        """A train ends by itself: there is nothing to switch off."""
        if not on:
            return
        if not self._enabled:
            self._write(action(enable=True))
            self._enabled = True
        self._write(summed(bytes([RUN_GROUP, site + 1])))

    def halt(self) -> None:
        if not self._stimulates:
            return
        self._enabled = False
        for _ in range(2):  # one may get lost on its way
            self._write(action(abort=True, reset=True))
        for slot in range(1, len(self._sites) + 1):
            self._write(summed(bytes([STOP_SLOT, slot])))

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if not self._running:
            return
        self.ended()
        try:
            if self._sites:
                self.halt()
        finally:
            self._halt()

    def close(self) -> None:
        try:
            self.stop()
        finally:
            for s in (self.control, self.data):
                if s is not None:
                    s.close()
            self.control = self.data = None
