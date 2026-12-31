"""Test the PSF reader with small made-up files: python -m unittest akao/tests/test_psf.py"""

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from format_base import Pass2State
from format_psx import AKAODungeon
from ir_events import IREventType
from label_instruments import read_sample_blocks, read_sample_sets
from psf import OWN_SET, akao_blocks, list_psfs, make_psf, memory_of, read_psf


def psf(address: int = 0, text: bytes = b'', tags: str = '') -> bytes:
    program = zlib.compress(bytes(0x18) + struct.pack('<2I', address, len(text)) + bytes(0x7E0) + text) if text else b''
    return b'PSF\x01' + struct.pack('<3I', 4, len(program), 0) + b'rsvd' + program + (b'[TAG]' + tags.encode('cp1252') if tags else b'')


def sample_set(number: int, first: int) -> bytes:
    """A sample set with one sample of 16 bytes."""
    return (b'AKAO' + struct.pack('<2H', number, 0) + bytes(12) + struct.pack('<3I', 16, first, 1)).ljust(0x40, b'\0') + bytes(32)


def sequence(number: int, samples: int) -> bytes:
    return (b'AKAO' + struct.pack('<2H', number, 0x40) + bytes(12) + struct.pack('<H', samples)).ljust(0x40, b'\0')


class PsfTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def write(self, name: str, data: bytes) -> Path:
        path = self.folder / name
        path.write_bytes(data)
        return path

    def test_tags(self):
        path = self.write('a.psf', psf(0x80010000, b'song', 'title= Café \nbroken\nLength=1:02'))
        self.assertEqual(read_psf(path)[1], {'title': 'Café', 'length': '1:02'})

    def test_order_of_libraries(self):
        """The file replaces its main library, and the second library replaces both."""
        self.write('driver.psflib', psf(0x80010000, b'dddddd'))
        self.write('more.psflib', psf(0x80010004, b'mm'))
        path = self.write('a.minipsf', psf(0x80010002, b'ssss', '_lib=driver.psflib\n_lib2=more.psflib'))
        self.assertEqual(memory_of(path)[0x10000:0x10007], b'ddssmm\0')
        self.assertEqual(list_psfs(self.folder), [path])

    def test_libraries_in_a_circle(self):
        path = self.write('a.psf', psf(tags='_lib=a.psf'))
        with self.assertRaises(ValueError):
            memory_of(path)

    def test_library_outside_the_folder(self):
        path = self.write('a.psf', psf(tags='_lib=../../b.psflib'))
        self.write('b.psflib', psf(0x80010000, b'here'))
        self.assertEqual(memory_of(path)[0x10000:0x10004], b'here')

    def test_other_files(self):
        with self.assertRaises(ValueError):
            read_psf(self.write('a.psf', b'PSF\x02' + bytes(12)))

    def test_different_sets_with_one_number(self):
        """Each song gets its own, unless they are all the same set."""
        self.write('1.psf', psf(0x80010000, sample_set(0, 32) + sequence(1, 0)))
        self.write('2.psf', psf(0x80010000, sample_set(0, 32) + sequence(2, 0)))
        self.assertEqual({number: first for number, (first, _, _) in read_sample_blocks(self.folder).items()}, {0: 32})
        self.write('3.psf', psf(0x80010000, sample_set(0, 40) + sequence(3, 0)))
        self.assertEqual({number: first for number, (first, _, _) in read_sample_blocks(self.folder).items()},
                         {OWN_SET + 1: 32, OWN_SET + 2: 32, OWN_SET + 3: 40})

    def test_song_sets_before_sound_effects(self):
        """Set 5 is the effects in the first file, and another song's own set in the second."""
        effects = sample_set(5, 90)
        self.write('1.psf', psf(0x80010000, sample_set(4, 32) + sequence(1, 4) + effects))
        path = self.write('2.psf', psf(0x80010000, sample_set(5, 40) + sequence(2, 5) + effects))
        self.assertEqual([(number, length) for _, number, length in akao_blocks(memory_of(path))], [(5, 0), (2, 0x40), (5, 0)])
        self.assertEqual({number: first for number, (first, _, _) in read_sample_blocks(self.folder).items()}, {4: 32, 5: 40})

    def test_make_psf(self):
        path = self.write('a.psf', make_psf(b'song', 0x80010000, 'A Game'))
        self.assertEqual(memory_of(path)[0x10000:0x10005], b'song\0')
        self.assertEqual(read_psf(path)[1], {'game': 'A Game'})

    def test_old_sample_set(self):
        """Version 1.2: addresses in sound memory, and a pitch for each of the 12 notes."""
        header = (b'AKAO' + bytes(12) + struct.pack('<4I', 0x1030, 48, 7, 9)).ljust(0x40, b'\0')
        table = b''.join(struct.pack('<II8BI', start, start + 16, 1, 2, 3, 4, 5, 5, 6, 7, 0x2000).ljust(64, b'\0') for start in (0x1030, 0x1040))
        samples = bytes(16) + b'\0\x03'.ljust(16, b'\0') + bytes(16)  # The second block ends both samples
        self.write('1.psf', psf(0x80010000, header + table + samples))
        found = read_sample_sets(self.folder)[0]
        self.assertEqual({number: len(sample['data']) for number, sample in found.items()}, {7: 32, 8: 16})
        self.assertEqual([found[7][name] for name in ('loop', 'unity', 'tune')], [16, 72, 2.0])
        self.assertEqual(found[7]['adsr'], (0x8123, 0xC125))


