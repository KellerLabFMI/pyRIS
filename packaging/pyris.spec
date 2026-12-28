# Packs pyRIS, a Python and all packages of uv.lock into one folder: dist/pyRIS (PyInstaller). How it is used: .github/workflows/installer.yml.
# Nothing is compiled to C: that takes two hours, is not faster, and compressed images do not work in it.
import importlib.metadata as metadata
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

sys.path.insert(0, SPECPATH)
from prepare import MADE_WITH as TOOLS
from prepare import kept_out, not_shipped

ROOT = Path(SPECPATH).parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
OWN_HOOKS = {"numpy", "scipy", "PySide6", "shiboken6", "pyqtgraph"}  # PyInstaller knows better which of their files are needed

# pyRIS reads the text of its drivers, and Python files of its own are sent to headsets, so its code is there as files too
datas, binaries, hidden = [(str(ROOT / "src" / "pyris"), "pyris"), (str(ROOT / "labstyle"), "labstyle")], [], []
hidden += collect_submodules("pyris") + collect_submodules("labstyle")

# Many packages load parts of themselves by name, or read schemas and lists. So everything of a package is taken, not only what is seen in the code
there = {d.metadata["Name"].lower().replace("_", "-") for d in metadata.distributions()}
if wrong := there & not_shipped():
    raise SystemExit(f"These may not be handed on with pyRIS and must not be installed here: {', '.join(sorted(wrong))}")
for package, of in sorted(metadata.packages_distributions().items()):
    if not package.isidentifier() or {d.lower() for d in of} & TOOLS:
        continue
    if package in OWN_HOOKS:
        datas += collect_data_files(package) if package not in ("PySide6", "shiboken6") else []
        continue
    d, b, h = collect_all(package, filter_submodules=lambda name: ".tests" not in name, on_error="ignore")
    datas, binaries, hidden = datas + d, binaries + b, hidden + [package, *h]
for name in sorted(there - TOOLS):  # versions, and the licences of all
    datas += copy_metadata(name)

# The packages that are added later (engine/added.py) may need any module of Python
LEFT_OUT = {"tkinter", "turtle", "turtledemo", "idlelib", "test", "lib2to3", "ensurepip", "antigravity", "this", "pydoc_data"}
for module in sorted(sys.stdlib_module_names - LEFT_OUT):
    if not module.startswith("_"):
        hidden += [module, *collect_submodules(module, filter=lambda name: ".test" not in name, on_error="ignore")]

a = Analysis([str(Path(SPECPATH) / "start.py")], pathex=[str(ROOT / "src"), str(ROOT)], datas=datas, binaries=binaries, hiddenimports=hidden, excludes=sorted(LEFT_OUT))
# What is not handed on (licences/SOURCES.md)
a.binaries = [b for b in a.binaries if not kept_out(b[0])]
a.datas = [d for d in a.datas if not kept_out(d[0])]
a.datas = [d for d in a.datas if "__pycache__" not in d[0]]
pyz = PYZ(a.pure)
icon = str(ROOT / "src" / "pyris" / "gui" / "logo" / "pyris.ico")
programs = [EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=console, icon=icon, upx=False) for name, console in (("pyris", False), ("pyris-console", True))]
COLLECT(*programs, a.binaries, a.datas, upx=False, name="pyRIS")
