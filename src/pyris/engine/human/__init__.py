"""Recordings of people for the data viewer: fMRI, EEG, and body parts in videos, lined up with each other. No Qt, read only.

  eeg.py        an EEG file, its markers and electrodes, and what is done with it: artefacts, spectrum, bands
  fmri.py       volumes of the scanner: drift, smoothing, the map of what follows a task or a signal
  movement.py   how the head has moved in the scanner
  pose.py       results of DeepLabCut with their video, and the ready-made network for people
  together.py   which files belong to a recording, how each is lined up, and what is shown of it
  surface.py    a solid brain, drawn without a graphics card
  template.py   the template head (fsaverage)
  sources.py    where in the brain the EEG comes from (MNE-Python)

The packages come with the extra human-fmri-eeg. They are loaded when the first such file is opened.
"""

from importlib import import_module

EXTRA = "In the folder of pyRIS: uv sync --extra human-fmri-eeg (with the other extras of the setup)"


def library(name: str):
    """ValueError with what to do if the package is not there."""
    try:
        return import_module(name)
    except ImportError as error:
        raise ValueError(f"The package for this file is not installed ({error}). {EXTRA}.") from None
