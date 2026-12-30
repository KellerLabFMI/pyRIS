# Built on the work of a worldwide community

pyRIS stands on tools, formats and methods that neuroscientists around the world share openly. If one of them helped your experiment, please cite it in your paper. This page says which one, and for what.

| Section | |
|---|---|
| [What you did, and whom to cite](#what-you-did-and-whom-to-cite) | start here |
| [Files and connections](#files-and-connections) | formats and programs that pyRIS reads or talks to |
| [Methods](#methods) | the papers behind the calculations |
| [Code from other projects](#code-from-other-projects) | with its licence |
| [Is something missing?](#is-something-missing) | tell us |

## What you did, and whom to cite

| You | Please cite |
|---|---|
| found cells with a [network](cells.md) | **Cellpose:** [Stringer et al. 2021](https://doi.org/10.1038/s41592-020-01018-x). Trained further on your images: also [Pachitariu & Stringer 2022](https://doi.org/10.1038/s41592-022-01663-4). With the network cyto3: also [Stringer & Pachitariu 2025](https://doi.org/10.1038/s41592-025-02595-5) |
| found [active cells](cells.md), or opened results of Suite2p | **Suite2p:** [Stringer et al. 2026](https://doi.org/10.64898/2026.02.04.703741) |
| found dendrites and spines in [Spine3D](z-series.md#spine3d) with a network of DeepD3 | **DeepD3:** [Fernholz et al. 2024](https://doi.org/10.1371/journal.pcbi.1011774) |
| followed [body parts](body-tracking.md) with a network of DeepLabCut, or opened its files | **DeepLabCut:** [Mathis et al. 2018](https://doi.org/10.1038/s41593-018-0209-y). Its Python package: also [Nath et al. 2019](https://doi.org/10.1038/s41596-019-0176-0). Several animals: also [Lauer et al. 2022](https://doi.org/10.1038/s41592-022-01443-0) |
| used a network for [choosing an answer or placing a template](own-quests.md), or [Auto ROIs](widefield-rois.md#auto-rois) placed by a network | **ResNet:** [He et al. 2016](https://doi.org/10.1109/CVPR.2016.90). Its weights: [timm](https://github.com/huggingface/pytorch-image-models), Apache 2.0 |
| followed a human body with RTMPose | **RTMPose:** [Jiang et al. 2023](https://arxiv.org/abs/2303.07399), with Mathis et al. 2018 |
| looked at a [human EEG](human-recordings.md) or its sources | **MNE-Python:** [Gramfort et al. 2013](https://doi.org/10.3389/fnins.2013.00267). Sources: also [Gramfort et al. 2014](https://doi.org/10.1016/j.neuroimage.2013.10.027) and the [method](#methods) |
| showed them on the template head | **FreeSurfer, fsaverage:** [Fischl et al. 1999](https://doi.org/10.1002/%28sici%291097-0193%281999%298%3A4%3C272%3A%3Aaid-hbm10%3E3.0.co%3B2-4), [Fischl 2012](https://doi.org/10.1016/j.neuroimage.2012.01.021) |
| laid the outlines of the [brain areas](brain-areas.md) of the Allen Institute on an image | **Allen Mouse Brain Common Coordinate Framework:** [Wang et al. 2020](https://doi.org/10.1016/j.cell.2020.04.007), and the [Allen Reference Atlas](https://atlas.brain-map.org) |
| used spectra from FPbase on the page [Optics](optics.md) | **FPbase:** [Lambert 2019](https://doi.org/10.1038/s41592-019-0352-8) |
| [estimated spikes](data-viewer.md) from ΔF/F | **OASIS:** [Friedrich et al. 2017](https://doi.org/10.1371/journal.pcbi.1005423) |
| opened results of spike sorting | **Kilosort:** [Pachitariu et al. 2024](https://doi.org/10.1038/s41592-024-02232-7). **Phy:** [its repository](https://github.com/cortex-lab/phy) |
| opened results of CaImAn | **CaImAn:** [Giovannucci et al. 2019](https://doi.org/10.7554/eLife.38173) |

## Files and connections

| You | Please cite |
|---|---|
| connected [Bonsai](bonsai.md) | [Lopes et al. 2015](https://doi.org/10.3389/fninf.2015.00007) |
| recorded or shared [NWB files](nwb.md) | **Neurodata Without Borders:** [Rübel et al. 2022](https://doi.org/10.7554/eLife.78362) |
| recorded with an [Open Ephys](electrode-boards.md) board, or opened its files | [Siegle et al. 2017](https://doi.org/10.1088/1741-2552/aa5eea) |
| recorded with ONIX | [Newman et al. 2024](https://doi.org/10.1038/s41592-024-02521-1) |
| recorded with Neuropixels probes | version 1.0: [Jun et al. 2017](https://doi.org/10.1038/nature24636), version 2.0: [Steinmetz et al. 2021](https://doi.org/10.1126/science.abf4588) |
| recorded with a [UCLA Miniscope](miniscope.md) | [Cai et al. 2016](https://doi.org/10.1038/nature17955), [Aharoni et al. 2019](https://doi.org/10.1038/s41592-018-0266-x). MiniLFOV: [Guo et al. 2023](https://doi.org/10.1126/sciadv.adg3918) |
| used a [two-photon miniscope](scanning.md) | MINI2P: [Zong et al. 2022](https://doi.org/10.1016/j.cell.2022.02.017). UCLA 2P Miniscope: [Madruga et al. 2025](https://doi.org/10.1038/s41467-025-62534-y) |
| took signals from the Lab Streaming Layer | [Kothe et al. 2025](https://doi.org/10.1162/IMAG.a.136) |
| opened files of FLIMage | [FLIMage](https://github.com/ryoheiyasuda/FLIMage) of the Yasuda laboratory |
| opened ephys files of Blackrock, Neuralynx, Plexon and others through Neo | [Garcia et al. 2014](https://doi.org/10.3389/fninf.2014.00010) |
| used other open standards | OME-Zarr: [Moore et al. 2021](https://doi.org/10.1038/s41592-021-01326-w), [Moore et al. 2023](https://doi.org/10.1007/s00418-023-02209-1). BIDS: [Gorgolewski et al. 2016](https://doi.org/10.1038/sdata.2016.44). SNIRF: [Tucker et al. 2023](https://doi.org/10.1117/1.NPh.10.1.013507) |

Many image files are opened with the packages of Christoph Gohlke ([tifffile](https://doi.org/10.5281/zenodo.6795860), czifile, liffile, oiffile, oirfile, ptufile, sdtfile, imagecodecs), and with nd2, nibabel, [pydicom](https://doi.org/10.5281/zenodo.1291985) and zarr. Files of SpikeGLX, Trodes, Harp and the makers of microscopes and amplifiers are read as well.

## Methods

<details>
<summary><b>Images:</b> holding them in place, sharpening, spines, holograms, lifetimes</summary>

| In pyRIS | Paper |
|---|---|
| Holding images in place | [Knapp & Carter 1976](https://doi.org/10.1109/TASSP.1976.1162830), [Dombeck et al. 2007](https://doi.org/10.1016/j.neuron.2007.08.003), [Padfield 2012](https://doi.org/10.1109/TIP.2011.2181402). One photon: [Li et al. 2022](https://doi.org/10.3389/fncir.2022.891825) |
| Sharpening of z series | [Richardson 1972](https://doi.org/10.1364/JOSA.62.000055), [Lucy 1974](https://doi.org/10.1086/111605). Noise: [Immerkær 1996](https://doi.org/10.1006/cviu.1996.0060) |
| Size of the two-photon focus | [Zipfel et al. 2003](https://doi.org/10.1038/nbt899) |
| Centre lines of dendrites | [Sato et al. 2000](https://doi.org/10.1109/PCCGA.2000.883951), [Douglas & Peucker 1973](https://doi.org/10.3138/FM57-6770-U75U-7727) |
| Shapes of spines | [Harris et al. 1992](https://doi.org/10.1523/JNEUROSCI.12-07-02685.1992), [Kasthuri et al. 2015](https://doi.org/10.1016/j.cell.2015.06.054), [Ofer et al. 2021](https://doi.org/10.1002/dneu.22829), [Vardalaki et al. 2022](https://doi.org/10.1038/s41586-022-05483-6) |
| Holograms for stimulation | [Di Leonardo et al. 2007](https://doi.org/10.1364/OE.15.001913), [Pozzi et al.](https://doi.org/10.3390/mps2010002) |
| Lifetimes | phasors: [Digman et al. 2008](https://doi.org/10.1529/biophysj.107.120154). Fits: [Maus et al. 2001](https://doi.org/10.1021/ac000877g) |
| FRAP | [Brown et al. 1999](https://doi.org/10.1016/S0006-3495%2899%2977115-8), [Phair et al. 2004](https://doi.org/10.1016/s0076-6879%2803%2975025-3), [Daddysman & Fecko 2013](https://doi.org/10.1021/jp310348s) |
| FRET | [Roszik et al. 2008](https://doi.org/10.1186/1471-2105-9-346) |
| Three-photon limits | [Wang et al. 2020](https://doi.org/10.7554/eLife.53205), [Hontani et al. 2022](https://doi.org/10.3791/63213) |
| Two-photon with a spinning disk | [Ataka et al. 2024](https://doi.org/10.1364/BOE.514826) |

</details>

<details>
<summary><b>Signals:</b> spikes from calcium, EEG, fMRI</summary>

| In pyRIS | Paper |
|---|---|
| Estimated spikes | [Friedrich et al. 2017](https://doi.org/10.1371/journal.pcbi.1005423), [Pachitariu et al. 2018](https://doi.org/10.1523/JNEUROSCI.3339-17.2018) |
| Sources of the EEG | dSPM: [Dale et al. 2000](https://doi.org/10.1016/S0896-6273%2800%2981138-1). sLORETA: [Pascual-Marqui 2002](https://pubmed.ncbi.nlm.nih.gov/12575463/). eLORETA: [Pascual-Marqui 2007](https://arxiv.org/abs/0710.3341) |
| EEG recorded in a scanner | [Allen et al. 1998](https://doi.org/10.1006/nimg.1998.0361), [Allen et al. 2000](https://doi.org/10.1006/nimg.2000.0599) |
| Map of the EEG on the head | [Perrin et al. 1989](https://doi.org/10.1016/0013-4694%2889%2990180-6) |
| Head movement in fMRI | [Power et al. 2012](https://doi.org/10.1016/j.neuroimage.2011.10.018) |
| Networks for body parts | their design: RTMDet, [Lyu et al. 2022](https://arxiv.org/abs/2212.07784) |

</details>

<details>
<summary><b>Stimulation and preparation</b></summary>

| In pyRIS | Paper |
|---|---|
| tTIS and tDCS | [Grossman et al. 2017](https://doi.org/10.1016/j.cell.2017.05.024), [Jackson et al. 2017](https://doi.org/10.1016/j.bbi.2017.04.008) |
| Photoconversion of CaMPARI2 | [Moeyaert et al. 2018](https://doi.org/10.1038/s41467-018-06935-2), [O'Toole et al. 2023](https://doi.org/10.1016/j.neuron.2023.08.015) |
| Patch clamp in awake mice | [Jordan 2021](https://doi.org/10.1016/j.xpro.2021.100347) |
| Timing of stimuli on screens | [Bridges et al. 2020](https://doi.org/10.7717/peerj.9414) |

</details>

<details>
<summary><b>Built-in spectra</b> of the page Optics</summary>

| For | Papers |
|---|---|
| Fluorescent proteins | [Patterson et al. 2001](https://doi.org/10.1242/jcs.114.5.837), [Shaner et al. 2004](https://doi.org/10.1038/nbt1037), [Bindels et al. 2017](https://doi.org/10.1038/nmeth.4074) |
| GCaMP6, jGCaMP7, jGCaMP8 | [Chen et al. 2013](https://doi.org/10.1038/nature12354), [Dana et al. 2019](https://doi.org/10.1038/s41592-019-0435-6), [Zhang et al. 2023](https://doi.org/10.1038/s41586-023-05828-9) |
| Red calcium indicators | [Dana et al. 2016](https://doi.org/10.7554/eLife.12727) |
| Sensors for glutamate and dopamine | [Marvin et al. 2013](https://doi.org/10.1038/nmeth.2333), [Sun et al. 2018](https://doi.org/10.1016/j.cell.2018.06.042) |
| Opsins | [Nagel et al. 2003](https://doi.org/10.1073/pnas.1936192100), [Gradinaru et al. 2010](https://doi.org/10.1016/j.cell.2010.02.037), [Han et al. 2011](https://doi.org/10.3389/fnsys.2011.00018), [Lin et al. 2013](https://doi.org/10.1038/nn.3502), [Klapoetke et al. 2014](https://doi.org/10.1038/nmeth.2836), [Chuong et al. 2014](https://doi.org/10.1038/nn.3752), [Govorunova et al. 2015](https://doi.org/10.1126/science.aaa7484), [Marshel et al. 2019](https://doi.org/10.1126/science.aaw5202) |
| Two-photon peaks | [Drobizhev et al. 2011](https://doi.org/10.1038/nmeth.1596), [Ricard et al. 2018](https://doi.org/10.1007/s00429-018-1678-1) |
| Three-photon wavelengths | [Ouzounov et al. 2017](https://doi.org/10.1038/nmeth.4183), [Hontani et al. 2021](https://doi.org/10.1126/sciadv.abf3531), [Thornton et al. 2022](https://doi.org/10.1117/1.NPh.9.3.031912) |

</details>

## Code from other projects

Each file with code from elsewhere names its source at its top.

| Source | In pyRIS | Licence |
|---|---|---|
| [Cellpose](https://github.com/MouseLand/cellpose) | how cells are made of what the network gives | BSD-3 |
| [ACQ4](https://doi.org/10.3389/fninf.2014.00003) | messages of the MultiClamp amplifier | MIT |
| [Suite2p](https://github.com/MouseLand/suite2p) | search for active cells | GPL-3.0 |
| [DeepD3](https://github.com/ankilab/DeepD3) | its network, rebuilt for training | Apache 2.0 |
| Intan RHX and Rhythm | Intan boards | GPL-3.0 or later |
| [UCLA Miniscope](https://github.com/Aharoni-Lab/Miniscope-DAQ-QT-Software) | settings of its models | GPL-3.0 |
| plugins of Open Ephys | acquisition board, Neuropixels | GPL-3.0 |
| Trodes of SpikeGadgets | its files and connection | GPL-3.0 or later |
| bonsai-onix1, liboni | ONIX | MIT |
| pyxdaq, pylibxdaq | XDAQ | MIT |
| Phosphor icons | icons | MIT |
| Source Sans 3, JetBrains Mono | fonts | OFL 1.1 |

**No network of Cellpose, DeepD3 or DeepLabCut comes with pyRIS.** You choose your own. Those of Cellpose are not for commercial use. FLIMage may be used by academic laboratories only, so pyRIS reads its files without any of its code.

<details>
<summary>Libraries that are installed with pyRIS</summary>

[NumPy](https://doi.org/10.1038/s41586-020-2649-2), [SciPy](https://doi.org/10.1038/s41592-019-0686-2), PySide6 and Qt, PyQtGraph, ONNX Runtime, OpenCV, PyAV, h5py, hdf5plugin, pynwb, ndx-fiber-photometry, and for the devices Harvesters, pylablib, BrainFlow, nidaqmx, nifpga, pco, PyVCAM, PyVISA, GLFW, ModernGL and sounddevice, among others. The whole list is in `pyproject.toml`.

Programs that were read to understand a device, without taking code: Micro-Manager ([Edelstein et al. 2014](https://doi.org/10.14440/jbm.2014.36)), navigate ([Marin et al. 2024](https://doi.org/10.1038/s41592-024-02413-4)), Rigbox ([Bhagat et al. 2020](https://doi.org/10.1523/ENEURO.0343-19.2020)), Bpod, slmsuite, ScopeFoundry, Odemis, WinWCP and others. The driver of a device names them.

</details>

## Is something missing?

If your work is in pyRIS and not on this page, or if you would like another paper to be cited, please [open an issue](https://github.com/KellerLabFMI/pyRIS/issues).
