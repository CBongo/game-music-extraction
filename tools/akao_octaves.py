"""Measure how far PSX AKAO samples sound from the written note, in semitones (gme-9rr.14).

    python tools/akao_octaves.py CONFIG IMAGE [--top N] [--list SEMITONES] [--write FILE] [--more-discs IMAGE ...]

CONFIG is akao/ff7.yaml, ff8.yaml, ff9.yaml or chrono_cross.yaml. Drums are left out. The offset belongs to the sample,
whatever key plays it, so each sample is measured once and weighted by the notes that use it in all songs.
--top keeps only the most used samples. --list -12 also lists the samples that sound an octave low.
--write saves the octaves by which to move the notes of each sample, for the extractor (akao/GAME_octaves.yaml). A sample
that sounds lower than written is only moved if the odd harmonics of the lower note have 30% of the power: an organ with a
quiet low pipe, or a guitar chord, also repeats an octave below the note you would write. All samples of a key split
instrument move together. Moves out of the range E1 to C7 are left out, and so are moves of more than one octave,
unless the sample's loop is a single wave, whose length gives the pitch exactly, or the move goes down and a listener has named
the instrument a bass or a melodic tom (akao/GAME_instruments.yaml).
--more-discs names the other discs of FF9, for their songs. The samples are all on the first.
"""

import argparse
import contextlib
import hashlib
import io
import math
import struct
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from operator import mul
from pathlib import Path
from statistics import median_low as median
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'akao'))
from extractor import SequenceExtractor
from format_base import SongMetadata
from label_instruments import decode_adpcm, find_sample, read_sample_sets, used_samples

PERIOD = 64  # Steps per cycle of the written note, after resampling
WINDOW = 4096
ATTACK = 0.05  # Seconds to skip
KEY = 60
LOW_SHARE = 0.3  # See --write
RANGE = range(28, 97)  # Low E of a bass to C7
LOW_INSTRUMENTS = {*range(32, 40), 117}  # General MIDI basses and melodic tom


