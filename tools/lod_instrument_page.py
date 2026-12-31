#!/usr/bin/env python3
"""Make a page for naming the instruments of The Legend of Dragoon by ear (gme-55b.12).

For each patch it plays one note, a passage of it alone, and the same passage with the whole band, straight from the
samples, envelopes, levels and bends that psx/lod/lodmus.py reads. Reverb, vibrato and pan are left out. The page saves
the choices as PAGE_labels.json: MD5 hashes of the patch's samples -> General MIDI program (0-127), or minus the drum
key, and a comment.

Usage: python tools/lod_instrument_page.py IMAGE PAGE (--next N | --song ID ...) [--drums] [--jobs 6]
  --next chooses the songs whose samples without a name (instruments in psx/lod/songs.yaml) play the most notes in all
  songs, counting those of the songs before as named. --drums adds the drums on keys other than General MIDI's usual ones (35-59).
  Needs a Python with numpy, scipy and soundfile, such as the one in docs/instrument-models.md.
  The page holds game audio, so keep it in an ignored folder such as akao/mid/review.
"""
import argparse
from array import array
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache, partial
import html
from pathlib import Path
import sys

import numpy as np
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "tools"), str(REPO / "psx" / "lod")]

import lodmus  # noqa: E402  (it adds akao/ to the path)
from instrument_models import psx_envelope  # noqa: E402
from label_instruments import decode_adpcm  # noqa: E402
from snes_instrument_page import NAMES, NOTE, OPTIONS, PAGE, PASSAGE, clip  # noqa: E402

RATE = 44100
RELEASE = 1.0  # Seconds that a note can sound after its end
USUAL_DRUMS = range(35, 60)


