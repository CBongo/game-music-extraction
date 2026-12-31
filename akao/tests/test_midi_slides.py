"""Tests of pitch slides in MIDI files. Run: python -m unittest akao/tests/test_midi_slides.py"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from format_base import Pass2State, PitchSlides  # noqa: E402
from ir_events import make_pitch_slide  # noqa: E402
from midi_slides import split_notes, unbend_chords, write_bends  # noqa: E402


def note(start, length, pitch, *slides):
    return {'type': 'note', 'time': start, 'duration': length, 'written_duration': length, 'note': pitch, 'velocity': 100,
            'instrument': '00', 'levels': (100, 100), 'slurred': False, 'percussion': False, **({'slides': list(slides)} if slides else {})}


def split(*slides, length=384):
    return [(n['time'], n['duration'], n['note'], n['bends']) for n in split_notes([note(0, length, 60, *slides)], True)]


class SlideTest(unittest.TestCase):
    def test_quick_slide_is_a_note(self):
        self.assertEqual(split((96, 2, 7), (192, 2, -5)), [(0, 96, 60, []), (96, 96, 67, []), (192, 192, 62, [])])

    def test_quick_slide_at_the_start(self):
        self.assertEqual(split((0, 12, 2)), [(0, 384, 62, [(0, 12, -2, 0)])])

    def test_slow_slide_is_a_bend(self):
        self.assertEqual(split((96, 96, 2)), [(0, 384, 60, [(96, 96, 0, 2)])])

    def test_interrupted_slide_goes_on_from_its_pitch(self):
        self.assertEqual(split((0, 96, 4), (48, 96, -4)), [(0, 384, 60, [(0, 96, 0, 4), (48, 96, 2, 0)])])

    def test_noise_does_not_slide(self):
        state = Pass2State(noise=True, program=40)
        slides = PitchSlides(2)
        slides.command(make_pitch_slide(0, 24, 12))
        noise = {**note(0, 96, 36), **state.noise_note()}
        slides.note(noise)
        self.assertNotIn('slides', noise)
        self.assertEqual((noise['program'], noise['note']), (122, 60))
        state.noise = False
        self.assertEqual(state.noise_note(), {})
        self.assertEqual([e['patch'] for e in state.midi_events], [122, 40])

    def test_wide_slide_is_a_jump(self):
        self.assertEqual(split((96, 96, -48)), [(0, 192, 60, []), (192, 192, 12, [])])

    def test_a_bend_leaves_other_notes_alone(self):
        def tracks(other):
            result = [{'channel': 0, 'events': split_notes([note(0, 192, 60, (0, 96, 2))], True)},
                      {'channel': 0, 'events': split_notes([other], True)}]
            unbend_chords(result)
            write_bends(result)
            return result[0]['events']

        self.assertEqual([(e['time'], e['note']) for e in tracks(note(100, 50, 70))], [(0, 60), (96, 62)])
        bends = [(e['time'], e['semitones']) for e in tracks(note(300, 50, 70)) if e['type'] == 'pitch_bend']
        self.assertEqual((bends[0], bends[-2:]), ((0, 0), [(96, 2), (300, 0)]))


if __name__ == '__main__':
    unittest.main()
