"""The settings of the VR controller for the auxiliary recorder, which puts them into the .ach file of each recording.

Both programs run on the same computer. The controller writes this small file again every few seconds and after every
change; the recorder reads it. No imports from the rest of the engine.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path

from ..savefile import write_text

FRESH_S = 15.0  # an older file: the controller has ended without saying so


def write(file, running: bool, ach: dict) -> None:
    """ach: names and values as they are to be in the .ach file."""
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
    write_text(file, json.dumps({"written": now, "running": running, "ach": {k: str(v) for k, v in ach.items()}},
                                indent=1), safe=False)


def read(file) -> dict:
    """The lines for the .ach file; empty when the controller is not running. RuntimeError if the file is unreadable."""
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
        age = datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(data["written"])
        return dict(data["ach"]) if data["running"] and abs(age.total_seconds()) < FRESH_S else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError(f"The settings of the VR controller cannot be read: {error}") from None


def ach_lines(cfg: dict, mode: str, playback_file: str) -> dict:
    """The names that VR_controller.vi wrote, as far as pyRIS has the setting, and three new ones that begin with pyris."""
    p, b, o = cfg["perturbation"], cfg["feedback"], cfg["outputs"]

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
        "pyris.vr_mode": mode,
        "pyris.vr_playback_file": Path(playback_file).name if mode in ("armed", "playback") else "",
    }
