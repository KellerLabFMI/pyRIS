"""The checklist that an engine works through when the program closes, and when it starts (startup.py). No Qt in here.

Every step is done, also after one that failed: switching off must not end halfway. A step is only "done" when the device
or process has confirmed it, so its function raises with words that say what is wrong and what to check.

The engine works in one thread while the window shows the items from another one: an item is only ever changed by the
engine, and its state is set last.
"""

from __future__ import annotations

import re
import threading
import time

from . import journal

WAITING, RUNNING, DONE, FAILED, UNUSED, UNTESTED = "waiting", "running", "done", "failed", "not used", "untested"


class NotUsed(Exception):
    """There was nothing to do, for example because the device was never connected. No failure."""


class Item:
    def __init__(self, name: str):
        self.name, self.text, self.state = name, "", WAITING


class Checklist:
    def __init__(self, title: str = "", restart: bool = False):
        self.title = title
        self.restart = restart  # the program goes on with another profile: long work may go on behind it
        self.items: list[Item] = []
        self.stopped = threading.Event()  # what has not begun yet is left out

    def work(self, *steps) -> None:
        """steps: (name, function of the item). What the function returns is shown; it may set item.text meanwhile."""
        items = [Item(name) for name, _ in steps]
        self.items = self.items + items  # all are seen from the start
        for item, (name, do) in zip(items, steps):
            item.state = RUNNING
            try:
                if self.stopped.is_set():
                    raise NotUsed("Not checked")
                text, state = do(item) or "", DONE
            except NotUsed as why:
                text, state = str(why), UNUSED
            except Exception as error:
                text, state = str(error) or type(error).__name__, FAILED
            item.text = text
            item.state = state
            journal.write("ERROR" if state == FAILED else "CHECK", f"Checklist, {name}: {state}" + (f": {text}" if text else ""))

    def add_failure(self, name: str, text: str, state: str = FAILED) -> None:
        item = Item(name)
        item.text, item.state = text, state
        self.items = self.items + [item]

    def add_untested(self, names: list[str]) -> None:
        self.add_failure("Never used before", f"pyRIS has not been used with a real one yet: {', '.join(names)}. Page Devices, Try untested devices, has a checklist", UNTESTED)

    @property
    def failed(self) -> list[Item]:
        return [i for i in self.items if i.state == FAILED]


def files_told(result: dict | None, errors: list[str]) -> str:
    """Words on the recording that was ended by closing. That it is shorter than planned is no failure, anything else is.
    errors: what the engine has reported as an error meanwhile."""
    problems = list((result or {}).get("problems", []))
    short = [p for p in problems if re.search(r"\d+ of \d+ frames saved", p)]
    bad = list(dict.fromkeys([*errors, *(p for p in problems if p not in short)]))
    if bad:
        raise RuntimeError("; ".join(bad))
    files = ", ".join((result or {}).get("files", []))
    return "Stopped, files closed" + (f": {files}" if files else "") + (f" ({'; '.join(short)})" if short else "")


def wait_for(ready, seconds: float, meanwhile=lambda: None) -> bool:
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            return False
        meanwhile()
        time.sleep(0.02)
    return True


def end_process(process, seconds: float, meanwhile=lambda: None) -> bool:
    """Waits until it has ended by itself, else ends it. False: it had to be ended."""
    if wait_for(lambda: not process.is_alive(), seconds, meanwhile):
        return True
    process.terminate()
    process.join(timeout=5)
    if process.is_alive():
        process.kill()
        process.join(timeout=5)
    return False
