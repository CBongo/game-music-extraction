# FF6: extracted songs against the game's own driver

`tools/ff6_driver_check.py` plays each FF6 song in MAME with the game's sound driver, and matches every note the driver
starts with the notes we extract, by voice and by address in the song data. Measured 2026-12-25 (`gme-0r4.9.3`). The
full results are in the ignored folder `instrument-renders/ff6-driver-check-20261225/`.

## Result

- **Notes:** 83 songs have data. In all of them the Python extractor (`akao/ff3.yaml`) gives the driver's notes, in order,
  for intro and two loops: 149,034 notes, no mismatch, none missing. So its loops, jumps and voices are right for these songs.
- **`ff3mus.pl`** gives the same notes, except that it crashes on song `54` and leaves out two silent notes in `48`.
- **Octaves:** 27 of the 29 measured samples sound at the extracted note. `17` (melodic tom) sounds 11 semitones lower, and
  `25` (church organ) an octave lower. Neither proves an error: a drum has no clear pitch, and an organ can sound a
  lower octave along with the note. 18 samples could not be measured, among them `2C` (bass).
- Not covered: the alternate versions of songs (second set of voice pointers), volume, panning and echo.

## Bugs it found (fixed)

- **Tempo fades:** a tempo command from any voice cancels a running fade (`11AF`). Each voice's fade used to be worked out
  alone, so its last step could override a new tempo. In `53` (Ending 1), 18 beats took 23 seconds instead of 9.
- **Ends of slurs:** the driver looks ahead to the next note (`05D4`), so the last note of a slur is released 2 ticks early like
  any other. A rest or patch change also ends the slur. Notes whose length was off by over 30 ms fell from over 1,300 to 80.
  Chrono Trigger's driver has the same rule (`075E`), and has the same fix.
- **Short notes and ties:** a note or last tie of 1-2 ticks is held to its end (`0347` tests for exactly 2), and a tie after
  a rest is silent. With both, 71 notes are left with a length off by over 30 ms.

## The game slows down in busy songs

The main loop (`0275`) waits until the timer count isn't zero, but doesn't look at how high it is. When one pass takes longer than
a timer period (4.9 ms), the extra ticks are lost. Songs play up to 1.6% slower than their tempo says, and unevenly. The
extracted files keep the written tempo. This was measured in MAME, not on a console.

## Songs

*Slower* is against the written tempo (left out for songs of 50 notes or fewer). *Parts* are melodic instruments whose first 10
seconds a sequence recipe can express ([sequence review](instrument-sequence-review.md)), then what blocks the others.

