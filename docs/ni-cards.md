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

**rig1-wf-2c, imaging computer** ([list](../rigs/rig1-wf-2c/TODO.md))

- [ ] **Dev1**, model not known. Start signal, LEDs and camera triggers. At least 8 lines on port0, played from a hardware clock
- [ ] **Dev2**, model not known. Only its PFI1 is named, as the source of a trigger. Is it still in use?

**rig1-wf-2c, auxiliary computer** ([VR controller](../rigs/rig1-wf-2c-vrcontrol/TODO.md))

- [ ] **Dev1**, model not known. Auxiliary recorder, outputs of the VR controller, ECT trigger. At least 4 analog outputs and 16 lines on port0

**rig1-wf-1c-4x**, two cards for each setup, those of the cameras on USB ([cameras](../rigs/rig1-wf-1c-4x/TODO.md), [VR controllers](../rigs/rig1-wf-1c-4x-vrcontrol/TODO.md)).
Dev1, 3, 5, 7: LED, start signal, rotary encoder, perturbation and visual flow; at least 1 analog input and 2 analog outputs, port0 from a hardware clock. Dev2, 4, 6, 8: running, and the
inputs of the recorder; at least 7 analog inputs and 2 analog outputs.

- [ ] **Dev1** (A), model not known
- [ ] **Dev2** (A), model not known
- [ ] **Dev3** (B), model not known
- [ ] **Dev4** (B), model not known
- [ ] **Dev5** (C), model not known
- [ ] **Dev6** (C), model not known
- [ ] **Dev7** (D), model not known
- [ ] **Dev8** (D), model not known

**rig1-wf-optostim** ([imaging](../rigs/rig1-wf-optostim/TODO.md), [photometry](../rigs/rig1-wf-optostim-photometry/TODO.md), [VR controller](../rigs/rig1-wf-optostim-vrcontrol/TODO.md))

- [ ] **Dev2**, model not known. Galvos, rotary encoder. At least 2 analog outputs and 1 analog input
- [ ] **Dev3**, model not known. Power and trigger of the opto laser. At least 2 analog outputs and 1 analog input
- [ ] **Dev4**, model not known. The lasers 405 and 561 nm of the photometry. At least 2 analog outputs, played from a hardware clock
- [ ] **Dev6**, model not known. LED, start signal, eye cameras, outputs of the VR controller. At least 4 analog outputs and 10 lines on port0
- [ ] The card that records the detector and the signals of the animal: which one is it?

## Rig 2

**rig2-2p, imaging computer** ([list](../rigs/rig2-2p/TODO.md))

- [ ] **Dev2**, model not known. y galvo, resonant scanner, piezo, shutter, monitor flicker. At least 4 analog outputs, 17 lines on port0 and 3 counters
- [ ] **Dev3**, model not known. Gain and power of the PMTs. At least 2 analog outputs and 2 digital lines; set by software

**rig2-2p, auxiliary computer** ([VR controller](../rigs/rig2-2p-vrcontrol/TODO.md))

- [ ] **Dev1**, model not known. Outputs of the VR controller, air puff, reward, eye cameras. At least 4 analog outputs and 17 lines on port0
- [ ] **Dev2**, model not known. Opto lasers and rotation. At least 4 analog outputs
- [ ] **Dev4**, model not known. Reads the opto trigger. At least 1 analog input
- [ ] **Dev5**, model not known. One digital line, reset of the virtual reality

**rig2-wf-1c, imaging computer** ([list](../rigs/rig2-wf-1c/TODO.md))

- [ ] **Dev3**, model not known. LEDs, start signal, exposure of the camera. At least 4 lines on port0, played from a hardware clock

**rig2-wf-1c, auxiliary computer** ([VR controller](../rigs/rig2-wf-1c-vrcontrol/TODO.md))

- [ ] **Dev1**, model not known. Outputs of the VR controller, ECT, start signal, air puff, reward. At least 4 analog outputs, 16 lines on port0 and 2 counters
- [ ] **Dev2**, model not known. Two digital lines for the EEG: sync and start
- [ ] **Dev3**, model not known. Rotary encoder. At least 1 analog input. Not the Dev3 of the imaging computer

## Rig 4

**rig4-2p, imaging computer** ([list](../rigs/rig4-2p/TODO.md))

- [x] **Dev2: PXIe-6363**, read on the computer on 23 December 2026. y galvo, resonant scanner, piezo, shutter, monitor flicker
- [x] **PMTCrtl: USB-6001**, read on the computer on 23 December 2026. Gain and power of the PMTs

