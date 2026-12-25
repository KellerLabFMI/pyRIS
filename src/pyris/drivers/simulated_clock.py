"""The clock of the simulated boards of the ePhys page: samples come when a real board would have them."""

import os
import time

SHORT_S = 0.002  # waiting for less than this has to be exact: the closed loop reads in short blocks
COARSE_S = 0.0007 if os.name == "nt" else 0.0  # Windows wakes a program only about every 0.5 ms


def wait_until(when: float) -> None:
    """Until time.perf_counter() says when."""
    left = when - time.perf_counter()
    if left <= 0:
        return
    if left > SHORT_S or not COARSE_S:
        time.sleep(left)
        return
    if left > COARSE_S:
        time.sleep(left - COARSE_S)
    while time.perf_counter() < when:
        time.sleep(0)  # the other threads may go on
