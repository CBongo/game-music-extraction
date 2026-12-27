#!/usr/bin/env python3
"""Compare the songs of a Perl extractor with what the game's own Nintendo sound driver plays
(gme-cq9.1, .3, .5 and .6).

Plays each song in MAME with the game's upload routine and driver, and matches the driver's notes with the extractor's,
voice by voice and by address: the listing in txt/ has the address of each note, the file in mid/ its time, length,
key, volume and pan. Songs that repeat are compared up to where the extractor stops.

Usage: python tools/nspc_driver_check.py GAME ROM EXTRACTED OUTPUT [--songs 1 a ...] [--jobs 6]
  GAME is fzero, mario (Super Mario World; song 0xb1c is song 1C of bank B), lem (Lemmings) or gradius3.
  EXTRACTED is the folder with the extractor's mid/ and txt/.
  OUTPUT gets traces (kept: a rerun only compares again) and results.json.
"""
import argparse
from array import array
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "akao"), str(REPO / "tools")]

from ff6_driver_check import compare  # noqa: E402
from instrument_analysis.snes_rendering import _extract_ipl  # noqa: E402
from instrument_analysis.snes_sequence import read_trace, run_capture  # noqa: E402
from snes_driver_check import IPL_OFFSET  # noqa: E402
from snes_level_check import loudness  # noqa: E402
from snes_octaves import decode_brr, measure  # noqa: E402
from vgmtrans_compare import midi_events  # noqa: E402

# uploads: the subroutines that send driver, samples and songs. request: values for the four ports, and ROM bytes to change
# first. note: the driver instruction that stores a new note's key, see snes/capture_sequence.lua
OLD_NOTES = bytes.fromhex("a9 77 85 00 a9 81 85 01 64 02 4c 1d 81  10 00 b0 02") + bytes([0x24] * 16) + bytes.fromhex("00 00 00 05")
GAMES = {
    # The driver plays songs 1-7. 6 stands for the song of the current track, whose number the game uploads to $07FE.
    "fzero": {"uploads": lambda song: [0xF804], "songs": [*range(1, 6), *range(7, 0x12)],
              "request": lambda song: ((song, 0, 0, 0), {}) if song < 8 else ((6, 0, 0, 0), {0xE0B1: song}),
              "note": {"first": 0x0361, "size": 16, "pc": 0x0961, "voice": 0, "pointer": 0x30, "octave": 0, "song": 0}},
    # Mario World: the code put at $816A (the unused NMI routine) gives each voice a note number ($02B0-$02BF), as an
    # earlier song does in the game. With 0, vibrato before the first note slows the driver down: 0 goes negative (0644),
    # and 12CE loops 250 times.
    # Port 1 = 2: Mario rides Yoshi. Without it, voice 5 of level songs 1-3 and 6 (the bongos) is silent.
    "mario": {"uploads": lambda song: [0x80E8, 0x816A, 0x80FD, {0xA: 0x810E, 0xB: 0x8148, 0xC: 0x8159}[song >> 8]],
              "drums": 0xD0,  # The first drum command
              "songs": [*range(0xA00, 0xA09), *range(0xB00, 0xB1D), *range(0xC08, 0xC0C)],
              "request": lambda song: ((0, 2, (song & 0xFF) + 1, 0), dict(enumerate(OLD_NOTES, 0x16A))),
              "note": {"first": 0x02B1, "size": 16, "pc": 0x05E8, "voice": 0, "pointer": 0x30, "octave": 0, "song": 0}},
    # Lemmings has routines for all steps: 08:D000 starts the driver, D006 sends a song, D00F plays it
    "lem": {"songs": [*range(0x1C)],
            "boot": lambda cart, song: bytes.fromhex(f"c2 30 22 00 d0 08 c2 30 a9 {song:02x} 00 22 06 d0 08 c2 30 22 0f d0 08 80 fe"),
            "note": {"first": 0x0361, "size": 16, "pc": 0x08FE, "voice": 0, "pointer": 0x30, "octave": 0, "song": 0}},
    # Gradius III: 00:9944 loads the driver (list of blocks at 01:8921), 9995 the song whose entry is in $1F2C. Then the song
    # command goes to port 0, once: the driver restarts the song each time it gets one. From 82 on, songs are in the driver
    "gradius3": {"songs": [*range(0, 0x3A, 2), *range(0x82, 0x87), *range(0xA2, 0xA8)],
                 "note": {"first": 0x0361, "size": 16, "pc": 0x0663, "voice": 0, "pointer": 0x30, "octave": 0, "song": 0}},
}


