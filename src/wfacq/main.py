"""Start the acquisition program: `uv run python -m wfacq.main` (or `uv run wfacq`).

`--config path.yaml` chooses another settings file.
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import sys


def main(argv=None) -> int:
    mp.freeze_support()
    p = argparse.ArgumentParser(description="Dual-camera widefield acquisition")
    p.add_argument("--config", default=None, help="settings file (default config/widefield.yaml)")
    a = p.parse_args(argv)

    from PyQt6 import QtWidgets

    from labstyle import apply_plot_style, apply_style

    from .engine.config import load_config
    from .engine.engine import Engine

    app = QtWidgets.QApplication(sys.argv[:1])
    apply_style(app)  # the only place where the look is set
    apply_plot_style()
    from .gui.main_window import MainWindow

    engine = Engine(load_config(a.config))
    win = MainWindow(engine)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
