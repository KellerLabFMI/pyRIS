"""The settings of the VR controller for the auxiliary recorder, which puts them into the .ach file of each recording.

Both programs run on the same computer. The controller writes this small file again every ten seconds and at once after
every change; the recorder reads it.
"""

from __future__ import annotations

import datetime
import json
import time
from pathlib import Path

from ..savefile import write_text
from .calibration import BallCalibration

EVERY_S = 10.0  # written so often without a change
FRESH_S = 30.0  # an older file: the controller has ended without saying so
NAMES = ("VR_controller.", "mfb.")  # so begin the names of its lines; others belong to the recorder


def write(file, running: bool, ach: dict) -> None:
    """ach: names and values as they are to be in the .ach file."""
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
    write_text(file, json.dumps({"written": now, "running": running, "ach": {k: str(v) for k, v in ach.items()}},
                                indent=1), safe=False)


def read(file, patient: bool = True) -> dict:
    """The lines for the .ach file; empty when the controller is not running. RuntimeError with the reason when they should be
    there and cannot be had. On Windows a file that is just replaced is missing for a moment (up to 40 ms were measured): patient waits 0.1 s
    before it says that there is none."""
    for last in (False, False, True):  # the file may just be replaced
        try:
            data = json.loads(Path(file).read_text(encoding="utf-8"))
            running, lines = data["running"], dict(data["ach"])
            age = (datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(data["written"])).total_seconds()
            break
        except FileNotFoundError:
            if last or not patient:
                return {}
            time.sleep(0.05)
        except (OSError, ValueError, KeyError, TypeError) as error:
            if last:
                raise RuntimeError(f"they cannot be read: {error}") from None
            time.sleep(0.05)
    if not running:
        return {}
    if abs(age) > FRESH_S:
        raise RuntimeError(f"it has not written them for {age:.0f} s, so it has probably ended without a stop")
    if wrong := [name for name in lines if not name.startswith(NAMES)]:
        raise RuntimeError(f"{wrong[0]} is not a name of the VR controller")
    return lines


def file_for(file, simulated: bool) -> Path:
    """Simulated programs have a file of their own, so that a real recording never gets the settings of a simulation."""
    file = Path(file)
    return file.with_name(f"{file.stem}_simulated{file.suffix}") if simulated else file


def ach_lines(cfg: dict, mode: str, playback_file: str, ball: BallCalibration | None = None) -> dict:
    """The names that VR_controller.vi wrote, as far as pyRIS has the setting, and new ones with pyris in their names.

    ball: with it, the way of the ball is the change of the recorded running signal (which wraps at +-10 V) x cm per volt."""
    p, b, o, g = cfg["perturbation"], cfg["feedback"], cfg["outputs"], cfg["flow_gain"]

    def number(v):
        return f"{float(v):.6f}"

    def several(values):
        return "".join(f" {float(v):g}" for v in values)
    main, vr = "mfb.", "VR_controller."
    return {
        main + "meanIPStime": number(p["mean_interval_s"]),
        main + "speedamplification": number(b["speed_gain"]),
        main + "rotspeedamplification": number(b["rotation_gain"]),
        main + "PSduration": number(p["duration_s"]),
        vr + "Feedback": mode == "feedback",
        vr + "Playback": mode in ("armed", "playback"),
        vr + "meanIPStime[s]": number(p["mean_interval_s"]),
        vr + "speedamplification": number(b["speed_gain"]),
        vr + "PSon": bool(p["on"]),
        vr + "rotationamplification": number(b["rotation_gain"]),
        vr + "restrictrot": bool(b["restrict_rotation"]),
        vr + "PSduration[s]": number(p["duration_s"]),
        vr + "RunAOON": bool(o["running"]),
        vr + "VisualflowAOON": bool(o["visual_flow"]),
        vr + "PSAOON": bool(o["perturbation"]),
        vr + "RotationAOON": bool(o["rotation"]),
        vr + "EnableextMMgate": bool(p["external_gate"]),
        vr + "PSvalues": several(p["numbers"]),
        vr + "EnableflexibleMMduration": bool(p["random_duration"]),
        vr + "PSrange[s]": number(p["range_s"]),
        vr + "PSdurations[s]": several(p["durations_s"]),
        vr + "pyris_PS_started_by": p["started_by"],
        vr + "pyris_PS_flow_left": f"{float(p['flow_left']):g}",  # x, of visual flow and rotation in number 1
        vr + "pyris_flow_gain_on": bool(g["on"]),
        vr + "pyris_flow_gain_factors": several(g["factors"]),
        vr + "pyris_flow_gain_interval[s]": number(g["mean_interval_s"]),
        vr + "pyris_flow_gain_range[s]": number(g["range_s"]),
        vr + "pyris_mode": mode,
        vr + "pyris_playback_file": Path(playback_file).name if mode in ("armed", "playback") else "",
        vr + "pyris_ball_calibrated": ball.date if ball else "",  # empty: running is only known in counts of the sensor
        vr + "pyris_running_cm_per_V": f"{ball.cm_per_v(float(b['speed_gain'])):.6g}" if ball else "",
        vr + "pyris_rotation_deg_per_V": f"{ball.deg_per_v(float(b['rotation_gain'])):.6g}" if ball and ball.deg_per_count else "",
        vr + "pyris_cm_per_count": f"{ball.cm_per_count:.6g}" if ball else "",
    }
