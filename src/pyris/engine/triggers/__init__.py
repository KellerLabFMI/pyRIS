"""What starts a stimulation or a behaviour event during a recording: a trace of the auxiliary recorder, a value of another source, or a script that a user has written.

    settings.py   what can be set for a trigger, and what is missing
    finders.py    finds the moment in the inputs, block by block
    script.py     a user's script, in a process of its own
    watch.py      one trigger that is waited for, with its limits
    live.py       the newest values of everything else that is recorded, beside the traces
    quick.py      straight from the process of a device, past the window
    sources.py    which values each kind of engine has
    link.py       the data of other computers
    share.py      the settings for that

It is all told in docs/triggers.md. The module of the Stim page is engine/auxrec/stim.py, the behaviour events are engine/events/.
"""
