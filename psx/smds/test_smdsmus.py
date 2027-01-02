"""Tests for smdsmus.py with made-up data: python -m unittest psx/smds/test_smdsmus.py"""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smdsmus  # noqa: E402  (it adds tools/ to the path)
from midi_scores import read_midi  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'akao'))
from musicxml_generator import choose_grid  # noqa: E402

QUARTER = 96  # Ticks of the score writer
C, D, E = (step * 19 for step in (0, 2, 4))  # Notes whose length is in the next byte
ENVELOPE = smdsmus.Envelope(0, 15, 127, 10, 15, 1, 3, 3)
SAMPLES = [smdsmus.Sample(bytes(16), 60.0, ENVELOPE, name) for name in 'abcd']


def song(*tracks: str, drums: str = '', commands: dict = None) -> smdsmus.Song:
    """A song from tracks and a drum table in hexadecimal."""
    table, bodies = bytes.fromhex(drums), [bytes.fromhex(track) for track in tracks]
    place = smdsmus.TRACKS + 2 * len(bodies)
    data = bytearray(place)
    data[0x14:0x16] = len(bodies), len(table) // 5
    struct.pack_into('<H', data, 0x20, place)
    data += table
    for i, body in enumerate(bodies):
        struct.pack_into('<H', data, smdsmus.TRACKS + 2 * i, len(data))
        data += body
    return smdsmus.Song('1', 'Song', bytes(data), {0: SAMPLES}, {**smdsmus.COMMANDS, **smdsmus.XENOGEARS} if commands is None else commands)


def note(step: int, length: int, velocity: int = 0x60) -> str:
    return bytes([velocity, step, length]).hex()


def play(*tracks: str, **options) -> smdsmus.Track:
    return smdsmus.perform(song(*tracks, **options)).tracks[0]


def spans(track: smdsmus.Track) -> list:
    return [(n.start, n.end, n.key) for n in track.notes]


