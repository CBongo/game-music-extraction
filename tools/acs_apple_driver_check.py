#!/usr/bin/env python3
"""Compare the MIDI files of the Apple II Adventure Construction Set extractor with what the game's own driver plays (gme-cq9.23).

MAME runs the driver from a memory grab of the game, and apple2/acs/acs_log.lua logs what it sends to the Mockingboard or the speaker.
Between any two changes in the driver's log or the MIDI file, this compares the pitch of each voice. Times where they differ for less
than a tick count as timing, not as wrong notes. Speaker notes take a slightly different time for each pitch, which the files even out, so the
order of the pitches is compared too, without times.

Usage: python tools/acs_apple_driver_check.py MAME ROM_FOLDER GRAB MIDI_FOLDER [--songs 0d ...] [--log FILE]
  GRAB holds $0400-$BFFF of the running game, with the driver that made the MIDI files. ROM_FOLDER holds apple2e.zip for MAME.
"""
import argparse
from bisect import bisect_right
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vgmtrans_compare import midi_events  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "apple2" / "acs" / "acs_log.lua"
CLOCK = 1020484  # Of an Apple II, on average: every 65th cycle is longer
MAME_CLOCK = 1022727  # MAME leaves that out
NEAR = .5  # Semitones. The driver's own tables are up to .45 off, and the file has the nearest key
TICK = .1  # Seconds; the shortest tick at the usual tempo is a little shorter


def key(hertz: float) -> float:
    return 69 + 12 * math.log2(hertz / 440)