def gradius3_boot(cart: bytes, song: int) -> bytes:
    code = bytes.fromhex("c2 30 9c 16 1f a9 01 00 8d 26 1f a2 21 89 22 44 99 00 c2 30")
    command = song
    if song < 0x80:
        entry = int.from_bytes(cart[0x8937 + 2 * song:][:2], "little")
        command = cart[entry + 1]
        code += (bytes.fromhex("9c 16 1f a9 01 00 8d 26 1f a2") + entry.to_bytes(2, "little")
                 + bytes.fromhex("8e 2c 1f 22 95 99 00 c2 30"))
    # Wait 0.1 s: the driver clears the ports when it starts
    return code + bytes.fromhex("e2 30 a2 60 a0 00 88 d0 fd ca d0 f8 a9") + bytes([command]) + bytes.fromhex("8d 40 21 80 fe")


def lemmings_samples(cart: bytes, song: int) -> list:
    """ROM addresses of the samples of a song, which has its own sample directory."""
    def word(address):
        return int.from_bytes(cart[(address >> 16) * 0x8000 + (address & 0x7FFF):][:2], "little")
    pointer, samples = 0x080000 + word(0x080003 + word(0x08D4C7 + 2 * song)), []
    while word(pointer):
        samples.append(word(pointer) + (word(pointer + 2) & 0xFF) * 0x10000)
        pointer += 3
    return samples


GAMES["lem"]["samples"] = lemmings_samples
GAMES["gradius3"]["boot"] = gradius3_boot
LISTED = re.compile(r"^\s+([0-9A-F]{4}): ((?:[0-9A-F]{2} )+) *(Note|Perc)")


def boot_cart(game: dict, rom: Path, song: int) -> bytes:
    """The game with its reset code replaced: upload everything, then keep asking for the song."""
    payload = rom.read_bytes()
    cart = bytearray(payload[len(payload) % 1024:])
    ports, changes = game["request"](song) if "request" in game else ((), {})
    for offset, byte in changes.items():
        cart[offset] = byte
    code = bytes.fromhex("78 18 fb c2 30 a2 ff 06 9a a9 00 00 5b e2 30 4b ab 9c 00 42")
    if "boot" in game:
        code += game["boot"](bytes(cart), song)
    for upload in game["uploads"](song) if "uploads" in game else ():
        # After each one, wait 0.1 s: the driver must see the ports at 0 before the next request
        code += bytes([0x20]) + upload.to_bytes(2, "little") + bytes.fromhex("e2 30 a2 60 a0 00 88 d0 fd ca d0 f8")
    loop = b"".join(bytes([0xA9, value, 0x8D, 0x40 + port, 0x21]) for port, value in enumerate(ports))
    code += loop + bytes([0x80, 256 - len(loop) - 2])
    offset = int.from_bytes(cart[0x7FFC:0x7FFE], "little") - 0x8000
    cart[offset:offset + len(code)] = code
    return bytes(cart)


