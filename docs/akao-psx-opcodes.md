# PSX AKAO opcodes: lengths and meanings checked against the games

Operand counts and behavior for the opcodes that were unclear, or that GME and vgmtrans read
differently, in Final Fantasy VIII, Final Fantasy IX and Chrono Cross (CC). Everything here comes from
the drivers in the game executables. FF7 has not been checked: no FF7 image was available.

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
| `A2` | 1 `8001DA0C` | 1 `800604C4` | 1 `8005567C` | Length of the next note only. Clears `DC` |
| `A3` | 1 `8001C65C` | 1 `8005F044` | 1 `800542A0` | Set track volume. A running `FE12` fade carries on |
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
| `D8` / `D9` | 1 `8001CD50` | 1 `8005F654` | 1 `80054860` | Set / change detune |
| `DB` | 0 | 0 | 0 | Portamento off. The look-ahead ends the slur |
| `DC` | 1 `8001DA34` | 1 `800604EC` | 1 `800556A4` | Fixed length for all following notes, ties and rests: last length + signed operand, limited to 1-255. 0 turns it off |
| `E0` | 0 `8001DECC` | 0 `8006088C` | 0 `80055A04` | Sets a voice flag; purpose unknown |
| `E1` / `E2` | unused | 1 / 0 `800608F4` | 1 / 0 `80055A6C` | Set / clear a voice value; purpose unknown |
| `E4`, `E5`, `E6` | unused | 2 `8005F900` | 2 `80054AF0` | Fade the vibrato, tremolo, pan LFO rate |
| `E3`, `E7`-`EF`, `FF` | unused | unused | unused | |
| `FE00` | 2 `8001C39C` | 2 `8005EDA0` | 2 `80053FFC` | Set tempo. Ends a running fade |
| `FE01` | 3 `8001C3E8` | 3 `8005EDEC` | 3 `80054048` | Fade tempo: length (0 = 256), then target. Starts at the current tempo, which all voices share. No song uses it |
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

Transpose does not affect notes in drum mode (`FE04`), because the note number selects a drum there.

**Vagrant Story** (`SLUS_010.40`; length tables `8002F5A0` and `8002F600`, handler tables `800305E0` and `80030760`)
was checked for `E0`-`E2`, `E4` and `FE06`-`FE1F`. `E4` is unused. It matches FF9 there except that `FE0C` (`8001B70C`) reads 1 operand, although
its length table says 0, and `FE1F` (`8001B20C`, 0 operands) ends the track if the game has set a flag.
GME has no Vagrant Story configuration.

GME does not implement `FE07`, or `FE0E`/`FE0F` in FF9 and CC. No song in the three games uses them.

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
differences are fixed on branches of the fork; the pull requests are on the child beads of `gme-8lo.6.2`.

| Difference | Effect |
|---|---|
| CC `FE0B` is treated as unimplemented and stops the track | CC `0x40` (Life - Faraway Promise): the track holding the tempo and time signature stops, so the MIDI has neither |
| `FE09` lowers the loop level even when it doesn't jump | FF8 `0x52` (Mods de Chocobo): wrong notes after `FE09` in the two voices that use it |
| Sequences are rejected if the word at header `+0x28` isn't zero | CC `0x14`, `0x15`, `0x28`, `0x46` and 22 of 169 Vagrant Story sequences don't load. The word is a track mask, always a subset of `+0x20` |
| `CA` (repeat forever) is read as an ordinary jump | 28 Vagrant Story sequences export about 1,000,000 ticks |
| `FE1F` stops the track; in Vagrant Story it ends the track only if the game has asked for that | 8 Vagrant Story sequences lose notes |
| `FE19` reads 2 operands instead of 3 | None found: no song in the three games uses it |
| `FE1A`, `FE1B` have no handler and stop the track | None found |
| FF8 `FE0B`, `FE0C`, `FE0D`, `FE17`, `FE18` stop the track | None found |
| SD3 `EC`/`ED`: each value is cut to whole semitones, and `CF` is kept separately | Small: only sound effects use `CF`, and `EC` is only used with a drum |
| SoM: the selective-repeat counter is per loop; the driver keeps one per voice (`0917`) | None: all 64 songs come out the same with either rule |

vgmtrans was right where GME was wrong about transpose, `DC`, `E4`-`E6`, and `FE0E`/`FE0F` in FF8.
The other SNES repeat rules (`loop_rules` in `akao/*.yaml`) agree.
