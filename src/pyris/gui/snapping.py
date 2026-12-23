"""Windows that snap to each other while the user drags or resizes them.

The geometry (snap) knows nothing of Qt or Windows. SnapDrag applies it to the native move and size messages of Windows,
because a window that is moved from outside during such a drag jumps back and forth. Elsewhere nothing snaps.
"""

from __future__ import annotations

import sys

DISTANCE = 12  # px on a screen of 100 %


def _nearest(lines, distance):
    """The smallest of these shifts, if it is within the distance."""
    return min((s for s in lines if abs(s) <= distance), key=abs, default=0)


def snap(rect, others, area, distance, edges=None):
    """rect, others and area: (left, top, right, bottom); area is the screen without its task bar, or None. edges: the ones
    that are dragged, some of "ltrb"; None moves the whole window. Gives the rect with its edges on those of a close window:
    beside it, or in line with it."""
    out = list(rect)
    for lo, hi, names, a, b in ((0, 2, "lr", 1, 3), (1, 3, "tb", 0, 2)):
        near = [o for o in others if out[a] <= o[b] + distance and out[b] >= o[a] - distance]
        if edges is None:
            shifts = [x for o in near for x in (o[hi] - out[lo], o[lo] - out[hi], o[lo] - out[lo], o[hi] - out[hi])]
            if area:
                shifts += [area[lo] - out[lo], area[hi] - out[hi]]
            by = _nearest(shifts, distance)
            out[lo] += by
            out[hi] += by
            continue
        for edge, name in ((lo, names[0]), (hi, names[1])):
            if name in edges:
                shifts = [o[k] - out[edge] for o in near for k in (lo, hi)] + ([area[edge] - out[edge]] if area else [])
                out[edge] += _nearest(shifts, distance)
    return tuple(out)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    WM_SIZING, WM_MOVING, WM_ENTERSIZEMOVE = 0x0214, 0x0216, 0x0231
    EDGES = {1: "l", 2: "r", 3: "t", 4: "lt", 5: "rt", 6: "b", 7: "lb", 8: "rb"}  # WMSZ_...

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    _user, _dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")  # own copies: the types below are only for here
    _user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    _user.MonitorFromPoint.restype = wintypes.HMONITOR
    _user.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    _dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

    def _tuple(r):
        return r.left, r.top, r.right, r.bottom

    def window_rect(hwnd):
        r = wintypes.RECT()
        _user.GetWindowRect(hwnd, ctypes.byref(r))
        return _tuple(r)

    def seen_rect(hwnd):
        """Without the invisible border by which Windows makes a window larger than it looks."""
        r = wintypes.RECT()
        if _dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)):  # DWMWA_EXTENDED_FRAME_BOUNDS
            return window_rect(hwnd)
        return _tuple(r)

    def _cursor():
        p = wintypes.POINT()
        _user.GetCursorPos(ctypes.byref(p))
        return p

    def _work_area(at):
        info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
        monitor = _user.MonitorFromPoint(at, 2)  # the nearest
        return _tuple(info.rcWork) if _user.GetMonitorInfoW(monitor, ctypes.byref(info)) else None

    class SnapDrag:
        """Of one window. message() from its nativeEvent; True: Windows is to use the changed rectangle."""

        def __init__(self, hwnd, others, scale):
            """hwnd(), others(): handles; scale(): of the screen, 1.0 for 100 %."""
            self.hwnd, self.others, self.scale = hwnd, others, scale
            self._grip = self._border = None

        def message(self, address: int) -> bool:
            msg = wintypes.MSG.from_address(address)
            if msg.message == WM_ENTERSIZEMOVE:
                self._begin()
            elif msg.message in (WM_MOVING, WM_SIZING):
                if self._border is None:
                    self._begin()
                r = wintypes.RECT.from_address(msg.lParam)
                self._snap(r, None if msg.message == WM_MOVING else EDGES.get(msg.wParam, ""))
                return True
            return False

        def _begin(self):
            real, seen, at = window_rect(self.hwnd()), seen_rect(self.hwnd()), _cursor()
            self._border = tuple(s - r for r, s in zip(real, seen))
            self._grip = at.x - real[0], at.y - real[1]

        def _snap(self, r, edges):
            at = _cursor()
            now = _tuple(r)
            if edges is None:  # where the mouse has it: from the last, snapped place a slow drag would never get away
                x, y = at.x - self._grip[0], at.y - self._grip[1]
                now = x, y, x + r.right - r.left, y + r.bottom - r.top
            seen = tuple(a + b for a, b in zip(now, self._border))
            to = snap(seen, [seen_rect(h) for h in self.others()], _work_area(at), round(DISTANCE * self.scale()), edges)
            r.left, r.top, r.right, r.bottom = (a - b for a, b in zip(to, self._border))
else:
    SnapDrag = None
