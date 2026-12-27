"""First test of the FPGA card of a two-photon setup, without light and without the window of pyRIS.

    uv run --extra digitizer-ni-flexrio python tools/card_test.py rig4-2p "C:\\path\\to\\the.lvbitx"          only opens the card
    uv run --extra digitizer-ni-flexrio python tools/card_test.py rig4-2p "C:\\path\\to\\the.lvbitx" --scan   also takes frames, with the
                                                                                               resonant scanner on

Close Iris first: only one program can use the card. For --scan the laser is off or its own shutter closed, and the PMTs are off.
This program does not touch the shutter behind the laser, the PMTs, the galvo, the piezo or the stage. The scanner is turned off at the end, also
after an error. Everything it prints, and the last frame, go to data/card_test. It changes no setting; `ready` in the rig file stays as
it is. The numbers tell whether the card, the line trigger and the driver work together; they say nothing about the image.
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from pyris import drivers, rigs
from pyris.drivers.digitizer.iris_fpga import IrisFpga
from pyris.drivers.scanner.ni_resonant import NiResonant
from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.twophoton.scan import make_plan

TERMINALS = ("PFI0", "PFI1", "PFI2")  # those that Iris names for the line pulses


def frames(card, plan, seconds, say):
    """Takes frames for so long and says how many came, how fast, and what is in them."""
    times, last = [], None
    start = time.perf_counter()
    end = start + seconds
    while time.perf_counter() < end:
        got = card.read(1.0)
        if got is None:
            continue
        times.append(time.perf_counter())
        last = got[1]
    if len(times) < 2:
        say(f"PROBLEM: {len(times)} frames in {seconds:g} s. The card gets no line trigger, or does not start.")
        return None
    rate, expected = (len(times) - 1) / (times[-1] - times[0]), plan.frame_rate_hz
    good = abs(rate / expected - 1) < 0.02
    say(f"{'OK' if good else 'PROBLEM'}: {len(times)} frames, {rate:.2f} per second, {expected:g} expected. The first came after {times[0] - start:.2f} s.")
    for k, image in enumerate(last):
        say(f"Channel {k + 1}, last frame: mean {image.mean():.1f}, standard deviation {image.std():.1f}, "
            f"smallest {image.min()}, largest {image.max()}.")
        if image.std() == 0:
            say(f"PROBLEM: channel {k + 1} has no noise at all.")
    return last


def scan(cfg, card, seconds, say):
    """The last frame, or None. The resonant scanner is off again when this ends."""
    scanner, plan = NiResonant(cfg), make_plan(cfg)
    try:
        scanner.resonance(True)
        card.start(plan)
        last = frames(card, plan, seconds, say)
        for terminal in TERMINALS:
            say(f"{terminal}: {scanner.pulses_per_second(terminal):.0f} pulses per second. The line pulses are {plan.line_rate_hz:.0f}, or half as "
                "many if there is one per period.")
        return last
    finally:
        try:
            card.stop()
        finally:
            scanner.resonance(False)


def main(args=None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("rig")
    a.add_argument("bitfile")
    a.add_argument("--scan", action="store_true", help="turn on the resonant scanner and take frames")
    a.add_argument("--seconds", type=float, default=10.0)
    a.add_argument("--folder", type=Path, default=REPO_ROOT / "data" / "card_test")
    a = a.parse_args(args)
    cfg = load_config(rigs.RIG_FOLDER / a.rig / "rig.yaml")
    drivers.apply(cfg, cfg["hardware"]["digitizer"])
    cfg["digitizer"]["bitfile"] = a.bitfile
    if a.scan:
        print("The resonant scanner will be turned on. Is Iris closed, are the PMTs off, and is the laser off or its own shutter closed?")
        if input("Type yes to go on: ").strip().lower() != "yes":
            print("Nothing was done.")
            return 1
    a.folder.mkdir(parents=True, exist_ok=True)
    name = a.folder / f"{a.rig}_{datetime.now():%Y%m%d_%H%M%S}"
    with open(name.with_suffix(".txt"), "w", encoding="utf-8") as log:
        def say(text):
            print(text)
            log.write(text + "\n")
            log.flush()
        say(f"{a.rig}, {cfg['digitizer']['resource']}, {a.bitfile}")
        card, last = IrisFpga(cfg), None
        try:
            card.open()
            say("OK: the card is open and the bitfile is the expected one.")
            if a.scan:
                last = scan(cfg, card, a.seconds, say)
        except Exception as error:
            say(f"PROBLEM: {type(error).__name__}: {error}")
            return 1
        finally:
            card.close()
        if last is not None:
            np.save(name.with_suffix(".npy"), last)
        say(f"Written to {name}.*")
    return 1 if a.scan and last is None else 0


if __name__ == "__main__":
    sys.exit(main())
