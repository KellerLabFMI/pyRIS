"""The projector as a screen of this PC: a window without a frame over the whole screen (GLFW), drawn with OpenGL 3.3 (ModernGL).

It keeps the resolution and the rate that Windows has set for the projector.
Not yet run on a projector.
"""

from __future__ import annotations

import statistics
import time

from ...engine.device import Wire
from ...engine.vr.device import Painter, Screen


class Projector(Screen):
    driver, title = "projector", "Projector"
    wiring = (Wire("screen.monitor", "Number of its screen", "number", hint="1 is the first screen of the PC"),)
    window = None
    CHECKED = 40  # pictures at the start, to see that they come at the projector's rate

    def open(self) -> str:
        import glfw
        import moderngl
        number = int(self.cfg["screen"]["monitor"])
        if number < 1:
            raise RuntimeError("the screen number of the projector is not entered (screen.monitor).")
        if not glfw.init():
            raise RuntimeError("Windows does not give access to its screens.")
        self._glfw = glfw
        monitors = glfw.get_monitors()
        names = [glfw.get_monitor_name(m) for m in monitors]
        names = [n.decode(errors="replace") if isinstance(n, bytes) else n for n in names]
        if number > len(monitors):
            raise RuntimeError(f"there is no screen {number}. There are: " + ", ".join(f"{i} {n}" for i, n in enumerate(names, 1)))
        monitor, name = monitors[number - 1], names[number - 1]
        self.check_identity(name)
        mode = glfw.get_video_mode(monitor)
        for hint, value in ((glfw.CONTEXT_VERSION_MAJOR, 3), (glfw.CONTEXT_VERSION_MINOR, 3),
                            (glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE), (glfw.OPENGL_FORWARD_COMPAT, True),
                            (glfw.AUTO_ICONIFY, False),  # it stays when the window of pyRIS is clicked
                            (glfw.RED_BITS, mode.bits.red), (glfw.GREEN_BITS, mode.bits.green), (glfw.BLUE_BITS, mode.bits.blue),
                            (glfw.REFRESH_RATE, mode.refresh_rate)):
            glfw.window_hint(hint, value)
        self.window = glfw.create_window(mode.size.width, mode.size.height, "pyRIS virtual reality", monitor, None)
        if not self.window:
            raise RuntimeError(f"no OpenGL 3.3 window on screen {number}. Is the graphics driver installed?")
        glfw.set_input_mode(self.window, glfw.CURSOR, glfw.CURSOR_HIDDEN)
        glfw.make_context_current(self.window)
        glfw.swap_interval(1)
        self._context = moderngl.create_context(require=330)
        self.painter = Painter(self._context)
        self._target = self._context.detect_framebuffer()
        self.period_s = 1 / max(1, mode.refresh_rate)
        rate = self._measured_rate()
        if not 0.9 < rate * self.period_s < 1.1:
            raise RuntimeError(f"the pictures come at {rate:.0f} Hz, but the projector runs at {mode.refresh_rate} Hz. Is waiting for the "
                               "screen (V-Sync) switched off in the graphics driver?")
        self.period_s = 1 / rate
        self.label = f"{name}, screen {number}, {mode.size.width} x {mode.size.height} at {rate:.1f} Hz"
        return self.label

    def _swap(self):
        self._glfw.swap_buffers(self.window)
        self._context.finish()  # returns when the picture was taken, not when it is in a queue

    def _measured_rate(self) -> float:
        times = []
        for _ in range(self.CHECKED):
            self._target.use()
            self._context.clear()
            self._swap()
            times.append(time.perf_counter())
        return 1 / statistics.median(b - a for a, b in zip(times[5:], times[6:]))

    def show(self, picture: dict) -> None:
        self._glfw.poll_events()
        if self._glfw.window_should_close(self.window):  # Alt+F4 on the projector is not the way to end it
            self._glfw.set_window_should_close(self.window, False)
        self.painter.draw(self._target, picture)
        self._swap()

    def close(self) -> None:
        window, self.window = self.window, None
        if window:
            self._glfw.destroy_window(window)
            self._glfw.terminate()
