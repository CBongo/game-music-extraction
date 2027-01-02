# Human research TODO

Work that is **deliberately not agent work**: listening, musical judgment, files only you have, and
posts that need your GitHub identity. Same idea as the file of this name in `ghidra-retro-machines`.

This is a running list. Agents add to it whenever they get stuck on something only you can settle.

## Retiring an answered item

Sections 1-4 hold **only open questions**.

1. `bd comment <id>` the finding on the owning bead. That is what the next session reads.
2. **Delete the item from its section** entirely. Never mark it `- [x]`: a checked box left in place
   looks like open work.
3. **Add a row to the `## Answered` table** at the bottom (`question | answer | bead`), in a few
   sentences. If the answer rules something out, say so there ("do not ...").
4. Remove the `blocked-on-human` label from the bead, if it has one.

You can also just tell an agent the answer; it will do these steps.

**For agents:** a bead that can't move without the owner gets the `blocked-on-human` label *and* an
item here, in the same session. A bead where only one part waits on the owner gets an item but no
label. Propose work from `bd ready --exclude-label blocked-on-human`.

Paths below that are gitignored exist only on the owner's machine.

---

## 1. Listen and look

- [ ] **Name the instruments of four Chocobo Racing songs** (`gme-55b.8`, asked 2026-12-30; any part of the page helps.) Open
  `akao/mid/review/instruments_chocobo_racing.html` (gitignored): 26 sounds from "Mythril Mines", "F.F.VIII Circuit", "Gurugu Volcano" and "Illusion World".
  It works like the other PlayStation pages. The game shares no samples with FF8, so nothing you named there carries over.

- [ ] **Name the instruments of four Chocobo's Dungeon 2 songs** (`gme-55b.9`, asked 2026-12-30; any part of the page helps.) Open
  `akao/mid/review/instruments_chocobo_dungeon2.html` (gitignored): 49 sounds from "Skull Hammer", "Lots of Interesting Things", "Village 3" and "Charge!".
  The drums matter here: the game has them at keys of its own, so most play as the wrong drum until they have names.

- [ ] **Name the instruments of Chocobo's Mysterious Dungeon** (`gme-55b.14`, asked 2026-12-31; any part of the page helps.) Open
  `akao/mid/review/instruments_chocobo_dungeon.html` (gitignored): 42 sounds, among them all drums and 97% of the melodic notes of the whole game. All its songs share
  one set of samples, so this page gives the most for your time. The drums play as the wrong ones until they have names. Each sound has folded suggestions by an audio model: listen first.

- [ ] **Name the instruments of four Front Mission 3 songs** (`gme-55b.11`, asked 2026-12-30; any part of the page helps.) Open
  `akao/mid/review/instruments_front_mission3.html` (gitignored): 71 sounds from "Setup 2", "Setup 1", "Plain (China)" and "A Final".
  Nearly every song in this game has samples of its own, so names help fewer songs than in the other games. Do this one last.

