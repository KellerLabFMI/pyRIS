# Quests

A page of pyRIS with three short labelling games. The networks that find spines, cells and body parts learn from the answers, one network of
each kind for the whole lab.

| Game | What is asked about | Images from |
|---|---|---|
| **Spine by me** | dendritic spines | z series of the two-photon microscopes |
| **Ring any cells?** | cells | time series of the two-photon microscopes |
| **Say cheese** | the edge of the pupil, eye, ears, paws, whiskers and other body parts | videos of the behaviour cameras |

Your lab can also describe [quests of its own](#quests-of-your-own), with its own images, question and network.

*Quests* is in the list of pages of the widefield, the two-photon and the fiber window. It needs no hardware: any computer with pyRIS will do.
**Train models** in the start window opens it without a setup, together with a page to [train the networks](#train-from-pyris).

**On this page:** [Play](#play) · [A spine from three sides](#a-spine-from-three-sides) · [The shape of a spine](#the-shape-of-a-spine) · [Feeling adventurous?](#feeling-adventurous) · [Whose images](#whose-images) · [While something is recorded](#while-something-is-recorded) · [The shared folder](#the-shared-folder) ·
[Train from pyRIS](#train-from-pyris) · [Train on another computer](#train-on-another-computer) · [The networks learn](#the-networks-learn) · [Who uses the networks](#who-uses-the-networks) · [Quests of your own](#quests-of-your-own)

## Play

*Quests* opens with three buttons, one for each quest, and below them smaller ones for the quests of your lab. *All quests* at the top left brings you back to them; a round that you have begun goes on where you left it.

pyRIS marks what it believes to be a spine, a cell or a body part, and asks about one mark after the other. A round has 20 images, and ends with confetti.

| Key | Answer |
|---|---|
| Arrow right, or Enter | yes |
| Arrow left | no |
| Arrow down | cannot tell. It is no mistake: such a mark is left out of the training |
| Backspace | takes the last answer back |
| T | hides the marks, until you press it again. Held down: as long as you hold it (H does it as well) |
| 3 | another view. *Spine by me*: between the three views and [3D](#in-3d). *Ring any cells?*: the picture in the middle, with mean, maximum and activity together, or only the maximum (N does it as well) |
| Q | yes |
| Q, W, E, R | *Spine by me*: yes, and its [shape](#the-shape-of-a-spine): stubby, thin, mushroom, filopodium |
| F | no. At the end: none is missing |
| D | cannot tell |
| A | the tools of [Feeling adventurous?](#feeling-adventurous) |
| Space | skips this image, without an answer (S does it as well) |

After the last mark it asks whether one is missing. If so, click it; the arrow to the right says that none is. In *Spine by me* you can then choose the shape of the spine that you clicked, and
the mouse wheel turns through the depths. The choices *Deconvolved*, *Background removed* and *3D* stay there; in 3D, click in the picture of one depth to the right.

**A small keyboard** above the contrast shows what each key does at this moment; keys without a function are grey, and the keys can be clicked as well. It is there for 20 seconds when you
are new to a quest. The button in its corner brings it back and hides it. In a small window there is no room for it. The keys do the same in all three quests, as far as they have a meaning there.

In *Ring any cells?* you are asked about at most 8 cells of an image: the 5 clearest, and some of the others. The rest has a dashed outline at the end: click those that are cells.

- **Contrast:** every picture is as bright as what is asked about needs it. *Auto* and the two limits, below the right picture, are those of all images in pyRIS.
- **The pictures:** a spine [from three sides](#a-spine-from-three-sides); a cell in the mean image, in the image of the activity, and between them in a
  picture of mean, maximum projection and activity together, with its ΔF/F over time. A small picture shows what is around.
- **Mean, maximum and activity together** (*Ring any cells?*, in the middle): each of the three is made even first, which means: how far a pixel is above what is around it, in units of how
  much the brightness varies there. So a dim cell is seen beside a bright one, and a silent one beside an active one. The search for cells in the Data viewer uses the same picture.
  *Only maximum* below it, or 3, shows the maximum projection of the time series as it is.
- **Options**, at the top right, has the rest: your name, whose images you see, how many images of each setup are
  answered, and when the next network comes.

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

So *Spine by me* also asks about **bright spots on a dendrite**, at most one for each image: there a spine may point straight up or down, but the dendrite may just as well be thicker, or something
may pass above or below. No network has marked these places. They are chosen by their brightness from above alone, so spines above and below the dendrite count the same.
Say *Cannot tell* if the two cuts and 3D do not show it: then nothing is learned from it.

- **z is drawn at 10.8 % of its length** in the two cuts, because the microscope blurs so much more in z: a dendrite looks about round then. The bar gives real µm in z.
- **Deconvolved:** what the microscope has blurred is put back. The PSF is found in the images themselves; hold the mouse on the box to see how large it is, or why there is none.
- **Background removed:** what lies between the bright structures of each depth is taken away. The dendrites themselves are left out when it is measured, so they keep their light.

### In 3D

Choose **3D** below the pictures, or press 3, to see what is around the mark from every side. It is shown twice, side by side:

- **Reconstruction:** the dendrites and the marks as solid shapes. The mark that is asked about is white, the others have the colour of spines. A mark to which you said no is left out.
- **Hologram:** the images themselves, seen through, with the contrast and the colours of the other pictures.

Drag to turn, wheel to zoom, right button to move, and a double click goes back to the first view. Both move together, whichever you take. The four lines point at the mark from
wherever you look. Question, answers and arrow keys stay the same, and the image of one depth stays at the right. Both show 9 µm to each side and 12 µm up and down.

pyRIS follows the bright lines in the images for the reconstruction, so an axon can be among the dendrites, and a dim dendrite can be missing. **If the two differ, believe the hologram.**

**Control the z-spread** is on at first: z is drawn at 10.8 % of its length. Untick it to see how long everything really looks in z.

*Deconvolved* and *Background removed* change the hologram too. The reconstruction is always made from the clearest images. Untick them to see what was recorded. They are only to look at: the network learns from the images as they were recorded, averaged over the frames of each depth.
Questions that were made before have no such views, and show the depth of the mark with the one before and the one after.

### In a VR headset

**VR**, beside *3D*, shows the dendrite in a Meta Quest 3, with **all its marks at once**: you answer them in any order, move them and add those that are missing, with your hands. The headset is
connected as for [the hologram](two-photon.md#in-a-vr-headset): a window shows the address and the code. While you play there, the page shows how far you are.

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

A ring in short pieces is not answered yet, a whole one is a spine, two halves are not clear, a cross is none. A mark that you set or move goes to the brightest place beside the tip. The panel at the right
has the four [shapes](#the-shape-of-a-spine), for the spine that you answered or touched last, the choices *Longer dendrites*, *Reconstruction*, *Deconvolved*, *Background removed* and *Control the z-spread*, and *Next open mark*, *Hide marks*, *Skip this one*, and the contrast. At the end choose *Done, none missing*, or *Done, not sure* if a spine may have no mark. Marks that you leave open are not learned from.

- **Longer dendrites** (tick it on the page or in the headset): up to about 44 µm of a dendrite in one piece instead of an image of 17 µm. pyRIS makes these from your z series when you ask for them, which
  can take a minute, and shows them only in VR. What is more than 5 µm away from the dendrite is not shown, and nothing is learned from it.
- **Reconstruction** (tick it on the page or in the headset): the dendrite and its spines as solid shapes, green and pink, in place of the images, as [in 3D](#in-3d). All marks are there but those that you
  have said are none, so a mark is no proof of a spine. You can answer, move and add marks there too: a new one goes to the brightest place of the images, although you do not see them. A longer dendrite is
  shown alone, without those that cross or branch off. **If the two differ, believe the images.**
- **Compare it with the screen:** answers from VR are saved under your name with `-vr`, for example `Anna-vr`. Every eighth image is one that
  has an answer already, so some of them also come on the screen, and it can be seen if you say the same there.
- **The shape** of a spine is not asked for each one in VR: a spine without one is saved as *shape unclear*.
- **VR shows no more than was recorded.** The microscope blurs z most, so a spine that points straight up or down is as uncertain there as on the screen.
- *Back to the screen* keeps what you said about this image, and you go on with the rest. A longer dendrite is put back.
- It was tried in an emulated headset only, not yet in a real one.

## The shape of a spine

*Spine by me* asks in one step whether something is a spine and which shape it has. Click a drawing or press its letter. If it is a spine, but its shape is not clear, press the arrow to
the right, or *Spine, shape unclear*. The drawings are all to one scale. Hold the mouse on one to see its usual sizes. When you are new, all are
shown for 20 seconds:

| | Stubby (Q) | Thin (W) | Mushroom (E) | Filopodium (R) |
|---|---|---|---|---|
| Looks | short and thick, almost without a neck | long thin neck, small head | large head on a neck | long and thin, without a head |
| Length (µm) | 0.85 (0.61 to 1.32) | 2.0 (1.5 to 2.5) | 2.3 (2.0 to 2.7) | 1.7 (1.1 to 2.1) |
| Neck length (µm) | 0.15 (0.10 to 0.20) | 1.3 (0.9 to 1.8) | 1.2 (0.8 to 1.6) | |
| Head diameter (µm) | 0.44 (0.35 to 0.56) | 0.44 (0.39 to 0.49) | 0.70 (0.64 to 0.78) | |
| Volume (µm³) | 0.05 (0.02 to 0.10) | 0.06 (0.04 to 0.08) | 0.21 (0.17 to 0.29) | 0.04 (0.02 to 0.05) |
| Surface (µm²) | 0.77 (0.46 to 1.44) | 1.1 (0.9 to 1.4) | 2.5 (2.1 to 3.0) | 0.84 (0.54 to 1.0) |
| Spines measured | 235 | 2,884 | 575 | 44 |

**Where the sizes come from:** they are the median, and the range of the middle half, of 3,738 spines in the somatosensory cortex of a mouse. They were measured for pyRIS in the open electron
microscopy of [Kasthuri et al. 2015](https://doi.org/10.1016/j.cell.2015.06.054), with [this script](https://github.com/KellerLabFMI/pyRIS/blob/38d9d144/tools/quests/cortex_spines.py) from an earlier version of pyRIS. It is one piece of tissue of one young adult mouse. Nobody has said there
which shape a spine has, so usual rules decide:

- **Stubby:** the neck is shorter than 0.25 µm. This limit was chosen for pyRIS.
- **Mushroom:** the head has a diameter of at least 0.6 µm ([Harris et al. 1992](https://doi.org/10.1523/JNEUROSCI.12-07-02685.1992)). A smaller head on a neck is **thin**.
- **Filopodium:** more than 3 times as long as wide, and nowhere 1.5 times as wide as its neck; close to the rule of [Vardalaki et al. 2022](https://doi.org/10.1038/s41586-022-05483-6). There are few in an
  adult mouse, so these sizes are the least certain.

**They are to compare with only.** Nothing is measured in your image, and it cannot show these sizes: a neck is thinner than the focus of a two-photon microscope, and the focus is
several µm long in z, so volumes, surfaces and small heads look much larger than they are. In the cortex the shapes also run into each other
([Ofer et al. 2021](https://doi.org/10.1002/dneu.22829), in the same tissue): if you cannot decide, say so.

A missing spine that you click at the end can get its shape too: the four drawings are for the one that you clicked last. The shapes are saved with your answer. No network learns from them yet: the training of the spine network uses yes, no and
cannot tell, as before.

## Feeling adventurous?

This button above the answers (A) opens tools to put right what is proposed, before you answer. They stay open until you close them. Without them a "yes" means the
outline as it is drawn.

| | Ring any cells? | Spine by me |
|---|---|---|
| Click | draws the outline from there | the same: from above, or in the depth of the picture at the right |
| Drag, or Shift and an arrow key | moves the outline | the same |
| V and C, or + and − | enlarges and shrinks it, by a pixel. The mouse wheel does it as well | the same, in each depth of the spine. The wheel shows the other depths |
| **Draw** (B) | a new outline by hand: in one stroke, or corner by corner. A double click ends it, the right mouse button takes the last corner back, Esc gives up | the same. The spine then has this outline in each depth in which it is bright |
| **Remove** (X) | this is no cell: its outline goes | this is no spine: its outline goes |
| **Reset** (Z) | the outline as it was proposed | the same |
| Backspace | takes the last change back | the same |

The buttons have icons only; the mouse on one shows its name, and the [small keyboard](#play) has the words too.

At the end, a click on a cell or spine that has an outline chooses it (blue) to be put right or removed, and a click where none is adds one. In *Say cheese* a click puts a body part right anyway.

**After one click on a cell** the outline expands from there, until it comes to the edge of the cell. Where that is, the network has said when it looked for the cells: of each pixel,
whether it belongs to a cell, and in which direction its middle is. The brightness and the usual size of the cells in this image count as well, so there is a sensible outline
also where hardly anything can be seen. How well it fits was measured on public recordings in which people have outlined the cells: of the area that is in either outline, that of the
person or this one, 68 % is in both (a circle of the usual size: 63 %; all pixels in a box above the best brightness limit: 52 %). If it is wrong, draw it.

**After one click on a spine** the outline spreads from the brightest place there to all sides, up to 0.8 µm, until the light has gone down to 60 % or gets brighter again. So it ends in the
dip before the dendrite, although the dendrite is brighter. Where nothing stands out it is a round one. On made-up spines of known size beside a dendrite, 64 % of the area that is in either
was in both. On real spines it has not been compared with outlines of people yet: your corrected ones will show it.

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
| `<game>/<setup>/<question>.<person>.npz` | what this person has answered; `<person>-vr` in a VR headset. Questions with a number from 1000 on are longer dendrites |
| `<game>/networks/` | the networks, with how good each one is (`.json`) |
| `<game>/training.json` | how far the training is |
| `dendrites/<setup>/` | dendrites that were chosen and corrected in the 3D window: images (`.npz`) and the lines of each person (`.json`), see `src/pyris/engine/twophoton/corrected.py` |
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

## Train on another computer

For a lab without a graphics card. The answers go to another computer as one zip, and the networks come back as another. It works for every quest: those that come with pyRIS and
[your own](#quests-of-your-own). The zip has all that a training needs, also the programs.

### In Google Colab

[Google Colab](https://colab.research.google.com) lends a computer with a graphics card for some hours, in your browser. You need a Google account.

1. **In pyRIS:** *Training*, **Export answers**. The zip has all answered images with their answers, and the networks in use, from which the training goes on.
2. **Open Colab** on the same page opens the notebook. Press *Runtime*, *Run all*, and choose the zip when it asks for it.
3. It installs the programs (some minutes, about 4 GB), trains each quest once, and downloads `quests_answers_networks.zip`. Keep the page open until then.
4. **In pyRIS:** **Import zip**. pyRIS shows how good the networks are, and asks. Then all setups use them.

- **The images then lie with Google.** Ask your lab first if that is allowed. What the zip leaves out: see below. At the end, *Runtime*, *Disconnect and delete runtime* takes them away there.
- **Large zip, or many quests:** put the zip into your Google Drive and choose *Google Drive* in step 1 of the notebook. Write into *IN_DRIVE* where it is: the zip, under any name, or its folder. Then each network is kept there as soon as it is trained, also if Google ends the
  session. A training that was cut off begins anew.
- **Not all quests:** write the names of the folders of those you want into *ONLY* in step 3, for example `pose choice-posture`.
- **Cells and other outlines without a network yet:** tick *CYTO3* in step 3. The training then begins with the one of Cellpose, which was trained with images under CC-BY-NC, so the new network is not
  for commercial use either. For spines, put a network of DeepD3 (`.h5`) into the files of the session, and write its name into *SPINES*.
- **Your own `train()`:** tick *ALLOW_CODE*. Packages that it needs besides go into *MORE* in step 2, by their names in conda-forge.
- If the button opens nothing, open `tools/quests/train_on_colab.ipynb` of pyRIS in Colab: *File*, *Upload notebook*.

### On any other computer

It needs Linux or Windows with an NVIDIA graphics card, about 20 GB on the disk, and the internet. A computer that reaches the shared folder needs no zip: start [the program](#the-networks-learn) there.

1. **At the lab:** *Training*, **Export answers**.
2. **Upload** the zip to the other computer.
3. **Train there.** In its terminal, with [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html) installed:

   ```
   unzip quests_answers.zip "programs/*"
   micromamba create -n quests -c conda-forge --override-channels python=3.11 deeplabcut=3.0.3 cellpose=3.1.1.3 "pytorch=2.5.1=cuda126*" onnx=1.18 onnxruntime h5py timm opencv=4.12.0 jasper=4.2.8
   micromamba run -n quests python programs/pyRIS/tools/quests/trainer.py quests_answers.zip
   ```

   It trains each quest once, and writes the networks that became clearly better into `quests_answers_networks.zip`. `--games spines` trains only this one, and `--begin cells cyto3` names a first network. No screen, no setup and no installed pyRIS is needed.
4. **Download** that zip.
5. **At the lab:** **Import zip**.

With a pyRIS and a screen on the other computer, the page *Training* does it too: *Import zip*, *Train now*, *Export networks*. Use the same version of pyRIS at both places.

- **What leaves the lab:** images, answers, and the names and questions of [your own quests](#quests-of-your-own). Names of people, setups, recordings, folders and computers are replaced by numbers or left out. The views
  from the side and the traces are left out as well, because no network learns from them. What is seen in an image itself stays. If a quest has its own `train()`, `quest.py` goes along as it is.
- **What comes back is checked:** the zip may only have files with the names that pyRIS gives. Nothing in it is run as code, and pyRIS never runs the programs in a zip. Each network is tried with an empty image, and pyRIS says if it was not compared
  with the network that is in use now, or is not clearly better. The networks before stay in the shared folder.
- **Code of your lab** is trained there only with `--allow-code`. A network of such code is known to nobody but that code, so pyRIS cannot try it.
- The recordings that are kept apart are the same at both places. So a network is never tested with what it has learned from.
- While this computer records, no zip is written or opened. It begins anew afterwards.
- Spines, cells and outlines need [a first network](#the-networks-learn): the one in use at the lab goes along, or it is named there.
- 1 GB stays free on the disk: before that, writing the zip is ended with an error.

## The networks learn

One program trains all of them. The page *Training* starts it. It can also be started by hand, on a computer with a graphics card, in a copy of pyRIS, and then goes on until Ctrl+C:

```
python tools/quests/trainer.py <shared folder>
```

It looks into the folder every minute. It trains a network as soon as 100 images of its game are answered, and again after every 100 more, later after a quarter more. The page
*Training* sets [another number](#train-from-pyris).

- **A new network is used only if it is clearly better.** One of five places in the brain (for the cameras: one of five recordings) is never trained with. The old and the new
  network are compared there. So answers in at least two recordings are needed, and at least 30 spines, cells or points to find in those that are kept apart. A small difference
  can be chance: instead of 100 errors, it may make 86 at most. And it has to find at least nine tenths of what the old one finds: a network that marks hardly anything is seldom wrong.
- It takes at least 5 spines and 5 marks that are none, or 10 images with body parts.
- **Spines get [a second look](two-photon.md#the-network) as well.** Your answers also say which marks of a network are spines, and from that it is learned to weigh each mark
  once more. It needs far fewer answers than a network. So each training compares three: the network in use, the same one with a second look learned from all answers, and
  the new one with its own.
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
micromamba create -n quests -c conda-forge --override-channels python=3.11 deeplabcut=3.0.3 cellpose=3.1.1.3 "pytorch=2.5.1=cuda126*" onnx=1.18 onnxruntime h5py timm opencv=4.12.0 jasper=4.2.8
micromamba run -n quests python tools/quests/trainer.py <shared folder>
```

PyTorch 2.5 also runs on cards from before 2018 (GTX 10). Newer cards may need a newer one.

**Tried so far,** on Windows with a GTX 1080: spines with the answers of a person (84 images, 15 minutes, 4.5 GB of its memory), and cells with made-up answers (48 images,
7 minutes, 3.7 GB). Body parts only with made-up answers and without a graphics card.

## Who uses the networks

The newest one is used without choosing a file. It needs the extra `find-cells-spines` (`uv sync --extra find-cells-spines`, with the other extras of the setup). Each computer has its own copy, which
it renews only while it does not record, so a file server that is away stops nothing.

| Where | What it does |
|---|---|
| [3D view of a z series](two-photon.md#spine3d-dendrites-and-spines-of-a-z-series) | finds dendrites and spines as soon as the z series is shown |
| [Data viewer, time series](two-photon.md#rois-of-cells-found-by-themselves-experimental) | finds the cells, which become ROIs |
| [Data viewer, widefield](widefield.md#auto-rois) | lays the template of a quest *Place a template* over the brain; its ROIs can be used at once |
| Quests | proposes the marks |
| [Behaviour camera](behaviour-camera.md) | only when its file is chosen there |

A tick box switches the automatic search off, and a file can be chosen instead. Nothing is searched while something is recorded.

**To take a network back,** delete its `.json` in `<game>/networks`: from then on everybody uses the one before it.

### The folder models

All networks on a computer are in the folder `models` of pyRIS. Copy a network there, and it is used the next time pyRIS starts:

| In `models` | What it is |
|---|---|
| `spines/`, `cells/` | networks of your own, used as long as the shared folder has none for this game. If there are several `.onnx` files, the last by name counts, so name them by date, as the training does (`2026-12-25_083200.onnx`). Folders in there are not looked at |
| `behaviour/` | those of the [behaviour camera](behaviour-camera.md#networks-that-come-with-pyris), to choose from in its window: two come with pyRIS, and those that were trained with clicked images are put there |
| `widefield/` | the network that places the [ready-made grid over the cortex](widefield.md#auto-rois). It comes with pyRIS |
| `from_quests/` | copies of the newest ones in the shared folder. pyRIS makes and deletes them, so put nothing there |

Git leaves out all but the three that come with pyRIS: networks of the lab do not belong into this repository.

## Quests of your own

**New quest** on the start of the page opens a form. No code is needed. Everybody who uses the same [shared folder](#the-shared-folder) sees the quest and can answer it.

| What people do | Example | Its network learns with |
|---|---|---|
| **Choose an answer**: one of 2 to 9 for the whole image, with the keys 1 to 9 | sits, runs, grooms | a small network that already knows photos (ResNet-18) |
| **Place points** | lever, right paw | DeepLabCut |
| **Outline objects** | nuclei in slices | Cellpose, beginning from the network for cells |
| **Place a template** | a grid of ROIs on widefield images | two small networks that find where the template lies (ResNet-18). They have to agree, else pyRIS says that it is not sure |

- **The images** come from a folder: `.png`, `.jpg` and `.tif` images, or videos (`.avi`, `.mp4`, `.mov`, `.mkv`, `.eye`), up to three folders deep. Or from the behaviour cameras of all
  setups, as in *Say cheese*. Or from [the widefield recordings](#widefield-recordings). They are only read. All computers have to reach the folder, so give it as a path on the server.
- **Give each animal, or each day, a folder of its own.** The images of a folder count as one recording. One of five recordings is never trained with, and shows how good the network is. If the
  images of one animal were on both sides, the network would look better than it is. Images that lie directly in the folder that you have chosen count one by one.
- Backspace brings back the image before, to choose another answer.
- New images can be added to the folder at any time. A file that cannot be read is left out, and named in the log.
- *Options*, *Change this quest* changes its question, answers or images. An answer that you take out is not learned any more.
- To take a quest away, delete its folder in `own` in the shared folder. The images and answers stay in the folder with its name, until you delete that too.

**The network** is trained as [those of the other quests](#the-networks-learn): on the page *Training*, or by itself after enough answers. After that it proposes answers, and the arrow to
the right accepts what it says. *Choose an answer* needs at least two answers with 5 images each. As long as there is no network, up to five are trained to compare them with always giving the
most common answer, each without some of the recordings; so the first training takes longer. The one that knows photos is downloaded once from GitHub (47 MB). Without the internet it
begins from nothing, and needs many more images.

**Label a folder:** the network of *Choose an answer* can answer all images of a folder by itself, for example a whole day of video. On the page *Training*, choose the quest under *Quests of your own* and press **Label a folder**.
Choose the folder and where the table goes. You get a `.csv` with one line for each image: its file, its number in the file (from 0), the answer, and how likely each answer is, from 0 to 1.

- Images, videos and folders in folders, as above. Of a video you can take only every tenth image, for example. The images are only read.
- The network is not always right. The window says how many images it answered as people did in recordings that it never saw. Look at some lines of the table before you use it.
- A file that cannot be read is left out, and pyRIS says how many there were.
- *Stop* ends it. If this computer begins to record, it is ended, and begins anew afterwards. The table is there only when it is complete.
- If the quest has a `train()` of its own, only that code knows how to use the network, so there is no such button for it.

The same as a command, for example for a job of a cluster:

```
uv run python -m pyris.engine.quests.choice <shared folder>/<quest>/networks/<newest>.onnx <folder with images> table.csv
```

Networks for points work in the [behaviour camera](behaviour-camera.md), and those for outlines in the search for cells of the data viewer: copy them into [the folder models](#the-folder-models).

### Place a template

A template is a set of ROIs, for example a grid. It is placed as a whole: nobody has to draw each ROI on each image.

**The ROIs** are chosen once, in the form:

- *Ready-made*: a grid over the whole cortex (818 squares), a round window, 14 regions, 30 EEG electrodes, and rings around these electrodes. Files in the folder `roi_templates` of your
  [private settings](setups-and-devices.md#private-settings) are in the same list.
- *Make one*: a grid, rings around places, or drawn on one of your recordings, [in a window](#make-a-template).
- A file of your own:

| File | What is in it |
|---|---|
| `.svg` | [a drawing](#a-drawing-from-another-program), for example from Inkscape or Illustrator |
| `.yaml` | a template that was made with *Make one* |
| `.csv` | the columns `name, x, y, size, shape`, one line for each ROI, y downwards. `shape` is `square`, `circle` or `point`. Or a table for the window [*Brain areas*](widefield.md), as it is |
| `.mat` | a list of ROIs with `indices` (MATLAB's numbers of the pixels) and names |
| `.roi`, `.zip` | ROIs of ImageJ |
| `.tif`, `.png` | a label image: 0 is nothing, and each other number is one ROI |

A `point`, for example bregma, is no ROI. It is shown with its name, and helps to put the template at the right place.

**Its real size is optional.** Enter how long the longer side of the template is (mm), and how large a pixel of the images is on the brain (µm): then the template begins at its real size on
each image. Without them it begins as large as fits. It can always be made larger or smaller by hand.

| What you do | With the mouse | With the keys |
|---|---|---|
| Move | drag it | Shift and the arrows |
| Turn | drag a corner, or Shift and the wheel | E, R |
| Enlarge, shrink | drag a corner, or the wheel | V, C |
| Mirror | the button | X |
| Back to where it was | the button | Z |
| Hide it for a moment | *Hide marks* | hold T |

- **Hazy blood vessels:** *Vessels* under the image (W) compares each place with its surroundings, so that dim vessels are seen as well as clear ones. The contrast, the gamma and the colours of
  both pictures are under the picture on the right, for the image as well as for the vessels.
- The next image of the same setup begins where you left the template on the last one, because the head is mostly held at the same place.
- **The network** learns where the whole template goes. It proposes a place only if it is sure enough. An image counts as right if the template lies within 3 % of its length of where a person has put it.
  At least 10 images are needed, better from many animals.
- The ROIs of a quest cannot be changed later, because the answers belong to them. Make a new quest for another template.
- **The template stays in your shared folder.** It does not go into the zip for [a training on another computer](#train-on-another-computer).

#### Make a template

*Make one* opens a window with three ways on the left. A template may use several of them.

- **Grid:** width, height, size of a ROI and gap. It fills a rectangle or a round area. Click a ROI to take it out, or drag over several: so a grid gets the form of whatever it lies on, and
  keeps it when you change the size of the ROIs. `L3 row 2` is the third column to the left of the middle, second row from the top; `R3 row 2` is its partner on the right.
- **Places:** one line for each place, `name, right, up`, also pasted from a table. A hole makes a ring, and *Parts* cuts each one into pieces.
- **Draw:** freehand, polygon, rectangle or circle, and a list with the names.
  - *Recording* puts the mean image of one of your recordings behind it, with its contrast and *Vessels*. With the size of a pixel, all that you draw has its real size.
  - *Reference* puts a picture over it that you want to trace, for example a map. Move it with the mouse, make it larger with the wheel, turn it with Shift and the wheel. Each of the two pictures has its own contrast and gamma below; a picture with colours keeps them.
  - How much you see of each of them is set below. Neither is saved with the template, so it can be shared.
- **Marks**, for example bregma, are entered in the same way as places, or clicked under *Draw*.

It is saved as a small text file (`.yaml`), which can be opened and changed again, or given to another lab. A quest keeps the ROIs with which it was made.

#### A drawing from another program

pyRIS takes a drawing (`.svg`) if your areas are neither squares nor circles.

- Each **closed shape** is one ROI. Its name is that of the object in the drawing (the label in Inkscape, the name of the layer entry in Illustrator).
- A small shape called `lambda`, `bregma` or `point ...` is a **mark** at its middle.
- Open lines, text, pictures and hidden objects are left out. So is a rectangle behind everything.
- Copies that are only links to another shape (clones, symbols) have to be made shapes first; pyRIS says so.
- The drawing has no real size for pyRIS. Enter it in the form, if you know it.

### Widefield recordings

A quest can take its images from **the widefield recordings of all setups**. From each recording, one image is kept: the mean of some frames of its first channel. More would show the same, because
little changes within a recording.

- The image is made after the recording, slowly, by a thread that stops as soon as something is recorded. It is a small copy in the shared folder. So it is there for a training later, wherever the recording goes.
- Recordings from before can be used too: choose the folder with the `.wid` files instead. Give each mouse a folder of its own.
- All images of a mouse are either learned from or kept apart to test the network, never both.

### Quests in the private settings

A lab can keep a quest with its [private settings](setups-and-devices.md#private-settings), for example because its template must not be public:

```
pyris/quests/<quest>/quest.yaml     as above. The line `template:` names the file with the ROIs, seen from the folder pyris
pyris/quests/<quest>/quest.py       only if it has code of its own
```

pyRIS copies it into the shared folder once, and then it is there for everybody who uses this folder. From then on the one in the shared folder counts, so changes are made there.

### With code of your own

Tick in the form what your own Python code should do. pyRIS then writes a template that works, `quest.py`, next to the description of the quest, and does the rest by itself.

| Function | What it does | Why you may want it |
|---|---|---|
| `images(file)` | gives the images of one file | another file format, or only some of the images. It can also give another question or other answers for each image |
| `propose(image, network)` | says what is proposed | a rule, or a network that you have already |
| `train(labels, old, new, say)` | learns from the answers | any other kind of network. It says how good the old and the new one are, and pyRIS decides as always whether the new one is used |

```
<shared folder>/own/<quest>/quest.yaml     what stands in the form. It can be changed by hand
<shared folder>/own/<quest>/quest.py       your code
<shared folder>/<quest>/...                questions, answers and networks, as for the other quests
```

- **pyRIS asks before code runs**, once on each computer, and again after each change of the code. It shows the code. Allow it only if you know what it does or trust who wrote it: it
  runs with your rights, and can do all that you can do on this computer. Who does not allow it can still answer the images that are there.
- **It cannot get in the way of a recording.** It runs in a process of its own with a low priority, never in the program that records, and is ended at once when a recording begins.
- `images` and `propose` run with the packages of pyRIS, `train` with those of [the training](#the-networks-learn). An error in your code is said on the page, or on the page *Training*.
