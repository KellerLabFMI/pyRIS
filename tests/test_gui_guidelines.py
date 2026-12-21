"""Checks from the Keller lab GUI guidelines that can be automated (guidelines/06-checklist.md)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "wfacq"


def _files(folder):
    return sorted(p for p in folder.rglob("*.py"))


def test_no_colour_codes_style_sheets_or_fonts_outside_labstyle():
    pattern = re.compile(r"#[0-9A-Fa-f]{6}\b|setStyleSheet|QFont\(")
    found = [f"{p.relative_to(ROOT)}:{i + 1}: {line.strip()}"
             for p in _files(SRC) for i, line in enumerate(p.read_text(encoding="utf-8").splitlines())
             if pattern.search(line)]
    assert not found, "\n".join(found)


def test_engine_has_no_widgets_no_labstyle_and_no_gui_code():
    pattern = re.compile(r"QtWidgets|labstyle|from \.\.gui|wfacq\.gui")
    found = [str(p.relative_to(ROOT)) for p in _files(SRC / "engine") if pattern.search(p.read_text(encoding="utf-8"))]
    assert not found, found


def test_gui_does_not_call_device_libraries_or_sleep():
    pattern = re.compile(r"import (pco|nidaqmx|serial)\b|from (pco|nidaqmx|serial)\b|time\.sleep\(")
    found = [str(p.relative_to(ROOT)) for p in _files(SRC / "gui") if pattern.search(p.read_text(encoding="utf-8"))]
    assert not found, found


def test_labstyle_is_present_and_names_its_version():
    from labstyle import STYLE_VERSION
    assert STYLE_VERSION in (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def test_snapshot_png_is_16_bit_and_lossless(tmp_path):
    import struct
    import zlib

    import numpy as np

    from wfacq.engine.files import write_png16
    frame = (np.arange(6 * 5, dtype=np.uint16).reshape(6, 5) * 2000 + 7).astype(np.uint16)
    write_png16(tmp_path / "a.png", frame)
    data = (tmp_path / "a.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    w, h, depth, colour = struct.unpack(">IIBB", data[16:26])
    assert (w, h, depth, colour) == (5, 6, 16, 0)
    n = struct.unpack(">I", data[33:37])[0]
    raw = np.frombuffer(zlib.decompress(data[41:41 + n]), dtype=np.uint8).reshape(6, 11)
    assert np.array_equal(raw[:, 1:].copy().view(">u2"), frame)
