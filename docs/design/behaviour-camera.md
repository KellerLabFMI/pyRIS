# Behaviour camera

Design, and the reasons for it: frames, tracking, pupil, files. Part of the [specification](../specification.md).

**On this page:** [Three processes](#three-processes) · [Several images at the same time](#several-images-at-the-same-time) · [Which images belong to a recording](#which-images-belong-to-a-recording) · [Networks](#networks) · [A pupil](#a-pupil) · [Clicked body parts](#clicked-body-parts) · [A training on another computer](#a-training-on-another-computer) · [The stimulation](#the-stimulation) · [Motion JPEG](#motion-jpeg) · [GenICam cameras](#genicam-cameras) · [As a page](#as-a-page) · [Several cameras on one computer](#several-cameras-on-one-computer) · [The start signal from the recorder](#the-start-signal-from-the-recorder) · [True times of the images](#true-times-of-the-images) · [Not every image is saved](#not-every-image-is-saved)

*Code:* `engine/behaviour/`, `gui/behaviour/`, `drivers/behaviour_camera/`

Takes the place of eye_monitor (LabVIEW) and follows body parts live. The lab's constraints, 2026-12-24: images in their present size; any body part; networks are trained on another computer and run on the processor; no trigger is connected to the camera. The tracker for a bright pupil and the whisker pad (`pupil.py`), the driver for NI-IMAQdx and the way recordings are cut come from pull request 42. How to use it: `behaviour-camera.md`.

- **The recording goes first** (`room.py`): the camera process says how long images waited until they were saved. If they are late for half a second, window and tracking go one step down (smaller and rarer picture and one image at a time in the network, 5 images per second, pause), and up again after a quiet time.
- **Labels without handwork** (`tools/deeplabcut/label_pupil.py`): the same trackers mark the pupil in images for the training, only where they are sure.
- **Small images** (`small.py`): the region, then the mean of binning x binning pixels. Points are given in pixels of the camera image.
- **Time stamps of the camera** (`stamps.py`): mapped to the clock of the computer after each recording, by the images that came soonest in each second.
- **Uncompressed** (`eyefile.py`): the `.eye` format of eye_monitor, for programs that read only that. `video.py --to-eye` makes it of a video.
- **A changed setting** of the files counts from the next recording on. Of the tracking only on/off and rate can be changed during one: the likelihood decides which points make the pupil, so it has one value for a whole file.
- **In the data viewer** (`film.py`) are the points that the window showed: those below the setting *Likelihood* of that recording are left out. The marks are the same (`gui/behaviour/marks.py: Marks`). Any word can be in the names of its files, so a camera is known by its `.json`, `.avi` or `_points.csv`.
- **Values and video in parallel** (`save.images: all`, the default): the values of the images that were followed are beside the video, so that both can be compared before the video is left out.
- **Brightness of the eye and movement of the face** (`face.py`) are what `find_saccades` takes from all images beside the pupil. They are measured in the second half of the work on an image, because the movement needs the image before, and give the same numbers.
- Not run with a real camera: `keller-lab-setups/rigs/behaviour-camera/TODO.md`.

## Three processes

(`engine.py`)

The camera process saves each image, then puts it into shared memory (`frames.py`). The tracking process, at low priority, takes the newest one and leaves out what it has no time for (if not every image is saved: see there). The program has the window, the stack ID and the points. The camera process waits for neither of the others, only for the disk, and its queue holds 1 GB. If the program crashes, the camera process goes on until the signal falls and ends then (`Recorder.goes_on`). A recording by hand ends at once, because nobody could end it any more.

## Several images at the same time

(`tracking.py`)

A method has two halves (`trackers.py`), `look()` for what does not depend on other images, in threads of their own, and `place()` for one image after the other. A network (`model.py`) works on as many images as it may use cores: the first half of them share threads that help, so that one image alone is found soon; the others get one thread each. The network alone with 14 cores: 280 to 290 images per second in place of 180 to 210 with helping threads for all (`cspnext_s`), and 70 to 75 in place of 51 to 55 (`resnet_50` in 8 bit). In the whole program on a PC in use, with 76 images per second: 64 and 69 in place of 47 for `resnet_50`, but each point after 170 ms in place of 126 ms; no difference for `cspnext_s`, nor at 30 per second.

## Which images belong to a recording

Those that arrived after the signal rose and before it fell. The writer waits until the signal was read after the image arrived. Start signal, names and stack ID as in the auxiliary recorder (`engine/auxrec/follower.py`). The Main computer divides a long recording: its signal drops before each new file. One by hand is divided here, at the first image after `file_minutes()`.

## Networks

(`model.py`)

One `.onnx` file, run by ONNX Runtime (MIT). It takes one grey image of any size and gives x, y and likelihood of each body part, so what DeepLabCut does before and after the network is inside the file, and pyRIS needs neither DeepLabCut nor PyTorch. `tools/deeplabcut/export_model.py` makes it and compares it with DeepLabCut (3, PyTorch, or 2, TensorFlow). Its weights are saved with 16 bits, which halves the file and moves the points by some thousandths of a pixel. Those that come with pyRIS are in `models/behaviour/`, with their names in `settings.NETWORKS`. DeepLabCut-live was not taken: AGPL, and it needs a numpy before 2.

## A pupil

(`trackers.py`) is the point `pupil` and the values of its ellipse, with the same names from both methods, so that they can be exchanged. From a network it is the ellipse through its points on the edge: those chosen in the window, else those that the file names, else those with *pupil* in their name. A dark pupil is given to `pupil.py`, which looks for a bright one, as a turned image.

## Clicked body parts

(`clicked.py`) need no network: the place that looks most like one of the clicked places (normalized correlation of 25 x 25 pixels of an image of about 350), near the last place, and in turns in the whole image. They are followed beside the chosen method; what its network knows, the network follows. The images lie in `data/behaviour_labels/<setup>_<ending>/`, in the form of DeepLabCut (`labels.py`), so the same clicks serve for a training.

## A training on another computer

(`training.py`, `tools/deeplabcut/training_computer.py`)

The two computers share only a folder, no connection and no account. Each file has one writer and is written as a whole. What touches the folder runs in a thread of its own, so a server that hangs holds up nothing. The new network is copied to this computer before it is used, so a recording never depends on the server.

## The stimulation

(`stimulation.py`, driver kind `pulse_in`) comes as a copy of its lines at digital inputs, because this computer does not give it. The camera process reads the changes in a thread that nobody waits for: if it fails, the recording goes on and says so. The times are those of this computer, to about 2 ms, like those of the images. The strip in the plots is the one of the imaging pages (`gui/stim_trace.py`), and the file has the columns of their `_stim.csv`.

## Motion JPEG

(`video.py`)

Each image is compressed for itself, so there is no delay, any image can be read alone, and a file that was cut off can be read up to there. H.264 makes smaller files, but needs three to six times longer for an image, and loses the end of a file that was cut off. Lossless formats save only half. The `.csv` with the times is needed because the images follow the clock of the camera.

## GenICam cameras

(`drivers/genicam.py`, used by `drivers/behaviour_camera/genicam.py`)

Through the maker's GenTL producer with Harvesters (Apache 2.0) and the package genicam (EMVA, free licence; installed, not copied), so one driver does for all makers and none of their own Python packages is needed. The packages hold all threads of Python while they wait, so the driver asks without waiting, every half millisecond. An image that arrived damaged is thrown away there, which shows as a gap in the numbers.

## As a page

(`gui/behaviour/page.py`) of the auxiliary recorder or of an imaging program it is the window and the engine of the program of its own, with a `host` (`engine/ephys/host.py`) that gives the stack ID, and with simulated devices the start signal. With a real camera the start signal comes over its own wire here too, or from the trigger channel of the auxiliary recorder on this computer.

## Several cameras on one computer

(`engine/behaviour/several.py`, `gui/behaviour/together.py`)

Each has an engine of its own with its own processes, so none can hold up another one. The engines know each other only for the word in the names of the files, the number of cores, and to make room together (`Room.look(around=...)`) when images of any of them wait. The page shows the window of each camera in a tab, and one with the images of all, drawn by the windows themselves at the rate that their recording leaves.

## The start signal from the recorder

(`engine/auxrec/start_signal.py`, driver `trigger_in/recorder.py`)

The read loop of the recorder writes the time of each edge and up to when all are known into a named piece of memory (no file, no lock, nobody waits). The time of a sample is that of the earliest block of the last 10 s, so a late block does not move an edge. The writer of the camera process holds each image until the signal is known at its time, at most one block (`analog_in.block_ms`), or 1 s if the recorder falls silent; that is not counted as waiting for the disk. A recorder that does not listen ends no recording. Simulated recorders tell nothing, so that they cannot start real recordings

## True times of the images

(`exposures.py`, `engine/auxrec/edges.py`)

The recorder writes the edges of its digital channels, in samples, into a named piece of memory for each. After a recording the program matches them to the images: counted from the first pulse after the start of the camera, with the numbers of the driver. An image can be late, never early, so the shortest way from the end of a pulse to the arrival is the same all the time; if it grows for good by one period, an image was lost unnoticed. The times are samples since the edge of the start signal on the same board, so no clock of a computer is in them. The simulated camera gives its pulses itself.

## Not every image is saved

(`save.images: some` or `none`)

The values are the raw data then. The camera process puts every image into a line in shared memory (`frames.Line`: first in, first out), and the tracking takes them from there, the oldest first. The program says that an image is done when its values are in the file. Before the camera process puts the next one in, it looks at the oldest ones (`Recorder._settle`): one that is done goes; one that has waited for `WAIT_S`, or whose place is needed, is written into `_few.<ending>` itself. This one rule holds for whatever goes wrong with the tracking, the program or the file with the values, and it keeps times and images in their order. The tracking begins with none that has less than a quarter of the time left, or many images would be followed and saved as well. It does not give way to the disk (`room.VALUES_STEPS`), because the images would have to be written in place of the values. While nothing is followed, the camera process is told to save all images (`BehaviourEngine._save_what`). The name `_few` is there because calliopy's `find_saccades` takes any `.eye` file for a whole recording.
