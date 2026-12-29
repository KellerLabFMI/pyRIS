"""First image of a two-photon setup, without the window of pyRIS: scanner, y galvo, shutter, PMTs and the FPGA card together.

    uv run --extra digitizer-ni-flexrio python tools/image_test.py rig4-2p "C:\\path\\to\\the.lvbitx" --gain 50

    uv run --extra digitizer-ni-flexrio python tools/image_test.py bitfile-v0\\rig.yaml --gain 50 --dark --raw    (a settings file, with its own bitfile)

For a fluorescent test slide, not for an animal. It neither knows nor sets the power of the laser: set it in Iris to a low value that you
know, then close Iris (only one program can use the card). The room is dark. The piezo goes to its offset, if the settings name its output; the stage is not touched.

What it does: the scanner is turned on, frames are taken with the PMTs off, then with the PMTs on, then the shutter is opened for the frames of the
image. The shutter opens only while frames arrive, so the beam never stands still. At the end, also after an error or Ctrl+C: shutter closed, PMTs
off, galvo parked, scanner off. The means of the three steps and the scatter over their frames go to data/image_test, with the name and
signature of the bitfile: as .npz (channel, line, pixel), and as .png with the brightness stretched.
"""

import argparse
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from pyris import drivers, rigs
from pyris.drivers.detector.ni_pmt import NiPmt
from pyris.drivers.digitizer.iris_fpga import IrisFpga
from pyris.drivers.scanner.ni_resonant import NiResonant
from pyris.engine.config import REPO_ROOT, load_config, shipped
from pyris.engine.files import write_png16
from pyris.engine.twophoton.devices import do_all
from pyris.engine.twophoton.scan import line_shift, make_plan

SETTLE_FRAMES = 30  # left out after every change


class Reader(threading.Thread):
    """Empties the buffer of the card all the time, also while PMTs and shutter are switched: it holds only digitizer.buffer_s."""

    def __init__(self, card):
        super().__init__(name="reader", daemon=True)
        self.card, self.frames, self.end, self.error = card, queue.Queue(), threading.Event(), None
        self.n, self.lost, self.busy_s, self.board_s, self.most_waiting = 0, 0, 0.0, 0.0, 0

    def run(self):
        last = None
        try:
            while not self.end.is_set():
                begin = time.perf_counter()
                got = self.card.read(0.2)
                if got is None:
                    continue
                self.lost += 0 if last is None else got[0] - last - 1
                last = got[0]
                self.n += 1
                waiting = self.card.waiting()
                self.most_waiting = max(self.most_waiting, waiting)
                if waiting:  # else part of the time was waiting for the frame
                    self.busy_s = max(self.busy_s, time.perf_counter() - begin)
                self.frames.put(got)
        except Exception as error:
            self.error = error

    def mean(self, frames, scanner, first_wait_s=1.0):
        """Mean and standard deviation of so many frames that were taken after this call, and the frames."""
        left_out, kept = SETTLE_FRAMES + self.card.waiting() + self.frames.qsize() + 1, []
        end = time.monotonic() + first_wait_s
        while len(kept) < frames:
            try:
                _, frame = self.frames.get(timeout=0.2)
            except queue.Empty:
                if self.error is not None:
                    raise self.error
                if scanner.problem:
                    raise RuntimeError(scanner.problem)
                if time.monotonic() > end:
                    raise RuntimeError("no more frames come")
                continue
            end = time.monotonic() + 1.0
            begin = time.perf_counter()
            if scanner.problem:
                raise RuntimeError(scanner.problem)
            self.board_s = max(self.board_s, time.perf_counter() - begin)
            if left_out > 0:
                left_out -= 1
                continue
            kept.append(frame)
        kept = np.stack(kept)
        return kept.mean(axis=0), kept.std(axis=0, dtype=np.float32), kept


def take(cfg, scanner, card, pmts, gain, frames, say, dark=False):
    """{"pmts_off", "pmts_on", "image"}: mean images, each with its "_sd", the scatter of every pixel over the frames; and all frames of the
    image. Everything that gives light is off again when this ends."""
    plan, out, reader, begin = make_plan(cfg), {}, Reader(card), time.perf_counter()

    def step(text, do, *args):  # each with its time: shows where a run ended, and what was slow
        say(f"{time.perf_counter() - begin:6.2f} s  {text}")
        return do(*args)
    try:
        step("scanner on", scanner.start, plan)
        step("card on", card.start, plan)
        reader.start()
        out["pmts_off"], out["pmts_off_sd"], _ = step("frames with the PMTs off", reader.mean, 60, scanner, 5.0)
        for k in range(len(cfg["detectors"])):
            step(f"PMT {k + 1}: gain", pmts.set_gain, k, gain)
            step(f"PMT {k + 1}: on", pmts.set_on, k, True)
        out["pmts_on"], out["pmts_on_sd"], _ = step("frames with the PMTs on", reader.mean, 60, scanner)
        if not dark:
            step("shutter open", scanner.set_shutter, True)
        out["image"], out["image_sd"], raw = step("frames of the image", reader.mean, frames, scanner)
    finally:
        def stop_reading():
            reader.end.set()
            if reader.is_alive():
                reader.join(2)
        try:
            do_all(lambda: scanner.set_shutter(False), pmts.all_off, scanner.stop, stop_reading, card.stop)
            say(f"{time.perf_counter() - begin:6.2f} s  shutter closed, PMTs off, galvo parked")
        finally:
            say(f"{reader.n} frames read; at most {reader.most_waiting} waited in the buffer; the slowest of these took {1000 * reader.busy_s:.0f} ms; "
                f"asking the NI board for problems took up to {1000 * reader.board_s:.0f} ms")
            if getattr(card, "took", None):
                say("Start of the card: " + ", ".join(f"{k} {v:.2f} s" for k, v in card.took.items()))
    for name, images in ((k, v) for k, v in out.items() if not k.endswith("_sd")):
        for k, image in enumerate(images[:, plan.flyback_lines:]):
            say(f"{name}, channel {k + 1}: mean {image.mean():.1f}, darkest line {image.mean(axis=1).min():.1f}, brightest pixel {image.max():.1f}, "
                f"scatter over the frames {np.median(out[name + '_sd'][k, plan.flyback_lines:]):.1f}")
    for k, image in enumerate(out["image"]):
        shift, alike = line_shift(image[plan.flyback_lines:], plan.flyback_lines)
        say(f"Channel {k + 1}: the two scan directions are {shift:.2f} pixels apart (likeness {alike:.2f}; below 0.1 this says nothing)")
    say(f"{'OK' if not reader.lost else 'PROBLEM'}: {reader.lost} frames were lost.")
    return out, raw