def extracted(folder: Path, song: int) -> dict:
    """Notes by voice, with address, seconds, length in seconds, and the controllers that hold when they start."""
    addresses, voice = defaultdict(list), None
    for line in next((folder / "txt").glob(f"{song:02X} - *")).read_text(encoding="latin-1").splitlines():
        if line.startswith("    Voice "):
            voice = int(line.split()[1].rstrip(":"))
        elif found := LISTED.match(line):
            addresses[voice].append((int(found[1], 16) + len(found[2].split()) - 1, found[3] == "Perc"))
    midi = next((folder / "mid").glob(f"{song:02X} - *.mid"))
    ticks_per_beat = int.from_bytes(midi.read_bytes()[12:14], "big")
    tracks, tempos = defaultdict(list), []
    for track, tick, status, data in midi_events(midi):
        tracks[track].append((tick, status, data))
        if status == 0xFF and data[0] == 0x51:
            tempos.append((tick, int.from_bytes(data[2:5], "big")))

    def seconds(tick):
        total, previous, tempo = 0.0, 0, 500000
        for time, value in tempos:
            if time >= tick:
                break
            total += (time - previous) * tempo
            previous, tempo = time, value
        return (total + (tick - previous) * tempo) / ticks_per_beat / 1e6

    notes = {}
    for events in tracks.values():
        name = next((data[2:].decode("latin-1") for _, status, data in events if status == 0xFF and data[0] == 3), "")
        if not name.startswith("Voice "):
            continue
        voice, control, program, found, sounding = int(name.split()[1]), {}, None, [], defaultdict(list)
        # A note gets the controllers that are set on its first tick
        for tick, status, data in sorted(events, key=lambda e: (e[0], e[1] >> 4 in (8, 9))):
            if status >> 4 == 11:
                control[data[0]] = data[1]
            elif status >> 4 == 12:
                program = data[0]
            elif status >> 4 == 9 and data[1]:
                note = {"tick": tick, "note": data[0], "velocity": data[1], "end": tick,
                        "volume": 127 if status & 15 == 9 else control.get(7), "pan": control.get(10), "program": program}
                sounding[data[0]].append(note)
                found.append(note)
            elif status >> 4 in (8, 9) and sounding[data[0]]:
                sounding[data[0]].pop(0)["end"] = tick
        if len(found) != len(addresses[voice]):
            raise ValueError(f"voice {voice}: {len(addresses[voice])} notes in the listing, {len(found)} in the MIDI file")
        for note, (address, percussion) in zip(found, addresses[voice]):
            note.update(offset=address, percussion=percussion, on=seconds(note["tick"]), length=seconds(note["end"]) - seconds(note["tick"]))
        notes[voice] = found
    return {"notes": notes, "length": max((n["on"] + n["length"] for v in notes.values() for n in v), default=0)}


