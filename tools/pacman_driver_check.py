#!/usr/bin/env python3
"""Compare the MIDI files of the Pac-Man (arcade) extractor with what the game's own sound driver plays (gme-cq9.19).

MAME runs the game, and arcade/pacman/pac_log.lua starts each song and logs the sound registers in every frame. A MIDI tick is a frame. This
compares the pitch in every frame, and the frames in which a note starts.

Usage: python tools/pacman_driver_check.py MAME ROM_FOLDER MIDI_FOLDER [--log FILE]
  ROM_FOLDER holds pacman.zip for MAME, MIDI_FOLDER the extractor's mid files. --log keeps the log.
"""
import argparse
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vgmtrans_compare import midi_events  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "arcade" / "pacman" / "pac_log.lua"
FRAMES = 700  # To play each song. The longest file has 640
HERTZ = 96000 / 2 ** 20  # Of 1 in the frequency register
NEAR = .15  # Semitones


def play(mame: Path, roms: Path, log: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        environment = {**os.environ, "GME_PAC_LOG": str(log.resolve()), "GME_PAC_FRAMES": str(FRAMES)}
        result = subprocess.run([str(mame.resolve()), "pacman", "-noreadconfig", "-rompath", str(roms.resolve()), "-homepath", folder,
                                 "-cfg_directory", folder, "-nvram_directory", folder, "-autoboot_script", str(SCRIPT), "-autoboot_delay", "0",
                                 "-video", "none", "-sound", "none", "-nothrottle", "-skip_gameinfo"],
                                cwd=folder, env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    if result.returncode or not log.exists():
        raise RuntimeError(f"MAME failed: {result.stdout[-500:]}{result.stderr[-500:]}")


def read_log(path: Path) -> list[list[tuple]]:
    """For each song and voice, (pitch or None, starts here) per frame. Pitches are MIDI keys with fractions."""
    songs, before = [], []
    for line in path.read_text().splitlines():
        if line.startswith("song"):
            songs.append(([], []))
            before = [(0, 0), (0, 0)]
            continue
        values = list(map(int, line.split()))
        for voice in (0, 1):
            frequency, volume, _ = values[voice * 3:voice * 3 + 3]
            sounds = frequency > 0 and volume > 0
            starts = sounds and (frequency != before[voice][0] or volume > before[voice][1])
            songs[-1][voice].append((69 + 12 * math.log2(frequency * HERTZ / 440) if sounds else None, starts))
            before[voice] = frequency if volume else 0, volume
    return songs


def read_midi(path: Path, frames: int) -> tuple[list, int]:
    """The same for a MIDI file, and its length."""
    voices, end = ([(None, False)] * frames, [(None, False)] * frames), 0
    bend, on = [0, 0], {}
    for _, time, status, data in midi_events(path):
        kind, voice = status >> 4, status & 15
        if kind == 14:
            bend[voice] = ((data[1] << 7 | data[0]) - 8192) / 4096
        elif kind == 9 and data[1]:
            on[voice, data[0]] = time
        elif kind in (8, 9):
            start = on.pop((voice, data[0]))
            end = max(end, time)
            for frame in range(start, min(time, frames)):
                voices[voice][frame] = data[0] + bend[voice], frame == start
    return voices, end


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mame", type=Path)
    parser.add_argument("roms", type=Path)
    parser.add_argument("midi", type=Path)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        log = args.log or Path(folder) / "log.txt"
        play(args.mame, args.roms, log)
        songs = read_log(log)
    files = sorted(args.midi.glob("*.mid"))
    if len(files) != len(songs):
        raise SystemExit(f"{len(files)} MIDI files for {len(songs)} songs")
    failed = False
    for file, song in zip(files, songs):
        voices, end = read_midi(file, len(song[0]))
        for number, (game, ours) in enumerate(zip(song, voices), 1):
            # A song that ends is silent from there on, one that repeats goes on after the file
            repeats = any(pitch is not None for pitch, _ in game[end:])
            frames = range(end if repeats else len(game))
            pitch = [f for f in frames if (game[f][0] is None) != (ours[f][0] is None) or
                     game[f][0] is not None and abs(game[f][0] - ours[f][0]) > NEAR]
            starts = [f for f in frames if game[f][1] != ours[f][1]]
            count = sum(game[f][1] for f in frames)
            print(f"{file.stem}, voice {number}: {len(frames)} frames, {count} notes; {len(pitch)} frames with another pitch {pitch[:8]}, "
                  f"{len(starts)} other starts {starts[:8]}")
            failed |= bool(pitch or starts)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
