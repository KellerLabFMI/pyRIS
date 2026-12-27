"""Volumes with a camera: a tunable lens or a piezo steps through the planes, one frame of every channel in each.

Any controller that follows a voltage fits: it is wired to an analog output of the board, which plays its steps from the same clock as the camera triggers.
The focus moves after the last row of the last camera has ended, and the next frame waits until it has settled. After a run, on Stop and on an error it goes
back to 0 µm. A voltage outside the limits is refused, never clipped.

The return from the last plane to the first is the largest step, and the time to settle has to be enough for it.
"""

from __future__ import annotations

from dataclasses import dataclass

FOCUS: dict = {
    "name": "Focus",
    "analog_line": "",  # output of the board, e.g. ao2. Empty: this setup has none
    "zero_v": 0.0,  # at 0 µm. The output has it whenever nothing runs, also from the start of the program on
    "um_per_v": None,  # measured at the sample; with a minus sign if more volts focus less deep
    "min_v": 0.0,  # refused outside: what the controller takes, and what is safe for the preparation
    "max_v": 5.0,
    "settle_ms": 15.0,  # after each step, also after the return to the first plane
    "planes": 1,
    "from_um": 0.0,
    "to_um": 0.0,
    "shown": 1,  # this plane is on the screen
}
MAX_PLANES = 10000


@dataclass(frozen=True)
class Steps:
    um: tuple
    volts: tuple
    rest_v: float
    settle_s: float

    @property
    def planes(self) -> int:
        return len(self.um)

    @property
    def moves(self) -> bool:
        return self.planes > 1 or self.um != (0.0,)

    def at(self, t: np.ndarray, move: int, cycle: int) -> np.ndarray:
        """Volts at the ticks t from the first trigger. move: tick in a cycle at which its frames have ended."""
        import numpy as np
        return np.asarray(self.volts, dtype=float)[np.maximum(0, (t - move) // cycle + 1) % self.planes]


def present(cfg: dict) -> bool:
    return bool(cfg["focus"]["analog_line"])


def steps(cfg: dict) -> Steps | None:
    """None: this setup has no such output. ValueError: what is wrong with the settings."""
    f = cfg["focus"]
    if not present(cfg):
        return None
    if not f["um_per_v"]:
        raise ValueError("Focus: enter how many µm the focus moves for 1 V (Settings, Focus steps).")
    n, rest, lo, hi = int(f["planes"]), float(f["zero_v"]), float(f["min_v"]), float(f["max_v"])
    if not 1 <= n <= MAX_PLANES:
        raise ValueError(f"Focus: 1 to {MAX_PLANES} planes are possible, not {n}.")
    if not -10 <= lo < hi <= 10:
        raise ValueError(f"Focus: {lo:g} to {hi:g} V is no range of a board's output (-10 to 10 V).")
    first, last = float(f["from_um"]), float(f["to_um"])
    import numpy as np  # not at the top: the settings are read before the logo is there
    um = np.linspace(first, last, n)
    if n > 1 and not float(f["settle_ms"]) > 0:
        raise ValueError("Focus: enter the time to settle after a step.")
    if n > 1 and first == last:
        raise ValueError("Focus: the first and the last plane are at the same depth.")
    volts = rest + um / float(f["um_per_v"])
    for name, v in (("0 µm", rest), *((f"{u:g} µm", v) for u, v in zip(um, volts))):
        if not lo - 1e-9 <= v <= hi + 1e-9:
            raise ValueError(f"Focus: {name} needs {v:.3f} V, outside {lo:g} to {hi:g} V.")
    return Steps(tuple(round(float(u), 3) for u in um), tuple(float(v) for v in volts), rest, max(0.0, float(f["settle_ms"])) * 1e-3)


def settle_s(cfg: dict) -> float:
    """What a frame has to wait for the focus, 0 without volumes."""
    f = cfg["focus"]
    return max(0.0, float(f["settle_ms"])) * 1e-3 if present(cfg) and int(f["planes"]) > 1 else 0.0


def problems(cfg: dict, clocked: bool, cameras) -> tuple[list, list]:
    """(errors, warnings) for a run of these cameras. clocked: the board plays its outputs from a clock."""
    from .config import camera_timed, exposure_inputs, plays_opto
    try:
        found = steps(cfg)
    except ValueError as error:
        return [str(error)], []
    if found is None:
        return [], []
    b, line = cfg["board"], str(cfg["focus"]["analog_line"]).lower()
    others = {str(b["galvo_x"]).lower(): "galvo x", str(b["galvo_y"]).lower(): "galvo y"} if plays_opto(cfg) else {}
    if others and cfg["laser"].get("power_control") == "analog":
        others[str(cfg["laser"].get("analog_line")).lower()] = "the power of the opto laser"
    errors = [f"Focus and {others[line]} are both on {line}: give each its own output."] if line in others else []
    if found.moves and (camera_timed(cfg) or not clocked):
        return [*errors, "The focus can be moved only by a board that triggers every frame from its own clock. This camera or board does not work that way."], []
    if found.planes == 1:
        return errors, []
    wired = exposure_inputs(cfg)
    bare = sorted(c for c in set(cameras) if not wired[c])
    return errors, [f"Camera {', '.join(map(str, bare))}: its exposure output is not wired to the board. If the camera misses a trigger, all planes after it "
                    "are shifted by one."] if bare else []
