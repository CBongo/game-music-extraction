#!/usr/bin/env python3
"""
Name the instruments of PSX songs by listening to them.

The games don't say what their samples are, so the General MIDI instruments in the
instrument_file of a configuration come from people. First write a page with a clip of each
instrument in some songs, and pick a name for each in a browser:

    python label_instruments.py ff9.yaml ff9_disc1.bin --song 0x07 --song 0x10

Or let it choose the songs that teach the most: those whose unnamed instruments play the most notes in the whole
game, counting the instruments of the songs before as named. The page then leaves out what already has a name:

    python label_instruments.py ff8.yaml ff8_disc1.bin --next 4 --no-drums

Then save the names. They apply to every song that uses the same samples:

    python label_instruments.py ff9.yaml ff9_disc1.bin --apply labels.json --more-discs ff9_disc2.bin ff9_disc3.bin ff9_disc4.bin
"""

import argparse
import base64
import hashlib
import html
import io
import json
import mmap
import struct
import wave
from array import array
from collections import Counter, defaultdict
from pathlib import Path
from typing import AbstractSet, Dict, List, Tuple

import yaml

from extractor import SequenceExtractor
from format_base import GM_DRUMS, GM_INSTRUMENTS, SongMetadata

CLIP_RATE = 22050
CLIP_SECONDS = 1.5
COMMON_SETS = 10  # Sample sets below this number stay loaded for all songs


