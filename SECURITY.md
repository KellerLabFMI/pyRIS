# Security of pyRIS

## Reporting a problem

Found something that could let somebody harm a computer, its data or the hardware of a setup? Please report it privately, not in an issue:

**[Report a vulnerability](https://github.com/KellerLabFMI/pyRIS/security/advisories/new)** (you need a GitHub account)

Only you and the maintainers of pyRIS can read the report. Say what can happen, how to make it happen, and which version of pyRIS you have.
*Report…* inside pyRIS is for ordinary errors: what it sends is an issue that everybody can read.

Only the newest `master` is corrected, so keep pyRIS up to date.

## When a problem is made public

| Situation | What we do |
|---|---|
| A weakness, and no sign that anybody uses it | We correct it first. Then we publish what it was, who is affected and which version is safe, as an [advisory](https://github.com/KellerLabFMI/pyRIS/security/advisories) |
| Somebody already uses it, it is already publicly known, or data, animals or hardware are in danger now | We warn at once, also without a correction: who is affected and what to do until there is one, such as unplugging a network cable or not using a function. How the attack works comes later |

## What is checked

| What | When | By |
|---|---|---|
| the code of pyRIS and its workflows | at every change, and once a week | GitHub (CodeQL) |
| the packages that pyRIS installs | whenever a new vulnerability becomes known | GitHub (Dependabot) |
| passwords and tokens in the repository | at every push | GitHub (secret scanning) |

What is found in `master` is seen by the maintainers alone.
What is found in a change that is still a pull request can be read there by everybody.
