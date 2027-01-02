#!/usr/bin/env python3
"""Write scores (MusicXML) from the MIDI files of the NES extractors (gme-9rr.55), psx/lod (gme-55b.7) and ps2/ffx (gme-55b.15).

One staff per voice of the sound chip or track of the file, and one for the drums. The files have full note lengths, levels, tempo and drums, and the markers
loopStart and loopEnd where the game repeats the song. Metres and keys are in the scores.yaml next to the folder, such as nes/scores.yaml; a metre in the MIDI file counts too.

Usage: python tools/midi_scores.py FOLDER [SONG ...] [--output FOLDER]
  FOLDER is a game's folder, such as nes/smb; run its extractor first. SONG is the start of a file name, such as 09.
  OUTPUT is FOLDER/xml if not given.
"""
import argparse
from bisect import bisect_left, bisect_right
from collections import defaultdict
from pathlib import Path
import re
from statistics import median_low
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from follow_beat import OVERLAP, follow_beat  # noqa: E402
from nspc_scores import QUARTER, SHIFT, MusicXmlGenerator, write  # noqa: E402
from vgmtrans_compare import midi_events  # noqa: E402

LEAD = 80  # GM program of the voices without one: a square wave
FULL = 127  # Volume of a channel that has none
EARLY = 3  # Ticks by which a note may pass its written end and not be longer
STRUM = 5  # Most ticks from string to string of a strummed chord
STEADY = 8  # Fewest starts of a voice to judge whether it is always late
SHORT = QUARTER // 16  # Shorter notes are plucks that ring on after they are let go. They are written as 16ths, or up to the next note


