#!/usr/bin/env python3
"""Compare the Chrono Trigger, SD3, Secret of Mana, FF5 and FF2 songs we extract with the games' own drivers (gme-9rr.18).

Plays each song in MAME with the game's sound loader and driver, and matches the driver's notes, voice by voice and by
address in the song data, with the notes of the Python extractor. FF6 has its own tool, ff6_driver_check.py.

Usage: python tools/snes_driver_check.py GAME ROM OUTPUT [--songs 1 2a ...] [--jobs 6] [--limit 1200]
  GAME is ct, ff2, ff5, sd3 or som. OUTPUT gets traces (kept: a rerun only compares again) and results.json.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import contextlib
from functools import partial
import io
import json
import os
from pathlib import Path
import shutil
import statistics
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "akao"), str(REPO / "tools")]

import yaml  # noqa: E402
from ff6_driver_check import compare, extracted  # noqa: E402
from instrument_analysis.snes_rendering import _extract_ipl  # noqa: E402
from instrument_analysis.snes_sequence import read_trace, run_capture  # noqa: E402

IPL_OFFSET = 0x89878  # Of the SPC700 boot ROM in the Snes9x executable
# init, call: the loader's entry points; command: where the game puts a sound command, and the one for "play song".
# note: the driver instruction that stores a new note's key, see snes/capture_sequence.lua
GAMES = {
    "ct": {"init": 0xC70000, "call": 0xC70004, "command": (0x1E00, "10 {song} ff"),
           "note": {"first": 0xF3A1, "size": 16, "pc": 0x0554, "voice": 0, "pointer": 0x02, "octave": 0}},
    "ff5": {"init": 0xC40000, "call": 0xC40004, "command": (0x1D00, "01 {song} 08 0f"),
            "note": {"first": 0xFB41, "size": 16, "pc": 0x0436, "voice": 0, "pointer": 0x0C, "octave": 0}},
    "som": {"init": 0xC30000, "call": 0xC30004, "command": (0x1E00, "01 {song} 04 0f"),
            "note": {"first": 0xFD41, "size": 16, "pc": 0x03FE, "voice": 0, "pointer": 0x0C, "octave": 0}},
    "ff2": {"fade_gain": 0xB1, "init": 0x048000, "call": 0x048004, "command": (0x1E00, "01 {song}"),
            "note": {"first": 0x8E, "size": 1, "pc": 0x0A47, "voice": 0x27, "pointer": 0x02, "octave": 0}},
    "sd3": {"init": 0xC50008, "call": 0xC50000, "command": (0x1C00, "05 {song} 01 f8"),
            "note": {"first": 0x09, "size": 1, "pc": 0x0DE8, "voice": 0x22, "pointer": 0x2C, "octave": 0x17D1}},
}


def boot_code(game: dict, song: int) -> bytes:
    """65816 code: native mode, stack, load the driver, give the command, stop."""
    def call(address):
        return b"\x22" + address.to_bytes(3, "little")
    code = bytes.fromhex("78 18 fb c2 30 a2 ff 06 9a a9 00 00 5b e2 20 4b ab 9c 00 42") + call(game["init"]) + b"\xe2\x20"
    address, command = game["command"]
    for i, value in enumerate(bytes.fromhex(command.format(song=f"{song:02x}"))):
        code += bytes([0xA9, value, 0x8D]) + (address + i).to_bytes(2, "little")
    return code + call(game["call"]) + b"\xdb"


def boot_cart(game: dict, rom: Path, song: int) -> bytes:
    """The game with its reset code replaced by boot_code()."""
    payload = rom.read_bytes()
    cart = bytearray(payload[len(payload) % 1024:])
    lorom = game["init"] < 0xC00000
    reset = int.from_bytes(cart[0x7FFC:0x7FFE] if lorom else cart[0xFFFC:0xFFFE], "little")
    offset = reset - 0x8000 if lorom else reset
    code = boot_code(game, song)
    cart[offset:offset + len(code)] = code
    return bytes(cart)


def capture(game: dict, rom: Path, song: int, data: bytes, address: int, folder: Path, seconds: float, mame, ipl) -> None:
    cart = boot_cart(game, rom, song)
    with tempfile.TemporaryDirectory(prefix="gme-") as scratch:
        stage = Path(scratch) / "publish"
        stage.mkdir()
        run_capture(Path(scratch), stage, cart, mame=mame, ipl=ipl, seconds=seconds, wav=False,
                    driver={**game["note"], "song": address}, driver_bytes=16, song_bytes=len(data))
        read_trace((stage / "trace.txt").read_text(encoding="ascii"), game["note"]["pc"], address)
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(stage, folder)


def check_song(name: str, rom: Path, output: Path, limit: float, mame: Path, ipl: bytes, song: int) -> dict:
    game = GAMES[name]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            ours = extracted(rom, song, name)
        if ours is None or not any(ours["notes"].values()):
            return {"song": song, "status": "no notes"}
        folder, address = output / f"{song:02x}", ours["load_address"]
        if not (folder / "trace.txt").is_file():
            capture(game, rom, song, ours["data"], address, folder, max(3, min(ours["length"] + 2, limit)), mame, ipl)
        trace = read_trace((folder / "trace.txt").read_text(encoding="ascii"), game["note"]["pc"], address, game.get("fade_gain"))
    except (RuntimeError, OSError, ValueError) as error:
        return {"song": song, "status": "failed", "error": str(error)[-300:]}
    played = defaultdict(list)
    for note in trace["notes"]:
        played[note["voice"]].append((note["on"], note["command_offset"], note))
    end = trace["end"] - 0.05
    result, pairs = compare(played, {v: [(ours["seconds"](n["time"]), n["offset"], n) for n in notes]
                                     for v, notes in ours["notes"].items()})
    start = min((n["on"] for n in trace["notes"]), default=0)
    memory = trace["memory"]["song"]
    result.update(song=song, status="ok", seconds=round(end - start, 1), expected_seconds=round(ours["length"], 1),
                  other_bytes=sum(a != b for a, b in zip(memory, ours["data"])))
    gates, keys, worst = [], defaultdict(Counter), Counter()
    last = {voice: notes[-1] for voice, notes in ours["notes"].items() if notes}  # Ends where our output stops
    for voice, (_, _, note), (_, _, event) in pairs:
        if not event["percussion"]:
            keys[event["program"]][event["note"] - (note["key"] + 128) % 256 + 128] += 1
        if note["off"] and note["off"] < end and event is not last[voice]:
            wanted = ours["seconds"](event["time"] + event["duration"]) - ours["seconds"](event["time"])
            gates.append(note["off"] - note["on"] - wanted)
            if abs(gates[-1]) > 0.03:
                worst[f"voice {note['voice']} offset {note['command_offset']:04x} {1000 * gates[-1]:+.0f} ms"] += 1
    result["keys"] = {str(k): dict(v) for k, v in keys.items()}
    result["slurs"] = sum(not n["key_on"] for n in trace["notes"])
    if gates:
        result["gate_ms"] = {"median": round(1000 * statistics.median(gates), 1), "count": len(gates),
                             "off_by_30ms": sum(abs(g) > 0.03 for g in gates), "most": dict(worst.most_common(5))}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=GAMES)
    parser.add_argument("rom", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda v: int(v, 16))
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--limit", type=float, default=1200, help="longest capture in seconds")
    parser.add_argument("--mame", type=Path, default=os.environ.get("GME_MAME", "mame"))
    parser.add_argument("--ipl-source", type=Path, default=os.environ.get("GME_SNES9X"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    ipl, _ = _extract_ipl(args.ipl_source, IPL_OFFSET)
    config = yaml.safe_load((REPO / "akao" / f"{args.game}.yaml").read_text(encoding="utf-8"))
    songs = args.songs or [s["id"] for s in config["songs"]]
    check = partial(check_song, args.game, args.rom.resolve(), args.output.resolve(), args.limit, args.mame, ipl)
    results = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for r in pool.map(check, songs):
            results.append(r)
            if r["status"] != "ok":
                print(f"{r['song']:02X} {r['status']} {r.get('error', '')}", flush=True)
                continue
            print(f"{r['song']:02X} {r['seconds']:6.1f}s driver {r['driver_notes']:5} ours {r['our_notes']:5} matched {r['matched']:5}"
                  f" ratio {r.get('tempo_ratio')} late {r.get('late')} worst {r.get('worst_ms')} ms gate {r.get('gate_ms')}"
                  f" slurs {r['slurs']} other bytes {r['other_bytes']}", flush=True)
            for m in r["mismatches"]:
                print("     MISMATCH", m)
            for program, offsets in r["keys"].items():
                if len(offsets) > 1:
                    print(f"     KEYS program {program}: ours minus driver {offsets}")
    (args.output / "results.json").write_text(json.dumps(results, indent=1))
    ok = [r for r in results if r["status"] == "ok"]
    print(f"{len(ok)} of {len(results)} songs compared: {sum(r['matched'] for r in ok)} notes matched, "
          f"{sum(len(r['mismatches']) for r in ok)} mismatches in {sum(bool(r['mismatches']) for r in ok)} songs, "
          f"{sum(r.get('gate_ms', {}).get('off_by_30ms', 0) for r in ok)} note ends off by over 30 ms")


if __name__ == "__main__":
    main()
