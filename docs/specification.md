# Specification

How pyRIS is designed, and why. This is for people and agents who change the program: read the page of a module before you change it. To *use* pyRIS, start with the [documentation](README.md). To add a device, see [For developers](developing.md).

> Everything is tested with simulated devices. Nothing has run on a real setup yet. What has to be checked there is marked `CHECK` in the code and listed under [To check on the rig](design/safety.md#to-check-on-the-rig), and in the `TODO.md` of each setup.

**Four ideas behind all of it**

1. **Raw data and control signals come first.** Cameras, boards and files have processes of their own. Display and analysis get copies and give way.
2. **The board is the only clock.** The computer never times a trigger, a light or a stimulus.
3. **The engine knows no window.** `src/pyris/engine/` has no Qt. The window shows its data and sends commands.
4. **Every device has a simulated twin** with the same interface, so all of it can be tested without hardware.

| Page | What is in it |
|---|---|
| [How the program is built](design/overview.md) | processes, setups and devices, what is measured |
| [Timing](design/timing.md) | the board as the only clock, frames, LEDs, cameras without a trigger input |
| [Files](design/files.md) | folders, stack IDs, NWB, checksums, compression, long recordings, backup |
| [Safety and errors](design/safety.md) | what goes dark and when, what happens after a failure, log, reports, what to check at a setup |
| [The window](design/window.md) | look, sizes, themes, profiles, panels, windows of their own |
| [Live view and data viewer](design/data-viewer.md) | what may be drawn during a recording, reading files, traces, responses, spikes; recordings of people |
| [Stimulation and triggers](design/stimulation.md) | opto pulses, galvo calibration, modules, triggers, behaviour events |
| [Optics and brain areas](design/optics.md) | spectra, light path, ray diagram, the map of the cortex |
| [Two-photon: scan and recording](design/two-photon.md) | processes, mirrors, digitizers, layers, stimulation, files, safety |
| [Two-photon: stage and places](design/two-photon-places.md) | depth, control box, zero, references, places of a mouse, several locations |
| [Two-photon: power, PSF and z series](design/two-photon-measurements.md) | laser power, point spread function, 3D views, dendrites and spines |
| [Fibers and miniscope](design/fiber-miniscope.md) | fiber photometry with a camera or a detector, miniscopes |
| [Auxiliary recorder and training](design/auxiliary-recorder.md) | reading inputs, training with licks, pages by device |
| [Behaviour camera](design/behaviour-camera.md) | frames, tracking, pupil, files |
| [VR controller and virtual reality](design/virtual-reality.md) | the ball, visual flow, drawing for dome and displays |
| [Ephys](design/ephys.md) | patch clamp, electrodes, closed loop, micromanipulators |
| [Quests](design/quests.md) | the games, their files, the training of the networks |

**Changing the design?** Change its page in the same pull request. Write what holds now and the reason, not the history.

The first version of pyRIS (December 2026) followed the structure of the lab's program [FiberQuest](https://github.com/KellerLabFMI/i-fiberquest).
