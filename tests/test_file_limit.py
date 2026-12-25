"""The longest file (storage.limit_file, storage.max_file_min): on, off, and what the window says about it."""

import copy
from pathlib import Path

import numpy as np
import pytest
import yaml

from pyris.engine.config import DEFAULTS, REPO_ROOT, load_config
from pyris.engine.engine import Engine
from pyris.engine.fiber import fiberfile, protocol as p
from pyris.engine.fiber.engine import FiberEngine
from pyris.engine.files import file_minutes
from pyris.engine.twophoton.acquisition import plan_acquisition
from pyris.engine.twophoton.scan import make_plan
from pyris.engine.twophoton.settings import TWOPHOTON
from pyris.engine.widfile import read_wii
from test_notes import noted
from test_recorded import comes_back
from test_acquire_layout import window as widefield  # noqa: F401
from test_auxrec_window import window as auxrec  # noqa: F401
from test_fiber_engine import engine as fiber, scanned  # noqa: F401
from test_session_details import bar as twophoton  # noqa: F401

OFF = {"limit_file": False}


def test_minutes():
    assert file_minutes(DEFAULTS) == file_minutes(TWOPHOTON) == 5
    assert file_minutes({"storage": {"max_file_min": 3}}) == 3  # settings from before
    assert file_minutes({"storage": {"max_file_min": 3, **OFF}}) == 0


@pytest.mark.parametrize("limit, files", [(True, 3), (False, 1)])
def test_widefield_files_have_every_frame(tmp_path, limit, files):
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg.update(min_free_disk_gb=0, **{k: str(tmp_path / k) for k in ("save_folder", "test_stack_id_folder", "lost_frames_folder",
                                                                       "records_folder")})
    cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
    cfg["simulation"]["prerendered"] = True
    cfg["storage"].update(max_file_min=1 / 60, limit_file=limit)
    cfg["hardware"]["opto"] = False
    e = Engine(cfg)
    try:
        e.wait_ready()
        assert e.file_bytes_per_s == pytest.approx((256 * 128 * 2 + 4) * e.plan().fps)
        info = e.start_recording(duration_s=2.5)
        e.wait_idle(60)
        assert e.last_result["problems"] == [] and info["files"] == files
        saved = {}
        for wii in Path(cfg["save_folder"]).glob("*.wii"):
            saved.setdefault(wii.stem.split("_")[-1], []).append(int(read_wii(wii)["Frames_saved"]))
        assert len(saved) == 2 and all(len(n) == files and sum(n) == info["frames"] for n in saved.values())
        for k in range(files):
            note = noted(e, f"S1-T{info['stack'] + k}", cfg["save_folder"], cfg["records_folder"])
            assert note["file"] == k + 1 and note["first_stack_id"] == info["stack"] and note["role"] == "main"
            comes_back(note["recording"], [cfg["save_folder"], cfg["records_folder"]])
    finally:
        e.shutdown()


def test_two_photon_plan():
    cfg = copy.deepcopy(TWOPHOTON)
    cfg["acquisition"]["duration_s"] = 660
    rounds = plan_acquisition(cfg, make_plan(cfg), 930).rounds
    assert len(plan_acquisition(cfg, make_plan(cfg), 930).files) == 3
    cfg["storage"].update(OFF)
    assert plan_acquisition(cfg, make_plan(cfg), 930).files == [rounds]


