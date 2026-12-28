# When something is told to move and does not

If pyRIS sends something somewhere and its position does not follow, something may be in its way, or the position is not read any more. pyRIS then shows a **critical warning in front of all windows**. It stays until
you press *I have looked*. A recording goes on.

> Tried with simulated devices only. Check it on each real one, with nothing in the way that can break.

| What | Warning when | What pyRIS does |
|---|---|---|
| Stage of a two-photon microscope | the position does not change for 1.5 s, stops before the target, or is not given any more ([more](two-photon.md)) | stops all axes and leaves the stage to its control box |
| Micromanipulator | the tip does not move for about 1.5 s, does not arrive within 3 s, or gives no position on its way | stops all axes and leaves it to the hand control |
| Laser power: half-wave plate or attenuator with a motor | not there 15 s after the last order | stops the motor, except for the Elliptec mount and the CRONUS-3P. **The light is then not what is shown.** pyRIS does not close the shutter: you decide |
| Shutter of an imaging laser | the laser says after 5 s that it is not as ordered | nothing more. Block the beam if it stays open |
| Disk unit: filter wheels, slider, shutter, motor of the disk | the unit refuses, or is not there after 20 s (shutter 5 s, disk 60 s) | nothing more. Light on a disk that stands is switched off as before |
| Pinhole wheel | it reports an error, or is at another pinhole | nothing more |
| Commutator that follows the head | it reports an error, or takes no turn for 60 s | stops turning |

## Where pyRIS cannot notice an obstruction

A stepper motor without an encoder only counts the steps that it was sent. If it is blocked, its count goes on, and nothing in the readings shows it. pyRIS says so when you choose the device, and in the panels of stage,
micromanipulator and commutator (*An obstruction may go unnoticed*).

| | Devices |
|---|---|
| **Measured:** an obstruction shows | stages: Thorlabs MCM5000, MCM3000 and KDC101, ASI, PI, Zaber with an encoder. Sensapex uMp. Laser power: Thorlabs Elliptec, PRM1-Z8, AllMotion rotation stage |
| **Counted steps:** it does not show | stages: Sutter MPC-200, Scientifica, Zaber without an encoder. Scientifica micromanipulators. Laser power: Thorlabs K10CR1 |
| **Not known which of the two** | Luigs & Neumann SM-5 and SM-10, disk units, Thorlabs pinhole wheel, attenuator of the CRONUS-3P, other rotation mounts at a KDC101 |
| **No position at all** | piezo, focus lenses, focus of a widefield setup, commutators, servo motors at a Harp board, shutters at a digital line |

For counted steps pyRIS still notices a controller that does not answer or does not take the order. With a two-photon microscope the [images before and after a move](two-photon.md) are compared as well.

The scan mirrors are not part of this. Nothing in pyRIS moves a tetrode: its screws are turned by hand.
