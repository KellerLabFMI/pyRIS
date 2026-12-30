# Micromanipulator

Move the pipette or the electrodes into the brain from pyRIS, with a depth that is counted from the surface, limits, and a stop button. The panel is on the page *Stimulation*, beside the [patch clamp](patch-clamp.md) or the [stimulation through electrodes](electrodes.md#stimulation-through-electrodes). pyRIS knows [Luigs & Neumann](#luigs--neumann) with SM-5 and SM-10, [Sensapex](#sensapex-ump) uMp-3 and uMp-4, and [Scientifica](#scientifica) PatchStar, MicroStar and IVM.

![The panel: moved by hand, on its way, and moved by pyRIS](screenshots/manipulator.png)

> **Try it without a pipette first,** the direction of each axis and *Stop* above all.

1. Enter in *Settings, Micromanipulator*: the port, which axis is which, and in which direction its count goes on the way into the brain. Also how fast, how deep and how far it may go; more is refused.
2. Press *Take control*. Before that, and after *Leave to the hand*, the hand control has it and pyRIS moves nothing.
3. When the tip touches the brain, press *Surface is here*. From then on the panel shows the depth, and **nothing moves sideways while the tip is inside.** The surface is forgotten when the tip is out, because the next pipette has another length.
4. Each press of an arrow is one step. *Go to depth* counts from the surface.

***Stop* comes before everything else,** and what was still waiting is not done any more.

<details>
<summary>What else ends a movement, and what pyRIS does then</summary>

- **If the tip moves without an order while it is inside,** also by the wheel of the hand control, or does not move as told, pyRIS stops it, leaves it to the hand control and shows a [critical warning](moving-parts.md). To move it by hand, press *Leave to the hand* first.
- A way ends when the hand control is used meanwhile, when an axis does not arrive, and when the cable or the program fails. It is gone in small steps, each at most a tenth of a second long.
- **The control box does not answer:** the window goes on, and an order that it answers too late is not done. If it says that a stop was not confirmed, look at the tip and stop it at the control box. After the cable was out: *Take control*, or *Connect* first.
- **During a recording** the box is asked for the positions only every 2 s while nothing moves, because its messages might be heard in the signals. *Leave to the hand* ends them altogether.
- Steps, *Go* and *Take out* use the slow speed of the control box, at most the speed that is entered.
- `S1-T350012_patch_ephys.json` has the position and the depth at the start and at the end of the recording.

</details>

## Luigs & Neumann

The **SM-10** is at a COM port through its USB socket. It counts the axes of all that is connected to it: a stage can have 1 to 3 and the manipulator 7 to 9, for example. Close the maker's program LNconfig first. The speed is the slow positioning speed that is set at the box.

With the **SM-5**, pyRIS knows the Mini 25, as in the lab's [protocol for whole-cell recordings](https://doi.org/10.1016/j.xpro.2021.100347).

## Sensapex uMp

Manipulator and computer are in one network with the control unit. Allow pyRIS in the firewall. One manipulator can be used at a time.

- **Axes:** enter the number that the manipulator has at its control unit, and which of its axes X, Y, Z and D is which. *Approach* is D in a uMp-4. In a uMp-3 it is X, tilted by hand; leave *x* at *Not used* then.
- **Take pipettes and probes off before a calibration** of zero or load at the control unit: it drives every axis to its end.

<details>
<summary>Speed, accuracy, light</summary>

- It keeps to the speed that is entered in the panel. A way is gone in pieces of 0.25 s. Longer ones, up to 5 s, move more smoothly, for example for a silicon probe. But if the computer or the cable fails, the tip goes on to the end of the piece. *Stop* works at any time.
- Below 1 µm/s there are pauses, because a lower speed can crash the manipulator.
- It can miss a place by about half a micrometre. The order is then sent again, up to five times, before the way ends with an error. Another distance can be entered.
- Also in the settings: group and address of the network, highest acceleration, soft start, the maker's custom slow speed. What is left empty stays as it is at the control unit.
- The position sensors in the axes shine red (manual, 5.5), and the lamp at the back is green while it moves. The brightness that is set at the control unit does not dim the sensors.

</details>

## Scientifica

At a COM port with their Motion Card, version 2 or 3. Close LinLab first.

**Along a tilted pipette:** choose *X and Z together* for *Approach*, leave *z* at *Not used*, and enter the angle of the pipette above the horizontal and whether the counts of X and Z go the same way along it. pyRIS then moves both motors in pieces of a few µm. *x* in the panel is where the line of the pipette meets the zero of Z, so it stays the same on the way in. Try without a pipette that this way follows it over some millimetres.

Within a piece the speed is the one set in LinLab or at the hand control. pyRIS never changes it.
