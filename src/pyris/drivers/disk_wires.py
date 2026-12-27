"""What has to be entered about the speed of a disk that its unit does not tell and its file in devices/ does not know."""

from ..engine.device import Wire
from . import devices


def _unknown(key: str):
    def applies(cfg: dict) -> bool:
        device = devices("disk").get(cfg["hardware"].get("disk"))
        return device is None or key not in device.settings.get("disk", {})
    return applies


COM_PORT = Wire("disk.com_port", "COM port of the disk unit", "com")
LOWEST = Wire("disk.min_rpm", "Lowest speed of the disk (rpm)", "number", applies=_unknown("min_rpm"))
HIGHEST = Wire("disk.max_rpm", "Highest speed of the disk (rpm)", "number", applies=_unknown("max_rpm"))
FIXED = Wire("disk.max_rpm", "Speed of the disk (rpm)", "number", needed=False, applies=_unknown("max_rpm"),
             hint="Empty: the exposure is not compared with the disk")
IMAGES = Wire("disk.images_per_turn", "Images in one turn of the disk", "number", needed=False, applies=_unknown("images_per_turn"),
              hint="How often its pinholes cover the whole image, from the maker. Empty: the exposure is not compared with the disk")
