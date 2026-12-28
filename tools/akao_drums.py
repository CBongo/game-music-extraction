"""Name the clearest drums of a PSX AKAO game by measurement (gme-9rr.46).

    python tools/akao_drums.py CONFIG IMAGE [--check] [--output labels.json]

CONFIG is akao/ff8.yaml, ff9.yaml or chrono_cross.yaml. Prints the drum samples that pass a rule and aren't named yet, with
the songs, game keys and notes. Four kinds are clear enough (see kind_of()): bass drums, toms, closed hi-hats and shakers.
Snares, cymbals, open hi-hats and hand drums are left to a listener (akao/label_instruments.py).
--output saves the names for `python akao/label_instruments.py CONFIG IMAGE labels.json`.
--check compares all samples that pass with the keys the game gives them. FF8 and FF9 mostly use General MIDI drum keys, so
that shows how far to trust the rules. Do not apply the names there: a key that disagrees is only sometimes wrong.
"""

import argparse
import cmath
import contextlib
import io
import json
import math
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'akao'))
from extractor import SequenceExtractor
from format_base import GM_DRUMS, SongMetadata
from label_instruments import decode_adpcm, find_sample, read_sample_sets, used_samples

FFT_SIZE = 8192
LONGEST = 0.6  # Seconds of a sample to look at
ATTACK = 0.04  # Seconds to skip for the pitch
KEYS = {'bass drum': 36, 'closed hi-hat': 42, 'shaker': 70}  # GM has no plain shaker; maracas are the nearest
TOM_KEYS = [41, 43, 45, 47, 48, 50]
TOM_LIMITS = [85, 105, 120, 135, 150]  # Hz between them, about as in the FF8 and FF9 kits
FITTING = {'bass drum': {35, 36}, 'tom': set(TOM_KEYS), 'closed hi-hat': {42, 44, 46}, 'shaker': {54, 69, 70, 82}}


