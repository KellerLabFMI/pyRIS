# Virtual reality

What the mouse sees: tunnels, gratings and noise, on a dome, a toroidal screen or two flat displays. It moves with the [VR controller](vr-controller.md).

![Virtual reality](screenshots/vr.png)

> Not run with a real projector yet. Try it: `uv run pyris --rig "rig4-2p-aux vr" --simulate`

It is the view *VR controller* of the page [Sensory stimuli](sensory-stimuli.md), or a window of its own. Do not run both at the same time.

## Show something

1. Choose the *Screen of the mouse* at the top, and the projector or display that the picture fills.
2. Choose a stimulus and its settings. Save them as a [profile](users.md) if you need them again.
3. Press *Show*. It can be started and stopped at any time, also during a recording.

**What the mouse sees** is shown beside it, straightened, from the place of the mouse. This is what pyRIS computes, not what a camera would see. If mirror or projector stand wrong, it does not show it.

*Rotate left*, *Rotate right*, *Flip horizontal* and *Flip vertical* change the picture on the projector at once.

## The stimuli

| Stimulus | What it is | Screen |
|---|---|---|
| **Tunnel** | endless, moves with the visual flow | all |
| **[2D tunnel](#2d-tunnel)** | the mouse also turns, and runs to a target for a reward | toroidal |
| **[LFM tunnel](#lfm-tunnel)** | a patch of a wall stands still while everything else moves | toroidal |
| **Gratings all around, grating patches** | one condition of the table at a time, with grey or the next grating standing still in between | all |
| **[Patches on the walls](#patches-on-the-walls)** | gratings on places of the tunnel walls | toroidal |
| **[Sparse noise](#sparse-noise)** | black and white dots on grey | toroidal |
| **Stripes, gratings on the displays** | [drawn evenly on the glass](#two-flat-displays) | flat displays |

**What was shown is in the recording.** Each condition has a voltage on the marker output. Connect it to an input of the auxiliary recorder.

**Late pictures** are counted in the footer. If there are more than a few, see `margin_ms` in *Settings*.

### 2D tunnel

![2D tunnel](screenshots/vr-tunnel-2d.png)

The mouse runs to a blue target and gets a reward. The screen is grey for a pause, and the next run begins at the start.

- **It needs** two inputs from the VR controller, running and turning, on one board, and a digital output for the reward. Enter them in *Settings, Board*.
- **Length:** the tunnel becomes longer as the mouse gets better. **Enter the length for each mouse,** because the last one stays there.
- ***Give a reward*** and ***Back to the start*** work while the tunnel is shown.
- ***Turn the view once in a run*** is a perturbation: the view jumps to the left or right, in as many of the runs as you enter.

> The reward output is on for one picture, 1/60 s with a projector at 60 Hz. How much the mouse gets depends on what the output switches.

<details>
<summary>How the length changes, and what is recorded</summary>

- After every 4 rewards the mean time between them is compared with the wanted one (26 s). If the mouse is faster, the tunnel becomes longer by the same factor, by half at most. It never becomes shorter by itself.
- Each recording of the auxiliary recorder on the same computer gets a `.vrd` file with the length, the time of each run and the mean time between the rewards. Enter the same file in both programs: *File with what is shown* here, *File with what the virtual reality shows* there.
- x, y, heading and perturbation can each have an analog output for the recorder.

</details>

### LFM tunnel

![LFM tunnel](screenshots/vr-lfm.png)

Local feedback mismatch. The VR controller asks for a patch with the voltage of a second input, for as long as the voltage stays. The page shows which voltage stands for which patch. Then the patch moves on with the wall, and the next one can come when the mouse has passed it; a digital output says when.

With 1 V nothing is changed here: then the VR controller itself stops the visual flow. Other patches are entered under `lfm`, `conditions` in the settings of the setup.

### Patches on the walls

![Patches on the walls](screenshots/vr-wall-patches.png)

Gratings on one of four places of the walls (left or right, above or below the eye) or on both walls, one at a time in random order, with grey in between. Other places are entered under `wall_patches`, `conditions`.

### Sparse noise

![Sparse noise](screenshots/vr-sparse-noise.png)

A few black and white dots on grey, others every 0.25 s, for 590 s. The places of all dots go into the `.vrd` file, a line for each picture, and the marker output has a short pulse when the dots change. **Begin the recording before *Show*,** so that the first line belongs to the first pulse.

## Projector and dome

*Ring on the projector* sets place and size of the ring, changed at once. A spherical mirror throws it onto the screen.

**Check it with the calibration image.** It shows lines for the directions, every 30° around and every 15° up and down.

1. While no stimulus is shown, press *Calibration image*.
2. Look at the screen from the place of the mouse. It is right if
   - the words can be read and are not mirrored,
   - *AHEAD* is ahead of the mouse,
   - the thick horizontal line is at the height of its eyes,
   - the two white edges of the ring are at the edges of the toroidal screen.
3. If not, flip or rotate the picture and change *Ring on the projector*. The image follows at once.
4. Save the settings, and press the button again for the grey screen.

No marker is given meanwhile, and the ball does not move the image.

## Two flat displays

Two displays that meet in a V in front of the mouse act like two windows to the tunnel: each pixel shows what the mouse would see in its direction. For that, measure and enter on the page *Stimulus*:

- width and height of the visible part of one display,
- the angle between the two,
- the distance from the eye straight ahead to the edge where they meet,
- the height of the eye above the lower edge,
- the gap: what is not visible where they meet, both frames together.

Nothing is shown on real displays before what the stimulus needs is entered.

*Stripes on the displays* and *Gratings on the displays* are drawn evenly on the glass, not for the eye. They do not need the angle, the distance and the height of the eye.

<details>
<summary>Several mice in one window</summary>

`uv run pyris --rig "rig1-wf-1c-4x vr" --simulate` opens four virtual realities, each drawn in a process of its own.

- All setups show the same gratings at the same time, also one that is started later. Tick *Own gratings for each setup* on the overview to give each its own settings and order.
- Small changes of the visual flow are dropped as noise. Tick *Slow running moves the picture too* to keep them until they have added up.
- One process reads the inputs of all four, because a board gives them to one program only. If the board is unplugged, the stimuli that move stop with a message. pyRIS opens it again by itself, and *Show* goes on.

</details>

<details>
<summary>If you know the lab's Panda3D programs</summary>

The stimuli take the place of `infinite_tunnel.py`, `automated_tunnel_2d.py`, `lfmVR.py`, `movgrating_VR.py`, `localGratings_VR.py`, `movpatch_VR.py` and `noise_VR.py`, those of the flat displays that of `infinite_tunnels_main.py` and `movgratings_main.py` (VR_HAS).

</details>

## Your own screen

Which screens a setup has is in its `rig.yaml`, or chosen in *Settings, Computers*: `vr: {rig4-2p-aux: aux}` stands for the VR controller and the screen of that computer. With simulated devices every screen can be tried.

**Recordings come first:** each picture is drawn in a process of its own. Nothing is opened or changed in this view while something is recorded; it follows when the recording has ended.
