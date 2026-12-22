# rig4-2p: to do

Needs the two-photon engine, which is not written yet. The program lists this setup but cannot start it.

The list of setups named rig4-2p twice; there is one folder until it is clear what the second one is.

**Hardware**

- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers`
- [ ] Second rig4-2p in the list: another setup, or a slip?
- [ ] Scanner: resonant or galvo-galvo, frame rate, how it is driven, line and frame trigger signals
- [ ] Digitizer or board: model, channels, sample rate, driver for Python
- [ ] Detectors: PMTs, gain control, shutter or gating
- [ ] Laser: model, wavelength control, power control (Pockels cell, AOM), shutter
- [ ] Focus: piezo or voice coil, number of layers, travel, flyback
- [ ] Stage and auxiliary signals

**Decide first**

- [ ] Which program runs it now, and in which file format does it save? The new files have to stay readable by the lab's pipeline
- [ ] Is pyRIS to replace that program, or only to start and record along with it?

**Software**

- [ ] Specification of the two-photon engine (`docs/`)
- [ ] New kinds of devices in `src/wfacq/drivers/`: digitizer, scanner, focus, power; each with a simulated version
- [ ] Engine and window, entered under `twophoton` in `src/wfacq/rigs.py`
