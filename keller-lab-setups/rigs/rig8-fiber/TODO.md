# rig8-fiber: to do

The setup ran with FiberQuest (KellerLabFMI/i-fiberquest) before. Its functions are in pyRIS now (issue 113, `docs/fiber.md`).
FiberQuest was used with the live view, without triggers from the board: everything marked *new* was never tried on this setup, by
either program. Until the wiring is entered and checked, `ready` stays false.

Wiring:

- [ ] Windows name of the PC into `rig.computers` in the lab's private settings
- [ ] Name of the board in NI MAX (`board.device`, now Dev1)
- [ ] Who starts the frames (`board.frames_started_by`)? `board`, with a trigger cable: protocols with laser pulses are possible.
      `camera`, without: live view, recordings, the fiber scan and the laser by hand, no pulses
- [ ] Camera trigger: which port0 line goes to the trigger input of the Prime 95B? `port0/line1` is only a proposal (*new*)
- [ ] Prime 95B: which binnings does it accept? pyRIS offers 1, 2 and 4, the camera itself lists what it can do. If 4 is refused, pyRIS must not offer it
- [ ] Laser TTL: planned on `port0/line0` (P0.0, USER1 on the BNC-2090A). Is it wired?
- [ ] Galvos on ao0 and ao1? Volts per degree set on the GVS002 boards (jumper)?
- [x] LED 595 nm, laser OBIS 473 nm (told on 24 December 2026)
- [ ] Width of the LED's spectrum (`leds: fwhm_nm`, 30 is a guess). Is it on all the time (no line, as entered now), or switched by the
      board (`leds: do_line`)?
- [ ] Exposure output of the camera to a PFI input (`board.camera_exposure_in`)? With it every lost frame is seen at its place
- [ ] Start signal for the auxiliary computer (`board.recording_trigger_line`)?

To try, laser off or with a power meter first:

- [ ] Camera with triggers from the board at 50 Hz, 11 ms, 400 x 160: every frame arrives, none is lost (*new*)
- [ ] Oscilloscope: the laser pulse is in the gap between "expose out" low and the next trigger (*new*)
- [ ] OBIS: what it answers to `SYST:LOCK?` without an OBIS Remote (pyRIS reads ON as "interlock closed"), and the name of its
      Digital mode (`SOUR:AM:SOUR?`). `tools/laser_check.py` prints the answers and never switches the emission on
- [ ] OBIS: time from emission on to light, against the shortest pre time of a protocol
- [ ] Find fibers with the real autofluorescence; compare with the voltages of FiberQuest
- [ ] Fan speed and sensor temperature of the camera (`cameras: fan_speed, temperature_c`), empty now: the camera is left as it is. FiberQuest
      set Medium and 0 °C. On the Devices page
- [ ] Dark frame: what the camera adds to every pixel (`cameras: offset_counts`, 100 from the manual; only for ΔF/F on the screen)

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] Opto: the 473 nm laser with its protocols. It has to be on the imaging board, because each pulse falls into the dark gap between two frames.
      Its line and the mirrors are under *Wiring*
- [ ] ECT and TMS: no line in the LabVIEW settings of this setup, so both are **placeholders** ("line not set", never driven). They can be brought here:
      ECT to an auxiliary computer with the start trigger; TMS as well, or to the imaging board if its pulses have to fall between frames
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux

Later: the auxiliary signals of the animal (running, visual flow). FiberQuest did not record them either; the auxiliary recorder of
pyRIS can.
