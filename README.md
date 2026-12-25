# Speed of pyRIS, merge by merge

How much more time or memory each version of `master` needs than a fixed older version, measured in the same run on the same
computer of GitHub, with simulated devices. A minus is less. Bold: more by over a quarter. A few percent up or down are noise,
for Playback more. The newest merge is at the top.

Written by `tools/speed_note.py` after each merge. All values, also against the version just before: [history.csv](history.csv). Times
of different merges cannot be compared, because each was measured on another computer.

| Merged | Pull request | Fixed version | open rig1-wf-2c | live images rig1-wf-2c | memory rig1-wf-2c | open rig2-2p | live images rig2-2p | memory rig2-2p | start to logo | start to choice of user | start to window | open rig1-wf-1c-4x | open behaviour-camera | live images behaviour-camera | points of an image behaviour-camera | memory behaviour-camera | Find reference, one image | write 100 frames .wid | write 200 frames .bin | Playback, 20 frames | Playback, trace of a ROI |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-25 | #279 | e7ebe2e | +12 % | +2 % | +10 % | +2 % | +3 % | -8 % | -42 % | -14 % | -7 % | +11 % | – | – | – | – | +0 % | +2 % | +1 % | +4 % | +7 % |
| 2026-12-25 | #270 | e7ebe2e | +9 % | +2 % | +10 % | +2 % | +2 % | -8 % | -43 % | -13 % | -6 % | +9 % | – | – | – | – | +1 % | +0 % | -1 % | -1 % | +10 % |
| 2026-12-25 | #262 | e7ebe2e | +10 % | +4 % | +10 % | +5 % | +7 % | -8 % | -42 % | -12 % | -6 % | +10 % | – | – | – | – | +1 % | +0 % | +3 % | +6 % | -0 % |
| 2026-12-25 | #266 | e7ebe2e | +9 % | +6 % | +10 % | +3 % | +6 % | -9 % | -43 % | -11 % | -5 % | +7 % | – | – | – | – | -1 % | +1 % | -0 % | -2 % | -0 % |
| 2026-12-25 | #264 | e7ebe2e | +8 % | +3 % | +10 % | +0 % | +3 % | -9 % | -44 % | -15 % | -8 % | +9 % | – | – | – | – | -0 % | +2 % | -1 % | -9 % | +15 % |
| 2026-12-25 | #255 | e7ebe2e | +10 % | +2 % | +10 % | +1 % | +5 % | -9 % | -42 % | -14 % | -7 % | +10 % | – | – | – | – | +3 % | -2 % | +5 % | +4 % | +20 % |
| 2026-12-25 | #122 | e7ebe2e | +21 % | +2 % | +12 % | +8 % | +5 % | -3 % | -44 % | -16 % | -2 % | **+28 %** | – | – | – | – | +0 % | +0 % | -1 % | -5 % | +6 % |
| 2026-12-25 | #230 | e7ebe2e | +20 % | +4 % | +12 % | +9 % | +1 % | -3 % | -43 % | -14 % | -2 % | **+27 %** | – | – | – | – | -0 % | -3 % | +1 % | -2 % | -2 % |
| 2026-12-25 | #249 | e7ebe2e | +18 % | +2 % | +13 % | +10 % | +4 % | -3 % | -43 % | -9 % | -3 % | +25 % | – | – | – | – | -1 % | -0 % | +2 % | +9 % | -2 % |
| 2026-12-24 | #223 | e7ebe2e | +21 % | +4 % | +13 % | +8 % | +5 % | -3 % | -44 % | -14 % | -3 % | **+26 %** | – | – | – | – | +1 % | -0 % | +2 % | +10 % | +1 % |
| 2026-12-24 | #190 | e7ebe2e | +3 % | -6 % | +2 % | +9 % | +1 % | +2 % | -41 % | -10 % | -6 % | +13 % | – | – | – | – | +1 % | +6 % | -0 % | -8 % | -2 % |
| 2026-12-24 | #194 | e7ebe2e | +9 % | -0 % | +2 % | +9 % | +6 % | +1 % | -43 % | -12 % | -3 % | +7 % | – | – | – | – | +1 % | -3 % | -4 % | -6 % | +0 % |
| 2026-12-24 | #177 | e7ebe2e | +12 % | +1 % | +2 % | +19 % | +1 % | +1 % | – | – | – | -2 % | – | – | – | – | -2 % | -6 % | +10 % | +19 % | +4 % |
| 2026-12-24 | #180 | e7ebe2e | +4 % | +3 % | +2 % | +2 % | -0 % | +1 % | – | – | – | +4 % | – | – | – | – | -1 % | -1 % | -1 % | +8 % | -0 % |
| 2026-12-24 | #156 | e7ebe2e | +1 % | -1 % | +2 % | +2 % | +0 % | +1 % | – | – | – | +2 % | – | – | – | – | -1 % | +1 % | +1 % | -4 % | +20 % |
| 2026-12-24 | #150 | e7ebe2e | +1 % | -1 % | +1 % | +1 % | -2 % | +1 % | – | – | – | +0 % | – | – | – | – | -1 % | +2 % | -1 % | +2 % | +1 % |
| 2026-12-24 | #117 | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – |
| 2026-12-24 | #129 | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – |
| 2026-12-24 | #112 | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – | – |
| 2026-12-24 | #106 | e7ebe2e | +3 % | +1 % | +1 % | +0 % | -1 % | +1 % | – | – | – | +2 % | – | – | – | – | +1 % | +1 % | +2 % | -1 % | +0 % |
