"""What every device driver has in common. The drivers are in wfacq/drivers/."""

from __future__ import annotations


class Driver:
    driver = ""  # name used in devices/*.yaml and in the rig files
    title = ""  # name shown in the settings
    simulated = False
    match = ""  # from the device definition: text that the device's own name must contain

    def check_identity(self, name: str) -> None:
        """To be called as soon as the device has said its name, before anything is set on it."""
        if self.match and self.match.lower() not in str(name).lower():
            raise RuntimeError(f"found {name!r}, not {self.match}")
