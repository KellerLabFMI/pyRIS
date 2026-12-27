"""The newest network of a game, for the windows that use it: the 3D view of a z series and the cells of a time series."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from .. import helpers
from . import networks, sources


class Newest:
    """`file` is on this computer, so it can be used at once, and also while the shared folder is away. A thread looks there for a newer one, never while
    something is recorded: a server that does not answer holds no window."""

    LOOK_S = 600.0  # until the shared folder is looked through again

    def __init__(self, game: str, rests=helpers.recording, folder=None, here=None):
        """rests: this computer has something more important to do. folder: that all setups share; None: the one that is entered."""
        self.game, self.rests, self.folder, self.here = game, rests, folder, Path(here or networks.COPIES)
        networks.bring_over()
        self.file: Path | None = networks.at_hand(self.here, game)
        self._looked = -self.LOOK_S
        self._thread: threading.Thread | None = None

    def look(self) -> None:
        """Whenever a network may be needed soon. Returns at once."""
        if self.rests() or self.looks or time.monotonic() - self._looked < self.LOOK_S:
            return
        self._looked = time.monotonic()
        self._thread = threading.Thread(target=self._look, name=f"newest network, {self.game}", daemon=True)
        self._thread.start()

    @property
    def looks(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _look(self) -> None:
        try:
            folder = self.folder or sources.shared_folder()[0]
            found = networks.fetch(folder, self.game, self.here, self.rests) if folder else None
            self.file = found[0] if found else networks.at_hand(self.here, self.game)
        except InterruptedError:  # a recording has begun: next time
            self._looked = -self.LOOK_S
        except (OSError, ValueError):  # the one that is here stays
            pass
