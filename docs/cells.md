# Find cells

The [Data viewer](data-viewer.md) can look for the cells of a time series. They become ROIs named C1, C2, ... with traces like all others. *Experimental: not every ROI is a cell, so check them against the images before you use their traces.*

![Cells that were found, with their traces](screenshots/twophoton_cells_found.png)

## How to

1. Open a time series and press **Auto ROIs (experimental)** beside the ROI tools.
2. Choose a [network](#the-network), or leave the field empty. pyRIS then uses the newest one that learned from [Quests](quests.md). With none at all, it finds only cells that are active.
3. Press *Find cells*. You may close the window; the button says how far it is.
4. **Check the result.** *Show ROI image* shows the picture in which cells stand out best. *Hide outlines* takes the ROIs off it.

| To | Do |
|---|---|
| change an ROI | click it, then drag its corners |
| delete it | click it, press Delete |
| see one trace alone | double click it. A second double click brings the others back |
| find more, or fewer | lower or raise *From probability* |

A new search replaces the ROIs of the one before (C...). Those that you drew (R...) stay.

The recording is only read. If something is recorded meanwhile, the search ends and starts again afterwards.

## Settings

| Setting | |
|---|---|
| **Diameter of a cell** | *Automatic* takes the size of most cells that a first look finds. In pixels if the file does not say how large they are |
| **From probability** | lower gives more and larger cells, and more that are none |
| **Found by** | *Two searches* gives fewer cells, but more of them are right. *Any search* keeps all that was found |
| **ROIs follow the movement of the animal** | see below |
| **Image** | what the network looks at. Usually *As the network was trained* |
| **Also look for pixels that are active together** | finds active cells without a network |
| **By itself, when a time series is opened** | starts the search each time |

## Movement of the animal

It is corrected for the search and for the traces of the found cells, never in the images on screen. The outlines go with the animal, so you can see whether they stay on their cells. ROIs that you drew stay where they are.

The cells appear as soon as they are found, and their traces a little later, when the movement is known.

## How it works

<details>
<summary>The searches, one after the other</summary>

No single search finds all cells.

- A network of [Cellpose](https://github.com/MouseLand/cellpose) (Stringer et al., Nat. Methods 2021) looks at the **mean image**, where silent cells are seen too.
- It then looks at the **image of the activity**, in which each pixel shows how much it goes up and down together with those around it.
- Then at **one image made of these two** and of the brightest moment of each pixel. Each pixel is compared with its surroundings, so dim cells stand out as much as bright ones. A network that has never learned from such images is not asked about it: it takes too much for a cell there.
- Without a network, **pixels that become bright together** are put together, as in [Suite2p](https://github.com/MouseLand/suite2p).

What the network sees in the mean image counts by itself, and so does what is as large as a cell in the other two. All else that only one search shows is mostly a bouton, a piece of a dendrite or noise, so a second one has to find it too. That also holds for most of what the edge of the image cuts. What is darker than its surroundings in all images is left out, because its trace would only be that of the surroundings.

</details>

<details>
<summary>Large files, edges, first lines</summary>

- All frames are used, up to 15 GB of a file. Of a larger one as many as that, evenly spread. With fewer frames, cells are missed.
- How far each frame lies beside the mean image is found from the frames themselves, one at a time if there is enough light, otherwise up to 1/8 s of them together; in whole pixels, for all channels alike.
- What the animal moves out of the image does not count for its trace in that frame.
- The first lines of a file of Iris, in which the y galvo is on its way back, are not searched.
- With *Downsample to* 100 % the traces take longest, because every frame is read.

</details>

## The network

pyRIS brings no network for cells, because those that come with Cellpose were trained with images under a licence for non-commercial use (CC-BY-NC). Bring your own, on a computer with Cellpose 3, in its environment:

1. `pip install onnx onnxruntime onnxscript`
2. `python tools/cellpose/export_model.py cyto3 --out cyto3.onnx`, or with the file of a network that you trained. The tool compares the new file with the network, and puts a `.pth` beside it, with which it can be trained further.
3. On the computer with pyRIS: `uv sync --extra find-cells-spines`, with the other extras of the setup. Then choose the file in the window.

**Better for your own tissue:** mark cells in [Quests](quests.md), and let the network learn from them. `tools/cellpose/training.py` does it by hand; with `--turns 4` each place is once kept apart, to compare the new network with the old one.

## Please cite

The networks are those of **Cellpose**: [Stringer et al. 2021](https://doi.org/10.1038/s41592-020-01018-x), and [Pachitariu & Stringer 2022](https://doi.org/10.1038/s41592-022-01663-4) if you trained one further. The search for active cells follows **Suite2p**: [Stringer et al. 2026](https://doi.org/10.64898/2026.02.04.703741). More: [Built on](built-on.md).
