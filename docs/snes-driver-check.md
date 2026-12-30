# SNES songs against the games' own drivers

`tools/snes_driver_check.py` plays each song of Chrono Trigger, FF2, FF5, Seiken Densetsu 3 and Secret of Mana in MAME with the
game's own sound driver, and matches every note the driver starts with the notes we extract, by voice and by address in the
song data. Measured 2026-12-25 (`gme-9rr.18`). FF6 has its own check, [ff6-driver-check.md](ff6-driver-check.md). The full results are
in the ignored folder `instrument-renders/snes-driver-check-20261225/`.

## Result

| Game | Songs | Notes matched | Mismatches | Most slowed down | Lengths off by over 30 ms |
|---|---|---|---|---|---|
| Chrono Trigger | 82 | 112,390 | 0 | 2.5% (`25`) | 24 |
| FF2 (FF4) | 62 | 78,466 | 0 | 2.3% (`35`) | 164 |
| FF5 | 71 | 104,234 | 0 | 3.3% (`26`) | 37 |
| Seiken Densetsu 3 | 72 | 202,675 | 0 | 0.0% | 0 |
| Secret of Mana | 64 | 114,587 | 0 | 4.2% (`30`) | 9 |

Every note matches, in order, for intro and two loops, so the loops, jumps and voices are right for these songs. In FF2 `35`
and Secret of Mana `32` the capture stopped before our last few notes, because the game plays them slower than written.

All the lengths that are off are explained by lost timer ticks (next section), to within 20 ms. A voice's last note is left out
of the length check, because our output stops there and the driver plays on.

## The games slow down in busy songs

Like FF6, these drivers lose timer ticks when one pass of the main loop takes longer than a timer period, so busy songs play slower
than their tempo says, and unevenly. SD3 doesn't: its songs keep the written tempo. The extracted files keep the written tempo everywhere.
This was measured in MAME, not on a console.

## Bugs it found (fixed)

- **CT tempo:** the driver adds 20/256 to every tempo (`1722`), as `ctmus.pl` and vgmtrans do. The Python extractor left it out, so every
  song played about 7% too slowly (`tempo_boost`).
- **CT ties after a patch change:** the look-ahead for the next note doesn't skip the operand of `DC` (`1B86`), and takes it for a note. So
  the note before is released, and a tie after the patch change is silent (`patch_breaks_tie`). Songs `08`, `3E`, `4D`, `4E`. FF6 skips the operand.
- **Slurs and rolls that begin just before a rest:** the driver looks ahead when a note or rest starts, so that rest doesn't end them.
  CT songs `09`, `0A`, `18`; no song of the other games has this.
- **FF2 tempo fades:** the first two operands of `D2` are the length of a fade (`0CF4`). They were ignored. Songs `11` and `2A`.
- **FF2 short notes:** the driver counts the ratio of `DE` down from the tick on which the note starts (`0915`), so those notes end one tick earlier.

## SPC files

`tools/snes_make_spc.py` saves the sound CPU at a song's first key-on, with the same start code, and writes an SPC file
(`gme-8lo.6.3`). With `--check` it loads the file back into MAME, with the main CPU stopped, and compares the notes with the cartridge's.
A file starts at the first note, so a rest at the start of a song is lost. Game-triggered jumps are not taken, because no game is running.

## Volume and pan

`tools/snes_level_check.py` compares the velocity and pan of our notes with the volumes that the driver writes to the sound chip
(`gme-9rr.19`). Notes that are off, before and after the fixes, of the notes that sound:

| Game | Notes | Pan before | Pan now | Volume before | Volume now |
|---|---|---|---|---|---|
| Chrono Trigger | 111,020 | 32,163 | 126 | 4,677 | 538 |
| FF2 (FF4) | 78,355 | 35,450 | 19 | 4,827 | 403 |
| FF5 | 103,150 | 74,617 | 50 | 5,231 | 361 |
| FF6 | 148,157 | 2,015 | 279 | 11,665 | 1,076 |
| Seiken Densetsu 3 | 201,398 | 90,426 | 19 | 6,996 | 935 |
| Secret of Mana | 113,977 | 32,257 | 32 | 23 | 52 |

