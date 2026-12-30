# Words

What pyRIS means by the words that it uses again and again.

| Word | Meaning |
|---|---|
| **Setup** | A microscope or recording station with everything that belongs to it. In the files it is a folder in `rigs/`; those of the Keller lab are in `keller-lab-setups/rigs/` |
| **Room** | Where setups stand. The start window sorts them by room |
| **Main** | The computer that starts the recordings of a setup |
| **Aux** | Another computer of the same setup, also called Aux computer. It waits for the start signal of the Main and records along. If there are several, they have numbers |
| **Listener** | A program that waits for the start signal and records along, on the same computer or on an Aux computer |
| **Auxiliary recorder** | The program that records analog signals beside the images: running, visual flow, licks. It usually runs on the Aux computer |
| **Part** | A program that belongs to a setup and has settings of its own, such as the VR controller of `rig4-2p-aux` |
| **Module** | A kind of work, such as imaging or stimulation. Each module is a page, and belongs to one computer of the setup |
| **Stack ID** | The number of a recording. All files of a recording have it, on all computers |
| **Start trigger** | The electrical signal with which the Main tells the others that a recording begins |
| **Profile** | The settings of one user on one setup |
| **Private settings**, **lab-config** | A folder with what belongs to your laboratory alone: computer names, network folders, serial numbers. It is never part of pyRIS itself |
| **Simulated device** | A stand-in that behaves like the real device, so that everything can be tried without hardware |
| **Untested device** | One that pyRIS has a driver for, but that nobody has reported to work with it yet |
| **Extra** | A group of Python packages that only some setups need. `uv sync --extra camera-pco` installs one |
| **ch525**, **ch610** | Names of channels: the middle of the emission band in nm. Files end with them |
| **Blank frame** | An empty image in the place of one that was lost, so that all others keep their time |
| **ΔF/F** | The change of the fluorescence in relation to its baseline |
