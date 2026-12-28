#!/usr/bin/env python3
"""Find which SNES sample plays the part of each arcade instrument in Gradius III, through the songs they share (gme-cq9.18).

The SNES songs are ports of the arcade's in the same key, with samples instead of FM. Runs of notes with the same intervals and rhythm, whole octaves
apart, show where a passage of one song is in the other. With the songs lined up like that, this compares the voices: where most of 8 notes of an arcade
voice are in one SNES voice at the same time, whole octaves apart, each of the 8 votes for the SNES sample that plays it.

Usage: python tools/gradius3_ports.py ARCADE_FOLDER SNES_FOLDER [--songs] [--map] [--pair 97=0A ...]
  The folders are arcade/gradius3 and snes/gradius3, with the mid/ of their extractors, and the txt/ of the SNES one.
  A line gives the instrument and its notes, all and matched, then for each SNES sample its share of the matched ones, the General MIDI program that
  g3mus.pl has for it (0 is not named), how many semitones the SNES file is above the arcade file, and the songs.
  --songs lists each song's best partner and the share of its notes that match. --map prints %portpatch and
  %portsample for g3arcmus.pl instead: the instruments with one clear SNES sample. --pair adds or replaces a partner.
"""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from functools import partial
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vgmtrans_compare import midi_events  # noqa: E402

RUN = 6  # Notes in a run
WINDOW = 8  # Notes that are compared at a time
ENOUGH = 0.7  # Of them, and of the SNES voice's notes in the same time
PLACES = 60  # Ways to line up two songs that are tried
FAR = 24  # Semitones. A bass can double a tune three octaves up by chance
CLEAR = 0.6, 40  # Share of the matched notes, and how many, for --map
PARTNER = 0.2  # Share of a song's notes that a partner has, and twice that of any other song

LINE = re.compile(r"^\s+[0-9A-F]{4}: ((?:[0-9A-F]{2} )+) *(Note|Perc|Set patch)")


def tracks(path: Path) -> dict:
    """Track name -> notes (start, key, instrument named by a text event), in order. Drums are left out."""
    names, found, texts, tracked = {}, defaultdict(list), {}, defaultdict(list)
    for track, time, status, data in midi_events(path):
        tracked[track].append((time, status, data))
    for track, events in tracked.items():
        # At the same time, the text comes before the note
        for time, status, data in sorted(events, key=lambda e: (e[0], e[1] >> 4 == 9)):
            if status == 0xFF and data[0] == 3:
                names[track] = data[2:].decode("latin-1")
            elif status == 0xFF and data[0] == 1:
                texts[track] = data[2:].decode("latin-1")
            elif status >> 4 == 9 and data[1] and status & 15 != 9:
                found[track].append((time, data[0], texts.get(track)))
    return {names[track]: notes for track, notes in found.items()}


def snes_tracks(folder: Path, path: Path) -> dict:
    """The same for an SNES song, with the sample numbers from its listing."""
    samples, voice, current = defaultdict(list), None, 0
    for line in next((folder / "txt").glob(path.name[:2] + " - *")).read_text(encoding="latin-1").splitlines():
        if line.startswith("    Voice "):
            voice, current = "Voice " + line.split()[1].rstrip(":"), 0
        elif match := LINE.match(line):
            if match[2] == "Set patch":
                current = int(match[1].split()[1], 16)
            elif match[2] == "Note":
                samples[voice].append(current)
    result = {}
    for name, notes in tracks(path).items():
        if len(notes) != len(samples[name]):
            raise RuntimeError(f"{path.name} {name}: {len(notes)} notes, {len(samples[name])} in the listing")
        result[name] = [(start, key, sample) for (start, key, _), sample in zip(notes, samples[name])]
    return result


def shapes(notes: list):
    """(shape, first note) of each run: intervals, and the times between notes next to the first of them."""
    for i in range(len(notes) - RUN + 1):
        part = notes[i:i + RUN]
        gaps = [b[0] - a[0] for a, b in zip(part, part[1:])]
        if len({note[1] for note in part}) >= 3 and min(gaps) > 0:
            yield (tuple(note[1] - part[0][1] for note in part), tuple(round(8 * gap / gaps[0]) for gap in gaps)), i


def places(arcade: dict, snes: dict) -> list:
    """The likeliest (rate, offset) that turn arcade ticks into SNES ticks."""
    where = defaultdict(list)
    for notes in snes.values():
        for shape, i in shapes(notes):
            where[shape].append((notes, i))
    found = Counter()
    for notes in arcade.values():
        for shape, i in shapes(notes):
            for others, j in where.get(shape, ()):
                if (others[j][1] - notes[i][1]) % 12 == 0:
                    rate = (others[j + RUN - 1][0] - others[j][0]) / (notes[i + RUN - 1][0] - notes[i][0])
                    found[round(rate * 48) / 48, round(others[j][0] - rate * notes[i][0])] += 1
    return [place for place, count in found.most_common(PLACES) if count > 1]


