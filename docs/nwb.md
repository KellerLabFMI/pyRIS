# NWB files

[NWB](https://nwb.org) (Neurodata Without Borders) is the common file format of neuroscience. Many analysis programs open it, and archives such as DANDI ask for it.

pyRIS uses it in two ways, and a [setup that you make yourself](new-setup.md) uses both from the start. The setups that come with pyRIS keep the lab's older formats.

| | [Images straight into NWB](#images-straight-into-nwb) | [One file of the whole recording](#one-file-of-the-whole-recording) |
|---|---|---|
| File | `S1-T350012_ch525.nwb`, one for each channel | `S1-T350012.nwb` |
| Made | while recording | afterwards |
| Contains | images and settings | everything: images, signals, pulses, and each original file |
| Instead of | `.wid` and `.wii`, or `.bin` and `.ini` | nothing: the raw files stay |
| Switch | *Settings, Storage*, *Record images straight into NWB* | *Settings, General* |

The [Data viewer](data-viewer.md) opens both, and NWB files of other programs too.

## Images straight into NWB

As fast as the usual files: the file is made with room for all images before the first one comes, and while recording only images are written.

- **Settings** are inside, in `general/pyris/settings`. If images were lost, `general/pyris/frames` says which.
- **After a crash** the file opens with all images that were written. As long as it is not closed, a small `.nwb.places` stands beside it.
- **Direction.** Images are [image, line, pixel], as the camera or scanner gives them, and labelled so. NWB expects [image, x, y]. A program that does not look at the labels shows them mirrored at the diagonal. In the file of the whole recording they are turned.
- **`_ch525_2.nwb`:** images beyond what was planned. The Data viewer shows both files as one movie.
- **MATLAB:** `h5read` opens them. Functions for `.wid` and `.bin` do not.
- Fiber photometry is not recorded into NWB.

## One file of the whole recording

After a recording pyRIS puts all its files into one, with a common clock: time 0 is the start trigger.

- **Checked.** pyRIS reads the file back and compares every original by its [checksum](files.md#checksums). If one differs, there is no file, and pyRIS says so. Until it is complete it is called `.nwb.partial`.
- **Listeners.** pyRIS waits up to 10 min for their files. What comes within a day is added.
- **Recording comes first.** Nothing is made while something is recorded on this computer.
- **Space.** The raw files stay, so a recording may need twice the space.
- Videos (`.avi`) stay beside it.

### Photons, fibre photometry and the EEG of people

NWB itself has no type for photons with their arrival times. pyRIS uses its own types there, and a published one for photometry. Their definitions are written into each file, so any program that reads NWB can read and explain them without pyRIS. The same is in the `.h5` of `pyris-combine`.

| Recording | In the file | Type |
|---|---|---|
| Lifetimes (FLIM) | `acquisition/photons`: for each photon the number of its laser pulse, its arrival time after the pulse and its detector; also the marker pulses of the scanner | `PhotonArrivals` (pyRIS) |
| | `processing/ophys/decays_<channel>`: photons of each pixel in each step of the arrival time [image, x, y, step]; in a z series for each depth | `LifetimeDecays` (pyRIS) |
| Fibre photometry | the trace of each light or fibre, linked to a table with fibre, light, wavelength and detector | `FiberPhotometryResponseSeries` ([ndx-fiber-photometry](https://pypi.org/project/ndx-fiber-photometry/)) |
| EEG of a person | the EEG, linked to the table of electrodes with their labels (Fp1, Cz), and the reference and ground. Other inputs of the amplifier are beside it | `ScalpElectricalSeries` (pyRIS), a kind of `ElectricalSeries` |

What pyRIS was not told, such as the emission filter of a photometry, is "not entered" or NaN. In Python, with nothing but `pynwb`:

```python
from pynwb import NWBHDF5IO
nwb = NWBHDF5IO("S1-T350012.nwb", "r", load_namespaces=True).read()
photons = nwb.acquisition["photons"]
arrival_s = photons.arrival_step[:] * photons.arrival_step__resolution   # rows with source 64 or more are markers, not photons
decays = nwb.processing["ophys"]["decays_ch525"].data[:]                 # [image, x, y, step]
```

### Check it again, and delete the separate files

1. Open the recording in the Data viewer. Under *Files of this recording*, press *Check NWB file*.
2. Choose BLAKE3, SHA-256 or both, and press *Check*. The log says `same` or `DIFFERENT` for each file, and is kept in `S1-T350012_check.log`.
3. To delete the separate files: *Choose backup*, which is the copy of the NWB file on another drive. Press *Check* again, then *Delete separate files*.

pyRIS never deletes them by itself. The button works only if everything was the same, also in the backup, and if no file of another computer is missing.

<details>
<summary>What is deleted, and how to get it back</summary>

- Deleted are the files in the same folder that are in the NWB file. The `_acq.json`, videos, files on other computers, those in the folder for the details, and any file that has changed since the check stay.
- Afterwards the Data viewer shows the NWB file. `uv run pyris-combine --restore` makes the separate files again.
- The setups that come with pyRIS do not have this button.

</details>

## By hand, also for older recordings

`pyris-combine` puts the files of one stack ID, from all computers, into one file. It also takes recordings of the lab's earlier LabVIEW programs.

```
uv run pyris-combine S1-T350012 <folder> <folder> ... --nwb   # makes S1-T350012.nwb
uv run pyris-combine S1-T350012 <folder> <folder> ...         # makes S1-T350012.h5, without the images
uv run pyris-combine --check S1-T350012.h5                    # can every original still be made of it?
uv run pyris-combine --restore S1-T350012.h5 --out <folder>   # the originals, byte for byte
```

The originals stay as they are. The Data viewer opens the `.nwb`, not yet the `.h5`.

<details>
<summary>What is in the .h5, and all details</summary>

- **Images of the microscope** are left out, because they are usually deleted once they are processed. Their name, checksum and the time of every image are kept. With `--images` they are put into it, losslessly compressed.
- **Nothing is lost.** Every other original comes out again, byte for byte. This is tried before the file gets its name; until then it ends in `.h5.partial`.
- **One clock.** Nothing is resampled: every signal keeps its samples, and gets a start and a rate in the time of the images. How it was found is in `general/pyris/clocks`.
- **Where things are.** Images, signals and digital inputs in `acquisition`, pulses in `stimulus`, the originals and all that NWB has no place for in `general/pyris` (`engine/combine.py` says what is where).
- **Something is missing:** it says so, also in the file (`general/pyris/about`). `--again` makes the file anew, but never if it holds a file that is not in the folders any more.
- **It stops** if two different files have one name, or if raw data have changed since their program closed them.
- **Recordings of older programs.** Images of Iris get their times from the galvo signal in the `.lvd`, an EEG of Open Ephys from the sync pulses, and images that a pco camera has lost are found by its counter. What could not be found out is said at the end, and in the file.
- **MATLAB** reads the file without anything. Only with `--codec zstd` it needs the folder of `pyris-compress --plugin-path`.
- **Checksums:** `--checksum sha256` or `both`. Each check is added to `S1-T350012_check.log`.

</details>

## Please cite

**Neurodata Without Borders**: [Rübel et al. 2022](https://doi.org/10.7554/eLife.78362). More: [Built on](built-on.md).
