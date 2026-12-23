import pytest


@pytest.fixture(autouse=True)
def private_settings(tmp_path_factory, monkeypatch):
    """No test reads the lab's own pyRIS-config, which may be beside this folder. Returns the folder used instead."""
    folder = tmp_path_factory.mktemp("pyRIS-config")
    monkeypatch.setenv("PYRIS_CONFIG", str(folder))
    return folder