def match(arcade: dict, snes: dict) -> dict:
    """(voice, index) of an arcade note -> (quality, SNES sample, semitones up) of the best passage that has it."""
    best = {}
    for rate, offset in places(arcade, snes):
        for voice, notes in arcade.items():
            for others in snes.values():
                starts = [note[0] for note in others]
                partner = []
                for start, key, _ in notes:
                    at = rate * start + offset
                    near = range(bisect_left(starts, at - 1), bisect_left(starts, at + 1.01))
                    partner.append(next((j for j in near if (others[j][1] - key) % 12 == 0 and abs(others[j][1] - key) <= FAR), None))
                for i in range(len(notes) - WINDOW + 1):
                    inside = partner[i:i + WINDOW]
                    ups = Counter(others[j][1] - notes[i + k][1] for k, j in enumerate(inside) if j is not None)
                    if not ups:
                        continue
                    up, count = ups.most_common(1)[0]
                    if count < ENOUGH * WINDOW:
                        continue
                    theirs = bisect_left(starts, rate * notes[i + WINDOW - 1][0] + offset + 1.01) - bisect_left(starts, rate * notes[i][0] + offset - 1)
                    quality = count / max(WINDOW, theirs)
                    if quality < ENOUGH:
                        continue
                    for k, j in enumerate(inside):
                        if j is not None and others[j][1] - notes[i + k][1] == up and quality > best.get((voice, i + k), (0,))[0]:
                            best[voice, i + k] = quality, others[j][2], up
    return best


def partners(arcade: dict, snes: dict[str, dict]) -> dict[str, dict]:
    return {title: match(arcade, voices) for title, voices in snes.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("arcade", type=Path)
    parser.add_argument("snes", type=Path)
    parser.add_argument("--songs", action="store_true")
    parser.add_argument("--map", action="store_true")
    parser.add_argument("--pair", nargs="*", default=[], help="ARCADE=SNES, hexadecimal")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    script = (args.snes / "g3mus.pl").read_text(encoding="latin-1")
    programs = [int(n) for n in re.findall(r"-?\d+", re.sub(r"#.*", "", re.search(r"@patchmap = \((.*?)\);", script, re.S)[1]))]
    arcade = {path.stem: tracks(path) for path in sorted((args.arcade / "mid").glob("*.mid"))}
    snes = {path.stem: snes_tracks(args.snes, path) for path in sorted((args.snes / "mid").glob("*.mid"))}
    given = dict(pair.upper().split("=") for pair in args.pair)

    votes, counts = defaultdict(lambda: defaultdict(Counter)), Counter()  # Instrument -> (sample, semitones up) -> songs
    with ProcessPoolExecutor(args.jobs) as pool:
        for (title, voices), results in zip(arcade.items(), pool.map(partial(partners, snes=snes), arcade.values())):
            total = sum(map(len, voices.values())) or 1
            counts.update(patch for notes in voices.values() for _, _, patch in notes)
            order = sorted(results, key=lambda other: -len(results[other]))
            partner = next((other for other in order if other[:2] == given.get(title[:2])), order[0])
            if args.songs:
                print(f"{title}: " + ", ".join(f"{other} {len(results[other]) / total:.0%}" for other in order[:3]))
            # A passage that many songs share doesn't make a partner. Two SNES songs are the same
            clear = all(len(results[partner]) >= 2 * len(found) for found in results.values() if found != results[partner])
            if title[:2] in given or clear and len(results[partner]) >= PARTNER * total:
                for (voice, i), (_, sample, up) in results[partner].items():
                    votes[voices[voice][i][2]][sample, up][title[:2]] += 1
    if args.map:
        for kind, name in ("Patch", "portpatch"), ("Sample", "portsample"):
            print(f"%{name} = (")
            for patch in sorted(p for p in counts if p and p.startswith(kind)):
                samples = Counter()
                for (sample, _), songs in votes[patch].items():
                    samples[sample] += songs.total()
                if samples:
                    sample, count = samples.most_common(1)[0]
                    if count >= CLEAR[0] * samples.total() and count >= CLEAR[1]:
                        print(f"  0x{patch.split()[1]} => 0x{sample:02x},  # {count} of {samples.total()} notes")
            print("    );")
        return
    for patch, count in counts.most_common():
        found = votes[patch]
        matched = sum(songs.total() for songs in found.values())
        parts = [f"{sample:02X} {songs.total() / matched:.0%} (GM {programs[sample]}, {up:+d}; {' '.join(sorted(songs))})"
                 for (sample, up), songs in sorted(found.items(), key=lambda item: -item[1].total()) if songs.total() >= 0.05 * matched]
        print(f"{patch}: {count} notes, {matched} matched: {', '.join(parts) or '-'}")


if __name__ == "__main__":
    main()
