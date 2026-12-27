# Sensory stimuli

What the mouse sees, hears and feels. The page is directly below [Stimulation](stimulation.md) and has three views:

| View | |
|---|---|
| **VR controller** | the [virtual reality](virtual-reality.md) and the [ball](vr-controller.md) |
| **Sound and own modules** | [sound](#sound), and [your own](stimulation.md#your-own-module), for example a masking light |
| **Air puff** | [an air puff](#air-puff) that a trigger gives |

A view whose devices are on another computer is locked. Rest the mouse on it to see where they are. Water, and air puffs for licks, are on the page [Training](training.md).

Sound and your own modules are used, armed and saved like those of the page *Stimulation*. Both pages can be used in one experiment, such as sound with opto.

## Sound

Tones or white noise from an analog output board, through an amplifier to a speaker. Choose the board in *Settings, Stimulation*, with the input that gets the start trigger.

![Sound on the page Sensory stimuli](screenshots/stim_sound.png)

1. **Calibrate with a microphone.** Find for each tone the volts that give the wanted level at the ear.
2. Enter *Frequencies* and *volts*. There is no preset, and more than `sound_out.highest_v` is refused.
3. Choose the timing: *At equal intervals*, or *Bursts and trains*.
4. *Arm*, and record.

- **Level** is only written down. pyRIS does not know whether it is right.
- **Shuffle:** 0 keeps the order of the list. Another number gives a new order each time the list is through; the same number gives the same orders again.
- **Bursts and trains** have the settings of [Trains and bursts](stimulation.md#trains-and-bursts), with a sound in place of each pulse. All sounds of a train are the same; the next train has the next sound of the list.

![Sound in bursts and trains](screenshots/stim_sound_trains.png)

> **To see the sound in your recording,** split the output with a T junction to an input of the auxiliary recorder. **Do not record it at 1000 samples per second:** 4, 8, 16 and 32 kHz then look like a flat line, because each sample falls on the same point of the wave. Take 1100 Hz to see when a sound was on, or more than twice the highest tone to see the wave. Frequency, volts and planned times are in `_estim.csv` in any case.

Sound that follows the running of the mouse is not possible yet.

## Air puff

A puff that comes at fixed times, or when something happens, for example when the mouse begins to run.

1. Enter the line of the valve and how long it is open.
2. Choose what starts it in *Given when*: see [Triggers](triggers.md).
3. *Give once* tries it. *Arm* gives it in the next recordings, until you press *Disarm*.

It is the same air puff as in *Training*, [Behaviour events](triggers.md#behaviour-events): what you set on one page is so on the other. While it is armed, the [training with licks](training.md) cannot use its line.
