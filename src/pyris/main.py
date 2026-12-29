"""Start the acquisition program: `uv run python -m pyris.main` (or `uv run pyris`).

The setup is the one that names this computer in the lab's private settings; otherwise the program asks.
`--rig NAME` chooses a setup, `--simulate` runs it without hardware. `--config path.yaml` uses a settings file outside
rigs/. `--profile NAME` opens this user profile without
asking (the user, or `USER/PROFILE` if it is not the first one; `--profile ""`: the rig's own settings). The command line shows in short what is done. With
`--debug` it shows all that goes into the log file (logs/): what is pressed, and each command to the engine and the devices.
"""

from __future__ import annotations

import argparse
import gc
import multiprocessing as mp
import os
import sys
from pathlib import Path


WINDOWS = ("pyqtgraph", "pyris.gui.actions", "pyris.gui.base_window", "pyris.gui.profile_dialog", "pyris.gui.startup_panel")
# ^ what is needed after the logo, before the setup is known


def main(argv=None) -> int:
    from . import installed
    from .engine import own_process
    os.environ.setdefault("PYRIS_ALONE_WINDOW", "pyris.gui.alone_panel")  # engine/alone.py: opened if this program is gone and a recording goes on
    given = sys.argv[1:] if argv is None else list(argv)
    if own_process.packed():  # this is where all its processes begin
        from .engine import added
        own_process.begin()
        added.use()
    if given[:1] and given[0] in installed.ASKED:
        return installed.run(given)
    if own_process.is_meant(given):
        return own_process.run(given)
    try:
        return _main(argv)
    except Exception:
        import traceback

        from .engine import journal
        journal.ended_by(traceback.format_exc())  # the next start offers to report it
        raise