def check_song(name: str, rom: Path, folder: Path, output: Path, mame: Path, ipl: bytes, song: int) -> dict:
    game = GAMES[name]
    trace_file = output / f"{song:02x}" / "trace.txt"
    try:
        ours = extracted(folder, song)
        if not trace_file.is_file():
            with tempfile.TemporaryDirectory(prefix="gme-") as scratch:
                stage = Path(scratch) / "publish"
                stage.mkdir()
                run_capture(Path(scratch), stage, boot_cart(game, rom, song), mame=mame, ipl=ipl, seconds=ours["length"] * 1.1 + 3,
                            wav=False, driver=game["note"], driver_bytes=0xFE00, song_bytes=1)  # All memory from $0200
                trace_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(stage / "trace.txt", trace_file)
        trace = read_trace(trace_file.read_text(encoding="ascii"), game["note"]["pc"], 0)
    except (RuntimeError, OSError, ValueError, StopIteration) as error:
        return {"song": song, "status": f"failed: {error!r}"[-300:]}
    played, effects = defaultdict(list), 0
    for note in trace["notes"]:
        if note["command_offset"] is None:
            effects += 1  # No note command: a sound effect of the driver, such as the wind in F-Zero 11
            continue
        played[note["voice"]].append((note["on"], note["command_offset"], note))
    result, pairs = compare(played, {v: [(n["on"], n["offset"], n) for n in notes] for v, notes in ours["notes"].items()})
    keys, lengths, levels = Counter(), [], []
    memory = bytes(0x200) + trace["memory"]["driver"]
    directory = next(value for _, register, value in reversed(trace["shared"]) if register == 0x5D) * 256
    samples, uses, pitches = {}, Counter(), defaultdict(Counter)
    addresses = game["samples"](rom.read_bytes(), song) if "samples" in game else None
    for voice, (_, _, note), (_, _, event) in pairs:
        if not event["percussion"]:
            keys[event["note"] - (note["key"] + 128) % 256 + 128] += 1
        sample = addresses[note["srcn"]] if addresses else note["srcn"]
        uses[sample, f"drum {event['note']}" if event["percussion"] else f"program {event['program']}"] += 1
        if sample not in samples:
            entry = directory + 4 * note["srcn"]
            pcm, loop = decode_brr(memory, *(int.from_bytes(memory[entry + i:entry + i + 2], "little") for i in (0, 2)))
            samples[sample] = (array("f", pcm).tobytes(), loop)
        if not event["percussion"] and note["pitch"]:
            pitches[sample][event["note"], note["pitch"][0 if note["key_on"] or len(note["pitch"]) < 2 else 1][1]] += 1
        if note["off"]:
            lengths.append((round(1000 * (event["length"] - (note["off"] - note["on"])), 1), voice, event["offset"], round(note["on"], 2)))
        volumes = [loudness(v) for time, v in note["volume"] if not note["off"] or time < note["off"]]
        audible = next((v for v in volumes if sum(v) >= 6), None)
        if audible:
            levels.append([voice, event["offset"], event["pan"], round(audible[1] / sum(audible), 3), event["velocity"],
                           event["volume"], max(map(sum, volumes)), note["srcn"], round(note["on"], 2)])
    off = sorted((l for l in lengths if abs(l[0]) > 30), key=lambda l: -abs(l[0]))
    result.update(song=song, status="ok", effects=effects, keys=dict(keys), lengths_off=len(off), worst_lengths=off[:5], levels=levels,
                  samples=samples, uses=uses, pitches=pitches)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=GAMES)
    parser.add_argument("rom", type=Path)
    parser.add_argument("extracted", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda v: int(v, 16))
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    ipl, _ = _extract_ipl(Path(os.environ["GME_SNES9X"]), IPL_OFFSET)
    work = partial(check_song, args.game, args.rom, args.extracted, args.output, Path(os.environ["GME_MAME"]), ipl)
    results = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for r in pool.map(work, args.songs or GAMES[args.game]["songs"]):
            results.append(r)
            if r["status"] != "ok":
                print(f"{r['song']:02X} {r['status']}")
                continue
            print(f"{r['song']:02X} driver {r['driver_notes']}, ours {r['our_notes']}, matched {r['matched']}, mismatches {r['mismatches'][:3]}\n"
                  f"   tempo ratio {r.get('tempo_ratio')}, late {r.get('late')} (worst {r.get('worst_ms')} ms at {r.get('worst_at')}), "
                  f"key difference {r['keys']}, lengths off {r['lengths_off']} {r['worst_lengths'][:2]}")
    # Pan and level over all songs: notes with one pan should have one share on the right, as with snes_level_check.py
    rows = [row for r in results if r["status"] == "ok" for row in r["levels"]]
    shares, ratios = defaultdict(list), defaultdict(list)
    for _, _, pan, share, velocity, volume, level, _, _ in rows:
        shares[pan].append(share)
        if velocity and volume:
            ratios[pan].append((velocity * volume / 127) ** 2 / (level * math.hypot(share, 1 - share)))
    # Loudness that our velocity and CC7 give, against the loudest volume of the note: the same for all notes if we are right
    scale = statistics.median(r for v in ratios.values() for r in v)
    wrong = sum(not 0.8 < r / scale < 1.25 for v in ratios.values() for r in v)
    print(f"Loudness: {wrong} of {sum(map(len, ratios.values()))} notes differ by over a quarter")
    print("CC10: share on the right (min, median, max), notes")
    for pan in sorted(shares, key=lambda p: -1 if p is None else p):
        print(f"  {pan}: {min(shares[pan])} {statistics.median(shares[pan])} {max(shares[pan])} {len(shares[pan])}")
    # What each sample becomes, and how far it sounds from the note we write, as in snes_octaves.py
    samples, uses, pitches = {}, defaultdict(Counter), defaultdict(Counter)
    for r in results:
        if r["status"] == "ok":
            samples.update(r.pop("samples"))
            for (sample, use), count in r.pop("uses").items():
                uses[sample][use] += count
            for sample, notes in r.pop("pitches").items():
                pitches[sample].update(notes)
    print("Sample: semitones from our note to the sound (share of notes that agree), share of odd harmonics, range, use")
    for sample in sorted(uses):
        text = ""
        if notes := pitches[sample]:
            offset, agree, odd = measure(((sample, samples[sample]), notes))
            keys = [note for note, _ in notes]
            text = f"{'no pitch' if offset is None else f'{offset:+.1f}'} ({agree / notes.total():.0%}), odd {odd:.0%}, {min(keys)}-{max(keys)}, "
        print(f"  {sample:02X}: {text}{', '.join(f'{use}: {n}' for use, n in uses[sample].most_common())}")
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
