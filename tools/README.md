# tools/ index

Look here before writing a script, and add a line for each script you keep. Run them from the repository
root. Paths come from arguments; the usage is at the top of each file.

| Question | Tool |
|---|---|
| Which songs does a vgmtrans change affect? | `vgmtrans_compare.py` |
| Which General MIDI instruments does an audio model suggest for unnamed samples, and how good is it? | `instrument_models.py` |
| Do our note lengths and vgmtrans's agree? | `vgmtrans_compare.py lengths` |
| Do our levels, pans and tempos and vgmtrans's agree? | `vgmtrans_compare.py controls` |
| Does vgmtrans end the notes of an SPC file when the game's driver does (any SNES game)? | `spc_release_check.py` |
| What is in a PSF2 rip (PS2), or unpack it? | `psf2_files.py` |
| Make SPC files of Square's SNES songs from the ROM, to test vgmtrans or listen? | `snes_make_spc.py` |
| Turn a PS2 sound driver (`.irx`) into a file that the next two tools read? | `irx_to_exe.py` |
| What does this driver routine do, or where does this opcode's handler start (PSX)? | `psx_dis.py` |
| Which driver commands touch this field, or what does this routine look like as C, and what calls it (PSX, SPC, NES in any bank; needs Ghidra, and for SPC and NES the ghidra-retro-machines extension)? | `ghidra_ask.py` |
| What does the 6502 code at this address of a .nes file do, or where is its table of note periods? A plain listing in a second, also of code Ghidra misses; `ghidra_ask.py` follows calls across banks; the older `.txt` listings in `nes/` were made with DCC6502, which is not in the repository | `nes_dis.py` |
| What do the unnamed samples of an SNES game (also F-Zero, Mario World, Lemmings and Gradius III) sound like (a page for naming them)? | `snes_instrument_page.py` |
| What do the unnamed FM patches and samples of Gradius III (arcade) sound like (a page for naming them), and in which octave? | `gradius3_instrument_page.py` |
| What does a PSX song sound like with the game's own samples (MIDI, SF2, WAV)? | `akao_soundfonts.py` |
| Do the pitch slides in the MIDI files of an AKAO game follow the song data? | `akao_slide_check.py` |
| Which PSX samples sound an octave (or more) from the written note? | `akao_octaves.py` |
| The same for the instruments of the SNES games? | `snes_octaves.py` |
| Which PSX drum samples are clearly bass drums, toms, closed hi-hats or shakers? | `akao_drums.py` |
| Do the extracted FF6 songs match what the game's own driver plays (notes, times, octaves)? | `ff6_driver_check.py` |
| The same for CT, FF2, FF5, SD3 and SoM songs (notes, times, lengths)? | `snes_driver_check.py` |
| The same for F-Zero, Mario World, Lemmings and Gradius III (Nintendo's driver, Perl extractors), with pan, loudness and octaves? | `nspc_driver_check.py` |
| The same for Mega Man, Mega Man 2, Bionic Commando, Legendary Wings, Super Mario Bros., Wizards & Warriors, Tetris (Nintendo's), Dr. Mario, Contra, Teenage Mutant Ninja Turtles, Castlevania II, Life Force, Super Mario Bros. 2 and 3, Zelda II, Punch-Out!!, River City Ransom and Super Dodge Ball (NES, from a .nes or NSF file)? | `nes_driver_check.py` |
| Scores (MusicXML) of the F-Zero, Mario World, Lemmings, Gradius III (SNES and arcade) and Pac-Man songs? Settings in `snes/scores.yaml` and `arcade/scores.yaml` | `nspc_scores.py` |
| Scores of the NES songs, The Legend of Dragoon and Final Fantasy X, from their MIDI files? Settings in `nes/scores.yaml`, `psx/scores.yaml` and `ps2/scores.yaml`; `follow_beat` there is for songs that were played freely (`follow_beat.py`) | `midi_scores.py` |
| Are all scores valid MusicXML, and which look badly notated (tuplets, ties, ledger lines, accidentals)? | `score_check.py` |
| Each part of a score as a file of its own, shortened with repeats and voltas (any MusicXML file of the extractors)? | `part_scores.py` |
| The same for Gradius III arcade (Z80, run in MAME), with levels? | `gradius3_driver_check.py` |
| The same for Pac-Man arcade (Z80, run in MAME)? | `pacman_driver_check.py` |
| The same for Xenogears and Final Fantasy Tactics (PSX, `smds`), tick by tick, with slides, volume and pan? | `smds_driver_check.py` |
| The same for Adventure Construction Set, Racing Destruction Set and Sidplayer songs on the C64? | `c64_driver_check.py` |
| Do the slides of converted Sidplayer songs follow the player's? | `sidplayer_slides_check.py` |
| Do the Apple II Adventure Construction Set MIDI files match the Mockingboard and speaker drivers? | `acs_apple_driver_check.py` |
| How loud are the patches, samples and drums of Gradius III arcade next to each other? | `gradius3_levels.py` |
| Which SNES sample plays the part of an arcade patch in Gradius III, and which songs are the same? | `gradius3_ports.py` |
| Which metre and pickup does a song have, if its data doesn't say? See `docs/metre-estimate.md` | `metre_estimate.py` |
| Do volume and pan of the SNES songs match the driver's? | `snes_level_check.py` |
| Do the operand counts in a PSX config match the game? | `akao_opcode_lengths.py` |
| Which songs are on an FF7 disc, and in which files? | `ff7_find_songs.py` |
| Put a drafted issue, pull request or comment on the clipboard; which drafts does the to-do list miss? | `upstream-draft.py <bead>`, `--audit` |
| Which git worktrees are finished and can go? | `worktree-sweep.sh` |

Useful scripts that live elsewhere:

| Question | Tool |
|---|---|
| Did an extractor change alter any sample song, or break a score? | `akao/tests/regression.py` |
| What do the unnamed instruments of a PSX song sound like, and which songs teach the most (a page for naming them)? | `psx_instrument_page.py`, then `akao/label_instruments.py` |
| The same for The Legend of Dragoon, from its samples without vgmtrans? | `lod_instrument_page.py` |
| The same for Final Fantasy X? All three use `instrument_page.py` | `ffx_instrument_page.py` |
| The same for Xenogears and Final Fantasy Tactics? | `smds_instrument_page.py` |
| Merge interleaved arcade ROM pairs | `arcade/gradius3/zippermerge.py` |
