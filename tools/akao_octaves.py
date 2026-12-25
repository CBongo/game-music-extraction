"""Measure how far PSX AKAO samples sound from the written note, in semitones (gme-9rr.14).

    python tools/akao_octaves.py CONFIG IMAGE [--top N] [--list SEMITONES]

CONFIG is akao/ff8.yaml, ff9.yaml or chrono_cross.yaml. Drums are left out. The offset belongs to the sample,
whatever key plays it, so each sample is measured once and weighted by the notes that use it in all songs.
--top keeps only the most used samples. --list -12 also lists the samples that sound an octave low.
"""

import argparse
import contextlib
import io
import math
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from operator import mul
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'akao'))
from extractor import SequenceExtractor
from format_base import SongMetadata
from label_instruments import decode_adpcm, find_sample, read_sample_sets, used_samples

PERIOD = 64  # Steps per cycle of the written note, after resampling
WINDOW = 4096
ATTACK = 0.05  # Seconds to skip
KEY = 60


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


def measure(sample: Dict) -> Optional[int]:
    """Measure the semitones between the written note and the sound, or None if it has no clear pitch."""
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
        return None
    period = find_period(signal)
    return round(12 * math.log2(PERIOD / period)) if period else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('config')
    parser.add_argument('image', type=Path)
    parser.add_argument('--top', type=int, metavar='N')
    parser.add_argument('--list', type=int, metavar='SEMITONES')
    args = parser.parse_args()

    sets = read_sample_sets(args.image)
    notes: Counter = Counter()
    samples: Dict[str, Dict] = {}
    places = defaultdict(set)
    missing = 0
    with contextlib.redirect_stdout(io.StringIO()):
        extractor = SequenceExtractor(args.config, str(args.image))
        for song in (SongMetadata(**entry) for entry in extractor.config['songs']):
            header, used = used_samples(extractor, song)
            for (drum, _), counts in used.items():
                for (number, _), count in counts.items():
                    if drum:
                        continue
                    sample = find_sample(sets, header['sample_set'], number)
                    if not sample:
                        missing += count
                        continue
                    samples[sample['hash']] = sample
                    notes[sample['hash']] += count
                    places[sample['hash']].add(f'{song.id:02X}:{number:02X}')

    chosen = [name for name, _ in notes.most_common(args.top)]
    with ProcessPoolExecutor() as pool:
        offsets = dict(zip(chosen, pool.map(measure, [samples[name] for name in chosen], chunksize=8)))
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


if __name__ == '__main__':
    main()
