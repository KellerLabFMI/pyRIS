"""The template head fsaverage (FreeSurfer; the mean of 40 people), for recordings without an anatomical image of the person. No Qt.

It is not part of pyRIS: fetch() loads it once with MNE-Python (some 450 MB, osf.io), after the user has said yes. Places on it are mm in its own space, which
is close to MNI: mni() gives that.

    mesh = brain()                        # the surface of the cortex, with folds
    move = fit(mask, affine)              # 4 x 4: from the template into the images of the scanner of a person
    at = electrodes(names, positions, fiducials)           # where they are on the head of the template
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from ..config import REPO_ROOT
from . import library
from .eeg import plain
from .surface import Mesh

HEAD = "fsaverage"
FOLDER = REPO_ROOT / "data" / "heads"
NEEDS = ("surf/lh.pial", "surf/rh.pial", "surf/lh.white", "surf/rh.white", "surf/lh.sulc", "surf/rh.sulc", "bem/outer_skin.surf", "bem/fsaverage-fiducials.fif",
         "bem/fsaverage-trans.fif", "bem/fsaverage-5120-5120-5120-bem-sol.fif")
MB = 450
TO_MNI = np.array([[0.9975, -0.0073, 0.0176, -0.0429], [0.0146, 1.0009, -0.0024, 1.5496], [-0.0130, -0.0093, 0.9971, 1.1840], [0, 0, 0, 1.0]])  # FreeSurfer, MNI305 to MNI152
FEW = 20  # electrodes with a digitised place: fewer say too little about the shape of the head


def folder(root: Path | None = None) -> Path | None:
    """Where it is. None: it was not loaded yet."""
    path = Path(root or FOLDER) / HEAD
    return path if all((path / n).exists() for n in NEEDS) else None


def fetch(root: Path | None = None) -> Path:
    """ValueError if that fails. What is there already is not loaded again."""
    mne = library("mne")
    root = Path(root or FOLDER)
    root.mkdir(parents=True, exist_ok=True)
    try:
        with mne.utils.use_log_level("ERROR"):
            mne.datasets.fetch_fsaverage(subjects_dir=root)
    except Exception as error:  # of the network, the disk, the archive
        raise ValueError(f"the template head could not be loaded: {type(error).__name__} {error}") from None
    if (path := folder(root)) is None:
        raise ValueError("the template head was loaded, but files of it are missing")
    return path


def _geometry(path: Path):
    return library("nibabel").freesurfer.read_geometry(path)


def brain(root: Path | None = None, surface: str = "pial") -> Mesh:
    path = folder(root)
    if path is None:
        raise ValueError("the template head is not on this computer yet")
    (a, fa), (b, fb) = (_geometry(path / "surf" / f"{h}.{surface}") for h in ("lh", "rh"))
    depth = np.concatenate([library("nibabel").freesurfer.read_morph_data(path / "surf" / f"{h}.sulc") for h in ("lh", "rh")])
    return Mesh(np.vstack([a, b]).astype(np.float32), np.vstack([fa, fb + len(a)]).astype(np.int64), np.clip(0.5 - depth / 2, 0, 1).astype(np.float32), len(a))


def mni(places: np.ndarray) -> np.ndarray:
    return np.asarray(places, float) @ TO_MNI[:3, :3].T + TO_MNI[:3, 3]


def moved(places: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    return np.asarray(places, float) @ matrix[:3, :3].T + matrix[:3, 3]


def _matrix(x: np.ndarray, middle) -> np.ndarray:
    """x: turn, shift in mm, size along each axis."""
    m = np.eye(4)
    m[:3, :3] = Rotation.from_rotvec(x[:3]).as_matrix() * x[6:9]
    m[:3, 3] = x[3:6] - m[:3, :3] @ middle
    return m


def fit(mesh: Mesh, outline: Mesh, seen) -> tuple[np.ndarray, float]:
    """(4 x 4 from the template to the images, mm that their outlines are apart at the median). mesh: brain(). outline: of the brain in the images (surface.of_mask).
    seen: True for places [n x 3] that are in the images: often the lowest part of the brain is not."""
    from scipy.spatial import ConvexHull
    # the template without its folds: the same outline as the images have at their resolution
    hull = mesh.places[ConvexHull(mesh.places).vertices]
    tree = cKDTree(mesh.places[::4])
    corners = outline.places[::max(1, len(outline.places) // 4000)]
    size = np.ptp(outline.places, axis=0)[:2] / np.ptp(mesh.places, axis=0)[:2]
    k = float(np.clip(size.mean(), 0.75, 1.25))
    top = outline.places[:, 2].max() - k * (mesh.places[:, 2].max() - mesh.middle[2])
    first = np.r_[0, 0, 0, outline.middle[:2], top, k, k, k]
    inner = outline.places.min(0) + 3, outline.places.max(0) - 3
    edge = ((corners > inner[0]) & (corners < inner[1]))[:, 2]  # not where the images end
    corners = corners[edge]

    def apart(x, soft=12.0):
        m = _matrix(x, mesh.middle)
        back = moved(corners, np.linalg.inv(m))
        near = tree.query(back)[0] * np.cbrt(abs(np.linalg.det(m[:3, :3])))
        over = moved(hull, m)
        inside = seen(over)
        far = np.where(inside, cKDTree(outline.places).query(over)[0], 0)
        few = np.sqrt(len(corners) / max(len(hull), 1))
        return np.r_[np.minimum(near, soft), 0.5 * few * np.minimum(far, soft), 8 * (x[6:9] - x[6:9].mean()) * np.sqrt(len(corners)) / 2]
    found = least_squares(apart, first, x_scale=np.r_[[0.05] * 3, [5.0] * 3, [0.05] * 3], bounds=(np.r_[[-0.7] * 3, [-np.inf] * 3, [0.7] * 3], np.r_[[0.7] * 3, [np.inf] * 3, [1.35] * 3]),
                          diff_step=1e-3, max_nfev=40)
    m = _matrix(found.x, mesh.middle)
    near = tree.query(moved(corners, np.linalg.inv(m)))[0]
    return m, float(np.median(near))


# ------------------------------------------------------------------ electrodes
def _standard(path: Path) -> dict[str, np.ndarray]:
    """Of the 10-05 system, on the skin of the template, by their names in small letters."""
    mne = library("mne")
    montage = mne.channels.make_standard_montage("colin27_1005")
    trans = mne.read_trans(path / "bem" / "fsaverage-trans.fif", verbose="ERROR")  # from the head to the MRI
    if trans["from"] != mne.io.constants.FIFF.FIFFV_COORD_HEAD:
        trans = mne.transforms.invert_transform(trans)
    native = mne.channels.compute_native_head_t(montage)
    to = trans["trans"] @ native["trans"]
    out = {n.lower(): 1000 * (to[:3, :3] @ p + to[:3, 3]) for n, p in montage.get_positions()["ch_pos"].items()}
    for old, new in (("t3", "t7"), ("t4", "t8"), ("t5", "p7"), ("t6", "p8")):
        out.setdefault(old, out[new])
    return out


def electrodes(names, positions: dict, fiducials: dict, root: Path | None = None) -> tuple[dict[str, np.ndarray], str]:
    """({name: mm on the skin of the template}, how in words). Digitised places are used if nasion and ears are among them, else the names."""
    path = folder(root)
    if path is None:
        raise ValueError("the template head is not on this computer yet")
    skin, faces = _geometry(path / "bem" / "outer_skin.surf")
    tree = cKDTree(np.vstack([skin, skin[faces].mean(1)]))
    if len(positions) >= FEW and len(fiducials) == 3:
        points = np.array(list(positions.values()), float)
        marks = np.array([fiducials[k] for k in ("lpa", "nasion", "rpa")], float)
        there = library("mne").io.read_fiducials(path / "bem" / "fsaverage-fiducials.fif", verbose="ERROR")[0]
        there = 1000 * np.array([next(d["r"] for d in there if int(d["ident"]) == k) for k in (1, 2, 3)])
        middle = marks.mean(0)
        turn, _ = Rotation.align_vectors(there - there.mean(0), marks - middle)

        def apart(x):
            m = _matrix(x, middle)
            return np.r_[(moved(marks, m) - there).ravel(), 0.4 * np.minimum(tree.query(moved(points, m))[0], 15)]
        first = np.r_[turn.as_rotvec(), there.mean(0), 1, 1, 1]
        m = _matrix(least_squares(apart, first, x_scale=np.r_[[0.05] * 3, [5.0] * 3, [0.02] * 3]).x, middle)
        at, words = moved(points, m), "by their digitised places"
        found = dict(zip(positions, skin_of(tree, at)))
    else:
        known = _standard(path)
        found = {n: known[plain(n)] for n in names if plain(n) in known}
        found = dict(zip(found, skin_of(tree, np.array(list(found.values()))))) if found else {}
        words = "by their names, at the standard places of the 10-05 system"
    if len(found) < 4:
        raise ValueError("fewer than 4 electrodes have a digitised place or a name of the 10-20 system")
    return found, words


def skin_of(tree: cKDTree, at: np.ndarray) -> np.ndarray:
    return tree.data[tree.query(at)[1]]
