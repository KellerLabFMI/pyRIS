"""How the UCLA Miniscope DAQ is spoken to: a USB camera whose settings for contrast, gamma and so on carry something else.

  to the DAQ     a packet of up to 6 bytes (address on the I2C bus, register, data), packed into three words of 16 bits. The DAQ sends the packets that it has
                 got after each frame, so nothing arrives while no frames come.
  from the DAQ   the number of its last frame, the trigger input, and the orientation of the head as a quaternion.

Worked out from the published firmware (github.com/Aharoni-Lab/Miniscope-DAQ-Cypress-firmware) and the makers' program
(github.com/Aharoni-Lab/Miniscope-DAQ-QT-Software); no code is taken from either.

The firmware of Open Ephys for the same DAQ (1.1 and later) has a USB extension unit instead: up to four packets in one go, and what it says about an image is
written into the image itself, into the bytes for the colour of its first pixels. Its source is not published; worked out from the package that needs it
(github.com/open-ephys/bonsai-miniscope, MIT licence), no code taken.
 No device is touched here: drivers/camera/miniscope.py.
"""

from __future__ import annotations

import math
from statistics import median

VENDOR, PRODUCT = 0x04B4, 0x00F9
PRODUCT_USB2 = 0x00F8  # the same DAQ, if it is connected through USB 2
WORDS = ("contrast", "gamma", "sharpness")  # the settings of a USB camera that take the three words of a packet, in this order
FRAME_NUMBER, TRIGGER, RECORDING = "contrast", "gamma", "saturation"  # read, read, written
QUATERNION = ("saturation", "hue", "gain", "brightness")  # read: w, x, y, z
ONE = 16384.0  # the unit of the numbers in the quaternion (BNO055)
MOST_BYTES = 6
DAQ = 0xFE  # not an address on the bus: the DAQ itself. Its register 0 switches the head orientation on
# The two chips at the ends of the coaxial cable have to agree on their mode before anything else goes through it
SLOW_LINK = ((0xC0, 0x1F, 0x10), (0xB0, 0x05, 0x20))  # pixel clock up to 50 MHz
FAST_LINK = ((0xC0, 0x1F, 0x11), (0xB0, 0x05, 0x21))


UNIT = "b33905c0-5500-4fee-9058-2c3efd330bb9"  # of the firmware of Open Ephys
VERSION, PACKETS, FLAGS = 1, 2, 3  # its settings: read 3 bytes; written, 25 bytes; written, 2 bytes, the first bit is the Sync Output
AT_ONCE = 4  # packets
TOLD_BYTES = 40  # at the start of an image, every second one of them


def sent(packet) -> list[int]:
    """The six bytes that carry a packet: address, register, data."""
    data = [int(b) for b in packet]
    if not 2 <= len(data) <= MOST_BYTES or any(not 0 <= b <= 255 for b in data):
        raise ValueError(f"This cannot be sent to the miniscope: {data}")
    if data[0] & 1:
        raise ValueError(f"0x{data[0]:02X} is no address to write to.")
    if len(data) == MOST_BYTES:  # no room for the length: the lowest bit of the address says that it is full
        out = [data[0] | 1, *data[1:]]
    else:
        out = [data[0], len(data), *data[1:]]
    return out + [0] * (MOST_BYTES - len(out))


def words(packet) -> tuple[int, int, int]:
    """The three words that carry a packet."""
    b = sent(packet)
    return tuple(b[k] | b[k + 1] << 8 for k in (0, 2, 4))


def together(packets) -> bytes:
    """Up to four packets for the extension unit: how many, then six bytes for each."""
    if not 1 <= len(packets) <= AT_ONCE:
        raise ValueError(f"{len(packets)} packets cannot be sent together.")
    data = [len(packets), *(b for p in packets for b in sent(p))]
    return bytes(data + [0] * (1 + AT_ONCE * MOST_BYTES - len(data)))


def told(raw) -> tuple[int, int, int, tuple[int, int, int, int]]:
    """What the firmware of Open Ephys wrote into an image: (its number, time of the DAQ in ms, digital inputs as bits, the words of the quaternion)."""
    b = bytes(raw[1:TOLD_BYTES:2])
    number, ms, inputs = (int.from_bytes(b[k:k + 4], "little") for k in (0, 4, 8))
    return number, ms, inputs, tuple(int.from_bytes(b[k:k + 2], "little") for k in (12, 14, 16, 18))


