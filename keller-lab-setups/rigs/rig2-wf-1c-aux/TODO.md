# rig2-wf-1c-aux: to do

Listener 1 of the widefield setup [rig2-wf-1c](../rig2-wf-1c/TODO.md): EEG, stimulation, VR controller, behaviour, training and the auxiliary recorder are on
this computer, the main one has only the imaging (told on 26 December 2026). It has only run with simulated devices. The parts have lists of their own:
[EEG](../rig2-wf-1c/eeg/TODO.md), [VR controller](vrcontrol/TODO.md).

Boards in NI MAX of this computer (picture of 26 December 2026): NI PCIe-6363 Dev1, NI USB-6001 Dev2 and Dev3. Behaviour camera: DMK 22BUC03.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings. The EEG and the VR controller take it from here
- [ ] Auxiliary recorder: which signal is on which input of which board? The settings file of the LabVIEW programs names the signals but not
      the inputs. An `.ach` file of a recording has them. Each signal has a file `keller-lab-setups/devices/signal-*.yaml`. Until then `rig.yaml` has the start signal and
      the running speed without an input, so that only simulated devices can be used
- [ ] **Which input has the start signal (channel *Shutter*)?** On ai0, as on rig1-wf-2c-aux? Follow the cable of the shutter signal, or read the line of
      *Shutter* in an `.ach` file of this computer. Enter it in `rig.yaml`, `channels`. Needed first: the behaviour camera starts from this channel too, and
      until then its videos are started by hand
- [ ] The channel EEGsync, which gets the sync pulse of the EEG, is missing in `rig.yaml`
- [ ] Share the folder of the Main (rig2-wf-1c) once in Windows and look at *Settings, Main and Listeners* on this computer: [how](../../../docs/setups-and-devices.md#main-and-listeners-on-several-computers)
- [ ] Behaviour camera: [its own list](behaviour/TODO.md)

**Stimulation (Stim page)**

- [ ] The start trigger of the recording: on which PFI input of Dev1? It goes into `pulse_out.start_in`; until then nothing can be armed
- [ ] Entered from the LabVIEW settings and the lab book, not checked: photoconversion Dev1/port0/line5, ECT Dev1/port0/line8 with the relay of the EEG at
      Dev1/port0/line12, TMS Dev1/ao3
- [ ] Dev1/ao3 is also the running signal in playback of the [VR controller](vrcontrol/TODO.md): the two cannot be used together

## LEDs of the imaging computer

The board Dev1 (PCIe-6363) switches the LEDs 470 and 405 nm with the exposures of the camera (`led_switch` in `rig.yaml`). Only tried with simulated devices.

**Cables**, all at Dev1. Do this with the LEDs switched off at their drivers.

| Signal | Now (LabVIEW) | For pyRIS |
|---|---|---|
| LED 470 | output port0/line2 to the LED driver | output **PFI14** to the LED driver, and with a T-piece to port0/line2, now an input |
| LED 405 | output port0/line4 to the LED driver | output **PFI15** to the LED driver, and with a T-piece to port0/line4, now an input |
| Exposure output of the camera | input port0/line6 | stays there, and with a T-piece to **PFI2** |
| Nothing | | **PFI12 and PFI13 stay empty**: they give pulses that the counters need |

- [ ] **The LabVIEW program must not run with these cables**: it makes line2 and line4 outputs, which would then work against PFI14 and PFI15
- [ ] Are PFI2, PFI12, PFI13, PFI14 and PFI15 free, and where are they on the connector panel? On some panels they are only screw or spring terminals
- [ ] Does another program use a counter of Dev1? pyRIS needs all four for two LEDs in turn
- [ ] Exposure output of the pco.edge: which signal is on this cable? It must be high once for each image (settings of the camera's output, *exposure*). Level 3.3 or 5 V
- [ ] The LEDs are off when the computer starts, before pyRIS is open and after it is closed
- [ ] LED drivers: input TTL, high = on? pyRIS gives 5 V logic for a few milliseconds per frame
- [ ] The auxiliary recorder is ready (`ready: true`): until then this computer uses simulated devices only and switches no LED
- [ ] The Main's shared folder can be reached and written to from here: *Settings, Main and Listeners*. The requests for the LEDs go through it
- [ ] Imaging without pyRIS on this computer: it is refused, and the message says that the Listener does not answer
- [ ] With an oscilloscope or the auxiliary recorder: exposure output, LED 470 and LED 405. The first exposure has 470, the light starts after the readout and ends before the next exposure
- [ ] One recording of 10 minutes: no message about the light, and in `_acq.json` under `board.leds_seen_by_listener` nothing `unseen`, `extra` or `wrong`
- [ ] Cover one LED: only the file of its channel becomes dark
- [ ] Pull out the network cable of one computer during a test recording: LEDs and files go on
- [ ] The same with the VR controller, the recorder and an ECT test pulse (no animal) at the same time
