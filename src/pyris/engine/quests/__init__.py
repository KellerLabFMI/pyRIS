"""Quests: short games in which people label images, and networks that learn from it.

  files     an image that is asked about, and the answers of each person, as files in a folder that all setups share
  play      one image while somebody answers it
  turns     which image comes next, so that every setup gets its share
  making    new questions from recordings, in a process of its own
  sources   where the finished recordings of all setups are
  networks  what was trained with the answers, and when the next training is due
  desk      all of this behind the page: threads and processes, so that nothing waits in the window

Raw data and control signals come first, always. While anything is recorded on this computer, or a loop with the animal is closed
(helpers.recording()), nothing of this happens: the threads rest, and the process that makes questions is ended at once.
Recordings are only read.
"""
