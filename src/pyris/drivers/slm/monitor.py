"""Any SLM that is connected as a screen of this PC, over HDMI, DVI or DisplayPort: HOLOEYE, Hamamatsu (DVI), Santec (DVI), Thorlabs EXULUS, Meadowlark (HDMI).

The pattern is a grey picture over its whole screen (GLFW and OpenGL), pixel for pixel, drawn by a process of its own. How the phase follows the grey value is set
once with the program of its maker for the wavelength of the laser; slm.two_pi_level says the grey value for 2π.

Windows has to give the SLM its own resolution, 100 % scaling, no HDR and no colour profile, and it must not be the main screen: whatever lies on that screen
would be a pattern too.

Such an SLM cannot confirm that a pattern is on it. show() returns when two more pictures have gone out after it; what the electronics of the SLM needs on top
of that belongs into slm.settle_ms.

Not yet run with an SLM. CHECK there with a photodiode in the first order: from show() to the full light, and that this is less than slm.settle_ms."""

import multiprocessing as mp

from ...engine.device import Wire
from ...engine.twophoton.slm import OPTICS, Slm, pixels

VERTEX = """#version 330
void main() { gl_Position = vec4(gl_VertexID == 1 ? 3.0 : -1.0, gl_VertexID == 2 ? 3.0 : -1.0, 0.0, 1.0); }"""
FRAGMENT = """#version 330
uniform sampler2D picture;
uniform int height;
out vec4 colour;
void main() {
    float grey = texelFetch(picture, ivec2(gl_FragCoord.x, height - 1 - int(gl_FragCoord.y)), 0).r;
    colour = vec4(grey, grey, grey, 1.0);
}"""
MORE = 2  # pictures after the first one with a new pattern


class Painter:
    """Draws a pattern into a framebuffer of a ModernGL context. What the pattern does not cover is black."""

    def __init__(self, context, size):
        self.size = size
        self.program = context.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
        self.program["height"].value = size[1]
        self.texture = context.texture(size, 1, bytes(size[0] * size[1]), alignment=1)
        self.texture.filter = context.NEAREST, context.NEAREST
        self.triangle = context.vertex_array(self.program, [])

    def take(self, levels) -> None:
        self.texture.write(levels.tobytes(), viewport=(0, 0, levels.shape[1], levels.shape[0]), alignment=1)

    def draw(self, target) -> None:
        target.use()
        self.texture.use(0)
        self.triangle.render(vertices=3)

    def right(self, target, levels) -> bool:
        """Is each pixel in the framebuffer as it was given?"""
        import numpy as np
        there = np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(self.size[1], self.size[0], 3)[::-1]
        return bool((there[:levels.shape[0], :levels.shape[1]] == levels[..., None]).all())