The two columns were not measured in quite the same way: before, pan was compared with a straight line, but FF5 and SD3 have a curve, so
their "before" is too high; and volume was compared at the start of the note, now at its loudest. Fixed:

- **Volume fades (all games):** notes jumped to the end of the fade and then went past it. They now follow the fade, and a note gets the
  loudest level that it reaches, as on PSX. 5,770 FF6 notes and 2,487 FF5 notes were silent because of this.
- **Pan scale:** FF2, FF5, SD3 and Secret of Mana use 0-255 with the center at 128 (`pan_range`). We halved only values above 127, so notes a little to
  the left came out far right. FF6 and CT use 7 bits.
- **FF2 fades:** the first two operands of `F2` and `F3` are the length of the fade (`0D57`, `0DB1`).
- **Pan fades (all SNES games):** a new pan command ends a running fade.
- **CT drums:** the third byte of a drum's table entry is its pan, not its volume (`0726`). It stays set after the drum. Bit 7 means "leave the pan alone" (`gme-9rr.20`).
- **CT drum notes:** the second byte is the drum's note, which replaces the voice's octave. We used to add the two, so drums without a GM drum key
  were written up to four octaves too high (483 notes in `04`, `0B`, `1F`, `27`, `3F`, `49`) (`gme-8lo.6.7`).
- **FF6 octaves beyond the register:** the driver takes any octave and doubles the pitch for each one (`0554`), and the DSP keeps 14 bits. Octaves 10
  and 18 in `29` Slam Shuffle set pitches `3060` and `2000`, a hiss. We wrote G9 for both, and vgmtrans writes note
  numbers above 127, which is not valid MIDI (`gme-8lo.6.7`). The sample is a wave of 96 points without tuning, so they sound at B5 and E5 (`gme-9rr.68`).
- **SD3 `E3`:** adds to the voice volume (`12A3`), so a loop can make a crescendo. Only one song's MIDI changed (`gme-9rr.21`).
- **Pan sweeps (`gme-9rr.22`):** a triangle wave around the voice's pan, played as CC10 (`PanSweep` in `akao/format_snes.py`, `pan_sweep` in the YAML files).
  FF6 (`13F4`) and CT (`1998`) round the period to an even number of ticks; FF5 (`07E3`) and Secret of Mana (`0763`) don't. SD3 (`0DAF`) moves
  the pan itself and puts it back at the end. FF2 (`1262`) starts the wave again at every note, and moves it on every timer period instead
  of every tick; its two songs with a sweep (`0F`, `44`) keep one tempo, which the extractor relies on.
  This check only looks at the start of notes, where FF2's wave is at zero, so its wave was compared with the driver along held notes instead.
- **SD3 note ticks:** on a tick that starts a note, rest or tie, the driver skips the step of fades and sweeps (`0BA2`), so they last
  longer than written (`updates_on_note_tick`).

## Octaves

The driver's octave numbers say nothing about the octave you hear, because that also depends on the wave length in the sample.
`tools/snes_octaves.py` measures it from the recorded pitch registers and the samples (`gme-9rr.25`, 2026-12-26). For 27 of 28 melodic FF6
samples it gives the octave that `ff6_driver_check.py` had measured from recordings; the other is a drum. The `transpose` values in `akao/*.yaml`
now follow it:

- An instrument that sounds higher than written is always moved: nothing sounds at the written pitch.
- One that sounds lower is moved if the odd harmonics of the lower note have at least 30% of the power. Below that it is left, because an
  organ with a quiet low pipe, or a guitar chord, also repeats an octave below the note you would write: FF5 `08`, FF6 `25`, `1E`, `3B`, CT
  `16`, SoM `14`, and FF2 `05` after moving it down two octaves. FF5 `1D` is right at the limit and was left too.
