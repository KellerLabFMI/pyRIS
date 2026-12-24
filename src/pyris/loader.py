"""Loads modules while the program does something else: while the logo moves, and while the user chooses.

Only modules whose loading makes no Qt object: those would belong to this thread (tested). Whoever needs a module imports it as usual,
after wait(). Errors are not told here; that import has them too.
"""

from __future__ import annotations

import importlib
import queue
import threading


class Loader:
    def __init__(self):
        self._todo: queue.SimpleQueue = queue.SimpleQueue()
        threading.Thread(target=self._run, name="loading modules", daemon=True).start()

    def load(self, *names: str) -> threading.Event:
        """Load these after what was asked for before. The event is set when that is done."""
        done = threading.Event()
        self._todo.put((names, done))
        return done

    def wait(self) -> None:
        """Until all that was asked for is loaded. Two threads must not load the same modules in another order."""
        self.load().wait()

    def _run(self) -> None:
        while True:
            names, done = self._todo.get()
            try:
                for name in names:
                    importlib.import_module(name)
            except Exception:
                pass  # comes again where the module is used
            finally:
                done.set()
