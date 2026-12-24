# Setups, devices and drivers

## Setups

| Setup | What | Engine | State | To do |
|---|---|---|---|---|
| rig1-wf-2c | widefield, two pco.edge 4.2, two LEDs (opto laser and galvos taken out for now) | widefield | simulated only until it is rewired: still wired for LabVIEW | [list](../rigs/rig1-wf-2c/TODO.md) |
| rig1-wf-optostim | widefield, one pco.edge 4.2 CLHS, 470 and 530 nm, Coherent OBIS with Thorlabs galvos | widefield | simulated only, wiring entered in part | [list](../rigs/rig1-wf-optostim/TODO.md) |
| rig1-wf-1c-4x | four widefield setups A to D on one computer, each with a pco.panda, its own USB NI board and a 470 nm LED | widefield, four times | simulated only, wiring entered in part | [list](../rigs/rig1-wf-1c-4x/TODO.md) |
| rig2-wf-1c | widefield, one pco.edge 4.2 CL, 470 and 405 nm | widefield | simulated only, planned wiring entered | [list](../rigs/rig2-wf-1c/TODO.md) |
| rig2-2p | two-photon, resonant scanner, two PMTs, PXIe-7965R, MCM5000 stage | two-photon | simulated only, hardware to be checked | [list](../rigs/rig2-2p/TODO.md) |
| rig4-2p | two-photon, resonant scanner, two PMTs, PXIe-7975R, MCM5000 stage | two-photon | simulated only, hardware to be checked | [list](../rigs/rig4-2p/TODO.md) |
| rig8-wf-2c | widefield, two channels on one Photometrics Prime 95B | widefield | planned; simulated only | [list](../rigs/rig8-wf-2c/TODO.md) |
| rig4-aux | auxiliary inputs beside rig4-2p, NI board | auxiliary recorder | simulated only, inputs to be checked | [list](../rigs/rig4-aux/TODO.md) |
| rig4-vrcontrol | sensor at the ball and analog outputs beside rig4-2p, on the computer of rig4-aux | VR controller | simulated only, sensor and outputs to be checked | [list](../rigs/rig4-vrcontrol/TODO.md) |
| rig8-fiber | fibre photometry | not written yet | cannot start | [list](../rigs/rig8-fiber/TODO.md) |

## Installing and starting

```
uv sync                    # development PC (simulated devices)
uv sync --extra hardware   # rig PC: adds the pco package
uv sync --extra twophoton  # two-photon PC: adds nifpga
uv run pyris               # the program
uv run pyris --rig rig2-wf-1c --simulate   # a certain setup, without hardware
uv run pyris --debug       # every action and command also on the command line
uv run pytest              # tests
```

The command line shows in short what is done (`Stage: moving to a location`); with `--debug` it shows everything that goes into the log file.
Each start of the program writes one in `logs/` of the pyRIS folder: what was pressed, each command with its result or error, what was sent to
the devices, and all messages. Send it along when something went wrong. Old files are deleted.

Python packages come from PyPI through uv (no conda). On a pco setup you also need the pco.sdk with the Silicon Software
(Basler) ME4 Camera Link runtime, and on every setup the NI-DAQmx driver. A setup with a Photometrics camera needs
`uv sync --extra photometrics` and the PVCAM runtime.

A rig PC also needs the lab's private settings: clone the private repository [lab-config](https://github.com/KellerLabFMI/lab-config) beside
the pyRIS folder, or name its folder in the environment variable `LAB_CONFIG`. Its README says how to do that without a login.
Without it the program says so and only runs with simulated devices. See [Private settings](#private-settings).

On the PC of a setup (its Windows name is under `computers` in the setup's file in the lab's private settings) the program selects this setup and
its hardware. On any other PC it offers all setups, with simulated devices.

![Start](screenshots/start.png)

## Where the settings are

| Where | What it says | Example |
|---|---|---|
| `rigs/<setup>/rig.yaml` | which kinds of devices the setup has, how they are wired, start values | LED 470 is on port0/line2 |
| `devices/<device>.yaml` | one device of the lab: its driver, how to recognise it, the settings that belong to it | pco.edge 4.2: 2048 x 2048, 9.76 µs per line |
| `src/pyris/drivers/<kind>/` | how to talk to a kind of hardware, one file each | `pco.py`, `photometrics.py`, `ni.py`, `obis.py` |
| `src/pyris/rigs.py` | which engine and window a setup type uses | widefield, two-photon |

**Swapping a camera, board or laser** for another one of the lab needs no change: with `hardware: {camera: auto, ...}` the
program tries the devices in `devices/` one after the other at the start, takes the first that answers with the right
name, and uses its settings. If none answers it says so; it never uses a simulated device instead. The highest laser power
is always the lower one of device and setup.

### Private settings

pyRIS holds nothing that could not be public. What belongs to the lab is in its private repository, which has a
`pyris/rigs/<setup>/rig.yaml` for each setup. It is merged over the file of the same name here and may have any of its settings:

| Goes into the private repository | Stays here |
|---|---|
| network folders (`stack_id_folder`, `current_stack_id_file`, `mouse_folder`), Windows names of the PCs (`rig.computers`), save folders | devices, wiring, ports, limits, `ready` |

- `stack_id_folder`, `current_stack_id_file` and `mouse_folder` cannot be changed on the Settings page, and no profile keeps them, once
  the private settings have them. So a new address there reaches every user.
- If the file of a setup is missing, its hardware is not used: the start dialog says what to do. `--simulate` works without it,
  and so does `--config`, which reads only the file it names.
- Passwords and tokens go into neither repository, but into environment variables of the PC. pyRIS needs none today.

`usual_camera` names the camera a setup normally has: it is tried first, and simulated when there is no hardware.

What cannot say who it is has to be entered in `rig.yaml` when it is swapped: LEDs, galvos, shutters and filters, and the
serial numbers of two equal cameras (otherwise nothing tells which one sees which channel).

- **New device of a known maker**: copy a file in `devices/`.
- **New maker**: one file in `src/pyris/drivers/<kind>/` with a class that has its own `driver` name and the methods of
  `engine/camera.py`, `engine/board.py` or `engine/laser.py`; then its file in `devices/`. Nothing else has to be changed.
- **Several setups on one computer** (rig1-wf-1c-4x): a folder for each in the setup's folder, `A/rig.yaml` and so on,
  that says only what is different: camera serial number, board, save folder. See [Several setups in one window](widefield.md#several-setups-in-one-window).
- **New setup**: a folder in `rigs/` with `rig.yaml` and `TODO.md`. With `ready: false` it only runs simulated, so outputs
  whose wiring nobody has entered are never switched.

Settings, profiles, session and galvo calibration made on a setup are kept in its folder and not in git. The filters entered on the
Optics page are in `optics.yaml` of the setup. This file is made at the first change and can be committed.
