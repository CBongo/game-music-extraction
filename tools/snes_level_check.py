#!/usr/bin/env python3
"""Compare the pan and velocity of our SNES notes with the volumes the game's driver writes to the DSP (gme-9rr.19).

Uses the traces of snes_driver_check.py, or of ff6_driver_check.py for ff3; it doesn't run MAME.

Usage: python tools/snes_level_check.py GAME ROM TRACES [--songs 1 2a ...] [--jobs 6]
  GAME is ct, ff2, ff3, ff5, sd3 or som. TRACES is the output folder of the driver check.

Pan: notes with the same pan should have the same share of volume on the right, so the median for each pan is the driver's
curve. Level: within one voice, sample and pan, velocity squared should be proportional to the loudest volume of the note.
Both allow for a small error. A pan sweep, tremolo or envelope that we don't play shows up as notes that are off.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import contextlib
from functools import partial
import io
from pathlib import Path
import statistics

from snes_driver_check import GAMES, compare, extracted, read_trace


def loudness(volumes) -> list:
    """Left and right volume without their sign, which only sets the phase."""
    return [abs((v ^ 128) - 128) for v in volumes]


def check_song(name: str, rom: Path, folder: Path) -> list:
    """Per matched note: song, voice, address, pan, share on the right, velocity, loudest volume, sample."""
    song = int(folder.name, 16)
    with contextlib.redirect_stdout(io.StringIO()):
        ours = extracted(rom, song, name)
    text = (folder / "trace.txt").read_text(encoding="ascii")
    game = GAMES.get(name)  # FF6 has the defaults of read_trace
    trace = read_trace(text, game["note"]["pc"], ours["load_address"], game.get("fade_gain")) if game else read_trace(text)
    played = defaultdict(list)
    for note in trace["notes"]:
        played[note["voice"]].append((note["on"], note["command_offset"], note))
    _, pairs = compare(played, {v: [(0, n["offset"], n) for n in notes] for v, notes in ours["notes"].items()})
    rows = []
    for voice, (_, _, note), (_, _, event) in pairs:
        levels = [loudness(v) for time, v in note["volume"] if not note["off"] or time < note["off"]]
        audible = next((v for v in levels if sum(v) >= 6), None)
        if audible:
            rows.append((song, voice, event["offset"], event["pan"], audible[1] / sum(audible), event["velocity"],
                         max(map(sum, levels)), note["srcn"]))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=[*GAMES, "ff3"])
    parser.add_argument("rom", type=Path)
    parser.add_argument("traces", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda v: int(v, 16))
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    folders = sorted(p.parent for p in args.traces.glob("[0-9a-f][0-9a-f]/trace.txt")
                     if not args.songs or int(p.parent.name, 16) in args.songs)
    with ProcessPoolExecutor(args.jobs) as pool:
        rows = [row for part in pool.map(partial(check_song, args.game, args.rom.resolve()), folders) for row in part]

    shares, levels = defaultdict(list), defaultdict(list)
    for song, voice, _, pan, share, velocity, loudest, sample in rows:
        shares[pan].append(share)
        levels[song, voice, sample, pan // 6].append(((velocity / 127) ** 2, loudest))
    curve = {pan: statistics.median(values) for pan, values in sorted(shares.items())}
    scale = {key: statistics.median(b / max(a, 1e-4) for a, b in values) for key, values in levels.items()}
    print(f"{len(rows)} notes. Pan and share on the right:", " ".join(f"{p}:{v:.2f}" for p, v in curve.items()))
    off_pan, off_level, example = Counter(), Counter(), {}
    for song, voice, offset, pan, share, velocity, loudest, sample in rows:
        ours, theirs = (velocity / 127) ** 2, loudest / scale[song, voice, sample, pan // 6]
        if abs(curve[pan] - share) > 0.08:
            off_pan[song] += 1
            example.setdefault(("pan", song), f"voice {voice} offset {offset:04x}: pan {pan}, driver {share:.2f}")
        if abs(ours - theirs) > 0.12 * max(ours, 0.15):
            off_level[song] += 1
            example.setdefault(("level", song), f"voice {voice} offset {offset:04x}: ours {ours:.2f}, driver {theirs:.2f}")
    for kind, off in (("pan", off_pan), ("level", off_level)):
        print(f"{kind} off: {sum(off.values())} notes")
        for song, count in off.most_common():
            print(f"  {song:02X} {count:5}  {example[kind, song]}")


if __name__ == "__main__":
    main()