def test_fiber_protocol_in_several_files(fiber):  # noqa: F811
    e = fiber
    scanned(e)
    e.cfg["storage"]["max_file_min"] = 3 / 60  # 150 frames
    prot = p.Protocol("test", baseline_before_ms=500, baseline_after_ms=300, blocks=1, pre_ms=1500, stim_ms=200, post_min_ms=400,
                      post_max_ms=600, conditions=p.fill_combinations([(1, "f0"), (3, "f2")], [20]))
    started = e.start_protocol(prot, seed=3)
    whole = p.schedule_table(e.job["protocol"][1])
    e.wait_idle()
    assert e.last_result["problems"] == [] and started["files"] == 2
    movies = sorted(Path(e.cfg["save_folder"]).glob("*.tif"))
    configs = [fiberfile.read_h5(str(m)[:-4] + "_config.h5") for m in movies]
    assert [c["frames_saved"] for c in configs] == [150, started["frames"] - 150]
    assert [c["recording"]["first_frame"] for c in configs] == [0, 150] and [c["recording"]["file"] for c in configs] == [1, 2]
    assert configs[0]["acquisition_start"] < configs[0]["acquisition_end"] and configs[0]["acquisition_start"] < configs[1]["acquisition_start"]
    assert all(c["finished"] and c["protocol"]["n_trials"] == 2 for c in configs)
    # every trial once, with the frames of its own movie; the camera lost nothing at the change
    found = [(t, f + c["recording"]["first_frame"]) for c in configs
             for t, f in zip(c["protocol"]["trials"]["trial"], c["protocol"]["trials"]["stim_frame"])]
    assert found == list(zip(whole["trial"], whole["stim_frame"]))
    aux = [fiberfile.read_h5(str(m)[:-4] + "_aux.h5") for m in movies]
    assert np.concatenate([a["frames"]["camera_frame_number"] for a in aux]).tolist() == list(range(1, started["frames"] + 1))
    for c, a in zip(configs, aux):  # the stimulated fiber answers there
        for trial, f, at, n in zip(*(c["protocol"]["trials"][k] for k in ("trial", "fiber", "stim_frame", "stim_frames"))):
            means = a["roi_traces"]["values"][:, [1, 3, 4, 6].index(f)]
            assert means[at + 2:at + n].mean() > 1.3 * means[max(0, at - 10):at + 1].mean(), trial


def test_fiber_without_the_limit(fiber):  # noqa: F811
    fiber.cfg["storage"].update(max_file_min=0.5 / 60, **OFF)
    started = fiber.start_recording(duration_s=1.2)
    fiber.wait_idle()
    config = fiberfile.read_h5(started["names"]["wii0"])
    assert started["files"] == 1 and config["frames_saved"] == started["frames"] and "recording" not in config


def test_fiber_settings_from_before(tmp_path):
    """They have 0 minutes, because there was no limit: it is on now, with the usual length."""
    cfg = load_config(REPO_ROOT / "rigs" / "rig8-fiber" / "rig.yaml")
    cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"))
    cfg["storage"]["max_file_min"] = 0
    e = FiberEngine(cfg)
    try:
        assert file_minutes(cfg) == 5
        e.wait_ready()
    finally:
        e.shutdown()


def storage_page(settings):
    settings.show_field(("storage", "limit_file"))
    fields = {f.path[-1]: f for f in settings.fields["Storage"]}
    return fields["limit_file"], fields["max_file_min"].widget


def test_settings_say_what_the_limit_is(widefield):  # noqa: F811
    w = widefield
    settings = w.settings
    box, minutes = storage_page(settings)
    assert box.widget.isChecked() and minutes.isEnabled()
    assert "The limit is 5 min" in box.status.text() and "GB" in box.status.text()
    minutes.setValue(10)
    assert "The limit is 10 min" in box.status.text()
    box.widget.setChecked(False)
    assert "No limit" in box.status.text() and not minutes.isEnabled()
    w.duration.setValue(1200)
    settings.apply()
    assert w.cfg["storage"]["limit_file"] is False and w.cfg["storage"]["max_file_min"] == 10
    assert yaml.safe_load(Path(w.cfg["_path"]).with_name("settings.yaml").read_text(encoding="utf-8"))["storage"]["limit_file"] is False
    assert "files" not in w.size_label.text()
    box.widget.setChecked(True)
    settings.apply()
    assert "in 2 files" in w.size_label.text()


def test_acquire_page_of_the_two_photon(twophoton):  # noqa: F811
    w = twophoton[0]
    box, minutes = storage_page(w.settings)
    assert "The limit is 5 min" in box.status.text() and "GB" in box.status.text()
    box.widget.setChecked(False)
    w.settings.apply()
    assert w.acq.max_file.text() == "No limit" and not w.acq.max_file.isEnabled()
    w.acq.store()
    w.acq.update_state()
    assert not w.acq.max_file.isEnabled() and w.cfg["storage"]["max_file_min"] == 5
    box.widget.setChecked(True)
    w.settings.apply()
    assert w.acq.max_file.value() == 5 and w.acq.max_file.isEnabled()


def test_auxiliary_recorder_says_who_decides(auxrec):  # noqa: F811
    from pyris.gui import theme
    assert any("main program" in s.text() for s in auxrec.settings.findChildren(theme.Status))
