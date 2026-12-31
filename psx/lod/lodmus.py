#!/usr/bin/env python3
"""Extract the music of The Legend of Dragoon (PSX, US) to MIDI and text (gme-55b.7).

    python psx/lod/lodmus.py IMAGE [ID ...]        # writes mid/ and txt/ in the current folder
    python psx/lod/lodmus.py IMAGE --octaves       # measure the samples for songs.yaml
    python tools/midi_scores.py psx/lod            # then scores, with the metres in psx/scores.yaml

IMAGE is a raw (2352 bytes per sector) image of any of the four discs: all have the same SECT/DRGN0.BIN. The songs are in songs.yaml.
FORMAT.md in this folder describes the format.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
from pathlib import Path
import struct
import sys
from typing import Dict, Iterator, List, NamedTuple, Optional, Tuple

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / 'tools'), str(REPO / 'akao')]
from format_base import GM_INSTRUMENTS, NOTE_NAMES, linear_to_midi  # noqa: E402

ARCHIVE = 'DRGN0.BIN'
HEADER = 0x110  # Before the events of a sequence
GRID = 30  # Ticks: a 64th note. Loops and the lead-in are rounded to it
DRUM_RANGE = 12  # Semitones. A drum kit has only samples with one key, or with fewer than this and no bend
DRUMS = 9  # MIDI channel
CONTROLLERS = {1: 'Vibrato Depth', 2: 'Vibrato Speed', 6: 'Data Entry', 7: 'Volume', 10: 'Pan', 98: 'NRPN Low', 99: 'NRPN High'}


class Event(NamedTuple):
    pos: int
    time: int
    status: int
    key: int  # Or controller, program, bend, meta event
    value: int  # Or velocity, tempo


class Layer(NamedTuple):
    """A sample of a patch, with the keys that play it."""
    low: int
    high: int
    root: int
    tune: int  # Sixteenths of a semitone
    start: int
    level: int
    pan: int
    bend: int  # Semitones
    envelope: Tuple[int, int]  # ADSR registers of the sound chip
    data: bytes

    @property
    def hash(self) -> str:
        return hashlib.md5(self.data).hexdigest()[:8]


class Patch(NamedTuple):
    together: bool  # All samples in range sound, not only the first one
    level: int
    pan: int
    layers: List[Layer]

    @property
    def is_kit(self) -> bool:
        widths = [layer.high - layer.low for layer in self.layers]
        return bool(widths) and (max(widths) == 0 or max(widths) < DRUM_RANGE and not any(layer.bend for layer in self.layers))

    def find(self, key: int) -> List[Layer]:
        found = [layer for layer in self.layers if layer.low <= key <= layer.high]
        return found if self.together else found[:1]


class Note(NamedTuple):
    channel: int
    program: int
    start: int
    end: int
    key: int
    velocity: int


def read_archive(image: Path) -> bytes:
    """Read DRGN0.BIN from a disc image."""
    with open(image, 'rb') as f:
        def read(sector: int, size: int) -> bytes:
            f.seek(sector * 2352)
            raw = f.read((size + 2047) // 2048 * 2352)
            return b''.join(raw[i + 24:i + 2072] for i in range(0, len(raw), 2352))[:size]

        def entries(sector: int, size: int) -> Iterator[Tuple[str, int, int]]:
            data, pos = read(sector, size), 0
            while pos < size:
                if not data[pos]:  # The rest of this sector is empty
                    pos = (pos // 2048 + 1) * 2048
                    continue
                yield (data[pos + 33:pos + 33 + data[pos + 32]].decode('latin-1').split(';')[0],
                       *struct.unpack_from('<I4xI', data, pos + 2))
                pos += data[pos]

        root = struct.unpack_from('<I4xI', read(16, 2048), 156 + 2)
        folder = next((entry[1:] for entry in entries(*root) if entry[0] == 'SECT'), None)
        found = folder and next((entry[1:] for entry in entries(*folder) if entry[0] == ARCHIVE), None)
        if not found:
            raise ValueError(f'{image} has no SECT/{ARCHIVE}')
        return read(*found)


def unpack(data: bytes, unit: int) -> List[bytes]:
    """Split an MRG archive into its files. The offsets of the outer one are in sectors."""
    if data[:4] != b'MRG\x1a':
        raise ValueError('not an MRG archive')
    count, = struct.unpack_from('<I', data, 4)
    return [data[start * unit:start * unit + size] for start, size in
            (struct.unpack_from('<2I', data, 8 + 8 * i) for i in range(count))]


def find_block(files: List[bytes], magic: bytes) -> Optional[int]:
    return next((i for i, data in enumerate(files) if data[12:16] == magic), None)


def load_bank(archive: List[bytes], entry: int) -> Dict[int, Patch]:
    """Read the patches of a music package. Samples that don't fit in it go on in the entries after it."""
    files = unpack(archive[entry], 1)
    found = find_block(files, b'SShd')
    if found is None:
        raise ValueError(f'entry {entry} has no instruments')
    head, samples = files[found:found + 2]
    size, = struct.unpack_from('<I', head, 4)
    while len(samples) < size and archive[entry + 1]:
        entry += 1
        samples += archive[entry]
    if len(samples) != size:
        raise ValueError(f'{len(samples)} bytes of samples instead of {size}')
    return read_bank(head, samples)


