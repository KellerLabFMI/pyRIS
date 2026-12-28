# Test coverage of pyRIS

**The tests run 93.3 % of the code** (120,820 of 129,446 lines), measured on 2026-12-28 for 6210bfd of `master`, on Windows and Linux together, with simulated devices.

A covered line was run by a test. That does not mean that its result was checked. The drivers of real devices cannot be tested without
the devices. Processes that a test kills cannot write down what they ran.

| Folder | Lines | Covered |
|---|---:|---:|
| drivers | 18,648 | 91.7 % |
| engine | 18,545 | 94.0 % |
| engine/auxrec | 3,227 | 92.0 % |
| engine/behaviour | 3,924 | 94.2 % |
| engine/confocal | 388 | 89.9 % |
| engine/ephys | 5,983 | 94.7 % |
| engine/events | 436 | 91.2 % |
| engine/fiber | 1,447 | 95.0 % |
| engine/formats | 2,226 | 94.2 % |
| engine/human | 1,432 | 71.1 % |
| engine/licks | 956 | 94.2 % |
| engine/miniscope | 496 | 97.1 % |
| engine/nwbtypes | 232 | 97.4 % |
| engine/person | 1,315 | 84.1 % |
| engine/photometry | 504 | 92.4 % |
| engine/quests | 2,451 | 94.8 % |
| engine/stim | 1,438 | 96.2 % |
| engine/triggers | 1,433 | 92.1 % |
| engine/twophoton | 15,618 | 94.9 % |
| engine/vr | 1,637 | 96.1 % |
| engine/vrcontrol | 959 | 93.8 % |
| gui | 20,824 | 93.2 % |
| gui/auxrec | 1,361 | 97.7 % |
| gui/behaviour | 1,725 | 95.9 % |
| gui/ephys | 4,032 | 94.7 % |
| gui/fiber | 1,696 | 94.1 % |
| gui/human | 1,627 | 82.4 % |
| gui/miniscope | 266 | 91.3 % |
| gui/photometry | 167 | 95.8 % |
| gui/quests | 2,581 | 97.0 % |
| gui/triggers | 528 | 93.1 % |
| gui/twophoton | 9,405 | 93.5 % |
| gui/vr | 926 | 94.4 % |
| gui/vrcontrol | 588 | 96.2 % |
| pyris | 425 | 90.3 % |

## Files with most lines that no test runs

| File | Lines not run | Covered |
|---|---:|---:|
| gui/human/brain_window.py | 163 | 78.5 % |
| engine/twophoton/engine.py | 147 | 91.6 % |
| gui/optics_tab.py | 127 | 80.6 % |
| engine/engine.py | 114 | 93.6 % |
| engine/human/eeg.py | 113 | 68.0 % |
| gui/profile_dialog.py | 112 | 80.5 % |
| engine/ephys/engine.py | 108 | 91.6 % |
| engine/behaviour/engine.py | 89 | 91.1 % |
| engine/ephys/core.py | 88 | 93.6 % |
| gui/base_window.py | 88 | 86.9 % |
| engine/human/template.py | 86 | 25.2 % |
| gui/opto_tab.py | 85 | 83.1 % |
| engine/human/sources.py | 83 | 21.6 % |
| gui/main_window.py | 79 | 93.4 % |
| drivers/behaviour_camera/imaqdx.py | 75 | 38.0 % |
| engine/human/pose.py | 75 | 70.5 % |
| engine/person/show.py | 72 | 75.0 % |
| engine/auxrec/engine.py | 68 | 89.8 % |
| gui/playback_page.py | 68 | 95.8 % |
| drivers/oni.py | 65 | 48.0 % |

## Night by night

| Date | Commit | Covered | Tests |
|---|---|---:|---|
| 2026-12-28 | 6210bfd | 93.3 % | passed |
| 2026-12-28 | 9c4e1a7 | 93.2 % | failed |
| 2026-12-27 | b93ac8b | 94.0 % | passed |
| 2026-12-27 | 1e1c913 | 94.0 % | passed |

Written by `tools/coverage_note.py`. All values: [history.csv](history.csv).
