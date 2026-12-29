#!/usr/bin/env python3
"""Compare the MIDI files of a C64 extractor with what the game's own sound driver plays (gme-cq9.20 to gme-cq9.22).

Runs the driver's 6502 code, one call per interrupt, and reads each voice's gate bit and pitch. A note starts when the gate goes
on, or when the driver plays another pitch while it is on, and ends when the gate goes off or the next note starts. The same pitch
again without a new gate is one long note. Volume, slides, waveforms and filters aren't compared. A Sidplayer song that calls
phrases too deeply stops the player, while the converter goes on.

Usage: python tools/c64_driver_check.py GAME DRIVER MIDI_FOLDER [--mus FOLDER] [--songs TEXT ...] [--jobs 8] [--show 5]
  acs: Adventure Construction Set, DRIVER is the file M.PRG
  rds: Racing Destruction Set, DRIVER is the folder with rdsloader.prg, ntab.o.prg and f.ovly.1.o.prg
  sid: Sidplayer, DRIVER is sid.obj.64.prg; --mus is the folder with the .mus file of each MIDI file
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import math
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nes_driver_check import Cpu, compare, midi_notes  # noqa: E402

CLOCK = 0x4295 * 60  # 1022727 on NTSC, but the extractors count 60 interrupts a second
VOICES = ("Voice 0", "Voice 1", "Voice 2")
STUB = 0x02F0  # An RTS, where the Sidplayer goes after its interrupt
SID_SONG = 0x2000


def key_of(frequency: int) -> int | None:
    return round(69 + 12 * math.log2(frequency * CLOCK / 2**24 / 440)) if frequency else None


def load(cpu: Cpu, path: Path) -> None:
    data = path.read_bytes()
    address = data[0] | data[1] << 8
    cpu.ram[address:address + len(data) - 2] = data[2:]


def acs(driver: Path, song: str, mus: Path | None) -> tuple:
    """The file is encrypted: each word has been combined with the one before."""
    cpu = Cpu({0x8104: lambda c: (c.x // 7, c.word(0xF8) - 2, c.word(0x8467 + c.y))}, 0x10000)
    load(cpu, driver)
    cpu.ram[0x8009:0x800B] = b"\x4C\x44"
    for at in range(0x8009, 0x8DBB):
        if at % 2:
            for i in (0, 1):
                cpu.ram[at + 2 + i] ^= cpu.ram[at + i]
    cpu.call(0x812B)
    cpu.call(0x81C7, int(song[:2], 16))
    return cpu, 0x8044, (0xD404, 0xD40B, 0xD412), 0xDC04, lambda: cpu.ram[0x823A] == 0


def rds(driver: Path, song: str, mus: Path | None) -> tuple:
    cpu = Cpu({0xA8BD: lambda c: (c.x // 7, c.word(0x3F + c.x // 7 * 2) - 2, c.word(0x9800 + c.y))}, 0x10000)
    load(cpu, driver / "rdsloader.prg")
    cpu.ram[0xA800:0xAB00] = cpu.ram[0x8700:0x8A00]
    cpu.ram[0x9000:0x9700] = cpu.ram[0x8000:0x8700]
    load(cpu, driver / "ntab.o.prg")
    load(cpu, driver / "f.ovly.1.o.prg")
    cpu.call(0xA806)
    cpu.call(0xA803)
    return cpu, 0xA800, (0xD404, 0xD40B, 0xD412), 0xDC04, lambda: False


def sidplayer(driver: Path, song: str, mus: Path | None) -> tuple:
    def note(c: Cpu) -> tuple | None:
        """Once the length of the note is known. The pitch is without the detuning."""
        def value(low: int, high: int) -> int:
            return c.ram[low + c.x] | c.ram[high + c.x] << 8
        if not c.ram[0xC002 + c.x] & 7:
            return None
        frequency = value(0xC08D, 0xC090) - value(0xC087, 0xC08A) & 0xFFFF
        return c.x, value(c.word(0xC6A1), c.word(0xC6A6)) - 2 - SID_SONG - 6, frequency

    def silent(c: Cpu) -> tuple:
        """A pitch without a length, which changes what is still sounding after the gate went off."""
        frequency = (c.ram[0xC08D + c.x] | c.ram[0xC090 + c.x] << 8) - (c.ram[0xC087 + c.x] | c.ram[0xC08A + c.x] << 8)
        return c.x, None, frequency & 0xFFFF

    cpu = Cpu({0xC870: note, 0xC75E: silent}, 0x10000)
    load(cpu, driver)
    cpu.ram[STUB] = 0x60
    cpu.ram[0x314], cpu.ram[0x315] = STUB & 0xFF, STUB >> 8
    cpu.call(0xC1CF)
    data = (mus / f"{song}.mus").read_bytes()[2:]
    cpu.ram[SID_SONG:SID_SONG + len(data)] = data
    cpu.a = cpu.y = SID_SONG >> 8
    cpu.call(0xC200, 0, SID_SONG & 0xFF)
    cpu.ram[0xC000] = 7
    return cpu, cpu.word(0x314), (0xC01A, 0xC01B, 0xC01C), 0xC02D, lambda: cpu.ram[0xC000] & 7 == 0


GAMES = {"acs": acs, "rds": rds, "sid": sidplayer}


def play(game: str, driver: Path, song: str, mus: Path | None, end: float) -> tuple[list[list], list[set], float | None]:
    """Each voice's notes as [start, end, key, address], its keys set after the gate, and when the driver stopped, if it did."""
    cpu, update, gates, timer, finished = GAMES[game](driver, song, mus)
    voices, released, on, time = [[] for _ in VOICES], [set() for _ in VOICES], [False] * 3, 0.0
    while time < end:
        cpu.log = []
        cpu.call(update)
        started = {voice: (address, frequency) for voice, address, frequency in cpu.log if address is not None}
        for voice, address, frequency in cpu.log:
            if address is None:
                released[voice].add(key_of(frequency))
        for voice, notes in enumerate(voices):
            gate = bool(cpu.ram[gates[voice]] & 1)
            address, frequency = started.get(voice, (0, cpu.word(0xD400 + 7 * voice)))
            key = key_of(frequency)
            if gate and key is not None and (not on[voice] or voice in started and notes[-1][2] != key):
                if on[voice]:
                    notes[-1][1] = time
                notes.append([time, None, key, address])
                on[voice] = True
            elif not gate and on[voice]:
                notes[-1][1], on[voice] = time, False
        if finished():
            return voices, released, time
        time += (cpu.word(timer) or 0x4295) / CLOCK * 60
    return voices, released, None