def read_bank(head: bytes, samples: bytes) -> Dict[int, Patch]:
    """Read the patches of an SShd block."""
    tables = struct.unpack_from('<28i', head, 0x10)
    base = tables[0]
    end = min([offset for offset in tables if offset > base] + [len(head)]) - base
    offsets = struct.unpack_from(f'<{struct.unpack_from("<H", head, base)[0] + 1}H', head, base + 2)
    patches = {}
    for program, offset in enumerate(offsets):
        if offset == 0xFFFF:
            continue
        count, level, pan = head[base + offset:base + offset + 3]
        following = min([other for other in offsets if offset < other < 0xFFFF] + [end])
        layers = []
        for pos in range(base + offset + 8, base + following - 15, 16):
            low, high, root, tune, start, attack, release, level_, pan_, bend = struct.unpack_from('<3Bb3Hx3B', head, pos)
            stop = start = start * 8
            while stop + 16 <= len(samples):
                stop += 16
                if samples[stop - 15] & 1:  # End flag
                    break
            layers.append(Layer(low, high, root, tune, start, level_, pan_, bend, (attack, release), samples[start:stop]))
        patches[program] = Patch(bool(count & 0x80), level, pan, layers[:(count & 0x7F) + 1])
    return patches


def read_events(data: bytes) -> List[Event]:
    """Read an SSsq block up to the end of the track. Unlike in a MIDI file, the time to the next event follows each event."""
    pos, time, status, events = HEADER, 0, 0, []
    while True:
        start = pos
        if data[pos] & 0x80:
            status = data[pos]
            pos += 1
        kind = status >> 4
        if status == 0xFF and data[pos] == 0x51:
            events.append(Event(start, time, status, 0x51, struct.unpack_from('<H', data, pos + 1)[0]))
            pos += 3
        elif status == 0xFF and data[pos] == 0x2F:
            return [*events, Event(start, time, status, 0x2F, 0)]
        elif kind in (8, 9) or kind == 11 and data[pos] in CONTROLLERS:
            events.append(Event(start, time, status, data[pos], data[pos + 1]))
            pos += 2
        elif kind in (12, 14):
            events.append(Event(start, time, status, data[pos], 0))
            pos += 1
        else:
            raise ValueError(f'unknown event {status:02X} {data[pos]:02X} at {start:04X}')
        delta = 0
        while True:
            delta = delta << 7 | data[pos] & 0x7F
            pos += 1
            if not data[pos - 1] & 0x80:
                break
        time += delta


def load_song(archive: List[bytes], song: Dict) -> Tuple[List[Event], bytes, Dict[int, Patch]]:
    """Read the events, sequence block and patches of a song in songs.yaml."""
    files = unpack(archive[song['entry']], 1)
    data = files[find_block(files, b'SSsq')]
    return read_events(data), data, load_bank(archive, song.get('bank', song['entry']))


def find_loop(events: List[Event]) -> Optional[Tuple[int, int]]:
    """Start and end of the part that repeats forever, or None."""
    start = None
    count = 0
    for event in events:
        if event.status >> 4 != 11:
            continue
        if event.key == 99 and event.value == 20:
            start = event.time
        elif event.key == 6:  # Also a parameter of the reverb, but never between a loop start and its count
            count = event.value
        elif event.key == 99 and event.value == 30 and start is not None and count == 127:
            return start, event.time
    return None


