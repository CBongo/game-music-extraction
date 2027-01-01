# AKAO Sound Format

The AKAO extractor in this folder extracts music from PlayStation games (Final Fantasy VII, VIII, IX, Chrono Cross, Vagrant Story, Chocobo Racing, Chocobo's Mysterious Dungeon and its sequel Chocobo's Dungeon 2, Front Mission 3) and Super NES games that share a common sound driver (AKAO).

## Specific goals for the AKAO subproject
- Move from perl scripts to Python to enable more collaboration with other developers
- Use the existing extraction programs as a basis for interpreting the song data
- Create a program that can extract from any AKAO game on several platforms
- Use an intermediate representation (IR) to help separate the specifics of reading
  and decoding AKAO sequences on various platforms from rendering into the output formats
- The IR should be comprehensive and able to represent all events from all of the games
  using the AKAO driver
- Use a configuration file to encapsulate as much game-specific metadata as possible
- Eliminate as much game-specific code from the main script as possible, using high-level
  flags or data in the configuration files where needed to handle idiosyncracies
- Leverage object orientation and idiomatic Python where it makes sense to minimize
  code duplication 
- Suggest aggressive refactoring as needed to achieve these goals 

## Key Files and Directories

### AKAO Extractor (Python - Current Development)

The extractor is organized into focused modules for maintainability:

