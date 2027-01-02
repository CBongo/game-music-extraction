# PSX AKAO opcodes: lengths and meanings checked against the games

Operand counts and behavior for the opcodes that were unclear, or that GME and vgmtrans read
differently, in Final Fantasy VIII, Final Fantasy IX and Chrono Cross (CC). Everything here comes from
the drivers in the game executables. FF7 has an older opcode set and its own section below.

**Method.** Each handler was run in a small MIPS interpreter, and the bytes it consumed were compared
with the game's own length table. Every nonzero table entry matched (table value = opcode byte +
operands, not counting the `FE` prefix). A zero entry means the driver's look-ahead code treats the
opcode specially; those are listed below.

| | FF8 | FF9 | CC |
|---|---|---|---|
| Length table, `A0`-`FF` | `800516F8` | `8006F374` | `8006B53C` |
| Length table, `FE00`-`FE1F` | `80051758` | `8006F3D4` | `8006B59C` |
| Handler table, `A0`-`FF` | `80052698` | `8006FB60` | `8006CC1C` |
| Handler table, `FE00`-`FE1F` | `80052818` | `8006FCE0` | `8006CD9C` |
| Handler for unused opcodes | `8001DF50` | `80060918` | `80055AB0` |

## Opcodes

The number is the operand count; the address is the handler. "Unused" opcodes go to a common handler
that **ends the track**.

