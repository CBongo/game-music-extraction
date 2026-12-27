# Songs of Nintendo's SNES driver against the games

`tools/nspc_driver_check.py` plays each song in MAME with the game's own upload routine and sound driver, and matches every note the driver
starts with the output of the Perl extractor, by voice and by address in the song data. It is the counterpart of
[snes-driver-check.md](snes-driver-check.md), which covers Square's games.

## F-Zero (`snes/fzero/fzmus.pl`)

Measured 2026-12-26 (`gme-cq9.1`), 16 songs. `00` stops the music, and `06` plays the song of the current track, whose number is at `$07FE`.

| | Before | Now |
|---|---|---|
| Notes that match, in order | all | all |
| Tempo | 2.4% too fast | right |
| Songs with note lengths off by over 30 ms | 15 | 0 |
| Pan | left and right swapped | right |
| Notes with a loudness off by over a quarter | not comparable | 28 of 13,400 |

The 28 notes swell or fade while they sound: the check compares our level at the start with the driver's loudest. The songs are compared up to
where our output stops, which is after one pass; the driver then goes back to the start or to a later pattern.

Bugs it found (fixed):

- **Lengths:** `$dur[v]` without the `$` read the length of voice 0 for every voice.
- **Tempo:** timer 0 runs at 2 ms (`0821`), and a tick takes 256 / tempo periods.
- **Pan:** 0 is right and 20 is left. The right side reads the table (`116E`) from the other end (`0FBF`).
- **Fades:** they move once per tick, starting in the tick of the command (`0C10`), not every second tick. A new pattern ends the
  volume and pan fades of the voices (`0B86`).
- **Master volume:** it applies to all voices, not only to the one with the command.
- **Ties:** the note ends with the length ratio of the tie, not at its full length. The end of the song releases all notes (`0AFD`).
- **Transpose:** the operands of `E9` and `EA` are signed.
- **Drum samples played as instruments** (`0D`, `10`, `11`) gave program numbers above 127. They are drum notes now.
- **Drum volume:** the volume commands were lost, because drums are on another channel. It is in the velocity now.
- **Sample `21`** sounds an octave above the written note. All others with a clear pitch sound as written.

Song `11` has a wind sound on voices 3 and 4 that is part of the driver (`0A40`), not of the song. It isn't extracted.

Not covered: vibrato, tremolo, slides, echo, and which instrument a sample is.
