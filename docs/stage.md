# Stage and saved locations

Move the microscope, keep places, find them again on another day, and record at many of them one after the other. This page is about [two-photon](two-photon.md) setups.

| Section | |
|---|---|
| [Allow pyRIS to move the stage](#allow-pyris-to-move-the-stage) | off at first, for a reason |
| [Move it](#move-it) | arrows, fine and coarse z, origin |
| [Saved locations](#saved-locations) | keep a place with its picture |
| [Find a place again](#find-a-place-again) | the next day, from the picture |
| [Record at several locations](#record-at-several-locations) | a table, by itself |
| [Size of a pixel](#size-of-a-pixel) | with moves of the stage |
| [Measure the stage](#measure-the-stage) | motor, counts and travel, for a new setup |

## Allow pyRIS to move the stage

> **At first the padlock is closed: pyRIS cannot move the stage.** Many stages also have a control box. If box and computer send at the same time, they can garble each other's commands, and the objective may go where nobody wants it.

While it is locked, nothing in pyRIS moves the stage. A real stage is not even connected, so its position is not shown.

**To allow it,** once you are sure that only one of the two can send: *Settings, Stage, Move the stage with pyRIS*. It counts from the next start on.

**Then press *Take control*,** after every start. Until then the control box has the stage. **Look at the microscope first.** From this place pyRIS may go only

| x and y | up | down | rotation |
|---|---|---|---|
| 2.5 mm | 2 mm | 0.5 mm | 10° |

You can change these limits in *Settings*. To go farther, press *Leave to box*, look, and press *Take control* again.

**If the stage moves without an order from pyRIS,** pyRIS stops it and waits for a new *Take control*.

<details>
<summary>If somebody sets a new zero at the controller</summary>

The panel of some controllers can set a new zero. The allowed travel and all saved places are then wrong. pyRIS cannot ask the controller about it, but notices that the count jumps, stops, says so, and refuses *Take control* while the stage seems to be outside of its travel.

[Measure the travel](#travel) again, and do not use places that were saved before. The room around the place where you pressed *Take control* is right in any case.

</details>

## Move it

- ***Move with pyRIS*** opens arrows for x and y, the rotation, and fine z. A step is 10 µm and 0.2° at the start.
- ***Set origin*** makes the present place the origin. The button beside the relative z sets only z to 0.
- **z is fine + coarse z.** Every *go to* moves x, y and fine z, never the rotation and never coarse z. Fine z goes at most 500 µm by itself. Move coarse z at the microscope.

**To add water under the objective:** press the button at *Kept z*, lift the objective with coarse z, add water, lower it roughly with coarse z. Then *go to* the kept z.

## Saved locations

1. **Enter the mouse ID** and press Enter. Origin, locations and pictures then come from the folder of this mouse on your server and are saved there, for all setups. For a new mouse pyRIS asks before it makes a folder.
2. ***Save here*** keeps the position together with an image of the place. You can press it right after a move: pyRIS waits until the stage rests, and then takes new frames.
3. ***Go to*** takes you there. With *Then check* the picture is compared after every move.

On the map, a small arrow beside a location says that it lies above or below the present plane. *Load* opens what was saved with a recording, and warns if it belongs to another mouse.

## Find a place again

After the mouse was mounted anew, all positions are shifted. Find **one** location by its picture, and all others are known too. If the mouse was not moved, press *Not moved*.

1. **Once for each setup:** *Calibrate* measures how the image moves with the stage. Later this button is in *Settings, Stage*.
2. Press *Measure shift*. pyRIS compares the live image with the picture, at some depths around the present one. It says how far off x, y and z are, how much the tissue is turned, how similar the images are, and which arrows lead there. If no place is clearly the right one, it says so.
3. Press *Move there*. It moves and measures again.

![A reference found again, with the suggested move](screenshots/twophoton_find_reference.png)

**By eye:** *Show saved image* shows the picture in place of the live image. *Lay over live image* shows it on top in the opposite colour, so it is white where they agree.

## Record at several locations

The table under the images has a line for each saved location.

1. Tick the locations.
2. Give each its own recording: time series, z series, repeated stacks, or a time series at each depth, with duration or depths, laser power and gain. `15 to 25` follows the depth.
3. For z start and stop, *Go to* the location, move to the depth, and press the button.
4. Enter the number of rounds and press *Record*.

The stage goes from one to the next. Each place gets its own stack ID and files, and its `.ini` says which location it is.

### Follow drift

Tissue moves by some µm in an hour. With *Follow drift* ticked, pyRIS takes images at some depths around each location in the first round. In every later round it compares them and goes to where the tissue is now, in x, y and z.

- Press *Calibrate* once before.
- It never goes farther than 15 µm from the first round. If the tissue has moved more, the series stops and says so.
- A location that is not recognised is recorded where it was the last time, with a warning.
- Each look takes some seconds with the laser on: about 7 times 30 images in the first round, up to 3 times 30 later. You can change this in *Settings, Drift correction*.
- The saved locations stay as they are.

### Uncage at some of them

With a [scan head for the opto laser](two-photon-stimulation.md#single-spines-or-cells):

1. *Go to* the location, and set its targets and events on the page *Stimulation*.
2. Select it in the table and press *Take pulses*.
3. In the column *Pulses* enter the rounds: `2`, or `2 to 4`. Clear the field to remove them.

As soon as one location has pulses of its own, those of the Stimulation page are not played at the others. With *Follow drift*, the targets move with what is left of the drift. If the tissue is not recognised in a round with pulses, the series stops, because the light could hit something else.

## Size of a pixel

The Stage panel shows how many µm a pixel is, for example *Size of a pixel: x 0.500, y 0.750 µm*, and whether that was measured, entered or only estimated.

**You know it?** Click this line, enter width and height, and press *Save*.

**You do not?** Let the stage tell:

1. Choose a place with much to see. Enter how far to go in x and y, a tenth to a third of the image, for example 50 µm.
2. **pyRIS moves,** if it has control: along x and back, along y and back, with an image at each place. **Or you move** with the box or the arrows: pyRIS says which move comes next, and you press *Take image* at each place. The distance need not be exact, because the position is read. If the stage is locked, enter how far you moved it.
3. ***Use this size.*** It is saved with every recording from then on. Older recordings are not changed.

<details>
<summary>What the numbers mean</summary>

- Back at the start, image and stage should agree. If they do not, the stage has play or the tissue moved, and pyRIS says so. Arrive from the same side each time.
- **z has no pixels.** The move in z shows how far the image slides sideways with depth, for example *Sideways shift: x +1.3, y -0.2 µm per 10 µm deeper*, because the objective is tilted against the stage. It cannot show whether the µm of the stage are right in z.
- For files that do not say the size of a pixel, see [z series](z-series.md#size-of-a-pixel).

</details>

## Measure the stage

For a new setup with a Thorlabs MCM5000, or after a repair. pyRIS has to know for each axis which motor it is, how many counts of the encoder and how many steps of the motor make one µm (rotation: one degree), and how far it may go. Position and moves are not in the same units.

*Measure by moving it by hand* in *Settings, Stage x, y, rotation* and *Stage z* finds this. **You** move the stage with the control box; pyRIS only reads.

> **Reading is sending too.** Close other programs that use the stage. Move with the box, take your hands off it, wait until the stage stands still, then read. If pyRIS keeps saying that the readings do not agree, unplug the box for each reading. All this is for reading only: *moving* with both connected is not safe.

### Counts

1. Choose the axis and press *Measure counts*. This reads the start.
2. Move only this axis with the box, by a distance that you measure with a dial gauge, a caliper, or the scale of a rotation. x and y: a few mm. Fine z: 0.5 mm or more, **up**, away from the sample. Rotation: 10° or more. Enter the distance and press *Read*.
3. Go back to the start and press *Read*. If there and back differ by more than 2 %, measure again.
4. *As entered* means that your measurement confirms the numbers of the setup. They stay, because they are more exact than a distance measured by hand. If yours differ a lot, do not enter them: compare with the maker's program first.
5. *Enter in the settings*. It holds from the next start.

<details>
<summary>Numbers for an MCM5000 to compare with</summary>

| Axis | Counts | Steps | Source |
|---|---|---|---|
| x and y | 2 per µm | 25.6 per µm | Thorlabs, Iris |
| fine z | 10 per µm | 25.6 per µm | Thorlabs, Iris |
| rotation | 873 per degree | 23,728.1 per degree | Thorlabs (Iris has 23,571 steps) |
| coarse z | 1 per µm | 5 per µm | Iris only |

</details>

### Travel

Press *Measure travel*, go to one end that is safe, *Read*, go to the other end, *Read*. An end is as far as nothing touches, not as far as the motor goes. Where the motor goes no farther, the controller tells no position: move back a little, then *Read*.

<details>
<summary>Where the zero has to be</summary>

pyRIS takes control only if a new zero during a move would be noticed and harmless:

- **x and y:** the travel begins at least 2 mm from the zero of the controller.
- **Fine z:** the zero lies at least 2 mm deeper than the travel, because the objective then goes up until it is stopped.

If this is not so, set the zero at one end of the axis (fine z: the deepest place that is safe) and measure the travel again.

**After power off.** Travel and saved places are right only if the controller keeps its count. *Check the zero* reads it before and after you switch the controller off and on. First raise the objective, because z may sink without power.

</details>

<details>
<summary>What is found this way, and what is not</summary>

| | |
|---|---|
| Motor of an axis, counts and steps | yes, as exact as the distance that you measured |
| Direction | z: yes. For x, y and rotation pyRIS keeps what is entered, because either direction can be the positive one |
| Allowed travel | yes, the ends that you choose |
| Zero kept when switched off | yes |
| How the image moves with the stage | no: use *Calibrate* or [Size of a pixel](#size-of-a-pixel) |
| Speed, acceleration, play | no |

</details>
