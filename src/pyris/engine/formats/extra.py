"""The packages that read the files of some other programs. They come with the extra other-file-formats, and are loaded when the first such file is opened."""

from importlib import import_module

from .. import added

EXTRA = "In the folder of pyRIS: uv sync --extra other-file-formats (with the other extras of the setup)."


def library(name: str):
    """ValueError with what to do if the package is not there."""
    try:
        return import_module(name)
    except ImportError as error:
        raise ValueError(f"The package for this file is not installed ({error}). {added.how(name, EXTRA)}") from None