| Song | Notes matched | Mismatches | Perl mismatches | Slower | Parts | Blocked by |
|---|---|---|---|---|---|---|
| `00` | empty | | | | | |
| `01` | 1058 | 0 | 0 | 0.1% | 4 of 5 | pitch not measured |
| `02` | 311 | 0 | 0 | 0.0% | 3 of 4 | pitch not measured |
| `03` | 360 | 0 | 0 | 0.1% | 7 of 8 | pitch not measured |
| `04` | 1642 | 0 | 0 | 0.3% | 3 of 5 | envelope changes, pitch beyond bend range |
| `05` | 768 | 0 | 0 | 0.2% | 4 of 6 | pitch beyond bend range |
| `06` | 4492 | 0 | 0 | 0.2% | 3 of 6 | envelope changes, pitch not measured, shared voice |
| `07` | 970 | 0 | 0 | 0.1% | 2 of 4 | pitch beyond bend range, pitch not measured, shared voice |
| `08` | 1428 | 0 | 0 | 0.1% | 3 of 6 | pitch beyond bend range, pitch not measured, shared voice |
| `09` | 2156 | 0 | 0 | 0.1% | 5 of 7 | pitch beyond bend range |
| `0A` | 1384 | 0 | 0 | 0.3% | 4 of 5 | pitch not measured |
| `0B` | 648 | 0 | 0 | 0.1% | 4 of 5 | pitch not measured |
| `0C` | 1656 | 0 | 0 | 0.2% | 2 of 6 | pitch beyond bend range, pitch not measured |
| `0D` | 1622 | 0 | 0 | 0.4% | 2 of 4 | pitch not measured |
| `0E` | 734 | 0 | 0 | 0.1% | 3 of 6 | pitch beyond bend range, shared voice |
| `0F` | 882 | 0 | 0 | 0.1% | 4 of 7 | pitch beyond bend range, pitch not measured |
| `10` | 1878 | 0 | 0 | 0.4% | 2 of 5 | pitch beyond bend range, pitch not measured |
| `11` | 646 | 0 | 0 | 0.0% | 3 of 3 |  |
| `12` | 733 | 0 | 0 | 0.1% | 4 of 4 |  |
| `13` | 8327 | 0 | 0 | 1.3% | 1 of 10 | pitch beyond bend range, pitch not measured, shared voice |
| `14` | 2582 | 0 | 0 | 0.7% | 2 of 4 | pitch not measured |
| `15` | 3473 | 0 | 0 | 0.3% | 3 of 3 |  |
| `16` | 2330 | 0 | 0 | 0.4% | 5 of 9 | pitch not measured, shared voice |
| `17` | 625 | 0 | 0 | 0.1% | 5 of 6 | pitch not measured |
| `18` | 1628 | 0 | 0 | 0.2% | 4 of 5 | envelope changes |
| `19` | 2538 | 0 | 0 | 0.4% | 1 of 5 | pitch beyond bend range, pitch not measured |
| `1A` | 2502 | 0 | 0 | 0.7% | 0 of 5 | pitch beyond bend range, pitch not measured, shared voice |
| `1B` | 1052 | 0 | 0 | 0.1% | 3 of 6 | pitch not measured, shared voice |
| `1C` | 2366 | 0 | 0 | 0.8% | 2 of 5 | pitch not measured, shared voice |
| `1D` | 1088 | 0 | 0 | 0.1% | 3 of 5 | pitch beyond bend range |
| `1E` | 4 | 0 | 0 |  | 0 of 2 | noise, pitch beyond bend range, pitch modulation, pitch not measured |
| `1F` | 1674 | 0 | 0 | 0.9% | 1 of 5 | pitch beyond bend range, shared voice |
| `20` | 83 | 0 | 0 | 1.6% | 0 of 1 | noise, pitch modulation, pitch not measured |
| `21` | 1280 | 0 | 0 | 0.2% | 5 of 5 |  |
| `22` | 4873 | 0 | 0 | 0.7% | 2 of 5 | pitch beyond bend range, pitch not measured |
| `23` | 2645 | 0 | 0 | 0.7% | 4 of 7 | pitch beyond bend range, pitch not measured |
| `24` | 3250 | 0 | 0 | 1.5% | 2 of 4 | pitch beyond bend range, pitch not measured, shared voice |
| `25` | 28 | 0 | 0 |  | 2 of 2 |  |
| `26` | 1174 | 0 | 0 | 0.1% | 3 of 4 | pitch not measured |
| `27` | 1675 | 0 | 0 | 0.1% | 2 of 5 | pitch beyond bend range, pitch not measured, shared voice |
| `28` | 3644 | 0 | 0 | 0.1% | 2 of 3 | pitch not measured |
| `29` | 9288 | 0 | 0 | 1.2% | 0 of 7 | envelope changes, pitch beyond bend range, pitch modulation, pitch not measured, shared voice |
| `2A` | 1172 | 0 | 0 | 0.2% | 3 of 5 | pitch beyond bend range |
| `2B` | 690 | 0 | 0 | 0.0% | 2 of 3 | pitch not measured, shared voice |
| `2C` | 4 | 0 | 0 |  | 0 of 1 | pitch not measured |
| `2D` | 1552 | 0 | 0 | 0.3% | 3 of 6 | pitch beyond bend range, pitch not measured |
| `2E` | 2458 | 0 | 0 | 0.6% | 2 of 5 | pitch not measured, shared voice |
| `2F` | 767 | 0 | 0 | 0.8% | 2 of 3 | pitch not measured |
| `30` | 1148 | 0 | 0 | 0.4% | 5 of 8 | pitch not measured, shared voice |
| `31` | 1365 | 0 | 0 | 0.2% | 5 of 7 | pitch beyond bend range |
| `32` | 2165 | 0 | 0 | 1.0% | 2 of 6 | pitch not measured, shared voice |
| `33` | 3748 | 0 | 0 | 1.0% | 3 of 8 | pitch beyond bend range, pitch modulation, pitch not measured, shared voice |
| `34` | 3337 | 0 | 0 | 0.2% | 6 of 6 |  |
| `35` | 3675 | 0 | 0 | 0.8% | 4 of 5 | shared voice |
| `36` | 568 | 0 | 0 | 0.2% | 4 of 6 | pitch not measured |
| `37` | 1551 | 0 | 0 | 0.2% | 3 of 6 | pitch beyond bend range, pitch not measured |
| `38` | 26 | 0 | 0 |  | 1 of 2 | pitch not measured |
| `39` | 4 | 0 | 0 |  | 0 of 2 | pitch beyond bend range, pitch modulation, pitch not measured |
| `3A` | 25 | 0 | 0 |  | 0 of 3 | envelope changes, noise, pitch beyond bend range, pitch modulation, pitch not measured |
| `3B` | 2754 | 0 | 0 | 0.2% | 2 of 9 | pitch beyond bend range, pitch not measured, shared voice |
| `3C` | 14 | 0 | 0 |  | 0 of 5 | envelope changes, noise, pitch beyond bend range, pitch modulation, pitch not measured |
| `3D` | 2666 | 0 | 0 | 0.8% | 1 of 1 |  |
| `3E` | 150 | 0 | 0 | 0.2% | 3 of 4 | pitch not measured |
| `3F` | 23 | 0 | 0 |  | 0 of 3 | noise, pitch beyond bend range, pitch modulation, pitch not measured |
| `40` | 31 | 0 | 0 |  | 0 of 2 | pitch beyond bend range, pitch modulation, pitch not measured |
| `41` | 568 | 0 | 0 | 0.1% | 2 of 4 | pitch not measured |
| `42` | 86 | 0 | 0 | 0.0% | 1 of 3 | pitch beyond bend range, pitch not measured |
| `43` | 1812 | 0 | 0 | 0.2% | 3 of 7 | pitch beyond bend range, pitch not measured, shared voice |
| `44` | 430 | 0 | 0 | 0.1% | 1 of 3 | pitch not measured |
| `45` | 202 | 0 | 0 | 0.0% | 2 of 6 | pitch beyond bend range, pitch not measured, shared voice |
| `46` | 1706 | 0 | 0 | 0.2% | 1 of 3 | pitch not measured |
| `47` | 1764 | 0 | 0 | 0.6% | 3 of 8 | pitch beyond bend range, pitch not measured, shared voice |
| `48` | 3 | 0 | 1 |  | 0 of 2 | envelope changes, noise, pitch not measured |
| `49` | 349 | 0 | 0 | 0.2% | 0 of 3 | envelope changes, noise, pitch beyond bend range, pitch modulation, pitch not measured |
| `4A` | 156 | 0 | 0 | 0.0% | 0 of 3 | envelope changes, noise, pitch modulation, pitch not measured |
| `4B` | 3275 | 0 | 0 | 0.7% | 3 of 10 | envelope changes, pitch beyond bend range, pitch modulation, pitch not measured, shared voice |
| `4C` | 3388 | 0 | 0 | 0.5% | 2 of 10 | envelope changes, pitch beyond bend range, pitch not measured, shared voice |
| `4D` | 713 | 0 | 0 | 0.0% | 2 of 4 | pitch not measured |
| `4E` | 2170 | 0 | 0 | 0.5% | 3 of 7 | envelope changes, pitch modulation, pitch not measured, shared voice |
| `4F` | 674 | 0 | 0 | 0.1% | 4 of 7 | pitch beyond bend range, pitch modulation, pitch not measured |
| `50` | 5780 | 0 | 0 | 0.5% | 2 of 6 | pitch not measured, shared voice |
| `51` | empty | | | | | |
| `52` | 38 | 0 | 0 |  | 2 of 3 | pitch not measured |
| `53` | 5375 | 0 | 0 | 0.1% | 5 of 9 | pitch beyond bend range, pitch not measured, shared voice |
| `54` | 9155 | 0 | crash | 0.3% | 5 of 11 | pitch beyond bend range, pitch not measured, shared voice |
