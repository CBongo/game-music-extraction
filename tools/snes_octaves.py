#!/usr/bin/env python3
"""Measure how far each SNES instrument sounds from the note we write, in semitones (gme-9rr.25).

The pitch comes from what the game's driver wrote to the sound chip and from the wave length of the sample, so it doesn't
depend on the octave that the driver or patch_map gives the note. The offset belongs to the sample. -12 means that
the game sounds an octave below our note, so the instrument's transpose in akao/GAME.yaml should be 1 lower.
"odd" is the power of the odd harmonics. If it is low, the sound mostly repeats an octave higher, as an organ does with a
quiet low pipe, or a guitar chord, and a listener may hear the higher octave.

Usage: python tools/snes_octaves.py GAME ROM TRACES SPCS [--jobs 8]
  GAME is ct, ff2, ff3 (FF6), ff5, sd3 or som. TRACES is the output folder of snes_driver_check.py or, for ff3, of
  ff6_driver_check.py. SPCS is the folder made by snes_make_spc.py.
"""
import argparse
from array import array
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import contextlib
from functools import partial
import io
import math
from pathlib import Path
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tools"), str(REPO / "akao")]

import yaml  # noqa: E402
from akao_octaves import ATTACK, PERIOD, WINDOW, find_period  # noqa: E402
from ff6_driver_check import compare, extracted  # noqa: E402
from format_base import GM_INSTRUMENTS  # noqa: E402
from instrument_analysis.snes_sequence import read_trace  # noqa: E402
from snes_driver_check import GAMES  # noqa: E402

LOW = 0x40  # Added to the IDs of patch_map_low


def decode_brr(memory: bytes, start: int, loop: int) -> tuple[list, int | None]:
    """The PCM of a sample, and the index at which it loops, or None."""
    out, a, b, at = [], 0, 0, start
    while at + 9 <= len(memory):
        header = memory[at]
        shift, kind = header >> 4, header >> 2 & 3
        for byte in memory[at + 1:at + 9]:
            for nibble in (byte >> 4, byte & 15):
                value = (nibble - 16 if nibble > 7 else nibble)
                value = value << shift >> 1 if shift < 13 else -2048 if value < 0 else 0
                value += (0, a * 15 / 16, a * 61 / 32 - b * 15 / 16, a * 115 / 64 - b * 13 / 16)[kind]
                a, b = max(-32768, min(32767, value)), a
                out.append(a)
        at += 9
        if header & 1:
            index = (loop - start) // 9 * 16
            return out, index if header & 2 and 0 <= index < len(out) else None
    return out, None


def scan(game: str, config: str, rom: Path, traces: Path, spcs: Path, song: int) -> dict:
    """For one song: (instrument, sample) -> counts of (written note, pitch register)."""
    trace, spc = traces / f"{song:02x}" / "trace.txt", spcs / f"{game}_{song:03x}.spc"
    if not trace.is_file() or not spc.is_file():
        return {}
    with contextlib.redirect_stdout(io.StringIO()):
        ours = extracted(rom, song, config)
    if ours is None:
        return {}
    text = trace.read_text(encoding="ascii")
    if game == "ff3":
        notes = read_trace(text)["notes"]
    else:
        notes = read_trace(text, GAMES[game]["note"]["pc"], ours["load_address"], GAMES[game].get("fade_gain"))["notes"]
    played = defaultdict(list)
    for note in notes:
        played[note["voice"]].append((note["on"], note["command_offset"], note))
    _, pairs = compare(played, {v: [(n["time"], n["offset"], n) for n in items] for v, items in ours["notes"].items()})
    memory = spc.read_bytes()
    memory, directory = memory[0x100:0x10100], memory[0x10100 + 0x5D] * 256
    used, samples = defaultdict(Counter), {}
    for _, (_, _, note), (_, _, event) in pairs:
        if event["percussion"] or not note["pitch"]:
            continue
        entry = directory + note["srcn"] * 4
        start, loop = (int.from_bytes(memory[entry + i:entry + i + 2], "little") for i in (0, 2))
        if start not in samples:
            pcm, repeat = decode_brr(memory, start, loop)
            samples[start] = (array("f", pcm).tobytes(), repeat)
        pitch = note["pitch"][0 if note["key_on"] or len(note["pitch"]) < 2 else 1][1]
        used[event["program"], samples[start]][event["note"], pitch] += 1
    return used


