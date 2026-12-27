"""The settings of every program about giving what it records to other computers. The auxiliary recorder has "from" as well: see auxrec/settings.py."""

SHARE = {
    "give": False,  # True: a computer of the network that asks gets the newest values. It can change nothing here
    "port": 46711,  # the same on all computers; each program takes the first free one of three
}
