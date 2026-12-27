"""The behaviour cameras that belong to a setup: rigs/<setup>-aux/behaviour."""

import pytest

from pyris import rigs
from pyris.engine import config, streams
from pyris.engine.config import load_config

SETUPS = {"rig1-wf-2c": "rig1-wf-2c-aux", "rig2-wf-1c": "rig2-wf-1c-aux"}


@pytest.mark.parametrize("main, aux", SETUPS.items())
def test_the_page_opens_on_the_auxiliary_computer_only(main, aux):
    known = rigs.rigs()
    camera = known[f"{aux} behaviour"]
    assert camera.is_part and camera.setup == aux and not camera.ready and "behaviour" not in known[aux].units
    for name in (main, aux):
        assert streams.places(load_config(known[name].path), "behaviour") == {f"{aux} behaviour": "aux"}
    assert not streams.lock_reasons({**load_config(known[aux].path), "_simulate": True}, "aux")["Behaviour"]
    assert streams.lock_reasons({**load_config(known[main].path), "_simulate": True}, "imaging")["Behaviour"]


@pytest.mark.parametrize("place, text", [("{aux}", "parts: {{behaviour: {{camera: {{name: of {aux}}}}}}}\n"), ("{aux}/behaviour", "camera: {{name: of {aux}}}\n")])
def test_each_camera_has_its_name_from_the_private_file_of_its_computer_or_its_own(tmp_path, monkeypatch, place, text):
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path))
    for aux in SETUPS.values():
        file = config.private_file(rigs.RIG_FOLDER / place.format(aux=aux) / "rig.yaml")
        assert file == tmp_path / "pyris" / "rigs" / place.format(aux=aux) / "rig.yaml"
        file.parent.mkdir(parents=True)
        file.write_text(text.format(aux=aux), encoding="utf-8")
    for aux in SETUPS.values():
        cfg = load_config(rigs.RIG_FOLDER / aux / "behaviour" / "rig.yaml")
        assert cfg["camera"]["name"] == f"of {aux}" and cfg["trigger"]["line"] == "" and cfg["rig"]["engine"] == "behaviour"


def test_a_camera_in_the_folder_of_a_setup_is_offered_only_there():
    known = rigs.rigs()

    def offered(name, **more):
        return list(streams.offered("behaviour", {**load_config(known[name].path), **more}))
    assert offered("rig4-2p") == ["behaviour-camera"]
    assert offered("rig1-wf-2c") == ["rig1-wf-2c-aux"]
    assert set(offered("rig1-wf-2c", behaviour={"rig1-wf-2c-aux": None})) == {"rig1-wf-2c-aux", "behaviour-camera"}  # taken out: another can be chosen
    assert set(streams.offered("vr", load_config(known["rig4-2p"].path))) == set(streams.choices("vr"))
