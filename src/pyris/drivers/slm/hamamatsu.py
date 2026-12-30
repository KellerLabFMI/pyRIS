"""Hamamatsu LCOS-SLM (X15213 and alike) on its USB port, over hpkSLMdaLV.dll, which comes with it. On its DVI port it is a screen (monitor.py).

The calls were looked up in slmsuite (github.com/slmsuite, MIT license). The controller has to be in USB mode; pyRIS does not switch it, because it then has to
start anew. The grey value for 2π (slm.two_pi_level) and the picture for the correction are for one wavelength, both in its papers.

Not yet run with an SLM. CHECK there, with the laser blocked: how long a pattern takes over USB (slm.write_ms); and with the power meter that the first order
gets the light, not the zero order."""

import ctypes
import os
from ctypes import byref, c_double, c_int32, c_uint8, c_uint32
from pathlib import Path

import numpy as np

from ...engine.device import Wire
from ...engine.twophoton.slm import OPTICS, Slm


class HamamatsuSlm(Slm):
    driver, title = "hamamatsu", "Hamamatsu LCOS-SLM on USB"
    wiring = (Wire("slm.library_folder", "Folder with hpkSLMdaLV.dll and hpkSLMda.dll", "file"),
              Wire("slm.two_pi_level", "Grey value for 2π at the wavelength of the laser", "number", start=True, hint="In the papers of the SLM"), *OPTICS)
    LIBRARY = "hpkSLMdaLV.dll"
    dll = board = None

    def open(self):
        self.need(self.d, "slm", "library_folder", "pixels")
        file = Path(self.d["library_folder"]) / self.LIBRARY
        if not file.is_file():
            raise RuntimeError(f"{file.name} is not in {file.parent}")
        self.dll = self._load(file)
        boards = (c_uint8 * 1)()
        if self.dll.Open_Dev(boards, c_int32(1)) < 1:
            raise RuntimeError("no SLM found on USB. Is it on, and is the program of Hamamatsu closed?")
        self.boards, self.board = boards, c_uint8(boards[0])
        try:
            mode = c_uint32(0)
            self._call("Mode_Check", self.board, byref(mode))
            if mode.value != 1:
                raise RuntimeError("its controller is set to DVI. Set it to USB with the program of Hamamatsu, or use it as a screen")
            self.connected = True
            self.ready()
        except Exception:
            self.connected = False
            self._let_go()
            raise
        self.label = f"Hamamatsu LCOS-SLM, {self.size[0]} x {self.size[1]} pixels"

    @staticmethod
    def _load(file):
        with os.add_dll_directory(str(file.parent)):  # for the second library that it needs
            return ctypes.WinDLL(str(file))

    def _call(self, name, *args):
        if getattr(self.dll, name)(*args) != 1:
            raise RuntimeError(f"it reports an error after {name}")

    def _write(self, levels):
        image = np.ascontiguousarray(levels, np.uint8)
        self._call("Write_FMemArray", self.board, image.ctypes.data_as(ctypes.POINTER(c_uint8)), c_int32(image.size), c_uint32(self.size[0]),
                   c_uint32(self.size[1]), c_uint32(0))
        self._call("Change_DispSlot", self.board, c_uint32(0))

    def status(self):
        head, controller = c_double(0), c_double(0)
        self._call("Check_Temp", self.board, byref(head), byref(controller))  # also tells whether it is still there
        return {**super().status(), "celsius": round(head.value, 1)}

    def _let_go(self):
        dll, self.dll = self.dll, None
        if dll is not None and self.board is not None:
            dll.Close_Dev(self.boards, c_int32(1))

    def close(self):
        try:
            super().close()
        finally:
            self._let_go()
