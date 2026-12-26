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

- [ ] **Do these nine MIDI files sound right?** (`gme-9rr`, asked 2026-12-25; ~20 minutes.) They are in
  `akao/mid/review/` (gitignored). Nothing here has been checked by ear.
  1. `0C Little Sweet Cafe` (SD3): do the voices stay in step through both loops? They used to drift apart.
  2. `53 ...` (FF6 "Ending 1"): most of the song used to be missing. Is the order of sections right?
  3. `0E 110 Force Your Way` (FF8), `07 118 Battle 1` (FF9), `49 303 Fates - Gods of Destiny`
     (Chrono Cross): do you hear a sensible drum kit? FF8 and FF9 drum keys look like General MIDI;
     Chrono Cross often doesn't, so expect odd drums there and say how bad it is.
  4. Those three use more than 15 voices, split over two MIDI ports. Does your player or notation
     program keep the ports apart? If it ignores them, voices 16 and up share channels with 1-15.
  5. `2A Kaeru's Theme`, `2C Bike Chase`, `0C Courage and Pride` (Chrono Trigger) and `0C Oracle`
     (Secret of Mana): are they in the same key as in the game? The driver's transpose command used to
     be ignored. In `0C Oracle` only some passages of two voices moved, so listen for clashes.
  - PSX melodic voices play as piano until someone names their instruments (next item).
  - `akao/mid/review/own-instruments/` has WAV files of the three songs in number 3, and of FF9 "Ruins of
    Madain Sari", with the game's own samples (made with vgmtrans and FluidSynth, 90 seconds each). Do they sound like
    the game?
  - On number 4: FluidSynth is one player that ignores the ports.

- [ ] **What instruments are these?** (`gme-9rr.10` P2, asked 2026-12-25; ~5 minutes per page.) Open
  `instruments_ff9.html`, `instruments_ff8.html` and `instruments_chrono_cross.html` in
  `akao/mid/review/` (gitignored). They hold the samples of FF9 "Battle 1", FF8 "Force Your Way" and
  Chrono Cross "Fates - Gods of Destiny". Pick the closest General MIDI instrument for each clip, leave
  "?" where unsure, press Save, and tell an agent where each `labels.json` is.
  - **Which songs next?** Name the ones you want to play. An agent can make a page for any of them.
  - **Hear them in context:** the WAV files in `own-instruments/` (previous item) play these songs with the same samples.
  - **Why it matters:** the games don't name their samples, and automatic guessing was wrong most of the
    time (`docs/akao-psx-instruments.md`). Named voices get the right sound and a name in the score.

- [ ] **What instruments are these Chrono Trigger samples?** (`gme-0r4.12` P3, asked 2026-12-26; ~10 minutes.) Open
  `akao/mid/review/instruments_ct.html` (gitignored). For each of 20 samples it plays one note, the voice alone, and the same six
  seconds with the band, all recorded from the game. Pick the closest General MIDI instrument or drum, "No instrument" for a sound
  effect, or leave "?". Press Save, and tell an agent where `ct_labels.json` is.
  - **Short on time?** `13` (6,683 notes), `33`, `37`, `1E`, `35` and `26` cover 87% of the notes.
  - **Why it matters:** nobody has named these samples, so they play as piano and the scores call them piano.

- [ ] **Are these scores something you could put on a music stand?** (`gme-9rr`, asked 2026-12-24;
  ~15 minutes.) Five PDFs in `akao/xml/review/` (gitignored, remade 2026-12-25): `06 Terra`,
  `0C Little Sweet Cafe`, `0D Tell a Strange Tale`, `01 119 Fanfare`, `14 2.09 Waltz Suomi`. All drums
  are now on one staff.
  1. Is the rhythm spelled the way you would write it (triplets, ties, rests)?
  2. Are the keys and clefs right?
  3. Are the repeat signs where you expect them?
  4. What would you fix first?
  - **Why it matters:** this sets the order of the remaining work under `gme-9rr`.

- [ ] **Does the FF6 organ sound an octave too high in our files?** (`gme-0r4.9.3`, asked 2026-12-25; ~5 minutes.) Compare
  "Dancing Mad 1" (song `3B`) in the game with its extracted MIDI. The organ sample measures an octave below the note we
  write, but that can be a low organ pipe sounding along with it. If ours is too high, `0x25` in `akao/ff3.yaml` needs `transpose: -1`.

