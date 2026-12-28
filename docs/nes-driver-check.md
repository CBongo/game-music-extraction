# NES extractors against the games' sound drivers

`tools/nes_driver_check.py` runs the sound code of an NSF file in a small 6502 emulator, notes when the driver starts a note or rest, takes the
pitch from the sound chip's registers, and compares that with the extractor's MIDI files. All 24 Mega Man 2 songs take under 10 seconds.

    python tools/nes_driver_check.py mm2 nes/megaman2/megaman2b.nsf nes/megaman2/mid

Another game needs an entry in `GAMES`: the addresses where its driver starts a note and a rest. The NSF must take the game's own song numbers
(`megaman2.nsf` renumbers them; `megaman2b.nsf` doesn't) and may not use bank switching.

## Mega Man 2 (`gme-cq9.9`, 2026-12-27)

`nes/megaman2/mm2mid.pl`: 19926 notes, all present. All pitches of the squares and the triangle agree, and all starts and lengths except those below.

- **Triplets (fixed):** command `30` makes a note count down three times in two frames. The next note started on time, but the note itself kept its
  full length and overlapped it (`0D`, `0E`, `10`, `16`).
- **"Epilogue" (left):** each voice has its own tempo. Square 2 plays square 1's part 72 ticks later as an echo, so it also slows down later. A MIDI file has
  one tempo, so its last 5 notes are up to 9 frames off.
- **"Heatman" (no error):** the triangle's last note is tied over the loop point, where the file ends.

Not in the MIDI files yet (`gme-cq9.10`):

- **Slides:** command `01` changes the period every frame. On the triangle this makes drums: about 1500 notes, nearly all +16 per frame or faster and 5 to
  20 frames long. They are written as melodic notes among the bass line.
- **Noise:** all notes are written as closed hi-hat, but the game uses about ten different periods, with their own volume and decay.
- **Volume:** all notes have velocity 100. The driver has a level per note (command `03`) and a rise or fall (`07`).