def find_lead(events: List[Event]) -> int:
    """Time before the first beat: a silence of up to five beats, and what the notes are late or early against the 16th notes."""
    starts = [event.time for event in events if event.status >> 4 == 9 and event.value]
    late = min(range(120), key=lambda late: (sum(min((t - late) % 120, (late - t) % 120) for t in starts), late))
    late -= 120 if late > 60 else 0
    first = round((starts[0] - late) / GRID) * GRID
    return first + min(late, 0)


def collect(data: bytes, events: List[Event], patches: Dict[int, Patch], octaves: Dict[str, int]) -> Tuple[List[Note], Dict, Counter]:
    """Follow the sequence through once.

    Returns:
        Notes, controllers as (channel, program) -> (time, status byte's high half, data bytes), and notes without a sample
    """
    info = [data[0x10 + 16 * i:0x20 + 16 * i] for i in range(16)]
    program, volume, pan = [i[2] for i in info], [i[3] for i in info], [i[4] for i in info]
    bend = [64] * 16
    master = data[0]
    notes: List[Note] = []
    controls: Dict[Tuple[int, int], List[Tuple[int, int, Tuple[int, ...]]]] = defaultdict(list)
    sounding: Dict[Tuple[int, int], Tuple[int, int, int, int]] = {}
    silent: Counter = Counter()
    begun = [False] * 16

    def control(channel: int, kind: int, *values: int):
        controls[channel, program[channel]].append((time, kind, values))

    def set_up(channel: int):
        patch = patches[program[channel]]
        control(channel, 11, 7, linear_to_midi(volume[channel] * master / 128 / 127))
        control(channel, 11, 10, max(0, min(127, pan[channel] + patch.pan - 64)))
        if patch.layers and not patch.is_kit:
            for values in ((101, 0), (100, 0), (6, patch.layers[0].bend), (38, 0)):
                control(channel, 11, *values)
        control(channel, 14, 0, bend[channel])

    def release(channel: int, key: int):
        if (channel, key) in sounding:
            start, number, midi_key, velocity = sounding.pop((channel, key))
            notes.append(Note(channel, number, start, time, midi_key, velocity))

    time = 0
    for event in events:
        time, kind, channel = event.time, event.status >> 4, event.status & 15
        if kind in (8, 9):
            release(channel, event.key)
        if kind == 9 and event.value:
            patch = patches.get(program[channel])
            layers = patch.find(event.key) if patch else []
            if not layers or not volume[channel]:
                silent[channel, program[channel], event.key] += 1
                continue
            if not begun[channel]:
                begun[channel] = True
                set_up(channel)
            loudest = max(layers, key=lambda layer: layer.level)
            level = event.value * patch.level * loudest.level / 127 ** 3
            if patch.is_kit:  # Kits share a MIDI channel, so the volume goes into the note
                level *= volume[channel] * master / 128 / 127
            key = event.key if patch.is_kit else event.key + 12 * octaves.get(loudest.hash, 0)
            sounding[channel, event.key] = (time, program[channel], key, max(1, linear_to_midi(level)))
        elif kind == 12:
            program[channel], bend[channel] = event.key, 64
            begun[channel] = False
        elif kind == 14:
            bend[channel] = event.key
            if begun[channel]:
                control(channel, 14, 0, event.key)
        elif kind == 11 and event.key in (7, 10):
            (volume if event.key == 7 else pan)[channel] = event.value
            if begun[channel]:
                patch = patches[program[channel]]
                control(channel, 11, event.key, linear_to_midi(event.value * master / 128 / 127) if event.key == 7
                        else max(0, min(127, event.value + patch.pan - 64)))
        elif kind == 11 and event.key == 1 and begun[channel]:
            control(channel, 11, 1, event.value)
    for channel, key in list(sounding):
        release(channel, key)
    return sorted(notes, key=lambda note: (note.start, note.channel, note.key)), controls, silent


