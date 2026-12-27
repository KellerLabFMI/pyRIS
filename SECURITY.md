# Security of pyRIS

## Reporting a problem

Found something that could let somebody harm a computer, its data or the hardware of a setup? Please report it privately, not in an issue:

**[Report a vulnerability](https://github.com/KellerLabFMI/pyRIS/security/advisories/new)** (you need a GitHub account)

Only you and the maintainers of pyRIS can read the report. Say what can happen, how to make it happen, and which version of pyRIS you have.
*Report…* inside pyRIS is for ordinary errors: what it sends is an issue that everybody can read.

The problem is published here once a corrected version is out. Only the newest `master` is corrected, so keep pyRIS up to date.

## What is checked

| What | When | By |
|---|---|---|
| the code of pyRIS and its workflows | every night, and at every change | CodeQL ([workflow](.github/workflows/security.yml), [last night that finished](https://github.com/KellerLabFMI/pyRIS/blob/coverage/security.md)) |
| the packages that pyRIS installs | whenever a new vulnerability becomes known | GitHub (Dependabot) |
| passwords and tokens in the repository | at every push | GitHub (secret scanning) |

The badge in the README says only that the nightly check ran, never what it found. What is found in `master` is seen by the maintainers alone.
What is found in a change that is still a pull request can be read there by everybody.