def _main(argv) -> int:
    mp.freeze_support()
    # Before numpy is loaded, for this process and all that it starts: matrix products in one thread. With more, the threads wait for each other by counting.
    # As soon as other programs calculate, a small product then takes 30 times as long (300 x 300: 8 in place of 0.25 ms), and the processor from those that record.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("PYTHONFAULTHANDLER", "1")  # a crash in a driver, in one of the processes, tells on the command line where it was
    p = argparse.ArgumentParser(description="pyRIS, the acquisition program of the lab's setups")
    p.add_argument("--rig", default=None, help="setup: a folder in rigs/ (default: the one of this computer)")
    p.add_argument("--simulate", action="store_true", help="no hardware: every device is simulated")
    p.add_argument("--config", default=None, help="another settings file instead of a setup")
    p.add_argument("--profile", default=None, help='user profile to open without asking ("" for none)')
    p.add_argument("--remove-pin", metavar="USER", default=None, help="in a lab that uses PINs: take away that of a user who has forgotten it, then end")
    p.add_argument("--sign-lab-config", metavar="FOLDER", nargs="?", const="", default=None, help="for an admin: show what has changed in a lab-config and sign it, then end")
    p.add_argument("--check-lab-config", metavar="FOLDER", nargs="?", const="", default=None, help="whether a lab-config is signed as it is, then end")
    p.add_argument("--debug", action="store_true", help="show everything that is done in the windows on this command line")
    from .engine import own_process
    if own_process.without_command_line:
        p.error = own_process.refuse
    a = p.parse_args(argv)
    if a.remove_pin is not None:
        return remove_pin(a.remove_pin)
    if a.sign_lab_config is not None or a.check_lab_config is not None:
        from .engine import lab_admin
        return lab_admin.check_here(a.check_lab_config) if a.sign_lab_config is None else lab_admin.sign_here(a.sign_lab_config)

    from .engine.pace import Steps
    steps = Steps()  # their times go into the log file
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style

    from . import rigs
    from .engine import cleanup, journal, lab_shared, lightpath, newrig, profiles, rights, users
    from .engine.config import around_part, in_rigs, load_config, private_missing, setup_id

    if a.config:  # one of keller-lab-setups is that setup, which needs its private settings like any other
        a.config = str(in_rigs(Path(a.config)))
    lab_shared.start()  # the common lab-config, before anything reads it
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
    if rig and a.profile and a.rig and known[rig].programs:
        p.error(f"{rig} has several programs in one window, each with its own profiles: choose them on their pages.")

    steps("Qt and the setups loaded")
    journal.start(a.debug)
    from .engine import updated
    kind, words = updated.state()
    if words:
        journal.write("WARN" if kind == "warning" else "INFO", words.replace("\n", " "))
    if lab_shared.state()[0] == "warning":
        journal.write("WARN", lab_shared.state()[1].replace("\n", " "))
    from .gui import iris, theme
    from .loader import Loader
    users.start(journal.write)  # looks for newer profiles on the NAS while the logo is shown
    name, path = a.profile, a.config or (known[rig].path if rig else None)
    root = users.folder(path)

    def theme_of(profile: str) -> tuple[str, dict]:
        return theme.of_user(profiles.split(profile)[0], root)
    app = QtWidgets.QApplication(sys.argv[:1])
    theme.set_program_icon(app)
    theme.use(*theme_of(profiles.last_user(path) if name is None else name))
    if name is not None and not path:
        p.error("Say which setup: --rig NAME.")
    if name:
        try:
            profiles.load(name, path)
        except profiles.Unseen:
            pass  # asked before the setup is opened
        except ValueError as error:
            p.error(str(error))
    steps("ready for the logo")
    gc.disable()  # else the loading thread may delete Qt objects of this one; free_memory_between_events takes over below
    loader = Loader()
    dialog = None

    def prepare():
        """What cannot be done in another thread, while the logo stands still."""
        nonlocal dialog
        steps("logo opened, modules of the windows loaded meanwhile")
        from .gui.actions import Actions
        from .gui.base_window import free_memory_between_events, tell_unexpected_errors
        from .gui.profile_dialog import may_run
        from .gui.alone_panel import wait_for_recordings
        from .gui.report_window import offer_crash
        from .gui.session_end import wait_for_us
        apply_style(app)  # the only place where the look is set
        apply_plot_style()
        Actions(app)
        profiles.ask = may_run
        tell_unexpected_errors()
        wait_for_us(app)
        wait_for_recordings()  # of a pyRIS that crashed
        offer_crash()
        app.memory = free_memory_between_events()  # has to live as long as the program
        if name is None:
            from .gui.profile_dialog import ProfileDialog
            users.wait_first(1)
            dialog = ProfileDialog(path, rigs=offered, simulate=simulate, on_rig=lambda r: loader.load(*rigs.modules(r)))
        elif rig:
            loader.load(*rigs.modules(known[rig]))
        steps("dialog for the profile made" if name is None else "ready for the window")
    # In its own violet until somebody is chosen; from then on the logo has the accent of that user's theme, also when it closes
    iris.play(load=lambda: loader.load(*WINDOWS).is_set, prepare=prepare, colors=None if name else theme.colors(theme.LOGO))
    steps("rest of the logo", own=False)
    from .gui.startup_panel import opened, start_up
    if dialog is not None:
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            loader.wait()  # Python must not end in the middle of it
            return 0
        if dialog.training:
            return without_setup(app, loader, dialog.chosen, root, "Train models", "pyris.gui.quests.window:TrainWindow")
        if dialog.viewing:
            return without_setup(app, loader, dialog.chosen, root, "Data viewer", "pyris.gui.viewer_window:ViewerWindow")
        name, path, simulate = dialog.chosen, dialog.cfg_path, dialog.simulate
        theme.wear(app, *theme_of(name))
        if offered:
            known = rigs.rigs()  # one may have been made or changed there
            rigs.remember(setup_id(path), simulate)
        steps("choice of the user", own=False)
    if lab_shared.look_again():
        journal.write("WARN", "The signed lab-config on this computer had changed since the start. " + lab_shared.state()[1].replace("\n", " "))
        known = rigs.rigs() if known else known
    if lightpath.guarded(Path(path)):  # alone, nothing would keep the other one dark
        p.error(f"{setup_id(Path(path))} is a part of {setup_id(around_part(Path(path)))}: open that setup.")
    if not simulate and (problem := lab_shared.only_simulated(Path(path)) or private_missing(Path(path))):
        p.error(problem)
    journal.write("INFO", f"Setup {path}, profile {name or 'none'}" + (", simulated" if simulate else ""))
    rights.only(profiles.split(name)[0], root)
    from .gui.opening import Opening
    units = known[setup_id(path)].programs if known else {}
    if problem := settings_problem(units.values() if units else [path], "" if units else name):
        return refuse(path, problem)
    opening = Opening(setup_id(Path(path)), steps=len(units) or 2)
    opening.wait(loader.load().is_set)
    if units:
        from .gui.units_window import start
        cleanup.start(lambda text, level: journal.write(level, text))
        code = start(app, known[setup_id(path)], simulate, steps, user=name, opening=opening)
        users.finish()
        if code == 0:
            iris.play(closing=True)
        return code
    engine_name = known[setup_id(path)].engine if known else load_config(path)["rig"].get("engine", "widefield")
    Engine, Window = rigs.load_class(engine_name), rigs.load_class(engine_name, window=True)
    steps("modules of the setup loaded")
    size_asked = False
    while True:
        if size_asked:  # another profile than at the start
            lab_shared.look_again()
        cfg = profiles.load(name, path) if name else load_config(path)
        cfg["_simulate"] = simulate
        if newrig.refusal(cfg):
            opening.hide()
            return refuse(path, newrig.refusal(cfg))
        opening.step("Starting the devices")
        engine = Engine(cfg)
        for what in newrig.not_checked(cfg):
            engine._msg(f"{what}: not the device that was checked at this setup.", "WARN")
        steps("settings read, processes of the devices started")
        profiles.remember(name, path)
        rights.only(profiles.split(name)[0], root)
        opening.step("Making the window")
        win = Window(engine)
        steps("window made")
        win.detach.open_main()
        win.show()
        start_up(win.windows)
        opened(win, steps)
        opening.end()
        if not size_asked:
            cleanup.start(engine._msg)
            size_asked = True
        code = app.exec()
        if win.next_profile is None:
            users.finish()
            iris.play(closing=True)  # after the shutdown checklist has been closed, so that it hides nothing
            return code
        steps = Steps("Other profile")
        name = win.next_profile  # another profile (or theme) was chosen: the engine has closed, start it with that one
        win.deleteLater()
        theme.wear(app, *theme_of(name))
        opening = Opening(setup_id(Path(path)), steps=2)


