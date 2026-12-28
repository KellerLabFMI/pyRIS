"""The template head and the sources of the EEG, with a made-up head (small_head.py), and the window that shows them."""

import json
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from small_head import HALF_MM, SIDE_MM, SKIN_MM, write
from test_human import NAMES, ON, moving, opened, page, scan  # noqa: F401: some are fixtures

from pyris.engine.human import eeg, sources, surface, template

MANY = ["Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8", "T7", "C3", "Cz", "C4", "T8", "P7", "P3", "Pz", "P4", "P8", "O1", "O2", "Oz", "FC1", "FC2", "CP1", "CP2", "FC5", "FC6", "CP5", "CP6"]


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    pytest.importorskip("mne"), pytest.importorskip("nibabel")
    return write(tmp_path_factory.mktemp("heads"))


@pytest.fixture(scope="module")
def head(root):
    at, _ = template.electrodes(MANY, {}, {}, root)
    return sources.Head.load_or_make(at, root)


# ------------------------------------------------------------------ the template
def test_the_brain_of_the_template(root, tmp_path):
    mesh = template.brain(root)
    left, right = mesh.places[:mesh.halves], mesh.places[mesh.halves:]
    assert left[:, 0].max() < 0 < right[:, 0].min() and np.linalg.norm(right - [SIDE_MM, 0, 10], axis=1) == pytest.approx(HALF_MM, abs=0.1)
    assert (mesh.faces[len(mesh.faces) // 2:] >= mesh.halves).all()  # the triangles of the right half are of its own corners
    assert template.folder(tmp_path) is None
    for call in (lambda: template.brain(tmp_path), lambda: template.electrodes(MANY, {}, {}, tmp_path), lambda: sources.make(MANY, np.zeros((28, 3)), tmp_path / "x", tmp_path)):
        with pytest.raises(ValueError, match="not on this computer yet"):
            call()


def test_loading_the_template(root, tmp_path, monkeypatch):
    mne = pytest.importorskip("mne")

    def fails(subjects_dir):
        raise OSError("no network")
    monkeypatch.setattr(mne.datasets, "fetch_fsaverage", fails)
    with pytest.raises(ValueError, match="could not be loaded: OSError no network"):
        template.fetch(tmp_path / "new")
    monkeypatch.setattr(mne.datasets, "fetch_fsaverage", lambda subjects_dir: None)
    with pytest.raises(ValueError, match="files of it are missing"):
        template.fetch(tmp_path / "new")
    assert template.fetch(root) == root / "fsaverage"


def test_electrodes_by_their_names_are_on_the_skin(root):
    at, how = template.electrodes([*MANY, "EEG T3-Ref", "Nothing"], {}, {}, root)
    assert "by their names" in how and list(at) == [*MANY, "EEG T3-Ref"] and (at["EEG T3-Ref"] == at["T7"]).all()
    assert all(SKIN_MM - 2 < np.linalg.norm(p) < SKIN_MM + 0.1 for p in at.values())
    assert at["C3"][0] < -30 < 30 < at["C4"][0] and at["Fz"][1] > 40 and at["Oz"][1] < -60 and at["Cz"][2] > 85
    with pytest.raises(ValueError, match="fewer than 4"):
        template.electrodes(["Cz", "Pz", "x"], {}, {}, root)


def test_digitised_electrodes_are_fitted_to_the_head(root):
    """A person with a smaller head that was digitised in other directions."""
    from scipy.spatial.transform import Rotation
    there, _ = template.electrodes(MANY, {}, {}, root)
    marks = {"lpa": (-SKIN_MM, 0, 0), "nasion": (0, SKIN_MM, 0), "rpa": (SKIN_MM, 0, 0)}
    turn = Rotation.from_euler("xyz", (20, -10, 60), degrees=True).as_matrix()

    def of_person(p):
        return tuple(turn @ (0.9 * np.asarray(p, float)) + [12, -30, 44])
    names = [f"E{k}" for k in range(len(MANY))]  # names that say nothing
    at, how = template.electrodes(names, {n: of_person(there[m]) for n, m in zip(names, MANY)}, {n: of_person(p) for n, p in marks.items()}, root)
    assert "digitised" in how
    assert max(np.linalg.norm(at[n] - there[m]) for n, m in zip(names, MANY)) < 6  # corners of the skin are some mm apart


def test_the_template_is_laid_onto_the_brain_of_a_person(root):
    mesh = template.brain(root)
    real = template._matrix(np.r_[np.deg2rad([4, -3, 6]), [8.0, -12, 20], [0.92, 0.95, 0.9]], mesh.middle)
    grid = np.indices((50, 50, 50)).reshape(3, -1).T
    affine = np.diag([4.0, 4, 4, 1])
    affine[:3, 3] = [-92, -112, -80]
    back = template.moved(grid @ affine[:3, :3].T + affine[:3, 3], np.linalg.inv(real))
    # what a scanner sees at 4 mm: both halves and what is between them
    inside = np.min([np.linalg.norm(back - [side, 0, 10], axis=1) for side in np.linspace(-SIDE_MM, SIDE_MM, 25)], 0) < HALF_MM
    outline = surface.of_mask(inside.reshape(50, 50, 50), affine)
    found, far = template.fit(mesh, outline, lambda p: np.ones(len(p), bool))
    off = np.linalg.norm(template.moved(mesh.places, found) - template.moved(mesh.places, real), axis=1)
    assert far < 4 and np.median(off) < 6
    x = template.mni(np.zeros((1, 3)))
    assert x[0] == pytest.approx(template.TO_MNI[:3, 3])


# ------------------------------------------------------------------ the sources
def dipole(head, corner, nam=50.0):
    """µV at the electrodes of one source at a right angle to the surface."""
    import mne
    fixed = mne.convert_forward_solution(head.forward, force_fixed=True, surf_ori=True, use_cps=False, verbose="ERROR")
    field = fixed["sol"]["data"][:, corner] * nam * 1e-9 * 1e6
    return field - field.mean()


def test_a_source_is_found_where_it_is(root, head):
    mesh, rng = template.brain(root), np.random.default_rng(0)
    assert len(head.corners) == 2 * head.halves == len(mesh.places)
    places = mesh.places[head.corners]
    outside = np.array([[-60.0, 5, 30], [58, -10, 32], [-30, 25, 30], [40, -28, 22]])
    for wanted in outside:
        k = int(np.linalg.norm(places - wanted, axis=1).argmin())
        field = dipole(head, k)
        nearest = int(np.abs(field).argmax())
        assert np.linalg.norm(head.places[nearest] - places[k]) < np.median(np.linalg.norm(head.places - places[k], axis=1))
        course = np.sin(np.linspace(0, np.pi, 21))[:, None]
        strength = head.sources(course * field + rng.normal(0, 0.05, (21, len(field))), rng.normal(0, 0.5, (2000, len(field))), 100)
        assert strength.shape == (len(places), 21) and 7 <= strength.max(0).argmax() <= 13
        assert np.linalg.norm(places[strength[:, 10].argmax()] - places[k]) < 20, wanted
    near = head.on_surface(mesh)
    assert np.linalg.norm(places[near] - mesh.places, axis=1).max() < 3 and (near[:mesh.halves] < head.halves).all() and (near[mesh.halves:] >= head.halves).all()


def test_the_head_model_is_made_once(root, head, monkeypatch):
    at = dict(zip(head.names, head.places))
    monkeypatch.setattr(sources.subprocess, "Popen", lambda *a, **k: pytest.fail("made again"))
    again = sources.Head.load_or_make(at, root)
    assert (again.corners == head.corners).all()
    assert not [p for p in (root / "models").iterdir() if p.name.startswith("part") or p.suffix == ".npz"]


def test_a_head_model_that_is_stopped_or_fails(root):
    at = {n: np.array(p) for n, p in zip(MANY[:6], np.eye(6)[:, :3] * 90 + 1)}
    with pytest.raises(InterruptedError):
        sources.Head.load_or_make(at, root, stop=lambda: True)
    with pytest.raises(ValueError, match="could not be made: ValueError the template head is not on this computer"):
        sources.Head.load_or_make(at, root / "none")
    assert not list((root / "models").glob("*.npz")) and not list((root / "none").rglob("*.npz"))


# ------------------------------------------------------------------ fMRI
def test_the_mask_and_signals_that_cannot_be_followed():
    from pyris.engine.human import fmri
    with pytest.raises(ValueError, match="no brain"):
        fmri.brain_mask(np.random.default_rng(0).normal(0, 1, (20, 20, 20)))
    with pytest.raises(ValueError, match="no time between two volumes"):
        fmri.Bold(SimpleNamespace(tr=0))
    bold = moving(np.zeros((40, 6)))
    for values in (np.ones(40), np.full(40, np.nan)):
        with pytest.raises(ValueError, match="no values during the images"):
            bold.of_signal(bold.t, values)
    # the same task, as a signal of the EEG with many samples per second, and as events
    t = np.arange(0, 80, 0.004)
    box = ((t % 20) < 8).astype(float)
    a, b = bold.of_signal(t, box), bold.expected(np.arange(0, 80, 20.0), np.arange(0, 80, 20.0) + 8)
    assert np.corrcoef(a[3:], b[3:])[0, 1] > 0.99
    short = moving(np.zeros((6, 6)))
    with pytest.raises(ValueError, match="too few volumes"):
        short.follow(np.arange(6.0) % 2)
    with pytest.raises(ValueError, match="cannot be told from drift"):
        bold.follow(np.ones(40))


# ------------------------------------------------------------------ the window
@pytest.fixture
def with_head(root, page, monkeypatch):  # noqa: F811
    monkeypatch.setattr(template, "FOLDER", root)
    return page


def ready(page, w, *kinds):  # noqa: F811
    page.until(lambda: all(k in w.values for k in kinds) and not w._dirty and w.painter.since is None and w.view.picture is not None and not w.worker.doing)


def test_the_eeg_on_the_template(scan, with_head):  # noqa: F811
    page = opened(with_head, scan / "sub-01_task-tap_eeg.vhdr")  # noqa: F811
    page.human_brain_btn.click()
    w = page.brain_window
    ready(page, w, "voltage")
    assert not w.scan and not w.head_btn.isVisibleTo(w) and w.planes_box.isHidden() and [w.shown.itemData(k) for k in range(w.shown.count())] == ["voltage", "sources"]
    assert w.around.currentText() == "Stimulus/S  1" or w.evoked[2] >= 5
    assert "10 electrodes, placed by their names" in w.eeg_words.text() and "look bad: O1" in w.eeg_words.text()  # it alone has the strong 10 Hz
    t, mean, n = w.evoked
    row = next(r for r in page.responses.rows if r.name == w.around.currentData()[1])
    x = page.ephys.sources[0]
    columns = [k for k, (name, _) in enumerate(x.channels) if name in w.electrodes]
    own = eeg.evoked(x.data()[:, columns] * x.per_bit[columns], x.rate, np.asarray(row.on) - x.offset_s, 0.2, 0.6, 1, 40)
    np.testing.assert_allclose(mean, own[1] - own[1].mean(1, keepdims=True), atol=1e-3)
    assert n == own[2]
    # the moment
    w._to_peak()
    assert w.when.value() == int(np.where(t > 0.02, mean.std(1), 0).argmax()) and f"mean of {n}" in w.when_words.text()
    w.when.setValue(0)
    assert w.when_words.text().startswith("-200 ms") and w.line.value() == pytest.approx(-0.2)
    # wrong frequencies are told, and nothing is lost
    w.low.setValue(50)
    page.until(lambda: "lower frequency has to be below" in w.status._said[1])
    assert w.evoked[0] is t
    w.low.setValue(1)
    # the sources
    w.shown.setCurrentIndex(w.shown.findData("sources"))
    ready(page, w, "sources")
    assert w.values["sources"].shape == (len(t), len(w.head.corners)) and w._now().shape == (len(w.mesh.places),)
    low, high = w._own_limits["sources"]
    assert w.limit.value() == low < high == w.top.value()
    w._to_peak()
    w._clicked(int(np.nanargmax(w._now())))
    if w.areas:  # sources of noise can be weaker than the limit
        assert w.areas[0]["of"] == "sources" and "cm²" in w.table.item(0, 1).text()
    w.shown.setCurrentIndex(w.shown.findData("voltage"))
    assert w.limit.value() == 0
    w.close()
    assert not w.timer.isActive()


def test_the_images_on_the_template(scan, with_head):  # noqa: F811
    """The template is fitted to the brain in the images, and the map comes to its corners."""
    page = opened(with_head, scan / "sub-01_task-tap_bold.nii.gz")  # noqa: F811
    page.human_brain_btn.click()
    w = page.brain_window
    ready(page, w, "fmri")
    page.until(lambda: w.eeg is not None)
    assert w.move is not None and "fitted to the outline" in w.head_words.text() and w.edge.isVisibleTo(w)
    assert [w.shown.itemData(k) for k in range(w.shown.count())] == ["fmri", "quality", "voltage", "sources"]
    assert "(MNI, roughly)" in w.map_words.text()
    best = w.bold.voxels[np.abs(w.map.t).argmax()]
    assert w.at == pytest.approx(w.bold.place(best))  # the slices go to the strongest place
    back = template.moved(template.moved(w.at[None], np.linalg.inv(w.move)), w.move)[0]
    assert back == pytest.approx(w.at)
    w.shown.setCurrentIndex(w.shown.findData("voltage"))
    ready(page, w, "voltage")
    without = w.view.picture.rgb.copy()
    w.limit.setValue(0), w.edge.setChecked(True)
    w._own_limits["fmri"] = (0.5, 5.0)
    w._stale()
    page.until(lambda: not w._dirty and w.painter.since is None and (w.view.picture.rgb.shape != without.shape or (w.view.picture.rgb != without).any()))


def mouse(view, kind, x, y, buttons=QtCore.Qt.MouseButton.LeftButton):
    at = QtCore.QPointF(x, y)
    held = buttons if kind != QtCore.QEvent.Type.MouseButtonRelease else QtCore.Qt.MouseButton.NoButton
    return QtGui.QMouseEvent(kind, at, view.mapToGlobal(at), buttons if kind != QtCore.QEvent.Type.MouseMove else QtCore.Qt.MouseButton.NoButton, held, QtCore.Qt.KeyboardModifier.NoModifier)


def drag(view, *points):
    T = QtCore.QEvent.Type
    view.mousePressEvent(mouse(view, T.MouseButtonPress, *points[0]))
    for p in points[1:]:
        view.mouseMoveEvent(mouse(view, T.MouseMove, *p))
    view.mouseReleaseEvent(mouse(view, T.MouseButtonRelease, *points[-1]))


def test_the_brain_is_turned_and_areas_are_taken_with_the_mouse(scan, page, tmp_path, monkeypatch):  # noqa: F811
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.human_brain_btn.click()
    w = page.brain_window
    ready(page, w, "fmri")
    v, first = w.view, (w.view.around, w.view.tilt)
    drag(v, (100, 100), (150, 100), (150, 120))
    assert v.around == pytest.approx(first[0] - 20) and v.tilt == pytest.approx(first[1] + 8) and not w.areas
    v.wheelEvent(QtGui.QWheelEvent(QtCore.QPointF(5, 5), v.mapToGlobal(QtCore.QPointF(5, 5)), QtCore.QPoint(), QtCore.QPoint(0, 120), QtCore.Qt.MouseButton.NoButton,
                                   QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False))
    assert v.zoom > 1.1
    v.mouseDoubleClickEvent(None)
    assert (v.around, v.tilt, v.zoom) == (*first, 1.0)
    # look at the coloured spot from the front of its own place, so that it is in the middle
    corner = int(np.nanargmax(w.values["fmri"]))
    out = w.mesh.places[corner] - w.mesh.middle
    v.look(float(np.rad2deg(np.arctan2(out[0], -out[1]))), float(np.rad2deg(np.arcsin(out[2] / np.linalg.norm(out)))))
    ready(page, w)
    seen = v.picture.seen
    strong = np.nan_to_num(w.values["fmri"]) >= w.limit.value()
    ys, xs = np.nonzero((seen >= 0) & strong[np.maximum(seen, 0)])
    assert len(ys) > 20
    k = v.width() / seen.shape[1]
    x, y, far = xs.mean() * k, ys.mean() * k, 1.5 * k * max(np.ptp(xs), np.ptp(ys))
    middle = np.hypot(xs - xs.mean(), ys - ys.mean()).argmin()
    drag(v, (xs[middle] * k + 0.5, ys[middle] * k + 0.5))
    assert len(w.areas) == 1 and strong[w.areas[0]["corners"]].all()
    drag(v, (1, 1))  # beside the brain: nothing
    assert len(w.areas) == 1
    # draw around it
    w.draw_btn.setChecked(True)
    drag(v, *((x + far * np.cos(a), y + far * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 20)))  # it ends where it began, and is no click
    assert len(w.areas) == 2 and (v.around, v.tilt) != first and set(w.areas[0]["corners"]) & set(w.areas[1]["corners"])
    assert strong[w.areas[1]["corners"]].all() and w.table.item(1, 0).text() == "Area 2"
    w._drew(np.flatnonzero(~strong)[:50])
    assert "Nothing is coloured inside" in w.status._said[1]
    w._clicked(int(np.flatnonzero(~strong)[0]))
    assert "Nothing is coloured there" in w.status._said[1] and len(w.areas) == 2
    w.draw_btn.setChecked(False)
    for _ in range(8):
        w._clicked(corner)
    assert len(w.areas) == 8 and "8 areas already" in w.status._said[1]
    # the picture as a file
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "brain.png"), ""))
    w.save_btn.click()
    assert QtGui.QImage(str(tmp_path / "brain.png")).width() >= v.width()
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "none" / "brain.png"), ""))
    w.save_btn.click()
    assert "could not be saved" in w.status._said[1]