def play(mame: Path, roms: Path, grab: Path, songs: str, log: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        environment = {**os.environ, "GME_ACS_LOG": str(log.resolve()), "GME_ACS_GRAB": str(grab.resolve()), "GME_ACS_SONGS": songs}
        result = subprocess.run([str(mame.resolve()), "apple2e", "-sl4", "mockingboard", "-sl6", "", "-noreadconfig", "-rompath", str(roms.resolve()),
                                 "-homepath", folder, "-cfg_directory", folder, "-nvram_directory", folder, "-autoboot_script", str(SCRIPT),
                                 "-autoboot_delay", "0", "-video", "none", "-sound", "none", "-nothrottle", "-skip_gameinfo"],
                                cwd=folder, env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    if result.returncode or not log.exists():
        raise RuntimeError(f"MAME failed: {result.stdout[-500:]}{result.stderr[-500:]}")


def read_log(path: Path) -> dict[int, tuple[list, float | None]]:
    """Song -> its voices as lists of (time, key or None), and the time when the driver stopped."""
    songs, mockingboard = {}, True
    for line in path.read_text().splitlines():
        word, *values = line.split()
        if word == "song":
            voices, zero, silent = [[], [], []], None, None
            songs[int(values[0])] = [voices, None]
            number = int(values[0])
            continue
        if word == "end":
            songs[number][1] = float(values[0]) * MAME_CLOCK / CLOCK - (zero or 0)
            for voice in voices:
                voice.append((songs[number][1], None))
            continue
        time = float(word) * MAME_CLOCK / CLOCK
        mockingboard = len(values) == 7
        zero = time if zero is None else zero
        if mockingboard:
            mixer = int(values[3])
            for v in range(3):
                period, volume = int(values[v]), int(values[4 + v])
                voices[v].append((time - zero, key(CLOCK / 16 / period) if period and volume and not mixer >> v & 1 else None))
        else:
            distance, clicks = float(values[0]) * MAME_CLOCK / CLOCK, int(values[1])
            if silent is not None and time > silent + .02:
                voices[0].append((silent - zero, None))
            if clicks > 1:
                voices[0].append((time - zero, key(1 / 2 / distance)))
            silent = time + distance * clicks
    return songs


def read_midi(path: Path) -> list[list]:
    """The voices of a MIDI file, as in read_log()."""
    events = list(midi_events(path))
    ticks = int.from_bytes(path.read_bytes()[12:14], "big")
    tempos = sorted(((t, int.from_bytes(d[2:5], "big")) for _, t, s, d in events if s == 0xFF and d[0] == 0x51), key=lambda t: t[0])

    def seconds(tick: int) -> float:
        total, at, tempo = 0, 0, 500000
        for time, following in tempos:
            if time >= tick:
                break
            total, at, tempo = total + (time - at) * tempo, time, following
        return (total + (tick - at) * tempo) / ticks / 1e6

    voices, on, bend = [[], [], []], [None] * 3, [0.0] * 3
    for _, time, status, data in sorted(events, key=lambda e: e[1]):
        voice, kind = status & 15, status >> 4
        if status == 0xFF or voice > 2 or kind not in (8, 9, 14):
            continue
        if kind == 14:
            bend[voice] = ((data[1] << 7 | data[0]) - 8192) / 8192 * 12
        elif kind == 9 and data[1]:
            on[voice] = data[0]
        elif on[voice] == data[0]:
            on[voice] = None
        voices[voice].append((seconds(time), None if on[voice] is None else on[voice] + bend[voice]))
    return voices


def compare(game: list, ours: list, end: float) -> dict:
    """Seconds with the same pitch, a wrong pitch, a note only in the game, and one only in the file, and the pitch differences."""
    times = sorted({0.0, end, *(t for t, _ in game if t < end), *(t for t, _ in ours if t < end)})
    result = {"same": 0.0, "pitch": 0.0, "game only": 0.0, "ours only": 0.0, "timing": 0.0, "examples": [], "offsets": []}

    def at(voice: list, time: float) -> float | None:
        i = bisect_right(voice, time, key=lambda e: e[0])
        return voice[i - 1][1] if i else None

    for a, b in zip(times, times[1:]):
        theirs, mine = at(game, (a + b) / 2), at(ours, (a + b) / 2)
        if theirs is None and mine is None:
            continue
        kind = "game only" if mine is None else "ours only" if theirs is None else "same" if abs(theirs - mine) <= NEAR else "pitch"
        if kind != "same" and b - a < TICK:
            kind = "timing"
        elif theirs is not None and mine is not None:
            result["offsets"].append(theirs - mine)
        if kind not in ("same", "timing"):
            result["examples"].append((kind, round(a, 2), round(b, 2), theirs and round(theirs, 2), mine and round(mine, 2)))
        result[kind] += b - a
    return result


def order(voice: list, end: float) -> list[float]:
    """The pitches of a voice, without times, silences and repetitions."""
    result = []
    for time, pitch in voice:
        if pitch is not None and time < end and (not result or abs(pitch - result[-1]) > NEAR):
            result.append(pitch)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mame", type=Path)
    parser.add_argument("roms", type=Path)
    parser.add_argument("grab", type=Path)
    parser.add_argument("midi", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda s: int(s, 16), help="hexadecimal")
    parser.add_argument("--log", type=Path)
    parser.add_argument("--shift", type=float, default=0, help="semitones the file is meant to be above the game")
    args = parser.parse_args()
    files = {int(path.name[:2], 16): path for path in sorted(args.midi.glob("*.mid"))}
    files = {song: path for song, path in files.items() if not args.songs or song in args.songs}
    midi = {song: read_midi(path) for song, path in files.items()}
    ends = {song: max((voice[-1][0] for voice in voices if voice), default=0) for song, voices in midi.items()}
    with tempfile.TemporaryDirectory() as folder:
        log = args.log or Path(folder) / "log.txt"
        play(args.mame, args.roms, args.grab, ",".join(f"{song}:{end * 1.1 + 2:.1f}" for song, end in ends.items()), log)
        songs = read_log(log)
    for song, path in files.items():
        voices, stopped = songs[song]
        print(f"{path.stem}: {ends[song]:.2f} s, the driver " + (f"stops after {stopped:.2f} s" if stopped else "goes on"))
        for v, (game, ours) in enumerate(zip(voices, midi[song])):
            game = [(time, None if pitch is None else pitch + args.shift) for time, pitch in game]
            result = compare(game, ours, ends[song])
            counts = "  ".join(f"{kind} {result[kind]:.1f}" for kind in ("same", "pitch", "game only", "ours only", "timing"))
            ordered = order(game, math.inf if stopped else ends[song]), order(ours, math.inf)
            # A song that goes on may differ by its last note, where the file ends
            count = min(map(len, ordered)) if not stopped else max(map(len, ordered))
            wrong = sum(abs(a - b) > NEAR for a, b in zip(*ordered)) + count - min(map(len, ordered))
            counts += f"  order: {wrong} of {count} wrong"
            offset = f"  offset {statistics.median(result['offsets']):+.2f}" if result["offsets"] else ""
            if game or ours:
                print(f"  voice {v}: {counts}{offset}  {result['examples'][:3] or ''}")


if __name__ == "__main__":
    main()
