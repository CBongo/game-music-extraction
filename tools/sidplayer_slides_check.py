#!/usr/bin/env python3
"""Compare the slides (portamento) in the MIDI files of c64/mus2mid/mus2mid.pl with the Sidplayer's own (gme-cq9.22).

Runs the player as tools/c64_driver_check.py does. In every interrupt with a sounding note, it compares the pitch without
vibrato and detuning with the MIDI key plus pitch bend. Slides of more than two octaves differ, because the bend ends there.

Usage: python tools/sidplayer_slides_check.py SID_OBJ_64_PRG MIDI_FOLDER MUS_FOLDER [--songs TEXT ...] [--jobs 8]
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from c64_driver_check import CLOCK, VOICES, midi_notes, sidplayer  # noqa: E402
from vgmtrans_compare import midi_events  # noqa: E402

BEND_RANGE = 24  # Semitones, $POR_BEND_RANGE in mus2mid.pl
LIMIT = 0.6


def check(driver: Path, mus: Path, path: Path) -> tuple[str, int, list] | None:
    """The number of interrupts compared, and those that differ as (voice, time, driver's key, ours)."""
    events = list(midi_events(path))
    bends = {voice: [(time, (data[0] | data[1] << 7) - 8192) for _, time, status, data in events if status == 0xE0 + voice]
             for voice in range(3)}
    if not any(bends.values()):
        return None
    ticks = int.from_bytes(path.read_bytes()[12:14], "big")
    tempos = sorted(((time, int.from_bytes(data[2:5], "big")) for _, time, status, data in events if status == 0xFF and data[0] == 0x51),
                    key=lambda t: t[0])

    def frames(tick: int) -> float:
        total, at, tempo = 0, 0, 500000
        for time, following in tempos:
            if time >= tick:
                break
            total, at, tempo = total + (time - at) * tempo, time, following
        return (total + (tick - at) * tempo) / ticks / 1e6 * 60

    notes = midi_notes(path)
    cpu, update, gates, timer, finished = sidplayer(driver, path.stem, mus)
    end, now, trace = max(note[1] for voice in notes.values() for note in voice), 0.0, []
    while now < end and not finished():
        cpu.call(update)
        pitch = [(cpu.ram[0xC00E + v] | cpu.ram[0xC011 + v] << 8) - (cpu.ram[0xC087 + v] | cpu.ram[0xC08A + v] << 8) & 0xFFFF for v in range(3)]
        trace.append((now, pitch, [cpu.ram[gate] & 1 for gate in gates]))
        now += cpu.word(timer) / CLOCK * 60
    compared, wrong = 0, []
    for voice, name in enumerate(VOICES):
        ours, ramp = iter(notes.get(name, [])), iter([(frames(time), bend) for time, bend in bends[voice]])
        note, following, bend, change = None, next(ours, None), 0, next(ramp, None)
        for time, pitch, gate in trace:
            while change and change[0] <= time + 0.4:
                bend, change = change[1], next(ramp, None)
            while following and following[0] <= time + 0.4:
                note, following = following, next(ours, None)
            if gate[voice] and note and note[1] > time + 0.4 and pitch[voice]:
                compared += 1
                theirs, mine = 69 + 12 * math.log2(pitch[voice] * CLOCK / 2**24 / 440), note[2] + bend / 8192 * BEND_RANGE
                if abs(theirs - mine) > LIMIT:
                    wrong.append((voice, round(time), round(theirs, 1), round(mine, 1)))
    return path.stem, compared, wrong


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("driver", type=Path)
    parser.add_argument("midi", type=Path)
    parser.add_argument("mus", type=Path)
    parser.add_argument("--songs", nargs="*", default=[], help="only files that start with one of these")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    files = [path for path in sorted(args.midi.glob("*.mid")) if not args.songs or path.name.startswith(tuple(args.songs))]
    with ProcessPoolExecutor(args.jobs) as pool:
        results = [result for result in pool.map(partial(check, args.driver, args.mus), files) if result]
    for title, compared, wrong in results:
        if wrong:
            print(f"{title}: {len(wrong)} of {compared} differ, first (voice, time, driver, ours) {wrong[0]}")
    print(f"{len(results)} songs with slides, {sum(not r[2] for r in results)} without differences; "
          f"{sum(len(r[2]) for r in results)} of {sum(r[1] for r in results)} interrupts differ")


if __name__ == "__main__":
    main()
