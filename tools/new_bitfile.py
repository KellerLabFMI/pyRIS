r"""Take a newly compiled bitfile of the NI 5772 into use, beside the present one.

    uv run --extra digitizer-ni-flexrio python tools/new_bitfile.py "C:\path\to\new.lvbitx" bitfile-v0\rig.yaml bitfile-new\rig.yaml

The first settings file is the one that works with the present bitfile. The new file has to be for the same card and to have the same registers and
the same FIFO as the present one, otherwise nothing is changed. Then its signature goes into the device file (devices/ni5772-7975r-phase.yaml),
if it is not there yet, and the second settings file is written: like the first, but with the new bitfile. The card is not touched.

That registers and FIFO are the same does not say that the program computes the right thing: only frames from the card show that.
"""

import argparse
import re
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from pyris import drivers
from pyris.engine.config import REPO_ROOT, load_config


def contents(path: Path) -> dict:
    """What a program on the PC sees of a bitfile."""
    root = ElementTree.parse(path).getroot()

    def kind(value):  # Boolean, I16, Array of 32 I16
        if value.tag != "Array":
            return value.tag
        return f"Array of {value.findtext('Size')} {', '.join(e.tag for e in value.find('Type'))}"
    controls, indicators = {}, {}
    for r in root.find("VI/RegisterList"):
        if r.findtext("Internal") != "true":
            (indicators if r.findtext("Indicator") == "true" else controls)[r.findtext("Name")] = kind(r.find("Datatype")[0])
    fifos = {c.get("name"): " ".join(c.findtext(k) for k in ("Direction", "DataType/SubType", "Number", "NumberOfElements"))
             for c in root.iter("Channel")}
    return {"signature": root.findtext("SignatureRegister").upper(), "card": root.findtext("Project/TargetClass"),
            "controls": controls, "indicators": indicators, "fifos": fifos}


def differences(old: dict, new: dict) -> list[str]:
    out = [] if old["card"] == new["card"] else [f"it is for a {new['card']}, not for a {old['card']}"]
    for group in ("controls", "indicators", "fifos"):
        for name in sorted(old[group].keys() | new[group].keys()):
            a, b = old[group].get(name), new[group].get(name)
            if a != b and not (a is None and group == "indicators"):  # a value more to look at changes nothing
                out.append(f"{group[:-1]} {name!r}: {b or 'missing'}, in the present one {a or 'missing'}")
    return out


def replace_line(text: str, key: str, value: str) -> str:
    text, n = re.subn(rf"(?m)^(\s+{key}: )\S.*$", lambda m: m[1] + value, text)
    if n != 1:
        raise SystemExit(f"Nothing was changed: {key} was found {n} times instead of once.")
    return text


def main(args=None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("bitfile", type=Path)
    a.add_argument("present", type=Path, help="settings file with the present bitfile")
    a.add_argument("new", type=Path, help="settings file to write, in a folder of its own")
    a.add_argument("--device", default="ni5772-7975r-phase", help="file in devices/ with the values that belong to the new bitfile")
    a.add_argument("--devices", type=Path, default=REPO_ROOT / "devices", help=argparse.SUPPRESS)
    a = a.parse_args(args)
    for file in (a.bitfile, a.present):
        if not file.exists():
            raise SystemExit(f"There is no {file}.")
    cfg = load_config(a.present)
    drivers.apply(cfg, cfg["hardware"]["digitizer"])
    if not cfg["digitizer"]["bitfile"]:
        raise SystemExit(f"Nothing was changed: enter the path of the present bitfile in {a.present} (digitizer.bitfile).")
    old, new = contents(Path(cfg["digitizer"]["bitfile"])), contents(a.bitfile)
    if old["signature"] != cfg["digitizer"]["signature"]:
        raise SystemExit(f"Nothing was changed: {cfg['digitizer']['bitfile']} is not the bitfile that {a.present} is meant for.")
    if new["signature"] == old["signature"]:
        raise SystemExit("Nothing was changed: this is the present bitfile, not a new one.")
    wrong = differences(old, new)
    if wrong:
        raise SystemExit("Nothing was changed: the new bitfile does not fit.\n  " + "\n  ".join(wrong))
    device = a.devices / f"{a.device}.yaml"
    text = device.read_text(encoding="utf-8")
    known = re.search(r'(?m)^\s+signature: "(\w*)"', text)
    if known and known[1] not in ("", new["signature"]):
        raise SystemExit(f"Nothing was changed: {device.name} belongs to another bitfile, with the signature {known[1]}.")
    settings = replace_line(a.present.read_text(encoding="utf-8"), "bitfile", str(a.bitfile.resolve()))
    settings = replace_line(settings, "digitizer", a.device)
    if a.new.exists() and a.new.read_text(encoding="utf-8") != settings:
        raise SystemExit(f"Nothing was changed: {a.new} exists already and is different.")
    if not known or not known[1]:  # else git would see a change
        device.write_text(replace_line(text, "signature", f'"{new["signature"]}"'), encoding="utf-8")
    a.new.parent.mkdir(parents=True, exist_ok=True)
    a.new.write_text(settings, encoding="utf-8")
    print(f"The new bitfile fits: {new['card']}, {len(new['controls'])} controls, {len(new['fifos'])} FIFO, all as in the present one.")
    more = sorted(new["indicators"].keys() - old["indicators"].keys())
    if more:
        print("It has more indicators: " + ", ".join(more))
    print(f"Signature {new['signature']}. Written: {a.new}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
