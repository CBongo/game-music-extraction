"""Tests of the score writer for converted songs. Run: python -m unittest tools/test_nspc_scores.py"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nspc_scores import MusicXmlGenerator, snap  # noqa: E402


def event(start, length, pitch):
    """A note in frames, 20 to a quarter note."""
    return {"type": "note", "time": round(start * 4.8), "written_duration": round(length * 4.8), "note": pitch}


class NspcScoresTest(unittest.TestCase):
    def snapped(self, *notes):
        voices = [{"events": [event(*n) for n in notes]}]
        snap(voices, 4)
        return [(e["time"] / 24, e["duration"] / 24, e["note"], e["graces"]) for e in voices[0]["events"]]

    def test_short_note_is_a_grace_note(self):
        self.assertEqual(self.snapped((0, 2, 64), (2, 8, 65), (10, 2, 64), (12, 8, 65)), [(0, 2, 65, (64,)), (2, 2, 65, (64,))])

    def test_short_rest_only_separates_the_notes(self):
        self.assertEqual(self.snapped((0, 8, 41), (14, 4, 41), (20, 8, 41)), [(0, 3, 41, ()), (3, 1, 41, ()), (4, 2, 41, ())])
        self.assertEqual(self.snapped((0, 10, 41), (20, 10, 41)), [(0, 2, 41, ()), (4, 2, 41, ())])

    def test_last_of_several_tempos_at_one_time_counts(self):
        marks = MusicXmlGenerator._tempo_marks([(0, 156.0), (0, 132.0)])
        self.assertEqual([132], [round(mark[1]) for mark in marks])


if __name__ == "__main__":
    unittest.main()
