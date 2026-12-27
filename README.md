# Test coverage of pyRIS

**The tests run 92.9 % of the code** (77,765 of 83,698 lines), measured on 2026-12-27 for bac8560 of `master`, on Windows and Linux together, with simulated devices.

**Not all tests passed or finished in this run, so the true value may be higher.**

A covered line was run by a test. That does not mean that its result was checked. The drivers of real devices cannot be tested without
the devices. Processes that a test kills cannot write down what they ran.

| Folder | Lines | Covered |
|---|---:|---:|
| drivers | 6,234 | 87.9 % |
| engine | 12,338 | 92.5 % |
| engine/auxrec | 1,494 | 91.4 % |
| engine/behaviour | 3,057 | 94.0 % |
| engine/ephys | 5,393 | 94.4 % |
| engine/fiber | 1,416 | 91.8 % |
| engine/formats | 1,020 | 93.0 % |
| engine/licks | 731 | 94.2 % |
| engine/photometry | 470 | 91.9 % |
| engine/quests | 2,184 | 94.5 % |
| engine/stim | 1,293 | 96.5 % |
| engine/twophoton | 10,217 | 94.9 % |
| engine/vr | 1,875 | 81.1 % |
| engine/vrcontrol | 950 | 93.7 % |
| gui | 16,979 | 92.8 % |
| gui/auxrec | 1,010 | 97.6 % |
| gui/behaviour | 1,482 | 95.6 % |
| gui/ephys | 3,031 | 96.6 % |
| gui/fiber | 1,679 | 84.5 % |
| gui/photometry | 163 | 95.0 % |
| gui/quests | 2,271 | 96.9 % |
| gui/twophoton | 6,543 | 93.5 % |
| gui/vr | 922 | 94.7 % |
| gui/vrcontrol | 574 | 95.6 % |
| pyris | 372 | 90.3 % |

## Files with most lines that no test runs

| File | Lines not run | Covered |
|---|---:|---:|
| engine/engine.py | 263 | 83.2 % |
| engine/vr/scene.py | 188 | 25.0 % |
| gui/optics_tab.py | 145 | 77.5 % |
| engine/twophoton/engine.py | 131 | 90.4 % |
| gui/profile_dialog.py | 108 | 79.8 % |
| gui/fiber/fibers_panel.py | 105 | 59.4 % |
| engine/ephys/engine.py | 104 | 91.3 % |
| gui/opto_tab.py | 95 | 80.2 % |
| engine/ephys/core.py | 84 | 93.6 % |
| gui/base_window.py | 84 | 86.3 % |
| engine/fiber/engine.py | 83 | 84.5 % |
| engine/auxrec/engine.py | 80 | 85.0 % |
| drivers/behaviour_camera/imaqdx.py | 75 | 38.0 % |
| engine/behaviour/engine.py | 74 | 91.0 % |
| drivers/camera/pco.py | 73 | 51.9 % |
| gui/main_window.py | 73 | 93.5 % |
| drivers/analog_out/ni.py | 68 | 33.3 % |
| gui/units_window.py | 67 | 88.3 % |
| engine/compression.py | 63 | 68.1 % |
| gui/fiber/protocol_page.py | 63 | 79.7 % |

## Night by night

| Date | Commit | Covered | Tests |
|---|---|---:|---|
| 2026-12-27 | bac8560 | 92.9 % | failed |

Written by `tools/coverage_note.py`. All values: [history.csv](history.csv).
