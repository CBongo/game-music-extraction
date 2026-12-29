#!/usr/bin/env python3
"""Make a page for naming the instruments of Gradius III (arcade) by ear, with the game's own sound (gme-cq9.17).

For each FM patch and pitched PCM sample in the given songs, it finds a busy passage there and records it in MAME: the longest note, the voice
alone, and the whole band. If a patch has only short notes there, a held note at its median pitch takes the place of the longest one. The page saves the choices as gradius3arc_labels.json, if PAGE is
instruments_gradius3arc.html: patch (6b) or start of the sample (07fda) -> General MIDI
program (0-127), and a comment. Instruments that g3arcmus.pl already names are left out. Those
that it gets from the SNES version (%portpatch) have that as a hint.

Before that, it holds a note with each FM patch alone and measures its octave: a patch can sound higher or lower than the note's key code,
because each of its operators multiplies the frequency. The page and the printed list give the measured shift.

Usage: python tools/gradius3_instrument_page.py MAME ROM_FOLDER PAGE --songs 81 8b ... [--jobs 8] [--octaves]
  ROM_FOLDER holds gradius3.zip for MAME. The songs come in the order of the page. --octaves only measures, at middle C, for all patches in the game.
  The page holds game audio, so keep it in an ignored folder such as akao/mid/review.
"""
import argparse
from array import array
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import html
import math
import os
from pathlib import Path
import re
from statistics import median_low
import sys
import tempfile
import wave
import zipfile

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "akao")]
from gradius3_driver_check import RATE, SAMPLE_KEYS, SCRIPT, STEPS, play, read_log  # noqa: E402
from format_base import GM_INSTRUMENTS  # noqa: E402
from snes_instrument_page import NAMES, NOTE, OPTIONS, PAGE, PASSAGE, clip  # noqa: E402

LONGEST = 90.0  # Seconds of each song to look at
PATCHES = 0x27CD  # Table of the FM patches
MIDDLE_C = 60
SHORT = 0.5  # Seconds. A shorter note is hard to name
PARTIALS = 24  # To look at when measuring an octave, in halves of the written pitch


