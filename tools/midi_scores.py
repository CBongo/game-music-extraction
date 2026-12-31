#!/usr/bin/env python3
"""Write scores (MusicXML) from the MIDI files of the NES extractors (gme-9rr.55) and psx/lod (gme-55b.7).

One staff per voice of the sound chip or track of the file, and one for the drums. The files have full note lengths, levels, tempo and drums, and the markers
loopStart and loopEnd where the game repeats the song. Metres and keys are in the scores.yaml next to the folder, such as nes/scores.yaml; a metre in the MIDI file counts too.

Usage: python tools/midi_scores.py FOLDER [SONG ...] [--output FOLDER]
  FOLDER is a game's folder, such as nes/smb; run its extractor first. SONG is the start of a file name, such as 09.
  OUTPUT is FOLDER/xml if not given.
"""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nspc_scores import QUARTER, MusicXmlGenerator, write  # noqa: E402
from vgmtrans_compare import midi_events  # noqa: E402

LEAD = 80  # GM program of the voices without one: a square wave
FULL = 127  # Volume of a channel that has none


def read_midi(path: Path) -> tuple[list, int, int, str | None]:
    """Voices with events in ticks of the score writer, intro, loop (0 if none), and the metre if the file has one.

    The voices have the loop twice, as in AKAO songs.
    """
    division = int.from_bytes(path.read_bytes()[12:14], "big")

    def scaled(tick: float) -> int:
        return round(tick * QUARTER / division)

    names, programs, volumes, markers, metre, tempos, texts = {}, {}, {}, {}, None, {}, []
    sounding, notes, end = defaultdict(list), [], 0
    for track, time, status, data in midi_events(path):
        kind = status >> 4
        if status == 0xFF and data[0] == 3:
            names[track] = data[2:].decode("latin-1")
        elif status == 0xFF and data[0] == 1:
            texts.append({"type": "text", "time": scaled(time), "text": data[2:].decode("latin-1")})
        elif status == 0xFF and data[0] == 6:
            markers[data[2:].decode("latin-1")] = time
        elif status == 0xFF and data[0] == 0x51:
            tempos[time] = 6e7 / int.from_bytes(data[2:5], "big")
        elif status == 0xFF and data[0] == 0x58:
            metre = f"{data[2]}/{1 << data[3]}"
        elif kind == 12:
            programs[track] = data[0]
        elif kind == 11 and data[0] == 7:
            volumes[track] = data[1]
        elif kind == 9 and data[1]:
            sounding[track, status & 15, data[0]].append((time, data[1], volumes.get(track, FULL), programs.get(track, LEAD)))
        elif kind in (8, 9) and sounding[track, status & 15, data[0]]:
            start, velocity, volume, program = sounding[track, status & 15, data[0]].pop(0)
            levels = tuple(max(1, round(velocity * v / FULL)) for v in (volume, volumes.get(track, FULL)))
            notes.append((track, status & 15, start, time, data[0], levels, program))
            end = max(end, time)

    first, stop = markers.get("loopStart"), markers.get("loopEnd")
    if stop is not None and end < 2 * stop - first - division / 4:  # The file has the loop once
        length = stop - first
        notes = [(*n[:3], min(n[3], stop), *n[4:]) for n in notes if n[2] < stop]
        notes += [(*n[:2], n[2] + length, n[3] + length, *n[4:]) for n in notes if n[2] >= first]
        again = {time + length: bpm for time, bpm in tempos.items() if first < time < stop}
        opening = [bpm for time, bpm in sorted(tempos.items()) if time <= first][-1:]
        if len(tempos) > 1 and opening:
            tempos[stop] = opening[0]
        tempos.update(again)
    voices = {}
    for track, channel, start, finish, key, levels, program in sorted(notes, key=lambda n: (n[0], n[2], n[4])):
        voice = voices.setdefault(track, {"voice_num": len(voices), "name": names.get(track), "events": []})
        duration = scaled(finish) - scaled(start)
        voice["events"].append({"type": "note", "time": scaled(start), "duration": duration, "written_duration": duration, "note": key,
                                "velocity": levels[0], "levels": levels, "slurred": False, "percussion": channel == 9,
                                "program": None if channel == 9 else program, "instrument": names.get(track, ""),
                                "named": True})
    voices = list(voices.values())
    if voices:
        voices[0]["events"] += [{"type": "tempo", "time": scaled(time), "tempo": bpm} for time, bpm in sorted(tempos.items())] + texts
    return (voices, scaled(first), scaled(stop) - scaled(first), metre) if stop is not None else (voices, 0, 0, metre)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("songs", nargs="*")
    parser.add_argument("--chords", action="store_true", help="write estimated chord symbols")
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
        voices, intro, loop, metre = read_midi(path)
        if voices:
            write(generator, game["forte_level"], options, metre or "4/4", (path.stem, voices, intro, loop), output / f"{path.stem}.musicxml")
            count += 1
    print(f"{count} scores in {output}")


if __name__ == "__main__":
    main()
