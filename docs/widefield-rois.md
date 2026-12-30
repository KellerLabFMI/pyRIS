# Widefield recordings: align cameras, place ROIs

Two tools below the images of the [Data viewer](data-viewer.md), for [widefield](widefield.md) recordings: *Align channels* puts the images of several cameras over each other, and *Auto ROIs* lays a whole template of ROIs over the brain.

The recording itself is never changed, and nothing is read or searched while something is recorded.

## The images open the same way round

With several cameras, all are shown as the first one lies: one that sees the brain in a mirror or upside down is flipped. pyRIS knows this from the last alignment of the setup, or finds it by the blood vessels within some seconds. If it is not sure, the image stays as recorded.

**To flip an image yourself,** use the two buttons at the right above it. Those of the first image flip all, those of another only that one, until it is aligned. A highlighted button means that the image is shown the other way round than the camera recorded it. Only the view changes, and it is kept for this channel of the setup.

## Align the channels

Each camera sees the brain from its own place: shifted, a little turned, often in a mirror. Once they are aligned, an ROI lies at the same place of the brain in every channel, and its traces are read there.

1. Press *Align channels*. pyRIS compares the blood vessels and proposes a position. If it is not sure, it says so and moves nothing.
2. **Look whether the vessels lie on each other.** *Both*, *First* and *Second* (space) show one or both. *Vessels* brings out hazy ones.
3. Not yet right? Drag one crossing of vessels to its place. Then hold Shift and pull a second one to its place, which turns and enlarges the image around the first. *Improve* goes from there to the best place near it.
4. *Use* saves it in a small file beside the recording (`<stack ID>_channels.json`).

The next recording of the same setup begins with this alignment, because cameras hardly move. Check it all the same.

**For programs that know nothing of the alignment:** *Save aligned copy* writes a second recording beside this one, `<stack ID>-aligned_<channel>.wid` with its `.wii`, with all channels as you see them. It needs as much room on the disk again. Aligned channels are laid on the first one, so their counts are averages of neighbouring pixels; channels that are only flipped keep their counts.

## Auto ROIs

Press *Auto ROIs*, choose a template, check its place, and press *Use*. The ROIs replace those that were placed before. Drawn ROIs stay. Neither is saved.

With two cameras [align the channels](#align-the-channels) first: the template is placed on the first channel.

**pyRIS proposes a place** in this order:

| How | When |
|---|---|
| **By the electrodes** of a 30-channel EEG probe | if they lie on the brain and are seen. The template *30 EEG electrodes* is then chosen and put on them |
| **By a network of your lab** | if you have answered and trained a quest [Place a template](own-quests.md#place-a-template). Its template comes first in the list |
| **By the network that comes with pyRIS** | for the ready-made grid over the whole cortex (818 squares), without any training |
| **As in an earlier recording** of the same animal on this computer | without a network, or if it is not sure. It goes by the blood vessels, and moves nothing if they do not fit clearly |

> **Always check it.** The pattern of the electrodes looks the same in a mirror, so check left and right. Under a probe other templates can be off by about half a mm: drag them onto the vessel along the midline. An error made in an earlier recording is repeated.

**How good is the network of pyRIS?** It has learned from widefield recordings of the Keller lab: the dorsal cortex of the mouse, with a crystal skull or a thinned skull, and the whole window in the image. Networks trained in the same way were tested on 62 images of 13 mice that they had not seen:

- The grid was typically 0.27 mm from where people had put it, and at most 0.65 mm where the network was sure.
- On four images it was not sure. Then nothing is moved.
- With other windows, cameras or species it can be wrong, so check it on the vessel along the midline.

**By hand:** drag the template, then hold Shift and drag to turn and enlarge it around the cross. The buttons and the arrow keys are for small steps, *Take back* (Backspace) for the last one. Space hides the outlines for a moment. *Open* takes [a file of your own](own-quests.md#files-with-rois).

<details>
<summary>Several templates, areas of the Allen Institute, and what is kept</summary>

- **Another template** goes to the same place of the brain as the one before, so one is placed and all can be used. Both need their real size and a mark for bregma or lambda. Those that come with pyRIS have them, except the round window.
- **Allen areas**, one ROI for each area and side, and **Area names**, which adds the area to the name of each ROI of the other templates (`<area> L, L7 row 1`), are there if your lab has the map: `cortex_outlines.csv` and `regions_grid.csv` in the folder `brain-map` of its [private settings](lab-config.md). They are not part of pyRIS, because the terms of the Allen Institute allow research and other noncommercial use only.
- **For the next recording** pyRIS keeps a mean image and the place in `data/placed_templates`. Enter the subject ID when you record: without it nothing is kept or compared, because the vessels of two animals can look alike by chance.

</details>

## Please cite

If you publish areas or outlines of the **Allen Institute**: [Wang et al. 2020](https://doi.org/10.1016/j.cell.2020.04.007), the Allen Mouse Brain Common Coordinate Framework.

If a network placed the ROIs: [He et al. 2016](https://doi.org/10.1109/CVPR.2016.90), ResNet, from which it was trained. More: [Built on](built-on.md).
