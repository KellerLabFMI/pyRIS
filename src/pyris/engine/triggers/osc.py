"""Messages of Open Sound Control 1.0 (OSC), as Bonsai.Osc sends and reads them over TCP: the size of each packet (4 bytes, highest first), then the packet.

Written from the specification (opensoundcontrol.org). Nothing but numbers and texts comes out of a packet, and what is damaged raises ValueError.
"""

from __future__ import annotations

import math
import re
import struct

SIZE = struct.Struct(">i")
MOST_BYTES = 65536  # of one packet
DEEPEST = 8  # bundles in bundles
_NUMBERS = {"i": ">i", "f": ">f", "h": ">q", "d": ">d", "c": ">i"}
_PLAIN = {"T": True, "F": False, "N": None, "I": math.inf}


def part(name: str) -> str:
    """A name as one part of an address, which can have no spaces and none of # * , / ? [ ] { }"""
    return re.sub(r"[^!-~]|[#*,/?\[\]{}]", "_", str(name).strip()) or "_"


def _padded(raw: bytes) -> bytes:
    return raw + b"\0" * (-len(raw) % 4)


def _text(text: str) -> bytes:
    return _padded(str(text).replace("\0", "").encode("ascii", "replace") + b"\0")


def message(address: str, *values) -> bytes:
    """One packet: whole numbers as int32 (int64 if they are larger), others as float32, texts in ASCII."""
    tags, body = ",", b""
    for v in values:
        if isinstance(v, str):
            tag, raw = "s", _text(v)
        elif isinstance(v, int):
            tag = "i" if -2**31 <= v < 2**31 else "h"
            raw = struct.pack(_NUMBERS[tag], v)
        else:
            tag, raw = "f", struct.pack(">f", v)
        tags, body = tags + tag, body + raw
    return _text(address) + _text(tags) + body


def words(values) -> str:
    """Values as they are written into a file: with spaces between them."""
    return " ".join(f"{v:.9g}" if isinstance(v, float) else str(v) for v in values)


def framed(packet: bytes) -> bytes:
    return SIZE.pack(len(packet)) + packet


class _Reader:
    def __init__(self, raw: bytes):
        self.raw, self.at = raw, 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.at + n > len(self.raw):
            raise ValueError("the message ends too early")
        self.at += n
        return self.raw[self.at - n:self.at]

    def text(self) -> str:
        end = self.raw.find(b"\0", self.at)
        if end < 0:
            raise ValueError("a text has no end")
        text = self.take(end - self.at)
        self.take(4 - len(text) % 4)
        return text.decode("utf-8", "replace")

    def number(self, form: str):
        return struct.unpack(form, self.take(struct.calcsize(form)))[0]


def _value(r: _Reader, tag: str):
    if tag in _NUMBERS:
        return r.number(_NUMBERS[tag])
    if tag in _PLAIN:
        return _PLAIN[tag]
    if tag in "sS":
        return r.text()
    if tag == "b":
        n = r.number(">i")
        raw = r.take(n)
        r.take(-n % 4)
        return raw.hex()
    if tag == "t":  # a time: seconds since 1900
        whole, rest = r.number(">I"), r.number(">I")
        return whole + rest / 2**32
    raise ValueError(f"there is no type {tag!r}")


def read(packet: bytes, _depth: int = 0) -> list[tuple[str, list]]:
    """(address, values) of each message, those of a bundle in their order. Their time is not waited for. Lists in a message are laid out flat."""
    if _depth > DEEPEST:
        raise ValueError("too many bundles in each other")
    r = _Reader(packet)
    if packet.startswith(b"#bundle\0"):
        r.take(16)
        out = []
        while r.at < len(packet):
            out += read(r.take(r.number(">i")), _depth + 1)
        return out
    address = r.text()
    if not address.startswith("/"):
        raise ValueError("it has no address")
    if r.at == len(packet):  # some programs leave the types out if there is no value
        return [(address, [])]
    tags = r.text()
    if not tags.startswith(","):
        raise ValueError("it does not say which values it has")
    return [(address, [_value(r, t) for t in tags[1:] if t not in "[]"])]
