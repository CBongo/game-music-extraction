# vgmtrans AKAO pull requests, ready to open (`gme-8lo.6.2`)

Six small fixes to vgmtrans's PlayStation AKAO parser, each on its own branch of the fork (`CBongo/vgmtrans`), based
on upstream `8978a601` (2026-12-25). Open them in this order. Each link opens GitHub's form; paste the heading
(without its number) as the title, and the block as the text.
Replace `#TODO` with the number of the pull request it refers to.

**Tested with** 377 sequences: all configured songs of FF8 (83), Chrono Cross (68) and FF9 disc 1 (57), and 169 from
Vagrant Story, exported to MIDI by `vgmtrans-shell` before and after each change. With all six, every sequence
exports (351 did before), none is lost, and 40 of those 351 change. FF8 `52` and Chrono Cross `40` then have the same notes as
GME's own output, apart from repeated or slid notes that GME joins and vgmtrans doesn't. Nothing was listened to,
and no real PSF rip was tested (only one made by hand, for the tag check).

## 1. AkaoSeq: leave the loop on Repeat Break only when it jumps

Branch `akao-loop-break-layer`: [open the pull request](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-loop-break-layer?expand=1)

```markdown
`Repeat Break` (`F1`, `FC 09`, `FE 09`) lowered the loop level on every play. The driver lowers it only when the play count matches and the jump is taken; otherwise it stays in the same loop. After the first play, the parser was working on the wrong loop.

I checked the handler in the executables of Final Fantasy VIII, Final Fantasy IX, Chrono Cross and Vagrant Story. The FF7 decompilation (`AkaoOp_F1_LoopBreakTimes`) does the same, so the change applies to all versions.

Final Fantasy VIII `0x52` (Mods de Chocobo) uses it in two voices, which had wrong notes from there on. Of 377 sequences from those four games, it is the only one whose MIDI output changes.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01NvtBaMz3S5TdfLnDrKBaTG
```

## 2. AkaoSeq: continue past Vagrant Story opcode FE 1F

Branch `akao-vagrant-story-fe1f`: [open the pull request](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-vagrant-story-fe1f?expand=1)

```markdown
Vagrant Story puts `FE 1F` near barlines. Its handler (`0x8001B20C` in SLUS-01040) has no operands and ends the track only if a flag has been set by the game, so that music can be cut on a barline. It was read as an unknown event that ends the track.

Eight sequences (MUSIC004, 005, 016, 017, 018, 020, 025, 026) lost notes because of this. MUSIC017, for example, goes from 692 to 1742 notes. In Final Fantasy IX and Chrono Cross the opcode is unused, and no song has it. Nothing else changes in 377 sequences from Final Fantasy VIII, Final Fantasy IX, Chrono Cross and Vagrant Story.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01NvtBaMz3S5TdfLnDrKBaTG
```

## 3. AkaoSeq: treat Repeat Again as an endless loop

Branch `akao-repeat-again-forever`: [open the pull request](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-repeat-again-forever?expand=1)

Open it after the first one is merged; it is built on it.

```markdown
`CA` repeats a section until the song is stopped, but it was read as an ordinary jump. The track then ran until the time limit, so 28 sequences in Vagrant Story exported about 1,000,000 ticks of MIDI. It now goes through `addLoopForever` and follows the configured number of loops.

The driver counts plays on `CA` as well, so a `Repeat Branch` or `Repeat Break` inside the loop can still be taken on a later play. The loop is treated as endless only when none is left. No sequence I have does this, so I tested it with a handmade one.

Requires the Repeat Break change (#TODO). Of 377 sequences from Final Fantasy VIII, Final Fantasy IX, Chrono Cross and Vagrant Story, only those that use `CA` change.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01NvtBaMz3S5TdfLnDrKBaTG
```

## 4. AkaoSeq: accept sequences with a track mask at header offset 0x28

Branch `akao-header-track-masks`: [open the pull request](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-header-track-masks?expand=1)

Best after the endless-loop one: all the songs it adds use `CA`.

```markdown
`isPossibleAkaoSeq` required the word at header offset `0x28` to be zero. In some sequences it holds another track mask. In all 377 sequences I checked (Final Fantasy VIII, Final Fantasy IX, Chrono Cross, Vagrant Story) it is a subset of the track bits at `0x20`, so that is what the check tests now. `0x2C`, `0x38` and `0x3C` must still be zero.

This makes 26 sequences load that were skipped: 4 in Chrono Cross (such as 312 Into a Time of Darkness) and 22 in Vagrant Story. No other output changes. All 26 use `CA`, so without the endless-loop change (#TODO) their MIDI files are very long.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01NvtBaMz3S5TdfLnDrKBaTG
```

## 5. AkaoSeq: read the operands of opcode FE 0B

Branch `akao-fe0b-operands`: [open the pull request](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-fe0b-operands?expand=1)

```markdown
`FE 0B` was unimplemented and ended the track. In Chrono Cross `0x40` (Life - Faraway Promise) that is the track with the tempo and time signature, so the MIDI file had neither.

It has one operand in Chrono Cross and four in Final Fantasy VIII, Final Fantasy IX and Vagrant Story, according to the drivers' own length tables and handlers. The two kinds are told apart by the album tag. Sequences without a tag are read the Chrono Cross way, because it is the only one of these games where I found a song that uses the opcode.

`FC 0B` in the older versions now skips four operands too, following the existing comment that it is the same operation. I haven't checked that in a game.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01NvtBaMz3S5TdfLnDrKBaTG
```

## 6. AkaoSeq: read operands of rarely used meta opcodes

Branch `akao-opcode-operands`: [open the pull request](https://github.com/vgmtrans/vgmtrans/compare/master...CBongo:vgmtrans:akao-opcode-operands?expand=1)

Open it after the `FE 0B` one is merged; it is built on it. Lowest priority: no known song is affected.

```markdown
Operand counts taken from the drivers of Final Fantasy VIII, Final Fantasy IX, Chrono Cross and Vagrant Story:

- `FE 19` (expression slide per note) has three operands: initial expression, duration, target.
- `FE 1A` and `FE 1B` have none. They turn the short gap before the next note off and on, and don't end the track.
- `FE 0C`, `FE 0D`, `FE 17` and `FE 18` have 2, 0, 1 and 2 in Final Fantasy VIII.

I found no song that uses them, so this is only for correctness. The output of 377 sequences from those games is unchanged.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01NvtBaMz3S5TdfLnDrKBaTG
```