- SoM tubular bells (`07`): three partials of about the same strength, 15.5, 24 and 30.5 semitones above the written note, so there is no clear pitch,
  and next to a General MIDI bell it can seem a fifth higher (the owner, in "Oracle"). The written notes are right: in "Star of Darkness", "Eternal
  Recurrance", "Monarch on the Shore" and "One of Them Is Hope", 75% to 100% of them agree with another voice.
- Timpani, toms and other sounds without clear harmonics are left. CT `33` and FF5 `15` and `1A` sound three octaves (`1A`: two)
  lower than written. FF5 `1A` is a chord of root and fifth: its wave repeats every three octaves, and the root is written.
- SD3 `26` is a chord too, a major one. It has the root at the written pitch and an octave lower, about equally strong, so it was left (`gme-9rr.42`).
- The tool ends with a list of the instruments without a clear pitch. Most are drums, voices and noises. FF5 `18` and `19` have no harmonic partials.

The samples must come from SPC files made by `tools/snes_make_spc.py`. The game's loader keeps samples of the previous song, so a file
saved while playing can hold them in another order than the traces have. The first measurement used such files; measured again with our
own (`gme-8lo.6.9`), all `transpose` values were confirmed, and each SD3 instrument has one sample in all songs, drums aside. SD3 `32` (12 notes) gave no stable reading.

## Not covered

Echo, and which instrument a sample is.

## Songs

*Slower* is against the written tempo (left out for songs of 50 notes or fewer).

### Chrono Trigger

No notes: `00`.

| Song | Notes matched | Mismatches | Slower | Lengths off |
|---|---|---|---|---|
| `01` | 2271 | 0 | 0.0% |  |
| `02` | 1138 | 0 | 0.0% |  |
| `03` | 2599 | 0 | 0.2% |  |
| `04` | 1380 | 0 | 0.0% |  |
| `05` | 162 | 0 | 0.0% |  |
| `06` | 3796 | 0 | 0.8% |  |
| `07` | 241 | 0 | 0.0% |  |
| `08` | 2450 | 0 | 0.1% |  |
| `09` | 2286 | 0 | 0.1% |  |
| `0A` | 3084 | 0 | 0.5% |  |
| `0B` | 1210 | 0 | 0.3% |  |
| `0C` | 4005 | 0 | 0.4% |  |
| `0D` | 881 | 0 | 0.0% |  |
| `0E` | 1713 | 0 | 0.6% |  |
| `0F` | 332 | 0 | 0.0% |  |
| `10` | 182 | 0 | 0.0% |  |
| `11` | 30 | 0 |  |  |
| `12` | 11 | 0 |  |  |
| `13` | 4202 | 0 | 0.5% |  |
| `14` | 2165 | 0 | 0.1% |  |
| `15` | 3598 | 0 | 0.8% |  |
| `16` | 3324 | 0 | 0.5% |  |
| `17` | 2102 | 0 | 0.2% |  |
| `18` | 1395 | 0 | 0.3% |  |
| `19` | 6 | 0 |  |  |
| `1A` | 5 | 0 |  |  |
| `1B` | 1056 | 0 | 0.4% |  |
| `1C` | 144 | 0 | 1.4% |  |
| `1D` | 708 | 0 | 0.1% |  |
| `1E` | 1439 | 0 | 0.1% |  |
| `1F` | 1543 | 0 | 0.2% |  |
| `20` | 49 | 0 |  |  |
| `21` | 42 | 0 |  |  |
| `22` | 3 | 0 |  |  |
| `23` | 745 | 0 | 0.1% |  |
| `24` | 12 | 0 |  |  |
| `25` | 161 | 0 | 2.5% |  |
| `26` | 148 | 0 | 0.0% |  |
| `27` | 1276 | 0 | 0.4% |  |
| `28` | 2621 | 0 | 0.5% | 3 |
| `29` | 2616 | 0 | 0.9% |  |
| `2A` | 1418 | 0 | 0.7% |  |
| `2B` | 18 | 0 |  |  |
| `2C` | 1785 | 0 | 0.0% |  |
| `2D` | 754 | 0 | 0.2% |  |
| `2E` | 17 | 0 |  |  |
| `2F` | 832 | 0 | 0.1% |  |
| `30` | 223 | 0 | 0.1% |  |
| `31` | 3016 | 0 | 0.1% |  |
| `32` | 5984 | 0 | 0.2% | 11 |
| `33` | 1348 | 0 | 0.1% |  |
| `34` | 49 | 0 |  |  |
| `35` | 110 | 0 | 0.0% |  |
| `36` | 1676 | 0 | 0.1% |  |
| `37` | 6 | 0 |  |  |
| `38` | 3999 | 0 | 0.5% |  |
| `39` | 6146 | 0 | 1.0% |  |
| `3A` | 34 | 0 |  | 1 |
| `3B` | 1166 | 0 | 0.0% |  |
| `3C` | 1160 | 0 | 0.1% |  |
| `3D` | 78 | 0 | 1.1% |  |
| `3E` | 842 | 0 | 0.1% |  |
| `3F` | 3941 | 0 | 0.1% |  |
| `40` | 35 | 0 |  |  |
| `41` | 218 | 0 | 0.0% |  |
| `42` | 374 | 0 | 0.4% |  |
| `43` | 2 | 0 |  |  |
| `44` | 2661 | 0 | 0.2% |  |
| `45` | 2286 | 0 | 0.2% |  |
| `46` | 2985 | 0 | 0.0% |  |
| `47` | 20 | 0 |  | 4 |
| `48` | 94 | 0 | 0.1% |  |
| `49` | 3089 | 0 | 0.6% |  |
| `4A` | 6 | 0 |  |  |
| `4B` | 12 | 0 |  |  |
| `4C` | 8 | 0 |  |  |
| `4D` | 592 | 0 | 0.1% |  |
| `4E` | 4628 | 0 | 0.8% | 5 |
| `4F` | 39 | 0 |  |  |
| `50` | 857 | 0 | 0.3% |  |
| `51` | 1789 | 0 | 0.6% |  |
| `52` | 962 | 0 | 0.2% |  |

