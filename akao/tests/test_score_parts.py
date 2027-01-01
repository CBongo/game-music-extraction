"""Tests of how a song's notes are shared out among players. Run: python -m unittest akao/tests/test_score_parts.py"""
from pathlib import Path
import random
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from musicxml_generator import QUARTER, MusicXmlGenerator, build_measures, choose_clef, choose_grid, estimate_key, find_repeat, judge_feel, make_compound, mark_dynamics, mark_staccato, restate_tempos, straighten_swing, set_keys, tempo_unit, write_tempos  # noqa: E402
from score_parts import SHIFT, Part, ScoreNote, Span, align_strums, arrange_parts, choose_clefs, divide, drop_echoes, find_graces, mark_instruments, merge_tremolos, merge_trills, split_slides, two_voices  # noqa: E402


def note(start, end, pitch, voice=0, program=73, instrument='17', named=True):
    return Span(start, end, pitch, (100, 100), False, voice, program, instrument, named)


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

    def test_hands_of_a_voice_with_chords(self):
        # An arpeggio in eighths up to the middle of the keyboard and back, below a held chord and two more, twice
        arpeggio, melody = (52, 59, 64, 66, 64, 59), ((0, 144, (67, 76)), (144, 48, (71,)), (192, 48, (74, 76)), (240, 48, (73, 78)))
        left = [note(bar + 48 * i, bar + 48 * i + 48, pitch, program=0) for bar in (0, 288) for i, pitch in enumerate(arpeggio)]
        right = [note(bar + start, bar + start + length, pitch, program=0) for bar in (0, 288) for start, length, chord in melody for pitch in chord]
        part, = arrange_parts([Part('', left + right)], [0, 288])
        self.assertEqual([sorted((n.start, n.pitch) for n in staff.notes) for staff in part.staves],
                         [sorted((n.start, n.pitch) for n in hand) for hand in (right, left)])

    def test_tiny_notes_of_a_chord(self):
        rng = random.Random(2)
        for _ in range(200):
            spans = [note(s, s + rng.choice((2, SHIFT, 12, 60)), 40 + voice * 6, voice)
                     for voice in range(4) for s in range(0, 480, 48) if rng.random() < 0.7]
            lines = divide(spans)
            self.assertEqual(sorted((n.start, n.pitch) for line in lines for n in line), sorted((n.start, n.pitch) for n in spans))
            self.assertTrue(all(n.end > n.start for line in lines for n in line))

    def test_key_of_a_song_that_fits_two(self):
        def key(*pitches):
            return estimate_key([Part('', [note(i * 96, i * 96 + 96, p) for i, p in enumerate(pitches)])])

        shared = [62, 64, 66, 67, 69, 71]  # D major without its C sharp, G major without its C
        self.assertEqual(key(*shared, 62, 66, 69), 2)
        self.assertEqual(key(*shared, 67, 71, 62), 1)
        self.assertEqual(key(60, 62, 64, 65, 67, 69, 65), 0)  # C fits as well as F
        self.assertIsNone(key(*range(60, 72)))

    def keys(self, *sections, repeat=None):
        """Bar and key of each signature, for sections of (bars, tonic of a major scale). The tonic None is all twelve notes."""
        pitches = [(p + (tonic or 0)) for bars, tonic in sections for _ in range(bars)
                   for p in ((0, 2, 4, 5, 7, 9, 11, 12) if tonic is not None else (0, 1, 3, 4, 6, 8, 10, 11))]
        voice = [ScoreNote(i * 48, i * 48 + 48, [60 + p]) for i, p in enumerate(pitches)]
        measures = build_measures([(0, 4, 4)], len(pitches) * 48)
        if repeat:
            measures[repeat[0]].repeat_start = measures[repeat[1]].repeat_end = True
        set_keys([Part('', [note(n.start, n.end, n.pitches[0]) for n in voice], voices=[voice])], measures)
        return [(0, measures[0].key)] + [(i, m.key) for i, m in enumerate(measures) if m.new_key]

    def test_key_changes(self):
        self.assertEqual(self.keys((16, 0)), [(0, 0)])
        self.assertEqual(self.keys((12, 0), (12, 4)), [(0, 0), (12, 4)])
        self.assertEqual(self.keys((12, 0), (4, 4), (12, 0)), [(0, 0)])  # Too short
        self.assertEqual(self.keys((12, 8), (12, 6)), [(0, -4), (12, -6)])  # Gb rather than F# after flats

    def test_no_part_needs_more_than_7_sharps(self):
        for transposition, key in (((0, 0), 6), ((-7, 1), 6), ((-2, 2), -6)):
            part = Part('', [note(i * 48, i * 48 + 48, 66 + p) for i, p in enumerate((0, 2, 4, 5, 7, 9, 11, 12) * 8)], transposition=transposition)
            measures = build_measures([(0, 4, 4)], 64 * 48)
            set_keys([part], measures)
            self.assertEqual(measures[0].key, key)

    def test_key_again_where_the_song_repeats(self):
        self.assertEqual(self.keys((12, 0), (12, 4), repeat=(4, 23)), [(0, 0), (4, 0), (12, 4)])

    def slid(self, *slides, length=384):
        """(start, end, pitch, slide, approach) of the notes that a C with slides is written as."""
        return [(s.start, s.end, s.pitch, s.slide, s.approach) for s in split_slides(note(0, length, 60), list(slides))]

    def test_quick_slides_are_notes(self):
        self.assertEqual(self.slid((96, 6, 7), (192, 6, -3)), [(0, 96, 60, 0, 0), (96, 192, 67, 0, 0), (192, 384, 64, 0, 0)])

    def test_slide_into_a_note(self):
        self.assertEqual(self.slid((0, 6, 2)), [(0, 384, 62, 0, 0)])  # Too short to hear
        self.assertEqual(self.slid((0, 16, 2)), [(0, 384, 62, 0, 2)])

    def test_slow_slides(self):
        self.assertEqual(self.slid((96, 96, 5)), [(0, 192, 60, 5, 0), (192, 384, 65, 0, 0)])
        self.assertEqual(self.slid((192, 192, -12)), [(0, 384, 60, -12, 0)])
        self.assertEqual(self.slid((192, 384, -12)), [(0, 384, 60, -6, 0)])  # Cut off halfway

    def test_dip_is_no_note(self):
        self.assertEqual(self.slid((0, 24, -1), (24, 24, 1)), [(0, 384, 60, 0, 1)])
        self.assertEqual(self.slid((96, 24, -1), (120, 24, 1)), [(0, 384, 60, 0, 0)])

    def graced(self, *notes, bpm=120):
        part = Part('', [note(*n) for n in notes])
        find_graces(part, [(0, bpm)])
        return [(n.start, n.end, n.pitch, n.graces) for n in part.notes]

    def test_grace_notes(self):
        self.assertEqual(self.graced((96, 104, 61), (104, 192, 60)), [(96, 192, 60, (61,))])  # On the beat
        self.assertEqual(self.graced((0, 88, 64), (88, 96, 61), (96, 192, 60)), [(0, 96, 64, ()), (96, 192, 60, (61,))])  # Before it
        self.assertEqual(self.graced((96, 102, 57), (102, 108, 59), (108, 192, 60)), [(96, 192, 60, (57, 59))])

    def test_not_grace_notes(self):
        for notes, bpm in ((((0, 8, 60), (8, 96, 60)), 120),  # Struck again
                           (((0, 12, 61), (12, 96, 60)), 60),  # Slow enough to count
                           (((0, 12, 61), (12, 36, 60)), 120),
                           ([(i * 12, i * 12 + 12, 60 + i) for i in range(4)] + [(48, 192, 64)], 120)):  # A run
            self.assertFalse(any(n[3] for n in self.graced(*notes, bpm=bpm)))

    @staticmethod
    def tremolos(starts, levels=None, boundary=None, unit=24, percussion=True, last=None):
        """Merge the strokes of one drum or pitch; (start, end, tremolo) of the notes that are left."""
        part = Part("Drums", [note(s, s + 1 if percussion else s + 10, 38)._replace(levels=(v, v))
                              for s, v in zip(starts, levels or [90] * len(starts))], percussion)
        if last:
            part.notes[-1] = part.notes[-1]._replace(end=last)
        merge_tremolos(part, [0, 384], unit, boundary)
        return [(n.start, n.end, n.tremolo) if n.tremolo else n.start for n in part.notes], part.notes

    def test_drum_roll_and_its_last_hit(self):
        self.assertEqual(self.tremolos(range(0, 97, 12))[0], [(0, 96, 12), 96])
        self.assertEqual(self.tremolos([1, 13, 25, 37])[0], [(0, 48, 12)])  # A tick late
        self.assertEqual(self.tremolos(range(12, 97, 12))[0], [12, (24, 96, 12), 96])
        self.assertEqual(self.tremolos(range(0, 64, 8), unit=32)[0], [(0, 64, 8)])

    def test_fast_roll_starts_on_the_beat(self):
        self.assertEqual(self.tremolos(range(6, 100, 8))[0], [(0, 96, 8), 94])

    def test_no_drum_roll(self):
        for starts in ([0, 12, 24], range(0, 96, 24), range(0, 96, 16), [0, 12, 18, 30, 36, 48]):
            self.assertEqual(self.tremolos(starts)[0], list(starts))

    def test_drum_roll_is_divided(self):
        self.assertEqual(self.tremolos(range(336, 432, 12), boundary=384)[0], [(336, 384, 12), (384, 432, 12)])
        self.assertEqual(self.tremolos(range(0, 96, 12), [90, 60, 60, 60, 90, 60, 60, 60])[0], [(0, 48, 12), (48, 96, 12)])  # Accents

    def test_drum_roll_gets_louder(self):
        merged = self.tremolos(range(0, 96, 12), range(40, 120, 10))[1]
        self.assertEqual([(n.levels, n.change) for n in merged], [((40, 110), (0, 96))])

    def test_held_note_after_a_tremolo(self):
        self.assertEqual(self.tremolos(range(0, 60, 12), percussion=False, last=96)[0], [(0, 48, 12), 48])

    def test_beat_keeps_the_start_of_a_roll(self):
        self.assertEqual(choose_grid([0, 32, 64], 96)[:2], (32, True))
        self.assertEqual(choose_grid([0, 8, 24], 96, [24])[1:], (False, 0))

    def test_trills(self):
        def written(pitches, ticks=12):
            voice = [ScoreNote(i * ticks, i * ticks + ticks, [p]) for i, p in enumerate(pitches)]
            return [(n.start, n.end, n.pitches[0], n.trill) for n in merge_trills(voice)]

        self.assertEqual(written([60, 62] * 4 + [64]), [(0, 96, 60, 2), (96, 108, 64, 0)])
        self.assertEqual(written([62, 60] * 4), [(0, 96, 60, 2)])  # From above
        self.assertEqual(len(written([60, 62] * 2)), 4)
        self.assertEqual(len(written([60, 63] * 4)), 8)
        self.assertEqual(len(written([60, 62] * 4, 24)), 8)

    def test_tied_note_keeps_its_spelling(self):
        # G# in E major held into Ab major, where it would be Ab
        voice = [ScoreNote(0, 768, [68])]
        part = Part('', [note(0, 768, 68)], voices=[voice])
        measures = build_measures([(0, 4, 4)], 768)
        measures[0].key, measures[1].key, measures[1].new_key = 4, -4, True
        elem = ET.Element('part')
        MusicXmlGenerator(None, True)._write_part(elem, 'P1', part, measures, [], {}, False, [])
        self.assertEqual([step.text for step in elem.iter('step')], ['G', 'G'])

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
        spans = [note(0, 96, 40, 0, 33), note(0, 96, 72, 1), note(0, 96, 67, 2), note(0, 96, 60, 3, 0, '0A', False)]
        self.assertEqual(self.names(spans), ['Flute 1 (17)', 'Flute 2 (17)', 'Electric Bass (finger, 17)', 'Instrument 0A'])
        self.assertEqual(self.names([note(0, 96, 60, 0, 0), note(0, 96, 64, 1, 0, '0A', False)]),
                         ['Acoustic Grand Piano (17)', 'Instrument 0A'])

    def test_noise_is_unpitched(self):
        parts = arrange_parts([Part('', [note(0, 96, 60, 0, 122, 'noise'), note(96, 192, 60, 0, 122)])], [0, 384])
        self.assertEqual([(part.name, part.unpitched) for part in parts], [('Seashore (17)', False), ('Seashore (noise)', True)])

    def test_samples_with_one_gm_instrument_stay_apart(self):
        parts = arrange_parts([Part('', [note(0, 96, 72, 0), note(0, 96, 67, 1, instrument='1B'), note(0, 96, 60, 2, 71)])], [0, 384])
        self.assertEqual([part.name for part in parts], ['Flute (17)', 'Flute (1B)', 'Clarinet (17)'])
        self.assertEqual([part.abbreviation for part in parts], ['Fl. (17)', 'Fl. (1B)', 'Cl.'])

    def changes(self, lengths, repeat=None):
        """Texts for a voice that plays the samples 17, 1B and 2C in turn, for so many quarter notes."""
        part, time = Part('', [], voices=[[]]), 0
        for sample, quarters in lengths:
            for _ in range(quarters):
                part.voices[0].append(ScoreNote(time, time + 96, [60], instrument=(73, sample, True)))
                time += 96
        mark_instruments(part, repeat)
        return [(mark.time // 96, mark.text) for mark in sorted(part.marks)]

    def test_instrument_changes_are_written(self):
        self.assertEqual(self.changes([('17', 40)]), [])
        self.assertEqual(self.changes([('17', 32), ('1B', 1), ('17', 31)]), [(0, 'Flute (17)'), (32, 'Flute (1B)'), (33, 'Flute (17)')])

    def test_quick_changes_get_one_text(self):
        self.assertEqual(self.changes([('17', 32), *[('1B', 2), ('17', 6)] * 4, ('2C', 16)]),
                         [(0, 'Flute (17)'), (32, 'alternating:\nFlute (1B)\nFlute (17)'), (64, 'Flute (2C)')])

    def test_instrument_after_the_jump_back(self):
        lengths = [('17', 32), ('1B', 16)]
        self.assertEqual(self.changes(lengths, 16 * 96), [(0, 'Flute (17)'), (16, 'Flute (17)'), (32, 'Flute (1B)')])
        self.assertEqual(self.changes([*lengths, ('17', 16)], 16 * 96), [(0, 'Flute (17)'), (32, 'Flute (1B)'), (48, 'Flute (17)')])

    def test_piano_gets_two_staves(self):
        part, = arrange_parts([Part('', [note(0, 96, 76, 0, 1), note(0, 96, 40, 1, 1)])], [0, 384])
        self.assertEqual([[n.pitch for n in staff.notes] for staff in part.staves], [[76], [40]])

    def hands(self, *lines):
        """Pitches in the right and left hand, for piano lines of (start, end, pitch) in bars of 4/4."""
        spans = [note(*n, voice=idx, program=1) for idx, line in enumerate(lines) for n in line]
        part, = arrange_parts([Part('', spans)], list(range(0, max(s.end for s in spans), 384)))
        return [sorted({n.pitch for n in staff.notes}) for staff in part.staves]

    def test_held_middle_c_is_for_the_left_hand(self):
        chords = [[(192, 288, 63 + p), (288, 384, 62 + p)] for p in (0, 2, 7)]
        self.assertEqual(self.hands([(0, 384, 60)], *chords)[1], [60])

    def test_accompaniment_is_for_the_left_hand(self):
        melody = [(t, t + 48, 78 + t // 48 % 3) for t in range(0, 1536, 48)]
        bass = [(t, t + 96, 62) for t in range(0, 1536, 192)]
        chord = [[(t + 96, t + 144, p) for t in range(0, 1536, 192)] for p in (66, 69)]
        self.assertEqual(self.hands(melody, bass, *chord), [[78, 79, 80], [62, 66, 69]])

    def test_arpeggio_stays_in_one_hand(self):
        pitches = [48, 50, 52, 55, 60, 62, 64, 67, 72, 74, 76, 79, 84, 86, 88, 91]
        lines = [[(i * 24, i * 24 + 192, pitches[i]) for i in range(first, 16, 8)] for first in range(8)]
        self.assertEqual(self.hands(*lines), [pitches])

    def test_clef_changes_only_for_a_passage(self):
        bars = list(range(0, 384 * 8, 384))
        low, high = [[ScoreNote(t, t + 96, [pitch]) for t in range(0, 384 * 8, 96)] for pitch in (48, 76)]
        self.assertEqual(choose_clefs([low[:12] + high[12:16] + low[16:]], bars, True), [True] * 8)
        self.assertEqual(choose_clefs([low[:12] + high[12:]], bars, True), [True] * 3 + [False] * 5)
        self.assertEqual(choose_clefs([high[12:]], bars, True), [False] * 8)  # Rests at the start have the clef of the first notes
        # After low notes the song goes back to a bar in the middle, so that has the bass clef too
        middle = [ScoreNote(0, QUARTER * 4, [84])] + [ScoreNote(QUARTER * 4 * bar, QUARTER * 4 * (bar + 1), [pitch]) for bar, pitch in ((1, 64), (2, 40), (3, 40), (4, 40))]
        self.assertEqual(choose_clefs([middle], bars[:5], False), [False, False, True, True, True])
        self.assertEqual(choose_clefs([middle], bars[:5], False, 1), [False, True, True, True, True])

    def repeat_of(self, melody, *echo):
        """Bars of the repeat of a song with a loop of four bars after a bar of intro, played twice, and an echo voice."""
        loop = [note(384 + t, 384 + t + 96, pitch) for t, pitch in melody]
        parts = [Part('', [note(0, 384, 50)] + [n._replace(start=n.start + t, end=n.end + t) for t in (0, 1536) for n in loop]), Part('', list(echo))]
        repeat = find_repeat(parts, build_measures([(0, 4, 4)], 3456), 384, 1536, [(384, 1536), (408, 1536)])
        return repeat and (repeat[0] / 384, repeat[1] / 384)

    def test_repeat_starts_with_the_loop(self):
        melody = [(t, 60 + t // 96) for t in range(0, 1536, 96)]
        self.assertEqual(self.repeat_of(melody), (1, 5))
        # The end of the loop rings into its first bar, by a held note or some of an echo
        self.assertEqual(self.repeat_of(melody, note(1900, 1960, 70, 1), note(3436, 3456, 70, 1)), (1, 5))
        self.assertEqual(self.repeat_of(melody, *(note(1920 + t, 1940 + t, 70, 1) for t in (24, 48, 72))), (1, 5))
        # Notes at the end of the loop that the intro doesn't have aren't left out
        late = Part('', [note(1536, 1920, 50), note(3072, 3456, 50)])
        parts = [Part('', [note(t, t + 384, 62) for t in range(0, 3456, 384)]), late]
        self.assertEqual(find_repeat(parts, build_measures([(0, 4, 4)], 3456), 384, 1536, [(0, 1536), (384, 1536)]), (384, 1920))
        # The second pass has other notes in its second bar
        self.assertEqual(self.repeat_of(melody, *(note(2304 + t, 2324 + t, 70, 1) for t in range(0, 288, 24))), (3, 7))

    def echo(self, delay, level, pitches=(60, 64, 67, 72), voice=1):
        return [Span(t * 24 + delay, t * 24 + delay + 20, pitches[t % len(pitches)] + t // 8, (level, level), voice=voice)
                for t in range(32)]

    def test_echo_is_left_out(self):
        tune = self.echo(0, 100, voice=0)
        rest = drop_echoes(tune + self.echo(16, 80) + self.echo(32, 50, voice=2))
        self.assertEqual([n._replace(echoed=False) for n in rest], tune)
        self.assertTrue(all(n.echoed for n in rest))

    def test_only_the_echoing_passage_is_left_out(self):
        own = [Span(2000 + t * 24, 2020 + t * 24, 50 + t % 5, (80, 80), voice=1) for t in range(20)]
        self.assertEqual([n for n in drop_echoes(self.echo(0, 100, voice=0) + self.echo(16, 80) + own) if n.voice == 1], own)

    def test_echo_that_begins_with_the_tune(self):
        tune, late = self.echo(0, 100, voice=0), self.echo(16, 80)
        late[0] = late[0]._replace(start=0)
        self.assertEqual(len(drop_echoes(tune + late)), len(tune))

    def test_other_repetitions_are_no_echo(self):
        tune = self.echo(0, 100, voice=0)
        for other in (self.echo(48, 100), self.echo(0, 70), self.echo(16, 80, (60, 60, 60, 60))[:8],
                      self.echo(16, 80)[:9] + [note(t * 24, t * 24 + 20, 40, 1) for t in range(40, 60)]):  # Canon, doubling, one note
            self.assertEqual(drop_echoes(tune + other), tune + other)

    def test_chord_strummed_again_is_no_echo(self):
        spans = [Span(t * 96 + late + i * step, t * 96 + 90, 50 + i * 5 + t % 3, (level, level), voice=i + first)
                 for late, step, level, first in ((0, 4, 100, 0), (36, -4, 80, 3)) for i in range(3) for t in range(12)]
        self.assertEqual(len(drop_echoes(spans)), len(spans))

    def test_strummed_chord_starts_together(self):
        spans = [note(t + 4 * i, t + 4 * i + 48, p, i, 25) for t in range(0, 384, 48) for i, p in enumerate((56, 59, 63))]
        part, = arrange_parts([Part('', spans)], [0])
        self.assertEqual([n.start for n in part.notes], [t + 4 for t in range(0, 384, 48) for _ in range(3)])

    def test_strums_are_even_steps_in_order_of_pitch(self):
        def strum(starts, pitches):
            notes = align_strums([note(t, 200, p, i, 25) for i, (t, p) in enumerate(zip(starts, pitches))])
            return len({n.start for n in notes}), {n.strum for n in notes}
        self.assertEqual(strum((0, 6, 12, 18), (52, 59, 64, 67)), (1, {'up'}))
        self.assertEqual(strum((0, 4, 8), (67, 64, 59)), (1, {'down'}))
        self.assertEqual(strum((0, 0, 2), (52, 59, 64)), (1, {''}))
        self.assertEqual(strum((0, 24, 48), (52, 59, 64)), (3, {''}))
        self.assertEqual({n.strum for n in align_strums([note(t * 8, 400, 50 + t, t % 3, 25) for t in range(12)])}, {''})

    def test_staccato_on_the_beat_after_a_triplet(self):
        """The last note is a plain eighth, not one of a triplet that isn't there."""
        voice = [ScoreNote(start, start + 16, [60]) for start in (0, 32, 64, 96)]
        mark_staccato(voice, build_measures([], 768), {96})
        self.assertEqual([(n.end - n.start, n.staccato) for n in voice], [(32, True)] * 3 + [(48, True)])

    def test_staccato_chords_between_full_notes(self):
        voice = [ScoreNote(t, t + (96 if t % 192 == 0 else 48), [60]) for t in range(0, 768, 96)]
        mark_staccato(voice, build_measures([], 768))
        self.assertEqual([n.staccato for n in voice], [False, True] * 4)
        self.assertEqual({n.end - n.start for n in voice}, {96})

    def test_fast_strums_are_strums(self):
        spans = [note(t + 4 * i, t + 4 * i + 16, p, i, 25) for t in range(0, 160, 16) for i, p in enumerate((56, 59, 63))]
        self.assertEqual({n.strum for n in align_strums(spans)}, {'up'})

    def test_guitar_chords_need_a_reachable_span(self):
        self.assertEqual(len(self.names([note(0, 96, p, p, 25) for p in (52, 59, 64)])), 1)
        self.assertEqual(len(self.names([note(0, 96, p, p, 25) for p in (40, 80)])), 2)

    def voices(self, *lines):
        """Write lines of (start, end, pitch), in one bar, as voices of (start, end, pitches)."""
        notes = [ScoreNote(start, end, [pitch], line=idx) for idx, line in enumerate(lines) for start, end, pitch in line]
        written = two_voices(sorted(notes, key=lambda n: (n.start, n.end)), [0])
        return [[(n.start, n.end, n.pitches) for n in voice] for voice in written]

    def test_arpeggio_is_one_voice(self):
        lines = [[(i * 48, i * 48 + 144, 60 + i)] for i in range(5)]
        self.assertEqual(self.voices(*lines), [[(i * 48, i * 48 + (48 if i < 4 else 144), [60 + i]) for i in range(5)]])

    def test_held_bass_keeps_its_length(self):
        melody = [(t, t + 96, 72) for t in range(0, 384, 96)]
        self.assertEqual(self.voices([(0, 384, 40)], melody), [[(s, e, [p]) for s, e, p in melody], [(0, 384, [40])]])

    def test_two_voices_at_most_and_every_pitch_kept(self):
        rng = random.Random(2)
        for _ in range(100):
            lines = [[(s, s + rng.choice((48, 96)), 40 + i * 5) for s in range(0, 384, 96) if rng.random() < 0.7] for i in range(5)]
            voices = self.voices(*lines)
            self.assertLessEqual(len(voices), 2)
            self.assertEqual(sorted((s, p) for voice in voices for s, _, pitches in voice for p in pitches),
                             sorted((s, p) for line in lines for s, _, p in line))
            for voice in voices:
                self.assertTrue(all(a[1] <= b[0] for a, b in zip(voice, voice[1:])))

    def test_slow_six_eight_is_counted_in_eighths(self):
        measures = build_measures([(0, 6, 8)], 288 * 8)
        self.assertEqual(tempo_unit(measures, [(0, 90)]), ('quarter', 1.5))
        self.assertEqual(tempo_unit(measures, [(0, 38)]), ('eighth', 0.5))
        self.assertEqual(tempo_unit(measures, [(0, 90), (288 * 7, 40)]), ('quarter', 1.5))  # Slows down at the end

    def test_gradual_tempo_changes(self):
        def written(tempos, texts=None):
            return [(m.time // QUARTER, m.text or m.bpm) for m in write_tempos([(t * QUARTER, b) for t, b in tempos], 40 * QUARTER, texts or {})
                    if m.text != '']

        slower = [(0, 81), (4, 78), (5, 75), (6, 72)]
        self.assertEqual(written(slower + [(7, 81)]), [(0, 81), (4, 'ritardando'), (7, 'a tempo')])
        self.assertEqual(written(slower), [(0, 81), (4, 'ritardando'), (6, 72)])  # The new tempo stays
        self.assertEqual(written([(0, 80), (4, 60), (12, 80)]), [(0, 80), (4, 60), (12, 80)])  # Not gradual
        self.assertEqual(written([(0, 80), (4, 79), (5, 78)]), [(0, 80), (5, 78)])  # Too small to write
        self.assertEqual(written([(0, 90), (8, 90), (38, 70), (39, 50)]), [(0, 90), (8, 90), (38, 'molto ritardando')])  # Repeat from 8
        self.assertEqual(written([(0, 90), (8, 60)], {8 * QUARTER: 'ritardando'}), [(0, 90), (8, 'ritardando')])
        self.assertEqual(MusicXmlGenerator._tempo_marks([(0, 90)] + [(QUARTER * 8 + i * 2, 90 - i / 60) for i in range(1, 97)]),
                         [(0, 90), (QUARTER * 8, 89), (QUARTER * 8 + 64, 88)])  # Not from where it is a whole step slower
        waves = [(t, 80 if t % 8 == 0 else 70 if t % 8 == 4 else 75) for t in range(0, 34, 2)]
        self.assertEqual(written(waves)[:5], [(0, 80), (2, 'ritardando'), (6, 'accelerando'), (10, 'simile'), (32, 'a tempo')])

    def test_tempo_again_where_the_beat_changes(self):
        measures = build_measures([(0, 4, 4), (384, 6, 8), (384 + 288 * 6, 4, 4)], 384 * 3 + 288 * 6)
        self.assertEqual(restate_tempos(measures, [(0, 90)]), [(0, 90), (384, 90)])  # Two bars of 4/4 at the end are too few

    def test_feel_of_the_beats(self):
        def judge(*offsets, metre=(4, 4)):
            """The feel of a song of 40 beats that are divided at these offsets in turn."""
            spans = [note(beat * QUARTER + at, beat * QUARTER + at + 20, 60)
                     for beat in range(40) for at in (0, *offsets[beat % len(offsets)])]
            return judge_feel([Part("Flute", spans)], build_measures([(0, *metre)], 40 * QUARTER))

        self.assertEqual(judge((32, 64)), 'compound')
        self.assertEqual(judge((32, 64), (64,), ()), 'compound')
        self.assertEqual(judge((64,)), 'swing')
        self.assertEqual(judge((64,), metre=(6, 4)), 'swing')
        self.assertEqual(judge((48,)), 'straight')
        self.assertEqual(judge((32, 64), (32, 64), (48,)), 'straight')
        self.assertEqual(judge((32, 64), metre=(6, 4)), 'straight')

    def test_swung_pairs_are_plain_eighths(self):
        def notes(*times):
            return [ScoreNote(start, end, [60]) for start, end in times]

        part = Part("Flute", [], voices=[notes((0, 64), (64, 96), (96, 128), (160, 288), (288, 320), (320, 352), (352, 448))],
                    triplet_cells={0: 96, 96: 96, 288: 96, 384: 96})
        straighten_swing(part)
        self.assertEqual([(n.start, n.end) for n in part.voices[0]],
                         [(0, 48), (48, 96), (96, 144), (144, 288), (288, 320), (320, 352), (352, 432)])
        self.assertEqual(part.triplet_cells, {288: 96})  # A real triplet

    def test_compound_beat_has_no_triplets(self):
        part = Part("Flute", [], voices=[[ScoreNote(0, 32, [60]), ScoreNote(32, 64, [62]), ScoreNote(64, 96, [64], change=(64, 80)),
                                          ScoreNote(96, 192, [65])]], triplet_cells={0: 96})
        make_compound(part)
        self.assertEqual([(n.start, n.end) for n in part.voices[0]], [(0, 48), (48, 96), (96, 144), (144, 288)])
        self.assertEqual((part.triplet_cells, part.voices[0][2].change), ({}, (96, 120)))

    def test_clef_with_an_8_above(self):
        self.assertEqual(choose_clef([93, 95, 96, 98]), ('G', '2', 1))
        self.assertEqual(choose_clef([93, 95, 96, 98], False), ('G', '2', 0))  # A flute
        self.assertEqual(choose_clef([72, 74, 76, 77, 79, 93]), ('G', '2', 0))  # One high note

    def test_low_xylophone_is_written_where_it_sounds(self):
        bars = [0, 384]
        for pitch, transposition in ((50, 0), (80, 12)):
            part, = arrange_parts([Part("", [note(0, 96, pitch, program=13)])], bars)
            self.assertEqual(part.transposition, (transposition, 0))

    def test_pickup(self):
        first, second = build_measures([(0, 1, 4), (96, 4, 4)], 480, pickup=True)
        self.assertEqual((first.length, first.beats, first.pickup), (96, 4, True))
        self.assertEqual((second.start, second.length, second.new_metre), (96, 384, False))

    @staticmethod
    def swelling_marks(lengths, fade, levels=(20, 60)):
        """The marks of notes that all fade in alike, then a steady one."""
        part, time = Part("Strings", [], voices=[[]]), 0
        for length in lengths:
            change = time, time + min(length, fade) * QUARTER
            part.voices[0].append(ScoreNote(time, time + length * QUARTER, [60], levels, change=change))
            time += length * QUARTER
        part.voices[0].append(ScoreNote(time, time + 4 * QUARTER, [60], (levels[0], levels[0])))
        mark_dynamics(part, 80, None)
        return [(mark.time / QUARTER, mark.kind, mark.text) for mark in sorted(part.marks)]

    def test_hairpin_ends_with_the_fade(self):
        self.assertEqual(self.swelling_marks([8], 2), [
            (0, 'dynamics', 'ppp'), (0, 'crescendo', ''), (2, 'stop', ''), (2, 'dynamics', 'mp'), (8, 'dynamics', 'ppp')])

    def test_equal_swells_get_one_text(self):
        marks = self.swelling_marks([2, 2, 8, 2, 2], 2)
        self.assertEqual([m[0] for m in marks if m[1] == 'crescendo'], [0, 2])
        self.assertEqual([m for m in marks if m[1] == 'words'], [(0, 'words', 'crescendo ppp\u2013mp on each note in 2 beats')])
        self.assertEqual(marks[-1], (16, 'dynamics', 'ppp'))  # Says that the swells are over

    def test_quick_fade_is_an_attack(self):
        self.assertNotIn('crescendo', [kind for _, kind, _ in self.swelling_marks([8], 0.5)])


if __name__ == '__main__':
    unittest.main()
