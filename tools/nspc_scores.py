#!/usr/bin/env python3
"""Write scores (MusicXML) of the songs from the F-Zero, Mario World, Lemmings, Gradius III and Pac-Man extractors (gme-9rr.31, gme-9rr.56).

The Perl extractors write what a MIDI file loses (full note lengths, volume within notes, the loop) to the game's xml folder.
This gives it to the score writer of the AKAO extractor. Metre, key and beat length are in snes/scores.yaml and arcade/scores.yaml.

With --patch-based-tracks one file is conductor score and parts: MuseScore makes a part per instrument when it opens it.

Usage: python tools/nspc_scores.py GAME [SONG ...] [--patch-based-tracks] [--output FOLDER]
  GAME is a folder in snes/, arcade/gradius3 or arcade/pacman; run its extractor first. SONG is the start of a file name, such as 02 or B00.
  OUTPUT is the game's xml folder if not given.
"""
import argparse
import json
from pathlib import Path
import sys

GRACE = 0.11  # Quarter notes. Longest grace note of songs with a grid
LONGEST_GAP = 0.33  # Quarter notes. Longer rests between their notes are written
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "akao"))

import yaml  # noqa: E402
from musicxml_generator import QUARTER, SHIFT, MusicXmlGenerator  # noqa: E402


def read_song(path: Path, ticks: int | None = None) -> tuple[dict, list, int, int]:
    """A song as (its data, voices with events in MIDI ticks, intro, loop). The loop is there twice, as in AKAO songs."""
    song = json.loads(path.read_text(encoding="utf-8"))
    ticks = ticks or song["ticks"]

    def scaled(time: float) -> int:
        return round(time * QUARTER / ticks)

    end = max((n["start"] + n["full"] for v in song["voices"] for n in v["notes"]), default=0)
    start, stop = song["loop"] or (end, end)
    final = 2 * stop - start if song.get("twice") else stop  # The notes go on until then
    tempos = [(time, bpm * song["ticks"] / ticks) for time, bpm in song["tempos"] if time < final or not song["loop"]]

    def twice(items: list, time) -> list:
        """(item, ticks to move it by), with the loop a second time."""
        if song.get("twice"):
            return [(i, 0) for i in items if time(i) < final]
        return [(i, 0) for i in items if time(i) < stop] + [(i, stop - start) for i in items if start <= time(i) < stop]

    voices = []
    for voice in song["voices"]:
        # Notes that are never heard are left out; they still end the one before
        notes, events = voice["notes"], []
        following = {id(a): b["start"] for a, b in zip(notes, notes[1:])}
        for note, shift in twice(notes, lambda n: n["start"]):
            if max(note["levels"]) < 1:
                continue
            full = min(note["full"], following.get(id(note), final) - note["start"], final - note["start"])
            events.append({"type": "note", "time": scaled(note["start"] + shift), "duration": scaled(min(note["played"], full)),
                           "written_duration": scaled(full), "note": note["pitch"], "velocity": note["velocity"],
                           "levels": tuple(round(level) for level in note["levels"]), "slurred": False,
                           "change": tuple(scaled(time + shift) for time in note["change"]) if "change" in note else None,
                           "percussion": note["program"] is None, "program": note["program"],
                           # The extractors have no real pianos: program 0 is a sample without a name
                           "instrument": note["instrument"], "named": bool(note["program"])})
        voices.append({"voice_num": voice["voice"], "events": events})
    if voices:
        # The tempo at the start of the loop may differ from that at its end
        opening = [(start, bpm) for time, bpm in tempos if time <= start][-1:]
        again = opening + [t for t in tempos if t[0] > start] if song["loop"] and not song.get("twice") else []
        voices[0]["events"] += [{"type": "tempo", "time": scaled(time + shift), "tempo": bpm}
                                for part, shift in ((tempos, 0), (again, stop - start)) for time, bpm in part]
    return song, voices, scaled(start), scaled(stop - start)


