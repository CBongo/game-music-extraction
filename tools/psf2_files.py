"""List the files inside the PSF2 rips of PlayStation 2 games, or unpack them (gme-55b.15).

    python -I tools/psf2_files.py FOLDER [OUT]    # OUT gets a folder per PSF2 file

A PSF2 file is a small compressed file system: https://wiki.neillcorlett.com/PSF2Format. What it unpacks is game data: keep OUT out of git.
"""
import re
import struct
import sys
import zlib
from pathlib import Path
from typing import Dict, Iterator, Tuple

ENTRY = 48  # Bytes: name[36], offset, size, block size
LARGEST = 1 << 26  # Bytes. No file inside is near this; a damaged size could be


def files(path: Path) -> Iterator[Tuple[str, bytes]]:
    """Yield the path and content of each file inside."""
    data = path.read_bytes()
    if data[:4] != b'PSF\x02':
        raise ValueError(f'{path.name} is not a PSF2 file')
    area = data[16:16 + struct.unpack_from('<I', data, 4)[0]]

    def walk(folder: int, prefix: str, depth: int) -> Iterator[Tuple[str, bytes]]:
        count, = struct.unpack_from('<I', area, folder)
        for pos in range(folder + 4, min(folder + 4 + ENTRY * count, len(area) - ENTRY + 1), ENTRY):
            name = prefix + area[pos:pos + 36].split(b'\0')[0].decode('latin-1')
            offset, size, block = struct.unpack_from('<3I', area, pos + 36)
            if not size and not block and offset and depth < 8:
                yield from walk(offset, name + '/', depth + 1)
            elif block and size <= LARGEST:
                blocks = -(-size // block)
                content, start = b'', offset + 4 * blocks
                for length in struct.unpack_from(f'<{blocks}I', area, offset):
                    content += zlib.decompressobj().decompress(area[start:start + length], block)
                    start += length
                yield name, content[:size]
            else:
                yield name, b''

    if len(area) >= 4:
        yield from walk(0, '', 0)


def main() -> None:
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    folder = Path(sys.argv[1])
    for path in sorted(p for p in folder.iterdir() if p.suffix.lower() in ('.psf2', '.minipsf2', '.psf2lib')):
        print(path.name)
        for name, content in files(path):
            print(f'  {len(content):8} {content[:4].hex()} {name}')
            if len(sys.argv) == 3:
                # The names come from the file, so keep only plain parts of them
                parts = [re.sub(r'[^\w. -]', '_', part) for part in name.split('/') if part.strip('. ')]
                target = Path(sys.argv[2], path.stem.strip('. '), *parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)


if __name__ == '__main__':
    main()
