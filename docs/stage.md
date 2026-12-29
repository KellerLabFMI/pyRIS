# Stage and saved locations

Move the microscope, keep places, find them again on another day, and record at many of them one after the other. This page is about [two-photon](two-photon.md) setups.

| Section | |
|---|---|
| [Allow pyRIS to move the stage](#allow-pyris-to-move-the-stage) | off at first, for a reason |
| [Move it](#move-it) | arrows, fine and coarse z, origin |
| [Saved locations](#saved-locations) | keep a place with its picture |
| [Find a place again](#find-a-place-again) | the next day, from the picture |
| [Find focus](#find-focus) | the best depth, by itself (experimental) |
| [Record at several locations](#record-at-several-locations) | a table, by itself |
| [Size of a pixel](#size-of-a-pixel) | with moves of the stage |
| [Measure the stage](#measure-the-stage) | motor, counts and travel, for a new setup |

## Allow pyRIS to move the stage

> **At first the padlock is closed: pyRIS cannot move the stage.** Many stages also have a control box, which can move them too. What a stage does if box and computer send at the same time is often not known, as with the MCM5000, and the objective may go where nobody wants it.

While it is locked, nothing in pyRIS moves the stage. A real stage is not even connected, so its position is not shown.

**To allow it,** once you are sure that only one of the two can send: *Settings, Stage, Move the stage with pyRIS*. It counts from the next start on.

**Then press *Take control*,** after every start. Until then the control box has the stage. **Look at the microscope first.** From this place pyRIS may go only

| x and y | up | down | rotation |
|---|---|---|---|
| 2.5 mm | 2 mm | 0.5 mm | 10° |

You can change these limits in *Settings*. To go farther, press *Leave to box*, look, and press *Take control* again.

### When pyRIS stops the stage

| What happened | What pyRIS does |
|---|---|
| **The stage moves without an order from pyRIS,** by the control box or a fault | stops it, with a critical warning in front of all windows |
| **It is told to move, and its position does not change** for 1.5 s, or it stops too early | stops it, with a critical warning in front of all windows. Something may be in its way, or its position is not read |
| **The position changed, but the image is the same** | the same warning, and stops it: the specimen may stick to the objective, or the position is wrong. During a recording or a series at several locations pyRIS only warns, and you decide |

**Look at the microscope,** then press *Take control* again.

<details>
<summary>When these checks see something, and when not</summary>

- The position is checked without an image, so also between two locations while the light is off. Small steps add up, so it is noticed while you hold an arrow button too. Time and distance are in *Settings, Stage*.
- The images are the last ones before a move and the first ones after it, for moves of at least 12 pixels in x and y, or 20 µm in z. This needs enough to see, the full field on the screen, and *Register* off. If it is too dark or too empty, it says nothing.
- The piezo and a focus lens give no position, so these checks cannot see them.
- **Not every stage can notice an obstruction.** Some controllers only count the steps that they send: [which ones](moving-parts.md#where-pyris-cannot-notice-an-obstruction). The panel *Stage* says so. The images are then the only sign.
- To move something by hand, press *Leave to box* first. Then there is no warning.

</details>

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

1. **Enter the subject ID** and press Enter. Origin, locations and pictures then come from the folder of this mouse on your server and are saved there, for all setups. For a new mouse pyRIS asks before it makes a folder.
2. ***Save here*** keeps the position together with an image of the place. You can press it right after a move: pyRIS waits until the stage rests, and then takes new frames.
3. ***Go to*** takes you there. With *Then check* the picture is compared after every move.

**To take a new picture,** go to the location and press the same button, which is then called *Replace reference* (*Add reference* if there is none yet). It asks first, and so does the button that deletes a location. Otherwise the first picture always stays.

On the map, a small arrow beside a location says that it lies above or below the present plane. *Load* opens what was saved with a recording, and warns if it belongs to another mouse.

## Find a place again

After the mouse was mounted anew, all positions are shifted. Find **one** location by its picture. pyRIS shows how far it is off, and asks whether to correct all locations by this. If the mouse was not moved, press *Not moved*.

1. **Once for each setup:** *Calibrate* measures how the image moves with the stage. Later this button is in *Settings, Stage*.
2. Press *Measure shift*. pyRIS compares the live image with the picture, at some depths around the present one. It says how far off x, y and z are, how much the tissue is turned, how similar the images are, and which arrows lead there. If no place is clearly the right one, it says so.
3. Press *Move there*. It moves and measures again.

![A reference found again, with the suggested move](screenshots/twophoton_find_reference.png)

**By eye:** *Show saved image* shows the picture in place of the live image. *Lay over live image* shows it on top in the opposite colour, so it is white where they agree.

### When a saved location is out of date

A saved location is a picture and the numbers of the stage. The numbers fit only as long as nothing has shifted. **pyRIS never changes them by itself. It asks,** and says what it recommends, why, and what is kept. *Cancel* leaves all as it was.

| It asks when | |
|---|---|
| *Measure shift* found the place clearly, but not where it was saved | from 2 µm in x and y, 3 µm in z or 0.5° on; less may be the error of the measurement. After the mouse was mounted anew, always |
| you press *Here it is* | you say by eye that the location is where the stage is now. If the images were not compared there, press *Measure shift* first |

- With your yes, all locations of the list get the same shift and turn. The pictures stay, and so do the files of earlier sessions of this mouse.
- What is still off after the next *Move there*, up to 5 µm, is corrected without a second question.
- If the location is where it was saved, only the stage was somewhere else: *Move there* is enough. Where pyRIS does not move the stage, values and arrows say how far to move it by hand.

## Find focus

> **Experimental, tested with simulated tissue only.** The panel is not shown on the setups of the lab. A setup made with **New setup** switches it on in Settings, *Find focus (experimental)*; another one with `focus_finder: {offered: true}` in its `rig.yaml`.

*Find focus* goes through the depths around the present one while the laser scans, and stays at the best one. *Back* returns to the depth from before. It needs no extra hardware. If the setup has a piezo (`scanner.piezo`), the piezo moves the focus; otherwise the motorized fine z of the stage does.

> **pyRIS cannot see the objective or the sample.** Nothing moves before you have looked and entered how much free space there is below the objective. If this number is too large, or the µm per volt of the piezo are wrong, no program can prevent a collision. Try the search first with nothing under the objective.

An image with an optical section is sharp at every depth, so choose what the best depth is:

| Look for | Goes to | Use it |
|---|---|---|
| Sharpest detail | the depth with the most fine structure | at a new place; also with one photon and no pinhole |
| Strongest signal | the brightest depth | with two photons, or with a pinhole. Without one the brightness hardly changes with the depth |
| Like the saved image | the depth that is most like the image of the chosen saved location | to come back to the same cells |

1. Start live view and set the laser power. The search does not change it.
2. Look at the objective and enter the *Free space below the objective*: at least so much, down to the glass or the sample.
3. Choose what to look for, and how far to look above and below (*Range*).
4. Press *Find focus*. The panel then says how much deeper or higher the focus is, or why it went back.

**It goes back to where it was** if no depth is clearly better than the others, if the best one lies at the end of the range, if the image there is not as good as in the search, or if the stage was moved meanwhile. Active cells change the image within seconds: more *Images at each depth* (Settings) make the result steadier.

- **A piezo at the end of its way can look to one side only.** The panel says which voltages it will look at.
- **Saved locations hold the place of the stage, not the offset of the piezo.** After a search with the piezo, *Go to* returns to the saved place only with the same offset. Each recording has its offset in the `.ini` (`pyris.piezo_offset_v`).

**To enter once for a piezo** (Settings, *Scanner*), measured with nothing under the objective: how many µm the objective moves for one volt, and whether it goes deeper or higher with more volts. Without both the search refuses. It also refuses without the allowed travel of fine z (Settings, *Stage*).

<details>
<summary>What keeps the objective away from the sample</summary>

- **Free space:** the search refuses a range that needs more. What was used up by going deeper is taken off, also over several searches and by hand. It has to be entered again after a move of more than 500 µm, for another mouse and at every start. It is never saved.
- **Range:** at most ± 50 µm, whatever the settings say. A range that does not fit is refused.
- **Piezo and stage together** stay in the allowed travel of fine z. A quarter of the range is added, because a piezo can swing too far after a step. If the piezo goes deeper with *less* voltage, its whole way down to 0 V is added too: there it goes when the computer loses its power.
- **After a search with the piezo** the found offset is not kept in the profile: at the next start, with another mouse, it could be too deep.
- **The stage moves during a search with the piezo:** the search ends, and the piezo goes back.
- *Stop search*, *Stop* and errors: the piezo goes back to where it was, the stage stands still. If the way back fails, the scan ends, which brings it back too.
- *Back* is refused once the stage or the piezo has moved.
- The motorized fine z also keeps its own limits: allowed travel, room since *Take control*, first checks, and a stop if it moves without an order.
- No search during a recording or with several piezo layers. If there is a limit for the energy at the focus (`power.max_focus_nj`), it has to hold at the highest depth too.

</details>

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
