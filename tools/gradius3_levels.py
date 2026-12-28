#!/usr/bin/env python3
"""Measure how loud the FM patches, PCM samples and drums of Gradius III (arcade) are next to each other (gme-cq9.17).

The game's driver plays each one alone in MAME, at the same level setting. The loudness is that of the loudest 0.1 seconds in the louder stereo
channel, weighted as the ear hears it (K weighting, ITU-R BS.1770). It is printed in dB for the driver's level 0, beside the patch's own attenuation
as g3arcmus.pl works it out. The balance between the two chips is MAME's.

Usage: python tools/gradius3_levels.py MAME ROM_FOLDER LOGS [--jobs 8]
  ROM_FOLDER holds gradius3.zip for MAME, LOGS the logs that gradius3_driver_check.py --logs keeps: they tell which sounds the songs use, and
  each one is measured at its median pitch.
"""
import argparse
from array import array
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import math
from pathlib import Path
from statistics import median_low
import tempfile
import wave
import zipfile

from gradius3_driver_check import LEFT_OUT, RATE, STEPS, play, read_log

LEVEL = 0x10  # Of the test notes, in steps of 0.75 dB (FM) or 1/127 (PCM)
SONG = 0x87
WINDOW = RATE // 10
PATCHES, SAMPLES = 0x27CD, 0x3A44


def k_weighted(sound: list[float]) -> list[float]:
    """The two filters of BS.1770, computed for our sample rate."""
    k, q, gain = math.tan(math.pi * 1681.974 / RATE), 0.7071752, 10 ** (3.99984 / 20)
    vb, a0 = gain ** 0.4996667, 1 + k / q + k * k
    shelf = ((gain + vb * k / q + k * k) / a0, 2 * (k * k - gain) / a0, (gain - vb * k / q + k * k) / a0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    k, q = math.tan(math.pi * 38.13547 / RATE), 0.5003270
    a0 = 1 + k / q + k * k
    for b0, b1, b2, a1, a2 in (shelf, (1.0, -2.0, 1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)):
        out, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
        for x in sound:
            y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            x1, x2, y1, y2 = x, x1, y, y1
            out.append(y)
        sound = out
    return sound


def loudness(sides: list, start: float, seconds: float) -> float:
    """In dB below full scale."""
    best = 1e-9
    for side in sides:
        part = k_weighted(side[int(start * RATE):int((start + seconds) * RATE)])
        sums = [sum(v * v for v in part[i:i + WINDOW // 4]) for i in range(0, len(part), WINDOW // 4)]
        best = max(best, *(sum(sums[i:i + 4]) / WINDOW for i in range(len(sums))))
    return 10 * math.log10(best / 32768 ** 2)


def measure(group: tuple[int, list], mame: Path, roms: Path, tick_counts: list[int]) -> list[tuple]:
    """(what, loudness) of sounds given as (what, bytes in front, octave and note)."""
    voice, sounds = group
    long = max(range(1, 14), key=lambda n: tick_counts[n])
    data = f"e140e3{LEVEL:02x}" + "".join(f"{front}{octave:02x}{long:x}{note:x}{long:x}0" for _, front, octave, note in sounds)
    with tempfile.TemporaryDirectory(prefix="gme-") as folder:
        path, log = Path(folder) / "sound.wav", Path(folder) / "log.txt"
        play(mame, roms, [(SONG, len(sounds) * 2 * tick_counts[long] * 0.0165 + 1)], log, path, GME_G3_DATA=f"{voice}:{data}")
        events = [event for event in read_log(log)[SONG][voice] if event[1] in ("note", "drum")]
        with wave.open(str(path)) as file:
            channels, frames = file.getnchannels(), array("h", file.readframes(file.getnframes()))
    if len(events) != len(sounds):
        raise RuntimeError(f"{len(events)} of {len(sounds)} sounds played")
    sides = [frames[side::channels] for side in range(channels)]
    return [(sound[0], loudness(sides, event[6] / 1000, 2 * tick_counts[long] * 0.016 - 0.05)) for sound, event in zip(sounds, events)]


def carrier_db(rom: bytes, patch: int) -> float:
    """The attenuation of a patch, as in g3arcmus.pl."""
    at = int.from_bytes(rom[PATCHES + 2 * patch:PATCHES + 2 * patch + 2], "little")
    heard = (8, 8, 8, 8, 10, 14, 14, 15)[rom[at] & 7]
    return -10 * math.log10(sum(10 ** (-0.075 * (rom[at + 2 + 6 * op] & 0x7F)) for op in range(4) if heard >> op & 1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mame", type=Path)
    parser.add_argument("roms", type=Path)
    parser.add_argument("logs", type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    with zipfile.ZipFile(args.roms / "gradius3.zip") as archive:
        rom = archive.read("945_r05.d9")
    steps = [int.from_bytes(rom[at:at + 2], "little") for at in range(STEPS, STEPS + 2 * 97, 2)]

    used = defaultdict(list)  # (voice, kind, patch, sample or drum) -> number to play in the driver's scale
    for path in sorted(args.logs.glob("*.txt")):
        for voices in read_log(path).values():
            for voice, events in voices.items():
                for _, kind, _, a, _, c, *_ in events:
                    chip = 8 if voice > 7 else 0
                    if kind == "note":
                        used[chip, kind, c].append(min(range(len(steps)), key=lambda n: abs(steps[n] - a)) if chip else round(a / 64) + 2)
                    elif kind == "drum" and a not in LEFT_OUT[voice > 7]:
                        used[chip, kind, a].append(0)
    rows = {}
    for n in range(8):  # The driver's PCM patches; two can share a sample
        at = SAMPLES + 9 * n
        rows.setdefault((rom[at] & 3) << 17 | rom[at + 1] << 16 | rom[at + 2] << 8 | rom[at + 3], n)
    sounds = defaultdict(list)
    for what in sorted(used):
        chip, kind, number = what
        if kind == "drum":
            sounds[chip].append((what, f"e0{number >> 4:02x}", 0, number & 15))
        else:
            octave, note = divmod(median_low(used[what]) - 1, 12)
            sounds[chip].append((what, f"e000e2{number if not chip else rows[number]:02x}", octave, note + 1))
    groups = [(chip, items[i::args.jobs]) for chip, items in sounds.items() for i in range(args.jobs) if items[i::args.jobs]]
    with ProcessPoolExecutor(args.jobs) as pool:
        results = dict(pair for part in pool.map(partial(measure, mame=args.mame, roms=args.roms, tick_counts=list(rom[0x1839:0x1839 + 14])), groups) for pair in part)
    for (chip, kind, number), db in sorted(results.items()):
        full = 127 if kind == "note" else rom[0x3A83 + ((number >> 4) - 1) * 135 + (number & 15) * 9 + 4]
        db += -20 * math.log10((full - LEVEL) / 127) if chip else 0.75 * LEVEL
        name = f"{'PCM' if chip else 'FM'} " + (f"drum {number >> 4}-{number & 15:x}" if kind == "drum" else f"{'sample' if chip else 'patch'} {number:0{5 if chip else 2}x}")
        own = f", own attenuation {carrier_db(rom, number):.1f}, sum {db + carrier_db(rom, number):.1f}" if not chip and kind == "note" else ""
        print(f"{name}: {db:.1f} dB{own}, {len(used[chip, kind, number])} notes")


if __name__ == "__main__":
    main()
