"""Tests of the score writer for MIDI files. Run: python -m unittest tools/test_midi_scores.py"""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from midi_scores import align_strums, align_voices, read_midi, write_lengths  # noqa: E402


def voice(*notes):
    return {"events": [{"type": "note", "time": time, "duration": length, "written_duration": length, "note": pitch, "percussion": False, "strum": ""}
                       for time, length, pitch in notes]}


class MidiScoresTest(unittest.TestCase):
    def lengths(self, *notes, intro=0, loop=0):
        voices = [voice(*notes)]
        write_lengths(voices, intro, loop)
        return [(e["written_duration"], e["staccato"]) for e in voices[0]["events"]]

    def starts(self, times, intro=0, loop=0):
        voices = [voice(*((time, 12, 60) for time in times))]
        align_voices(voices, intro, loop)
        return [e["time"] for e in voices[0]["events"]]

    def test_note_let_go_early_lasts_up_to_the_next(self):
        self.assertEqual(self.lengths((0, 40, 60), (48, 20, 60), (72, 18, 60), (96, 90, 60)), [(48, False), (24, False), (24, False), (96, False)])
        self.assertEqual(self.lengths((0, 28, 60), (32, 28, 62), (64, 28, 64)), [(32, False), (32, False), (48, False)])

    def test_short_note_has_a_dot(self):
        self.assertEqual(self.lengths((0, 8, 60), (24, 8, 60), (48, 24, 60), (96, 12, 60)), [(24, True), (24, True), (24, False), (24, True)])
        self.assertEqual(self.lengths((0, 12, 60), (12, 12, 60), (24, 12, 60))[:2], [(12, False), (12, False)])  # Real 32nds

    def test_last_note_of_the_loop_lasts_as_long_in_both_passes(self):
        both = self.lengths((0, 20, 60), (16, 12, 62), (48, 12, 60), (64, 12, 62), loop=48)
        self.assertEqual(both[:2], both[2:])

    def test_voice_that_is_always_late(self):
        beats = list(range(0, 48 * 10, 48))
        self.assertEqual(self.starts([time + 5 for time in beats]), beats)
        self.assertEqual(self.starts(beats), beats)
        self.assertEqual(self.starts([time + 12 for time in beats]), [time + 12 for time in beats])  # A 32nd
        self.assertEqual(self.starts([time + 5 * (time % 96 > 0) for time in beats]), [time + 5 * (time % 96 > 0) for time in beats])
        # Early for the loop, which starts at 0
        self.assertEqual(self.starts([time + 43 for time in beats], loop=240), [*beats[1:], 0])

    def test_slide_at_the_end_of_a_note(self):
        """One in the looped part is there in both passes, and one into a note is none."""
        def bend(semitones):
            value = 8192 + semitones * 8192 // 24
            return bytes([0xE0, value & 127, value >> 7])

        def marker(text):
            return bytes([0xFF, 6, len(text)]) + text

        events = [(0, b"\xB0\x06\x18"), (0, marker(b"loopStart")), (0, b"\x90\x3C\x40"), (36, bend(-5)), (12, b"\x80\x3C\x00"), (0, bend(-3)),
                  (0, b"\x90\x3E\x40"), (6, bend(0)), (42, b"\x80\x3E\x00"), (0, marker(b"loopEnd")), (0, b"\xFF\x2F\x00")]
        track = b"".join(bytes([wait]) + event for wait, event in events)
        data = b"MThd\0\0\0\6\0\0\0\1\0\x30MTrk" + len(track).to_bytes(4, "big") + track
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "song.mid")
            path.write_bytes(data)
            for wanted in (True, False):
                voices, *_ = read_midi(path, slides=wanted)
                self.assertEqual([e["slide"] for e in voices[0]["events"] if e["type"] == "note"], [-5, 0, -5, 0] if wanted else [0] * 4)

    def test_strummed_chord(self):
        voices = [voice((20, 30, 51), (22, 26, 56), (24, 22, 60), (26, 18, 63), (44, 30, 63), (46, 26, 60), (48, 22, 56), (100, 10, 60), (112, 10, 62))]
        align_strums(voices)
        self.assertEqual([(e["time"], e["duration"], e["strum"]) for e in voices[0]["events"]],
                         [(22, 28, "up"), (22, 26, "up"), (22, 24, "up"), (22, 22, "up"), (46, 28, "down"), (46, 26, "down"), (46, 24, "down"),
                          (100, 10, ""), (112, 10, "")])


if __name__ == "__main__":
    unittest.main()
