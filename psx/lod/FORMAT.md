# Music of The Legend of Dragoon (PSX, US)

`lodmus.py` reads what is described here (`gme-55b.7`). The driver isn't AKAO. It plays Sony's `SSsq`/`SShd` blocks, but the sequence is
not a standard SEQ file.

**Sources:** the game's own code in the unpacked `SCUS_944.91` (unpack it with `unpack.pl`), at the addresses below. The decompilation
[Severed Chains](https://github.com/Legend-of-Dragoon-Modding/Severed-Chains) (`legend/game/sound/`) was the second reading. Beware: it has
dropped the music's own note handlers and kept those of the sound effects, whose events have more bytes.

**Checked:** all 250 sequences parse to their end mark without an unknown event, and nearly all lengths tagged in the PSF rip by Squaresoft74 are our
first pass plus exactly one more loop, or half of one. The rip isn't an authority on the driver: it plays the songs with that of Wild Arms 2.
The MIDI files haven't been compared with the running game.
A parser for vgmtrans (`gme-8lo.15`, branch `ps1-sssq-format` of the fork) was written from this file, so it agrees in every note but is no independent evidence.

## Files

`SECT/DRGN0.BIN` is the same on all four discs. It is an `MRG` archive: `MRG\x1a`, u32 number of entries, then (u32 start sector, u32 size) for each.

A music package is an entry that is itself an `MRG` archive, with starts in bytes: u16 song number, u16 flag (not always there), `SSsq`, `SShd`, samples. Packages
at the end with flag `0x0B` have only the sequence. Victory songs have it alone too, and play with the instruments of the battle.
Most packages are cut at 32 or 64 KB, and **the samples go on in the next entries**, up to the size that `SShd` states.

Four pieces that the rip lacks are streamed audio: "If You Still Believe", "Ruined Celes", "A Dragon Killed in Action" and "Ending".

## SSsq: the sequence

| Offset | Meaning |
|---|---|
| 0 | volume (100, once 60); scales the channel volumes: `volume * channel >> 7` |
| 2 | u16 ticks per quarter note, always 480 |
| 4 | u16 tempo in quarter notes per minute |
| 0xC | `SSsq` |
| 0x10 | 16 channels of 16 bytes: [1] channel, [2] program (0xFF none), [3] volume, [4] pan, [9] modulation, [0xA] pitch bend, [0xC] breath, [0xE] scaled volume |
| 0x110 | events |

Events look like MIDI with running status, but **the time to the next event follows each event** (variable length, as in MIDI), so the first byte is an event.

| Event | Meaning | Handler |
|---|---|---|
| `8n key vel`, `9n key vel` | note off, note on; velocity 0 is off | `800486D4`, `80046A04` |
| `Bn controller value` | see below | `80045CB8`, table `80011BD0` |
| `Cn program` | also resets the bend | `80048FEC` |
| `En value` | pitch bend, **one** byte, 0x40 is the center | |
| `FF 51 u16` | tempo in quarter notes per minute, little endian | `80048F98` |
| `FF 2F` | end | `80048EB8` |

| Controllers | Meaning |
|---|---|
| 1, 2, 7, 10 | vibrato depth and speed, volume, pan |
| 99 = 20 | loop start |
| 6 = n, 99 = 30 | loop end, played n times; 127 repeats forever, the only count that the songs use |
| 99 = 16, 98 = n, 6 = value | parameter n: 4-0xC envelope, 0xF reverb type, 0x10 reverb volume (table `80011D60`) |

The driver runs 60 times per second and rounds the tempo down to whole ticks, so some songs run slightly slower than written. `lodmus.py` keeps the written tempo.
Loop marks lie a few ticks before the beat, and most songs start with a short silence for setting up; `lodmus.py` rounds the first and leaves out the second.

## SShd: the instruments

u32 size of the block, u32 size of the samples, `SShd` at 0xC, then 28 s32 offsets of tables at 0x10 (-1 is none). Table 0 has the patches, table 1 a velocity curve
that is a straight line in every song. Table 0: u16 last patch number, a u16 offset per patch (0xFFFF is none), and the patches:

- 8 bytes: [0] number of the last layer, or 0x80 + that if all layers in range sound together (otherwise only the first one does), [1] volume, [2] pan, [4] bend range, [6] first key.
  0xFF in [0] would choose the layer by key, but no song uses that.
- 16 bytes per layer: [0] lowest key, [1] highest key, [2] root key, [3] tuning (signed, 1/16 semitone), [4] u16 start of the sample / 8, [6] and [8] SPU envelope,
  [0xB] volume, [0xC] pan, [0xD] bend range in semitones, [0xF] flags (0x80 reverb, 0x20 modulation, 0x10 bend range of the patch, 0x02 noise)

Volumes are linear: channel × patch × velocity × layer. The pans of layer, patch and channel add up as distances from 64. The result turns down only the far side:
in the center both sides are at nearly full volume (tables in Severed Chains, `calculatePan`, `getPanVolume`). This block is the song's own map from patch numbers to samples; there is no other one.

**Patch numbers.** Most songs count from 0 or 1. Twelve keep General MIDI programs (0-based), at least for some patches: `0A 18 1E 1F 20 24 26 27 2A 40 4E 75` (`gme-55b.13`).
Banquet Music has 00 piano, 09 glockenspiel, 2D pizzicato, 30 and 31 strings, and the same sample has the same number in up to four songs. An audio model that didn't know
the numbers chose the same family of instruments for 55% of 22 such samples, against 62% for samples named by people. Low numbers can be kits or simply counted, and 7F is a filler.
Samples are named by their hash, so a name counts in every song that has the same data; most songs have their own, so the names reach 24 songs and 13% of the melodic notes.

**Drum kits.** `lodmus.py` takes a patch as a kit if each of its layers has one key (no such patch plays its samples in tune), or if they all cover less than an octave and don't bend.
Kits keep the game's keys. Many are General MIDI's (36 bass drum, 63 and 64 conga, 75-77 claves and wood blocks), but not all.
