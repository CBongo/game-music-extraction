"""Synthetic traces and captures; no game data is distributed."""
from array import array
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import wave

from instrument_analysis.sequence_rendering import make_sequence_midi
from instrument_analysis.snes_sequence import _boot_code, build_sequence_source, read_trace

SONG_FILE_OFFSET = 1000


class Trace:
    """Writes the lines that the driver's register writes and notes produce."""

    def __init__(self):
        self.lines, self.counts = [], {"D": 0, "N": 0}
        for register, value in ((0x0C, 63), (0x1C, 63)):
            self.write(0.5, register, value)

    def write(self, time, register, value):
        self.counts["D"] += 1
        self.lines.append(f"D {time:.7f} {register:02x} {value:02x} {value:02x}")

    def command(self, time, voice, key, offset, pc=0x041E):
        self.counts["N"] += 1
        self.lines.append(f"N {time:.7f} {voice * 2:x} {key:02x} {0x1C00 + offset + 1:04x} {pc:04x}")

    def pitch(self, time, voice, value):
        self.write(time, voice * 16 + 2, value & 255)
        self.write(time + 0.00002, voice * 16 + 3, value >> 8)

    def note(self, time, voice, key, offset, pitch, *, srcn=0x20, volume=(40, 20), key_on=0.003, off=None):
        """A note command, then a key-on in the driver's next loop. key_on=None makes it a slur."""
        base = voice * 16
        self.command(time, voice, key, offset)
        for register, value in ((4, srcn), (5, 0xFF), (6, 0xE0), (0, volume[0]), (1, volume[1])):
            self.write(time + 0.0001, base + register, value)
        self.pitch(time + 0.0002, voice, pitch)
        self.write(time + (key_on or 0.003), 0x4C, 1 << voice if key_on else 0)
        if off is not None:
            self.write(off, 0x5C, 1 << voice)

    def text(self, end=3.0, status="ok"):
        lines = sorted(self.lines, key=lambda line: float(line.split()[1]))
        return "\n".join([*lines, f"E {end:.7f} {self.counts['D']} {self.counts['N']} {status}"]) + "\n"


class ReadTraceTests(unittest.TestCase):
    def test_key_on_and_key_off_make_a_note(self):
        trace = Trace()
        trace.note(1.0, 2, 69, 7, 0x1000, off=1.5)
        note, = read_trace(trace.text())["notes"]
        self.assertEqual((note["voice"], note["on"], note["off"], note["key"], note["command_offset"], note["srcn"]),
                         (2, 1.003, 1.5, 69, 7, 0x20))
        self.assertTrue(note["key_on"])
        self.assertEqual(note["pitch"], [(1.003, 0x1000)])
        self.assertEqual(note["volume"], [(1.003, (40, 20))])

    def test_late_key_on_is_not_a_slur(self):
        trace = Trace()
        trace.note(1.0, 0, 69, 0, 0x1000, key_on=0.015, off=1.5)
        note, = read_trace(trace.text())["notes"]
        self.assertTrue(note["key_on"])

    def test_successive_slurs_split_the_sounding_note(self):
        trace = Trace()
        trace.note(1.0, 0, 69, 0, 0x1000)
        trace.note(1.2, 0, 70, 1, 0x10F0, key_on=None)
        trace.note(1.4, 0, 69, 2, 0x1000, key_on=None, off=1.9)
        notes = read_trace(trace.text())["notes"]
        self.assertEqual([(n["command_offset"], n["key_on"], n["on"], n["off"]) for n in notes],
                         [(0, True, 1.003, 1.2), (1, False, 1.2, 1.4), (2, False, 1.4, 1.9)])
        self.assertEqual(notes[0]["pitch"], [(1.003, 0x1000)])
        self.assertEqual([value for _, value in notes[1]["pitch"]], [0x1000, 0x10F0])

    def test_next_pitch_is_not_part_of_the_previous_note(self):
        trace = Trace()
        trace.note(1.0, 0, 69, 0, 0x1000)
        trace.note(1.2, 0, 74, 1, 0x1540, off=1.5)
        first, second = read_trace(trace.text())["notes"]
        self.assertEqual([value for _, value in first["pitch"]], [0x1000])
        self.assertEqual([value for _, value in second["pitch"]], [0x1540])
        self.assertEqual(first["off"], second["on"])

    def test_rejects_failed_or_incomplete_traces(self):
        trace = Trace()
        trace.note(1.0, 0, 69, 0, 0x1000)
        text = trace.text()
        for broken in ("", trace.text(status="failed: no key-on"), text.rsplit("E", 1)[0], text.split("\n", 1)[1]):
            with self.subTest(broken=broken[-40:]), self.assertRaises(RuntimeError):
                read_trace(broken)
        trace.command(1.2, 0, 69, 1, pc=0x1234)
        with self.assertRaisesRegex(RuntimeError, "unknown code"):
            read_trace(trace.text())


