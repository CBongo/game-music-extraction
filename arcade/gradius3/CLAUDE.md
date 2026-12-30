# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Directory Overview

This directory contains tools for extracting music from the Gradius III arcade game (Konami, 1989). The hardware uses a **Z80 audio CPU** driving a **YM2151 FM synthesizer** and **K007232 PCM chip**.

## ROM Layout

The audio CPU ROM (`rom/945_r05.d9`) is a single 64KB Z80 ROM. The main/sub CPUs use separate interleaved ROMs (even/odd byte pairs). See [rommap.txt](rommap.txt) for the full ROM-to-chip mapping from MAME.

To merge interleaved ROM pairs into a flat binary, use [zippermerge.py](zippermerge.py):
```bash
python zippermerge.py rom/945_r13.f15 rom/945_r12.e15 maincpu.bin
```

## Music Data Format (YM2151 driver)

### Song Table
- Song voice pointer table: `0x3db6` in the audio ROM
- 10 voices per song, each voice has a 2-byte pointer (little-endian)
- Songs are triggered by commands `0x80`–`0xa3` sent from the main CPU via latch

### Note Encoding (`0x10`–`0xdf`)
- High nibble `>> 4` = duration index into `durtbl` (at ROM offset `0x1839`, 14 entries, 1-based)
- Low nibble = note number (0 = rest, 1–12 = chromatic notes C through B)
- `0x00`–`0x0f` = set octave (low 3 bits = octave 0–7)

### Commands (`0xe0`–`0xff`)
See [latchcmds.txt](latchcmds.txt) for full opcode documentation. Key commands:
- `0xe0` — Drum kit, or 0 for pitched notes: with a kit, the low nibble of a note picks a sound and octaves don't matter
- `0xe1` — Tempo of this voice only: a tick every `256 / tempo` driver updates (4 ms each)
- `0xe2` — FM patch change (index into FM register table)
- `0xe3`, `0xea`, `0xeb` — Level, global level and per-voice level. They add up, in steps of 0.75 dB down (FM) or 1/127 of the volume (PCM)
- `0xe4` — Gate: the key is released for the last `op / 256` of each note. PCM voices use the sample's own value if it is 0, and only when `0xee` or the sample sets a release speed
- `0xe5` — Utility duration: accumulates duration from multiple note nibbles for tied notes; variable-length operand
- `0xe8` / `0xe9` — Global / per-voice transpose (bit 7 = sign, bits 6–4 = octaves, bits 3–0 = semitones)
- `0xf0` — Goto (2-byte little-endian dest). The driver always jumps; echo voices use it to play another voice's data
- `0xf1`, `0xf8` — Repeat with jump-on-last (op1=count, op2/3=dest address L/H)
- `0xf2`/`0xf3` — Begin/end repeat block (F2 style). The counter stays at 1 after the last pass, and `9C` later jumps back into such a block
- `0xf4`/`0xf5` — Begin/end repeat block (F4 style)
- `0xf6`/`0xf7` — Call subroutine / return (op1=repeat count, op2/3=dest L/H)
- `0xff` — Halt voice

### Note-to-MIDI Conversion
```
mnote = 12 * octave + note_nibble + global_transpose + voice_transpose + ramp_transpose - 2
mnote += 13   # convert YM2151 keycode space to MIDI
```
The driver lowers FM notes of `0x5e` and up (before the 13) by octaves. PCM voices leave out the `- 2` and use the sum as an index into a table of
address steps (`0x1d1f`); the key then depends on the sample's own pitch (`%pcmkeys` in `g3arcmus.pl`).

### Drum kits
FM kits (table `0x20ef`) are small routines; sounds 9-f of kit 1 and 8-c of kit 2 are silent. PCM kits (table `0x3a83`, 9 bytes per sound: sample
start, volume, address step, gate, release) share 13 samples, in another order in kit 5. `f` is sound 0 of the next kit.

## Scripts

