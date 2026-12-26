"""Capture how the FF6 sound driver plays a song, and turn one instrument's part into a sequence recipe.

MAME runs the game's own sound loader (C5:0000) and driver from the pinned ROM; only the boot code is
replaced, to start one song. snes/capture_sequence.lua logs every S-DSP register write and every note the
driver starts. A write that isn't in the trace can't affect the sound, so the trace also shows whether an
excerpt uses anything a recipe can't express; build_sequence_source() then refuses it and says why.

Trace lines, with times in seconds of emulated time:
    M name bytes                       memory at the first key-on: the driver code and the song data
    D time register value applied      S-DSP write; applied differs for muted voices and removed echo
    N time x key pointer pc            driver voice X starts a note (or a slide, at another pc)
    E time writes notes status         end of the capture
"""
from __future__ import annotations

import argparse
from array import array
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import wave

from .ff6_samples import PAYLOAD_SIZE, SUPPORTED_PAYLOAD_SHA256, _hash as _sha256_bytes, extract_ff6_sample
from .native_rendering import _resolve_mame
from .origin_probes import build_rom_sample_probe
from .pitch import calibrate_manifest_pitch
from .rendering import _sha256, _staging_directory
from .review import _canonical, _digest, build_review_package
from .sequence_rendering import render_sequence_preview
from .snes_rendering import _extract_ipl, render_snes_spc_probe

VERSION = "instrument-native-sequence/v1"
SONG_COUNT = 0x55
DRIVER_BLOCK, DRIVER_ADDRESS, SONG_TABLE, SONG_ADDRESS = 0x5070E, 0x0200, 0x53E96, 0x1C00
NOTE_PC, SLIDE_PC = 0x041E, 0x04EC
# How snes/capture_sequence.lua finds a new note: $F761+X gets its key (or the target of a slide), $02+X is its pointer
FF6_NOTES = {"first": 0xF761, "size": 16, "pc": 0, "voice": 0, "pointer": 0x02, "octave": 0, "song": SONG_ADDRESS}
SAMPLE_RATE = 44100
MERGE_SECONDS = 0.0005  # The driver writes the two halves of a pitch or volume this close together
_SCRIPT = Path(__file__).resolve().parents[1] / "snes" / "capture_sequence.lua"


def _read_rom(path: Path) -> tuple[bytes, int]:
    data = path.read_bytes()
    header_bytes = len(data) - PAYLOAD_SIZE
    if header_bytes not in (0, 512) or _sha256_bytes(data[header_bytes:]) != SUPPORTED_PAYLOAD_SHA256:
        raise ValueError("unsupported FF6 ROM")
    return data[header_bytes:], header_bytes


def _block(payload: bytes, offset: int) -> tuple[int, bytes]:
    """Read a block with a length word. Returns the offset of its data, and the data."""
    length = int.from_bytes(payload[offset:offset + 2], "little")
    return offset + 2, payload[offset + 2:offset + 2 + length]


def _song_block(payload: bytes, song_id: int) -> tuple[int, bytes]:
    entry = SONG_TABLE + 3 * song_id
    return _block(payload, int.from_bytes(payload[entry:entry + 3], "little") & 0x3FFFFF)


def _boot_code(song_id: int) -> bytes:
    """65816 code: native mode, stack, C5:0000 (load driver), sound command 10 (play song), stop."""
    return bytes.fromhex("78 18 fb c2 30 a2 ff 1f 9a a9 00 00 5b e2 20 4b ab 9c 00 42 22 00 00 c5 a9 10 8d 00 13"
                         f"a9 {song_id:02x} 8d 01 13 a9 ff 8d 02 13 22 04 00 c5 db")


