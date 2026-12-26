"""What starts a stimulation or a behaviour event during a recording: a trace of the auxiliary recorder, or a script that a user has written.

    settings.py   what can be set for a trigger, and what is missing
    finders.py    finds the moment in the inputs, block by block
    script.py     a user's script, in a process of its own
    watch.py      one trigger that is waited for, with its limits
    link.py       the traces of a recorder on another computer

It is all told in docs/triggers.md. The module of the Stim page is engine/auxrec/stim.py, the behaviour events are engine/events/.
"""