def fft(values: List[complex]) -> List[complex]:
    size = len(values)
    if size == 1:
        return values
    even, odd = fft(values[::2]), fft(values[1::2])
    turned = [cmath.exp(-2j * math.pi * k / size) * odd[k] for k in range(size // 2)]
    return [a + b for a, b in zip(even, turned)] + [a - b for a, b in zip(even, turned)]


def spectrum(signal: List[float], rate: float) -> List[float]:
    """Power in steps of rate / FFT_SIZE, summed over the sound, fading out what is cut off."""
    signal = signal[:int(rate * LONGEST)]
    signal = [v * (0.5 + 0.5 * math.cos(math.pi * i / len(signal))) for i, v in enumerate(signal)]
    power = [0.0] * (FFT_SIZE // 2)
    for start in range(0, len(signal), FFT_SIZE):
        block = [complex(v) for v in signal[start:start + FFT_SIZE]]
        for i, value in enumerate(fft(block + [0j] * (FFT_SIZE - len(block)))[:FFT_SIZE // 2]):
            power[i] += abs(value) ** 2
    return power


def levels(signal: List[float], rate: float, step: float, width: float) -> List[float]:
    """RMS level every `step` seconds, over `width` seconds."""
    hop, size = max(1, int(rate * step)), max(1, int(rate * width))
    return [math.sqrt(sum(v * v for v in signal[i:i + size]) / size) for i in range(0, len(signal) - size, hop)]


def measure(data: bytes, rate: float) -> Optional[Dict[str, float]]:
    """Measure a drum sample played at `rate` samples per second. None if it is empty."""
    signal = decode_adpcm(data)
    envelope = levels(signal, rate, 0.005, 0.005)
    if not envelope or max(envelope) < 10:
        return None
    loudest = envelope.index(max(envelope))
    decay = next((i - loudest for i in range(loudest, len(envelope)) if envelope[i] < envelope[loudest] / 10), 9999)
    start = levels(signal[:int(rate * 0.15)], rate, 0.001, 0.003)
    rise = [next(i for i, v in enumerate(start) if v > max(start) * part) for part in (0.1, 0.8)]

    hertz = rate / FFT_SIZE
    power = spectrum(signal, rate)
    total = sum(power[2:]) or 1

    def share(low: float, high: float) -> float:
        return sum(power[max(2, int(low / hertz)):int(high / hertz)]) / total

    tail = spectrum(signal[int(ATTACK * rate):], rate)
    lowest = max(2, int(25 / hertz))
    pitch = max(range(lowest, len(tail)), key=tail.__getitem__)
    return {'decay': decay * 0.005, 'rise': (rise[1] - rise[0]) * 0.001, 'pitch': pitch * hertz,
            'clear': sum(tail[max(0, pitch - 3):pitch + 4]) / (sum(tail[2:]) or 1),  # Share of the strongest partial
            'below 150': share(0, 150), 'below 600': share(0, 600), 'below 2500': share(0, 2500), 'above 6000': share(6000, rate)}


def kind_of(m: Dict[str, float]) -> Optional[str]:
    """Which kind of drum a sample is, if it is one of the clear ones."""
    if m['below 150'] >= 0.8 and m['decay'] <= 0.25 and m['pitch'] <= 110 and (m['pitch'] <= 65 or m['clear'] < 0.65):
        return 'bass drum'
    if m['below 600'] >= 0.93 and 60 <= m['pitch'] <= 170 and (m['clear'] >= 0.65 and 0.27 <= m['decay'] <= 1.2 or
                                                                m['clear'] >= 0.8 and 0.2 <= m['decay'] < 0.27):
        return 'tom'
    if m['above 6000'] >= 0.75 and m['below 2500'] <= 0.08:
        # A stick hits a hi-hat at once, but the beads of a shaker take some milliseconds to arrive
        if m['rise'] <= 0.001 and 0.045 <= m['decay'] <= 0.12:
            return 'closed hi-hat'
        if 0.006 <= m['rise'] <= 0.06 and m['decay'] <= 0.07:
            return 'shaker'
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('config', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()

    sets = read_sample_sets(args.image)
    uses: Dict[str, List[Tuple]] = defaultdict(list)  # Sample hash -> (song, sample set, key, notes, rate)
    data: Dict[Tuple[str, float], bytes] = {}
    skip = set()  # Already named, or played as an instrument too
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        extractor = SequenceExtractor(str(args.config), str(args.image))
        named = extractor.format_handler.gm_instruments
        for config in extractor.config['songs']:
            song = SongMetadata(**config)
            if extractor.disc not in (None, song.disc):
                continue
            header, used = used_samples(extractor, song)
            for (drum, _), notes in used.items():
                for (number, key), count in notes.items():
                    sample = find_sample(sets, header['sample_set'], number)
                    if not sample:
                        continue
                    if not drum or number in named.get(header['sample_set'], {}):
                        skip.add(sample['hash'])
                        continue
                    rate = round(44100 * sample['tune'] * 2 ** ((header['drum_pitches'][key] - sample['unity']) / 12))
                    uses[sample['hash']].append((song.id, header['sample_set'], key, count, rate))
                    data[sample['hash'], rate] = sample['data']

    with ProcessPoolExecutor(6) as pool:
        measured = dict(zip(data, pool.map(measure, data.values(), [rate for _, rate in data], chunksize=4)))
    found: Dict[str, Tuple[str, float]] = {}  # Sample hash -> kind, pitch
    for sample, where in uses.items():
        results = [measured[sample, use[4]] for use in where]
        kinds = {kind_of(m) if m else None for m in results}
        if len(kinds) == 1 and None not in kinds and (args.check or sample not in skip):
            found[sample] = kinds.pop(), min(m['pitch'] for m in results if m)

    labels: Dict[str, int] = {}
    in_set: Dict[int, set] = defaultdict(set)  # Toms of a kit get different keys, from low to high
    for sample, (kind, pitch) in sorted(found.items(), key=lambda item: item[1][1]):
        keys = Counter({key: 0 for _, _, key, _, _ in uses[sample]})
        for _, _, key, count, _ in uses[sample]:
            keys[key] += count
        if kind != 'tom':
            label = KEYS[kind]
        else:
            taken = set().union(*(in_set[use[1]] for use in uses[sample]))
            wanted = TOM_KEYS[sum(pitch >= limit for limit in TOM_LIMITS)]
            label = next((k for k in TOM_KEYS if k >= wanted and k > max(taken, default=0)), TOM_KEYS[-1])
            for use in uses[sample]:
                in_set[use[1]].add(label)
        if args.check or not set(keys) <= FITTING[kind]:  # The game's key may say more, such as a pedal hi-hat
            labels[sample] = -label

    total = sum(use[3] for where in uses.values() for use in where)
    for kind in FITTING:
        chosen = [s for s in labels if found[s][0] == kind]
        hits = {s: sum(use[3] for use in uses[s]) for s in chosen}
        fitting = [s for s in chosen if {use[2] for use in uses[s]} & FITTING[kind]]
        print(f"{kind}: {len(chosen)} samples, {sum(hits.values())} of {total} notes"
              + (f"; {len(fitting)} samples, {sum(hits[s] for s in fitting)} notes on a key that fits" if args.check else ''))
        for sample in sorted(chosen, key=lambda s: -hits[s]):
            if args.check and sample in fitting:
                continue
            m = measured[sample, uses[sample][0][4]]
            keys = ', '.join(f"{k} {GM_DRUMS.get(k, '-')}" for k in sorted({use[2] for use in uses[sample]}))
            songs = ' '.join(sorted({f'{use[0]:02X}' for use in uses[sample]}))
            print(f"  {hits[sample]:5} notes, {-labels[sample]} {GM_DRUMS[-labels[sample]]}, was {keys}; songs {songs}; "
                  f"{m['pitch']:.0f} Hz, decay {m['decay'] * 1000:.0f} ms, rise {m['rise'] * 1000:.0f} ms")
    if args.output:
        args.output.write_text(json.dumps({sample: {'gm': gm} for sample, gm in labels.items()}, indent=1), encoding='utf-8')
        print(f"{len(labels)} names in {args.output}")


if __name__ == '__main__':
    main()