class DungeonTest(unittest.TestCase):
    """Songs of Chocobo's Mysterious Dungeon."""

    def test_unpack(self):
        items = b'\x07abc' + struct.pack('<H', 0x3BE | 3 << 10)  # abc, then 6 bytes from the start of the output
        copy_of_zeros = struct.pack('<H', 0x100)
        data = items + copy_of_zeros
        self.assertEqual(AKAODungeon.unpack(struct.pack('<H', 2 + len(data)) + data + b'more'), b'abcabcabc\0\0\0')

    def test_song(self):
        """One voice with a split instrument, a drum kit and commands behind FC."""
        voice = bytes([0xFC, 0x15, 48, 3, 0xFC, 0x14, 0, 0, 0x00, 0xFC, 0x04, 0, 0, 0x0B, 0xFC, 0x05, 0xE8, 0x00])
        start = 0x16
        split, kit = start + len(voice), start + len(voice) + 17
        voice = bytearray(voice)
        struct.pack_into('<h', voice, 6, split - (start + 8))
        struct.pack_into('<h', voice, 11, kit - (start + 13))
        tables = bytes([5, 0, 59, 127, 3, 11, 0, 0, 6, 60, 127, 127, 3, 11, 0, 0, 0x80]) + struct.pack('<BBhB', 43, 72, 127 << 7, 64) * 12
        song = b'AKAO' + struct.pack('<2H8xIH', 2, len(voice) + len(tables) + 6, 1, 0) + voice + tables
        handler = AKAODungeon({}, b'')
        header = handler.parse_header(song, 2)
        self.assertEqual(header['split_instruments'], {split: [(5, 0, 59), (6, 60, 127)]})
        self.assertEqual(header['drum_pitches'][36], 72)
        events = handler._parse_track_pass1(song, header['track_offsets'][0], 0, [])[1]
        self.assertEqual([event.type for event in events], [
            IREventType.TIME_SIGNATURE, IREventType.PATCH_CHANGE, IREventType.NOTE, IREventType.PERCUSSION_MODE_ON,
            IREventType.NOTE, IREventType.PERCUSSION_MODE_OFF, IREventType.HALT])  # E8 is FF7's tempo, but not a command here
        state = Pass2State()
        state.instrument = True, split
        self.assertEqual([handler._find_sample(header, state, key) for key in (59, 60)], [5, 6])
        state.percussion_mode, state.drums = True, events[3].metadata['drums']
        self.assertEqual(handler._find_sample(header, state, 36), 43)


if __name__ == '__main__':
    unittest.main()