def run(number, pipe) -> None:
    """The process that draws."""
    try:
        import glfw
        import moderngl
    except ImportError as error:
        pipe.send(("error", f"{error.name} is missing: install pyRIS with the packages of the virtual reality (extra vr-screen)"))
        return
    try:
        if not glfw.init():
            raise RuntimeError("Windows does not give access to its screens")
        monitors = glfw.get_monitors()
        if not 1 <= number <= len(monitors):
            raise RuntimeError(f"there is no screen {number}, only {len(monitors)}")
        if number == 1:
            raise RuntimeError("screen 1 is the main screen of the PC. Make another one the main screen in Windows, not the SLM")
        monitor = monitors[number - 1]
        mode, name = glfw.get_video_mode(monitor), glfw.get_monitor_name(monitor)
        size = mode.size.width, mode.size.height
        for hint, value in ((glfw.CONTEXT_VERSION_MAJOR, 3), (glfw.CONTEXT_VERSION_MINOR, 3), (glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE),
                            (glfw.OPENGL_FORWARD_COMPAT, True), (glfw.AUTO_ICONIFY, False), (glfw.FOCUS_ON_SHOW, False), (glfw.RED_BITS, 8), (glfw.GREEN_BITS, 8),
                            (glfw.BLUE_BITS, 8), (glfw.REFRESH_RATE, mode.refresh_rate)):
            glfw.window_hint(hint, value)
        window = glfw.create_window(*size, "pyRIS light modulator", monitor, None)
        if not window:
            raise RuntimeError(f"no OpenGL 3.3 window on screen {number}. Is the graphics driver installed?")
        glfw.set_input_mode(window, glfw.CURSOR, glfw.CURSOR_HIDDEN)
        glfw.make_context_current(window)
        glfw.swap_interval(1)
        context = moderngl.create_context(require=330)
        target, painter = context.detect_framebuffer(), Painter(context, size)
        pipe.send(("open", (name.decode(errors="replace") if isinstance(name, bytes) else name, size, mode.refresh_rate)))
        while True:
            glfw.poll_events()
            if glfw.window_should_close(window):  # Alt+F4 on the SLM is not the way to end it
                glfw.set_window_should_close(window, False)
            if glfw.get_window_attrib(window, glfw.ICONIFIED):
                raise RuntimeError("its window was taken off the screen")
            levels = pipe.recv() if pipe.poll(0.05) else ()
            if levels is None:
                return
            if len(levels):
                painter.take(levels)
                for k in range(1 + MORE):
                    painter.draw(target)
                    if not k and not painter.right(target, levels):
                        raise RuntimeError("the graphics driver changes the grey values")
                    glfw.swap_buffers(window)
                    context.finish()
                pipe.send(("shown", None))
    except (EOFError, BrokenPipeError):  # the program has ended
        pass
    except Exception as error:
        pipe.send(("error", str(error) or type(error).__name__))
    finally:
        glfw.terminate()


class MonitorSlm(Slm):
    driver, title = "monitor", "SLM connected as a screen"
    wiring = (Wire("slm.monitor", "Number of its screen", "number", hint="1 is the main screen of the PC, which it must not be"),
              Wire("slm.two_pi_level", "Grey value for 2π at the wavelength of the laser", "number", start=True, hint="256 if its own program has set 0 to 255 to the range 0 to 2π"),
              *OPTICS)
    OPEN_S, ANSWER_S = 20.0, 3.0
    process = pipe = None

    def open(self):
        self.need(self.d, "slm", "monitor", "pixels")
        ctx = mp.get_context("spawn")
        self.pipe, far = ctx.Pipe()
        self.process = ctx.Process(target=run, args=(int(self.d["monitor"]), far), name="pyris-slm", daemon=True)
        self.process.start()
        far.close()
        try:
            name, size, rate = self._answer("open", self.OPEN_S)
            wide, high = pixels(self.d)
            if size[0] < wide or size[1] < high:
                raise RuntimeError(f"screen {self.d['monitor']} has only {size[0]} x {size[1]} pixels in Windows")
            self.connected = True
            self.ready()
        except Exception:
            self.connected = False
            self._end()
            raise
        self.label = f"{name}, screen {self.d['monitor']}, {size[0]} x {size[1]} at {rate} Hz"

    def _answer(self, kind, seconds):
        try:
            if not self.pipe.poll(seconds):
                raise RuntimeError("the window on its screen does not answer")
            got, data = self.pipe.recv()
        except (EOFError, OSError):
            raise RuntimeError("the window on its screen has ended") from None
        if got != kind:
            raise RuntimeError(data)
        return data

    def _write(self, levels):
        try:
            self.pipe.send(levels)
        except OSError:
            raise RuntimeError("the window on its screen has ended") from None
        self._answer("shown", self.ANSWER_S)

    def status(self):
        if not self.process.is_alive():
            raise RuntimeError("the window on its screen has ended")
        return super().status()

    def _end(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            self.pipe.send(None)
        except OSError:
            pass
        process.join(timeout=3)
        if process.is_alive():
            process.terminate()
        self.pipe.close()

    def close(self):
        try:
            super().close()
        finally:
            self._end()
