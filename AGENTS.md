# Agent Instructions

These rules apply to every agent here: Claude Code, Codex or any other. `CLAUDE.md` imports this file, so
edit the rules here. Some folders have their own guide; read it before working there:

- `akao/CLAUDE.md`: the AKAO extractor (Square's sound driver on SNES and PlayStation)
- `instrument_analysis/CLAUDE.md`: General MIDI matching and pitch analysis
- `arcade/gradius3/CLAUDE.md`: the Gradius III arcade tools
- `psx/lod/FORMAT.md`: the music format of The Legend of Dragoon
- `psx/smds/FORMAT.md`: the music format of Xenogears and Final Fantasy Tactics
- `ps2/ffx/FORMAT.md`: the music format of Final Fantasy X
- `tools/README.md`: scripts for checking drivers and comparing with vgmtrans

## Purpose

GME (game-music-extraction) extracts and converts video game music from many platforms (NES, SNES, PSX, C64,
arcade) into MIDI, MusicXML and human-readable disassembly. The goal is to automate the production of **sheet
music scores**, so that people can play the songs together.

## Relationship to vgmtrans

[vgmtrans](https://github.com/vgmtrans/vgmtrans) is a mature C++/Qt tool that parses game music formats
(including AKAO) and exports MIDI/SF2/DLS. GME's relationship with it is **complementary, not competing**:

- **GME is a fallible second implementation, not gospel and not code to be migrated.** The Perl and Python
  extractors here hold decades of reverse-engineering notes, with their own bugs and gaps. Their value is as an
  independent second reading of how the game code works. When GME and vgmtrans disagree on an opcode, or one
  handles a case the other misses, that **discrepancy is the signal**: at least one is wrong or incomplete.
  Reconcile both against the real authority, the game's own code and runtime behaviour. The deliverable is
  reconciled parity and better format documentation, not a winner.
- **Three integration paths:**
  - **A: upstream the generally useful pieces** (disc-image loaders, optional sample collections, AKAO parser
    fixes, data-driven scanner constants) as pull requests. The `8lo` epic is scoped this way.
  - **B: use vgmtrans as a library.** vgmtrans targets playback and preservation, not notation, so the score
    layer lives as a separate consumer on top of it.
  - **C: hard fork.** Only if the maintainers reject the *broadly useful* pieces of path A. Their rejecting
    score generation is not a trigger. High solo maintenance cost.
- **Default: pursue A and B; hold C as a fallback.** Asking the maintainers (bead `gme-8lo.10`) comes before
  sinking large effort.
- vgmtrans work happens in the fork clone (`$GME_VGMTRANS`; `origin` = CBongo/vgmtrans, `upstream` =
  vgmtrans/vgmtrans). Beads for it **stay in this repo**, which keeps the fork's PR branches clean; only a
  committed hard fork would move them. Record each PR link on its bead.

## Stop and ask when the owner would be quicker

Some questions take the owner a minute and an agent an hour, with a worse answer. For those, stop before
starting: say what you would do, roughly what it would cost, and what the owner could do instead, and let them
choose. Don't grind through it silently, and don't skip it silently. This covers:

- whether something sounds right, or which instrument a sample is
- metre, key, spelling or layout that the song data doesn't settle
- a missing ROM, disc image or other file
- one emulator breakpoint that would settle what static reading can't
- anything posted under the owner's name: issues, pull requests, comments
- a measurement that is still unclear after two rounds

If other work can go on without the answer, add the question to
[`docs/human-research-todo.md`](docs/human-research-todo.md) and continue. Writing and refactoring code, tests,
disassembly and tracing driver code are agent work: do them.

## Issue tracking

Use `bd` (beads) for all task tracking, not TodoWrite, TaskCreate or markdown lists, even when a skill suggests
one of those. `bd prime` prints the command reference. Look for work with
`bd ready --exclude-label blocked-on-human`.

Issues live in a local Dolt database and sync through `refs/dolt/data` on the git remote.
`.beads/issues.jsonl` is a passive export: don't treat it as the source of truth, and don't `bd import` during
normal work. See [the sync overview](https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md).

### Memories

**Run `bd memories` at the start of a session and again after a compaction.** The startup hook leaves them out,
because hosts cut long hook output to a short preview. The list shows only the start of each memory, so run
`bd recall <key>` for any that touch your task before acting on it. Keep `--no-memories` in the hooks.

Save project knowledge with `bd remember`, not in harness memory files (`MEMORY.md` and similar). Personal
preferences may go in the harness's own memory.

### A bead that waits says so in bd

`bd ready` can't read "do this only after ..." in a description. Record what the bead waits for:

| Waits for | Record it with |
|---|---|
| Another bead | `bd dep add <id> <blocker>` |
| Something we may observe later | `bd defer <id> --reason="TRIGGER: <condition>. Check: <where to look>"` |
| An outside event, such as a vgmtrans release or review | the same, plus `--until=<date>` to look again |
| The owner | `bd label add <id> blocked-on-human` **and** an item in `docs/human-research-todo.md` |

- The label and the to-do item go in together. If only part of a bead waits on the owner, add the item but not
  the label, so the rest stays visible as agent work. When it is answered, follow that file's retiring steps.
- When a condition is met, release the bead in the same session (`bd undefer`, close the blocker, or remove
  the label) and comment on what met it.

## Commit and push

This repository uses the beads **team-maintainer** profile: commit your own work, `git push` and `bd dolt push`
without asking, at session end and whenever a finished piece is ready. A current instruction from the owner not
to commit or push still wins. Subagents leave commits, pushes and `bd` changes to the orchestrator.

Unpushed work is stranded on one machine, so finish a session like this:

1. File issues for anything that needs follow-up.
2. If code changed, run the checks under "Checks".
3. Close finished issues and update in-progress ones.
4. Commit, then run `git pull --rebase --autostash`, `git push` and `bd dolt push`. The working tree holds
   long-standing unrelated modified and untracked files, so stage your own files by name and leave the rest,
   including stashes and branches you did not create. If restoring the autostash conflicts, git keeps the
   stash: leave it in place and report it.
5. If the pull or push fails, fix the cause and retry. If the fix would discard or overwrite work you did not
   create, stop and report the exact error.
6. If you used git worktrees, run `bash tools/worktree-sweep.sh`. It removes those whose work is on `main` and
   reports the rest. After integrating a subagent's worktree, run `bash tools/worktree-sweep.sh mark <path>` first,
   once you have saved any ignored files you need from it: the sweep then removes it without further checks.
7. Hand off with a summary of what changed, what was pushed and what is left.

## Checks

There is no build step. From the repository root:

```bash
python -m unittest discover -s instrument_analysis/tests -p 'test_*.py'   # about 45 seconds
python akao/tests/regression.py                                           # about 30 seconds
python -m unittest akao/tests/test_score_parts.py akao/tests/test_chords.py akao/tests/test_midi_channels.py akao/tests/test_part_scores.py akao/tests/test_midi_slides.py akao/tests/test_psf.py psx/lod/test_lodmus.py psx/smds/test_smdsmus.py ps2/ffx/test_ffxmus.py tools/test_nspc_scores.py tools/test_midi_scores.py   # about a second
ruff check .
```

- `regression.py` compares AKAO sample songs with a baseline. It needs the ROMs and disc images, which it looks
  for in this repo and in the folders in `GME_IMAGE_PATH`; a game without an image is a `SKIP`. After an
  intended output change, review the `DIFF` lines and rerun with `--update`.
- `extract_akao.py` exits 0 even when a song fails, so read its output for `ERROR:` lines.
- **ruff** must report nothing. It is a bug finder here (rules in `ruff.toml`): never run `ruff format`. Fix a
  new finding, or silence that line with `# noqa: XXXX` and a reason.

**Long runs:** start anything over a couple of minutes in the background and wait for the completion notice;
don't poll its output in a loop. Never report a result you haven't seen. The times above were measured on
2026-12-25 with both suites running at once. Measure again before calling a check too slow to run, because a
guessed cost leads agents to skip the run that would have settled the question.

## Files

- **No absolute paths in tracked files.** Other machines have other folders. Write paths relative to the
  repository, take them as arguments, or use one of the variables below. If you find one, fix it.
  To check: `git grep -nIP '(?<![A-Za-z0-9$%])[A-Za-z]:[\\/](?!/)' -- ':!.beads'`
- **Keep scripts that could be useful again.** Look in [`tools/README.md`](tools/README.md) before writing one,
  and extend what is there. Put a new one in `tools/`, with its usage and bead at the top, paths as arguments,
  and a line in that index. Only throwaway glue stays in a scratch folder.
- **Never commit game data**: ROMs, disc images, samples or sequences cut from them.
- Many files here are untracked and can't be restored by git. Look at what is at the target before you
  overwrite or delete it, then use `cp -f`, `mv -f` and `rm -f`, because a confirmation prompt can hang the session.

Machine-specific values go in the environment. Claude Code reads them from `env` in
`.claude/settings.local.json`, which is ignored by git.

| Variable | Holds |
|---|---|
| `GME_IMAGE_PATH` | folders with `psx/` and `snes/` image trees, or a `PSFs/` tree of PSF rips, separated like `PATH` |
| `GME_VGMTRANS` | the vgmtrans fork clone |
| `GME_FLUIDSYNTH`, `GME_SOUNDFONT` | FluidSynth executable, General MIDI SoundFont |
| `GME_OPENMPT123` | openmpt123 executable |
| `GME_MAME`, `GME_MAME_ROMS` | MAME executable, its ROM folder |
| `GME_SNES9X` | Snes9x executable, the source of the SPC700 boot ROM |
| `GHIDRA_INSTALL_DIR` | Ghidra folder, for `tools/ghidra_ask.py` |
| `GME_CGSC` | Compute's Gazette Sidplayer Collection |

Only `regression.py` reads its variable itself. The others are for commands and examples in the docs.

## Code

- Change what was asked or is clearly necessary, and suggest other improvements instead of making them.
- Match the style and structure that is already there.
- Delete unused code. Backwards compatibility doesn't matter: all output can be made again from the config files
  and the game data.

## Text for GitHub

This covers pull requests, issues and comments, for vgmtrans or anywhere else.

- **Agents draft; the owner posts.** The bead holds the master copy, in its description or a new comment (the last
  block wins), one draft per bead, with each marker on its own line:

  ```
  ---8<--- TITLE ---8<---
  One-line title (leave out this marker and the title for a comment)
  ---8<--- BODY ---8<---
  Markdown text
  ---8<--- END ---8<---
  ```

  The owner runs `python -I tools/upstream-draft.py <bead>`, which copies it to the clipboard. Agents check a draft
  with `--show`, which leaves the clipboard alone.
- **One line per paragraph.** GitHub shows every line break in these texts, so prose wrapped at a fixed width
  comes out ragged.
- A pull request draft is ready only when its branch is pushed to the fork, sits on a freshly fetched upstream
  base, and holds only that change. If it builds on another draft, say which must be merged first.
- In the same session, add an item to section 4 of `docs/human-research-todo.md` with the script command, the link
  to post at and anything the owner must do first. Then `python -I tools/upstream-draft.py --audit` must report 0.
  When it is posted, record the link on the bead.
