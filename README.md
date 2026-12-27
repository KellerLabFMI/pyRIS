# Test coverage of pyRIS

**The tests run 94.0 % of the code** (87,473 of 93,018 lines), measured on 2026-12-27 for b93ac8b of `master`, on Windows and Linux together, with simulated devices.

A covered line was run by a test. That does not mean that its result was checked. The drivers of real devices cannot be tested without
the devices. Processes that a test kills cannot write down what they ran.

| Folder | Lines | Covered |
|---|---:|---:|
| drivers | 8,103 | 91.2 % |
| engine | 13,245 | 94.0 % |
| engine/auxrec | 1,957 | 91.9 % |
| engine/behaviour | 3,534 | 93.9 % |
| engine/ephys | 5,446 | 94.4 % |
| engine/events | 435 | 91.2 % |
| engine/fiber | 1,426 | 95.1 % |
| engine/formats | 1,020 | 93.0 % |
| engine/licks | 734 | 94.1 % |
| engine/photometry | 470 | 91.9 % |
| engine/quests | 2,454 | 94.9 % |
| engine/stim | 1,430 | 96.2 % |
| engine/triggers | 1,200 | 95.4 % |
| engine/twophoton | 11,118 | 95.1 % |
| engine/vr | 1,626 | 96.1 % |
| engine/vrcontrol | 951 | 93.7 % |
| gui | 17,960 | 93.0 % |
| gui/auxrec | 1,264 | 97.6 % |
| gui/behaviour | 1,672 | 95.7 % |
| gui/ephys | 3,065 | 96.5 % |
| gui/fiber | 1,681 | 94.1 % |
| gui/photometry | 163 | 95.0 % |
| gui/quests | 2,576 | 97.0 % |
| gui/triggers | 524 | 93.1 % |
| gui/twophoton | 7,053 | 93.6 % |
| gui/vr | 923 | 94.4 % |
| gui/vrcontrol | 574 | 96.1 % |
| pyris | 414 | 90.5 % |

## Files with most lines that no test runs

| File | Lines not run | Covered |
|---|---:|---:|
| gui/optics_tab.py | 127 | 80.3 % |
| engine/twophoton/engine.py | 126 | 91.2 % |
| engine/engine.py | 112 | 93.0 % |
| gui/profile_dialog.py | 110 | 80.0 % |
| engine/ephys/engine.py | 102 | 91.6 % |
| gui/opto_tab.py | 95 | 80.4 % |
| engine/auxrec/engine.py | 93 | 85.5 % |
| engine/behaviour/engine.py | 87 | 90.6 % |
| gui/base_window.py | 86 | 86.6 % |
| engine/ephys/core.py | 84 | 93.6 % |
| drivers/behaviour_camera/imaqdx.py | 75 | 38.0 % |
| gui/main_window.py | 71 | 93.8 % |
| engine/compression.py | 63 | 68.1 % |
| gui/units_window.py | 62 | 89.5 % |
| gui/playback_page.py | 59 | 95.9 % |
| gui/twophoton/stack_window.py | 59 | 95.0 % |
| engine/playback.py | 57 | 93.8 % |
| drivers/oni.py | 55 | 33.7 % |
| gui/lightpath.py | 52 | 88.9 % |
| gui/devices_page.py | 50 | 83.2 % |

## Night by night

| Date | Commit | Covered | Tests |
|---|---|---:|---|
| 2026-12-27 | b93ac8b | 94.0 % | passed |
| 2026-12-27 | 1e1c913 | 94.0 % | passed |

Written by `tools/coverage_note.py`. All values: [history.csv](history.csv).
