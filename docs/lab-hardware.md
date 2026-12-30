# Hardware of the lab

What was found in the lab's LabVIEW programs (aux-code, revision 687, with its settings files; Iris, revision 289), in its other repositories and in the
methods of its papers, read on 24 December 2026. LabVIEW sources can be old or wrong: **nothing here was checked on a setup.** What has to be checked is in the
`TODO.md` of each setup.

**On this page:** [In pyRIS](#in-pyris) · [Running sensor of each setup](#running-sensor-of-each-setup) · [Not in pyRIS](#not-in-pyris)

## In pyRIS

Each device is a file in `devices/`, which a setup names in its `rig.yaml` ([Setups and devices](setups-and-devices.md)). None of the new ones has been used
with the real device yet.

| Device | File | Found at | Notes |
|---|---|---|---|
| Optical mouse at the ball | `usb-mouse` | rig4-2p, rig2-2p, rig1-wf-2c | [calibrated](auxiliary-and-vr.md#calibrating-the-ball) by turning the ball |
| Rotary encoder at the ball | `rotary-encoder` | rig1-wf-optostim, rig1-wf-1c-4x, rig2-wf-1c | speed as a voltage; calibrated in the same way |
| Cobolt 561 nm laser | `cobolt-561` | rig1-wf-2c and rig2-wf-1c, earlier | power over a COM port; its TTL line moves a physical shutter, whose opening and closing time has to be entered |
| Coherent OBIS 405 and 561 nm | `obis-405`, `obis-561` | rig1-wf-optostim, fibre photometry | 405 nm also for photoconversion |
| Detector Newport 2151 | `signal-photometry-detector` | rig1-wf-optostim, fibre photometry | with the two lasers in turn: [Fibre photometry with a detector](photometry.md) |
| Coherent Chameleon | `chameleon` | papers; setup not known | two-photon laser |
| LED 595 nm | `led-595` | papers | Prizmatix, also as control light |
| Camera at the eye, face or body | `camera-ni-max` | settings files of four setups; which camera is where is not known | [Behaviour camera](behaviour-camera.md) |
| Signals of the auxiliary recorder | `signal-*` | settings files of all setups | 37 signals with the names that the analysis looks for: running, lick, air puff, reward, photodiode, ECT, TMS, EEG and others |

Cameras, boards, scanners, PMTs, stage, power control and the other lasers and LEDs were there before. The NI cards have a list of their own: [NI DAQ cards](ni-cards.md).

## Running sensor of each setup

| Setup | Sensor | VR controller in pyRIS |
|---|---|---|
| rig4-2p | optical mouse | [the VR controller of rig4-2p-aux](../keller-lab-setups/rigs/rig4-2p-aux/vrcontrol/TODO.md) |
| rig2-2p | optical mouse | [rig2-2p-aux](../keller-lab-setups/rigs/rig2-2p-aux/TODO.md) |
| rig2-wf-1c | rotary encoder | [the VR controller of rig2-wf-1c-aux](../keller-lab-setups/rigs/rig2-wf-1c-aux/vrcontrol/TODO.md) |
| rig1-wf-2c | optical mouse | [the VR controller of rig1-wf-2c-aux](../keller-lab-setups/rigs/rig1-wf-2c-aux/vrcontrol/TODO.md) |
| rig1-wf-optostim | rotary encoder | [its part vrcontrol](../keller-lab-setups/rigs/rig1-wf-optostim/vrcontrol/TODO.md) |
| rig1-wf-1c-4x | four rotary encoders | [its part vrcontrol](../keller-lab-setups/rigs/rig1-wf-1c-4x/vrcontrol/TODO.md), four independent ones |

## Not in pyRIS

| Hardware | Why not |
|---|---|
| Reward valve, air puffer, sham light | a digital line each, given at set times: a module of one's own on the planned Stim page (#124). Their signals are in `devices/` |
| Lick detector, photodiode, Hall sensor | only recorded: signals of the auxiliary recorder |
| Patch clamp amplifier, manipulator, Open Ephys, XDAQ | in work (#117, #120) |
| Arduino that switches the LEDs | its lines move to the NI board (`TODO.md` of rig1-wf-2c) |
| Loudspeaker (Tucker-Davis SA1 and MF1, NI PCI-6738) | pyRIS plays no sounds |
| Open field and maze: miniscope, commutator, cameras | no setup here has them. A new one can: [Miniscope](miniscope.md) |
| Open field and maze: rotation stage, pellet feeder, beam breaks, doors | they are no setups in pyRIS |
| Older devices of Iris (piezo on a serial port, Newport stage) | not in the settings files of today's setups |
