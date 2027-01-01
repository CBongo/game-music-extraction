#!/usr/bin/env python3
"""Extract the music of Final Fantasy X (PS2) from a PSF2 rip or the disc to MIDI and text (gme-55b.15, gme-55b.17).

    python ps2/ffx/ffxmus.py RIP [ID ...]        # writes mid/ and txt/ in the current folder
    python ps2/ffx/ffxmus.py IMAGE [ID ...]      # the songs that only the disc has, listed in songs.yaml
    python ps2/ffx/ffxmus.py RIP --measure       # measure the samples, for songs.yaml
    python tools/midi_scores.py ps2/ffx          # then scores, with the settings in ps2/scores.yaml

RIP is a folder of .minipsf2 files, IMAGE a disc image (.iso) of the US version. In the rip, the first word of a file name is the song's ID, the rest its title. FORMAT.md in this folder describes the format.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
from pathlib import Path
from statistics import median
import struct
import sys
from typing import Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / 'tools'), str(REPO / 'akao')]
from format_base import GM_INSTRUMENTS, NOTE_NAMES, linear_to_midi  # noqa: E402
from midi_writer import DRUMS, assign_channels, meta, tempo as tempo_message, write_midi_file  # noqa: E402
from psf2_files import files  # noqa: E402

HEADER = 0x20  # Bytes, of both files
SIXTEENTH = 12  # Ticks. Loop marks are up to 5 ticks late
KIT_WIDTH = 3  # Keys. The samples of a drum kit cover fewer than this, in the median
KIT_KEYS = 1.35  # The samples of a drum kit are played with fewer keys each than this, on average
FEWEST = 5  # A song with fewer notes plays recordings, such as a choir's
FULL = 127
SECTOR = 2048  # Files on the disc start at one
MUSIC = range(0x28000000, 0x30000000)  # Where the disc image has the songs and banks
CENTRE = 64

# Opcode -> name, operand bytes. One byte more in a TIMED event: a variable-length time comes first
EVENTS = {
    0x00: ('End', 0), 0x02: ('Loop Start', 0), 0x03: ('Loop End', 0), 0x04: ('Repeat Start', 0), 0x05: ('Repeat End', 1), 0x06: ('Repeat', 0),
    0x08: ('Tempo', 1), 0x09: ('Tempo Slide', 2), 0x0A: ('Reverb Depth', 1), 0x0B: ('Reverb Depth Slide', 2), 0x0C: ('Time Signature', 2), 0x0D: ('Scale', 1),
    0x10: ('Note', 0), 0x11: ('Note', 2), 0x12: ('Note', 1), 0x13: ('Note', 1),
    0x18: ('Note Off', 0), 0x19: ('Note Off', 2), 0x1A: ('Note Off', 1), 0x1B: ('Note Off', 1),
    0x20: ('Program', 1), 0x21: ('Bank and Program', 2), 0x22: ('Volume', 1), 0x23: ('Volume Slide', 1), 0x24: ('Expression', 1), 0x25: ('Expression Slide', 1),
    0x26: ('Pan', 1), 0x27: ('Pan Slide', 1), 0x28: ('Portamento Time', 0), 0x29: ('Portamento Off', 0), 0x2A: ('Hold On', 0), 0x2B: ('Hold Off', 0),
    0x2C: ('Pitch Slide', 1), 0x2E: ('Flag 2E On', 0), 0x2F: ('Flag 2E Off', 0),
    0x30: ('Envelope Reset', 0), 0x31: ('Attack', 1), 0x32: ('Decay', 1), 0x33: ('Sustain Level', 1), 0x34: ('Sustain Rate', 1), 0x35: ('Release', 1),
    0x36: ('Attack Mode', 1), 0x37: ('Sustain Mode', 1), 0x38: ('Release Mode', 1), 0x39: ('Decay and Sustain Level', 2),
    0x3C: ('Sustain Pedal', 1), 0x3D: ('Voices', 1), 0x3E: ('Voice Flag 20', 1), 0x3F: ('Voice Flag 10', 1),
    0x40: ('Vibrato', 3), 0x41: ('Vibrato Off', 0), 0x42: ('Vibrato Depth', 1), 0x43: ('Vibrato Depth Slide', 1), 0x44: ('Vibrato Speed', 1),
    0x45: ('Vibrato Speed Slide', 1), 0x46: ('Vibrato Shape', 1), 0x47: ('Vibrato Delay', 2),
    0x48: ('Tremolo', 3), 0x49: ('Tremolo Off', 0), 0x4A: ('Tremolo Depth', 1), 0x4B: ('Tremolo Depth Slide', 1), 0x4C: ('Tremolo Speed', 1),
    0x4D: ('Tremolo Speed Slide', 1), 0x4E: ('Tremolo Shape', 1), 0x4F: ('Tremolo Delay', 2),
    0x50: ('Pan Wave', 3), 0x51: ('Pan Wave Off', 0), 0x52: ('Pan Wave Depth', 1), 0x53: ('Pan Wave Depth Slide', 1), 0x54: ('Pan Wave Speed', 1),
    0x55: ('Pan Wave Speed Slide', 1), 0x56: ('Pan Wave Shape', 1),
    0x58: ('Transpose', 1), 0x59: ('Transpose By', 1), 0x5A: ('Fine Tune', 1), 0x5B: ('Fine Tune By', 1), 0x5C: ('Pitch Bend', 2), 0x5D: ('Bend Range', 1),
    0x60: ('Reverb On', 0), 0x61: ('Reverb Off', 0), 0x62: ('Reverb Mode', 2), 0x64: ('Noise On', 0), 0x65: ('Noise Off', 0),
    0x68: ('Pitch Modulation On', 0), 0x69: ('Pitch Modulation Off', 0), 0x6C: ('Noise Pitch', 1), 0x70: ('Start Offset', 1), 0x71: ('Start Offset By', 1),
    0x78: ('Randomize', 2), 0x79: ('Randomize Off', 1), 0x7F: ('Nothing', 0),
}
TIMED = {0x23, 0x25, 0x27, 0x28, 0x2C, 0x43, 0x45, 0x4B, 0x4D, 0x53, 0x55}
# These change notes or levels, and no song has them. An error says so if one turns up
UNSUPPORTED = {0x04, 0x05, 0x06, 0x09, 0x1B, 0x21, 0x23, 0x25, 0x27, 0x2A, 0x2B, 0x2C, 0x58, 0x59}


class Event(NamedTuple):
    pos: int
    track: int
    time: int
    code: int
    values: Tuple[int, ...]


class Region(NamedTuple):
    """A sample of a program, with the highest key and velocity that play it."""
    stereo: bool  # The next region is the other side
    high: int
    velocity: int
    root: float  # Key that plays the sample at 44.1 kHz
    level: int
    pan: int
    envelope: Tuple[int, int]  # ADSR registers of the sound chip
    data: bytes
    loop: Optional[int]  # Byte in the sample where its loop starts, or None if it doesn't repeat
    hash: str


Bank = List[List[Region]]


class Note(NamedTuple):
    track: int
    program: int
    start: int
    end: int
    key: int
    velocity: int


class Song(NamedTuple):
    id: str
    title: str
    tempo: int
    division: int
    events: List[Event]  # Of all tracks, by time
    bank: Bank


def read_events(data: bytes) -> List[Event]:
    """Read the tracks of a BGM file. The time since the last event is before each event."""
    if data[:4] != b'BGM ':
        raise ValueError('not a BGM file')
    events, track_start = [], HEADER
    for track in range(data[8]):
        pos, time = track_start + 4, 0
        track_start = pos + struct.unpack_from('<I', data, track_start)[0]

        def variable() -> int:
            nonlocal pos
            value = 0
            while True:
                value = value << 7 | data[pos] & 0x7F
                pos += 1
                if not data[pos - 1] & 0x80:
                    return value

        code = None
        while code != 0:
            time += variable()
            start, code = pos, data[pos]
            if code not in EVENTS or code in UNSUPPORTED:
                raise ValueError(f'unsupported event {code:02X} at {start:04X}')
            pos += 1
            values = (variable(),) if code in TIMED else ()
            count = EVENTS[code][1]
            events.append(Event(start, track, time, code, (*values, *data[pos:pos + count])))
            pos += count
            if pos > track_start:
                raise ValueError(f'track {track} has no end')
    return sorted(events, key=lambda event: event.time)


def read_bank(data: bytes) -> Bank:
    """Read the programs of a WD file."""
    if data[:2] != b'WD':
        raise ValueError('not a WD file')
    count, total = struct.unpack_from('<2I', data, 8)
    starts = struct.unpack_from(f'<{count}I', data, HEADER)
    end = min(starts) + 32 * total
    bank = []
    for start in starts:
        regions = []
        for pos in range(start, min([other for other in starts if other > start] + [end]), 32):
            flags, _, offset, _, *envelope = struct.unpack_from('<BxHII2H', data, pos)
            fine, coarse, high, velocity, level, pan = struct.unpack_from('<Bb4B', data, pos + 0x12)
            first = stop = end + (offset & ~15)
            while stop + 16 <= len(data):
                stop += 16
                if data[stop - 15] & 1:  # End flag
                    break
            sample = data[first:stop]
            loop = next((i for i in range(0, len(sample), 16) if sample[i + 1] & 4), None) if sample and sample[-15] & 2 else None
            # The driver plays 48 kHz at key 60
            regions.append(Region(bool(flags & 1), high, velocity, 60 - coarse - fine / 256 - 1.467, level, pan, (envelope[0], envelope[1]),
                                  sample, loop, hashlib.md5(sample).hexdigest()[:8]))
        bank.append(regions)
    return bank


def find_region(regions: List[Region], key: int, velocity: int) -> Region:
    """The region that the driver plays: by key, then by velocity among those with the same highest key."""
    sides = 2 if regions[0].stereo else 1
    index = next((i for i in range(0, len(regions), sides) if key <= regions[i].high), len(regions) - sides)
    while velocity > regions[index].velocity and index + sides < len(regions) and regions[index + sides].high == regions[index].high:
        index += sides
    return regions[index]


def find_loop(song: Song) -> Optional[Tuple[int, int]]:
    """Start and end of the part that repeats forever, or None. The second track says where it starts; any track can end it."""
    start = next((event.time for event in song.events if event.code == 2 and event.track == 1), None)
    end = next((event.time for event in song.events if event.code == 3), None)
    if start is None or end is None:
        return None
    start, end = (round(time / SIXTEENTH) * SIXTEENTH for time in (start, end))
    return start, end


def find_kits(song: Song, percussion: Set[str], instruments: Dict[str, int]) -> Dict[int, bool]:
    """Program -> whether it is drums, for the programs that are played.

    Args:
        percussion: Hashes of the samples that are drums, from measure_samples()
        instruments: Names by hash, which count for more. Those of drums are negative
    """
    votes: Dict[int, List[bool]] = defaultdict(list)
    for program, key, velocity in played(song):
        name = find_region(song.bank[program], key, velocity).hash
        votes[program].append(instruments[name] < 0 if name in instruments else name in percussion)
    return {program: sum(found) * 2 > len(found) for program, found in votes.items()}


def has_narrow_samples(regions: List[Region]) -> bool:
    """Whether the samples of a program cover as few keys as in a drum kit."""
    highs = sorted({region.high for region in regions})
    return len(highs) > 2 and median(b - a for a, b in zip(highs, highs[1:-1])) < KIT_WIDTH


def played(song: Song) -> Iterator[Tuple[int, int, int]]:
    """Program, key and velocity of each note."""
    program: Dict[int, int] = defaultdict(int)
    key: Dict[int, int] = defaultdict(int)
    velocity: Dict[int, int] = defaultdict(int)
    for event in song.events:
        track = event.track
        if event.code == 0x20:
            program[track] = event.values[0]
        if event.code in (0x11, 0x12, 0x1A, 0x19):
            key[track] = event.values[0]
        if event.code in (0x11, 0x13):
            velocity[track] = event.values[-1]
        if 0x10 <= event.code <= 0x13 and program[track] < len(song.bank):
            yield program[track], key[track], velocity[track]


def collect(song: Song, kits: Dict[int, bool], octaves: Dict[str, int], instruments: Optional[Dict[str, int]] = None) -> Tuple[List[Note], Dict, Counter]:
    """Follow the song through once.

    Returns:
        Notes, controllers as (track, program) -> (time, status byte's high half, data bytes), and notes of programs that aren't in the bank
    """
    program: Dict[int, int] = defaultdict(int)
    key: Dict[int, int] = defaultdict(int)
    velocity: Dict[int, int] = defaultdict(int)
    volume: Dict[int, int] = defaultdict(lambda: FULL)
    expression: Dict[int, int] = defaultdict(lambda: FULL)
    pan: Dict[int, int] = defaultdict(lambda: CENTRE)
    bend: Dict[int, Tuple[int, int]] = defaultdict(lambda: (0, CENTRE))
    bend_range: Dict[int, int] = defaultdict(lambda: 2)
    pedal: Dict[int, int] = defaultdict(int)
    notes: List[Note] = []
    controls: Dict[Tuple[int, int], List[Tuple[int, int, Tuple[int, ...]]]] = defaultdict(list)
    sounding: Dict[Tuple[int, int], Tuple[int, int, int, int]] = {}
    begun = set()
    missing: Counter = Counter()

    def control(kind: int, *values: int):
        if (track, program[track]) in begun:
            controls[track, program[track]].append((time, kind, values))

    def set_range():
        for values in ((101, 0), (100, 0), (6, bend_range[track]), (38, 0)):
            control(11, *values)

    def set_up():
        begun.add((track, program[track]))
        control(11, 7, linear_to_midi(volume[track] / FULL))
        control(11, 11, linear_to_midi(expression[track] / FULL))
        control(11, 10, pan[track])
        set_range()
        control(14, *bend[track])
        if pedal[track]:
            control(11, 64, pedal[track])

    def release():
        if (track, key[track]) in sounding:
            start, number, midi_key, level = sounding.pop((track, key[track]))
            notes.append(Note(track, number, start, time, midi_key, level))

    time = 0
    for _, track, time, code, values in song.events:
        if code in (0x11, 0x12, 0x19, 0x1A):
            key[track] = values[0]
        if code in (0x11, 0x13):
            velocity[track] = values[-1]
        if 0x10 <= code <= 0x13:
            release()
            number = program[track]
            if number >= len(song.bank):
                missing[track, number] += 1
                continue
            if (track, number) not in begun:
                set_up()
            region = find_region(song.bank[number], key[track], velocity[track])
            level = velocity[track] * region.level / FULL ** 2
            if kits[number]:  # Kits share a MIDI channel, so the volume goes into the note
                level *= volume[track] * expression[track] / FULL ** 2
            midi_key = key[track] + 12 * octaves.get(region.hash, 0)
            if kits[number]:
                name = (instruments or {}).get(region.hash, 0)
                midi_key = -name if name < 0 else key[track]
            sounding[track, key[track]] = (time, number, midi_key, max(1, linear_to_midi(level)))
        elif code in (0x18, 0x19, 0x1A):
            release()
        elif code == 0x20:
            if values[0] != program[track]:
                begun.discard((track, values[0]))  # State the controllers again
            program[track] = values[0]
        elif code == 0x22:
            volume[track] = values[0]
            control(11, 7, linear_to_midi(values[0] / FULL))
        elif code == 0x24:
            expression[track] = values[0]
            control(11, 11, linear_to_midi(values[0] / FULL))
        elif code == 0x26:
            pan[track] = values[0]
            control(11, 10, values[0])
        elif code == 0x3C:
            pedal[track] = values[0]
            control(11, 64, values[0])
        elif code == 0x5C:
            bend[track] = (values[0] & 0x7F, values[1] & 0x7F)
            control(14, *bend[track])
        elif code == 0x5D:
            bend_range[track] = values[0]
            set_range()
    for track, key[track] in list(sounding):  # noqa: B007
        release()
    return sorted(notes, key=lambda note: (note.start, note.track, note.key)), controls, missing


def write_midi(path: Path, song: Song, settings: Dict) -> Counter:
    """Write a MIDI file with a track for each program of each track.

    Returns:
        Notes of programs that aren't in the bank, as (track, program) -> number
    """
    kits = find_kits(song, settings['percussion'], settings['instruments'])
    notes, controls, missing = collect(song, kits, settings['octaves'], settings['instruments'])
    loop = find_loop(song)
    conductor = [(0, 0, meta(3, song.title.encode('cp1252', 'replace')))]
    tempos = {0: song.tempo, **{event.time: event.values[0] for event in song.events if event.code == 8}}
    conductor += [(time, 1, tempo_message(bpm)) for time, bpm in tempos.items()]
    conductor += [(event.time, 2, meta(0x58, bytes([event.values[0], event.values[1].bit_length() - 1, 24, 8])))
                  for event in song.events if event.code == 0x0C]
    if loop:
        conductor += [(loop[0], 3, meta(6, b'loopStart')), (loop[1], 3, meta(6, b'loopEnd'))]
    tracks = [conductor]
    channels = assign_channels({note.track for note in notes if not kits[note.program]})
    for track, program in sorted({(note.track, note.program) for note in notes}):
        kit = kits[program]
        gm = None if kit else next((settings['instruments'][region.hash] for region in song.bank[program]
                                    if settings['instruments'].get(region.hash, -1) >= 0), None)
        port, out = (0, DRUMS) if kit else channels[track]
        name = f'{"Drums" if kit else "Instrument"} {program:02X}' if gm is None else f'{GM_INSTRUMENTS[gm]} ({program:02X})'
        items = [(0, 0, meta(3, name.encode())), (0, 1, meta(0x21, bytes([port])))]
        if not kit:
            items.append((controls[track, program][0][0], 2, bytes([0xC0 | out, gm or 0])))
            items += [(time, 3 + i, bytes([kind << 4 | out, *values])) for i, (time, kind, values) in enumerate(controls[track, program])]
        late = len(items) + 3
        for note in notes:
            if (note.track, note.program) == (track, program):
                items += [(note.start, late, bytes([0x90 | out, note.key, note.velocity])),
                          (max(note.start + 1, note.end), -1, bytes([0x80 | out, note.key, 0]))]
        tracks.append(items)
    write_midi_file(path, song.division, tracks)
    return missing


def event_bytes(data: bytes, event: Event) -> bytes:
    """The operands of an event as they are in the file."""
    end = event.pos + 1
    if event.code in TIMED:
        while data[end] & 0x80:
            end += 1
        end += 1
    return data[event.pos + 1:end + EVENTS[event.code][1]]


def write_text(path: Path, song: Song, data: bytes, settings: Dict) -> None:
    """List the events. Each line has its place in the BGM file, its bytes with the time before it, and its time in quarter notes."""
    kits = find_kits(song, settings['percussion'], settings['instruments'])
    lines = [f'{song.id} {song.title}', '', f'{song.division} ticks per quarter note, tempo {song.tempo}', '']
    for number, regions in enumerate(song.bank):
        lines.append(f'Program {number:02X}: ' + ('not played' if number not in kits else 'drums' if kits[number] else 'instrument'))
        lines += [f'  keys to {region.high:3}, velocity to {region.velocity:3}  root {region.root:6.2f}  volume {region.level:3}  pan {region.pan:02X}  '
                  f'envelope {region.envelope[0]:04X} {region.envelope[1]:04X}  sample {region.hash}' + ('  and the next' if region.stereo else '')
                  + (f'  {o:+} octaves' if (o := settings['octaves'].get(region.hash)) else '') for region in regions]
    lines += ['', 'Header', *(f'  {i:05X}  {data[i:i + 16].hex(" ")}' for i in range(0, HEADER, 16))]
    key: Dict[int, int] = defaultdict(int)
    for event in sorted(song.events, key=lambda event: (event.track, event.pos)):
        if event.code != 0 and event.track not in key:
            start = 4 + max((other.pos + 1 for other in song.events if other.track == event.track - 1), default=HEADER)
            lines += ['', f'Track {event.track}: {start - 4:05X}  {data[start - 4:start].hex(" ")}']
        text = EVENTS[event.code][0]
        values = list(event.values)
        if event.code in (0x11, 0x12, 0x19, 0x1A):
            key[event.track] = values.pop(0)
        if 0x10 <= event.code <= 0x1A:
            text += f' {NOTE_NAMES[key[event.track] % 12]}{key[event.track] // 12 - 1}'
            text += f' velocity {values[0]}' if values and event.code < 0x18 else ''
        elif event.code == 0x5C:
            text += f' {(values[0] & 0x7F | (values[1] & 0x7F) << 7) - 8192:+}'
        elif values:
            text += ' ' + ('/' if event.code == 0x0C else ' ').join(map(str, values))
        key[event.track] += 0
        end = event.pos + 1 + len(event_bytes(data, event))
        lines.append(f'  {start:05X}  {data[start:event.pos].hex(" "):8}  {data[event.pos:end].hex(" "):11}  {event.time / song.division:9.3f}  {text}')
        start = end
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def measure_pitch(region: Region) -> Tuple[Optional[int], float, bool]:
    from akao_octaves import measure
    if len(region.data) < 32:
        return None, 0, False
    return measure({'data': region.data, 'loop': len(region.data) if region.loop is None else region.loop, 'unity': region.root, 'tune': 1})


def measure_samples(songs: List[Song]) -> Tuple[Dict[str, int], Set[str]]:
    """Measure the pitch of the samples.

    The samples of a program move together, by the vote of their notes.

    Returns:
        Octaves by which samples sound above the written note, and the samples of drums: without a clear pitch, and with about one key for each
    """
    from akao_octaves import RANGE, octaves_to_move
    regions = {(region.hash, region.root): region for song in songs for region in
               {find_region(song.bank[program], key, velocity) for program, key, velocity in played(song)}}
    with ProcessPoolExecutor(8) as pool:
        measured = dict(zip(regions, pool.map(measure_pitch, regions.values(), chunksize=8)))
    votes: Dict[str, Counter] = defaultdict(Counter)
    percussion = set()
    for song in songs:
        used: Dict[int, Counter] = defaultdict(Counter)
        keys: Dict[int, List[int]] = defaultdict(list)
        for program, key, velocity in played(song):
            used[program][find_region(song.bank[program], key, velocity)] += 1
            keys[program].append(key)
        for program, counts in used.items():
            moves: Counter = Counter()
            pitched, narrow = 0, has_narrow_samples(song.bank[program])
            for region, count in counts.items():
                name = (region.hash, region.root)
                offset = measured[name][0]
                moves[octaves_to_move(*measured[name], False)] += count
                # A wrong pitch of a sample with a loop is that of a tone with a weak fundamental
                pitched += count * (offset is not None and (offset % 12 == 0 or region.loop is not None and not narrow))
            if pitched * 2 < sum(counts.values()) and len(set(keys[program])) / len(counts) < KIT_KEYS:
                percussion.update(region.hash for region in counts)
                continue
            move = moves.most_common(1)[0][0]
            if median(keys[program]) + 12 * move not in RANGE:
                move = 0
            for region, count in counts.items():
                votes[region.hash][move] += count
    return {name: move for name, counts in sorted(votes.items()) if (move := counts.most_common(1)[0][0])}, percussion


def load_song(path: Path) -> Tuple[Song, bytes]:
    """Read a song, and return its BGM file too."""
    inside = {Path(name).suffix.lower(): data for name, data in files(path)}
    data = inside['.bgm']
    number, _, title = path.stem.partition(' ')
    return Song(number, title, data[0x0C], struct.unpack_from('<H', data, 0x0E)[0], read_events(data), read_bank(inside['.wd'])), data


def load_disc(image: Path, wanted: Dict) -> Iterator[Tuple[Song, bytes]]:
    """Read songs from the disc image. WANTED has their sequence numbers with the title. Songs without a bank get a plain one."""
    with image.open('rb') as disc:
        disc.seek(MUSIC.start)
        data = disc.read(len(MUSIC))
    places: Dict[Tuple[bytes, int], int] = {}
    for pos in range(0, len(data), SECTOR):
        magic = data[pos:pos + 4]
        # The unused end of both headers is empty, and the speech has banks with higher numbers
        if magic == b'BGM ':
            places.setdefault((b'BGM', struct.unpack_from('<H', data, pos + 4)[0]), pos)
        elif magic[:2] == b'WD' and not any(data[pos + 16:pos + HEADER]):
            places.setdefault((b'WD', struct.unpack_from('<H', data, pos + 2)[0]), pos)
    for number, title in wanted.items():
        bgm = data[places[b'BGM', number]:][:1 << 17]
        events = read_events(bgm)
        place = places.get((b'WD', struct.unpack_from('<H', bgm, 6)[0]))
        if place is None:
            print(f'{title}: no bank on the disc, so the octaves are a guess', file=sys.stderr)
            plain = Region(False, FULL, FULL, 60, FULL, CENTRE, (0, 0), b'', None, '')
            bank = [[plain] for _ in range(max(event.values[0] for event in events if event.code == 0x20) + 1)]
        else:
            size = struct.unpack_from('<I', data, place + 4)[0]
            count, total = struct.unpack_from('<2I', data, place + 8)
            bank = read_bank(data[place:place + HEADER + (4 * count + 15) // 16 * 16 + 32 * total + size])
        yield Song(f'ffx{number:03}', title, bgm[0x0C], struct.unpack_from('<H', bgm, 0x0E)[0], events, bank), bgm


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path, metavar='RIP or IMAGE')
    parser.add_argument('songs', nargs='*')
    parser.add_argument('--measure', action='store_true')
    args = parser.parse_args()
    config_file = Path(__file__).with_name('songs.yaml')
    config = yaml.safe_load(config_file.read_text(encoding='utf-8')) or {}
    settings = {'octaves': config.get('octaves') or {}, 'instruments': config.get('instruments') or {},
                'percussion': set(config.get('percussion') or ())}
    songs, sources, seen = [], {}, {}
    loaded = (load_disc(args.source, config['disc']) if args.source.is_file() else
              (load_song(path) for path in sorted(args.source.glob('*.minipsf2')) if not args.songs or path.stem.partition(' ')[0] in args.songs))
    for song, data in loaded:
        if args.songs and song.id not in args.songs:
            continue
        if data in seen:
            print(f'{song.id} {song.title}: the same as {seen[data]}', file=sys.stderr)
            continue
        seen[data] = f'{song.id} {song.title}'
        songs.append(song)
        sources[song.id] = data
    if args.measure:
        octaves, percussion = measure_samples(songs)
        print('octaves:', *(f'  {name!r}: {move}' for name, move in octaves.items()), sep='\n')
        print('percussion:', *(f'  - {name!r}' for name in sorted(percussion)), sep='\n')
        return
    for folder in ('mid', 'txt'):
        Path(folder).mkdir(exist_ok=True)
    for song in songs:
        stem = f'{song.id}-{song.title}'
        count = sum(0x10 <= event.code <= 0x13 for event in song.events)
        write_text(Path('txt', stem + '.txt'), song, sources[song.id], settings)
        if count < FEWEST:
            print(f'{stem}: only {count} notes, so no MIDI file')
            continue
        missing = write_midi(Path('mid', stem + '.mid'), song, settings)
        print(f'{stem}: {count} notes'
              + (f', {sum(missing.values())} without a sample: {dict(missing)}' if missing else ''))


if __name__ == '__main__':
    main()