- **akao/extract_akao.py** - CLI entry point
- **akao/extractor.py** - Main orchestrator: ROM/ISO loading, format detection, batch processing
- **akao/psf.py** - PSF rips of PlayStation games: a folder of them can stand in for a disc image
- **akao/format_base.py** - Base classes: SequenceFormat ABC, GM name tables, MIDI render strategies, shared utilities
- **akao/format_snes.py** - SNES format handler: SNESUnified class for FF2/3/5, CT, SD3, SoM
- **akao/format_psx.py** - PSX format handlers: AKAONewStyle for FF8/9, Chrono Cross, Vagrant Story, Chocobo Racing, Chocobo's Dungeon 2 and Front Mission 3, AKAOFF7 for FF7 (both extend AKAOBase), AKAODungeon for Chocobo's Mysterious Dungeon (extends AKAOFF7)
- **akao/ir_events.py** - Intermediate representation event definitions
- **akao/output_generators.py** - MIDI and text output generators
- **akao/midi_channels.py** - Which voices share a MIDI channel in songs with more than 15
- **akao/midi_slides.py** - Pitch slides as notes and pitch bends in MIDI files
- **akao/musicxml_generator.py** - MusicXML scores: quantizing, ties, rests, tuplets, clefs, estimated keys. `write_score()` is also used by `tools/nspc_scores.py` for other SNES games and two arcade games, and `tools/midi_scores.py` for NES games
- **akao/chords.py** - Estimates the chords of a song, for the chord symbols of `--chords`
- **akao/score_parts.py** - Parts for players: shares the notes of each instrument among as few players as can play them
- **akao/*.yaml** - Song configuration files (ff2.yaml, ff3.yaml, ff9.yaml, etc.)
- **akao/label_instruments.py** - Writes the names chosen on a page of `tools/psx_instrument_page.py` to `akao/*_instruments.yaml`; see docs/akao-psx-instruments.md
- **akao/tests/** - Test scripts for validation; `regression.py` is the main check

### Legacy Extractors (Perl - Reference)

- **{PLATFORM}/{GAME}/{GAME}mus.pl** - Perl source to extract MIDI files (and sometimes text disassembly)
- **{PLATFORM}/{GAME}/{GAME}txt.pl** - Perl source to disassemble music sequence if separate from above

{PLATFORM} can be "snes" or "psx" and {GAME} will typically match the YAML file.

## Architecture Overview

The AKAO extractor uses a two-pass architecture:

1. **Pass 1**: Parse raw AKAO opcodes → Generate IR (Intermediate Representation) events in native ticks
   - Native tick resolution: Game specific, typically 48 ticks per quarter note
   - Handles opcodes (note on/off, tempo, volume, pan, pitch bend, loops, etc.)
   - Outputs `.ir` files for debugging

2. **Pass 2**: Process IR events → Generate MIDI/MusicXML in MIDI ticks
   - MIDI tick resolution: 96 ticks per quarter note (tick_scale = 2 when native resolution is 48)
   - Expands loops to play intro + 2 full loops
   - Outputs `.mid` and `.musicxml` files, and `.events` files for debugging

## PSF rips

A PSF file is the console's memory with the driver and one song. The source can be a folder of them (`akao/psf.py`):

- A song's `file_path` is the name of a file, `offset` the address of its sequence in memory. Table addresses are in memory too, and are read
  from the first file
- Sample sets are found in all files. The set that a file's own sequence names wins over a set with the same number elsewhere: Chocobo Racing's
  sound effects have the number of the set of song `1C`
- In Front Mission 3 all songs name set 0, but each has its own. `sample_set_per_song: true` in the YAML file numbers them `0x100` + the song's
  number, also in the instrument and octave files
- Songs of Chocobo's Mysterious Dungeon are packed in memory, so `length` is the packed length
- A rip can be trimmed to the bytes that each song needs. Where a table or function has zeros, merge the memory of all files
- Check that the driver in a rip is the game's own. Some rips play the data with another game's driver, and only a tag says so

## Critical Timing Concepts

- **Native ticks**: usually 48 ticks/quarter note (used in Pass 1 and IR files)
- **MIDI ticks**: 96 ticks/quarter note (used in Pass 2 and output files)
- **Tick scale**: Always 2 when native ticks are 48 (MIDI ticks = native ticks × 2)
- **MusicXML divisions**: 96, matching the MIDI tick resolution
- **Time signatures**: PSX songs carry them (FE15, or FD in FF7) and they set the barlines. SNES
  songs have none, so they are written in 4/4 unless the song's `time_signature` in the YAML file says otherwise.
  `pickup: "1/4"` next to it makes the first bar that short: bar 0 in the score, a 1/4 bar in MIDI.
  Both are mostly estimates from `tools/metre_estimate.py` (`docs/metre-estimate.md`)
- **Note length**: Pass 2 note events have `duration` (sounding, shortened by the gate) and
  `written_duration` (full length, used for notation)
- **Note velocity**: the loudest level (on PSX expression x track volume) reached while the note sounds, ties
  included, because many notes start silent and fade in. On PSX, Pass 2 leaves out notes still at 0, which are never heard
- **Fades (PSX)**: a fade takes its first step on the tick of its command. A new expression or pan ends it; a new track volume doesn't
- **FF7 drums**: each of the 12 drums sets the voice's expression and pan, which stay until the next command
- **Pan (SNES)**: `pan_range: 255` in the YAML file if the driver uses all 8 bits (0x80 = center), otherwise 7 bits.
  In CT each drum of the percussion table also sets the voice's pan, and its note replaces the voice's note and octave.
  `VoicePan` steps fades and sweeps (`pan_sweep`) tick by tick; in SD3 not on the tick of a note (`updates_on_note_tick`)
- **Loop playback**: Target time = intro_time + 2 × loop_time (in native ticks)
- **Loop rules**: The drivers count and leave loops differently; `loop_rules` in the SNES YAML files
  describes each one. `_next_event()` runs loops and jumps for both the loop analyzer and Pass 2
- **Slurs (FF6, CT, SD3, PSX)**: the driver looks ahead to the next note, so the last note of a slur is released early
  like any other (`Pass2State.end_slur()`, `slur_lookahead` in the SNES YAML files). A rest ends the slur, and so does a
  patch change in FF6 and CT, but not a slur that began just before it. On PSX, the `FD` rest leaves the slur on. In FF7
  every rest ends the slur, and `D0` holds notes to their full length until `D1` (the IR's roll). In CT a patch change also breaks a tie (`patch_breaks_tie`)
- **Checked against the drivers**: all SNES songs match note for note in MAME (`docs/snes-driver-check.md`,
  `docs/ff6-driver-check.md`). Rerun `tools/snes_driver_check.py` or `tools/ff6_driver_check.py` after changing SNES timing
- **Gate**: notes are released 2 ticks early, in FF2 (`0937`) and SD3 (`0CFA`) 1 tick (`gate_time`). The drivers test for
  exactly that count (CT `03BB`, FF5 `0346`, SoM `0336`, FF6 `0347`, FF8 `8001B0CC`), so a note or last tie that short is
  held to its end (`Pass2State.gated()`). FF2's `DE` and SD3's `DD` shorten notes further. A tie after a rest is silent
- **Tempo**: all voices share it, and any tempo command cancels a running fade. Pass 2 records the commands;
  `merge_tempos()` turns those of all voices into one list
- **Channels**: Pass 2 marks drum notes with `percussion`; `assign_channels()` in `midi_channels.py` picks channels. Drums use channel 10.
  Over half the PSX songs have more than 15 melodic voices, and many programs ignore MIDI ports, so there the voices that sound together
  least share a channel. Each sets its own instrument, volume and pan again when it takes over. Only voices that do overlap get another port
- **Octaves**: notes are written where they sound, not where the game's key is. SNES: `transpose` in `patch_map`, measured with
  `tools/snes_octaves.py`. PSX: `octave_file` in the YAML file, written by `tools/akao_octaves.py --write`
- **Staccato in scores**: `mark_staccato()` writes three or more short notes in a row, each at most half as long as the time to the next, as
  longer notes with a dot; full notes may alternate with them (a bass with short chords). MIDI keeps the played lengths
- **Tempo marks in scores**: dotted quarters in 3/8, 6/8, 9/8 and 12/8, or eighths for a song whose dotted quarter is slower than 45
  (`tempo_unit()`); quarters in all other metres
- **Gradual tempo changes in scores**: `write_tempos()` writes changes in one direction, at most two quarters apart, as "ritardando" or "accelerando"
  ("poco" below 10%, "molto" from 35%), then "a tempo" or the new number if that tempo stays; a single change is a number. Every step stays in the file as a
  `<sound>` for playback. The words are without a dashed line, because MuseScore reads those as lines of one staff that the other parts don't get
- **Dynamics in scores**: `mark_dynamics()` works from each note's `levels` (volume at its start and end). `choose_dynamics()` weighs
  the distance from the notes against a fixed cost per mark; gradual changes become hairpins, single loud notes accents. `forte_level` in the
  YAML file is the level written as *f*, because the games are mixed at different levels. Written levels follow the game's mix; adapting them
  to an ensemble is the arranger's job (owner, 2026-12-28)
- **Swells in scores**: a held note's hairpin covers the time in which the level changes (`change` on Pass 2 notes, from `follow_level()`), not the
  whole note. Four or more equal swells in a row have two hairpins and a text such as "crescendo pp–mp on each note in 2 beats". A change of less
  than a beat is the note's attack and isn't written
- **Slurs in scores**: `mark_slurs()` follows the driver's slur command (`slurred` on Pass 2 notes). Over 16 beats it writes "legato" instead.
  FF2, FF5 and SoM songs have no slurs. The roll isn't written: it only closes the gaps between notes
- **Noise generator**: notes played while it is on (`Pass2State.noise`) become `NOISE_NOTE` (format_base.py): Seashore in the MIDI file, and a
  part on one line in the score. Their key means nothing. Outside sound effects only four songs use it, always for long sounds: Chrono
  Trigger `11` and `32`, Chocobo's Dungeon 2 `C8`, and FF6 `50`, where it is silent
- **Pitch slides in scores**: `PitchSlides` (format_base.py) gives Pass 2 notes their `slides` or `glide`. Most slides begin at a tie and are over at
  once, so they are notes without a new attack: FF7 "You Can Hear the Cry of the Planet" has an arpeggio of 583 of them in one held note. `split_slides()`
  makes them notes; slower slides get a line, or a scoop, fall or the like at the edge of a note. In MIDI files, `midi_slides.py`
  does the same with quick slides and writes the others as pitch bends (range 24 semitones; a wider slide is a jump). A slide that interrupts another
  goes on from the pitch of the moment (FF7 `800317A8`). Where a sliding note sounds together with another on its channel, it jumps too. Check with `tools/akao_slide_check.py`
- **Grace notes in scores**: `find_graces()` takes up to three notes of at most a 32nd and 0.08 s that lead into a note three times as long as all of
  them. The long note moves to the beat if the first grace note was on it. Not for drums (flams), and not in MIDI files
- **Tremolos and drum rolls in scores**: `merge_tremolos()` writes four or more strokes of one pitch, 12 ticks (32nds) or less apart, as one note with
  tremolo strokes, and a hairpin if they get louder or softer. It starts and ends on sixteenths (triplet eighths in 12/8); the hit after a roll stays a note.
  Three strokes, counting the flags of the note, are 32nds; faster rolls have three whatever the note. Drums hit during a roll are a voice of their own.
  MIDI files have every stroke, and MuseScore plays 32nds from the score
- **Trills in scores**: `merge_trills()` writes six or more notes faster than sixteenths that alternate by a semitone or whole tone as a trill on the lower one
- **Keys in scores**: estimated by `estimate_key()`; `key: "D major"` on a song in the YAML file replaces the estimate. Where two keys
  fit about equally, the tonic chord with more weight decides, unless C fits best. That choice is uncertain: on songs with a clear key it is right in 64%,
  the first or most common bass note in about 60% (`gme-9rr.41`)
- **Key changes in scores**: `set_keys()` divides a song without a `key` in the YAML file. `find_key_changes()` weighs accidentals against changes; a key
  lasts 8 bars or more, and the changes stay only if at least 15% of the song's accidentals go away. In 85 of 906 songs they do, by more than half in total
- **Triplets as 12/8**: `judge_feel()` finds songs in 2/4, 3/4 or 4/4 in which at least 92% of the divided beats are triplets, and writes them in
  6/8, 9/8 or 12/8. `feel: compound`, `swing` or `straight` on a song in the YAML file decides it instead. `make_compound()` stretches the notes after `quantize()`, because all steps before allow for a fixed number of ticks of lateness. MIDI files keep x/4
- **Swing**: if at least 90% of those triplets are just long-short pairs, `straighten_swing()` writes the pairs as plain eighths, and the score says
  "Swing". Beats with other triplets stay triplets. The score gives the ratio as 3:2, because MuseScore 4.7 reads it the wrong way round and plays that
  as 2:1; it crashes if one `<sound>` has both a tempo and `<swing>`
- **Low samples** (`patch_map_low`): FF5, FF6 and CT keep single cycles of synth waveforms in sound memory from `4800` on, mostly the same ones. Sound
  effects use them, and a few songs. Two have no tuning in the driver's table, so they sound 14 semitones above and 5 below the key: `tune` in the
  YAML file is an offset in semitones on top of the octaves of `transpose`
- **Clefs with an 8**: below for low parts, above for parts with at least 25% of their notes over three ledger lines (`is_high()`), but not for strings
  and woodwinds, whose players read those. Xylophone, celesta and glockenspiel are written where they sound if the game plays them below the real one's range
- **Checking all scores**: `tools/score_check.py` validates the scores of whole folders and ranks them by signs of bad notation (12 s for all games)
- **Transposing instruments**: all of `TRANSPOSITIONS` sound right in MuseScore, and their concert keys and spelling equal those of the other parts (`gme-9rr.63`).
  A song in F# with an instrument in Bb is written in Gb, because that part would need 8 sharps
- **Chord symbols** (`--chords`): `estimate_chords()` divides the song into stretches of up to 8 beats that fit a chord best, with a cost for each change.
  Its costs were set on three arrangements of Pachelbel's Canon from the Sidplayer collection and checked on three others: root and mode are right in
  84-93% of the beats of four of the six, and in 66% and 44% of the other two. Typical errors: a lone bass line gets chords, and two triads with common
  notes become a seventh chord. On a transposing part the symbols are transposed with it
- **Parts for players** (`--patch-based-tracks`): `arrange_parts()` gives each instrument as many parts as it has notes at the same time.
  An instrument is a sample of the game: two samples with the same `gm_patch` stay apart, in scores and MIDI files. Names hold the sample's number,
  not the song's slot (`instrument_name()`): "Flute 2 (17)". A PSX key split instrument has the numbers of its samples, "20-2B".
  Pianos, organs and harps become one part on two staves; guitar lines are joined if one player can reach them. Transposing instruments are written
  in their own key. One MusicXML file is both conductor score and parts: MuseScore makes a part per instrument when it opens it (Parts button).
  A strummed chord (voices in equal steps of a few ticks) gets one start time in `align_strums()`, and a strum sign or "simile" in `mark_strums()`.
  `keyboard_staves()` shares the lines between the hands: the lowest ones of each bar go to the left hand, as many as cost least over the song (two
  rhythms in a hand, wide chords, ledger lines, changes). `choose_clefs()` changes a keyboard staff's clef only where that saves enough ledger lines.
  On the staves of these instruments `two_voices()` cuts notes that ring into the next one, and `RING` holds the direction that says so ("con
  pedale", "let ring", "l.v.", "legatissimo"). A note that outlasts later ones, such as a bass below a melody, keeps its length.
  `drop_echoes()` leaves out passages in which a voice repeats a louder one of the same instrument after a fixed short delay, an imitated echo;
  `mark_echo()` writes "with echo" on the part that plays the notes, and "no echo" where a longer passage has none. MIDI and per-voice scores keep them.
  A sample without `gm_patch` (SNES) or without an entry (PSX) has no name yet: it plays as piano, and its part is "Instrument 0A". `gm_patch: 0` is a real piano
- **Instrument changes in scores** (one part per voice): `mark_instruments()` writes the instrument where a voice changes it, however short the passage.
  Where instruments alternate quickly (4 or more in a row, each two of them within 2 bars of 4/4), the passage gets one text, "alternating:" and their names.
  Drums have none: their place on the staff shows them
- **Repeats in scores**: MusicXML writes intro + one loop with repeat barlines when all voices repeat
  together (`find_repeat()`), otherwise intro + 2 loops. MIDI always has intro + 2 loops. The repeat starts where the loop does, even if
  a few notes at the end of the loop ring into it: those are left out there
- **Shortened parts**: `tools/part_scores.py` reads a finished score and writes a file per part with its own repeats, voltas and
  "Play N times", keeping the score's bar numbers. It unfolds each part again and compares it with the score. The song data's jump commands
  aren't used: many games never have them, and comparing the notes finds the voltas anyway
- **Jumps set by the game** (PSX `FE07`): taken if the song's `game_value` in the YAML file is at least the operand; the default is 0.
  Only three Vagrant Story songs have them

## Loop Analysis

The loop analyzer (`analyze_song_structure()`) identifies:
- Loop start/end points for each track
- Intro time (before first loop)
- Loop time (duration of one loop iteration)
- **Longest track**: Stores `longest_intro_time` and `longest_loop_time` for the track with the maximum total playthrough time
- Song length calculation: MIDI and MusicXML generation both use the longest track's times: `target_time = intro_time + 2 × loop_time`

## Emergency Brakes

Pass 2 stops a track at any of these limits, to prevent infinite loops:
- Wall-clock time: 5 seconds (PSX), 2 seconds (SNES)
- MIDI events: 100,000 (PSX), 50,000 (SNES)
- An iteration cap scaled to the number of IR events
- The time and event limits stop silently, so a long song can be truncated without a warning

## File Count

It is OK to split a script to make it easier to understand (some of the IR code is in its own file), but keep
`akao/` to about 10 source files.

## Common Operations

### Extract a single song
```bash
cd akao
python3 extract_akao.py ff9.yaml /path/to/ff9_disc1.bin --song 0x22

# A game read from PSF files: name their folder
python3 extract_akao.py chocobo_racing.yaml /path/to/chocoboracing
```

### Extract all songs in a YAML config
```bash
cd akao
python3 extract_akao.py ff9.yaml /path/to/ff9_disc1.bin
```

FF7's songs are inside compressed field and minigame files; `file_path` in `ff7.yaml` names one file for each, and
`tools/ff7_find_songs.py` finds them on an image. The three US discs have the same songs.

FF9's songs are spread over four discs. `disc` in `ff9.yaml` says which one, the extractor recognizes a disc by the
name of its executable (`discs`), and it extracts only that disc's songs. Run it once per disc to get all 113.

### Run with timing debug output
Stderr shows the intro, loop and target times for each song (from `MidiGenerator.generate()`),
plus warnings for unknown PSX opcodes and for PSX tracks that hit the iteration cap. For Pass 1 detail, read
the `.ir` file.

## Known Issues and Gotchas

1. **MIDI tick scale must be 2**: Hardcoded throughout the codebase
2. **MusicXML divisions must be 96**: Must match MIDI tick resolution
3. **Loop times come from the loop analyzer**: MIDI and MusicXML generation both use its longest-track values
4. **IR files are Pass 1 output**: Generated before Pass 2 runs, contain native tick times
5. **Tempo changes affect measure boundaries**: Quarter note duration varies with tempo
6. **Some opcodes are game-specific**: FF7, FF8, FF9 may use different opcode sets

## File Naming Conventions

- Each song generates five files, named `{id} {title}` (id in hex), in subdirectories of the working directory:
  - `txt/*.txt` - Disassembly
  - `txt/*.ir` - IR event dump from Pass 1 (debug)
  - `mid/*.events` - MIDI event dump from Pass 2, as JSON (debug)
  - `mid/*.mid` - MIDI file
  - `xml/*.musicxml` - MusicXML file
- YAML configs specify output titles

## Testing Workflow

1. Make code changes
2. Extract a single test song (e.g., FF9 song 0x22)
3. Check MIDI event count and measure count
4. Verify loop playback duration matches expected (intro + 2 loops)
5. Tell the user which MIDI files to listen to; do not play them yourself unless asked
6. Check MusicXML in notation software if needed

## Dependencies

- Python 3.x
- PyYAML (for config parsing)
- pycdlib (for reading PSX disc images)
- Standard library: struct, io, dataclasses, enum, typing
- MIDIUtil (imported as `midiutil`)

## Related Formats

The repository has multiple extraction programs that have been developed over decades.
They cover several games across many different platforms.  The AKAO extractor is intended
to be a generalization of all of the AKAO-driver (Square/ENIX) SNES and PSX programs.
Since they were deleveoped over time, and each game represents a different level of effort
in handling all of the possible nuances of the game code, it may be helpful to refer
to the old specific game handlers to get insight on how to approach various features.