def read_ff7_samples(extractor: SequenceExtractor) -> Dict[int, Dict[int, Dict]]:
    """Read FF7's samples in the form of read_sample_sets(): INSTR as set 0, and INSTR2, from instrument 53, as set 1.

    An instrument has 64 bytes: start, loop, ADSR and the pitch registers of the 12 notes from key 72 (8003145C).
    """
    sets: Dict[int, Dict[int, Dict]] = {}
    for number, (name, first) in enumerate((('INSTR', 0), ('INSTR2', 53))):
        table = extractor._read_file_from_iso(f'/SOUND/{name}.DAT')
        block = extractor._read_file_from_iso(f'/SOUND/{name}.ALL')
        address, size = struct.unpack_from('<2I', block)
        samples = sets[number] = {}
        for i in range(len(table) // 64):
            start, loop, pitch = struct.unpack_from('<II8xI', table, i * 64)
            if not address <= start < address + size:
                continue
            begin = end = 16 + start - address
            while end + 16 <= len(block):
                end += 16
                if block[end - 15] & 1:  # End flag
                    break
            samples[first + i] = {'data': block[begin:end], 'loop': loop - start, 'unity': 72, 'tune': pitch / 0x1000,
                                  'hash': hashlib.md5(block[begin:end] + struct.pack('<I', pitch)).hexdigest()}
    return sets


def find_period(signal: List[float]) -> Optional[float]:
    """Find the period of a signal in steps, from 1/8 to 8 times PERIOD, or None if it has no clear pitch."""
    mean = sum(signal) / len(signal)
    signal = [value - mean for value in signal]
    energy = [0.0]
    for value in signal:
        energy.append(energy[-1] + value * value)
    if energy[-1] <= 0:
        return None
    size = len(signal)
    match = []
    for lag in range(PERIOD * 8 + 2):
        both = energy[size - lag] + energy[size] - energy[lag]
        match.append(2 * sum(map(mul, signal, signal[lag:])) / both if both > 0 else 0.0)
    # Skip the peak at lag 0, then take the first peak that is about as good as the best one
    start = max(PERIOD // 8, next((lag for lag, value in enumerate(match) if value < 0), 0))
    peaks = [lag for lag in range(start + 1, len(match) - 1) if match[lag - 1] <= match[lag] >= match[lag + 1]]
    best = max((match[lag] for lag in peaks), default=0)
    if best < 0.7:
        return None
    lag = next(lag for lag in peaks if match[lag] > 0.92 * best)
    left, middle, right = match[lag - 1:lag + 2]
    curve = left - 2 * middle + right
    return lag + (0.5 * (left - right) / curve if curve else 0)


def odd_share(signal: List[float], period: float) -> float:
    """The part of the sound that only fits this period, not half of it: the odd harmonics' share of the power."""
    size = int(int(len(signal) / period) * period)
    window = [value * (0.5 - 0.5 * math.cos(2 * math.pi * i / size)) for i, value in enumerate(signal[:size])]
    power = [0.0, 0.0]
    for harmonic in range(1, min(12, int(period / 2)) + 1):
        turn = 2 * math.pi * harmonic / period
        power[harmonic % 2] += abs(sum(v * complex(math.cos(turn * i), math.sin(turn * i)) for i, v in enumerate(window))) ** 2
    return power[1] / (sum(power) or 1)


def find_octave(signal: List[float]) -> Tuple[Optional[float], float]:
    """Semitones between the written note and the sound, or None if it has no clear pitch, and odd_share()."""
    period = find_period(signal)
    if not period:
        return None, 0
    odd = odd_share(signal, period)
    while odd < 0.01 and period > 4:  # find_period() doesn't look for shorter waves than PERIOD / 8
        period /= 2
        odd = odd_share(signal, period)
    return 12 * math.log2(PERIOD / period), odd


def measure(sample: Dict) -> Tuple[Optional[int], float, bool]:
    """Measure the whole semitones between the written note and the sound, odd_share(), and whether the loop is one wave."""
    rate = 44100 * sample['tune'] * 2 ** ((KEY - sample['unity']) / 12)
    step = rate / (440 * 2 ** ((KEY - 69) / 12)) / PERIOD
    looped = sample['data'][-15] & 2 and 0 <= sample['loop'] < len(sample['data'])
    first = ATTACK * rate
    pcm = decode_adpcm(sample['data'][:(int(first + step * WINDOW) // 28 + 2) * 16])
    whole = len(sample['data']) // 16 * 28
    loop = sample['loop'] // 16 * 28
    signal = []
    for i in range(WINDOW):
        pos = first + i * step
        if pos >= whole - 1:
            if not looped:
                break
            pos = loop + (pos - loop) % (whole - loop)
        index = int(pos)
        following = pcm[index + 1] if index + 1 < len(pcm) else pcm[min(loop, len(pcm) - 1)]
        signal.append(pcm[index] + (following - pcm[index]) * (pos - index))
    if len(signal) < WINDOW // 2:
        return None, 0, False
    offset, odd = find_octave(signal)
    if offset is None:
        return None, odd, False
    wave = PERIOD * step / 2 ** (offset / 12)
    return round(offset), odd, bool(looped) and round((whole - loop) / wave) == 1


def octaves_to_move(offset: Optional[int], odd: float, one_wave: bool, named_low: bool) -> int:
    """Octaves by which to move the notes of a sample."""
    if offset is None or offset % 12 or (offset < 0 and odd < LOW_SHARE):
        return 0
    if abs(offset) > 12 and not one_wave and not (offset < 0 and named_low):
        return 0
    return offset // 12


def write_octaves(path: Path, game: str, instruments: Dict, measured: Dict, named: Dict[int, Dict[int, int]]) -> None:
    """Save sample set -> sample -> octaves. Instruments are (set, split, number) -> Counter of (sample, name, key)."""
    votes: Dict[Tuple[int, int], Counter] = defaultdict(Counter)
    for (sample_set, _, _), used in instruments.items():
        octaves: Counter = Counter()
        for (number, name, _), count in used.items():
            named_low = named.get(sample_set, {}).get(number) in LOW_INSTRUMENTS
            if measured[name][0] is None and named_low:
                continue  # The samples with a clear pitch decide
            octaves[octaves_to_move(*measured[name], named_low)] += count
        move = octaves.most_common(1)[0][0] if octaves else 0
        keys = [key for (_, _, key), count in used.items() for _ in range(count)]
        if median(keys) + 12 * move not in RANGE:
            move = 0
        for (number, _, _), count in used.items():
            votes[sample_set, number][move] += count
    table: Dict[int, Dict[int, int]] = defaultdict(dict)
    for (sample_set, number), counts in sorted(votes.items()):
        if counts.most_common(1)[0][0]:
            table[sample_set][number] = counts.most_common(1)[0][0]
    lines = [f'# {game}: sample set -> sample -> octaves by which its notes sound higher than the game writes them.',
             '# Written by tools/akao_octaves.py --write; see docs/akao-psx-instruments.md']
    lines += [f'{sample_set}: {{{", ".join(f"{n}: {o}" for n, o in samples.items())}}}' for sample_set, samples in table.items()]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'{sum(map(len, table.values()))} samples in {len(table)} sets written to {path}')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('config')
    parser.add_argument('image', type=Path)
    parser.add_argument('--top', type=int, metavar='N')
    parser.add_argument('--list', type=int, metavar='SEMITONES')
    parser.add_argument('--more-discs', type=Path, nargs='*', default=[], metavar='IMAGE')
    parser.add_argument('--write', type=Path, metavar='FILE')
    args = parser.parse_args()
    if args.write and args.top:
        parser.error('--write needs all samples')

    with contextlib.redirect_stdout(io.StringIO()):
        first = SequenceExtractor(args.config, str(args.image))
    sets = read_ff7_samples(first) if first.config['format'] == 'akao_ff7' else read_sample_sets(args.image)
    notes: Counter = Counter()
    samples: Dict[str, Dict] = {}
    places = defaultdict(set)
    instruments: Dict = defaultdict(Counter)
    missing = 0
    with contextlib.redirect_stdout(io.StringIO()):
        for image in [args.image, *args.more_discs]:
            extractor = SequenceExtractor(args.config, str(image))
            for song in (SongMetadata(**entry) for entry in extractor.config['songs']):
                if extractor.disc is not None and song.disc != extractor.disc:
                    continue
                header, used = used_samples(extractor, song)
                for (drum, instrument), counts in used.items():
                    for (number, key), count in counts.items():
                        if drum:
                            continue
                        sample = find_sample(sets, header['sample_set'], number)
                        if not sample:
                            missing += count
                            continue
                        instruments[header['sample_set'], *instrument][number, sample['hash'], key] += count
                        samples[sample['hash']] = sample
                        notes[sample['hash']] += count
                        places[sample['hash']].add(f'{song.id:02X}:{number:02X}')

    chosen = [name for name, _ in notes.most_common(args.top)]
    with ProcessPoolExecutor() as pool:
        measured = dict(zip(chosen, pool.map(measure, [samples[name] for name in chosen], chunksize=8)))
    offsets = {name: offset for name, (offset, _, _) in measured.items()}
    total = sum(notes[name] for name in chosen)
    by_offset: Counter = Counter()
    for name in chosen:
        by_offset[offsets[name]] += notes[name]
    print(f'{len(chosen)} of {len(notes)} samples, {total} notes; {missing} notes have no sample')
    print('semitones  samples  notes')
    for offset, count in by_offset.most_common():
        label = 'no pitch' if offset is None else f'{offset:+d}'
        print(f'{label:>9}  {list(offsets.values()).count(offset):7}  {count:6}  {count / total:6.1%}')
    if args.list is not None:
        print('\nnotes  song:sample')
        for name in chosen:
            if offsets[name] == args.list:
                print(f'{notes[name]:5}  {" ".join(sorted(places[name]))}')

    if args.write:
        write_octaves(args.write, extractor.config['game'], instruments, measured,
                      getattr(extractor.format_handler, 'gm_instruments', {}))


if __name__ == '__main__':
    main()
