# Train the networks on another computer

For a lab without a graphics card. The answers of the [Quests](quests.md) go to another computer as one zip, for example to a rented one, and the networks come back as another.

No particular cloud service is needed, only Linux or Windows with an NVIDIA graphics card, about 20 GB on the disk, and the internet. Does the computer reach the [shared folder](quests.md#the-shared-folder)? Then you need no zip: start [the program](quests.md#the-networks-learn) there.

## Step by step

1. **At the lab:** on the page *Training*, press **Export answers**. The zip has all answered images with their answers, and the networks in use, from which the training goes on. Spines, cells and outlines need [a first network](quests.md#the-first-network) before that.
2. **Upload** the zip to the other computer.
3. **Train there.** In its terminal, with [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html) installed:

   ```
   git clone https://github.com/KellerLabFMI/pyRIS
   micromamba create -n quests -c conda-forge --override-channels python=3.11 "deeplabcut>=3.0" cellpose=3.1 "pytorch=2.5.*=cuda126*" onnx onnxruntime h5py timm
   micromamba run -n quests python pyRIS/tools/quests/trainer.py quests_answers.zip
   ```

   It trains each quest once, and writes the networks that became clearly better into `quests_answers_networks.zip`. `--games spines` trains only this one. It needs no screen, no setup and no installed pyRIS.
4. **Download** that zip.
5. **At the lab:** press **Import zip**. pyRIS shows how good the networks are, and asks. Then all setups use them.

**With a pyRIS and a screen on the other computer,** the page *Training* does it too: *Import zip*, *Train now*, *Export networks*. Use the same version of pyRIS at both places.

## What leaves the lab

| In the zip | Not in the zip |
|---|---|
| images and answers | names of people, setups, recordings, folders and computers: they are left out, or replaced by numbers |
| names and questions of [your own quests](own-quests.md) | views from the side and traces, because no network learns from them |
| `quest.py` as it is, if a quest has its own `train()` | the ROIs of a [template](own-quests.md#place-a-template) |

> What is seen in an image itself stays in it.

## Good to know

- **What comes back is checked.** The zip may only have files with the names that pyRIS gives. Nothing in it is run as code. Each network is tried with an empty image, and pyRIS says if it was not compared with the network in use, or is not clearly better. The networks before stay in the shared folder.
- **Code of your lab** is trained there only with `--allow-code`. Only that code knows its network, so pyRIS cannot try it.
- **The test stays honest:** the recordings that are kept apart are the same at both places, so no network is tested with what it has learned from.
- While this computer records, no zip is written or opened. It begins anew afterwards.
- 1 GB stays free on the disk. Before that, writing the zip is ended with an error.