def read_sound(path: Path) -> array:
    with wave.open(str(path)) as sound:
        data, channels = array("h", sound.readframes(sound.getnframes())), sound.getnchannels()
        return array("h", (sum(data[i:i + channels]) // channels for i in range(0, len(data) - channels + 1, channels)))


def label(voice: int, number: int) -> str:
    return f"{number:02x}" if voice < 8 else f"{number:05x}"


def octave_shift(sound: array, start: float, key: int) -> tuple[int | None, list[float]]:
    """Octaves from the written key to the sound, or None if it is not a series of harmonics, and the strongest multiples of the pitch."""
    part = sound[int(start * RATE):int((start + 0.5) * RATE)]
    size = len(part)
    window = [v * (0.5 - 0.5 * math.cos(2 * math.pi * i / size)) for i, v in enumerate(part)]
    pitch = 440 * 2 ** ((key - 69) / 12)

    def power(frequency: float) -> float:
        """Of the band around a frequency, with Goertzel's algorithm."""
        total = 0.0
        for off in (-3, 0, 3):
            c, a, b = 2 * math.cos(2 * math.pi * (frequency + off) / RATE), 0.0, 0.0
            for v in window:
                a, b = v + c * a - b, a
            total += a * a + b * b - c * a * b
        return total
    powers = {n: power(pitch * n / 2) for n in range(1, PARTIALS + 1) if pitch * n < RATE - 100}
    total = sum(powers.values())
    # The chip's tuning is within a few Hz of the written pitch. Little energy at the multiples: noise, or a bell
    share = total / (1.5 * size * sum(v * v for v in window) / 3 or 1)
    strongest = [n / 2 for n, p in sorted(powers.items(), key=lambda item: -item[1])[:3] if p > total / 20]
    if share < 0.3:
        return None, strongest
    step = math.gcd(*(n for n, p in powers.items() if p > total / 50))
    return round(math.log2(step / 2)), strongest


def measure_octaves(keys: dict[int, int], rom: bytes, arguments: tuple, folder: Path, jobs: int) -> dict[int, tuple]:
    """Patch -> octave_shift() of a held note, and its sound. The keys are MIDI keys of the patches."""
    lengths = rom[0x1839:0x1839 + 14]
    long = max(range(1, 14), key=lambda n: lengths[n])
    patches = list(keys)

    def held(patch: int) -> str:
        octave, note = divmod(keys[patch] - 12, 12)  # The driver's note 1 of octave 0 is MIDI key 12
        return f"e2{patch:02x}{octave:02x}{long:x}{note + 1:x}{long:x}0"

    def work(number: int) -> dict:
        group = patches[number::jobs]
        data = "e140e310" + "".join(map(held, group))
        sound, log = folder / f"octaves{number}.wav", folder / f"octaves{number}.txt"
        play(*arguments, [(0x87, len(group) * 2 * lengths[long] * 0.0165 + 1)], log, sound, GME_G3_DATA=f"0:{data}")
        heard = read_sound(sound)
        notes = [event for event in read_log(log)[0x87][0] if event[1] == "note"]
        if [event[5] for event in notes] != group:
            raise RuntimeError(f"expected patches {group}, played {[event[5] for event in notes]}")
        if any(round(event[3] / 64) + 13 != keys[event[5]] for event in notes):
            raise RuntimeError("the driver played other keys")
        return {event[5]: (*octave_shift(heard, event[6] / 1000 + 0.05, keys[event[5]]),
                           heard[int(event[6] / 1000 * RATE):int((event[6] / 1000 + lengths[long] * 0.016) * RATE)]) for event in notes}
    with ThreadPoolExecutor(jobs) as pool:
        return {patch: result for part in pool.map(work, range(min(jobs, len(patches)))) for patch, result in part.items()}


def find_passages(songs: dict[int, dict], wanted) -> dict:
    """Instrument -> the best passage as (score, song, voice, index of the notes in the voice, clock of the start), in the order of the songs."""
    best = {}
    for song, voices in songs.items():
        origin = min(events[0][6] for events in voices.values() if events)
        for voice, events in voices.items():
            notes = [event for event in events if event[1] in ("note", "drum")]
            for i, first in enumerate(notes):
                if first[1] == "drum" or not wanted((voice > 7, first[5])):
                    continue
                inside = [(i + j, note) for j, note in enumerate(notes[i:i + 100]) if note[6] < first[6] + 1000 * PASSAGE]
                mine = [j for j, note in inside if note[1] == "note" and note[5] == first[5]]
                # Several notes, no other instruments in between, and early, because MAME has to play the song up to there
                score = min(len(mine), 8) / 8 + len(mine) / len(inside) - (first[6] - origin) / 200_000
                key = voice > 7, first[5]
                if key not in best or best[key][1] == song and score > best[key][0]:
                    best[key] = (score, song, voice, mine, first[6])
    return best


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mame", type=Path)
    parser.add_argument("roms", type=Path)
    parser.add_argument("page", type=Path)
    parser.add_argument("--songs", nargs="*", default=[], type=lambda s: int(s, 16), help="hexadecimal")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--octaves", action="store_true")
    args = parser.parse_args()
    if not args.songs and not args.octaves:
        parser.error("--songs is needed for a page")
    with zipfile.ZipFile(args.roms / "gradius3.zip") as archive:
        rom = archive.read("945_r05.d9")
    script = (SCRIPT.parent / "g3arcmus.pl").read_text(encoding="utf-8")
    named = {(kind == "sample", int(n, 16)) for kind in ("patch", "sample")
             for n in re.findall(r"^\s*0x(\w+) => \d+", re.search(rf"^%{kind}map = \((.*?)^ *\);", script, re.S | re.M)[1], re.M)}
    titles = {0x80 + n: title for n, title in enumerate(re.findall(r'"([^"]+)"', re.search(r"@songtitles = \((.*?)\);", script, re.S)[1]))}
    hints = {(kind == "sample", int(n, 16)): int(sample, 16) for kind in ("patch", "sample")
             for n, sample in re.findall(r"0x(\w+) => 0x(\w+)", re.search(rf"%port{kind} = \((.*?)\);", script, re.S)[1])}
    snes_names = {int(n, 16): GM_INSTRUMENTS[int(gm)] for n, gm in re.findall(r"0x(\w+) => (\d+)", re.search(r"%snes_gm = \((.*?)\);", script, re.S)[1])}
    steps = [int.from_bytes(rom[at:at + 2], "little") for at in range(STEPS, STEPS + 2 * 97, 2)]
    machine = args.mame, args.roms

    with tempfile.TemporaryDirectory(prefix="gme-") as name, ThreadPoolExecutor(args.jobs) as pool:
        folder = Path(name)

        def record(song: int, voices: str, seconds: float) -> tuple[array | None, dict]:
            sound, log = folder / f"{song:02x}-{voices}.wav", folder / f"{song:02x}-{voices}.txt"
            play(*machine, [(song, seconds)], log, sound if voices else None, **({"GME_G3_VOICES": voices} if voices else {}))
            return read_sound(sound) if voices else None, read_log(log)[song]

        if args.octaves:
            keys = {n: MIDDLE_C for n in range(256) if PATCHES < int.from_bytes(rom[PATCHES + 2 * n:PATCHES + 2 * n + 2], "little") < 0x3A44}
        else:
            logs = dict(zip(args.songs, (events for _, events in pool.map(lambda song: record(song, "", LONGEST), args.songs))))
            passages = find_passages(logs, lambda key: key not in named)
            played = defaultdict(list)
            for voices in logs.values():
                for voice, events in voices.items():
                    for event in events:
                        if event[1] == "note" and voice < 8:
                            played[event[5]].append(round(event[3] / 64) + 13)
            keys = {number: median_low(played[number]) for pcm, number in passages if not pcm}
        shifts = measure_octaves(keys, rom, machine, folder, args.jobs)
        for patch, (shift, strongest, _) in shifts.items():
            print(f"patch {patch:02x}: {'no clear pitch' if shift is None else f'{shift:+d} octaves'}, strongest multiples {strongest}")
        if args.octaves:
            return

        # One recording of each song with the whole band, and one per voice that is heard alone
        needed = defaultdict(float)
        for _, song, voice, _, start in passages.values():
            origin = min(events[0][6] for events in logs[song].values() if events)
            for voices in str(voice), "0123456789":
                needed[song, voices] = max(needed[song, voices], (start - origin) / 1000 + PASSAGE + 1)
        order = sorted(needed, key=lambda item: -needed[item])
        recordings = dict(zip(order, pool.map(lambda item: record(*item, needed[item]), order)))

    rows = []
    for (pcm, number), (_, song, voice, mine, _) in passages.items():
        clips = []
        for voices in str(voice), "0123456789":
            sound, events = recordings[song, voices]
            starts = [event[6] / 1000 for event in events[voice] if event[1] in ("note", "drum")]
            if len(voices) == 1:
                stops = [event[6] / 1000 for event in events[voice] if event[1] != "level"] + [starts[mine[0]] + PASSAGE]
                ends = {i: min(min(t for t in stops if t > starts[i]) + 0.15, starts[i + 1] if i + 1 < len(starts) else 1e9, starts[i] + NOTE)
                        for i in mine if i < len(starts)}
                longest = max(ends, key=lambda i: ends[i] - starts[i])
                length = ends[longest] - starts[longest]
                held = shifts[number][2] if not pcm and length < SHORT else None
                clips.append(clip(RATE, held, 0, len(held) / RATE) if held else clip(RATE, sound, starts[longest], length))
            clips.append(clip(RATE, sound, starts[mine[0]], PASSAGE))
        songs, sounding = Counter(), []
        shift = 0 if pcm else shifts[number][0] or 0
        for other, voices in logs.items():
            for v, events in voices.items():
                for event in events:
                    if event[1] == "note" and (v > 7, event[5]) == (pcm, number):
                        songs[other] += 1
                        sounding.append(min(range(len(steps)), key=lambda n: abs(steps[n] - event[3])) + SAMPLE_KEYS.get(number, -25) if pcm
                                    else round(event[3] / 64) + 13 + 12 * shift)
        span = " to ".join(dict.fromkeys(f"{NAMES[k % 12]}{k // 12 - 1}" for k in (min(sounding), max(sounding))))
        used = ", ".join(f"{titles[s]} ({n})" for s, n in songs.items())
        hint = ""
        if (snes := hints.get((pcm, number))) is not None:
            hint = f" The SNES version plays it with its sample {snes:02X}: {snes_names.get(snes, 'not named yet')}."
        kind, text = "Sample" if pcm else "Patch", label(voice, number)
        rows.append(f'<section data-sample="{text}"><h2>{kind} {text}</h2><p>{songs.total()} notes, {span}. In {html.escape(used)}.{hint}</p>'
                    f'<p><b>{"Held note" if held else "One note"}</b> {clips[0]}</p><p><b>Alone</b> {clips[1]}</p><p><b>With the band</b> {clips[2]} '
                    f'{html.escape(titles[song])}</p><p><select>{OPTIONS}</select> <input placeholder="Comment, if any"></p></section>')
        print(f"{kind} {text}: {len(mine)} notes in song {song:02x} voice {voice}; {songs.total()} in all, {span}")
    args.page.write_text(PAGE.format(game=args.page.stem.removeprefix("instruments_"), rows="\n".join(rows)), encoding="utf-8")
    print(f"{len(rows)} instruments in {args.page}, {os.path.getsize(args.page) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
