# NES extractors against the games' sound drivers

`tools/nes_driver_check.py` runs the sound code of an NSF or .nes file in a small 6502 emulator, notes when the driver starts a note or rest, takes the
pitch from the sound chip's registers, and compares that with the extractor's MIDI files. All 24 Mega Man 2 songs take under 10 seconds.

    python tools/nes_driver_check.py mm2 nes/megaman2/megaman2b.nsf nes/megaman2/mid
    python tools/nes_driver_check.py mm1 nes/megaman/megaman.nes nes/megaman/mid
    python tools/nes_driver_check.py bionic nes/bionic/bionic.nes nes/bionic/mid
    python tools/nes_driver_check.py lwings nes/lwings/lwings.nes nes/lwings/mid
    python tools/nes_driver_check.py smb nes/smb/smb.nes nes/smb/mid
    python tools/nes_driver_check.py wizwarr nes/wizwarr/wizwarr.nes nes/wizwarr/mid
    python tools/nes_driver_check.py tetris nes/tetris/tetris.nes nes/tetris/mid
    python tools/nes_driver_check.py drmario nes/drmario/drmario.nes nes/drmario/mid
    python tools/nes_driver_check.py contra nes/contra/contra.nes nes/contra/plain
    python tools/nes_driver_check.py tmnt nes/tmnt/tmnt.nes nes/tmnt/plain
    python tools/nes_driver_check.py cv2 nes/cv2/cv2.nes nes/cv2/plain
    python tools/nes_driver_check.py lifeforce nes/lifeforce/lifeforce.nes nes/lifeforce/plain
    python tools/nes_driver_check.py mario2 nes/mario2/mario2.nes nes/mario2/mid
    python tools/nes_driver_check.py mario3 nes/mario3/mario3.nes nes/mario3/mid
    python tools/nes_driver_check.py zelda2 nes/zelda2/zelda2.nes nes/zelda2/mid
    python tools/nes_driver_check.py punchout nes/punchout/punchout.nes nes/punchout/mid