- [ ] **Name the instruments of The Legend of Dragoon** (`gme-55b.12`, asked 2026-12-30; any part of the page helps.) Open `akao/mid/review/instruments_legend_of_dragoon.html`
  (gitignored): 37 sounds from "Last Battle 1", "Dart's Theme", "Sorrow", "Boss Battle 3" and "Long, Long Ago", which play 48% of the melodic notes without a name (13% have one now, from the game's patch numbers). Each has one note, a
  passage alone and the same with the band, and five folded suggestions by an audio model: listen first. Save in the same folder.
  - The sounds are played from the game's samples and envelopes by our own code, without reverb and vibrato. If something sounds plainly wrong, say so.

- [ ] **Name the instruments of Final Fantasy X** (`gme-55b.16`, asked 2026-12-31; any part of the pages helps.) Two pages in `akao/mid/review/` (gitignored), which work like
  the one above, with the folded suggestions. Save each in the same folder.
  - `instruments_ffx.html`: 35 sounds from "Decisive Battle", "Attack", "The Unsent Laugh" and "Aeon Battle", 23% of the melodic notes without a name. Pick a drum if it is one.
  - `instruments_ffx_drums.html`: 25 doubtful drums from "Darkness", "Aeon Battle" and "Illusion". We took them for drums because they have no clear pitch. Pick an instrument if
    one is melodic. This page does more for its length: 36% of the notes of all doubtful drums.

- [ ] **Name the instruments of Final Fantasy Tactics and Xenogears** (`gme-55b.23`, asked 2027-01-02; any part of the pages helps.) Four pages in `akao/mid/review/` (gitignored), which work
  like the two above, with the folded suggestions. Save each in the same folder. Start with the first: it is short and names a whole game.
  - `instruments_fft.html`: 22 sounds, all melodic instruments of Final Fantasy Tactics.
  - `instruments_fft_drums.html`: 5 sounds, all of its drums.
  - `instruments_xenogears.html`: 31 sounds from "Solaris - Eden of Heaven", "One Who Bares Fangs at God", "Singing of the Gentle Wind" and "Flight", 74% of the melodic notes.
  - `instruments_xenogears_drums.html`: 47 sounds from six songs, 91% of the drum notes. Pick an instrument if one is melodic.

- [ ] **What should we call five synth sounds in FF6?** (`gme-9rr.69`, asked 2026-12-30; ~2 minutes.) Five instruments of "Slam Shuffle" are plain synth waveforms that we call
  harpsichord (`low 01`), muted trumpet (`low 02`), jazz guitar (`low 03`), "crystal" (`low 05`) and bass (`low 06`). Keep those names for what they play like, or call them synth leads?

- [ ] **Is "Swing" right for these songs?** (`gme-9rr.67`, asked 2026-12-30; ~3 minutes.) Nine songs whose beats are nearly all long-short pairs are now
  written in plain eighths and marked "Swing". Three PDFs are in `akao/xml/review/2026-12-30-swing/` (gitignored). Name any song that should have 12/8 or triplets.
  - FF7: "Cait Sith's Theme", "Lurking in the Darkness", "Cinco de Chocobo", "Descendant of Shinobi", "Parochial Town". FF8: "Trust Me", "Shuffle Or Boogie".
    FF9: "Tetra Master", "We Are Thieves!"

- [ ] **Do the tremolos and drum rolls read well?** (`gme-9rr.66`, asked 2026-12-30; ~5 minutes.) Five PDFs are in `akao/xml/review/2026-12-30-tremolo/`
  (gitignored): "Gau" (from bar 9), "Monarch on the Shore", "Awakened Forest", "Wyvern" and "Courage and Pride".
  - Four or more 32nds on one pitch become one note with strokes. Would you want fewer, or more, before that happens?
  - Bass drum patterns that fast get strokes too, as in "Steel and Traps". Would you write those out instead?

- [ ] **Do these songs belong in 12/8?** (`gme-9rr.59`, asked 2026-12-30; ~5 minutes.) Songs in 4/4 whose beats are nearly all triplets are now written in 12/8,
  46 in total. Seven PDFs are in `akao/xml/review/2026-12-30-score-check/` (gitignored). Name any song that should go back to 4/4 with triplets.
  - The ones I'm least sure of: "Opening - Bombing Mission" (FF7), "Kuja's Theme" (FF9) and "Kaeru's Theme" (CT).
  - The seventh, "Dancing Beasts", is about something else: its xylophones play lower than a real one can, so they are now written where they sound. Would you call them marimbas?

- [ ] **Are these grace notes, or should they be written out?** (`gme-9rr.65`, asked 2026-12-30; ~3 minutes.) Five PDFs of single parts are in
  `akao/xml/review/2026-12-30-grace/` (gitignored): "Harvest November", "Oh I'm a Flamelet", "The Landing", "Ogre" and Pac-Man's Intermission.
  Notes count as grace notes up to 0.08 seconds. Is that about right, or too many or too few?

- [ ] **Do the slides and trills read well?** (`gme-9rr.60`, asked 2026-12-30; ~5 minutes.) Seven PDFs of single parts are in `akao/xml/review/2026-12-30-slides/` (gitignored).
  - Slides: the bass of "Secret of the Forest", the oboe of "Schala's Theme" (a dip of a semitone at the start of a note, written as a scoop).
  - "You Can Hear the Cry of the Planet" (FF7) has an arpeggio D A D Bb G A that was missing before. Do you hear it in the game?
  - Trills: from six notes on, faster than sixteenths. "Run!", "Orphan of the Storm", "Axe Bring Storm", "Ending 1".

- [ ] **Are these key changes where you would write them?** (`gme-9rr.57`, asked 2026-12-30; ~5 minutes.) Five PDFs are in `akao/xml/review/2026-12-30-keys/`
  (gitignored). Keys are given as major; any may be the relative minor.
  - FF7 "Main Theme": C, E from bar 19, G from 71. CT "To Far Away Times": Db, F from 82. FF8 "Force Your Way": G, B from 37, D from 65.
  - FF9 "Hunter's Chance" has six keys in 130 bars, and SoM "The Boy Aims for Wild Fields" goes C, Db, C, Db, C. Too many, or right?
  - A key lasts at least 8 bars. Would you change for less, or not for so little?

- [ ] **What instruments are these Gradius III arcade sounds? (page 2)** (`gme-cq9.17`, asked 2026-12-28; ~15 minutes, and any part helps.) Open
  `akao/mid/review/instruments_gradius3arc_2.html` (gitignored): 32 sounds from `91`, `9D`, `99`, `A1`, `8E`, `82` and `92`. It works like the first page and saves
  `gradius3arc_2_labels.json`.
  - **Short on time?** `84`, `85`, `9C` and `87` have the most notes.

- [ ] **Do the Gradius III arcade files sound right?** (`gme-cq9.15`, asked 2026-12-28; ~5 minutes.) They are in `arcade/gradius3/mid/` (gitignored). Notes,
  lengths, tempo and levels match the game's driver; the drums are my reading of each sound's pitch and spectrum. About 80% of the notes have an instrument, mostly yours; the others play as piano.
  - Only say if something is plainly wrong. Good ones for the drums: `80`, `8E` (other kit) and `92`, `93` (synthesized drums).
  - Four instruments are my choice from your comments. Say if one is wrong: `16` glockenspiel (`8B`; it plays a melody, so a triangle can't), `68` agogo (`8F`), `3F` choir like `61` (`81`),
    `92` polysynth pad (`8B`).
  - Least sure: a long noise written as a hand clap, often in `8D`, `8E` and `94`.
  - Volumes were measured and corrected later the same day. Are the drums too loud or too soft next to the rest, in `81` for example?

- [ ] **Do the Xenogears and Final Fantasy Tactics files sound right, and what are the untitled songs?** (`gme-55b.22`, asked 2027-01-02; ~15 minutes.) They are in `mid/` in `psx/xenogears` and
  `psx/fft`, their scores in `xml/` beside it (gitignored). Every tick matches the games' driver except for octaves and drums, which I measured from the samples. All parts play as piano until the
  instruments have names (the pages of `gme-55b.23`), so listen only for notes that jump an octave and for drums.
  - Octaves: in Final Fantasy Tactics one instrument is up to five programs, each in another octave. Good ones to try: `12-Trisection`, `77-Battle on the Bridge`, `17-The Impure`.
  - Drums: `0FF-Invasion` and `0DB-Dazil` in Xenogears, `14-Apoplexy` in Final Fantasy Tactics.
  - Titles: 21 songs of Final Fantasy Tactics are called `MUSIC_nn`, as in the PSF rip. Do you know any, or are they unused?

- [ ] **What are these songs of River City Ransom and Super Dodge Ball, and are the drums right?** (`gme-55b.20`, asked 2027-01-02; ~10 minutes.) They are in `mid/` in `nes/rcransom` and `nes/dodge`, their scores
  in `xml/` beside it (gitignored). Notes, lengths and loudness match the games' driver; the titles come from the games' tables, and the drums are my reading.
  - River City Ransom: where do `03`, `0d` to `13`, `04-Place 04` and `05-Places 0b 15 16` play? `04` is a waltz in D.
  - Super Dodge Ball: is `1d` Bean Ball and `1e` a match between two players, or the other way round? What are `1f`, `25`, `2a` and `2b`? Are `1c-Last Match`, `22-Match Won`, `23-Match Lost` and `2c-Ending` right?
  - Drums: in Super Dodge Ball the snare drum has another pitch in each song, and I took the other pitches as toms. Good ones to try: `1b-USSR`, `17-Kenya`, and `07-Simon` in River City Ransom.

- [ ] **What are these Punch-Out!! songs, and do the Zelda II files sound right?** (`gme-55b.19`, asked 2027-01-01; ~10 minutes.) They are in `mid/` in `nes/punchout` and `nes/zelda2`, their scores in
  `xml/` beside it (gitignored). Notes, lengths and loudness match the games' driver; the drums, and the titles named here, are my reading.
  - Punch-Out!!: when do `04`, `08`, `09`, `0a`, `0e` and `1a` play? `1a` repeats, in A minor. Are `05-Title Bout Won`, `06-Bout Won`, `07-Bout Lost`, `1d-Opponent Down` and `1e-Mac Down` right?
  - Zelda II: are `53-Triforce`, `54-Ending`, `56-Zelda Awakes` and `57-Last Boss` right?
  - Drums: Zelda II's only noise is written as a snare drum. In Punch-Out!! I wrote the two long noises as cymbals (`01-Main Theme`, `13-King Hippo`) and the short ones as snares and hi-hats (`09`, `1a`). Do they sound so?

- [ ] **Do the Super Mario Bros. 2 and 3 files sound right?** (`gme-55b.21`, asked 2027-01-01; ~10 minutes.) They are in `mid/` in `nes/mario2` and `nes/mario3`, their scores in `xml/`
  beside it (gitignored). Notes, lengths and loudness match the games' driver; the drums and metre are my reading.
  - Drums in Mario 3: `90-Overworld 2` has a wood block on every eighth, `b0-Bowser` three hand drums written as bongos and a conga, `60-Airship` and `40-Fortress` timpani written as floor toms. What are they?
  - Mario 2 `80-Title` is written in 4/4 at 113 with sixteenths, as a ragtime. Would you write it so?
  - Mario 3 `40-Fortress` is in 3/4, since its phrases have 9 beats and the voices come in 3 apart; the last bar has a beat more.

- [ ] **Do the Konami NES files sound right, and what are these songs?** (`gme-55b.18`, asked 2027-01-01; ~15 minutes.) Contra, TMNT, Castlevania II and Life Force are in
  `mid/` in `nes/contra`, `nes/tmnt`, `nes/cv2` and `nes/lifeforce`, their scores in `xml/` beside it (gitignored). Notes, lengths and loudness match the games' driver; titles, drums and metre are my reading.
  - Titles in TMNT: `73` and `7b` (bosses), `77` (Fanfare), `7f` (Area Clear), `83` (Boss Clear). In Life Force: `22` and `34` have none, and `3a` is called Boss because it starts after a fade.
  - Drums: Life Force has two noises, written as bass drum and snare. Is that how `25-Stage 1` sounds? In TMNT `4e-Title`, falling triangle notes are written as toms.
  - Slides: fast chromatic runs are bent notes now. Does `87-Ending` of TMNT start right?
  - 12/8 or 3/4? I chose 12/8 for Contra `36`, Castlevania II `45`, `49` and `55`, Life Force `25`, `2e`, `37` and `3a`, and TMNT `5f`; and 3/4 for Contra `42`, Life Force `3d` and `40`,
    and TMNT `63` and `67`. Least sure: Contra `42`, Life Force `37` and `3a`. Contra `3a` changes metre and is in 4/4 throughout.

- [ ] **Do the Tetris and Dr. Mario files sound right?** (`gme-55b`, asked 2026-12-29; ~5 minutes.) They are in `nes/tetris/mid/` and `nes/drmario/mid/` (gitignored).
  Notes, lengths, pitch and tempo match the games' driver; the drums are my reading. Only say if something is plainly wrong.
  - `04-Fever` has two short, high drum samples, written as low bongo on beats 2 and 4 and high bongo on 1 and 3. What are they? Try `06-Options` and `07-Title` too.
  - Dr. Mario `01`, `05` and `08`: are "Level 20 Clear", "Game Over" and "Cutscene" the right names?

- [ ] **Do the Legendary Wings files sound right, and what is song `0d`?** (`gme-55b`, asked 2026-12-29; ~5 minutes.) They are in `nes/lwings/mid/` (gitignored).
  Notes, lengths and tempo match the game's driver; the titles come from the game code and the drums are my reading. Only say if something is plainly wrong.
  - `0d` starts in the Danger part after a pause. Is it a boss, or getting away?
  - "Palace" has the least certain drums: a snare on beat 2 and in the second half of the bar, an open hi-hat on beats 1 and 3.

- [ ] **Wizards & Warriors: which song is which?** (`gme-cq9.16`, asked 2026-12-28; ~10 minutes.) The files are in `nes/wizwarr/mid/` (gitignored). Notes, lengths and
  tempo match the game's driver; titles and drums are the open part.
  - Name these: `9e`, `be`, `c6`, `ee`, `f6`, `fe` (loops) and `b6`, `ce`, `de` (one or two seconds). Titles left on OC ReMix's list: "Black Magic Enemy" (boss), "Blue Caves ~ Pink
    Caves", "Red Caves ~ Purple Caves", "Tunnels", "Inside Castle IronSpire", "Thou Hath Rescued the Distressed Damsel", "Start", "Door", "Pick Up a New Item" and "Alarm Clock".
  - Is "Inside the Trees" right for `96`?
  - `be` is written in 6/8 with a snare on the second beat. Does that fit?

- [ ] **Do the Bionic Commando files sound right?** (`gme-cq9.12`, asked 2026-12-28; ~5 minutes.) They are in `nes/bionic/mid/` (gitignored).
  Notes and timing are checked; the drum sounds are my reading. Only say if something is plainly wrong.
  - `03-Area 1,3,4,7`: one noise all through, written as a marching snare drum. `0f-Credits`: hi-hat, snare and falling tom fills.
  - `02-Area 5,6,10`: a steady noise with accents, written as closed and open hi-hat. This is the one I am least sure of.

- [ ] **Do the Mega Man 1 files sound right, and what are these songs?** (`gme-cq9.11`, asked 2026-12-27; ~10 minutes.) The new files are in
  `nes/megaman/mid/` (gitignored), with names like `05-Cutman.mid`. Try "Cutman", "Fireman" and "Gutsman"; only say if something is plainly wrong.
  - Songs `00`, `03`, `04`, `0b` and `0d` have no title. What are they? `0e` is named "Credits", but an older file called it "dr wily final boss bgm".

- [ ] **Do the drums of these Chrono Cross songs sound right?** (`gme-9rr.46`, asked 2026-12-27; ~5 minutes.) Four MIDI files are in
  `akao/mid/review/2026-12-27-cc-drums/` (gitignored): "Time's Grasslands - Home World", "Gale", "Predicament" and "Zelbess". Bass drums, toms,
  closed hi-hats and shakers are named by measurement now, in 27 songs. The snares, cymbals and hand drums are not, so they can still be wrong.
  - The shakers are the least certain, and they are most of the notes. They play as maracas. Only say if something is plainly wrong; no need to
    pick out single drums.

- [ ] **Is this the right wording for repeated swells?** (`gme-9rr.49`, asked 2026-12-28; ~1 minute.) See the strings on page 1 of `akao/xml/review/2026-12-28-dynamics/CT 46 Tyran Castle.pdf`
  (gitignored): two hairpins, then "crescendo pp–mp on each note in 2 beats". Would you write it another way? It is in `swell_text()` in `akao/musicxml_generator.py`.

- [ ] **Are the parts per instrument a good start for editing?** (`gme-9rr.32`, asked 2026-12-27; ~15 minutes.) Open the MusicXML files in
  `akao/xml/review/2026-12-27-hands/` (gitignored) in MuseScore; the Parts button lists a part for each player.
  - SoM "Tell a Strange Tale": would you play from the Flute 1 and Electric Piano parts?
  - Notes that ring are now cut at the next one, with a direction by instrument (`gme-9rr.34`): "con pedale" for pianos and celesta, "let ring" for
    guitars, "l.v." for harp, "legatissimo" for organ and harpsichord. See FF6 "Prelude", "Spinach Rag" and "Dancing Mad 1", CT "Secret of
    the Forest". Are these the words you would write? They are in `RING` in `akao/score_parts.py`.
  - Keyboard notes are divided between the hands by what they do, not only by pitch (`gme-9rr.37`), and clefs change at most twice in a song.
    Right in "Spinach Rag" (left hand in treble clef) and "Dancing Mad 1" (from bar 11)? Known: Mario World "SMWorld 2" bar 5 is
    too wide for the right hand.
  - Strummed chords have a strum sign, and from the fifth in a row "simile" (`gme-9rr.38`): FF6 "Terra" and "Shadow". Right for you?
  - Voices that only imitate an echo are left out, and the part says "with echo", or "no echo" where a long passage has none (`gme-9rr.40`): FF4
    "Prelude", CT "Memories of Green". Right for you?
  - Part names now end with the game's sample number, and samples that share a MIDI instrument have their own parts (`gme-9rr.43`): FF6 "Dancing Mad
    1" has organs `25` and `3B`. Is "Church Organ (25)" the form you want?
  - Trumpets, clarinets, saxes and horns are written in their own key; the Concert Pitch button switches that. Right for you?

- [ ] **Are the instrument changes in the per-voice scores right?** (`gme-9rr.44`, asked 2026-12-27; ~5 minutes.) Open
  `akao/xml/review/2026-12-27-voices/` (gitignored). A change is written above the staff, and quick back and forth gets one text for the passage.
  - SoM "The Boy Aims for Wild Fields" (short fills) and FF6 "Ending 1" (many changes): too many texts?
  - FF6 "Techno de Chocobo" and FF5 "The Decisive Battle": is "alternating:" with the names enough there, or do you need to see which note has which instrument?

- [ ] **Are these samples a piano?** (`gme-9rr.35`, asked 2026-12-27; ~5 minutes.) The community sheet says that these games have a piano, but not
  which sample it is. Listen in the game; a real piano gets a part on two staves, and the right sound in our MIDI files.
  - Secret of Mana `10`: "Color of the Summer Sky", "Where the Wind Ends", "Give Love its Rightful Time" (used in over 18 songs).
  - Seiken Densetsu 3 `2C`: "Legend", "Return to Forever"; `14`: "Electric Talk", "Hope Isolation Pray".
  - Named from the sheet by an agent, tell us if one sounds wrong: SD3 `2D` ("Fable") and `15` ("Rolling Cradle").

- [ ] **Do the NES scores look right?** (`gme-9rr.55`, asked 2026-12-29; ~10 minutes.) Eight PDFs are in `nes/xml/review/2026-12-29/` (gitignored); all songs of
  the eight games are in `nes/*/xml/`.
  - Tetris "Music 3" is written in 3/4, and Bionic Commando `07` (Boss) and Mega Man `03` too. All else is in 4/4 except your two Super Mario Bros. songs. Is any wrong?
    Unsure: Bionic Commando `0a` (Neutral zone, maybe 3/4), Wizards & Warriors `96` (maybe 5/4).
  - "Music 3" has a voice that plays the other one a third of a beat later. Keep it as triplets, or leave it out and write "with echo"?

- [ ] **Do the gradual tempo changes read well?** (`gme-9rr.58`, asked 2026-12-29; ~5 minutes.) PDFs are in `akao/xml/review/2026-12-29-tempo/` (gitignored): FF6 "Magic House",
  FF7 "On That Day, 5 Years Ago", FF8 "Waltz For the Moon" and FF4 "Golbez's Theme". They say "ritardando", "accelerando", "a tempo" and "simile" instead of rows of numbers.
  - "poco" is a change of less than 10%, "molto" one of 35% or more. Do these fit?
  - How far a ritardando goes isn't written if the tempo doesn't stay there, such as before "a tempo" or at the end. Do you want a number there?

- [ ] **Do the arcade scores look right?** (`gme-9rr.56`, asked 2026-12-29; ~10 minutes.) PDFs are in `arcade/xml/review/2026-12-29/` (gitignored): "Sand Storm" by
  voice and by instrument, "Aqua Illusion" (Pac-Man's are settled). The rest are in `arcade/gradius3/xml/`.
  - Metres are estimated: 12/8 for `81 84 88 89 8A 8C 9D 9E A1`, 5/4 for `85`, 3/4 for `8E 92 93`, 4/4 for the others. Which are wrong? They are in `arcade/scores.yaml`.

- [ ] **Do these Final Fantasy X scores read well?** (`gme-9rr.75`, asked 2026-12-31; ~5 minutes.) Open these in `ps2/ffx/xml/` (gitignored):
  - "Darkness" (`412`) is written at 88 with sixteenths; the game has 32nds at 44. Right?
  - "Auron's Theme" (`212`) has chords strummed down and up in turn, now with strum signs. Is that how you hear them?
  - Notes that sound for at most half of their length have a staccato dot, as in "Illusion" (`121`). Too many dots?

- [ ] **Are the estimated chord symbols useful?** (`gme-9rr.61`, asked 2026-12-31; ~5 minutes, low priority.) "Terra" and "Corridors of Time" are in
  `akao/xml/review/2026-12-31-chords/` (gitignored). They are off unless you add `--chords`. "Terra" is settled.
  - "Corridors of Time" is a new version: it knows 7sus4 chords now, and has fewer stray changes. Is it better?
  - They are above the first pitched part. If that is a transposing instrument, they are in its key. Would you rather have them on a part in concert pitch?

- [ ] **Do the scores of the other SNES games look right?** (`gme-9rr`, asked 2026-12-27; ~10 minutes.) Six PDFs are in
  `akao/xml/review/2026-12-27-snes/` (gitignored): F-Zero "Mute City", Mario World "Water" and "SMWorld 2", Lemmings "Lemming1", Gradius III
  "Desert" and "High Speed". The rest are in `snes/*/xml/`.
  - Metre is estimated: 4/4 except Mario World "Water" and Lemmings "Doggie" (3/4), and in Gradius III six songs in 12/8 (`02 08 0C 12 18 24`)
    and "Bubbles" (`04`) in 5/4. Which are wrong? They are in `snes/scores.yaml`, as are keys if you want to set one.
  - Mario World "Water", "Title" and "Cave" have an odd bar (11/16, 7/8, 19/16) at the end of the intro, because the intro is that long. Would you write it another way?
  - Parts are named after the MIDI instruments, and unnamed samples by number, such as "Instrument 0D" (the PDFs still say only "Voice 2"). Naming them is the item about the listening pages below.

- [ ] **Do these two songs sound right with their named instruments?** (`gme-9rr.10`, asked 2026-12-27; ~10 minutes.) FF8 "Force Your Way" and FF9 "Battle 1"
  are in `akao/mid/review/2026-12-27-named/` (gitignored). The bass of "Battle 1" is two octaves lower than before.

- [ ] **Name the instruments on three more PlayStation pages** (`gme-9rr.10` P2, asked 2026-12-27; any part of a page helps.) In `akao/mid/review/` (gitignored):
  - `instruments_ff8_2.html`: 50 clips from "Celebration Jig", "Fithos Lusec Wecos Vinosec", "The Extreme" and "Never Look Back"
  - `instruments_ff9_2.html`: 31 clips from "Vamo' Alla Flamenco", "Eiko's Theme", "Freya's Theme" and "Assault of the White Dragons"
  - `instruments_chrono_cross_2.html`: 68 clips from "The Brink of Death", "Home Termina", "Time of the Dreamwatch" and "Shadow Forest"; 27 are drums, which can wait
  - Each sound has one note, its voice alone and the passage with the band, as on the Chrono Trigger page. The first song teaches the most, and what you have
    named already is left out. Save with the button at the top, in the same folder.
  - New on 2026-12-29: "Suggestions" under each sound holds five guesses by an audio model; clicking one selects it. Listen first, then open them:
    the right name was among the five for 15 of 23 PlayStation samples (`docs/instrument-models.md`), and none of them may be right.
  - **Why it matters:** the games don't name their samples, and automatic guessing was wrong most of the time
    (`docs/akao-psx-instruments.md`). Named voices get the right sound and a name in the score.

- [ ] **Do these organs and guitars sound an octave too high in our files?** (`gme-0r4.9.3`, asked 2026-12-25; ~5 minutes for the first.)
  Compare the song in the game with its extracted MIDI. These samples measure an octave below the note we write (FF6 `1E`: two), but
  that can be a low organ pipe, or a guitar chord, sounding along with it. If one is too high, its `transpose` in `akao/*.yaml` goes down by 1.
  - FF6 organ `25`: "Dancing Mad 1" (song `3B`). FF6 distortion guitar `1E`.
  - FF2 church organ `05`, SoM distortion guitar `14`, CT church organ `16`, FF5 `08` and `1D` (not named).

- [ ] **Compare FF6 Prelude instruments with General MIDI** (`gme-0r4.9.2`, asked 2026-12-25; ~10 minutes.) In
  `instrument-renders/ff3-prelude-native-20261225/` (gitignored), open `review/package/index.html` in the folders `harp`,
  `flute`, `strings` and `choir`. Each has 10 seconds of one instrument, played by the game's own driver, and two General
  MIDI versions of the same notes. Pick the closer one, and say if any is in the wrong octave.
  - Echo and panning are left out of both sides on purpose.
  - Download the judgment and tell an agent where the file is.
  - **Why it matters:** the pitches and times are measured, but nobody has heard the result.

- [ ] **What instruments are these Mario World samples?** (`gme-cq9.4`, asked 2026-12-27; ~8 minutes.) Open `instruments_mario.html` (11 samples) in
  `akao/mid/review/` (gitignored). It works like the F-Zero page: pick the closest General MIDI instrument or drum, press Save, and tell an agent
  where `mario_labels.json` is.
  - **Short on time?** `0D`, `11`, `D0`, `D8` and `D3`.
  - Mario World `D0`-`D8` are drum commands. `D3` and `D4` have a guess from 2001 (high bongo, high wood block); is it right?

- [ ] **What instruments are the Lemmings samples?** (`gme-cq9.8`, asked 2026-12-27; ~20 minutes.) Open `instruments_lem.html` (42 samples, 15 of them
  only drums) in `akao/mid/review/` (gitignored). It works like the pages above; tell an agent where `lem_labels.json` is.
  - **Short on time?** `E8000`, `CF4D0`, `DA17A`, `CC738`, `C92FC`, `EFCC4` and `FC5A8` (two thirds of all notes).
  - `FC7DC`: does it sound as low as the range on the page, or an octave lower? Put it in the comment.

- [ ] **Do the new F-Zero, Mario World, Lemmings and Gradius III files sound right?** (`gme-cq9`, asked 2026-12-27; ~10 minutes.) Play a few from
  `mid/` in `snes/fzero`, `snes/mario`, `snes/lem` and `snes/gradius3` (gitignored). They match the game's drivers, but nobody has listened to
  them. Unnamed samples play as piano. In Lemmings that is every sample, and all drums are snares.
  - Gradius III has your instruments of 2026-12-28. Is the choir (`04`, for example in `0E - (6)Garden`) an octave too high?

- [ ] **How long is a quarter note in the Gradius III songs?** (`gme-cq9.7`, asked 2026-12-27; ~5 minutes.) You changed `ticks` in `g3mus.pl` from
  24 to 16 for all songs. It doesn't change the sound, only where beats and barlines fall. Is 16 right for Desert only, or for others too?
  - Six songs count mostly in 8 and 16 ticks, like Desert: `02`, `08` (Moai), `0C` (Inferno), `12` (Factory), `18` (Boss 3), `24` (King of Kings).
  - The others count mostly in 6, 12 and 24, which fits 24. `1C` and `22` are mixed.
  - Suggestion: 16 for those six and 24 for the rest.

## 2. Things you know and the data doesn't

- [ ] **Do you recognise this Final Fantasy X song?** (`gme-55b.17`, asked 2026-12-31; ~3 minutes, just curious.) `ps2/ffx/mid/ffx080-unknown.mid` (gitignored) is on
  the disc but not in the PSF rip: a melody in 3/4 over a bass and repeated chords. Its instruments are missing from the disc, so it plays as piano and may be an octave off.
  - `ffx142-unknown` and `ffx144-unknown` in the same folder have no title either. Do you know those?

- [ ] **Where are the barlines in these Legend of Dragoon songs?** (`gme-55b.7`, asked 2026-12-30; ~5 minutes.) The files are in `psx/lod/xml/` (gitignored). All are written in 4/4
  from the first beat, but the estimate is unsure about `0F` Boss Battle 2, `15` Valley of Corrupted Gravity, `2B` Sorrow and `66` Lennus's Death. Which note is the first beat of a bar?

- [ ] **Which song is FF9 `66`?** (`gme-9rr.13`, asked 2026-12-25; ~2 minutes.) It is only on disc 4, and it is not in your
  old list. Play `akao/mid/review/66 Unidentified 66.mid` (piano sounds, 120 bpm, about 1:36) and name it. The unused
  soundtrack numbers are 102, 104, 124, 416, 421, 422, 424, 906, 907, 909 and 910.

- [ ] **Which songs are FF7 `0F`, `33`, `42` and `5F`?** (`gme-9rr.24`, asked 2026-12-26; ~5 minutes.) They are on disc 1 but
  not in your title list. Play `FF7 .. Unidentified.mid` in `akao/mid/review/` (gitignored, piano sounds) and name them. `33` and `42`
  are only a few notes long and may be sound effects.
  They are not on the soundtrack: none of the rips in your PSF collection has them.

- [ ] **Which Vagrant Story pieces are these?** (`gme-bkw`, asked 2026-12-26; as many as you like, ~1 minute each.) 71 of the 169
  sequences have no title. They are 35 different pieces: the PSF rip lists 16 sequences as "Unknown" and lacks the rest. Play the files in `akao/mid/review/vs/` (gitignored, piano
  sounds) and name the ones you recognize. Low priority: only the file names depend on it.

- [ ] **Do the two Pac-Man songs sound right?** (`gme-cq9.19`, asked 2026-12-28; ~2 minutes.) `arcade/pacman/mid/` (gitignored). Notes and times match the game. The
  instruments are my choice from the waveforms: ocarina for the nearly pure tone of the opening tune, drawbar organ for the melody of the intermission, synth bass.
  The game is tuned half a semitone sharp: the opening tune is written in C, and the MIDI files bend it up. C sharp would fit as well.

- [ ] **Does Endless Fantasy open on E4 or E5 on the Mockingboard?** (`gme-cq9.23`, asked 2026-12-28; ~5 minutes, low priority.) On 2026-12-13 you heard E4 (329 Hz) in
  AppleWin. The chip's formula gives E5 (659 Hz), and MAME plays E5 with the same data. Octaves are easy to mishear with a square wave, so please compare it with a tuner app or a
  piano. Only the extractor's `-a` option depends on it; the normal files follow the C64 version.

- [ ] **Are these SNES metres right?** (`gme-9rr.4` P2, asked 2026-12-25, shortened 2026-12-28.) SNES song data has no time signatures. These are
  estimates (`docs/metre-estimate.md`), which can't tell 3/4 from 6/8. The first two groups are in the scores already.
  - **New, and unusual:** FF4 Lunar Cave (5/4), FF6 Another World of Beasts (7/8, or 7/4?)
  - **3/4, or 6/8 where marked:**
    - Chrono Trigger: People Who Threw Away the Will to Live, Magus' Castle
    - FF5: Nostalgia, Waltz Suomi, Music Box (6/8), Beyond the Deep Blue Sea
    - FF6: Shadow, Phantom Forest, Wedding 1, Kids Run Through The City Corner
    - Secret of Mana: Secret of the Arid Sands, Dancing Beasts, A Wish, Kind Memories (6/8), One of Them Is Hope
    - SD3: Evening Star, Legend (6/8), Ordinary People
  - **Unsure, still written in 4/4:** are these in three? CT Far Off Promise; FF5 My Home Sweet Home and As I Feel, You Feel; SoM Steel and Traps;
    SD3 Can You Fly, Sister. And are CT Sealed Door and SoM Prophecy in 5/4?
  - 29 songs in 4/4 got a pickup. No need to check them all: just say if one looks wrong.


## 3. Files only you have

- [ ] **What should happen to the uncommitted files in this repo?** (Asked 2026-12-25.) About 200 entries
  in `git status` are not from recent agent work, mostly untracked folders such as `nes/*`, `c64/rds/`
  and `gb/`, plus your comments in `snes/ff3/ff3spc.dis`. Agents leave them alone. Say which to commit,
  which to ignore, and which to keep as they are. Some may contain game data that shouldn't be published.

## 4. Upstream (needs your GitHub identity)

**To post a drafted item,** run this from the repository root:

```bash
python -I tools/upstream-draft.py <bead>
```

It puts the draft on your clipboard: the title, a blank line, then the text. Paste it into GitHub's text field, then
cut the first line into the title field. A draft of a comment has no title, so paste it as it is. The script also
writes `docs/drafts/<bead>.md` (ignored, a throwaway copy) and warns if something is still to be filled in. The bead
holds the master copy, so ask an agent for changes, or edit it there. Tell an agent the number of what you posted.

The items are in the order to post them: the most audible errors first. Twelve pull requests are open already, so
these can wait until some are reviewed.

- [ ] **Open a pull request to vgmtrans that fixes note lengths** (`gme-8lo.6.2.10` P3, asked 2026-12-26; ~2 minutes.) One voice comes in too early in a
  Vagrant Story piece and in Chrono Cross "Birds Ambience". It doesn't depend on the others.
  1. `python -I tools/upstream-draft.py gme-8lo.6.2.10`
  2. Paste into [akao-fixed-length-off](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-fixed-length-off?expand=1).

- [ ] **Open a small pull request to vgmtrans** (`gme-8lo.6.2.8` P4, asked 2026-12-26; ~2 minutes.) It gives the drums at the start of
  FF7 "World Crisis" their drum kit back. It doesn't depend on the others.
  1. `python -I tools/upstream-draft.py gme-8lo.6.2.8`
  2. Paste into [akao-ff7-drum-patch](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-ff7-drum-patch?expand=1).

- [ ] **Open another small pull request to vgmtrans** (`gme-8lo.6.8` P4, asked 2026-12-26; ~2 minutes.) It removes invalid notes from
  "Slam Shuffle" and three other SNES songs.
  1. `python -I tools/upstream-draft.py gme-8lo.6.8`
  2. Paste into [akaosnes-high-notes](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akaosnes-high-notes?expand=1).

- [ ] **Open a pull request to vgmtrans that adds The Legend of Dragoon** (`gme-8lo.15` P4, asked 2026-12-31; ~5 minutes with listening, no hurry.) It reads the
  PSF files of the game and exports MIDI and SF2. Someone asked for it in [320](https://github.com/vgmtrans/vgmtrans/issues/320). It doesn't depend on the others.
  1. Listen first, because nobody has: `akao/xml/review/2026-12-31-dragoon/` has four songs as WAV, with their MIDI and SF2 files. Tell an agent if something is off.
  2. `python -I tools/upstream-draft.py gme-8lo.15`
  3. Paste into [ps1-sssq-format](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:ps1-sssq-format?expand=1).

**Not yet:**

- [ ] **Open a pull request to vgmtrans that stops fades in time** (`gme-8lo.6.2.11` P2, asked 2026-12-29; ~2 minutes.) Volume and pan are wrong for a
  while in 34 songs, 16 of them from FF7, because an old fade runs on. Wait until [988](https://github.com/vgmtrans/vgmtrans/pull/988) is merged:
  this one builds on it.
  1. `python -I tools/upstream-draft.py gme-8lo.6.2.11`
  2. Paste into [akao-end-fades](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-end-fades?expand=1).

Two more pull requests follow when earlier ones are merged: `gme-8lo.6.2.3` after
[984](https://github.com/vgmtrans/vgmtrans/pull/984) and `gme-8lo.6.2.6` after [987](https://github.com/vgmtrans/vgmtrans/pull/987).
[994](https://github.com/vgmtrans/vgmtrans/pull/994) and [989](https://github.com/vgmtrans/vgmtrans/pull/989) change the same function: when either is merged, the other needs a small conflict resolved.
Tell an agent when any of this happens, or when a maintainer comments.

---

## Answered

| question | answer | bead |
|---|---|---|
| Is 12/8 right for Super Mario Bros. 2's `01-Overworld`? | 2027-01-02: 4/4 with swing might make more sense. It is now, with the new setting `feel: swing` in `nes/scores.yaml`. | `gme-55b.21` |
| Are the vgmtrans pull requests for the crash and the drum envelopes open? | 2027-01-01: yes, [994](https://github.com/vgmtrans/vgmtrans/pull/994) and [995](https://github.com/vgmtrans/vgmtrans/pull/995). Nobody has listened to the drums before and after. | `gme-8lo.6.10`, `gme-8lo.6.2.9` |
| Report three bugs to MuseScore | 2027-01-01: posted as [36315](https://github.com/musescore/MuseScore/issues/36315) (swing ratio), [36316](https://github.com/musescore/MuseScore/issues/36316) (tempo with swing) and [36317](https://github.com/musescore/MuseScore/issues/36317) (percussion without a position). | `gme-8kd`, `gme-9rr.72`, `gme-9rr.73` |
| What is FF5's sample `13`, the drone in "Harvest"? | 2027-01-01: a Clavi, not an electric bass; gritty like a distortion guitar, with an envelope like an organ's. | `gme-9rr.69` |
| What instruments are the unnamed F-Zero samples? | 2026-12-31: all 17 named, in `snes/fzero/fzmus.pl`. Their octaves were right already. | `gme-cq9.2` |
| Should Pac-Man's very short notes in "Intermission" be grace notes? | 2026-12-31: yes, that might clear up the score. They are now, and the notes are on sixteenths. | `gme-9rr.77` |
| Are the estimated chords of "Terra" right? | 2026-12-31: yes, nearly all. "Corridors of Time" was more random; its 7sus4 chords were missing. | `gme-9rr.61` |
| Is there a disc image of Front Mission 3? | 2026-12-31: yes, in `psx/fm3` on the drive with the FF7 disc. | `gme-55b.10` |
| May the music folder go into `GME_IMAGE_PATH`? | 2026-12-31: yes, added. `akao/tests/regression.py` now runs all 52 songs. | `gme-55b.3`, `gme-55b.4` |
| Where is the lasting place of the Legend of Dragoon discs? | 2026-12-31: found in `psx/lod` on the drive with the FF7 disc. `lodmus.py` gives the same files from there. | `gme-55b.7` |
| Are the PSF rips of both Chocobo's Dungeon games and Front Mission 3 unpacked? | 2026-12-31: yes, in the music folder, the same as the temporary copies. Final Fantasy X (PS2) is unpacked too. | `gme-55b.4` to `gme-55b.6` |
| Is there a disc image of Legend of Dragoon? | 2026-12-30: all four discs, on `D:` for the moment. Only disc 1 is needed: `DRGN0.BIN` is the same on all. | `gme-55b.7` |
| Where does ACS "Endless Fantasy" change key? | 2026-12-30: it is a fugue. The owner's transcription has the answer (English horn, bar 4) in C minor (as it sounds, checked with the C64 driver: its English horn part is in G minor, `gme-9rr.63`) and goes back to F minor where the subject returns in the bass (bassoon, bar 10). Leaving all of it in F minor, as the detector does, can be argued for too, so nothing was changed. | `gme-9rr.57` |
| Are the shortened parts good to read from? | 2026-12-30: "Play 24 times" is fine for a single bar, and so is "D.S. with repeats" (D.C. where the loop goes back to the beginning). A section played twice needs no "Also bars 12-18"; those labels are gone. Which sections get folded was not commented on and stays. | `gme-9rr.62` |
| Are the FF4 songs in the list really in three? | 2026-12-28: "Illusionary World" in 6/8, "Calbrena", "Into the Darkness" and "Toroian Beauty" in 3/4. "Cecil becomes a Paladin" isn't: 2/4 or 4/4, with the first drum roll as a pickup. Written in 4/4, because the chords change every four beats. | `gme-9rr.4` |
| Are the Chrono Trigger songs in the list really in three? | 2026-12-28: all six. "Guardia Millenial Fair", "Battle with Magus" and "Silent Light" are best in 6/8; "Manoria Cathedral", "Undersea Palace" and "The Brink of Time" in 3/4. The other games are still open. | `gme-9rr.4` |
| Do the dynamics and slurs in the scores help? | 2026-12-28: slurs look good. Levels should reflect the source; an arranger adapts them. Hairpins stay where they are accurate, and "Tyran Castle" may need a more specific text. Its hairpins were too long on long notes, which is fixed for all songs, and equal swells get a text. | `gme-9rr.49` |
| What instruments are the Gradius III arcade sounds on page 1? | 2026-12-28: all 37 named or described; see `%patchmap` and `%samplemap` in `arcade/gradius3/g3arcmus.pl`. The arcade often differs from the SNES version: `1D` is an electric piano, too pure for a clavinet. | `gme-cq9.17` |
| Do the new Mega Man 2 drums sound right? | 2026-12-28: "Flashman" is fine. The "snare" of "Airman" sounds like a high or high-mid tom, and "Powerup" is mainly a melodic tom, not a bass drum. Both changed, with a rule for all songs of this driver (`docs/nes-driver-check.md`). Second round: both toms were still too low, and are higher now. The high tom with snare in "Powerup" is reasonable, and a floor tom is fine in "Credits", though it works as a bass drum. | `gme-cq9.10` |
| Are the quarter notes of Super Mario Bros. the right length? | 2026-12-28: yes. "Castle Complete" is in 6/8. "Water World" could be 3/4 or 6/8: it feels like a waltz, but the notes line up in 6. It stays in 3/4, because the bass repeats every 3 quarters; the 6 is the drums' two-bar pattern. | `gme-cq9.13` |
| What instruments are the unnamed SNES Gradius III samples? | 2026-12-28: `03` synth brass, `07` an electric piano with filtering, `0C` viola (its start is more like a percussive synth), `0E` synth bass, `10` harmonica, `11` a pad (could be a square lead, but it is arpeggiated in the background), `12` clavinet ("buzzy synth"), `04` stays a choir. `06` has no answer; only 81 notes use it. | `gme-cq9.8` |
| Which PlayStation songs come next for naming instruments? | 2026-12-27: the ones that cover the widest range of unknown instruments. `tools/psx_instrument_page.py --next` chooses them. | `gme-9rr.10` |
| Are Chrono Trigger samples `14` and `37` a piano and an electric piano? | 2026-12-27: yes. `14` has the resonance of low grand piano notes, though its higher notes come closer to a plucked electric bass. `37` works better as an electric piano than as a guitar. | `gme-0r4.12` |
| Which kit is right in Chrono Cross "Fates - Gods of Destiny"? | 2026-12-27: both sound fine, and the details can't be told apart by ear in the full mix. The approved kit stays. | `gme-9rr.10` |
| Which candidates in the eight-case listening batch are acceptable? | 2026-12-27: all 24 judged. The ranker's first choice was acceptable in 6 of 8 cases. Results in `docs/instrument-reviewed-calibration.md`. | `gme-0r4.7.1.2` |
| What instruments are the unnamed Chrono Trigger samples? Is `13` a piano? | 2026-12-27: `13` is a piano. `28` bells, `30` a laughing voice, `36` side stick, `39` flowing water, `3B` a clock's tick (wood block), `3C` and `3D` cuica, `31` a short guiro. `29` and `2E` are sound effects and stay without a name. Where the sheet had a close name already (`11`, `22`, `23`, `33`, `35`), it was kept. | `gme-0r4.12` |
| What instruments are the samples of FF9 "Battle 1", FF8 "Force Your Way" and Chrono Cross "Fates"? | 2026-12-27: named on the three pages and applied. The strings of FF8 are used in 42 songs. | `gme-9rr.10` |
| Do big PlayStation songs play right in Sonar now that voices share channels? | 2026-12-27: yes. "Fates", "Force Your Way" and "Battle 1" sound "pretty solid", with nothing too weird. | `gme-9rr.47` |
| Are the octaves right in FF7 "Fighting" and Chrono Cross "Home Village Arni"? | 2026-12-27: "Arni" sounds good. "Fighting" is at least mostly good; the original is too busy to be sure of every voice. | `gme-9rr` |
| Do the scores in `akao/xml/review/2026-12-26/` read better: staccato dots, the flute's range, the bass clef with an 8? | 2026-12-27: the staccato in "Serpent Trench" and "Moon" looks good. "Tell a Strange Tale" looked too low there, but fine in the parts of 2026-12-27. The clef with an 8 is fine wherever it means fewer ledger lines, so it no longer has to halve them. The octaves of "Fighting" and "Arni" can't be judged from a PDF. | `gme-9rr` |
| Is Secret of Mana "Oracle" in the right key? Is "Bike Chase" right now? Do the own-instruments WAV files sound like the game? | 2026-12-27: "Bike Chase" sounds good and the WAV files "quite close to the game". In "Oracle", sample `20` (voice 04, bars 5-13) is percussion, closest to a rim shot; it is mapped to Side Stick. Much of the song is sound effects that won't suit MIDI or notation, so do not spend more on it. | `gme-9rr` |
| Is Chrono Cross "Fates" right with its named drums? Are three Chrono Trigger songs in key? Does your program keep MIDI ports apart? | 2026-12-27: the tom fills are "definitely good", the hand drums better. "Kaeru's Theme" and "Courage and Pride" are right. "Bike Chase" had a bass and a guitar too high, but in a file older than the octave fixes. Cakewalk Sonar ignores the ports, so voices 16 and up share channels with 1-15. | `gme-9rr.45`, `gme-9rr.47` |
| Do SD3 "Little Sweet Cafe", FF6 "Ending 1", FF8 "Force Your Way", FF9 "Battle 1" and Chrono Cross "Fates - Gods of Destiny" sound right as MIDI? | 2026-12-27: the first is fine, "Ending 1" plausible, "Force Your Way" and "Battle 1" OK. "Fates" had the wrong drums where the game has rolling tom fills; its drums are named now, and a new file waits for a listen. | `gme-9rr`, `gme-9rr.45` |
| Do you have FF9 discs 2-4? | Yes. All 54 missing songs were found on them, plus two that were not listed (`66`, `6A`). Files made before 2026-12-25 for the 54 songs, and for `42`, `68`, `69` and `78`, have the wrong title: do not use them. | `gme-9rr.13` |
| Is there an FF7 disc image? | Yes, US disc 1, with its unpacked files and most songs already extracted. 83 of 89 songs extract; six are still to be found. | `gme-9rr.23` |
| Where are the images of FF7 discs 2 and 3? | On `D:`. They have the same songs as disc 1, so the extractor does not need them. "World Crisis" (`61`) and "Staff Roll" (`63`) are on all three discs, in `/MOVIE/STAFF2.BIN`. `52` is "One-Winged Angel": the PSF rip has the same bytes. | `gme-9rr.24` |
| Is the disc-input proposal posted to vgmtrans? | Yes, 2026-12-26, as [discussion 983](https://github.com/vgmtrans/vgmtrans/discussions/983). No answer from the maintainers yet: do not start `gme-8lo.3` or `gme-8lo.4` before there is one. | `gme-8lo.10` |
| What should happen to vgmtrans PR #914? | Closed without merging on 2026-12-26. `vgmtrans-shell` already exports a lone AKAO sequence (`sequence export <index> <path>`), so do not propose that change again. | `gme-4tn` |
| Are the small vgmtrans pull requests open? | Ten of twelve, since 2026-12-26: [984](https://github.com/vgmtrans/vgmtrans/pull/984) to 993, in this order: `gme-8lo.6.2.1`, `gme-8lo.6.2.2`, `gme-8lo.6.2.4`, `gme-8lo.6.2.5`, `gme-1in`, `gme-8lo.6.2.7`, `gme-8lo.6.4`, `gme-8lo.6.5`, `gme-8lo.6.3`, `gme-8lo.6.6`. | `gme-8lo.6.2` |
| Are the scores something you could put on a music stand? | Mostly (2026-12-26): repeats and rhythm notation are good. To fix: octaves that look one too low (`gme-9rr.25`), a bass 8 clef for low bass lines (`gme-9rr.26`), staccato dots (`gme-9rr.27`), and D major for SoM `0D` (`gme-9rr.28`). Do not change FF6 `06` Terra to A-flat minor; G-sharp minor stays | `gme-9rr` |
| Should piano and guitar notes be cut at the next note, and small parts be left out? | Cut them, with a direction that they linger (2026-12-27). The words depend on the instrument, because "legato" was not precise enough. Keep parts with only a few notes: dropping them is the arranger's choice. The two uses of the scores are in `README.md`. | `gme-9rr.34` |
