# Human recordings

Look at human fMRI, EEG and behaviour recordings together, on one time axis and on a brain in 3D. pyRIS only reads these files; it does not control a scanner. To *record* an EEG, see [Human EEG](human-eeg.md).

## Start

1. `uv sync --extra human-fmri-eeg`, together with the [other extras](installing.md) of the setup.
2. Open the folder in the [Data viewer](data-viewer.md#open-it).
3. *Show with it*, in the panel *Files of this recording*, lists what belongs together. *Add file* takes any other.

ROIs, traces, ΔF/F and the mean response around events work as with any other recording. Each slice of an fMRI recording is a *Layer*, and its volumes are the frames.

## Files

| | Files | Tried with |
|---|---|---|
| fMRI and anatomical images | NIfTI (`.nii`, `.nii.gz`), Analyze (`.hdr`), FreeSurfer (`.mgz`, `.mgh`), MINC (`.mnc`), AFNI (`.HEAD`), Philips (`.par`) | NIfTI: real files; AFNI, MINC, MGZ, Philips: the small example files of nibabel; Analyze: made-up files |
| EEG | BrainVision (`.vhdr`), EDF, BDF, GDF, EEGLAB (`.set`), Neuroscan (`.cnt`), FIF, eXimia (`.nxe`), Persyst (`.lay`), Nihon Kohden (`.eeg`) | BrainVision, EDF, BDF, EEGLAB: real files; FIF: a made-up file; others: not |
| Body parts | DeepLabCut `.h5` and `.csv`, of one or several humans or animals | real files |
| Videos | `.mp4`, `.mov`, `.mkv`, `.m4v`, `.avi` | real files |

DICOM images have to be converted to NIfTI first, for example with dcm2niix.

## What belongs together

Files with the names of the [BIDS standard](https://bids.neuroimaging.io) are found by themselves: the EEG beside the images or in the folder `eeg`, results of DeepLabCut whose name begins like the recording, and the table `_events.tsv` with the task. Your choices are kept; the files are not changed.

| Lined up by | |
|---|---|
| **Scanner pulses** | the scanner gives a pulse for each volume, which the EEG records as a marker, often `R128`. Offset and speed of its clock are fitted to all of them. If there are more or fewer pulses than volumes, the line below says so |
| **First marker** | the first marker of the name that you choose was at the time that you enter |
| **By hand** | *This moment of the file* is at *this time of the recording*. *Time in view* takes the time that the Data viewer shows |
| **Pulse of each image** | for videos: a pulse of the camera for each image, recorded as a marker of the EEG or at another input |

## EEG

The button *EEG* opens the spectrum, the power over time, and a map of the electrodes seen from above.

> **An EEG from inside the scanner is unreadable at first.** Tick *Take out the scanner artefact* and *Take out the heartbeat artefact* in *Show with it*. Only what is shown changes, never the file.

- **Choose electrodes** in the list. Those marked *looks bad* are flat, much louder than the others, or like none of them. They are left out of the maps.
- **Map:** the power of a band, or the voltage at the time in view. Between electrodes it is an estimate.
- ***Show in the data viewer*** makes the power of the band a signal of its own. It can be averaged around events, and an fMRI map can follow it.

The scanner artefact needs a pulse for each volume and at least 1000 samples per second, best 5000; afterwards there are about 250. The heartbeat needs an ECG channel.

## The brain in 3D

The button *Brain in 3D*. Drag to turn it, use the wheel to zoom.

| To see | Do |
|---|---|
| **the folds of the brain** | *Load the template head* once, about 450 MB. They are those of a standard head (fsaverage). Without it there is only the outline that the scanner has seen, and the EEG cannot be shown |
| **an fMRI map** | choose what each place should follow: events, a signal such as the power of an EEG band, or one of your areas. Colours begin where not even one voxel is expected by chance (5 %, corrected for the number of voxels). *Lasts* is the length of the task, if the file does not say it |
| **if the head held still** | *fMRI signal quality* under *Show*: the mean of each voxel over how much it changes from volume to volume (temporal signal to noise). Below the brain is how the head has moved: shift, turn, and the step to each next volume. The dashed line is at 0.5 mm |
| **the map without head movement** | *Leave out head movement*. If the head moves in time with the task, part of the real response goes too, so compare both maps |
| **the voltage of the EEG** | the mean around an event, spread over the brain below the electrodes. This is not where it comes from |
| **where the EEG comes from** | *EEG sources*, calculated with [MNE-Python](https://mne.tools) (dSPM, sLORETA, eLORETA or minimum norm). The first time takes up to a minute. Move *Moment* to go through time |
| **both together** | *Outline of the fMRI map* draws its border over the EEG |
| **the time course of an area** | click a coloured area, or *Draw around an area* |
| **slices** | click in one of the three images at the side to move the others. *Anatomical image* puts a T1 image of the same session below the map |

## Videos and body parts

A result of DeepLabCut is shown with its video, if that is beside it: the body parts on the image, and their place, speed and likelihood as traces. Points below a likelihood of 0.4 have no place. Add several cameras one after the other to see their videos beside each other.

*Follow body parts*, in *Show with it*, finds 17 body parts of one human in the open video, or in the chosen one of the list, by itself. One body should fill most of the image.

<details>
<summary>The network for it</summary>

pyRIS does not bring DeepLabCut's network for the human body. Make its file once, on a computer with DeepLabCut 3:

```
python tools/deeplabcut/export_human.py --out human.onnx
```

It takes about a sixth of a second for each image on a processor with 4 cores. The result is a `.csv` file as DeepLabCut writes it.

</details>

## What to keep in mind

- **For looking at data, not in place of an analysis.** The images are not moved to correct for head movement (only its share in the signal can be left out of the map), slices are not shifted in time, and the time course of the response is a standard one.
- **Places on the template are right to 1 to 2 cm.** The outline of the brain is fitted, not its folds. In a trial with a public recording of hand movements the strongest place lay 1 to 2 cm in front of the known hand area.
- **Sources of the EEG are rough.** In a trial with 300 simulated sources and 59 electrodes, the template head put half of them within 23 mm, the participant's own MRI within 19 mm.
- **EEG from the scanner** keeps traces of heartbeat and movement. A change of power during a movement can be the movement.
- **Not possible:** an own MRI as the head model, DICOM.
- Nothing is calculated while a program on this computer records.

## Please cite

EEG is read, and its sources are found, with **MNE-Python**: [Gramfort et al. 2013](https://doi.org/10.3389/fnins.2013.00267) and [Gramfort et al. 2014](https://doi.org/10.1016/j.neuroimage.2013.10.027). Body parts from **DeepLabCut**: [Mathis et al. 2018](https://doi.org/10.1038/s41593-018-0209-y). The template head is **fsaverage** of FreeSurfer: [Fischl 2012](https://doi.org/10.1016/j.neuroimage.2012.01.021). More: [Built on](built-on.md).
