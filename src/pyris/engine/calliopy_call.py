"""Runs the backup of Calliopy in a process of its own, for calliopy_backup.py. It is started as a file by the Python that has Calliopy, which need not
have pyRIS: only the standard library here.

  first line on stdin    what is to be done, as JSON: {"what": "look" | "backup" | "check", ...}
  stdout                 one JSON object per line: {"pid"}, {"log": [level, text]}, {"part"}, {"done": {stack ID: true}}, {"error"}, {"look": ...}
  end of stdin           pyRIS has gone: this process ends too
"""

import importlib
import importlib.util
import json
import os
import sys
import threading

MODULE = "calliopy.backup"
CONFIG = "calliopy_config"
FUNCTIONS = {"backup": "primary_backup", "check": "check_backup"}


def look() -> dict:
    """What there is of it, without doing anything."""
    out = {"calliopy": importlib.util.find_spec("calliopy") is not None, "function": False, "config": importlib.util.find_spec(CONFIG) is not None}
    if out["calliopy"] and importlib.util.find_spec(MODULE) is not None:
        module = importlib.import_module(MODULE)
        out["function"] = all(callable(getattr(module, f, None)) for f in FUNCTIONS.values())
    return out


def connect(explog: str):
    """The ExpLog: the file that Lab-Config names, else the connection of the package calliopy_config that Lab-Config brings along."""
    if explog:
        if not os.path.isfile(explog):
            raise FileNotFoundError(f"The ExpLog cannot be reached: {explog}")
        return importlib.import_module("calliopy.explog").connect_exp_log_sqlite(explog)
    if importlib.util.find_spec(CONFIG) is None:
        raise LookupError(f"Lab-Config does not say where the ExpLog is: neither the entry explog in lab.yaml nor the package {CONFIG}.")
    return importlib.import_module(CONFIG).connect()


def main() -> None:
    out, lock = os.fdopen(os.dup(1), "w", encoding="utf-8"), threading.Lock()
    os.dup2(2, 1)  # what the functions print does not get between the lines

    def say(**words):
        with lock:
            out.write(json.dumps(words) + "\n")
            out.flush()

    asks = json.loads(sys.stdin.readline())
    say(pid=os.getpid())
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(1)), daemon=True).start()
    try:
        if asks["what"] == "look":
            say(look=look())
            return
        log = connect(asks["explog_file"]) if asks["with_explog"] else None
        done = getattr(importlib.import_module(MODULE), FUNCTIONS[asks["what"]])(
            asks["data_paths"], asks["stacks"], asks["destinations"], files={int(k): v for k, v in asks["files"].items()}, exp_log=log,
            who={int(k): tuple(v) for k, v in asks["who"].items()}, whole=asks["whole"],
            log=lambda level, text: say(log=[str(level), str(text)]), progress=lambda part: say(part=float(part)))
        say(done={str(int(k)): bool(v) for k, v in dict(done).items()})
    except BaseException as error:
        say(error=f"{type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)  # the thread waits for stdin
