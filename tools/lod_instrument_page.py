#!/usr/bin/env python3
"""Make a page for naming the instruments of The Legend of Dragoon by ear (gme-55b.12).

For each patch it plays one note, a passage of it alone, and the same passage with the whole band, straight from the
samples, envelopes, levels and bends that psx/lod/lodmus.py reads. Reverb, vibrato and pan are left out. The page saves
the choices as PAGE_labels.json: MD5 hashes of the patch's samples -> General MIDI program (0-127), or minus the drum
key, and a comment.

Usage: python tools/lod_instrument_page.py IMAGE PAGE (--next N | --song ID ...) [--drums] [--jobs 6]
  --next chooses the songs whose samples without a name (instruments in psx/lod/songs.yaml) play the most notes in all
  songs, counting those of the songs before as named, and all that share a sample with them. --drums adds the drums on keys other than General MIDI's usual ones (35-59).
  Needs a Python with numpy, scipy and soundfile, such as the one in docs/instrument-models.md.
  The page holds game audio, so keep it in an ignored folder such as akao/mid/review.
"""
import argparse
from pathlib import Path
import sys

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "tools"), str(REPO / "psx" / "lod")]

import lodmus  # noqa: E402  (it adds akao/ to the path)
import instrument_page  # noqa: E402
from instrument_page import Layer  # noqa: E402

USUAL_DRUMS = range(35, 60)


class Song(instrument_page.Song):
    def __init__(self, name: str, title: str, loaded: tuple):
        events, data, self.patches = loaded
        notes, controls, _ = lodmus.collect(data, events, self.patches, {})
        tempos = [(event.time, event.value) for event in events if event.status == 0xFF and event.key == 0x51]
        super().__init__(name, title, notes, controls, [(0, int.from_bytes(data[4:6], "little")), *tempos], 480)

    def layers(self, note: lodmus.Note) -> list[Layer]:
        return [Layer(layer.data, layer.hash, layer.root - layer.tune / 16, layer.level, layer.bend, layer.envelope)
                for layer in self.patches[note.program].find(note.key)]

    def is_kit(self, program: int) -> bool:
        return self.patches[program].is_kit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", type=Path)
    instrument_page.add_arguments(parser)
    args = parser.parse_args()
    config = yaml.safe_load((REPO / "psx" / "lod" / "songs.yaml").read_text(encoding="utf-8"))
    archive = lodmus.unpack(lodmus.read_archive(args.image), 2048)
    songs = [Song(name, song["title"], lodmus.load_song(archive, song)) for name, song in config["songs"].items()]
    # Versions of a song count too
    instrument_page.write_page(args, songs, set(config.get("instruments") or {}),
                               lambda song, key: key[1] is None or args.drums and key[1] not in USUAL_DRUMS, "patch")


if __name__ == "__main__":
    main()
