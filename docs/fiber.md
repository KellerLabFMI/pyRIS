# Fiber photometry

One camera looks at the end of a patch cable with up to a few dozen fibers. Each fiber is a circle on the image, and the mean of its pixels is its trace. A laser with a galvo scan head can stimulate the fibers one by one. For one fiber with a detector instead of a camera, see [Fibre photometry with a detector](photometry.md).

> Not run on real hardware yet. Try it: `uv run pyris --rig rig8-fiber --simulate`

| Part | Example: rig8-fiber |
|---|---|
| camera | Photometrics Prime 95B, 1200 x 1200 pixels |
| light for the image | LED, 595 nm |
| laser, for stimulation | Coherent OBIS, 473 nm: power over USB, light switched by a TTL line of the board |
| mirrors, for stimulation | Thorlabs galvo scan head, two analog outputs |
| clock | one NI board |

If you know the lab's program FiberQuest: its fiber sets, protocols and scripts can be used as they are.

## A session

1. Page **Imaging**, *Live*. Tick *Live view of the whole sensor* to line up the cable. The dashed rectangle is the region that is recorded.
2. Choose the saved [fiber set](#fibers), or add a circle for each fiber and save the set.
3. To stimulate: page **Fiber scan**, [*Find fibers*](#find-fibers). Then choose a [protocol](#protocols) on the page **Stimulation**, module *Opto*.
4. Enter the subject ID and press *Record*. Without a protocol, a recording lasts as long as the duration says.

## Fibers

- Drag a circle to move it. *Move together* moves all of them, when the cable sits a little differently than the last time.
- Each fiber has a number, a name and a colour. Protocols and files refer to the number.
- A set is one `.csv` in the folder for fiber sets (*Settings, Fibers*). Places are in pixels of the whole sensor, so a set still fits when the region or the binning changes.
- After a fiber scan the circles are locked, because the scan belongs to these places. *Unlock the fibers* lets you move them.

**Traces:** one value for each frame. Drag to look at earlier frames. *Around the stimulations* shows the average of the trials as ΔF/F, one plot for each power, on the screen only.

## Stimulate single fibers

### Find fibers

The laser steps over a square of mirror voltages. Where a fiber is hit, its end lights up in the image.

1. Set a low power that lights up the fibers.
2. Press *Find fibers*. A coarse grid comes first, then a finer one around each fiber.
3. **Look at the map:** every fiber should have one compact spot. *Go to* points the mirrors at a fiber.

A fiber that was not found is named, and a protocol that needs it cannot start.

### Protocols

A protocol says which fibers are stimulated, at which powers and how often. Each is one `.yaml` in the folder for protocols.

- **Trial:** pre time, stimulation, post time. The post time is random between a minimum and a maximum.
- **Block:** every condition (fiber and power) once, in a new random order. *Every fiber* makes one condition for every fiber with every power in the table.
- **Stimulation:** one laser pulse per frame, in the dark gap between two exposures. The light of the laser never falls into an exposure.

The page says what is wrong before you can record: a power above the maximum, a fiber that was not found, a pulse that does not fit into the frame. The Imaging page shows how the frame is used and the longest exposure that fits.

<details>
<summary>Lasers with a shutter; what happens if the laser does not answer</summary>

- The time that a shutter takes to close is kept free as well, and a pulse is at least as long as it takes to open. While these two times are not entered, protocols are refused.
- The power is set over USB before each trial, while no light can come out. If the laser does not confirm it in time, there is no more light in this recording. The recording goes on, and the window and the files say so.

</details>

### Laser by hand

*Light on* gives light where the mirrors point, at the power set. *Park* sends the mirrors to the park position.

- **Presets:** click one to set its power. Hold it for a second to store the present power in it.
- **The power is the setting of the laser,** not the power at the end of the fiber. More than the maximum of the setup is refused.
- The light goes off, and the mirrors are parked, on *Stop*, on an error and when the program closes.

## Files

| File | Content |
|---|---|
| `S1-T350012.tif` | the movie, 16 bit, BigTIFF, one page per frame |
| `S1-T350012_config.h5` | all settings, the fibers, the fiber scan, the protocol and every trial with its frames |
| `S1-T350012_aux.h5` | time of each frame and the mean of each fiber, each with description, unit and sampling rate |

<details>
<summary>Recordings of more than 5 minutes</summary>

They go on in a new movie with its own stack ID and its own two files, without a gap. For one movie however long it is, switch off *Limit the length of a file* in *Settings, Storage*. In a divided recording:

- The group `recording` of each `_config.h5` says which movie it is, the first stack ID, and how many frames are in the movies before.
- The table of trials has those whose stimulation starts in this movie, with frames that count from its start. The pre time of the first one can be in the movie before (`start_frame` is negative then), the end of the last one in the movie after.
- `computer_time_s` starts at 0 in each file; `camera_frame_number` goes on.

</details>

## Who starts the frames

Choose it when you wire the setup (`board.frames_started_by` in its `rig.yaml`). **Protocols need the board.**

| | `board` | `camera` |
|---|---|---|
| Needs | a cable from the board to the trigger input of the camera | nothing; with a cable from its exposure output to the board, lost frames are seen at their place |
| Frame rate | as you set it | as fast as the exposure allows: 69.5 Hz for 11 ms on 400 x 160 pixels |
| Live, recordings, laser by hand, Find fibers | yes | yes |
| Protocols | yes | **no**: a Prime 95B at its own rate exposes without a pause, so there is no dark gap for the laser |

Another camera, LED or laser: the gear buttons on the page, then a restart.
