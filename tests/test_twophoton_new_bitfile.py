"""tools/new_bitfile.py: a bitfile that fits is entered, any other changes nothing. The bitfiles are made here, with only what the tool reads."""

import importlib.util

import pytest
import yaml

from pyris import rigs
from pyris.engine.config import REPO_ROOT, load_config, shipped

V0, NEW = "B4053CBF3C262378FE342115DDA7761C", "0123456789ABCDEF0123456789ABCDEF"
REGISTERS = [("samps-per-pix", "I16", "false"), ("StartupDelay", "I32", "false"), ("cnt", "I16", "true")]


def bitfile(path, signature, registers=REGISTERS, card="PXIe-7975R", number="I32"):
    rows = "".join(f"<Register><Name>{n}</Name><Datatype><{t}/></Datatype><Indicator>{i}</Indicator><Internal>false</Internal></Register>"
                   for n, t, i in registers)
    path.write_text(f"""<Bitfile><SignatureRegister>{signature}</SignatureRegister><VI><RegisterList>{rows}
<Register><Name>cos coeff</Name><Datatype><Array><Size>32</Size><Type><I16/></Type></Array></Datatype><Indicator>false</Indicator></Register>
</RegisterList></VI><Project><TargetClass>{card}</TargetClass><DmaChannelAllocationList><Channel name="FIFO 5772">
<DataType><SubType>{number}</SubType></DataType><Direction>TargetToHost</Direction><Number>0</Number><NumberOfElements>16383</NumberOfElements>
</Channel></DmaChannelAllocationList></Project></Bitfile>""", encoding="utf-8")
    return path


@pytest.fixture
def setup(tmp_path):
    spec = importlib.util.spec_from_file_location("new_bitfile", REPO_ROOT / "tools" / "new_bitfile.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    device = (REPO_ROOT / "devices" / "ni5772-7975r-phase.yaml").read_text(encoding="utf-8")
    (tmp_path / "ni5772-7975r-phase.yaml").write_text(tool.replace_line(device, "signature", '""'), encoding="utf-8")
    present, new = tmp_path / "bitfile-v0" / "rig.yaml", tmp_path / "bitfile-new" / "rig.yaml"
    present.parent.mkdir()
    text = shipped(rigs.RIG_FOLDER / "rig4-2p" / "no-stage.yaml").read_text(encoding="utf-8")
    present.write_text(tool.replace_line(text, "bitfile", str(bitfile(tmp_path / "v0.lvbitx", V0))), encoding="utf-8")

    def run(path):
        return tool.main([str(path), str(present), str(new), "--devices", str(tmp_path)])
    return run, tmp_path / "ni5772-7975r-phase.yaml", present, new


def test_a_file_that_fits_is_entered(setup, tmp_path):
    run, device, present, new = setup
    file = bitfile(tmp_path / "new.lvbitx", NEW, [*REGISTERS, ("coefficient", "U8", "true")])
    assert run(file) == 0
    with_note = device.read_text(encoding="utf-8").replace(NEW + '"', NEW + '"  # note')
    device.write_text(with_note, encoding="utf-8")
    assert run(file) == 0 and device.read_text(encoding="utf-8") == with_note  # a second time changes nothing
    assert yaml.safe_load(device.read_text(encoding="utf-8"))["settings"]["digitizer"]["signature"] == NEW
    a, b = load_config(present), load_config(new)
    assert b["digitizer"].pop("bitfile") == str(file) and b["hardware"].pop("digitizer") == "ni5772-7975r-phase"
    del a["digitizer"]["bitfile"], a["hardware"]["digitizer"]
    for cfg in (a, b):  # these name the folder
        del cfg["_path"], cfg["optics_file"]
    assert a == b
    with pytest.raises(SystemExit, match="another bitfile"):
        run(bitfile(tmp_path / "newer.lvbitx", NEW[::-1]))


@pytest.mark.parametrize("change, words", [
    ({"registers": REGISTERS[1:]}, "samps-per-pix"), ({"registers": [("samps-per-pix", "I32", "false"), *REGISTERS[1:]]}, "samps-per-pix"),
    ({"registers": [*REGISTERS, ("gate", "I16", "false")]}, "gate"), ({"card": "PXIe-7965R"}, "7965R"), ({"number": "I16"}, "FIFO 5772"),
    ({"signature": V0}, "present bitfile")])
def test_another_file_changes_nothing(setup, tmp_path, change, words):
    run, device, _, new = setup
    before = device.read_text(encoding="utf-8")
    with pytest.raises(SystemExit, match=words):
        run(bitfile(tmp_path / "new.lvbitx", **{"signature": NEW, **change}))
    assert device.read_text(encoding="utf-8") == before and not new.exists()


def test_both_devices_differ_only_in_the_signature():
    def values(name):
        return yaml.safe_load((REPO_ROOT / "devices" / f"{name}.yaml").read_text(encoding="utf-8"))["settings"]["digitizer"]
    old, new = values("ni5772-7975r"), values("ni5772-7975r-phase")
    assert old.pop("signature") == V0 and len(new.pop("signature")) == 32 and old == new