### FF2 (FF4)

No notes: `00`, `38`, `39`, `3A`, `3B`, `3C`, `3D`, `45`.

| Song | Notes matched | Mismatches | Slower | Lengths off |
|---|---|---|---|---|
| `01` | 1097 | 0 | 0.8% | 1 |
| `02` | 976 | 0 | 0.5% |  |
| `03` | 64 | 0 | 1.0% |  |
| `04` | 1350 | 0 | 1.2% |  |
| `05` | 2415 | 0 | 1.7% |  |
| `06` | 980 | 0 | 0.4% |  |
| `07` | 2804 | 0 | 0.8% |  |
| `08` | 655 | 0 | 1.0% |  |
| `09` | 464 | 0 | 0.4% |  |
| `0A` | 452 | 0 | 0.0% |  |
| `0B` | 4036 | 0 | 1.2% |  |
| `0C` | 2360 | 0 | 0.6% |  |
| `0D` | 3464 | 0 | 0.6% |  |
| `0E` | 1648 | 0 | 0.7% |  |
| `0F` | 400 | 0 | 0.0% |  |
| `10` | 33 | 0 |  |  |
| `11` | 752 | 0 | 0.4% | 8 |
| `12` | 376 | 0 | 0.0% |  |
| `13` | 758 | 0 | 0.3% | 2 |
| `14` | 1392 | 0 | 0.9% |  |
| `15` | 2513 | 0 | 0.3% |  |
| `16` | 416 | 0 | 0.3% |  |
| `17` | 2584 | 0 | 1.2% |  |
| `18` | 1152 | 0 | 1.3% |  |
| `19` | 1458 | 0 | 1.1% | 8 |
| `1A` | 2954 | 0 | 1.0% | 8 |
| `1B` | 2926 | 0 | 0.4% |  |
| `1C` | 604 | 0 | 0.3% |  |
| `1D` | 640 | 0 | 0.2% |  |
| `1E` | 1060 | 0 | 0.1% |  |
| `1F` | 74 | 0 | 0.1% |  |
| `20` | 726 | 0 | 0.1% |  |
| `21` | 682 | 0 | 0.1% |  |
| `22` | 802 | 0 | 1.0% |  |
| `23` | 697 | 0 | 0.3% |  |
| `24` | 1217 | 0 | 0.7% |  |
| `25` | 1462 | 0 | 0.7% | 1 |
| `26` | 361 | 0 | 1.3% |  |
| `27` | 2040 | 0 | 0.9% |  |
| `28` | 940 | 0 | 0.6% |  |
| `29` | 31 | 0 |  |  |
| `2A` | 26 | 0 |  |  |
| `2B` | 207 | 0 | 0.0% |  |
| `2C` | 2130 | 0 | 0.6% |  |
| `2D` | 280 | 0 | 0.1% |  |
| `2E` | 750 | 0 | 0.4% |  |
| `2F` | 294 | 0 | 0.4% |  |
| `30` | 212 | 0 | 0.0% |  |
| `31` | 555 | 0 | 0.2% |  |
| `32` | 1326 | 0 | 0.8% |  |
| `33` | 1493 | 0 | 1.1% |  |
| `34` | 2002 | 0 | 0.7% |  |
| `35` | 10415 | 0 | 2.3% | 125 |
| `36` | 2556 | 0 | 0.6% | 4 |
| `37` | 4325 | 0 | 1.5% | 7 |
| `3E` | 32 | 0 |  |  |
| `3F` | 12 | 0 |  |  |
| `40` | 8 | 0 |  |  |
| `41` | 8 | 0 |  |  |
| `42` | 18 | 0 |  |  |
| `43` | 1 | 0 |  |  |
| `44` | 1 | 0 |  |  |

