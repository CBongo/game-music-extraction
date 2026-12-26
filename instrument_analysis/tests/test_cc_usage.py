"""End-to-end coverage for opt-in Chrono Cross AKAO usage capture."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest


try:
    import jsonschema
except ImportError:
    jsonschema = None


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "psx" / "cc" / "ccmus.pl"
TITLES = ROOT / "psx" / "cc" / "titles.pl"


def synthetic_akao(stream: bytes | None = None, drums: dict[int, int] | None = None) -> bytes:
    # One voice at body offset 0x30; pointer values are relative to each pointer.
    stream = stream if stream is not None else bytes([
        0xA1, 0x07,             # articulation 7
        0xA5, 0x04,             # octave 4
        0xAD, 0x12,             # envelope parameter
        0xC0, 0x05,             # uninterpreted transpose byte
        0xB4, 13, 10, 26,        # literal CR/LF and DOS EOF bytes in binary input
        0xD8, 0x23,             # pitch bend raw operand
        0x04,                   # C, duration 12 ticks
        0xFC, 0x06,             # tie extending last note
        0xFE, 0x14, 0x07,       # key-split slot 7; distinct from articulation 7
        0x0F,                   # C# at duration-table index 4
        0xA0,                   # halt
    ])
    body = bytearray(0x30 + len(stream))
    struct.pack_into("<I", body, 0, 1)       # voice mask, voice 0
    struct.pack_into("<H", body, 4, 0x30-4) # pointer relative to pointer field
    body[0x30:] = stream
    if drums:
        while len(body) % 4:
            body.append(0xFF)  # As in the game's songs
        struct.pack_into("<I", body, 0x14, len(body) - 0x14)  # Drum table, relative to this field
        table = bytearray(128 * 8)
        for key, articulation in drums.items():
            table[key * 8] = articulation
        body += table
    header = struct.pack("<4sHH24B", b"AKAO", 3, len(body), *([0] * 24))
    return header + bytes(body)


@unittest.skipUnless(shutil.which("perl"), "Perl is required for the CC decoder")
class ChronoCrossUsageTests(unittest.TestCase):
    def setUp(self):
        probe = subprocess.run(
            [shutil.which("perl"), "-MMIDI", "-MCompress::Zlib", "-e", "1"],
            capture_output=True,
            text=True,
        )
        if probe.returncode:
            self.skipTest("Perl MIDI and Compress::Zlib modules are required")

    def _run(self, *, text_mode: bool, capture: bool, stream: bytes | None = None, drums: dict[int, int] | None = None,
             first: bytes | None = None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        work = Path(temp.name)
        (work / "akao").mkdir()
        shutil.copyfile(TITLES, work / "titles.pl")
        source = work / "akao" / "03-0001.bin"
        source.write_bytes(synthetic_akao(stream, drums))
        if first:  # Another song, decoded before this one
            (work / "akao" / "02-0001.bin").write_bytes(first)
        usage_path = work / "usage.json"
        args = [shutil.which("perl"), "-I.", str(SCRIPT)]
        if text_mode:
            args.append("-t")
        if capture:
            args.extend(["--instrument-usage", str(usage_path)])
        result = subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr)
        suffix = ".txt" if text_mode else ".mid"
        outputs = list(work.glob(f"akao/03*{suffix}"))
        self.assertEqual(1, len(outputs), f"expected one {suffix} output")
        result = outputs[0].read_bytes()
        bundle = json.loads(usage_path.read_text()) if capture else None
        return temp, result, bundle

    def test_opt_in_capture_preserves_text_and_midi_and_records_usage(self):
        baseline_mid_dir, baseline_mid, _ = self._run(text_mode=False, capture=False)
        capture_mid_dir, captured_mid, _ = self._run(text_mode=False, capture=True)
        baseline_txt_dir, baseline_txt, _ = self._run(text_mode=True, capture=False)
        capture_txt_dir, captured_txt, bundle = self._run(text_mode=True, capture=True)
        try:
            self.assertEqual(baseline_mid, captured_mid)
            self.assertEqual(baseline_txt, captured_txt)
            if jsonschema:
                schema = json.loads((ROOT / 'schemas/instrument-analysis-v1.schema.json').read_text())
                jsonschema.Draft202012Validator(schema).validate(bundle)
            self.assertEqual("instrument-analysis/v1", bundle["schema_version"])
            self.assertEqual(2, len(bundle["records"]))
            by_id = {r['identity']['source_instrument_id']: r for r in bundle['records']}
            self.assertEqual({'sequence-3:articulation-7', 'sequence-3:patch-slot-7'}, set(by_id))

            first = by_id['sequence-3:articulation-7']
            self.assertEqual(7, first['identity']['source_patch_command'])
            self.assertNotIn('song_local_slot', first['identity'])
            sequence = first["observation"]["usage"]["sequences"][0]
            self.assertEqual([48], sequence["raw_sequence_notes"])
            self.assertEqual(4, sequence["note_occurrences"][0]["octave_state"])
            self.assertEqual(18, sequence["note_occurrences"][0]["duration"])
            self.assertEqual(48, sequence["note_occurrences"][0]["time"]["timebase"])
            self.assertEqual(0x20 + 0x30 + 0x0E, sequence["note_occurrences"][0]["provenance"]["location"]["offset"])

            effects = first["observation"]["effects"]
            self.assertTrue(
                {"envelope_change", "transpose", "vibrato", "detune"}
                <= {effect["semantic"] for effect in effects},
            )
            vibrato = next(e for e in effects if e['raw_opcode'] == '0xB4')
            self.assertEqual([13, 10, 26], vibrato['raw_operands'])
            transpose = next(e for e in effects if e["semantic"] == "transpose")
            self.assertEqual([5], transpose["raw_operands"])
            self.assertEqual({'scope': 'track', 'unit': 'semitone', 'operation': 'set', 'value': 5}, transpose['normalized'])
            self.assertEqual(5, sequence['note_occurrences'][0]['track_transpose_semitones'])
            self.assertFalse(sequence['note_occurrences'][0]['pitch_context_complete'])
            bend = next(e for e in effects if e["semantic"] == "detune")
            self.assertEqual("0xD8", bend["raw_opcode"])
            self.assertEqual([0x23], bend["raw_operands"])

            second = by_id['sequence-3:patch-slot-7']
            self.assertEqual(7, second['identity']['song_local_slot'])
            patch_effect = next(
                e for e in second["observation"]["effects"]
                if e["raw_opcode"] == "0xFE14"
            )
            self.assertEqual([7], patch_effect["raw_operands"])
            self.assertEqual({"source_patch_command": 7}, patch_effect["normalized"])
            note = second["observation"]["usage"]["sequences"][0]["note_occurrences"][0]
            self.assertEqual(49, note["raw_sequence_note"])
            self.assertEqual(48, patch_effect["time"]["timebase"])
        finally:
            baseline_mid_dir.cleanup()
            capture_mid_dir.cleanup()
            baseline_txt_dir.cleanup()
            capture_txt_dir.cleanup()


    def test_signed_prepatch_state_drum_mode_and_pitch_eligibility(self):
        stream = bytes([
            0xC0, 0xFE, 0xB4, 1, 2, 3, 0xB6,  # prepatch -2, vibrato setup/off
            0xA1, 7, 0x04,                     # articulation 7, first note
            0xC1, 0xFF, 0xFE, 4, 0x04,         # -3, drumkit on, drum note
            0xFE, 5, 0x04,                     # the drum's sample, 7 again, stays loaded
            0xC4, 0x04, 0xC5, 0x04, 0xA0,      # noise on/off eligibility
        ])
        drums = {48: 7}
        _, plain, _ = self._run(text_mode=False, capture=False, stream=stream, drums=drums)
        _, captured, bundle = self._run(text_mode=False, capture=True, stream=stream, drums=drums)
        self.assertEqual(plain, captured)
        by_id = {r['identity']['source_instrument_id']: r for r in bundle['records']}
        self.assertEqual({'sequence-3:articulation-7', 'sequence-3:drumkit'}, set(by_id))
        melodic = by_id['sequence-3:articulation-7']
        notes = melodic['observation']['usage']['sequences'][0]['note_occurrences']
        self.assertEqual([-2, -3, -3, -3], [n['track_transpose_semitones'] for n in notes])
        self.assertEqual([True, True, False, True], [n['pitch_context_complete'] for n in notes])
        prepatch = [e for e in melodic['observation']['effects']
                    if e['provenance'].get('parameters', {}).get('observed_before_patch_selection')]
        self.assertEqual(3, len(prepatch))
        self.assertEqual({'0xC0', '0xB4', '0xB6'}, {e['raw_opcode'] for e in prepatch})
        drum_notes = by_id['sequence-3:drumkit']['observation']['usage']['sequences'][0]['note_occurrences']
        self.assertEqual(1, len(drum_notes))
        self.assertFalse(drum_notes[0]['pitch_context_complete'])
        self.assertEqual(-3, drum_notes[0]['track_transpose_semitones'])
        context = notes[1]['provenance']['parameters']['effect_context']
        self.assertTrue(any(e['raw_opcode'] == '0xC1' and e['normalized']['value'] == -3 for e in context))
        if jsonschema:
            schema = json.loads((ROOT / 'schemas/instrument-analysis-v1.schema.json').read_text())
            jsonschema.Draft202012Validator(schema).validate(bundle)

    def test_drum_off_without_prior_patch_does_not_invent_melodic_identity(self):
        stream = bytes([0xFE, 4, 0xFE, 5, 0x04, 0xFE, 4, 0x04, 0xA0])
        _, _, bundle = self._run(text_mode=False, capture=True, stream=stream, drums={48: 9})
        self.assertEqual(1, len(bundle['records']))
        notes = bundle['records'][0]['observation']['usage']['sequences'][0]['note_occurrences']
        self.assertEqual(1, len(notes))

    def _notes(self, stream: list[int], drums: dict[int, int] | None = None) -> list[tuple[str, dict]]:
        """Each note in order, with the instrument it was recorded for."""
        _, _, bundle = self._run(text_mode=False, capture=True, stream=bytes([*stream, 0xA0]), drums=drums)
        if jsonschema:
            schema = json.loads((ROOT / 'schemas/instrument-analysis-v1.schema.json').read_text())
            jsonschema.Draft202012Validator(schema).validate(bundle)
        notes = [(record['identity']['source_instrument_id'].removeprefix('sequence-3:'), note)
                 for record in bundle['records']
                 for note in record['observation']['usage']['sequences'][0]['note_occurrences']]
        return sorted(notes, key=lambda item: item[1]['event_index'])

    def test_patch_change_ends_drum_mode(self):
        notes = self._notes([0xFE, 4, 0x04, 0xA1, 7, 0x04, 0xFE, 4, 0x04, 0xFE, 0x14, 2, 0x04], {48: 9})
        self.assertEqual(['drumkit', 'articulation-7', 'drumkit', 'patch-slot-2'], [name for name, _ in notes])
        self.assertEqual([False, True, False, True], [note['pitch_context_complete'] for _, note in notes])

    def test_drum_off_keeps_the_last_sample(self):
        notes = self._notes([0xA1, 7, 0xFE, 4, 0xFE, 5, 0x04, 0xFE, 4, 0x04, 0xFE, 5, 0x04], {48: 9})
        self.assertEqual(['articulation-7', 'drumkit', 'articulation-9'], [name for name, _ in notes])

    def test_patch_change_discards_envelope_commands(self):
        notes = self._notes([0xA1, 7, 0xAD, 5, 0xC0, 1, 0x04, 0xA1, 8, 0x04, 0xAD, 6, 0xB3, 0x04])
        contexts = [[effect['raw_opcode'] for effect in note['provenance']['parameters']['effect_context']]
                    for _, note in notes]
        self.assertIn('0xAD', contexts[0])
        self.assertNotIn('0xAD', contexts[1])
        self.assertIn('0xC0', contexts[1])
        self.assertNotIn('0xAD', contexts[2])

    def test_which_notes_have_a_steady_pitch(self):
        for name, stream, expected in (
            ('slide, for one note', [0xA4, 4, 2, 0x04, 0x04], [False, True]),
            ('slide in a tie', [0x04, 0xA4, 4, 2, 0xFC, 6, 0x04], [False, True]),
            ('slide waits over a rest', [0xA4, 4, 2, 0xFD, 6, 0x04, 0x04], [False, True]),
            ('portamento ends', [0xDA, 4, 0x04, 0xDB, 0x04], [False, True]),
            ('portamento ends at a rest', [0xDA, 4, 0x04, 0xFD, 6, 0x04], [False, True]),
            ('random pitch', [0xE1, 9, 0x04, 0xE2, 0x04], [False, True]),
            ('effects off', [0xB4, 0, 1, 1, 0xC4, 0xC6, 0x04, 0xCB, 0x04], [False, True]),
            ('length commands', [0xA2, 9, 0x04, 0xDC, 1, 0x04], [True, True]),
            ('call', [0xFE, 0x0E, 0, 0, 0x04], [False]),
        ):
            with self.subTest(name):
                notes = self._notes([0xA1, 7, *stream])
                self.assertEqual(expected, [note['pitch_context_complete'] for _, note in notes])

    def test_voice_end_ignores_the_song_before(self):
        # Voice 1 of the first song starts far beyond the end of the second song
        first = bytearray(synthetic_akao(bytes([0xA0] * 0x200)))
        struct.pack_into("<IHH", first, 0x20, 3, 0x30 - 4, 0x200 - 6)
        struct.pack_into("<H", first, 4, 2)
        _, _, bundle = self._run(text_mode=False, capture=True, stream=bytes([0xA1, 7, 0x04, 0xA0]), first=bytes(first))
        notes = [note for record in bundle['records']
                 for sequence in record['observation']['usage']['sequences'] if sequence['sequence_id'] == 3
                 for note in sequence['note_occurrences']]
        self.assertEqual(1, len(notes))

    def test_detune_in_cents(self):
        # The driver multiplies by 1 + n/128, or by (256 + n)/256 if n is negative. D9 adds
        notes = self._notes([0xA1, 7, 0x04, 0xD8, 64, 0x04, 0xD8, 0x80, 0x04, 0xD9, 0x7F, 0x04, 0xD8, 0, 0x04])
        for expected, (_, note) in zip((0, 701.955, -1200, -6.776, 0), notes, strict=True):
            self.assertAlmostEqual(expected, note['track_detune_cents'], 3)
            self.assertTrue(note['pitch_context_complete'])


if __name__ == "__main__":
    unittest.main()
