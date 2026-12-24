# rig8-fiber: to do

Needs the fibre photometry engine, which is not written yet. The program lists this setup but cannot start it.

The lab already has a program for multisite fibre photometry with opto stimulation, FiberQuest
(KellerLabFMI/i-fiberquest): Photometrics Prime 95B, NI PCIe-6321, OBIS LX 473 nm, Thorlabs GVS002 galvos, and the file
formats `.pid`, `.pii`, `.lvd`, `.ach`.

- [ ] Is rig8-fiber the setup that FiberQuest was written for? Then its hardware list holds here
- [ ] Decide: bring FiberQuest's engine into pyRIS, or keep it as a program of its own
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings (is it the PC of rig8-wf-2c?)
- [ ] Camera driver for the Prime 95B (PyVCAM) in `src/pyris/drivers/camera/`, and `devices/prime-95b.yaml`
- [ ] `devices/obis-473.yaml` with the highest power allowed
- [ ] Auxiliary inputs (`.lvd`): the board drivers here have outputs only
- [ ] Fibre regions, traces, stimulation protocol: engine and window, entered under `fiber` in `src/pyris/rigs.py`

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] Opto: the 473 nm laser is the opto stimulation of this setup. It has to be on the imaging board, because each pulse falls into the dark gap between two
      frames. The line is not known: a **placeholder** until it is
- [ ] ECT and TMS: no line in the LabVIEW settings of this setup, so both are **placeholders** ("line not set", never driven). They can be brought here:
      ECT to an auxiliary computer with the start trigger; TMS as well, or to the imaging board if its pulses have to fall between frames
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
