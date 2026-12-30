"""Data types for NWB files that the standard does not have: ndx-pyris.extensions.yaml says what they are, with the description of every field.

pynwb writes this definition into each file that uses one of them (/specifications/ndx-pyris), so that a file can be read and understood without pyRIS. Once a
file with a type is out, that type may only get more fields that need not be there; anything else needs a new version in ndx-pyris.namespace.yaml.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

NAME = "ndx-pyris"


@lru_cache(1)
def types():
    """The classes, by name: types()["PhotonArrivals"]."""
    from pynwb import get_class, load_namespaces
    load_namespaces(str(Path(__file__).with_name(f"{NAME}.namespace.yaml")))
    return {name: get_class(name, NAME) for name in ("PhotonArrivals", "LifetimeDecays", "ScalpElectricalSeries")}
