# Several computers

Large setups are often spread over computers: one for the images, one for the electrodes and the running of the animal. pyRIS runs on each, and the recordings belong together.

```mermaid
flowchart LR
    M[<b>Main</b><br/>starts the recording,<br/>gives the stack ID]
    L1[<b>Aux</b><br/>for example ephys]
    L2[<b>Aux 2</b><br/>for example VR]
    F[(Shared folder<br/>of the Main)]
    M == start signal, by cable ==> L1
    M == start signal, by cable ==> L2
    M --> F
    F -. stack ID, modules .-> L1
    F -. stack ID, modules .-> L2
```

- The **start signal** is a cable, because only a cable is exact. See [Triggers](triggers.md).
- The **stack ID** and everything else goes through one small folder on the Main.

## Connect them

1. **On the Main:** start pyRIS once with its setup. *Settings, Main and Aux* shows a folder, `data/shared` in the pyRIS folder.
2. **Share this folder in Windows** under the name `pyRIS` (*Properties, Sharing, Advanced Sharing*). The Windows users of the Aux computers need the permission *Change* in the sharing, and *Modify* on the page *Security*. pyRIS shares nothing by itself.
3. **On each Aux computer:** enter the folder when you make the setup, or in *Settings, Main and Aux*. The page says whether it can be reached and written to. If your [private settings](lab-config.md) name the computer of the Main, there is nothing to enter: the Aux computer looks at `\\<computer>\pyRIS`.
4. **Start pyRIS again** on both.

The Main then lists each Aux computer with its computer, its modules and the folder where it saves.

> **Share only this folder,** not all of pyRIS. The Aux computers write into it, and nobody else should be able to change the program of the Main.

**To see all recordings everywhere,** also share the save folders. Reading is enough. The [Data viewer](data-viewer.md) then shows the recordings of all computers.

## Which page is where

A setup has *modules*: Imaging, Electrophysiology, Stimulation, VR controller, Behaviour, Training and Auxiliary recorder. Each is on one computer only.

| Pages | Where they open |
|---|---|
| a module's page | on the computer that has its device. On the others it is locked and stands at the bottom; rest the mouse on it to see where it is |
| *Data viewer*, *Recordings*, *Channels*, *Devices*, *Settings* | everywhere |
| *Quests*, *Optics* | wherever you switch them on, in *Settings, Pages* |

- **Take a module out,** or put it back, in *Settings, Computers*. This is kept in your profile.
- **A device that is here but does not answer** locks its page too. *Connect all* on the page *Devices*, or a right click on the page, looks for it again. A right click also opens the page without the device, so that you can change its settings. A device that fails later locks nothing.
- *Optics* on an Aux computer shows the filters and dyes of the setup, but not which light is on at the moment.
- With simulated devices the names of the computers do not count, so you can try every setup anywhere.

## Give a computer a name

*Name machine* in the start window replaces *Main* or *Aux* by a name of your own. It appears in the start window, in the top bar, and where a locked page says on which computer it is. Rest the mouse on it to see the role and the Windows name.

The name is kept on that computer. To set it for all of them, enter it in the private settings of the Main: `rig: {aliases: {main: ..., 1: ...}}`.

## Details

<details>
<summary>Changing or removing an Aux computer</summary>

- An Aux computer that was made on its own computer counts for the locked pages of the Main from its next start on.
- If two have the same number or module, the one that told the Main last counts.
- To take one out, delete its file in `data/shared/<setup>/setups/`.
- What an Aux computer was told is kept there in `rigs/shared_folders.yaml`, which is not in git. For all Aux computers of a Main it can be in the private settings of the Main: `rig: {shared_folder: ...}`.
- Stack IDs that come from a file server (`stack_id_folder`) need that folder only on the Main.

</details>

<details>
<summary>How the setups of one lab are named and connected in the files</summary>

- **An auxiliary computer** is a setup of its own, named after the imaging setup with `-aux`, such as rig4-2p and rig4-2p-aux. Its `rig.yaml` is the auxiliary recorder. What else runs there (`vrcontrol`, `vr`, `behaviour`) are its parts, in folders inside it. If the inputs of the recorder are not known yet, the `rig.yaml` is that of the VR controller.
- **A setup on a single computer** has no `-aux`. What else runs there are its parts.
- A part can be opened alone: `--rig "rig4-2p-aux vrcontrol"`.
- `rig.room`, `rig.setup` and `rig.machines` in the `rig.yaml` of the Main say which computer has which modules.
- Which setups belong together is in the `rig.yaml` of the imaging setup, or chosen in *Settings, Computers*: `auxrec: {rig4-2p-aux: aux}`, `ephys: {rig4-ephys: aux}`, `behaviour: {behaviour-camera: aux}`, `vr: {rig4-2p-aux: aux}`. `aux` and `imaging` say which computer has the device.
- If the private settings name the computers of a setup (`rig.computers`), these names decide.
- An auxiliary recorder whose board is in the imaging computer is a page of the imaging program. It has its own settings and save folder, and takes the stack ID of the images.

</details>
