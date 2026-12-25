# PSX AKAO instruments: what plays a note, and how to name it

Applies to Final Fantasy VIII, Final Fantasy IX and Chrono Cross (CC).

## From note to sample

- The song header gives a sample set at `+0x14`. Samples are numbered within the set; numbers it
  doesn't cover come from common sets that stay loaded (IDs below 10). Every song's set is on disc 1.
- Set 0 fills every number it covers with one tiny placeholder sample. The other common sets replace parts of it
  (FF8: set 5, samples 32-63), so look in set 0 last. Until this was fixed on 2026-12-25, those FF8 samples were
  looked up wrongly. The FF8 figures below are older than that.
- `A1 nn` selects sample `nn` directly.
- `FE14 nn` selects a key split instrument from the table at `+0x30` (offset relative to that field):
  16 pointers, relative to `+0x20` of the table, to 8-byte regions `sample, lowest key, highest key, ...`,
  ended by a zero word.
- Drum mode (`FE04`) uses the table at `+0x34` (also relative): 8 bytes per key, starting with the sample
  and the key at which to play it.
- A sample plays at `44100 Hz x tune x 2^((key - unity key) / 12)`. Pitches measured from clips made this
  way land on whole semitones.

`AKAONewStyle._find_sample()` does this lookup.

## Naming the samples

The games don't say what the samples are, and nearly every song has its own set: the three games play 2,894
melodic samples, which form 1,079 instruments (counting key splits as one). 100 instruments cover 55% of
the notes. Names therefore come from listening, with `akao/label_instruments.py`, and are kept in
`akao/*_instruments.yaml`. One answer applies wherever the same sample data occurs. Unnamed melodic
instruments play as piano, and unnamed drums keep the game's own key. FF8 and FF9 drum keys mostly follow
General MIDI; Chrono Cross's often don't.

Tried on 2026-12-25 and rejected, because wrong names are worse than none:

| Method | Test | Result |
|---|---|---|
| CLAP audio model (`laion/larger_clap_music`), nearest General MIDI render | 81 FF4/FF6 samples with names in the YAML files | right family for 8 of 53 melodic samples; drum or melodic right for 74 of 81 |
| The same model with text prompts | same | right family for 4 of 81 |
| Nearest neighbours on CLAP and spectral features, for drums | trained on FF8, tested on FF9, and the reverse | broad drum type right for 55% and 50% |

## Octaves

Measured pitch against the written note, for the 350 most used melodic samples of each game, by notes
played: it sounds as written for 79% (FF8), 86% (FF9) and 53% (CC), and an octave lower for 6%, 12% and
32%. Scores and MIDI files show the game's key, so many CC parts are written an octave above
what sounds. This is not corrected yet.

## Muted voices

Some songs have voices that are muted for the whole song with `A3 00`: FF9 `5F` Ruins of Madain Sari (6 voices),
`21` Qu's Marsh (2), `20` Ice Caverns, `68` Moogle's Theme (its only voice, so its score is empty), and FF8 `34` My
Mind (2), `1F`, `24`, `25`, `4D` and `4E`. The game doesn't turn them up later. In the FF9 driver a voice's level is
expression times track volume (`80057D98`, `80058130`), and the direct writes to the track volume (`+0xB2`) are
voice setup (`80059554`), `A3`, `FE12` and its fade (`80057A48`). None of these songs has `FE12` or a conditional
jump. FF8 wasn't traced. MIDI files and scores leave these notes out; the disassembly and `.ir` files have them.

## Voices with uneven loops

The extra time is in the data, and the drivers play it:

- FF9 `1C`: voices 4 and 5 end with one more bar of rest than the other voices, so they come in a bar
  late on the second pass and slip further each time. The score is written out without repeat signs.
- FF8 `4C`: the odd voice jumps over all its notes and stays silent. Silent voices no longer affect the
  song length.
- The CC ambience songs `14`, `15` and `28` loop unevenly by design.