def remove_pin(user: str) -> int:
    """For whoever looks after the setup. The words go to the command line."""
    from .engine import lab_shared, rights, users
    lab_shared.start()
    users.start(lambda level, text: print(text))
    users.wait_first(30)  # the newest user.yaml may be on the file server
    try:
        if not rights.pins():
            print("PINs are not used here: user_pin in rigs/lab.yaml or in the lab-config is not true.")
            return 0
        found = next((n for n in users.names(users.LOCAL) if n.lower() == user.lower()), "")
        if not found:
            print(f"There is no user {user}. There are: {', '.join(users.names(users.LOCAL)) or 'none'}.")
            return 1
        if not rights.pin_of(found, users.LOCAL):
            print(f"{found} has no PIN.")
            return 0
        rights.known(found, users.LOCAL)
        users.save(found, None, users.LOCAL, pin="")
        print(f"{found} has no PIN any more. A new one is made with the profile button.")
        return 0
    except OSError as error:
        print(f"The PIN could not be taken away: {error}")
        return 1
    finally:
        users.finish()


def settings_problem(paths, profile: str | None = "") -> str:
    """Which file of these setups cannot be read, before any device is opened. profile: the one that they are opened with."""
    from .engine import profiles
    from .engine.config import load_config
    from .engine.optics import load_optics
    for path in paths:
        try:
            cfg = profiles.load(profile, path) if profile else load_config(path)
            if "cameras" in cfg or "detectors" in cfg:
                load_optics(cfg)
        except profiles.Unseen as error:
            return str(error)
        except (OSError, ValueError) as error:
            return f"{error}\nPut an older copy of the file back, or give it another name and enter its settings again."
    return ""


def refuse(path, words: str) -> int:
    """The setup is not opened. Returns the exit code."""
    from PySide6 import QtWidgets

    from .engine import journal, users
    from .engine.config import setup_id
    journal.write("ERROR", words)
    QtWidgets.QMessageBox.critical(None, f"pyRIS {setup_id(Path(path))}", words)
    users.finish()
    return 1


def without_setup(app, loader, user: str, root: Path, title: str, window: str) -> int:
    """A window that belongs to no setup and uses no device: Quests with the training of its networks, or the data viewer. root: the folder of the users.
    window: its class, "module:name", made with the name of the user."""
    from importlib import import_module

    from .engine import journal, users
    from .gui import iris, theme
    from .gui.opening import Opening
    theme.wear(app, *theme.of_user(user, root))
    journal.write("INFO", f"{title}, user {user or 'none'}")
    module, name = window.split(":")
    opening = Opening(title, steps=1)
    opening.wait(loader.load(module).is_set)
    opening.step("Making the window")
    win = getattr(import_module(module), name)(user)
    win.open_place()
    win.show()
    opening.end()
    code = app.exec()
    users.finish()
    if code == 0:
        iris.play(closing=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
