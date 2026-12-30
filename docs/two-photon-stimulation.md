# Two-photon: stimulation

Light on the whole field, on single cells or spines, or on many cells at once, while the images go on. It is planned on the page **Stimulation**, module *Opto*, together with [all other stimulation](stimulation.md).

> **Tried with simulated devices only.** Start with the laser blocked, look at the signals on an oscilloscope, and go through the [checklists](devices.md#untested-devices).

Which one do you need?

| You want to light | You need | |
|---|---|---|
| the whole field | a laser with a TTL input | [Whole field](#whole-field) |
| single cells or spines, one after the other | a laser with two galvos of its own | [Single spines or cells](#single-spines-or-cells) |
| the same, with one laser for everything | two galvos and a Pockels cell or AOM | [With the imaging beam](#stimulation-with-the-imaging-beam) |
| many cells at the same moment | a light modulator (SLM) | [Many targets at once](#many-targets-at-once) |

## Whole field

![Opto stimulation of the whole field](screenshots/twophoton_opto.png)

The table has a line for each event: start time, pulse width, frequency, number of pulses and power. *Generate sequence* makes events from a list of times or a regular interval.

- **The images stay clean.** Pulses run on the line clock of the scanner. By default there is light only while the mirror turns round, when no pixels are recorded.
- **Saved** in `_stim.csv`: the time, frame and line of each pulse.
- The image on this page is the maximum of the last images, both channels overlaid.
- If the laser line is on another computer, there are no opto controls here, and the page says so.

## Single spines or cells

The stimulation laser has two galvos of its own, beside the imaging scanner.

1. ***Calibrate...*** bleaches a grid of spots into a fluorescent slide, finds them in the image, and fits the scan head to them.
2. **Targets:** draw them, or take them from the ROIs. Several can be visited within one pulse.
3. ***Check aim*** marks the centres of the targets and says how far off they are hit.
4. Plan the events, and record.

To do this at [several saved locations](stage.md#uncage-at-some-of-them) by itself, see there.

**What it needs**

- **A second NI board** with analog outputs that gets the clock of the imaging scanner over a cable or RTSI. The outputs of the scanner's own board already follow another clock.
- **A laser** with a TTL input, or any laser behind a Pockels cell or AOM (*Laser behind a Pockels cell or AOM*). With a modulator each event can have its own power.
- **Power** in mW at the sample. For a modulator enter its voltage with the least and the most light, and the power measured there. More than the maximum in *Settings* is refused.

Whenever no pulse is due, on *Stop*, after an error, and if the clock of the scanner stops, the modulator is at its voltage with the least light and the galvos are parked.

## Stimulation with the imaging beam

One laser and one pair of mirrors for both. It is good for uncaging, two-photon stimulation, or a bleach for [FRAP](fret-frap.md#frap-recovery-after-bleaching). You need two galvos, and a [modulator that is switched with the mirrors](scanning.md#imaging-laser-switched-together-with-the-mirrors). Choose *The imaging laser itself* as the laser for stimulation.

![Page Stimulation with targets for the imaging beam](screenshots/twophoton_imaging_beam_stimulation.png)

At the time of an event the beam goes dark, moves to the target, gives its pulses, and goes back to where the image is by then. Every frame keeps its time.

- **The lines meanwhile are dark in the images.** pyRIS says for how long in all, and saves the times in `_stim.csv`.
- **The wavelength is that of the images.** Uncaging of MNI-glutamate needs about 720 nm, where few indicators are bright. With one laser you have to choose between good images and good uncaging.
- **Power** is in mW at the sample, so [measure it](two-photon.md#laser-power) at this wavelength first.
- **Nothing to calibrate:** targets are places in the image.
- A resonant mirror cannot stop at a target. Such a setup needs galvos of its own for the stimulation, as above.

## Many targets at once

A spatial light modulator (SLM) in the path of the stimulation laser splits its beam into one spot for each target. All targets of an event get their light at the same time. (The *Hologram* in the Data viewer is something else: a [3D view of a z series](z-series.md#hologram).)

![Page Stimulation with holograms](screenshots/twophoton_holograms.png)

**What it needs**

- a stimulation laser of its own, not the imaging beam
- an SLM that is imaged onto the back aperture of the objective
- a Pockels cell or AOM for this laser, if events have different numbers of targets or powers
- no galvos. If there are any, they stand still, or move all spots together in a small spiral during each pulse (*Settings, Light modulator*)

| SLM | Connection |
|---|---|
| Meadowlark 1024 x 1024 (HSP, UHSP) and others with the present Blink library | PCIe card, with the maker's library |
| Hamamatsu X15213 | USB with the maker's library, or DVI as a screen |
| Meadowlark 1920 x 1200, HOLOEYE PLUTO-2.1, any other that Windows shows as a screen | HDMI, DVI, DisplayPort |

### Before the first use

1. **Block the light that is not bent** (zero order) in the light path. It stays in the middle and is strong. pyRIS refuses targets nearer than 15 µm to it.
2. **Ask the maker whether the SLM stands your laser.** pyRIS does not know the power or the pulses on the SLM.
3. Enter the settings in *Settings, Light modulator*. The most important one is the focal length of the objective divided by the magnification with which the SLM is imaged onto it.
4. Compare the power of one spot near the middle and at the edge with a power meter. Far from the middle an SLM is weaker. pyRIS calculates how much from the size of its pixels, or uses measured values (`slm.efficiency` in the rig file).
5. Press *Calibrate…* on the Opto page, with a slide that bleaches.
6. Go through its checklist on the page *Devices*. Until its first checks have worked, pyRIS refuses more than 10 % of the highest power of the laser.

Then draw targets or take them from the ROIs, and put several into one event.

### What to know

- **Power is that of each target.** pyRIS makes the spots equal, and saves what each one got. Two limits hold: for each target (30 mW at first), and for all together the maximum power of the laser.
- **A target is one spot,** at its middle. Its drawn size does not count.
- **Depth:** targets above and below the imaging plane are possible once *Real depth / calculated depth* has been measured.
- **To another group of targets** it takes about 1 s in the dark with the first settings; the SLM itself needs 2 to 150 ms. Pulses with the same targets can follow each other as fast as without an SLM.
- **If the SLM is late,** the pulse stays dark, pyRIS says so, and `_stim.csv` has `light` 0 for it. The file has one row for each target of a pulse.

## Please cite

Holograms for many targets are calculated as in [Di Leonardo et al. 2007](https://doi.org/10.1364/OE.15.001913) and [Pozzi et al.](https://doi.org/10.3390/mps2010002). More: [Built on](built-on.md).