def test_the_slices_and_an_anatomical_image(scan, page, tmp_path, monkeypatch):  # noqa: F811
    import nibabel
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.human_brain_btn.click()
    w = page.brain_window
    ready(page, w, "fmri")
    plane = w.planes[2]  # from above: right and front
    before = w.at.copy()
    r = plane._rect()
    drag(plane, (r.left() + 0.75 * r.width(), r.top() + 0.25 * r.height()))
    low, high = np.array(plane.low), np.array(plane.high)
    assert w.at[:2] == pytest.approx(low + 0.75 * (high - low), abs=0.5) and w.at[2] == before[2]
    assert w.planes[0].at == pytest.approx((w.at[1], w.at[2])) and w.planes[1].at == pytest.approx((w.at[0], w.at[2]))
    plane.grab()  # it can be painted
    # an image with one bright half, of other voxels than the fMRI
    data = np.zeros((90, 90, 70), np.int16)
    data[45:] = 1000  # the right half
    affine = np.diag([2.0, 2, 2, 1])
    affine[:3, 3] = -90, -90, -70
    nibabel.save(nibabel.Nifti1Image(data, affine), tmp_path / "T1.nii.gz")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a, **k: (str(tmp_path / "T1.nii.gz"), ""))
    w.anatomy_btn.click()
    page.until(lambda: w.anatomy is not None)
    assert w.anatomy_btn.text() == "T1.nii.gz"
    shown = np.array(w.planes[1]._data, float).mean(2)
    half = shown.shape[1] // 2
    assert np.median(shown[:, half + 5:-5]) > 100 > np.median(shown[:, 5:half - 5])  # right is at the right


