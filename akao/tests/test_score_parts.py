"""Tests of how a song's notes are shared out among players. Run: python -m unittest akao/tests/test_score_parts.py"""
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from score_parts import SHIFT, Part, Span, arrange_parts, divide  # noqa: E402


def note(start, end, pitch, voice=0, program=73, instrument='00'):
    return Span(start, end, pitch, (100, 100), False, voice, program, instrument)


class ScorePartsTest(unittest.TestCase):
    def test_every_note_once_and_no_more_players_than_needed(self):
        rng = random.Random(1)
        for _ in range(200):
            spans = [note(s, s + rng.choice((24, 48, 96, 200)), 40 + voice * 6 + rng.randrange(6), voice)
                     for voice in range(4) for s in range(0, 960, 200) if rng.random() < 0.6]
            if not spans:
                continue
            lines = divide(spans)
            self.assertEqual(sorted((n.start, n.pitch) for line in lines for n in line),
                             sorted((n.start, n.pitch) for n in spans))
            most = max(sum(n.start <= t < n.end for n in spans) for t in range(0, 1200, 8))
            self.assertEqual(len(lines), most)
            for line in lines:
                self.assertTrue(all(a.end <= b.start for a, b in zip(line, line[1:])))

    def test_player_keeps_to_a_voice(self):
        spans = [note(t, t + 48, 60 + t // 48 % 3 * 9, 0) for t in range(0, 960, 48)]
        spans += [note(t, t + 48, 66, 1) for t in range(0, 960, 48)]
        for line in divide(spans):
            self.assertEqual(len({n.voice for n in line}), 1)

    def test_doubled_note_is_written_once(self):
        lines = divide([note(0, 96, 60, 0), note(SHIFT, 100, 60, 1)])
        self.assertEqual([(n.start, n.end) for line in lines for n in line], [(0, 100)])

    def names(self, spans):
        return [part.name for part in arrange_parts([Part('', spans)], [0, 384])]

    def test_names_and_order(self):
        spans = [note(0, 96, 40, 0, 33), note(0, 96, 72, 1), note(0, 96, 67, 2), note(0, 96, 60, 3, 0, '0A')]
        self.assertEqual(self.names(spans), ['Flute 1', 'Flute 2', 'Electric Bass (finger)', 'Instrument 0A'])

    def test_piano_gets_two_staves(self):
        part, = arrange_parts([Part('', [note(0, 96, 76, 0, 1), note(0, 96, 40, 1, 1)])], [0, 384])
        self.assertEqual([[n.pitch for n in staff.notes] for staff in part.staves], [[76], [40]])

    def test_guitar_chords_need_a_reachable_span(self):
        self.assertEqual(len(self.names([note(0, 96, p, p, 25) for p in (52, 59, 64)])), 1)
        self.assertEqual(len(self.names([note(0, 96, p, p, 25) for p in (40, 80)])), 2)


if __name__ == '__main__':
    unittest.main()
