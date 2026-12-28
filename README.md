# Test coverage of pyRIS

**The tests run 93.2 % of the code** (118,037 of 126,591 lines), measured on 2026-12-28 for 9c4e1a7 of `master`, on Windows and Linux together, with simulated devices.

**Not all tests passed or finished in this run, so the true value may be higher.**

A covered line was run by a test. That does not mean that its result was checked. The drivers of real devices cannot be tested without
the devices. Processes that a test kills cannot write down what they ran.

| Folder | Lines | Covered |
|---|---:|---:|
| drivers | 17,958 | 91.4 % |
| engine | 18,106 | 93.9 % |
| engine/auxrec | 2,455 | 91.4 % |
| engine/behaviour | 3,865 | 94.4 % |
| engine/confocal | 388 | 89.9 % |
| engine/ephys | 5,993 | 94.6 % |
| engine/events | 436 | 91.2 % |
| engine/fiber | 1,433 | 95.1 % |
| engine/formats | 2,178 | 94.0 % |
| engine/human | 1,420 | 70.9 % |
| engine/licks | 956 | 94.2 % |
| engine/miniscope | 496 | 97.1 % |
| engine/person | 1,315 | 84.1 % |
| engine/photometry | 470 | 91.9 % |
| engine/quests | 2,451 | 95.0 % |
| engine/stim | 1,438 | 96.2 % |
| engine/triggers | 1,399 | 92.0 % |
| engine/twophoton | 15,245 | 94.8 % |
| engine/vr | 1,630 | 96.1 % |
| engine/vrcontrol | 959 | 93.8 % |
| gui | 20,784 | 93.1 % |
| gui/auxrec | 1,361 | 97.7 % |
| gui/behaviour | 1,725 | 95.9 % |
| gui/ephys | 4,032 | 94.7 % |
| gui/fiber | 1,696 | 94.1 % |
| gui/human | 1,627 | 82.4 % |
| gui/miniscope | 266 | 91.3 % |
| gui/photometry | 167 | 95.2 % |
| gui/quests | 2,581 | 97.0 % |
| gui/triggers | 528 | 93.1 % |
| gui/twophoton | 9,313 | 93.5 % |
| gui/vr | 926 | 94.4 % |
| gui/vrcontrol | 588 | 95.7 % |
| pyris | 406 | 91.1 % |

## Files with most lines that no test runs

| File | Lines not run | Covered |
|---|---:|---:|
| gui/human/brain_window.py | 163 | 78.5 % |
| engine/twophoton/engine.py | 140 | 91.7 % |
| gui/optics_tab.py | 127 | 80.6 % |
| engine/engine.py | 113 | 93.4 % |
| gui/profile_dialog.py | 112 | 80.5 % |
| engine/human/eeg.py | 111 | 67.4 % |
| engine/ephys/engine.py | 108 | 91.5 % |
| engine/auxrec/engine.py | 94 | 86.0 % |
| engine/ephys/core.py | 88 | 93.6 % |
| gui/base_window.py | 88 | 86.9 % |
| engine/human/template.py | 86 | 25.2 % |
| gui/opto_tab.py | 85 | 83.1 % |
| engine/behaviour/engine.py | 84 | 91.3 % |
| engine/human/sources.py | 83 | 21.6 % |
| gui/main_window.py | 79 | 93.4 % |
| engine/human/pose.py | 77 | 69.9 % |
| drivers/behaviour_camera/imaqdx.py | 75 | 38.0 % |
| engine/person/show.py | 72 | 75.0 % |
| gui/playback_page.py | 68 | 95.8 % |
| drivers/oni.py | 65 | 48.0 % |

## Night by night

| Date | Commit | Covered | Tests |
|---|---|---:|---|
| 2026-12-28 | 9c4e1a7 | 93.2 % | failed |
| 2026-12-27 | b93ac8b | 94.0 % | passed |
| 2026-12-27 | 1e1c913 | 94.0 % | passed |

Written by `tools/coverage_note.py`. All values: [history.csv](history.csv).
