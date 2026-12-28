"""Fibre photometry in an NWB file, with the types of ndx-fiber-photometry (Trapani, Tauffer, Adkisson, Weigl; BSD-3-Clause): each trace is a
FiberPhotometryResponseSeries, and a table says for each fibre and light which light source, fibre and detector it was. What no file of the recording says
stands there as "not entered" or NaN: nothing is guessed."""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np

UNKNOWN = "not entered"


class Photometry:
    """The table for all traces of a recording. finish() puts it into the file."""

    def __init__(self, file):
        self.file, self.rows, self._devices = file, [], {}

    def _device(self, make, name: str, **about):
        name = name.replace("/", "_")
        if name not in self._devices:
            self._devices[name] = make(name=name, **about)
            self.file.add_device(self._devices[name])
        return self._devices[name]

    def add(self, words: str, light: str, nm: float, fiber: str, detector: str, about: str = "", watt: float | None = None, notes: str = "") -> int:
        """One row. words: what is measured. about: of the detector. Returns its number."""
        from ndx_ophys_devices import ExcitationSource, FiberInsertion, OpticalFiber, Photodetector
        source = self._device(ExcitationSource, f"light {light}", description=f"Light source {light}", **({"power_in_W": watt} if watt else {}))
        fibre = self._device(OpticalFiber, f"fiber {fiber}", description=f"Optical fibre {fiber}", fiber_insertion=FiberInsertion())
        sensor = self._device(Photodetector, detector, description=about or detector)
        self.rows.append({"location": UNKNOWN, "excitation_wavelength_in_nm": float(nm or np.nan), "emission_wavelength_in_nm": np.nan, "optical_fiber": fibre, "excitation_source": source,
                          "photodetector": sensor, "notes": ". ".join(filter(None, (words, notes)))})
        return len(self.rows) - 1

    def series(self, name: str, rows: list[int], description: str, unit: str, data, **times):
        from ndx_fiber_photometry import FiberPhotometryResponseSeries
        out = FiberPhotometryResponseSeries(name=name, description=description, unit=unit, data=data, fiber_photometry_table_region=self._region(rows), **times)
        self.file.add_acquisition(out)
        return out

    def _region(self, rows):
        return self.table.create_fiber_photometry_table_region(region=rows, description="The fibre, light and detector of each trace")

    @property
    def table(self):
        if getattr(self, "_table", None) is None:
            from ndx_fiber_photometry import FiberPhotometry, FiberPhotometryIndicators, FiberPhotometryTable
            from ndx_ophys_devices import Indicator
            self._indicator = Indicator(name="indicator", label=UNKNOWN, description="Which indicator was used is not in the files of the recording")
            self._table = FiberPhotometryTable(name="fiber_photometry_table", description="Each fibre with each light")
            self.file.add_lab_meta_data(FiberPhotometry(name="fiber_photometry", fiber_photometry_table=self._table,
                                                        fiber_photometry_indicators=FiberPhotometryIndicators(indicators=[self._indicator])))
        while len(self._table) < len(self.rows):
            self._table.add_row(**self.rows[len(self._table)], indicator=self._indicator)
        return self._table


def camera_and_light(config) -> tuple[str, str, float]:
    """(camera, light, its wavelength) of a recording of fibers, from its _config.h5. What it does not say: UNKNOWN, NaN."""
    from ..fiber.fiberfile import read_h5
    try:
        said = read_h5(Path(config))
    except (OSError, ValueError):
        return UNKNOWN, UNKNOWN, np.nan
    camera = str((said.get("camera") or {}).get("camera_model") or UNKNOWN)
    try:  # a list of dictionaries is written as text there
        light, = ast.literal_eval(str((said.get("settings") or {}).get("leds")))
        return camera, str(light["name"]), float(light.get("center_nm") or np.nan)
    except (ValueError, SyntaxError, TypeError, KeyError):  # none, or several: nobody says which
        return camera, UNKNOWN, np.nan
