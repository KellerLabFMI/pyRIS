# Recordings of people

The Data viewer opens fMRI, EEG and the body parts that DeepLabCut has followed in videos, and lines them up with each other. pyRIS only reads these files; it does not control a scanner.

```
uv sync --extra human-fmri-eeg
```

Name the other extras of the setup in the same command ([why](setups-and-devices.md#installing-and-starting)). Then choose the folder in the [Data viewer](window.md#data-viewer-for-any-folder), or use *Open file*.

- [Files](#files)
- [What belongs together](#what-belongs-together)
- [EEG](#eeg)
- [The brain in 3D](#the-brain-in-3d)
- [Videos and body parts](#videos-and-body-parts)
- [What to keep in mind](#what-to-keep-in-mind)

## Files

| | Files | Tried with |
|---|---|---|
| fMRI and anatomical images | NIfTI (`.nii`, `.nii.gz`), Analyze (`.hdr`), FreeSurfer (`.mgz`, `.mgh`), MINC (`.mnc`), AFNI (`.HEAD`), Philips (`.par`) | NIfTI: real files; AFNI, MINC, MGZ, Philips: the small example files of nibabel; Analyze: made-up files |
| EEG | BrainVision (`.vhdr`), EDF, BDF, GDF, EEGLAB (`.set`), Neuroscan (`.cnt`), FIF, eXimia (`.nxe`), Persyst (`.lay`), Nihon Kohden (`.eeg`) | BrainVision, EDF, BDF, EEGLAB: real files; FIF: a made-up file; others: not |
| Body parts | DeepLabCut `.h5` and `.csv`, of one or several people or animals | real files |
| Videos | `.mp4`, `.mov`, `.mkv`, `.m4v`, `.avi` | real files |

DICOM images have to be converted to NIfTI first, for example with dcm2niix. Each slice of an fMRI recording is a *Layer*, and its volumes are the frames. ROIs, traces, ΔF/F and
the mean response around events work as with any other recording.

## What belongs together

*Show with it*, in the panel *Files of this recording*, lists the files that are shown with a recording, and how each is lined up. Files with the names of the
[BIDS standard](https://bids.neuroimaging.io) are found without it: the EEG beside the images or in the folder `eeg`, results of DeepLabCut whose name begins like the recording, and the table
`_events.tsv` with the task. *Add file* takes any other. The choices are kept for each user; the files are not changed.

| Lined up by | |
|---|---|
| Scanner pulses | The scanner gives a pulse for each volume, which the EEG records as a marker, often `R128`. Offset and speed of its clock are fitted to all of them. If there are more or fewer pulses than volumes, the line below says so |
| First marker | The first marker of the name that you choose was at the time that you enter |
| By hand | *This moment of the file* is at *this time of the recording*. *Time in view* takes the time that the Data viewer shows |
| Pulse of each image | For videos: a pulse of the camera for each image, recorded as a marker of the EEG or at another input |

Add several cameras one after the other. Their videos are beside each other in the Data viewer, with the body parts on them.

## EEG

The button *EEG* opens a window with the spectrum, the power over time and a map of the electrodes seen from above.

- **Choose electrodes** in the list; spectrum and power over time are the mean over them. Electrodes that are flat, much louder than the others, or like none of the others are marked *looks bad*. They
  are left out of the maps.
- **Map:** the power of a band, of the whole recording or of the 2 s in view, or the voltage at the time in view. Between electrodes it is an estimate.
- ***Show in the data viewer*** makes the power of the band a signal of its own. It can then be averaged around events, and an fMRI map can follow it.
- **Artefacts:** an EEG from inside the scanner is unreadable at first. Tick *Take out the scanner artefact* and *Take out the heartbeat artefact* in *Show with it*. The first needs a pulse
  for each volume and at least 1000 samples per second, best 5000; afterwards there are about 250. The second needs an ECG channel. Both take some seconds, and only what is shown changes, never the file.

## The brain in 3D

The button *Brain in 3D* shows a solid brain. Drag to turn it, use the wheel to zoom.

- **Template head.** The folds are those of a standard head (fsaverage). *Load the template head* fetches it once, about 450 MB, into `data/heads`. Without it the brain has the outline that the scanner has
  seen, without folds, and the EEG cannot be shown.
- **fMRI map:** how well each place follows the chosen events, a signal (such as the power of an EEG band), or one of your areas. Colours begin where not even one voxel of the brain is expected
  by chance (5 %, corrected for the number of voxels). *Lasts* is the length of the task, if the file does not say it.
- **Signal quality:** *fMRI signal quality* under *Show* gives the mean of each voxel over how much it changes from volume to volume (temporal signal to noise), after slow drifts are taken out. Below the brain is
  how the head has moved: shift and turn compared with the mean image, and the step from each volume to the next. The dashed line is at 0.5 mm.
- **Leave out head movement:** what goes along with the movement is not counted for the task. If the head moves in time with the task, part of the real response goes with it, so compare both maps.
- **EEG voltage:** the mean of the EEG around an event, spread over the brain below the electrodes. This is not where it comes from.
- **EEG sources:** where in the brain it comes from, calculated with [MNE-Python](https://mne.tools) (dSPM, sLORETA, eLORETA or minimum norm) and the template head. The first time for a set of electrodes takes up
  to a minute. Move *Moment* to go through time.
- **Outline of the fMRI map** draws its border over the EEG, to compare both.
- **Areas:** click a coloured area, or press *Draw around an area* and draw a line around it. The time course and the mean response of each area are below the brain.
- **Slices:** the three images at the side show the same place. Click in one to move the others. *Anatomical image* puts a T1 image of the same session below the map.

## Videos and body parts

A result of DeepLabCut is shown with its video, if that is beside it: the body parts on the image, lines between the joints, and their place, speed and likelihood as traces. Points below a likelihood of 0.4 have no place.

*Follow body parts*, in *Show with it*, finds 17 body parts of one person in the video that is open, or in the chosen one of the list, with the ready-made network of DeepLabCut for people. pyRIS does not bring that network. Make its file once, on a computer with DeepLabCut 3:

```
python tools/deeplabcut/export_human.py --out human.onnx
```

One person should fill most of the image. It takes about a sixth of a second for each image on a processor with 4 cores. The result is a `.csv` file as DeepLabCut writes it.

## What to keep in mind

- **For looking at data,** not in place of an analysis: the images are not moved to correct for head movement (its share in the signal can be left out of the map), slices are not shifted in time, and the time course of the response is a standard one.
- **Places on the template are right to 1 to 2 cm.** The outline of the brain is fitted, not its folds. In a trial with a public recording of hand movements the strongest place lay 1 to 2 cm in front of the known
  hand area.
- **Sources of the EEG are rough.** In a trial with 300 simulated sources and 59 electrodes, the template head put half of them within 23 mm, the person's own MRI within 19 mm.
- **EEG from the scanner** keeps traces of heartbeat and movement. A change of power during a movement can be the movement.
- **Not in here:** an own MRI as the head model, DICOM.
- Nothing is calculated while a program on this computer records.
