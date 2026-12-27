# NI cards

What each model of NI card can do, for the models that the setups use. Which card is in which computer, and what is still to be looked up there, is in the lab's private
[lab-config](https://github.com/KellerLabFMI/lab-config), `pyris/ni-cards.md`.

From NI's data sheets, for the models that are known so far. Rates are for the card alone, without what the computer or a USB cable takes away.

| | PXIe-6363, PCIe-6363 | PCIe-6321 | USB-6211 | USB-6001 | USB-6009 | PCIe-6738 |
|---|---|---|---|---|---|---|
| Analog inputs, single-ended / differential | 32 / 16 | 16 / 8 | 16 / 8 | 8 / 4 | 8 / 4 | none |
| Highest input rate, one channel | 2 MS/s | 250 kS/s | 250 kS/s | 20 kS/s | 48 kS/s | |
| Highest input rate, all channels together | 1 MS/s | 250 kS/s | 250 kS/s | 20 kS/s | 48 kS/s | |
| Analog outputs | 4 | 2 | 2 | 2 | 2, 0 to 5 V | 32 |
| Highest output rate, one channel | 2.86 MS/s | 900 kS/s | 250 kS/s | 5 kS/s | 150 per second, by software | 1 MS/s |
| Highest output rate for each, all channels | 1.25 MS/s | 840 kS/s | 250 kS/s | 5 kS/s | 150 per second, by software | 350 kS/s |
| Digital lines, all | 48 | 24 | 4 inputs, 4 outputs | 13 | 12 | 10 |
| Of these from a hardware clock | port0/line0 to 31, 10 MHz | port0/line0 to 7, 1 MHz | none, by software only | none, by software only | none, by software only | port0/line0 and 1, 10 MHz |
| Counters | 4 | 4 | 2 | 1, counts edges only | 1, counts edges only | 4 |
| Data sheet | [NI, PXIe](https://ni.com/docs/en-US/bundle/pxie-6363-specs), [NI, PCIe](https://www.ni.com/docs/en-US/bundle/pcie-6363-specs/page/specs.html) | [NI, copy](https://apexwaves.com/pdf/manuals/781044-01/PCIe-6321-Specifications.pdf) | [NI](https://www.ni.com/docs/en-US/bundle/usb-6211-specs/page/specs.html) | [NI](https://download.ni.com/support/manuals/374369a_0112.pdf) | [NI, copy](https://people.ece.cornell.edu/land/courses/ece5030/labs/s2014/NI6008manual.pdf) | [NI](https://ni.com/docs/en-US/bundle/pcie-6738-specs/page/specs.html) |

With several inputs the rate of each is the rate for all channels together divided by their number: 10 inputs of a PXIe-6363 give 100 kS/s each, of a PCIe-6321 25 kS/s,
and the 7 inputs of the recorder on a USB-6001 2.8 kS/s.