def main(args=None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("rig", help="a setup in rigs/, or a settings file (.yaml)")
    a.add_argument("bitfile", nargs="?", help="default: the one of the settings file")
    a.add_argument("--dark", action="store_true", help="the shutter stays closed, also for the frames of the image")
    a.add_argument("--raw", action="store_true", help="also keep every frame of the image (.npy: frame, channel, line, pixel), 1.2 MB each")
    a.add_argument("--reversed", action="store_true", help="the coefficients of the filter in reverse order within each group of 4, the samples "
                   "of one tick of the FPGA: shows which of the 4 is the newest")
    a.add_argument("--gain", type=float, required=True, help="of both PMTs, in percent as in Iris")
    a.add_argument("--frames", type=int, default=120, help="in the mean image")
    a.add_argument("--folder", type=Path, default=REPO_ROOT / "data" / "image_test")
    a = a.parse_args(args)
    file = Path(a.rig) if a.rig.endswith(".yaml") else rigs.RIG_FOLDER / a.rig / "rig.yaml"
    if not shipped(file).exists():  # load_config would take its default values
        raise SystemExit(f"There is no {file}.")
    cfg, a.rig = load_config(file), file.parent.name
    for kind in ("digitizer", "detector"):
        drivers.apply(cfg, cfg["hardware"][kind])
    a.bitfile = cfg["digitizer"]["bitfile"] = a.bitfile or cfg["digitizer"]["bitfile"]
    if a.reversed:
        for key in ("cosine", "sine"):
            c = cfg["digitizer"][key]
            cfg["digitizer"][key] = [v for i in range(0, len(c), 4) for v in reversed(c[i:i + 4])]
    cfg["acquisition"].update(roi=None, layers=1)
    scanner, card, pmts = NiResonant(cfg), IrisFpga(cfg), NiPmt(cfg)
    pmts.check_gain(a.gain)
    order = "reversed in groups of 4" if a.reversed else "normal"
    print(f"{a.rig}: {a.bitfile}, order of the coefficients: {order}")
    print(f"The scanner and both PMTs ({a.gain:g} %) will be turned on" + (", the shutter stays closed.\nIs Iris closed and the room dark?" if a.dark else
          f", and the shutter opened for about {a.frames / 60 + 1:.0f} s.\n"
          "Is Iris closed, the room dark, a test slide under the objective (no animal), and the laser at a low power that you know?"))
    if input("Type yes to go on: ").strip().lower() != "yes":
        print("Nothing was done.")
        return 1
    a.folder.mkdir(parents=True, exist_ok=True)
    name = a.folder / f"{a.rig}_{datetime.now():%Y%m%d_%H%M%S}{'_reversed' if a.reversed else ''}"
    with open(name.with_suffix(".txt"), "w", encoding="utf-8") as log:
        def say(text):
            print(text)
            log.write(text + "\n")
            log.flush()
        say(f"{a.rig}, gain {a.gain:g} %, {a.frames} frames, {a.bitfile}, signature {cfg['digitizer']['signature']}, coefficients {order}{', DARK: shutter closed' if a.dark else ''}")
        try:
            try:
                for device in (pmts, scanner, card):  # opening turns the PMTs off, closes the shutter and stops the scanner
                    device.open()
                images, raw = take(cfg, scanner, card, pmts, a.gain, a.frames, say, a.dark)
            finally:
                do_all(scanner.close, pmts.close, card.close)
        except (Exception, KeyboardInterrupt) as error:
            say(f"PROBLEM: {type(error).__name__}: {error}")
            print("Check that the shutter is closed and the PMTs are off before you turn on the light.")
            return 1
        np.savez_compressed(name.with_suffix(".npz"), bitfile=a.bitfile, signature=cfg["digitizer"]["signature"], gain=a.gain, coefficients=order,
                            **{k: v.astype(np.float32) for k, v in images.items()})
        if a.raw:
            np.save(name.with_suffix(".npy"), raw)
        for k, image in enumerate(images["image"]):
            low, high = np.percentile(image, [1, 99.8])
            write_png16(Path(f"{name}_ch{k + 1}.png"), (np.clip((image - low) / max(high - low, 1e-6), 0, 1) * 65535).astype(np.uint16))
        say(f"Written to {name}*")
    return 0


if __name__ == "__main__":
    sys.exit(main())
