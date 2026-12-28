# Fibers and miniscope

Design, and the reasons for it: fiber photometry with a camera or a detector, miniscopes. Part of the [specification](../specification.md).

**On this page:** [Fiber photometry](#fiber-photometry) · [Fibre photometry with a point detector](#fibre-photometry-with-a-point-detector) · [Miniscope](#miniscope)

## Fiber photometry

*Code:* `engine/fiber/`, `gui/fiber/`

From FiberQuest (KellerLabFMI/i-fiberquest, 591887d). `FiberEngine` is the widefield `Engine` and `FiberWindow` the widefield `MainWindow`, with one camera; only what is different is written there. What the user sees: [fiber.md](../fiber.md).

- **Fibers** are circles in sensor pixels (`traces.Roi`). The camera process computes their means with every frame (`tap.RoiTap`), so no frame is left out for the screen. Messages carry the version of the fibers: values from before a change are dropped.
- **Files:** `.tif`, `_config.h5`, `_aux.h5` exactly as FiberQuest wrote them, instead of `.wid`, because the lab's scripts for fiber recordings read them and the fibers, trials and settings belong to the movie. Written by the recorder like the other formats (`fiberfile.py`). No online compression. A long recording goes on in a new movie (storage.limit_file).
- **Protocols** (`protocol.py`: file, checks, order of the trials; `stimulation.py`: from trials to a `PulseTable` for the board) know nothing of the window. A frame holds exposure, readout, laser pulse and margin; the pulse starts half a margin after the end of the readout. The mirrors go to the fiber at the start of the pre time.
- **Power** is set over USB before each trial. Without a confirmation in time the board blocks the laser line for the rest of the recording (`stim_error`, also in the files); at most `board.buffer_s` passes until then.
- **Stim page:** the protocols are its module opto (`_opto_view()`). If opto is left out there, the window records without a protocol and `start_protocol` refuses. The other modules play on the board as on every widefield setup. The strip below the traces counts frames, like their plot.
- **Fiber scan** (`scan.py`): the board steps the mirrors, one frame per point; the answer of each fiber is its brightness above the background.
- **Frames started by the camera:** the engine sends the mirrors to a point, and takes the third frame after they arrived, because the first can have begun before and the second is on its way. 925 points took 48 s with simulated devices. Protocols are refused (`FiberEngine.NO_PULSES`).

## Fibre photometry with a point detector

*Code:* `engine/photometry/`, `gui/photometry/`, `drivers/modulation/`

Lights in turn through one fibre, one detector: the 405 and 561 nm lasers of rig1-wf-optostim. Fibre photometry with a camera (rig8-fiber) is another engine.

- **It is the auxiliary recorder plus lights.** `PhotometryEngine` extends `AuxRecEngine`, so buffer, start trigger, stack ID and files are the same code. New are `lights.py` (board and lasers), `pattern.py` (one round), `demultiplex.py` (one trace for each light) and the driver kind `modulation`.
- **Timing**: the board repeats one round from its own memory: each light on, then a dark gap. The defaults, 10 and 5 ms, are a start value: the lab's timing was not found.
- **Separating** goes by the recorded copies of the light signals, as in the lab until now (`Laser405`, `Laser561`), not by the pattern. So the boards of the outputs and the inputs need no common clock, and a recording of LabVIEW can be separated as well (`from_file`). The value of a pulse is the mean of the detector without the first `settle_ms` and the last sample, minus the mean of the dark gap before it. Samples with two lights on are not used.
- **Shutter**: a light that a shutter switches has `shutter_open_ms` and `shutter_close_ms`. They are left out at the start of its pulses and of every gap, and the shortest times allowed grow with them. A device that is switched by a shutter (`cobolt-561`) is refused without them.
- **Files**: `.lvd` and `.ach` as before, with `pyris.photometry.` lines (timing, lights, power); new is `<name>_photometry.csv`, one line for each pulse.
- **ΔF/F in the window**: the trace divided by the straight-line fit of the control light to it over the time shown, baseline 1. Only for looking, not saved. The data viewer (`trace.Lights`) does the same over the whole recording.
- **Lights** go on only by the button and stay on between recordings, so that the seconds before a trigger have light too. They go off with Lights off, Stop listening, any error of the board, closing, and if the copy of a light shows no pulse for 2 s. If switching off is not confirmed, it says so.
- **Power** of a laser with a `device` is set over its own port, refused above the lower limit of setup and device. Its emission is off while the lights are off.
- Not run on a real board: `keller-lab-setups/rigs/rig1-wf-optostim/photometry/TODO.md`.

## Miniscope

*Code:* `engine/miniscope/`, `gui/miniscope/`, `drivers/camera/miniscope.py`, `drivers/commutator/`

`MiniscopeEngine` is the widefield `Engine` with one camera that starts its frames itself; its window is the widefield `MainWindow`. What the user sees: [miniscope.md](../miniscope.md). For new setups only. Nothing of it has met a real device.

- **Images:** the DAQ is a USB camera. Its YUY2 stream carries the 8-bit image as brightness. The raw bytes are asked for (Media Foundation, no conversion), because DirectShow converts to colours, which changes values. One thread of the camera process keeps the connection, since the DAQ passes on commands only while images come.
- **Commands** are I2C packets, written to three properties of the USB camera (`protocol.py`); what a model needs is in `devices/miniscope-*.yaml`: another model on the same DAQ is another file. The number of an image and the quaternion are read back from other properties.
- **What a camera says about each frame** (`Camera.values`) goes with the row of the frame through the recorder into a table (`framevalues.py`), and also to the engine in small groups (`ValueFeed`). The movie comes first: a table that cannot be written is told once.
- **Bits:** `sensor.bits` (8 here, else 16) says at which count a pixel is full; `Bits_per_pixel` in the `.wii` follows from it.
- **Registration** (`registration.py`, `wide`): what is much wider than a neuron is taken out before the correlation. With simulated recordings 90 % of the errors were below 0.12 pixels.
- **Commutator** (`engine/commutator.py`): a thread of its own, so that a serial port holds nothing up. `Turned` counts the turns about the vertical from the heading, and adds up small turns where the head points so steeply (65°) that a heading has no meaning. It never turns unasked, and stands still after a failure until somebody presses *Follow the head* again.
- **Arena** (`engine/behaviour/arena.py`): 19 ms per image of 372 x 240 pixels.
- **Start without a wire** (`drivers/trigger_in/program.py`): the engine tells the behaviour camera when the first and the last image of a file came. `board` is not needed.
