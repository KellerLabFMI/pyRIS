# Z series

Look at a stack in 3D, sharpen it, and find its spines. All of this is in the [Data viewer](data-viewer.md). It works with two-photon and confocal stacks, also those of other microscopes.

**Recordings are only read, never changed.** While anything is recorded, nothing is calculated here; it goes on by itself afterwards.

| Button | What you get |
|---|---|
| (by itself) | [a check](#what-pyris-checks) for movement and lost depths |
| **Average each depth** | [one clean image for each depth](#average-each-depth) |
| **Deconvolve** | [the same, sharpened](#sharpen-it) |
| **Hologram** | [any stack in 3D](#hologram), also in a [VR headset](#in-a-vr-headset) |
| **Spine3D** | [dendrites and spines](#spine3d), counted and measured. Experimental |
| **Size of a pixel** | [find it](#size-of-a-pixel), if the file does not say |

## What pyRIS checks

As soon as you open a z series, a line above the images says what was found:

| Found | What pyRIS does |
|---|---|
| **The image moves with z**, because the stage is tilted or the animal moved | shows all depths in line. ROIs stay on what they were drawn on. Untick *Depths in line* to see the images as recorded |
| **Some frames show the depth beside their own**, because the stage was late or the brain moved up or down | uses them at the depth that they show. If it is more than a tenth of the frames, the line is orange: check how firmly the head and the window are held |
| **To look at** (orange) | depths with hardly any light, depths nearly the same as the one before, lost frames, or too little to see for a check |

<details>
<summary>What the check cannot know</summary>

- If most dendrites of a field run obliquely the same way, they look like a tilted axis and would be made upright. Compare with other recordings of the setup: a tilted axis is the same in all of them. An even movement is taken out only if all parts of the field show it.
- Shifts below about 0.3 µm during a depth or from one depth to the next, or 0.5 µm through the whole stack, are left as they are. So are larger ones if the images are so dim that it could be nothing but noise.
- A depth that hardly any frame shows gets what is between its neighbours.
- Until the size of a pixel is known, the check counts in pixels.

</details>

## Average each depth

Tick it to see the mean of all frames of each depth, lined up with each other. The slider, the arrow keys and *Play* then go from depth to depth.

*Average*, the number of frames, is something else: it stays within a depth and does not line them up.

## Sharpen it

**Deconvolve** takes the blur of the microscope out of these means, as far as the noise allows. It uses the [PSF](two-photon.md#psf) that was measured on this setup. *Show without it* goes back, so that you can compare. The file, the traces and ΔF/F do not change.

**No PSF measured?** pyRIS asks if it may **infer** one from the images. It takes the blur of the thinnest dendrites and axons. That is no measurement, and rather too wide. Better measure the PSF once with beads: it can then be used for older z series, too.

> **Do not measure brightness in sharpened images.** And be careful with a PSF that is too wide: it makes structures that are not there.

<details>
<summary>Which PSF is used, and how good is an inferred one?</summary>

- pyRIS takes the PSF that the recording names, else the newest one of this setup from before the recording at about its wavelength, else a later one. The tooltip says which. Choose another one, or enter widths, in the window of [Spine3D](#spine3d).
- **An inferred PSF** needs at least 5 depths, a stack 1.5 times as deep as the blur is long, and 12 thin, bright processes. If there are fewer, pyRIS says so. It includes the thickness of these processes and what moved while a depth was recorded.
- In made-up images of thin processes it was within 10 % in z, and 20 to 30 % too wide at most sideways. If all processes are 1.5 µm thick or more, it was nearly half too wide. In real z series of the lab it was 7 to 9 µm in z and about 1 µm sideways. Whether that is the PSF of the microscope, only beads can tell.

</details>

<details>
<summary>How it is calculated, how long it takes</summary>

- Richardson-Lucy deconvolution with the fitted widths in x, y and z as a Gaussian. It is repeated until the result, blurred again, fits the images to within their noise. A dim recording is therefore sharpened less.
- Voxels have to be at most 0.6 times as large as the PSF. For a PSF of 3.5 µm in z the depths may lie at most 2.1 µm apart; for 0.55 µm in the plane, pixels may be at most 0.33 µm. The window says along which axis nothing is done.
- In tissue the PSF is wider than that of beads on a slide, so some blur stays.
- 30 depths of 200 frames (750 x 400 pixels) took 37 s on a computer with 4 cores, of which 2 s for the deconvolution itself.
- A large stack needs a lot of memory: 1.4 GB for 176 million voxels, beside its images. If too little is free, pyRIS says so before it begins.

</details>

## Hologram

A quick 3D view of any z series, with all channels in their colours. It needs no graphics card and no network.

![A z series as a hologram](screenshots/hologram.png)

| To | Do |
|---|---|
| turn, move, zoom | drag, right button, wheel. Double click: back to the first view |
| cut into it | Shift and wheel, or *From the front*. *Keep the cut where it is*, then turn it and look from the side |
| go to a place | click it. The Data viewer goes to its depth |
| change the look | *Brightest points* for thin structures, *See-through*, or *Solid* for surfaces |
| see all frames, not a quick sample | untick *Downsampled, for a quick view* |
| see what the movement does | switch between *Corrected* and *As recorded* |
| sharpen it | *Deconvolved* |
| keep a picture | *Save picture* |

**Everything looks too long in z.** That is the focus of the microscope, which is about ten times as long as it is wide. *Control the z-spread* draws z at 10.8 % of its length, so dendrites look round. It is only for viewing: the value was chosen by eye, and cells are drawn flat too.

> Each channel is brightened by itself. Do not compare brightness in this view.

<details>
<summary>More about the view</summary>

- **Contrast:** each channel has a strip with its histogram. Drag its two limits; the curve sets the gamma. Each way of showing has its own.
- *Colour by depth* gives each depth its colour. *For red-cyan glasses* makes one picture for each eye. *Turn by itself* turns it slowly. *From depth* and *To depth* show a part of the depths.
- In densely labelled tissue *Solid* shows little more than a crust. Use *Brightest points*, or move the lower limit up.
- Without *Control the z-spread*, thin structures are sharpest from above.
- The scale bar holds for the middle of the stack: what is nearer looks larger.
- *Downsampled* uses 600 frames in all, at least 8 of each depth. With 30 depths of 200 frames (750 x 400 pixels) and 4 cores, the first picture came after 2 s, the corrected one after 15 s, and that of all frames after 43 s.

</details>

### In a VR headset

The same stack in a Meta Quest 3, on black or in the room around you. The browser of the headset draws it: no app, no graphics card, and nothing is sent to a server elsewhere. *Tried in an emulated headset only, not yet in a real one.*

1. Open the hologram and press *VR headset*. A window shows an address and a code. Keep it open.
2. Connect the headset: in the **same network** as the computer, or by **USB cable** (see below).
3. Open the address in the browser of the headset. It warns that it does not know this computer, because pyRIS makes its certificate itself. Choose *Advanced*, then *Proceed*.
4. Enter the code, then choose *Show it on black* or *Show it in the room*.

| In the headset | |
|---|---|
| hold and turn | trigger or grip, or pinch with a hand |
| larger, smaller | hold with both hands and move them apart or together |
| cut into it | stick up, or *Cut* on the panel. Stick down takes it back |
| look inside | lean your head into it |
| contrast, correction, z-spread | the panel at the right |
| another way of showing | A or X |
| back to the start | B or Y |

<details>
<summary>It does not connect</summary>

- Windows asks once whether Python may be reached from the network. Somebody with administrator rights has to allow it.
- Some networks keep Wi-Fi and cable apart. A router of your own without internet works, and so does a laptop outside the network with a copy of the recording.
- A computer in several networks lists several addresses. Use the one that begins like that of the headset.
- **USB cable:** press *Connect by USB cable*, then open `https://localhost:8443` in the headset. The headset has to be in [developer mode](https://developers.meta.com/vr/documentation/native/android/mobile-device-setup-quest/), for which Meta asks for a registered developer, and the program `adb` (Android SDK Platform-Tools) has to be on the PATH of the computer. Press the button again after the cable was unplugged.
- After ten wrong codes nobody is let in until you press *New code*.

</details>

<details>
<summary>Limits and details</summary>

- Contrast and way of showing are the same in hologram and headset. Channels, colours, depths and a cut of the hologram are seen in the headset about a second later.
- It shows at most eight channels. Large stacks are sent with at most 384 points along the longest side and 16 million in all, half as many with more than four channels.
- The headset shows 72 pictures a second. If it cannot keep up, the stack is drawn coarser. Fewer channels are faster.
- What is right in front of your eyes fades, because nobody can look at it with both eyes.
- While something is recorded, the headset keeps what it has loaded, and its contrast still works.

</details>

## Spine3D

Finds dendrites and spines in 3D, and measures them. It needs a [network](#the-network). *Experimental: check its spines against the images.*

1. **Open** a z series and press *Spine3D*. The averaged depths appear in 3D: drag to turn, right button to move, wheel to zoom.
2. **Choose dendrites:** *Chosen dendrites*, then click on one in the view from above. pyRIS follows it to both ends, through all depths. Wrong? Drag a point of the line. *Take back* undoes the last change.
3. ***Show them*** hides everything else. Only these dendrites are then sharpened and searched, which is much quicker than the whole field.
4. **Spines are found by themselves.** Click a spine, or its row in the table, to see which one it is. Change *Spines from probability* to get more or fewer.
5. ***Model*** shows them as solid shapes: green dendrites, pink spines. *Images* shows the images with the finds over them.
6. ***Save results*** writes a folder with the tables `spines.csv` and `dendrites.csv` (spines per µm), the stack, and masks for further training.

### What to be careful about

- **The network decides what a spine is.** Compare only recordings that were treated in the same way.
- **A spine looks several times longer in z than it is.** Volumes and lengths are those of the image.
- **Sizes depend on the [size of a pixel](#size-of-a-pixel),** which may be an estimate.
- **Pixels must be small enough.** Spines cannot be found in images whose pixels are much larger than those of the training.

<details>
<summary>How good is it?</summary>

- With stacks of the lab (pixels of 0.27 x 0.54 µm, 2 µm between depths), the public network `DeepD3_32F` worked best with images brought to 0.135 µm: roughly 8 of 10 clear spines on bright dendrites, but few of the dim dendrites, and swellings of axons among the spines. Counted by eye in two recordings.
- One person judged 147 places in 11 such stacks. With *Spines from probability* at 0.4, 9 of 10 marks were spines, and 8 of 10 of the spines had a mark. With 0.6 as many marks were right, but only 6 of 10 spines had one.

</details>

<details>
<summary>Choosing dendrites, region, background, results: all details</summary>

- **The line** goes straight on where others cross or branch off, until its light is gone. A click on it adds a point, a right click on a point takes it away, a right click on the line all of it. You can also draw over a dendrite with the mouse held down.
- *Show them* shows only what is around the chosen ones: *To each side* in the plane, and 4 µm more above and below. *Change the choice* goes back to add more, *Everything* brings all back. The lines are also kept for the training of a network that is to find the right way where dendrites cross, in `dendrites/` in [the shared folder of Quests](quests.md#the-shared-folder). No network learns from them yet.
- **Region:** instead of dendrites, draw an ROI in the Data viewer and choose it here. A whole field at the fine pixels that the network needs is too much.
- **Movement:** *Move the depths into line* takes out what the [check](#what-pyris-checks) has found. Untick *Also an even shift* if most dendrites run obliquely the same way.
- **Background removed** takes away the light between the dendrites, which comes from other depths. Only the picture changes.
- **Model:** everything lies at its real depth and is drawn as thick in z as it is wide, because its real thickness cannot be seen.
- **The network sees the plain images** unless *Also for the network* is ticked. With made-up dendrites, more real spines were found in sharpened images, but also more that were none. The brightness of spines in the table always comes from the plain images.
- *By itself, when a z series is shown* can be switched off. *Find dendrites and spines* then starts the search.
- **Results** go into `<recording>_<channel>_3d` (chosen dendrites: `..._3d_dendrites`) beside the other records of the recording: `stack.tif` (never sharpened), `stack_sharpened.tif`, `spines.csv`, `dendrites.csv`, `training_*.tif` for more training in DeepD3, and `about.json` with all settings.
- **VR headset** shows the same as the [hologram](#in-a-vr-headset) does. Choose dendrites in the window first: of a whole field, thin spines are only a few points wide.

</details>

### The network

pyRIS runs networks of [DeepD3](https://github.com/ankilab/DeepD3) (Fernholz et al., PLoS Comput. Biol. 2024). Choose one in the window. If the field is empty, pyRIS takes the newest one that learned from the answers in [Quests](quests.md).

<details>
<summary>Bring a DeepD3 network into pyRIS</summary>

1. On the computer with DeepD3, in its environment: `pip install tf2onnx onnx onnxruntime`.
2. `python tools/deepd3/export_model.py DeepD3_lab.h5 --um-per-px 0.094`, with the size of a pixel of the training (x and y if they differ; 0 if it was trained with several: the size in the window is used then). The tool compares the new file with the network.
3. On the computer with pyRIS: `uv sync --extra find-cells-spines`, with the other extras of the setup. Then choose the `.onnx` file in the window.

</details>

<details>
<summary>What pyRIS does with its answer</summary>

DeepD3 looks at one plane at a time. pyRIS joins the planes in 3D: a spine needs a clear peak of probability, two peaks that touch are divided, and what has no dendrite within 2 µm or does not stick out of it is left out and counted.

**A second look at each mark.** Networks that were trained with the answers of [Quests](quests.md#the-networks-learn) come with one. The network is asked again at each of its marks, also where it is only 0.3 sure: in the mirror images of the plane, and in the depths above and below. What it says there, and how near a dendrite is, tell how likely a person would call it a spine. *Spines from probability* is then the limit for that, 0.6 at first. With many marks the search takes about a third longer.

One person judged 636 places in 27 z series of the lab. Learned from all tissue but one piece and tried on that piece, each in turn: of a spine and a mark that is none, the second look was more sure of the spine in 79 of 100 cases, the network alone in 66.

</details>

## Size of a pixel

Some files do not say how large a pixel is. *Size of a pixel* beside the check opens a window that says what is known and what would help most.

| Way | How exact |
|---|---|
| **A known move of the stage:** record a place, then again after a move along x, and after one along y. On a setup with pyRIS, [the Stage panel](stage.md#size-of-a-pixel) does it | a few per cent |
| **From this z series:** the thinnest processes show how long the focus is in z, optics says how wide such a focus is, and the same processes show how many pixels that is | about 20 % |

*Use this size* keeps it for all files that do not say it.

<details>
<summary>What the estimate assumes</summary>

- Only the step in z has to be right. It needs at least 12 thin, bright pieces.
- How high a pixel is beside its width follows from *The scanned field is a square*, on at first. Turn it off for a field of another shape. The dendrites then have to tell this too, on pieces that run in several directions, and the result is right only within about 28 %.
- For files of Iris, the size is kept for each zoom by itself. For a zoom without a size of its own it follows from the last one, because the field is as large as the voltages of the mirrors: check it with a move of the stage.

</details>

## Please cite

Networks of **DeepD3** in Spine3D: [Fernholz et al. 2024](https://doi.org/10.1371/journal.pcbi.1011774). *Deconvolve* is the method of [Richardson 1972](https://doi.org/10.1364/JOSA.62.000055) and [Lucy 1974](https://doi.org/10.1086/111605). More: [Built on](built-on.md).
