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