def write_midi(path: Path, data: bytes, events: List[Event], patches: Dict[int, Patch], settings: Dict) -> Counter:
    """Write a MIDI file with a track for each patch of each channel.

    Returns:
        Notes that have no sample, as (channel, program, key) -> number
    """
    notes, controls, silent = collect(data, events, patches, settings['octaves'])
    lead, loop = find_lead(events), find_loop(events)
    division, tempo = struct.unpack_from('<2H', data, 2)

    def at(time: int) -> int:
        return max(0, time - lead)

    def packed(value: int) -> bytes:
        out = bytes([value & 0x7F])
        while value := value >> 7:
            out = bytes([value & 0x7F | 0x80]) + out
        return out

    def track(items: List[Tuple[int, int, bytes]]) -> bytes:
        body, now = b'', 0
        for time, _, message in sorted(items):
            body, now = body + packed(time - now) + message, time
        body += b'\0\xff\x2f\0'
        return b'MTrk' + struct.pack('>I', len(body)) + body

    def meta(kind: int, content: bytes) -> bytes:
        return bytes([0xFF, kind]) + packed(len(content)) + content

    tempos = {0: tempo}
    for event in events:
        if event.status == 0xFF and event.key == 0x51:
            tempos[at(event.time)] = event.value
    conductor = [(0, 0, meta(3, settings['title'].encode('cp1252', 'replace')))]
    conductor += [(time, 1, meta(0x51, round(6e7 / bpm).to_bytes(3, 'big'))) for time, bpm in tempos.items()]
    if loop:
        start = round(at(loop[0]) / GRID) * GRID
        length = round((loop[1] - loop[0]) / GRID) * GRID
        conductor += [(start, 2, meta(6, b'loopStart')), (start + length, 2, meta(6, b'loopEnd'))]
    tracks = [track(conductor)]

    melodic = sorted({note.channel for note in notes if not patches[note.program].is_kit})
    # Channel 10 is for drums, so the 16th channel goes to a second port
    places = [(0, i) for i in range(16) if i != DRUMS] + [(1, 0)]
    order = [c for c in melodic if c != DRUMS] + [c for c in melodic if c == DRUMS]
    taken = {channel: (0, channel) for channel in order if channel != DRUMS}
    for channel in order:
        taken.setdefault(channel, next(place for place in places if place not in taken.values()))
    for channel, program in sorted({(note.channel, note.program) for note in notes}):
        kit = patches[program].is_kit
        gm = None if kit else next((settings['instruments'][layer.hash] for layer in patches[program].layers
                                    if layer.hash in settings['instruments']), None)
        port, out = (0, DRUMS) if kit else taken[channel]
        name = f'{"Drums" if kit else "Instrument"} {program:02X}' if gm is None else f'{GM_INSTRUMENTS[gm]} ({program:02X})'
        items = [(0, 0, meta(3, name.encode())), (0, 1, meta(0x21, bytes([port])))]
        if not kit:
            first = at(min(time for time, _, _ in controls[channel, program]))
            items.append((first, 2, bytes([0xC0 | out, gm or 0])))
            items += [(at(time), 3 + i, bytes([kind << 4 | out, *values])) for i, (time, kind, values) in enumerate(controls[channel, program])]
        late = len(items) + 3
        for note in notes:
            if (note.channel, note.program) == (channel, program):
                start, end = at(note.start), max(at(note.start) + 1, at(note.end))
                items += [(start, late + 1, bytes([0x90 | out, note.key, note.velocity])), (end, -1, bytes([0x80 | out, note.key, 0]))]
        tracks.append(track(items))
    path.write_bytes(b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks), division) + b''.join(tracks))
    return silent


