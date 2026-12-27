"""The kinds of checksum, and who chooses them (engine/checksums.py)."""

import hashlib

import pytest

from pyris.engine import checksums, users


def test_the_kinds_are_what_they_are_called(tmp_path):
    data = bytes(range(256)) * 1000
    (tmp_path / "a").write_bytes(data)
    assert checksums.of(tmp_path / "a", "sha256") == hashlib.sha256(data).hexdigest()
    assert checksums.of(tmp_path / "a", "blake2b") == hashlib.blake2b(data, digest_size=20).hexdigest()
    (tmp_path / "abc").write_bytes(b"")  # the value of the authors for no data
    assert checksums.of(tmp_path / "abc") == "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262"


def test_a_note_says_its_kind():
    assert checksums.told({"name": "a", "sha256": "12"}) == {"sha256": "12"}
    assert checksums.told({"blake2b": "34"}) == {"blake2b": "34"}  # from before
    assert checksums.told({"name": "a", "error": "gone"}) == {}


def test_both_at_once(tmp_path):
    (tmp_path / "a").write_bytes(b"abc" * 1000)
    assert checksums.kinds_of("both") == ("blake3", "sha256") and checksums.kinds_of("sha256") == ("sha256",) and checksums.kinds_of(None) == ("blake3",)
    assert checksums.all_of(tmp_path / "a", checksums.BOTH) == {kind: checksums.of(tmp_path / "a", kind) for kind in checksums.BOTH}


def test_the_user_chooses_for_all_setups(tmp_path):
    cfg = {"_path": str(tmp_path / "rig.yaml")}
    root = users.folder(cfg["_path"])
    assert checksums.chosen(cfg) == "blake3"  # nobody is chosen
    users.save("Anna", "chalk", root)
    cfg["_profile"] = "Anna/opto"
    assert checksums.chosen(cfg) == "blake3"
    users.save("Anna", None, root, "sha256")
    assert checksums.chosen(cfg) == "sha256" and users.theme("Anna", root) == "chalk"
    users.save("Anna", "carbon", root)
    assert checksums.chosen(cfg) == "sha256" and users.theme("Anna", root) == "carbon"
    users.save("Anna", None, root, "blake2b")  # a kind that cannot be chosen
    assert checksums.chosen(cfg) == "blake3"


@pytest.mark.parametrize("kind", list(checksums.CHOICES))
def test_a_new_user_is_asked(tmp_path, monkeypatch, kind):
    import pyqtgraph as pg

    from pyris.gui import profile_dialog as pd
    pg.mkQApp()
    path = tmp_path / "rig.yaml"

    def answer(new):
        assert new.sums["blake3"].isChecked() and new.choices[new.theme].isChecked()  # two choices, each with one answer
        new.edit.setText("Anna")
        new.sums[kind].setChecked(True)
        assert new.choices[new.theme].isChecked()
        return pd.QtWidgets.QDialog.DialogCode.Accepted
    monkeypatch.setattr(pd.NewUser, "exec", answer)
    d = pd.NewUser(None, path, preview=False)
    assert d.ask() == "Anna" and users.checksum("Anna", users.folder(path)) == kind
    d.deleteLater()