- [ ] **Judge the eight-case instrument listening batch** (`gme-0r4.7.1.2` P2, asked 2026-11-01). Open
  `instrument-renders/reviewed-native-20261101/listening-batch-final/index.html` (gitignored), mark each
  candidate acceptable or not, save `candidate-reviews.json`, and tell an agent where it is.
  - **Why it matters:** without real judgments the instrument ranker has no accuracy figure and its
    thresholds can't be set. Agents must not make these labels up.

- [ ] **Compare FF6 Prelude instruments with General MIDI** (`gme-0r4.9.2`, asked 2026-12-25; ~10 minutes.) In
  `instrument-renders/ff3-prelude-native-20261225/` (gitignored), open `review/package/index.html` in the folders `harp`,
  `flute`, `strings` and `choir`. Each has 10 seconds of one instrument, played by the game's own driver, and two General
  MIDI versions of the same notes. Pick the closer one, and say if any is in the wrong octave.
  - Echo and panning are left out of both sides on purpose.
  - Download the judgment and tell an agent where the file is.
  - **Why it matters:** the pitches and times are measured, but nobody has heard the result.

## 2. Things you know and the data doesn't

- [ ] **Which song is FF9 `66`?** (`gme-9rr.13`, asked 2026-12-25; ~2 minutes.) It is only on disc 4, and it is not in your
  old list. Play `akao/mid/review/66 Unidentified 66.mid` (piano sounds, 120 bpm, about 1:36) and name it. The unused
  soundtrack numbers are 102, 104, 124, 416, 421, 422, 424, 906, 907, 909 and 910.

- [ ] **Which songs are FF7 `0F`, `33`, `42`, `52` and `5F`?** (`gme-9rr.24`, asked 2026-12-26; ~5 minutes.) They are on disc 1 but
  not in your title list. Play `FF7 .. Unidentified.mid` in `akao/mid/review/` (gitignored, piano sounds) and name them. `33` and `42`
  are only a few notes long and may be sound effects.
  - `52` is the largest song on the disc and is in the file `LASTMAP.DAT`. The only soundtrack number without a song is 416. Is it that one?

- [ ] **Are these SNES songs really in three?** (`gme-9rr.4` P2, asked 2026-12-25.) SNES song data has
  no time signatures. An estimate set these to 3/4, or 6/8 where marked; all others are written in 4/4.
  On PSX songs, which state their metre, it made no wrong call but missed 3 of 22. Choosing between 3/4
  and 6/8 is much less certain.
  - **Chrono Trigger:** Guardia Millenial Fair (6/8), Manoria Cathedral, Battle with Magus, Undersea
    Palace, Silent Light, The Brink of Time
  - **FF4:** Illusionary World (6/8), Calbrena, Into the Darkness, Cecil becomes a Paladin, Toroian Beauty
  - **FF5:** Nostalgia, Waltz Suomi, Music Box (6/8), Beyond the Deep Blue Sea
  - **FF6:** Shadow, Phantom Forest, Wedding 1, Kids Run Through The City Corner
  - **Secret of Mana:** Secret of the Arid Sands, Dancing Beasts, A Wish, Kind Memories (6/8), One of Them
    Is Hope
  - **SD3:** Evening Star, Legend (6/8)
  - Which are wrong, which songs are missing (5/4 and 7/8 were not looked for), and which start with a pickup?

## 3. Files only you have

- [ ] **Where are the images of FF7 discs 2 and 3?** (`gme-9rr.24`, asked 2026-12-26.) Only the US disc 1 image has been
  found (`psx/ff7/ff7us-disc1.bin` on `I:`), plus some unpacked files of disc 2. Put the others beside it as
  `ff7us-disc2.bin` and `ff7us-disc3.bin`, or name their paths.
  - **Why it matters:** "World Crisis" (`61`) and "Staff Roll" (`63`) are not on disc 1, so they must be on one of these.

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

