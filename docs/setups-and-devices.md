# Setups and devices

**On this page:** [The setups](#the-setups) · [Installing and starting](#installing-and-starting) · [Private settings](#private-settings) · [Settings that nobody can change](#settings-that-nobody-can-change) ·
[Where the settings are](#where-the-settings-are) · [Cooling](#cooling-of-the-cameras) · [Swapping a device](#swapping-a-device) ·
[Devices of other laboratories](#devices-of-other-laboratories) · [Untested devices](#untested-devices) · [Adding a device](#adding-a-device) ·
[Adding a setup](#adding-a-setup) · [Sharing setups](#sharing-setups-with-another-lab) · [The computer](#the-computer)

## The setups

These are the setups of the Keller lab, in the folder [keller-lab-setups](../keller-lab-setups/README.md). On any other computer they are examples: choose one in the start window, and it opens
with simulated devices. Setups made in the start window are in `rigs/`.

| Setup | What | Engine | State | To do |
|---|---|---|---|---|
| rig1-wf-2c | widefield, two pco.edge 4.2, two LEDs (opto laser and galvos taken out for now) | widefield | simulated only until it is rewired: still wired for LabVIEW | [list](../keller-lab-setups/rigs/rig1-wf-2c/TODO.md) |
| rig1-wf-2c-aux | auxiliary inputs beside rig1-wf-2c, NI board, on a computer of its own | auxiliary recorder | simulated only | [list](../keller-lab-setups/rigs/rig1-wf-2c-aux/TODO.md) |
| rig1-wf-2c-aux, part vrcontrol | optical mouse at the ball and analog outputs beside rig1-wf-2c, on its auxiliary computer | VR controller | simulated only, sensor and lines to be checked | [list](../keller-lab-setups/rigs/rig1-wf-2c-aux/vrcontrol/TODO.md) |
| rig1-wf-optostim | widefield, one pco.edge 4.2 CLHS, 470 and 530 nm, Coherent OBIS with Thorlabs galvos | widefield | simulated only, wiring entered in part | [list](../keller-lab-setups/rigs/rig1-wf-optostim/TODO.md) |
| rig1-wf-optostim, part vrcontrol | rotary encoder at the ball and analog outputs beside rig1-wf-optostim, on the same computer | VR controller | simulated only, sensor and lines to be checked | [list](../keller-lab-setups/rigs/rig1-wf-optostim/vrcontrol/TODO.md) |
| rig1-wf-optostim, part photometry | fibre photometry beside rig1-wf-optostim: OBIS 405 and 561 nm in turn, one detector (Newport 2151) | fibre photometry with a detector | simulated only, inputs and timing not known | [list](../keller-lab-setups/rigs/rig1-wf-optostim/photometry/TODO.md) |
| rig1-wf-1c-4x | four widefield setups A to D on one computer, each with a pco.panda, its own USB NI board and a 470 nm LED | widefield, four times | simulated only, wiring entered in part | [list](../keller-lab-setups/rigs/rig1-wf-1c-4x/TODO.md) |
| rig1-wf-1c-4x, part vrcontrol | for each of the setups A to D a rotary encoder at the ball and analog outputs of its own two boards | VR controller, four times | simulated only, sensors and lines to be checked | [list](../keller-lab-setups/rigs/rig1-wf-1c-4x/vrcontrol/TODO.md) |
| rig1-wf-1c-4x, part vr | for each of the setups A to D two flat LCD displays that meet in a V in front of the mouse | virtual reality, four times | simulated only, displays to be measured | [list](../keller-lab-setups/rigs/rig1-wf-1c-4x/vr/TODO.md) |
| rig2-wf-1c | widefield, one pco.edge 4.2 CL, 470 and 405 nm | widefield | simulated only, planned wiring entered | [list](../keller-lab-setups/rigs/rig2-wf-1c/TODO.md) |
| rig2-wf-1c, part eeg | EEG on the Aux computer of rig2-wf-1c, Open Ephys acquisition board, sync pulse from an NI board | Ephys | simulated only, start trigger to be checked | [list](../keller-lab-setups/rigs/rig2-wf-1c/eeg/TODO.md) |
| rig2-wf-1c-aux | Aux beside rig2-wf-1c: auxiliary inputs, NI board; the EEG is a page of it | auxiliary recorder | simulated only, inputs to be entered | [list](../keller-lab-setups/rigs/rig2-wf-1c-aux/TODO.md) |
| rig2-wf-1c-aux, part vrcontrol | rotary encoder at the ball and analog outputs beside rig2-wf-1c, on its auxiliary computer | VR controller | simulated only, sensor and lines to be checked | [list](../keller-lab-setups/rigs/rig2-wf-1c-aux/vrcontrol/TODO.md) |
| rig2-2p | two-photon, resonant scanner, two PMTs, PXIe-7965R, MCM5000 stage | two-photon | simulated only, hardware to be checked | [list](../keller-lab-setups/rigs/rig2-2p/TODO.md) |
| rig2-2p-aux | optical mouse at the ball and analog outputs beside rig2-2p, on its auxiliary computer | VR controller | simulated only, sensor and lines to be checked | [list](../keller-lab-setups/rigs/rig2-2p-aux/TODO.md) |
| rig4-2p | two-photon, resonant scanner, two PMTs, PXIe-7975R, MCM5000 stage | two-photon | simulated only, hardware to be checked | [list](../keller-lab-setups/rigs/rig4-2p/TODO.md) |
| rig4-2p-aux | auxiliary inputs beside rig4-2p, NI board | auxiliary recorder | simulated only, inputs known | [list](../keller-lab-setups/rigs/rig4-2p-aux/TODO.md) |
| rig4-2p-aux, part vrcontrol | sensor at the ball and analog outputs beside rig4-2p | VR controller | simulated only, sensor and outputs to be checked | [list](../keller-lab-setups/rigs/rig4-2p-aux/vrcontrol/TODO.md) |
| rig4-2p-aux, part vr | projector for the toroidal screen of rig4-2p | virtual reality | simulated only, projector and board to be checked | [list](../keller-lab-setups/rigs/rig4-2p-aux/vr/TODO.md) |
| rig4-ephys | patch clamp beside rig4-2p, NI board of its own | Ephys | planned, not installed yet; simulated only | [list](../keller-lab-setups/rigs/rig4-ephys/TODO.md) |
| rig8-wf-2c | widefield, two channels on one Photometrics Prime 95B | widefield | planned; simulated only | [list](../keller-lab-setups/rigs/rig8-wf-2c/TODO.md) |
| rig8-wf-2c-aux | auxiliary computer beside rig8-wf-2c, with the XDAQ of xdaq-lfp | auxiliary recorder | planned; simulated only | [list](../keller-lab-setups/rigs/rig8-wf-2c-aux/TODO.md) |
| xdaq-lfp | electrodes with an XDAQ, 16-channel headstage, on rig8-wf-2c-aux | Ephys | planned; simulated only, records only so far | [list](../keller-lab-setups/rigs/xdaq-lfp/TODO.md) |
| rig8-fiber | [fiber photometry](fiber.md), one Photometrics Prime 95B, 595 nm LED, Coherent OBIS 473 nm with Thorlabs galvos | fiber | simulated only, wiring to be entered | [list](../keller-lab-setups/rigs/rig8-fiber/TODO.md) |
| surgery-wf-epi | widefield, the epifluorescence microscope of the surgery room, one Point Grey GS3-U3-32S4M-C, two LEDs switched by hand | widefield | simulated only, no driver for the camera yet | [list](../keller-lab-setups/rigs/surgery-wf-epi/TODO.md) |
| surgery-iron-maiden | one colour camera DFK 22AUC03 in the surgery room | widefield | simulated only, no driver for the camera yet | [list](../keller-lab-setups/rigs/surgery-iron-maiden/TODO.md) |
| behaviour-camera | the [behaviour camera](behaviour-camera.md): a USB camera on the auxiliary computer of an imaging setup | behaviour camera | simulated only, computer, camera and lines to be entered | [list](../keller-lab-setups/rigs/behaviour-camera/TODO.md) |

## Installing and starting

This is the way with uv, on a command line. Windows also has [an installer](installer.md), which needs neither uv nor git.

| Setup | Install pyRIS with | Also needed on the PC |
|---|---|---|
| none (simulated devices) | `uv sync` | |
| pco.edge or pco.panda camera | `uv sync --extra camera-pco` (adds pco) | pco.sdk with the Silicon Software (Basler) ME4 Camera Link runtime |
| Photometrics Prime 95B, Prime BSI or Kinetix camera | `uv sync --extra camera-photometrics` (adds pyvcam) | PVCAM runtime |
| Hamamatsu ORCA camera | `uv sync --extra camera-hamamatsu` (adds pylablib-lightweight) | Hamamatsu's DCAM-API |
| Andor Zyla, Neo, Sona or Marana camera | `uv sync --extra camera-andor` (adds pylablib-lightweight) | Andor's SDK3, which comes with Solis |
| Thorlabs Kiralux or Quantalux camera | `uv sync` | Thorlabs' program ThorCam |
| Basler camera for imaging | `uv sync --extra camera-basler` (adds harvesters) | Basler pylon, with its GenTL producer |
| FLIR camera for imaging | `uv sync --extra camera-flir` (adds harvesters) | FLIR Spinnaker, with its GenTL producer |
| [miniscope](miniscope.md) | `uv sync --extra camera-miniscope` (adds OpenCV) | nothing: Windows has the driver of the Miniscope DAQ |
| two-photon with an NI 5772 digitizer on a FlexRIO card | `uv sync --extra digitizer-ni-flexrio` (adds nifpga) | NI R Series / FlexRIO driver (NI-RIO) |
| two-photon with the PMTs at an NI board | `uv sync` | |
| Open Ephys acquisition board | `uv sync` | the libraries that the Open Ephys program installs |
| Luigs & Neumann micromanipulator with the SM-5 or SM-10 | `uv sync` | its control box at a serial port |
| Scientifica PatchStar, MicroStar or IVM micromanipulator | `uv sync` | its Motion Card at a COM port; LinLab closed |
| Sensapex uMp-3 or uMp-4 micromanipulator | `uv sync --extra manipulator-sensapex` (adds the maker's library) | a network cable to its control unit |
| XDAQ | `uv sync --extra electrodes-xdaq` (adds pyxdaq) | the maker's driver; Thunderbolt 3 or USB4 |
| [Harp Behavior board](harp.md) | `uv sync --extra behaviour-board-harp` (adds harp-serial and harp-behavior) | |
| Neuropixels at a PXIe basestation or OneBox | `uv sync` | [Windows, Open Ephys with its plugin *Neuropixels PXI*, the calibration of the probe](ephys.md#neuropixels-probes) |
| Neuropixels 2.0 at an XDAQ | `uv sync --extra electrodes-xdaq` | the maker's driver, the calibration of the probe |
| [Arduino, Teensy, Pico, ESP32](microcontrollers.md) | `uv sync --extra behaviour-board-harp` (the same protocol) | the firmware of pyRIS on the board |
| [LabJack](other-boards.md#labjack), inputs and valves | `uv sync --extra analog-in-labjack` (adds labjack-ljm) | the maker's LJM library |
| [Measurement Computing](other-boards.md#measurement-computing), inputs and valves | `uv sync --extra analog-in-mcc` (adds mcculw or uldaq) | InstaCal with the Universal Library, or libuldaq |
| [Bpod](other-boards.md#bpod) | `uv sync` | its firmware 22 or 23 |
| [CED Power1401 or Micro1401](other-boards.md#ced-1401), inputs | `uv sync` | the software of CED |
| [AlazarTech digitizer](other-boards.md#alazartech), two-photon and [three-photon](three-photon.md) | `uv sync` | the maker's driver |
| [Intan controller](ephys.md#intan-through-rhx) | `uv sync` | Intan's program RHX |
| [Blackrock Cerebus, NeuroPort, Gemini](ephys.md#blackrock) | `uv sync --extra electrodes-blackrock` (adds pycbsdk) | a network card with the address that Blackrock gives |
| [Amplifiers for the EEG of people](human-eeg.md) | `uv sync --extra human-eeg` (adds brainflow and pylsl) | the program or driver of the amplifier |
| [Stimuli for a person](human-eeg.md#stimuli-from-pyris) on a screen, and sounds | `uv sync --extra person-stimuli` (adds GLFW, ModernGL and sounddevice) | |
| [ONIX with a headstage-64](ephys.md#onix) | `uv sync` | the driver of its PCI Express card, liboni |
| SpikeGadgets Main Control Unit | `uv sync` | [a network card of its own](ephys.md#spikegadgets) |
| SpikeGadgets Main Control Unit at USB | `uv sync` | [the D2XX driver of FTDI](ephys.md#at-the-usb-socket) |
| behaviour camera | `uv sync --extra behaviour-camera` (adds PyAV, ONNX Runtime and Harvesters) | the software of the camera's maker ([Basler, FLIR, Allied Vision](behaviour-camera.md#cameras-of-basler-flir-and-allied-vision)), or NI-IMAQdx (NI Vision Acquisition Software) |
| optical mouse at the ball (VR controller) | `uv sync --extra ball-mouse` (adds pyvisa) | NI-VISA, and the driver for this mouse |
| virtual reality on a projector or on displays; a light modulator that is a screen of the PC | `uv sync --extra vr-screen` (adds GLFW and ModernGL) | |
| [fMRI, EEG and videos of people](human-recordings.md) in the Data viewer | `uv sync --extra human-fmri-eeg` (adds nibabel, MNE-Python, PyAV and ONNX Runtime) | |
| [files of other recording programs](window.md#files-of-other-microscopes-and-nwb) in the Data viewer: Intan, Axon, Blackrock, Neuralynx, Plexon, Spike2, TDT, OME-Zarr, Olympus `.oir`, DICOM, Lab Streaming Layer | `uv sync --extra other-file-formats` (adds Neo, sonpy, zarr, oirfile, pydicom and pyxdf) | |
| finding cells and spines in the Data viewer and in Quests | `uv sync --extra find-cells-spines` (adds ONNX Runtime) | |
| every setup | | NI-DAQmx driver, and the [private settings](#private-settings) |

Python packages come from PyPI through uv, not conda.

**Several parts:** name all of them in one command, such as `uv sync --extra camera-pco --extra behaviour-camera`. Each `uv sync` removes the parts that it does not name.

```
uv run pyris                               # the program
uv run pyris --rig rig2-wf-1c --simulate   # a certain setup, without hardware
uv run pyris --debug                       # every action and command also on the command line
uv run pytest                              # tests
```

**With a double-click** (Windows): `pyRIS.bat` in the folder of pyRIS, in place of typed commands. It first brings pyRIS up to date, and the clone of
[lab-config](#private-settings) beside it, then starts pyRIS. The packages are updated too, with the extras that are installed on this computer. The last line of the start window says
which version runs. `pyRIS.bat --desktop-icon`, typed once, puts an icon for it on the desktop.

- pyRIS always starts. Without a network, or if the update fails, it is the installed version, and the start window says why.
- Nothing is updated while another pyRIS is open or something is recorded on this computer, if files of the clone were changed by hand, or if it has commits that are only on this computer.
- A clone that is on another branch, from a test for example, goes back to `master`, and the start window says so. The branch stays in the clone. To start pyRIS from a branch:
  `git checkout <branch>`, `uv sync` with the extras of the setup, then `pyRIS.bat --no-update`.
- If the packages of the new version cannot be installed, the version before is put back.
- `update_at_start` in the lab's `pyris/rigs/lab.yaml` can be `always` (usual), `ask` or `never`. Once without an update: `pyRIS.bat --no-update`.
- For a certain setup, name it when the icon is made: `pyRIS.bat --desktop-icon --rig rig2-2p`.

On the PC of a setup, the program selects this setup and its hardware. It knows the PC by its Windows name, under `computers` in the private
settings. On any other PC it offers all setups, with simulated devices.

![Start](screenshots/start.png)

### Pages and computers

Setups are grouped by room. A setup has one **Main** machine, which starts the recordings, and any number of **Aux computers** with a number, which follow its start signal. The
start window asks for the room, the setup and which of its machines this is.

The modules of a setup are *Imaging*, *Electrophysiology*, *Stimulation*, *VR controller*, *Behaviour*, *Training* and *Auxiliary recorder*. *VR controller* is a view of the page *Sensory stimuli*, beside the sound, which goes with *Stimulation*, and the air puff, which goes with *Training*. Each is on one machine only,
and only that machine has its page; *Settings, Computers* says which machine has what. A setup without a device for a page does not show it either, for example the sound without a
sound card. *Data viewer*, *Recordings*,
*Channels*, *Devices* and *Settings* can be opened on every machine. *Quests* and *Optics* need no device, so every machine of a setup can have them: they are switched on or
off for each machine in *Settings, Pages*. On an Aux computer, *Optics* has the filters and dyes of the setup from the files on that computer (not those in a user profile of the Main),
and does not show what is lit at the moment. `rig.room`, `rig.setup` and `rig.machines` in the `rig.yaml` of the Main say which machine has which
modules (`engine/machines.py`).

**A name for a machine:** *Name machine* in the start window gives a machine a name of your own instead of *Main* or *Aux*. It is then used in the start window and in the top bar; resting the mouse on it shows the role and the name of the computer. The name is kept on that computer in `rigs/aliases.yaml`, which
git ignores. For all computers it can be entered in the private settings of the Main: `rig: {aliases: {main: ..., 1: ...}}`.

- **The auxiliary computer of a setup** is one setup, named after it with `-aux`: rig4-2p and rig4-2p-aux. Its `rig.yaml` is the auxiliary recorder. The VR controller and
  the virtual reality on the same computer are its parts, in the folders `vrcontrol` and `vr`, and a page of the recorder. So is the behaviour camera (folder `behaviour`)
  of [rig1-wf-2c-aux](../keller-lab-setups/rigs/rig1-wf-2c-aux/behaviour/TODO.md) and [rig2-wf-1c-aux](../keller-lab-setups/rigs/rig2-wf-1c-aux/behaviour/TODO.md). Where the inputs of the recorder are not known yet,
  the `rig.yaml` is that of the VR controller. A part can be opened alone: `--rig "rig4-2p-aux vrcontrol"`.
- **A setup on a single computer** has no `-aux`: what else runs there are parts of it, in folders of its own. rig1-wf-optostim has the VR controller (`vrcontrol`) and the
  fibre photometry (`photometry`), rig1-wf-1c-4x the VR controllers (`vrcontrol`) and the displays (`vr`) of its four setups.
- **A user can take a module out**, or put it back, in *Settings, Computers*. The choice is kept in the user's profile; no file has to be edited.
- **Which setups belong together** is in the `rig.yaml` of the imaging setup, or chosen in *Settings, Computers*: `auxrec: {rig4-2p-aux: aux}`,
  `ephys: {xdaq-lfp: aux}`, `behaviour: {behaviour-camera: aux}`, `vr: {rig4-2p-aux: aux}`. `aux` and `imaging` say which computer has the device. The auxiliary recorder
  finds its images from there.
- **If the private settings name the computers** of a setup (`rig.computers`), these names decide.
- **A board on the imaging computer** makes the auxiliary recorder a page of the imaging program. It has its own settings and save folder, and takes the
  stack ID of the images.
- **A device that is on this computer but does not answer** locks its page as well. *Connect all* on the page Devices, or a right click on the page, looks
  for it again; a right click also opens the page without the device, to change its settings. A device that fails later locks nothing.
- With simulated devices the names of the computers do not count, so that every setup can be tried anywhere.

### Log files

Each start of the program writes a file in `logs/` of the pyRIS folder: what was pressed, each command with its result or error, what was sent
to the devices, and all messages. Old files are deleted. When something went wrong, use
[*Report…*](window.md#reporting-an-error); the file itself has folders and names in it, so never attach it to an issue.

The command line shows in short what is done (`Stage: moving to a location`). With `--debug` it shows everything that goes into the log file.

## Main and Aux on several computers

The Main keeps one small folder, `data/shared` in its pyRIS folder, with all that its Aux computers need: the running stack ID, where each machine saves, and which
machine has which modules. An Aux computer is told only where this folder is, and adds its own details there.

1. **On the Main:** start pyRIS once with its setup. *Settings, Main and Aux* shows the folder. Share it in Windows (Properties, Sharing, Advanced Sharing)
   under the name `pyRIS`. The Windows users of the Aux computers need the permission Change in the sharing, and Modify on the page Security. pyRIS shares nothing by itself.
2. **On each Aux computer:** nothing, if the private settings name the computer of the Main (`rig.computers`): it looks at `\\<computer>\pyRIS`. Otherwise enter the
   folder when you make the setup, or in *Settings, Main and Aux*. The same page says whether the folder can be reached and written to. Start pyRIS
   again after a change.

- The Main knows its Aux computers from the same folder: the page lists each with its computer, its modules and where it saves. An Aux computer that was made on its own computer
  counts for the locked pages of the Main from its next start on. Of two that have the same number or module, the one that told last counts. To take one out, delete its file in
  `data/shared/<setup>/setups/`.
- Share only this folder, not all of pyRIS: the Aux computers write into it, and nobody else should be able to change the program of the Main.
- What is entered is kept on that computer, in `rigs/shared_folders.yaml`, which git ignores. For all Aux computers of a Main it can be in the private settings of the Main,
  `rig: {shared_folder: ...}`.
- The save folders are shared separately, to read only is enough: the *Data viewer* then shows the recordings of all machines.
  Below the shared folder, *Settings, Main and Aux* lists the save folder of each other machine and whether it can be read, also on a setup that got all its paths from the
  private settings. If one is not found by itself, [enter it there](files.md#recordings-on-the-linked-computers).
- If the private settings name the file with the running stack ID (`current_stack_id_file`), stack ID and save folders go that way, and the shared folder is not needed for them.
- The lab's stack IDs come from the NAS (`stack_id_folder`), and only the Main needs that folder.

## Private settings

pyRIS holds nothing that could not be public. What belongs to the lab is in the private repository
[lab-config](https://github.com/KellerLabFMI/lab-config). Clone it beside the pyRIS folder, or name its folder in the environment variable
`LAB_CONFIG`. Its README says how to do that without a login.

**One folder for all computers:** press *Choose lab-config* in the start window and choose the folder on the file server. No clone on each computer is needed.

- Each computer keeps a copy in `data/lab-config`, brought up to date when pyRIS starts. If the server does not answer within 3 s, the copy is used and the
  start window says so.
- Enter everything in the common folder, never in the copy. A change counts from the next start of pyRIS on, never during a recording.
- `LAB_CONFIG` comes before the chosen folder, and that before a clone beside pyRIS.

**Only for admins, if the lab wants it:** pyRIS can be told to use only a lab-config that an [admin has signed](signed-lab-config.md). This is off by default.

**A lab without one:** choose a folder there and press *Make a template here*. It gets a README that says what belongs where, `lab.yaml`, and a file for each
computer with examples behind a `#`. Existing files are never changed. A file counts as missing until its line `template: true` is deleted.

**One file for each computer:** `pyris/rigs/<setup>/rig.yaml`, named after the setup that the computer opens (rig1-wf-2c on the Main, rig1-wf-2c-aux on its Aux computer). It is
merged over the file of the same name here and may have any of its settings. The name of the computer is entered once and counts for all that runs on it. What is private about the
other programs there is in a section for each below `parts:`:

```yaml
rig:
  computers: [PC-NAME]
parts:
  vrcontrol:            # the folder in that of the setup: a part, or a unit such as A
    ball: {resource: 'USB0::...'}
  behaviour:
    camera: {name: cam0}
```

- A unit of a part is `vrcontrol/A`. A program in the folder of another setup has its whole place: the EEG of rig2-wf-1c runs on the Aux computer (`rig.computers_of` in its
  `rig.yaml`), so its section `rig2-wf-1c/eeg` is in the file of rig2-wf-1c-aux.
- A section whose name fits nothing on that computer is not used. The start window says so.
- A file for one program alone (`pyris/rigs/rig1-wf-2c-aux/behaviour/rig.yaml`) is not read.

| Private repository | Here |
|---|---|
| network folders (`stack_id_folder`, `mouse_folder`) | devices |
| Windows names of the PCs (`rig.computers`) | wiring and ports |
| save folders, other folders and files on a PC (`digitizer.bitfile`) | limits, `ready` |

- **For all setups together** there is `pyris/rigs/lab.yaml`, also for the [prefix of the file names](files.md#where-they-are) (`file_prefix`) and the [default theme](window.md#users-profiles-and-themes) (`default_theme`). To do: enter `user_folder` there, the folder on the NAS for the users with their
  profiles. It must exist and be writable from the PCs of the setups. Until then `rigs/lab.yaml` here names a dummy on the same PC
  (`data/users_dummy_server`), and the start window warns of it. At the first start with the real folder everything is copied to it.
  Which rights the folders need: [a page for your IT team](file-server.md).
  Also there: `user_names`, how the name of a new user has to look, or a list of the names that are allowed; users that exist keep theirs.
  Also there: `enforce_calliopy` or `storage_path`, for the [backup](files.md#backup).
- **If the file of a setup is missing,** its hardware is not used, and the start dialog says what to do. `--simulate` works without it, and
  so does `--config`, which reads only the file it names. Where [only a signed lab-config counts](signed-lab-config.md), `--config` needs `--simulate`.
- **These network folders** cannot be changed on the Settings page, and no profile keeps them, once the private settings have them. So a
  new address there reaches every user.
- **Passwords and tokens** go into neither repository, but into environment variables of the PC. pyRIS needs none today.

## Settings that nobody can change

A value in lab-config is normally a start value: a user can enter another one on the page Settings, and their profile keeps it. What is under `enforce` is **locked for
everybody**. It comes before Settings, profiles and the last session.

```yaml
enforce:
  laser: {max_power_mw: 50}
  storage: {limit_file: true, max_file_min: 5}
  leds: {0: {current_percent: 60}}     # the first LED
```

| Where it stands | For what it counts |
|---|---|
| `pyris/rigs/lab.yaml` | all setups that have the setting |
| `pyris/rigs/<setup>/rig.yaml` | this setup. It comes before `lab.yaml` |
| the same file, in a section below `parts:` | this program or unit |

- **Write a setting as in the `rig.yaml` of the setup.** Cameras, LEDs and detectors have numbers, beginning with 0. Any other list is entered as a whole.
- **In the window** the input is locked and says why. Another way to change it, such as the page Channels, is refused with the name of the setting.
- **An enforced `save_folder`** holds for every camera and every kind of recording: folders of their own are switched off.
- **A limit** (power, gain, voltage, travel of the stage, switching of the LEDs) is not locked: a user, a setup and a device in `devices/` can be stricter, never less strict.
- **What a file in `devices/` says about its device**, such as the pixels of a camera, comes before `enforce`, except for limits.
- **A value that cannot be used**, such as a word where a number belongs, stops the setup from opening, and pyRIS names the file. So a limit is never missing unnoticed.
- **A name that pyRIS does not know** locks nothing. The start window says so: look there after each change.
- **Not possible** for what a user chooses for each recording or animal: exposure, region, z series, stimuli, protocols, the display, session details. The start window
  says that too. The network folders and `file_prefix` need no `enforce`: they are locked as soon as lab-config has them.

### What to enforce

Advice for admins. pyRIS enforces nothing by itself. Ask of each setting: could a wrong value damage something, or mix up data?

| What | How | Advice |
|---|---|---|
| Folder of the stack IDs, folder of the mice, `file_prefix` | entered in lab-config, without `enforce` | enter them: they are locked then |
| Folder of the backup (`storage_path`), backup only by Calliopy (`enforce_calliopy`) | in `lab.yaml`, without `enforce` | enter them, if the lab has them |
| [Formats of the recordings](files.md#standard-formats-of-a-lab) | under `formats` in `lab.yaml`, without `enforce` | enter them, because the analysis reads these files |
| First stack ID | `stack_id_first: 500000` | yes, in `lab.yaml`, before the first recording. See below |
| Save folder | `save_folder: 'D:/RawData'` | yes. If one computer saves elsewhere, in the file of its setup |
| Laser power at the sample | `power: {max_power_mw: 75}`, `laser: {max_power_mw: 50}` | yes, as a limit |
| Gain of the detectors | `detector: {max_percent: 90}` | yes, as a limit |
| LEDs | `led_limits: {max_rate_hz: 1000, min_on_us: 100}` | yes, as a limit |
| Mirrors and piezo | `galvo: {limit_v: 5, max_step_v: 10}`, `piezo: {limit_v: [0, 10]}` | yes, as a limit |
| Travel of the stage | `stage: {axes: {z_fine: {min: -500, max: 500}}}` | yes, for each setup in its own file |
| What to do when a folder on a file server cannot be reached | `server_help: 'Log in to the server first.'` | yes, in `lab.yaml`: pyRIS adds this sentence to its message |
| Wiring and devices | `board: {laser_line: port0/line3}`, `hardware: {board: ni-pcie-6363}` | once a setup has passed its checklist |
| Calibrations: µm per volt, power curve | | leave them open: they are measured again |
| Exposure, frame rate, regions, stimulation | not possible | the choice of the user |
| Theme, contrast, order of the pages | not possible | the choice of the user |

**The first stack ID** is where an empty folder of stack IDs starts. Without an entry it is 350000. A number is never given twice, whatever is entered: pyRIS goes on after the
highest number in the folder, and a higher first number makes it jump there. Enter it in `lab.yaml`, not for one setup, because all setups share the folder. If another
program of the lab counts too, choose a number that it will not reach. Simulated devices go on with their test numbers from 1.

### Taking it out again

A change counts from the next start of pyRIS on. Profiles do not keep an enforced value, so users have their choice back when the entry is taken out.

Whoever can write in lab-config can also take the entry out. To leave that to admins, have lab-config [signed](signed-lab-config.md).

## Where the settings are

| Where | What it says | Example |
|---|---|---|
| `rig.yaml` of the setup, in `rigs/<setup>/` or `keller-lab-setups/rigs/<setup>/` | which kinds of devices the setup has, how they are wired, start values | LED 470 is on port0/line2 |
| `devices/<device>.yaml` | one device of the lab: its driver, how to recognise it, the settings that belong to it | pco.edge 4.2: 2048 x 2048, 9.76 µs per line |
| `src/pyris/drivers/<kind>/` | how to talk to a kind of hardware, one file each | `pco.py`, `photometrics.py`, `ni.py`, `obis.py` |
| `src/pyris/rigs.py` | which engine and window a setup type uses | widefield, two-photon, fiber, miniscope |

Settings, profiles, session and galvo calibration made on a setup are kept in its folder and not in git. The filters entered on the Optics page
are in `optics.yaml` of the setup. This file is made at the first change and can be committed.

## Cooling of the cameras

**Devices**, *Camera cooling*: the fan and the temperature of the sensor, for every camera that can be set. The page offers what the camera itself says it can do.

- *As the camera has it* leaves it alone. This is the start value of all setups.
- *Set* sends it to the camera and keeps it for the next start (`cameras`: `fan_speed`, `temperature_c`).
- Only while neither Live nor a recording runs.
- If a camera refuses it, the page says why; the camera records all the same.

Not tried on a real camera yet.

## Swapping a device

**A camera, board or laser** can be swapped for another one of the lab without any change. With `hardware: {camera: auto, ...}` the program tries
the devices in `devices/` one after the other at the start, takes the first that answers with the right name, and uses its settings.

- If none answers it says so. It never uses a simulated device instead.
- `usual_camera` names the camera a setup normally has. It is tried first, and it is the one that is simulated when the program runs without
  hardware.
- The highest laser power is always the lower one of device and setup.

**What cannot say who it is** has to be entered in `rig.yaml`: LEDs, galvos, shutters and filters, and the serial numbers of two equal cameras
(otherwise nothing tells which one sees which channel).

## Devices of other laboratories

These are used in many laboratories, but not in this one. **pyRIS has never been used with a real one of them.** The drivers were written from the makers' documents, compared with
other programs that run the same device, and tried with imitations only. They are never found by themselves: choose them in *Settings* or when a setup is made.

| Device | Sources of the driver | To check first |
|---|---|---|
| Hamamatsu ORCA-Flash4.0 V2, V3 and LT, ORCA-Fusion, ORCA-Fusion BT, ORCA-Quest, ORCA-Quest 2 | Hamamatsu's manuals and its list of the properties of each camera, navigate, pylablib | first trigger and first frame, delay from trigger to exposure |
| Andor Zyla 4.2 and 5.5, Neo 5.5, Sona and Marana 4.2B-11 and 4.2B-6 | Andor's hardware guides, Micro-Manager, pylablib, Odemis | the same |
| pco.edge 5.5 (Camera Link, Camera Link HS, USB), pco.edge 4.2 bi | pco's user and interface manuals, its Python package, the driver of the ESRF (Lima), pylablib | the same, the name that it gives, the change of the shutter, the level of the exposure output with the global shutter |
| Photometrics Kinetix, Kinetix22, Prime BSI, Prime BSI Express | data sheets, PVCAM's manual, PyVCAM, navigate; the driver of the Prime 95B | the same, the time per row, whether the next exposure can start during the readout |
| Thorlabs Kiralux CS505MU, CS235MU, CS135MU, Quantalux CS2100M | Thorlabs' manual, Micro-Manager, pylablib | the same, the numbers of the images, binning, steps of a region |
| Basler ace acA1920-155um, FLIR Blackfly S BFS-U3-51S5M | Basler's documentation, FLIR's data sheet, Micro-Manager | the same, the level of the exposure output, binning, steps of a region |
| Kübler 05.2400, Omron or Yumo E6B2-CWZ3E and other rotary encoders with signals A and B | NI's manual, Rigbox, the makers' data sheets | powered with 5 V only; running forward counts forward; the counts of one turn |
| Luigs & Neumann micromanipulators with the SM-10 | holypipette, LN-Remote, Lnscope-GUI, which gives the contents of the maker's description | without a pipette: numbers and direction of the axes, *Stop* |
| Scientifica PatchStar, MicroStar and IVM micromanipulators | ACQ4; Scientifica's own list was not available | without a pipette: direction of each axis, that the way along the pipette follows it over some millimetres |
| Sensapex uMp-3 and uMp-4 micromanipulators | the maker's library and manual, sensapex-py, ACQ4, Ephys Link | nothing mounted: direction of each axis, how far it goes when *Stop* is pressed |
| Sutter MPC-200 (MOM microscope, MP-285, MP-225, MP-845) | Sutter's manual, ACQ4 | small moves, direction of z |
| Scientifica SliceScope and HyperScope (Motion Card 2 and 3) | ACQ4, Micro-Manager; Scientifica's own list was not available | the positions against the display of LinLab, direction of z |
| ASI MS-2000 and Tiger | ASI's manual, Micro-Manager, navigate | letters of the axes, direction of z |
| Thorlabs MCM3000 (Cerna microscopes) | Thorlabs' description of the commands, two Python programs | Stop, direction of z |
| Zaber stages | Zaber's manual, Micro-Manager, zaber-motion | direction of z. Home it in Zaber's program first |
| PI C-884 and C-863 with motor stages | PI's drivers for EPICS and Micro-Manager, Odemis, the manual of the C-863.12 | *Stop*, direction of z. Find its reference position and switch its motors on in PIMikroMove first |
| Thorlabs KDC101 or TDC001 with a servo motor (Z8 and Z9 stages), mostly for fine z alone | Thorlabs' protocol as pylablib sends it, Thorlabs' manual of the KDC101 | the counts per µm, which it does not tell; Stop, direction of z. Home it in Kinesis first |
| Thorlabs Elliptec ELL14 with a half-wave plate | pylablib, Micro-Manager | the angle with the least light. It turns once when pyRIS connects; pyRIS closes a shutter first, and without one does not connect it |
| Thorlabs K10CR1, or PRM1-Z8 at a KDC101 or TDC001, with a half-wave plate | Thorlabs' protocol as pylablib sends it | the same; after its power was off it turns to its zero, for up to a minute |
| Pockels cells with a Conoptics amplifier (302RM, 302A, 275, 25A), AOMs with a driver of AA Opto-Electronic, Gooch & Housego, IntraAction or Isomet, any other modulator on an analog output | the makers' data sheets | its input (50 Ω needs an amplifier), voltages with the least and the most light, [mirrors and modulator together on an oscilloscope](two-photon.md#imaging-laser-switched-together-with-the-mirrors) |
| Light modulators (SLM) for holographic stimulation: Meadowlark on PCIe, Hamamatsu X15213, HOLOEYE PLUTO-2.1, any that is a screen of the PC | the makers' data sheets; the meaning of the library calls from slmsuite (MIT) | with the laser blocked: how long a pattern takes; with a power meter: the light is in the spots, not in the zero order; [the steps before the first use](two-photon.md#many-targets-at-once-with-a-light-modulator) |
| Light Conversion CRONUS-3P, and the attenuator in it | the maker's Python package lightcon and the manual of Light Composer | serial number and output, [and more](three-photon.md#first-light) |
| Coherent Chameleon Discovery | Coherent's manual, ACQ4 | the form of its answers |
| Cobolt 06-MLD and 06-DPL (stimulation) | Cobolt's manual of the 12 V series, pycobolt, Cobolt's adapter for Micro-Manager | that it stays dark while it starts, how long the start takes |
| Omicron LuxX, LuxX+, PhoxX (stimulation) | data sheet of the LuxX+, Omicron's adapter for Micro-Manager, navigate; Omicron's list of commands is not public | the start, the enable input |
| Vortran Stradus (stimulation) | Vortran's manual and its note on modulation, vortran_laser, navigate | the start, its power reading while it is dark |

- **Two-photon lasers with a second beam** (Discovery, Spectra-Physics InSight): pyRIS does not open the second beam. The page Devices says when it is open, and it is closed with the program.
- **Two-photon lasers of one wavelength, and any other without a driver** (Coherent Axon, Spark ALCOR, Toptica FemtoFiber ultra, Fidelity, Monaco): choose *Laser of
  one wavelength, or run by hand*. The laser is switched on at the laser; pyRIS needs its wavelength. With a shutter in its beam on a digital output (`imaging_laser.shutter_line`)
  pyRIS opens and closes that one. Without it the shutter is moved by hand, pyRIS says everywhere that it cannot see it, and the microscope should have a shutter of its own
  (`scanner.shutter_line`). If the wavelength is changed at the laser, choose *Laser run by hand*: it is then entered on the page Imaging before the
  recording, and until then the files say that it is not known. The panel *Laser and detectors* shows whether the shutter of the microscope is open. A modulator inside the laser is the device *Acousto-optic modulator*: enter its voltage with the least and the
  most light, for Axon TPC and ALCOR XSight between 0 and 5 V.
- **Lasers for three photons**: see [Three-photon imaging](three-photon.md). pyRIS tunes the CRONUS-3P; Opera-F, ORPHEUS-F, Spirit-NOPA and White Dwarf are run by hand.
- **Fine z on a controller of its own**: enter it and its port in *Settings*, *Stage*. Both controllers then work as one stage, and *Stop* goes to both. It is offered with the stages on a COM port, not with the MCM5000.
- **Dispersion compensation** (DeepSee of the InSight and the Mai Tai, Chameleon Vision, Discovery, CRONUS-3P) stays as it is set in the maker's program, unless "Set its
  dispersion compensation in pyRIS" is ticked in Settings, Imaging laser. Then the Laser panel shows it, within the limits that the laser gives for its wavelength.
  A Chameleon can follow its own curve again; a DeepSee goes to the value of its own table whenever the wavelength changes.
- **Stimulation lasers that the board switches** (Cobolt 06, Omicron, Stradus): *Settings*, *Laser*, *Light follows* says at which input of the laser the TTL line is plugged in, and *Power is
  set by* whether the laser itself or an analog voltage of the board makes the power. Before each use pyRIS sets the laser to that input and reads it back. Then it switches the
  emission on while its line is low, and looks at the laser's own power reading: if there is light, the cable is at another input or at none, and the laser goes off again.
  - *Cobolt 06*: input of 2 kΩ. The older 06-DPL (5 V) is refused, because its modulated light can only be set as a current in mA: set it in Cobolt's program and take *Laser with TTL only*.
    Faster modulation by the current is not offered, because the power is then not known.
  - *Omicron*: the *digital* input takes 25 mA (200 Ω), more than many boards give; the *enable* input takes 2.5 mA, is dark between the pulses and lets the laser hold its power. A LuxX without
    a plus may have no digital input.
  - *Stradus*: its digital input has 50 Ω, so a line driver has to stand between the board and the laser. It takes whole mW only. Its light can come 5 s after its command: pyRIS waits for it.
- **Lights with a TTL input** (CoolLED, Lumencor, Thorlabs DC2200, Prizmatix) need no driver: take *LED of another wavelength* and enter its line.
- **Not supported on purpose:** the older Sutter MP-285 controller. It can crash when its knob box is used while a computer talks to it (documentation of ACQ4).
- **Not supported yet:** micromanipulators of New Scale (MPM). A program can only move them through the maker's Pathfinder, and Ephys Link, which does that, takes a place as reached
  within 10 µm: too coarse for the small steps and the watch over them that keep a tip safe here. Move them in Pathfinder. And Thorlabs' MCM301, whose published
  protocol gives two different lengths for the message with the position.
- **Bits per pixel.** The Hamamatsu, Andor, pco and Photometrics cameras are read with 16 bit, the Kiralux, Basler and FLIR cameras with 12 (CS135MU: 10), unless
  [another mode](widefield.md#modes-of-the-camera) is chosen: a pixel with 12 bit is full at 4,095 counts, with 10 bit at 1,023. The live view, its warning and the
  `.wii` go by that (`sensor.bits` in the file of the camera). A camera that gives another number of bits is refused.
- **Thorlabs cameras** need a longer trigger pulse than pyRIS gives by itself: *Settings*, *Board*, *Camera trigger pulse*, 200 µs. pyRIS says so if it is too short.
- **Basler and FLIR cameras**: the trigger goes to their opto-isolated input (Basler *Line 1*, FLIR *Line 0*), the exposure output is the opto-isolated one (*Line 2*, *Line 1*). Through the
  USB cable fewer images per second fit with 12 bit than with 8; pyRIS refuses more than the camera says it can do. Other models need a file in `devices/`.
- **Kinetix with USB** transfers only 39 images per second at full frame (Kinetix22: 70), which pyRIS does not know: plan no more, or use a smaller region.
- **Thorlabs rotation mounts** have to appear as a COM port: Windows' Device Manager, the USB device, *Advanced*, *Load VCP*. Close Kinesis first.
- **Zero of the stage.** The controllers of ASI have a button for a new zero, and those of Scientifica may have one. As with the MCM5000, pyRIS then takes control only if the zero lies
  away from the allowed travel: see [the two-photon page](two-photon.md). At the MPC-200, the MCM3000, the KDC101, Zaber's stages, and those of PI
  (as long as their reference mode RON is 1), nobody can set a new zero by hand.

## Untested devices

A device that pyRIS has never been used with is called **untested**: in the lists where it is chosen, on the page Devices, in the checklist at the start and in the log file. This
does not mean that something is wrong with it. It means that nobody has seen yet that it does the right thing, so look at it the first time, with nothing in reach that could be damaged.

**Trying it.** On the page Devices, *Try untested devices…* opens a checklist for each untested device and its driver. It is there only if the setup uses one, not with simulated devices.

1. **Driver:** which packages and which program of the maker it needs, which version is installed, and whether the device answers.
2. **Before you go on:** what has to be true before anything moves, lights or gets a voltage, with the limits that are entered in *Settings*. The ticks go away after 15 minutes.
3. **Checks:** what to do in the ordinary pages, and what should happen. Say for each whether it works, and write down what you saw.

*Report…* makes an issue for GitHub from the checklist, in the same way as an [error report](window.md#reporting-an-error). You see and change the text first, and nothing is sent before you
press *Create* on GitHub. Please report too when everything works.

**Safeguards.** They hold on every page, also if the checklist is never opened:

| Device | At first | After the first checks have worked |
|---|---|---|
| Stage | moves of at most 10 µm or 1° | 100 µm or 5°, then 1,000 µm or 10° until Stop, the limits and the hand control are checked |
| Micromanipulator | moves inwards of at most 10 µm; the way out is always free | 100 µm, then 1,000 µm |
| Laser, also those of the photometry | 10 % of its highest power | the highest power in *Settings* |
| Two-photon laser power, also that of a second laser and of pulses with the imaging beam | 5 %; no z series that raises the power above it | the highest power in *Settings* |
| Light modulator for holograms | 10 % of the highest power of the stimulation laser | the highest power in *Settings* |

- The checklist itself moves, lights and switches nothing. It only has a Stop button.
- A check with a risk opens only when all checks above it are done, none has failed, everything is ticked, the device answers and nothing is recorded.
- If a check fails, the lowest limits hold again, and a failed check with a risk also stops the device.
- After a change of the driver, or of the lines and scales that are entered for it, all its checks are open again.
- A tour through several places needs a stage without these limits.

The answers are kept on this computer, in `data/first_use/`.

**When everything works,** write `tried: true` in its file in `devices/` and open a pull request that says what was checked, with the number of the report. It then is no longer called
untested, on all setups, and the limits of the table are gone.

## Adding a device

- **Known maker:** copy a file in `devices/` and change it.
- **New maker:**
  1. Write one file in `src/pyris/drivers/<kind>/`, with a class that has its own `driver` name and the methods of `engine/camera.py`,
     `engine/board.py` or `engine/laser.py`.
  2. List in its `wiring` what only the person at the setup can know: lines, ports, serial numbers (`Wire` in `engine/device.py`). A line that
     nobody has entered is an empty text, and the driver must not use it.
  3. Add its file in `devices/`, with its [details and limits](#details-and-limits-of-a-device). Nothing else has to be changed, unless the driver needs a Python package.
  4. If it does, add an extra of its own in `pyproject.toml`, named `<kind>-<maker or model>` with the kind as its folder in `drivers/`, such as
     `camera-pco`. Never widen the extra of another maker. Add it to the tables in `README.md` and under [Installing and starting](#installing-and-starting).
  5. Look at the checks of its kind in `src/pyris/drivers/checks.yaml`. Under `drivers` there, add which program of the maker it needs and what is special about it.
     A new kind of device gets a few general checks until it has its own. Whatever moves, lights or drives something needs `before`, `risk` and, where a large value does damage, `most`.
- **Only a line, without a program of its own** (an LED, a sensor on an analog input): a file in `devices/` with `kind: led` or `kind: signal` and
  an `entry`, which a setup gets in this list of its `rig.yaml`.

What the lab has, and what of it is in `devices/`: [Hardware of the lab](lab-hardware.md). The NI cards one by one, with what is still to be looked up: [NI DAQ cards](ni-cards.md).

**Two-photon scan heads:** the scanner says which mirrors it has (`scan.mirrors` in its file), and the digitizer has to fit it. See
[Scan mirrors](two-photon.md#scan-mirrors).

In each file, `what` says in one sentence what the device is for, and `tried: true` that pyRIS has been used with a real one. Without it the device is called
[untested](#untested-devices).

### Details and limits of a device

Who puts a setup together sees them on hover in the lists, below the choice, and all of them with *Details*. They stand in the file of the device:

```yaml
details:
  Connection: "USB 3"
limits:
  - "It has no trigger input: it runs at its own rate."
source: https://...
```

- `details`: name and value, from the maker's data sheet. What `settings` say already (pixels, shutter, wavelength, highest power) is shown by itself.
- `limits`: whole sentences, the most important one first: the first three are shown below the choice. What the device cannot do, and what pyRIS cannot do with it.
- `source`: the data sheet. Nothing is guessed: what is not known is left out.
- What has to be known before the device is plugged in is the `note` of its driver.

A device needs at least one detail or limit (`tests/test_device_details.py`).

**NI boards:** `drivers/ni_models.py` has the values of each model and, for each task (triggers, inputs, scanner, valves and so on), what a board needs for it.
After *Look on this computer* the page *Lines and ports* says for each board that is entered what it has and whether it fits. A model that is not in the
list is asked for its values; what it does not tell is never a reason to call it unfit. Nothing is refused because of it.

### What a device needs from the others

Shown in a window when the device is chosen, below it, and on the last page. Nothing is refused because of it. A new device brings its needs with it:

- **All devices of a kind:** `OF_KIND` in `drivers/needs.py`. A new kind needs an entry there, also if it is empty.
- **A driver:** `needs` of its class, a tuple of `Need` (`engine/device.py`): the words, a function that says whether it is met, the kind of device that would
  bring it, and for a harmless setting a `fix`, which a button enters. Without a `fix` it is only said: so for everything that can do damage by a wrong value.
- **One model:** `needs` in its file in `devices/`:

  ```yaml
  needs:
    - words: "A scanner with two galvos."
      kind: scanner
      any: [ni_galvos]  # devices or drivers; one of them is enough
  ```

- **An NI board:** choose its model below the device. Then its inputs, outputs, clocks and counters are compared with what all chosen devices together need of it
  (`drivers/ni_models.py`), and on the page with the lines the same is done with the boards that this computer has. The model is only for this comparison and is not saved.

What is compared, among others:

| Device | Needs |
|---|---|
| Two galvos | a value for each pixel at all outputs, and a sample for each pixel and detector |
| MEMS mirror | 256 pixels in a line, at the rate of the inputs, for all detectors |
| Resonant scanner | a value for each line; for light of the opto laser between the lines, clocked lines and two counters |
| Pockels cell or AOM of an uncaging laser | a value for each line, or for each pixel with two galvos, beside the galvos that aim it |
| Opto laser | its shortest pulse fits between two lines |
| Pockels cell for the imaging power | an output that the mirrors do not use. It is set by software, so any rate will do |
| Photon timing unit | a resonant scanner, detectors and a pulsed laser. Its pulse rate needs no check: pyRIS sets the divider |
| Patch clamp, recorded signals | the chosen rate for all signals at once |
| Lights in turn, sound, stimulation | the rate at which they are played |
| Rotary encoder | a counter that can read its two signals |

### The hardware of your lab

*Only hardware of this lab* in the window for a new setup offers

- every device that a setup of the lab names in its `rig.yaml`. A setup is the lab's if its computer has a private file in the lab-config that is filled in;
- every device in the list `devices` of `pyris/rigs/lab.yaml` there, for what is on the shelf, or what a setup only finds by itself (`auto`):

  ```yaml
  devices: [kinetix, ni-pcie-6363, obis-473]  # names of the files in devices/, without .yaml
  ```

- and what needs no further hardware: signals, and the other tasks of an NI board as soon as the lab has one.

**Devices and signals of your own:** put a file like those in `devices/` into `pyris/devices/` of the lab-config. It appears in all lists as if it were part of
pyRIS, for example a signal with the channel name that your analysis looks for. A file with the same name as one of pyRIS comes in its place. It can only use
drivers that pyRIS has. A file with a mistake is left out, and the start window says why.

**Rooms** of the setups are named in `pyris/rigs/lab.yaml`: `rooms: {rig5: Rig 5}`. **Brain regions** are files, too: see [widefield](widefield.md).

It is only a filter: a device that is chosen already stays. Without a lab-config, or if nothing is known, everything is shown. The list never goes into pyRIS
itself, which is public.

## Adding a setup

**In the start window:** choose the user, press Next, then New setup beside the list of setups.

1. Choose what it does (widefield, two-photon, ...), what else is on this computer ([several kinds in one setup](#several-kinds-in-one-setup)), a short
   name and a title.
2. Choose its devices. If one needs something that is not there yet, such as a scanner that fits the digitizer, a window says so, and where to choose it. It
   stands below the device until it is there. You can go on without it. *Only hardware of this lab* is ticked as long as the [lab-config says what the lab has](#the-hardware-of-your-lab); without the tick
   you see everything that pyRIS supports. What you do not know yet can stay open. For an LED that is not in the list, take LED of
   another wavelength and enter it. In the lists, hover over a device to read its details and limits; the most important limits also stand below what
   you chose, and *Details* opens all of them. A widefield setup can have up to eight [cameras on one optical path](widefield.md#three-or-more-cameras).
   Below the list pyRIS says which [computer](#the-computer) it recommends for them.
3. Enter the lines and ports that you know. Look on this computer lists its NI boards and COM ports; it opens and switches nothing.
   It also says what each NI board that you enter has, and whether it fits.
4. Save. The setup is in the list at once, with simulated devices.

- **Images are recorded [straight into NWB](files.md#images-straight-into-nwb)**, one file per channel with its settings inside. Settings, *Storage* switches it off.
- **Each recording also becomes one [NWB file](files.md#one-file-of-the-whole-recording)**, which programs of other laboratories can read. Settings, *General* switches it off.
- **A line that nobody has entered is empty** and pyRIS does not use it. It is never filled with a line of another setup.
- **The hardware is used** once everything needed is entered and somebody has ticked in Change setup that it was checked at the setup. After a
  change of a device or line it has to be ticked again.
- **Saved as** `rigs/<short name>/rig.yaml` and `TODO.md`, on this computer only. Commit the folder and open a pull request to give it to the lab.
- **The name of the computer** goes into the clone of the [private settings](#private-settings), never into the setup. Commit it there.
- **User profiles** made before a line was entered take it over, except where the user has set something else.
- Only setups made in this window can be changed there. pyRIS writes their `rig.yaml` anew, so comments in it are lost. To a setup written by hand,
  *Add equipment* in the same place adds devices; its own `rig.yaml` stays as it is.

**By hand:**

- **New setup:** make a folder in `rigs/` with `rig.yaml` and `TODO.md`. With `ready: false` it only runs simulated, so outputs whose wiring
  nobody has entered are never switched.
- **Several setups on one computer** (rig1-wf-1c-4x): make a folder for each in the setup's folder, `A/rig.yaml` and so on, that says only
  what is different: camera serial number, board, save folder. See
  [Several setups in one window](widefield.md#several-setups-in-one-window).

## Sharing setups with another lab

A lab that has, or wants, the same hardware can use your setups directly. In the start window, beside the list of setups, press *Share setups*, then
*Share setups with another lab*. The same window opens with *Share with another lab* in *Choose lab-config*.

1. Tick all setups, a room, or a single setup. A setup goes with all its machines. Those that your lab has entered are ticked.
2. Read *In the file*, which shows the whole text, and *Stays here*. If the name of your lab or another word should not be in it, enter it below the list.
3. *Save as zip* writes the file. pyRIS sends nothing.

| In the file | Stays here |
|---|---|
| devices, how they are wired, NI boards and lines | names of computers, users and servers, addresses, folders |
| which machine has which module | COM ports, serial numbers, device files such as bitfiles |
| cameras, lights, channels, start values, most limits | what was measured at your devices: laser power, ball, piezo, stage limits, limits of a stimulator |
| filters and dyes of the Optics page | notes, comments, `TODO.md`, stimulation scripts, imported spectra |
| with all setups: your device list and file formats in `lab.yaml` | everything else in lab-config, its admins and keys, user profiles |

A new group of settings stays here until pyRIS says that it may be shared. What a user changed only in a profile is not in the file. Free texts, such as the name of an LED, are
shared, so look through them.

**In the other lab:** *Share setups*, *Import setups from another lab*. Give each setup a name and a room, or untick it.

**Without a file:** if your lab has the hardware of a setup that is in the list already, such as one that came with pyRIS, choose it, then *Share setups*,
*Use this setup for your lab*. You get a setup of your own with the same devices and wiring. The setup it came from stays as it is.

In both ways *To enter here* lists what only your lab knows: the names of the computers, folders, COM ports, serial numbers, and what has to be measured at your devices.

- Each becomes a new setup. None that is there is changed, and nothing goes into lab-config unless the box for the device list is ticked.
- They run with simulated devices until the lab has entered its own ports in *Change setup* and confirmed the wiring there. `TODO.md` in the folder of the setup lists what is missing.
  A setup with several units (A to D) is changed by hand in its `rig.yaml`.
- A limit in the file counts only if it is stricter than that of a new setup.
- Computer names, folders and serial numbers go into the [private settings](#private-settings) of that lab, as for every setup.
- Both labs need a pyRIS that has this function. Settings or devices that the pyRIS there does not know are left out, and the window says which.

## Several kinds in one setup

Any kinds can be combined under *Also on this computer*, when a setup is made or later, when new equipment comes. Each kind has its own devices, lines,
settings and `TODO.md`, in a folder of its own inside that of the setup. There are two ways in which a further kind goes with the setup, and pyRIS chooses:

| Further kind | Where it is | Recordings |
|---|---|---|
| Patch clamp, EEG and other electrodes, one or more behaviour cameras, VR, VR controller, one auxiliary recorder | a page in the window of the imaging (without imaging: of the auxiliary recorder) | with those of the imaging, same stack ID |
| Patch clamp, EEG, other electrodes, several of them **without imaging** | windows beside each other, in one window | with those of the first one, same stack ID |
| A second kind of imaging, and whatever else has no window to be a page of | beside it, in the same window, with a page of its own | its own, with its own stack IDs |

For two kinds of imaging you say whether they share the optical path:

- **Shared** (widefield and two-photon through one objective): only one of them can be active. While one is in live view or recording, or has a light or a
  PMT switched on, pyRIS refuses to start the other one and says why. This holds for a start by a trigger too. The PMTs have to be switched off before the
  widefield can start, because its light can destroy them. Switching off is always possible.
- **Separate:** both can record at the same time. *Record* on the page *Overview* starts everything that is ticked, one after the other; there is no
  common clock. Each recording has its own stack ID. If one of them cannot start, for example because the disk is too full for both, the others go on.

What to know:

- Two kinds cannot have the same line, port or camera. The same NI board for two kinds is possible only if they use different parts of it (analog
  inputs, analog outputs, digital lines). pyRIS warns, and it has not been tried.
- **Which imaging a page records along with:** with several kinds of imaging, the patch clamp, electrodes, behaviour camera and auxiliary recorder of the
  setup each have a choice beside their buttons: *Follows either imaging* (the usual one), or one of them only. They start with it, stop with it and take its
  stack ID. If both imagings record at the same time, a page stays with the one that began first until that ends. The choice is kept in the profile.
- **The cable for it:** the start trigger of each imaging that a page follows has to reach *pyRIS start trigger in* of its board. Two outputs must not simply be
  joined at one input: use an OR gate, or follow the one whose cable is there. If the signal is missing, the page of the ephys says that it is not recorded.
- A program that listens on another computer follows both kinds of imaging on a shared path, and only the first one on separate paths.
- **Without imaging,** for example EEG with deep electrodes and a patch clamp: the kind that the setup was made as is the Main, the others are Aux computers. Its *Record* starts
  all, and all files have the same stack ID. Each board has an ending of its own for its files (`_EEG`, `_LFP`, `_patch`; `_LFP2` for a second one of a kind). Real boards need
  the cable from *pyRIS start trigger out* of the Main to *pyRIS start trigger in* of each Aux computer. In the window of a board you can also let it record by itself.
- A kind whose lines are not checked stays closed while the others use their hardware.
- **The same kind twice,** such as two widefield microscopes: *Add a second one* below the list, up to nine of a kind, each with a name, devices, lines and
  settings of its own. Two that use the same model of camera need the serial numbers, or pyRIS does not use their hardware: nothing else tells the cameras
  apart. A second patch clamp is one more board on the page Electrophysiology; a second behaviour camera is one more tab on the page
  [Behaviour camera](behaviour-camera.md#several-cameras); a second auxiliary recorder has a window beside the others and waits for its start trigger by itself. The VR has no second one, because its page has all screens.

## The computer

While you choose the devices of a new setup, *Recommended computer* shows processor, memory and disk for them, and beside it what this computer has.
It only informs: nothing is refused. It is also written into the `TODO.md` of the setup.

| Setup | Processor | Memory | Disk for recordings | One hour at full speed |
|---|---|---|---|---|
| one pco.edge 4.2 | 8 cores | 64 GB | NVMe SSD, 4 TB, 1.0 GB/s | 3.0 TB |
| two pco.edge 4.2 | 8 cores | 128 GB | NVMe SSD, 8 TB, 2.0 GB/s | 6.0 TB |
| one pco.panda 4.2 | 8 cores | 64 GB | NVMe SSD, 2 TB, 0.4 GB/s | 1.2 TB |
| one Prime 95B | 8 cores | 32 GB | SSD, 1 TB | 0.4 TB |
| two-photon | 8 cores | 32 GB | SSD, 1 TB | 0.3 TB |
| fibre photometry with a camera, electrophysiology, behaviour camera, virtual reality | 8 cores | 32 GB | SSD, 1 TB | up to 0.14 TB |
| auxiliary recorder, VR controller, photometry with a detector | 4 cores | 32 GB | SSD, 1 TB | below 1 GB |

- **For one setup alone.** If several run on the same computer, add up the disk speed and the memory beyond 16 GB.
- **Computed** from the size and the shortest frame time of the devices: the data rate, at full speed and full size, and with it the disk (20 % faster than the
  data, room for an hour). Smaller regions and lower rates need less.
- **Memory:** 16 GB for Windows and pyRIS, and twice what can wait in memory: up to 2000 images in the driver of a pco camera (1 GB for a Photometrics
  camera) and 4 GB for the disk, for each camera. At least 32 GB. The 16 GB, the factor of two and the 32 GB are estimates.
- **Processor:** an estimate. Measured, with simulated devices: 4 processors were enough for two cameras (170 MB/s) and 40 channels of EEG with a closed
  loop, see [Electrophysiology](ephys.md).
- **What the makers ask for:** pco an Intel Core i7 and more than 8 GB ([pco.edge](https://www.excelitas.com/file-download/download/public/102439?filename=pco_edge_3_1__4_2__4_2_LT_and_5_5_User_Manual.pdf),
  [pco.panda](https://www.excelitas.com/sites/default/files/assets/product/document/26662.pdf)); Photometrics 4 to 6 cores or more at 3 GHz, 64 GB in its two examples
  and an NVMe SSD of its own for the images
  ([list](https://www.teledynevisionsolutions.com/support/support-center/technical-guidance/photometrics/recommended-pc-specifications/)); Open Ephys
  4 cores at 3 GHz for 32 channels, 1 GB per 32 channels and an SSD ([list](https://open-ephys.github.io/acq-board-docs/User-Manual/Hardware-requirements.html)).
- **Disk speed:** many SSDs slow down after a minute of writing. What counts is the *sustained* write speed. pyRIS does not measure that of this computer.
  A disk for each camera also works. See [Disk speed](widefield.md#disk-speed).
- **Not included:** a graphics card, and free slots for frame grabber and NI boards.

The rules are in `engine/computer.py`.
