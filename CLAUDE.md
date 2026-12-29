# pyRIS

Acquisition software for neural and behaviour recordings, for any lab (repository KellerLabFMI/pyRIS, package `pyris`). It began in the
Keller lab, whose own setups are in `keller-lab-setups/`; see "For our lab or for everybody". The widefield,
the two-photon and the fiber photometry engine work with simulated devices (`keller-lab-setups/rigs/*/TODO.md`).
Design and decisions: `docs/specification.md`. Read the relevant section before changing a module.

## Environment

- uv, Python 3.12 (the `pco` package supports up to 3.12). `uv sync`, `uv run python -m pyris.main` (or `uv run pyris`), `uv run pytest`.
- Rig: `uv sync` with an extra for each device that needs a package (`--extra camera-pco`; the list is in `README.md`). A new one is called `<kind>-<maker or model>`,
  after the folder of its driver, or, for a function, after what it does (`tests/test_extras.py`). Never use the conda `defaults` channel (no license); conda-forge/bioconda only if conda is ever needed.

## Rules

- **Raw data acquisition and control signals come first, always.** Nothing else may hold, slow down or end a recording that runs, or delay a
  trigger, light or stimulus: not the display, checks, analysis, compression, a full or slow file server. What can wait for a disk or a network
  runs in a thread or process of its own, never in the thread that calls `engine.poll()`. If something has to give way, it is never the raw data.
- The GUI follows the Keller lab GUI guidelines (see `AGENTS.md`). The look comes only from `labstyle/`
  (an unchanged copy, never edited here) and the themes for its colour roles in `gui/themes.yaml`; read colours when something is painted,
  never into a constant; no colour codes, fonts or `setStyleSheet` in `src/pyris/gui/`.
  Red means error, data at risk or a destructive action, and the button that stops a stage or a manipulator (`theme.stop_motion_button`),
  nothing else. Go through the guidelines checklist
  before calling GUI work finished.
- Whatever stands for a wavelength (LED, laser, filter, dye) is drawn in the colour of that wavelength: `wavelength_color(nm)` in
  `engine/optics.py`, no second function and no plot colours for it.

- `src/pyris/engine/` has no Qt imports (tested). The GUI only shows engine data and sends commands.
- The board is the only clock. Never time triggers, LEDs or laser pulses with sleeps or Qt timers. Exception: a camera without a trigger input
  starts its frames itself (`board.frames_started_by: camera`); its exposure output starts each LED pattern in the board's hardware.
- Frames go camera → queue → file in the camera process. Only the display may skip frames.
- `.wid` files must stay byte-compatible with the lab format (see `engine/widfile.py`). Never modify raw data.
- Two-photon: a go-to moves fine z only, never coarse z; places are compared in fine + coarse z.
- Laser off and y galvo parked on stop, error and close. The resonant scanner stays on between scans, so that the animal does not hear them start;
  it goes off on close. Never exceed `laser.max_power_mw`; refuse, do not clip.
- After a visible change of the GUI, run `tools/screenshots.py` and commit the pictures with the change (only those that the pages in `docs/` show are in git).
- Hardware is only touched in `src/pyris/drivers/`, one file per kind of device. Settings of a device belong in
  `devices/`, wiring in the `rig.yaml` of a setup. What only the Keller lab has (setups, names of signals, rooms, brain regions) is in
  `keller-lab-setups/`, never in the program; pyRIS reads it as if it were in `rigs/` (`config.shipped`), and works without it. Never fall back from missing hardware to a simulated device.
- Nothing private in this repository, its issues or pull requests: network folders, paths on a PC, computer and user names go into
  `pyris/rigs/<setup>/rig.yaml` of the lab's private repository (`LAB_REPO` in `engine/config.py`), passwords and tokens into neither (environment variables
  of the PC). If the private settings are missing, the program says so and uses no hardware.
- What a security check found in `master` (CodeQL, Dependabot, a private report) is not named in issues, pull requests, commits or logs before the
  correction is in `master` (`SECURITY.md`). Tell the user instead.
- Do not guess hardware or wiring of a setup: what is not known goes into its `TODO.md`, and `ready` stays false.
- Every device has a simulated version; keep them in step with the real ones.
- All of pyRIS is under the GPL, version 3 only; files need no note about it. A file with code from elsewhere (Open Ephys, for example) names the
  project, the file, its copyright and its licence at its top, and keeps the notice that its licence asks for. Only code whose licence fits the
  GPL-3.0 may be taken over; the maker's libraries of a device are installed, never copied into git.

