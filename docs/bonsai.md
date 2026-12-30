# Bonsai

Connect a [Bonsai](https://bonsai-rx.org) workflow with pyRIS. Bonsai learns when a recording starts and ends, and gets the traces that you choose. What Bonsai sends becomes a trace in pyRIS, so it can [start](triggers.md) a stimulation, a puff or water. Everything is saved beside the recording.

> **Tried with the network blocks of Bonsai.Osc 2.9.3 on one Linux computer.** Not yet with Bonsai on Windows, between two computers, or with real boards. Look at each trigger with an oscilloscope before an animal is connected.

## Connect them

1. **Setup:** when you [make it](new-setup.md), choose *Bonsai, over the network* at *Exchange with another program* of the [auxiliary recorder](auxiliary-recorder.md). In a rig file written by hand: `hardware: {exchange: bonsai}`.
2. ***Settings, Bonsai*:** *Computers that may connect*. `localhost`, this computer, is preset. Restart pyRIS.
3. **Bonsai:** install the package *Bonsai - OSC Library* (Bonsai.Osc). Open [the example](bonsai-example.bonsai), or add `CreateTcpClient` with the computer of pyRIS as `HostName`, `46721` as `Port` and `NoDelay` on.
4. **Start pyRIS first,** then the workflow. After a restart of pyRIS start the workflow anew, because Bonsai does not connect again by itself.

The line below the settings says when Bonsai is connected. With `--simulate` you can try a workflow without any hardware.

## From Bonsai to pyRIS

| Address | Content | In pyRIS |
|---|---|---|
| `/bonsai/value/<name>` | a number | the trace *Bonsai: name* has this value until the next one comes |
| `/bonsai/event/<name>` | anything, or nothing | the trace *Bonsai: name* has a pulse of 5 for 20 ms, so the usual level of 2 finds it |
| `/bonsai/note` | text | a line in the file |

Enter the names in *Values* and *Events that Bonsai will send*. Then choose the trace in *Given when* or *Starts with* like any other, and arm. Two events of the same name within 20 ms are one pulse; the file has both.

## From pyRIS to Bonsai

`ReceiveMessage` needs the address and the type tag.

| Address | Type tag | Content |
|---|---|---|
| `/pyris/recording/start` | `f` | the start signal came so many seconds ago |
| `/pyris/recording/name` | `is` | stack ID and name of the file, as soon as they are known; again for each further file of a long recording |
| `/pyris/recording/stop` | `f` | the recording has ended, after so many seconds |
| `/pyris/trigger/<name>` | `f` | pyRIS gave this module or behaviour event, so many seconds after the start |
| `/pyris/value/Recorder/<trace>` | `ff` | value of a trace of the auxiliary recorder, and how old it is in seconds |
| `/pyris/value/<source>/<name>` | `ff` | the same for [everything else that is recorded](triggers.md#what-can-be-used), such as `/pyris/value/Imaging/ROI_1_GCaMP` |

- **Which traces:** *Traces that Bonsai gets*, with `;` between the names, or `all`. Nothing is preset.
- **Names:** what an address cannot have, such as a space, becomes `_`.
- **Only the newest value** is sent, at most every 10 ms. A short pulse between two values is not seen in Bonsai. The files of pyRIS have every sample.

## What Bonsai cannot do

- **It cannot start or stop a recording,** set a laser power, move a stage or open a valve by itself. It can only start what *you* have armed for it, within its limits, and only in a recording.
- **No recording waits for Bonsai.** What it does not take in time is left out.
- **Only the named computers can connect.** OSC knows no password, so name only computers that you trust.

## How late

There and back between a workflow and a program on the same Linux computer took 0.5 ms (median of 5000), 95 % within 1.6 ms, the slowest 19 ms. On top come up to 5 ms, as [for all triggers](triggers.md#how-late). For anything that has to be exact, use a wire.

## File

`<recording>_bonsai.csv`: time from the start signal in seconds, `from` or `to` Bonsai, address, and values. The times are those at which a message came or went, by the clock of the program. Values that Bonsai *gets* are not in it, because the recording has them.

## Please cite

**Bonsai**: [Lopes et al. 2015](https://doi.org/10.3389/fninf.2015.00007). More: [Built on](built-on.md).
