# Brain areas

Lays a map of the cortical areas on the widefield image, and puts regions at known places of the brain. On every later day pyRIS finds the same places again.

Open it with *Brain areas* in the panel *Recording region* of a [widefield](widefield.md) setup.

![The window Brain areas with simulated images](screenshots/brain_areas.png)

## The first day of a mouse

1. Enter the subject ID, start *Live*, and open *Brain areas*.
2. **Say on which side of the image the right hemisphere is** when the front of the brain is up. Two points on the midline cannot tell whether an image is mirrored. So check this once for each setup, with something that is on one side only. pyRIS keeps the answer.
3. *Mark the points*: drag them to lambda, and to bregma or the inferior cerebral vein (ICV), whichever you see better. The map follows.
4. *Use*. The areas are now on the Imaging page, and every recording of this mouse gets the regions.
5. *Save as the first day*. Image and points go into the folder of the mouse.

## Every later day

The same, but press only *Align with the first day*. pyRIS compares the blood vessels and moves the points with them: shift, turn (up to 20°) and zoom (up to 10 %). It takes about a second. **Look whether the vessels fit.**

If the vessels are not those of the first day, pyRIS says so and changes nothing. Then mark the points by hand. The first day counts only for the setup on which it was saved.

## In a recording

- The regions are saved with every recording as `_brain.json`: name, place and size in pixels of the sensor, lambda and bregma or ICV, µm per pixel, and how the first day was found. They are never saved for another mouse than the one of the map.
- In the [Data viewer](data-viewer.md), *Brain regions* makes them ROIs with traces. A grid or another template of ROIs: [Auto ROIs](widefield-rois.md#auto-rois).
- During a recording nothing can be changed.

## Regions and outlines of your own

| | |
|---|---|
| **Regions** | 14 regions of the Keller lab come with pyRIS, each with a diameter in mm. More sets are files in your [private settings](lab-config.md): `pyris/brain-map/regions_<name>.csv`. If `size_mm` is empty there, you choose the diameter in the window |
| **Outlines of the areas** | not part of pyRIS, because the terms of the Allen Institute do not allow it. Put them into the same folder. Without them everything else works |

With two cameras the map is drawn at the same pixels of both. The points hold for the camera on whose image they were marked.

## Please cite

If you used the outlines of the **Allen Institute**: [Wang et al. 2020](https://doi.org/10.1016/j.cell.2020.04.007) and the [Allen Reference Atlas](https://atlas.brain-map.org). More: [Built on](built-on.md).
