# Project Instructions for AI Agents

This file provides instructions and context for AI coding agents working on this project.

## Project Vision & Relationship to vgmtrans

GME (game-music-extraction) extracts and converts video game music from many platforms
(NES, SNES, PSX, C64, arcade) into MIDI, MusicXML, and human-readable disassembly. The
ultimate goal is to automate production of **sheet music scores** so humans can play the
songs together. There are two main efforts: the AKAO sound format (Square/Enix driver:
FF7/8/9, Chrono Cross, plus SNES titles) in `akao/`, and, more recently, instrument
analysis in `instrument_analysis/`, which recommends General MIDI mappings and recovers
pitch and chord structure from game and tracker instruments.

[vgmtrans](https://github.com/vgmtrans/vgmtrans) is a mature C++/Qt tool that parses game
music formats (including AKAO) and exports MIDI/SF2/DLS. GME's relationship with it is
**complementary, not competing**:

- **GME is a fallible second implementation, not gospel and not code to be migrated.**
  The Perl and Python extractors here are *not* destined to be ported into vgmtrans — but
  neither are they ground truth. These are decades of accreted reverse-engineering notes,
  and they carry their own bugs and gaps, so treating them as a spec vgmtrans must match is
  the wrong stance. Their value is as an *independent second reading of how the game code
  actually works*, which we use to (a) improve the correctness and musicality of conversion
  output, and (b) cross-check vgmtrans's parsers. When GME and vgmtrans disagree on an
  opcode — or one handles a case the other misses — that **discrepancy is the signal**: at
  least one side is wrong or incomplete. The work is to surface those mismatches and
  reconcile *both* against the real authority (the game's own code and runtime behaviour).
  Sometimes that fixes vgmtrans; sometimes it fixes GME's notes. The deliverable is
  reconciled parity and better format documentation, not a winner.

- **Three integration paths** (sequenced, not exclusive; not yet committed to any):
  - **Path A — Upstream the generically-useful pieces** (raw ROM/CD-image input loaders,
    optional-sample-collection loosening, AKAO parser parity fixes, data-driven scanner
    constants). Delivered as upstream PRs; this is how the `8lo` epic is scoped.
  - **Path B — Consume vgmtrans as a library/backend.** GME's sheet-music goal is
    mission-adjacent for vgmtrans (it targets playback/preservation, not notation), so the
    score layer naturally lives as a separate consumer on top of vgmtrans — no need to win
    that argument with the maintainers.
  - **Path C — Hard fork.** Only if we decide to add functionality the maintainers do not
    want. High solo-maintenance cost; a fallback, not a default. Trigger = maintainers
    rejecting the *broadly useful* pieces (Path A), not rejecting score generation.

- **Default: pursue A + B; hold C as a documented fallback.** The cheap experiment that
  decides A-vs-C is engaging the maintainers (bead `8lo.10`) before sinking large effort.

- **Operating rules:** vgmtrans dev happens in the fork clone (`origin` = CBongo/vgmtrans,
  `upstream` = vgmtrans/vgmtrans). Issue tracking (beads) **stays in the GME repo** even for
  vgmtrans work — keeping the fork beads-free keeps PR branches clean for upstream (which
  uses GitHub Issues). The *only* trigger to migrate beads into the fork is a committed Path
  C hard fork. Deliver vgmtrans changes as upstream PRs; record the PR link on the relevant
  bead (e.g. PR #914 ↔ bead `4tn`). Machine-specific paths and agent autonomy settings live
  in local config (`.claude/`), not here.

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:7510c1e2 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Work only the owner can do (listening, judgment calls, missing files, GitHub posts) goes in [`docs/human-research-todo.md`](docs/human-research-todo.md). If it blocks a bead, also label the bead `blocked-on-human`; both go in together. When it is answered, follow that file's retiring steps. Look for agent work with `bd ready --exclude-label blocked-on-human`
- Use `bd` for all task tracking, not TodoWrite, TaskCreate, or markdown TODO lists, even when a skill suggests one of those
- Run `bd prime` for detailed command reference and session close protocol
- Keep project knowledge in `bd remember`, not in harness memory files (`MEMORY.md` and similar). Personal, per-operator preferences may go in the harness's own memory

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.

## Session Completion

Finish a work session by getting your work onto the remote, because unpushed work is stranded on this machine:

1. File issues for anything that needs follow-up.
2. If code changed, run the tests, linters and builds that cover it.
3. Close finished issues and update in-progress ones.
4. Commit the changes you made this session, then run `git pull --rebase --autostash` and `git push`. The working tree holds long-standing unrelated modified and untracked files, so stage your own files by name and leave the rest, including stashes and branches you did not create. Plain `git pull --rebase` refuses to run with those modified files present; `--autostash` stashes them and restores them afterwards. If restoring conflicts, git keeps the stash: leave it in place and report it.
5. If the pull or push fails, fix the cause and retry. If the fix would discard or overwrite work you did not create, stop and report the exact error.
6. Hand off with a summary of what changed, what was pushed and what is left.
<!-- END BEADS INTEGRATION -->

## Commit & Push Policy

This repository opts in to the beads **team-maintainer** profile. That is standing
authority to commit your own work, `git push`, and `bd dolt push` without asking first,
both at session end and whenever a finished piece of work is ready. It overrides the
conservative default that `bd prime` prints. A current instruction from the user not to
commit or push still wins, and subagents leave commits, pushes and `bd` state changes to
the orchestrator.


## Build & Test

There is no build step for the Python and Perl tools. Run tests from the repository root:

```bash
python -m unittest discover -s instrument_analysis/tests -p 'test_*.py' -v
python akao/tests/regression.py   # AKAO sample songs against a baseline; needs the ROMs and disc images
```

`regression.py` reports games with a missing image as `SKIP`; set `GME_IMAGE_PATH` to a folder holding `psx/` or `snes/` to search there too. After an intended output change, review the `DIFF` lines and rerun with `--update`. `extract_akao.py` itself exits 0 when a song fails, so read its output for `ERROR:` lines.