def test_a_map_of_an_area_and_with_a_length(scan, page):  # noqa: F811
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.human_brain_btn.click()
    w = page.brain_window
    ready(page, w, "fmri")
    usual = w.map.t
    w.long.setValue(2.0)
    w.map_btn.click()
    page.until(lambda: w.map.t is not usual and not w.worker.doing)
    make = w._regressor()
    np.testing.assert_allclose(make(w.bold), w.bold.expected(ON, ON + 2.0))
    assert w.map.t.max() < usual.max()  # the task lasts longer
    assert json.dumps(w.choices)  # what is kept can be written
    w.smooth.setValue(0)
    assert w.choices["smooth_mm"] == 0.0
    w._stop()
    assert w.status._said[1] == "Stopped."
    QtTest.QTest.qWait(1)


def test_the_template_is_loaded_with_the_button(scan, root, page, monkeypatch):  # noqa: F811
    opened(page, scan / "sub-01_task-tap_eeg.vhdr")
    page.human_brain_btn.click()
    w = page.brain_window
    assert w.head_btn.isVisibleTo(w) and "Load the template head" in w.status._said[1]

    def fails():
        raise ValueError("the template head could not be loaded: no network")
    monkeypatch.setattr(template, "fetch", fails)
    w.head_btn.click()
    page.until(lambda: "no network" in w.status._said[1])
    assert w.head_btn.isEnabled()

    def loads():
        monkeypatch.setattr(template, "FOLDER", root)
        return root
    monkeypatch.setattr(template, "fetch", loads)
    w.head_btn.click()
    page.until(lambda: "voltage" in w.values)
    assert not w.head_btn.isVisibleTo(w) and len(w.electrodes) == len(NAMES) - 2  # without the ECG, and O1 that looks bad