### FF5

No notes: `11`.

| Song | Notes matched | Mismatches | Slower | Lengths off |
|---|---|---|---|---|
| `00` | 3076 | 0 | 0.3% |  |
| `01` | 2562 | 0 | 0.2% |  |
| `02` | 1341 | 0 | 0.1% |  |
| `03` | 1371 | 0 | 0.8% |  |
| `04` | 2162 | 0 | 0.4% |  |
| `05` | 795 | 0 | 0.1% |  |
| `06` | 1779 | 0 | 0.2% |  |
| `07` | 1484 | 0 | 0.1% |  |
| `08` | 1303 | 0 | 0.2% |  |
| `09` | 4440 | 0 | 0.7% |  |
| `0A` | 75 | 0 | 0.2% |  |
| `0B` | 439 | 0 | 0.0% |  |
| `0C` | 1942 | 0 | 0.2% |  |
| `0D` | 446 | 0 | 0.1% |  |
| `0E` | 779 | 0 | 0.8% |  |
| `0F` | 388 | 0 | 0.3% |  |
| `10` | 680 | 0 | 0.1% |  |
| `12` | 1516 | 0 | 0.3% |  |
| `13` | 1240 | 0 | 0.3% |  |
| `14` | 1469 | 0 | 0.2% |  |
| `15` | 2136 | 0 | 1.0% |  |
| `16` | 2132 | 0 | 0.4% |  |
| `17` | 1707 | 0 | 0.4% |  |
| `18` | 1169 | 0 | 0.2% |  |
| `19` | 972 | 0 | 0.3% |  |
| `1A` | 1637 | 0 | 0.6% |  |
| `1B` | 482 | 0 | 0.0% |  |
| `1C` | 1076 | 0 | 0.2% |  |
| `1D` | 2498 | 0 | 0.4% |  |
| `1E` | 1564 | 0 | 0.6% | 5 |
| `1F` | 3012 | 0 | 0.4% | 4 |
| `20` | 1699 | 0 | 0.4% |  |
| `21` | 2319 | 0 | 1.0% | 14 |
| `22` | 3743 | 0 | 0.8% |  |
| `23` | 1500 | 0 | 0.4% |  |
| `24` | 812 | 0 | 0.2% |  |
| `25` | 976 | 0 | 0.3% |  |
| `26` | 1774 | 0 | 3.3% | 2 |
| `27` | 2692 | 0 | 0.2% |  |
| `28` | 2573 | 0 | 0.5% |  |
| `29` | 92 | 0 | 0.7% |  |
| `2A` | 224 | 0 | 1.0% |  |
| `2B` | 1581 | 0 | 0.7% |  |
| `2C` | 2267 | 0 | 0.9% |  |
| `2D` | 1286 | 0 | 0.3% |  |
| `2E` | 1692 | 0 | 0.4% | 1 |
| `2F` | 211 | 0 | 0.0% |  |
| `30` | 285 | 0 | 0.1% |  |
| `31` | 1372 | 0 | 1.4% | 2 |
| `32` | 1710 | 0 | 0.3% |  |
| `33` | 1561 | 0 | 0.7% |  |
| `34` | 19 | 0 |  |  |
| `35` | 32 | 0 |  |  |
| `36` | 70 | 0 | 0.0% |  |
| `37` | 80 | 0 | 0.0% |  |
| `38` | 318 | 0 | 0.1% |  |
| `39` | 94 | 0 | 0.0% |  |
| `3A` | 94 | 0 | 0.2% |  |
| `3B` | 176 | 0 | 1.4% |  |
| `3C` | 144 | 0 | 0.0% |  |
| `3D` | 1354 | 0 | 0.9% |  |
| `3E` | 74 | 0 | 0.1% |  |
| `3F` | 1154 | 0 | 0.3% |  |
| `40` | 6985 | 0 | 0.9% | 6 |
| `41` | 2176 | 0 | 0.0% |  |
| `42` | 1792 | 0 | 0.0% |  |
| `43` | 1684 | 0 | 0.2% |  |
| `44` | 9866 | 0 | 0.5% | 3 |
| `45` | 64 | 0 | 0.0% |  |
| `46` | 8 | 0 |  |  |
| `47` | 9 | 0 |  |  |

