"""The functions of liboni that a board with ONI (Open Neuro Interface) needs, called with ctypes.

liboni belongs to Open Ephys (github.com/open-ephys/liboni, MIT licence). Its files, and the one of FTDI for the USB chip, are not in this
repository: Open Ephys puts them on the computer together with its plugin for the board.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import POINTER, byref, c_char_p, c_int, c_size_t, c_uint32, c_uint64, c_void_p
from pathlib import Path

import numpy as np

DEVICES, DEVICE_COUNT, RUNNING, RESET, RESET_COUNTER, ADDRESS, LARGEST, BLOCK_READ, CUSTOM = 0, 1, 2, 3, 6, 7, 8, 10, 12  # options of a context
USB_DRIVER, PCIE_DRIVER = "ft600", "riffa"  # how the board is connected: the USB chip of the acquisition board, the PCI Express card of ONIX
NAMES = {"win32": "liboni.dll", "darwin": "liboni.dylib"}


class Device(ctypes.Structure):
    """What a board says about one of its devices."""
    _fields_ = [("address", c_uint32), ("id", c_uint32), ("version", c_uint32), ("read_size", c_uint32), ("write_size", c_uint32)]


class _Frame(ctypes.Structure):
    _fields_ = [("time", c_uint64), ("device", c_uint32), ("size", c_uint32), ("data", c_void_p)]


def open_ephys_folders() -> list[Path]:
    """Where the plugins of Open Ephys put the libraries of the makers, the newest first."""
    homes = [Path(os.environ[k]) / "Open Ephys" for k in ("LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES") if os.environ.get(k)]
    return [p for home in homes for p in (*sorted(home.glob("shared-api*"), reverse=True), home / "shared")]


def find_library(folder: str = "", comes_with: str = "the plugin for the acquisition board of Open Ephys") -> Path:
    """The library in this folder, or where Open Ephys has put it. RuntimeError if it is not there."""
    name = NAMES.get(sys.platform, "liboni.so")
    for p in [Path(folder)] if folder else open_ephys_folders():
        if (p / name).is_file():
            return p / name
    raise RuntimeError(f"{name} is not in {folder}." if folder else
                       f"{name} was not found. It comes with {comes_with}; its folder is entered in "
                       "electrodes.library.")


class Oni:
    """One board. Every call that fails is a RuntimeError with the words of the library."""

    def __init__(self, library: Path):
        if hasattr(os, "add_dll_directory"):
            self._folder = os.add_dll_directory(str(library.parent))  # for the libraries that this one loads
        self._lib = lib = ctypes.CDLL(str(library))
        for name, result, *arguments in (
                ("create_ctx", c_void_p, c_char_p), ("init_ctx", c_int, c_void_p, c_int), ("destroy_ctx", c_int, c_void_p),
                ("set_opt", c_int, c_void_p, c_int, c_void_p, c_size_t),
                ("get_opt", c_int, c_void_p, c_int, c_void_p, POINTER(c_size_t)), ("read_reg", c_int, c_void_p, c_uint32, c_uint32, POINTER(c_uint32)),
                ("write_reg", c_int, c_void_p, c_uint32, c_uint32, c_uint32), ("read_frame", c_int, c_void_p, POINTER(POINTER(_Frame))),
                ("create_frame", c_int, c_void_p, POINTER(POINTER(_Frame)), c_uint32, c_void_p, c_size_t),
                ("write_frame", c_int, c_void_p, POINTER(_Frame)), ("destroy_frame", None, POINTER(_Frame)), ("error_str", c_char_p, c_int)):
            function = getattr(lib, f"oni_{name}")
            function.restype, function.argtypes = result, arguments
        self._ctx = None

    def _check(self, code: int, doing: str) -> int:
        if code < 0:
            raise RuntimeError(f"{doing}: {(self._lib.oni_error_str(code) or b'').decode(errors='replace')} ({code})")
        return code

    def open(self, driver: str = USB_DRIVER) -> None:
        ctx = self._lib.oni_create_ctx(driver.encode())
        if not ctx:
            raise RuntimeError(f"The library for the USB chip (onidriver_{driver}, FTD3XX) could not be loaded." if driver == USB_DRIVER else
                               f"The library onidriver_{driver} could not be loaded. It belongs beside liboni.")
        self._ctx = c_void_p(ctx)
        try:
            self._check(self._lib.oni_init_ctx(self._ctx, -1), "No board was found, or another program uses it")
        except RuntimeError:
            self.close()
            raise

    def close(self) -> None:
        ctx, self._ctx = self._ctx, None
        if ctx is not None:
            self._lib.oni_destroy_ctx(ctx)

    def set_option(self, option: int, value: int) -> None:
        v = c_uint32(value)
        self._check(self._lib.oni_set_opt(self._ctx, option, byref(v), 4), f"Option {option} of the board")

    def option(self, option: int) -> int:
        v, size = c_uint32(), c_size_t(4)
        self._check(self._lib.oni_get_opt(self._ctx, option, byref(v), byref(size)), f"Option {option} of the board")
        return v.value

    def devices(self) -> dict[int, Device]:
        """{address: device}. Another one after a reset, if a headstage came or went."""
        table = (Device * self.option(DEVICE_COUNT))()
        size = c_size_t(ctypes.sizeof(table))
        self._check(self._lib.oni_get_opt(self._ctx, DEVICES, table, byref(size)), "The list of the devices")
        return {d.address: d for d in table}

    def read(self, device: int, address: int) -> int:
        v = c_uint32()
        self._check(self._lib.oni_read_reg(self._ctx, device, address, byref(v)), "Reading a register")
        return v.value

    def write(self, device: int, address: int, value: int) -> None:
        self._check(self._lib.oni_write_reg(self._ctx, device, address, value & 0xFFFFFFFF), "Writing a register")

    def send(self, device: int, words: list[int]) -> None:
        """A frame of 32 bit numbers for a device of the board."""
        frame, data = POINTER(_Frame)(), (c_uint32 * len(words))(*words)
        self._check(self._lib.oni_create_frame(self._ctx, byref(frame), device, data, 4 * len(words)), "Making a frame")
        try:
            self._check(self._lib.oni_write_frame(self._ctx, frame), "Sending a frame")
        finally:
            self._lib.oni_destroy_frame(frame)

    def frames(self, device: int, count: int, size: int) -> np.ndarray:
        """The next frames of this device, bytes [count x size]; waits for them. Those of other devices are left out."""
        out = np.empty((count, size), np.uint8)
        to, move = out.ctypes.data, ctypes.memmove
        take, drop, ctx = self._lib.oni_read_frame, self._lib.oni_destroy_frame, self._ctx
        pointer = POINTER(_Frame)()
        where = byref(pointer)
        k = 0
        while k < count:
            code = take(ctx, where)
            if code < 0:
                self._check(code, "The board does not send any more")
            f = pointer.contents
            if f.device == device:
                if f.size != size:
                    drop(pointer)
                    raise RuntimeError(f"The board sends {f.size} bytes for a sample, not {size}.")
                move(to + k * size, f.data, size)
                k += 1
            drop(pointer)
        return out

    def frames_with(self, device: int, count: int, size: int, held: dict[int, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        """The next frames of this device, and beside each what the others have sent last: (bytes [count x size], bytes [count x all of held]).
        held: {device: its last frame, uint8}, filled here and kept from one call to the next. The others may send much more often."""
        out, beside = np.empty((count, size), np.uint8), np.empty((count, sum(len(h) for h in held.values())), np.uint8)
        to, to_beside, move = out.ctypes.data, beside.ctypes.data, ctypes.memmove
        places, at = [], 0
        for h in held.values():
            places.append((at, h.ctypes.data, len(h)))
            at += len(h)
        others = {d: (h.ctypes.data, len(h)) for d, h in held.items()}
        take, drop, ctx = self._lib.oni_read_frame, self._lib.oni_destroy_frame, self._ctx
        pointer = POINTER(_Frame)()
        where = byref(pointer)
        k = 0
        while k < count:
            code = take(ctx, where)
            if code < 0:
                self._check(code, "The board does not send any more")
            f = pointer.contents
            source = f.device
            if source == device:
                if f.size != size:
                    drop(pointer)
                    raise RuntimeError(f"The board sends {f.size} bytes for a sample, not {size}.")
                move(to + k * size, f.data, size)
                for at, data, n in places:
                    move(to_beside + k * beside.shape[1] + at, data, n)
                k += 1
            elif source in others:
                data, n = others[source]
                move(data, f.data, min(n, f.size))
            drop(pointer)
        return out, beside