def read_midi(path: Path, bar: float | None = None, double: bool = False, slides: bool = False) -> tuple[list, int, int, list[tuple[int, int, int]]]:
    """Voices with events in ticks of the score writer, intro, loop (0 if none), and the metres of the file as (time, beats, beat type).

    The voices and metres have the loop twice, as in AKAO songs. BAR is the length of a bar in quarter notes, for songs that were played freely.
    They get the rhythm that follow_beat() finds. DOUBLE writes all notes twice as long, at twice the tempo.
    SLIDES takes pitch bends at the end of a note as slides.
    """
    division = int.from_bytes(path.read_bytes()[12:14], "big") // (2 if double else 1)

    def scaled(tick: float) -> int:
        return round(tick * QUARTER / division)

    def level(track: int) -> float:
        return volumes.get(track, FULL) * expressions.get(track, FULL) / FULL

    names, programs, volumes, expressions, markers, metres, tempos, texts = {}, {}, {}, {}, {}, {}, {}, []
    sounding, notes, end = defaultdict(list), [], 0
    bends, widths = defaultdict(list), {}  # Of each track: (time, semitones), and the range in semitones
    pedals = defaultdict(list)  # Times at which each track's pedal goes down and up in turn
    # Of songs that were played freely: fermatas, rolled chords, grace notes, and until when the pedal holds the notes that end at a time
    held, rolled, graces, pedalled = set(), set(), {}, {}
    for track, time, status, data in midi_events(path):
        kind = status >> 4
        if status == 0xFF and data[0] == 3:
            names[track] = data[2:].decode("latin-1")
        elif status == 0xFF and data[0] == 1:
            texts.append({"type": "text", "time": scaled(time), "text": data[2:].decode("latin-1")})
        elif status == 0xFF and data[0] == 6:
            markers[data[2:].decode("latin-1")] = time
        elif status == 0xFF and data[0] == 0x51:
            tempos[time] = 6e7 / int.from_bytes(data[2:5], "big") * (2 if double else 1)
        elif status == 0xFF and data[0] == 0x58:
            metres[time] = (data[2], 1 << data[3])
        elif kind == 12:
            programs[track] = data[0]
        elif kind == 11 and data[0] == 7:
            volumes[track] = data[1]
        elif kind == 11 and data[0] == 11:
            expressions[track] = data[1]
        elif kind == 11 and data[0] == 64:
            if (data[1] >= 64) != len(pedals[track]) % 2:
                pedals[track].append(time)
        elif kind == 11 and data[0] == 6:
            widths[track] = data[1]
        elif kind == 14:
            bends[track].append((time, ((data[0] | data[1] << 7) - 8192) / 8192 * widths.get(track, 2)))
        elif kind == 9 and data[1]:
            sounding[track, status & 15, data[0]].append((time, data[1], level(track), programs.get(track, LEAD)))
        elif kind in (8, 9) and sounding[track, status & 15, data[0]]:
            start, velocity, volume, program = sounding[track, status & 15, data[0]].pop(0)
            levels = tuple(max(1, round(velocity * v / FULL)) for v in (volume, level(track)))
            notes.append((track, status & 15, start, time, data[0], levels, program))
            end = max(end, time)

    first, stop = markers.get("loopStart"), markers.get("loopEnd")
    if bar and notes:
        loop = None if stop is None else (first / division, stop / division)
        lifts = [time / division for times in pedals.values() for time in times[1::2]]
        beats = follow_beat([n[2] / division for n in notes], bar, lifts, loop)

        def written(time: int) -> float:
            return beats.place(time / division) * division

        def written_end(note: tuple) -> float:
            times = pedals[note[0]]
            idx = bisect_right(times, note[3])
            lift = (times[idx] if idx < len(times) else end) / division if idx % 2 else None
            finish = beats.end(note[2] / division, note[3] / division, lift) * division
            if lift is not None:
                pedalled[note[0], finish] = round(beats.place(lift) * 2) / 2 * division
            return finish

        # Tempo changes after the last note say nothing to the player
        last = max(n[2] for n in notes)
        tempos = {written(time): bpm for time, bpm in tempos.items() if time <= last}
        final = tempos[max(tempos)] if tempos else 120
        tempos.update({place // bar * bar * division: final / pace for place, pace in beats.slowing()})
        held = {place * division for place in beats.held}
        placed, runs = [], defaultdict(list)
        for note in sorted(notes, key=lambda n: n[2]):
            target = beats.leads_to(note[2] / division)
            if target is None:
                placed.append((*note[:2], written(note[2]), written_end(note), *note[4:]))
            elif note[3] / division > target + OVERLAP:
                start = written(target * division)
                placed.append((*note[:2], start, max(written_end(note), start + division / 2), *note[4:]))
                rolled.add(start)
            else:
                runs[written(target * division)].append(note[4])
        # Grace notes belong to the highest note
        for start, run in runs.items():
            graces[start, max(n[4] for n in placed if n[2] == start)] = tuple(run)
        notes = placed
        if stop is not None:
            first, stop = written(first), written(stop)
            again = stop - first
            held |= {place + again for place in held if place >= first}
            rolled |= {place + again for place in rolled if place >= first}
            pedalled.update({(track, place + again): lift + again for (track, place), lift in pedalled.items() if place >= first})
            graces.update({(place + again, key): run for (place, key), run in graces.items() if place >= first})
        end = max(n[3] for n in notes)
        metres = {}
    if stop is not None and end < 2 * stop - first - division / 4:  # The file has the loop once
        length = stop - first
        notes = [(*n[:3], min(n[3], stop), *n[4:]) for n in notes if n[2] < stop]
        notes += [(*n[:2], n[2] + length, n[3] + length, *n[4:]) for n in notes if n[2] >= first]
        for moves in bends.values():
            moves += [(time + length, semitones) for time, semitones in moves if first <= time < stop]
        again = {time + length: bpm for time, bpm in tempos.items() if first < time < stop}
        opening = [bpm for time, bpm in sorted(tempos.items()) if time <= first][-1:]
        if len(tempos) > 1 and opening:
            tempos[stop] = opening[0]
        tempos.update(again)
        metres = repeat_metres(metres, first, stop, division)

    def slide(track: int, start: int, finish: int) -> int:
        """Semitones by which the pitch has slid away at the end of a note. A slide into the note stays a matter of sound."""
        inside = [semitones for time, semitones in bends[track] if start <= time < finish]
        return round(inside[-1]) if slides and inside else 0

    voices, starts = {}, defaultdict(list)
    for track, _, start, *_ in sorted(notes):
        starts[track].append(scaled(start))
    for track, channel, start, finish, key, levels, program in sorted(notes, key=lambda n: (n[0], n[2], n[4])):
        voice = voices.setdefault(track, {"voice_num": len(voices), "name": names.get(track), "events": []})
        duration = scaled(finish) - scaled(start)
        if duration < SHORT:
            following = starts[track][bisect_right(starts[track], scaled(start)):][:1]
            duration = max(duration, min([QUARTER // 4] + [time - scaled(start) for time in following]))
        number = re.search(r"(?:^Instrument |\()(\w\w)\)?$", names.get(track, ""))  # Of the instrument in the game
        voice["events"].append({"type": "note", "time": scaled(start), "duration": duration, "written_duration": duration, "note": key,
                                "velocity": levels[0], "levels": levels, "slurred": False, "percussion": channel == 9,
                                "program": None if channel == 9 else program, "instrument": number[1] if number else names.get(track, ""),
                                "named": not names.get(track, "").startswith("Instrument "), "fermata": start in held,
                                "strum": "up" if start in rolled else "", "graces": graces.get((start, key), ()), "slide": slide(track, start, finish),
                                "pedal": scaled(pedalled.get((track, finish), 0))})
    voices = list(voices.values())
    if voices:
        voices[0]["events"] += [{"type": "tempo", "time": scaled(time), "tempo": bpm} for time, bpm in sorted(tempos.items())] + texts
    signatures = [(scaled(time), *metre) for time, metre in sorted(metres.items())]
    return (voices, scaled(first), scaled(stop) - scaled(first), signatures) if stop is not None else (voices, 0, 0, signatures)


def align_strums(voices: list) -> None:
    """Let the notes of strummed chords start together, in place: three or more notes, one soon after the other, up or down in equal steps."""
    for voice in voices:
        notes = sorted((e for e in voice["events"] if e["type"] == "note" and not e["percussion"]), key=lambda e: (e["time"], e["note"]))
        chords: list[list] = []
        for note in notes:
            chord = chords[-1] if chords else []
            steps = {b["time"] - a["time"] for a, b in zip(chord, [*chord[1:], note])}
            rising = {b["note"] > a["note"] for a, b in zip(chord, [*chord[1:], note])}
            if chord and len(steps) == len(rising) == 1 and 0 < min(steps) <= STRUM and min(e["time"] + e["duration"] for e in chord) > note["time"]:
                chord.append(note)
            else:
                chords.append([note])
        for chord in chords:
            if len(chord) < 3:
                continue
            start, strum = median_low(e["time"] for e in chord), "up" if chord[0]["note"] < chord[-1]["note"] else "down"
            for note in chord:
                end = note["time"] + note["duration"]
                note.update(time=start, duration=end - start, written_duration=end - start, strum=strum)


def grid_misses(starts: set[int], shift: int) -> tuple[float, int]:
    """For notes that are all SHIFT ticks late: the share that is on a grid of sixteenths or parts of a triplet, and how far they are from it in total."""
    grids = [[min((start - shift) % step, (shift - start) % step) for start in starts] for step in (QUARTER // 4, QUARTER // 6)]
    return max(sum(miss <= 1 for miss in misses) for misses in grids) / len(starts), min(map(sum, grids))


def align_voices(voices: list, intro: int, loop: int) -> None:
    """Move voices that are a few ticks late or early all the time onto the beat, in place. Games do that for echoes and a fuller sound."""
    for voice in voices:
        notes = [e for e in voice["events"] if e["type"] == "note"]
        starts = {note["time"] for note in notes}
        if len(starts) < STEADY or grid_misses(starts, 0)[0] >= 0.5:
            continue
        if sum(min(start % 12, -start % 12) <= 1 for start in starts) >= len(starts) / 2:
            continue  # Real 32nds
        fits = {shift: grid_misses(starts, shift) for shift in range(-SHIFT, SHIFT + 1)}
        # Of two that are as good, late is more usual
        shift = min((s for s in fits if fits[s][0] >= 0.95), key=lambda s: (fits[s][1], abs(s), -s), default=0)
        for note in notes:
            note["time"] = max(0, note["time"] - shift)
            if loop and note["time"] >= intro + 2 * loop:
                note["time"] -= 2 * loop  # Early first note of the loop


def write_lengths(voices: list, intro: int, loop: int) -> None:
    """Give notes that are let go early their written length, in place: up to the next note, or a whole number of sixteenths or parts of a triplet."""
    for voice in voices:
        notes = [e for e in voice["events"] if e["type"] == "note" and not e["percussion"]]
        starts = {note["time"] for note in notes}
        starts = sorted(starts | {start + 2 * loop for start in starts if intro <= start < intro + loop})  # The loop goes on after the second pass
        for note in notes:
            start, played = note["time"], note["duration"]
            idx = bisect_left(starts, start + max(EARLY + 1, played - SHIFT))
            limit = starts[idx] - start if idx < len(starts) else None
            # The grid that has the next note on it
            step = next((step for step in (QUARTER // 4, QUARTER // 6, QUARTER // 8) if limit is None or limit % step == 0), None)
            if step:
                length = max(1, -((EARLY - played) // step)) * step
                length = length if limit is None else min(length, limit)
            else:
                length = limit if limit <= played * 4 / 3 else played
            note["written_duration"] = length
            note["staccato"] = length >= QUARTER // 6 and played * 2 <= length


def repeat_metres(metres: dict, first: int, stop: int, division: int) -> dict:
    """Add the metres of the second pass of the loop. Bars of other lengths fill the gaps if the loop starts or ends inside a bar."""
    changes = sorted((time, metre) for time, metre in metres.items() if time < stop)
    if not changes or changes[0][0] > first:
        return metres

    def bar(metre: tuple) -> int:
        return 4 * division * metre[0] // metre[1]

    def odd_bar(length: int) -> tuple:
        unit = next(u for u in (4, 8, 16, 32, 64) if not length % (4 * division // u) or u == 64)
        return round(length * unit / (4 * division)), unit

    repeated = dict(changes)
    start, metre = changes[-1]
    rest = (stop - start) % bar(metre)
    if rest:
        if rest < division and stop - rest - bar(metre) >= start:  # A very short bar joins the one before
            rest += bar(metre)
        repeated[stop - rest] = odd_bar(rest)
    start, metre = [change for change in changes if change[0] <= first][-1]
    lead = -(first - start) % bar(metre)
    if len(changes) == 1 and not rest and not lead:
        return metres
    if lead:
        repeated[stop] = odd_bar(lead)
    repeated[stop + lead] = metre
    repeated.update({time + stop - first: metre for time, metre in changes if time > first})
    return repeated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("songs", nargs="*")
    parser.add_argument("--chords", action="store_true", help="write estimated chord symbols")
    parser.add_argument("--patch-based-tracks", action="store_true", help="parts for the players of each instrument instead of one per voice")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    folder = args.folder.resolve()
    settings = yaml.safe_load((folder.parent / "scores.yaml").read_text(encoding="utf-8"))
    if folder.name not in settings:
        parser.error(f"{folder.parent / 'scores.yaml'} has no {folder.name}")
    game, output, count = settings[folder.name], args.output or folder / "xml", 0
    output.mkdir(parents=True, exist_ok=True)
    generator = MusicXmlGenerator(None, False, args.chords)
    for path in sorted((folder / "mid").glob("*.mid")):
        name = path.stem.split("-")[0]
        if args.songs and name not in args.songs:
            continue
        options = game.get("songs", {}).get(name, {})
        bar = None
        if options.get("follow_beat"):
            beats, beat_type = map(int, options["time_signature"].split("/"))
            bar = 4 * beats / beat_type
        voices, intro, loop, metres = read_midi(path, bar, options.get("double_time", False), game.get("slides", False))
        if game.get("early_releases") and not bar:
            align_strums(voices)
            align_voices(voices, intro, loop)
            write_lengths(voices, intro, loop)
        generator.patch_based_tracks = args.patch_based_tracks or options.get("patch_based_tracks", False)
        if voices:
            write(generator, game["forte_level"], options, metres, (path.stem, voices, intro, loop), output / f"{path.stem}.musicxml")
            count += 1
    print(f"{count} scores in {output}")


if __name__ == "__main__":
    main()
