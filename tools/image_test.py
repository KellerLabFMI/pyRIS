"""First image of a two-photon setup, without the window of pyRIS: scanner, y galvo, shutter, PMTs and the FPGA card together.

    uv run --extra twophoton python tools/image_test.py rig4-2p "C:\\path\\to\\the.lvbitx" --gain 50

For a fluorescent test slide, not for an animal. It neither knows nor sets the power of the laser: set it in Iris to a low value that you
know, then close Iris (only one program can use the card). The room is dark. The piezo goes to its offset; the stage is not touched.

What it does: the scanner is turned on, frames are taken with the PMTs off, then with the PMTs on, then the shutter is opened for the frames of the
image. The shutter opens only while frames arrive, so the beam never stands still. At the end, also after an error or Ctrl+C: shutter closed, PMTs
off, galvo parked, scanner off. The means of the three steps go to data/image_test: as .npz (channel, line, pixel), and as .png with
the brightness stretched.
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from pyris import drivers, rigs
from pyris.drivers.detector.ni_pmt import NiPmt
from pyris.drivers.digitizer.iris_fpga import IrisFpga
from pyris.drivers.scanner.ni_resonant import NiResonant
from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.files import write_png16
from pyris.engine.twophoton.devices import do_all
from pyris.engine.twophoton.scan import line_shift, make_plan

SETTLE_FRAMES = 30  # left out after every change


def mean_of(card, scanner, frames, first_wait_s=1.0):
    """Mean of so many frames that were taken after this call, and how many were lost."""
    left_out, total, n, last, lost = SETTLE_FRAMES + card.waiting(), None, 0, None, 0
    end = time.monotonic() + first_wait_s
    while n < frames:
        got = card.read(0.2)
        if scanner.problem:
            raise RuntimeError(scanner.problem)
        if got is None:
            if time.monotonic() > end:
                raise RuntimeError("no more frames come")
            continue
        end = time.monotonic() + 1.0
        i, frame = got
        lost += 0 if last is None else i - last - 1
        last = i
        if left_out > 0:
            left_out -= 1
            continue
        total = frame.astype(np.int64) if total is None else total + frame
        n += 1
    return total / n, lost


def take(cfg, scanner, card, pmts, gain, frames, say):
    """{"pmts_off", "pmts_on", "image"}: mean images. Everything that gives light is off again when this ends."""
    plan, out = make_plan(cfg), {}
    try:
        scanner.start(plan)
        card.start(plan)
        out["pmts_off"], lost = mean_of(card, scanner, 60, 5.0)
        for k in range(len(cfg["detectors"])):
            pmts.set_gain(k, gain)
            pmts.set_on(k, True)
        out["pmts_on"], more = mean_of(card, scanner, 60)
        lost += more
        scanner.set_shutter(True)
        out["image"], more = mean_of(card, scanner, frames)
        scanner.set_shutter(False)
        lost += more
    finally:
        do_all(lambda: scanner.set_shutter(False), pmts.all_off, scanner.stop, card.stop)
    for name, images in out.items():
        for k, image in enumerate(images[:, plan.flyback_lines:]):
            say(f"{name}, channel {k + 1}: mean {image.mean():.1f}, darkest line {image.mean(axis=1).min():.1f}, brightest pixel {image.max():.1f}")
    for k, image in enumerate(out["image"]):
        shift, alike = line_shift(image[plan.flyback_lines:], plan.flyback_lines)
        say(f"Channel {k + 1}: the two scan directions are {shift:.2f} pixels apart (likeness {alike:.2f}; below 0.5 this says nothing)")
    say(f"{'OK' if not lost else 'PROBLEM'}: {lost} frames were lost.")
    return out


def main(args=None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("rig")
    a.add_argument("bitfile")
    a.add_argument("--gain", type=float, required=True, help="of both PMTs, in percent as in Iris")
    a.add_argument("--frames", type=int, default=120, help="in the mean image")
    a.add_argument("--folder", type=Path, default=REPO_ROOT / "data" / "image_test")
    a = a.parse_args(args)
    cfg = load_config(rigs.RIG_FOLDER / a.rig / "rig.yaml")
    for kind in ("digitizer", "detector"):
        drivers.apply(cfg, cfg["hardware"][kind])
    cfg["digitizer"]["bitfile"] = a.bitfile
    cfg["acquisition"].update(roi=None, layers=1)
    scanner, card, pmts = NiResonant(cfg), IrisFpga(cfg), NiPmt(cfg)
    pmts.check_gain(a.gain)
    print(f"The scanner and both PMTs ({a.gain:g} %) will be turned on, and the shutter opened for about {a.frames / 60 + 1:.0f} s.\n"
          "Is Iris closed, the room dark, a test slide under the objective (no animal), and the laser at a low power that you know?")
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
        say(f"{a.rig}, gain {a.gain:g} %, {a.frames} frames, {a.bitfile}")
        try:
            try:
                for device in (pmts, scanner, card):  # opening turns the PMTs off, closes the shutter and stops the scanner
                    device.open()
                images = take(cfg, scanner, card, pmts, a.gain, a.frames, say)
            finally:
                do_all(scanner.close, pmts.close, card.close)
        except (Exception, KeyboardInterrupt) as error:
            say(f"PROBLEM: {type(error).__name__}: {error}")
            print("Check that the shutter is closed and the PMTs are off before you turn on the light.")
            return 1
        np.savez_compressed(name.with_suffix(".npz"), **{k: v.astype(np.float32) for k, v in images.items()})
        for k, image in enumerate(images["image"]):
            low, high = np.percentile(image, [1, 99.8])
            write_png16(Path(f"{name}_ch{k + 1}.png"), (np.clip((image - low) / max(high - low, 1e-6), 0, 1) * 65535).astype(np.uint16))
        say(f"Written to {name}*")
    return 0


if __name__ == "__main__":
    sys.exit(main())
