"""Neuropixels probes at a basestation in a PXIe chassis, through imec's own library (../neuropix.py): 1.0, 2.0 with one or four shanks, and Opto, which has a
basestation of its own. Which probe is recorded, and which of its electrodes: ../neuropixels.py.

"pyRIS start trigger in" goes to the SMA socket of the basestation. It comes with every sample and is TTL1.

Light through a probe Opto: the library only leads it to one of 14 sites for blue (450 nm) and red (638 nm), here to the site that is set, as long as the program is
connected to the probe. It does not know the lasers: they are switched like any other light, with an output of the page Stimulation, and the light that
is left at the site is less than what goes in (its attenuation is on the page Electrophysiology).

Follows the plugin of Open Ephys named in ../neuropixels.py. Not yet run with a real probe. CHECK there:
  - the firmware of basestation and probe: the library refuses one that does not fit, the plugin of Open Ephys can write it. That program must be closed here
  - the same signal recorded with Open Ephys or SpikeGLX and with pyRIS: size, order of the channels, electrode of each channel
  - the start trigger at the SMA socket: TTL1 high for as long as the images run
  - an hour without lost samples, and what a cable that is pulled out while listening does: an error, not a program that stands still
  - Stop and Listen again; the program ended in the Task Manager and started again
  - Opto: a site of each colour with a power meter at the probe, first at the lowest power; no light at any site after the program was closed
"""

from __future__ import annotations

import time

from ...engine.device import Wire
from .. import neuropix as imec
from ..neuropixels import COLOURS, GAINS, SITES, NeuropixelsBoard

TRIES = 10  # for the start of a probe: so often does SpikeGLX try it
REFERENCE = {"external": imec.EXTERNAL, "tip": imec.TIP, "ground": imec.GROUND}


