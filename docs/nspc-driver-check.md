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

## Super Mario World (`snes/mario/mariomus.pl`)

Measured 2026-12-27 (`gme-cq9.3`), 42 songs in three banks: `A` (map), `B` (levels) and `C` (credits). Song `n` of a bank is requested with
`n + 1` on port 2. In bank C, songs `00`-`07` are the same as `08`-`0B`, so only those four are extracted.

| | Before | Now |
|---|---|---|
| Songs extracted | 37 | 42 |
| Notes that match, in order | all but the last tick of some patterns | all 28,696 |
| Tempo | 3% too slow to 1.5% too fast, more after a tempo fade | right |
| Notes with a length off by over 30 ms | 10,455 in 36 songs | 22 in 9 songs |
| Pan | left and right swapped | right |
| Notes with a loudness off by over a quarter | not comparable | 81 of 27,523 |

It had the same bugs as F-Zero's extractor, and these (fixed):

- **Missing songs:** the credits bank (`$03E400`, loaded at `$8159`), and `B1C`, a short lead-in to the Bowser theme.
- **Tempo:** the driver adds the tempo with the carry still set from the command dispatch (`0E14`), so it is 1 higher than in the song data.
- **End of a pattern:** the first voice that ends starts the next pattern at once. Notes that other voices began in that tick are never heard,
  and notes that were cut off sound on until their voice has another note or rest. Unlike in F-Zero, fades go on.
- **Global transpose** (`E4`) was ignored, and `C8`-`CF` are rests.
- **Voices without an instrument command** play instrument 0.
- **Flute (`00`) and marimba (`03`)** sound an octave above the written note.

The rest of the length differences are ties into the repeat of the song, which we don't write, and the start of `B07`. There the driver itself
is late by up to 0.3 s: vibrato on eight voices is more than the sound processor can do in time.

Things to know:

- **Yoshi's bongos** are voice 5 of `B00`, `B01`, `B02` and `B05`. The driver mutes them unless the game sends 2 on port 1 (`0BC0`). We always
  write them, and the check turns them on.
- **Piano (sample `0A`)**, only in `B00`: the sample sounds 5 semitones below the note in the song data (4.8, measured in the recorded sound too).
  We write what sounds, so the song is in C, not in F.
- **Samples `02` and `10`** have overtones that aren't multiples of the pitch, so the check gives an odd offset. Their written notes fit the
  harmony of the other voices. **`11`** is a power chord, which the check hears an octave low.

Not covered: vibrato, tremolo, slides, echo, and which instrument a sample is.
