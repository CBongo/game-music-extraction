"""Tests for lodmus.py with made-up data: python -m unittest psx/lod/test_lodmus.py"""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lodmus  # noqa: E402  (it adds tools/ to the path)
from midi_scores import read_midi  # noqa: E402

BLOCK = bytes([0, 1]) + bytes(14)  # An ADPCM block that ends the sample


def layer(low: int, high: int, start: int = 0, level: int = 127, bend: int = 2) -> bytes:
    return struct.pack('<3BbH4xBBBBBB', low, high, 60, 0, start // 8, 0, level, 64, bend, 0, 0)


def bank(*patches: tuple, size: int = 32) -> bytes:
    """Patches are (first byte, layers)."""
    offsets, body = [], b''
    for count, layers in patches:
        offsets.append(2 + 2 * len(patches) + len(body))
        body += bytes([count, 127, 64, 0, 0, 0, 0, 0]) + b''.join(layers)
    table = struct.pack(f'<H{len(patches)}H', len(patches) - 1, *offsets) + body
    head = struct.pack('<2I4x4s28i', 0x80 + len(table), size, b'SShd', 0x80, *[-1] * 27)
    return head + table


def sequence(events: bytes, *programs: int, tempo: int = 120) -> bytes:
    channels = b''.join(bytes([0, i, programs[i] if i < len(programs) else 0xFF, 127, 64]) + bytes(11) for i in range(16))
    return struct.pack('<BxHH6x4s', 128, 480, tempo, b'SSsq') + channels + events


def archive(files: list, unit: int = 1) -> bytes:
    table, body, start = b'', b'', 8 + 8 * len(files)
    start += -start % unit
    for data in files:
        table += struct.pack('<2I', (start + len(body)) // unit, len(data))
        body += data + bytes(-len(data) % unit)
    head = b'MRG\x1a' + struct.pack('<I', len(files)) + table
    return head + bytes(-len(head) % unit) + body


class LodmusTest(unittest.TestCase):
    def convert(self, data: bytes, patches: dict, **settings) -> tuple:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'song.mid')
            silent = lodmus.write_midi(path, data, lodmus.read_events(data), patches,
                                       {'title': 'Song', 'octaves': {}, 'instruments': {}, **settings})
            return (*read_midi(path), silent)

    def test_time_follows_the_event(self):
        events = lodmus.read_events(sequence(b'\x90\x3c\x64\x83\x60\x3c\x00\x00\xff\x51\x5a\x00\x60\xff\x2f\x00'))
        self.assertEqual([(e.time, e.status, e.key, e.value) for e in events],
                         [(0, 0x90, 60, 100), (480, 0x90, 60, 0), (480, 0xFF, 0x51, 90), (576, 0xFF, 0x2F, 0)])

    def test_unknown_event(self):
        with self.assertRaises(ValueError):
            lodmus.read_events(sequence(b'\xd0\x01\x02\x00'))

    def test_first_or_all_layers(self):
        layers = [layer(0, 60), layer(50, 127)]
        patches = lodmus.read_bank(bank((1, layers), (0x81, layers)), BLOCK * 2)
        self.assertEqual([len(patches[p].find(55)) for p in (0, 1)], [1, 2])
        self.assertEqual(len(patches[0].find(70)), 1)

    def test_drum_kits(self):
        patches = lodmus.read_bank(bank((1, [layer(36, 36), layer(63, 63)]), (1, [layer(30, 36, bend=0), layer(37, 40, bend=0)]),
                                        (1, [layer(30, 36), layer(37, 40)]), (0, [layer(0, 127, bend=0)])), BLOCK * 2)
        self.assertEqual([patches[p].is_kit for p in range(4)], [True, True, False, False])

    def test_samples_go_on_in_the_next_entries(self):
        head = bank((0, [layer(0, 127, start=32)]), size=48)
        files = [archive([b'\0\0', head, bytes(16)]), bytes(16), BLOCK, b'']
        self.assertEqual(lodmus.load_bank(files, 0)[0].layers[0].data, BLOCK)
        with self.assertRaises(ValueError):
            lodmus.load_bank([files[0], bytes(16), b''], 0)

    def test_disc_image(self):
        def entry(name: bytes, sector: int, size: int) -> bytes:
            length = 33 + len(name) + (len(name) + 1) % 2
            return (struct.pack('<BxI4xI18xB', length, sector, size, len(name)) + name).ljust(length, b'\0')

        packed = archive([b'one', b'second'], 2048)
        sectors = [bytes(2048)] * 16 + [bytes(156) + entry(b'\0', 17, 2048), entry(b'SECT', 18, 2048), entry(b'DRGN0.BIN;1', 19, len(packed))]
        sectors += [packed[i:i + 2048] for i in range(0, len(packed), 2048)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'disc.bin')
            path.write_bytes(b''.join(bytes(24) + s.ljust(2048, b'\0') + bytes(280) for s in sectors))
            self.assertEqual(lodmus.unpack(lodmus.read_archive(path), 2048), [b'one', b'second'])

    def test_loop_and_lead(self):
        # A beat of setup; the loop is marked 2 ticks before the second beat
        loop = b'\xb0\x63\x14\x00\x06\x7f\x02'
        data = sequence(b'\xb0\x07\x7f\x83\x60' b'\x90\x3c\x7f\x83\x5e' + loop + b'\x90\x3c\x00\x00\x3e\x7f\x87\x3e' b'\x3e\x00\x00\xb0\x63\x1e\x00\xff\x2f\x00', 0)
        patches = lodmus.read_bank(bank((0, [layer(0, 127)])), BLOCK * 2)
        voices, intro, length, _, silent = self.convert(data, patches)
        self.assertEqual((intro, length, silent), (96, 192, {}))
        notes = [(e['time'], e['note'], e['levels']) for e in voices[0]['events'] if e['type'] == 'note']
        self.assertEqual(notes[:2], [(0, 60, (127, 127)), (96, 62, (127, 127))])

    def test_volume_is_linear(self):
        patches = lodmus.read_bank(bank((0, [layer(0, 127)])), BLOCK * 2)
        voices, *_ = self.convert(sequence(b'\xb0\x07\x20\x00\x90\x3c\x7f\x60\xb0\x07\x7f\x60\x80\x3c\x00\x00\xff\x2f\x00', 0), patches)
        first, last = voices[0]['events'][0]['levels']
        self.assertAlmostEqual(first, 127 * (32 / 127) ** .5, delta=2)  # A quarter is half as loud in MIDI terms
        self.assertEqual(last, 127)

    def test_kits_share_the_drum_channel(self):
        kit = (1, [layer(36, 36, bend=0), layer(38, 38, bend=0)])
        patches = lodmus.read_bank(bank((0, [layer(0, 127)]), kit), BLOCK * 2)
        data = sequence(b'\x90\x3c\x7f\x00\x91\x24\x7f\x00\x25\x7f\x60\x24\x00\x00\x90\x3c\x00\x00\xff\x2f\x00', 0, 1)
        name = patches[0].layers[0].hash
        voices, _, _, _, silent = self.convert(data, patches, octaves={name: -1}, instruments={name: 40})
        self.assertEqual([(e['note'], e['percussion'], e['program']) for v in voices for e in v['events'] if e['type'] == 'note'],
                         [(48, False, 40), (36, True, None)])
        self.assertEqual(silent, {(1, 1, 37): 1})


if __name__ == '__main__':
    unittest.main()