### Seiken Densetsu 3

No notes: `00`.

| Song | Notes matched | Mismatches | Slower | Lengths off |
|---|---|---|---|---|
| `01` | 4671 | 0 | 0.0% |  |
| `02` | 1282 | 0 | 0.0% |  |
| `03` | 5002 | 0 | 0.0% |  |
| `04` | 1220 | 0 | 0.0% |  |
| `05` | 1340 | 0 | 0.0% |  |
| `06` | 4566 | 0 | 0.0% |  |
| `07` | 1152 | 0 | 0.0% |  |
| `08` | 2700 | 0 | 0.0% |  |
| `09` | 1868 | 0 | 0.0% |  |
| `0A` | 591 | 0 | 0.0% |  |
| `0B` | 2566 | 0 | 0.0% |  |
| `0C` | 2888 | 0 | 0.0% |  |
| `0D` | 2808 | 0 | 0.0% |  |
| `0E` | 3524 | 0 | 0.0% |  |
| `0F` | 2177 | 0 | 0.0% |  |
| `10` | 6366 | 0 | 0.0% |  |
| `11` | 4808 | 0 | 0.0% |  |
| `12` | 3068 | 0 | 0.0% |  |
| `13` | 2360 | 0 | 0.0% |  |
| `14` | 4400 | 0 | 0.0% |  |
| `15` | 5986 | 0 | 0.0% |  |
| `16` | 10662 | 0 | 0.0% |  |
| `17` | 1232 | 0 | 0.0% |  |
| `18` | 1692 | 0 | 0.0% |  |
| `19` | 1712 | 0 | 0.0% |  |
| `1A` | 1620 | 0 | 0.0% |  |
| `1B` | 1346 | 0 | 0.0% |  |
| `1C` | 3500 | 0 | 0.0% |  |
| `1D` | 5044 | 0 | 0.0% |  |
| `1E` | 1230 | 0 | 0.0% |  |
| `1F` | 5550 | 0 | 0.0% |  |
| `20` | 5658 | 0 | 0.0% |  |
| `21` | 7378 | 0 | 0.0% |  |
| `22` | 4432 | 0 | 0.0% |  |
| `23` | 3645 | 0 | 0.0% |  |
| `24` | 6526 | 0 | 0.0% |  |
| `25` | 4526 | 0 | 0.0% |  |
| `26` | 3599 | 0 | 0.0% |  |
| `27` | 1455 | 0 | 0.0% |  |
| `28` | 8631 | 0 | 0.0% |  |
| `29` | 1958 | 0 | 0.0% |  |
| `2A` | 522 | 0 | 0.0% |  |
| `2B` | 2904 | 0 | 0.0% |  |
| `2C` | 1120 | 0 | 0.0% |  |
| `2D` | 858 | 0 | 0.0% |  |
| `2E` | 226 | 0 | 0.0% |  |
| `2F` | 532 | 0 | 0.0% |  |
| `30` | 4864 | 0 | 0.0% |  |
| `31` | 2564 | 0 | 0.0% |  |
| `32` | 19 | 0 |  |  |
| `33` | 2660 | 0 | 0.0% |  |
| `34` | 22 | 0 |  |  |
| `35` | 16 | 0 |  |  |
| `36` | 229 | 0 | 0.0% |  |
| `37` | 10 | 0 |  |  |
| `38` | 21 | 0 |  |  |
| `39` | 2048 | 0 | 0.0% |  |
| `3A` | 948 | 0 | 0.0% |  |
| `3B` | 3117 | 0 | 0.0% |  |
| `3C` | 5970 | 0 | 0.0% |  |
| `3D` | 10 | 0 |  |  |
| `3E` | 3252 | 0 | 0.0% |  |
| `3F` | 2158 | 0 | 0.0% |  |
| `40` | 2116 | 0 | 0.0% |  |
| `41` | 121 | 0 | 0.0% |  |
| `42` | 49 | 0 |  |  |
| `43` | 14438 | 0 | 0.0% |  |
| `44` | 84 | 0 | 0.0% |  |
| `45` | 20 | 0 |  |  |
| `46` | 1926 | 0 | 0.0% |  |
| `47` | 3095 | 0 | 0.0% |  |
| `48` | 17 | 0 |  |  |

