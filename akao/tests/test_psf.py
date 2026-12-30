"""Test the PSF reader with small made-up files: python -m unittest akao/tests/test_psf.py"""

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from label_instruments import read_sample_blocks
from psf import OWN_SET, akao_blocks, list_psfs, memory_of, read_psf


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


if __name__ == '__main__':
    unittest.main()
