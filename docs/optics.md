# Optics

The page **Optics** knows the filters, dyes and lights of your microscope. It answers questions such as: *How much of my green dye ends up in the red channel? Does the laser reach the detectors?* It needs no device, so you can also plan with it.

| Part | What it does |
|---|---|
| [Filters](#1-enter-your-filters) | what is in your microscope |
| [Spectra](#2-choose-dyes) | what you want to image |
| [Assessment](#3-read-the-assessment) | what comes out |
| [Light path](#light-path) | where the light goes, live |
| [Ray diagram](#ray-diagram) | try a layout before you build it |

> **The filters shown at first are examples,** and marked as such. Numbers are only as good as what you enter.

## 1. Enter your filters

Bands, edges and blocking from the data sheet, or a measured curve as CSV. They are kept in `optics.yaml` of the setup, so they are the same for every user.

- **Widefield:** excitation filters, dichroics, emission filters.
- **Two-photon:** primary dichroic, infrared blocker, splitter, and the emission filter of each PMT.

## 2. Choose dyes

Common fluorophores and opsins are built in as approximations. *Find on FPbase…* searches the proteins and dyes of [FPbase](https://www.fpbase.org) and keeps what you add for use without internet. A CSV works too.

*Spectrum explorer* lays any dye, LED, filter, camera path or laser over each other, linear or logarithmic. Click a name in a legend to hide or show its curve.

## 3. Read the assessment

- how well each dye is excited, at the present wavelength or at one to plan with
- how much of its light is collected
- **crosstalk:** how much of one dye is seen in the channel of another
- **bleed-through:** how much light of the lamps and lasers reaches cameras or PMTs
- how strongly the imaging light activates an opsin

## Light path

A diagram of the upright microscope. Beams have the colour that they carry, and each element shows its curve. It follows the hardware live: lights on or pulsed, laser armed or firing, shutters open or closed. Drag the elements to where they are in your microscope; their places are kept.

## Ray diagram

A small optics simulator. It starts from the light path of your setup. Distances, focal lengths and the objective are not known there, so they are assumed, and marked so until you type in the real ones.

![The ray diagram of a widefield microscope](screenshots/ray_diagram.png)

- ***Add*** a light, sample, lens, objective, iris, mirror, dichroic, filter, camera or detector, and click where it should stand. Drag it to move it.
- **On the left** you read magnification, focus, field of view, NA and what limits it, light lost at the edge, how even the LED light is, and how a laser fills the pupil.
- ***Laid out flat*, *From the side*, *From above*** show the same layout. *From above* has the 25 mm grid of an optical table.
- ***Image planes*** are conjugate to the sample, ***Pupil planes*** to the pupil of the objective.
- ***Start again*** goes back to the light path of the setup.

<details>
<summary>More about it</summary>

- *XY scan head*, *Beam expander* and *Beam condenser* are two mirrors or lenses that move and turn as one. The two lenses stay at the right distance for a parallel beam when you change a focal length.
- *Laid out flat* is the view from the side, in which light that goes away from you is drawn to the right. Each turn by 90° looks like one, and a laser is not hidden behind the mirrors of a scan head.
- Close to an optical axis an element latches onto it and turns along it. It also latches to a focus, an image or pupil plane, and the grid.
- Lenses have any focal length and diameter, bi or plano. *Aspherical* ones are ideal; *Spherical* ones (N-BK7) show their aberration. All are thin, and colour errors are left out.
- It follows the light path until you change something. From then on your layout is kept for this microscope.

</details>

## Please cite

Spectra from **FPbase**: [Lambert 2019](https://doi.org/10.1038/s41592-019-0352-8). The papers behind the built-in spectra are listed on the page Built on. More: [Built on](built-on.md).
