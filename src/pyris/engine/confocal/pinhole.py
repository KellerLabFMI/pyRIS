"""The pinhole in front of the detector of a scan head, for confocal imaging with one photon. The drivers are in drivers/pinhole/.

The light has to go back over the scan mirrors to it (descanned); its detector is a channel like the others. Two-photon imaging needs no pinhole: then it stays
wide open. Its size in Airy units: 1 is the diameter of the Airy disk, 1.22 λ M / NA, with λ the emission wavelength, M the magnification between the sample and
the pinhole, and NA that of the objective.
"""

from __future__ import annotations

from ..device import Wire
from ..twophoton.devices import Device


def airy_um(emission_nm: float, magnification: float, na: float) -> float:
    """Diameter of the Airy disk at the pinhole."""
    return 1.22 * emission_nm * 1e-3 * magnification / na


def airy_units(pinhole_um: float, settings: dict) -> float | None:
    """None: a value for it is not entered."""
    values = [settings.get(k) for k in ("emission_nm", "magnification", "na")]
    return pinhole_um / airy_um(*map(float, values)) if all(values) else None


OUT = 0.0  # in the list of sizes: a place without a pinhole. One photon then gives images without optical sections


SIZES = (Wire("pinhole.sizes_um", "Sizes of the pinholes (µm), in the order of their positions, with commas. 0: a place without one", "text"),
         Wire("pinhole.emission_nm", "Emission wavelength (nm), for the size in Airy units", "number", needed=False),
         Wire("pinhole.magnification", "Magnification between the sample and the pinhole", "number", needed=False),
         Wire("pinhole.na", "NA of the objective", "number", needed=False))


class Pinhole(Device):
    def __init__(self, cfg: dict, world=None):
        super().__init__(cfg, world)
        self.d = cfg["pinhole"]

    @property
    def sizes(self) -> list[float]:
        """Diameters in µm, in the order of the positions of the wheel. OUT: no pinhole there."""
        given = self.d["sizes_um"]
        return [float(v) for v in (given.replace(";", ",").split(",") if isinstance(given, str) else given) if str(v).strip()]

    def choose(self, um: float) -> None:
        if float(um) not in self.sizes:
            raise ValueError(f"There is no pinhole of {um:g} µm, only {', '.join(f'{v:g}' for v in self.sizes if v != OUT)}.")
        self._choose(self.sizes.index(float(um)))

    def _choose(self, k: int) -> None:
        raise NotImplementedError

    def position(self) -> int | None:
        raise NotImplementedError

    def status(self) -> dict:
        k = self.position()
        um = self.sizes[k] if k is not None and 0 <= k < len(self.sizes) else None
        return {"um": um, "airy": airy_units(um, self.d) if um else None}
