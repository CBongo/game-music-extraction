# Music format of Final Fantasy X (PS2)

Square's own format for the PlayStation 2, not AKAO: a sequence (BGM) and a bank of samples (WD). Kingdom Hearts and other Square games of the time use it too.
`ffxmus.py` reads it. vgmtrans has it as `SquarePS2`.

The source is the driver, `ffxpatch.irx` in the rip's `ffx.psf2lib`. `tools/irx_to_exe.py` turns it into a file for `tools/psx_dis.py`; the addresses below are those of
the result with its default base. The table of the events' handlers is at `80027500`. Nothing was compared with the running game.

Checked on 2026-12-31: the start, end, key and program of all 147,160 notes in the rip's 93 songs are the same in vgmtrans' MIDI files.

## Songs

The rip has a file for each song, with `music/data/musicNNN.bgm` and `wave/waveNNNN.wd`. A song's bank has its own number. 17 files play one or two recordings, such as the
Hymn of the Fayth and The Prelude; they have nothing to write down. `123a` and `123b` are the same song. The rip lacks "Good Night" and the streamed songs.

**The disc** has all 92 sequences and banks of the rip, byte for byte apart from bytes 10-1F of the BGM header, and 14 more sequences. Each file starts at a sector, uncompressed;
the songs are at `2F122800` in the US image and the banks from `28156000`. `ffxmus.py IMAGE` writes the six that are worth it (`disc` in `songs.yaml`):

| Sequence | |
|---|---|
| 18 | "Hopeless Desire" (`112`) with one more voice |
| 70, 71 | `ffx144` without its loop, with another voice. The two have the same notes |
| 80 | In no other song: 99 beats in 3/4 with five voices. It has no bank on the disc, so its instruments and octaves aren't known |
| 122 | A drum pattern of 68 beats, in no other song. Its second program isn't in the bank |
| 166 | "Attack" (`314`) without 86 of its beats |
| 175 | Nearly "Start" (`312`), without its loop |
| 52, 55, 127 | "Jecht's Theme" (`302`) but for one note, "Normal Battle" (`109`), and that without its first drums. 52 and 127 have no bank. Not written |
| 47, 143, 149, 157 | One note: recordings |

Whether the game plays any of them isn't known.

## BGM

| Offset | Size | |
|---|---|---|
| 00 | 4 | `BGM ` |
| 04 | 2 | Number of the song |
| 06 | 2 | Number of the bank |
| 08 | 1 | Tracks |
| 0A | 2 | Reverb depth, 0 for none given |
| 0C | 1 | Tempo in quarter notes per minute |
| 0E | 2 | Ticks per quarter note, always 48 |
| 10 | 4 | Size of the file |
| 20 | | The tracks: size (4 bytes), then events |

Each event has the time since the last one before it, as in a MIDI file. The first track has only tempo and metre.

## Events

"Songs" is how many use it. The driver knows more events than these; `EVENTS` in `ffxmus.py` has all with their operands.

| Code | Operands | Songs | |
|---|---|---|---|
| 00 | | 93 | End of the track |
| 02 | | 84 | Loop start. On the second track, the driver saves the place of every track; on others it does nothing |
| 03 | | 80 | Loop end, on any track: all tracks go back to the saved place |
| 08 | bpm | 93 | Tempo |
| 0A | depth | 90 | Reverb depth |
| 0C | beats, beat type | 93 | Metre, such as `06 08`. The driver ignores it |
| 0D | number | 11 | Scale: a table of 12 offsets for the keys of an octave. Used only after the game turns it on |
| 10 | | 75 | Note with the last key and velocity |
| 11 | key, velocity | 93 | Note |
| 12 | key | 77 | Note with the last velocity |
| 13 | velocity | 68 | Note with the last key |
| 18 | | 91 | Note off, last key |
| 1A | key | 76 | Note off. It also sets the last key |
| 20 | program | 93 | |
| 22, 24 | value | 78, 36 | Volume, expression |
| 26 | value | 86 | Pan, 64 is the centre |
| 28 | time (variable length) | 1 | Portamento: the pitch slides from the last note |
| 29 | | 1 | Portamento off |
| 31, 34, 35 | value | 5, 4, 12 | Attack, sustain rate, release, instead of the sample's |
| 3C | 7F or 0 | 2 | Sustain pedal |
| 3E | 0 or other | 2 | Takes voices from another group of the sound chip |
| 40 | depth, speed, shape | 8 | Vibrato. 41 turns it off, 47 sets its delay |
| 48 | depth, speed, shape | 2 | Tremolo |
| 50 | depth, speed, shape | 6 | Moves the pan to and fro |
| 5C | low, high 7 bits | 35 | Pitch bend, 0x2000 is the middle |
| 5D | semitones | 29 | Range of the bend, 2 at first |
| 60, 61 | | 77, 18 | Reverb on, off |
| 7F | | 23 | Nothing |

