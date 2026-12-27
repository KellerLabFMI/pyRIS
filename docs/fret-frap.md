# FRET and FRAP

For new two-photon setups. Switch them on in Settings, **FRET** and **FRAP**; setups that were not made with **New setup** do not show them.
**Tried with simulated devices only.** Raw files stay as they are: everything here is calculated from copies.

## FRET: the ratio of two channels

One laser excites the donor, one PMT sees the donor and another one the acceptor. The button **FRET** above the images opens the window, in the live view and while a
recording runs. In the Data viewer the same button opens it for a recording.

![Ratio image, ratio of each ROI over time, calibration](screenshots/twophoton_fret.png)

- **Ratio image**: the colour is acceptor / donor, the brightness is the light of both. Each channel is averaged over a few pixels before it is divided. Pixels with too little light are grey.
- **Over time**: the ratio of the two means of each ROI, or ΔR/R, which is the ratio divided by its own median (baseline 1). While a cell gets no light, for example with the
  shutter closed, there is a gap.
- **Save values**: the ratios of all ROIs as a .csv file.

### Calibration

Three numbers, measured in the live view for the gains, wavelength and filters of the experiment:

1. **Zero of the PMTs**: what they give in the dark. Without it there is no ratio, because it would be wrong wherever the image is dark. pyRIS closes the shutter of the laser and opens
   it again. If it cannot close it, it asks you to.
2. **Donor alone**: the part of the donor's light that the acceptor channel sees, on a sample with the donor alone.
3. **Acceptor alone**: the part of the acceptor's light that the donor channel sees. Often close to 0.

```
donor channel = donor + back × acceptor        acceptor channel = acceptor + leak × donor
```

After a change of a gain, the wavelength or the channels they no longer hold, and pyRIS says so. Each recording has the numbers in its `.ini` file.

### What the ratio does not say

- It is no FRET efficiency. It depends on gains and filters, so compare only recordings that were made with the same ones.
- Part of the acceptors is excited by the laser itself. One wavelength cannot tell this from FRET. In a sensor with both molecules in one it adds the same to every ratio. With two
  separate molecules the ratio also depends on how much there is of each. A second laser solves it (next section).
- If the program of the digitizer filters the signal at the pulse rate of the laser, its strength can depend on the lifetime, and the lifetime changes with FRET. Check it with a
  dye of known lifetime before you compare numbers with those of another microscope.

### Two lasers: the acceptor that is excited directly

With [two lasers in turn](two-photon.md#two-lasers-in-turn), the second one at a wavelength that excites the acceptor and not the donor, pyRIS measures how much acceptor there is and takes off
what the first laser excites of it.

1. Make the three measurements above.
2. **Acceptor, both lasers**: on a sample with the acceptor alone, with both lasers at the powers of the experiment. After a change of either power it does not hold any more.
3. Record with two lasers in turn. The Data viewer shows the corrected ratio at the layer of the first laser. The live window shows the ratio without this correction, and says so.

[Fluorescence lifetimes](flim.md) need no such calibration, but a photon timing unit.

## FRAP: recovery after bleaching

The [opto laser with a scan head](two-photon.md#uncaging-and-stimulation-of-single-spines-or-cells) bleaches the targets while the images go on. On a setup with two galvos and a Pockels cell or AOM the
[imaging beam itself](two-photon.md#stimulation-with-the-imaging-beam) can do it. The images are then dark during the bleach.

1. Place targets on the page Opto stimulation, and click **FRAP…**. Leave some of the structure unbleached, and have another one in the image that is not lit.

   ![Images before, light, passes, power, images after](screenshots/twophoton_frap_dialog.png)

2. **Plan** makes one event of it, with the limits for power and position that every stimulation has. Then record. All images are kept.
3. Open the recording in the Data viewer, draw an ROI on the bleached place and one on the other structure, and click **FRAP**.

![Recovery with its fit](screenshots/twophoton_frap.png)

Images with light of the bleach are left out. The trace is freed of the background, divided by the reference, and divided by its mean before the bleach. One exponential is fitted:

- **Half-time** and **mobile fraction**, each with its 95 % limits. The limits count that neighbouring images are alike.
- pyRIS says when a number means little: too few half-times recorded, a recovery as fast as the images, a bleach longer than the half-time, imaging that bleaches too much, no reference.

What to know:

- **PMTs without a gate stay on during the bleach** ([PMTs with a gate](two-photon.md#pmts-with-a-gate) do not see it). Its light and the fluorescence that it makes can overload them. Start with little power, use filters that block the bleaching laser, and go up
  only while the PMTs bear it.
- **No diffusion coefficient.** The known formulas for two photons hold for a beam that stands still for the bleach and for the images. The half-time depends on the size of the spot:
  compare only spots of the same size.
- Some fluorophores come back without any movement ([Daddysman and Fecko 2013](https://doi.org/10.1021/jp310348s)). A fixed sample shows how much.
- All images come at the same rate: for a recovery over many minutes use little laser power.

### FRET efficiency from bleaching the acceptor

In the same window: **Result**, FRET efficiency from the donor. The donor gets brighter once its acceptor is bleached. If the recording has the numbers of the FRET calibration, the light
of the acceptor in the donor channel is taken off, and acceptors that are left are counted, for one acceptor per donor
([Roszik et al. 2008](https://doi.org/10.1186/1471-2105-9-346)). Not corrected: donors that the bleach destroys, which make the efficiency too small, and a bleached acceptor that shines
in the donor channel, which makes it too large. Bleach a sample with the donor alone and one with the acceptor alone to see both.
