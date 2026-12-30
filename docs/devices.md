# Devices

What pyRIS can use, what to look at the first time, and how to exchange one device for another.

> **pyRIS supports many devices that it has never met.** Their drivers were written from the makers' documents, compared with other programs that run the same device, and tried with imitations. In all lists they are marked *untested*, and [limits protect them](#untested-devices) until you have checked them.

| Section | |
|---|---|
| [What is supported](#what-is-supported) | by kind |
| [Untested devices](#untested-devices) | the checklists and the limits |
| [Swapping a device](#swapping-a-device) | without changing the setup |
| [Notes for certain devices](#notes-for-certain-devices) | cameras, lasers, stages: read yours |
| [Cooling of the cameras](#cooling-of-the-cameras) | fan and temperature |
| [Not supported](#not-supported) | and why |

The complete list, with the details and limits of each device, is in the window for a [new setup](new-setup.md). *Details* shows all that pyRIS knows about a device. What to install for it is under [Installing](installing.md#what-each-device-needs).

**Yours is missing?** Press *Not listed? Request it* there, or [write the driver](developing.md#a-new-device).

## What is supported

| Kind | Devices |
|---|---|
| **Widefield cameras** | pco.edge, pco.panda; Photometrics Prime 95B, Prime BSI, Kinetix; Hamamatsu ORCA-Flash4.0, Fusion, Quest; Andor Zyla, Neo, Sona, Marana; Thorlabs Kiralux, Quantalux; Basler ace, FLIR Blackfly S; miniscopes |
| **Boards for lines and signals** | NI DAQ boards; for some tasks [LabJack, Measurement Computing, Bpod, CED 1401](other-boards.md), [Harp](harp.md), [Arduino, Teensy, Pico, ESP32](microcontrollers.md) |
| **Two-photon digitizers** | NI 5772 on a FlexRIO card, NI boards, [AlazarTech](other-boards.md#alazartech) |
| **Two-photon lasers** | Spectra-Physics InSight and Mai Tai, Coherent Chameleon Vision and Discovery, Light Conversion CRONUS-3P ([three-photon](three-photon.md)), [others by hand](#two-photon-lasers) |
| **Scan mirrors** | resonant and galvo, two galvos, MEMS: see [Scan mirrors](scanning.md) |
| **Power of the imaging laser** | half-wave plate in a motor, Pockels cell, acousto-optic modulator |
| **Stages** | Thorlabs MCM5000, MCM3000 and KDC101, Sutter MPC-200, Scientifica, ASI, Zaber, PI |
| **Stimulation lasers** | Coherent OBIS, Cobolt 06, Omicron LuxX and PhoxX, Vortran Stradus, any laser with a TTL input |
| **Light modulators (SLM)** | Meadowlark, Hamamatsu, HOLOEYE, any that is a screen of the computer |
| **Ephys** | Open Ephys, XDAQ, Neuropixels, Intan, Blackrock, ONIX, SpikeGadgets, patch clamp amplifiers at an NI board: see [Ephys](ephys.md) |
| **Micromanipulators** | Luigs & Neumann, Sensapex, Scientifica |
| **Running** (ball or wheel) | rotary encoders, optical USB mouse |
| **Behaviour cameras** | USB, GigE and USB3 cameras: see [Behaviour camera](behaviour-camera.md) |

Lights with a TTL input (CoolLED, Lumencor, Thorlabs DC2200, Prizmatix) need no driver. Take *LED of another wavelength* and enter its line.

## Untested devices

*Untested* does not mean that something is wrong. It means that nobody has yet seen it do the right thing, so look at it the first time, with nothing in reach that could be damaged.

### Trying one

On the page **Devices**, press *Try untested devices…* It opens a checklist for each untested device and its driver. The button is there only with real devices, and only if the setup has an untested one.

1. **Driver.** Which packages and which program of the maker it needs, which version is installed, and whether the device answers.
2. **Before you go on.** What must be true before anything moves, lights up or gets a voltage, with your limits from *Settings*. These ticks go away after 15 minutes.
3. **Checks.** What to do on the ordinary pages, and what should happen. Say for each whether it worked, and write down what you saw.

The checklist itself moves, lights and switches nothing. It only has a Stop button.

**Please tell us the result,** also when everything works: *Report…* makes a GitHub issue from the checklist. You see and change the text first, and nothing is sent before you press *Create* on GitHub.

### Limits that protect your equipment

They hold on every page, also if you never open the checklist:

| Device | At first | After its first checks have worked |
|---|---|---|
| Stage | moves of at most 10 µm or 1° | 100 µm or 5°, then 1,000 µm or 10°, until Stop, the limits and the hand control are checked |
| Micromanipulator | at most 10 µm inwards; the way out is always free | 100 µm, then 1,000 µm |
| Stimulation and photometry lasers | 10 % of the highest power | the highest power in *Settings* |
| Two-photon laser power | 5 %, and no z series that raises the power above it | the highest power in *Settings* |
| Light modulator for holograms | 10 % of the highest power of the stimulation laser | the highest power in *Settings* |

<details>
<summary>How the checks open and close</summary>

- A check with a risk opens only when all checks above it are done and none has failed, everything is ticked, the device answers, and nothing is recorded.
- If a check fails, the lowest limits hold again. A failed check with a risk also stops the device.
- After a change of the driver, or of its lines and scales, all its checks are open again.
- A tour through several places needs a stage without these limits.
- The answers are kept on this computer, in `data/first_use/`.

</details>

**When everything works,** write `tried: true` into its file in `devices/` and open a pull request that says what was checked, with the number of your report. The device is then no longer called untested on any setup, and the limits of the table are gone.

## Swapping a device

**A camera, board or laser that can say who it is** can be swapped without any change. With `hardware: {camera: auto}` in the setup, pyRIS tries the devices that it knows at the start, takes the first that answers with the right name, and uses its settings.

- The camera that the setup normally has (`usual_camera`) is tried first.
- If none answers, pyRIS says so. It never uses a simulated device instead.
- The highest laser power is always the lower one of device and setup.
- Devices that are marked as not in use at the lab of pyRIS are never found by themselves. Choose them in *Settings* or when you make the setup.

**What cannot say who it is** has to be entered: LEDs, galvos, shutters, filters, and the serial numbers of two equal cameras.

## Notes for certain devices

### Cameras

- **First check, for every camera:** the first trigger gives the first frame, and the delay from trigger to exposure is what pyRIS assumes. For pco, Thorlabs, Basler and FLIR also look at the level of the exposure output.
- **Bits per pixel.** Hamamatsu, Andor, pco and Photometrics cameras are read with 16 bit; Kiralux, Basler and FLIR with 12 (CS135MU: 10), unless you choose [another mode](widefield.md#modes-of-the-camera). A 12 bit pixel is full at 4,095 counts, a 10 bit pixel at 1,023. The live view and its warning go by that.
- **Thorlabs** cameras need a longer trigger pulse than usual: *Settings*, *Board*, *Camera trigger pulse*, 200 µs. pyRIS tells you if it is too short.
- **Basler and FLIR:** connect the trigger to the opto-isolated input (Basler *Line 1*, FLIR *Line 0*), and take the exposure from the opto-isolated output (*Line 2*, *Line 1*). With 12 bit, fewer images per second fit through the USB cable than with 8. pyRIS refuses more than the camera says it can do.
- **Kinetix with USB** transfers only 39 images per second at full frame (Kinetix22: 70). pyRIS does not know this, so plan no more, or use a smaller region.

### Two-photon lasers

- **No driver for yours,** or a laser of one wavelength (Coherent Axon, Spark ALCOR, Toptica FemtoFiber ultra, Fidelity, Monaco)? Choose *Laser of one wavelength, or run by hand*. You switch it on at the laser, and tell pyRIS the wavelength.
  - With a shutter in its beam on a digital output (`imaging_laser.shutter_line`), pyRIS opens and closes that one.
  - Without it you move the shutter by hand. pyRIS then says everywhere that it cannot see it, and the microscope should have a shutter of its own (`scanner.shutter_line`).
  - A modulator inside the laser is the device *Acousto-optic modulator*. Enter its voltage with the least and the most light. For Axon TPC and ALCOR XSight they lie between 0 and 5 V.
- **A second beam** (Discovery, InSight): pyRIS does not open it. The page *Devices* says when it is open, and it is closed with the program.
- **Three photons:** pyRIS tunes the CRONUS-3P. Opera-F, ORPHEUS-F, Spirit-NOPA and White Dwarf are run by hand. See [Three-photon imaging](three-photon.md).
- **Dispersion compensation** stays as you set it in the maker's program. To set it in pyRIS, tick *Set its dispersion compensation in pyRIS* in *Settings, Imaging laser*. The Laser panel then shows it, within the limits that the laser gives for its wavelength. A Chameleon can follow its own curve again; a DeepSee goes to the value of its own table whenever the wavelength changes.

### Power of the two-photon laser

- **Half-wave plate in a motor:** find the angle with the least light. A Thorlabs ELL14 turns once when pyRIS connects, so pyRIS closes a shutter first, and does not connect it without one. A K10CR1 or PRM1-Z8 turns to its zero after its power was off, for up to a minute.
- Thorlabs rotation mounts have to appear as a COM port: Windows' Device Manager, the USB device, *Advanced*, *Load VCP*. Close Kinesis first.
- **Conoptics 302RM:** set the switch at its back to BIPOLAR. At 0 V it gives half of its range, not the least light, so keep a shutter closed until pyRIS is connected.
- **Pockels cells and modulators:** find the voltages with the least and the most light. An input with 50 Ω needs an amplifier. Look at [mirrors and modulator together on an oscilloscope](scanning.md#imaging-laser-switched-together-with-the-mirrors).

### Stimulation lasers

*Settings, Laser* has two choices that must match your cables. *Light follows* says at which input of the laser the TTL line is plugged in. *Power is set by* says whether the laser itself or an analog voltage makes the power.

Before each use pyRIS sets the laser to that input, reads it back, and switches the emission on while its line is low. If the laser's own reading then shows light, the cable is at another input or at none, and the laser goes off again.

| Laser | What to know |
|---|---|
| Cobolt 06 | **Block the beam before you turn the key:** an older laser (5 V) shines at once, with up to its full power. Its input has 1 kΩ and needs more than 3.5 V, so a board with 3.3 V does not switch it. The input of the 12 V series has 2 kΩ and is on above 2 V. The older 06-DPL (5 V) is refused, because its modulated light can only be set as a current: set it in Cobolt's program and choose *Laser with TTL only*. Check that it stays dark while it starts |
| Coherent OBIS | Its light comes about 5 s after the emission is switched on |
| Omicron | The *digital* input takes 25 mA (200 Ω), more than many boards give. The *enable* input takes 2.5 mA and lets the laser hold its power. A LuxX without a plus may have no digital input |
| Vortran Stradus | The digital input has 50 Ω, so put a line driver between board and laser. Whole mW only. Its light can come 5 s after the command, and pyRIS waits for it |

### Stages

- **First check, for every stage:** small moves, the direction of z, and *Stop*.
- **Before pyRIS can use it:** home a Zaber in Zaber's program, and set the `maxspeed` of each axis to 5 mm/s there. pyRIS does not move an axis that can go faster than 8 mm/s, because it could not stop it in time. For PI, find the reference position and switch the motors on in PIMikroMove.
- **Zero of the stage.** ASI controllers have a button for a new zero, and Scientifica's may have one. A new zero would make all saved places wrong. pyRIS therefore takes control of these, as of the MCM5000, only if the zero lies outside the allowed travel: see [Stage](stage.md).

### Micromanipulators

Try them first **without a pipette**: direction of each axis, *Stop*, and that the way along the pipette really follows it over some millimetres. More under [Micromanipulators](micromanipulator.md).

### Rotary encoders

Power them with 5 V only, so that their signals fit the board. Check that running forward counts forward, and the counts of one turn.

### Where the drivers come from

<details>
<summary>The documents and programs that each driver was written from or compared with</summary>

| Device | Sources |
|---|---|
| Hamamatsu ORCA-Flash4.0 V2, V3, LT, ORCA-Fusion, Fusion BT, Quest, Quest 2 | Hamamatsu's manuals and its list of the properties of each camera, navigate, pylablib |
| Andor Zyla 4.2 and 5.5, Neo 5.5, Sona and Marana 4.2B-11 and 4.2B-6 | Andor's hardware guides, Micro-Manager, pylablib, Odemis |
| pco.edge 5.5 (Camera Link, Camera Link HS, USB), pco.edge 4.2 bi | pco's user and interface manuals, its Python package, the driver of the ESRF (Lima), pylablib |
| Photometrics Kinetix, Kinetix22, Prime BSI, Prime BSI Express | data sheets, PVCAM's manual, PyVCAM, navigate |
| Thorlabs Kiralux CS505MU, CS235MU, CS135MU, Quantalux CS2100M | Thorlabs' manual, Micro-Manager, pylablib |
| Basler ace acA1920-155um, FLIR Blackfly S BFS-U3-51S5M | Basler's documentation, FLIR's data sheet, Micro-Manager |
| Rotary encoders with signals A and B (Kübler 05.2400, Omron or Yumo E6B2-CWZ3E and others) | NI's manual, Rigbox, the makers' data sheets |
| Luigs & Neumann with the SM-10 | holypipette, LN-Remote, Lnscope-GUI, which gives the contents of the maker's description |
| Scientifica PatchStar, MicroStar, IVM | ACQ4; Scientifica's own list was not available |
| Sensapex uMp-3, uMp-4 | the maker's library and manual, sensapex-py, ACQ4, Ephys Link |
| Sutter MPC-200 (MOM microscope, MP-285, MP-225, MP-845) | Sutter's manual, ACQ4 |
| Scientifica SliceScope and HyperScope (Motion Card 2 and 3) | ACQ4, Micro-Manager; Scientifica's own list was not available |
| ASI MS-2000 and Tiger | ASI's manual, Micro-Manager, navigate |
| Thorlabs MCM3000 (Cerna microscopes) | Thorlabs' description of the commands, two Python programs |
| Zaber stages | Zaber's manual, Micro-Manager, zaber-motion |
| PI C-884 and C-863 with motor stages | PI's drivers for EPICS and Micro-Manager, Odemis, the manual of the C-863.12 |
| Thorlabs KDC101, TDC001 with a servo motor (Z8 and Z9 stages) | Thorlabs' protocol as pylablib sends it, Thorlabs' manual of the KDC101 |
| Thorlabs Elliptec ELL14 | pylablib, Micro-Manager |
| Thorlabs K10CR1, PRM1-Z8 at a KDC101 or TDC001 | Thorlabs' protocol as pylablib sends it |
| Pockels cells with a Conoptics amplifier (302RM, 302A, 275, 25A); AOMs with a driver of AA Opto-Electronic, Gooch & Housego, IntraAction, Isomet | the makers' data sheets |
| Light modulators: Meadowlark on PCIe, Hamamatsu X15213, HOLOEYE PLUTO-2.1 | the makers' data sheets; the meaning of the library calls from slmsuite (MIT) |
| Light Conversion CRONUS-3P, and the attenuator in it | the maker's Python package lightcon, the manual of Light Composer |
| Coherent Chameleon Discovery | Coherent's manual, ACQ4 |
| Cobolt 06-MLD and 06-DPL | Cobolt's manual of the 12 V series, pycobolt, Cobolt's adapter for Micro-Manager |
| Omicron LuxX, LuxX+, PhoxX | data sheet of the LuxX+, Omicron's adapter for Micro-Manager, navigate; Omicron's list of commands is not public |
| Vortran Stradus | Vortran's manual and its note on modulation, vortran_laser, navigate |

</details>

## Cooling of the cameras

**Devices, *Camera cooling*** sets the fan and the temperature of the sensor, for every camera that allows it. It offers what the camera itself says it can do.

- *As the camera has it* leaves it alone. Every setup starts like this.
- *Set* sends it to the camera and keeps it for the next start.
- It can be changed only while neither Live nor a recording runs.
- If a camera refuses, the page says why. It records all the same.

Not tried on a real camera yet.

## Not supported

| Device | Why |
|---|---|
| Sutter MP-285 controller (the old one) | It can crash when its knob box is used while a computer talks to it (documentation of ACQ4) |
| New Scale manipulators (MPM) | A program can move them only through the maker's Pathfinder, where a place counts as reached within 10 µm. That is too coarse to keep a tip safe. Move them in Pathfinder |
| Thorlabs MCM301 | Its published protocol gives two different lengths for the message with the position |