- [ ] **Post the disc-input proposal to vgmtrans** (`gme-8lo.10` P1; ~3 minutes.) It holds up `gme-8lo.3` and
  `gme-8lo.4`. It asks whether the maintainers want PS1 disc images read directly, and links to the two RFCs:
  [multi-song](rfc-vgmtrans-multi-song.md) and [compression](rfc-vgmtrans-disc-codec-seam.md).
  1. `python -I tools/upstream-draft.py gme-8lo.10`
  2. Paste into a [new vgmtrans issue](https://github.com/vgmtrans/vgmtrans/issues/new).

- [ ] **Open twelve small pull requests to vgmtrans** (`gme-8lo.6.2` P2, asked 2026-12-25; ~10 minutes.) The branches
  are pushed to your fork, one change each, on current upstream (checked 2026-12-25). For each row, run
  `python -I tools/upstream-draft.py` with its bead, open the link and paste.

  | | bead | open the pull request | wait until |
  |---|---|---|---|
  | 1 | `gme-8lo.6.2.1` | [akao-loop-break-layer](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-loop-break-layer?expand=1) |  |
  | 2 | `gme-8lo.6.2.2` | [akao-vagrant-story-fe1f](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-vagrant-story-fe1f?expand=1) |  |
  | 3 | `gme-8lo.6.2.3` | [akao-repeat-again-forever](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-repeat-again-forever?expand=1) | 1 is merged |
  | 4 | `gme-8lo.6.2.4` | [akao-header-track-masks](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-header-track-masks?expand=1) |  |
  | 5 | `gme-8lo.6.2.5` | [akao-fe0b-operands](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-fe0b-operands?expand=1) |  |
  | 6 | `gme-8lo.6.2.6` | [akao-opcode-operands](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-opcode-operands?expand=1) | 5 is merged |
  | 7 | `gme-1in` | [akao-signed-expression](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-signed-expression?expand=1) | 4 has a number |
  | 8 | `gme-8lo.6.2.7` | [akao-sample-set-regions](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-sample-set-regions?expand=1) |  |
  | 9 | `gme-8lo.6.4` | [akao-last-note-not-tie](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-last-note-not-tie?expand=1) |  |
  | 10 | `gme-8lo.6.5` | [akao-note-release](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-note-release?expand=1) |  |
  | 11 | `gme-8lo.6.3` | [akaosnes-note-release](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akaosnes-note-release?expand=1) |  |
  | 12 | `gme-8lo.6.6` | [suzukisnes-note-release](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:suzukisnes-note-release?expand=1) |  |

  - Numbers 3 and 6 are built on 1 and 5. Give an agent the number of the first one: it goes into the text of the third.
    Number 7 mentions number 4 the same way.
  - Number 8 is the most useful one, so consider opening it first: most FF8 songs lose instruments in current vgmtrans.
    Number 9 (added 2026-12-26) is one line and restores missing notes in 82 of 443 sequences, so it is a good second.
    Number 10 (added 2026-12-26) changes the length of most notes in the FF8-era games, so expect questions about it.
    Number 11 (added 2026-12-26) is the same for the SNES games, mostly FF4 and FF6.
    Number 12 (added 2026-12-26) is the same for Seiken Densetsu 3, Bahamut Lagoon and Super Mario RPG.

- [ ] **Decide what to do with vgmtrans PR #914** (`gme-4tn` P2; <https://github.com/vgmtrans/vgmtrans/pull/914>).
  A maintainer (sykhro) asked on 2026-07-05 whether sequences can't already be exported without a
  collection. They can: `vgmtrans-shell` loads a lone AKAO sequence and `sequence export <index> <path>`
  writes the MIDI without needing a collection. The CLI that reported "not a recognized music file" was
  removed upstream in May 2026. The PR now only adds the option to export through a collection, so I
  suggest closing it. `python -I tools/upstream-draft.py gme-4tn` copies a closing comment.

---

## Answered

| question | answer | bead |
|---|---|---|
| Do you have FF9 discs 2-4? | Yes. All 54 missing songs were found on them, plus two that were not listed (`66`, `6A`). Files made before 2026-12-25 for the 54 songs, and for `42`, `68`, `69` and `78`, have the wrong title: do not use them. | `gme-9rr.13` |
| Is there an FF7 disc image? | Yes, US disc 1, with its unpacked files and most songs already extracted. 83 of 89 songs extract; six are still to be found. | `gme-9rr.23` |
