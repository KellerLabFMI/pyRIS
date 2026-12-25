# Quests

A page of pyRIS with three short labelling games. The networks that find spines, cells and body parts learn from the answers, one network of
each kind for the whole lab.

| Game | What is asked about | Images from |
|---|---|---|
| **Spine by me** | dendritic spines | z series of the two-photon microscopes |
| **Ring any cells?** | cells | time series of the two-photon microscopes |
| **Say cheese** | the edge of the pupil, eye, ears, paws, whiskers and other body parts | videos of the behaviour cameras |

*Quests* is in the list of pages of the widefield, the two-photon and the fiber window. It needs no hardware: any computer with pyRIS will do.
**Train models** in the start window opens it without a setup, together with a page to [train the networks](#train-from-pyris).

**On this page:** [Play](#play) · [A spine from three sides](#a-spine-from-three-sides) · [The shape of a spine](#the-shape-of-a-spine) · [Feeling adventurous?](#feeling-adventurous) · [Whose images](#whose-images) · [While something is recorded](#while-something-is-recorded) · [The shared folder](#the-shared-folder) ·
[Train from pyRIS](#train-from-pyris) · [The networks learn](#the-networks-learn) · [Who uses the networks](#who-uses-the-networks)

## Play

pyRIS marks what it believes to be a spine, a cell or a body part, and asks about one mark after the other. A round has 20 images, and ends with confetti.

| Key | Answer |
|---|---|
| Arrow right, or Enter | yes |
| Arrow left | no |
| Arrow down | cannot tell. It is no mistake: such a mark is left out of the training |
| Backspace | takes the last answer back |
| H | hides the marks |
| 3 | *Spine by me*: between the three views and [3D](#in-3d) |
| B, T, M, F | *Spine by me*, when it asks for the [shape](#the-shape-of-a-spine): stubby, thin, mushroom, filopodium |
| N | *Ring any cells?*: the picture in the middle: mean, maximum and activity together, or only the maximum |
| S | skips this image, without an answer |

After the last mark it asks whether one is missing. If so, click it; the arrow to the right says that none is. In *Spine by me* the mouse wheel turns through the depths.

In *Ring any cells?* you are asked about at most 8 cells of an image: the 5 clearest, and some of the others. The rest has a dashed outline at the end: click those that are cells.

- **Contrast:** every picture is as bright as what is asked about needs it. *Auto* and the two limits, below the right picture, are those of all images in pyRIS.
- **The pictures:** a spine [from three sides](#a-spine-from-three-sides); a cell in the mean image, in the image of the activity, and between them in a
  picture of mean, maximum projection and activity together, with its ΔF/F over time. A small picture shows what is around.
- **Mean, maximum and activity together** (*Ring any cells?*, in the middle): each of the three is made even first, which means: how far a pixel is above what is around it, in units of how
  much the brightness varies there. So a dim cell is seen beside a bright one, and a silent one beside an active one. The search for cells in the Data viewer uses the same picture.
  *Only maximum* below it, or N, shows the maximum projection of the time series as it is.
- **The gear** opens the rest: your name, whose images you see, how many images of each setup are answered, and when the next network comes.

Your name stands in the names of your answers. You see each image once, first those that nobody has answered; every eighth is one that somebody else has answered, to see
how often two people say the same.

## A spine from three sides

While *Spine by me* asks about a mark, four short lines point at it in each picture:

| Picture | What it shows |
|---|---|
| **From above, all depths** | the brightest of all depths. The dendrite runs from left to right |
| **Along the dendrite**, below it | z from top to bottom: a cut parallel to the dendrite, about 4 times as wide as it is |
| **Across**, beside it | z from left to right: a cut across the dendrite at the mark |
| **This depth**, at the right | the image of one depth. The mouse wheel shows the others |

A spine that points straight up or down can hardly be told from a swelling of the dendrite from above. In the two cuts it stands out from it. That needs small steps in z:
1 µm or less is better than 2 µm.

- **z is drawn at 10.8 % of its length** in the two cuts, because the microscope blurs so much more in z: a dendrite looks about round then. The bar gives real µm in z.
- **Deconvolved:** what the microscope has blurred is put back. The PSF is found in the images themselves; hold the mouse on the box to see how large it is, or why there is none.
- **Background removed:** what lies between the bright structures of each depth is taken away. The dendrites themselves are left out when it is measured, so they keep their light.

### In 3D

Choose **3D** below the pictures, or press 3, to see what is around the mark from every side: drag to turn it, wheel to zoom, right button to move it, and a double click
goes back to the first view. The four lines point at the mark from wherever you look. Question, answers and arrow keys stay the same, and the image of one depth stays
at the right. It shows 9 µm to each side and 12 µm up and down, with the contrast and the colours of the other pictures.

**Control the z-spread** is on at first: z is drawn at 10.8 % of its length. Untick it to see how long everything really looks in z.

*Deconvolved* and *Background removed* change this view too. Untick them to see what was recorded. They are only to look at: the network learns from the images as they were recorded, averaged over the frames of each depth.
Questions that were made before have no such views, and show the depth of the mark with the one before and the one after.

## The shape of a spine

After each yes, *Spine by me* asks which shape the spine has. Click a drawing or press its letter; the arrow down, or *Cannot tell*, if the shape is not clear.
It is still a spine then. The drawings are all to one scale.

| | Stubby (B) | Thin (T) | Mushroom (M) | Filopodium (F) |
|---|---|---|---|---|
| Looks | short and thick, without a neck | long thin neck, small head | large head on a neck | long and thin, without a head |
| Length (µm) | 0.44 ± 0.15 | 0.98 ± 0.42 | 1.5 ± 0.25 | > 2 |
| Neck length (µm) | | 0.51 ± 0.34 | 0.43 ± 0.21 | |
| Neck width (µm) | | 0.10 ± 0.03 | 0.20 ± 0.07 | |
| Head diameter (µm) | 0.32 ± 0.13 (whole) | 0.4 | 0.8 | < 0.3 (whole) |
| Volume (µm³) | 0.03 ± 0.01 | 0.04 ± 0.02 | 0.29 ± 0.13 | |
| Surface (µm²) | 0.45 ± 0.14 | 0.59 ± 0.29 | 2.7 ± 0.93 | |

The sizes are from table 1 of [Alimohamadi et al. 2021](https://doi.org/10.3389/fphys.2021.657074), which puts together
[Harris et al. 1992](https://doi.org/10.1523/JNEUROSCI.12-07-02685.1992) and others: mostly electron microscopy of the hippocampus of rats. The head diameters of thin and mushroom spines
are calculated from the volumes of the heads there, as if they were balls.

**They are to compare with only.** Nothing is measured in your image, and it cannot show these sizes: a neck is thinner than the focus of a two-photon microscope, and the focus is
several µm long in z, so volumes, surfaces and small heads look much larger than they are. In the cortex the shapes also run into each other
([Arellano et al. 2007](https://doi.org/10.3389/neuro.01.1.1.010.2007)): if you cannot decide, say so.

A missing spine that you click at the end is not asked for its shape. The shapes are saved with your answer. No network learns from them yet: the training of the spine network uses yes, no and
cannot tell, as before.

## Feeling adventurous?

This button above the answers (A) opens tools to put right what is proposed, before you answer. They stay open until you close them. Without them a "yes" means the
outline as it is drawn.

| | Ring any cells? | Spine by me |
|---|---|---|
| Click | draws the outline from there | the spine is there: from above, or in the depth of the picture at the right |
| Drag, or Shift and an arrow key | moves the outline | moves the four lines |
| Mouse wheel, + and − | enlarges and shrinks it | |
| **Draw** (D) | a new outline by hand: in one stroke, or corner by corner. A double click ends it, the right mouse button takes the last corner back, Esc gives up | |
| **Reset** (R) | the outline as it was proposed | the place as it was proposed |
| Backspace | takes the last change back | the same |

At the end, a click on a cell that has an outline chooses it (blue) to be put right, and a click where none is adds one. In *Say cheese* a click puts a body part right anyway.

**After one click** the outline expands from there, until it comes to the edge of the cell. Where that is, the network has said when it looked for the cells: of each pixel,
whether it belongs to a cell, and in which direction its middle is. The brightness and the usual size of the cells in this image count as well, so there is a sensible outline
also where hardly anything can be seen. How well it fits was measured on public recordings in which people have outlined the cells: of the area that is in either outline, that of the
person or this one, 68 % is in both (a circle of the usual size: 63 %; all pixels in a box above the best brightness limit: 52 %). If it is wrong, draw it.

An outline takes nothing from another cell that has one already. It is saved as it is seen: a numbered mask, from which Cellpose learns.

## Whose images

- **All setups of the lab, in turn:** every pyRIS enters its finished recordings in a list in the shared folder. The next image comes from the setup with the fewest answers.
  So the network sees all of them: the cameras look at the mouse from different sides, some closer than others, and each microscope has its own pixels. New images are
  made of the newest 200 recordings of each setup.
  A recording on a file server can be used everywhere. One on the disk of a setup can only be read there, so its images are made when somebody opens *Quests* at that setup;
  from then on everybody sees them.
- **A folder of your own:** any folder with recordings, three levels deep.

New images are made of the recordings while you play. The recordings are only read. The first images come with pyRIS, in the folder `quests/`: 24 with
spines and 10 of mice from the side. Everybody can see them, so they tell nothing of the recording that they come from. Cells come only from your recordings.

## While something is recorded

Recordings come first. While this computer records, in this pyRIS or in another one, the page does nothing at all: the game pauses, no file is read, and the
process that makes images is ended at once, within a tenth of a second. Afterwards the same image goes on, and answers that were given before are saved. Nothing of the
page is loaded before somebody opens it, and not during a recording either.

When you go to another page, for example to the live view, the game rests too: no new images are made until you come back. Your answers are still saved.

To play while a setup records, open pyRIS on another computer.

## The shared folder

`quest_folder` in the lab's private `rigs/lab.yaml` ([private settings](setups-and-devices.md#private-settings)). The public file has a dummy, a folder of pyRIS on the same
computer. `quest_parts` in the same file are the body parts that *Say cheese* asks about beside those that its network finds already.

| In the folder | What it is |
|---|---|
| `recordings/<setup>/` | the list of recordings: a small file for each, with its path |
| `<game>/<setup>/<question>.npz` | an image and what is proposed in it. Made once, never changed |
| `<game>/<setup>/<question>.<person>.npz` | what this person has answered |
| `<game>/networks/` | the networks, with how good each one is (`.json`) |
| `<game>/training.json` | how far the training is |
| `settings.json` | how many new images it takes until a network learns |

`<game>` is `spines`, `cells` or `pose`. What is in the files: `src/pyris/engine/quests/files.py`.

If the folder cannot be reached, the page says so and keeps the answers. Those that are left when pyRIS is closed wait on this computer (`data/quest_answers`) and go to the
folder the next time the page is open.

## Train from pyRIS

Start pyRIS, choose who you are, and press **Train models** in place of *Next*. No setup is needed, and no device is used. The window has two pages: *Quests*, and *Training*.
Use a computer with a graphics card for the training; to play, any will do.

*Training* shows for each game how many images are answered and by whom, how far a training is, on this or on another computer, and all networks so far with what they
found in recordings that were kept out of the training.

- **Train now** learns from all answers so far, however few are new. The new network is used only if it is clearly better, as always (see below).
- **Train by itself after enough new answers:** as long as the window is open, a training begins after 100 new images of a game, later after a quarter more. You can play meanwhile.
- **New images before a training:** another number in place of these 100. It stands in the shared folder and counts for each game, on all computers of the lab. *Train now* does not wait for them.
- **Stop** ends a training, and switches *Train by itself* off. Closing the window ends it too, after a question. The networks so far stay as they are.
- **Choose the first network:** spines and cells need one to begin with (see below).

While this computer records, nothing is trained on it. A training that was ended for that begins anew afterwards.

**The programs for the training** are not part of pyRIS (see [their environment](#the-networks-learn)): about 3 GB to download, 9 GB on the disk, and more for the cache of the installer. The page says if they are missing. *Install* fetches them from
conda-forge into `pyris_training/programs` in the folder of the user; it needs micromamba, or a conda that is there already. The button beside it copies the command. An
environment that was made by hand with the name `quests` is found by itself; any other one can be chosen.

## The networks learn

One program trains all three. The page *Training* starts it. It can also be started by hand, on a computer with a graphics card, in a copy of pyRIS, and then goes on until Ctrl+C:

```
python tools/quests/trainer.py <shared folder>
```

It looks into the folder every minute. It trains a network as soon as 100 images of its game are answered, and again after every 100 more, later after a quarter more. The page
*Training* sets [another number](#train-from-pyris).

- **A new network is used only if it is clearly better.** One of five places in the brain (for the cameras: one of five recordings) is never trained with. The old and the new
  network are compared there. So answers in at least two recordings are needed, and at least 30 spines, cells or points to find in those that are kept apart. A small difference
  can be chance: instead of 100 errors, it may make 86 at most. And it has to find at least nine tenths of what the old one finds: a network that marks hardly anything is seldom wrong.
- It takes at least 5 spines and 5 marks that are none, or 10 images with body parts.
- The newest answer to an image counts.
- A cell whose outline a person has put right is learned with that outline. The answers also say how each one came about, so one can see what this work is worth:
  `python tools/cellpose/training.py LABELS OLD.onnx NEW --turns 4`, and the same with `--proposed`, which learns the outlines as they were before. `overlap` in the results says how
  well the outlines of the networks fit those of the people.
- If this computer begins to record, the training is ended, and begins anew afterwards.
- Several computers can look at the same folder. With `--once` the program ends when nothing is left to do, for example as a job of a cluster.
- Its own files are in `pyris_training/quests` in the folder of the user (`--work` for another one).

**The first network.** Body parts need none. Spines and cells are trained further from a network that is there already, which is put into the folder once:

```
python tools/quests/trainer.py <shared folder> --begin spines DeepD3_32F.h5
python tools/quests/trainer.py <shared folder> --begin cells cells.onnx
```

For spines that is a network of [DeepD3](https://github.com/ankilab/DeepD3). For cells it is one of [Cellpose](https://github.com/MouseLand/cellpose) 3, made with
`tools/cellpose/export_model.py`, with its `.pth` beside it. The networks that come with Cellpose were trained with images under CC-BY-NC, so neither they nor those that
are trained further from them are in this repository.

**Its environment** has PyTorch, DeepLabCut 3 and Cellpose 3. All of it comes from conda-forge; `--override-channels` keeps the `defaults` channel out, for which the lab has
no license. With [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html), about 3 GB on Windows:

```
micromamba create -n quests -c conda-forge --override-channels python=3.11 "deeplabcut>=3.0" cellpose=3.1 "pytorch=2.5.*=cuda126*" onnx onnxruntime h5py
micromamba run -n quests python tools/quests/trainer.py <shared folder>
```

PyTorch 2.5 also runs on cards from before 2018 (GTX 10). Newer cards may need a newer one.

**Tried so far,** on Windows with a GTX 1080: spines with the answers of a person (84 images, 15 minutes, 4.5 GB of its memory), and cells with made-up answers (48 images,
7 minutes, 3.7 GB). Body parts only with made-up answers and without a graphics card.

## Who uses the networks

The newest one is used without choosing a file. It needs the extra `spines` (`uv sync --extra spines`, with the other extras of the setup). Each computer has its own copy, which
it renews only while it does not record, so a file server that is away stops nothing.

| Where | What it does |
|---|---|
| [3D view of a z series](two-photon.md#z-series-in-3d-experimental) | finds dendrites and spines as soon as the z series is shown |
| [Data viewer, time series](two-photon.md#rois-of-cells-found-by-themselves-experimental) | finds the cells, which become ROIs |
| Quests | proposes the marks |
| [Behaviour camera](behaviour-camera.md) | only when its file is chosen there |

A tick box switches the automatic search off, and a file can be chosen instead. Nothing is searched while something is recorded.

**To take a network back,** delete its `.json` in `<game>/networks`: from then on everybody uses the one before it.