def read_sample_blocks(image: Path) -> Dict[int, Tuple[int, int, bytes]]:
    """Find the AKAO sample sets on a raw (2352 bytes per sector) disc image.

    Returns:
        Set number -> first sample number, number of samples, AKAO block
    """
    sets: Dict[int, Tuple[int, int, bytes]] = {}
    with open(image, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        pos = raw.find(b'AKAO')
        while pos >= 0:
            sector, start = divmod(pos, 2352)

            def read(size: int, sector: int = sector, start: int = start) -> bytes:
                count = (start - 24 + size) // 2048 + 1
                data = b''.join(raw[(sector + i) * 2352 + 24:(sector + i) * 2352 + 2072] for i in range(count))
                return data[start - 24:start - 24 + size]

            header = read(0x44) if 24 <= start < 2072 else b''
            if len(header) == 0x44:
                number, length = struct.unpack_from('<HH', header, 4)
                size, first, count = struct.unpack_from('<3I', header, 0x14)
                if not length and header[0x40:] == bytes(4) and 0 < count <= 256 > first and size < 0x80000:
                    sets.setdefault(number, (first, count, read(0x40 + 16 * count + size)))
            pos = raw.find(b'AKAO', pos + 4)
    return sets


def read_sample_sets(image: Path) -> Dict[int, Dict[int, Dict]]:
    """Read the samples of all sample sets on a disc image.

    Returns:
        Set number -> sample number -> dict with 'data' (ADPCM), 'loop' (byte offset), 'unity'
        (key), 'tune' (frequency factor) and 'hash'
    """
    return {number: _parse_sample_set(data, first, count)
            for number, (first, count, data) in read_sample_blocks(image).items()}


def _parse_sample_set(data: bytes, first: int, count: int) -> Dict[int, Dict]:
    samples = {}
    for i in range(count):
        start, loop, tune, unity = struct.unpack_from('<IIhH', data, 0x40 + 16 * i)
        end = begin = 0x40 + 16 * count + start
        while end + 16 <= len(data):
            end += 16
            if data[end - 15] & 1:  # End flag
                break
        if end > begin:
            samples[first + i] = {
                'data': data[begin:end], 'loop': loop - start, 'unity': unity,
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


def make_clip(sample: Dict, pitch: float) -> bytes:
    """Play a sample as a WAV file.

    Args:
        sample: Sample from read_sample_sets()
        pitch: Playing speed relative to 44100 Hz
    """
    pcm = decode_adpcm(sample['data'])
    looped = sample['data'][-15] & 2 and 0 <= sample['loop'] < len(sample['data'])
    loop = sample['loop'] // 16 * 28 if looped else len(pcm)
    step = pitch * 44100 / CLIP_RATE
    out = []
    total = int(CLIP_RATE * CLIP_SECONDS)
    for i in range(total):
        pos = i * step
        if pos >= len(pcm) - 1:
            if not looped:
                break
            pos = loop + (pos - loop) % (len(pcm) - loop)
        whole = int(pos)
        following = pcm[whole + 1] if whole + 1 < len(pcm) else pcm[min(loop, len(pcm) - 1)]
        value = pcm[whole] + (following - pcm[whole]) * (pos - whole)
        out.append(value * min(1, (total - i) / 2000))
    peak = max(map(abs, out), default=0) or 1
    file = io.BytesIO()
    with wave.open(file, 'wb') as w:
        w.setparams((1, 2, CLIP_RATE, 0, 'NONE', ''))
        w.writeframes(array('h', (int(v / peak * 22000) for v in out)).tobytes())
    return file.getvalue()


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


def choose_songs(played: List[Tuple], sets: Dict[int, Dict[int, Dict]], known: Dict[int, Dict[int, int]],
                 count: int) -> Tuple[List[Tuple], set]:
    """Choose the songs to name next, one by one: the one whose unnamed melodic samples play the most notes in all songs.

    Returns:
        Tuple of (entries of `played`, hashes of the samples that have names now)
    """
    notes: Counter = Counter()
    named = set()
    unnamed = []
    for _, header, used in played:
        number = header['sample_set']
        hashes = set()
        for (drum, _), counts in used.items():
            for (sample, _), n in counts.items():
                info = find_sample(sets, number, sample)
                if info and sample in known.get(number, {}):
                    named.add(info['hash'])
                elif info and not drum:
                    notes[info['hash']] += n
                    hashes.add(info['hash'])
        unnamed.append(hashes)
    chosen: List[Tuple] = []
    covered = set(named)
    for _ in range(count):
        gains = [sum(notes[sample] for sample in hashes - covered) for hashes in unnamed]
        best = gains.index(max(gains))
        if not gains[best]:
            break
        chosen.append(played[best])
        covered |= unnamed[best]
    return chosen, named


def write_page(extractor: SequenceExtractor, sets: Dict[int, Dict[int, Dict]], played: List[Tuple], path: Path,
               named: AbstractSet[str] = frozenset(), drums: bool = True) -> int:
    """Write the page for picking names.

    Args:
        played: Songs from play_songs()
        named: Hashes of samples to leave out
        drums: Include the drum kits

    Returns:
        The number of clips
    """
    options = '<option value="">?</option><optgroup label="Drums">' + ''.join(
        f'<option value="{-key}">{key} {name}</option>' for key, name in GM_DRUMS.items()) + '</optgroup>' + ''.join(
        f'<optgroup label="{first + 1}-{first + 8}">' + ''.join(
            f'<option value="{p}">{p + 1} {GM_INSTRUMENTS[p]}</option>' for p in range(first, first + 8)) + '</optgroup>'
        for first in range(0, 128, 8))
    known = extractor.format_handler.gm_instruments  # type: ignore[attr-defined]
    rows = []
    seen = set()
    for song, header, used in played:
        sample_set = header['sample_set']
        rows.append(f'<h2>{song.id:02X} {html.escape(song.title or "")}</h2>')
        for (drum, number), counts in sorted(used.items(), key=lambda item: (item[0][0], -item[1].total())):
            # A key split instrument is several samples of one instrument: play the commonest
            found = [(n, key, sample, find_sample(sets, sample_set, sample)) for (sample, key), n in counts.most_common()]
            found = [entry for entry in found if entry[3]]
            hashes = sorted({entry[3]['hash'] for entry in found})
            if not hashes or tuple(hashes) in seen or named.issuperset(hashes) or drum and not drums:
                continue
            seen.add(tuple(hashes))
            _, key, sample, info = found[0]
            # Drum kits give the key at which each drum plays its sample
            pitch = info['tune'] * 2 ** ((header['drum_pitches'].get(key, key) if drum else key) / 12 - info['unity'] / 12)
            clip = base64.b64encode(make_clip(info, pitch)).decode()
            label = f'drum key {key}' if drum else f'instrument {number[1]}' if number[0] else f'sample {number[1]}'
            current = known.get(sample_set, {}).get(sample, '')
            rows.append(f'<p data-samples="{" ".join(hashes)}" data-value="{current}"><audio controls preload="none" '
                        f'src="data:audio/wav;base64,{clip}"></audio> <select>{options}</select> {label}, '
                        f'{counts.total()} notes</p>')
    path.write_text(f'''<!DOCTYPE html><meta charset="utf-8"><title>Name the instruments</title>
<style>body{{font:16px system-ui;margin:2em auto;max-width:50em}}p{{display:flex;gap:1em;align-items:center}}
button{{position:sticky;top:1em;font-size:1em;padding:.5em 1em}}</style>
<h1>Name the instruments</h1>
<p>Pick the closest General MIDI instrument for each clip. Leave "?" if you are not sure.</p>
<button id="save">Save {path.stem}.json</button>
{chr(10).join(rows)}
<script>
const rows = [...document.querySelectorAll('p[data-samples]')];
for (const row of rows) row.querySelector('select').value = row.dataset.value;
document.getElementById('save').onclick = () => {{
  const labels = {{}};
  for (const row of rows) {{
    const value = row.querySelector('select').value;
    if (value !== '') for (const sample of row.dataset.samples.split(' ')) labels[sample] = +value;
  }}
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(labels, null, 1)], {{type: 'application/json'}}));
  link.download = '{path.stem}.json';
  link.click();
}};
</script>
''', encoding='utf-8')
    return len(seen)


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
    parser.add_argument('--song', action='append', type=lambda s: int(s, 0), default=[], help='song ID; repeatable')
    parser.add_argument('--next', type=int, default=0, metavar='N', help='choose the N songs that teach the most')
    parser.add_argument('--no-drums', action='store_true', help='leave out drum kits, if the game keys fit General MIDI (FF8, FF9)')
    parser.add_argument('--output', type=Path, default=Path('instruments.html'))
    parser.add_argument('--apply', type=Path, metavar='LABELS', help='labels.json saved from the page')
    parser.add_argument('--more-discs', type=Path, nargs='*', default=[], metavar='IMAGE',
                        help="the other discs of FF9, for --apply and --next; the samples are all on the first")
    args = parser.parse_args()
    if not (args.apply or args.song or args.next):
        parser.error('give --song, --next or --apply')

    sets = read_sample_sets(args.image)
    extractor = SequenceExtractor(str(args.config), str(args.image))
    others = [SequenceExtractor(str(args.config), str(image)) for image in args.more_discs]
    if args.apply:
        config = yaml.safe_load(args.config.read_text(encoding='utf-8'))
        path = args.config.with_name(config['instrument_file'])
        count = apply_labels(json.loads(args.apply.read_text()), sets, [extractor, *others], path)
        print(f"{count} samples named in {path}")
        return
    named: AbstractSet[str] = frozenset()
    if args.next:
        known = extractor.format_handler.gm_instruments  # type: ignore[attr-defined]
        played, named = choose_songs(play_songs([extractor, *others]), sets, known, args.next)
    else:
        songs = [SongMetadata(**s) for s in extractor.config['songs'] if s['id'] in args.song]
        played = [(song, *used_samples(extractor, song)) for song in songs]
    clips = write_page(extractor, sets, played, args.output, named, not args.no_drums)
    print(f"{clips} clips in {args.output}: {', '.join(f'{song.id:02X} {song.title}' for song, _, _ in played)}")


if __name__ == '__main__':
    main()
