# Instrument Analysis

This Python package combines extracted instrument data, native chip renders, sequence usage and audio features to rank
General MIDI replacements for game and tracker instruments, and to reconstruct chords baked
into samples. The work is tracked under epic `gme-0r4`; run `bd show gme-0r4` for status.

- **docs/instrument-analysis-schema.md** - Start here: the data contract, design rules and pitch conventions
- **docs/instrument-*.md** - One document per stage (rendering, ranking, composites, source claims, review, calibration)
- **schemas/** - Versioned JSON schemas and examples
- **benchmarks/instruments/** - Benchmark and review plans
- **instrument-renders/** - Generated output (gitignored)

Working rules:
- Keep source facts separate from inference, and abstain when the evidence is ambiguous
- For instrument identity and voicing, prefer the documentary source sheets over the patch
  maps in the legacy Perl scripts. Those maps are provisional: the scripts prioritized note
  transcription. Use the scripts to locate sample tables and decode note events
- Render silently: file output only, with audible playback opt-in
