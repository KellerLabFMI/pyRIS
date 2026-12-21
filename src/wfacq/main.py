"""Start the acquisition program: `uv run python -m wfacq.main` (or `uv run wfacq`).

`--config path.yaml` chooses another settings file. `--profile NAME` opens this user profile without
asking (`--profile ""`: the rig's own settings).
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import sys


def main(argv=None) -> int:
    mp.freeze_support()
    p = argparse.ArgumentParser(description="Dual-camera widefield acquisition")
    p.add_argument("--config", default=None, help="settings file (default config/widefield.yaml)")
    p.add_argument("--profile", default=None, help='user profile to open without asking ("" for none)')
    a = p.parse_args(argv)

    from PyQt6 import QtWidgets

    from labstyle import apply_plot_style, apply_style

    from .engine import profiles
    from .engine.config import load_config
    from .engine.engine import Engine

    app = QtWidgets.QApplication(sys.argv[:1])
    apply_style(app)  # the only place where the look is set
    apply_plot_style()
    from .gui.main_window import MainWindow
    from .gui.profile_dialog import ProfileDialog

    name = a.profile
    if name:
        try:
            profiles.load(name, a.config)
        except ValueError as error:
            p.error(str(error))
    if name is None:
        dialog = ProfileDialog(a.config)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return 0
        name = dialog.chosen
    while True:
        engine = Engine(profiles.load(name, a.config) if name else load_config(a.config))
        profiles.remember(name, a.config)
        win = MainWindow(engine)
        win.show()
        code = app.exec()
        if win.next_profile is None:
            return code
        name = win.next_profile  # another profile was chosen: the engine has closed, start it with that one
        win.deleteLater()


if __name__ == "__main__":
    raise SystemExit(main())
