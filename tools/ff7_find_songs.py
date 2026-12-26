"""Find the songs on a Final Fantasy VII disc image (gme-9rr.23).

    python tools/ff7_find_songs.py IMAGE [--compare DIR]

The songs are inside other files: compressed field scripts, world map files, minigames and the credits. Prints, for each song id,
its size, a small file that holds it (LZS files first) and the number of files that do. A song with several versions gets a line for
each. --compare checks them against extracted XX.bin files. Movies and models are not searched.
The three US discs have the same songs.
"""

import argparse
import os
import struct
import sys
import zlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'akao'))
from format_psx import Raw2352FileWrapper, decompress_lzs  # noqa: E402 (needs the path above)

FOLDERS = ('FIELD', 'WORLD', 'MINI', 'SOUND', 'STARTUP', 'INIT', 'MENU', 'BATTLE', 'ENEMY6', 'STAGE1', 'STAGE2',
           'MOVIE', 'SNOVA')  # MOVIE also has programs, such as the credits. SNOVA is only on disc 3
SKIP = ('.BSX', '.MIM', '.BCX', '.BOT', '.MAP', '.MOV', '.STR')  # Models, backgrounds, terrain and movies


def unpack(data: bytes) -> list[tuple[str, bytes]]:
    """Return a file's contents, decompressed in whichever way fits."""
    if len(data) > 4 and struct.unpack_from('<I', data)[0] == len(data) - 4:
        return [('lzs', decompress_lzs(data))]
    versions = []
    start = data.find(b'\x1f\x8b\x08')
    while start >= 0:
        try:
            versions.append((f'gzip at {start:#x}', zlib.decompressobj(31).decompress(data[start:])))
        except zlib.error:
            pass
        start = data.find(b'\x1f\x8b\x08', start + 1)
    # An LZS block that begins with a song: its length, a flag byte for 8 plain bytes, then the song
    start = data.find(b'\xffAKAO', 4)
    while start >= 0:
        length, = struct.unpack_from('<I', data, start - 4)
        if 0x10 < length <= len(data) - start:
            versions.append((f'lzs at {start - 4:#x}', decompress_lzs(data[start - 4:start + length])))
            data = data[:start - 4] + bytes(length + 4) + data[start + length:]
        start = data.find(b'\xffAKAO', start + 1)
    return [('', data), *versions]


def find_songs(item: tuple[str, bytes]) -> list[tuple[int, bytes, str, str]]:
    """Return (song id, AKAO block, file, packing) for each song in a file."""
    path, data = item
    found = []
    for packing, content in unpack(data):
        start = content.find(b'AKAO')
        while start >= 0:
            if start + 0x14 <= len(content):
                number, length = struct.unpack_from('<HH', content, start + 4)
                block = content[start:start + 0x10 + length]
                if length and len(block) == 0x10 + length:
                    found.append((number, block, path, packing))
            start = content.find(b'AKAO', start + 4)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('image')
    parser.add_argument('--compare', type=Path, metavar='DIR')
    args = parser.parse_args()

    import pycdlib
    iso = pycdlib.PyCdlib()
    iso.open_fp(Raw2352FileWrapper(args.image))
    files = []
    present = {child.file_identifier().decode('ascii', 'replace') for child in iso.list_children(iso_path='/')}
    for folder in sorted(present.intersection(FOLDERS), key=FOLDERS.index):
        for child in iso.list_children(iso_path=f'/{folder}'):
            path = f"/{folder}/{child.file_identifier().decode('ascii', 'replace')}"
            if child.is_file() and not path.split(';')[0].endswith(SKIP):
                with iso.open_file_from_iso(iso_path=path) as file:
                    files.append((path.split(';')[0], file.read()))
    print(f'{len(files)} files read', file=sys.stderr)

    songs: dict[tuple[int, bytes], list[tuple[int, str, str]]] = defaultdict(list)
    sizes = {path: len(data) for path, data in files}
    with ProcessPoolExecutor(max(1, min(8, (os.cpu_count() or 2) - 2))) as pool:
        for found in pool.map(find_songs, files, chunksize=8):
            for number, block, path, packing in found:
                songs[number, block].append((sizes[path], path, packing))

    for (number, block), places in sorted(songs.items()):
        _, path, packing = min(places, key=lambda place: (place[2] != 'lzs', *place))
        note = ''
        if args.compare:
            extracted = args.compare / f'{number:02x}.bin'
            note = ('  not extracted' if not extracted.exists() else
                    '  same as extracted' if extracted.read_bytes() == block else '  DIFFERS from extracted')
        print(f"{number:02X}  {len(block):6}  {path} {packing or 'plain'}  in {len({p for _, p, _ in places})} files{note}")


if __name__ == '__main__':
    main()