## For our lab or for everybody

pyRIS is used by other labs too. Decide this for every change, before writing code and again before a merge, also when the request
only speaks of our lab. The pull request says which it is.

| The change | Where it goes |
|---|---|
| Is only about a setup of the Keller lab: its devices, wiring, start values, names, to-do list | `keller-lab-setups/`, not the program |
| Has something private in it | The private part goes to the lab's private repository (see "Nothing private" above), the rest where this table puts it |
| Could be useful to other labs or users: a function, a device, a page, a correction | The program, done properly: no name, value or habit of our lab in the code, a setting for what differs between labs, tests, and its page in `docs/` |

One request can be several of these: divide it. If you are not sure whether others could use it, treat it as useful to others.

- **What our lab decides for itself does not take anything away from others.** If our lab does not want a function, or wants it to work in
  another way, that becomes a setting; the function stays, with its tests and its page in `docs/`. That setting is off by default.
  Our choice is entered for our setups only: in the `rig.yaml` of a setup in `keller-lab-setups/`, or, for all setups at once, in
  `pyris/rigs/lab.yaml` of the lab's private repository.
- Example: our lab does not want a PIN for user profiles. Right: a setting for it, off by default, which another lab can switch on.
  Wrong: taking the PIN out of pyRIS.
- "Remove this" from somebody in our lab means: off for us. Take a function out for everybody only if the user says so in clear words after
  you have named the choice of a setting, and list it under "Removed for everybody" in the pull request.
- This does not hold for safeguards and for the rule that raw data come first: no setting switches those off for the convenience of one
  lab. It also does not ask you to keep faulty code, or old names and formats of pyRIS itself.

## Working in parallel

The open issues and draft pull requests on GitHub are the work plan. `master` will be renamed to `main`: if there is no `master` any more,
read `main` wherever this file says `master`.

- At the start of a session: update to the latest `master`, then read the open issues, the open pull requests,
  and the files each one changes. If someone is working on the files you need, tell the user before editing.
- If your plan overlaps or would replace someone's open pull request, comment there first and agree who does what before you
  write code.
- Before starting: open or claim an issue that says what will change and which files or modules it touches.
- On the first day: push a branch and open a draft pull request that links the issue. No direct commits to `master`.
- **No merge to `master` before all tests have passed on Windows and on Linux**, on the last commit of the branch and with the present
  `master` merged into it. This holds for everybody: people, Claude and other agents, small changes too. GitHub runs them once, at the merge:
  "Merge when ready" puts the pull request into the merge queue, where it is joined with the newest `master`, tested ("All tests on
  Windows", "All tests on Linux", "Speed against master"), and merged only if all pass. The tests run in parts at the same
  time (`tools/part_of_tests.py`); the check passes only if every part did. Only on the user's word. Nothing is run for the pull request itself, so
  test it on a Windows PC before (`uv run --locked --extra digitizer-ni-flexrio --extra behaviour-camera pytest`, the whole suite), and mark it ready only when it is meant to be merged.
  A failed, skipped or unfinished run is not a pass: find the cause, or open an issue and ask the user. Never switch a test off to
  get a merge. The pull request says what was run and what was not (hardware, FPGA bitfiles).
- **Much slower than `master` is not merged without a review by a person.** "Speed against master" (`tools/performance.py`) fails if something
  that it measures (opening windows and pages, live view, memory, what keeps up with a recording, the data viewer and finished files) got worse by more
  than a quarter. A new module, a driver that has to keep up with a recording, a new window or a new calculation that users wait for gets a
  measurement there, on a setup of its own (`_made`), also if no rig of the lab has it. Then tell the user what got slower and why, and change it,
  or have them decide. Only a person sets the label `performance reviewed`, after the last commit; never Claude or another agent, not even when
  asked to get the merge done. What is not seen by these measurements but costs time gets a measurement of its own there.
- **Small losses that add up:** each merge is also measured against a fixed older version (`SINCE` in `tools/performance.py`). The table is written
  as a comment on the merged pull request, and all merges are listed on the branch `speed-history`. If it says "much more since the fixed
  version", tell the user and open an issue; the merge itself is not stopped. `SINCE` is moved only on the user's word, because that hides the loss.
- One topic per pull request, merged within a day or two. Update from `master` at least daily while it is open.
- Large renames, moves, and reformatting go in a pull request of their own, agreed with the others first.
- Close the issue, or say in it that the work has stopped.