class NeuropixelsPxi(NeuropixelsBoard):
    driver, title = "neuropixels_pxi", "Neuropixels, PXIe"
    source, stream = "Neuropixels PXI", "Probe"
    platform, ports, what = imec.PXI, 4, "basestation"
    wiring = (Wire("neuropixels.basestation", "Slot of the basestation in the PXIe chassis", "number", needed=False, hint="Only if there are several probes"),
              Wire("neuropixels.port", "Port of the probe at the basestation", "number", needed=False, hint="1 to 4. Only if there are several probes"),
              Wire("neuropixels.dock", "Dock of the probe at the headstage", "number", needed=False, hint="1 or 2. Only if the headstage has two probes"))

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.lib = None
        self.slots: list[int] = []  # that are open
        self.where = None  # slot, port, dock

    def _library(self):
        return imec.Neuropix(imec.find_library(str(self.cfg["electrodes"]["library"]).strip()))

    # ------------------------------------------------------------------ finding the probe
    def _slot(self, number: int, others: int) -> int | None:
        """Slot of the basestation with this number of the library. others: how many were there before it."""
        return self.lib.slot(self.platform, number)

    def _free(self, slot: int) -> None:
        """What _slot() has done is undone."""

    def _name(self, number: int, slot: int | None) -> int | None:
        """What a person enters for it."""
        return slot

    def find(self):
        self.lib, wish = self._library(), self.wish
        found, problems = {}, []  # where: (words, part, serial)
        here = [number for platform, number in self.lib.devices() if platform == self.platform]
        for k, number in enumerate(here):
            slot = self._slot(number, k)
            name = self._name(number, slot)
            if slot is None or wish["basestation"] and str(name) != str(wish["basestation"]).strip():
                continue
            try:
                self.lib.call("openBS", slot)
            except RuntimeError as error:  # another program uses it, or its firmware does not fit
                problems.append(f"{self.what} {name}: {error}")
                self._free(slot)
                continue
            self.slots.append(slot)
            for port in range(1, self.ports + 1):
                if not wish["port"] or port == int(wish["port"]):
                    try:
                        for dock, part, serial in self._docks(slot, port):
                            if not wish["dock"] or dock == int(wish["dock"]):
                                found[slot, port, dock] = f"{self.what} {name}, port {port}, dock {dock}: {part}, serial number {serial}", part, serial
                    except RuntimeError as error:
                        problems.append(f"{self.what} {name}, port {port}: {error}")
        if len(found) != 1:
            words = "; ".join([*(w for w, _, _ in found.values()), *problems])
            raise RuntimeError(f"There are {len(found)} probes. Enter which one it is: {words}." if found else
                               f"No probe was found{' at the place that is entered' if any(wish[k] for k in ('basestation', 'port', 'dock')) else ''}. "
                               f"Number of {'OneBoxes' if self.platform == imec.USB else 'basestations'}: {len(here)}." + (f" {words}." if words else ""))
        (self.where, (_, part, serial)), = found.items()
        for slot in [s for s in self.slots if s != self.where[0]]:
            self._close(slot)
        return part, serial

    def _docks(self, slot: int, port: int):
        self.lib.call("openPort", slot, port)
        if not self.lib.headstage(slot, port):
            self.lib.call("closePort", slot, port)
            return
        for dock in range(1, self.lib.docks(slot, port) + 1):
            if self.lib.flex(slot, port, dock):
                yield dock, *self.lib.probe(slot, port, dock)

    # ------------------------------------------------------------------ settings of the probe
    def set_up(self):
        call, where, p, w = self.lib.call, self.where, self.probe, self.wish
        files = self.calibration(*(("ADCCalibration",) if p.lfp else ()), "gainCalValues", *(("optoCalibration",) if p.light else ()))
        call("openProbe", *where)
        for k in range(TRIES):
            try:
                call("init", *where)
                break
            except RuntimeError:
                if k == TRIES - 1:
                    raise
                time.sleep(0.1)
        call("writeProbeConfiguration", *where, False)
        if (broken := self.lib.broken(*where)) is not None:
            shanks = f"shank {', '.join(map(str, broken))} " if p.shanks > 1 and broken else ""
            self.told.append(f"self-test failed: {shanks}may be broken" if shanks else "self-test failed: the shank may be broken")
        if p.lfp:
            call("setOPMODE", *where, imec.RECORDING)
        call("setHSLed", *where[:2], False)  # its light can be seen in images
        for name, file in zip(("ADC", "Gain", "Optical") if p.lfp else ("Gain",), files):
            call(f"set{name}Calibration", *(where[:2] if name == "ADC" else where), file)
        for channel, (shank, electrode) in self.chosen.items():
            if p.light or not p.is_reference(electrode):
                call("selectElectrode", *where, channel, shank, p.site(shank, electrode)[1])
        kind, _, shank = str(w["reference"]).partition(" ")
        if p.shanks == 4:
            for k in range(4):
                call("setReference", *where, 0, k, imec.NOTHING, 0)
        for channel in range(imec.CHANNELS):
            own = self.chosen.get(channel, (0, 0))[0] if kind == "external" else int(shank or 1) - 1
            call("setReference", *where, channel, own, REFERENCE[kind], 0)
        if p.lfp:
            for channel in range(imec.CHANNELS):
                call("setGain", *where, channel, GAINS.index(w["ap_gain"]), GAINS.index(w["lfp_gain"]))
                call("setAPCornerFrequency", *where, channel, not w["ap_from_300_hz"])
        call("writeProbeConfiguration", *where, False)
        if p.light:
            self._light()
        self._trigger(where[0])
        call("arm", where[0])

    def _light(self) -> None:
        for colour, name in enumerate(COLOURS):
            site = int(self.wish[f"{name}_site"] or 0)
            if not 0 <= site <= SITES:
                raise RuntimeError(f"There is no site {site} for {name} light. They are 1 to {SITES}, 0 is none.")
            if not site:
                self.lib.call("disableEmissionPath", *self.where, colour)
                continue
            self.lib.call("setEmissionSite", *self.where, colour, site - 1)
            self.told.append(f"{name} light at site {site}, attenuation {self.lib.attenuation(*self.where, colour, site - 1):g}")

    def _trigger(self, slot: int) -> None:
        """The program starts the sampling, and what comes in at the SMA socket is a bit of every sample."""
        for out, source in ((imec.ACQUISITION, imec.SOFTWARE), (imec.STATUS, imec.SMA)):
            self.lib.call("switchmatrix_clear", slot, out)
            if source == imec.SMA:
                self.lib.call("switchmatrix_clear", slot, imec.SMA_OUT)  # before: nothing may be given out there
            self.lib.call("switchmatrix_set", slot, out, source, True)

    # ------------------------------------------------------------------ samples
    def go(self):
        self.lib.call("arm", self.where[0])
        self.lib.call("setSWTrigger", self.where[0])

    def packets(self, most):
        if self.probe.lfp:
            p = self.lib.packets(*self.where, most=-(-most // imec.TOGETHER))
            return p["time"].ravel(), p["ap"].reshape(-1, imec.CHANNELS), p["lfp"], p["status"].ravel() >> imec.SYNC_BIT & 1, None
        info, x = self.lib.samples(*self.where, most=most)
        return info["time"], x, None, info["status"] >> imec.SYNC_BIT & 1, None

    # ------------------------------------------------------------------ end
    def rest(self):
        self.lib.call("arm", self.where[0])  # it waits for the next start

    def _close(self, slot: int) -> None:
        self.slots.remove(slot)
        try:
            self.lib.call("closeBS", slot)
        finally:
            self._free(slot)

    def shut(self):
        if self.lib is None:
            return
        problem = None
        steps = [lambda c=c: self.lib.call("disableEmissionPath", *self.where, c) for c in range(2)] if self.probe is not None and self.probe.light else []
        if self.probe is not None:
            steps.append(lambda: self.lib.call("closeProbe", *self.where))
        for step in (*steps, *(lambda s=s: self._close(s) for s in list(self.slots))):  # every one, also after one that failed
            try:
                step()
            except RuntimeError as error:
                problem = problem or error
        self.lib = self.where = self.probe = None
        self.slots = []
        if problem is not None:
            raise problem