### [g3arcmus.pl](g3arcmus.pl) — MIDI extractor
Reads the audio ROM and writes MIDI files to `mid/`. Executes repeat/loop/subroutine control flow to produce playable output. A voice has looped when it is back at a command with the same repeat counters; the file ends when the longest voice has, and shorter loops go on until then. Drums are on channel 10, in tracks of their own; which drum each sound is comes from its measured pitch and spectrum. Text events name the patches. `%patchmap` and `%samplemap` have the owner's GM instruments (42 so far). Others get the instrument of the SNES sample that plays their part in the port (`%portpatch`, `%portsample`), if there is a clear one.

```bash
perl g3arcmus.pl           # extract all songs
perl g3arcmus.pl 0x88 0x8c # extract specific songs by command number
```

It also writes `xml/*.json` for `python tools/nspc_scores.py arcade/gradius3`: full note lengths, instruments, and two loops as played. Voices can enter
their loop late in the data but play the same notes before it (Sand Storm after 104 beats), so the loop starts where the notes repeat (`repeats()`).
Metres are in `arcade/scores.yaml`. Six songs have no repeat signs: `87 8C 9E 9F A2` have no loop, and in `96` one voice's loop has another length.

### [g3_notelog.lua](g3_notelog.lua) — Driver log, for MAME
Plays songs with the real driver and logs its notes. `tools/gradius3_driver_check.py` uses it to check the MIDI files. All 75,446 notes match in start,
length, pitch and level (2026-12-28). With `GME_G3_DATA` the driver plays any data you give it, to hear one patch or drum alone.

The balance between FM voices, PCM voices and drums comes from `tools/gradius3_levels.py`, which plays every sound alone (`$pcm_db`, `$pcmdrum_db` and
`@fmdrum_db` in `g3arcmus.pl`). It is the balance of MAME's emulation. The drum values are next to the same drums in General MIDI, which have their own
loudness: a hihat is softer than a kick at the same velocity.

The game plays 0.2 to 4% slower than the MIDI files, because the driver misses timer ticks when it is busy.

`GME_G3_VOICES` mutes the other voices in a recording. `tools/gradius3_instrument_page.py` uses that for a page to name the instruments by ear, and
measures each patch's octave: seven of these play an octave lower in the MIDI files
(`%patchkeys`), because the SNES version agrees or, for `2c` and `95`, the owner's name. In all, 29 of the 101 patches in use have a component an octave below the written pitch, 1 sounds an octave above, 5 have no clear pitch. Sand Storm (`81`) is the owner's preferred song
for testing scores.

`tools/gradius3_ports.py` finds which SNES sample plays each instrument's part: 17 of the songs are also in the SNES game, in the same key.

### [g3arctxt.pl](g3arctxt.pl) — Text disassembler
Same structure as `g3arcmus.pl` but writes human-readable disassembly to `txt/`. Uses a linearizing strategy for control flow (pushes branch targets onto a `@todo` stack) rather than actually simulating loops, to enumerate all code paths without infinite loops.

```bash
perl g3arctxt.pl           # disassemble all songs to txt/
perl g3arctxt.pl 0x88 0x8c # disassemble specific songs
```

### [zippermerge.py](zippermerge.py) — ROM interleave merger
Merges two interleaved ROM files (even/odd byte split) into a single flat binary.

```bash
python zippermerge.py <even_rom> <odd_rom> <output>
```

## Key Differences Between the Two Perl Scripts

- **`g3arcmus.pl`**: Simulates actual game control flow (executes repeats, loops, subroutines). Used for MIDI output.
- **`g3arctxt.pl`**: Linearizes control flow using a `@todo` stack to visit all branch targets without looping. Used for disassembly (avoids infinite loops in output).

## Output Directories

- `mid/` — MIDI output from `g3arcmus.pl`
- `txt/` — Text disassembly output from `g3arctxt.pl`
- `rom/` — Audio CPU ROM file (`945_r05.d9`) must be placed here
