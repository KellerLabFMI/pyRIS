# rig1-wf-2c: to do

Two pco.edge 4.2 CL, LED 470 and LED 565, NI board. The software was built for this setup, but so far it has only run with simulated devices. The numbers are those of section 9 in `docs/specification.md`.

**Before the first start with hardware**

- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings
- [ ] Check every line in `rig.yaml` (`leds`, `board`) against the cables
- [ ] `stack_id_folder`: the lab's folder on the NAS, in the lab's private settings
- [ ] Serial numbers of both cameras into `cameras` (channel ch525 first)
- [ ] NI board model: make `devices/<model>.yaml` with the model as `match`, so that a wrong board is refused
- [ ] The name the camera gives itself: does it contain "edge 4.2"? (otherwise change `match` in `devices/pco-edge-42-cl.yaml`)
- [ ] LED 565 (Thorlabs SOLIS-565D on a DC22): install Thorlabs' "DC22 and DC40" software 1.2, connect the DC22 over USB, its
  TTL input to `port0/line3`, close Thorlabs' program. pyRIS then sets TTL mode at 80 % at the start. Check with a real DC22:
  mode light on TTL, about 3.2 A shown on the Devices page, dark until the board switches it on, no flash at the start
- [ ] Without galvos the digital outputs run on their own clock: is the NI board an M or X series? (10)

**Measure on the rig**

- [ ] Test outputs, one after the other (11)
- [ ] pco: region with binning 2 and 4, real line time, trigger delay, shortest time between triggers (1)
- [ ] 100 kHz output without underflow while the PC is busy (2)
- [ ] LED rise and fall times against the 1 ms guard (3)
- [ ] Write speed of the data drive (6)
- [ ] Camera exposure outputs to PFI0 and PFI1, then `board.camera_exposure_in` (8)
- [ ] Does the auxiliary program see the 10 ms drop of the recording trigger between files? (9)
- [ ] A long recording at full rate: no lost frames
- [ ] Same scene with the LabVIEW program: compare the `.wid` and `.wii` files (7)

**If the opto laser and the galvos come back** (taken out for now, December 2026)

- [ ] `opto: true` in `rig.yaml`; their settings are still there
- [ ] OBIS: found by itself on its USB port, digital modulation mode, commands (4)
- [ ] Galvo scale, limits, park position; then a calibration with the fluorescent slide (5)
