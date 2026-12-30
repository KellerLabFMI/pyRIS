# Quests

Short labelling games. The networks that find spines, cells and body parts learn from the answers, one network of each kind for the whole lab.

| Game | What is asked about | Images from |
|---|---|---|
| **Spine by me** | dendritic spines | [z series](z-series.md) of the two-photon microscopes |
| **Ring any cells?** | cells | [time series](cells.md) of the two-photon microscopes |
| **Say cheese** | the edge of the pupil, eye, ears, paws, whiskers and other body parts | videos of the [behaviour cameras](behaviour-camera.md) |

Your lab can also describe [quests of its own](own-quests.md), with its own images, question and network.

It needs no hardware: any computer with pyRIS will do. Open the page *Quests* in the imaging window, or press **Train models** in the start window, which needs no setup.

| Section | |
|---|---|
| [Play](#play) | keys and answers |
| [Spine by me](#spine-by-me) | three sides, 3D, shapes, VR |
| [Correct an outline](#correct-an-outline) | *Feeling adventurous?* |
| [Whose images](#whose-images) | and what happens while something is recorded |
| [Train the networks](#train-from-pyris) | by a click, or [by hand](#the-networks-learn) |
| [Train on another computer](train-elsewhere.md) | without a graphics card in the lab |
| [Who uses the networks](#who-uses-the-networks) | where they work for you |
| [Quests of your own](own-quests.md) | a form, templates of ROIs, own code |

## Play

pyRIS marks what it believes to be a spine, a cell or a body part, and asks about one mark after the other. A round has 20 images, and ends with confetti.

| Key | Answer |
|---|---|
| **Arrow right**, or Enter | yes |
| **Arrow left** | no |
| **Arrow down** | cannot tell. It is no mistake: such a mark is left out of the training |
| **Backspace** | takes the last answer back |
| Space | skips this image |
| T | hides the marks |
| 3 | another view |

After the last mark it asks whether one is missing. If so, click it; the arrow to the right says that none is.

*All quests* at the top left brings you back to all games; a round goes on where you left it. **Options** at the top right has your name, whose images you see, how many are answered, and when the next network comes.

<details>
<summary>All keys</summary>

A small keyboard above the contrast shows what each key does at this moment. The button in its corner brings it back and hides it.

| Key | |
|---|---|
| T, H | hides the marks, until you press it again. Held down: as long as you hold it |
| 3, N | *Spine by me*: between the three views and [3D](#in-3d). *Ring any cells?*: the picture in the middle, with mean, maximum and activity together, or only the maximum |
| Q | yes |
| Q, W, E, R | *Spine by me*: yes, and its [shape](#the-shape-of-a-spine): stubby, thin, mushroom, filopodium |
| F | no. At the end: none is missing |
| D | cannot tell |
| A | the tools of [Feeling adventurous?](#correct-an-outline) |
| Space, S | skips this image, without an answer |

</details>

<details>
<summary>The pictures of Ring any cells?</summary>

- A cell is shown in the mean image, in the image of the activity, and between them in a picture of mean, maximum projection and activity together, with its ΔF/F over time. A small picture shows what is around.
- **Mean, maximum and activity together:** each of the three is made even first, so a dim cell is seen beside a bright one, and a silent one beside an active one. The search for cells in the Data viewer uses the same picture. *Only maximum* below it shows the maximum projection of the time series as it is.
- You are asked about at most 8 cells of an image: the 5 clearest, and some of the others. The rest has a dashed outline at the end: click those that are cells.

</details>

You see each image once, first those that nobody has answered. Every eighth is one that somebody else has answered, to see how often two people say the same.

## Spine by me

### A spine from three sides

![Is this a spine?](screenshots/quests_spines.png)

Four short lines point at the mark in each picture:

| Picture | What it shows |
|---|---|
| **From above, all depths** | the brightest of all depths. The dendrite runs from left to right |
| **Along the dendrite**, below it | z from top to bottom: a cut parallel to the dendrite |
| **Across**, beside it | z from left to right: a cut across the dendrite at the mark |
| **This depth**, at the right | the image of one depth. The mouse wheel shows the others |

**Why the two cuts?** From above, a spine that points straight up or down can hardly be told from a swelling of the dendrite. In the cuts it stands out from it. That needs small steps in z: 1 µm or less is better than 2 µm.

So you are also asked about **bright spots on a dendrite**, at most one for each image. No network has marked these. Say *Cannot tell* if the cuts and 3D do not show it.

- **z is drawn at 10.8 % of its length** in the cuts, because the microscope blurs so much more in z. The bar gives real µm.
- **Deconvolved:** what the microscope has blurred is put back. The PSF is found in the images themselves; hold the mouse on the box to see how large it is, or why there is none.
- **Background removed:** what lies between the bright structures of each depth is taken away.

### In 3D

**3D** below the pictures, or the key 3, shows the surroundings of the mark twice, side by side. Drag to turn, wheel to zoom, right button to move, double click for the first view.

- **Hologram:** the images themselves, seen through.
- **Reconstruction:** the dendrites and the marks as solid shapes. The mark that is asked about is white. An axon can be among the dendrites, and a dim dendrite can be missing.

**If the two differ, believe the hologram.** Everything here is only to look at: the network learns from the images as they were recorded. Untick *Control the z-spread* to see how long everything really looks in z.

### The shape of a spine

Click a drawing or press its letter, and you say in one step that it is a spine and which shape it has. If the shape is not clear, press the arrow to the right.

| | Stubby (Q) | Thin (W) | Mushroom (E) | Filopodium (R) |
|---|---|---|---|---|
| Looks | short and thick, almost without a neck | long thin neck, small head | large head on a neck | long and thin, without a head |
| Length (µm) | 0.85 (0.61 to 1.32) | 2.0 (1.5 to 2.5) | 2.3 (2.0 to 2.7) | 1.7 (1.1 to 2.1) |
| Neck length (µm) | 0.15 (0.10 to 0.20) | 1.3 (0.9 to 1.8) | 1.2 (0.8 to 1.6) | |
| Head diameter (µm) | 0.44 (0.35 to 0.56) | 0.44 (0.39 to 0.49) | 0.70 (0.64 to 0.78) | |
| Volume (µm³) | 0.05 (0.02 to 0.10) | 0.06 (0.04 to 0.08) | 0.21 (0.17 to 0.29) | 0.04 (0.02 to 0.05) |
| Surface (µm²) | 0.77 (0.46 to 1.44) | 1.1 (0.9 to 1.4) | 2.5 (2.1 to 3.0) | 0.84 (0.54 to 1.0) |
| Spines measured | 235 | 2,884 | 575 | 44 |

> **These sizes are to compare with only.** Your image cannot show them: a neck is thinner than the focus of a two-photon microscope, so small heads look much larger than they are. In the cortex the shapes also run into each other ([Ofer et al. 2021](https://doi.org/10.1002/dneu.22829)). If you cannot decide, say so.

The shapes are saved with your answer. No network learns from them yet.

<details>
<summary>Where the sizes come from</summary>

The median, and the range of the middle half, of 3,738 spines in the somatosensory cortex of one young adult mouse. They were measured for pyRIS in the open electron microscopy of [Kasthuri et al. 2015](https://doi.org/10.1016/j.cell.2015.06.054), with [this script](https://github.com/KellerLabFMI/pyRIS/blob/38d9d144/tools/quests/cortex_spines.py) from an earlier version of pyRIS. Nobody has said there which shape a spine has, so usual rules decide:

- **Stubby:** the neck is shorter than 0.25 µm. This limit was chosen for pyRIS.
- **Mushroom:** the head has a diameter of at least 0.6 µm ([Harris et al. 1992](https://doi.org/10.1523/JNEUROSCI.12-07-02685.1992)). A smaller head on a neck is **thin**.
- **Filopodium:** more than 3 times as long as wide, and nowhere 1.5 times as wide as its neck; close to the rule of [Vardalaki et al. 2022](https://doi.org/10.1038/s41586-022-05483-6). There are few in an adult mouse, so these sizes are the least certain.

</details>

### In a VR headset

**VR**, beside *3D*, shows the dendrite in a Meta Quest 3, with **all its marks at once**. You answer them in any order, move them and add missing ones with your hands. The headset is connected as for [the hologram](z-series.md#in-a-vr-headset). Tried in an emulated headset only.

| In the headset | With a controller | With bare hands |
|---|---|---|
| this mark is a spine | tip at the mark, trigger | pinch at the mark |
| it is none | A or X | choose *No spine* on the panel, then pinch |
| not clear | B or Y | choose *Not clear* on the panel, then pinch |
| move a mark (it is a spine then) | hold the trigger | hold the pinch |
| add one | trigger where no mark is | pinch where no mark is |
| the shape of a spine | tip at the spine, stick left or right; or on the panel | on the panel, for the last spine |
| take back | press the stick | *Take back* on the panel |
| hold and turn the dendrite | grip; both grips make it larger or smaller | pinch where nothing is bright |

At the end choose *Done, none missing*, or *Done, not sure* if a spine may have no mark. Marks that you leave open are not learned from.

<details>
<summary>Signs, longer dendrites, reconstruction, how answers from VR are saved</summary>

- **Signs:** a ring in short pieces is not answered yet, a whole one is a spine, two halves are not clear, a cross is none. A mark that you set or move goes to the brightest place beside the tip.
- **Longer dendrites:** up to about 44 µm of a dendrite in one piece instead of an image of 17 µm. pyRIS makes these from your z series when you ask for them, which can take a minute, and shows them only in VR. What is more than 5 µm away from the dendrite is not shown, and nothing is learned from it.
- **Reconstruction:** the dendrite and its spines as solid shapes in place of the images. All marks are there but those that you have said are none, so a mark is no proof of a spine. **If the two differ, believe the images.**
- **Saved under your name with `-vr`,** for example `Anna-vr`, so that answers from VR and from the screen can be compared. A spine without a shape is saved as *shape unclear*.
- **VR shows no more than was recorded.** A spine that points straight up or down is as uncertain there as on the screen.
- *Back to the screen* keeps what you said about this image, and you go on with the rest. A longer dendrite is put back.

</details>

## Correct an outline

Without this a "yes" means the outline as it is drawn. **Feeling adventurous?** (A) opens tools to put it right before you answer.

| Tool | What it does |
|---|---|
| Click | draws the outline from there |
| Drag, or Shift and an arrow key | moves the outline |
| V and C, or + and − | enlarges and shrinks it, by a pixel. In *Ring any cells?* the mouse wheel does it as well |
| **Draw** (B) | a new outline by hand: in one stroke, or corner by corner. A double click ends it, the right mouse button takes the last corner back, Esc gives up |
| **Remove** (X) | this is no cell or no spine: its outline goes |
| **Reset** (Z) | the outline as it was proposed |
| Backspace | takes the last change back |

At the end, a click on a cell or spine that has an outline chooses it to be put right, and a click where none is adds one. In *Say cheese* a click puts a body part right anyway.

<details>
<summary>How the outline is found after one click</summary>

- **A cell:** the outline expands from there until it comes to the edge of the cell, as the network has seen it when it looked for the cells. The brightness and the usual size of the cells in this image count as well. Measured on public recordings in which people have outlined the cells: of the area that is in either outline, that of the person or this one, 68 % is in both (a circle of the usual size: 63 %; all pixels in a box above the best brightness limit: 52 %).
- **A spine:** the outline spreads from the brightest place there to all sides, up to 0.8 µm, until the light has gone down to 60 % or gets brighter again. So it ends in the dip before the dendrite. On made-up spines of known size beside a dendrite, 64 % of the area that is in either was in both. On real spines it has not been compared with outlines of people yet.
- A drawn outline of a spine counts in each depth in which it is bright. An outline takes nothing from another cell that has one already. It is saved as it is seen: a numbered mask, from which Cellpose learns.

</details>

## Whose images

- **All setups of the lab, in turn:** every pyRIS enters its finished recordings in a list in the [shared folder](#the-shared-folder). The next image comes from the setup with the fewest answers, so the network sees all of them.
- **A folder of your own:** any folder with recordings, three levels deep.

New images are made while you play; the recordings are only read. The first images come with pyRIS: 24 with spines and 10 of mice from the side. Cells come only from your recordings.

<details>
<summary>Recordings on the disk of a setup</summary>

A recording on a file server can be used everywhere. One on the disk of a setup can only be read there, so its images are made when somebody opens *Quests* at that setup; from then on everybody sees them. New images are made of the newest 200 recordings of each setup.

</details>

### While something is recorded

**Recordings come first.** While this computer records, the page does nothing at all: the game pauses, no file is read, and the process that makes images is ended within a tenth of a second. Afterwards the same image goes on. To play while a setup records, open pyRIS on another computer.

## Train from pyRIS

Press **Train models** in the start window, on a computer with a graphics card, and open the page *Training*. It shows for each game how many images are answered, how far a training is, on this or on another computer, and how good the networks so far are.

- ***Train now*** learns from all answers so far. The new network is used only if it is [clearly better](#the-networks-learn).
- ***Train by itself after enough new answers*:** as long as the window is open, a training begins after 100 new images of a game, later after a quarter more. ***New images before a training*** sets another number, for all computers of the lab.
- ***Stop*** ends a training, and switches *Train by itself* off. The networks so far stay as they are.
- ***Choose the first network*:** spines and cells need [one to begin with](#the-first-network).

**The programs for the training** are not part of pyRIS: about 3 GB to download, 9 GB on the disk. The page says if they are missing. *Install* fetches them from conda-forge into `pyris_training/programs` in the folder of the user. It needs micromamba, or a conda that is there already.

While this computer records, nothing is trained on it.

**No graphics card in the lab?** [Train on another computer](train-elsewhere.md), for example a rented one.

## Who uses the networks

The newest one is used without choosing a file. It needs `uv sync --extra find-cells-spines`, with the other extras of the setup.

| Where | What it does |
|---|---|
| [3D view of a z series](z-series.md#spine3d) | finds dendrites and spines as soon as the z series is shown |
| [Data viewer, time series](cells.md) | finds the cells, which become ROIs |
| [Data viewer, widefield](widefield-rois.md#auto-rois) | lays the template of a quest *Place a template* over the brain; its ROIs can be used at once |
| Quests | proposes the marks |
| [Behaviour camera](body-tracking.md) | only when its file is chosen there |

A tick box switches the automatic search off, and a file can be chosen instead. Nothing is searched while something is recorded. Each computer has its own copy, so a file server that is away stops nothing.

**To take a network back,** delete its `.json` in `<game>/networks` of the shared folder: from then on everybody uses the one before it.

## For the person who looks after it

### The shared folder

`quest_folder` in the lab's [private settings](lab-config.md). The public file has a dummy, a folder on the same computer. `quest_parts` in the same file are the body parts that *Say cheese* asks about beside those that its network finds already.

If the folder cannot be reached, the page says so and keeps the answers. Those that are left when pyRIS is closed wait on this computer (`data/quest_answers`) and go to the folder the next time.

<details>
<summary>What is in the folder</summary>

`<game>` is `spines`, `cells`, `pose`, or the name of a quest of your own. What is in the files: `src/pyris/engine/quests/files.py`.

| In the folder | What it is |
|---|---|
| `recordings/<setup>/` | the list of recordings: a small file for each, with its path |
| `<game>/<setup>/<question>.npz` | an image and what is proposed in it. Made once, never changed |
| `<game>/<setup>/<question>.<person>.npz` | what this person has answered; `<person>-vr` in a VR headset. Questions with a number from 1000 on are longer dendrites |
| `<game>/networks/` | the networks, with how good each one is (`.json`) |
| `<game>/training.json` | how far the training is |
| `dendrites/<setup>/` | dendrites that were chosen and corrected in the 3D window: images (`.npz`) and the lines of each person (`.json`), see `src/pyris/engine/twophoton/corrected.py` |
| `own/<quest>/` | the description of a [quest of your own](own-quests.md), and its code if it has some |
| `settings.json` | how many new images it takes until a network learns |

</details>

### The networks learn

One program trains all of them. The page *Training* starts it. By hand, it goes on until Ctrl+C and looks into the folder every minute:

```
python tools/quests/trainer.py <shared folder>
```

**A new network is used only if it is clearly better.** One of five places in the brain (for the cameras: one of five recordings) is never trained with. The old and the new network are compared there. Instead of 100 errors, the new one may make 86 at most, and it has to find at least nine tenths of what the old one finds.

<details>
<summary>What it takes, and what else is learned</summary>

- Answers in at least two recordings, and at least 30 spines, cells or points to find in those that are kept apart. At least 5 spines and 5 marks that are none, or 10 images with body parts.
- **Spines get [a second look](z-series.md#the-network) as well.** Your answers also say which marks of a network are spines, and from that it is learned to weigh each mark once more. It needs far fewer answers than a network. So each training compares three: the network in use, the same one with a second look learned from all answers, and the new one with its own.
- The newest answer to an image counts.
- A cell whose outline a person has put right is learned with that outline. To see what this work is worth: `python tools/cellpose/training.py LABELS OLD.onnx NEW --turns 4`, and the same with `--proposed`, which learns the outlines as they were before. `overlap` in the results says how well the outlines of the networks fit those of the people.
- If this computer begins to record, the training is ended, and begins anew afterwards.
- Several computers can look at the same folder. With `--once` the program ends when nothing is left to do, for example as a job of a cluster.
- Its own files are in `pyris_training/quests` in the folder of the user (`--work` for another one).

**Tried so far,** on Windows with a GTX 1080: spines with the answers of a person (84 images, 15 minutes, 4.5 GB of its memory), and cells with made-up answers (48 images, 7 minutes, 3.7 GB). Body parts only with made-up answers and without a graphics card.

</details>

### The first network

Body parts need none. Spines and cells are trained further from a network that is there already, which is put into the folder once, on the page *Training* or by hand:

```
python tools/quests/trainer.py <shared folder> --begin spines DeepD3_32F.h5
python tools/quests/trainer.py <shared folder> --begin cells cells.onnx
```

- **Spines:** a network of [DeepD3](https://github.com/ankilab/DeepD3).
- **Cells:** one of [Cellpose](https://github.com/MouseLand/cellpose) 3, made with `tools/cellpose/export_model.py`, with its `.pth` beside it. The networks that come with Cellpose were trained with images under CC-BY-NC, so neither they nor those that are trained further from them are in this repository.

### The environment by hand

PyTorch, DeepLabCut 3 and Cellpose 3, all from conda-forge. `--override-channels` keeps the `defaults` channel out, which needs a license. With [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html):

```
micromamba create -n quests -c conda-forge --override-channels python=3.11 "deeplabcut>=3.0" cellpose=3.1 "pytorch=2.5.*=cuda126*" onnx onnxruntime h5py timm
micromamba run -n quests python tools/quests/trainer.py <shared folder>
```

An environment with the name `quests` is found by the page *Training*; any other one can be chosen there. PyTorch 2.5 also runs on cards from before 2018 (GTX 10). Newer cards may need a newer one.

### The folder models

All networks on a computer are in the folder `models` of pyRIS. Copy a network there, and it is used the next time pyRIS starts:

| In `models` | What it is |
|---|---|
| `spines/`, `cells/` | networks of your own, used as long as the shared folder has none for this game. If there are several `.onnx` files, the last by name counts, so name them by date, as the training does (`2026-12-25_083200.onnx`) |
| `behaviour/` | those of the [behaviour camera](body-tracking.md#networks-that-come-with-pyris), to choose from in its window |
| `widefield/` | the network that places the [ready-made grid over the cortex](widefield-rois.md#auto-rois). It comes with pyRIS |
| `from_quests/` | copies of the newest ones in the shared folder. pyRIS makes and deletes them, so put nothing there |

Git leaves out all but the three that come with pyRIS.
