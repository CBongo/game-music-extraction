# Songs of Nintendo's SNES driver against the games

`tools/nspc_driver_check.py` plays each song in MAME with the game's own upload routine and sound driver, and matches every note the driver
starts with the output of the Perl extractor, by voice and by address in the song data. It is the counterpart of
[snes-driver-check.md](snes-driver-check.md), which covers Square's games.

The extractors also write `xml/*.json` next to the MIDI files, with what MIDI loses: full note lengths, volume within notes, and which
patterns repeat. `python tools/nspc_scores.py fzero` (or `mario`, `lem`, `gradius3`) turns these into scores with the score writer of the
AKAO extractor. The song data has no time signatures; those in `snes/scores.yaml` were estimated from how the rhythm repeats.
An intro that isn't a whole number of bars gets its odd bar first or last, whichever puts more notes on a beat.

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
- **Instruments:** the owner named the 17 samples that played as piano (2026-12-31). `0C` and `0D` are effects without a clear pitch.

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

## Lemmings (`snes/lem/lemmus.pl`)

Measured 2026-12-27 (`gme-cq9.6`), 28 songs. The game has 45 song numbers, but the last 17 repeat earlier songs. Each song is one pattern,
and has its own samples and instrument table, so the instrument tables in the script go by the sample's address in the ROM.

| | Before | Now |
|---|---|---|
| Notes | 27,858 | 29,293, all match in order |
| Tempo | 2.4% too fast | right |
| Notes with a length off by over 30 ms | many (724 in one song) | 1 |
| Volume and pan | none | right |
| Notes with a loudness off by over a quarter | not comparable | 2 of 29,103 |

Bugs it found (fixed):

- **Missing notes:** subroutines (`EF`) were not followed, and each voice was cut off at the address where the next one starts.
- **Length and velocity:** the two bytes after a duration are percentages of the note's length and a velocity, not the table lookups of other
  versions of the driver. Tempo changes and velocity were not written.
- **Transpose** (`E9`, `EA`) was ignored.
- **Octaves:** 11 samples sound an octave above the written note and 3 two octaves (`0CB088`, `0D9A72`, `0E81E4`).

The driver looks through subroutine calls and returns for a tie (`0F0F`); Mario World's doesn't. For `0E81E4` the check says -19: its only
overtone is at four times the pitch, and the check takes three periods for one. `0FC7DC` has a weaker tone an octave below the written note.
It is left as written.

## Gradius III (`snes/gradius3/g3mus.pl`)

Measured 2026-12-27 (`gme-cq9.5`), 40 songs: 29 from the ROM and 11 inside the driver (`82`-`86`, `A2`-`A7`, mostly sound effects).

| | Before | Now |
|---|---|---|
| Notes | 28 too many in `1A`, 2 missing in `0C` | all 30,543 match in order |
| Tempo | 2.4% too fast | right |
| Notes with a length off by over 30 ms | not measured | 9 in 4 songs, apart from the effects below |
| Volume and pan | none | right |
| Notes with a loudness off by over a quarter | not comparable | 266 of 28,810 |

The driver differs from the others in several ways:

- **Each voice has its own tempo** (`E7`, kept in `$D1`). The voices of a song nearly always agree. In `1A` (Death) they slow down at different
  moments, so the script counts time for each voice.
- **Repeats that change:** `E5` starts a repeat, and `E6 count volume pitch` adds to the volume and pitch (in 1/16 semitones) on each pass
  (`0B9B`). We round the pitch to semitones.
- **Held notes:** the length ratio is a table value plus 1, in 8 bits. The highest, `FF`, becomes 0, and then the driver never releases the
  note (`0A44`). It sounds until the next one, even through rests.
- **Drums** take a fixed amount off the volume of both sides (`0598`, `0E21`), and set the pan if the voice asks for it (`E1 FF`).

Bugs it found (fixed): the above, and

- **Decompression:** a copy from before the start of the data gives zeros in the game. The script took bytes from the end instead, which gave
  the extra notes in `1A`.
- **Octaves:** samples `02`, `0E`, `05`, `10` and `13` sound one or two octaves from the written note.

The remaining loudness differences are notes that swell or fade while they sound, and effects. Songs `84`, `86` and `A4`-`A7` are effects at
tempo 123, too fast for the sound processor: one pass of the driver takes up to 26 ms instead of 4, so the game plays them slower than written.
`83` also lags a little. In `0A`, two long notes end 0.1 s later in the game; the cause is unknown.

Sample `11` (`0A`, `24`) sounds a fifth above the written note. The harmony doesn't show which of the two is meant, so it is left as written.
Sample `04` (choir) has overtones of a tone an octave lower, and is left as written too.

Neither check covers vibrato, tremolo, slides, or which instrument a sample is.
