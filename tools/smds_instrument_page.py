#!/usr/bin/env python3
"""Make a page for naming the instruments of Xenogears or Final Fantasy Tactics by ear (gme-55b.23).

For each instrument it plays one note, a passage of it alone, and the same passage with the whole band, straight from the samples, envelopes, levels
and slides that psx/smds/smdsmus.py reads. Programs that hold the keys of one instrument (groups in songs.yaml) are one question. Reverb, vibrato,
tremolo and pan are left out, and slurred notes have a new attack. The page saves the choices as PAGE_labels.json: MD5 hashes of the samples ->
General MIDI program (0-127), or minus the drum key, and a comment.

Usage: python tools/smds_instrument_page.py GAME SOURCE PAGE (--next N | --song ID ...) [--drums] [--jobs 6]
  GAME is xenogears or fft, SOURCE what smdsmus.py takes. --next chooses the songs whose samples without a name (instruments in songs.yaml) play
  the most notes in all songs, counting those of the songs before as named. --drums makes a page of the samples taken for drums (percussion) instead.
  Needs a Python with numpy, scipy and soundfile, such as the one in docs/instrument-models.md.
  The page holds game audio, so keep it in an ignored folder such as akao/mid/review.
"""
import argparse
from pathlib import Path
import sys
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "tools"), str(REPO / "psx" / "smds")]

import smdsmus  # noqa: E402  (it adds akao/ to the path)
import instrument_page  # noqa: E402
from instrument_page import Layer  # noqa: E402

FULL = 127


class Note(NamedTuple):
    track: int
    program: tuple  # Bank, first program of the instrument, whether the drum table chose it
    start: int
    end: int
    key: int  # That sounds
    velocity: float
    layer: Layer


def as_midi(level: float) -> float:
    """The page takes levels as MIDI has them, where the loudness goes with the square."""
    return FULL * (level / FULL) ** 0.5


class Song(instrument_page.Song):
    def __init__(self, song: smdsmus.Song, settings: dict):
        played = smdsmus.perform(song)
        notes, controls = [], {}
        for track in played.tracks:
            volumes = [(time, 11, (7, as_midi(level))) for time, level in track.volumes]
            for note in track.notes:
                sample = smdsmus.find_sample(song, note.program)
                if not sample:
                    continue
                program = smdsmus.first_of_group(note.program, settings)
                controls.setdefault((track.number, program), volumes + [(time, 14, bend) for time, bend in track.pitches if not note.program[2]])
                octave = 12 * settings["octaves"].get(sample.hash, 0)
                written = smdsmus.read_drums(song.data)[note.key][1] if note.program[2] else note.key
                envelope = sample.envelope._replace(**smdsmus.changes_in(track.envelopes, note.start)).registers()
                notes.append(Note(track.number, program, note.start, note.end, written + octave, as_midi(note.velocity),
                                  Layer(sample.data, sample.hash, sample.root + octave, 1, 1, envelope)))
        tempos = sorted(smdsmus.find_tempos(played.tracks, played.end).items())
        super().__init__(song.id, song.title, notes, controls, tempos, smdsmus.DIVISION)

    def read_bends(self, items: list) -> list:
        return [(time, bend) for time, kind, bend in items if kind == 14]

    def layers(self, note: Note) -> list[Layer]:
        return [note.layer]

    def is_kit(self, program: tuple) -> bool:
        return False  # A drum has a program of its own

    def label(self, program: tuple) -> str:
        return f"{program[0]:02X}:{program[1]:02X}{' of the drum table' if program[2] else ''}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=smdsmus.GAMES)
    parser.add_argument("source", type=Path)
    instrument_page.add_arguments(parser)
    args = parser.parse_args()
    config, settings = smdsmus.read_settings(args.game)
    songs = [Song(song, settings) for song in smdsmus.GAMES[args.game](args.source, config, [])]
    drums = set(settings["percussion"])

    def asks(song: Song, key: tuple) -> bool:
        return args.drums == bool(drums & set(song.hashes(song.sounds()[key])))

    instrument_page.write_page(args, songs, set(settings["instruments"]), asks, "program")


if __name__ == "__main__":
    main()