Another game needs an entry in `GAMES`: the addresses where its driver starts a note and a rest, and for a .nes file the bank and entries of the
sound code. An NSF must take the game's own song numbers
(`megaman2.nsf` renumbers them; `megaman2b.nsf` doesn't) and may not use bank switching.

## Mega Man 2 (`gme-cq9.9`, `gme-cq9.10`, 2026-12-27)

`nes/megaman2/mm2mid.pl`: 23922 notes, all present. All pitches agree, and all starts and lengths but five.

- **Short loops (fixed):** each voice was played for two of its own loops. A drum loop of a bar or two then fell silent while the melody went on, so about
  4300 notes were missing: nearly all drums of "Airman", "Bubbleman" and both Wily Fortress songs. Now all voices go on until the longest has played its loop twice.
  The check first missed this, because it stopped comparing a voice where our notes stopped.
- **Triplets (fixed):** command `30` makes a note count down three times in two frames. The next note started on time, but the note itself kept its
  full length and overlapped it (`0D`, `0E`, `10`, `16`).
- **"Epilogue" (left):** each voice has its own tempo. Square 2 plays square 1's part 72 ticks later as an echo, so it also slows down later. A MIDI file has
  one tempo, so its last 5 notes are up to 9 frames off.

### Drums and volume

- **Falling triangle notes:** command `01` changes the period every frame. From +14 per frame, the triangle makes a tom, on a track of its own, "Toms". Often a noise plays
  at the same time, and the two are one sound. The triangle is always at full level, so the noise's level decides: at 10 to 15 of 15 it is a snare drum, and the tom is
  left out; at 9 or less it is a tom, and the snare is left out. By the owner's ear (2026-12-28), "Airman" (noise at 6 to 8) has a high tom on
  beats 2 and 4, and "Flashman" (14) a snare. That Bb4 in "Airman" and C4 in "Credits" (a floor tom) set the names of the others.
- **No bass drum:** the falling middle C of "Powerup", "Intro 2" and "Credits" was written as one because of its rhythm. In "Credits" it works as one, but the owner is fine
  with a floor tom. "Powerup" is mainly a melodic tom.
- **General MIDI toms sound low:** measured in our SoundFont, Melodic Tom gives 142 Hz at key 60, 190 at 72 and 213 at 76, and the drum kit's High Tom 190. The game's toms fall
  from 261 Hz to 163 in 8 frames (C4), 466 to 225 (Bb4) or 659 to 262 (E5). So "Powerup" has key 72 for its C4, the pitch of the High Tom in "Airman"; its E5 stays at 76.
- **Noise:** nearly every song has a high noise that fades within 4 frames (closed hi-hat; open if it takes more than 8) and a lower one, mostly on beats 2 and 4 (snare).
- **Volume:** the velocity follows the level of command `03`, amplitude 1 to 15. If its bit 4 is clear, the sound chip fades the note itself from full volume:
  "Metalman" has its drums at level 0, and they are loud. Fades within a note (command `07`) and slides of the squares aren't in the MIDI files.

## Mega Man (`gme-cq9.11`, 2026-12-27)

The driver is that of Mega Man 2, `0x100C` bytes later (bank 4, `9000` per frame, `9003` starts a song, song table `9A60`). Both extractors now use
`nes/CapcomSound.pm`. Of 11748 notes in 17 songs all are present, and 11677 start on the right frame. The old `megaman_mid.pl` played each voice only to the end of its first loop and
ignored tempo, ties and triplets: 3646 of the 6243 notes up to its own end matched.

- **Several tempos (left):** at the end of `00`, `04` and "Credits" the voices slow down at different moments. A MIDI file has one tempo, so up to 26
  notes of a voice are some frames off.
- **Vibrato:** 4 notes of "Cutman" and "Bombman" measure a semitone low, because vibrato has already begun on the first frame. They are right.
- **Drums:** volume and fade don't tell the noises apart, so `megaman_mid.pl` has a rule. Periods 3 and 6 are hi-hat and 9 is snare. Period 5 is the snare on
  beats 2 and 4 in most songs, and hi-hat in `03`, "Cutman", `0D` and "Dr. Wily 2", where it is the steady beat. In `00` and `04`, short pieces with one
  noise all through, snare is a guess.

## Bionic Commando (`gme-cq9.12`, 2026-12-28)

The driver is that of Mega Man 2 at the same addresses (bank 12, `8000` per frame, `8003` starts a song, song table `8A50`). Only its variables are
elsewhere (from `00` instead of `E0`), and one value of the pitch table differs. `bionic_mid.pl` now uses `nes/CapcomSound.pm`. All 15562 notes of 21 songs
are present, with the right start and length. Of the old output, 6511 of 8211 notes matched.

- **Songs `40` to `44` (fixed):** the boss dialogue, the three intro parts and the ending were empty files, because the old script read only 64 entries of the song table.
- **An odd pitch in the game:** the table has `36F` for the low B flat, where both Mega Man games have `3BF`. The game plays it about half a semitone above B. One note
  of "Area 12" uses it (square 2, `9475`). The MIDI file has the B flat, as the song data says.
- **Vibrato:** 4 notes of "Area 5,6,10" measure a semitone low, as in Mega Man.
- **Drums:** no triangle drums. Most songs have one noise, in the rhythm of a marching snare drum. In the mixed songs, period 3 is hi-hat, 5 is snare and the
  others, mostly in falling fills, are toms. In "Area 5,6,10" a steady noise with accents is written as closed and open hi-hat, which is a guess.

## Legendary Wings (`gme-55b.1`, 2026-12-29)

The driver is that of Mega Man 2, `0x1000` bytes later (bank 5, `9000` per frame, `9003` starts a song, song table `9A50`), with its variables from `DA` on.
`nes/lwings/lwings_mid.pl` uses `nes/CapcomSound.pm`. All notes of 15 songs are present but one of 14017, at the very end of "Lucky".

- **"Ending" (left):** square 2 plays square 1's part later as an echo, so it also slows down later. A MIDI file has one tempo, so its last 12 notes or so are up to 3 frames off.
- **"Lucky" (left):** fast triplets of the squares are up to 1.3 frames off, because the driver counts whole frames. The check then pairs some with their neighbours.
- **Titles:** from the code that starts the songs. `02` plays with the text "WE HAVE CLEARED THIS AREA", `01` with "GAME OVER", `00` with the high scores after it. The areas start song 4 + area
  (`D32F`). The side-scrolling parts take theirs from `AE7A` (bank 3) by their kind: palace, danger, lucky. `03` starts where the vertical part stops scrolling, `0e` near the end of
  the side-scrolling one. `04` belongs to the scrolling text at `F8D7`. `0d` starts in the danger kind after a pause, and waits for the owner.
- **Drums:** a guess from pitch and rhythm: noise periods 1 to 5 are hi-hat and 7 to 10 snare. In "Palace" period 1 is on beats 1 and 3 (open hi-hat), and 5 is the snare.

## Super Mario Bros. (`gme-cq9.13`, 2026-12-28)

The driver has no entry to start a song: the game sets a bit of `$FC` (events, songs `00` to `07`) or `$FB` (levels, `08` to `0F`), and the driver runs at `F2D0`.
`nes/smb/smbdis.txt` has the owner's comments on it. The old files matched in 2246 of 2279 notes; now all 2273 notes of 14 songs match (each is played once through).

- **"Hurry Up" (fixed):** the game adds 8 to the song's offset into the table of note lengths. The script set it to 8.
- **Last notes (fixed):** square 2 ends the song for all voices. In `02` and "Castle", square 1 held its last note longer.
- **Quarter notes (fixed):** in the first three length tables, entry 4 is a whole note, not a quarter. "Water World" is a waltz.
- **Song titles:** `08` can't be played, because the game takes the chain from `10` on for the level theme. `0C` is the cloud bonus stage, `0D` the pipe intro, `0E` the
  star, with the same data as `0C`. `07` and `0F` are silence.
- **Text listings (fixed):** all lengths were from the first table.
- **`binmode` (fixed):** without it, Perl on Windows changes the bytes `0D 0A` in the game file, and the script never ended.
- **Not in the MIDI files:** the squares fade by a table, and a triangle note shorter than 18 frames sounds for about 8 at most in the level and event songs.

## Wizards & Warriors (`gme-cq9.16`, 2026-12-28)

An early Rare driver in PRG bank 0 (32 KB): `ECEF` starts the song in A, `EE55` runs per frame, voice pointers at `EC6F`. Song numbers go from `86` to `FE` in steps of 8.
All 3420 notes of 15 songs match (once through the longest voice). Of the old files, 2165 of 2970 notes did.

- **Tempo (fixed):** command `09` sets the frames per tick. The script printed it but ignored it, so `9e` was three times too fast at the start, and "Register Your Initials" twice.
- **Drums (fixed):** the noise track was always empty (it tested a variable that is never set). Four songs have noise, all of it high. The lower noise in `be`, on the second beat
  of each bar, is written as snare, the rest as closed hi-hat, or open if it takes more than 8 frames to fade. That is a guess.
- **Short loops (fixed):** a voice with a short loop stopped after one pass, as the drums of `8e` did after 1 of 24. They go on until the longest voice is done.
- **Rests:** the driver does nothing on a rest, so a note without fade or length limit goes on. The script adds those rests to the note. Notes with volume 0 are left out.
- **Volume:** velocity follows the volume register, as for Mega Man 2.
- **Text listings (fixed):** A, A# and B were named an octave too low, and all triangle notes an octave too high.
- **Titles:** from OC ReMix's list, where the game code or the length shows which song it is: `86` is started for the title screen, `8e` and `96` head the table of songs by area (`C9CD`),
  `a6` plays when health is below 4, `e6` lasts 16 seconds and `ae` 25. The others wait for the owner. `d6` is silent and gets no file.
- **Not in the MIDI files:** most square notes fade within half a second, and many triangle notes sound for 6 or 16 frames only.

## Tetris and Dr. Mario (`gme-55b.2`, 2026-12-29)

Nintendo's Tetris and Dr. Mario have one driver (music by Hirokazu Tanaka), at other addresses. `nes/TanakaSound.pm` reads both and explains the song format; `tetris_mid.pl` and
`drmario_mid.pl` give it the addresses, titles and drums. The game puts the song number, from 1, in `06F5`; the driver runs at `E000` (Tetris) and `D470` (Dr. Mario).
All notes of 10 and 11 songs match in start, length and pitch, and so do the drums.

- **Commands for all voices:** transposition (`9C`) and the table of note lengths (`9E`) act on every voice at once, so the module plays the song a frame at a time, as the driver does.
- **Tempo:** entry 2 of the table of note lengths is taken as a quarter note. The fast versions of Tetris's Music 1 to 3 are the same patterns with another table.
- **Tetris titles:** `02` starts after a finished B-type game, `09` on the high score screen, `0a` in the ending. No code starts `01`, which TCRF takes for a title theme.
- **Dr. Mario titles:** the tables at `A264` and `A261` give the songs of a level and of its end by the chosen music. `0b` starts when a two-player match is won, `0c` in the scene with
  the UFO. `08` and `01` are in a table of scenes (`A095`). Which of the two is which is a guess, as is `05`, "Game Over". The names are those of the published soundtrack.
- **Tetris drums:** only noise, with three pitches (4, 7, 0A) that all fade within 4 frames: hi-hat, and snare for the two lower ones, mostly on beats 2 and 4 or off the beat.
- **Dr. Mario drums:** two samples at two speeds each. `40` (180 Hz) on beats 1 and 3 is a bass drum and `80` (540 Hz, 78 ms) on 2 and 4 a snare. "Fever", "Options", "Title",
  "Fever Clear" and "VS Game Over" mostly have `20` (540 Hz, 36 ms) and `60` (720 Hz, 58 ms) instead, written as low and high bongo: a guess. They come with the highest noise (0).
  All noise is hi-hat.
- **Not in the MIDI files:** vibrato and pitch slides, the fade of the squares (velocity is the loudest level of the first frames), and triangle notes that stop early.

## Scores (`gme-9rr.55`, 2026-12-29)

`python tools/midi_scores.py nes/smb` (or another game folder) writes scores from the MIDI files with the score writer of the AKAO extractor. The extractors put the markers
`loopStart` and `loopEnd` in the files, from the voice that is done last, so that loops become repeats. Metres are in `nes/scores.yaml`.

- **The jump isn't always on a barline.** Where a voice repeats another a little later as an echo (Tetris "Music 3", Bionic Commando `05`), its loop is late too; `barline`
  in the YAML file says where the bars are. Dr. Mario `01` and `08` get one bar of another length, because the parts before the loop aren't whole bars.
- **Wizards & Warriors:** shorter loops of single voices are written as they sound during the first pass of the longest one. `9e` and `96` have loops of 92 2/3 and 19 quarter
  notes, so their bars are uncertain.
- **Legendary Wings "Lucky"** has no repeat: its voices drift apart by a few frames.
- **Slower by note lengths:** "Castle Complete" ends with longer notes. Its extractor writes even notes, tempo changes and the text "ritardando", which the score shows.

## Konami: Contra, TMNT, Castlevania II and Life Force (`gme-55b.18`, 2027-01-01)

Four games have versions of one driver. `nes/KonamiSound.pm` reads them all; the script in each game's folder gives it the addresses, titles and drums. A song is a few consecutive
entries of the table of sounds, one for each voice, and its number here is the first of them.

| Game | Bank | Sounds | Envelopes | Start of a song, each frame |
|---|---|---|---|---|
| Life Force | 3 | A680 | | FDAC, 8001 |
| Contra | 1 | 88E8 | 8001 | 879B, 80D5 |
| Castlevania II | 0 | 8137 | 8B3A | A29B, 967D |
| TMNT | 0 | 918B | BEB0 | 9057, 8644 |

The scripts write two sets. `perl contra_mid.pl plain` writes `plain/`, every note as the driver plays it: this is what to compare. Without `plain` they write `mid/`, with effects
made of notes joined again (below). Results for `plain/`, velocity of the squares included:

| Game | Songs | Notes | Differences |
|---|---|---|---|
| Life Force | 12 | 13258 | 1 more in ours, a last frame |
| Contra | 11 | 16590 | none |
| Castlevania II | 9 | 7615 | 39 keys, 12 velocities |
| TMNT | 16 | 14673 | 5 single frames at the end of a song or loop, 65 keys |

- **The keys that differ** are notes that start below and slide up (command `EB` in TMNT and Castlevania II). The check reads the pitch early; the key in the file is where they arrive.
- **The 12 velocities** are one level off: the release begins before the envelope's peak.
- **Commands:** `0n`-`Bn` note and length, `Cn` rest, `Dn` frames per unit and the sound of the voice, `E0`-`E5` octave, `FD` call, `FF` end or return. Repeats are `FE n address`
  in Life Force and Contra, and `FB` ... `FE n` in the other two. The rest of `E6`-`FC` differs by game; `command()` in the module has the list.
- **Joined in `mid/`:** the same pitch again within 2 frames is one note that swells; a fast run in semitones is a slide, written as pitch bends; a triangle that falls by more than
  5 semitones at once is a tom, in a track of its own; a drum of up to 2 frames sounds together with the next. Runs of 3 frames along a scale are real notes.
- **Drums** are named from the decoded samples and from where they fall in the bar: bass drum and snare are mostly samples, the hi-hat is noise. Contra's noise `02` is a tick of 2 frames, so a hi-hat,
  although the disassembly of the game calls it a bass drum. Life Force has only two noises, written as bass drum and snare.
- **Titles:** the stage songs come from the tables of the games (TMNT `7:CC0C`, Life Force `7:FB2A`). TMNT's bosses and jingles, and Life Force `22`, `34` and `3a`, are open.
- **Metre:** many songs are in triplets, and are in 12/8 in `nes/scores.yaml` if their beats or drums show it.

## River City Ransom and Super Dodge Ball (`gme-55b.20`, 2027-01-02)

Both have Technos's own driver at `8000`, nearly the same. `nes/TechnosSound.pm` reads both and explains the song format. All 18296 notes of 18 songs of River City Ransom match in start, length, pitch and
loudness, and 21588 of 21592 of 20 songs of Super Dodge Ball. The other 4 are drums that the driver plays at loudness 0 (songs `1c` and `2a`), so they aren't in the files.

| Game | Bank of 16 KB | Songs | Start of a song, each frame | Number of the song |
|---|---|---|---|---|
| River City Ransom | 5 | 8800 | 8000, 8003 | 07FF |
| Super Dodge Ball | 0 | 8780 | 8000, 8003 | 0701 |

- **Tempo:** each frame the driver adds the tempo to a byte, and a tick passes when that overflows. Lengths are whole ticks, 12 to a quarter note (16 in "Iceland" and "Kenya"), so the files have exact note values.
  The driver's first tick is shorter than the others; the check moves its notes for that.
- **Ties and slurs:** a note that isn't let go before the next one doesn't start that one's envelope again. The same pitch again is one note in the files.
- **Pitch:** all notes are 24 cents flat.
- **Loops:** the song repeats where the state of all voices does. In River City Ransom `04` and `05` the drums have a loop of another length, and everything together would repeat only after 15 and 16 times. They have
  the loop of the other voices, with the drums of the first time.
- **Second square of River City Ransom `0f`:** the song doesn't set its sound, so the game takes that of the song before. The file has that of the other square.
- **Super Dodge Ball titles:** the table at `F36B` has the song of each court, and `F289` the court of each match. The matches are against the All Stars, England, India, Iceland, China, Kenya, Japan and the USSR, in that
  order; only Iceland's court has less friction (`3:A524`). `1c` is for the match after those. `20` starts right before a match, `22` or `23` after one, `29` in the menus, `2c` in the scene with many tempo changes at the end.
- **River City Ransom titles:** the table at `F057` has the song of each place, `02` for most and `06` for the last seven. The one at `9:B9AF` has that of each boss, in the order of their names: `09` from Moose to Otis,
  `08` Ivan and Tex, `0a` Randy and Andy, `07` Simon, `0b` Cyndi and one more. `01` plays while Select changes the character.
- **Drums:** all are noise. A burst of 3 frames at the lowest pitch is the bass drum, a soft one the hi-hat. One loud noise is the snare drum and, at other pitches, the toms: the pitch on beats 2 and 4 is the snare drum.
- **Not in the MIDI files:** the fade of the notes, a few hardware sweeps (command `D4`), and a whistle in Super Dodge Ball's `2c` (`D9`).

## Zelda II and Punch-Out!! (`gme-55b.19`, 2027-01-01)

Both have descendants of the driver of Super Mario Bros., with segments as in Super Mario Bros. 2 and 3, so `nes/KondoSound.pm` reads them too. All 4920 notes of the 17 songs of Zelda II and all 4042 of the
22 songs of Punch-Out!! match in start, length, pitch and loudness. Zelda II has a [disassembly](https://github.com/FiendsOfTheElements/z2disassembly) (CC0), which shows where the game starts its songs.

| Driver | Banks of 8 KB at 8000, A000, C000, E000 | Entry | Periods | Lengths | Lists of segments |
|---|---|---|---|---|---|
| Zelda II | 12, 13, 14, 15 | 9000 | 9190 | 914D | A000, A3CA, A62F, A936 |
| Zelda II, title | the same | 8000 | 8090, from note 4 on | 8084 | 84DA |
| Punch-Out!! | 8, 13, 14, 15 | 8000 | F53C | F5BC | 9000 |

- **Notes:** in the game part of Zelda II one byte holds a note and its length, as for square 1 in Super Mario Bros. The title and Punch-Out!! have bytes from `80` on for the length. Entry 3 of a table of lengths is a quarter note.
- **Headers:** table of lengths, address of square 2, then the places of triangle, square 1 and noise from there. The title and Punch-Out!! also have a sound for each square.
- **Zelda II song numbers:** the high digit is the kind of place (`0707`), the low one the bit of `EB`. Song 1 is the intro of song 2, which repeats. The title goes through five songs and back to the second.
- **The title's echo:** in the first part square 1 has no track. The driver gives it the notes of square 2, 8 frames later. Both get louder with each note.
- **Punch-Out!! titles:** the song is in `F6`. The fighters' scripts start songs with the command `EC`, and the byte after it is 4 times the song, plus 2. The intros come from the scripts in the banks of their fighters
  (two fighters with similar pictures share one); `10` is also for Great Tiger and Super Macho Man. Songs `05` to `07` are the script's endings, and `1d` and `1e` its two counts. `0d` is the same as `03`.
- **Drums:** Zelda II has one short noise in the game, in the rhythms of a snare drum. Punch-Out!!'s drums are all noises; which drum each one is, is my reading.
- **Not in the MIDI files:** the small vibrato and the fade of the squares, and triangle notes that stop early (Zelda II's bass sounds for 8 frames at most). A rest doesn't silence a square in Zelda II; the note before it fades on.

## Super Mario Bros. 2 and 3 (`gme-55b.21`, 2027-01-01)

The two games have nearly the same driver (music by Koji Kondo). `nes/KondoSound.pm` reads both and explains the song format. All 3196 notes of the 14 songs of Mario 2 match in start, length, pitch and
loudness, and all but 4 of the 6468 notes of the 34 songs of Mario 3. Mario 3's driver has labels in the [disassembly by Southbird](https://github.com/captainsouthbird/smb3) (`prg031.asm`).

| Game | Banks of 8 KB at 8000, A000, C000, E000 | Lengths | Offsets and headers of segments | First and last segments, loops |
|---|---|---|---|---|
| Mario 2 | 4, 5, 14, 15 | 8F00 | 9000, 9000 | 9103, 910C, 9115 |
| Mario 3, `01`-`0f` and `f1`-`f7` | 30, 28, 29, 31 | E874 | A740, A76C | A86C, A87B, A88A, from song 1 on |
| Mario 3, `10`-`c0` | the same | the same | B400, B42D | B52F, B53B, B547, from song 10 on |

- **Song numbers** are what the game writes to the variable that starts them: `0600` in Mario 2, `04F5` in Mario 3. `f1` and on are the bits of a second one (`0603`, `04F4`), mostly jingles.
- **Segments:** a song is a chain of them. All voices go on to the next segment when the track of square 2 ends, and each segment has its own table of note lengths, so its own tempo.
- **The 4 notes left out** are in Mario 3's Ending. Square 1's track is a frame shorter than square 2's there, so the driver reads on and starts one more note for that frame. The 4 lengths, 1 level and
  4 of the 7 pitches that differ are the notes next to them. The other 3 pitches are slides in Overworld 2 (command `FF`): the file has the pitch where they arrive, and a pitch bend.
- **Tempo:** entry 8 of a table of note lengths is a quarter note. Lengths are rounded to whole frames, so some segments are a few frames too long; they are written a little faster instead.
- **Mario 2 titles** come from the code that starts the songs: the table of areas at `F0F4` (overworld, underground, boss, Wart, subspace), and the places that start the others.
  The jingle of the mushroom is also that of the warp and of the bonus chance. Mario 3's titles are those of the disassembly.
- **Samples:** Mario 2's songs have one percussion track, which plays samples in `04` and `10` and noise in all others. Mario 3's samples 3, 10, 11 and 13 are in bank 10, which the levels have at C000.
- **Drums:** sample 1 of Mario 3 (31 ms, 95 Hz) is a bass drum. 3 falls on beats 2 and 4 with the long noise, written as a snare. 5 (963 Hz) is written as a wood block, 6, 7 and 12 as bongos and a conga, 8 and 9
  as congas, 2, 10 and 11 as toms, and the timpani 14 and 15 as floor toms. Mario 2's noise `10` is beyond the end of a table, and becomes a noise that fades within 4 frames.
- **Not in the MIDI files:** the fade of the squares (the velocity is the loudest level of the first frames; notes fall silent after 63 frames), triangle notes that stop early, and the faster
  versions of Mario 3's songs when the time is running out.