def write_text(path: Path, title: str, data: bytes, events: List[Event], patches: Dict[int, Patch], settings: Dict) -> None:
    division, tempo = struct.unpack_from('<2H', data, 2)
    lead = find_lead(events)
    lines = [title, '', f'Volume {data[0]}, {division} ticks per quarter note, tempo {tempo}, {lead} ticks before the first beat', '']
    for number, patch in sorted(patches.items()):
        lines.append(f'Patch {number:02X}: {"drums" if patch.is_kit else "instrument"}, volume {patch.level}, pan {patch.pan}'
                     + (', samples together' if patch.together else ''))
        lines += [f'  keys {layer.low:3}-{layer.high:3}  root {layer.root:3} {layer.tune:+}/16  volume {layer.level:3}  pan {layer.pan:3}  '
                  f'bend {layer.bend:2}  sample {layer.hash}' + (f' {o:+} octaves' if (o := settings["octaves"].get(layer.hash)) else '')
                  for layer in patch.layers]
    lines += ['', 'Channels: program, volume, pan']
    lines += [f'  {i + 1:2}: {info[2]:02X} {info[3]:3} {info[4]:3}' for i in range(16)
              if (info := data[0x10 + 16 * i:0x20 + 16 * i])[2] != 0xFF]
    lines.append('')
    for event in events:
        kind, channel = event.status >> 4, event.status & 15
        note = f'{NOTE_NAMES[event.key % 12]}{event.key // 12 - 1}'
        text = {8: f'Note Off {note}', 9: f'Note {note} velocity {event.value}' if event.value else f'Note Off {note}',
                11: f'{CONTROLLERS.get(event.key)} {event.value}', 12: f'Program {event.key:02X}', 14: f'Pitch Bend {event.key - 64:+}',
                15: f'Tempo {event.value}' if event.key == 0x51 else 'End'}[kind]
        if kind == 11 and event.key == 99:
            text += {20: '  Loop Start', 30: '  Loop End'}.get(event.value, '')
        where = f'{(event.time - lead) / division:9.3f}'
        lines.append(f'  {event.pos:04X} {where}  ' + (f'ch {channel + 1:2}  ' if kind != 15 else '       ') + text)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def measure_octaves(banks: List[Tuple[List[Event], bytes, Dict[int, Patch]]]) -> Dict[str, int]:
    """Octaves by which samples sound above the written note. The samples of a patch move together, by the vote of their notes."""
    from akao_octaves import measure, octaves_to_move
    measured: Dict[Tuple[str, int, int], int] = {}
    votes: Dict[str, Counter] = defaultdict(Counter)
    for events, data, patches in banks:
        used: Dict[int, Counter] = defaultdict(Counter)
        program = [data[0x12 + 16 * i] for i in range(16)]
        for event in events:
            if event.status >> 4 == 12:
                program[event.status & 15] = event.key
            elif event.status >> 4 == 9 and event.value and program[event.status & 15] in patches:
                patch = patches[program[event.status & 15]]
                if not patch.is_kit and (found := patch.find(event.key)):
                    used[program[event.status & 15]][max(found, key=lambda layer: layer.level)] += 1
        for counts in used.values():
            moves: Counter = Counter()
            for layer, count in counts.items():
                name = (layer.hash, layer.root, layer.tune)
                if name not in measured and len(layer.data) < 32:
                    measured[name] = 0
                elif name not in measured:
                    loop = next((i for i in range(0, len(layer.data), 16) if layer.data[i + 1] & 4), len(layer.data))
                    measured[name] = octaves_to_move(*measure({'data': layer.data, 'loop': loop, 'unity': layer.root,
                                                               'tune': 2 ** (layer.tune / 192)}), False)
                moves[measured[name]] += count
            for layer, count in counts.items():
                votes[layer.hash][moves.most_common(1)[0][0]] += count
    return {name: move for name, counts in sorted(votes.items()) if (move := counts.most_common(1)[0][0])}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('image', type=Path)
    parser.add_argument('songs', nargs='*')
    parser.add_argument('--octaves', action='store_true')
    args = parser.parse_args()
    config = yaml.safe_load(Path(__file__).with_name('songs.yaml').read_text(encoding='utf-8'))
    settings = {'octaves': config.get('octaves') or {}, 'instruments': config.get('instruments') or {}}
    archive = unpack(read_archive(args.image), 2048)
    songs = {name: song for name, song in config['songs'].items() if not args.songs or name in args.songs}
    if args.octaves:
        for name, move in measure_octaves([load_song(archive, song) for song in songs.values()]).items():
            print(f'  {name!r}: {move}')
        return
    for folder in ('mid', 'txt'):
        Path(folder).mkdir(exist_ok=True)
    for name, song in songs.items():
        events, data, patches = load_song(archive, song)
        stem = f'{name}-' + ''.join('_' if c in '<>:"/\\|?*' else c for c in song['title'])
        silent = write_midi(Path('mid', stem + '.mid'), data, events, patches, {**settings, 'title': song['title']})
        write_text(Path('txt', stem + '.txt'), f'{name} {song["title"]}', data, events, patches, settings)
        print(f'{stem}: {sum(e.status >> 4 == 9 and e.value > 0 for e in events)} notes'
              + (f', {sum(silent.values())} without a sample: {dict(silent)}' if silent else ''))


if __name__ == '__main__':
    main()
