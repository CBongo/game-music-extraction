#!/usr/bin/env python3
"""Compare the songs of the Gradius III arcade extractor with what the game's own sound driver plays (gme-cq9.15).

MAME runs the sound CPU, without video and sound and faster than real time. arcade/gradius3/g3_notelog.lua starts each song and logs the
notes at the driver's own note routines. Then this matches the notes of each voice with the MIDI file, by their start. Times are in updates
of the driver, one per tick of its 4 ms timer. When it is busy it misses ticks and the game plays slower than written, by 1% on average.
Length means the time until the key is released, or until the next note or rest. Level is the velocity, next to the voice's other
notes with the same patch, sample or drum, because the MIDI file sets the loudest note to a fixed velocity. Slides and the choice of drums aren't compared.
Left out: drum sounds that are silent in the game, speech, and a loop that starts again in the last beat of the file, because an echo ends later.

Usage: python tools/gradius3_driver_check.py MAME ROM_FOLDER MIDI_FOLDER [--songs 80 8a ...] [--jobs 8] [--show 5] [--logs FOLDER]
  ROM_FOLDER holds gradius3.zip for MAME, MIDI_FOLDER the extractor's mid files. --logs keeps the logs, and reads those that are there.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vgmtrans_compare import midi_events  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "arcade" / "gradius3" / "g3_notelog.lua"
NEAR = 3  # Updates. A MIDI tick is up to 4
UPDATE = 24_606_720 / 24 / 256 / 1e6  # Seconds between two, as in g3arcmus.pl
STEPS = 0x1D1F  # Table of the PCM chip's address steps, one per semitone
LEFT_OUT = {*range(0x19, 0x20), *range(0x28, 0x2D)}, {0x3D, 0x3E}  # Kit << 4 | sound: silent FM ones, PCM speech
RATE = 32000  # Of recordings
BEAT = 150  # Updates, a little more than a quarter note
SAMPLE_KEYS = {0x07FDA: -37, 0x23C0F: -37}  # Sample -> MIDI key of the table's first step, as in g3arcmus.pl. -25 for the others

PATCH_KEYS = dict.fromkeys((0x11, 0x1C, 0x2C, 0x65, 0x69, 0x6B, 0x95), -12)  # Patches that sound an octave below their notes, as in g3arcmus.pl


def play(mame: Path, roms: Path, songs: list[tuple[int, float]], log: Path, sound: Path | None = None, **settings: str) -> None:
    """Log the notes of the songs, given as (command, seconds), and record the sound if asked. The settings are more variables for the script."""
    with tempfile.TemporaryDirectory() as folder:
        environment = {**os.environ, "GME_G3_SONGS": " ".join(f"{song:02x}:{seconds:.1f}" for song, seconds in songs), "GME_G3_LOG": str(log), **settings}
        result = subprocess.run([str(mame.resolve()), "gradius3", "-noreadconfig", "-rompath", str(roms.resolve()), "-homepath", folder,
                                 "-cfg_directory", folder, "-nvram_directory", folder, "-autoboot_script", str(SCRIPT), "-autoboot_delay", "0",
                                 "-video", "none", "-sound", "none", "-nothrottle", "-skip_gameinfo",
                                 *(["-samplerate", str(RATE), "-wavwrite", str(sound)] if sound else [])],
                                cwd=folder, env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    if result.returncode or not log.exists():
        raise RuntimeError(f"MAME failed: {result.stdout[-500:]}{result.stderr[-500:]}")


def read_log(path: Path) -> dict[int, dict[int, list]]:
    """Song -> voice -> its events (time, kind, position, a, b, c, clock)."""
    songs = {}
    for line in path.read_text().splitlines():
        time, *rest = line.split()
        if time == "song":
            voices = songs[int(rest[0], 16)] = defaultdict(list)
        else:
            kind, voice, position, *values = rest
            voices[int(voice)].append((int(time), kind, int(position, 16), *map(int, values)))
    return songs


def midi_notes(path: Path) -> dict[int, list]:
    """Voice -> (start, end, key, velocity) of its notes in updates of the driver, in order of their start."""
    ticks = int.from_bytes(path.read_bytes()[12:14], "big")
    names, open_notes, spans, tempos = {}, defaultdict(list), defaultdict(list), []
    for track, time, status, data in midi_events(path):
        if status == 0xFF and data[0] == 3:
            names[track] = data[2:].decode("latin-1")
        elif status == 0xFF and data[0] == 0x51:
            tempos.append((time, int.from_bytes(data[2:5], "big")))
        elif status >> 4 == 9 and data[1]:
            open_notes[track, data[0]].append((time, data[1]))
        elif status >> 4 in (8, 9) and open_notes[track, data[0]]:
            start, velocity = open_notes[track, data[0]].pop(0)
            spans[track].append((start, time, data[0], velocity))

    def updates(tick: int) -> float:
        total, at, tempo = 0.0, 0, 500000
        for time, following in sorted(tempos, key=lambda t: t[0]):
            if time >= tick:
                break
            total, at, tempo = total + (time - at) * tempo, time, following
        return (total + (tick - at) * tempo) / ticks / 1e6 / UPDATE

    voices = defaultdict(list)  # A voice can have a track of notes and one of drums
    for track, items in spans.items():
        voices[int(names[track].split()[1])] += [(updates(a), updates(b), key, velocity) for a, b, key, velocity in items]
    return {voice: sorted(notes) for voice, notes in voices.items()}


def driver_notes(voice: int, events: list, end: float, steps: list[int]) -> list:
    """(start, end, key, level, position, what) of the driver's notes, with times from the voice's first event. Drums have no key."""
    notes, first = [], events[0][0] if events else 0
    levels, others = {}, []
    for event in events:
        if event[1] == "level":
            levels[len(others) - 1] = event[3]
        else:
            others.append(event)
    events = others
    for number, (time, kind, position, a, _, c, _) in enumerate(events):
        if kind not in ("note", "drum") or time - first > end - 2 or kind == "drum" and a in LEFT_OUT[voice > 7]:
            continue
        stop = events[number + 1][0] - first if number + 1 < len(events) else None
        if kind == "drum":
            key, what = None, f"drum {a >> 4}-{a & 15:x}"
        elif voice < 8:
            key, what = round(a / 64) + 13 + PATCH_KEYS.get(c, 0), f"patch {c:02x}"  # The chip's lowest note is C#0, MIDI key 13
        else:
            key, what = min(range(len(steps)), key=lambda n: abs(steps[n] - a)) + SAMPLE_KEYS.get(c, -25), f"sample {c:05x}"
        notes.append((time - first, stop, key, levels.get(number), position, what))
    return notes


def compare(theirs: list, ours: list, end: float, pcm: bool) -> dict:
    """Match two lists of (start, end, key, velocity or level, ...) by start, and list the notes that differ."""
    last = max((note[0] for note in ours), default=0)
    theirs = [note for note in theirs if note[0] < max(last + NEAR, end - BEAT)]
    pairs, alone, rest = [], [], list(ours)
    for note in theirs:
        while rest and rest[0][0] < note[0] - NEAR:
            alone.append((None, rest.pop(0)))
        if rest and rest[0][0] <= note[0] + NEAR:
            pairs.append((note, rest.pop(0)))
        else:
            alone.append((note, None))
    level, bases = [], {}
    for a, b in pairs:
        if pcm and not a[3]:  # Silent
            different = b[3] > 1
        else:  # Loudness goes with the square of the velocity, which stops at 1 and 127
            down = -20 * math.log10(a[3] / 127) if pcm else 0.75 * a[3]
            loud = 40 * math.log10((b[3] + 0.6) / 127) + down if b[3] < 127 else 999
            quiet = 40 * math.log10((b[3] - 0.6) / 127) + down if b[3] > 1 else -999
            what = a[5] if pcm or a[2] is not None else a[5][:6]  # The sounds of an FM kit, "drum 1", have one base
            low, high = bases.get(what, (-999, 999))
            different = loud < low or quiet > high
            if not different:
                bases[what] = max(low, quiet), min(high, loud)
        if different:
            level.append((a, b))
    return {"driver": len(theirs), "ours": len(ours), "matched": len(pairs), "alone": alone + [(None, note) for note in rest],
            "length": [(a, b) for a, b in pairs if a[2] is not None and a[1] is not None and abs(min(a[1], end) - b[1]) > NEAR],
            "key": [(a, b) for a, b in pairs if a[2] not in (None, b[2])], "level": level}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mame", type=Path)
    parser.add_argument("roms", type=Path)
    parser.add_argument("midi", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda s: int(s, 16), help="hexadecimal")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--show", type=int, default=5, help="examples per voice and kind of difference")
    parser.add_argument("--logs", type=Path)
    args = parser.parse_args()
    files = [(int(path.name[:2], 16), path) for path in sorted(args.midi.glob("*.mid"))]
    songs = {song: (path, midi_notes(path)) for song, path in files if not args.songs or song in args.songs}
    ends = {song: max((end for notes in voices.values() for _, end, *_ in notes), default=0) for song, (_, voices) in songs.items()}
    with zipfile.ZipFile(args.roms / "gradius3.zip") as archive:
        rom = archive.read("945_r05.d9")
    steps = [int.from_bytes(rom[at:at + 2], "little") for at in range(STEPS, STEPS + 2 * 97, 2)]

    with tempfile.TemporaryDirectory() as folder:
        logs = args.logs or Path(folder)
        logs.mkdir(parents=True, exist_ok=True)
        missing = sorted((song for song in songs if not (logs / f"{song:02x}.txt").exists()), key=lambda song: -ends[song])
        with ThreadPoolExecutor(args.jobs) as pool:
            for _ in pool.map(lambda song: play(args.mame, args.roms, [(song, ends[song] * UPDATE * 1.09 + 2)], (logs / f"{song:02x}.txt").resolve()), missing):
                pass
        played = {song: read_log(logs / f"{song:02x}.txt")[song] for song in songs}

    totals = Counter()
    for song, (path, voices) in songs.items():
        print(path.stem)
        for voice in range(10):
            result = compare(driver_notes(voice, played[song][voice], ends[song], steps), voices.get(voice, []), ends[song], voice > 7)
            counts = {k: len(v) if isinstance(v, list) else v for k, v in result.items()}
            totals.update(counts)
            if not counts["driver"] and not counts["ours"]:
                continue
            print(f"  Voice {voice} " + "  ".join(f"{k} {v:4}" for k, v in counts.items()))
            for kind in ("alone", "length", "key", "level"):
                for theirs, ours in result[kind][:args.show]:
                    print(f"    {kind}: driver " + (f"{theirs[0]}-{theirs[1] or 0} key {theirs[2]} level {theirs[3]} at {theirs[4]:04X}, {theirs[5]}" if theirs else "none")
                          + ", ours " + (f"{ours[0]:.1f}-{ours[1]:.1f} key {ours[2]} velocity {ours[3]}" if ours else "none"))
    print(f"{len(songs)} songs: " + ", ".join(f"{k} {v}" for k, v in totals.items()))


if __name__ == "__main__":
    main()
