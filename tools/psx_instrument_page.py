#!/usr/bin/env python3
"""Make a page for naming the instruments of PSX songs by ear, with the games' own samples (gme-9rr.10, gme-9rr.48).

For each instrument without a name in akao/GAME_instruments.yaml it plays one note, a passage of its voice alone, and
the same passage with the whole band. The page saves the choices as PAGE_labels.json: MD5 hashes of the instrument's
samples -> General MIDI program (0-127), or minus the drum key, and a comment. akao/label_instruments.py applies them.

Usage: python tools/psx_instrument_page.py CONFIG IMAGE SHELL_EXE PAGE (--next N | --song ID ...) [--no-drums]
           [--more-discs IMAGE ...] [--jobs 6]
  --next chooses the songs that teach the most: those whose unnamed instruments play the most notes in the whole game,
  counting the instruments of the songs before as named. --no-drums leaves out drum kits, for FF8 and FF9, whose keys
  mostly fit General MIDI. For SHELL_EXE, see akao_soundfonts.py; GME_FLUIDSYNTH is FluidSynth.
  The page holds game audio, so keep it in an ignored folder such as akao/mid/review.
"""
import argparse
from array import array
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import contextlib
import html
import io
import os
from pathlib import Path
import struct
import sys
import tempfile
from typing import NamedTuple
import wave

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "tools"), str(REPO / "akao")]

from akao_soundfonts import export_song, game_title, render  # noqa: E402
from extractor import SequenceExtractor  # noqa: E402
from label_instruments import find_sample, play_songs, read_sample_blocks, read_sample_sets  # noqa: E402
from snes_instrument_page import NOTE, OPTIONS, PAGE, PASSAGE, clip  # noqa: E402

DRUM_BANK = 127


class Note(NamedTuple):
    track: int
    start: float  # Seconds
    end: float
    instrument: tuple  # (bank, program), or (DRUM_BANK, key)
    level: float
    velocity_at: int  # Where its velocity is in the file


class Song:
    """A MIDI file from vgmtrans: bank 0 has single samples, bank 1 key split instruments, bank 127 the drum kit."""

    def __init__(self, midi: bytes):
        self.midi = midi
        self.tracks = []  # (start, [(tick, position)]) of each track's events
        tempos, found = [(0, 500000)], []
        pos = 14
        while pos < len(midi):
            p = start = pos + 8
            pos = start + struct.unpack_from(">I", midi, pos + 4)[0]
            tick = status = bank = program = 0
            volume = expression = 127
            events, sounding = [], {}
            while p < pos:
                before = p
                delta, p = self._varlen(p)
                tick += delta
                events.append((tick, before))
                if midi[p] >= 128:
                    status = midi[p]
                    p += 1
                kind = status >> 4
                if kind == 15:
                    meta = midi[p] if status == 0xFF else None
                    length, p = self._varlen(p + (status == 0xFF))
                    if meta == 0x51:
                        tempos.append((tick, int.from_bytes(midi[p:p + 3], "big")))
                    p += length
                    continue
                a, b = midi[p], midi[p + 1]
                p += 1 if kind in (12, 13) else 2
                if kind == 12:
                    program = a
                elif kind == 11:
                    bank = b if a == 0 else bank
                    volume = b if a == 7 else volume
                    expression = b if a == 11 else expression
                elif kind in (8, 9):
                    if a in sounding:
                        found.append((*sounding.pop(a), tick))
                    if kind == 9 and b:
                        instrument = (bank, a if bank == DRUM_BANK else program)
                        sounding[a] = len(self.tracks), tick, instrument, b * volume * expression / 127 ** 3, p - 1
            found += [(*note, tick) for note in sounding.values()]
            self.tracks.append((start, events))
        self.tempos = sorted(tempos, key=lambda t: t[0])  # Of several at one time, the last counts
        self.division, = struct.unpack_from(">H", midi, 12)
        self.notes = sorted((Note(track, self._seconds(on), self._seconds(off), instrument, level, at)
                             for track, on, instrument, level, at, off in found), key=lambda n: (n.track, n.start))

    def _varlen(self, p: int) -> tuple[int, int]:
        value = 0
        while True:
            value = value << 7 | self.midi[p] & 127
            p += 1
            if self.midi[p - 1] < 128:
                return value, p

    def _seconds(self, tick: int) -> float:
        total = 0.0
        for (at, tempo), (until, _) in zip(self.tempos, [*self.tempos[1:], (tick, 0)]):
            total += max(0, min(until, tick) - at) * tempo / self.division / 1e6
        return total

    def excerpt(self, end: float, keep: set | None = None) -> bytes:
        """The MIDI file up to a time. If keep is given, only the notes whose velocity is at these positions sound."""
        midi = bytearray(self.midi)
        for note in self.notes:
            if keep is not None and note.velocity_at not in keep:
                midi[note.velocity_at] = 0  # That is a note off
        last = bisect_right(range(max(events[-1][0] for _, events in self.tracks) + 1), end, key=self._seconds)
        out = midi[:14]
        for start, events in self.tracks:
            stop = next((p for tick, p in events if tick >= last), events[-1][1])
            data = midi[start:stop] + b"\0\xFF\x2F\0"
            out += b"MTrk" + struct.pack(">I", len(data)) + data
        return bytes(out)

    def passage(self, instrument: tuple) -> list[Note]:
        """The notes of an instrument in one voice, within PASSAGE seconds, where it can be heard best."""
        best, chosen = -9.0, []
        by_track = defaultdict(list)
        for note in self.notes:
            by_track[note.track].append(note)
        for notes in by_track.values():
            for i, first in enumerate(notes):
                if first.instrument != instrument:
                    continue
                inside = [n for n in notes[i:i + 100] if n.start < first.start + PASSAGE]
                mine = [n for n in inside if n.instrument == instrument]
                loud = max(n.level for n in mine)
                # Several notes, no other instruments in between, loud, and not too late, to save time
                share = 1 if instrument[0] == DRUM_BANK else len(mine) / len(inside)
                score = min(len(mine), 8) / 8 + share + min(loud, .4) / .4 - first.start / 200
                if score > best:
                    best, chosen = score, mine
        return chosen


