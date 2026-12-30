# Data viewer

Play a recording, draw regions, plot their activity, and see everything else that was recorded at the same time. It opens recordings of pyRIS and [files of other programs](#files-that-it-opens).

The viewer only reads. No recording is ever changed by it.

![Data viewer with regions and traces](screenshots/playback.png)

| Section | |
|---|---|
| [Open it](#open-it) | on a setup, or on any computer |
| [Look at a time series](#look-at-a-time-series) | ROIs, traces, ΔF/F, averages, responses, spikes |
| [Look at a z series](#look-at-a-z-series) | where it goes on |
| [Files that it opens](#files-that-it-opens) | of microscopes, ephys, photometry and scanners: Bruker, Zeiss, Nikon, SpikeGLX, Open Ephys, Intan, Axon, NWB and others |
| [Results of other programs](#results-of-other-programs) | cells of Suite2p, CaImAn and Inscopix, units of Kilosort and Phy |
| [Recordings on other computers](#recordings-on-other-computers) | of the same setup |

## Open it

| Where | How | What you see |
|---|---|---|
| On any computer | start pyRIS, choose who you are, press **Data viewer** instead of *Next* | the folder that you choose. No setup and no device is needed |
| On a setup | the page *Data viewer* | the recordings of this setup; the newest one opens by itself |

Both are the same viewer. Your choices in it follow you to every setup.

**Choose a folder** above the list, or paste its path. The list shows its recordings, newest first, and those in all folders below it. *With subfolders* leaves these out. On a setup the field is empty at the start, which means the folders of the setup.

**What belongs together is put together.** Images, ephys, the auxiliary recorder, the behaviour camera and the details of a recording may be in different folders. Choose a folder above all of them: whatever has the same stack ID is shown as one recording. *Files of this recording* lists each file, and says what it is.

**Open file** opens a single file, wherever it is.

<details>
<summary>What the list leaves out, and other details</summary>

- Files that only end like a recording are left out: masks of cells, results of DeepLabCut, videos without the files of the behaviour camera. *Open file* tries to open any of them. A TIFF counts as a recording if it has more than one image.
- The newest 1,000 recordings are shown. A large folder fills the list while it is looked through.
- A copy of a recording is listed as a recording of its own.
- Without a setup, images are shown as they are in the files. On a two-photon setup the [flips of the view](two-photon.md#images) are used too.
- While a program on this computer records, the viewer waits. On a setup, finished files of the running recording can be seen meanwhile.
- A recording that has only stimulation is in the list until pyRIS is closed. Afterwards use *Open file* with any of its files.

</details>

## Look at a time series

### ROIs and traces

Draw a rectangle, circle or polygon on the image. Its mean brightness over time appears in the panel below.

- Drag an ROI to move it, or its handles to change its size. The arrow keys move the selected one, Delete removes it.
- Double click one to plot its trace alone.
- *Hide traces* gives the images more room.
- ROIs are for the moment. They are not saved.

For two-photon recordings pyRIS can also [look for the cells by itself](cells.md). For widefield recordings, *Brain regions* makes ROIs of the [regions that were saved with them](brain-areas.md), and *Auto ROIs* lays a [grid or another template](widefield-rois.md#auto-rois) over the brain.

**Several cameras?** *Align channels* puts their images [over each other](widefield-rois.md#align-the-channels), so that an ROI lies at the same place of the brain in each. The two buttons at the right above an image flip it.

### ΔF/F

Under *Images*, choose *ΔF/F*. Every pixel is then divided by its median over the whole recording, so its baseline is 1.

![Data viewer with ΔF/F images](screenshots/playback_dff.png)

### Straight lines

For two-photon recordings, also those of Iris. If the two scan directions did not fit, the edges of cells look like a comb. The viewer measures one shift for the whole recording, to a part of a pixel, and shows the lines in line. *Straight lines* above the images says by how many pixels they were apart. Without its tick you see the images as recorded.

> **Only on the screen.** The file, the traces, and what is computed from the file (cells, 3D views) stay as recorded.

Nothing is moved if the lines fit, if the images show too little to tell, or if the shift changed during the recording.

### Average

*Average* shows the mean of 1 to 200 frames, up to the chosen one. It makes a dim recording easier to see. The traces keep every frame.

### Everything else that was recorded

Below the images, on the same time axis: EEG, LFP, patch clamp, fibres, photometry, the channels of the auxiliary recorder, pupil and body parts, digital inputs, events, spikes and stimulation. The image of the behaviour camera stands beside those of the microscope. How they are lined up is described in [In line with the images](ephys-signals.md#in-line-with-the-images).

A recording without images is in the list too. Its signals then fill the page.

### Mean response around a stimulus

If a recording has stimulation, digital inputs or events, a button beside the traces shows the mean response: one plot for the ROIs of each channel, and one for the other signals.

| Field | What it sets |
|---|---|
| *Around* | which stimulation, digital input or event is the trigger |
| *Baseline* | from when to when before each trigger. It is shaded in the plots |
| *Shown* | how much before and after the trigger is drawn |
| *Min. interval* | how long it must have been quiet for a pulse to count as a new trigger, 2 s at first. A train of pulses then counts once, from its first pulse |

The line is the mean over all triggers, the band its standard error. The text above says how many triggers are in it, and how many were left out because the recording does not have all of the time around them.

<details>
<summary>How it is calculated</summary>

- Each trigger is compared with its own baseline. ROIs, fibres and the lights of the photometry become ΔF/F = (F − F0) / F0, where F0 is the mean in the baseline. So here the baseline is 0, while it is 1 in the traces.
- For potentials, currents and all other signals, the mean in the baseline is subtracted.
- Every frame and every sample around the triggers is used, whatever *Downsample to* says. A signal that is drawn filtered has a filtered response.
- The frame in which the trigger comes is at 0 s. The frames of the baseline were taken before it.
- If pulses of the train before are still in the baseline, the text above the plots says so.

</details>

### Estimated spikes

*Estimate spikes*, beside the traces, shows when each ROI was probably active. Draw an ROI on a cell first, and choose the *Indicator* of each channel, because each has its own decay time.

> **It is not a count of spikes.** How much light one spike gives is not known. Do not compare the height between cells. Noise gives small jumps too.

<details>
<summary>How it works, and what limits it</summary>

A spike makes the light jump up, and the light then decays with a known time. The plot shows the jumps that explain the trace best (OASIS, without a penalty).

- Every frame counts, so *Downsample to* goes to 100 % while the button is on, and back afterwards. Long recordings then take a while to read.
- The decay need not be exact: a factor of two hardly changes the result. Two frames for each decay time are the least that it needs.
- *None* is for a channel without calcium, *Other* for a decay time of your own.
- Light from around the cell (neuropil) is not taken off. In widefield an ROI holds many cells, and the plot shows their activity together.
- It is only for time series, only on the screen, and only when you press it.

</details>

## Look at a z series

The slider goes from depth to depth. Each z series is checked as soon as it is opened, and can be averaged, sharpened, shown in 3D and searched for spines. All of this has a page of its own: [Z series in 3D](z-series.md).

If a file does not say whether it holds times or depths, *Show as z series* below the images lets you decide.

## Files that it opens

Beside recordings of pyRIS and the lab's earlier programs, it opens the files below. They are only read.

**\*** These need one more package: `uv sync --extra other-file-formats`, together with the [other extras of your setup](installing.md).

### Images

| Format | Files | Tried with |
|---|---|---|
| Bruker two-photon (Prairie View) | the `.xml` of the recording or any file of a cycle, with the `.ome.tif` images beside it | real files |
| Zeiss | `.czi`, `.lsm` | `.czi`: real files |
| Nikon | `.nd2` | real files |
| Leica | `.lif`, `.lof` | not with a real file |
| Olympus, Evident | `.oib`, `.oif` with its folder; `.oir` * with its other files in the same folder | `.oif`; `.oir`: five real files with time, depth, wavelengths or one large image |
| Femtonics | `.mesc`, and `.mes` up to version 7 | `.mesc`: short real time series; the rest: made-up files |
| Imaris | `.ims` from version 5.5 on | files made by the tests |
| PicoQuant (SymPhoTime, Leica and others) | `.ptu` with images, with [lifetimes](flim.md#lifetimes-in-the-data-viewer) | time series and single images: real files; z series: made by the tests |
| Becker & Hickl (SPCM) | `.sdt` with images, with lifetimes | one and two boards: real files; several images of a board: made by the tests |
| FLIMage | `.flim`, with lifetimes. At least 10 numbered files with one image each are one time series | two channels, `Linear`: real files; the rest: made by the tests |
| TIFF | `.tif`, `.tiff`, `.btf`, `.stk`: OME, ImageJ, ScanImage, MetaMorph, plain ones, numbered files | ImageJ: a real file; the rest: files made by the tests |
| OME-Zarr * | a folder `.zarr`, versions 0.1 to 0.5: open a file at its top (`.zattrs`, `.zgroup` or `zarr.json`), or choose the folder around it. Series and plates | version 0.5: four real recordings; older versions, series and plates: made-up files |
| Inscopix | `.isxd`: images, also of several planes or two colors in turn, and exported GPIO. Inputs of the same time in the same folder are shown with the images | short real files; GPIO: files that Inscopix's own program exported |
| Scanbox | `.sbx` with its `.mat`; TTL inputs | one short real file; two channels and planes: made-up files |
| DICOM * | `.dcm`, `.ima`: scanners, ultrasound and others. All files of a series in a folder are one recording: images of the same place are a time series, others a z series | single images and short series that come with pydicom; a scan with depth and time: made-up files |

### Ephys

| Format | Files | Tried with |
|---|---|---|
| SpikeGLX | `.meta` with its `.bin`: Neuropixels probes, NI board, OneBox; all files of a run are one recording | short real files of each |
| Open Ephys | `structure.oebin` with its folders; the older `.continuous` | short real files, versions 0.4 to 0.6 |
| Intan * | `.rhd`, `.rhs`: one file, one for each minute, or `info.rhd` with its `.dat` files | short real files of each kind |
| Axon (pCLAMP) * | `.abf`, versions 1 and 2: every sweep at its own time, tags as events | 60 real files |
| Neuralynx * | `.ncs`; all in the folder are one recording, with events and spikes | short real files, Cheetah 1 to 6 |
| Blackrock * | `.ns1` to `.ns9` and `.nev` with the same name | short real files, versions 2.1 to 3.0 |
| Plexon * | `.plx`. A `.pl2` can only be read with the maker's library: save it as `.plx` in Offline Sorter or PlexUtil | real files |
| Spike2 (CED) * | `.smr`, `.smrx` | `.smr`: real files; `.smrx`: one real file |
| Trodes (SpikeGadgets) | `.rec` | files made by the tests |

### Photometry, human recordings and several kinds in one file

| Format | Files | Tried with |
|---|---|---|
| NWB | `.nwb`: image series, all signals with a time, trials, ROI masks, spike times of units | real files with signals; images, ROIs and units: files made by the tests |
| Doric | `.doric` of Studio 5 and 6: photometry and all other signals, digital inputs as events, images | short real files; images: made-up files |
| TDT * | `.tsq` with `.tev`, `.tbk` and `.sev`, also of fiber photometry. The files do not say the unit of the values | short real files |
| Lab Streaming Layer * | `.xdf` of LabRecorder: every stream of numbers is a signal, every stream of words is events, all at one time | four short real files |
| fNIRS | `.snirf`: light or hemoglobin of each source and detector (`S1-D2 690`: source 1, detector 2, 690 nm), other inputs, stimuli | three real files |
| Human fMRI, EEG and behaviour videos | see [Human recordings](human-recordings.md) | |

### What to know about them

ROIs, traces, ΔF/F, the check of z series and the 3D views work as with recordings of pyRIS.

**Read the line above the images.** It says what the file did not tell, such as the size of a pixel or the frame rate, and whether the values had to be scaled.

**Layer** chooses between depths that were recorded as time series, positions, scenes, and the images of a project.

<details>
<summary>Time series or z series? How pyRIS decides</summary>

If there are more times than depths, each depth is a time series. Otherwise it is a z series, or several one after the other. ImageJ calls all images "slices" if nobody has told it what they are: more than 200 without a step in z are taken for times.

</details>

<details>
<summary>Values, and very large images</summary>

- Values of 8 and 16 bits stay as they are. Others (32 bits, decimals) are shown in 16 bits, multiplied by a power of ten if needed. ΔF/F does not change by it.
- Whole slides and other images above 67 million pixels are shown at a smaller size, if the file has one.

</details>

<details>
<summary>Bruker</summary>

The voltage recording becomes signals. It is lined up with the first image of its cycle if the scan has started it, otherwise only roughly, by the times in the `.xml`; the signals line says which. Raw data that Prairie View has not converted to TIFF cannot be opened. Pulses of Mark Points are not shown.

</details>

<details>
<summary>Femtonics</summary>

- Each measurement (`MUnit`, in `.mes` files `DF`) is a *Layer*. Those that MESc keeps as a reference come last.
- Values and the way up are those of MESc. Some files have the values upside down, others with the dark level of the detector. Where that makes some negative they are halved, so that all fit into 16 bits.
- Line and point scans: the line of each time is shown at least 16 pixels high, so that ROIs can be drawn on it. Chessboards and ribbons: the ROIs lie side by side in one image. Volumes and several layers: each depth is a time series.
- Analog inputs and other curves of a `.mesc` file become signals. Their names begin with the measurement.
- If MESc paused during a recording, the line above the images says when and for how long. ROIs drawn in MESc are not shown.

</details>

<details>
<summary>Olympus, Inscopix and DICOM</summary>

- **Olympus `.oir`:** maps of several places and scans along a line cannot be shown.
- **Inscopix:** `.gpio` and `.imu`, as the box writes them, cannot be read. Export them as `.isxd` in Inscopix Data Processing. Images with two colors in turn have two channels: the file does not say in words which one is green. The size of a pixel is not shown, because the file has that of the sensor, not that in the brain.
- **DICOM:** files without an ending are not found; give them the ending `.dcm`. The name of the participant in the files is not shown.

</details>

<details>
<summary>Electrodes and patch clamp</summary>

- Each recording is listed once, whichever of its files you open.
- Digital inputs, comments and spikes in the file are events, for the mean response around them. Digital lines are not searched for in files above 2 GB; there they are only shown as a signal.
- Where a recording has pauses, sweeps or lost samples, the traces have a gap at the right time. If the file does not say how long a pause was, a message says so.
- SpikeGLX: a compressed `.cbin` has to be unpacked with mtscomp first.

</details>

<details>
<summary>NWB</summary>

Signals and images have the times of the file, counted from the first image. Trials can be chosen as events, for the mean response around them. Images are taken as [time, x, y], as the standard says; a file that has them the other way round is seen mirrored at its diagonal. *ROIs of NWB* shows the ROI masks of these images. Sorted units are events, a row for each. Not shown: images that are in a file beside it.

</details>

<details>
<summary>Trodes</summary>

- Also recordings of loggers without a cable, once Trodes or its DataLoggerGUI has made a `.rec` file of them.
- Electrodes are named by their nTrode: `3-1` is the first one of nTrode 3. Of the other inputs, those that were displayed in Trodes are there.
- Missing samples, as of a radio link, leave a gap at the right time, and a message says how many.
- A recording in several parts is opened part by part. Position tracking and spikes that Trodes keeps in files beside it are not shown.

</details>

## Results of other programs

What Suite2p, CaImAn, Inscopix, Kilosort and Phy have found is shown with the recording that it belongs to. It is not a recording of its own, and nothing in it is changed.

| | Files | What you see | Tried with |
|---|---|---|---|
| Suite2p | the folder `suite2p` with `plane0`, ... | *ROIs of Suite2p*; brightness, brightness without neuropil, and estimated spikes of each cell. Only what counts as a cell (`iscell.npy`) | real files |
| CaImAn | `.hdf5` | *ROIs of CaImAn*; ΔF/F, traces without noise and estimated spikes of each accepted cell | real files |
| Inscopix | `.isxd` with cells or events | *ROIs of Inscopix*; the trace of each cell that was not rejected, and its events | one real pair of images and cells; events: a file that Inscopix's own program wrote |
| Kilosort, Phy | the folder with `params.py` | each unit as a row of events, named by its group and its strongest electrode, and its spikes per second. Units called "noise" are left out | real files of Kilosort 2.5 and 4, without their raw data |

**Found by itself:** if the folder is beside the recording, or below it in a folder with a usual name such as `suite2p`, `kilosort4` or `analysis`.

**Chosen by you:**

1. Under *Files of this recording*, press *Show with it*, then *Add file*.
2. Choose `stat.npy`, the `.hdf5`, the `.isxd` or `params.py`. This is kept for the recording. *Take out* removes it again.

**To see the cells,** press *ROIs of Suite2p* (or of the other program) below the images. They are ROIs like those that you draw: pyRIS reads their traces from the images as well. The program's own traces are under *Signals*.

<details>
<summary>If they are not shown</summary>

- Cells must be of images with the same size and number (Inscopix: of the same time). If Suite2p names another file beside this one, they are not shown.
- Units must name the raw data of this recording in `params.py`.
- Several files sorted together: the files that come before this one in `params.py` have to be beside it, because the times count through all of them.

</details>

## Recordings on other computers

On a setup with several computers, the viewer also shows what the others have saved. Files with the same stack ID are shown together, whichever computer has them.

**To do once on each computer:** share its save folder in Windows (right click on the folder, Properties, Sharing). Permission to read is enough. Share the folder for the [details of the recordings](files.md#where-they-are) too, if you want events, ROIs and frame lists. Folders on a file server need nothing.

*Include linked computers*, below the list, switches it on and off. The line beside it says which computers are read, and what is wrong.

<details>
<summary>How it behaves</summary>

- For the list only the names of the files are read, and with `_acq.json` which files belong together. Only the recording that you click is loaded.
- A channel that both computers have is taken from this one.
- pyRIS must have been started once on the other computer. Later it can be closed there, but the computer has to be on.
- **A recording comes first:** while one of the linked computers records, nothing is read from any of them. The line beside the box says so, and an opened recording waits.

</details>

## Please cite

Estimated spikes use **OASIS**: [Friedrich et al. 2017](https://doi.org/10.1371/journal.pcbi.1005423). Results of **Suite2p**: [Stringer et al. 2026](https://doi.org/10.64898/2026.02.04.703741), of **CaImAn**: [Giovannucci et al. 2019](https://doi.org/10.7554/eLife.38173), of **Kilosort**: [Pachitariu et al. 2024](https://doi.org/10.1038/s41592-024-02232-7). More: [Built on](built-on.md).
