"""Meadowlark SLMs on a PCIe card (512, 1024 and 1920 pixels), over Blink_C_wrapper.dll, which comes with their Blink software.

The library exists in several versions whose calls take different arguments. They are counted in the header beside it, Blink_C_wrapper.h, and a version that
is not known here is refused. The meaning of the arguments was looked up in slmsuite (github.com/slmsuite, MIT license).

The LUT file is the one for this SLM and the wavelength of the laser: with it the phase follows the grey value, and 256 grey values are 2π.

SLMs of Meadowlark on an HDMI cable are used as a screen (monitor.py).

Not yet run with an SLM. CHECK there, with the laser blocked: the pattern is on the SLM when show() returns; and with the power meter that the first order
gets the light, not the zero order."""

import ctypes
import re
from pathlib import Path

from ...engine.device import Wire
from ...engine.twophoton.slm import OPTICS, Slm

ANSWER_MS = 2000


def arguments(header: str, name: str) -> int:
    """How many this function takes, by the header; -1: it is not there."""
    header = re.sub(r"/\*.*?\*/|//[^\n]*", "", header, flags=re.S)
    found = re.search(rf"\b{name}\s*\(([^)]*)\)", header)
    if not found:
        return -1
    inside = found.group(1).strip()
    return 0 if inside in ("", "void") else inside.count(",") + 1


class MeadowlarkSlm(Slm):
    driver, title = "meadowlark", "Meadowlark SLM on a PCIe card"
    wiring = (Wire("slm.library_folder", "Folder with Blink_C_wrapper.dll and Blink_C_wrapper.h", "file"),
              Wire("slm.lut_file", "LUT file of this SLM for the wavelength of the laser", "file"), *OPTICS)
    LIBRARY, HEADER, BOARD = "Blink_C_wrapper.dll", "Blink_C_wrapper.h", 1
    dll = None

    def open(self):
        self.need(self.d, "slm", "library_folder", "lut_file")
        folder, lut = Path(self.d["library_folder"]), Path(self.d["lut_file"])
        for file in (folder / self.LIBRARY, folder / self.HEADER, lut):
            if not file.is_file():
                raise RuntimeError(f"{file.name} is not in {file.parent}")
        header = (folder / self.HEADER).read_text(encoding="utf-8", errors="replace")
        create, self.takes = arguments(header, "Create_SDK"), arguments(header, "Write_image")
        if create != 2 or self.takes not in (3, 6, 8):
            raise RuntimeError(f"this version of {self.LIBRARY} is not known (Create_SDK takes {create} arguments, Write_image {self.takes}). Older cards for 512 pixels "
                               "and SLMs on an HDMI cable have others")
        self.dll = self._load(folder / self.LIBRARY)
        boards, okay = ctypes.c_uint(0), ctypes.c_int(-1)
        self.dll.Create_SDK(ctypes.byref(boards), ctypes.byref(okay))
        try:
            if boards.value < 1 or okay.value not in (0, 1):
                raise RuntimeError(f"no SLM found. {self._why()}Is it on, and are the programs of Meadowlark closed?")
            board = ctypes.c_int(self.BOARD)
            depth = self.dll.Get_image_depth(board)
            if depth != 8:
                raise RuntimeError(f"it takes {depth} bits for a pixel; only 8 are possible here")
            if self.dll.Load_LUT_file(board, str(lut).encode()) != 1:
                raise RuntimeError(f"it does not take the LUT file {lut.name}. {self._why()}")
            self.connected = True
            self.ready((self.dll.Get_image_width(board), self.dll.Get_image_height(board)))
        except Exception:
            self.connected = False
            self._let_go()
            raise
        self.label = f"Meadowlark SLM {self.dll.Read_Serial_Number(board)}, {self.size[0]} x {self.size[1]} pixels"

    @staticmethod
    def _load(file):
        return ctypes.CDLL(str(file))

    def _why(self) -> str:
        try:
            self.dll.Get_last_error_message.restype = ctypes.c_char_p
            text = self.dll.Get_last_error_message()
        except AttributeError:  # not in every version
            return ""
        return f"It says: {text.decode(errors='replace').strip()}. " if text else ""

    def _write(self, levels):
        board, image, wait = ctypes.c_uint(self.BOARD), levels.ctypes.data_as(ctypes.POINTER(ctypes.c_ubyte)), ctypes.c_uint(ANSWER_MS)
        no = ctypes.c_bool(False)  # no trigger, not in the middle of a refresh, no output pulses
        rest = {3: (), 6: (no, no, no), 8: (ctypes.c_uint(levels.size), no, no, no, no)}[self.takes]
        if self.dll.Write_image(board, image, *rest, wait) != 1:
            raise RuntimeError(f"the pattern was not taken. {self._why()}".strip())
        if self.dll.ImageWriteComplete(board, wait) != 1:
            raise RuntimeError(f"the pattern was not confirmed. {self._why()}".strip())

    def _let_go(self):
        dll, self.dll = self.dll, None
        if dll is not None:
            dll.Delete_SDK()

    def close(self):
        try:
            super().close()
        finally:
            self._let_go()