class SmdsmusTest(unittest.TestCase):
    def convert(self, made: smdsmus.Song, **settings) -> tuple:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'song.mid')
            smdsmus.write_midi(path, made, {'octaves': {}, 'instruments': {}, 'percussion': {}, 'groups': {}, **settings})
            return read_midi(path)

    def test_gate(self):
        # One tick less than the length, then half of it, then all
        track = play(note(C, 48) + 'a908' + note(D, 48) + 'a910' + note(E, 48) + '90')
        self.assertEqual(spans(track), [(0, 47, 60), (48, 72, 62), (96, 144, 64)])

    def test_length_from_the_table(self):
        self.assertEqual(spans(play('60' + f'{C + 5:02x}' + '9407' + '60' + f'{C + 9:02x}' + '90')), [(0, 63, 60), (64, 87, 84)])

    def test_tie_and_rest(self):
        # The tie comes after another command
        self.assertEqual(spans(play(note(C, 48) + 'e040 8130 8030' + note(D, 48) + '90')), [(0, 95, 60), (144, 191, 62)])

    def test_slur(self):
        track = play('b0' + note(C, 48) + note(D, 48) + 'b1' + note(E, 48) + '90')
        self.assertEqual(spans(track), [(0, 48, 60), (48, 95, 62), (96, 143, 64)])
        self.assertEqual([n.slurred for n in track.notes], [False, True, False])

    def test_repeat_with_an_exit(self):
        track = play('9802' + note(C, 48) + '9a' + note(D, 48) + '99' + note(E, 48) + '90')
        self.assertEqual([n.key for n in track.notes], [60, 62, 60, 64])

    def test_loop(self):
        made = song(note(C, 48) + '91' + note(D, 48) + note(E, 48) + '90', '91' + note(C, 48) + '90')
        self.assertEqual(smdsmus.perform(made).loop, (48, 144))
        voices, intro, loop, _ = self.convert(made)
        self.assertEqual((intro, loop), (QUARTER, 2 * QUARTER))
        self.assertEqual([e['note'] for e in voices[0]['events'] if e['type'] == 'note'], [60, 62, 64, 62, 64])

    def test_tempo(self):
        made = smdsmus.perform(song('a080' + note(C, 48) + '90'))
        self.assertEqual(smdsmus.find_tempos(made.tracks, made.end), {0: 150.0})

    def test_games_read_a_command_differently(self):
        self.assertEqual(spans(play('bc000000' + note(C, 48) + '90')), [(0, 47, 60)])
        with self.assertRaises(ValueError):  # Final Fantasy Tactics has no such command
            play('bc000000' + note(C, 48) + '90', commands=smdsmus.COMMANDS)

    def test_unknown_command(self):
        with self.assertRaises(ValueError):
            play('8290')

    def test_swell(self):
        levels = dict(play('f8 20 04 60' + note(C, 48) + note(D, 48) + '90').volumes)
        self.assertEqual([levels[time] for time in (0, 4, 48, 52)], [0x20, 0x60, 0x20, 0x60])

    def test_drum_table(self):
        # Key 3C plays program 2 at key 40, with the pan to the left
        made = song('ae' + note(C, 48) + note(D, 48) + '90', drums='3c 02 40 7f 10')
        track = smdsmus.perform(made).tracks[0]
        self.assertEqual([(n.program, n.key) for n in track.notes], [((0, 2, True), 60)])  # The other key isn't in the table
        self.assertIn((0, 0x10), track.pans)
        voices, *_ = self.convert(made, percussion={'c': 38})
        events = [e for e in voices[0]['events'] if e['type'] == 'note']
        self.assertEqual([(e['note'], e['percussion']) for e in events], [(38, True)])

    def test_programs_of_one_instrument_share_a_part(self):
        made = song('ac00' + note(C, 48) + 'ac01' + note(D, 48) + 'ac02' + note(E, 48) + '90')
        voices, *_ = self.convert(made, groups={0: [[0, 1]]}, octaves={'b': 1})
        self.assertEqual([[e['note'] for e in voice['events'] if e['type'] == 'note'] for voice in voices], [[60, 74], [64]])

    def test_a_new_bank_counts_from_the_next_program(self):
        track = play('ac02 fe07' + note(C, 48) + 'ac02' + note(D, 48) + '90')
        self.assertEqual([n.program for n in track.notes], [(0, 2, False), (7, 2, False)])

    def test_a_program_resets_the_envelope(self):
        track = play('c205 c705 03' + note(C, 48) + 'ac01' + note(D, 48) + '90')
        self.assertEqual([smdsmus.changes_in(track.envelopes, n.start) for n in track.notes], [{'attack': 5, 'decay': 5, 'level': 3}, {}])

    def test_envelope_registers(self):
        self.assertEqual(ENVELOPE.registers(), (0x00FF, 0x5FCA))
        self.assertEqual(ENVELOPE._replace(attack_mode=5, sustain_mode=7, release_mode=7).registers(), (0x80FF, 0xDFEA))

    def test_drum_named_as_an_instrument(self):
        # It sounds at the key in the table, not at the one that plays it
        voices, *_ = self.convert(song('ae' + note(C, 48) + '90', drums='3c 02 40 7f 10'), percussion={'c': 38}, instruments={'c': 47})
        self.assertEqual([(e['note'], e['percussion']) for e in voices[0]['events'] if e['type'] == 'note'], [(64, False)])

    def test_silence_before_the_first_bar(self):
        made = song('9704048010f90101' + note(C, 48) + '90')
        voices, *_ = self.convert(made)
        self.assertEqual([e['time'] for e in voices[0]['events'] if e['type'] == 'note'], [0])

    def test_grid_of_a_very_short_bar(self):
        self.assertEqual(choose_grid([0, 3], 5), (5, True, 0))


if __name__ == '__main__':
    unittest.main()
