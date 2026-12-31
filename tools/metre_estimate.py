#!/usr/bin/env python3
"""Estimate the metre and pickup of songs whose data has none (gme-9rr.53).

Each bar length (3/4, 7/8, 4/4, 5/4) with each possible first barline is scored by how well notes and rhythm repeat after
that many beats, what falls on the barlines (long notes, new harmony, bass, drums, many notes) and where the song loops.
The weights come from the PSX songs, which state their metre. 3/4 also stands for 6/8, and 4/4 for 2/4.

Usage: python tools/metre_estimate.py FOLDER [--all]
       python tools/metre_estimate.py --fit FOLDER ...
  FOLDER has the .events files of extracted songs (the mid folder that extract_akao.py writes), or MIDI files with the
  markers loopStart and loopEnd (as for midi_scores.py) if there are none. Without --all, only songs
  in which the estimate isn't a plain 4/4, or is less than 90% sure, are listed. "4/4 pickup 1/4" is a time_signature and
  pickup for the YAML file. Percentages are the model's own; see docs/metre-estimate.md for how often they are right.
  --fit computes new WEIGHTS from songs that state their metre, one folder per game, and tests each game with the weights
  of the others.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
import math
from pathlib import Path

from midi_scores import read_midi

STEP = 12  # Ticks: a 32nd note
METRES = {24: "3/4", 28: "7/8", 32: "4/4", 40: "5/4"}  # Bar length in steps
ACCENTS = ("bass", "long", "many", "drums", "harmony")
DRUMS = {35: 1, 36: 1, 49: 4, 57: 4, 55: 3, 52: 3}  # Kick drums and crash cymbals mark bars
MIN_NOTES = 80
# From 363 songs of FF7, FF8, FF9, Chrono Cross and Vagrant Story (--fit)
WEIGHTS = {"notes": .99, "rhythm": .78, "two bars": 1.64, "bass": 0, "long": 1.48, "many": .63, "drums": .06, "harmony": 1.98,
           "loop length": .76, "loop start": 2.17, "pickup": -2.29, "eighth": -1.34, "3/4": -1.6, "7/8": -1.93, "5/4": -2.5}


def read_song(path: Path) -> tuple[list, list, tuple | None] | None:
    """Notes as (start, length, pitch, is drum, voice), metres as (start, beats, beat type), and (intro, loop), in steps."""
    if path.suffix == ".mid":
        voices, intro, loop, _ = read_midi(path)
        song = {"tracks": voices, "loop": (intro, loop)}
    else:
        song = json.loads(path.read_text(encoding="utf-8"))
    notes, metres = [], {}
    for track in song["tracks"]:
        for e in track["events"]:
            start = round(e["time"] / STEP)
            if e["type"] == "note":
                notes.append((start, max(1, round(e["written_duration"] / STEP)), e["note"], e["percussion"], track["voice_num"]))
            elif e["type"] == "time_signature":
                metres[start] = (e["beats"], e["beat_type"])
    changes = []
    for start, metre in sorted(metres.items()):
        if not changes or changes[-1][1:] != metre:
            changes.append((start, *metre))
    intro, loop = song["loop"]
    return (notes, changes, (intro / STEP, loop / STEP) if loop else None) if len(notes) >= MIN_NOTES else None


def accents(notes: list, end: int) -> dict[str, list[float]]:
    """How strongly each step is marked, by kind of accent."""
    result = {kind: [0.0] * (end + 1) for kind in ACCENTS}
    pitches = defaultdict(list)
    chroma = [[0] * 12 for _ in range(end + 1)]
    for start, length, pitch, drum, voice in notes:
        if drum:
            result["drums"][start] += DRUMS.get(pitch, 0)
            continue
        pitches[voice].append(pitch)
        result["long"][start] += min(length, 32) / 8
        result["many"][start] += 1
        for step in range(start, min(end, start + min(length, 64))):
            chroma[step][pitch % 12] += 1
    busy = [v for v, p in pitches.items() if len(p) * len(pitches) >= .3 * sum(map(len, pitches.values()))]
    if busy:
        bass = min(busy, key=lambda v: sum(pitches[v]) / len(pitches[v]))
        for start, length, _, drum, voice in notes:
            if voice == bass and not drum:
                result["bass"][start] += min(length, 32) / 8 + .5
    sums = [[0] * 12]
    for step in chroma:
        sums.append([a + b for a, b in zip(sums[-1], step)])
    for step in range(0, end, 2):  # The quarter before against the quarter after
        before = [a - b for a, b in zip(sums[step], sums[max(0, step - 8)])]
        after = [a - b for a, b in zip(sums[min(end, step + 8)], sums[step])]
        size = math.hypot(*before) * math.hypot(*after)
        if size:
            result["harmony"][step] = 1 - sum(a * b for a, b in zip(before, after)) / size
    return result


def repetition(onsets: dict[int, Counter], bar: int, end: int) -> float:
    """Share of the onsets that come again one bar and two bars later."""
    same = total = 0
    for start, now in onsets.items():
        for later in (start + bar, start + 2 * bar):
            if later < end:
                total += now.total()
                same += (now & onsets[later]).total() if later in onsets else 0
    return same / total if total else 0


def candidates(notes: list, loop: tuple | None) -> list[tuple[tuple[int, int], dict[str, float]]]:
    """Every (bar, pickup) in steps, with its features."""
    end = max(start + length for start, length, *_ in notes)
    exact, rhythm = defaultdict(Counter), defaultdict(Counter)
    for start, _, pitch, _, voice in notes:
        exact[start][voice, pitch] += 1
        rhythm[start][voice] = 1
    repeats = {"notes": {b: repetition(exact, b, end) for b in METRES}, "rhythm": {b: repetition(rhythm, b, end) for b in METRES},
               "two bars": {b: repetition(exact, 2 * b, end) for b in METRES}}
    marks = accents(notes, end)
    mean = {kind: sum(a[:end:4]) / len(a[:end:4]) for kind, a in marks.items()}

    def whole(steps: float, bar: int) -> bool:
        return abs(steps - round(steps / bar) * bar) < .75

    result = []
    for bar in METRES:
        for pickup in range(0, bar, 4):
            features = {name: 5 * (r[bar] - sum(r.values()) / len(r)) for name, r in repeats.items()}
            for kind, a in marks.items():
                on_bar = a[pickup:end:bar]
                features[kind] = math.log(.25 + min(4, sum(on_bar) / len(on_bar) / mean[kind] if on_bar and mean[kind] else 0))
            features["loop length"] = float(bool(loop) and whole(loop[1], bar))
            features["loop start"] = float(bool(loop) and whole(loop[0] - pickup, bar))
            features["pickup"] = float(pickup > 0)
            features["eighth"] = float(pickup % 8 == 4)
            features.update({name: float(bar == b) for b, name in METRES.items() if name != "4/4"})
            result.append(((bar, pickup), features))
    return result


def probabilities(weights: dict[str, float], options: list) -> list[float]:
    scores = [sum(weights[name] * value for name, value in features.items()) for _, features in options]
    powers = [math.exp(s - max(scores)) for s in scores]
    return [p / sum(powers) for p in powers]


def stated(changes: list, notes: list) -> tuple[int, int] | None:
    """The (bar, pickup) that the song data gives, if it has one metre for most of the song."""
    def length(change) -> int:
        bar = change[1] * 32 // change[2]
        return 24 if bar in (12, 48) else bar

    if not changes:
        return None
    main, pickup = changes[0], 0
    if len(changes) > 1:
        main, pickup = changes[1], changes[1][0]
        if len(changes) > 2 and changes[2][0] <= .6 * max(n[0] for n in notes):
            return None
    bar = length(main)
    return (bar, pickup) if bar in METRES and pickup < bar and pickup % 4 == 0 else None


def fit(songs: list, skip: str | None = None) -> dict[str, float]:
    """Weights that make the stated metres most likely (gradient descent; every game counts by the root of its songs)."""
    songs = [s for s in songs if s[0] != skip]
    count = Counter(s[0] for s in songs)
    total = sum(math.sqrt(n) for n in count.values())
    names = list(songs[0][3][0][1])
    weights, mean, square = (dict.fromkeys(names, 0.0) for _ in range(3))
    for turn in range(1, 221):
        gradient = {name: 1.5 * weights[name] / len(songs) for name in names}
        for game, _, truth, options in songs:
            for p, (key, features) in zip(probabilities(weights, options), options):
                error = (p - (key == truth)) / math.sqrt(count[game]) / total
                if abs(error) > 1e-6:
                    for name, value in features.items():
                        gradient[name] += error * value
        for name, g in gradient.items():
            mean[name] = .9 * mean[name] + .1 * g
            square[name] = .99 * square[name] + .01 * g * g
            weights[name] -= .08 * mean[name] / (1 - .9 ** turn) / (math.sqrt(square[name] / (1 - .99 ** turn)) + 1e-8)
    return weights


def analyze(path: Path) -> tuple | None:
    song = read_song(path)
    if not song:
        return None
    notes, changes, loop = song
    return path.parents[1].name, path.stem, stated(changes, notes), candidates(notes, loop)


def name_of(key: tuple[int, int]) -> str:
    bar, pickup = key
    unit = 8 if pickup % 8 else 4
    return METRES[bar] + (f" pickup {pickup * unit // 32}/{unit}" if pickup else "")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--all", action="store_true", help="also list songs that are clearly in 4/4 without a pickup")
    parser.add_argument("--fit", action="store_true", help="compute new weights from songs that state their metre")
    args = parser.parse_args()
    files = [f for folder in args.folders for f in sorted(folder.resolve().glob("*.events")) or sorted(folder.resolve().glob("*.mid"))]
    with ProcessPoolExecutor(4) as pool:
        songs = [s for s in pool.map(analyze, files, chunksize=8) if s]
        if args.fit:
            songs = [s for s in songs if s[2]]
            games = sorted({s[0] for s in songs})
            *tests, weights = pool.map(fit, [songs] * (len(games) + 1), [*games, None])
            by_game, results = dict(zip(games, tests)), Counter()
            for game, name, truth, options in songs:
                chance = probabilities(by_game[game], options)
                p, (key, _) = max(zip(chance, options), key=lambda x: x[0])
                results[int(p * 10) / 10, key == truth] += 1
                if key != truth:
                    print(f"{game} {name}: stated {name_of(truth)}, estimated {name_of(key)} ({p:.0%})")
            print(f"{len(songs)} songs that state their metre, each estimated with the weights of the other games:")
            for level in sorted({level for level, _ in results}):
                print(f"  {level:.0%} sure or more: {results[level, True]} right, {results[level, False]} wrong")
            print("WEIGHTS =", {name: round(w, 2) for name, w in weights.items()})
            return
    for game, name, _, options in songs:
        best = sorted(zip(probabilities(WEIGHTS, options), options), key=lambda x: -x[0])[:3]
        if args.all or best[0][0] < .9 or best[0][1][0] != (32, 0):
            print(f"{game} {name}: " + ", ".join(f"{name_of(key)} {p:.0%}" for p, (key, _) in best if p >= .05))


if __name__ == "__main__":
    main()
