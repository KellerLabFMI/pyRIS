# Train a network for body parts

Click body parts in images of your own mice, let another computer learn from them, and use the network [live](body-tracking.md). Training needs a computer with a graphics card, which can be anywhere. The network then runs on the processor of the computer with the camera.

| Way | For |
|---|---|
| [With the images that you clicked in pyRIS](#with-the-images-that-you-clicked) | most people |
| [With DeepLabCut](#with-deeplabcut) | you know it already, or want to choose more yourself |
| [One that you have already](#one-that-you-have-already) | export it |

Networks for spines, cells, and body parts of all setups of a lab learn from [Quests](quests.md).

## With the images that you clicked

The two computers share a folder, for example on a file server.

1. **Click** the body parts in 20 or more images, of several mice and sessions, and of every brightness that will occur ([how](body-tracking.md#click-a-body-part)). The places that are proposed only have to be corrected.
2. **Enter the shared folder** in the same window, once: *Folder shared with the computer that trains*.
3. ***Send for training.*** The window says how far the other computer is.
4. ***Use the new network***, when it is there. pyRIS copies it to this computer and sets binning and tracked part to those of the training.

More images can be sent at any time: a new network is trained with all of them.

### The computer that trains

Once, in a copy of pyRIS:

```
uv venv --python 3.12 dlc
uv pip install --python dlc torch torchvision --index-url https://download.pytorch.org/whl/<your CUDA version>
uv pip install --python dlc deeplabcut onnx onnxruntime
```

<https://pytorch.org/get-started/locally/> says which CUDA version to take. Cards from before 2018 (GTX 10, for example) need an older PyTorch: `torch==2.14.0 torchvision==0.29.0` with `cu126`.

Then this program, which goes on until Ctrl+C:

```
dlc\Scripts\python tools\deeplabcut\training_computer.py <shared folder>
```

It looks for images every few seconds, trains a `cspnext_s` with them, and gives the network back. With `--once` it ends when nothing is left to do, for example as a job of a cluster. Several computers can look at the same folder.

<details>
<summary>How exact it gets</summary>

It keeps every eighth image back from the training, and says how far the network is off in these, for each body part.

Tried with 30 images of the side of one mouse, from three recordings of one session (565 x 393 pixels, binning 2; 26 to train, 4 kept back). Snout, ear and eye were set by a network trained with more images, the root of the tail and a front paw by an AI (Claude) that looked at the images. In 331 other images of these recordings the snout, the ear and the eye were 0.4, 0.5 and 0.2 pixels of the camera image (median) from where that network saw them, and never more than 5. It has not been compared with images clicked by a person, nor tried with other mice or camera views. A front paw that was set in only 8 of the images was mostly not found: a body part that moves much needs 20 or more of its own. The training took 40 minutes without a graphics card, on 2 cores; with one it has not been tried yet.

</details>

## Paws seen from below

A camera under a transparent floor or maze sees all four paws. To follow each of them:

1. **Camera and light.** 125 images per second or more, with infrared light from below and from the side, so that the floor does not mirror the lamp. Keep the exposure short: at 50 cm/s a paw moves by 0.5 mm in 1 ms.
2. **Times.** At this rate record the [exposure pulses](behaviour-camera.md#exposure-pulses).
3. **Click** the four paws, the snout and the root of the tail in 30 or more images: of several animals, places and directions, standing and walking.
4. **Tick *The animal can face any direction*** in the same window, then *Send for training*. The images are then turned by any angle in the training, never mirrored.
5. **Look at the points** in recordings of your own, above all where paws cross. Click these images too, and train again.

> **From below, left and right are exchanged:** when the mouse goes upwards in the picture, its left paws are at the right. Snout and tail help the network to tell left from right.

Few processors follow 125 images per second live. Keep *Saved are: All images*, and [follow all of them afterwards](body-tracking.md#follow-again-after-the-recording).

<details>
<summary>What the tick does (drawn mice only)</summary>

Not tried with an animal, only with `simulation.view: below` (640 x 480 pixels, binning 2). Two networks were trained with the same 32 images, in which the mouse goes only to the right half of the picture. This is how many of the paws they found, within 10 pixels, in 300 other images:

| Training | The mouse goes to the right half | The mouse goes to the left half |
|---|---|---|
| without the tick | 99.7 % | 20 % |
| *The animal can face any direction* | 100 % | 100 % |

A real animal, whose paws are blurred, hidden and crossed, is much harder: expect to click more images. One image took 15 ms with 2 cores.

</details>

## With DeepLabCut

On a computer with a graphics card and DeepLabCut 3 (PyTorch), in its environment. The scripts are in `tools/deeplabcut/` of pyRIS.

1. **Record** some minutes of several mice and sessions with [*All images*](behaviour-camera.md#which-images-are-saved). Take images of every brightness that will occur: a network that was trained on bright images only did not find the same eye in a darker recording.
2. **Make small videos,** with the same binning and part of the image as later live: `python training_video.py S1-T350000_eye.avi --binning 2`
3. **Label** as always, for one animal, at places that are easy to find again. 100 to 200 images are a good start.
4. **Train** a small network: `cspnext_s`.

   > **Before that, set `crop_sampling`** in its `pytorch_config.yaml`. `width` and `height` have to be multiples of 32 and at least 32 smaller than those of the images. DeepLabCut's own value, 448, is larger than most small images, and the network is then several pixels off live (up to 13 in our test).
5. **Export:** `python export_model.py <project>/dlc-models-pytorch/iteration-0/<name>/train/pytorch_config.yaml --out face.onnx` (needs `pip install onnx onnxruntime`).
6. **Choose** `face.onnx` in the window, and the binning and part of step 2.

<details>
<summary>The pupil needs no handwork; what the export tells</summary>

- Give the project the body parts `pupil_1` to `pupil_8`. `python label_pupil.py <project>/config.yaml` marks them in images of all videos, with the method that needs no network (`--dark` for a dark pupil), or with a network that you have already (`--model`). Look at its labels, and add the other body parts in the same images.
- The export tells how far the points of the new file are from those of DeepLabCut: 0.000 pixels in our tests. And how far they move if some pixels are cut off at the edge of the image: more than 1 or 2 pixels mean that `crop_sampling` was too large.
- Compare two or three snapshots (`--snapshot`): the one that DeepLabCut calls best had not always the smallest error in pixels.

</details>

## One that you have already

It only has to be exported (step 5 above).

- **DeepLabCut 2 (TensorFlow):** export it in the environment of that DeepLabCut, with the package `tf2onnx` added, and with its `train/pose_cfg.yaml` in place of `pytorch_config.yaml`.
- **`--pupil`** names the body parts on the edge of the pupil, if they do not have *pupil* in their names.
- **Too slow?** Such networks are often a `resnet_50`. `--int8` makes a second file that calculates with 8 bit numbers: two to three times as fast on a processor of the last years, hardly faster on one from 2014. Its points move by 0.2 pixels in the median, 1.8 at most.
- **Not possible:** networks for several animals, and those that look for the animal first (top-down).

## Please cite

If you trained with **DeepLabCut**: [Mathis et al. 2018](https://doi.org/10.1038/s41593-018-0209-y) and [Nath et al. 2019](https://doi.org/10.1038/s41596-019-0176-0), for several animals also [Lauer et al. 2022](https://doi.org/10.1038/s41592-022-01443-0). More: [Built on](built-on.md).