def check(game: str, driver: Path, mus: Path | None, path: Path) -> tuple[str, dict, str]:
    ours = midi_notes(path)
    end = max((end for notes in ours.values() for _, end, _ in notes), default=0)
    try:
        # Half a minute more, to see whether the driver stops at the end or goes on
        voices, released, stopped = play(game, driver, path.stem, mus, end + 1800)
    except (ValueError, struct.error, OSError) as error:
        return path.stem, {}, f"can't be played: {error}"
    report = {}
    for name, notes, silent in zip(VOICES, voices, released):
        theirs = [(a, b if b is not None and b < end - 1 else None, key, at) for a, b, key, at in notes if stopped is not None or a < end - 1]
        report[name] = result = compare(theirs, ours.get(name, []), False)
        # The converter writes a soft note for a pitch that is only heard after the gate went off
        soft = [pair for pair in result["alone"] if pair[1] and pair[1][2] in silent]
        result["alone"] = [pair for pair in result["alone"] if pair not in soft]
        result["released"] = len(soft)
    if game == "sid" and stopped is not None and voices and stopped < 2:
        return path.stem, {}, "the driver stops at once"
    return path.stem, report, "" if stopped is not None else "the driver goes on"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=GAMES)
    parser.add_argument("driver", type=Path)
    parser.add_argument("midi", type=Path)
    parser.add_argument("--mus", type=Path)
    parser.add_argument("--songs", nargs="*", default=[], help="only files that start with one of these")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--show", type=int, default=5, help="examples per voice and kind of difference")
    args = parser.parse_args()
    files = [path for path in sorted(args.midi.glob("*.mid")) if not args.songs or path.name.startswith(tuple(args.songs))]
    totals, clean = Counter(), 0
    with ProcessPoolExecutor(args.jobs) as pool:
        for title, report, remark in pool.map(partial(check, args.game, args.driver, args.mus), files):
            print(title + (f" ({remark})" if remark else ""))
            wrong = 0
            for name, result in report.items():
                counts = {k: len(v) if isinstance(v, list) else v for k, v in result.items()}
                totals.update(counts)
                bad = counts["alone"] + counts["length"] + counts["key"]
                wrong += bad
                if not bad:
                    continue
                print(f"  {name:8} " + "  ".join(f"{k} {v:4}" for k, v in counts.items()))
                for kind in ("alone", "length", "key"):
                    for theirs, ours in result[kind][:args.show]:
                        print(f"    {kind}: driver " + (f"{theirs[0]:.1f}-{theirs[1] or 0:.1f} key {theirs[2]} at {theirs[3]:04X}" if theirs else "none")
                              + ", ours " + (f"{ours[0]:.1f}-{ours[1]:.1f} key {ours[2]}" if ours else "none"))
            clean += bool(report) and not wrong
    print(f"{len(files)} songs, {clean} without differences: " + ", ".join(f"{k} {v}" for k, v in totals.items()))


if __name__ == "__main__":
    main()
