"""Where in the brain an EEG comes from: the inverse solution of MNE-Python, with the template head (template.py). No Qt.

    head = Head.load_or_make(places, ...)            # one minute the first time for these electrodes, then from a file
    found = head.sources(evoked, noise, how_many)    # strength [places x times], as many times the noise (dSPM)

The head model has three layers (skin, skull, brain). The sources are on the cortex, 5 mm apart, mostly at a right angle to it. In a trial with the public data set
ds000248 of OpenNeuro, single sources of 20 nAm were found 23 mm from their place at the median, with 59 electrodes; with the head of the person 19 mm.

It runs as a program of its own, so that the window stays quick and it can be stopped at any time:
    python -m pyris.engine.human.sources places.npz out-fwd.fif
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from .. import own_process
from . import library, template

METHODS = {"dSPM": "dSPM", "sLORETA": "sLORETA", "eLORETA": "eLORETA", "MNE": "Minimum norm"}
SPACING = "ico4"
SNR = 3.0
WITH = "1"  # of the way in which these files are made: another one makes them anew


def _file(names, places, root) -> Path:
    key = hashlib.sha256(repr((WITH, SPACING, list(names), np.round(places, 1).tolist())).encode()).hexdigest()[:16]
    return Path(root or template.FOLDER) / "models" / f"{key}-fwd.fif"


def _info(names, places, path: Path):
    """The electrodes as MNE-Python wants them, and the way from the head to the MRI."""
    mne = library("mne")
    fid = {int(d["ident"]): d["r"] for d in mne.io.read_fiducials(path / "bem" / "fsaverage-fiducials.fif", verbose="ERROR")[0]}
    montage = mne.channels.make_dig_montage({n: p / 1000 for n, p in zip(names, places)}, lpa=fid[1], nasion=fid[2], rpa=fid[3], coord_frame="mri")
    info = mne.create_info(list(names), 250.0, "eeg", verbose="ERROR")
    info.set_montage(montage, verbose="ERROR")
    return info, mne.transforms.invert_transform(mne.channels.compute_native_head_t(montage))


def make(names, places, out: Path, root: Path | None = None) -> None:
    mne = library("mne")
    path = template.folder(root)
    if path is None:
        raise ValueError("the template head is not on this computer yet")
    info, trans = _info(names, places, path)
    space = path.parent / "models" / f"{SPACING}-src.fif"
    space.parent.mkdir(exist_ok=True)
    if space.exists():
        source = mne.read_source_spaces(space, verbose="ERROR")
    else:
        source = mne.setup_source_space(template.HEAD, SPACING, surface="white", subjects_dir=path.parent, add_dist=False, verbose="ERROR")
        part = space.with_name(f"part{time.time_ns()}-src.fif")
        mne.write_source_spaces(part, source, verbose="ERROR")
        part.replace(space)
    forward = mne.make_forward_solution(info, trans, source, path / "bem" / "fsaverage-5120-5120-5120-bem-sol.fif", meg=False, eeg=True, mindist=5.0, verbose="ERROR")
    part = out.with_name(f"part{time.time_ns()}-fwd.fif")
    mne.write_forward_solution(part, forward, verbose="ERROR")
    part.replace(out)


class Head:
    def __init__(self, names, places, file: Path, root: Path | None = None):
        mne = library("mne")
        self.names, self.places = list(names), np.asarray(places, float)
        self.info, _ = _info(self.names, self.places, template.folder(root))
        self.forward = mne.read_forward_solution(file, verbose="ERROR")
        n = sum(len(s["vertno"]) for s in self.forward["src"][:1])
        left = len(self.forward["src"][0]["rr"])
        self.corners = np.concatenate([self.forward["src"][0]["vertno"], self.forward["src"][1]["vertno"] + left])  # numbers of the corners of template.brain()
        self.halves = n

    @classmethod
    def load_or_make(cls, places: dict[str, np.ndarray], root: Path | None = None, wait=lambda: None, stop=lambda: False) -> "Head":
        """ValueError if it cannot be made, InterruptedError if stop() said so. wait: holds while something is recorded, before it begins."""
        names, at = list(places), np.array(list(places.values()), float)
        file = _file(names, at, root)
        if not file.exists():
            wait()
            file.parent.mkdir(parents=True, exist_ok=True)
            given = file.with_name(file.name + ".npz")
            np.savez(given, names=np.array(names), places=at, root=str(root or template.FOLDER))
            flags = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            run = subprocess.Popen(own_process.command("pyris.engine.human.sources", given, file), stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, **flags)
            try:
                while True:
                    try:
                        _, error = run.communicate(timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        if stop():
                            raise InterruptedError from None
            finally:
                if run.poll() is None:
                    run.kill()
                    run.wait()
                given.unlink(missing_ok=True)
            if run.returncode:
                raise ValueError(f"the head model could not be made: {(error.strip().splitlines() or ['no reason was given'])[-1]}")
        return cls(names, at, file, root)

    def sources(self, evoked_uv: np.ndarray, noise_uv: np.ndarray, times: int, method: str = "dSPM") -> np.ndarray:
        """evoked_uv: [samples x electrodes], in the order of names. noise_uv: single trials before the events, one below the other [samples x electrodes]. times: how
        many trials the mean has."""
        mne = library("mne")
        from mne.minimum_norm import apply_inverse, make_inverse_operator
        noise = noise_uv - noise_uv.mean(0)
        k = len(self.names)
        less = np.eye(k) - 1 / k  # the mean of all electrodes as the reference
        spread = (noise @ less).T @ (noise @ less) / max(len(noise) - 1, 1) * 1e-12
        spread += 0.05 * np.trace(spread) / k * np.eye(k)
        with mne.utils.use_log_level("ERROR"):
            mean = mne.EvokedArray(evoked_uv.T * 1e-6, self.info, 0.0, nave=int(times)).set_eeg_reference(projection=True)
            covariance = mne.Covariance(spread, self.names, [], [], max(len(noise) - 1, 1))
            inverse = make_inverse_operator(mean.info, self.forward, covariance, loose=0.2, depth=0.8)
            return apply_inverse(mean, inverse, 1 / SNR ** 2, method).data.astype(np.float32)

    def on_surface(self, mesh) -> np.ndarray:
        """For each corner of template.brain(), the number of the source nearest to it on its half."""
        from scipy.spatial import cKDTree
        half, out = mesh.halves, np.empty(len(mesh.places), int)
        for a, b, c, d in ((0, half, 0, self.halves), (half, len(mesh.places), self.halves, len(self.corners))):
            out[a:b] = c + cKDTree(mesh.places[self.corners[c:d]]).query(mesh.places[a:b])[1]
        return out


def main(given: str, out: str) -> int:
    with np.load(given) as f:
        names, places, root = f["names"].tolist(), f["places"], Path(str(f["root"]))
    try:
        make(names, places, Path(out), root)
    except Exception as error:
        print(f"{type(error).__name__} {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
