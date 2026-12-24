# Behaviour camera (experimental)

One camera at the eye, the face or the body of the mouse. pyRIS records every image, and follows body parts live with a network that was
trained in [DeepLabCut](https://www.mackenziemathislab.org/deeplabcut): pupil, whiskers, nose, ears, paws, whatever it was trained on. It
needs no graphics card, and is meant for the computer that has the camera, most likely that of the auxiliary recorder.

It takes the place of the LabVIEW program eye_monitor. **It has not run with a real camera yet**: eye_monitor stays in use until the
[list](../rigs/behaviour-camera/TODO.md) is done.

What all windows share (top bar, contrast, profiles, settings) is described in [The window](window.md).

**On this page:** [Try it](#try-it) · [Recording](#recording) · [Files](#files) · [Motion JPEG or uncompressed](#motion-jpeg-or-uncompressed) ·
[Live tracking](#live-tracking) · [Make a network](#make-a-network) · [How fast is it?](#how-fast-is-it) · [Pupil without a network](#pupil-without-a-network)

## Try it

```
uv sync --extra behaviour
uv run pyris --rig behaviour-camera --simulate
```

The extra adds two libraries: one writes videos, the other runs networks. Without them pyRIS only records, uncompressed.

To play one of your own recordings instead of the simulated camera, enter it in the setup's file: `simulation.file`, an `.avi` or `.eye` file.

## Recording

1. Press *Listen*. The camera runs, and the picture shows its newest image.
2. Start the imaging. While its start signal is high, the images are saved, under its stack ID. Nothing has to be pressed here.
3. *Record by hand* records without the signal, for example images to train a network on. Such a recording gets no stack ID. If the signal
   comes meanwhile, the recording by hand ends and that of the signal begins.

- **Images are saved first.** The camera and the file have a process of their own. What comes after the file (tracking, picture, window) can
  be slow, stop or crash: no image is lost by that.
- *Saved part*: draw a rectangle in the image, and only that is saved. *Saved are*: all images, or one every few seconds. The body parts are
  followed in all of them, and saved.
- The camera is used as it is set in NI MAX: size, kind of image, images per second. Only the exposure time can be changed here.
- **The images follow the clock of the camera**, as it has no trigger input. Each has the time at which it arrived, counted from the start signal.

## Files

All in the save folder, for the recording with stack ID 350000. `eye` is a setting: `eyeR` for the right eye, as in LabVIEW, or any other word.

| File | Content |
|---|---|
| `S1-T350000_eye.avi` | the images at full size, Motion JPEG |
| `S1-T350000_eye_times.csv` | when each image of the video was taken, in ms since the start signal rose |
| `S1-T350000_eye_points.csv` | the body parts of every image that was followed: x, y and likelihood of each |
| `S1-T350000_eye.json` | camera, network, settings, lost images |
| `S1-T350000.eye` | only if *Uncompressed* is chosen: images and times in one file, as from eye_monitor. It takes the place of the video and its times |

- **x and y are pixels of the camera image**, whatever part and binning the tracking used. The center of the first pixel is 0, 0.
- In the points, `saved` is the number of the image in the video, from 0. Images that the tracking left out have no line.
- `delay_ms` says how long after its arrival the points of an image were known.

In Python: `pandas.read_csv(...)` for the points, and for the images

```python
from pyris.engine.behaviour.video import read_images
times, images = read_images("S1-T350000_eye.avi")   # or an .eye file. images[n] is one image
```

In MATLAB: `v = VideoReader("S1-T350000_eye.avi"); im = read(v, n);`

## Motion JPEG or uncompressed

Measured with the lab's recordings of the side of a mouse, 565 x 393 pixels, 30 images per second:

| Saved as | Per hour | Followed points move by (median, largest) | Thin whiskers in front of a dark background |
|---|---|---|---|
| Motion JPEG | 2.5 GB | 0.02 to 0.04, 0.35 pixels | visible, with 60 % of their contrast |
| Motion JPEG, coarse | 1.1 GB | 0.07 to 0.09, 1.2 pixels | mostly gone |
| Uncompressed | 24 GB | | as from the camera |

- For comparison: from one image to the next, with the mouse at rest, the same points move by 0.06 to 0.25 pixels.
- Pupil position and diameter of a simulated eye change by less than 0.02 pixels, also with *coarse*.
- **More light makes the losses smaller.** Those images were dark: the whiskers were 3 grey values of 255 brighter than their background.
- The live tracking is not touched by this. It gets the images as they come from the camera.
- calliopy reads only `.eye` files so far. Choose *Uncompressed*, or make one of a video. The losses of the video stay in it:

```
uv run --extra behaviour python -m pyris.engine.behaviour.video S1-T350000_eye.avi --to-eye
```

**If the computer was cut off during a recording**, the video can be read up to the last image that was saved. It has no index then, so some players
do not jump in it. `--repair` in place of `--to-eye` makes a copy with an index.

## Live tracking

Choose the *Method*, for a network its file, then *Listen*. Every body part is a mark in the picture and a line in the plots.

| Setting | What it does |
|---|---|
| Tracked part | draw a rectangle: only there is looked. A smaller part is faster |
| Binning | so many pixels in x and y become one for the tracking. Twice the binning is four times fewer pixels |
| Highest rate | images per second that are followed at most |
| Cores | how many the network may use at a time. Leave some for the recording |
| Likelihood | less sure points are not drawn. They are saved all the same, with their likelihood |

**Binning and tracked part have to be those of the training**, or the body parts have another size than the network knows.

The line below the tick box says how many images per second are followed, and how long after its arrival the points of an image are known. If the
network is slower than the camera, it leaves images out and always takes the newest one.

To follow all images after a recording, or to compare two networks on the same recording:

```
uv run --extra behaviour python -m pyris.engine.behaviour.offline S1-T350000_eye.avi --model face.onnx --binning 2
```

## Make a network

On a computer with a graphics card and DeepLabCut 3 (PyTorch), in its environment. `tools/deeplabcut/` is from a copy of pyRIS.

1. **Record** some minutes of several mice and sessions, by hand or with the imaging.
2. **Make small videos**, with the same binning and part of the image as later live:
   `python training_video.py S1-T350000_eye.avi --binning 2`
3. **Label and train** in DeepLabCut as always, for one animal. Take a small network: `cspnext_s`. 100 to 200 labelled images are a good start.
4. **Export:** `python export_model.py <project>/dlc-models-pytorch/iteration-0/<name>/train/pytorch_config.yaml --out face.onnx`
   (needs `pip install onnx onnxruntime`). It tells how far the points of the new file are from those of DeepLabCut: 0.000 pixels in our tests.
5. **Choose** `face.onnx` in the window, and the binning and part of step 2.

Networks for several animals, and those that look for the animal first (top-down), cannot be used.

> The example network that comes with pyRIS was not trained. It finds the brightest spot, and is there to try the program.

## How fast is it?

Time for one image of 256 x 256 pixels, measured on a lab PC with processors from 2014 (2 x 8 cores, 2.4 GHz):

| Network | 2 cores | 4 cores |
|---|---|---|
| `cspnext_s` | 19 ms | 11 ms |
| `cspnext_m` | 49 ms | 28 ms |
| `hrnet_w18` | 103 ms | 64 ms |
| `resnet_50` | 168 ms | 104 ms |

So with `cspnext_s` every image of a camera with 30 images per second is followed. `resnet_50`, which DeepLabCut takes by default, reaches 6 to 10
per second.

## Pupil without a network

*Pupil and whisker pad, without a network* finds a bright pupil (its place and diameter), and the shift of the whisker pad in a rectangle that you draw.
It needs no training and is much faster than a network. The pupil has to be brighter than its surround, as in two-photon imaging, where the light
of the laser comes out of it. A dark pupil needs a network.