| Opcode | FF8 | FF9 | CC | Meaning |
|---|---|---|---|---|
| `A1` | 1 `8001CA74` | 1 `8005F370` | 1 `800545CC` | Select one sample. Ends drum mode and split mode |
| `A2` | 1 `8001DA0C` | 1 `800604C4` | 1 `8005567C` | Length of the next note only. Clears `DC` |
| `A3` | 1 `8001C65C` | 1 `8005F044` | 1 `800542A0` | Set track volume. A running `FE12` fade carries on |
| `A4` | 2 `8001CCC8` | 2 `8005F5CC` | 2 `800547D8` | Slide the pitch of the next note, or of the sounding one at the next tie: length (0 = 256), then signed semitones. Slides add up. The same in VS (`8001BB50`) and FF7 (`8003252C`; sum at `80031634`) |
| `A8` | 1 `8001C708` | 1 `8005F0F0` | 1 `8005434C` | Set expression, **signed** (negative inverts the phase). Ends a fade |
| `A9` | 2 `8001C738` | 2 `8005F120` | 2 `8005437C` | Fade expression: length (0 = 256), then signed target |
| `AA` | 1 `8001C968` | 1 `8005F264` | 1 `800544C0` | Set pan. The driver adds 64 and keeps 8 bits. Ends a fade |
| `AB` | 2 `8001C99C` | 2 `8005F298` | 2 `800544F4` | Fade pan: length (0 = 256), then target |
| `C0` | 1 `8001CC78` | 1 `8005F57C` | 1 `80054788` | Set transpose (signed semitones) |
| `C1` | 1 `8001CC9C` | 1 `8005F5A0` | 1 `800547AC` | Change transpose |
| `C9` | 1 `8001D83C` | 1 `800602F4` | 1 `800554AC` | End repeat, total number of plays |
| `CA` | 0 `8001D9B8` | 0 `80060470` | 0 `80055628` | Repeat forever |
| `CB` | 0 `8001DC64` | 0 `8006071C` | 0 `800558D4` | Turn effects off. The look-ahead ends the slur |
| `CD`, `D1` | 0 | 0 | 0 | Handlers do nothing; the look-ahead code ends the slur |
| `D0` | 0 `8001D4F8` | 0 `8005FF88` | 0 `80055140` | FF8: does nothing. FF9, CC: holds notes to their full length, in sound effects only |
| `D8` / `D9` | 1 `8001CD50` | 1 `8005F654` | 1 `80054860` | Set / change detune. The pitch is multiplied by 1 + n/128, or by (256 + n)/256 if n is negative |
| `DA` | 1 `8001CD10` | 1 `8005F614` | 1 `80054820` | Portamento on, length (0 = 256), the same in VS (`8001BB98`) and FF7 (`8003257C`). Each note slides from the one before it. A rest turns it off (`8005397C`) |
| `DB` | 0 | 0 | 0 | Portamento off. The look-ahead ends the slur |
| `DC` | 1 `8001DA34` | 1 `800604EC` | 1 `800556A4` | Fixed length for all following notes, ties and rests: last length + signed operand, limited to 1-255. 0 turns it off |
| `E0` | 0 `8001DECC` | 0 `8006088C` | 0 `80055A04` | Sets a voice flag; purpose unknown |
| `E1` / `E2` | unused | 1 / 0 `800608F4` | 1 / 0 `80055A6C` | Set / clear a random detune: each note's pitch is scaled by a value from a table (CC `80053B44`) |
| `E4`, `E5`, `E6` | unused | 2 `8005F900` | 2 `80054AF0` | Fade the vibrato, tremolo, pan LFO rate |
| `E3`, `E7`-`EF`, `FF` | unused | unused | unused | |
| `FE00` | 2 `8001C39C` | 2 `8005EDA0` | 2 `80053FFC` | Set tempo. Ends a running fade |
| `FE01` | 3 `8001C3E8` | 3 `8005EDEC` | 3 `80054048` | Fade tempo: length (0 = 256), then target. Starts at the current tempo, which all voices share. No song uses it |
| `FE04` / `FE05` | 0 / 0 `8001DA7C` | 0 / 0 `80060534` | 0 / 0 `800556EC` | Drum mode on / off. See below |
| `FE06` | 2 `8001C5D8` | 2 `8005EF7C` | 2 `800541D8` | Jump |
| `FE07` | 3 `8001C604` | 3 `8005EFA8` | 3 `80054204` | Jump if a value set by the game is at least the operand |
| `FE08` | 3 `8001D8D0` | 3 `80060388` | 3 `80055540` | Jump on a given play, staying in the loop |
| `FE09` | 3 `8001D93C` | 3 `800603F4` | 3 `800555AC` | Jump on a given play and leave the loop. **When it doesn't jump, the loop level stays as it is** |
| `FE0B` | 4 `8001DD1C` | 4 `800607D4` | **1** `8005598C` | FF8, FF9: two relative pointers, probably a sound effect. CC: calls another driver routine with the operand |
| `FE0C` | 2 `8001C87C` | unused | unused | Skips its operands |
| `FE0D` | 0 `8001C890` | unused | unused | Does nothing |
| `FE0E` | **1** `8001C898` | 2 `8005F000` | 2 `8005425C` | FF9, CC: call. FF8: sets a level |
| `FE0F` | **2** `8001C8DC` | 0 `8005F038` | 0 `80054294` | FF9, CC: return (one level only). FF8: fades that level |
| `FE10` / `FE11` | 1 / 0 | 1 / 0 | 1 / 0 | Set / clear the next reserved voice |
| `FE12` | 2 `8001C684` | 2 `8005F06C` | 2 `800542C8` | Track volume fade: length (0 = 256), then target |
| `FE13` | unused | unused | 0 `80055A90` | Sets a flag for the voice in the song state |
| `FE14` | 1 `8001CBA4` | 1 `8005F4A0` | 1 `800546AC` | Select a key split instrument. Ends drum mode. Does nothing without a table |
| `FE17` / `FE18` | 1 / 2 `8001DDD4` | unused | unused | Set / fade a level; purpose unknown |
| `FE19` | 3 `8001C7C4` | 3 `8005F1AC` | 3 `80054408` | Per-note expression fade (vgmtrans's name) |
| `FE1A` / `FE1B` | 0 / 0 `8001C854` | 0 / 0 `8005F23C` | 0 / 0 `80054498` | Turn off / on the 2-tick gap before the next note |
| `FE1C` | 1 `8001DEE0` | 1 `800608A0` | 1 `80055A18` | Skips its operand |
| `FE1D` / `FE1E` | 0 / 0 `8001DF10` | 0 / 0 `800608B4` | 0 / 0 `80055A2C` | Use / stop using reserved voices |
| `FE1F` | unused | unused | unused | |

**Slur ends.** At each note the driver looks ahead to the next one (FF8 `8001B1F4`, FF9 `8005DB40`, CC `80052E64`),
following jumps and repeats. The note is held to its full length if a tie follows, or if the slur is still on. `CB`, `CD`,
`D1`, `DB`, a rest (`8F`-`99`) and the end of the track clear the slur on the way, so the note before them is released
2 ticks early as usual. The `FD` rest does not clear it: the slur goes on after the rest, and only a note with an explicit
length (`F0`-`FB`, `A2`, `DC`) is released early before it.

The release counter is the length minus 2, set at FF8 `8001BC08`, FF9 `8005E55C`, CC `80053804` and Vagrant Story `8001AA38`
(look-ahead `80019FC4`). The key is released when it reaches exactly 0, so a note or last tie of 1-2 ticks sounds until the
next note, or until a rest, which releases the key at once (Vagrant Story `8001AB78`). `FE1A` turns the early release off
and `FE1B` on again. Of all games here, only one song uses it: "Charge!" (`79`) in Chocobo's Dungeon 2, at the start of every voice. FM3.EXE, MENU.EXE and `SLUS_008.44` on a Square demo disc from 2000 contain the same code.

Transpose does not affect notes in drum mode (`FE04`), because the note number selects a drum there.

**Vagrant Story** (`SLUS_010.40`; length tables `8002F5A0` and `8002F600`, handler tables `800305E0` and `80030760`)
was checked for `D0`, `E0`-`E2`, `E4` and `FE06`-`FE1F`. `D0` (`8001C380`) works in sound effects only. `E4` is unused. It matches FF9 there except that `FE0C` (`8001B70C`) reads 1 operand, although
its length table says 0, and `FE1F` (`8001B20C`, 0 operands) ends the track if the game has set a flag.
`akao/vs.yaml` extracts all 169 sequences (`gme-bkw`). The length tables are the same as FF9's. `E3`-`EF`, `F0`-`FF`, `FE0D`,
`FE13`, `FE17` and `FE18` go to the handler for unused opcodes (`8001CD2C`).

**Calls** (`FE0E`, `FE0F`). Only Vagrant Story songs use them: `1A`, `23` and `2F`. The handler (`8001B4A8`) keeps one return address
per voice, so calls don't nest; the repeat stack is separate.

**Jumps set by the game** (`FE07`). Vagrant Story `05`, `11` and `1D` use it with the operands 18, 27 and 37. The jump is taken if the operand
is at most the value at `+0x70` of the player's state, which is 0 when a song starts (`800160AC`) and which the game sets through
`800187E4` (command `92`). In `05` and `11` the jumps skip a passage when the game has already moved on, so GME, which doesn't jump, writes
everything. `1D` repeats one bar until the value is 37 and then plays its ending: `game_value: 37` in `vs.yaml` makes GME go there.

**Start of a voice.** The expression is `3FFF0000`, or 127, until the first `A8` (FF8 `80017264`, FF9 `80059818`, CC `8004E2A4`,
Vagrant Story `80015F5C`). FF8 `02`, `05`, `19` and CC `46` have voices that play before it.

**Drum mode and patch changes** (`gme-0r4.10`). `A1`, `FE0A` and `FE14` clear the voice's drum flag (mask `E6FFEFF7`),
so the notes after them are melodic until the next `FE04`. FF8 `0D`, FF9 `53` and CC `0E` rely on it. `FE04` does nothing
without a drum table. `FE05` only clears the flag: the voice keeps the last sample it loaded, which is the last drum's, and
the earlier instrument doesn't come back. No song in the three games uses `FE05`.

In **FF7** a patch change (`A1`, `F2`) does not end drum mode (`EC`); only `ED` does. Song `61`, voice 20 has `EC`, `A1 2E`
and then 90 drum notes, the only case in 94 songs. vgmtrans plays them with program 46 (`gme-8lo.6.2.8`). After `ED` a voice would keep the last
drum's sample, but every song sets a new one before the next note.

## Chocobo Racing

Compared with FF8 instruction by instruction, in the memory of a PSF file (`gme-55b.3`). Length tables `800794F8` and `80079558`, durations
`80079578`, handler tables `8007AB08` and `8007AC88`, common handler for unused opcodes `80063C60`.

- All opcodes that its 28 songs use have the lengths and meanings of FF8's. Variables are at other addresses. For music, FF8 passes the
  sample numbers of `A1`, `FE0A` and notes in key split and drum mode through a function (`8001B400`); Chocobo Racing uses them as they are.
- `FE10` also stores its operand at 0x50 of the song's state; FF8 skips it.
- `FE12` has 1 operand in the length table (FF8: no entry), but the handler (`800623AC`) reads 2 as in FF8. No song uses it.

## Chocobo's Dungeon 2

Compared in the same way (`gme-55b.4`). Length tables `800B7108` and `800B7168`, durations `800B7188`, handler tables `800B8018` and `800B8198`, common
handler for unused opcodes `80099DC4`. The lengths are FF8's, except that `FE1A`-`FE1E` have no entry.

- All opcodes that its 46 songs use have the meanings of FF8's. The driver keeps the parts of the envelope apart instead of in the chip's
  format, which makes many handlers look different.
- **Key split instruments:** the driver (`800973B0`) takes the last region that starts at or below the key and ignores the upper limits
  (`split_by_lowest_key` in the YAML file). 70 of 51,475 notes get another sample that way, in `33` and `36`.
- `FE10` sets a release rate that replaces the instrument's until `FE11`; in the other games it reserves a voice. No song uses either.
- `FE1C`-`FE1E` are unused and end the track.
- vgmtrans can't read `79`, because it doesn't know `FE1A`, or `C4`-`C8` (`gme-8lo.14`).

## Front Mission 3

Read from `SLUS_010.11` (`gme-55b.10`), and before that in the memory of a PSF rip (`gme-55b.5`). Length tables `800E1630` and `800E1690`,
durations `800E16B0`, handler tables `800E13E0` and `800E1560`, handler for unused opcodes `800CC980`.

- **On the disc:** `PSEQDAT.BIN` has 50 sequences and `PSEQDAT2.BIN` the ending. Each names its own sample set, in `PWAVDAT.BIN` or `PWAVDAT2.BIN`.
  `SND.BIN` has the common set 0, whose samples 2 and 0 are only used by voices at volume 0, in "Vs. In Unit" (`0C`)
  and "Silence" (`19`). `PSSESEQ.BIN` and `PSSEWAV.BIN` are sound effects.
- **The rip** has the same 51 songs, and no others are on the disc as AKAO data. It has zeros for 2507 bytes, such as the numbers of the sample
  sets. Nearly all are never played, but at `3430` in "Ending" (`38`) they replace notes of the last voice, which made the song 1508 ticks longer.
- All opcodes that the songs use have the lengths and meanings of FF9's. The code was built by another compiler, so it can't be
  compared instruction by instruction.
- `E4`-`E6` are unused here. `FE17` (`800CC830`) and `FE18` (`800CC86C`) read one and two operands, as in FF8, though the length table has 0
  for them. No song uses any of these.
- Notes (`800CA340`), the look-ahead (`800C99EC`) and the choice of a key split region (`800C9D00`) also work as in FF9.

## Final Fantasy VII

Read from `SCUS_941.63` (`gme-9rr.23`) by static reading only; nothing was run. Length table `80049948`, durations `80049C28`, handler
table `80049AA8`, look-ahead `800318BC`, notes `80030E7C`. The length table matches `ff7mus.pl` and GME. There are no `FE` subcodes.

- **Notes:** `00`-`83` are notes, `84`-`8E` ties, `8F`-`9F` rests. A note is released 2 ticks early unless a tie follows
  or `CC` or `D0` is on. The look-ahead ends both at `CB`, `CD`, `D1`, `DB`, `8F`-`99` and the end of the track.
- **`E0`-`E7`, `FA`-`FC`, `FF`** (`80033A70`) end the track. `FC` is not a patch change here.
- **`D0`** (`80032D58`): notes keep their full length, but each starts anew. FF8's `D0` does nothing.
- **`AA`** (`80031FC0`): pan 0-127, used without the later games' offset of 64; the center is 64.
- **`C9`, `F0`, `F1`** count like the later games' `C9`, `FE08`, `FE09`. `F1` changes the loop level only when it jumps.
- **`EC`** (`800334EC`): drum mode, with a relative pointer to 12 entries of 5 bytes: sample, key, expression (16 bits,
  `127 << 7` is full) and pan. A drum note (`8003107C`) replaces the voice's expression and pan with the entry's. The envelope is the
  sample's own, from `INSTR.DAT`.
- **`F2`** (`80032274`): patch change that keeps the current release. `EF` (`80033818`): jump if a value set by the game is at least the operand; no song uses it.
- **`F4`-`F7`**: play a second voice with another sample at the same time, and set or fade the balance between the two.
  Only song `0A` uses them. **`F8`, `F9`**: alternate between two voices. GME reads all of these but does not play them.
- **Start values** (`80029CC0`): track volume 127, expression 127, pan 64, transpose 0, sample 20.

Compared with vgmtrans over the 92 songs of disc 1, about 124,000 melodic notes have the same time and pitch. The
differences: vgmtrans reads `83` as a tie (18 notes in `25` and `54`), holds the last note of a slur 2 ticks too long, and stops at `F5`
in `0A` when the file has no PSF album tag to tell it the driver version.

## Chocobo's Mysterious Dungeon

Version 1.2, between FF7 and FF8, read in the memory of the PSF rip (`gme-55b.6`). Length tables `800810F8` and `80081158`, durations
`80081178`, handler tables `80081D5C` and `80081EDC`, look-ahead `8006316C`, notes `8006367C`, start values `8005FE28`.

- **Songs are packed** (`8003299C`): LZSS with a window of 1 KB and copies of 3 to 66 bytes. FF7 has 4 KB and 3 to 18. All 28 songs unpack to the size in their header.
- The header is FF7's. `A0`-`DF` are FF7's commands. `E1`-`FB` and `FD`-`FF` end the track.
- **`FC`** leads the others: `FC00`-`FC11` do the same as FF7's `E8`-`F9`, `FC15` and `FC16` as `FD` and `FE`. Drum kits (`FC04`) are FF7's, too.
- **`FC10`** has the release rate of the notes as its operand, from which `FC11` returns to the sample's. The two voices let a note ring into the next.
- **`FC14`**: key split instrument. A relative pointer leads to regions of 8 bytes, as in FF8, but ended by a byte from `80` up.
- **`FC12`** fades the track volume, and **`FC17`** / **`FC18`** set and fade a level of a third voice. Only `1D` has `FC17`, and none has the others.
- **Start values:** track volume 110, expression 100. Only `02` has voices that play before setting the volume.
- **Samples:** one set for all songs. An instrument has 64 bytes as in FF7.

Compared with vgmtrans over the 28 songs, 40,351 melodic notes have the same time, pitch and length, and 74 another length. Of those, 64 are in
`10`, where a slide down and back up makes two notes in ours. Levels and pans differ in about 1% of the notes. The one case looked into (`1B`) is a fade
that `A8` ends (`8006422C`) and vgmtrans lets run on. vgmtrans stops at `FC17` in `1D`, which costs it a drum voice. For most songs, one more
loop gives the rip's length tag within 1%.

## Fades

In each tick, the drivers run a voice's commands and then its fades, so a fade takes its first step on the tick of its command
(FF7 `8002E478`, FF8 `800151C4`, FF9 `800579B4`, CC `8004C154`, VS `80013ECC`). `A8` and `AA` clear the fade's counter, which ends it.
In FF8, a new fade starts from the value reached, and `A3` leaves its counter alone, so a volume fade carries on from the new value.

GME started fades one tick late, and wrote pan fades to the end whatever came next (fixed 2026-12-29, `gme-9rr.54`). Levels, pans and
tempos were then compared with vgmtrans's over 471 sequences of the five games (`tools/vgmtrans_compare.py controls`). Most of what still
differs comes from the comparison (voices paired wrongly, or doubled voices that GME merges); only the cases with the most notes were looked at.

## Transpose in the SNES drivers

Every SNES driver with a transpose command keeps a signed value per voice, clears it at the start of
the song, and adds it to melodic notes.

| Game | Set / change | Unit | Where it is added |
|---|---|---|---|
| FF5 | `E7` / `E8` | semitone | `0430` |
| SoM | `E7` / `E8` | semitone | `03F8` |
| FF3 (VI) | `D9` / `DA` | semitone | `0418` |
| CT | `D9` / `DA` | semitone | `054E` |
| SD3 | `EC` / `ED` | 1/4 semitone | `0E30` |
| SD3 | `CF` (set) | 1/16 semitone, same variable | `0E30` |

GME rounds SD3's fractions to the nearest semitone.

## Differences in vgmtrans (`gme-8lo.6.2`)

Checked against upstream `8978a601` (2026-12-25) over 377 sequences from FF8, FF9, CC and Vagrant Story. The PSX
differences are fixed on branches of the fork; the pull requests are on the child beads of `gme-8lo.6.2`, and on `gme-8lo.6.4`
and `gme-8lo.6.5`.

| Difference | Effect |
|---|---|
| `83`, the note B with length 4, is read as a tie. All five drivers test for `< 132` (`gme-8lo.6.4`) | 949 notes missing in 82 of 443 sequences, most of them in Vagrant Story |
| Notes are never released early in versions 3.0 and up; in earlier ones the last note of a slur isn't (`gme-8lo.6.5`) | 2 ticks too long: 98% of the notes in FF8, 92% in CC, 89% in FF9, 2% in FF7 |
| CC `FE0B` is treated as unimplemented and stops the track | CC `0x40` (Life - Faraway Promise): the track holding the tempo and time signature stops, so the MIDI has neither |
| `FE09` lowers the loop level even when it doesn't jump | FF8 `0x52` (Mods de Chocobo): wrong notes after `FE09` in the two voices that use it |
| Sequences are rejected if the word at header `+0x28` isn't zero | CC `0x14`, `0x15`, `0x28`, `0x46` and 22 of 169 Vagrant Story sequences don't load. The word is a track mask, always a subset of `+0x20` |
| `CA` (repeat forever) is read as an ordinary jump | 28 Vagrant Story sequences export about 1,000,000 ticks |
| `FE1F` stops the track; in Vagrant Story it ends the track only if the game has asked for that | 8 Vagrant Story sequences lose notes |
| `DC 00` keeps the last fixed length instead of turning it off (`gme-8lo.6.2.10`) | Vagrant Story `59`-`5C`: one voice's later notes come 537 ticks too early. One voice of CC `14` too |
| `A8`, `AA` or a new fade doesn't stop the fade that is running, and pan fades skip the conversion to MIDI pan (`gme-8lo.6.2.11`) | About 3,300 notes too loud, too soft or misplaced, in 34 of 471 sequences, 16 of them in FF7 |
| `FE19` reads 2 operands instead of 3 | None found: no song in the three games uses it |
| `FE1A`, `FE1B` have no handler and stop the track | None found |
| FF8 `FE0B`, `FE0C`, `FE0D`, `FE17`, `FE18` stop the track | None found |
| SD3 `EC`/`ED`: each value is cut to whole semitones, and `CF` is kept separately | Small: only sound effects use `CF`, and `EC` is only used with a drum |
| SoM: the selective-repeat counter is per loop; the driver keeps one per voice (`0917`) | None: all 64 songs come out the same with either rule |

vgmtrans was right where GME was wrong about transpose, `DC`, `E4`-`E6`, and `FE0E`/`FE0F` in FF8.
The other SNES repeat rules (`loop_rules` in `akao/*.yaml`) agree.

All 169 Vagrant Story sequences were compared note by note with a build that has most of these fixes (2026-12-26). Apart from
`DC 00`, the only differences are silent notes, which GME leaves out, and held notes that vgmtrans cuts where a track's export ends.
