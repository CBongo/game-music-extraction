#!/usr/bin/env python3
"""Make a page for naming the instruments of Final Fantasy X by ear (gme-55b.16).

For each program it plays one note, a passage of it alone, and the same passage with the whole band, straight from the samples, envelopes, levels
and bends that ps2/ffx/ffxmus.py reads. Reverb, vibrato, tremolo and pan are left out. The page saves the choices as PAGE_labels.json: MD5 hashes
of the program's samples -> General MIDI program (0-127), or minus the drum key, and a comment.

Usage: python tools/ffx_instrument_page.py RIP PAGE (--next N | --song ID ...) [--drums] [--jobs 6]
  RIP is the folder of .minipsf2 files. --next chooses the songs whose samples without a name (instruments in ps2/ffx/songs.yaml) play the most
  notes in all songs, counting those of the songs before as named. --drums makes a page of doubtful drums instead: those on keys other than
  General MIDI's usual ones (35-59), and those of programs with one or two keys, which can be something else.
  Needs a Python with numpy, scipy and soundfile, such as the one in docs/instrument-models.md.
  The page holds game audio, so keep it in an ignored folder such as akao/mid/review.
"""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "tools"), str(REPO / "ps2" / "ffx")]

import ffxmus  # noqa: E402  (it adds akao/ to the path)
import instrument_page  # noqa: E402
from instrument_page import Layer  # noqa: E402

USUAL_DRUMS = range(35, 60)
KIT_KEYS = 3  # A program of drums with fewer keys may not be a kit


class Song(instrument_page.Song):
    def __init__(self, song: ffxmus.Song, percussion: set, instruments: dict):
        self.bank, self.kits = song.bank, ffxmus.find_kits(song, percussion, instruments)
        notes, controls, _ = ffxmus.collect(song, self.kits, {})
        tempos = [(event.time, event.values[0]) for event in song.events if event.code == 8]
        super().__init__(song.id, song.title, notes, controls, [(0, song.tempo), *tempos], song.division)
        self.keys = defaultdict(set)
        for note in notes:
            self.keys[note.program].add(note.key)

    def read_bends(self, items: list) -> list:
        """(time, semitones). The range of the bend can change."""
        bends, semitones, bend = [], 2, 0.0
        for time, kind, values in items:
            if kind == 14:
                bend = ((values[1] << 7 | values[0]) - 8192) / 8192
            elif kind == 11 and values[0] == 6:
                semitones = values[1]
            else:
                continue
            bends.append((time, bend * semitones))
        return bends

    def layers(self, note: ffxmus.Note) -> list[Layer]:
        # The level of the sample is in the velocity. That chooses the sample in four programs only, and there it is nearly right
        region = ffxmus.find_region(self.bank[note.program], note.key, note.velocity)
        return [Layer(region.data, region.hash, region.root, 1, 1, region.envelope)]

    def is_kit(self, program: int) -> bool:
        return self.kits[program]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rip", type=Path)
    instrument_page.add_arguments(parser)
    args = parser.parse_args()
    config = yaml.safe_load((REPO / "ps2" / "ffx" / "songs.yaml").read_text(encoding="utf-8"))
    instruments, songs, seen = config.get("instruments") or {}, [], []
    for path in sorted(args.rip.glob("*.minipsf2")):
        song, data = ffxmus.load_song(path)
        if data not in seen and sum(0x10 <= event.code <= 0x13 for event in song.events) >= ffxmus.FEWEST:
            songs.append(Song(song, set(config["percussion"]), instruments))
        seen.append(data)

    def asks(song: Song, key: tuple) -> bool:
        if key[1] is None:
            return not args.drums
        return args.drums and (key[1] not in USUAL_DRUMS or len(song.keys[key[0]]) < KIT_KEYS)

    instrument_page.write_page(args, songs, set(instruments), asks, "program")


if __name__ == "__main__":
    main()
