# pyRIS

The rules of this project are in `CLAUDE.md`; design and decisions are in `docs/specification.md`.

This GUI follows the Keller lab GUI guidelines v2.0.0 (https://github.com/KellerLabFMI/i-gui-guidelines).

The folder `labstyle/` is an unchanged copy from the guidelines repo (KellerLabFMI/lab-standards, commit 6a6287b).
The GUI uses PySide6, never PyQt6; do not mix the two. Never edit `labstyle/` here. GUI code in `src/pyris/gui/` contains no colour codes, font names or `setStyleSheet` calls.
Exception: a user can choose a theme (`src/pyris/gui/themes.yaml`), which gives other values to the colour roles of `labstyle/`. Colour codes stand only there.
