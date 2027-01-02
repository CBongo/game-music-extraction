# game-music-extraction
Scripts etc. used for extracting music sequence data from console and home computer games.

Organized by system.

Most of the scripts are in Perl, and make extensive use of the perl-midi package to handle reading/writing
MIDI files.  The extractor for Square's games on SNES and PlayStation (akao/) is in Python, and writes sheet
music as well.

If I've analyzed a game enough, I'll have a file named `<game>mus.pl` that when run reads a ROM or disk image
and generates a set of General MIDI files (in the mid/ directory) that attempt to represent the original sequenced
music for the game.  In some cases it also generates a set of text files (in the txt/ directory) that are
a sort of "disassembly" view of the sequence data.  In other cases, this is done with a separate
`<game>mustxt.pl` script instead.

I've also pulled in data from other sources, such as OST track listings to get "official" song names.

Some of the scripts are pretty far along and yield listenable results for the MIDI files.  Others are just far
enough along to get basic note data and may not have reasonable patch mapping yet and sound horrendous.

## Sheet music

The scores have two intended uses:

1. **Rendering the original music faithfully.**  The score should show the piece as it was composed, before it was
   shoehorned into the limitations of the console.  At most, it interprets the sequence data to infer that
   intent.  For example, the game holds the notes of a piano arpeggio into each other; the score shows
   plain sixteenth notes with a direction such as "con pedale".
2. **A basis for further arrangement**, such as fleshing out an orchestral score, making a flute choir version, or
   remixing the music into something new.  Here the score should leave the choices to the arranger, so parts
   with only a few notes are kept: they are easier to delete than to find again.

Scores are MusicXML files, meant to be opened and polished in notation software such as MuseScore.  By default there
is one staff per voice of the game.  With `--patch-based-tracks` there are parts for the players of each instrument
instead, and the same file serves as the conductor score: MuseScore makes a part for each instrument when it opens it.
`--chords` adds estimated chord symbols above the first pitched part, for arrangers.

    python akao/extract_akao.py akao/som.yaml ROM --song 0x0D --patch-based-tracks
    python tools/nspc_scores.py mario --patch-based-tracks
    python tools/nspc_scores.py arcade/gradius3 --patch-based-tracks
    python tools/midi_scores.py nes/smb
    python tools/midi_scores.py psx/lod
    python tools/midi_scores.py psx/xenogears
    python tools/midi_scores.py psx/fft
    python tools/midi_scores.py ps2/ffx

The second script covers F-Zero, Super Mario World, Lemmings, both versions of Gradius III and Pac-Man
(`arcade/pacman`), the third the eight NES games in
`nes/scores.yaml`, The Legend of Dragoon (`psx/lod`), Xenogears (`psx/xenogears`), Final Fantasy Tactics (`psx/fft`) and Final Fantasy X (`ps2/ffx`), with one staff per voice unless `--patch-based-tracks` is given.  Run the game's extractor first.

## Game data and notes

ROMs and disk images are not included for copyright reasons.  It's the internet; they're not hard to track
down yourself.  Check the filenames and comments in the scripts to find out which version I used; in most cases
it's the US/North American release.  A couple of them are done off fan patches to the Japanese version; assuming
the patch isn't too intrusive, the original JP ROM will probably work OK too.

My notes on the game code can usually be found in a notes.txt or work.txt, and in disassembly files (.dis) as
comments.

My personal goal for this project has been to identify the source sequence data in order to produce automated,
note-exact sheet music for game music, and generally to understand and appreciate the specific arrangements
that game composers and sound designers have used to make the music that I have loved since I was a child.
That, and I can't help but want to take things apart to see how they work :)

Feedback or assistance is welcomed.  I'm not hard to find.

 -- Bongo
