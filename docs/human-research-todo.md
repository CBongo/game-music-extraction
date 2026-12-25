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

- [ ] **What instruments are these?** (`gme-9rr.10` P2, asked 2026-12-25; ~5 minutes per page.) Open
  `instruments_ff9.html`, `instruments_ff8.html` and `instruments_chrono_cross.html` in
  `akao/mid/review/` (gitignored). They hold the samples of FF9 "Battle 1", FF8 "Force Your Way" and
  Chrono Cross "Fates - Gods of Destiny". Pick the closest General MIDI instrument for each clip, leave
  "?" where unsure, press Save, and tell an agent where each `labels.json` is.
  - **Which songs next?** Name the ones you want to play. An agent can make a page for any of them.
  - **Why it matters:** the games don't name their samples, and automatic guessing was wrong most of the
    time (`docs/akao-psx-instruments.md`). Named voices get the right sound and a name in the score.

- [ ] **Are these scores something you could put on a music stand?** (`gme-9rr`, asked 2026-12-24;
  ~15 minutes.) Five PDFs in `akao/xml/review/` (gitignored, remade 2026-12-25): `06 Terra`,
  `0C Little Sweet Cafe`, `0D Tell a Strange Tale`, `01 119 Fanfare`, `14 2.09 Waltz Suomi`. All drums
  are now on one staff.
  1. Is the rhythm spelled the way you would write it (triplets, ties, rests)?
  2. Are the keys and clefs right?
  3. Are the repeat signs where you expect them?
  4. What would you fix first?
  - **Why it matters:** this sets the order of the remaining work under `gme-9rr`.

- [ ] **Judge the eight-case instrument listening batch** (`gme-0r4.7.1.2` P2, asked 2026-11-01). Open
  `instrument-renders/reviewed-native-20261101/listening-batch-final/index.html` (gitignored), mark each
  candidate acceptable or not, save `candidate-reviews.json`, and tell an agent where it is.
  - **Why it matters:** without real judgments the instrument ranker has no accuracy figure and its
    thresholds can't be set. Agents must not make these labels up.

## 2. Things you know and the data doesn't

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

- [ ] **Do you have FF9 discs 2-4?** (`gme-9rr.13` P2, asked 2026-12-25.) Disc 1 holds only 57 of the 111
  songs that were listed. The other 54, including "Terra", "You're Not Alone!" and "Dark Messenger",
  were set up to extract a different song under their title, so they have been taken out. Put the images in
  `psx/ff9/` in your image folder (`GME_IMAGE_PATH`). Any file you got for those 54 from this extractor holds the wrong song.

- [ ] **Is there an FF7 disc image?** (Asked 2026-12-24.) None was found on this machine, so FF7 is the
  one AKAO game with no checks at all, and changes to shared code go into it untested. Put it at
  `psx/ff7/ff7us-disc1.bin` here or in your image folder, or name its path. It is also needed to finish
  `gme-8lo.4` (reading songs straight from the FF7 disc).

- [ ] **What should happen to the uncommitted files in this repo?** (Asked 2026-12-25.) About 200 entries
  in `git status` are not from recent agent work, mostly untracked folders such as `nes/*`, `c64/rds/`
  and `gb/`, plus your comments in `snes/ff3/ff3spc.dis`. Agents leave them alone. Say which to commit,
  which to ignore, and which to keep as they are. Some may contain game data that shouldn't be published.

## 4. Upstream (needs your GitHub identity)

- [ ] **Post the disc-input proposal to vgmtrans** (`gme-8lo.10` P1). It holds up `gme-8lo.3` and
  `gme-8lo.4`. Both RFCs are written: [multi-song](rfc-vgmtrans-multi-song.md) and
  [compression](rfc-vgmtrans-disc-codec-seam.md). Before posting, check that this repo is public, or
  paste the RFCs in, because the links must work for the maintainers. Draft:

  ```markdown
  **Title:** Reading PS1 disc images directly: is there interest?

  I'd like to add loading of raw PS1 disc images, starting with the AKAO games (FF7, FF8, FF9, Chrono Cross), so songs can be exported without a PSF rip. Before writing much C++ I'd like to know whether you want this upstream, and settle a few design points that are costly to change later:

  1. **Many songs from one file.** The existing scanner and matcher should already produce one collection per song. What's missing is names. I'd supply titles through `IndexedMetadataHintProvider`, as `NDSScanner` does. Is a flat, well-named list acceptable to start with?
  2. **Game-specific compression.** FF7 and FF8 compress their music data. I'd decode it in the loader, driven by a small per-game data file, so format scanners stay unchanged. Would you prefer to extend the MAME-style JSON or use something separate?
  3. **Scope.** Would you take a generic PS1 disc-image loader as its own PR first?

  Longer write-ups: [link to multi-song RFC], [link to compression RFC].
  ```

- [ ] **Open six small pull requests to vgmtrans** (`gme-8lo.6.2` P2, asked 2026-12-25; ~10 minutes.) The branches
  are pushed to your fork. [vgmtrans-akao-prs.md](vgmtrans-akao-prs.md) has a link, title and text for each, in order.
  Four can be opened now. Numbers 3 and 6 are built on 1 and 5, so wait until those are merged. Tell an agent the PR numbers.

- [ ] **Decide what to do with vgmtrans PR #914** (`gme-4tn` P2; <https://github.com/vgmtrans/vgmtrans/pull/914>).
  A maintainer (sykhro) asked on 2026-07-05 whether sequences can't already be exported without a
  collection. They can: `vgmtrans-shell` loads a lone AKAO sequence and `sequence export <index> <path>`
  writes the MIDI without needing a collection. The CLI that reported "not a recognized music file" was
  removed upstream in May 2026. The PR now only adds the option to export through a collection, so I
  suggest closing it. Draft:

  ```markdown
  You're right, thanks. I was working from `vgmtrans-cli`, which only exported collections. With the shell's `sequence export`, a standalone AKAO sequence exports fine, so I don't need this change. Closing.
  ```


---

## Answered

| question | answer | bead |
|---|---|---|
| *(none yet)* | | |
