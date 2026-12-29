# Quests

Design, and the reasons for it: the games, their files, the training of the networks. Part of the [specification](../specification.md).

**On this page:** [While this computer records, nothing of it runs](#while-this-computer-records-nothing-of-it-runs) · [Measured, not only said](#measured-not-only-said) · [Not every faint spot](#not-every-faint-spot) · [How clear a mark is](#how-clear-a-mark-is) · [All three images of the cells in one](#all-three-images-of-the-cells-in-one) · [A spine from three sides](#a-spine-from-three-sides) · [The same in 3D](#the-same-in-3d) · [In a VR headset](#in-a-vr-headset) · [Longer dendrites](#longer-dendrites) · [The shape of a spine](#the-shape-of-a-spine) · [The picture of the keyboard](#the-picture-of-the-keyboard) · [Outlines are put right only by who wants to](#outlines-are-put-right-only-by-who-wants-to) · [An outline after one click](#an-outline-after-one-click) · [An outline of a spine after one click](#an-outline-of-a-spine-after-one-click) · [Confetti at the end of a round](#confetti-at-the-end-of-a-round) · [Trained with, or compared with, never both](#trained-with-or-compared-with-never-both) · [A second look at the marks of spines](#a-second-look-at-the-marks-of-spines) · [After how many images](#after-how-many-images) · [The training](#the-training) · [Quests of a lab, and training elsewhere](#quests-of-a-lab-and-training-elsewhere) · [Templates of ROIs](#templates-of-rois)

*Code:* `engine/quests/`, `gui/quests/`, `tools/quests/`

Labelling games, and the networks that learn from them. The lab's wishes, 2026-12-25: three games (spines, cells, body parts of the mouse), images of all setups in even shares, the labels of each game in a folder of its own on the NAS, the answers used for a training at once, and **no effect at all on recordings and control signals**. How to use it: `quests.md`.

- **The start** (`gui/quests/start.py`) has a button for each quest, and no image is looked up or made before one is chosen: a thread only reads which quests the lab has described itself. Another page of pyRIS leads back to it; the round and its image are kept.
- **On the page of a quest nothing stands twice** (a wish of the lab, 2026-12-26). What is needed for each answer is on the page, what one sets once is in *Options*, one click away.
- **Behind another page it rests, too** (`Desk.pause`): the process is ended, and the shared folder is not looked through any more. So nothing calculates beside a live view.
- **Record says it first** (`BaseWindow._recording_begins`), before the recording is prepared: the window wakes the thread that ends the process (`helpers.when_one_begins`). Another pyRIS on this computer sees it within a tenth of a second. A recording at several locations counts as one, also while the stage moves.
- **Files, no server program** (`files.py`): one file for a question, one for the answers of each person to it. Each file has one writer and is written as a whole, so nobody has to lock anything, and the names alone say which setup, which recording and who. The programs that train read the same files, so only numpy is needed for them.
- **No answer is lost** if the shared folder is away: it is tried again, and what is left at the end of the program is written on this computer (`sources.KEPT`). The desk hands it in as soon as the page is open and the folder is back.
- **Whose turn it is** (`turns.py`): the setup with the fewest answered images, then its recording with the fewest. Not the oldest one first: then a setup that records much would fill the training.
- **A list that grows for years** (`sources.py`): of each setup the newest 200 recordings are used (`MOST`), every entry is read once, and the list is looked through once a minute at most, only while somebody plays and nothing is recorded.
- **One network for each game**, for all setups. The cameras see the mouse from different sides; a network that has learned all views also works for a camera that was moved.
- **The same proposals as elsewhere** (`making.py`): spines come from the code of the 3D view, cells from that of the data viewer (`celljob.plan_for`), body parts from the trackers of the behaviour camera. So what people correct is what they would get there. Without a network, spines are looked for by eye, and active cells are proposed.
- **Brightness** (`look.py`): each picture has its own black and white, on a common scale with one strip for the contrast. What is asked about is drawn at a set brightness; a dendrite beside a dim spine is then not one white block. If it is itself the brightest, only its brightest pixel is white. Only what is drawn changes.
- **The newest network, everywhere** (`newest.py`, `networks.fetch`): its `.json` comes last and makes it count. Each computer keeps a copy, renewed by a thread while nothing is recorded: a server that hangs holds up nothing. Deleting the `.json` takes a network back on all computers.
- Cells and body parts were trained with made-up answers only, body parts not on a graphics card yet.

## While this computer records, nothing of it runs

Whether it does is one question for all of pyRIS, `helpers.recording()`: here, or in another pyRIS on this computer. The process that makes questions is ended, not paused: a paused one keeps its memory and its open files, and what it had written is whole anyway. The threads rest, the game pauses, and the page is not even loaded, because loading it holds the window for 0.4 s (for the same reason the data viewer does not load its windows for cells and for 3D). Answers wait in memory until the recording is over.

## Measured, not only said

`tools/quests/beside_recordings.py` records with simulated devices with and without somebody who plays, here or in a second pyRIS, and compares missing frames, frames that waited, and how late the control signals came. On 2026-12-25, on Linux with 4 cores: 104 recordings of 8 s, widefield, two-photon and fiber, 42,000 frames, none missing. The signals came 0.1 to 0.8 ms after their time (median), 99.9 % of them within 3 to 16 ms, with somebody who plays as without. The process was gone 0.01 to 0.02 s after Record in the same window, and at most 0.09 s after it if somebody played in another pyRIS. One two-photon recording beside a second pyRIS stood still for 0.24 s, long after the game had paused; 19 more did not show that again, and the cause is not known. On Windows with 16 cores, 36 more recordings: 13,000 frames, none missing, signals 0.3 to 0.7 ms late (median), 99.9 % within 1 to 10 ms, with somebody who plays as without, and the process gone after 0.13 s at most. Not measured yet with real devices.

## Not every faint spot

(`making.CLEAREST`, `OTHERS`)

Of an image with cells, the 5 clearest are asked about, and 3 of the others by chance. With all of them, about two of three answers would be "no" (by eye, in images of the lab). The others are drawn with a dashed outline at the end: a click takes them. Nothing is learned from a mark that nobody was asked about. What only the search over time finds, and the network nowhere, gets no mark: by eye, none of 30 such places was a cell.

## How clear a mark is

How likely the network finds its pixels (the mean of the three images that it looks at), added up, of the area of a usual cell or its own, if that is larger. Compared on 19 public recordings with outlines of people (Neurofinder, mean over its five sets), where 65 % of all marks are cells: a cell is clearer than a mark that is none in 81 of 100 pairs, and 73 % of what is asked is a cell. Before, marks came first that were found in the mean or by two searches: 64 of 100 pairs, and 64 %, no better than by chance. How bright a mark is beside what is around it says nothing (52 to 55 of 100). In ten recordings of the lab, judged by eye, 82 % of what is asked is a cell on rig2-2p (before 80 %) and 50 % on rig4-2p (before 47 %), where most of the others are faint rings of which nobody can tell.

## All three images of the cells in one

(`cells.picture`, "sum") stand in the middle: the one that the network of the data viewer sees too, no second function for the eye. What it does, and what it is worth for a network, stands with the search for cells. The line below the picture also offers the plain maximum projection (`gui/quests/board.py::Middle`), which is shown nowhere else. Before, it was the maximum projection alone, normalised locally with a sigma of 0.5 or 1.5 cells: a silent cell could not be seen in it. It is made of the whole field and kept in the question, because what is around the edge of a question is only known then. The pixels are not smoothed: the lab prefers it sharp. Training takes the three images as they are.

## A spine from three sides

(`engine/twophoton/sideviews.py`)

What is around an image, 8 µm to each side and 20 µm up and down, is kept in the question (`sides`: averaged, and deconvolved with the PSF that `psf_guess` finds in the whole field, 15 rounds), because the cuts have to follow the dendrite out of the image, and because the PSF and the background are only known from the whole field. That is about 0.3 MB for each question. The direction and the middle of the dendrite are looked for in the view from above, near the mark. Both cuts are maximum projections, never along x or y of the image: the one along follows the dendrite and is 6 µm wide, about 4 times a dendrite; the one across is 2 µm thick. All views have one scale; z is drawn at `render.Z_DRAWN`, as in the 3D window with *Control the z-spread*. The background of a depth is measured between its bright structures: a plain blur would also take away light of the dendrite itself. The views are cut in the thread that reads the questions ahead, and the networks do not see them.

## The same in 3D

(`gui/quests/round.py`)

The view of the 3D window, with the volume within 9 µm of the mark and 12 µm above and below, drawn in a thread of its own. It has the contrast strip of the page, so all pictures are read the same way. The four lines lie in the plane of the screen and not along x, y and z: along the line of sight one would cover the mark. Beside it stands the same place as solid shapes (`ModelView`, `engine/quests/model.py`): `dendrite.Finder` of the 3D window follows the dendrite of the mark and up to seven others from the brightest places around it, and what does not stand out from what lies beside it is dropped. That takes 0.3 to 1.2 s for each mark, in the thread, where a network for dendrites would have to run on the whole surroundings. The spines are the marks as they are now, also those that were put right. Turn, zoom and place of the two views are one (`round.together`).

## In a VR headset

(`engine/quests/vr.py`, `gui/quests/vr.py`)

The page and the connection of the hologram (`headset.py`), with marks in the stack (`headset.Marks`). What is done to a mark comes back at `/edits`, each with a number and in order: of wishes only the newest counts, but an answer must neither be lost nor done twice. The headset shows it at once, sends it again until it was taken (not during a recording), and shows the marks of the computer as soon as these contain it. Places are parts of the stack; `Piece` turns them into places of the image, and `Play` does the rest as if somebody had clicked there (`mark`, `move`, `click`, `finish`). So the trainings need to know nothing of it. A choice (`choice`, how the image is made) comes the same way, because it must be done once and in order as well, but belongs to no image. The headset looks for the brightest point within 0.3 µm of the tip, and 2.5 µm in z, because a hand is not steadier than that and the depth is not known better. *Reconstruction* sends three channels: dendrites and spines (`vr.Rebuilt`, the balls of `model.Model` filled into the points of the same box by `solid.filled`, with a soft edge so that the headset draws them smooth), and the light, which is not drawn beside shapes (`headset.Channel.shape`) but is where the brightest point is looked for. When a mark is said to be none, moved or added, the shapes are made and sent again.

## Longer dendrites

(`making._long_pieces`, `Question.way`)

1 to 3 images of 128 pixels high and wide, around at least 20 and up to 44 µm of a dendrite that `dendrite.Finder` follows between the marks of the network. Their numbers begin at `files.LONG`, and only the headset asks them. Marks beside another dendrite are not asked about, and what is more than `vr.AROUND_UM` away from the way is left out of the training, because it was not shown. For the training they are cut into images of the usual size (`tools/quests/train_spines.py`).

## The shape of a spine

(`engine/quests/shapes.py`, `gui/quests/shapes.py`) is said together with the yes, in one step: Q, W, E and R lie side by side under one hand, with F (none) and D (cannot tell) below them. It stands in the answer beside the yes (`Answer.spine_shapes`), not as other answers than yes: the trainings, the second look and older answers stay as they are. The places in the list `SPINE_SHAPES` are what is saved: new ones only at its end. The sizes below the drawings are measured in open electron microscopy of the cortex ([script](https://github.com/KellerLabFMI/pyRIS/blob/38d9d144/tools/quests/cortex_spines.py), no longer part of pyRIS), because no table of sizes for each shape in the cortex was found that could be read. No published model was taken over: those for shapes in 3D (SpineTool, NeuronStudio) are made for confocal images of 0.1 µm or finer in z. The answers are to show whether the lab's own images tell the shapes apart. While one looks for what is missing, the drawings belong to the spine that was clicked last (`Play.name_shape`), and the choices of the views stay. The pictures of the depths are then cut out of what is around the image (`Sides.depths`), so that they can be deconvolved and without the background as well.

## The picture of the keyboard

(`gui/quests/keyboard.py`) stands above the contrast, and names what each key does now. A click on a key does the same as the key, and the keys mean the same in all quests (Q yes, F no, D cannot tell). It and the sizes of the shapes are shown for 20 s to somebody new to a quest, counted while an image is seen; which quests a user knows is kept on this computer (`users.last`). The pictures keep room for it all the time, so nothing moves when it comes or goes.

## Outlines are put right only by who wants to

("Feeling adventurous?", `gui/quests/page.py::Tools`)

Yes, no and cannot tell stay the whole game for everybody else, because many simple answers are worth more than a few perfect ones. What a person has done to an outline is saved with it (`Answer.how`, `clicks`), and the question still has the one that was proposed. So a training can use either, and other ways to find an outline can be tried with the same clicks.

## An outline after one click

(`outline.py`) is a closed line, not all pixels above a limit of brightness: a cell with a dark nucleus or a bright neighbour would come out with holes or with both. It is looked for along rays from the click, where three things change: what the network says about each pixel (kept in the question as `hints`, 3 bytes per pixel), the brightness, and how far it is from the usual size. On 19 public recordings with outlines of people (Neurofinder, 40 cells of each, mean over its five sets): overlap 0.68, or 0.63 with the images alone; a circle of the usual size 0.63; the pixels in a box above a limit, as in RoiQuest, 0.35 with the limit of the cell before and 0.52 with the best one for each cell. The cells there are 9 to 16 pixels wide. Not compared yet with outlines of people on the lab's own recordings, where they are 24 to 34 pixels wide.

## An outline of a spine after one click

(`play.py::_bright`) spreads as well, but pixel by pixel and through the depths: a spine is 4 to 8 pixels wide, too few for rays (overlap 0.55 on the made-up spines below). It never goes to a pixel that is brighter than the one it comes from (2 % are allowed), so it stops in the dip before a dendrite, where all that is bright and connected runs on. 150 made-up spines, 0.4 to 0.84 µm wide, 0 to 0.9 µm from a dendrite, blurred and noisy: overlap 0.64, before 0.49; closer than 0.35 µm to the dendrite 0.55, before 0.32. Not compared yet with outlines of people. Drawn and resized ones have the same line in each depth, because the focus is longer than a spine.

## Confetti at the end of a round

(`gui/quests/confetti.py`)

A wish of the lab, although its guidelines for GUIs have no animations (5.6). It tells nothing that the page does not say in words, lets the mouse through, and is over after 3.4 s. When something is recorded it is gone with the game. One picture of it takes 2 to 3 ms, with the page below it.

## Trained with, or compared with, never both

(`networks.kept_apart`)

One of five places in the brain (recordings, for the cameras) is chosen by the hash of its name. It is the same one in every training, so the comparison of the old and the new network is fair, also after ten trainings. A new network that is not better is thrown away, also one that is better by no more than chance gives (`networks.against`): its errors have to be fewer by the root of those of both. Of two networks that are equally good the new one then wins at most one time in six, instead of every second time. At least 30 have to be there to find, and it finds at least nine tenths of what the old one finds: in a try, a network that found 7 of 20 cells would have taken the place of one that found 17, because it was seldom wrong. The first training with a person's answers (84 images, 15 minutes on a GTX 1080) found 5 of 14 spines instead of 7. It was free to change whatever nobody had judged, so it could forget what it knew there. Since it has to see that as before (`train_spines.error`), the same answers give a network that finds 9 of 14, with 5 wrong marks instead of 4. That is not more than chance gives yet, so the one before stays.

## A second look at the marks of spines

(`train_spines.look_again`) is learned in each training from the marks of the network itself, not from the ones that were asked about when an older network was in use: what people have said tells of each mark if it is a spine. Marks where nobody could tell are left out, and so is a second one on the same spine. *Quests* asks about all marks from 0.3 on without it. Otherwise nobody would ever be asked about what it turns down, and it could not learn that this was wrong.

## After how many images

(`networks.enough`)

One number for all games and computers, in `settings.json` in the shared folder, 100 if there is none. So the pages on all setups say the same, whichever computer trains. It was 20 at first: with 84 images the network was still no better, and each training keeps a graphics card busy for a quarter of an hour.

## The training

(`trainer.py`) runs each time in a process of its own, which is ended when its computer records. How far it is stands in `training.json`, which the page reads. DeepD3 is trained in PyTorch (`tools/deepd3/network.py`), because its TensorFlow version does not run with the other two in one environment. Doubtful places are left out, not learned as "none".

## Quests of a lab, and training elsewhere

[For users](../own-quests.md), [training on another computer](../train-elsewhere.md)

- **Quests of a lab itself** (`own.py`, `own_making.py`, `choice.py`, `gui/quests/own_dialog.py`; a wish of the lab, 2026-12-28: labs define their own quests and train their own networks, from a template, and with their own code if they want to). The first part of the name of its folder says what it is like (`files.like`): `choice-`, `pose-` or `cells-`. So questions, answers, networks and trainings are kept and read like those of the other games, and whoever reads them needs no list. New is only the answer for a whole image. The description is a file of its own (`own/<game>/quest.yaml`), which the form writes, and people can write as well. One that cannot be used is shown with the reason, and does not hide the others.
- **Code of a lab** (`quest.py`) runs only in the two processes that are ended when something is recorded anyway: the one that makes questions, and the one that trains. Which functions it has is read from its text, without running it. Somebody has to allow it on each computer (`data/quest_code.json` keeps the SHA-256 of what was shown), and what runs are the bytes that were shown, not the file read once more: who can write into the shared folder could otherwise run code on every setup. It is not locked in: it has the rights of the user, and the question says so.
- **The first network for a choice is compared in turns** (`train_choice.py`): with 100 answered images only 20 would be kept apart, too few to say anything (`networks.FEWEST`). So each recording is kept apart once, in up to five trainings. As soon as there is a network, only recordings that it never saw can be used, as in the other games.
- **Training on another computer** (`parcel.py`; a wish of the lab, 2026-12-28): a zip with the answers goes there, one with the networks comes back. Inside, it is laid out as the shared folder, so the trainer reads it like any other. It leaves the lab: only fields in a list go into it, so that a new field does not leave by mistake. Names become numbers. Which recordings are kept apart was decided by a hash of their names; so the new name says how the old one was sorted and whether it is kept apart (`networks.number`), else a network would be tested with what it learned from. What comes back is not trusted: names of files are compared with those that we give, the weights (Python's pickle) may name nothing but tables of numbers, and each network is tried before it is used. Packing and opening is a process of its own, started and ended by the thread of the page *Training*, as a training is.
- **Label a folder** (`choice.label`; a wish of the lab, 2026-12-28): the same kind of process, with the newest network of a quest. The table is written beside its place and moved there when it is complete: half a table would look like a whole one. Only for *Choose an answer*; points and outlines have their own ways to be used.

## Templates of ROIs

[For users](../own-quests.md#place-a-template), [Auto ROIs](../widefield-rois.md#auto-rois)

- **Place a template** (`template.py`, `placing.py`, `tools/quests/train_place.py`; a wish of the lab, 2026-12-28, for ROIs on widefield images). Where it lies are five numbers, `[a.re, a.im, b.re, b.im, mirrored]`: a point z of the template, whose longer side goes from -1 to 1, is at a * z + b on the image. One answer is one placement, not hundreds of outlines, so people are quick and the network has little to learn: it finds 25 points of the template, and if they do not fit together, it is not sure and nothing is proposed. Measured on 62 widefield images of 13 mice, each mouse unknown to the network, against a grid of 8.4 mm that people had placed: with four points typically 0.36 mm off, with 25 points and pictures of where each one is 0.27 mm. Neither twice as many pixels, nor a place on the brain for each pixel, nor windows of made-up shapes was better. Two placements by people were 0.33 mm apart. Two of four such networks laid the grid back to front on one image, each time a network that had learned the same in another order did not. So a file has two networks that have to agree (at most 6 % of the longer side apart): then none of the grids that were proposed was more than 0.64 mm off, and 4 of 62 were *not sure*. (That was measured with one pair, whose second network had also learned from images with a painted EEG probe. The limit is older than this comparison, but the pair was chosen on these same images.) On a processor both together take 0.05 s with two threads. The template is copied into the quest (`template.json`) and never replaced, as the answers would mean something else.
- **The network that comes with pyRIS** (`models/widefield/cortex_grid.onnx`, from recordings of the lab; a wish of the lab, 2026-12-29) places the ready-made grid, so Auto ROIs works without a quest. The file has no images, no names and no dates of recordings. Its large layers are kept as whole numbers of 8 bit, the others as numbers of 16 bit: 26 MB in place of 91, and the grids move by 0.004 mm (at most 0.035). It has learned from all mice; the accuracy was measured with five others that each left out some of them. Its training began with the weights `resnet18.a1_in1k` of timm (Apache 2.0).
- **Where templates come from** (a wish of the lab, 2026-12-28: other labs make their own, without code). `recipe.py` describes one by numbers, in a `.yaml` of a few lines that people can read, change and pass on; the window is `gui/quests/template_maker.py`. A grid gets its form by taking ROIs out with the mouse, not by formulas for one brain, and `moved_to` keeps this form for another size of the ROIs. `svg.py` takes drawings from other programs: closed shapes only, nothing that is linked, no entities. What is drawn on a recording is in mm if the size of a pixel is known. The recording and the reference are never saved with a template, so that it can be public when they are not.
- **Auto ROIs of a widefield recording** (`auto_rois.py`, `gui/place_window.py`) use the same network in the data viewer, on the mean image of the first channel. What it finds is only a proposal, which *Use* makes ROIs of.
  - *Areas:* `brainmap.named_areas` joins the outlines of the map with the names of the squares in `regions_grid.csv` by majority, on the computer of the lab. Areas without a square have no name and are left out, not guessed. `template.carried` keeps the place on the brain from one template to the next, by bregma if both have it.
  - *Electrodes* (`electrodes.py`): the dark discs of the EEG probe are looked for when the window opens, and get the template made for them. The pattern is tried in 11 sizes and 14 directions on a darkness map of the image (at most 700 px), the best eight are laid on the middles of the discs. It counts from 90 % of the electrodes at a median distance of at most 0.06 mm: 25 recordings with a probe had at least 97 % at 0.028 mm, 64 without at best 87 %, and 25 of 30 at 0.09 mm (the limits were chosen on these same recordings). Another template is placed from them only if there is neither a network nor an earlier recording: in 7 mice the middle of the probe lay 0.45 mm beside the sinus of the midline (at most 0.6), the network 0.1 mm (at most 0.43, pulled to the middle of the window; without a probe it is not). Left and right cannot be told: the pattern is symmetric.
  - *The same animal again* (`placed_before.py`): `coregister.find` lays the earlier mean image on the new one, if there is no network or it is not sure: the network comes first, because it does not repeat an error that somebody made before. The vessels have to agree better than for two channels of one recording, because it may be another animal (`ALIKE`, `AHEAD`). A place that was only carried over is not kept as a new one, or errors would add up from day to day.
  - The quests of the lab are looked for in a thread of their own: until the shared folder answers, the templates of pyRIS are there.
- **`roi_templates/`** has those that come with pyRIS. They were made from positions of the lab's calliope, without the names of the areas: outlines and names of the Allen atlas may not be in a GPL repository.
- **The real size** (`Template.mm`, `Quest.px_um`) only says how large a template is at first. It can always be changed by hand, as objectives and binning differ.
- **One image of each widefield recording** (`sources.Entries`): the list of recordings in the shared folder gets a small mean image beside each. Making it reads the recording, so it waits while something is recorded, sleeps after each frame, and gives up in the middle when a recording begins. One is enough: within a recording hardly anything changes, and many similar images would only seem to be many.
- **Quests from the private settings** (`own.bring`): copied once into the shared folder, which is where all computers read quests and where they are changed. A template is only taken from inside the private folder.
- **Vessels** (`look.vessels`; a wish of the lab: they are hazy in some channels and close up): the image without its slow background, each place compared with its surroundings, as in the registration (`register.prepare`). It is only drawn; the network and the answers have the image as it is.