**Auxiliary computer** ([recorder](../rigs/rig4-aux/TODO.md), [VR controller](../rigs/rig4-vrcontrol/TODO.md))

- [ ] **Dev1**, model not known. Outputs for place and direction in the virtual reality, gate of the perturbations. At least 4 analog outputs and 4 lines on port0
- [ ] **Dev2**, model not known. Auxiliary recorder, outputs of the VR controller, opto laser. At least 4 analog outputs, 10 lines on port0 and 2 counters
- [ ] A card for the patch clamp recordings, which are planned here: is there a free one? At least 7 analog inputs, 1 analog output and 1 counter

## Rig 8

- [ ] **rig8-fiber: PCIe-6321** with a BNC-2090A. The model is entered in its `rig.yaml`; the name (Dev1?) was not read on the computer ([list](../rigs/rig8-fiber/TODO.md))
- [ ] **rig8-wf-2c** (planned), model and name not known ([list](../rigs/rig8-wf-2c/TODO.md))

## Cards whose computer is not known

- [ ] **6738** for sound, with the amplifier TDT SA1. The LabVIEW programs call it NI PCI-6738 and name `Dev4/ao14`. NI sells this number as PCIe-6738 and PXIe-6738: which one is it, and
      in which computer?

## Computers without a setup in pyRIS

They have settings files in the LabVIEW programs. First decide which of them belong into the catalogue; those that are no longer in use are left out.

- [ ] GK_RIG01_BEH, GK_RIG01_BE2 (behaviour, rig 1): Dev1, Dev2
- [ ] GK_RIG02_BE1, GK_RIG02_BE2 (behaviour, rig 2): Dev1, Dev2
- [ ] GK_RIG02_BEH_discont (behaviour, rig 2; its name says discontinued): Dev1 to Dev4
- [ ] GK_RIG02_MAZ (maze): Dev1 to Dev3
- [ ] GK_RIG2_PYS (patch clamp, rig 2): Dev1, Dev2, Dev4
- [ ] GK_RIG03 (rig 3), imaging and auxiliary computer: Dev1 and Dev2, and Dev2

## Limits

From NI's data sheets, for the models that are known so far. Rates are for the card alone, without what the computer or a USB cable takes away.

| | PXIe-6363 | PCIe-6321 | USB-6001 | PCIe-6738 |
|---|---|---|---|---|
| Analog inputs, single-ended / differential | 32 / 16 | 16 / 8 | 8 / 4 | none |
| Highest input rate, one channel | 2 MS/s | 250 kS/s | 20 kS/s | |
| Highest input rate, all channels together | 1 MS/s | 250 kS/s | 20 kS/s | |
| Analog outputs | 4 | 2 | 2 | 32 |
| Highest output rate, one channel | 2.86 MS/s | 900 kS/s | 5 kS/s | 1 MS/s |
| Highest output rate for each, all channels | 1.25 MS/s | 840 kS/s | 5 kS/s | 350 kS/s |
| Digital lines, all | 48 | 24 | 13 | 10 |
| Of these from a hardware clock | port0/line0 to 31, 10 MHz | port0/line0 to 7, 1 MHz | none, by software only | port0/line0 and 1, 10 MHz |
| Counters | 4 | 4 | 1, counts edges only | 4 |
| Data sheet | [NI](https://ni.com/docs/en-US/bundle/pxie-6363-specs) | [NI, copy](https://apexwaves.com/pdf/manuals/781044-01/PCIe-6321-Specifications.pdf) | [NI](https://download.ni.com/support/manuals/374369a_0112.pdf) | [NI](https://ni.com/docs/en-US/bundle/pcie-6738-specs/page/specs.html) |

With several inputs the rate of each is the rate for all channels together divided by their number: 10 inputs of a PXIe-6363 give 100 kS/s each, of a PCIe-6321 25 kS/s.

## When the models are known

- [ ] Limits of each new model into the table above
- [ ] One file for each model in `devices/`, so that a new setup can choose the card with its limits. Today there is only one file for all of them (`devices/ni-board.yaml` and its relatives)
- [ ] The model into the `rig.yaml` or `TODO.md` of its setup
- [ ] Cards that cannot do what their setup needs (port0 from a hardware clock, enough analog outputs): an entry in the `TODO.md` of that setup

The FPGA modules of rig2-2p (PXIe-7965R) and rig4-2p (PXIe-7975R), each with an NI 5772, are digitizers and not DAQ cards: `devices/ni5772-*.yaml`.
