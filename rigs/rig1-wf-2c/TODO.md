# rig1-wf-2c: to do

Two pco.edge 4.2 CL, LED 470 and LED 565, NI board, OBIS 594 and Thorlabs galvos. The software was built for this
setup, but so far it has only run with simulated devices. The numbers are those of section 9 in `docs/specification.md`.

**Before the first start with hardware**

- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers`
- [ ] Check every line in `rig.yaml` (`leds`, `board`) against the cables
- [ ] Serial numbers of both cameras into `cameras` (channel ch525 first)
- [ ] NI board model: make `devices/<model>.yaml` with the model as `match`, so that a wrong board is refused
- [ ] The name the camera gives itself: does it contain "edge 4.2"? (otherwise change `match` in `devices/pco-edge-42-cl.yaml`)
- [ ] Is the opto laser on this setup, or only on rig1-wf-optostim? Then `opto: false` here

**Measure on the rig**

- [ ] Test outputs, one after the other (11)
- [ ] pco: region with binning 2 and 4, real line time, trigger delay, shortest time between triggers (1)
- [ ] 100 kHz output without underflow while the PC is busy (2)
- [ ] LED rise and fall times against the 1 ms guard (3)
- [ ] OBIS: found by itself on its USB port, digital modulation mode, commands (4)
- [ ] Galvo scale, limits, park position; then a calibration with the fluorescent slide (5)
- [ ] Write speed of the data drive (6)
- [ ] Camera exposure outputs to PFI0 and PFI1, then `board.camera_exposure_in` (8)
- [ ] Does the auxiliary program see the 10 ms drop of the recording trigger between files? (9)
- [ ] A long recording at full rate: no lost frames
- [ ] Same scene with the LabVIEW program: compare the `.wid` and `.wii` files (7)
