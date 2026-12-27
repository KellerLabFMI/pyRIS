# Bonsai

pyRIS can work together with [Bonsai](https://bonsai-rx.org): Bonsai gets the start and stop of each recording, the triggers, and the newest values of traces that you choose. What Bonsai sends
becomes a trace in pyRIS, so it can start a stimulation, an air puff or an [event of your own](triggers.md#behaviour-events). All of it is saved beside the recording.

It is part of the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder), and only of setups that ask for it. No setup in this repository has it.

> **Tried with the network blocks of Bonsai.Osc 2.9.3 on one Linux computer, without Bonsai's window.** Not yet with Bonsai on Windows, nor between two computers, nor with real boards. Look at each
> trigger with an oscilloscope before an animal is connected.

## Switch it on

1. **Setup:** in the window for a new setup choose *Bonsai, over the network* at *Exchange with another program* of the auxiliary recorder. In a rig file written by hand this is `hardware: {exchange: bonsai}`.
2. ***Settings, Bonsai*:** *Computers that may connect*. `localhost` stands for this computer and is preset. Restart pyRIS.
3. **Bonsai:** install the package *Bonsai - OSC Library* (Bonsai.Osc). Open [the example](bonsai-example.bonsai), or add `CreateTcpClient` with the computer of pyRIS as `HostName`, `46721` as `Port` and `NoDelay` on.
4. **Start pyRIS first,** then the workflow. The line below the settings says when Bonsai is connected. The block of Bonsai does not connect again by itself: after a restart of pyRIS start the workflow anew.

It also works with simulated devices (`--simulate`), so that you can try a workflow without any hardware.

## What Bonsai gets

`ReceiveMessage` needs the address and the type tag.

| Address | Type tag | Content |
|---|---|---|
| `/pyris/recording/start` | `f` | the start trigger came so many seconds ago |
| `/pyris/recording/name` | `is` | stack ID and name of the file, as soon as they are known; again for each further file of a long recording |
| `/pyris/recording/stop` | `f` | the recording has ended, after so many seconds |
| `/pyris/trigger/<name>` | `f` | pyRIS gave this module or behaviour event, so many seconds after the start |
| `/pyris/value/Recorder/<trace>` | `ff` | value of a trace of the auxiliary recorder, and how old it is in seconds |
| `/pyris/value/<source>/<name>` | `ff` | the same for [everything else that is recorded](triggers.md#what-can-be-used), such as `/pyris/value/Imaging/ROI_1_GCaMP` |

- **Which traces:** *Traces that Bonsai gets*, with `;` between the names, or `all`. Nothing is preset.
- **Names:** what an address cannot have, such as a space, becomes `_`.
- **Only the newest value** is sent, at most every 10 ms (can be set). A short pulse between two values is not seen in Bonsai. The files of pyRIS have every sample.

## What Bonsai can send

| Address | Content | In pyRIS |
|---|---|---|
| `/bonsai/value/<name>` | a number | the trace *Bonsai: name* has this value until the next one comes |
| `/bonsai/event/<name>` | anything, or nothing | the trace *Bonsai: name* has a pulse of 5 for 20 ms, so the usual level of 2 finds it |
| `/bonsai/note` | text | a line in the file |

Choose the trace in *Given when* or *Starts with* like any other, and arm. Enter the names in *Values* and *Events that Bonsai will send*, then you can choose them before Bonsai is open; otherwise they are in
the list once the first one has come. Two events of the same name within 20 ms are one pulse; the file has both.

## What it cannot do

- **Bonsai cannot start or stop a recording,** set a laser power, move a stage or open a valve by itself. It can only start what you have armed for it, with the limits of that module or event, and only in a recording.
- **No recording waits for Bonsai.** What it does not take in time is left out. If it sends more than 2000 messages in a second, it has to wait itself.
- **Only the named computers can connect.** OSC knows no password, so name only computers that you trust, in a network of the lab. If only `localhost` is named, no other computer can reach the port at all.
- **If the connection is lost,** a message says so, and no trigger comes from there.

## How late

Between a Bonsai workflow and a program on the same Linux computer, there and back took 0.5 ms (median of 5000), 95 % within 1.6 ms, the slowest 19 ms. On top come up to 5 ms until the recorder looks at the
next samples, as [for all triggers](triggers.md#how-late). For anything that has to be exact, use a wire: the times in the file are those at which a message came or went, by the clock of the program.

## File

`<recording>_bonsai.csv`: time from the start trigger in seconds, `from` or `to` Bonsai, address, and values. There is no file if there was no message. Values of the traces that Bonsai *gets* are not in it, because the
recording has them.
