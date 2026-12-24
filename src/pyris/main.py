"""Start the acquisition program: `uv run python -m pyris.main` (or `uv run pyris`).

The setup is the one that names this computer in the lab's private settings; otherwise the program asks.
`--rig NAME` chooses a setup, `--simulate` runs it without hardware. `--config path.yaml` uses a settings file outside
rigs/. `--profile NAME` opens this user profile without
asking (the user, or `USER/PROFILE` if it is not the first one; `--profile ""`: the rig's own settings). The command line shows in short what is done. With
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

    from .engine.pace import Steps
    steps = Steps()  # their times go into the log file
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style

    from . import rigs
    from .engine import journal, newrig, profiles, users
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

    steps("Qt and the setups loaded")
    journal.start(a.debug)
    from .gui.actions import Actions
    from .gui import theme
    users.start(journal.write)  # looks for newer profiles on the NAS while the logo is shown
    name, path = a.profile, a.config or (known[rig].path if rig else None)
    root = users.folder(path)

    def theme_of(profile: str) -> str:
        return users.theme(profiles.split(profile)[0], root)
    app = QtWidgets.QApplication(sys.argv[:1])
    theme.set_program_icon(app)
    theme.use(theme_of(profiles.last_user(path) if name is None else name))
    apply_style(app)  # the only place where the look is set
    apply_plot_style()
    Actions(app)
    from .gui import iris
    from .gui.base_window import free_memory_between_events, tell_unexpected_errors
    from .gui.profile_dialog import ProfileDialog
    from .gui.startup_panel import opened, start_up
    steps("modules of the windows loaded")
    tell_unexpected_errors()
    memory = free_memory_between_events()  # noqa: F841, has to live as long as the program

    if name is not None and not path:
        p.error("Say which setup: --rig NAME.")
    if name:
        try:
            profiles.load(name, path)
        except ValueError as error:
            p.error(str(error))
    steps("ready for the logo")
    iris.play()
    steps("logo", own=False)
    if name is None:
        users.wait_first(1)
        dialog = ProfileDialog(path, rigs=offered, simulate=simulate)
        steps("dialog for the profile made")
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return 0
        name, path, simulate = dialog.chosen, dialog.cfg_path, dialog.simulate
        theme.wear(app, theme_of(name))
        if offered:
            known = rigs.rigs()  # one may have been made or changed there
            rigs.remember(path.parent.name, simulate)
        steps("choice of the user", own=False)
    if not simulate and private_missing(Path(path)):
        p.error(private_missing(Path(path)))
    journal.write("INFO", f"Setup {path}, profile {name or 'none'}" + (", simulated" if simulate else ""))
    if known and known[path.parent.name].units:
        from .gui.units_window import start
        code = start(app, known[path.parent.name], simulate, steps, user=name)
        users.finish()
        if code == 0:
            iris.play(closing=True)
        return code
    engine_name = known[path.parent.name].engine if known else load_config(path)["rig"].get("engine", "widefield")
    Engine, Window = rigs.load_class(engine_name), rigs.load_class(engine_name, window=True)
    steps("modules of the setup loaded")
    while True:
        cfg = profiles.load(name, path) if name else load_config(path)
        cfg["_simulate"] = simulate
        if newrig.refusal(cfg):
            journal.write("ERROR", newrig.refusal(cfg))
            QtWidgets.QMessageBox.critical(None, f"pyRIS {Path(path).parent.name}", newrig.refusal(cfg))
            users.finish()
            return 1
        engine = Engine(cfg)
        for what in newrig.not_checked(cfg):
            engine._msg(f"{what}: not the device that was checked at this setup.", "WARN")
        steps("settings read, processes of the devices started")
        profiles.remember(name, path)
        win = Window(engine)
        steps("window made")
        win.show()
        start_up([win])
        opened(win, steps)
        code = app.exec()
        if win.next_profile is None:
            users.finish()
            iris.play(closing=True)  # after the shutdown checklist has been closed, so that it hides nothing
            return code
        steps = Steps("Other profile")
        name = win.next_profile  # another profile (or theme) was chosen: the engine has closed, start it with that one
        win.deleteLater()
        theme.wear(app, theme_of(name))


if __name__ == "__main__":
    raise SystemExit(main())