def odd_share(signal: list, period: float) -> float:
    """The part of the sound that only fits this period, not half of it: the odd harmonics' share of the power."""
    size = int(int(len(signal) / period) * period)
    window = [value * (0.5 - 0.5 * math.cos(2 * math.pi * i / size)) for i, value in enumerate(signal[:size])]
    power = [0.0, 0.0]
    for harmonic in range(1, min(12, int(period / 2)) + 1):
        turn = 2 * math.pi * harmonic / period
        power[harmonic % 2] += abs(sum(v * complex(math.cos(turn * i), math.sin(turn * i)) for i, v in enumerate(window))) ** 2
    return power[1] / (sum(power) or 1)


def measure(item: tuple) -> tuple[float | None, int, float]:
    """Semitones between the note we write and the sound, or None without a clear pitch, how many notes agree, and odd_share()."""
    (_, (data, loop)), notes = item
    pcm = array("f", data)
    # Offset of the register from the written note, without the sample's own wave length
    steps = Counter()
    for (note, pitch), count in notes.items():
        if pitch:
            steps[round(12 * math.log2(pitch * 32000 / 4096 / (440 * 2 ** ((note - 69) / 12))))] += count
    if not steps:
        return None, 0, 0
    usual, agree = steps.most_common(1)[0]
    step = 2 ** (usual / 12) / PERIOD  # Sample points per step of 1/64 of the written note's cycle
    first = min(ATTACK * 32000, len(pcm) / 4) if loop is None else max(loop, min(ATTACK * 32000, len(pcm)))
    signal = []
    for i in range(WINDOW):
        at = first + i * step
        if at >= len(pcm) - 1:
            if loop is None:
                break
            at = loop + (at - loop) % (len(pcm) - loop)
        index = int(at)
        after = pcm[index + 1] if index + 1 < len(pcm) else pcm[loop or 0]
        signal.append(pcm[index] + (after - pcm[index]) * (at - index))
    if len(signal) < PERIOD * 16 + 4:
        return None, agree, 0
    period = find_period(signal)
    if not period:
        return None, agree, 0
    odd = odd_share(signal, period)
    while odd < 0.01 and period > 4:  # find_period() doesn't look for shorter waves than PERIOD / 8
        period /= 2
        odd = odd_share(signal, period)
    return 12 * math.log2(PERIOD / period), agree, odd


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=[*GAMES, "ff3"])
    parser.add_argument("rom", type=Path)
    parser.add_argument("traces", type=Path)
    parser.add_argument("spcs", type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    config = yaml.safe_load((REPO / "akao" / f"{args.game}.yaml").read_text(encoding="utf-8"))
    maps = {0: config["patch_map"], LOW: config.get("patch_map_low") or {}}
    info = {base + i: dict(patch) for base, table in maps.items() for i, patch in table.items()}
    for i in range(LOW):
        config["patch_map"].setdefault(i, {"gm_patch": i})
    # Give every instrument its ID as its program, so that the notes say which one plays them
    for base, table in maps.items():
        for i, patch in table.items():
            if patch["gm_patch"] >= 0:
                patch["gm_patch"] = base + i
    total = defaultdict(Counter)
    with tempfile.TemporaryDirectory() as folder, ProcessPoolExecutor(args.jobs) as pool:
        (Path(folder) / f"{args.game}.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
        run = partial(scan, args.game, str(Path(folder) / args.game), args.rom.resolve(), args.traces, args.spcs)
        songs = [song["id"] for song in config["songs"]]
        found = 0
        for used in pool.map(run, songs):
            found += bool(used)
            for key, notes in used.items():
                total[key].update(notes)
        items = list(total.items())
        offsets = list(pool.map(measure, items))
    print(f"{args.game}: {found} of {len(songs)} songs, {sum(n.total() for n in total.values())} melodic notes")
    print("  ID  transpose  notes  same offset  sounds  odd  written range (90%)  name")
    rows = []
    for ((program, _), notes), (offset, agree, odd) in zip(items, offsets):
        written = sorted(n for (n, _), count in notes.items() for _ in range(count))
        low, high = written[len(written) // 20], written[-1 - len(written) // 20]
        rows.append((program, -notes.total(), agree / notes.total(), offset, odd, low, high))
    for program, count, agree, offset, odd, low, high in sorted(rows, key=lambda r: r[:2]):
        patch = info.get(program, {"name": "(not in patch_map)"})
        name = patch.get("name") or GM_INSTRUMENTS[patch["gm_patch"] & 127]
        print(f"  {program % LOW:02X}{'L' if program >= LOW else ' '} {patch.get('transpose', 0):+8} {-count:7} {agree:11.0%}"
              f"  {'    no' if offset is None else f'{offset:+6.1f}'}  {odd:4.0%} {low:3}-{high:<3} {name}")


if __name__ == "__main__":
    main()
