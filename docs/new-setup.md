# Your own setup

Put a setup together from the hardware that you have. You do it in the start window, by choosing from lists. No file has to be written.

```mermaid
flowchart LR
    A[New setup] --> B[What it records] --> C[Devices] --> D[Lines and ports] --> E[Save<br/><i>simulated</i>] --> F[Check at<br/>the setup] --> G[Real devices]
```

| Section | |
|---|---|
| [Make it](#make-it) | the window, step by step |
| [Use the real devices](#use-the-real-devices) | when pyRIS may touch your hardware |
| [The first time with each device](#the-first-time-with-each-device) | low power, small steps |
| [Several kinds of recording](#several-kinds-of-recording-in-one-setup) | for example two-photon and widefield, or ephys beside imaging |
| [Which computer](#which-computer) | processor, memory, disk |

## Make it

Start pyRIS, choose your user, press *Next*, then **New setup** beside the list of setups.

1. **What it does.** Choose what it records, for example widefield or two-photon, and give it a short name and a title. *Also on this computer* adds [more kinds](#several-kinds-of-recording-in-one-setup).
2. **Its devices.**
   - Rest the mouse on a device to read its details and limits. *Details* shows all of them.
   - If a device needs another one that you have not chosen, such as a scanner that fits the digitizer, a window says so. The hint stays below the device until it is solved.
   - Something is missing? Leave the choice open, take a general device such as *LED of another wavelength*, or press *Not listed? Request it*.
   - *Recommended computer* shows whether this computer is strong enough.
3. **Lines and ports.** Enter what you know. *Look on this computer* lists its NI boards and COM ports, and says whether each board can do what you ask of it. It opens and switches nothing.
4. **Save.** The setup is in the list at once, with simulated devices. Try everything there first.

Nothing is guessed: a line that nobody has entered stays empty, and pyRIS does not use it.

<details>
<summary>What a new setup does differently from those that come with pyRIS</summary>

- Images are recorded [straight into NWB](nwb.md#images-straight-into-nwb), one file per channel with its settings inside. *Settings, Storage* switches it off.
- Each recording also becomes one [NWB file](nwb.md#one-file-of-the-whole-recording) with everything in it. *Settings, General* switches it off.
- A [table with the details of each frame](files.md#details-of-each-frame) is saved.

</details>

<details>
<summary>Where it is saved, and how to share it</summary>

- As `rigs/<short name>/rig.yaml`, with a to-do list in `TODO.md`, on this computer only.
- To give it to another lab, [share it as a zip file](sharing-setups.md): private details stay with you.
- The name of the computer goes into your [private settings](lab-config.md), never into the setup.
- User profiles that were made before a line was entered take it over, unless the user has set something else.

</details>

**To change it later:** *Change setup* in the same place. After a change of a device or line, it has to be checked again.

Setups that somebody wrote by hand have *Add equipment* there instead. It adds devices and leaves their `rig.yaml` as it is. How to write one by hand: [For developers](developing.md#a-setup-written-by-hand).

## Use the real devices

pyRIS uses the hardware of a setup only when

- everything that is needed was entered, and
- somebody has ticked in *Change setup*: **I have checked these lines and ports at the setup: pyRIS may use its hardware.**

Before you tick it, go to the setup with the list of lines and follow each cable. A wrong line can open a shutter or drive a mirror where you do not expect it.

pyRIS never falls back to a simulated device when a real one is missing. It says so instead, so a recording is never made of invented data.

## The first time with each device

Most devices are [untested](devices.md#untested-devices): the driver was written from the maker's documents, and nobody has reported yet that it works. *Try untested devices…* on the page *Devices* leads you through the first use. Until its checks have worked, pyRIS keeps power low and moves short.

A good order:

1. Laser blocked, objective raised, no animal.
2. *Channels*, [*Test outputs*](channels.md#test-outputs): switch each light, shutter and trigger line by itself, and look whether the right thing happens.
3. The checklists for untested devices.
4. Live, on a fluorescent slide.
5. A short recording. Look at it in the [Data viewer](data-viewer.md), and check that no frame was lost.

## Several kinds of recording in one setup

Any kinds can be combined, when you make the setup or later. Each has its own devices, lines and settings. pyRIS chooses how it goes with the setup:

| Further kind | Where you find it | Its recordings |
|---|---|---|
| Patch clamp, EEG and other electrodes, behaviour cameras, VR, VR controller, auxiliary recorder, **beside imaging** | a page in the window of the imaging | with those of the imaging, same stack ID |
| Patch clamp, EEG and other electrodes, several of them **without imaging** | windows beside each other, in one window | with those of the first one, same stack ID |
| A **second kind of imaging** | beside the first, with a page of its own | its own, with its own stack IDs |

### Two kinds of imaging

You say whether they share the optical path:

- **Shared**, such as widefield and two-photon through one objective: only one can be active. While one is in live view or recording, or has a light or a PMT on, pyRIS refuses to start the other and says why. This protects the PMTs, which the light of the widefield can destroy. Switching off is always possible.
- **Separate:** both can record at the same time. *Record* on the page *Overview* starts everything that is ticked, one after the other. There is no common clock.

### Good to know

- **No line, port or camera twice.** One NI board for two kinds is possible only if they use different parts of it (analog inputs, analog outputs, digital lines). pyRIS warns; it has not been tried.
- **The same kind twice**, such as two widefield microscopes: *Add a second one* below the list, up to nine. Two cameras of the same model need their serial numbers, because nothing else tells them apart.
- A kind whose lines are not checked stays closed, while the others use their hardware.

<details>
<summary>Which imaging does the ephys or the auxiliary recorder follow?</summary>

With several kinds of imaging, these pages have a choice beside their buttons: *Follows either imaging* (usual), or one of them only. They start with it, stop with it and take its stack ID. If both imagings record at the same time, a page stays with the one that began first until that ends.

The start trigger of each imaging that a page follows has to reach *pyRIS start trigger in* of its board. **Do not simply join two outputs at one input:** use an OR gate, or follow the one whose cable is there. If the signal is missing, the page of the ephys says that it is not recorded.

A program that listens on another computer follows both kinds of imaging on a shared path, and only the first one on separate paths.

</details>

<details>
<summary>Several boards without imaging</summary>

For example EEG with deep electrodes and a patch clamp. The kind that the setup was made as is the Main, the others are Listeners. Its *Record* starts all, and all files have the same stack ID. Each board has its own ending for its files (`_EEG`, `_LFP`, `_patch`; `_LFP2` for a second one of a kind).

Real boards need the cable from *pyRIS start trigger out* of the Main to *pyRIS start trigger in* of each Listener. In the window of a board you can also let it record by itself.

</details>

<details>
<summary>What a second one of the same kind becomes</summary>

A second patch clamp is one more board on the page *Electrophysiology*. A second behaviour camera is one more tab on the page [Behaviour camera](behaviour-camera.md#several-cameras). A second auxiliary recorder has a window beside the others and waits for its start trigger by itself. The VR has no second one, because its page has all screens.

</details>

## Which computer

*Recommended computer* in the window for a new setup shows processor, memory and disk for your devices, and beside it what this computer has. Nothing is refused because of it. These are its values for some setups:

| Setup | Processor | Memory | Disk for recordings | One hour at full speed |
|---|---|---|---|---|
| one pco.edge 4.2 | 8 cores | 64 GB | NVMe SSD, 4 TB, 1.0 GB/s | 3.0 TB |
| two pco.edge 4.2 | 8 cores | 128 GB | NVMe SSD, 8 TB, 2.0 GB/s | 6.0 TB |
| one pco.panda 4.2 | 8 cores | 64 GB | NVMe SSD, 2 TB, 0.4 GB/s | 1.2 TB |
| one Prime 95B | 8 cores | 32 GB | SSD, 1 TB | 0.4 TB |
| two-photon | 8 cores | 32 GB | SSD, 1 TB | 0.3 TB |
| fibre photometry with a camera, ephys, behaviour camera, virtual reality | 8 cores | 32 GB | SSD, 1 TB | up to 0.14 TB |
| auxiliary recorder, VR controller, photometry with a detector | 4 cores | 32 GB | SSD, 1 TB | below 1 GB |

- **Several on one computer?** Add up the disk speeds, and the memory beyond 16 GB.
- **Smaller regions and lower rates** need less. The table is for full size and full speed.
- **Look at the *sustained* write speed** of an SSD. Many slow down after a minute of writing.
- A graphics card is not included, nor are free slots for frame grabber and NI boards.

<details>
<summary>How the values are calculated</summary>

- **Disk:** from the size and the shortest frame time of the devices, 20 % faster than the data, with room for an hour.
- **Memory:** 16 GB for Windows and pyRIS, and twice what can wait in memory for each camera: up to 2000 images in the driver of a pco camera (1 GB for a Photometrics camera), and 4 GB for the disk. At least 32 GB. The 16 GB, the factor of two and the 32 GB are estimates.
- **Processor:** an estimate. Measured with simulated devices: 4 processors were enough for two cameras (170 MB/s) and 40 channels of EEG with a closed loop.
- **What the makers ask for:** pco an Intel Core i7 and more than 8 GB ([pco.edge](https://www.excelitas.com/file-download/download/public/102439?filename=pco_edge_3_1__4_2__4_2_LT_and_5_5_User_Manual.pdf), [pco.panda](https://www.excelitas.com/sites/default/files/assets/product/document/26662.pdf)); Photometrics 4 to 6 cores or more at 3 GHz, 64 GB in its two examples and an NVMe SSD of its own for the images ([list](https://www.teledynevisionsolutions.com/support/support-center/technical-guidance/photometrics/recommended-pc-specifications/)); Open Ephys 4 cores at 3 GHz for 32 channels, 1 GB per 32 channels and an SSD ([list](https://open-ephys.github.io/acq-board-docs/User-Manual/Hardware-requirements.html)).

The rules are in `src/pyris/engine/computer.py`.

</details>
