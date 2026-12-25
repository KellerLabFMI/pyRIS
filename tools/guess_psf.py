"""The PSF that pyRIS infers from z series (engine/twophoton/psf_guess.py), with what it is taken from, to compare it with a measurement.

    python guess_psf.py --step 2.0 [--um 0.135 0.135] stack.npy [more.npy ...]

stack.npy: images [depth, line, pixel] with the depths in line. --step: µm from one depth to the next. --um: size of a pixel (x, y). The files are only read.
"""

import argparse

import numpy as np

from pyris.engine.twophoton import psf_guess


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("stacks", nargs="+")
    p.add_argument("--step", type=float, required=True)
    p.add_argument("--um", type=float, nargs=2, default=(0.135, 0.135))
    a = p.parse_args()
    size = a.step, a.um[1], a.um[0]
    print("inferred z x sideways; fits: 10, 25, 50, 75 % of them in z | sideways")
    for number, path in enumerate(a.stacks, 1):
        images = np.load(path).astype(np.float32)
        got, fits = psf_guess.guess(images, size), psf_guess.fits_in(images, size)
        parts = " | ".join(" ".join(f"{v:.2f}" for v in np.percentile(fits[:, k], (10, 25, 50, 75))) for k in (1, 0)) if len(fits) else "-"
        print(f"{number}: {got.fwhm_um[0]:.2f} x {got.fwhm_um[1]:.2f}; {len(fits)} fits: {parts} {got.why}", flush=True)


if __name__ == "__main__":
    main()
