# rig8-wf-2c: to do

Planned setup. Widefield engine, two channels on one camera, recorded frame by frame in turn.

Known:

- Camera: Photometrics Prime 95B, 1200 x 1200 pixels, 16 bit

To do:

- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings (is it the PC of rig8-fiber?)
- [ ] The two light sources: names and wavelengths. 470 and 565 nm are only the program's defaults
- [ ] `uv sync --extra camera-photometrics`, and the PVCAM runtime of Photometrics
- [ ] Prime 95B: which binnings does it accept? pyRIS offers 1, 2 and 4, the camera itself lists what it can do. If 4 is refused, pyRIS must not offer it
- [ ] The camera cannot expose while it reads out (24.7 ms for the full frame), so two channels are slow at full frame: about 8 Hz with 9 ms light in minimal crosstalk. Sequential is not possible with a camera that runs at its own rate. Choose the region
- [ ] The camera is to run without a trigger input, like the other setups except rig1-wf-2c (told on 24 December 2026): it runs at its own rate and its
      expose output ("Any Row") switches the LEDs (`board.frames_started_by: camera`). PFI0 is planned for it in `rig.yaml`
- [ ] Check on the camera: its frame rate when it runs by itself (it cannot be asked for; the program measures it), region steps
- [ ] One emission filter for both channels: does it pass both emissions?
- [ ] Opto stimulation or not (`hardware.opto`)
- [ ] LEDs: which line switches which one (TTL), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] pyRIS start trigger out, to the auxiliary recorder: pyRIS sends it on port0/line6 (the program's default, `board.recording_trigger_line`), high during
      a recording
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to camera, LEDs, shutter and trigger
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] ECT and TMS: no line in the LabVIEW settings of this setup, so both are **placeholders** ("line not set", never driven). They can be brought here:
      ECT to an auxiliary computer with the start trigger; TMS as well, or to the imaging board if its pulses have to fall between frames
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux
- [ ] Opto: undecided (`hardware.opto`). If it comes, on the imaging board
- [ ] On the imaging board these modules are not possible yet, because the camera runs at its own rate (issue #52). Until then: auxiliary computer
