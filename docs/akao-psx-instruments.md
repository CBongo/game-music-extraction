# PSX AKAO instruments: what plays a note, and how to name it

Applies to Final Fantasy VIII, Final Fantasy IX and Chrono Cross (CC).

## From note to sample

- The song header gives a sample set at `+0x14`. Samples are numbered within the set; numbers it
  doesn't cover come from common sets that stay loaded (IDs below 10). Every song's set is on disc 1.
- Set 0 fills every number it covers with one tiny placeholder sample. The other common sets replace parts of it
  (FF8: set 5, samples 32-63), so look in set 0 last. Until this was fixed on 2026-12-25, those FF8 samples were
  looked up wrongly.
- `A1 nn` selects sample `nn` directly.
- `FE14 nn` selects a key split instrument from the table at `+0x30` (offset relative to that field):
  16 pointers, relative to `+0x20` of the table, to 8-byte regions `sample, lowest key, highest key, ...`,
  ended by a zero word. Every key plays something: going up, the driver takes the first region whose highest key reaches the note, or the last
  region; going down, the last one whose lowest key does (FF8 `8001B42C`, CC `80053078`). The extractor always looks from below.
- Drum mode (`FE04`) uses the table at `+0x34` (also relative): 8 bytes per key, starting with the sample
  and the key at which to play it. A patch change ends drum mode, except in FF7 (`docs/akao-psx-opcodes.md`).
- Both kinds of entry change the sample's envelope. Drum bytes 2-5 (key split: 3-6) are attack rate, sustain rate, sustain mode
  (3, 5 or 7 set the top bits of the ADSR2 register to `4000`, `8000` or `C000`) and release rate. The decay, the sustain level, and whether attack
  and release are exponential come from the sample. Next is the volume, and a drum's last byte is pan, with bit 7 for reverb.
  Drum routines: FF8 `8001B820`, FF9 `8005E170`, CC `80053430`. Key splits: `8001B42C`, `8005DD7C`, `80053078` (`gme-8lo.6.2.9`).
- A sample plays at `44100 Hz x tune x 2^((key - unity key) / 12)`. Pitches measured from clips made this
  way land on whole semitones.

`AKAONewStyle._find_sample()` does this lookup.

## Naming the samples

The games don't say what the samples are, and nearly every song has its own set: the three games play 2,894
melodic samples, which form 1,079 instruments (counting key splits as one). 100 instruments cover 55% of
the notes. Names therefore come from listening. `tools/psx_instrument_page.py` makes
a page that plays each instrument three ways with the game's own samples: one note, its voice alone, and the passage with the band. A listener found that
more useful than a single note. `akao/label_instruments.py` writes the names chosen there to `akao/*_instruments.yaml`. One answer applies wherever the same sample data occurs. Unnamed melodic
instruments play as piano, and unnamed drums keep the game's own key. FF8 and FF9 drum keys mostly follow
General MIDI; Chrono Cross's often don't.

The first three songs were named on 2026-12-27: FF8 "Force Your Way", FF9 "Battle 1" and Chrono Cross "Fates - Gods of Destiny". The strings of
"Force Your Way" are in FF8's common set, and 42 songs use them. Songs refer to common samples by number, and in FF9 a song's own set can replace
them, so `label_instruments.py` writes such names under the set of each song. It also names the rest of a key split instrument. If one drum sample plays
several of the game's keys (closed and open hi-hat, or several toms), leave it out of the labels: the keys say more.

Which songs to name next: `psx_instrument_page.py --next 4` picks the song whose unnamed instruments play the most notes in the whole game, takes them as
named, and picks again. That beats the largest number of unknown instruments, because many are used in one song only. Share of the melodic
notes with a name, for about as many clips (2026-12-27):

| Game | Before | Most unknown instruments | Most notes of unknown instruments |
|---|---|---|---|
| FF8 | 30% | 36% (36 clips) | 48% (32 clips) |
| FF9, four discs | 1% | 7% (36 clips) | 16% (31 clips) |
| CC | 2% | 15% (45 clips) | 23% (41 clips) |

The drums of Chrono Cross "Fates - Gods of Destiny" were named from their pitch, length and pattern after a listener heard wrong ones (`gme-9rr.45`):
two layers of a 50 Hz bass drum that always play together, two 75 Hz toms trading fills, and hand drums from 240 to 850 Hz.

