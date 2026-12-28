# NES extractors against the games' sound drivers

`tools/nes_driver_check.py` runs the sound code of an NSF file in a small 6502 emulator, notes when the driver starts a note or rest, takes the
pitch from the sound chip's registers, and compares that with the extractor's MIDI files. All 24 Mega Man 2 songs take under 10 seconds.

    python tools/nes_driver_check.py mm2 nes/megaman2/megaman2b.nsf nes/megaman2/mid

Another game needs an entry in `GAMES`: the addresses where its driver starts a note and a rest. The NSF must take the game's own song numbers
(`megaman2.nsf` renumbers them; `megaman2b.nsf` doesn't) and may not use bank switching.

## Mega Man 2 (`gme-cq9.9`, `gme-cq9.10`, 2026-12-27)

`nes/megaman2/mm2mid.pl`: 23914 notes, all present. All pitches agree, and all starts and lengths but five.

- **Short loops (fixed):** each voice was played for two of its own loops. A drum loop of a bar or two then fell silent while the melody went on, so about
  4300 notes were missing: nearly all drums of "Airman", "Bubbleman" and both Wily Fortress songs. Now all voices go on until the longest has played its loop twice.
  The check first missed this, because it stopped comparing a voice where our notes stopped.
- **Triplets (fixed):** command `30` makes a note count down three times in two frames. The next note started on time, but the note itself kept its
  full length and overlapped it (`0D`, `0E`, `10`, `16`).
- **"Epilogue" (left):** each voice has its own tempo. Square 2 plays square 1's part 72 ticks later as an echo, so it also slows down later. A MIDI file has
  one tempo, so its last 5 notes are up to 9 frames off.

### Drums and volume

- **Falling triangle notes:** command `01` changes the period every frame. From +15 per frame, the triangle makes a drum. In "Intro 2", "Credits" and "Powerup"
  the one that starts at middle C plays a bass drum rhythm (beats 1, 3 and 3 1/2); the others are toms, mostly in falling runs. On a tick with a snare drum they are part of its
  sound and left out. They have their own track, "Toms".
- **Noise:** nearly every song has a high noise that fades within 4 frames (closed hi-hat; open if it takes more than 8) and a lower one, mostly on beats 2 and 4 (snare).
- **Volume:** the velocity follows the level of command `03`, amplitude 1 to 15. If its bit 4 is clear, the sound chip fades the note itself from full volume:
  "Metalman" has its drums at level 0, and they are loud. Fades within a note (command `07`) and slides of the squares aren't in the MIDI files.
