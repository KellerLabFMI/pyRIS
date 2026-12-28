# The setups that come with pyRIS

These are the setups of the Keller lab, where pyRIS is written. They are in a folder of their own, [keller-lab-setups](../keller-lab-setups/README.md).

**On any other computer they are examples:** choose one in the start window, and it opens with simulated devices. The setups that you make yourself are in the folder `rigs/`.

> **None of them has recorded with real hardware yet.** What is still open at each is in its list.

Looking for something else?

| | |
|---|---|
| Install pyRIS | [Installing](installing.md) |
| Make a setup from your own hardware | [Your own setup](new-setup.md) |
| Begin with one of these, or with that of another lab | [Share setups](sharing-setups.md) |
| What is supported, untested devices | [Devices](devices.md) |
| Main and Listeners | [Several computers](several-computers.md) |
| Names of computers, folders on a server | [Private settings](lab-config.md) |
| Write a driver or a setup by hand | [For developers](developing.md) |
| What hardware the lab has | [Hardware of the lab](lab-hardware.md), [NI cards](ni-cards.md) |

## The setups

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
| rig2-wf-1c, part eeg | EEG on Listener 1 of rig2-wf-1c, Open Ephys acquisition board, sync pulse from an NI board | Ephys | simulated only, start trigger to be checked | [list](../keller-lab-setups/rigs/rig2-wf-1c/eeg/TODO.md) |
| rig2-wf-1c-aux | Listener 1 beside rig2-wf-1c: auxiliary inputs, NI board; the EEG is a page of it | auxiliary recorder | simulated only, inputs to be entered | [list](../keller-lab-setups/rigs/rig2-wf-1c-aux/TODO.md) |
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
