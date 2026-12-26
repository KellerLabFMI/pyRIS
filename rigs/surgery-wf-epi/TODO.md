# surgery-wf-epi: to do

The epifluorescence microscope of the surgery room, with a Point Grey (now Teledyne FLIR) Grasshopper3 GS3-U3-32S4M-C and two LEDs that are switched by
hand (confirmed on 26 December 2026): a Prizmatix green LED for RFP and a blue one for GFP. The user says on the Imaging page, field LED, which one is
on, and the file gets its channel. Until this list is worked through it runs simulated only.

- [ ] Driver for the camera. It is a USB3 Vision camera, so NI-IMAQdx may do, as for the behaviour camera (`drivers/behaviour_camera/imaqdx.py`), with
      12 or 16 bits per pixel instead of 8. The other way is the maker's Spinnaker SDK
- [ ] Recording without an NI board: the widefield engine takes its clock and start trigger from one. Is there a board on this PC?
- [ ] Wavelengths and widths of the two LEDs (`leds`): 470 and 550 nm are guesses from the dyes
- [ ] Windows name of the PC into `rig.computers` in the lab's private settings
- [ ] Is it the same PC as that of [surgery-iron-maiden](../surgery-iron-maiden/TODO.md)?

**Stimulation (Stim page)**

No stimulation is planned on this setup: the list of the lab names only its camera and light. All modules stay placeholders, never driven.
