# Test coverage of pyRIS

**The tests run 94.0 % of the code** (85,576 of 91,008 lines), measured on 2026-12-27 for 1e1c913 of `master`, on Windows and Linux together, with simulated devices.

A covered line was run by a test. That does not mean that its result was checked. The drivers of real devices cannot be tested without
the devices. Processes that a test kills cannot write down what they ran.

| Folder | Lines | Covered |
|---|---:|---:|
| drivers | 7,011 | 91.0 % |
| engine | 13,196 | 94.0 % |
| engine/auxrec | 1,835 | 91.8 % |
| engine/behaviour | 3,106 | 94.1 % |
| engine/ephys | 5,446 | 94.4 % |
| engine/events | 435 | 91.2 % |
| engine/fiber | 1,426 | 95.1 % |
| engine/formats | 1,020 | 93.0 % |
| engine/licks | 734 | 94.2 % |
| engine/photometry | 470 | 91.9 % |
| engine/quests | 2,454 | 95.1 % |
| engine/stim | 1,430 | 96.2 % |
| engine/triggers | 1,200 | 95.4 % |
| engine/twophoton | 11,068 | 95.1 % |
| engine/vr | 1,626 | 96.1 % |
| engine/vrcontrol | 951 | 93.7 % |
| gui | 17,889 | 93.0 % |
| gui/auxrec | 1,262 | 97.6 % |
| gui/behaviour | 1,483 | 95.6 % |
| gui/ephys | 3,065 | 96.6 % |
| gui/fiber | 1,681 | 94.1 % |
| gui/photometry | 163 | 95.0 % |
| gui/quests | 2,573 | 96.9 % |
| gui/triggers | 524 | 93.1 % |
| gui/twophoton | 7,048 | 93.6 % |
| gui/vr | 923 | 94.4 % |
| gui/vrcontrol | 575 | 95.6 % |
| pyris | 414 | 90.5 % |

## Files with most lines that no test runs

| File | Lines not run | Covered |
|---|---:|---:|
| engine/twophoton/engine.py | 129 | 90.9 % |
| gui/optics_tab.py | 127 | 80.3 % |
| engine/engine.py | 112 | 93.0 % |
| gui/profile_dialog.py | 110 | 80.0 % |
| engine/ephys/engine.py | 103 | 91.5 % |
| gui/opto_tab.py | 95 | 80.4 % |
| engine/auxrec/engine.py | 87 | 86.0 % |
| gui/base_window.py | 86 | 86.5 % |
| engine/ephys/core.py | 84 | 93.6 % |
| drivers/behaviour_camera/imaqdx.py | 75 | 38.0 % |
| gui/main_window.py | 71 | 93.8 % |
| engine/behaviour/engine.py | 69 | 91.6 % |
| engine/compression.py | 63 | 68.1 % |
| gui/units_window.py | 62 | 89.4 % |
| gui/playback_page.py | 60 | 95.8 % |
| gui/twophoton/stack_window.py | 60 | 94.9 % |
| engine/playback.py | 57 | 93.8 % |
| drivers/oni.py | 55 | 33.7 % |
| gui/lightpath.py | 52 | 88.9 % |
| gui/devices_page.py | 49 | 83.4 % |

## Night by night

| Date | Commit | Covered | Tests |
|---|---|---:|---|
| 2026-12-27 | 1e1c913 | 94.0 % | passed |

Written by `tools/coverage_note.py`. All values: [history.csv](history.csv).
