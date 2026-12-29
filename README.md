# Test coverage of pyRIS

**The tests run 93.7 % of the code** (134,445 of 143,352 lines), measured on 2026-12-29 for the merged version 1e50c0d, on Windows and Linux together, with simulated devices.

A covered line was run by a test. That does not mean that its result was checked. The drivers of real devices cannot be tested without
the devices. Processes that a test kills cannot write down what they ran.

| Folder | Lines | Covered |
|---|---:|---:|
| drivers | 19,001 | 91.8 % |
| engine | 22,053 | 93.9 % |
| engine/auxrec | 3,294 | 92.1 % |
| engine/behaviour | 3,920 | 94.2 % |
| engine/confocal | 427 | 90.6 % |
| engine/ephys | 5,968 | 94.7 % |
| engine/events | 439 | 91.3 % |
| engine/fiber | 1,447 | 95.2 % |
| engine/formats | 4,103 | 90.9 % |
| engine/human | 1,469 | 98.5 % |
| engine/licks | 959 | 94.2 % |
| engine/miniscope | 461 | 97.3 % |
| engine/nwbtypes | 232 | 97.4 % |
| engine/person | 1,265 | 96.0 % |
| engine/photometry | 506 | 92.4 % |
| engine/quests | 4,844 | 93.0 % |
| engine/stim | 1,443 | 96.2 % |
| engine/triggers | 1,440 | 92.0 % |
| engine/twophoton | 16,817 | 95.1 % |
| engine/vr | 1,657 | 96.1 % |
| engine/vrcontrol | 968 | 93.9 % |
| gui | 23,520 | 93.1 % |
| gui/auxrec | 1,303 | 97.9 % |
| gui/behaviour | 1,664 | 96.5 % |
| gui/ephys | 3,993 | 95.2 % |
| gui/fiber | 1,702 | 94.1 % |
| gui/human | 1,646 | 97.6 % |
| gui/miniscope | 209 | 92.8 % |
| gui/photometry | 167 | 95.8 % |
| gui/quests | 4,238 | 94.2 % |
| gui/triggers | 530 | 93.2 % |
| gui/twophoton | 9,670 | 93.6 % |
| gui/vr | 899 | 94.3 % |
| gui/vrcontrol | 557 | 96.0 % |
| pyris | 541 | 86.3 % |

## Files with most lines that no test runs

| File | Lines not run | Covered |
|---|---:|---:|
| engine/twophoton/engine.py | 141 | 92.3 % |
| gui/optics_tab.py | 122 | 81.5 % |
| gui/profile_dialog.py | 121 | 82.5 % |
| engine/engine.py | 114 | 93.6 % |
| engine/ephys/engine.py | 106 | 91.8 % |
| gui/base_window.py | 95 | 87.6 % |
| gui/quests/template_maker.py | 89 | 88.1 % |
| engine/behaviour/engine.py | 88 | 91.3 % |
| engine/ephys/core.py | 88 | 93.4 % |
| gui/opto_tab.py | 80 | 84.1 % |
| gui/playback_page.py | 80 | 95.7 % |
| gui/main_window.py | 79 | 93.4 % |
| drivers/behaviour_camera/imaqdx.py | 75 | 38.0 % |
| engine/quests/own_making.py | 70 | 76.4 % |
| engine/auxrec/engine.py | 66 | 90.2 % |
| drivers/oni.py | 65 | 48.0 % |
| engine/results.py | 65 | 85.3 % |
| engine/triggers/script.py | 65 | 73.2 % |
| drivers/slm/monitor.py | 63 | 53.6 % |
| engine/playback.py | 62 | 94.5 % |

## Night by night

| Date | Commit | Covered | Tests |
|---|---|---:|---|
| 2026-12-29 | 1e50c0d | 93.7 % | passed |
| 2026-12-28 | 6210bfd | 93.3 % | passed |
| 2026-12-28 | 9c4e1a7 | 93.2 % | failed |
| 2026-12-27 | b93ac8b | 94.0 % | passed |
| 2026-12-27 | 1e1c913 | 94.0 % | passed |

Written by `tools/coverage_note.py`. All values: [history.csv](history.csv).
