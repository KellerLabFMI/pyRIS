# Let only admins change lab-config

[lab-config](setups-and-devices.md#private-settings) is a folder of text files, so whoever can write there can change the settings of every setup. A lab can have it **signed**: everybody can still read it, but a computer uses only what an admin has signed.

This is optional and off. A lab that does not switch it on notices nothing of it.

> Tested with simulated devices only, and not yet on a real file server. Try it on one computer first.

**On this page:** [How it works](#how-it-works) · [Set it up](#set-it-up) · [Change something](#change-something) · [Changes made on GitHub](#changes-made-on-github) · [Admins come and go](#admins-come-and-go) · [What it does not do](#what-it-does-not-do) · [What pyRIS says](#what-pyris-says)

## How it works

- **Each admin has a key of their own**, protected by a password. With it they sign lab-config after they have looked at what was changed.
- **Each computer knows the admins.** The list is kept where only an administrator of that computer can change it.
- **Each computer knows the folder.** It is kept in the same place, so nobody else can point this computer to another lab-config.
- **If something is not signed**, pyRIS says so in the start window and goes on with the last signed version. The setup can record as before. Nothing is taken over during a recording.
- **An older version** that somebody puts back is not taken over either. An admin who wants it back signs it again.

A second protection costs nothing: let [only the admins write](file-server.md#the-folders) in the folder on the file server. That already prevents most changes. The signature shows the rest, and also protects the copy on each computer.

A signature protects the files. Most of their values are start values that a user can still change in Settings. List under
[`enforce`](setups-and-devices.md#settings-that-nobody-can-change) what nobody may change.

## Set it up

Everything is in the start window: *Choose lab-config*, then *Admins*.

1. **Make your key.** On the page *Admins* enter your name and a password of at least 10 letters. The key is a small file in your own user folder. The window shows where: keep a copy in a safe place.
2. **Sign.** On the page *Sign* look at the files, enter your password and press *Sign*. You are now the first admin.
3. **Add a second admin**, so that a lost key is no problem. They do step 1 on their own computer and send you the line that begins with `ssh-ed25519`. It is not secret, but make sure that it comes from them. Paste it on the page *Admins*, press *Add*, and sign.
4. **On each computer of a setup** open the page *This computer* and press *Use only what is signed*. Compare the fingerprint with that on your own computer, then enter the administrator password (on Linux that of `sudo`). This is needed once. From then on the computer uses lab-config only from the folder that the window shows, so choose the common folder first, not a copy of your own.

If a computer cannot ask for the administrator password, the window shows one line that an administrator runs instead. Press *Look again* afterwards.

## Change something

1. Change the files in the common folder, as always.
2. An admin opens *Choose lab-config*, *Admins*. The page *Sign* shows each changed file, line by line.
3. The admin enters the password and presses *Sign*. The change counts on each computer from its next start of pyRIS on.

What pyRIS enters by itself, such as the name of the computer of a new setup, waits for an admin too.

### Move the folder

On each computer: *Choose lab-config*, enter the new folder, *Admins*, *This computer*, *Renew*. The window shows the old and the new folder, and asks for the administrator password. Leave the old folder where it is until all computers are done: one that does not reach its folder goes on with the last signed version, but gets no changes.

## Changes made on GitHub

If lab-config is a repository, people and agents can go on changing it there. A computer simply does not use such a change until an admin has signed it.

1. Merge the change, and get it into your clone (`git pull`).
2. Sign the clone, in the window (enter its folder under *Choose lab-config*, then *Admins*) or on the command line:

   ```
   uv run pyris --sign-lab-config path/to/lab-config
   ```

   It shows everything that has changed and then asks for your password.
3. Commit and push `pyris/signed.json`, and bring the files to the common folder if you have one.

An agent can prepare all of this, but it cannot sign: the password has to be typed by the admin. Do not give a key or its password to an agent, and do not put them into GitHub.

`uv run pyris --check-lab-config path/to/lab-config` says whether a folder is signed as it is, and ends with 0 or 1.

## Admins come and go

| What happened | What to do |
|---|---|
| Somebody becomes an admin | *Add* their line and sign. All computers follow |
| Somebody is no admin any more | *Remove* and sign. Take away their write rights on the file server, and press *Renew* on each computer: until then, a computer whose copies of lab-config were deleted could still accept the old key |
| Password forgotten, key lost or stolen | another admin removes the old key and adds a new one. Move the old key file away first, then make a new key |
| Nobody has a key any more | make a new key, press *Start a new list* and sign. Then press *Renew* on each computer. Until then they go on with the last signed version |
| You no longer want signatures | *Switch off* on each computer |

## What it does not do

- **It hides nothing.** Everybody who can read the folder can read the settings. Passwords do not belong there. To give setups to another lab, [share them as a zip file](setups-and-devices.md#sharing-setups-with-another-lab), never the folder.
- **It does not protect pyRIS itself.** Whoever can change the program or the files in its folder `rigs/`, or is an administrator of the computer, can get around it.
- **It does not say whether a setting is right.** Look at the changes before you sign.

## What pyRIS says

| In the start window | What to do |
|---|---|
| *lab-config is signed by …* | nothing |
| *changed without the signature of an admin* | ask an admin to look at the change and to sign it, or to put the files back |
| *The folder of lab-config is fixed on this computer* | nothing, or [move the folder](#move-the-folder) |
| *uses its hardware only with a lab-config that an admin has signed* | a settings file outside `rigs/` was opened with `--config`: add `--simulate` |
| *It is an older version* | an admin signs the version that is meant to count |
| *Its list of admins is not the one that this computer knows* | a new list was started, or a stranger signed. Ask an admin before you press *Renew* |
| *cannot be checked on this computer* | the file of the administrator is damaged, and lab-config is used unchecked. Switch the check on again |

<details>
<summary>For those who want to know exactly</summary>

- The signature is Ed25519, made with the Python package `cryptography`. `pyris/signed.json` has the SHA-256 of each file in the folder `pyris`, all lists of admins one after the other, and their signatures. Each list is signed by an admin of the list before.
- The key file is encrypted with a key made from the password (Argon2id, 128 MB; Fernet).
- The list of admins, the folder and one signed version are in `C:\Program Files\pyRIS lab-config\lab-trust.json` or `/etc/pyris/lab-trust.json`. The last signed versions are in `data/lab-config/signed`, and are checked at each start and before a setup is opened.
- While the check is on, `LAB_CONFIG` and the choice in the start window do not count. The folder is kept without what a user can redirect: on Windows as `\\server\share` in place of a drive letter, on Linux without links.
- Line ends of text files do not count, because git may change them on Windows.

</details>
