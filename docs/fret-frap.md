# FRET and FRAP

Two measurements on [two-photon](two-photon.md) setups. **FRET** shows how close two molecules are, as the ratio of two channels. **FRAP** shows how quickly molecules move, by the recovery after a bleach.

> **Tried with simulated devices only.** Switch them on in *Settings, FRET* and *Settings, FRAP*. Setups that were not made with [New setup](new-setup.md) do not show them.

Raw files stay as they are: everything here is calculated from copies.

## FRET: the ratio of two channels

One laser excites the donor. One PMT sees the donor, another one the acceptor. The button **FRET** above the images opens the window, live, while recording, and in the Data viewer.

![Ratio image, ratio of each ROI over time, calibration](screenshots/twophoton_fret.png)

- **Ratio image:** the colour is acceptor / donor, the brightness is the light of both. Pixels with too little light are grey.
- **Over time:** the ratio of the two means of each ROI, or ΔR/R, which is the ratio divided by its own median (baseline 1).
- ***Save values*:** the ratios of all ROIs as a `.csv` file.

### Calibration

Three numbers, measured live for the gains, wavelength and filters of your experiment. After a change of any of these, pyRIS says that they no longer hold.

1. **Zero of the PMTs:** what they give in the dark. pyRIS closes the shutter of the laser and opens it again. Without this number there is no ratio.
2. **Donor alone:** the part of the donor's light that the acceptor channel sees, on a sample with the donor alone.
3. **Acceptor alone:** the part of the acceptor's light that the donor channel sees. Often close to 0.

```
donor channel    = donor    + back × acceptor
acceptor channel = acceptor + leak × donor
```

Each recording has the numbers in its `.ini` file.

### What the ratio does not say

- **It is no FRET efficiency.** It depends on gains and filters. Compare only recordings that were made with the same ones.
- **The laser excites some acceptors directly.** One wavelength cannot tell this from FRET. In a sensor with both molecules in one it adds the same to every ratio. With two separate molecules the ratio also depends on how much there is of each. A second laser solves it, see below.
- **Lifetime:** if the program of the digitizer filters the signal at the pulse rate of the laser, its strength can depend on the lifetime, which changes with FRET. Check it with a dye of known lifetime before you compare numbers with those of another microscope.

[Fluorescence lifetimes](flim.md) need no such calibration, but a photon timing unit.

### Two lasers: the acceptor that is excited directly

With [two lasers in turn](scanning.md#two-lasers-in-turn), the second one at a wavelength that excites the acceptor and not the donor, pyRIS measures how much acceptor there is, and takes off what the first laser excites of it.

1. Make the three measurements above.
2. **Acceptor, both lasers:** on a sample with the acceptor alone, with both lasers at the powers of the experiment. After a change of either power it does not hold any more.
3. Record with two lasers in turn. The Data viewer shows the corrected ratio at the layer of the first laser. The live window shows the ratio without this correction, and says so.

## FRAP: recovery after bleaching

A strong light bleaches a small place while the images go on. The [laser with a scan head](two-photon-stimulation.md#single-spines-or-cells) does it, or the [imaging beam itself](two-photon-stimulation.md#stimulation-with-the-imaging-beam); the images are then dark during the bleach.

> **PMTs without a [gate](scanning.md#pmts-with-a-gate) stay on during the bleach,** and its light can overload them. Start with little power, use filters that block the bleaching laser, and go up only while the PMTs bear it.

1. Place targets on the page *Stimulation*, and click **FRAP…**. Leave some of the structure unbleached, and have another one in the image that is not lit.
2. **Plan** makes one event of it, within the limits of every stimulation. Then record.
3. Open the recording in the Data viewer. Draw an ROI on the bleached place and one on the other structure, and click **FRAP**.

![Images before, light, passes, power, images after](screenshots/twophoton_frap_dialog.png)

![Recovery with its fit](screenshots/twophoton_frap.png)

You get the **half-time** and the **mobile fraction**, each with its 95 % limits. pyRIS says when a number means little: too few half-times recorded, a recovery as fast as the images, a bleach longer than the half-time, imaging that bleaches too much, or no reference.

**What to know**

- **Compare only spots of the same size,** because the half-time depends on it. There is no diffusion coefficient: the known formulas for two photons hold for a beam that stands still for the bleach and for the images.
- Some fluorophores come back without any movement ([Daddysman and Fecko 2013](https://doi.org/10.1021/jp310348s)). A fixed sample shows how much.
- All images come at the same rate. For a recovery over many minutes use little laser power.

<details>
<summary>How it is calculated</summary>

Images with light of the bleach are left out. The trace is freed of the background, divided by the reference, and divided by its mean before the bleach. One exponential is fitted. The limits count that neighbouring images are alike.

</details>

### FRET efficiency from bleaching the acceptor

The donor gets brighter once its acceptor is bleached. In the FRAP window choose **Result**, FRET efficiency from the donor.

If the recording has the numbers of the FRET calibration, the light of the acceptor in the donor channel is taken off, and acceptors that are left are counted, for one acceptor per donor ([Roszik et al. 2008](https://doi.org/10.1186/1471-2105-9-346)).

**Not corrected:** donors that the bleach destroys make the efficiency too small, and a bleached acceptor that shines in the donor channel makes it too large. Bleach a sample with the donor alone and one with the acceptor alone to see both.