`tools/akao_drums.py` named the clearest drums of the other Chrono Cross songs the same way (`gme-9rr.46`, 2026-12-27): 46 samples in 27 songs.
Its rules only speak up for clear cases. `--check` compares them with the drum keys of FF8 and FF9:

| Kind | What tells it apart | FF8 and FF9 samples on a fitting key | The others |
|---|---|---|---|
| bass drum | nearly all below 150 Hz, gone within 0.25 s | 15 of 18 | on whistle, snare and timbale, at 27-69 Hz |
| tom | clear pitch from 60 to 170 Hz, rings longer | 13 of 14 | on key 87, which General MIDI doesn't have |
| closed hi-hat | nearly all above 6 kHz, starts at once, over in 0.12 s | 6 of 7 | on conga, at 16 kHz |
| shaker | the same, but swells for 6 ms or more | 2 of 5 | on tom, crash and closed hi-hat; the last may be right |

Shakers are the least certain. They are written as maracas (70), because General MIDI has no plain shaker. In Chrono Cross most of them are on
keys 84-92, which General MIDI doesn't define. Not named: snares, cymbals, open hi-hats, hand drums, and two very short ticks on key 40 (songs `0F`, `22`, `26`, `3C`).

Tried on 2026-12-25 and rejected, because wrong names are worse than none. A smaller CLAP model does much better, though not well
enough to name samples without a listener (`docs/instrument-models.md`):

| Method | Test | Result |
|---|---|---|
| CLAP audio model (`laion/larger_clap_music`), nearest General MIDI render | 81 FF4/FF6 samples with names in the YAML files | right family for 8 of 53 melodic samples; drum or melodic right for 74 of 81 |
| The same model with text prompts | same | right family for 4 of 81 |
| Nearest neighbours on CLAP and spectral features, for drums | trained on FF8, tested on FF9, and the reverse | broad drum type right for 55% and 50% |

## Octaves

Measured pitch against the written note, for all melodic samples, as a share of the notes played
(`tools/akao_octaves.py`, 2026-12-25):

| Sounds | FF8 | FF9 | CC |
|---|---|---|---|
| as written | 77% | 87% | 54% |
| an octave lower | 9% | 9% | 30% |
| an octave higher | 3% | 0.5% | 6% |
| something else | 6% | 3% | 7% |
| no clear pitch | 5% | 0.4% | 3% |

Measuring other parts of the sound moves the octave-low share by up to 2 points. "Something else" is
two octaves off, or an odd interval that may be a wrong measurement. `--list -12` lists the
samples that sound an octave low, with the songs that use them.

Scores and MIDI files show the octave that sounds. `akao/*_octaves.yaml`, written by `tools/akao_octaves.py --write`, lists
the samples to move: 39 in FF7, 78 in FF8, 131 in FF9 and 328 in CC (2026-12-26). The `.ir` files keep the game's key. Not moved:

- samples two or three octaves off, unless the loop is a single wave, whose length gives the pitch exactly, or the sample sounds lower and a
  listener has named it a bass or a melodic tom (the basses of "Fates" and FF9 "Battle 1"). Most of the others
  rest on one song each, and some would put a part where nobody could play it
- samples whose low octave is weak (an organ with a quiet low pipe, a guitar chord), and moves out of the range E1 to C7

FF7 has no unity keys. `INSTR.DAT` holds 64 bytes per instrument: start, loop, ADSR and the pitch registers of 12 notes, which are
those of key 72. The driver shifts them by the octave (`8003145C`-`800314A0`), as vgmtrans does. "One-Winged Angel" loads
`INSTR2` over instruments 53-58. By notes played, 41% sound as written, 25% an octave higher, 4% two octaves higher, 5% an
octave lower and 3% two octaves lower. 21% have no clear pitch, nearly all of them drums and effects played outside the drum
kit. In all 94 songs, 38% of the melodic notes moved.

## Voices that double another voice

29 voices in 8 FF8 songs only set themselves up and then jump (`FE06`) into another voice's data. There are two kinds:

- **Chorus** (`0F`, `10`, `18`, `43`, `4E`; 16 voices): the same instrument, detuned with `D8`, up to 4 ticks late, on
  the other side of the stereo field.
- **Stereo instruments** (`14`, `2C`, `31`; 13 voices): hard left and hard right at the same time, with two key split
  instruments whose samples match in range, tuning and size but not in sound.

MIDI files don't write out the second voice. The first one is panned to the middle of the two, and gets full chorus
(CC 93 = 127) if it is the first kind. Its volume is not raised for the missing voice. Scores show one voice.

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
