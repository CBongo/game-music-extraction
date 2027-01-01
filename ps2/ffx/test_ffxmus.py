"""Tests for ffxmus.py with made-up data: python -m unittest ps2/ffx/test_ffxmus.py"""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ffxmus  # noqa: E402  (it adds tools/ to the path)
from follow_beat import follow_beat  # noqa: E402
from midi_scores import read_midi, repeat_metres  # noqa: E402

BLOCK = bytes([0, 1]) + bytes(14)  # An ADPCM block that ends the sample
QUARTER = 96  # Ticks of the score writer


def region(high: int, sample: int = 0, velocity: int = 127, stereo: int = 0) -> bytes:
    return struct.pack('<4B2I2HxxBb4B8x', stereo, 0, 1, 0, 16 * sample, 0, 0, 0, 0, 0, high, velocity, 127, 0x40)


def bank(*programs: list, samples: int = 4) -> bytes:
    starts, body = [], b''
    for regions in programs:
        starts.append(32 + 4 * len(programs) + len(body))
        body += b''.join(regions)
    # Each sample has another first byte, so that they have different hashes
    sound = b''.join(bytes([i]) + BLOCK[1:] for i in range(samples))
    return struct.pack('<2sH3I16x', b'WD', 1, len(sound), len(programs), len(body) // 32) + struct.pack(f'<{len(starts)}I', *starts) + body + sound


def sequence(*tracks: bytes) -> bytes:
    return struct.pack('<4s2HB3xBxHI12x', b'BGM ', 1, 1, len(tracks), 120, 48, 0) + b''.join(struct.pack('<I', len(track)) + track for track in tracks)


def song(tracks: list, wd: bytes) -> ffxmus.Song:
    return ffxmus.Song('1', 'Song', 120, 48, ffxmus.read_events(sequence(*tracks)), ffxmus.read_bank(wd))


class FfxmusTest(unittest.TestCase):
    def convert(self, made: ffxmus.Song, **settings) -> tuple:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'song.mid')
            ffxmus.write_midi(path, made, {'octaves': {}, 'instruments': {}, 'percussion': set(), **settings})
            return read_midi(path)

    def test_notes_keep_the_last_key_and_velocity(self):
        # Note C, off, again; E at the same velocity; off E; louder E
        events = bytes.fromhex('00113c40 3018 0010 0018 00123e 301a3e 001350 3018 0000')
        made = song([b'\0\0', events], bank([region(127)]))
        notes, _, _ = ffxmus.collect(made, {0: False}, {})
        self.assertEqual([(n.start, n.end, n.key) for n in notes], [(0, 48, 60), (48, 48, 60), (48, 96, 62), (96, 144, 62)])
        self.assertEqual([n.velocity for n in notes[:3]], [notes[0].velocity] * 3)
        self.assertGreater(notes[3].velocity, notes[0].velocity)

    def test_unknown_event(self):
        with self.assertRaises(ValueError):
            ffxmus.read_events(sequence(b'\0\x07\0\0'))

    def test_songs_from_the_disc(self):
        bgm = sequence(b'\0\0', bytes.fromhex('002001 00113c40 3018 0000'))
        other = bgm[:4] + struct.pack('<2H', 2, 2) + bgm[8:]
        wd = bank([region(127)], [region(127, 1)], samples=2)
        files = (b'\1' * 9, wd, bgm, other)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(ffxmus, 'MUSIC', range(2048, 2048 * 5)), redirect_stderr(StringIO()) as errors:
            path = Path(folder, 'disc.iso')
            path.write_bytes(b''.join(data.ljust(2048, b'\0') for data in files))
            (first, data), (second, _) = ffxmus.load_disc(path, {1: 'One', 2: 'Two'})
        self.assertEqual((first.id, first.title, data[:len(bgm)]), ('ffx001', 'One', bgm))
        self.assertEqual(first.bank, ffxmus.read_bank(wd))
        # Without a bank, the notes are still there
        self.assertIn('Two: no bank', errors.getvalue())
        self.assertEqual(len(ffxmus.collect(second, {1: False}, {})[0]), 1)

    def test_names_decide_what_is_a_drum(self):
        made = song([b'\0\0', bytes.fromhex('002000 00113c40 3018 002001 00113c40 3018 0000')], bank([region(127, 0)], [region(127, 1)]))
        pitched, drum = made.bank[0][0].hash, made.bank[1][0].hash
        # Measured the other way around
        voices, *_ = self.convert(made, percussion={pitched}, instruments={pitched: 73, drum: -38})
        self.assertEqual([(e['percussion'], e['program'], e['note']) for v in voices for e in v['events'] if e['type'] == 'note'], [(False, 73, 60), (True, None, 38)])

    def test_region_by_key_then_velocity(self):
        regions = ffxmus.read_bank(bank([region(40, 0), region(60, 1, velocity=64), region(60, 2), region(127, 3)]))[0]
        found = [regions.index(ffxmus.find_region(regions, key, velocity)) for key, velocity in ((40, 127), (41, 64), (60, 65), (61, 1))]
        self.assertEqual(found, [0, 1, 2, 3])

    def test_stereo_region(self):
        regions = ffxmus.read_bank(bank([region(40, 0, stereo=1), region(40, 1, stereo=1), region(127, 2, stereo=1), region(127, 3, stereo=1)]))[0]
        self.assertEqual(regions.index(ffxmus.find_region(regions, 41, 100)), 2)

    def test_loop_needs_the_second_track(self):
        wd = bank([region(127)])
        self.assertEqual(ffxmus.find_loop(song([b'\0\0', b'\x31\x02\x30\x03\0\0'], wd)), (48, 96))  # A tick late
        self.assertIsNone(ffxmus.find_loop(song([b'\0\0', b'\x30\x03\0\0', b'\0\x02\x30\0'], wd)))

    def test_drums_and_expression(self):
        made = song([b'\0\0', bytes.fromhex('00243f 00113c7f 3018 0000'), bytes.fromhex('002001 0011247f 3018 0000')], bank([region(127)], [region(127, 1)]))
        voices, *_ = self.convert(made, percussion={made.bank[1][0].hash})
        notes = [next(e for e in voice['events'] if e['type'] == 'note') for voice in voices]
        self.assertEqual([note['percussion'] for note in notes], [False, True])
        self.assertLess(notes[0]['velocity'], notes[1]['velocity'])

    def test_metres_and_pluck(self):
        # 3/4, then 4/4 from the second bar. A note of one tick is written as a 16th
        made = song([bytes.fromhex('000c0304 81100c0404 0000'), bytes.fromhex('00113c7f 0118 0000')], bank([region(127)]))
        voices, _, _, metres = self.convert(made)
        self.assertEqual(metres, [(0, 3, 4), (3 * QUARTER, 4, 4)])
        self.assertEqual(voices[0]['events'][0]['duration'], QUARTER // 4)

    def test_loop_inside_a_bar(self):
        # The loop goes from beat 5 to beat 15 of bars in 3/4: one beat is left of bar 2
        self.assertEqual(repeat_metres({0: (3, 4)}, 5 * 48, 15 * 48, 48), {0: (3, 4), 15 * 48: (1, 4), 16 * 48: (3, 4)})
        # It ends half a beat into a bar
        self.assertEqual(repeat_metres({0: (3, 4)}, 0, 312, 48), {0: (3, 4), 144: (7, 8), 312: (3, 4)})
        self.assertEqual(repeat_metres({0: (3, 4)}, 144, 288, 48), {0: (3, 4)})

    def test_metres_in_the_loop(self):
        self.assertEqual(repeat_metres({0: (4, 4), 192: (3, 4)}, 0, 336, 48), {0: (4, 4), 192: (3, 4), 336: (4, 4), 528: (3, 4)})


class FollowBeatTest(unittest.TestCase):
    def test_pauses_and_unsteady_notes(self):
        # Bars of six eighths and a held chord, twice. Everything after the pauses is late
        starts = [0, 0.55, 1.03, 1.52, 2.05, 2.5, 3.1, 6.5, 7.0, 7.55, 8.02, 8.5, 9.0, 9.6, 13.0]
        beats = follow_beat(starts, 3, pedal=[3.05, 6.45, 9.55, 12.95])
        self.assertEqual(beats.written, [0, 0.5, 1, 1.5, 2, 2.5, 3, 6, 6.5, 7, 7.5, 8, 8.5, 9, 12])
        self.assertEqual(beats.held, [3, 9])
        self.assertEqual(beats.slowing(), [])

    def test_steady_song_stays_as_it_is(self):
        starts = [0, 0.5, 1, 1.75, 2, 3, 3.25, 3.5, 4, 6]
        beats = follow_beat(starts, 3)
        self.assertEqual((beats.written, beats.held), (starts, []))

    def test_slowing_down(self):
        starts = [i / 2 for i in range(24)]
        for step in (0.54, 0.56, *[0.6] * 9):
            starts.append(starts[-1] + step)
        beats = follow_beat(starts, 3)
        self.assertEqual(beats.written, [i / 2 for i in range(35)])
        self.assertGreaterEqual(beats.slowing()[-1][1], 1.1)

    def test_note_before_the_beat_and_pedal(self):
        beats = follow_beat([0, 0.5, 1, 1.5, 2, 2.5, 2.88, 3, 3.5, 4], 3)
        self.assertEqual(beats.leads_to(2.88), 3)
        self.assertIsNone(beats.leads_to(2.5))
        # Let go early, but the pedal holds it: up to the next note. Without the pedal, an eighth
        self.assertEqual((beats.end(0, 0.2, 2.9), beats.end(0, 0.2, None), beats.end(3, 3.56, None)), (0.5, 0.5, 3.5))


if __name__ == '__main__':
    unittest.main()
