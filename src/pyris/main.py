"""Start the acquisition program: `uv run python -m pyris.main` (or `uv run pyris`).

The setup is the one that names this computer in the lab's private settings; otherwise the program asks.
`--rig NAME` chooses a setup, `--simulate` runs it without hardware. `--config path.yaml` uses a settings file outside
rigs/. `--profile NAME` opens this user profile without
asking (`--profile ""`: the rig's own settings). The command line shows in short what is done. With
`--debug` it shows all that goes into the log file (logs/): what is pressed, and each command to the engine and the devices.
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import sys
from pathlib import Path


def main(argv=None) -> int:
    mp.freeze_support()
    p = argparse.ArgumentParser(description="pyRIS, the acquisition program of the lab's setups")
    p.add_argument("--rig", default=None, help="setup: a folder in rigs/ (default: the one of this computer)")
    p.add_argument("--simulate", action="store_true", help="no hardware: every device is simulated")
    p.add_argument("--config", default=None, help="another settings file instead of a setup")
    p.add_argument("--profile", default=None, help='user profile to open without asking ("" for none)')
    p.add_argument("--debug", action="store_true", help="show everything that is done in the windows on this command line")
    a = p.parse_args(argv)

    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style

    from . import rigs
    from .engine import journal, profiles
    from .engine.config import load_config, private_missing

    try:
        known = {} if a.config else rigs.rigs()
    except ValueError as error:
        p.error(str(error))
    if a.rig and a.rig not in known:
        p.error(f"There is no setup {a.rig}. There are: {', '.join(known)}." if known else "--rig or --config, not both.")
    offered, rig, simulate = ([], "", a.simulate) if a.config else rigs.preselect(known)
    if a.rig:
        rig, offered = a.rig, [known[a.rig]]
        simulate = not known[rig].ready  # whoever names the setup means its hardware
        if not known[rig].available:
            p.error(rigs.why_not(known[rig]))
    simulate = simulate or a.simulate
    if rig and a.profile and a.rig and known[rig].units:
        p.error(f"{rig} has several setups, each with its own profiles: choose them on their pages.")

    journal.start(a.debug)
    from .gui.actions import Actions
    from .gui.theme import set_program_icon
    app = QtWidgets.QApplication(sys.argv[:1])
    set_program_icon(app)
    apply_style(app)  # the only place where the look is set
    apply_plot_style()
    Actions(app)
    from .gui import iris
    from .gui.base_window import free_memory_between_events, tell_unexpected_errors
    from .gui.profile_dialog import ProfileDialog
    from .gui.startup_panel import start_up
    tell_unexpected_errors()
    memory = free_memory_between_events()  # noqa: F841, has to live as long as the program

    name, path = a.profile, a.config or (known[rig].path if rig else None)
    if name is not None and not path:
        p.error("Say which setup: --rig NAME.")
    if name:
        try:
            profiles.load(name, path)
        except ValueError as error:
            p.error(str(error))
    iris.play()
    if name is None:
        dialog = ProfileDialog(path, rigs=offered, simulate=simulate)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return 0
        name, path, simulate = dialog.chosen, dialog.cfg_path, dialog.simulate
        if offered:
            rigs.remember(path.parent.name, simulate)
    if not simulate and private_missing(Path(path)):
        p.error(private_missing(Path(path)))
    journal.write("INFO", f"Setup {path}, profile {name or 'none'}" + (", simulated" if simulate else ""))
    if known and known[path.parent.name].units:
        from .gui.units_window import start
        code = start(app, known[path.parent.name], simulate)
        if code == 0:
            iris.play(closing=True)
        return code
    engine_name = known[path.parent.name].engine if known else load_config(path)["rig"].get("engine", "widefield")
    Engine, Window = rigs.load_class(engine_name), rigs.load_class(engine_name, window=True)
    while True:
        cfg = profiles.load(name, path) if name else load_config(path)
        cfg["_simulate"] = simulate
        engine = Engine(cfg)
        profiles.remember(name, path)
        win = Window(engine)
        win.show()
        start_up([win])
        code = app.exec()
        if win.next_profile is None:
            iris.play(closing=True)  # after the shutdown checklist has been closed, so that it hides nothing
            return code
        name = win.next_profile  # another profile was chosen: the engine has closed, start it with that one
        win.deleteLater()


if __name__ == "__main__":
    raise SystemExit(main())
