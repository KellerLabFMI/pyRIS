# Quests of your own

Your lab can describe [quests](quests.md) of its own, with its own images, question and network. For most of them a form is enough; if you like, add your own Python code.

> Tried with simulated devices and made-up images. Look at what a new network proposes before you rely on it.

| Section | |
|---|---|
| [Make a quest](#make-a-quest) | the four kinds, and where the images come from |
| [Its network](#its-network) | when it learns, and what it does for you |
| [Label a folder](#label-a-folder) | let the network answer a whole day of video |
| [Place a template](#place-a-template) | a grid or other ROIs, placed as a whole |
| [Make a template](#make-a-template) | grid, places, drawing, SVG |
| [For the person who looks after it](#for-the-person-who-looks-after-it) | private settings, own code |

## Make a quest

Press **New quest** on the start of the page *Quests* and fill in the form. Everybody who uses the same [shared folder](quests.md#the-shared-folder) then sees the quest and can answer it.

| What people do | Example | Its network learns with |
|---|---|---|
| **Choose an answer**: one of 2 to 9 for the whole image, with the keys 1 to 9 | sits, runs, grooms | a small network that already knows photos (ResNet-18) |
| **Place points** | lever, right paw | DeepLabCut |
| **Outline objects** | nuclei in slices | Cellpose, beginning from the network for cells |
| **Place a template** | a grid of ROIs on widefield images | two small networks that find where the template lies (ResNet-18). They have to agree, else pyRIS says that it is not sure |

**The images** are only read. They come from

- **a folder** with `.png`, `.jpg` and `.tif` images or videos (`.avi`, `.mp4`, `.mov`, `.mkv`, `.eye`), up to three folders deep. All computers have to reach it, so give it as a path on the server. You can add images at any time.
- **the behaviour cameras** of all setups, as in *Say cheese*,
- **the widefield recordings** of all setups: [one image of each](#images-of-widefield-recordings).

> **Give each animal, or each day, a folder of its own.** The images of a folder count as one recording, and one of five recordings is kept apart to test the network. If images of one animal were on both sides, the network would look better than it is.

**To change it:** *Options*, *Change this quest*. An answer that you take out is not learned any more. **To take it away:** delete its folder in `own` in the shared folder. Images and answers stay in the folder with its name until you delete that too.

## Its network

It is trained as [those of the other quests](quests.md#train-from-pyris): on the page *Training*, or by itself after enough answers. After that it proposes answers, and the arrow to the right accepts what it says.

| Its answers are used | |
|---|---|
| *Choose an answer* | to [label a folder](#label-a-folder) |
| *Place points* | in the [behaviour camera](body-tracking.md), once you copy the network into [the folder models](quests.md#the-folder-models) |
| *Outline objects* | in the search for [cells](cells.md), in the same way |
| *Place a template* | for [Auto ROIs](widefield-rois.md#auto-rois) of widefield recordings, by itself |

<details>
<summary>What the first training needs</summary>

- *Choose an answer* needs at least two answers with 5 images each. As long as there is no network, up to five are trained, each without some of the recordings, and compared with always giving the most common answer. So the first training takes longer.
- The network that knows photos is downloaded once from GitHub (47 MB). Without the internet it begins from nothing, and needs many more images.
- *Place a template* needs at least 10 images, better from many animals.
- Images that lie directly in the chosen folder count as one recording each.
- A file that cannot be read is left out, and named in the log.

</details>

## Label a folder

The network of *Choose an answer* can answer all images of a folder by itself.

1. On the page *Training*, choose the quest under *Quests of your own* and press **Label a folder**.
2. Choose the folder, and where the table goes. Of a video you can take only every tenth image, for example.
3. You get a `.csv` with one line for each image: its file, its number in the file (from 0), the answer, and how likely each answer is, from 0 to 1.

> **The network is not always right.** The window says how many images it answered as people did, in recordings that it never saw. Look at some lines of the table before you use it.

- *Stop* ends it. If this computer begins to record, it is ended, and begins anew afterwards. The table is there only when it is complete.
- A quest with a [`train()` of its own](#with-code-of-your-own) has no such button, because only that code knows how to use its network.

As a command, for example for a job of a cluster:

```
uv run python -m pyris.engine.quests.choice <shared folder>/<quest>/networks/<newest>.onnx <folder with images> table.csv
```

## Place a template

A template is a set of ROIs, for example a grid. It is placed as a whole, so nobody has to draw each ROI on each image.

**Choose the ROIs once, in the form.** They cannot be changed later, because the answers belong to them.

- *Ready-made*: a grid over the whole cortex (818 squares), a round window, 14 regions, 30 EEG electrodes, and rings around these electrodes.
- *Make one*: [in a window](#make-a-template).
- A file of your own: see [which files](#files-with-rois).

**Then place it on each image:**

| | With the mouse | With the keys |
|---|---|---|
| Move | drag it | Shift and the arrows |
| Turn | drag a corner, or Shift and the wheel | E, R |
| Enlarge, shrink | drag a corner, or the wheel | V, C |
| Mirror | the button | X |
| Back to where it was | the button | Z |
| Hide it for a moment | *Hide marks* | hold T |

- **Hazy blood vessels?** *Vessels* under the image (W) compares each place with its surroundings, so dim vessels are seen as well as clear ones.
- The next image of the same setup begins where you left the template on the last one.
- **The network** learns where the whole template goes, and proposes a place only if it is sure enough. An image counts as right if the template lies within 3 % of its length of where a person has put it.

<details>
<summary>The real size of a template</summary>

Optional. Enter how long the longer side of the template is (mm), and how large a pixel of the images is on the brain (µm). The template then begins at its real size on each image. Without them it begins as large as fits. You can always make it larger or smaller by hand.

</details>

## Make a template

*Make one* opens a window with three ways on the left. A template may use several of them.

| Way | What you do |
|---|---|
| **Grid** | enter width, height, size of a ROI and gap. It fills a rectangle or a round area. Click a ROI to take it out, or drag over several, so the grid gets the form of what it lies on |
| **Places** | one line for each place, `name, right, up`, also pasted from a table. A hole makes a ring, and *Parts* cuts each one into pieces |
| **Draw** | freehand, polygon, rectangle or circle, and a list with the names |

**Marks**, for example bregma, are entered like places, or clicked under *Draw*. They are no ROIs, but help to put the template at the right place.

It is saved as a small text file (`.yaml`), which you can open and change again, or give to another lab. A quest keeps the ROIs with which it was made.

<details>
<summary>Pictures behind and over the drawing</summary>

- *Recording* puts the mean image of one of your recordings behind it. With the size of a pixel, all that you draw has its real size.
- *Reference* puts a picture over it that you want to trace, for example a map. Drag it, make it larger with the wheel, turn it with Shift and the wheel.
- Below you set how much you see of each. Neither is saved with the template, so the template can be shared.
- In a grid, `L3 row 2` is the third column to the left of the middle, second row from the top; `R3 row 2` is its partner on the right.

</details>

### Files with ROIs

| File | What is in it |
|---|---|
| `.svg` | a drawing, for example from Inkscape or Illustrator |
| `.yaml` | a template that was made with *Make one* |
| `.csv` | the columns `name, x, y, size, shape`, one line for each ROI, y downwards. `shape` is `square`, `circle` or `point` (a mark). Or a table for the window [*Brain areas*](brain-areas.md), as it is |
| `.mat` | a list of ROIs with `indices` (MATLAB's numbers of the pixels) and names |
| `.roi`, `.zip` | ROIs of ImageJ |
| `.tif`, `.png` | a label image: 0 is nothing, and each other number is one ROI |

Files in the folder `roi_templates` of your [private settings](lab-config.md) are in the list of the ready-made ones.

<details>
<summary>What pyRIS takes from an SVG drawing</summary>

- Each **closed shape** is one ROI. Its name is that of the object (the label in Inkscape, the name of the layer entry in Illustrator).
- A small shape called `lambda`, `bregma` or `point ...` is a **mark** at its middle.
- Open lines, text, pictures and hidden objects are left out. So is a rectangle behind everything.
- Copies that are only links to another shape (clones, symbols) have to be made shapes first. pyRIS says so.
- The drawing has no real size for pyRIS. Enter it in the form, if you know it.

</details>

## For the person who looks after it

### Images of widefield recordings

From each widefield recording of all setups one image is kept: the mean of some frames of its first channel. More would show the same, because little changes within a recording.

- It is made after the recording, slowly, by a thread that stops as soon as something is recorded. It is a small copy in the shared folder, so it is there for a training wherever the recording goes.
- For recordings from before, choose the folder with the `.wid` files instead, with a folder for each mouse.
- All images of a mouse are either learned from or kept apart to test the network, never both.

### Quests in the private settings

A lab can keep a quest with its [private settings](lab-config.md), for example because its template must not be public:

```
pyris/quests/<quest>/quest.yaml     the line `template:` names the file with the ROIs, seen from the folder pyris
pyris/quests/<quest>/quest.py       only if it has code of its own
```

pyRIS copies it into the shared folder once. From then on the one in the shared folder counts, so make changes there.

### With code of your own

Tick in the form what your own Python code should do. pyRIS then writes a template that works, `quest.py`, and does the rest by itself.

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

> **pyRIS shows the code and asks before it runs**, once on each computer, and again after each change. Allow it only if you know what it does or trust who wrote it: it runs with your rights, and can do all that you can do on this computer. Who does not allow it can still answer the images that are there.

- **It cannot get in the way of a recording.** It runs in a process of its own with a low priority, never in the program that records, and is ended at once when a recording begins.
- `images` and `propose` run with the packages of pyRIS, `train` with those of [the training](quests.md#train-from-pyris). An error in your code is said on the page.

## Please cite

*Choose an answer* and *Place a template* begin with **ResNet-18** ([He et al. 2016](https://doi.org/10.1109/CVPR.2016.90)), with weights from [timm](https://github.com/huggingface/pytorch-image-models). More: [Built on](built-on.md).