### Secret of Mana

| Song | Notes matched | Mismatches | Slower | Lengths off |
|---|---|---|---|---|
| `00` | 2537 | 0 | 0.1% |  |
| `01` | 5952 | 0 | 0.3% |  |
| `02` | 1243 | 0 | 0.0% |  |
| `03` | 2148 | 0 | 0.1% |  |
| `04` | 6802 | 0 | 0.1% |  |
| `05` | 4547 | 0 | 0.2% |  |
| `06` | 1326 | 0 | 0.0% |  |
| `07` | 148 | 0 | 0.0% |  |
| `08` | 1270 | 0 | 0.0% |  |
| `09` | 2986 | 0 | 0.1% |  |
| `0A` | 1222 | 0 | 0.0% |  |
| `0B` | 3042 | 0 | 0.0% |  |
| `0C` | 4852 | 0 | 0.4% |  |
| `0D` | 2640 | 0 | 0.0% |  |
| `0E` | 3518 | 0 | 0.0% |  |
| `0F` | 1162 | 0 | 0.0% |  |
| `10` | 5646 | 0 | 0.2% |  |
| `11` | 2125 | 0 | 0.0% |  |
| `12` | 368 | 0 | 0.4% |  |
| `13` | 3283 | 0 | 0.3% |  |
| `14` | 4041 | 0 | 0.1% |  |
| `15` | 2316 | 0 | 0.1% |  |
| `16` | 3548 | 0 | 0.0% |  |
| `17` | 96 | 0 | 0.0% |  |
| `18` | 10 | 0 |  |  |
| `19` | 7 | 0 |  |  |
| `1A` | 241 | 0 | 0.1% |  |
| `1B` | 388 | 0 | 0.1% |  |
| `1C` | 2260 | 0 | 0.1% |  |
| `1D` | 721 | 0 | 0.0% |  |
| `1E` | 6 | 0 |  |  |
| `1F` | 1100 | 0 | 0.1% |  |
| `20` | 2134 | 0 | 0.4% |  |
| `21` | 38 | 0 |  |  |
| `22` | 95 | 0 | 1.2% |  |
| `23` | 108 | 0 | 1.0% |  |
| `24` | 310 | 0 | 0.0% |  |
| `25` | 3947 | 0 | 0.0% |  |
| `26` | 5637 | 0 | 0.2% | 9 |
| `27` | 1794 | 0 | 0.3% |  |
| `28` | 16 | 0 |  |  |
| `29` | 732 | 0 | 0.2% |  |
| `2A` | 908 | 0 | 0.5% |  |
| `2B` | 159 | 0 | 0.0% |  |
| `2C` | 1056 | 0 | 0.0% |  |
| `2D` | 5 | 0 |  |  |
| `2E` | 58 | 0 | 3.0% |  |
| `2F` | 61 | 0 | 3.6% |  |
| `30` | 68 | 0 | 4.2% |  |
| `31` | 3557 | 0 | 0.6% |  |
| `32` | 9504 | 0 | 0.9% |  |
| `33` | 138 | 0 | 0.0% |  |
| `34` | 305 | 0 | 0.0% |  |
| `35` | 44 | 0 |  |  |
| `36` | 3582 | 0 | 1.4% |  |
| `37` | 2008 | 0 | 0.1% |  |
| `38` | 146 | 0 | 0.0% |  |
| `39` | 5222 | 0 | 0.4% |  |
| `3A` | 674 | 0 | 0.1% |  |
| `3B` | 146 | 0 | 0.0% |  |
| `3C` | 146 | 0 | 0.0% |  |
| `3D` | 146 | 0 | 0.0% |  |
| `3E` | 146 | 0 | 0.0% |  |
| `3F` | 146 | 0 | 0.0% |  |