class BuildSourceTests(unittest.TestCase):
    CALIBRATION = {"sample_id": 27, "status": "calibrated", "hz_per_register_unit": 440 / 0x1000, "measurements": []}

    def build(self, trace, notes, *, conditions=None, calibration=None, duration=1.0):
        """notes: (voice, tick, gate ticks, command offset, sequence note) of the converter, at 0.01 s per tick."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        capture = root / "capture"
        capture.mkdir()
        (capture / "trace.txt").write_text(trace.text(), encoding="ascii")
        with wave.open(str(capture / "capture.wav"), "wb") as stream:
            stream.setparams((2, 2, 44100, 0, "NONE", ""))
            stream.writeframes(array("h", [300, 100] * 3 * 44100).tobytes())
        hashes = {name: {"file": file, "sha256": hashlib.sha256((capture / file).read_bytes()).hexdigest()}
                  for name, file in (("trace", "trace.txt"), ("wav", "capture.wav"))}
        (capture / "manifest.json").write_text(json.dumps({
            "song_id": 1, "song": {"file_offset": SONG_FILE_OFFSET},
            "conditions": {"audible_voices": sorted({n[0] for n in notes}), "echo_removed": True, **(conditions or {})}, **hashes}))
        occurrences = [{"track_id": voice, "time": {"value": tick}, "raw_sequence_note": key, "provenance": {
            "location": {"offset": SONG_FILE_OFFSET + offset}, "parameters": {"render_context": {"gate_duration_ticks": gate}}}}
            for voice, tick, gate, offset, key in notes]
        context = {"sequence_id": 1, "ticks_per_quarter": 100, "default_microseconds_per_quarter": 1000000, "tempo_events": []}
        (root / "usage.json").write_text(json.dumps({"records": [{
            "record_id": "usage:one", "identity": {"source_instrument_id": 27, "source_patch_command": 0x20},
            "observation": {"usage": {"provenance": {"parameters": {"sequence_render_contexts": [context]}},
                                      "sequences": [{"sequence_id": 1, "note_occurrences": occurrences}]}}}]}))
        source = build_sequence_source(capture, root / "usage.json", source_record_id="usage:one", duration=duration,
                                       calibration=calibration or self.CALIBRATION, output_dir=root / "source")
        recipe = root / "source" / "recipe.json"
        return source, json.loads(recipe.read_text()) if recipe.is_file() else None, root / "source"

    def test_recipe_has_measured_times_pitches_and_levels(self):
        trace = Trace()
        trace.note(1.0, 0, 69, 0, 0x1000, off=1.3)
        trace.write(1.1, 0x00, 10)
        trace.write(1.10002, 0x01, 5)
        trace.note(1.4, 1, 81, 5, 0x2000, off=1.7)
        source, recipe, folder = self.build(trace, [(0, 0, 30, 0, 69), (1, 40, 30, 5, 81)])
        self.assertEqual((source["status"], source["blocking_reasons"]), ("ready", []))
        self.assertEqual(source["converter_comparison"]["matched_notes"], 2)
        self.assertEqual(source["sounding_minus_sequence_semitones"], {"median": 0, "min": 0, "max": 0})
        first, second = recipe["events"]
        self.assertEqual((first["midi_note"], first["start_seconds"], first["duration_seconds"]), (69, 0, 0.297))
        self.assertEqual((second["midi_note"], second["start_seconds"]), (81, 0.4))
        # A quarter of the amplitude is half the controller value, because CC 11 is squared
        self.assertEqual([p["value_0_127"] for p in first["expression_curve"]], [127, 64])
        make_sequence_midi(recipe, 46)
        with wave.open(str(folder / "source.wav"), "rb") as stream:
            self.assertEqual((stream.getnframes(), array("h", stream.readframes(1)).tolist()), (44100, [200, 200]))

    def test_slur_becomes_one_event_with_a_pitch_curve(self):
        trace = Trace()
        trace.note(1.0, 0, 69, 0, 0x1000)
        trace.note(1.2, 0, 70, 1, round(0x1000 * 2 ** (1 / 12)), key_on=None, off=1.5)
        source, recipe, _ = self.build(trace, [(0, 0, 20, 0, 69), (0, 20, 30, 1, 70)])
        self.assertEqual([round(n["sounding_midi_note"], 1) for n in source["notes"]], [69, 70])
        event, = recipe["events"]
        self.assertEqual(event["duration_seconds"], 0.497)
        self.assertEqual([round(p["cents"]) for p in event["pitch_curve"]][-1], 100)

    def test_blocks_what_a_recipe_cannot_express(self):
        def noise(trace):
            trace.write(1.1, 0x3D, 1)

        def modulation(trace):
            trace.write(0.9, 0x2D, 1)

        def master(trace):
            trace.write(1.1, 0x0C, 30)

        def envelope(trace):
            trace.write(1.1, 0x05, 0x8F)

        def slide(trace):
            trace.pitch(1.1, 0, 0x2000)

        def other(trace):
            trace.note(1.5, 0, 60, 9, 0x1000, srcn=0x21, off=1.6)

        for change, reason in ((noise, "noise_not_expressible"), (modulation, "pitch_modulation_not_expressible"),
                               (master, "master_volume_changes"), (envelope, "instrument_envelope_changes"),
                               (slide, "pitch_range_exceeds_bend"), (other, "another_instrument_plays_on_the_same_voices")):
            trace = Trace()
            trace.note(1.0, 0, 69, 0, 0x1000, off=1.3)
            change(trace)
            with self.subTest(reason=reason):
                source, recipe, _ = self.build(trace, [(0, 0, 30, 0, 69)])
                self.assertEqual((source["status"], source["blocking_reasons"]), ("blocked", [reason]))
                self.assertIsNone(recipe)

    def test_blocks_unbound_captures_and_unknown_pitch(self):
        def build(**arguments):
            trace = Trace()
            trace.note(1.0, 0, 69, 0, 0x1000, off=1.3)
            source, recipe, _ = self.build(trace, arguments.pop("notes", [(0, 0, 30, 0, 69)]), **arguments)
            self.assertIsNone(recipe)
            return source["blocking_reasons"]

        self.assertEqual(build(conditions={"echo_removed": False}), ["echo_not_expressible"])
        self.assertEqual(build(conditions={"audible_voices": [0, 1]}), ["capture_must_play_exactly_the_voices_of_this_instrument"])
        self.assertEqual(build(notes=[(0, 0, 30, 3, 69)]), ["notes_differ_from_usage_record"])
        self.assertEqual(build(calibration={**self.CALIBRATION, "status": "abstain", "hz_per_register_unit": None}),
                         ["sounding_pitch_not_grounded"])

    def test_boot_code_plays_the_song(self):
        code = _boot_code(0x2A)
        self.assertIn(bytes.fromhex("a92a8d0113"), code)
        self.assertLess(len(code), 0xB0)  # It must end before the cartridge header


if __name__ == "__main__":
    unittest.main()
