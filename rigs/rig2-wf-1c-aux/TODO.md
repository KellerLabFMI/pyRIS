# rig2-wf-1c-aux: to do

Listener 1 of the widefield setup [rig2-wf-1c](../rig2-wf-1c/TODO.md): EEG, stimulation, VR controller, behaviour, training and the auxiliary recorder are on
this computer, the main one has only the imaging (told on 26 December 2026). It has only run with simulated devices. The parts have lists of their own:
[EEG](../rig2-wf-1c/eeg/TODO.md), [VR controller](vrcontrol/TODO.md).

Boards in NI MAX of this computer (picture of 26 December 2026): NI PCIe-6363 Dev1, NI USB-6001 Dev2 and Dev3. Behaviour camera: DMK 22BUC03, "cam0".

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings. The EEG and the VR controller take it from here
- [ ] Auxiliary recorder: which signal is on which input of which board? The settings file of the LabVIEW programs (GK_RIG02_WFX.ini) names the signals but not
      the inputs. An `.ach` file of a recording has them. Each signal has a file `devices/signal-*.yaml`. Until then `rig.yaml` has the start signal and
      the running speed without an input, so that only simulated devices can be used
- [ ] The channel EEGsync, which gets the sync pulse of the EEG, is missing in `rig.yaml`
- [ ] Share the folder of the Main (rig2-wf-1c) once in Windows and look at *Settings, Main and Listeners* on this computer: [how](../../docs/setups-and-devices.md#main-and-listeners-on-several-computers)
- [ ] Behaviour camera: enter its settings, then name its setup under `behaviour` in `rig.yaml` here and in `../rig2-wf-1c`

**Stimulation (Stim page)**

- [ ] The start trigger of the recording: on which PFI input of Dev1? It goes into `pulse_out.start_in`; until then nothing can be armed
- [ ] Entered from the LabVIEW settings and the lab book, not checked: photoconversion Dev1/port0/line5, ECT Dev1/port0/line8 with the relay of the EEG at
      Dev1/port0/line12, TMS Dev1/ao3
- [ ] Dev1/ao3 is also the running signal in playback of the [VR controller](vrcontrol/TODO.md): the two cannot be used together
