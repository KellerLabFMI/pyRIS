# NI DAQ cards: to-do list for a catalogue

Every NI card that the setups use, for a catalogue with the limits of each. A card is ticked when its model was read on its computer and its limits are in
[Limits](#limits).

**Where the entries come from:** the `rig.yaml` files, and the settings files of the LabVIEW programs (read on 24 December 2026). A settings file can name a card that is
no longer there. "At least" follows from the terminals that are in use, so a model with less cannot be right.

**On each computer, once:** open NI MAX, *Devices and Interfaces*. It shows name and model of every card, for example `NI PCIe-6321 "Dev1"`. Write down

- the model, exactly (PCI, PCIe, PXIe or USB, and the number); the limits follow from it,
- the name (Dev1, Dev2 ...). Names are given by each computer: Dev1 of two computers are two cards,
- cards that are not on this list, and those on this list that are not there,
- the connector block (BNC-2090A, SCB-68 ...), which can have fewer sockets than the card has lines.

Serial numbers and names of computers do not belong here: this repository is public.

## Rig 1

**rig1-wf-2c, imaging computer** ([list](../keller-lab-setups/rigs/rig1-wf-2c/TODO.md))

- [x] **Dev1: PCIe-6363**, seen in NI MAX on 26 December 2026. Start signal, LEDs and camera triggers. It can do all that pyRIS needs here
- [x] **Dev2: PCIe-6363**, with a red mark in NI MAX: usually a card that is entered but not found. pyRIS does not use it; the LabVIEW settings name its PFI1 as the source of a
      trigger. Is the card still in the computer?

**rig1-wf-2c, auxiliary computer** ([VR controller](../keller-lab-setups/rigs/rig1-wf-2c-aux/vrcontrol/TODO.md))

Seen in NI MAX on 26 December 2026.

- [x] **Dev1: PCIe-6363**. Auxiliary recorder, outputs of the VR controller, ECT trigger. All of them fit: 32 analog inputs, 4 analog outputs, 32 lines on port0
- [x] **Dev2: USB-6001**. Not in the LabVIEW settings: what is it for?

**rig1-wf-1c-4x**, two cards on USB for each setup ([cameras](../keller-lab-setups/rigs/rig1-wf-1c-4x/TODO.md), [VR controllers](../keller-lab-setups/rigs/rig1-wf-1c-4x/vrcontrol/TODO.md)).
Dev1, 3, 5, 7: LED, start signal, rotary encoder, perturbation and visual flow. Dev2, 4, 6, 8: running, and the inputs of the recorder. All eight are in one computer,
seen in NI MAX on 26 December 2026. They have no clock for digital lines, so one LED that stays on is possible, but not two in turn (pull request 453). There is also a simulated card,
SimDev1, which stands for no hardware.

- [x] **Dev1: USB-6001** (A)
- [x] **Dev2: USB-6001** (A)
- [x] **Dev3: USB-6001** (B)
- [x] **Dev4: USB-6001** (B)
- [x] **Dev5: USB-6001** (C)
- [x] **Dev6: USB-6001** (C)
- [x] **Dev7: USB-6001** (D)
- [x] **Dev8: USB-6001** (D)

**rig1-wf-optostim** ([imaging](../keller-lab-setups/rigs/rig1-wf-optostim/TODO.md), [photometry](../keller-lab-setups/rigs/rig1-wf-optostim/photometry/TODO.md), [VR controller](../keller-lab-setups/rigs/rig1-wf-optostim/vrcontrol/TODO.md))

All in one computer, seen in NI MAX on 26 December 2026. There is no Dev5.

- [x] **Dev1: USB-6001**. Not in the LabVIEW settings: what is it for?
- [x] **Dev2: USB-6001**. Galvos, rotary encoder
- [x] **Dev3: USB-6001**. Power and trigger of the opto laser
- [x] **Dev4: USB-6211**. The lasers 405 and 561 nm of the photometry; its two analog outputs have a clock, as they need
- [x] **Dev6: PCIe-6363**. LED, start signal, eye cameras, outputs of the VR controller
- [ ] The card that records the detector and the signals of the animal: which one is it?

## Rig 2

**rig2-2p, imaging computer** ([list](../keller-lab-setups/rigs/rig2-2p/TODO.md))

Seen in NI MAX on 26 December 2026: the names do not fit to those of the settings file of 2020, which `rig.yaml` has. See the list.

- [x] **Dev1: PCIe-6363**. Not in the settings. Most likely the scanner's card: it can do what that needs (4 analog outputs, 17 lines on port0, 3 counters), and both connector panels
      of the scanner have the label *2PI Dev1*
- [x] **Dev2: USB-6001**. The settings have the y galvo, resonant scanner, piezo, shutter and monitor flicker on Dev2, which this model cannot do
- [x] **Dev3: USB-6001**, with a red mark: usually a card that is entered but not found. The settings have gain and power of the PMTs on Dev3
- [ ] Chassis PXIe-1073: which modules are in it, and what are their names? In NI MAX unfold `PXIChassis1`

**rig2-2p, auxiliary computer** ([VR controller](../keller-lab-setups/rigs/rig2-2p-aux/TODO.md))

Seen in NI MAX on 26 December 2026.

- [x] **Dev1: PCIe-6363**. Outputs of the VR controller, air puff, reward, eye cameras
- [x] **Dev2: PCIe-6321**. Opto lasers on ao0 and ao1. The settings also have the rotation on its ao3, which this model does not have
- Dev4 (opto trigger) and Dev5 (reset of the virtual reality) are in the settings, but not in the computer

**rig2-wf-1c, imaging computer** ([list](../keller-lab-setups/rigs/rig2-wf-1c/TODO.md))

Seen in NI MAX on 26 December 2026.

- [x] **Dev3: USB-6009**. Start signal, and one LED that stays on (pull request 453). Its digital lines have no clock, so it cannot switch LEDs with the frames: the card of the auxiliary computer does that
- [x] **Dev1: USB-6002** and **Dev2: USB-6001**, both with a red mark: usually cards that are entered but not found. Not in the settings

**rig2-wf-1c, auxiliary computer** ([VR controller](../keller-lab-setups/rigs/rig2-wf-1c-aux/TODO.md))

Seen in NI MAX on 26 December 2026. There is also a simulated card, SimDev1, which stands for no hardware.

- [x] **Dev1: PCIe-6363**. Outputs of the VR controller, ECT, start signal, air puff, reward, and with its four counters the LEDs of the imaging computer (pull request 458). All of them fit
- [x] **Dev2: USB-6001**. Two digital lines for the EEG: sync and start
- [x] **Dev3: USB-6001**. Rotary encoder. Not the Dev3 of the imaging computer

## Rig 4

**rig4-2p, imaging computer** ([list](../keller-lab-setups/rigs/rig4-2p/TODO.md))

- [x] **Dev2: PXIe-6363**, read on the computer on 23 December 2026. y galvo, resonant scanner, piezo, shutter, monitor flicker
- [x] **PMTCrtl: USB-6001**, read on the computer on 23 December 2026. Gain and power of the PMTs

**Auxiliary computer** ([recorder](../keller-lab-setups/rigs/rig4-2p-aux/TODO.md), [VR controller](../keller-lab-setups/rigs/rig4-2p-aux/vrcontrol/TODO.md))

- [ ] **Dev1**, model not known. Outputs for place and direction in the virtual reality, gate of the perturbations. At least 4 analog outputs and 4 lines on port0
- [ ] **Dev2**, model not known. Auxiliary recorder, outputs of the VR controller, opto laser. At least 4 analog outputs, 10 lines on port0 and 2 counters
- [ ] A card for the patch clamp recordings, which are planned here: is there a free one? At least 7 analog inputs, 1 analog output and 1 counter

## Rig 8

- [ ] **rig8-fiber: PCIe-6321** with a BNC-2090A. The model is entered in its `rig.yaml`; the name (Dev1?) was not read on the computer ([list](../keller-lab-setups/rigs/rig8-fiber/TODO.md))
- [ ] **rig8-wf-2c** (planned), model and name not known ([list](../keller-lab-setups/rigs/rig8-wf-2c/TODO.md))

## Cards whose computer is not known

- [ ] **6738** for sound, with the amplifier TDT SA1. The LabVIEW programs call it NI PCI-6738 and name `Dev4/ao14`. NI sells this number as PCIe-6738 and PXIe-6738: which one is it, and
      in which computer? Not in those of rig1-wf-2c (imaging), rig1-wf-1c-4x, rig1-wf-optostim and rig2-2p that were looked at on 26 December 2026,
      unless it is in the chassis of rig2-2p

## Computers without a setup in pyRIS

They have settings files in the LabVIEW programs. First decide which of them belong into the catalogue; those that are no longer in use are left out.

- [ ] Two computers for behaviour, rig 1: Dev1, Dev2
- [ ] Two computers for behaviour, rig 2: Dev1, Dev2
- [ ] A third one for behaviour, rig 2 (its file says discontinued): Dev1 to Dev4
- [ ] Maze: Dev1 to Dev3
- [ ] Patch clamp, rig 2: Dev1, Dev2, Dev4
- [ ] Rig 3, imaging and auxiliary computer: Dev1 and Dev2, and Dev2

## Limits

From NI's data sheets, for the models that are known so far. Rates are for the card alone, without what the computer or a USB cable takes away.

| | PXIe-6363, PCIe-6363 | PCIe-6321 | USB-6211 | USB-6001 | USB-6009 | PCIe-6738 |
|---|---|---|---|---|---|---|
| Analog inputs, single-ended / differential | 32 / 16 | 16 / 8 | 16 / 8 | 8 / 4 | 8 / 4 | none |
| Highest input rate, one channel | 2 MS/s | 250 kS/s | 250 kS/s | 20 kS/s | 48 kS/s | |
| Highest input rate, all channels together | 1 MS/s | 250 kS/s | 250 kS/s | 20 kS/s | 48 kS/s | |
| Analog outputs | 4 | 2 | 2 | 2 | 2, 0 to 5 V | 32 |
| Highest output rate, one channel | 2.86 MS/s | 900 kS/s | 250 kS/s | 5 kS/s | 150 per second, by software | 1 MS/s |
| Highest output rate for each, all channels | 1.25 MS/s | 840 kS/s | 250 kS/s | 5 kS/s | 150 per second, by software | 350 kS/s |
| Digital lines, all | 48 | 24 | 4 inputs, 4 outputs | 13 | 12 | 10 |
| Of these from a hardware clock | port0/line0 to 31, 10 MHz | port0/line0 to 7, 1 MHz | none, by software only | none, by software only | none, by software only | port0/line0 and 1, 10 MHz |
| Counters | 4 | 4 | 2 | 1, counts edges only | 1, counts edges only | 4 |
| Data sheet | [NI, PXIe](https://ni.com/docs/en-US/bundle/pxie-6363-specs), [NI, PCIe](https://www.ni.com/docs/en-US/bundle/pcie-6363-specs/page/specs.html) | [NI, copy](https://apexwaves.com/pdf/manuals/781044-01/PCIe-6321-Specifications.pdf) | [NI](https://www.ni.com/docs/en-US/bundle/usb-6211-specs/page/specs.html) | [NI](https://download.ni.com/support/manuals/374369a_0112.pdf) | [NI, copy](https://people.ece.cornell.edu/land/courses/ece5030/labs/s2014/NI6008manual.pdf) | [NI](https://ni.com/docs/en-US/bundle/pcie-6738-specs/page/specs.html) |

With several inputs the rate of each is the rate for all channels together divided by their number: 10 inputs of a PXIe-6363 give 100 kS/s each, of a PCIe-6321 25 kS/s,
and the 7 inputs of the recorder on a USB-6001 2.8 kS/s.

## When the models are known

- [ ] Limits of each new model into the table above
- [ ] One file for each model in `devices/`, so that a new setup can choose the card with its limits. So far only `devices/ni-pcie-6363.yaml`; the others share `devices/ni-board.yaml` and its relatives
- [ ] The model into the `rig.yaml` or `TODO.md` of its setup
- [ ] Cards that cannot do what their setup needs (port0 from a hardware clock, enough analog outputs): an entry in the `TODO.md` of that setup

The FPGA modules of rig2-2p (PXIe-7965R) and rig4-2p (PXIe-7975R), each with an NI 5772, are digitizers and not DAQ cards: `devices/ni5772-*.yaml`.
