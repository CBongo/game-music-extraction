#!/usr/bin/env python3
"""Compare the FF6 songs we extract with what the game's own sound driver plays (gme-0r4.9.3).

Runs each song in MAME with instrument_analysis.snes_sequence and matches the driver's notes, voice by voice
and by address in the song data, with the notes of the Python extractor (akao/ff3.yaml). With --perl, also with
the usage files of snes/ff3/ff3mus.pl. Every sample is measured once, so the sounding octave is checked too.

Usage: python tools/ff6_driver_check.py ROM OUTPUT [--songs 1 2a ...] [--perl DIR] [--jobs 6]
  OUTPUT gets traces (kept: a rerun only compares again), calibration.json, and results.json.
  DIR holds NN.json for each song, from: perl snes/ff3/ff3mus.pl --rom ROM --instrument-usage DIR/NN.json NN
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "akao")]

from extractor import SequenceExtractor, SongMetadata  # noqa: E402
from format_base import merge_tempos  # noqa: E402
from instrument_analysis.snes_sequence import (  # noqa: E402
    _shared_value, calibrate_sample, capture_ff6_sequence, read_trace)

TOLERANCE = 0.025  # seconds, after fitting the start and tempo


def extracted(rom: Path, song_id: int, game: str = "ff3"):
    """Notes of the Python extractor by hardware voice, and a function from MIDI ticks to seconds."""
    extractor = SequenceExtractor(str(REPO / "akao" / f"{game}.yaml"), str(rom))
    config = next(s for s in extractor.config["songs"] if s["id"] == song_id)
    song = SongMetadata(**config)
    data = extractor.extract_sequence_data(song)
    tracks = extractor.parse_all_tracks(song, data)
    if tracks is None:
        return None
    length = extractor.analyze_song_structure(tracks)["song_length"]
    voices = [v for v, pointer in enumerate(tracks["header"]["voice_pointers"]) if pointer]
    events = {voices[t]: extractor.format_handler._parse_track_pass2(tracks, t, length) for t in tracks["tracks"]}
    merge_tempos(list(events.values()), extractor.format_handler.default_tempo)
    tempos = sorted({e["time"]: e["tempo"] for v in events.values() for e in v if e["type"] == "tempo"}.items())

    def seconds(tick):
        total, previous, tempo = 0.0, 0, 120
        for time, value in tempos:
            if time >= tick:
                break
            total += (time - previous) * 60 / 96 / tempo
            previous, tempo = time, value
        return total + (tick - previous) * 60 / 96 / tempo

    for items in events.values():
        pan = 64
        for event in sorted(items, key=lambda e: e["time"]):
            if event.get("controller") == 10:
                pan = event["value"]
            elif event["type"] == "note":
                event["pan"] = pan
    notes = {v: [e for e in items if e["type"] == "note"] for v, items in events.items()}
    # A song that doesn't loop has no length of its own, and ends with its last note
    end = length * 2 or max((n["time"] + n["written_duration"] for items in notes.values() for n in items), default=0)
    return {"notes": notes, "seconds": seconds, "length": seconds(end),
            "instruments": tracks["header"].get("instrument_table"), "data": data,
            "load_address": extractor.format_handler.spc_load_address}


def fit(pairs):
    """Least-squares line through (expected, played) times. Returns the ratio, and the error of each pair."""
    mean_x, mean_y = (statistics.fmean(p[i] for p in pairs) for i in (0, 1))
    spread = sum((x - mean_x) ** 2 for x, _ in pairs)
    ratio = sum((x - mean_x) * (y - mean_y) for x, y in pairs) / spread if spread else 1.0
    return ratio, [y - mean_y - ratio * (x - mean_x) for x, y in pairs]


def compare(played: dict, expected: dict) -> tuple[dict, list]:
    """Match two voice -> note lists by address. Notes are (seconds, address, ...); stop a voice at a mismatch."""
    pairs, mismatches = [], []
    for voice in sorted(set(played) | set(expected)):
        ours, theirs = expected.get(voice, []), played.get(voice, [])
        for index, (a, b) in enumerate(zip(theirs, ours)):
            if a[1] != b[1]:
                mismatches.append({"voice": voice, "index": index, "seconds": round(a[0], 2), "driver": a[1], "ours": b[1]})
                break
            pairs.append((voice, a, b))
        else:
            if theirs and not ours or ours and not theirs:
                mismatches.append({"voice": voice, "index": 0, "driver_notes": len(theirs), "our_notes": len(ours)})
    result = {"driver_notes": sum(map(len, played.values())), "our_notes": sum(map(len, expected.values())),
              "matched": len(pairs), "mismatches": mismatches}
    if len(pairs) > 1:
        ratio, errors = fit([(b[0], a[0]) for _, a, b in pairs])
        worst = max(range(len(pairs)), key=lambda i: abs(errors[i]))
        result.update(tempo_ratio=round(ratio, 5), late=sum(abs(e) > TOLERANCE for e in errors),
                      worst_ms=round(1000 * errors[worst], 1), worst_at=[pairs[worst][0], *map(lambda v: round(v, 2), pairs[worst][1][:2])])
    return result, pairs


def check_song(rom: Path, song_id: int, output: Path, perl, tools: dict, limit: float) -> dict:
    ours = extracted(rom, song_id)
    if ours is None:
        return {"song": song_id, "status": "empty"}
    folder = output / f"{song_id:02x}"
    if not (folder / "trace.txt").is_file():
        shutil.rmtree(folder, ignore_errors=True)
        try:
            capture_ff6_sequence(rom, song_id, seconds=max(3, min(ours["length"] + 2, limit)), dry=False, output_dir=folder, **tools)
        except (RuntimeError, OSError) as error:
            return {"song": song_id, "status": "capture failed", "error": str(error)[-300:]}
        (folder / "capture.wav").unlink()
    trace = read_trace((folder / "trace.txt").read_text(encoding="ascii"))
    played = defaultdict(list)
    for note in trace["notes"]:
        played[note["voice"]].append((note["on"], note["command_offset"], note))
    end = trace["end"] - 0.05
    result, pairs = compare(played, {v: [(ours["seconds"](n["time"]), n["offset"], n) for n in notes] for v, notes in ours["notes"].items()})
    result.update(song=song_id, status="ok", seconds=round(end, 1), expected_seconds=round(ours["length"], 1))
    sounded, gates = defaultdict(Counter), []
    for _, (_, _, note), (_, _, event) in pairs:
        slot = note["srcn"] - 0x20
        table = ours["instruments"]
        sample = table[slot] if 0 <= slot < len(table) else -note["srcn"]
        pitch = note["pitch"][0 if note["key_on"] or len(note["pitch"]) < 2 else 1][1]
        if event["percussion"]:
            sounded[f"{sample}/drum"][event["note"]] += 1
        else:
            sounded[str(sample)][f"{event['note']}:{pitch}:{note['key']}:{event['program']}"] += 1
        if note["off"] and note["off"] < end:
            gates.append(note["off"] - note["on"] - (ours["seconds"](event["time"] + event["duration"]) - ours["seconds"](event["time"])))
    result["parts"] = part_blocks(trace, ours["instruments"])
    result["sounded"] = {k: dict(v) for k, v in sounded.items()}
    if gates:
        result["gate_ms"] = {"median": round(1000 * statistics.median(gates), 1),
                             "off_by_30ms": sum(abs(g) > 0.03 for g in gates), "count": len(gates)}
    result["slurs"] = sum(not n["key_on"] for n in trace["notes"])
    for name, register in (("noise", 0x3D), ("pitch_modulation", 0x2D)):
        result[name] = any(_shared_value(trace, register, 0, end))
    if perl and (perl / f"{song_id:02x}.json").is_file():
        usage = json.loads((perl / f"{song_id:02x}.json").read_text(encoding="utf-8"))
        base = json.loads((folder / "manifest.json").read_text())["song"]["file_offset"]
        notes = defaultdict(list)
        for record in usage["records"]:
            for sequence in record["observation"]["usage"]["sequences"]:
                for n in sequence["note_occurrences"]:
                    notes[n["track_id"]].append((ours["seconds"](n["time"]["value"]), n["provenance"]["location"]["offset"] - base))
        result["perl"], _ = compare(played, {v: sorted(items) for v, items in notes.items()})
    return result


def part_blocks(trace: dict, instruments: list) -> dict:
    """For each melodic part, what in its first 10 seconds stops a sequence recipe (pitch is checked later)."""
    parts = {}
    for srcn in sorted({n["srcn"] for n in trace["notes"]}):
        used = [n for n in trace["notes"] if n["srcn"] == srcn]
        start, end = used[0]["on"], min(used[0]["on"] + 10, trace["end"])
        notes = [n for n in used if n["on"] < end]
        voices = {n["voice"] for n in notes}
        reasons = [name for name, register in (("noise", 0x3D), ("pitch modulation", 0x2D))
                   if any(value >> v & 1 for value in _shared_value(trace, register, start, end) for v in voices)]
        if len({n["envelope"] for n in notes}) > 1 or any(n.get("envelope_changed") for n in notes):
            reasons.append("envelope changes")
        if any(n["voice"] in voices and n["srcn"] != srcn and n["on"] < end and (n["off"] or end) > start for n in trace["notes"]):
            reasons.append("shared voice")
        chain = {}
        for n in notes:
            if n["key_on"] or n["voice"] not in chain:
                chain[n["voice"]] = n["pitch"][0][1]
            first = chain[n["voice"]]
            if first and any(abs(1200 * math.log2(max(p, 1) / first)) > 200 for _, p in n["pitch"]):
                reasons.append("pitch beyond bend range")
                break
        slot = srcn - 0x20
        parts[str(instruments[slot] if 0 <= slot < len(instruments) else -srcn)] = reasons
    return parts


def octave_table(results: list, calibration: dict) -> dict:
    """Sounding pitch minus the extractor's note, for each sample, in semitones."""
    offsets = defaultdict(Counter)
    for result in results:
        for sample, notes in result.get("sounded", {}).items():
            unit = calibration.get(sample, {}).get("hz_per_register_unit")
            for text, count in notes.items() if unit else ():
                note, register, *_ = map(int, text.split(":"))
                if register:
                    offsets[sample][round(69 + 12 * math.log2(register * unit / 440) - note)] += count
    return {sample: dict(counts.most_common()) for sample, counts in sorted(offsets.items(), key=lambda i: int(i[0]))}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rom", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda v: int(v, 16), default=range(0x55))
    parser.add_argument("--perl", type=Path)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--limit", type=float, default=1200, help="longest capture in seconds")
    parser.add_argument("--mame", default=os.environ.get("GME_MAME", "mame"))
    parser.add_argument("--ipl-source", default=os.environ.get("GME_SNES9X"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    tools = {"mame_path": args.mame, "ipl_source_path": args.ipl_source}
    path = args.output / "calibration.json"
    calibration = json.loads(path.read_text()) if path.is_file() else {}
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda s: check_song(args.rom, s, args.output, args.perl, tools, args.limit), args.songs))
        # Measure each sample near the register it is played at
        registers = defaultdict(list)
        for result in results:
            for sample, notes in result.get("sounded", {}).items():
                if "/" not in sample and int(sample) > 0:
                    registers[sample] += [int(text.split(":")[1]) for text in notes]
        missing = sorted((s for s in registers if s not in calibration), key=int)

        def measure(sample):
            # Some samples can only be measured higher or lower than they are played
            for register in (max(1, statistics.median_low(registers[sample])), 0x1000, 0x800, 0x400, 0x2000):
                folder = args.output / "calibration" / f"{int(sample):02x}-{register:04x}"
                shutil.rmtree(folder, ignore_errors=True)
                result = calibrate_sample(args.rom, int(sample), register, output_dir=folder, **tools)
                if result["status"] == "calibrated":
                    break
            return result
        for sample, measured in zip(missing, pool.map(measure, missing)):
            calibration[sample] = measured
    path.write_text(json.dumps(calibration, indent=1))
    octaves = octave_table(results, calibration)
    (args.output / "results.json").write_text(json.dumps({"songs": results, "octaves": octaves}, indent=1))
    for r in results:
        if r["status"] != "ok":
            print(f"{r['song']:02X} {r['status']} {r.get('error', '')}")
            continue
        perl = r.get("perl")
        print(f"{r['song']:02X} {r['seconds']:6.1f}s driver {r['driver_notes']:5} ours {r['our_notes']:5} matched {r['matched']:5}"
              f" ratio {r.get('tempo_ratio')} late {r.get('late')} worst {r.get('worst_ms')} ms gate {r.get('gate_ms')}"
              f" slurs {r['slurs']}{' noise' * r['noise']}{' pmod' * r['pitch_modulation']}"
              + (f" | perl matched {perl['matched']} mism {len(perl['mismatches'])} late {perl.get('late')}" if perl else ""))
        for m in r["mismatches"]:
            print("     MISMATCH", m)
    print("Sounding minus extracted note, by sample:")
    for sample, counts in octaves.items():
        print(f"  {int(sample):02X} {counts}")
    blocked, ready, total = Counter(), 0, 0
    for r in results:
        for sample, reasons in r.get("parts", {}).items():
            if sample not in r["sounded"]:
                continue  # Only plays drum notes
            total += 1
            measured = calibration.get(sample, {}).get("status") == "calibrated"
            reasons = reasons + ["pitch not measured"] * (not measured)
            blocked.update(reasons)
            ready += not reasons
    print(f"Melodic parts that a recipe can express: {ready} of {total}; blocked by {dict(blocked.most_common())}")
    print("not measured:", ", ".join(f"{int(s):02X}" for s, c in calibration.items() if c["status"] != "calibrated"))


if __name__ == "__main__":
    main()
