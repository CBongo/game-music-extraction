# Music format of Xenogears and Final Fantasy Tactics (PSX)

Square's second sequence format for the PlayStation, beside AKAO: songs (`smds`) and banks of samples (`wds ` or `dwds`). `smdsmus.py` reads both games. vgmtrans has the format
as `FFT`.

The source is the driver in the games' executables. Both have the same code, with other offsets in the track structure and a few commands more in Xenogears. Addresses:

| | Xenogears | Final Fantasy Tactics |
|---|---|---|
| Handlers of commands 80-FF | `80050624` | `80028B0C` |
| Bytes of each command, for looking ahead (0: not a command) | `80050824` | `80028D0C` |
| Reads a track up to the next note | `8003C6E8` | `80015324` |
| Slides and note lengths, each tick | `8003C4C4` | `80015138` |
| Sets up the tracks | `8003B424` | `800138AC` |
| Drum table | `8003B0AC` | |

Checked on 2027-01-02: `tools/smds_driver_check.py` runs the driver's own routines on every song and compares each tick of each track: what sounds, new attacks, key, pitch,
velocity, sample, envelope, volume, pan and tempo. Of Final Fantasy Tactics's 99 songs nothing differs; of Xenogears's 42, only the two things under "Bugs". Nobody listened to the results yet.

## Songs

**Xenogears**: the disc has a table of files at sector 24, 7 bytes each (sector, size). The music is in files 18 to 117 (hexadecimal): a bank, then its song. IDs are the numbers of the songs' files.
Thirteen more are ambient sounds, and `115` is a second copy of "Invasion"; `songs.yaml` leaves them out. The PSF rip has all the music too.
A song can use more than one bank: file 26 has the instruments that many share.

**Final Fantasy Tactics**: read from the PSF rip, which has the song at `80100000` and the one bank of all songs at `80067000`. IDs are the numbers in the songs' own names.

## Song

| Offset | Size | |
|---|---|---|
| 00 | 4 | `smds` |
| 08 | 2 | Size |
| 14 | 1 | Tracks |
| 15 | 1 | Entries of the drum table |
| 16 | 2 | Bank |
| 1E | 2 | Offset of the song's name |
| 20 | 2 | Offset of the drum table |
| 22 | 2 each | Offsets of the tracks |

An entry of the drum table has five bytes: key that plays it, program, key of the sample, volume (not used), pan. A key without an entry plays zeros, which can't be heard.

**Time**: 48 ticks per quarter note. The timer runs 240 times a second (33868800 / 8 / 17640) and adds the tempo each time; 256 make a tick. So tempo 1 is 1.171875 quarter notes per minute.

**At the start** a track has octave 5 (key 60), volume 7F, pan 40, gate 15, no transposition.

## Notes

A byte below 80 is the velocity of a note. The next byte is `step * 19 + length`: the step in the octave, and one of 19 lengths: 0 (a byte with the length follows), 192, 144, 96, 72, 64,
48, 36, 32, 24, 18, 16, 12, 9, 8, 6, 4, 3, 2 ticks.

How long it sounds depends on the gate (`A9`): 15 is one tick less than the length, 16 all of it, others so many sixteenths, at least a tick. Before that, the driver looks ahead past
commands, loops and repeats: if a tie follows, or the track has a slur on and another note follows, the note is held. A rest, `B0` or `B1` ends the search. A note after a held one has no new attack.

## Commands

The driver skips codes that aren't here as single bytes. `COMMANDS` in `smdsmus.py` has them all.

