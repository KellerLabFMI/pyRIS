# Users, profiles and themes

pyRIS keeps your settings under your name, so nobody works with what somebody else left behind. This page says what is kept for whom, and how to share it and take it along.

> Tested with simulated devices, and with an imitated file server that refuses to write. Not yet with a real one.

| Section | |
|---|---|
| [User, then setup](#user-then-setup) | what a profile is, and how to have several |
| [The same user on every computer](#the-same-user-on-every-computer) | copies on the file server |
| [Themes](#themes) | three to choose from, or one of your own |
| [Export and import](#export-and-import) | everything of a user in one file |

## User, then setup

You choose a user first, then a setup. That opens **your profile** on this setup.

| Belongs to | What |
|---|---|
| you, on every setup | the theme, your own themes, the kind of [checksum](files.md#checksums), and your choices in the data viewer |
| you, on one setup (the profile) | everything else: imaging, channels, folders, colours, devices, optics, order of the pages, place of the windows |
| the animal or the experiment, in no profile | subject ID, notes, stimulation plan |

- **New to a setup?** You begin with the settings of the setup. Only what belongs to you everywhere comes along.
- **Different experiments?** Make several profiles, with *New profile* in the start window or *Save as new profile* at the profile button. The first one is called Standard.
- **The profile button**, at the right of the top bar, updates the profile, changes to another profile or user, and changes the theme.
- **Closing** asks if settings were changed since, except in a profile that you may not change.
- `uv run pyris --rig SETUP --profile USER` skips the questions. Another profile than the first is `USER/PROFILE`.

## The same user on every computer

Profiles are saved on this computer and copied to a folder on the file server, if [your lab has named one](lab-config.md#what-goes-into-labyaml).

- **The server is away:** pyRIS opens anyway, and copies the profiles later.
- **Changed on two computers meanwhile:** the one saved last counts. The other one is kept in the folder `.replaced` of the user, and the start window says so.
- **Who may change what** can be set on the server, so that each person writes only their own profiles. The profiles of others can still be opened. Without these rights everybody can change everybody's profile. Which rights that needs: [a page for your IT team](file-server.md).

**A profile from another computer** can hold something that pyRIS runs: a trigger script, the library of a maker, or a bitfile. If it was not entered on this computer, and the setup does not have it either, pyRIS shows it and asks before it opens the profile. It asks once on each computer, and again after a change.

## Themes

There are three: Carbon, Graphite and Chalk. Who has chosen none sees the default theme: Carbon, or the one that your lab enters as [`default_theme`](lab-config.md#what-goes-into-labyaml). The pictures in these pages show Graphite.

Change the theme with the profile button. The window is then opened again, and the devices with it.

**A theme of your own:** press the profile button, *Theme*, *Make your own theme…*. The window for a new user has it too.

1. Choose the theme that it begins with.
2. Change any colour, with its button or its hex code, and look at the preview.
3. Save it under a name.

*Change own theme* and *Delete own theme* are in the same menu. The three themes of pyRIS stay as they are.

<details>
<summary>What a theme cannot change</summary>

- **What a colour means.** OK is green, warnings are yellow to orange, errors and the stop of a stage are red, and the accent is never red.
- **That text is readable,** also on black, because images and graphs are black in every theme. A light theme is therefore not possible.
- **Colours of wavelengths, traces and images.** They do not belong to a theme.

</details>

## Export and import

All data of a user go into one zip file: the theme, own themes, all profiles of all setups, and the choices in the data viewer. Keep it, share it, or take it to another computer.

**Export:** choose the user in the start window, then *Export or import*, *Export the chosen user…*. Or press the profile button, *Export all data of this user…*. The names of folders on this computer are in it, so mind whom you send it to.

**Import:**

1. In the start window press *Export or import*, *Import a user…*.
2. Choose the name of the user here and, for each profile, the setup that gets it. A profile fits every setup of the same kind.
3. Read the list of what is left out. Nothing is written before that.

If there is already such a user, pyRIS says what would be replaced. What is replaced is kept in the folder `.replaced` of the user.

> **An import never changes the wiring, the devices or the limits of a setup,** such as those of lasers and stages. The window says what the file holds about them, and leaves it out.

<details>
<summary>What else is left out, or asked about</summary>

- **Another wiring:** if the file was made with one, what depends on it is left out too: exposure and region, stimulation, optics.
- **Folders** that are not on this computer.
- **Switches** that would start something by themselves or delete raw data. Set these again by hand.
- **A trigger script** comes along. pyRIS shows it and asks before it opens the profile for the first time.

</details>
