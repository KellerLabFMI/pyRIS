"""What an installed pyRIS (packaging/) does without opening a window. pyris-console.exe in its folder has a command line:

    pyris-console --version
    pyris-console --check         can every part of it be loaded? The installer is tried with it before a release
    pyris-console --add pco       a package that is downloaded on request (engine/added.py)
"""

from __future__ import annotations

import importlib
import pkgutil
import tempfile
from pathlib import Path

BY_NAME = ("neo", "sonpy", "zarr", "oirfile", "pydicom", "pyxdf", "mne", "nibabel", "onnxruntime", "av", "cv2")  # packages that are loaded only when a file or device needs them
ASKED = ("--version", "--check", "--add")


def run(arguments) -> int:
    from .engine import added
    if arguments[0] == "--add":
        return added.main(arguments[1:])
    if arguments[0] == "--check":
        return check()
    print(added.version() or "This pyRIS runs from its source code.")
    return 0


def check() -> int:
    """The number of parts that do not work, and which."""
    import pyris

    from .engine import added
    bad, n = [], 0
    for m in pkgutil.walk_packages(pyris.__path__, "pyris.", onerror=lambda name: bad.append(f"{name} cannot be loaded")):
        if m.name.endswith("__main__"):
            continue
        n += 1
        try:
            importlib.import_module(m.name)
        except Exception as error:
            bad.append(f"{m.name}: {type(error).__name__}: {error}")
    print(f"{n} modules")
    for name in BY_NAME if added.version() else ():
        try:
            importlib.import_module(name)
        except Exception as error:
            bad.append(f"{name}: {type(error).__name__}: {error}")
    for name, (_, packages) in added.CHOICES.items():
        try:
            for p in packages:
                importlib.import_module(p)
            print(f"{name}: added")
        except ModuleNotFoundError as error:
            if error.name in packages:
                print(f"{name}: not added")
            else:
                bad.append(f"{name}: {error}")
        except Exception as error:
            bad.append(f"{name}: {type(error).__name__}: {error}")
    try:
        _files()
    except Exception as error:
        bad.append(f"files: {type(error).__name__}: {error}")
    print("\n".join(bad) or "All of it can be loaded.")
    return min(len(bad), 100)


def _files() -> None:
    """Compressed images and an NWB file need libraries and schemas that are not found by looking at the code."""
    import h5py
    import hdf5plugin
    import numpy as np
    from pynwb import NWBHDF5IO

    from .engine import nwbtypes  # noqa: F401
    data = np.arange(1000, dtype=np.uint16)
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "a.h5"
        with h5py.File(file, "w") as f:
            f.create_dataset("x", data=data, chunks=(100,), **hdf5plugin.Zstd())
        with h5py.File(file) as f:
            if not np.array_equal(f["x"][:], data):
                raise ValueError("compressed images are read wrongly")
    NWBHDF5IO  # its import has read the schema