def run_capture(scratch: Path, stage: Path, cart: bytes, *, mame: Path, ipl: bytes, seconds: float, driver: dict,
                driver_bytes: int, song_bytes: int, dry: bool = False, muted: int = 0, wav: bool = True,
                script: Path = _SCRIPT, extra_env: dict | None = None) -> None:
    """Run a cartridge in MAME with snes/capture_sequence.lua. Writes trace.txt, and capture.wav if asked, to stage."""
    (scratch / "roms" / "snes").mkdir(parents=True)
    (scratch / "roms" / "snes" / "spc700.rom").write_bytes(ipl)
    (scratch / "song.sfc").write_bytes(cart)
    argv = [str(mame), "snes", "-noreadconfig", "-nowriteconfig", "-rompath", str(scratch / "roms"),
            "-cart", str(scratch / "song.sfc"), "-autoboot_script", str(script), "-autoboot_delay", "0",
            "-video", "none", "-sound", "none", "-nothrottle", "-samplerate", str(SAMPLE_RATE)]
    if wav:
        argv += ["-wavwrite", str(stage / "capture.wav")]
    for flag in ("homepath", "cfg_directory", "nvram_directory", "input_directory", "state_directory",
                 "snapshot_directory", "diff_directory", "comment_directory"):
        (scratch / flag).mkdir()
        argv += ["-" + flag, str(scratch / flag)]
    env = dict(os.environ, GME_SEQ_TRACE=str(stage / "trace.txt"), GME_SEQ_SECONDS=str(seconds),
               GME_SEQ_DRY=str(int(dry)), GME_SEQ_MUTED_VOICES=str(muted),
               GME_SEQ_DRIVER_BYTES=str(driver_bytes), GME_SEQ_SONG_BYTES=str(song_bytes),
               **{f"GME_SEQ_NOTE_{name.upper()}": str(value) for name, value in driver.items()}, **(extra_env or {}))
    run = subprocess.run(argv, cwd=scratch, env=env, capture_output=True, text=True, check=False,
                         timeout=60 + 2 * seconds)
    if run.returncode or not (stage / "trace.txt").is_file():
        raise RuntimeError(f"MAME failed: {run.stdout!r}; {run.stderr!r}")


def capture_ff6_sequence(rom_path, song_id: int, *, seconds: float, mame_path, ipl_source_path,
                         ipl_source_offset: int = 0x89878, voices=range(8), dry: bool = True, output_dir) -> dict:
    """Play a song from its start and publish trace.txt, capture.wav and manifest.json.

    Only the given voices are audible. The driver runs all of them, so the timing doesn't change.
    seconds counts from the first key-on.
    """
    if type(song_id) is not int or not 0 <= song_id < SONG_COUNT:
        raise ValueError("song_id must be an integer from 0 through 84")
    voices = sorted(set(voices))
    if not voices or any(type(v) is not int or not 0 <= v <= 7 for v in voices):
        raise ValueError("voices must be integers from 0 through 7")
    if type(seconds) not in (int, float) or not 0 < seconds <= 1200:
        raise ValueError("seconds must be positive and at most 1200")
    rom, mame, ipl_source = (Path(p).resolve(strict=True) for p in (rom_path, _resolve_mame(mame_path), ipl_source_path))
    payload, header_bytes = _read_rom(rom)
    _, driver = _block(payload, DRIVER_BLOCK)
    song_offset, song = _song_block(payload, song_id)
    boot = int.from_bytes(payload[0xFFFC:0xFFFE], "little")
    code = _boot_code(song_id)
    cart = bytearray(payload)
    cart[boot:boot + len(code)] = code
    ipl, ipl_hash = _extract_ipl(ipl_source, ipl_source_offset)
    bound = {path: _sha256(path) for path in (rom, mame, _SCRIPT)}
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    muted = sum(1 << v for v in range(8) if v not in voices)
    with _staging_directory(output.parent) as scratch:
        stage = scratch / "publish"
        stage.mkdir()
        run_capture(scratch, stage, bytes(cart), mame=mame, ipl=ipl, seconds=seconds, driver=FF6_NOTES, driver_bytes=len(driver),
                    song_bytes=len(song), dry=dry, muted=muted)
        trace = read_trace((stage / "trace.txt").read_text(encoding="ascii"))
        if trace["memory"].get("driver") != driver or trace["memory"].get("song") != song:
            raise RuntimeError("the driver or song in SPC RAM differs from the ROM")
        if any(_sha256(path) != digest for path, digest in bound.items()):
            raise RuntimeError("capture input changed during the run")
        manifest = {
            "schema_version": "snes-sequence-capture/v1", "song_id": song_id,
            "rom": {"path": str(rom), "sha256": bound[rom], "header_bytes": header_bytes},
            "song": {"file_offset": header_bytes + song_offset, "length_bytes": len(song), "sha256": _sha256_bytes(song)},
            "driver_sha256": _sha256_bytes(driver),
            "mame": {"path": str(mame), "sha256": bound[mame]}, "script_sha256": bound[_SCRIPT],
            "ipl_source": {"path": str(ipl_source), "sha256": ipl_hash, "offset": ipl_source_offset},
            "conditions": {"seconds": seconds, "audible_voices": voices, "echo_removed": dry,
                           "boot_code": {"offset": boot, "bytes_hex": code.hex()}, "sample_rate": SAMPLE_RATE},
            "trace": {"file": "trace.txt", "sha256": _sha256(stage / "trace.txt")},
            "wav": {"file": "capture.wav", "sha256": _sha256(stage / "capture.wav")}}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        stage.rename(output)
    return manifest