def choose_songs(played: list, sets: dict, known: dict, count: int) -> list:
    """Choose the songs to name next, one by one: the one whose unnamed melodic samples play the most notes in all songs."""
    notes, unnamed = Counter(), []
    for _, header, used in played:
        number = header["sample_set"]
        hashes = set()
        for (drum, _), counts in used.items():
            for (sample, _), n in counts.items():
                info = find_sample(sets, number, sample)
                if info and not drum and sample not in known.get(number, {}):
                    notes[info["hash"]] += n
                    hashes.add(info["hash"])
        unnamed.append(hashes)
    chosen, covered = [], set()
    for _ in range(count):
        gains = [sum(notes[sample] for sample in hashes - covered) for hashes in unnamed]
        best = gains.index(max(gains))
        if not gains[best]:
            break
        chosen.append(played[best])
        covered |= unnamed[best]
    return chosen


def play(song: Song, sf2: Path, end: float, keep: set | None = None) -> tuple[int, array]:
    """Mono sound of a song up to a time."""
    with tempfile.TemporaryDirectory(prefix="gme-") as folder:
        midi, wav = Path(folder) / "song.mid", Path(folder) / "song.wav"
        midi.write_bytes(song.excerpt(end, keep))
        render(os.environ.get("GME_FLUIDSYNTH", "fluidsynth"), midi, sf2, wav, int(end) + 1)
        with wave.open(str(wav)) as sound:
            data = array("h", sound.readframes(sound.getnframes()))
            return sound.getframerate(), array("h", ((a + b) // 2 for a, b in zip(data[::2], data[1::2])))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config")
    parser.add_argument("image", type=Path)
    parser.add_argument("shell")
    parser.add_argument("page", type=Path)
    songs = parser.add_mutually_exclusive_group(required=True)
    songs.add_argument("--next", type=int, metavar="N")
    songs.add_argument("--song", type=lambda s: int(s, 0), nargs="+", metavar="ID")
    parser.add_argument("--no-drums", action="store_true")
    parser.add_argument("--more-discs", type=Path, nargs="*", default=[], metavar="IMAGE",
                        help="the other discs of FF9; the samples are all on the first")
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()

    blocks, sets = read_sample_blocks(args.image), read_sample_sets(args.image)
    with contextlib.redirect_stdout(io.StringIO()):
        extractors = [SequenceExtractor(args.config, str(image)) for image in [args.image, *args.more_discs]]
        played = play_songs(extractors)
    known = extractors[0].format_handler.gm_instruments
    chosen = choose_songs(played, sets, known, args.next) if args.next else [p for p in played if p[0].id in args.song]

    def samples(header: dict, counts: Counter) -> tuple[str, ...]:
        found = (find_sample(sets, header["sample_set"], sample) for sample, _ in counts)
        return tuple(sorted({info["hash"] for info in found if info}))

    users = defaultdict(set)
    for song, header, used in played:
        for counts in used.values():
            for sample in samples(header, counts):
                users[sample].add(song.id)

    with tempfile.TemporaryDirectory(prefix="gme-") as scratch, ThreadPoolExecutor(args.jobs) as pool:
        def export(entry: tuple) -> tuple[Song, Path]:
            song = entry[0]
            source = next(e for e in extractors if e.disc in (None, song.disc))
            folder = Path(scratch) / f"{song.id:02X}"
            files = export_song(source.extract_sequence_data(song), entry[1]["sample_set"], blocks, args.shell, folder, game_title(source.config))
            if not files:
                raise RuntimeError(f"vgmtrans can't export song {song.id:02X}")
            return Song(files[0].read_bytes()), files[1]

        with contextlib.redirect_stdout(io.StringIO()):
            exported = [export(entry) for entry in chosen]

        seen, work = set(), []
        for entry, (midi, sf2) in zip(chosen, exported):
            song, header, used = entry
            for (drum, number), counts in sorted(used.items(), key=lambda item: (item[0][0], -item[1].total())):
                hashes = samples(header, counts)
                named = all(sample in known.get(header["sample_set"], {}) for sample, _ in counts)
                if not hashes or hashes in seen or named or drum and args.no_drums:
                    continue
                seen.add(hashes)
                # number is the drum key, or (whether it is a key split instrument, its number)
                instrument = (DRUM_BANK, number) if drum else (int(number[0]), number[1])
                if game_title(extractors[0].config):  # vgmtrans puts drums an octave lower, and numbers the split instruments
                    if drum:
                        instrument = DRUM_BANK, number - 12
                    elif number[0]:
                        instrument = 1, sorted(header["split_instruments"]).index(number[1])
                work.append((song, midi, sf2, instrument, hashes, counts.total(), midi.passage(instrument)))
        ends = {song.id: max((w[6][0].start for w in work if w[0].id == song.id and w[6]), default=0) + PASSAGE + 1
                for song, _, _ in chosen}
        bands = dict(zip(ends, pool.map(lambda entry, files: play(*files, ends[entry[0].id]), chosen, exported)))

        def section(item: tuple) -> str:
            song, midi, sf2, instrument, hashes, count, notes = item
            what = {0: "sample", 1: "key split instrument", DRUM_BANK: "drum key"}.get(instrument[0], "?")
            name = f"{song.id:02X}: {what} {instrument[1]}"
            if not notes:
                print(f"{name} FAILED: vgmtrans has no such notes")
                return ""
            start = notes[0].start
            try:
                rate, sound = play(midi, sf2, start + PASSAGE + 1, {n.velocity_at for n in notes})
                longest = max(notes, key=lambda n: min(n.end - n.start, NOTE))
                after = min((n.start for n in notes if n.start > longest.start), default=longest.start + NOTE)
                clips = [clip(rate, sound, longest.start, min(after - longest.start, NOTE)), clip(rate, sound, start, PASSAGE),
                         clip(*bands[song.id], start, PASSAGE)]
            except RuntimeError as error:
                print(f"{name} FAILED: {error}")
                return ""
            others = len(set().union(*(users[sample] for sample in hashes)) - {song.id})
            return (f'<section data-sample="{" ".join(hashes)}"><h2>{what.capitalize()} {instrument[1]}</h2><p>{count} notes'
                    f'{f", also in {others} other song" + "s" * (others > 1) if others else ""}</p><p><b>One note</b> {clips[0]}</p>'
                    f'<p><b>Alone</b> {clips[1]}</p><p><b>With the band</b> {clips[2]}</p>'
                    f'<p><select>{OPTIONS}</select> <input placeholder="Comment, if any"></p></section>')

        sections = list(pool.map(section, work))
    rows = []
    for song, _, _ in chosen:
        mine = [s for s, w in zip(sections, work) if w[0].id == song.id and s]
        rows += [f"<h1>{song.id:02X} {html.escape(song.title or '')}: {len(mine)} sounds</h1>", *mine]
        print(f"{song.id:02X} {song.title}: {len(mine)}")
    args.page.write_text(PAGE.format(game=args.page.stem, rows="\n".join(rows)), encoding="utf-8")
    print(f"{sum(map(bool, sections))} sounds in {args.page}")


if __name__ == "__main__":
    main()
