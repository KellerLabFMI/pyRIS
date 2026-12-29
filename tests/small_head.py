"""A made-up head in the place of the template fsaverage: round skull and skin, and two balls as the halves of the brain. So small that the head model is made in seconds."""

import numpy as np

HALF_MM, SIDE_MM = 32.0, 36.0  # of each half: its radius, and how far to the side its middle is
SKIN_MM = 95.0


def write(root):
    """The files that pyRIS needs of fsaverage, in root/fsaverage. Returns root."""
    import mne
    from nibabel import freesurfer
    path = root / "fsaverage"
    (path / "surf").mkdir(parents=True)
    (path / "bem").mkdir()
    ball = mne.surface._get_ico_surface(4)
    around, faces = ball["rr"], ball["tris"]
    for half, side in (("lh", -1), ("rh", 1)):
        freesurfer.write_geometry(path / "surf" / f"{half}.sphere", 100 * around, faces)
        for name, mm in (("white", HALF_MM - 2), ("pial", HALF_MM)):
            freesurfer.write_geometry(path / "surf" / f"{half}.{name}", mm * around + [side * SIDE_MM, 0, 10], faces)
        freesurfer.write_morph_data(path / "surf" / f"{half}.sulc", np.sign(around[:, 1]))  # behind a hill, in front a fold
    few = mne.surface._get_ico_surface(3)
    for name, mm in (("inner_skull", 80.0), ("outer_skull", 87.0), ("outer_skin", SKIN_MM)):
        freesurfer.write_geometry(path / "bem" / f"{name}.surf", mm * few["rr"], few["tris"])
    marks = {"lpa": [-SKIN_MM, 0, 0], "nasion": [0, SKIN_MM, 0], "rpa": [SKIN_MM, 0, 0]}
    FIFF = mne.io.constants.FIFF
    points = [{"kind": FIFF.FIFFV_POINT_CARDINAL, "ident": k + 1, "r": np.array(marks[n]) / 1000, "coord_frame": FIFF.FIFFV_COORD_MRI} for k, n in enumerate(marks)]
    mne.io.write_fiducials(path / "bem" / "fsaverage-fiducials.fif", points, coord_frame="mri", verbose="ERROR")
    mne.write_trans(path / "bem" / "fsaverage-trans.fif", mne.transforms.Transform("head", "mri", np.eye(4)))
    model = mne.make_bem_model("fsaverage", ico=None, subjects_dir=root, verbose="ERROR")
    mne.write_bem_solution(path / "bem" / "fsaverage-5120-5120-5120-bem-sol.fif", mne.make_bem_solution(model, verbose="ERROR"), verbose="ERROR")
    return root
