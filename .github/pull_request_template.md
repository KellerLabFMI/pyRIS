## What changes

Closes #

## For whom

See "For our lab or for everybody" in CLAUDE.md.

- [ ] What only concerns setups of the Keller lab is in `keller-lab-setups/`, and nothing private is in this pull request
- [ ] What other labs could use is in the program, without anything specific to our lab
- [ ] No function was taken away because our lab does not use it: it is a setting instead

Removed for everybody (what, and why; "nothing" if so):

## Tests

No merge before all of this is true (CLAUDE.md, "Working in parallel"):

- [ ] The whole suite passed on a Windows PC on the last commit (GitHub runs it again, with the present `master`, at the merge)
- [ ] `tools/performance.py`: nothing is much slower than `master`, or a person has reviewed it
- [ ] For a change of the GUI: `tools/screenshots.py` ran to its end, and the pictures were looked at

Not tested (hardware, FPGA bitfiles, ...):
