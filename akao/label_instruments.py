#!/usr/bin/env python3
"""
Name the instruments of PSX songs, from labels that people chose by listening.

The games don't say what their samples are. tools/psx_instrument_page.py makes a page that plays the
instruments of some songs. Save the names chosen there. They apply to every song that uses the same samples:

    python label_instruments.py ff9.yaml ff9_disc1.bin ff9_2_labels.json --more-discs ff9_disc2.bin ff9_disc3.bin ff9_disc4.bin
"""

import argparse
import hashlib
import json
import mmap
import struct
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import yaml

from extractor import SequenceExtractor
from format_base import SongMetadata
from psf import OWN_SET, akao_blocks, list_psfs, memory_of

COMMON_SETS = 10  # Sample sets below this number stay loaded for all songs


def read_sample_blocks(image: Path) -> Dict[int, Tuple[int, int, bytes]]:
    """Find the AKAO sample sets on a raw (2352 bytes per sector) disc image, or in a folder of PSF files.

    Returns:
        Set number -> first sample number, number of samples, AKAO block. If the PSF files have different sets with the
        same number (Front Mission 3), the number is OWN_SET + the song's
    """
    sets: Dict[int, Tuple[int, int, bytes]] = {}

    def add(read: Callable[[int], bytes], own: Optional[int] = None):
        header = read(0x44)
        if len(header) == 0x44:
            number, length = struct.unpack_from('<HH', header, 4)
            size, first, count = struct.unpack_from('<3I', header, 0x14)
            if not length and header[0x40:] == bytes(4) and 0 < count <= 256 > first and size < 0x80000:
                sets.setdefault(number if own is None else own, (first, count, read(0x40 + 16 * count + size)))

    if image.is_dir():
        own, others = [], []
        for path in list_psfs(image):
            memory = memory_of(path)
            blocks = list(akao_blocks(memory))
            songs = {struct.unpack_from('<H', memory, pos + 0x14)[0]: number for pos, number, length in blocks if length}
            for pos, number, length in blocks:
                if not length:
                    size, count = struct.unpack_from('<I4xI', memory, pos + 0x14)
                    block = memory[pos:pos + 0x40 + 16 * count + size]
                    if number in songs:
                        own.append((number, OWN_SET + songs.pop(number), block))
                    else:
                        others.append(block)
        per_song = len({number for number, _, _ in own}) < len({block for _, _, block in own})
        # The songs' own sets first: Chocobo Racing's sound effects have the same number as one of them
        for _, song, block in own:
            add(lambda size, block=block: block[:size], song if per_song else None)
        for block in others:
            add(lambda size, block=block: block[:size])
        if not sets:  # Version 1.2 (Chocobo's Mysterious Dungeon): one set for all songs
            memory = memory_of(list_psfs(image)[0])
            for pos, number, length in akao_blocks(memory[:-0x44]):
                address, size, first, end, start = struct.unpack_from('<4I32xI', memory, pos + 0x10)
                # The first sample starts at an address of sound memory. In version 3 it starts at 0
                if not number and not length and start == address >= 0x1000 and first < end <= 256 and size < 0x80000:
                    sets[0] = first, end - first, memory[pos:pos + 0x40 + 64 * (end - first) + size]
        return sets
    with open(image, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        pos = raw.find(b'AKAO')
        while pos >= 0:
            sector, start = divmod(pos, 2352)

            def read(size: int, sector: int = sector, start: int = start) -> bytes:
                count = (start - 24 + size) // 2048 + 1
                data = b''.join(raw[(sector + i) * 2352 + 24:(sector + i) * 2352 + 2072] for i in range(count))
                return data[start - 24:start - 24 + size]

            if 24 <= start < 2072:
                add(read)
            pos = raw.find(b'AKAO', pos + 4)
    return sets


def read_sample_sets(image: Path) -> Dict[int, Dict[int, Dict]]:
    """Read the samples of all sample sets on a disc image, or in a folder of PSF files.

    Returns:
        Set number -> sample number -> dict with 'data' (ADPCM), 'loop' (byte offset), 'unity'
        (key), 'tune' (frequency factor), 'adsr' (the chip's two envelope registers) and 'hash'
    """
    return {number: _parse_sample_set(data, first, count)
            for number, (first, count, data) in read_sample_blocks(image).items()}


def parse_note_table_set(table: bytes, block: bytes, address: int, first: int) -> Dict[int, Dict]:
    """Read samples of versions before 3 in the form of read_sample_sets().

    An instrument has 64 bytes: start, loop, envelope and the pitch registers of the 12 notes from key 72 (FF7 8003145C).

    Args:
        table: The instruments
        block: The samples
        address: Where the samples go in sound memory
        first: Number of the first instrument
    """
    samples = {}
    for i in range(len(table) // 64):
        start, loop, attack, decay, sustain, fall, release, attack_mode, fall_mode, release_mode, pitch = struct.unpack_from(
            '<II8BI', table, i * 64)
        if not address <= start < address + len(block):
            continue
        begin = end = start - address
        while end + 16 <= len(block):
            end += 16
            if block[end - 15] & 1:  # End flag
                break
        samples[first + i] = {
            'data': block[begin:end], 'loop': loop - start, 'unity': 72, 'tune': pitch / 0x1000,
            'adsr': ((attack_mode & 4) << 13 | attack << 8 | decay << 4 | sustain,
                     (fall_mode & 6) << 13 | fall << 6 | (release_mode & 4) << 3 | release),
            'hash': hashlib.md5(block[begin:end] + struct.pack('<I', pitch)).hexdigest()}
    return samples


def _parse_sample_set(data: bytes, first: int, count: int) -> Dict[int, Dict]:
    if data[0x40:0x44] != bytes(4):  # Version 1.2
        table = 0x40 + 64 * count
        return parse_note_table_set(data[0x40:table], data[table:], struct.unpack_from('<I', data, 0x10)[0], first)
    samples = {}
    for i in range(count):
        start, loop, tune, unity, *adsr = struct.unpack_from('<IIhHHH', data, 0x40 + 16 * i)
        end = begin = 0x40 + 16 * count + start
        while end + 16 <= len(data):
            end += 16
            if data[end - 15] & 1:  # End flag
                break
        if end > begin:
            samples[first + i] = {
                'data': data[begin:end], 'loop': loop - start, 'unity': unity, 'adsr': tuple(adsr),
                'tune': 1 + tune / 0x8000 if tune >= 0 else (tune + 0x10000) / 0x10000,
                'hash': hashlib.md5(data[begin:end]).hexdigest()}
    return samples


def find_sample(sets: Dict[int, Dict[int, Dict]], sample_set: int, sample: int) -> Dict:
    """Look a sample up in the song's set, then in the common sets.

    Set 0 fills every number it covers with a placeholder, which the other common sets replace.
    """
    for number in [sample_set, *sorted((n for n in sets if n < COMMON_SETS), reverse=True)]:
        if sample in sets.get(number, {}):
            return sets[number][sample]
    return {}


def decode_adpcm(data: bytes) -> List[float]:
    """Decode PSX ADPCM."""
    filters = [(0, 0), (60, 0), (115, -52), (98, -55), (122, -60)]
    out: List[float] = []
    old = older = 0.0
    for block in range(0, len(data) - 15, 16):
        shift = data[block] & 15
        a, b = filters[min(data[block] >> 4, 4)]
        for byte in data[block + 2:block + 16]:
            for nibble in (byte & 15, byte >> 4):
                value = ((nibble ^ 8) - 8) * 4096 / (1 << (shift if shift < 13 else 9))
                value = max(-32768, min(32767, value + (old * a + older * b) / 64))
                old, older = value, old
                out.append(value)
    return out


def used_samples(extractor: SequenceExtractor, song: SongMetadata) -> Tuple[Dict, Dict[Tuple, Counter]]:
    """Play a song through Pass 2 and note which samples it uses.

    Returns:
        Tuple of (song header, dict of (is drum, instrument) -> Counter of (sample, key))
    """
    handler = extractor.format_handler
    data = extractor.extract_sequence_data(song)
    track_data = extractor.parse_all_tracks(song, data)
    assert track_data is not None
    structure = extractor.analyze_song_structure(track_data)
    length = structure['longest_intro_time'] + structure['longest_loop_time']
    used: Dict[Tuple, Counter] = defaultdict(Counter)
    find_gm = handler._gm_instrument  # type: ignore[attr-defined]

    def record(header, state, key):
        sample = handler._find_sample(header, state, key)  # type: ignore[attr-defined]
        if sample is not None:
            used[state.percussion_mode, key if state.percussion_mode else state.instrument][sample, key] += 1
        return find_gm(header, state, key)

    handler._gm_instrument = record  # type: ignore[attr-defined]
    try:
        for voice in track_data['tracks']:
            handler._parse_track_pass2(track_data, voice, length)
    finally:
        handler._gm_instrument = find_gm  # type: ignore[attr-defined]
    return track_data['header'], used


def play_songs(extractors: List[SequenceExtractor]) -> List[Tuple[SongMetadata, Dict, Dict[Tuple, Counter]]]:
    """Run used_samples() on all songs of the discs. Returns a list of (song, header, used samples)."""
    songs = []
    for extractor in extractors:
        for config in extractor.config['songs']:
            song = SongMetadata(**config)
            if extractor.disc in (None, song.disc):
                songs.append((song, *used_samples(extractor, song)))
    return songs


def complete_labels(labels: Dict[str, int], sets: Dict[int, Dict[int, Dict]], extractors: List[SequenceExtractor]) -> Dict[int, Dict[int, int]]:
    """Find what the labels name in the songs beyond the songs' own sample sets.

    - The common sets: songs refer to those samples by their own set's number, because it can replace them (FF9).
    - The other samples of a key split instrument, in place in `labels`, if the named ones agree. The page
      only has those that its songs play.

    Returns:
        Sample set of a song -> sample -> GM program or negative GM drum key
    """
    songs = play_songs(extractors)
    for _, header, _ in songs:
        for regions in header['split_instruments'].values():
            parts = {info['hash'] for sample, _, _ in regions if (info := find_sample(sets, header['sample_set'], sample))}
            names = {labels[part] for part in parts if part in labels}
            if len(names) == 1 and min(names) >= 0:
                labels.update(dict.fromkeys(parts, names.pop()))
    found: Dict[int, Dict[int, int]] = defaultdict(dict)
    for _, header, used in songs:
        number = header['sample_set']
        samples = {sample for regions in header['split_instruments'].values() for sample, _, _ in regions}
        for sample in {*samples, *(sample for notes in used.values() for sample, _ in notes)} - sets.get(number, {}).keys():
            info = find_sample(sets, number, sample)
            if info and info['hash'] in labels:
                found[number][sample] = labels[info['hash']]
    return found


def apply_labels(labels: Dict[str, int], sets: Dict[int, Dict[int, Dict]], extractors: List[SequenceExtractor], path: Path) -> int:
    """Add names to an instrument file, wherever the samples occur. Returns the number of entries set."""
    common = complete_labels(labels, sets, extractors)
    text = path.read_text(encoding='utf-8')
    comments = ''.join(line for line in text.splitlines(True) if line.startswith('#'))
    known = yaml.safe_load(text) or {}
    changed = 0
    for number, names in common.items():
        known.setdefault(number, {}).update(names)
        changed += len(names)
    for number, samples in sets.items():
        if number < COMMON_SETS:
            continue
        for sample, info in samples.items():
            if info['hash'] == samples.get(sample - 1, {}).get('hash') == samples[max(samples)]['hash']:
                known.get(number, {}).pop(sample, None)  # Unused numbers at the end of a set repeat its last sample
            elif info['hash'] in labels:
                known.setdefault(number, {})[sample] = int(labels[info['hash']])
                changed += 1
    lines = [f"0x{number:02X}: {{{', '.join(f'0x{s:02X}: {gm}' for s, gm in sorted(known[number].items()))}}}\n"
             for number in sorted(known)]
    path.write_text(comments + (''.join(lines) or '{}\n'), encoding='utf-8')
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('config', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('labels', type=Path)
    parser.add_argument('--more-discs', type=Path, nargs='*', default=[], metavar='IMAGE',
                        help='the other discs of FF9; the samples are all on the first')
    args = parser.parse_args()

    chosen = json.loads(args.labels.read_text(encoding='utf-8'))
    labels = {sample: choice['gm'] for samples, choice in chosen.items() if isinstance(choice['gm'], int) for sample in samples.split()}
    extractors = [SequenceExtractor(str(args.config), str(image)) for image in [args.image, *args.more_discs]]
    path = args.config.with_name(extractors[0].config['instrument_file'])
    print(f"{apply_labels(labels, read_sample_sets(args.image), extractors, path)} samples named in {path}")


if __name__ == '__main__':
    main()
