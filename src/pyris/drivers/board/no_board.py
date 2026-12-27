"""No board at all, for a camera that runs at its own rate and has its own light (a miniscope): the recording is timed by the computer, and the frames by the camera.
No start signal comes out, so nothing with a board of its own can record along; what runs in the same program does."""

from __future__ import annotations

from ...engine.board import Board


class NoBoard(Board):
    driver, title = "no_board", "No board"
    note = "Without a board there is no start signal for other computers and no stimulation."
    label = "no board"
    clocked = False

    def _hw_play(self, gen) -> None:
        self._play_by_software(gen, lambda word: None)
