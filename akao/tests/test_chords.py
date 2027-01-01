"""Tests of the chord symbols. Run: python -m unittest akao/tests/test_chords.py"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chords import Beat, estimate_chords  # noqa: E402

QUARTER = 96
C, D, E, F, G, A = 0, 2, 4, 5, 7, 9


def beats(count):
    """Beats in 4/4."""
    return [Beat(i * QUARTER, QUARTER, {0: 2, 2: 1}.get(i % 4, 0)) for i in range(count)]


def block(start, length, *pitches):
    return [(start * QUARTER, (start + length) * QUARTER, pitch) for pitch in pitches]


def arpeggio(start, *pitches):
    """Eighths."""
    return [(start * QUARTER + i * 48, start * QUARTER + i * 48 + 48, pitch) for i, pitch in enumerate(pitches)]


def chords(notes, count):
    return [(chord.start // QUARTER, chord.root, chord.kind, chord.bass) for chord in estimate_chords(notes, beats(count))]


class ChordsTest(unittest.TestCase):
    def test_block_chords(self):
        notes = block(0, 4, 48, 64, 67, 72) + block(4, 2, 53, 65, 69, 72) + block(6, 2, 43, 65, 71, 74) + block(8, 4, 45, 64, 69, 72)
        self.assertEqual(chords(notes, 12), [(0, C, 'major', None), (4, F, 'major', None), (6, G, 'dominant', None), (8, A, 'minor', None)])

    def test_arpeggio_is_one_chord(self):
        notes = arpeggio(0, 48, 52, 55, 60, 64, 67, 72, 76) + arpeggio(4, 45, 48, 52, 57, 60, 64, 69, 72)
        self.assertEqual(chords(notes, 8), [(0, C, 'major', None), (4, A, 'minor', None)])

    def test_melody_notes_outside_the_chord(self):
        notes = block(0, 4, 48, 55, 64) + arpeggio(0, 72, 74, 76, 77, 79, 77, 76, 74)
        self.assertEqual(chords(notes, 4), [(0, C, 'major', None)])

    def test_inversion(self):
        self.assertEqual(chords(block(0, 4, 40, 60, 64, 67, 72), 4), [(0, C, 'major', E)])

    def test_added_ninth_is_no_suspension(self):
        self.assertEqual(chords(arpeggio(0, 48, 50, 52, 55, 60, 62, 64, 67), 4), [(0, C, 'major', None)])
        self.assertEqual(chords(block(0, 4, 48, 62, 67, 72), 4), [(0, C, 'suspended-second', None)])

    def test_suspended_fourth_with_a_seventh(self):
        self.assertEqual(chords(block(0, 4, 42, 59, 61, 64, 66), 4), [(0, 6, 'seventh-suspended-fourth', None)])

    def test_chord_of_one_beat(self):
        def starts(*pitches):
            return [chord[0] for chord in chords(block(0, 7, 50, 61, 66, 69) + block(7, 1, *pitches) + block(8, 4, 54, 66, 69, 73), 12)]

        self.assertEqual(starts(45, 61, 64, 69), [0, 8])  # Mostly the notes of the chord before, over a passing bass note
        self.assertEqual(starts(52, 64, 68), [0, 7, 8])

    def test_transposed_song(self):
        notes = block(0, 4, 48, 64, 67, 72) + block(4, 4, 50, 62, 65, 69) + block(8, 4, 43, 62, 65, 71)
        plain = chords(notes, 12)
        for up in range(12):
            self.assertEqual(chords([(start, end, pitch + up) for start, end, pitch in notes], 12),
                             [(start, (root + up) % 12, kind, bass) for start, root, kind, bass in plain])

    def test_no_chord(self):
        self.assertEqual(chords(block(0, 4, 60, 61, 62, 63), 4), [(0, 0, 'none', None)])
        self.assertEqual(estimate_chords([], []), [])


if __name__ == '__main__':
    unittest.main()
