# Data viewer

Play a recording, draw regions, plot their activity, and see everything else that was recorded at the same time. It opens recordings of pyRIS and [files of other microscopes](#files-that-it-opens).

The viewer only reads. No recording is ever changed by it.

![Data viewer with regions and traces](screenshots/playback.png)

| Section | |
|---|---|
| [Open it](#open-it) | on a setup, or on any computer |
| [Look at a time series](#look-at-a-time-series) | ROIs, traces, ΔF/F, averages, responses, spikes |
| [Look at a z series](#look-at-a-z-series) | where it goes on |
| [Files that it opens](#files-that-it-opens) | Bruker, Zeiss, Nikon, Leica, Olympus, TIFF, NWB and others |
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

For two-photon recordings pyRIS can also [look for the cells by itself](cells.md). For widefield recordings, *Brain regions* makes ROIs of the [regions that were saved with them](brain-areas.md).

### ΔF/F

Under *Images*, choose *ΔF/F*. Every pixel is then divided by its median over the whole recording, so its baseline is 1.

![Data viewer with ΔF/F images](screenshots/playback_dff.png)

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

Beside recordings of pyRIS and the lab's earlier programs:

| Format | Files | Tried with |
|---|---|---|
| Bruker two-photon (Prairie View) | the `.xml` of the recording or any file of a cycle, with the `.ome.tif` images beside it | real files |
| Zeiss | `.czi`, `.lsm` | `.czi`: real files |
| Nikon | `.nd2` | real files |
| Leica | `.lif`, `.lof` | not with a real file |
| Olympus | `.oib`, `.oif` with its folder | `.oif`: real files |
| Femtonics | `.mesc`, and `.mes` up to version 7 | `.mesc`: short real time series; the rest: made-up files |
| Imaris | `.ims` from version 5.5 on | files made by the tests |
| PicoQuant (SymPhoTime, Leica and others) | `.ptu` with images, with [lifetimes](flim.md#lifetimes-in-the-data-viewer) | time series and single images: real files; z series: made by the tests |
| Becker & Hickl (SPCM) | `.sdt` with images, with lifetimes | one and two boards: real files; several images of a board: made by the tests |
| FLIMage | `.flim`, with lifetimes. At least 10 numbered files with one image each are one time series | two channels, `Linear`: real files; the rest: made by the tests |
| TIFF | `.tif`, `.tiff`, `.btf`, `.stk`: OME, ImageJ, ScanImage, MetaMorph, plain ones, numbered files | ImageJ: a real file; the rest: files made by the tests |
| Trodes (SpikeGadgets) | `.rec` | files made by the tests |
| NWB | `.nwb`: image series, signals with a time, trials | real files with signals; images: files made by the tests |
| fMRI, EEG and videos of people | see [Recordings of people](human-recordings.md) | |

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
<summary>NWB</summary>

Signals and images have the times of the file, counted from the first image. Trials can be chosen as events, for the mean response around them. Images are taken as [time, x, y], as the standard says; a file that has them the other way round is seen mirrored at its diagonal. Not shown: ROI masks, spike times, and images in a file beside it.

</details>

<details>
<summary>Trodes</summary>

- Also recordings of loggers without a cable, once Trodes or its DataLoggerGUI has made a `.rec` file of them.
- Electrodes are named by their nTrode: `3-1` is the first one of nTrode 3. Of the other inputs, those that were displayed in Trodes are there.
- Missing samples, as of a radio link, leave a gap at the right time, and a message says how many.
- A recording in several parts is opened part by part. Position tracking and spikes that Trodes keeps in files beside it are not shown.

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
