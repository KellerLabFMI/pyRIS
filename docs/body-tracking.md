# Body parts and pupil

The [behaviour camera](behaviour-camera.md) can follow body parts live, and measure the pupil. The values are saved with the recording, shown as traces, and can be [triggers](triggers.md).

**Which way?**

| You want to follow | Take | Training |
|---|---|---|
| the pupil | [*Pupil and whisker pad*](#pupil), without a network | none |
| snout, ear, eye, root of the tail | [click them](#click-a-body-part) | none |
| paws, and whatever turns, bends or hides | [a network trained with your clicks](train-networks.md) | some hours |
| where a mouse is in an arena | [*One animal in an arena*](#one-animal-in-an-arena) | none |
| what a network of yours already finds | [export it](train-networks.md#one-that-you-have-already) | none |

Choose it at *Method*, then press *Listen*. Every body part is a mark in the picture. The plots below show the diameter of the pupil and the place of every body part that is ticked.

## Click a body part

1. Press **+** above the list of the body parts. A window opens with a still image; the camera and a recording go on.
2. Click the body part and choose its name, or type one. It is followed from now on.
3. Do the same in other images, in which the mouse sits differently: *Another from the camera*, or *From a recording*. pyRIS proposes the places. Drag those that are wrong, then *Save, next image*.

**Three images are much better than one.**

![The window in which body parts are clicked](screenshots/behaviour_points.png)

The body part is found again by its look around the places that you clicked. Measured in three recordings of the side of a mouse on a wheel (3600 images, 565 x 393 pixels), against places read by eye:

| | Clicked in one image | Clicked in three images |
|---|---|---|
| Snout, ear, eye | | within 15 pixels in all images, 1 to 3 in the median |
| Root of the tail | in 86 % | in all, 6 pixels in the median |
| Front paw | mostly not | mostly not |

- **For paws, and whatever turns, bends or hides, train a network** with the same clicks.
- A place in the middle of an even edge (of the back, for example) slides along it. Take one with a corner or a spot.
- Five body parts take about 5 ms for an image.

## Pupil

**Without a network** (*Pupil and whisker pad*): it looks for the edge of the pupil along 64 rays. Say what *the pupil is*:

- **bright,** as in two-photon imaging, where the light of the laser comes out of it, or
- **dark,** if an infrared lamp lights the eye. It has less contrast: 5 is a good start.

This method also gives the shift of the whisker pad in a rectangle that you draw.

**With a network** that has points on the edge of the pupil, an ellipse goes through them. Body parts with *pupil* in their names are taken for such points; otherwise tick them under *Pupil*, *Choose*. At least three are needed, and not all on one side.

**Which one is better?** Begin without a network. For a bright pupil it is the right one in any case. For a dark one it is as good or better where it finds the pupil, and it says so where it does not: under a haze or many reflections, or with too little contrast.

<details>
<summary>The measurements</summary>

**Dark pupils:** 215 images of 15 recordings, in which six points on the edge were marked by hand (pupils of 24 to 116 pixels).

| | Pupil found | Place off by | Diameter off by |
|---|---|---|---|
| Without a network | in 77 % | 1.1 pixels | 1.0 pixels |
| Network (`resnet_50`) that was trained on images of the same recordings | in all | 1.5 pixels | 1.0 pixels |
| Small network that [comes with pyRIS](#networks-that-come-with-pyris), trained on images of the same recordings that no person had labelled | in all | 1.8 pixels | 1.1 pixels |
| The same training three times, each time without a third of the recordings, and measured in these | in all but one | 2.1 pixels | 2.1 pixels |

Without a network, 2 of the 15 recordings had none at all, and in 11 of them it was found in more than 90 % of all images.

**Bright pupils:** in three two-photon recordings of an eye, one of them dark, the method without a network found the pupil in every image, in 3 ms. In 95 % of them its diameter was within 1.5 pixels of that of the area brighter than half height (pupils of 47 to 81 pixels). A small network, trained on 150 images of the same recordings, was 1.5 to 2 pixels off in place and 0.6 to 1.8 pixels in diameter (median), and took 8 ms. A network that was trained on dark pupils finds no bright ones.

**More points on the edge do not make a network more exact:** with twelve in place of six the error was the same, because all points of an image are off in the same way. Images of your own setup, with its light, help far more.

</details>

## One animal in an arena

The method *One animal in an arena from above, without a network* is for a camera that looks down on a mouse that moves freely. It learns the empty floor by itself. The plots show place (cm), speed (cm/s) and the direction of the body.

| Setting | What it does |
|---|---|
| The animal is | darker or brighter than the floor |
| Width of the region | cm, of the tracked part from left to right. All lengths depend on it: draw the tracked part along the walls |
| Length of the animal | cm, without the tail |
| Contrast | so many grey levels it has to differ from the floor. Less finds a faint animal, and more shadows |

- The direction is that of the long axis of the body, not of the head. Which end is the front is known once the animal has walked.
- One animal only. A hand in the arena can be taken for it.
- The camera has to look straight down: a tilted view and the bending by the lens are not corrected.
- Tried with drawn images only, not with a real mouse.

## Networks that come with pyRIS

Chosen by name in *Network*. The folder button beside it takes a file of your own.

| Network | Finds | Learned from |
|---|---|---|
| *Pupil, dark or bright* | 12 points on the edge of the pupil, and by them its place and diameter | 1180 images of 18 recordings of eyes, labelled by programs, not by a person. Pupils of 24 to 116 pixels |
| *Mouse from the side* | snout, left ear, eye, root of the tail, left front paw | 26 images of one mouse on a wheel, from 3 recordings of one session (565 x 393 pixels). No person clicked them: an earlier network set snout, ear and eye, and an AI (Claude) set the root of the tail and the paw |

- **Take binning 2,** as in their training, or what makes the eye or the mouse as large in pixels as there.
- **They know the light and the view of these recordings.** Look at their points in a recording of your own before you rely on them. This holds above all for *Mouse from the side*, which has seen a single mouse: check it on your mice and with your camera view. If they are off, [train one](train-networks.md) with your own images: that helps far more than any network of other mice.

<details>
<summary>How exact, where the files are</summary>

- *Mouse from the side*: in 331 other images of the same recordings snout, ear and eye were 0.2 to 0.5 pixels (median) from where that earlier network saw them, and in 4 images kept back the root of the tail was 3 pixels from the place that Claude had set. The paw is mostly not found.
- Both are a `cspnext_s` that began with nothing, not with weights of others, and have the licence of pyRIS.
- The files are in `models/behaviour/`. An `.onnx` file that you put there is in the list too, the next time the window opens. In a `rig.yaml`: `tracking.model: models/behaviour/pupil.onnx`.
- `tracking.model: example` was not trained. It finds the brightest spot, and is there to try the program.

</details>

## Settings of the tracking

| Setting | What it does |
|---|---|
| Tracked part | draw a rectangle: only there is looked. A smaller part is faster |
| Binning | so many pixels in x and y become one for the tracking. Twice the binning is four times fewer pixels |
| Highest rate | images per second that are followed at most. With a large network a lower rate makes the points known sooner |
| Cores | how many the network may use at a time. *All spare*: all but two, as many of them as it needs |
| Likelihood | less sure points are not drawn. They are saved all the same |

- **Binning and tracked part have to be those of the training,** or the body parts have another size than the network knows.
- **For whiskers** take binning 1 and a small tracked part around them. 96 x 96 pixels take a quarter of the time of 256 x 256, or less.

## The values

In `_points.csv`, one line for each image that was followed.

| Column | Meaning |
|---|---|
| x, y, likelihood of each body part | in pixels of the camera image, whatever part and binning the tracking used. The center of the first pixel is 0, 0 |
| `image`, `saved` | number of the image in the recording, and in the file with the images, both from 0. `saved` is empty if it is not there; with a few images look it up in `_times.csv` |
| `delay_ms` | how long after its arrival the points were known |
| `pupil_x`, `pupil_y`, `pupil_diameter` | the diameter is that of the circle with the same area |
| `pupil_long_axis`, `pupil_short_axis`, `pupil_angle` | the angle is that of the long axis, in degrees from the right downwards |
| `eye_brightness` | mean of 21 x 21 pixels at the pupil, or where it was seen last. It changes when the animal blinks |
| `face_motion` | movement of the face, see below |

`face_motion` is how much brighter the image has become since the one before, in a square of 50 x 50 pixels in each corner of the saved part: the sum of all pixels that did, and of these four the mean. It is empty if the image before was not followed, or if the saved part is smaller than such a square. calliopy takes the last two from the images in the same way.

The place of the whisker pad counts from a reference image: the first one after the start of pyRIS or after a changed setting of the method. Its motion from one image to the next needs none.

## Follow again after the recording

With the saved images, to follow every one, or to compare two networks on the same recording:

```
uv run --extra behaviour-camera python -m pyris.engine.behaviour.offline S1-T350000_eye.avi --model face.onnx --binning 2
```

For one animal in an arena: `--arena 40`, the width in cm, with `--bright` for a bright animal.

## How fast is it?

**With the small network `cspnext_s`, every image of a camera with 30 images per second is followed.** The line below the tick box says how many are followed at your computer, and how late.

| Network, one image of 256 x 256 pixels | 2 cores | 4 cores |
|---|---|---|
| `cspnext_s` | 19 ms | 11 ms |
| `cspnext_m` | 49 ms | 28 ms |
| `hrnet_w18` | 103 ms | 64 ms |
| `resnet_50`, the one that DeepLabCut takes by default | 168 ms | 104 ms |

Measured on a PC with processors from 2014 (2 x 8 cores, 2.4 GHz). More body parts cost hardly any time: 18 in place of 3 took 4 % longer. A network can have up to 64.

**If you need the points soon, set a lower *Highest rate*.** If a network can hardly follow the camera, many images are worked on at the same time, each by one core. That gives the most images per second, but each point is known later.

<details>
<summary>The whole program, with 14 of 16 cores and other people's analyses beside it</summary>

Recordings in place of the camera, binning 2. All images were saved.

| Tracking | Image | Camera | Images followed | Points known after (median, longest) |
|---|---|---|---|---|
| `cspnext_s` | 565 x 393 | 30 per second | all | 30 ms, 52 ms |
| `cspnext_s` | 565 x 393 | 76 per second | 74 per second | 36 ms, 87 ms |
| `cspnext_s` | 565 x 393 | 100 per second | 94 to 100 per second | 24 ms, 50 to 210 ms |
| `resnet_50` in 8 bit | 322 x 431 | 30 per second | all | 64 to 72 ms, 119 ms |
| `resnet_50` in 8 bit | 322 x 431 | 76 per second | 64 to 69 per second | 170 ms, 316 ms |
| Pupil, without a network | 322 x 431 | 30 per second | all | 8 ms, 51 ms |

**The tracking gives way to everything else.** With 16 other programs that kept all 16 cores busy, every image was saved, also at 200 per second, and 69 of 76 images per second were followed, half of them within 53 ms.

</details>

## Please cite

If you used a network of **DeepLabCut**: [Mathis et al. 2018](https://doi.org/10.1038/s41593-018-0209-y). More: [Built on](built-on.md).