An opcode that isn't in the table ends the track.

**Volume.** Velocity, sample volume, volume, expression and song volume are multiplied. The sound chip's volume is linear, so a MIDI value is the square root (`linear_to_midi()`).

**Timing.** Most songs are exact, but not as written: notes are let go a little early (40 of 48 ticks), strings of a chord start 2 ticks apart, and some voices are a few ticks late or early throughout. `tools/midi_scores.py` evens that out in the scores (`early_releases`). Some songs were played live, not entered in steps, such as the piano of "In Zanarkand". Their tempo events are steady, but few notes keep to them, and a pause moves all later notes off the barlines. `follow_beat` in `../scores.yaml` finds the written rhythm; `tools/follow_beat.py` describes how. In that song the pedal is let go just before nearly every barline.

**Metre.** Fifteen songs change it, "Attack" ten times. Loops may start inside a bar: "In Zanarkand" goes back to the third beat of bar 13.

## WD

| Offset | Size | |
|---|---|---|
| 00 | 2 | `WD` |
| 02 | 2 | Number |
| 04 | 4 | Size of the samples |
| 08 | 4 | Programs |
| 0C | 4 | Regions of all programs |
| 20 | 4 each | Offset of each program's regions |

A region has 32 bytes. The samples (PSX ADPCM) follow the last one.

| Offset | Size | |
|---|---|---|
| 00 | 1 | 1: stereo, the next region is the other side |
| 01 | 1 | 1 on the first region of a program, 2 on the last. The driver doesn't look at them, and some programs have two "first" ones |
| 02 | 1 | 1 on the first region: choose by key and velocity. Without it, the first region plays every key |
| 04 | 4 | Offset of the sample, without the last 4 bits |
| 08 | 4 | Offset of its loop |
| 0C | 4 | Envelope registers |
| 12 | 1 | Fine tuning, 1/256 of a semitone |
| 13 | 1 | Tuning in semitones, signed. The key 60 minus both plays the sample at 48 kHz |
| 14 | 1 | Highest key |
| 15 | 1 | Highest velocity |
| 16 | 1 | Volume |
| 17 | 1 | Pan if bit 7 is set |

**Choice of the region** (`80011C70`): the first one whose highest key is not below the note. Then, while the velocity is too high for it and the next region has the same
highest key, that one. Four programs in "Confrontation", "Blitz Off" and "Attack" have two or three regions for a key by velocity.

vgmtrans starts a region with flag 1 at key 0 and ignores the velocity, so 3,669 notes in 17 songs get two or more samples there where the game plays one.

## What `ffxmus.py` decides itself

The data doesn't say which programs are drums or what an instrument is. `--measure` finds the pitch of the samples and writes to `songs.yaml`:

- `octaves`: samples that sound an octave above or below the written note.
- `percussion`: the samples of programs that have about one key for each sample and no clear pitch. They become the drum track. Its keys are those of the song, which are often
  but not always those of General MIDI.

`instruments` in `songs.yaml` has the names, by the hash of any sample of a program: a General MIDI program (0-127), or minus a drum key. They count for more than
`percussion`. `tools/ffx_instrument_page.py` makes a page for choosing them by ear.

Portamento, vibrato, tremolo and moving pan are in the text files, not in the MIDI files.