def align(voices: list, intro: int, beats: int, beat_type: int) -> tuple[int, list]:
    """Make the loop start on a barline when the intro isn't a whole number of bars.

    The odd bar comes first (as a pickup) or last, whichever puts more notes of the intro on a beat.

    Returns:
        New intro time, time signatures
    """
    metre, bar = (beats, beat_type), QUARTER * 4 * beats // beat_type
    late = intro % bar
    shift = -late if late <= SHIFT else bar - late
    events = [event for voice in voices for event in voice["events"]]
    if late > SHIFT:
        starts = [e["time"] for e in events if e["type"] == "note" and e["time"] < intro]
        length = late if late * 2 >= bar or late == intro else late + bar  # a very short bar joins the one before
        unit = next((u for u in (4, 8, 16, 32) if length % (QUARTER * 4 // u) == 0), None)
        if unit and sum(t % QUARTER == 0 for t in starts) > sum((t + shift) % QUARTER == 0 for t in starts):
            odd = (intro - length, length * unit // (QUARTER * 4), unit)
            return intro, [(0, *metre)] * (odd[0] > 0) + [odd, (intro, *metre)]
    for event in events:
        event["time"] = max(0, event["time"] + shift)
    return intro + shift, [(0, *metre)]


def snap(voices: list, parts: int) -> None:
    """Put the notes of a song on a grid, in place, where the driver's lengths can't divide a beat evenly.

    Very short notes that lead into another become its grace notes. Short rests are left out: they only separate the notes.
    """
    step = QUARTER / parts

    def place(time: float) -> int:
        return round(int(time / step + 0.5) * step)

    for voice in voices:
        notes = sorted((e for e in voice["events"] if e["type"] == "note"), key=lambda e: e["time"])
        kept, run = [], []
        for note, following in zip(notes, [*notes[1:], None]):
            end = note["time"] + note["written_duration"]
            if following and note["written_duration"] <= GRACE * QUARTER and following["time"] - end <= 1:
                run.append(note)
                continue
            start = run[0]["time"] if run else note["time"]
            kept.append({**note, "time": place(start), "played": (start, end), "graces": tuple(grace["note"] for grace in run)})
            run = []
        for note, following in zip(kept, [*kept[1:], None]):
            _, end = note.pop("played")
            short = following and following["played"][0] - end <= LONGEST_GAP * QUARTER
            last = following["time"] if short else place(end)
            note["duration"] = note["written_duration"] = max(last - note["time"], round(step))
        voice["events"] = kept + [e for e in voice["events"] if e["type"] != "note"]


def write(generator: MusicXmlGenerator, forte: float, options: dict, metres: list, song: tuple[str, list, int, int], path: Path) -> None:
    """Write a score of (title, voices, intro, loop) to path, with the settings of the song.

    metres are (time, beats, beat type), used if the settings have none. Without either, the score is in 4/4.
    """
    title, voices, intro, loop = song
    if "time_signature" in options:
        metres = [(0, *map(int, options["time_signature"].split("/")))]
    if "grid" in options:
        snap(voices, options["grid"])
    signatures = metres or [(0, 4, 4)]
    _, beats, beat_type = signatures[0]
    if len(signatures) > 1:  # The composer's own bars
        pass
    elif "barline" in options:
        bar = QUARTER * 4 * beats // beat_type
        shift = -round(options["barline"] * QUARTER) % bar
        intro += shift
        for event in (event for voice in voices for event in voice["events"]):
            event["time"] += shift
    elif loop:
        intro, signatures = align(voices, intro, beats, beat_type)
        if len(signatures) > 1 or intro % (QUARTER * 4 * beats // beat_type):
            print(f"{path.stem}: bars {signatures}")
    loops = [(intro, loop) for v in voices if any(e["type"] == "note" for e in v["events"])] if loop else []
    generator.write_score(title, voices, signatures, intro, loop, loops, options.get("key"), forte, path, feel=options.get("feel"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    settings = {}
    for system, prefix in (("snes", ""), ("arcade", "arcade/")):
        games = yaml.safe_load((REPO / system / "scores.yaml").read_text(encoding="utf-8"))
        settings.update({prefix + name: (REPO / system / name, game) for name, game in games.items()})
    parser.add_argument("game", choices=settings)
    parser.add_argument("songs", nargs="*")
    parser.add_argument("--patch-based-tracks", action="store_true", help="parts for the players of each instrument instead of one per voice")
    parser.add_argument("--chords", action="store_true", help="write estimated chord symbols")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    folder, game = settings[args.game]
    output = args.output or folder / "xml"
    output.mkdir(parents=True, exist_ok=True)
    generator, count = MusicXmlGenerator(None, args.patch_based_tracks, args.chords), 0
    for path in sorted((folder / "xml").glob("*.json")):
        name = path.stem.split(" - ")[0]
        if args.songs and name not in args.songs:
            continue
        options = game.get("songs", {}).get(name, {})
        song, voices, intro, loop = read_song(path, options.get("ticks", game.get("ticks")))
        write(generator, game["forte_level"], options, [], (song["title"], voices, intro, loop), output / f"{path.stem}.musicxml")
        count += 1
    print(f"{count} scores in {output}")


if __name__ == "__main__":
    main()