def read_trace(text: str, note_pc: int = NOTE_PC, song_address: int = SONG_ADDRESS,
               fade_gain: int | None = None) -> dict:
    """Read a trace into memory blocks, notes and the writes to registers that all voices share.

    Each note has the driver voice, the times of key-on and key-off (None if it still sounds at the end), the
    driver's key, the offset of its command in the song data, the sample directory entry (srcn), the envelope
    registers, and curves of pitch and volume writes. A note without its own key-on is slurred: it changes the
    pitch of the sounding note. With fade_gain, writing that value to a GAIN register also ends the note (FF2).
    """
    lines = [line.split() for line in text.splitlines()]
    if not lines or lines[-1][0] != "E" or lines[-1][4:] != ["ok"]:
        raise RuntimeError(f"incomplete sequence trace: {' '.join(lines[-1]) if lines else 'empty'}")
    memory, registers, notes, shared = {}, [0] * 128, [], []
    current, waiting = [None] * 8, [None] * 8
    counted = {"D": 0, "N": 0}

    def curve_points(note, time):
        base = note["voice"] * 16
        for name, value in (("pitch", registers[base + 2] | (registers[base + 3] & 0x3F) << 8),
                            ("volume", (registers[base], registers[base + 1]))):
            curve = note[name]
            if curve and curve[-1][1] == value:
                continue
            if curve and time - curve[-1][0] < MERGE_SECONDS and len(curve) > 1:
                curve[-1] = (curve[-1][0], value)
            else:
                curve.append((time, value))

    def start(voice, time, key_on):
        base = voice * 16
        command = waiting[voice]
        waiting[voice] = None
        note = {"voice": voice, "on": time, "off": None, "key_on": key_on,
                "key": command and command["key"], "command_offset": command and command["offset"],
                "command_time": command and command["time"], "srcn": registers[base + 4],
                "envelope": tuple(registers[base + 5:base + 8]), "pitch": [], "volume": []}
        # The driver writes the new pitch just before the key-on, or instead of it
        previous = current[voice]
        if previous:
            if previous["off"] is None:
                previous["off"] = time
            for name in ("pitch", "volume"):
                if command:
                    moved = [p for p in previous[name][1:] if p[0] >= command["time"]]
                    del previous[name][len(previous[name]) - len(moved):]
                    if not key_on:
                        note[name] = [(time, previous[name][-1][1]), *moved]
        if key_on or not previous:
            curve_points(note, time)
        notes.append(note)
        current[voice] = note

    for fields in lines[:-1]:
        kind = fields[0]
        if kind == "M":
            memory[fields[1]] = bytes.fromhex(fields[2])
            continue
        counted[kind] += 1
        time = float(fields[1])
        if kind == "N":
            x, key, pointer, pc = (int(v, 16) for v in fields[2:])
            if pc == note_pc and x < 16:
                voice = x // 2
                waiting[voice] = {"time": time, "key": key, "offset": pointer - 1 - song_address}
            elif pc not in (note_pc, SLIDE_PC):
                raise RuntimeError(f"unknown code writes a note key at {pc:04x}")
            continue
        register, value = int(fields[2], 16), int(fields[3], 16)
        if register > 127:
            continue
        if register == 0x4C:
            # Written once per driver loop, so it says for each waiting note if it has a key-on
            for voice, command in enumerate(waiting):
                if value >> voice & 1:
                    start(voice, time, True)
                elif command:
                    if current[voice] and current[voice]["off"] is None:
                        start(voice, command["time"], False)
                    waiting[voice] = None
            continue
        if register == 0x5C:
            for voice in range(8):
                if value >> voice & 1 and current[voice] and current[voice]["off"] is None:
                    current[voice]["off"] = time
            continue
        if registers[register] != value and register & 15 >= 12:
            shared.append((time, register, value))
        registers[register] = value
        voice = register >> 4
        note = current[voice]
        if register & 15 < 8 and note and note["off"] is None:
            if register & 15 == 7 and value == fade_gain:
                note["off"] = time
                continue
            if register & 15 < 4:
                curve_points(note, time)
            elif register & 15 > 4 and tuple(registers[voice * 16 + 5:voice * 16 + 8]) != note["envelope"]:
                note["envelope_changed"] = True
    end = lines[-1]
    if [counted["D"], counted["N"]] != [int(end[2]), int(end[3])]:
        raise RuntimeError("sequence trace lost lines")
    return {"memory": memory, "notes": sorted(notes, key=lambda n: (n["on"], n["voice"])), "shared": shared,
            "end": float(end[1])}


