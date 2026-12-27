# tTIS and tDCS

A current through the skull. pyRIS gives volts on analog outputs of an NI board, and **a current stimulator for each pair of electrodes** turns them into mA. Both are modules of the page [Stimulation](stimulation.md).

> **How much current is safe is not known to pyRIS.** In anesthetized rats, 60 minutes of anodal current damaged the cortex from 0.5 mA through an electrode of 25 mm² on the skull (20 A/m²), and in one rat already at 0.25 mA through 10.6 mm² ([Jackson et al. 2017](https://doi.org/10.1016/j.bbi.2017.04.008)). The current density below the electrode did not predict the damage well, and other electrodes, durations and mice are another matter. This is not a safe limit; your animal licence decides.
>
> **Somebody has to be beside the animal and able to switch the stimulator off.**
>
> Tried with simulated boards only.

| | tTIS | tDCS |
|---|---|---|
| Name | transcranial temporal interference stimulation | transcranial direct current stimulation |
| Current | two sines of a few kHz with slightly different frequency. Neurons do not follow them, but where both fields meet, their sum grows and shrinks with the difference | one steady current |
| Preset times | 2 kHz and 2.01 kHz, ramps of 0.5 s, 10 s on and 10 s off, from [Grossman et al. 2017](https://doi.org/10.1016/j.cell.2017.05.024) for mouse hippocampus (they used 0.125 mA for each pair) | ramps of 10 s, from [Jackson et al. 2017](https://doi.org/10.1016/j.bbi.2017.04.008) |
| Armed for | the next recordings | one recording, so that it does not come again |

## Before the first use

In the panel *Lines*, then *Apply*:

1. **The analog output,** for tTIS one for each pair. Both are on the board with the start trigger, so they share its clock.
2. **The current for 1 V.** It is in the manual of the stimulator and depends on the range that is set at it.
3. **The highest current** that is allowed for this animal and these electrodes.

None of these has a preset, and neither has the current. As long as one is missing, the module cannot be armed and no output is touched. More than the highest current, or more than 10 V at the board, is refused, not cut off.

## Settings

![Temporal interference on the Stimulation page](screenshots/stim_ttis.png)

| Setting | Meaning |
|---|---|
| Current | the full current; for tTIS from 0 to the peak of the sine |
| Frequency, difference (tTIS) | pair 1 gets the frequency, pair 2 the frequency and the difference. With a difference of 0 there is no beat, as a control |
| Full current for | without the ramps, which are added before and after |
| Pause, number of blocks (tTIS) | the pause is from the end of one block to the beginning of the next |
| Electrode on the head (tDCS) | anode or cathode, if it is connected to the + output of the stimulator |
| Area of this electrode (tDCS) | not needed; with it the page shows the current density |

![Direct current on the Stimulation page](screenshots/stim_tdcs.png)

## What to know

- **Let the recording last longer than the current.** *Stop stimulation*, *Stop listening* and the end of the recording set the outputs to 0 V at once, without a ramp.
- **If pyRIS crashes or is ended by force,** a small process of its own sets the outputs to 0 V. It cannot help if the computer itself stops: the outputs can then keep their last voltage.
- **Steps:** a sine needs 20 steps for each period. With steps of 10 µs up to 5 kHz are possible, with 0.1 ms only 500 Hz.
- **The VR controller** uses the clock of the analog outputs of its board, and only one program can. Take another board for tTIS and tDCS.
- **In plots and files** a block of tTIS is drawn as the outline of its sines, and written as, for example, `sine 2010 Hz 11 s with ramps of 0.5 s`.
