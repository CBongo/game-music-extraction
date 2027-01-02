"""The pages for naming instruments by ear that play the samples themselves, for lod_instrument_page.py, ffx_instrument_page.py and
smds_instrument_page.py (gme-55b.12, gme-55b.16, gme-55b.23).

A page has one section for each instrument or drum: one note, a passage of it alone, and the same passage with the whole band. It saves the
choices as PAGE_labels.json: hashes of the samples -> General MIDI program (0-127), or minus the drum key, and a comment.
"""
import argparse
from array import array
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache, partial
import html
from pathlib import Path
from typing import NamedTuple

import numpy as np

from instrument_models import psx_envelope
from label_instruments import decode_adpcm
from snes_instrument_page import NAMES, NOTE, OPTIONS, PAGE, PASSAGE, clip

RATE = 44100
RELEASE = 1.0  # Seconds that a note can sound after its end


class Layer(NamedTuple):
    """A sample that sounds when a note is played."""
    data: bytes
    hash: str
    root: float  # Key that plays it at 44.1 kHz
    level: float  # Compared with the other layers
    bend: float  # Semitones of a full pitch bend, or 1 if Song.bends has semitones
    envelope: tuple


@lru_cache(None)
def decode(data: bytes) -> tuple[np.ndarray, int | None]:
    """The waveform of a sample, and where it loops, or None."""
    loop = next((i // 16 * 28 for i in range(0, len(data), 16) if data[i + 1] & 4), 0) if data[-15] & 2 else None
    return np.array(decode_adpcm(data)), loop


@lru_cache(20)
def envelope(registers: tuple, hold: int) -> np.ndarray:
    """The envelope of a note held for this many hundredths of a second."""
    return psx_envelope(*registers, round((hold / 100 + RELEASE) * RATE), hold * RATE // 100)


class Song:
    """The notes of a song in seconds, once through. Each has the fields program, start, end, key and velocity, after the number of its voice."""

    def __init__(self, name: str, title: str, notes: list, controls: dict, tempos: list, division: int):
        """controls: (voice, program) -> (time, kind, values), as for a MIDI file. tempos: (time, beats per minute), the first one at 0."""
        self.name, self.title, self.notes, self.division = name, title, notes, division
        self.times, self.seconds, self.beats = [0], [0.0], [tempos[0][1]]
        for time, bpm in tempos[1:]:
            self.seconds.append(self.at(time))
            self.times.append(time)
            self.beats.append(bpm)
        self.volumes, self.expressions = ({key: [(time, values[1]) for time, kind, values in items if kind == 11 and values[0] == number]
                                           for key, items in controls.items()} for number in (7, 11))
        self.bends = {key: self.read_bends(items) for key, items in controls.items()}

    def read_bends(self, items: list) -> list:
        """(time, pitch bend) of a voice. 1 is a full bend upwards."""
        return [(time, (values[1] - 64) / 64) for time, kind, values in items if kind == 14]

    def layers(self, note) -> list[Layer]:
        """The samples that a note plays."""
        raise NotImplementedError

    def is_kit(self, program: int) -> bool:
        raise NotImplementedError

    def label(self, program) -> str:
        """What the page calls a program."""
        return f"{program:02X}"

    def at(self, tick: int) -> float:
        i = bisect_right(self.times, tick) - 1
        return self.seconds[i] + (tick - self.times[i]) / self.division * 60 / self.beats[i]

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
            key, kit, layers = (note[0], note.program), self.is_kit(note.program), self.layers(note)
            loudest = max(layer.level for layer in layers)
            shape = envelope(layers[0].envelope, round((off - on) * 100))
            volume, bend = 1.0, 0.0
            if not kit:
                for changes in (self.volumes, self.expressions):
                    volume = volume * (self.curve(changes[key], note.start, len(shape), 127) / 127) ** 2
                bend = self.curve(self.bends[key], note.start, len(shape), 0)
            for layer in layers:
                pcm, loop = decode(layer.data)
                step = 2 ** ((note.key - layer.root + bend * layer.bend) / 12)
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
            found[note.program, note.key if self.is_kit(note.program) else None].append(note)
        return found

    def hashes(self, notes: list) -> tuple[str, ...]:
        """The samples that these notes play, the most used first."""
        used = Counter(layer.hash for note in notes for layer in self.layers(note))
        return tuple(name for name, _ in used.most_common())

    def passage(self, notes: list) -> list:
        """The notes within PASSAGE seconds in which these can be heard best."""
        best, chosen = -1.0, []
        level = {id(note): (note.velocity / 127) ** 2 for note in notes}
        for i, first in enumerate(notes):
            end = self.at(first.start) + PASSAGE
            mine = [n for n in notes[i:i + 100] if n[0] == first[0] and self.at(n.start) < end]
            score = min(len(mine), 8) / 8 + min(max(level[id(n)] for n in mine), .4)
            if score > best:
                best, chosen = score, mine
        return chosen


def make_sections(users: dict, word: str, wanted: list, song: Song) -> list[str]:
    """The sections of a song. word is what the game's instruments are called; wanted are the keys of Song.sounds()."""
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
        what = f"Drum, {word} {song.label(key[0])} key {key[1]}" if key[1] is not None else f"{word.capitalize()} {song.label(key[0])}"
        sections.append(
            f'<section data-sample="{" ".join(hashes)}"><h2>{what}</h2><p>{len(notes)} notes{f", {span}" if key[1] is None else ""}'
            f'{f", also in {others} other song" + "s" * (others > 1) if others else ""}</p><p><b>One note</b> {clips[0]}</p>'
            f'<p><b>Alone</b> {clips[1]}</p><p><b>With the band</b> {clips[2]}</p>'
            f'<p><select>{OPTIONS}</select> <input placeholder="Comment, if any"></p></section>')
    return sections


def choose(songs: list[Song], known: set, asks, count: int | None, names: list[str]) -> tuple[list, float]:
    """Choose songs and the sounds to name in each.

    A name holds for all instruments that share a sample with the one that has it.

    Args:
        known: Hashes of the samples with a name
        asks: Function of a song and a key of Song.sounds(): whether to ask for this sound
        count, names: Take the songs that teach the most, this many, or else these songs

    Returns:
        (song, sounds) of each, and the share of the unnamed notes in all songs that they play
    """
    unnamed = []  # Song, sound, its samples, notes
    for song in songs:
        for key, notes in song.sounds().items():
            hashes = set(song.hashes(notes))
            if not known & hashes and asks(song, key):
                unnamed.append((song, key, hashes, len(notes)))
    total, left, chosen = sum(item[3] for item in unnamed), unnamed, []

    def taught(song: Song) -> list:
        found = set().union(*(hashes for other, _, hashes, _ in left if other is song))
        return [item for item in left if item[2] & found]

    while left and len(chosen) < (count or len(names)):
        if count:
            song = max(songs, key=lambda s: sum(item[3] for item in taught(s)))
        else:
            song = next(s for s in songs if s.name == names[len(chosen)])
        wanted, heard = [], set()
        for _, key, hashes, _ in sorted((item for item in left if item[0] is song), key=lambda item: (item[1][1] is not None, item[1][0], item[1][1] or 0)):
            if not hashes & heard:
                wanted.append(key)
            heard |= hashes
        named = taught(song)
        left = [item for item in left if not any(item is other for other in named)]
        chosen.append((song, wanted))
    return chosen, 1 - sum(item[3] for item in left) / max(1, total)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("page", type=Path)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--next", type=int, metavar="N")
    which.add_argument("--song", nargs="+", metavar="ID")
    parser.add_argument("--drums", action="store_true")
    parser.add_argument("--jobs", type=int, default=6)


def write_page(args: argparse.Namespace, songs: list[Song], known: set, asks, word: str) -> None:
    """Write the page that the arguments ask for. See choose() and make_sections()."""
    users = defaultdict(set)
    for song in songs:
        for notes in song.sounds().values():
            for name in song.hashes(notes):
                users[name].add(song.name)
    chosen, share = choose(songs, known, asks, args.next, args.song)
    with ProcessPoolExecutor(args.jobs) as pool:
        # One task per sound: songs differ too much in length to share the work well
        tasks = [(song, [key]) for song, wanted in chosen for key in wanted]
        sections = [s[0] for s in pool.map(partial(make_sections, users, word), [k for _, k in tasks], [s for s, _ in tasks])]
    rows = []
    for song, _ in chosen:
        mine = [s for s, (other, _) in zip(sections, tasks) if other is song]
        rows += [f"<h1>{song.name} {html.escape(song.title)}: {len(mine)} sounds</h1>", *mine]
        print(f"{song.name} {song.title}: {len(mine)}")
    args.page.write_text(PAGE.format(game=args.page.stem, rows="\n".join(rows)), encoding="utf-8")
    print(f"{len(sections)} sounds in {args.page}, for {share:.0%} of the unnamed notes in all songs")