def calibrate_sample(rom_path, sample_id: int, register: int, *, mame_path, ipl_source_path, output_dir) -> dict:
    """Measure the pitch of a sample at a pitch register, checked by measuring again an octave away."""
    output = Path(output_dir).resolve()
    output.mkdir(parents=True)
    metadata, _ = extract_ff6_sample(rom_path, sample_id)
    path = output / "sample.json"
    path.write_text(json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8")
    measured = []
    for value in (register, register * 2 if register < 0x1000 else register // 2):
        probe = output / f"probe-{value:04x}"
        build_rom_sample_probe(path, output_dir=probe, pitch_register=value)
        render_snes_spc_probe(probe / "sample.spc", mame_path=mame_path, output_dir=probe / "render",
                              source_record_id=metadata["record_id"], pitch_register=value, hold_frames=60,
                              tail_frames=5, ipl_source_path=ipl_source_path)
        manifest = next((probe / "render").glob("*.manifest.json"))
        result = calibrate_manifest_pitch(manifest)
        measured.append({"pitch_register": value, "status": result["status"], "f0_hz": result["f0_hz"],
                         "evidence": result["evidence"], "render_manifest": {"path": str(manifest), "sha256": _sha256(manifest)}})
    calibration = {"sample_id": sample_id, "measurements": measured, "status": "abstain", "hz_per_register_unit": None}
    if all(m["status"] == "calibrated" for m in measured):
        units = [m["f0_hz"] / m["pitch_register"] for m in measured]
        if abs(1200 * math.log2(units[1] / units[0])) <= 25:
            calibration.update(status="calibrated", hz_per_register_unit=units[0])
    return calibration


def _render_context(usage: dict, song_id: int) -> dict:
    return next(c for r in usage["records"]
                for c in r["observation"]["usage"]["provenance"]["parameters"]["sequence_render_contexts"]
                if c["sequence_id"] == song_id)


def _tick_seconds(context: dict, tick: int) -> float:
    """Convert the converter's MIDI ticks to seconds."""
    total, previous, tempo = 0.0, 0, context["default_microseconds_per_quarter"]
    for boundary, value in sorted((t["tick"], t["microseconds_per_quarter"]) for t in context["tempo_events"]):
        if boundary > tick:
            break
        total += (boundary - previous) * tempo
        previous, tempo = boundary, value
    return (total + (tick - previous) * tempo) / context["ticks_per_quarter"] / 1e6


def _native_vs_converter(trace: dict, usage: dict, song_id: int, file_offset: int) -> dict:
    """Compare the notes the driver plays with the converter's, voice by voice, by ROM address."""
    context = _render_context(usage, song_id)
    converted = [[] for _ in range(8)]
    for record in usage["records"]:
        for sequence in record["observation"]["usage"]["sequences"]:
            if sequence["sequence_id"] == song_id:
                for note in sequence["note_occurrences"]:
                    converted[note["track_id"]].append((note["time"]["value"], note))
    pairs, mismatches = [], []
    for voice in range(8):
        expected = sorted(converted[voice], key=lambda item: item[0])
        played = [n for n in trace["notes"] if n["voice"] == voice]
        for index, note in enumerate(played):
            offset = note["command_offset"]
            if index >= len(expected):
                break  # The converter stops after its last pass through the song
            tick, other = expected[index]
            if offset is None or file_offset + offset != other["provenance"]["location"]["offset"]:
                mismatches.append({"voice": voice, "index": index, "native_seconds": note["on"]})
                break
            gate = other["provenance"]["parameters"]["render_context"]["gate_duration_ticks"]
            begin = _tick_seconds(context, tick)
            pairs.append((note, other, begin, _tick_seconds(context, tick + gate) - begin))
    result = {"matched_notes": len(pairs), "first_mismatch_per_voice": mismatches, "origin_seconds": None}
    if pairs:
        origin = statistics.median(note["on"] - start for note, _, start, _ in pairs)
        starts = [abs(note["on"] - start - origin) for note, _, start, _ in pairs]
        gates = [note["off"] - note["on"] - gate for note, _, _, gate in pairs if note["off"]]
        result.update(origin_seconds=origin, start_error_seconds={"median": statistics.median(starts), "max": max(starts)},
                      gate_native_minus_converter_seconds=gates and {"median": statistics.median(gates), "min": min(gates), "max": max(gates)})
    result["pairs"] = pairs
    return result


def _write_excerpt(capture: Path, target: Path, start: float, frames: int) -> None:
    """Cut an excerpt and mix it to the same sound in both channels."""
    with wave.open(str(capture), "rb") as source:
        if source.getparams()[:3] != (2, 2, SAMPLE_RATE):
            raise RuntimeError("unexpected capture format")
        source.setpos(round(start * SAMPLE_RATE))
        pcm = array("h", source.readframes(frames))
    if sys.byteorder != "little":
        pcm.byteswap()
    if len(pcm) != frames * 2:
        raise RuntimeError("the capture ends before the excerpt")
    mono = [round((left + right) / 2) for left, right in zip(pcm[::2], pcm[1::2])]
    out = array("h", (value for value in mono for _ in range(2)))
    if sys.byteorder != "little":
        out.byteswap()
    with wave.open(str(target), "wb") as stream:
        stream.setparams((2, 2, SAMPLE_RATE, 0, "NONE", ""))
        stream.writeframes(out.tobytes())


def _shared_value(trace: dict, register: int, start: float, end: float) -> set[int]:
    """All values a shared register holds during an excerpt."""
    values, before = set(), 0
    for time, number, value in trace["shared"]:
        if number == register and time < end:
            if time <= start:
                before = value
            else:
                values.add(value)
    return values | {before}


def build_sequence_source(capture_dir, usage_path, *, source_record_id: str, calibration: dict, duration: float,
                          output_dir, release_guard_seconds: float = 0.25) -> dict:
    """Bind an instrument's part in a capture to its usage record, and write a recipe if it is complete.

    The excerpt starts at the instrument's first note. source.json always says what was found; recipe.json is
    written only when blocking_reasons is empty.
    """
    capture_dir, usage_path = Path(capture_dir).resolve(strict=True), Path(usage_path).resolve(strict=True)
    capture = json.loads((capture_dir / "manifest.json").read_text(encoding="utf-8"))
    for name in ("trace", "wav"):
        if _sha256(capture_dir / capture[name]["file"]) != capture[name]["sha256"]:
            raise ValueError(f"capture {name} hash mismatch")
    trace = read_trace((capture_dir / "trace.txt").read_text(encoding="ascii"))
    usage = json.loads(usage_path.read_text(encoding="utf-8"))
    record = next((r for r in usage["records"] if r["record_id"] == source_record_id), None)
    if record is None or calibration["sample_id"] != record["identity"]["source_instrument_id"]:
        raise ValueError("usage record not found, or the calibration is for another sample")
    srcn = record["identity"]["source_patch_command"]
    song_id = capture["song_id"]
    comparison = _native_vs_converter(trace, usage, song_id, capture["song"]["file_offset"])
    pairs = {id(note): (other, start, gate) for note, other, start, gate in comparison.pop("pairs")}
    used = [n for n in trace["notes"] if n["srcn"] == srcn]
    if not used:
        raise ValueError("the capture has no notes of this instrument")
    start = used[0]["on"]
    end = min(start + duration, trace["end"])
    ticks = math.floor((end - start) * 1000)
    end = start + ticks / 1000
    notes = [n for n in used if start <= n["on"] < end - 0.01]
    voices = sorted({n["voice"] for n in notes})

    reasons = set()
    if set(capture["conditions"]["audible_voices"]) != set(voices):
        reasons.add("capture_must_play_exactly_the_voices_of_this_instrument")
    if any(n["voice"] in voices and n["srcn"] != srcn and n["on"] < end and (n["off"] or trace["end"]) > start
           for n in trace["notes"]):
        reasons.add("another_instrument_plays_on_the_same_voices")
    if not capture["conditions"]["echo_removed"]:
        reasons.add("echo_not_expressible")
    for register, reason in ((0x3D, "noise_not_expressible"), (0x2D, "pitch_modulation_not_expressible")):
        if any(value >> v & 1 for value in _shared_value(trace, register, start, end) for v in voices):
            reasons.add(reason)
    masters = {r: _shared_value(trace, r, start, end) for r in (0x0C, 0x1C)}
    if any(len(values) != 1 for values in masters.values()):
        reasons.add("master_volume_changes")
    if len({n["envelope"] for n in notes}) != 1 or any(n.get("envelope_changed") for n in notes):
        reasons.add("instrument_envelope_changes")
    if not notes[0]["key_on"]:
        reasons.add("excerpt_starts_inside_a_slur")
    if any(id(n) not in pairs for n in notes):
        reasons.add("notes_differ_from_usage_record")
    if calibration["status"] != "calibrated":
        reasons.add("sounding_pitch_not_grounded")

    def level(volume):
        return sum(abs(v - 256 if v > 127 else v) for v in volume) / 2

    loudest = max((level(v) for n in notes for _, v in n["volume"]), default=0)
    if not loudest:
        reasons.add("silent")
    def sounding(register):
        return 69 + 12 * math.log2(max(register, 1) * calibration["hz_per_register_unit"] / 440)

    grounded = calibration["status"] == "calibrated"
    rows, slurs = [], []
    for index, note in enumerate(notes):
        row = {"event_id": f"note-{index:05d}", "voice": note["voice"], "slurred": not note["key_on"],
               "start_seconds": round(note["on"] - start, 6),
               "duration_seconds": round(min(note["off"] or end, end) - note["on"], 6),
               "pitch_register": note["pitch"][0 if note["key_on"] or len(note["pitch"]) < 2 else 1][1],
               "volume_left_right": list(note["volume"][0][1]), "driver_key": note["key"],
               "command_file_offset": capture["song"]["file_offset"] + note["command_offset"]
               if note["command_offset"] is not None else None}
        if grounded:
            row["sounding_midi_note"] = round(sounding(row["pitch_register"]), 3)
        if id(note) in pairs:
            row["sequence_note"] = pairs[id(note)][0]["raw_sequence_note"]
        rows.append(row)
        if note["key_on"]:
            slurs.append((row["event_id"], [note]))
        else:
            next(chain for _, chain in reversed(slurs) if chain[0]["voice"] == note["voice"]).append(note)

    events = []
    for event_id, chain in slurs if grounded and loudest else []:
        # A slur is one key-on, so it becomes one note with a pitch curve
        on, off = chain[0]["on"], min(chain[-1]["off"] or end, end)
        pitch = sounding(chain[0]["pitch"][0][1])
        midi_note = round(pitch)

        def curve(name, convert, chain=chain, on=on, off=off):
            points = {}
            for time, value in (point for note in chain for point in note[name]):
                if time < off:
                    points[max(0, round(time - on, 6))] = convert(value)
            return sorted(points.items())

        cents = curve("pitch", lambda register, pitch=pitch: round(100 * (sounding(register) - pitch), 3))
        # CC 11 is squared by SoundFont synthesizers, so its square root follows the amplitude
        volume = curve("volume", lambda value: round(127 * math.sqrt(level(value) / loudest)))
        residual = 100 * (pitch - midi_note)
        if not 0 <= midi_note <= 127 or any(abs(value + residual) > 200 for _, value in cents):
            reasons.add("pitch_range_exceeds_bend")
        events.append({"event_id": event_id, "midi_note": midi_note, "start_seconds": round(on - start, 6),
                       "duration_seconds": round(off - on, 6), "velocity": 100, "relative_level_db": 0,
                       "residual_cents": round(residual, 3),
                       "pitch_curve": [{"time_seconds": t, "cents": c} for t, c in cents],
                       "expression_curve": [{"time_seconds": t, "value_0_127": v} for t, v in volume]})

    offsets = [row["sounding_midi_note"] - row["sequence_note"] for row in rows if "sequence_note" in row and "sounding_midi_note" in row]
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with _staging_directory(output.parent) as scratch:
        stage = scratch / "publish"
        stage.mkdir()
        _write_excerpt(capture_dir / "capture.wav", stage / "source.wav", start, (SAMPLE_RATE * ticks + 999) // 1000)
        audio = _sha256(stage / "source.wav")
        context = {"source_record_id": source_record_id, "source_audio_sha256": audio,
                   "capture_context_sha256": _digest({"capture": capture, "start": start, "ticks": ticks,
                                                      "calibration": calibration, "usage_sha256": _sha256(usage_path)})}
        manifest = {
            "schema_version": VERSION, "source_record_id": source_record_id, "status": "blocked" if reasons else "ready",
            "blocking_reasons": sorted(reasons), "source_context": context, "capture": capture,
            "capture_directory": str(capture_dir), "usage": {"path": str(usage_path), "sha256": _sha256(usage_path)},
            "excerpt": {"start_seconds": start, "duration_seconds": ticks / 1000, "voices": voices, "srcn": srcn,
                        "envelope_registers": list(notes[0]["envelope"]),
                        "master_volume": {str(r): sorted(v) for r, v in masters.items()}},
            "calibration": calibration, "converter_comparison": comparison,
            "sounding_minus_sequence_semitones": {"median": statistics.median(offsets), "min": min(offsets),
                                                  "max": max(offsets)} if offsets else None,
            "normalization": ["Other voices are silent and echo is removed in the capture; the driver runs unchanged.",
                              "Both channels hold the mean of left and right, so panning is removed.",
                              "Note lengths run from key-on to key-off. The envelope belongs to the instrument and isn't in the recipe."],
            "wav": {"file": "source.wav", "sha256": audio}, "notes": rows}
        (stage / "source.json").write_bytes(_canonical(manifest))
        if not reasons:
            recipe = {
                "schema_version": "instrument-sequence-recipe/v1", "source_record_id": source_record_id,
                "source": {"path": "source.json", "sha256": _sha256(stage / "source.json")},
                "provenance": {
                    "context": f"FF6 song {song_id:02X}, one instrument, played by the game's own driver in MAME",
                    "basis": "every S-DSP register write in the excerpt; echo and panning removed from both sides",
                    "timing_basis": "logged key-on and key-off times", "effects_complete": True,
                    "pitch_basis": "logged pitch registers times the measured pitch of the sample",
                    "source_sequence_audio": {"path": "source.wav", "sha256": audio}, "source_context": context,
                    "release_guard_seconds": release_guard_seconds},
                "events": events, "end_seconds": ticks / 1000}
            (stage / "recipe.json").write_bytes(_canonical(recipe))
        stage.rename(output)
    return manifest


def build_sequence_review(source_dir, programs, *, soundfont_path, fluidsynth_path, output_dir) -> dict:
    """Render General MIDI candidates for a ready source and publish a blind review package."""
    source_dir, output = Path(source_dir).resolve(strict=True), Path(output_dir).resolve()
    source = json.loads((source_dir / "source.json").read_text(encoding="utf-8"))
    if source["status"] != "ready":
        raise ValueError(f"the source is blocked: {', '.join(source['blocking_reasons'])}")
    output.mkdir(parents=True)

    def ref(path):
        return {"path": str(path), "sha256": _sha256(path)}

    candidates = []
    for index, program in enumerate(programs, 1):
        render = output / f"render-{program:03d}"
        preview = render_sequence_preview(source_dir / "recipe.json", program_0based=program, soundfont_path=soundfont_path,
                                          fluidsynth_path=fluidsynth_path, output_dir=render)
        candidates.append({
            "candidate_id": f"option-{index:02d}", "source_record_id": source["source_record_id"],
            "render_manifest": ref(render / "manifest.json"), "route": {"kind": "gm_program", "program_0based": program},
            "paired_wavs": {"source": ref(source_dir / "source.wav"), "candidate": ref(render / preview["wav"]["file"])},
            "render_provenance": {"context": "Song excerpt captured from the game's driver, against a render of its recipe",
                                  "gain_matching": "raw_inputs_normalized_by_review"}})
    evidence = ref(source_dir / "source.json")
    spec = {"schema_version": "instrument-review-spec/v1", "source_record_id": source["source_record_id"],
            "case_id": f"ff6-song-{source['capture']['song_id']:02x}-sample-{source['calibration']['sample_id']:02x}",
            "blind": True, "ordering_seed": source["capture"]["song_id"], "source": evidence, "analysis": evidence,
            "diagnostics": evidence, "candidates": candidates}
    (output / "spec.json").write_bytes(_canonical(spec))
    return build_review_package(output / "spec.json", output / "package")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rom", type=Path)
    parser.add_argument("usage", type=Path, help="written by snes/ff3/ff3mus.pl --instrument-usage")
    parser.add_argument("--song", required=True, type=lambda v: int(v, 0))
    parser.add_argument("--sample", required=True, type=lambda v: int(v, 0), help="global sample number")
    parser.add_argument("--seconds", type=float, default=10, help="length of the excerpt")
    parser.add_argument("--mame", default=os.environ.get("GME_MAME", "mame"))
    parser.add_argument("--ipl-source", default=os.environ.get("GME_SNES9X"))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--program", type=int, action="append", help="also review this GM program (from 0); repeatable")
    parser.add_argument("--soundfont", default=os.environ.get("GME_SOUNDFONT"))
    parser.add_argument("--fluidsynth", default=os.environ.get("GME_FLUIDSYNTH", "fluidsynth"))
    args = parser.parse_args(argv)
    result = prepare_sequence_source(args.rom, args.usage, song_id=args.song, sample_id=args.sample, duration=args.seconds,
                                     mame_path=args.mame, ipl_source_path=args.ipl_source, output_dir=args.output)
    print(json.dumps({key: result[key] for key in ("status", "blocking_reasons", "converter_comparison",
                                                   "sounding_minus_sequence_semitones")}, indent=2))
    if args.program and result["status"] == "ready":
        build_sequence_review(args.output / "source", args.program, soundfont_path=args.soundfont,
                              fluidsynth_path=args.fluidsynth, output_dir=args.output / "review")
        print(f"Open {args.output / 'review' / 'package' / 'index.html'}")
    return 0


def prepare_sequence_source(rom_path, usage_path, *, song_id: int, sample_id: int, duration: float, mame_path,
                            ipl_source_path, output_dir) -> dict:
    """Capture, calibrate and bind one instrument of a song, starting at its first note."""
    output = Path(output_dir).resolve()
    output.mkdir(parents=True)
    usage = json.loads(Path(usage_path).read_text(encoding="utf-8"))
    found = [(r, n) for r in usage["records"] if r["identity"]["source_instrument_id"] == sample_id
             for s in r["observation"]["usage"]["sequences"] if s["sequence_id"] == song_id for n in s["note_occurrences"]]
    if not found or len({r["record_id"] for r, _ in found}) != 1:
        raise ValueError("the usage file needs exactly one record of this sample in this song")
    record = found[0][0]
    tools = {"mame_path": mame_path, "ipl_source_path": ipl_source_path}
    # The converter says roughly when and on which voices the instrument starts. Correct that from the capture
    context = _render_context(usage, song_id)
    first = min(n["time"]["value"] for _, n in found)
    voices = sorted({n["track_id"] for _, n in found if n["time"]["value"] == first})
    seconds = _tick_seconds(context, first) + duration + 2
    for attempt in range(8):
        capture = output / f"capture-{attempt}"
        capture_ff6_sequence(rom_path, song_id, seconds=seconds, voices=voices, output_dir=capture, **tools)
        trace = read_trace((capture / "trace.txt").read_text(encoding="ascii"))
        used = [n for n in trace["notes"] if n["srcn"] == record["identity"]["source_patch_command"]]
        if not used or trace["end"] < used[0]["on"] + duration:
            seconds = seconds * 2 if not used else used[0]["on"] - trace["notes"][0]["on"] + duration + 1
            continue
        heard = sorted({n["voice"] for n in used if n["on"] < used[0]["on"] + duration - 0.01})
        if heard == voices:
            break
        voices = heard
    else:
        raise RuntimeError("could not find an excerpt")
    registers = [n["pitch"][0][1] for n in used]
    calibration = calibrate_sample(rom_path, sample_id, max(1, statistics.median_low(registers)),
                                   output_dir=output / "calibration", **tools)
    return build_sequence_source(capture, usage_path, source_record_id=record["record_id"], calibration=calibration,
                                 duration=duration, output_dir=output / "source")


if __name__ == "__main__":
    raise SystemExit(main())
