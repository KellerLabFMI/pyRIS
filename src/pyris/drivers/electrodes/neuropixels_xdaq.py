"""Neuropixels probes 2.0 at an XDAQ of KonteX (CORE2, ONE and others with ports for them), through the maker's package pylibxdaq (MIT), which comes with pyxdaq.

Which electrodes of the probe are recorded: ../neuropixels.py. TTL1 to TTL16 are the digital inputs of the XDAQ and ADC1 to ADC8 its analog ones (0.3125 mV for 1).
It takes them by themselves about as often as the probe gives samples (30003 Hz); each sample of the probe gets the last value before it, by the
time that the XDAQ writes to both. So they are at most one sample late.

The XDAQ is opened in the mode for Neuropixels and has only one mode at a time: it cannot read other headstages or stimulate meanwhile.

Not possible here, because pylibxdaq 0.9 and 0.10 have no function for it: probes 1.0. It cannot load the calibration of their analog to digital converters nor set
the filter of their spike band. Neuropixels Opto is not made for the XDAQ.

Written from the published source of pylibxdaq (github.com/kontex-neuro/pylibxdaq). The unit of its times, a millionth of a second, is that of the maker's plugin for
Open Ephys (github.com/kontex-neuro/XDAQ-Neuropixels). Not yet run with a real one. CHECK there:
  - the same signal recorded with Open Ephys and with pyRIS: size, order of the channels, electrode of each channel
  - the start trigger at digital input 1 is TTL1, and a pulse there comes at the right time beside a signal at the probe
  - a known voltage at an analog input
  - an hour without lost samples; the cable pulled out while listening: an error, not a program that stands still
  - Stop and Listen again; the program ended in the Task Manager and started again; afterwards the XDAQ with its other headstages
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.device import Wire
from ..neuropixels import CHANNELS, NAP_S, NeuropixelsBoard

ADC_BIT = 10.24 / 32768  # V
LATE_S = 1.0  # so long the inputs may come after the samples of the probe


class NeuropixelsXdaq(NeuropixelsBoard):
    driver, title = "neuropixels_xdaq", "Neuropixels 2.0, XDAQ"
    source, stream = "XDAQ Neuropixels", "Probe"
    digital, analog, ticks, wrap = 16, True, 1e6, 1 << 62
    opens_s = 300  # it may have to load the program for this mode first
    wiring = (Wire("neuropixels.basestation", "Serial number of the XDAQ", "serial", needed=False, hint="Only if there are several of them"),
              Wire("neuropixels.port", "Port of the probe at the XDAQ", "number", needed=False, hint="From 1. Only if there are several probes"),
              Wire("neuropixels.dock", "Dock of the probe at the headstage", "number", needed=False, hint="1 or 2. Only if the headstage has two probes"))

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.device = self.controller = self.port = self.handle = self.io = None

    def find(self):
        from pylibxdaq import xdaqnp
        from pylibxdaq.device import list_devices
        wish, wanted = self.wish, str(self.wish["basestation"] or "").strip()
        here = [d for d in list_devices() if not wanted or str(d.serial_number) == wanted]
        if len(here) != 1:
            raise RuntimeError(f"There are {len(here)} XDAQ. Enter the serial number: {', '.join(str(d.serial_number) for d in here)}." if here else
                               f"No XDAQ {wanted + ' ' if wanted else ''}is connected, or another program uses it.")
        self.device = here[0].with_mode("np").create()
        self.controller = xdaqnp.Controller(self.device)
        found, problems = [], []
        for k in range(self.controller.num_ports):
            if wish["port"] and k + 1 != int(wish["port"]):
                continue
            port = self.controller.port(k)
            try:
                headstage = port.detect_headstage()
            except RuntimeError as error:  # also when there is none
                problems.append(f"port {k + 1}: {error}")
                continue
            if isinstance(headstage, xdaqnp.NP1Headstage):
                problems.append(f"port {k + 1}: a headstage for a probe 1.0. The maker's package for Python cannot load the calibration of such a probe, so pyRIS "
                                "does not record from it with an XDAQ")
                continue
            for n, dock in enumerate((xdaqnp.Dock.FRONT, xdaqnp.Dock.BACK), 1):
                if wish["dock"] and n != int(wish["dock"]):
                    continue
                try:
                    probe = headstage.init_probe(dock)
                except RuntimeError as error:
                    problems.append(f"port {k + 1}, dock {n}: {error}")
                    continue
                found.append((f"port {k + 1}, dock {n}: {probe.info.probe_pn}, serial number {probe.info.serial}", port, probe))
        if len(found) != 1:
            raise RuntimeError(f"There are {len(found)} probes. Enter which one it is: {'; '.join(w for w, _, _ in found)}." if found else
                               f"No probe was found at the XDAQ. {'; '.join(problems)}")
        (_, self.port, self.handle), = found
        return str(self.handle.info.probe_pn).strip(), str(self.handle.info.serial)

    def set_up(self):
        from pylibxdaq.xdaqnp import ChannelReference, OpMode
        probe, p = self.handle, self.probe
        if p.lfp:
            raise RuntimeError(f"{p.name} cannot be read with an XDAQ.")
        for file in self.calibration("gainCalValues"):
            probe.load_gain_calibration(str(file))
        probe.set_opmode(OpMode.RECORDING)
        four = p.shanks == 4
        for channel, (shank, electrode) in self.chosen.items():
            probe.select_electrode(channel, *((shank,) if four else ()), p.site(shank, electrode)[1], True)
        kind, _, tip = str(self.wish["reference"]).partition(" ")
        reference = {"external": ChannelReference.EXT_REF, "tip": ChannelReference.TIP_REF, "ground": ChannelReference.GND_REF}[kind]
        if four:
            for k in range(4):
                probe.set_reference(0, k, ChannelReference.NONE_REF)
        for channel in range(CHANNELS):
            own = self.chosen.get(channel, (0, 0))[0] if kind == "external" else int(tip or 1) - 1
            probe.set_reference(channel, *((own,) if four else ()), reference)
        probe.apply_shift_register_config()
        self.port.switch_to_data_link()
        self.io = self.controller.create_io_stream()

    def per_bit(self, channel):
        return ADC_BIT if channel["units"] == "V" else super().per_bit(channel)

    # ------------------------------------------------------------------ samples
    def go(self):
        self._io = np.zeros(0, np.int64), np.zeros(0, np.uint32), np.zeros((0, 8), np.uint16)  # time, digital and analog inputs that no sample has got yet
        self.io.start()
        self.handle.start()

    def packets(self, most):
        chunk = self.handle.stream.read(most)
        at = np.array(chunk.timestamps, np.int64)
        if not len(at):
            return at, None, None, None, None
        until = time.monotonic() + LATE_S
        while not len(self._io[0]) or self._io[0][-1] < at[-1]:
            more = self.io.read()
            if len(more):
                self._io = tuple(np.concatenate([old, new]) for old, new in zip(self._io, (more.timestamps.astype(np.int64), more.di, more.adc)))
            elif time.monotonic() > until:
                raise RuntimeError("The XDAQ sends samples of the probe, but not its digital and analog inputs.")
            else:
                time.sleep(NAP_S)
        times, digital, analog = self._io
        k = np.maximum(0, np.searchsorted(times, at, side="right") - 1)
        self._io = times[k[-1]:], digital[k[-1]:], analog[k[-1]:]
        return at, chunk.ap, None, (digital[k] & 0xFFFF).astype(np.uint16).view(np.int16), (analog[k] ^ 0x8000).view(np.int16)

    # ------------------------------------------------------------------ end
    def rest(self):
        try:
            self.handle.stop()
        finally:
            self.io.stop()

    def shut(self):
        device, self.device = self.device, None
        if self.controller is not None:
            self.controller._ports.clear()  # they and the controller hold each other, and all of them the device
        self.controller = self.port = self.handle = self.io = self.probe = None
        if device is not None:
            device.__exit__(None, None, None)
