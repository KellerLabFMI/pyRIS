"""A simulated projector: it takes pictures at the usual rate and shows them nowhere. The small copy in the window of pyRIS is drawn
by the real shader if this PC has OpenGL 3.3; otherwise there is none, and the name says so."""

from __future__ import annotations

from ...engine.vr.device import Painter, Screen


class SimulatedScreen(Screen):
    driver, title, simulated = "simulated", "Simulated projector", True
    waits = False
    _context = None

    def open(self) -> str:
        self.period_s = 1 / float(self.cfg["simulation"]["refresh_hz"])
        try:
            import moderngl
            self._context = moderngl.create_standalone_context(require=330)
            self.painter = Painter(self._context)
        except Exception as error:
            self.label = f"{self.title} without a picture (no OpenGL 3.3 here: {error})"
        return self.label

    def show(self, picture: dict) -> None:
        """The caller keeps the time."""

    def close(self) -> None:
        context, self._context, self.painter = self._context, None, None
        if context is not None:
            context.release()
