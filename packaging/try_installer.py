"""Tries an installer on a Windows computer that has no pyRIS (GitHub's, .github/workflows/installer.yml):

    python packaging/try_installer.py dist/pyRIS-0.1.0rc1-setup.exe

Installs it, loads every part, opens a setup with simulated devices, ends it by force, installs it again over changed files, and removes it. It downloads
the packages of the makers, and changes only its own folder.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

APP = Path(os.environ.get("SystemDrive", "C:") + "\\") / "pyRIS"
SETUP = "rig1-wf-2c"
OPEN_S = 180.0  # the first start, on a slow computer
LOW = "import json, os\nfrom pathlib import Path\n\n\ndef set_low(lines):\n    Path(os.environ['PYRIS_TRY_LOW']).write_text(json.dumps(lines))\n"


def step(text: str) -> None:
    print(f"--- {text}", flush=True)


def need(true, text: str) -> None:
    if not true:
        raise SystemExit(f"FAILED: {text}")
    print(f"ok: {text}", flush=True)


def install(setup: Path, log: str, *options) -> int:
    code = subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/LOG={log}", *options], timeout=1800).returncode
    text = Path(log).read_text(encoding="utf-8-sig", errors="replace")
    print("\n".join(line for line in text.splitlines() if "Packages:" in line or "stays as it is" in line or "rror" in line and "Dest filename" not in line)[-3000:])
    return code


def console(*arguments, seconds=600) -> tuple[int, str]:
    r = subprocess.run([str(APP / "pyris-console.exe"), *arguments], capture_output=True, encoding="utf-8", errors="replace", timeout=seconds)
    print((r.stdout + r.stderr)[-6000:], flush=True)
    return r.returncode, r.stdout


def titles() -> list[str]:
    """Of the windows of pyRIS."""
    rows = subprocess.run(["tasklist", "/v", "/fo", "csv", "/fi", "imagename eq pyris.exe"], capture_output=True, text=True, errors="replace").stdout
    return [r.rsplit('","', 1)[-1].strip('"') for r in rows.splitlines()[1:]]


def opened() -> subprocess.Popen:
    p = subprocess.Popen([str(APP / "pyris.exe"), "--rig", SETUP, "--simulate", "--profile", ""])
    end, seen = time.monotonic() + OPEN_S, []
    logs = APP / "logs"
    while time.monotonic() < end and p.poll() is None:
        seen = titles()
        text = "".join(f.read_text(encoding="utf-8", errors="replace") for f in logs.glob("pyris_*.log")) if logs.is_dir() else ""
        if "window opened" in text or any(SETUP in t for t in seen):
            break
        time.sleep(2)
    print("windows:", seen, "ended with" if p.poll() is not None else "runs", p.returncode)
    for f in sorted(logs.glob("*")) if logs.is_dir() else []:
        print(f"== {f.name}\n{f.read_text(encoding='utf-8', errors='replace')[-2500:]}")
    need(p.poll() is None and any(SETUP in t for t in seen), "the window of the setup opens")
    return p


def safeguard() -> None:
    """The process that sets lines low after a crash, started by the program without a command line."""
    place = next(d for d in (APP / "packages").iterdir() if d.is_dir())  # pyRIS looks for modules there
    (place / "try_low.py").write_text(LOW, encoding="utf-8")
    low = Path(os.environ["TEMP"]) / "low.json"
    low.unlink(missing_ok=True)
    lines = {"digital": ["Dev1/port0/line0"], "analog": []}
    p = subprocess.Popen([str(APP / "pyris.exe"), "-m", "pyris.engine.auxrec.last_resort", "try_low"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True, env={**os.environ, "PYRIS_TRY_LOW": str(low)}, creationflags=subprocess.CREATE_NO_WINDOW)
    p.stdin.write(json.dumps(lines) + "\n")
    p.stdin.flush()
    need(p.stdout.readline().strip() == "ready", "the safeguard answers that it is ready")
    p.stdin.close()  # as when the program is gone
    need(p.wait(60) == 0 and json.loads(low.read_text()) == lines, "it sets the lines low after the end of the program")
    (place / "try_low.py").unlink()


def main(setup: Path) -> None:
    from prepare import _choices
    step("installing")
    need(install(setup, "install.log", f"/TASKS={','.join(_choices())}") == 0, "it installs")
    code, text = console("--version")
    need(code == 0 and text.strip() == (APP / "version.txt").read_text().strip(), "it says its version")
    step("loading every part")
    code, text = console("--check")
    need(code == 0, "every part can be loaded")
    need(all(f"{c}: added" in text for c in _choices()), "the packages of the makers are there")
    step("safeguard")
    safeguard()
    step("opening a setup with simulated devices")
    p = opened()
    need(install(setup, "while.log") != 0, "no update while pyRIS runs")
    need(p.poll() is None, "and pyRIS still runs")
    subprocess.run(["taskkill", "/f", "/im", "pyris.exe"], capture_output=True)
    time.sleep(5)

    step("updating")
    changed, own, added = APP / "rigs" / SETUP / "rig.yaml", APP / "rigs" / "our-own" / "rig.yaml", APP / "users" / "somebody" / "notes.txt"
    changed.write_text(changed.read_text(encoding="utf-8") + "\n# changed here\n", encoding="utf-8")
    for f in (own, added):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("ours", encoding="utf-8")
    old, plain = APP / "_internal" / "old.txt", APP / "rigs" / "rig2-2p" / "rig.yaml"
    old.write_text("of the version before")
    plain.write_text("old", encoding="utf-8")
    (APP / "shipped" / "rigs" / "rig2-2p" / "rig.yaml").write_text("old", encoding="utf-8")  # as if the version before had brought it
    need(install(setup, "update.log") == 0, "it installs over the one that is there")
    need(changed.read_text(encoding="utf-8").endswith("# changed here\n"), "a settings file that was changed stays")
    need(plain.read_text(encoding="utf-8") != "old", "one that was not changed is replaced")
    need(own.exists() and added.exists(), "own setups and users stay")
    need(not old.exists(), "nothing is left of the program before")
    code, text = console("--check")
    need(code == 0 and "pco: added" in text, "it still works, with the packages of the makers")

    step("removing")
    code = subprocess.run([str(APP / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={Path('remove.log').resolve()}"], timeout=600).returncode
    print("code", code)
    end = time.monotonic() + 60
    while (APP / "_internal").exists() and time.monotonic() < end:
        time.sleep(2)
    time.sleep(3)
    print(sorted(f.name for f in APP.iterdir()))
    print("\n".join(line for line in Path("remove.log").read_text(encoding="utf-8-sig", errors="replace").splitlines() if "eleting " not in line)[-3000:])
    need(not (APP / "pyris.exe").exists() and not (APP / "_internal").exists() and not (APP / "packages").exists(), "the program is gone")
    need(own.exists() and added.exists() and changed.exists(), "setups and users stay")
    print("The installer works.")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
