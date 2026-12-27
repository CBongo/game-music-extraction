# Ghidra for reading sound drivers

Can an agent use Ghidra to read a game's sound driver, and does it need an MCP server for that? Checked 2026-12-26 with Ghidra 12.2
(`gme-gib.3`), on FF7's program (PlayStation, MIPS) and FF6's driver (SNES, SPC700, from an SPC file made by `tools/snes_make_spc.py`).

## Recommendation

- **Use `tools/ghidra_ask.py`** when a question spans many routines, or when C is easier to read than MIPS. It is a plain script; no server.
- **Don't register an MCP server for this repository.** The driver questions below don't need one.
- **For the Ghidra extension**, keep pyghidra-mcp as it is set up in `ghidra-retro-machines` (`docs/ghidra-mcp.md` there). It was tried and
  accepted there in October 2026 for asking about one analysed ROM.
- `tools/psx_dis.py` is still the quickest way to see a few PlayStation instructions.

## Why a script

A driver runs its commands through a table of handler addresses. Ghidra doesn't follow that table, so after its analysis most handlers
aren't functions. pyghidra-mcp 0.2.7 answers "not found" for FF7's handler of `ED` (`80033534`), and none of its 20 tools makes a function
(its `disassemble` does work there). The script makes all handlers from the table in one step and can then search them.

| | Script | pyghidra-mcp |
|---|---|---|
| First import and analysis | 20 s (FF7), 12 s (FF6) | the same work, done before or by the server |
| Later use | 7-13 s for each run | 39 s to start, then under 1 s for each question |
| Handlers from a table | yes | no |
| Left running | nothing | a server, which must be stopped |

The server is better for many small questions about one program. The times are from single runs.

## Tried on questions with known answers

- **FF7, which commands use the voice flags at `0x38`?** `EC` sets bit 8 (drum mode), `ED` clears it, and `A1` and `F2` leave it alone. That is
  what reading the code by hand gave in `gme-8lo.6.2.8`. Search the instructions (`--listing`): that finds 53 uses, among them `ED`. The same
  search in C for `[0xe]` finds 20 lines and misses `ED`, because the C writes that field as `+ 0x38` there.
- **FF7, how is a note's octave applied?** The C of `80030E7C` shows the shift by octave - 6 found in `gme-9rr.29`.
- **FF6, pitch (`0554`):** the C is harder to read than the instructions, because the carry and the direct page flag are spelled out. Use
  `--listing` for SPC700.

## Tables

| Game | `--table` | `--first-opcode` | `--count` |
|---|---|---|---|
| FF7 (`SCUS_941.63`) | `80049aa8` | `a0` | 96 |
| FF6 (SPC) | `1881` | `c4` | 60 |

FF8, FF9 and Chrono Cross: see [akao-psx-opcodes.md](akao-psx-opcodes.md).
To find an SNES table, look for the routine that pushes two bytes from a table and returns (FF6 `05B5`).

## Other servers

Read about, not tried:

- [bethington/ghidra-mcp](https://github.com/bethington/ghidra-mcp) (7.2.0, December 2026), the one this question started with: 229 tools by its
  own count, with a GUI plugin and a headless server. It can run scripts, but only after `GHIDRA_MCP_ALLOW_SCRIPTS=1`, which lets the client run
  any code. It is worth a look if an agent should work in the project that is open in the Ghidra window.
- [ReVa](https://github.com/cyberkaida/reverse-engineering-assistant): a Ghidra extension, also headless.
- [LaurieWired/GhidraMCP](https://github.com/LaurieWired/GhidraMCP): the best known, with few tools.

In the [Hacker News thread](https://news.ycombinator.com/item?id=46882389) about bethington's server, one user got reliable results from generated
PyGhidra scripts, and another suggested one tool that runs scripts instead of many tools. Others warned that many tools fill the context.
