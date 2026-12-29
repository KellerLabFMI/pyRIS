# Two-photon: stage and places

Design, and the reasons for it: depth, control box, zero, references, places of a mouse, several locations. Part of the [specification](../specification.md).

**On this page:** [z](#z) · [The control box moves the same stage](#the-control-box-moves-the-same-stage) · [Everything else that moves](#everything-else-that-moves) · [A new zero](#a-new-zero) · [Size of a pixel, from moves of the stage](#size-of-a-pixel-from-moves-of-the-stage) · [Values of the axes, found by hand](#values-of-the-axes-found-by-hand) · [Finding a reference again](#finding-a-reference-again) · [The chosen location is the reference](#the-chosen-location-is-the-reference) · [Places of a mouse](#places-of-a-mouse) · [Several locations](#several-locations)

## z

A depth is fine + coarse z, for saved locations, the depths of a z series, and the kept z. Only fine z is moved by a go-to (`engine.go_to`, `stage.moves`); the rotation moves only with its own arrows, and coarse z only at the microscope: the window shows it but has no button for it. A place that was saved with another rotation (by more than 0.5 degrees) is refused. A way goes up first, then sideways, then down, and always ends downwards by `stage.backlash_um`. Farther than `stage.max_goto_um` (x, y: `max_goto_xy_um`): refused.

## The control box moves the same stage

(`devices.Stage`)

Every reading is compared with what pyRIS ordered: an axis stays where it rests or on its way to the target, within `stage.unexpected_um`. If two readings in a row say otherwise, or a move does not arrive in `timeout_s`, the stage is stopped and left to the box: pyRIS moves nothing until *Take control*, which is refused while the stage moves. The box also has it after every start and every new connection. *Leave to box* does the same by hand.

**The readings have to follow the orders** (`Stage._check_moves`): an axis that was sent farther than `stage.unmoved_um` and whose position does not change for `unmoved_s`, that stops before its target, or that gives no position on its way, is stopped, left to the box, and `critical` is set. Orders that count as arrived at once (within `tolerance`) are added up, and an order that comes meanwhile does not start the time anew. An MPC-200 says nothing during a move, so its time begins at the end of the move (`_unread`).

`engine/twophoton/imagewatch.py` compares small copies of the images on screen before and after each move, in a thread of its own: "the same" is a correlation above 0.9 of that between two halves of the images of one place, "another" below 0.6, and nothing is said in between or where the halves are not alike (0.3). It tells after such a stop whether the stage did stand still, and warns if the position changed and the image did not; an image alone ends no recording and no series. Critical warnings go through `engine.alarms` to a window in front of all others (`base_window._show_alarm`), also those of everything else that moves (below). The piezo and a focus lens give no position, so nothing of this can see them.

Jobs and z series that are under way end with an error. Stop goes before everything that waits, drops the moves that wait, and has to be confirmed by the controller (three tries); z is stopped first. All this lowers the risk; it cannot rule out a collision. The PC is connected to the MCM5000 with a USB cable, and the control box does not share that line (corrected 2026-12-29; one shared RS232 line was assumed before, hence the name of the setting). Both can still order moves, and what the controller does if both do so at once is not known. So as long as `stage.shared_line` is not `false`, moving the stage with pyRIS is locked (`devices.locked`), and that is how every setup starts. It is one lock for everything that moves the stage (arrows, *Go to*, *Move there*, *Calibrate*, a search in depth, z series, recordings at several locations): their buttons are grey and say on hover to use only the physical controller, and the engine and the device refuse too. A real stage is not even opened, because asking for the position is sending as well; it then gives no positions. The simulated stage shows them. What moves nothing still works: *Set origin*, the relative z, the reference images, and *Measure shift* in x and y. Settings, Stage, *Move the stage with pyRIS* sets `shared_line: false`, after a window that says why it is dangerous, for the next start; taking the tick away stops and locks the stage at once. pyRIS never sends home (`Z`, through the whole travel) and never sets a new zero (`z`).

## Everything else that moves

(`engine/follows.py`)

A device notes each order in its `watch` once it has taken it, and `follow_up(status)` compares it with each reading in the thread of the device (`Link`). What is not there in time, a driver that raises `Blocked`, and a device that falls silent on its way go to `Link.take_alarms` and from there to `engine.critical`. What was there once is followed on (`watch.moved`): a change at rest that two readings one after the other show is the same warning. A motor of the laser power has to be more than `Power.ASTRAY` away.

Stage and micromanipulator warn only while they are moved from here (decided 2026-12-28): what a hand at the control box does looks the same in the readings. It covers laser power, disk units, pinhole wheels and the shutter of an imaging laser. It ends no recording. The micromanipulator (`Stuck`) and the commutator do the same in their own threads.

Every driver of a kind that moves says in `position_is` what its position is worth (measured, counted, unknown, ordered); a test asks for it, and the windows show it.

## A new zero

The panel of the MCM5000 can set one (`z`), and no command tells that it happened; then `min` and `max` and all saved places are wrong. So:
- `take` gives a room around the place where the stage stands (`Stage.room`; `stage.room_xy_um`, `room_up_um`, `room_down_um`, `room_deg`), while somebody looks at the microscope. It is counted from there, so a new zero from before cannot shift it. `check` refuses a target outside of it or outside of `min` and `max`. It ends when the box gets the stage.
- `take` is refused while an axis stands outside of its travel, and says that this can be a new zero.
- While pyRIS has the stage, a new zero is a jump. At rest it is seen at once. During a move the count begins at 0 and goes on to the same number, so the first reading after it, about 0.3 s later, has to lie outside of the travel: the MCM5000 is taken only if the travel of x and y begins 2 mm from 0, and the zero lies 2 mm deeper than the travel of fine z (`zero_too_near`). Until it is stopped, fine z then goes up. Thorlabs' program lets these axes run at 5.8 mm/s; the speed on the rigs is to be checked.
- An axis under way may not go back behind an earlier reading.
- The rotation is left out, because its zero is in the middle: a new zero during one of its single steps can shift its room by at most that step.
- x and y go on for one or two readings, until they are stopped. Only a switch that disconnects everything else while pyRIS has the stage prevents this.

## Size of a pixel, from moves of the stage

(`pixelsize.py`, `gui/twophoton/pixel_size.py`, in the Stage panel)

Images at the start, after x, back, after y, back, and after z if wanted: by pyRIS (`alone`, only while it may move the stage; fine z goes up) or one by one while the user moves (`begin`, `image`), which moves nothing and so also works while the stage is locked. Each move is compared with the middle of the two images at the start around it, so an even drift does not count. What is left at the start is shown; an error above 5 % is a warning. With positions the result is the same matrix that *Calibrate* gives, kept with the rotation. Without them the user enters the distance, the direction is not known, and only the size is kept (`calibration.um_per_px`): Find reference keeps its matrix. The shift with depth is kept too (`calibration.sideways`, µm per µm), until it is measured again. The size holds at every rotation. With a real resonant scanner it is also kept for files of Iris at the zoom of pyRIS (`zlayout.keep_for_zoom`): Iris writes the volts of the resonant scanner and the whole range of the y galvo. `enter` takes the size from the user, width and height apart (`calibration.size_entered`), and leaves that matrix alone too; a later measurement replaces it. The Stage panel shows the size in use, with where it comes from, in the heading of this part, which is a line that is there anyway: Saved locations has to stay in view on a screen of 1080 lines. The page PSF does not, because it measures at a zoom of its own.

## Values of the axes, found by hand

(`stagevalues.py`, `gui/twophoton/stage_values.py`, in Settings, Stage x, y, rotation and Stage z)

The user moves one axis, pyRIS reads the counts of all five motors (`Stage.counts`; `counts_once` if the stage is not open, which opens the port for this reading alone). It sends only `?8` (encoder) and `?0` (steps that were ordered), with at least 50 ms for each command, as Iris and Thorlabs' own program do. At the very end of its travel a motor answers `LL` or `UL` instead of a number: the user moves it back a little and reads again. While the stage is locked, `begin` and `read` need `hands_off` for each reading: the user says that nobody touches the control box and that Iris is closed. The box may stay connected, its display and Iris read side by side too; the tick goes out after each. The lock stays as it is. Two readings in a row, of at most four, have to agree within 3 counts, encoders and steps: a single wrong answer is not taken. The motor is the one that counted most; if another moved by more than 5 % of it, the measurement is refused. The counts are the mean of the way there and the way back; more than 2 % between them is a warning. z has to be moved up, which gives its direction. The travel is what lies between the two ends that the user went to. pyRIS reads the encoder and orders steps, and one µm is not the same number of both (Iris: x 2 counts, 25.6 steps), so an axis has `counts` and `steps`, both from the same move (`steps_of`). Before a move the driver asks for both. If they put the axis at places that differ by more than `unexpected_um`, it refuses, because wrong numbers or a lost zero would send the stage somewhere else. A measurement within 5 % of the entered counts, and with the same steps for each count, confirms the entered numbers instead of replacing them. New counts take out a travel that was entered for others, and without one the real stage is not opened. *Enter in the settings* saves for the next start.

## Finding a reference again

(`register.py`, `finder.py`)

1. *Calibrate* (Settings, Stage; in Find reference only while there is no calibration for the present rotation): the stage moves by -30, 0 and +30 µm in x, then in y. The shifts of the image give the 2 x 2 matrix from µm of the stage to pixels. It is refused if the two halves differ by more than 6 %. It is kept in `stage.yaml` with the rotation of the stage at which it was measured, and holds only there.
2. Depth: mean images every 3 µm over the chosen range, then every 1 µm around the best one. The similarity is the normalised cross-correlation of what overlaps, over all shifts and angles from -10 to 10 degrees, after taking away the slow background. A parabola through the best five depths gives z. For the last step the similarity is divided by the square root of how alike the even and the odd frames of that depth are (`register.likeness`): noise lowers a correlation, and a depth with dimmer or fewer cells has more of it. Without this the result was up to 3 µm beside the true depth (#65).
3. Shift and angle at that depth: least squares at full size, for fractions of a pixel. The even and the odd frames are measured apart as well; half their difference is shown as the error (tooltip). This is the effect of noise only.
4. The result counts only if it is at least 1.4 times as good as any other place. Otherwise nothing is suggested. If the best depth is the first or the last one, the panel says that the reference is probably farther.
5. After the move x and y are measured once more.

The other places of the file are turned by the angle around the reference and shifted with it. An angle that is wrong by 0.1 degree is 1.7 µm at 1 mm, and a tilt of the tissue is not corrected: measure again at the new place with its own reference. On simulated tissue x and y are right to about 0.2 µm and z to within 0.7 µm (6 places, 4 runs each; before the noise was taken into account 1.8 µm). The error in the tooltip is smaller, because it knows only the noise and not the activity of the cells. In a mouse it also depends on movement, brightness and how much the cells have changed; this has not been tested.

## The chosen location is the reference

(`gui/twophoton/locations_panel.py`, `find_panel.py`)

There is one place to choose it: the list of Saved locations. It is as high as the chosen row, opens with the arrow beside it or a click, and closes when a row was clicked, after the time of a double click, so that the second click does not hit the button that comes in its place. Its image is what *Find reference*, a part of that panel, compares with; neither the stage nor the drawn ROIs change.

- *Save here* saves the location with the images of the running live view: in the folder of the mouse, or without a mouse as a `_rois.json` in the folder for records, whose path is in `stage.yaml` (`kept`). Without Live a location of the setup is saved without an image. While the stage is at the chosen location (within 5 µm) the button is *Replace reference* (without an image yet: *Add reference*) and replaces only its image and its position. It asks first, as deleting a location does. Each of these questions says in a few lines what pyRIS recommends and why.
- *Load* shows everything that was saved with a recording; its cross goes back to the own list. In it only recordings have an image of their own: for the other places that of the file stays the reference.
- *Here it is* moves all locations of the list, also those of the setup without a mouse. A warning says before by how much (`Finder.here`), and Cancel is the default. Without a mouse the old positions are replaced in `stage.yaml`; with one the files of earlier sessions stay.
- *Then check* beside *Go to* starts the comparison on arrival; not if the way ended elsewhere.

- *Values*: always the change from the present position of the stage to the best match, so they get smaller on the way there. The sign is that of the position on the Stage panel; the word beside it (right, down, deeper) is the arrow button that does it, also in a flipped view. The direction comes from *Calibrate*, so it does not matter which way an axis counts. The turn of the tissue is shown and never corrected.
- *Saved locations stay* when one of them is checked. No measurement changes them by itself. If the place was found clearly, but not where it was saved (more than `DRIFT`, 2 µm in x and y, 3 µm in z, or 0.5 degrees; always while they are held back, after the mouse was mounted again), the change is in `Finder.proposed`; the window asks, and only `Finder.change_places` updates them. A depth that was not measured is not changed. After a no it is not asked again on *Move there*; after a yes, what is left then is corrected without asking again, up to 5 µm (`LEFT_UM`). If it is seen by eye that the mouse has slipped: *Move there*, then *Here it is* moves all of them.
- *Preview*: *Show saved image* shows it in place of the live one, *Lay over live image* over it. Every channel keeps its colour and the reference gets the opposite one (magenta over green, cyan over red), so that it is white where they agree; for grey, magma and pale or dark colours it is magenta over green. The channels are side by side meanwhile. It works while the stage is moved by hand. Display only.

## Places of a mouse

(`engine/mousefolder.py`, `mouse.py`, `irislist.py`, `gui/twophoton/mouse_field.py`)

Origin, saved locations and reference images belong to the mouse, not to the setup. With a subject ID in the field *Subject ID* of Saved locations they come from the folder of the mouse and are saved there. Without one everything is as before: the locations are those of the setup, in its `stage.yaml`. The field is empty at every start, so that no mouse is taken over from the last user.

```
<mouse_folder>/<user>/<mouse>/pyRIS/          what is beside pyRIS/ belongs to other programs and is never changed
    20261224_101500_rig2-2p_rois.json         all places, the origin is the first. One file per session, the newest one counts
    stage_rig2-2p.yaml                        of this setup: position of the origin as its controller counts, calibration, kept z
    images/20261224_101502_rig2-2p_V1_ch525.png   16 bit, never written over
```

- *One file per session*: the first change after the mouse was opened makes a new file, later changes of that session rewrite it. Nothing of an earlier session changes, so each of these files says how it was then.
- *A place* is so many µm from the origin (z: fine + coarse, one number), with its images of all channels, its settings for a recording, the angle of its images (`turned`) and `site_id`, the first stack ID recorded there. It has no positions of a controller: these are only in `stage_<setup>.yaml`, which is why every setup has its own.
- *Mounted again*: all positions are off by the same shift and turn. Go to, kept z, new places and recording at several locations are refused until one place was found, with *Measure shift*, *Here it is*, or *Not moved* if the mouse was not taken out. Then all places move with it (`MousePlaces.found`), once the user said yes to the warning. *Set origin* asks in this state whether this is the old origin (all places move with it) or a new one (the list begins again).
- *Another setup*: ways are converted with the calibrations of both (`between`), images are scaled to its pixels (`rescaled`). So it has to be calibrated first. This assumes that no setup shows the tissue as a mirror image of the other. Power and gain are not taken over. An image saved before its own setup was calibrated has pixels of unknown size: it is shown, for finding the place by eye, but *Measure shift* refuses it. It gets the size as soon as its setup is calibrated with this subject.
- *Images*: a place is saved with an image of its own (`placeimage.py`), so Live has to run. Not the one on screen: that is a running average, which shows the place before for a while after a move. The frames are taken after the stage came to rest, at least a quarter of a second of them or as many as the average has, and the stage has to be at the same place after the last one. The engine refuses images that were taken elsewhere. Drawn ROIs are not saved with it; those of older files are kept in the file and not shown.

*Whose mouse?* The folder says it: the user in whose folder there is one with this ID. Only for a new mouse pyRIS asks before it makes the folder, which also catches typing errors. The ID begins with the first and the fifth letter of the user name. One user with these initials: suggested. Several: nobody is preselected, and the last mouse of each is shown to tell them apart. None: the name of a new user can be typed; its letters have to fit. If two users have a folder of the same mouse, it asks which one is meant.

*Server and this computer.* Every save goes to `mouse_folder_local` first; a thread copies it to `mouse_folder`, the images before the file that names them. Nothing waits for the server, and a recording never does. If it does not answer, a line under the subject ID says so and the files are copied later, also after a restart. Files that were not used for `mouse_folder_keep_days` (30) are deleted on this computer, but only if the server has them with the same content, and never those of the mouse that is open. `mouse_folder` itself is never made: a wrong path would look like an empty lab. Until the folder on the server is known, rig2-2p and rig4-2p have a dummy: a relative path (`data/mice_dummy_server`), so a folder of pyRIS on this computer. That one is made, nothing is deleted from `mouse_folder_local` meanwhile, and a line under the subject ID warns of it. With another `mouse_folder` everything in `mouse_folder_local` is copied again, to the new one. Simulated devices use `test_mouse_folder`. If another setup saves the same mouse meanwhile, that line says so; both files stay.

*Lists of Iris.* A mouse without places of pyRIS, but with lists of the POI navigator in its folder, can start with the newest one. Only the absolute positions are used: the relative ones of a row count from an origin that may have been set later. Its images have one channel. *Measure shift* compares it with the first PMT; this was not tried with a real image of Iris. If nothing is found, find the first place by eye, then *Here it is*. Whether x, y and z count in the same direction in both programs is a setting (`iris`), empty until somebody compared them; until then no list is read.

## Several locations

(`tour.py`, `gui/twophoton/tour_panel.py`)

Each saved location has a `record` in `stage.yaml`: whether it is ticked, the kind of recording, duration or depths, laser power and gains. A new location gets the settings of the Imaging page; if its depth lies outside the z range, the range is moved so that this depth is its middle. Imaging region, piezo layers, phase offset and the drawn ROIs are the same for all.

z start and z stop of a place are taken from the present depth with a button, not typed. If the stage is more than 5 µm away from the place in x and y, or turned by more than 0.5 degrees, a warning says that this may be a different ROI, names the one it is at, and offers to set it anyway or to go there.

1. Before the first move everything is checked for all places: the way there and back, depths, power (also in mW), gains, disk space. One problem refuses the whole series and names the place.
2. The stage goes there like a go-to: x, y and fine z only, never coarse z or rotation. Meanwhile the scanner stands and the shutter is closed. Power and gains are set on arrival. The recording starts when the devices report them, so that they are in its `.ini`.
3. Each place is a normal recording with its own stack ID and files (a long one continues in further files, each with an ID of its own). `.ini`: `pyris.location`, `location_number`, `location_round`, `location_first_stack_id` (of the series), `location_x_um`, `location_y_um`, `location_z_um` (fine + coarse, as saved) and, in every recording, the real position `pyris.stage_*`. `_acq.json`: `location`, with all settings.
4. Stop ends the series, also on the way. It ends by itself with an error if the stage does not arrive or a recording is not complete, because the next one would most likely fail as well. Power and gains go back to what they were, and only then the next recording can begin.
5. The wavelength cannot be changed during the series, power and gain not on the way.
6. *Follow drift* (`drift.py`; `drift.offered`, off on rig2-2p and rig4-2p): in round 1 a live view at each place, with its power and gains, gives images at `drift.range_um` above and below. Later the depth with the highest similarity and the shift there (`register.py`) say where the tissue is; the stage follows until less than 0.4 µm in x and y and 0.7 µm in z is left, at most three times. More than `drift.most_um` from round 1 ends the series. `_acq.json`: `location.drift`.
7. A place can have a plan of its own for the opto laser, only with a scan head: `record["opto"]`, the plan and the first and last round. What is left of the drift is added to its targets. *Same for all* and *Take present* leave it alone, since targets belong to one place.

*Keep* in the list of a loaded file copies its places into the saved locations, with what was recorded there if the file says so.