PLACES = {"value": (0, 0), "low": (0, 0), "high": (0, 1),  # (which number, which of its bytes)
          "second_low": (1, 0), "second_high": (1, 1), "third_low": (2, 0), "third_high": (2, 1)}


def fill(template, value) -> list[int]:
    """A packet of devices/*.yaml, where value, high and low stand for the number, its upper and its lower byte; second_high, third_high and so on for
    those of a second and third number. value: the number, or a list of them."""
    numbers = [int(v) for v in (value if isinstance(value, (list, tuple)) else [value])]
    if any(not 0 <= n <= 0xFFFF for n in numbers) or "value" in template and numbers[0] > 255:
        raise ValueError(f"{value} cannot be sent to the miniscope.")
    return [numbers[PLACES[b][0]] >> 8 * PLACES[b][1] & 0xFF if isinstance(b, str) else int(b) for b in template]


def scaled(value: float, given: tuple[float, float], sent: tuple[int, int]) -> int:
    """The number to send for a value in the range that the user sees."""
    (a, b), (c, d) = given, sent
    if not a <= value <= b:
        raise ValueError(f"{value:g} is outside {a:g} to {b:g}.")
    return round(c + (value - a) * (d - c) / (b - a))


def link(pixel_clock_mhz: float) -> tuple:
    return SLOW_LINK if pixel_clock_mhz <= 50 else FAST_LINK


def signed(word: float) -> int:
    word = int(word) & 0xFFFF
    return word - 0x10000 if word & 0x8000 else word


def quaternion(words_) -> tuple[tuple[float, float, float, float], bool]:
    """((w, x, y, z), whether it can be right). The four numbers are read one after the other, so they can be from two moments; and before the sensor is ready
    all are 0. Then their length is not 1."""
    q = tuple(signed(v) / ONE for v in words_)
    return q, abs(math.hypot(*q) - 1) < 0.05


class ExactCounter:
    """Frames that did not arrive, if each image carries its own number. missing() can be believed at once."""

    def __init__(self):
        self._last = None
        self.known = False

    def add(self, number: int) -> int | None:
        """How many are missing before this one. None: the DAQ counts from another number now, so it cannot be said."""
        last, self._last = self._last, int(number)
        if last is None:
            return 0
        ahead = (self._last - last) & 0xFFFFFFFF
        return ahead - 1 if 0 < ahead < 2 ** 31 else None


class LossCounter:
    """Frames that did not arrive, from the frame numbers of the DAQ.

    The number is asked for after the frame has come, not sent with it: it can already be that of the next one. So a frame counts as lost only when the
    number stays ahead for CERTAIN frames in a row. A loss is therefore told up to two frames after it happened."""

    CERTAIN = 3

    def __init__(self, before=()):
        """before: numbers of the frames just before the first one that counts."""
        self._last = None  # number of the DAQ, without its jump from 65535 to 0
        self._received = 0
        self._ahead: list[int] = []  # by the last frames, while it is not certain
        self._usual = None
        self.known = False  # for the user of this class: has one frame been counted?
        offsets = [self._offset(n) for n in before]
        if offsets:
            self._usual = int(median(offsets))

    def _offset(self, number: int) -> int:
        number = int(number) & 0xFFFF
        self._last = number if self._last is None else self._last + signed(number - self._last)
        self._received += 1
        return self._last - self._received

    def add(self, number: int) -> int:
        """The number that the DAQ gave with one more frame. Returns how many are now known to be missing."""
        offset = self._offset(number)
        if self._usual is None:
            self._usual = offset
        by = offset - self._usual
        if not by or self._ahead and (by > 0) != (self._ahead[-1] > 0):
            self._ahead = []
        if not by:
            return 0
        self._ahead.append(by)
        if len(self._ahead) < self.CERTAIN:
            return 0
        sure = min(self._ahead, key=abs)
        self._ahead = []
        self._usual += sure
        return max(0, sure)