| Code | Operands | |
|---|---|---|
| 80, 81 | ticks | Rest, tie |
| 90 | | End, or back to the loop point (`91`), with its octave |
| 94, 95, 96 | octave; none | Octave, up, down |
| 97 | beats, unit | Time signature |
| 98, 99, 9A | times; none | Repeat: start, end, and the exit on the last time |
| A0, A2 | tempo; ticks, target | Tempo, and a slide to it |
| A9, AD | | Gate; ticks to add to every length from now on, signed |
| AC, FE | | Program, bank. A new bank counts only from the next program |
| AE, AF | | Drum table on, off |
| B0, B1 | | Slur on, off |
| BA, BB | | Reverb on, off |
| C0 | | Loads the program again, with its own envelope |
| C1 | attack, sustain, release | Modes of the envelope (see Banks). Like the next ones, it counts until the next program |
| C2, C3, C4, C5, C6 | | Attack rate, decay rate, sustain rate, release rate, sustain level |
| C7 | decay rate, sustain level | |
| C8, C9, CA | | Attack mode, sustain mode, release mode |
| D0, D1, D2 | signed | Transposition: set, add (1/8 semitone), add (1/32 semitone) |
| D4 | ticks, semitones | Pitch slide |
| D6 | ticks | Portamento from the last note's key |
| D7, D8, D9 | ; cycle, depth, delay; shape | Vibrato: ticks to fade in, vibrato, shape. DA and DB turn it on and off |
| E0, E1, E2 | ; signed; ticks, target | Volume: set, add, slide |
| E3-E7 | | Tremolo, like the vibrato |
| E8, E9, EA | ; signed; ticks, target | Pan, 40 is the centre |
| EB-EF | | Moves the pan to and fro, like the vibrato |
| BC | 3 | Nothing. Xenogears only |
| F8 | from, ticks, to | The volume slides like this from the start of every note, until the next `E0` to `E2`. Xenogears only |
| F9 | bar, beat | Position in the score. Xenogears only |
| FC | bank, program | Xenogears only |

The text output has vibrato, tremolo, pan waves and envelopes; the MIDI files don't.

Some songs of Xenogears have a few silent ticks, often with a run of tempos, before the `F9` of bar 1. The MIDI files begin at that bar.

## Banks

`wds ` in Xenogears has its offsets in units of 8 bytes; `dwds` in Final Fantasy Tactics, in bytes. From 30, each program has 16 bytes: offset of the sample (4), its loop (2), tuning (2, signed,
in 1/256 semitones) and eight bytes of envelope. The key that plays a sample at 44.1 kHz is 60 - tuning.

| Envelope byte | `wds ` | `dwds` |
|---|---|---|
| 0 | Attack rate | Attack rate |
| 1 | Decay rate, and sustain level in the high half | Decay rate |
| 2, 3 | Sustain rate, release rate | Sustain rate, release rate |
| 4 | Attack mode, and sustain mode in the high half | Sustain level |
| 5 | Release mode | Attack mode |
| 6, 7 | Nothing | Sustain mode, release mode |

The modes are those of Sony's library: 1 linear, 3 linear downwards, 5 exponential, 7 exponential downwards.

**Split instruments.** There are no key ranges. For an instrument with several samples, the composers gave each its own program, and the tracks change the program where a melody crosses
from one to the next: 20, 21, 22, 23, 24 of Final Fantasy Tactics play keys 20-49, 50-57, 58-71, 72-85 and 86-97 of one instrument. `groups` in `songs.yaml` lists such programs, which
become one part. `--measure` finds them: programs that a track alternates between, with neighbouring ranges.

**Octaves.** Samples of Final Fantasy Tactics are recorded up to three octaves above or two below the key they are tuned to, each part of a split instrument by another amount. So the
written keys say little there. `octaves` has the number to add, measured from the samples' pitch; the ranges above fit together only with it. Most samples of Xenogears sound as written.

**Drums** of Xenogears come from the drum table, those of Final Fantasy Tactics are ordinary programs. `percussion` has General MIDI keys guessed from the spectrum.

`instruments` in `songs.yaml` has the names, by sample: a General MIDI program, or minus a drum key. `tools/smds_instrument_page.py` makes a page for choosing them by ear.

## Bugs of the driver

- A pan slide (`EA`) in Xenogears ends at the *distance* to the target instead of at the target: in `093`, `0D9`, `10D` and `10F`. The MIDI files have the target.
- `093` and `10D` play key 4C of the drum table, which has no such entry, three times.

## Differences from vgmtrans

Read in its source on 2027-01-02 (bead `gme-8lo.19`):

| | Driver | vgmtrans |
|---|---|---|
| Octave at the start | 5 | 3 |
| Quarter notes per minute at tempo 1 | 1.171875 | 256/218 = 1.174, cut to a whole number |
| A note ends | By the gate, unless a tie or slur holds it | At the next note or rest |
| `F8`, `F9`, `FC` in Final Fantasy Tactics | Single bytes | With operands |
| `D7` | Ticks to fade in | Vibrato depth |
| Last two bytes of the envelope in `dwds` | Sustain and release mode | Unknown; always exponential |
| Drum table, bank changes, transposition, pitch slides | | Shown, but not applied |