## Bahamut Lagoon and Super Mario RPG

We have no extractor for these two. vgmtrans reads them with the SD3 format (`SuzukiSnes`). Their drivers were read from SPC files (`gme-8lo.6.6`).
Addresses are for Bahamut Lagoon; Super Mario RPG has the same code a little further on.

- **Length counter:** it starts at the full length (`0E81`), and the driver reads the next note on the tick it reaches 0 (`0CE7`). In SD3 it starts at
  the length minus 1, and the next note is read a tick later.
- **Release (`DD`, `0E94`):** rate 0 holds a note to its end, 15 releases it 1 tick early, and any other rate after length x rate / 16 + 1 ticks. Every
  voice starts with 15 (`0A2A`), so notes end 1 tick early as in SD3, whose default is 0.
- **Slurs:** the look-ahead is SD3's (`0EB6`): `F9`, a rest and the end of the track have the note before them released. At the end it goes on at the loop
  point if there is one (`0EF7`); SD3 does not.
- **`E0`:** the voice then releases by switching to another sustain rate in ADSR 2 instead of a key-off (`0CDA`).
- **Check:** `tools/spc_release_check.py` runs the SPC files in MAME. With the rules above, 9,150 of 9,301 notes in Bahamut Lagoon and 17,904 of 18,275 in
  Super Mario RPG last as long as in vgmtrans, over the first 15 seconds of each file. Most others are 1 tick off, because the driver starts notes up to
  a tick late. In Super Mario RPG 110 of 541 voices could not be lined up, mostly in SPC files where the driver plays something else than the
  sequence in memory, such as a sound effect.