@lru_cache(None)
def decode(data: bytes) -> tuple[np.ndarray, int | None]:
    """The waveform of a sample, and where it loops, or None."""
    loop = next((i // 16 * 28 for i in range(0, len(data), 16) if data[i + 1] & 4), 0) if data[-15] & 2 else None
    return np.array(decode_adpcm(data)), loop


@lru_cache(None)
def envelope(registers: tuple, hold: int) -> np.ndarray:
    """The envelope of a note held for this many hundredths of a second."""
    return psx_envelope(*registers, round((hold / 100 + RELEASE) * RATE), hold * RATE // 100)


class Song:
    """The notes of a song in seconds, once through."""

    def __init__(self, name: str, title: str, loaded: tuple):
        self.name, self.title = name, title
        events, data, self.patches = loaded
        self.notes, controls, _ = lodmus.collect(data, events, self.patches, {})
        self.times, self.seconds, self.beats = [0], [0.0], [int.from_bytes(data[4:6], "little")]
        for event in events:
            if event.status == 0xFF and event.key == 0x51:
                self.seconds.append(self.at(event.time))
                self.times.append(event.time)
                self.beats.append(event.value)
        self.volumes = {key: [(time, values[1]) for time, kind, values in items if kind == 11 and values[0] == 7]
                        for key, items in controls.items()}
        self.bends = {key: [(time, values[1] - 64) for time, kind, values in items if kind == 14] for key, items in controls.items()}

    def at(self, tick: int) -> float:
        i = bisect_right(self.times, tick) - 1
        return self.seconds[i] + (tick - self.times[i]) / 480 * 60 / self.beats[i]

    def curve(self, changes: list, start: int, size: int, before: float) -> np.ndarray:
        """The value of a control at each sample of a note that starts at a tick."""
        out, begin = np.full(size, float(before)), self.at(start)
        for time, value in changes:
            out[max(0, min(size, round((self.at(time) - begin) * RATE))):] = value
        return out

    def play(self, notes: list, start: float, seconds: float) -> array:
        """Mono sound of these notes, from a time on."""
        out = np.zeros(round(seconds * RATE))
        for note in notes:
            on, off = self.at(note.start), self.at(note.end)
            if on >= start + seconds or off + RELEASE <= start:
                continue
            patch, key = self.patches[note.program], (note.channel, note.program)
            layers = patch.find(note.key)
            loudest = max(layer.level for layer in layers)
            shape = envelope(layers[0].envelope, round((off - on) * 100))
            volume = 1.0 if patch.is_kit else (self.curve(self.volumes[key], note.start, len(shape), 127) / 127) ** 2
            bend = 0.0 if patch.is_kit else self.curve(self.bends[key], note.start, len(shape), 0) / 64
            for layer in layers:
                pcm, loop = decode(layer.data)
                step = 2 ** ((note.key - layer.root + layer.tune / 16 + bend * layer.bend) / 12)
                at = np.cumsum(np.broadcast_to(step, len(shape))) - 1
                sounding = at < len(pcm) - 1 if loop is None else np.ones(len(at), bool)
                at = np.where(sounding, at, 0) if loop is None else np.where(at < len(pcm), at, loop + (at - loop) % (len(pcm) - loop))
                index = np.maximum(at, 0).astype(int)
                after = np.append(pcm, pcm[loop or 0])[index + 1]
                sound = (pcm[index] + (after - pcm[index]) * (at - index)) * envelope(layer.envelope, round((off - on) * 100)) * sounding
                sound *= volume * (note.velocity / 127) ** 2 * layer.level / loudest
                first = round((on - start) * RATE)
                cut = max(0, -first)
                part = sound[cut:cut + len(out) - max(0, first)]
                out[max(0, first):max(0, first) + len(part)] += part
        return array("h", (out * 20000 / (np.abs(out).max() or 1)).astype("<i2").tobytes())

    def sounds(self) -> dict[tuple, list]:
        """The notes of each patch, or of each key of a drum kit."""
        found = defaultdict(list)
        for note in self.notes:
            found[note.program, note.key if self.patches[note.program].is_kit else None].append(note)
        return found

    def hashes(self, notes: list) -> tuple[str, ...]:
        """The samples that these notes play, the most used first."""
        used = Counter(layer.hash for note in notes for layer in self.patches[note.program].find(note.key))
        return tuple(name for name, _ in used.most_common())

    def passage(self, notes: list) -> list:
        """The notes within PASSAGE seconds in which these can be heard best."""
        best, chosen = -1.0, []
        level = {id(note): (note.velocity / 127) ** 2 for note in notes}
        for i, first in enumerate(notes):
            end = self.at(first.start) + PASSAGE
            mine = [n for n in notes[i:i + 100] if n.channel == first.channel and self.at(n.start) < end]
            score = min(len(mine), 8) / 8 + min(max(level[id(n)] for n in mine), .4)
            if score > best:
                best, chosen = score, mine
        return chosen


def make_sections(users: dict, wanted: list, song: Song) -> list[str]:
    """The sections of a song. wanted are the keys of Song.sounds()."""
    sections = []
    every = song.sounds()
    for key in wanted:
        notes = every[key]
        mine = song.passage(notes)
        start = song.at(mine[0].start)
        longest = max(mine, key=lambda n: min(song.at(n.end) - song.at(n.start), NOTE))
        length = max(.3, min(song.at(longest.end) - song.at(longest.start) + .2, NOTE))
        clips = [clip(RATE, song.play([longest], song.at(longest.start), length), 0, length),
                 clip(RATE, song.play(mine, start, PASSAGE), 0, PASSAGE), clip(RATE, song.play(song.notes, start, PASSAGE), 0, PASSAGE)]
        hashes = song.hashes(notes)
        others = len(set().union(*(users[name] for name in hashes)) - {song.name})
        low, high = min(n.key for n in notes), max(n.key for n in notes)
        span = " to ".join(dict.fromkeys(f"{NAMES[k % 12]}{k // 12 - 1}" for k in (low, high)))
        what = f"Drum, patch {key[0]:02X} key {key[1]}" if key[1] is not None else f"Patch {key[0]:02X}"
        sections.append(
            f'<section data-sample="{" ".join(hashes)}"><h2>{what}</h2><p>{len(notes)} notes{f", {span}" if key[1] is None else ""}'
            f'{f", also in {others} other song" + "s" * (others > 1) if others else ""}</p><p><b>One note</b> {clips[0]}</p>'
            f'<p><b>Alone</b> {clips[1]}</p><p><b>With the band</b> {clips[2]}</p>'
            f'<p><select>{OPTIONS}</select> <input placeholder="Comment, if any"></p></section>')
    return sections


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", type=Path)
    parser.add_argument("page", type=Path)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--next", type=int, metavar="N")
    which.add_argument("--song", nargs="+", metavar="ID")
    parser.add_argument("--drums", action="store_true")
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    config = yaml.safe_load((REPO / "psx" / "lod" / "songs.yaml").read_text(encoding="utf-8"))
    archive = lodmus.unpack(lodmus.read_archive(args.image), 2048)
    songs = [Song(name, song["title"], lodmus.load_song(archive, song)) for name, song in config["songs"].items()]

    # What a song could teach: samples without a name -> their notes in all songs. Versions of a song count too
    known, notes, users, unnamed = set(config.get("instruments") or {}), Counter(), defaultdict(set), {}
    for song in songs:
        unnamed[song.name] = {}
        for key, played in song.sounds().items():
            hashes = song.hashes(played)
            for name in hashes:
                users[name].add(song.name)
            if not known.intersection(hashes) and (key[1] is None or args.drums and key[1] not in USUAL_DRUMS):
                unnamed[song.name][key] = hashes
                notes[hashes[0]] += len(played)
    chosen, covered = [], set()
    while songs and len(chosen) < (args.next or len(args.song)):
        gains = {song.name: sum(notes[n] for n in {h[0] for h in unnamed[song.name].values()} - covered) for song in songs}
        best = max(songs, key=lambda s: gains[s.name]) if args.next else next(s for s in songs if s.name == args.song[len(chosen)])
        wanted = []
        for key, hashes in sorted(unnamed[best.name].items(), key=lambda item: (item[0][1] is not None, item[0][0], item[0][1] or 0)):
            if hashes[0] not in covered:
                covered.add(hashes[0])
                wanted.append(key)
        if not wanted:
            break
        chosen.append((best, wanted))

    with ProcessPoolExecutor(args.jobs) as pool:
        # One task per sound: songs differ too much in length to share the work well
        tasks = [(song, [key]) for song, wanted in chosen for key in wanted]
        sections = [s[0] for s in pool.map(partial(make_sections, users), [k for _, k in tasks], [s for s, _ in tasks])]
    rows = []
    for song, _ in chosen:
        mine = [s for s, (other, _) in zip(sections, tasks) if other is song]
        rows += [f"<h1>{song.name} {html.escape(song.title)}: {len(mine)} sounds</h1>", *mine]
        print(f"{song.name} {song.title}: {len(mine)}")
    args.page.write_text(PAGE.format(game=args.page.stem, rows="\n".join(rows)), encoding="utf-8")
    share = sum(notes[name] for name in covered) / max(1, sum(notes.values()))
    print(f"{len(sections)} sounds in {args.page}, for {share:.0%} of the unnamed notes in all songs")


if __name__ == "__main__":
    main()
