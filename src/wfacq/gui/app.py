"""Start the acquisition program: `uv run wfacq` (or `uv run wfacq --config path.yaml`)."""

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

    from ..engine.config import load_config
    from ..engine.engine import Engine
    from .main_window import MainWindow

    from . import theme

    app = QtWidgets.QApplication(sys.argv[:1])
    cfg = load_config(a.config)
    theme.apply(cfg.get("display", {}).get("theme", theme.DEFAULT), app)
    engine = Engine(cfg)
    win = MainWindow(engine)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
