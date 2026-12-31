"""
Read PSF rips of PlayStation games: a folder of them stands in for a disc image.

A PSF file is a compressed snapshot of the console's memory with one song and the game's sound driver. minipsf files
hold only what differs from a shared psflib. See https://wiki.neillcorlett.com/PSFFormat (gme-55b.3)
"""

import re
import struct
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

RAM_SIZE = 0x200000
EXE_HEADER = 0x800  # The program inside starts after it
OWN_SET = 0x100  # Plus the song's number: its sample set, in games where all songs give theirs the same number
MOST_LIBRARIES = 10  # Nested deeper than this, the files refer to each other in a circle


def read_psf(path: Path) -> Tuple[bytes, Dict[str, str]]:
    """Read one file: its PlayStation program (which may be empty) and its tags, such as title and _lib."""
    data = path.read_bytes()
    if data[:4] != b'PSF\x01':
        raise ValueError(f"{path.name} is not a PlayStation PSF file")
    reserved, size = struct.unpack_from('<2I', data, 4)
    end = 16 + reserved + size
    program = zlib.decompressobj().decompress(data[16 + reserved:end], EXE_HEADER + RAM_SIZE) if size else b''
    tags = {}
    if data[end:end + 5] == b'[TAG]':
        for line in data[end + 5:].decode('cp1252', errors='replace').splitlines():
            name, found, value = line.partition('=')
            if found:
                tags[name.strip().lower()] = value.strip()
    return program, tags


def make_psf(memory: bytes, address: int, game: str) -> bytes:
    """Make a file from data in memory. vgmtrans tells AKAO versions before 3 apart by the title of the game in it."""
    program = zlib.compress(bytes(0x18) + struct.pack('<2I', address, len(memory)) + bytes(EXE_HEADER - 0x20) + memory)
    return b'PSF\x01' + struct.pack('<3I', 0, len(program), zlib.crc32(program)) + program + f'[TAG]game={game}\n'.encode()


def _load(path: Path, memory: bytearray, depth: int = 0) -> None:
    """Load a file into memory: the main library first, then the file itself, then the other libraries."""
    if depth > MOST_LIBRARIES:
        raise ValueError(f"{path.name}: the libraries refer to each other")
    program, tags = read_psf(path)

    def library(name: str) -> Path:
        # Only from the same folder, whatever the tag says
        return path.parent / re.split(r'[\\/]', name)[-1]

    if '_lib' in tags:
        _load(library(tags['_lib']), memory, depth + 1)
    if len(program) > EXE_HEADER:
        address, size = struct.unpack_from('<2I', program, 0x18)
        address &= RAM_SIZE - 1
        text = program[EXE_HEADER:EXE_HEADER + size][:RAM_SIZE - address]
        memory[address:address + len(text)] = text
    number = 2
    while f'_lib{number}' in tags:
        _load(library(tags[f'_lib{number}']), memory, depth + 1)
        number += 1


@lru_cache(maxsize=4)
def memory_of(path: Path) -> bytes:
    """The console's memory, from address 80000000, once a file and its libraries are loaded."""
    memory = bytearray(RAM_SIZE)
    _load(path, memory)
    return bytes(memory)


def list_psfs(folder: Path) -> List[Path]:
    """The songs in a folder, without the libraries."""
    return sorted(path for path in folder.iterdir() if path.suffix.lower() in ('.psf', '.minipsf'))


def akao_blocks(memory: bytes) -> Iterator[Tuple[int, int, int]]:
    """Find AKAO blocks with the header of version 3: (offset, number, length of the sequence or 0 for a sample set)."""
    pos = memory.find(b'AKAO')
    while pos >= 0:
        number, length = struct.unpack_from('<2H', memory, pos + 4)
        yield pos, number, length
        pos = memory.find(b'AKAO', pos + 4)
