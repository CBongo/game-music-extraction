#!/usr/bin/env python3
"""Extract the music of Xenogears and Final Fantasy Tactics (PSX) to MIDI and text (gme-55b.22).

    python psx/smds/smdsmus.py xenogears IMAGE [ID ...]     # writes psx/xenogears/mid/ and txt/
    python psx/smds/smdsmus.py fft RIP [ID ...]             # writes psx/fft/mid/ and txt/
    python psx/smds/smdsmus.py GAME SOURCE --measure        # measure the samples, for songs.yaml
    python tools/midi_scores.py psx/xenogears               # then scores, with the settings in psx/scores.yaml

IMAGE is a raw (2352 bytes per sector) image of disc 1 of Xenogears, RIP a folder of .minipsf files. The songs are in psx/GAME/songs.yaml.
FORMAT.md in this folder describes the format. tools/smds_driver_check.py compares the result with the games' own driver.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
from math import ceil, lcm
from pathlib import Path
import struct
import sys
from typing import Dict, Iterator, List, NamedTuple, Optional, Tuple

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / 'tools'), str(REPO / 'akao')]
from format_base import GM_INSTRUMENTS, NOTE_NAMES, linear_to_midi  # noqa: E402
from midi_writer import DRUMS, assign_channels, meta, tempo as tempo_message, write_midi_file  # noqa: E402
import psf  # noqa: E402

DIVISION = 48  # Ticks per quarter note
TEMPO = 240 * 60 / 256 / DIVISION  # Beats per minute of tempo 1: 240 times a second the driver adds the tempo, and 256 make a tick
LENGTHS = (0, 192, 144, 96, 72, 64, 48, 36, 32, 24, 18, 16, 12, 9, 8, 6, 4, 3, 2)  # Ticks. 0: a byte with the length follows
TRACKS = 0x22  # Place of the track offsets in a sequence
FULL = 127
SECTOR = 2048
RAM_SONG = 0x100000  # Where the PSF files of Final Fantasy Tactics have the song, and its samples
RAM_BANK = 0x67000
FILE_TABLE = 24  # Sector of Xenogears's table of files: 7 bytes each, sector and size
BANK_FILES = range(0x18, 0x118)  # The music in it
FASTEST_SLIDE = 3  # Ticks. Tempo slides change the tempo this often

# Opcode -> name, operand bytes. The driver skips the others as single bytes
COMMANDS = {
    0x80: ('Rest', 1), 0x81: ('Tie', 1), 0x8D: ('Jump Point', 1), 0x8E: ('Nothing', 3), 0x90: ('End', 0), 0x91: ('Loop Point', 0),
    0x94: ('Octave', 1), 0x95: ('Octave Up', 0), 0x96: ('Octave Down', 0), 0x97: ('Time Signature', 2),
    0x98: ('Repeat Start', 1), 0x99: ('Repeat End', 0), 0x9A: ('Repeat Exit', 0), 0x9C: ('Play Effect', 3), 0x9D: ('Stop Effect', 2), 0x9E: ('Jump to Effect', 3),
    0xA0: ('Tempo', 1), 0xA1: ('Tempo By', 1), 0xA2: ('Tempo Slide', 2), 0xA4: ('Signal', 1), 0xA5: ('Signal By', 1),
    0xA6: ('Song Volume', 1), 0xA7: ('Song Volume Slide', 2), 0xA9: ('Gate', 1), 0xAA: ('Voice', 1),
    0xAC: ('Program', 1), 0xAD: ('Length By', 1), 0xAE: ('Drums On', 0), 0xAF: ('Drums Off', 0),
    0xB0: ('Slur On', 0), 0xB1: ('Slur Off', 0), 0xB2: ('Modulation On', 0), 0xB3: ('Modulation Off', 0),
    0xB4: ('Noise', 1), 0xB5: ('Noise By', 1), 0xB6: ('Noise On', 0), 0xB7: ('Noise Off', 0),
    0xB8: ('Reverb', 3), 0xBA: ('Reverb On', 0), 0xBB: ('Reverb Off', 0),
    0xC0: ('Envelope Reset', 0), 0xC1: ('Envelope Modes', 3), 0xC2: ('Attack', 1), 0xC3: ('Decay', 1), 0xC4: ('Sustain Rate', 1), 0xC5: ('Release', 1),
    0xC6: ('Sustain Level', 1), 0xC7: ('Decay and Sustain Level', 2), 0xC8: ('Attack Mode', 1), 0xC9: ('Sustain Mode', 1), 0xCA: ('Release Mode', 1),
    0xD0: ('Detune', 1), 0xD1: ('Detune By', 1), 0xD2: ('Fine Detune By', 1), 0xD3: ('Transpose By', 2), 0xD4: ('Pitch Slide', 2),
    0xD5: ('Endless Slide', 0), 0xD6: ('Portamento', 1), 0xD7: ('Vibrato Fade In', 1), 0xD8: ('Vibrato', 3), 0xD9: ('Vibrato Shape', 3),
    0xDA: ('Vibrato On', 0), 0xDB: ('Vibrato Off', 0), 0xDC: ('Pitch Slide Off', 0),
    0xE0: ('Volume', 1), 0xE1: ('Volume By', 1), 0xE2: ('Volume Slide', 2), 0xE3: ('Tremolo Fade In', 1), 0xE4: ('Tremolo', 3),
    0xE5: ('Tremolo Shape', 3), 0xE6: ('Tremolo On', 0), 0xE7: ('Tremolo Off', 0),
    0xE8: ('Pan', 1), 0xE9: ('Pan By', 1), 0xEA: ('Pan Slide', 2), 0xEB: ('Pan Wave Fade In', 1), 0xEC: ('Pan Wave', 3),
    0xED: ('Pan Wave Shape', 3), 0xEE: ('Pan Wave On', 0), 0xEF: ('Pan Wave Off', 0),
    0xF0: ('Wave', 3), 0xF1: ('Wave Depth', 3), 0xF2: ('Wave Delay', 2), 0xF5: ('Nothing', 0), 0xF6: ('Wave On', 1), 0xF7: ('Wave Off', 1),
    0xFD: ('Tempo Scale', 1), 0xFE: ('Bank', 1), 0xFF: ('Stop if Silent', 0),
}
# Final Fantasy Tactics skips these as single bytes
XENOGEARS = {0xBC: ('Nothing', 3), 0xF8: ('Note Swell', 3), 0xF9: ('Bar and Beat', 2), 0xFC: ('Bank and Program', 2)}
# These change notes or levels, and no song has them. An error says so if one turns up
UNSUPPORTED = {0x8D, 0x9D, 0x9E, 0xA1, 0xA6, 0xA7, 0xAA, 0xB4, 0xB5, 0xB6, 0xD3, 0xD5, 0xDC, 0xE9, 0xFD, 0xFF}


class Event(NamedTuple):
    pos: int
    track: int
    time: int
    code: int  # Below 80: the velocity of a note
    values: Tuple[int, ...]
    key: int


class Envelope(NamedTuple):
    """The modes are those of Sony's library: 1 linear, 3 linear downwards, 5 exponential, 7 exponential downwards."""
    attack: int
    decay: int
    sustain: int
    release: int
    level: int
    attack_mode: int
    sustain_mode: int
    release_mode: int

    def registers(self) -> Tuple[int, int]:
        """The ADSR registers of the sound chip."""
        return (self.attack_mode >> 2 << 15 | (self.attack & 0x7F) << 8 | (self.decay & 15) << 4 | self.level & 15,
                self.sustain_mode >> 1 << 14 | (self.sustain & 0x7F) << 6 | self.release_mode >> 2 << 5 | self.release & 0x1F)


# Command -> the fields of the envelope that its operands replace, until the next program
ENVELOPE_COMMANDS = {0xC1: ('attack_mode', 'sustain_mode', 'release_mode'), 0xC2: ('attack',), 0xC3: ('decay',), 0xC4: ('sustain',), 0xC5: ('release',),
                     0xC6: ('level',), 0xC7: ('decay', 'level'), 0xC8: ('attack_mode',), 0xC9: ('sustain_mode',), 0xCA: ('release_mode',)}


class Sample(NamedTuple):
    data: bytes
    root: float  # Key that plays it at 44.1 kHz
    envelope: Envelope
    hash: str


Bank = List[Sample]


class Note(NamedTuple):
    track: int
    program: Tuple[int, int, bool]  # Bank, program, and whether the song's drum table chose it
    start: int
    end: int
    key: int
    velocity: int
    slurred: bool  # No new attack


class Song(NamedTuple):
    id: str
    title: str
    data: bytes
    banks: Dict[int, Bank]
    commands: Dict[int, Tuple[str, int]]


def signed(value: int) -> int:
    return value - 256 if value & 0x80 else value


def divide(value: int, by: int) -> int:
    """Divide as the processor does, towards zero."""
    return -(-value // by) if value < 0 else value // by


class Track:
    """Plays one track as the driver does, up to a given time."""

    def __init__(self, song: Song, number: int, start: int):
        self.song, self.number, self.pos = song, number, start
        self.time = 0
        self.bank = struct.unpack_from('<H', song.data, 0x16)[0]
        self.loaded = (self.bank, 0)  # A new bank counts from the next program
        self.key_base, self.detune, self.gate, self.longer = 60, 0, 15, 0
        self.volume, self.pan = FULL << 24, 64 << 8
        self.volume_slide, self.pan_slide, self.pitch_slide = (0, 0), (0, 0), (0, 0)  # Ticks left, and step
        self.swell: Optional[Tuple[int, int, int]] = None  # Volume at the start of each note, ticks, step
        self.portamento, self.last_key = 0, 0
        self.slur, self.drums = False, False
        self.released = True  # The next note has a new attack
        self.repeats: List[List[int]] = []  # Times to go back, start, its octave, end, its octave
        self.loop_point: Optional[Tuple[int, int]] = None  # Place, octave
        self.looped: Optional[Tuple[int, int]] = None  # Time of the loop point, and when the track first came back to it
        self.loop_time = 0
        self.done = False
        self.pitch = 0  # Semitones << 24
        self.sounding: Optional[Tuple] = None
        self.notes: List[Note] = []
        self.events: List[Event] = []  # Once through
        self.volumes: List[Tuple[int, float]] = [(0, FULL)]
        self.pans: List[Tuple[int, int]] = [(0, 64)]
        self.pitches: List[Tuple[int, float]] = []  # Semitones from the key of the note
        self.tempos: List[Tuple[int, int, Tuple[int, ...]]] = []
        self.metres: List[Tuple[int, int, int]] = []
        self.barlines: List[int] = []
        self.envelopes: List[Tuple[int, Dict[str, int]]] = [(0, {})]  # Changes to the envelope of the program

    def play(self, until: Optional[int]) -> None:
        """Play to a time, or without one to where the track ends or loops."""
        while not self.done and (self.time < until if until is not None else self.looped is None):
            self.step()
        if until is not None:  # The last step can go on past the end
            self.stop(until)
            self.notes = [note._replace(end=min(note.end, until)) for note in self.notes if note.start < until]

    def stop(self, time: int) -> None:
        if self.sounding:
            start, *rest = self.sounding
            if time > start:
                program, key, velocity, slurred = rest
                self.notes.append(Note(self.number, program, start, time, key, velocity, slurred))
            self.sounding = None

    def set_volume(self, value: int) -> None:
        self.volume = value
        level = max(0, value) / (1 << 24)
        if level != self.volumes[-1][1]:
            self.volumes.append((self.time, level))

    def set_pan(self, value: int) -> None:
        self.pan = value
        if value >> 8 != self.pans[-1][1]:
            self.pans.append((self.time, max(0, min(FULL, value >> 8))))

    def load(self, program: int) -> None:
        self.loaded = (self.bank, program)
        self.envelopes.append((self.time, {}))

    def add_pitch(self) -> None:
        if self.sounding:
            self.pitches.append((self.time, self.pitch / (1 << 24) - self.sounding[2]))

    def advance(self, ticks: int) -> None:
        """Let time pass. Slides move at the start of each tick, before the track's next command."""
        end = self.time + ticks
        while self.time < end and (self.volume_slide[0] or self.pan_slide[0] or self.pitch_slide[0]):
            self.time += 1
            if self.volume_slide[0]:
                left, step = self.volume_slide
                self.volume_slide = (left - 1, step)
                self.set_volume(self.volume + step)
            if self.pan_slide[0]:
                left, step = self.pan_slide
                self.pan_slide = (left - 1, step)
                self.set_pan(self.pan + step)
            if self.pitch_slide[0]:
                left, step = self.pitch_slide
                self.pitch_slide = (left - 1, step)
                self.pitch += step
                self.add_pitch()
        self.time = end

    def step(self) -> None:
        """Play up to the next note, rest or tie and through its length."""
        kind = None
        while kind is None:
            kind = self.command()
            if self.done:
                self.stop(self.time)
                return
        length = self.length
        held = self.is_held()
        ticks = self.longer + length
        if ticks < 1:
            ticks += length
            self.longer += length
        if kind != 0x80 and not held:
            gate = ticks if self.gate == 16 else ticks - 1 if self.gate == 15 else ticks * self.gate >> 4
            gate = gate or 1
            if gate > ticks:  # Never so in the songs
                raise ValueError(f'gate {self.gate}')
            self.advance(gate)
            self.stop(self.time)
            self.released = True
            self.advance(ticks - gate)
        else:
            self.advance(ticks)

    def is_held(self) -> bool:
        """Whether the note goes on into what follows: a tie, or another note under a slur."""
        data, pos, held = self.song.data, self.pos, self.slur
        repeats = self.repeats[:]
        back = False
        while (code := data[pos]) >= 0x80:
            if code == 0x81:
                return True
            if code in (0x80, 0xB0, 0xB1):
                return False
            if code == 0x90:
                if self.loop_point is None or back:
                    return held
                pos, back = self.loop_point[0], True
                continue
            if code == 0x99 and repeats[-1][0]:
                pos = repeats[-1][1]
                continue
            if code == 0x99:
                repeats.pop()
                # The driver compares with the exit next, but this command is not one
            elif code == 0x9A and repeats and not repeats[-1][0]:
                pos = repeats.pop()[3]
                continue
            pos += 1 + self.song.commands.get(code, ('', 0))[1]
        return held

    def start_note(self, velocity: int, step: int) -> None:
        key = self.key_base + step & 0xFF
        drum = False
        written = key << 8
        if self.drums:
            entry = read_drums(self.song.data).get(key)
            if entry is None:  # The driver takes zeros: a sample five octaves down, which can't be heard
                self.stop(self.time)
                self.released = False
                self.load(0)
                self.set_pan(0)
                self.last_key = key
                return
            self.load(entry[0])
            written = entry[1] << 8
            self.set_pan(entry[3] << 8)
            drum = True
        target = written + self.detune << 16
        self.pitch = target
        if self.portamento and key != self.last_key:
            self.pitch = (self.last_key << 8) + self.detune << 16
            self.pitch_slide = (self.portamento, divide(signed(key - self.last_key & 0xFF) << 24, self.portamento))
        self.last_key = key
        if self.swell:
            self.volume_slide = (self.swell[1], self.swell[2])
            self.set_volume(self.swell[0] << 24)
        self.stop(self.time)
        midi_key = key if drum else round(target / (1 << 24))
        self.sounding = (self.time, (*self.loaded, drum), midi_key, velocity, not self.released)
        self.released = False
        if not drum:
            self.add_pitch()

    def command(self) -> Optional[int]:
        """Read one command. Returns its opcode if time passes: 0 for a note, 80 for a rest and 81 for a tie."""
        data, start = self.song.data, self.pos
        code = data[start]
        if code < 0x80:
            step, ticks = divmod(data[start + 1], 19)
            self.pos += 2
            self.length = LENGTHS[ticks]
            if not self.length:
                self.length = data[self.pos]
                self.pos += 1
            self.log(start, code, data[start + 1:self.pos], self.key_base + step)
            self.start_note(code, step)
            return 0
        if code not in self.song.commands:
            raise ValueError(f'unknown command {code:02X} at {start:04X}')
        if code in UNSUPPORTED:
            raise ValueError(f'unsupported command {code:02X} at {start:04X}')
        self.pos += 1 + self.song.commands[code][1]
        values = tuple(data[start + 1:self.pos])
        first = values[0] if values else 0
        self.log(start, code, values, 0)
        if code in (0x80, 0x81):
            self.length = first
            if code == 0x80:
                self.stop(self.time)
            self.released = code == 0x80
            return code
        if code == 0x90:
            if self.loop_point is None:
                self.done = True
            else:
                self.looped = self.looped or (self.loop_time, self.time)
                self.pos, self.key_base = self.loop_point
                if self.looped[0] == self.looped[1]:
                    self.done = True  # Nothing but commands
        elif code in ENVELOPE_COMMANDS:
            self.envelopes.append((self.time, {**self.envelopes[-1][1], **dict(zip(ENVELOPE_COMMANDS[code], values))}))
        elif code == 0xC0:
            self.load(self.loaded[1])
        elif code == 0x91:
            self.loop_point, self.loop_time = (self.pos, self.key_base), self.time
        elif code == 0x94:
            self.key_base = first * 12
        elif code in (0x95, 0x96):
            self.key_base += 12 if code == 0x95 else -12
        elif code == 0x97:
            self.metres.append((self.time, *values))
        elif code == 0x98:
            self.repeats.append([first - 1 & 0xFF, self.pos, self.key_base, 0, 0])
        elif code == 0x99:
            repeat = self.repeats[-1]
            if repeat[0]:
                repeat[0] -= 1
                repeat[3:] = self.pos, self.key_base
                self.pos, self.key_base = repeat[1], repeat[2]
            else:
                self.repeats.pop()
        elif code == 0x9A:
            if not self.repeats[-1][0]:
                _, _, _, self.pos, self.key_base = self.repeats.pop()
        elif code in (0xA0, 0xA2):
            self.tempos.append((self.time, code, values))
        elif code == 0xA9:
            self.gate = first
        elif code == 0xAC:
            self.load(first)
        elif code == 0xAD:
            self.longer = signed(self.longer + first & 0xFF) if first else 0
        elif code == 0xAE:
            self.drums = bool(data[0x15]) and self.song.commands is not COMMANDS
        elif code == 0xAF:
            self.drums = False
        elif code in (0xB0, 0xB1):
            self.slur = code == 0xB0
        elif code == 0xD0:
            self.detune = signed(first) * 32
        elif code == 0xD1:
            self.detune += signed(first) * 32
        elif code == 0xD2:
            self.detune += signed(first) * 8
        elif code == 0xD4:
            self.pitch_slide = (first, divide(signed(values[1]) << 24, first)) if first and values[1] else (0, 0)
        elif code == 0xD6:
            self.portamento = first
        elif code in (0xE0, 0xE1):
            self.volume_slide, self.swell = (0, 0), None
            self.set_volume(first << 24 if code == 0xE0 else (signed(first) << 24) + self.volume & 0x7FFFFFFF)
        elif code == 0xE2:
            change = (signed(values[1]) << 24) - self.volume
            if first and change:
                self.volume_slide, self.swell = (first, divide(change, first)), None
        elif code == 0xE8:
            self.set_pan(first << 8)
        elif code == 0xEA:
            change = signed(values[1]) - (self.pan >> 8)
            if first and change:
                self.pan_slide = (first, divide(change << 8, first))
        elif code == 0xF9 and values[1] == 1:
            self.barlines.append(self.time)
        elif code == 0xF8:
            change = values[2] - first << 24
            self.swell = (first, values[1], divide(change, values[1])) if change and values[1] else None
            if self.swell:
                self.volume_slide = (0, 0)
        elif code == 0xFC:
            self.bank = first
            self.load(values[1])
        elif code == 0xFE:
            self.bank = first
        return None

    def log(self, pos: int, code: int, values: Tuple[int, ...], key: int) -> None:
        if self.looped is None:
            self.events.append(Event(pos, self.number, self.time, code, tuple(values), key))


def read_drums(data: bytes) -> Dict[int, Tuple[int, int, int, int]]:
    """The drum table of a song: key -> program, key that it plays, volume (not used), pan."""
    start, = struct.unpack_from('<H', data, 0x20)
    return {data[pos]: tuple(data[pos + 1:pos + 5]) for pos in range(start, start + 5 * data[0x15], 5)}


def read_bank(data: bytes) -> Tuple[int, Bank]:
    """Read a bank of samples.

    Returns:
        Its number, and the samples by program
    """
    if data[:4] not in (b'wds ', b'dwds'):
        raise ValueError('not a bank')
    old = data[:4] == b'dwds'  # Final Fantasy Tactics
    start, _, _, last, number = struct.unpack_from('<5I', data, 0x10)
    bank = []
    for pos in range(0x30, 0x30 + 16 * (last + 1), 16):
        offset, _, tune, *fields = struct.unpack_from('<IHh8B', data, pos)
        if not old:
            offset *= 8
            attack, decay, sustain, release, modes, mode = fields[:6]
            fields = attack & 0x7F, decay & 15, sustain & 0x7F, release & 0x1F, decay >> 4, modes & 7, modes >> 4 & 7, mode & 7
        first = stop = start + offset
        while stop + 16 <= len(data):
            stop += 16
            if data[stop - 15] & 1:  # End flag
                break
        sample = data[first:stop]
        bank.append(Sample(sample, 60 - tune / 256, Envelope(*fields), hashlib.md5(sample).hexdigest()[:8]))
    return number, bank


class Performance(NamedTuple):
    tracks: List[Track]
    loop: Optional[Tuple[int, int]]
    end: int


def read_tracks(song: Song) -> List[Track]:
    offsets = struct.unpack_from(f'<{song.data[0x14]}H', song.data, TRACKS)
    return [Track(song, number, offset) for number, offset in enumerate(offsets) if offset]


def find_loop(tracks: List[Track]) -> Optional[Tuple[int, int]]:
    """Start and end of the part of a song that repeats, or None. TRACKS have been played once.

    Each track repeats on its own, in some songs a few ticks early or late, or only after another part that the other tracks have in the loop.
    """
    notes, starts = Counter(), Counter()
    for track in tracks:
        if track.looped and track.notes:  # Tracks without notes can loop at any length
            first, stop = track.looped
            notes[stop - first] += len(track.notes)
            starts[first] += len(track.notes)
    if not notes:
        return None
    period = lcm(*notes)
    if period > 2 * max(notes):
        period = notes.most_common(1)[0][0]
    usual = starts.most_common(1)[0][0]
    last = max(track.looped[0] for track in tracks if track.looped and track.notes and period % (track.looped[1] - track.looped[0]) == 0)
    _, beats, unit = next((metre for track in tracks for metre in track.metres), (0, 4, 4))
    start = last - (last - usual) % (beats * 4 * DIVISION // unit)  # Keep the barlines of most tracks
    return start, start + period


def perform(song: Song) -> Performance:
    """Play a song once, and through the part that repeats."""
    tracks = read_tracks(song)
    for track in tracks:
        track.play(None)
    loop = find_loop(tracks)
    end = loop[1] if loop else max(track.time for track in tracks)
    tracks = read_tracks(song)
    for track in tracks:
        track.play(end)
    return Performance(tracks, loop, end)


def find_tempos(tracks: List[Track], end: int) -> Dict[int, float]:
    """Time -> beats per minute. Any track can set the tempo."""
    changes = sorted(((time, track.number, code, values) for track in tracks for time, code, values in track.tempos if time < end), key=lambda c: c[:2])
    tempos, now = {0: 102.0}, 102.0
    for i, (time, _, code, values) in enumerate(changes):
        if code == 0xA0:
            now = values[0]
            tempos[time] = now
            continue
        stop = min([change[0] for change in changes[i + 1:]] + [end])
        ticks, target = values
        for tick in range(FASTEST_SLIDE, ticks + FASTEST_SLIDE, FASTEST_SLIDE):
            tick = min(tick, ticks)
            if time + tick < stop:
                tempos[time + tick] = now + (target - now) * tick / ticks
        now = target if time + ticks <= stop else now + (target - now) * (stop - time) / ticks
    return {time: tempo * TEMPO for time, tempo in tempos.items()}


def find_sample(song: Song, program: Tuple[int, int, bool]) -> Optional[Sample]:
    bank = song.banks.get(program[0])
    return bank[program[1]] if bank and program[1] < len(bank) else None


def drum_key(song: Song, note: Note, settings: Dict) -> Optional[int]:
    """The General MIDI drum for a note, or None if it isn't one."""
    sample = find_sample(song, note.program)
    name = settings['instruments'].get(sample.hash) if sample else None
    if name is not None:
        return -name if name < 0 else None
    if sample and sample.hash in settings['percussion']:
        return settings['percussion'][sample.hash]
    return note.key if note.program[2] else None


def first_of_group(program: Tuple[int, int, bool], settings: Dict) -> Tuple[int, int, bool]:
    """The first of the programs that make up the same instrument."""
    group = next((group for group in settings['groups'].get(program[0], ()) if program[1] in group), [program[1]])
    return program[0], group[0], program[2]


def changes_in(items: List[Tuple[int, float]], time: int) -> float:
    """The value at a time."""
    value = items[0][1]
    for when, new in items:
        if when > time:
            break
        value = new
    return value


def write_midi(path: Path, song: Song, settings: Dict) -> Counter:
    """Write a MIDI file with a track for each program of each track.

    Returns:
        Notes without a sample, by program
    """
    played = perform(song)
    conductor = [(0, 0, meta(3, song.title.encode('cp1252', 'replace')))]
    conductor += [(time, 1, tempo_message(bpm)) for time, bpm in find_tempos(played.tracks, played.end).items()]
    metres = {time: metre for track in reversed(played.tracks) for time, *metre in track.metres if time < played.end}
    last = None
    for time, (beats, unit) in sorted(metres.items()):
        if (beats, unit) != last:
            conductor.append((time, 2, meta(0x58, bytes([beats, unit.bit_length() - 1, 24, 8]))))
        last = (beats, unit)
    if played.loop:
        conductor += [(played.loop[0], 3, meta(6, b'loopStart')), (played.loop[1], 3, meta(6, b'loopEnd'))]
    chunks, missing = [conductor], Counter()
    keys = {(track.number, note): drum_key(song, note, settings) for track in played.tracks for note in track.notes}
    channels = assign_channels({number for (number, _), key in keys.items() if key is None})
    for track in played.tracks:
        parts: Dict[Tuple, List[Note]] = defaultdict(list)
        for note in track.notes:
            kit = keys[track.number, note] is not None
            parts[note.program if kit else first_of_group(note.program, settings), kit].append(note)
        for (program, kit), notes in sorted(parts.items()):
            samples = {note.program: find_sample(song, note.program) for note in notes}
            missing.update(note.program[:2] for note in notes if not samples[note.program])
            names = [settings['instruments'].get(sample.hash) for _, sample in sorted(samples.items()) if sample]
            gm = None if kit else next((name for name in names if name is not None and name >= 0), None)
            port, out = (0, DRUMS) if kit else channels[track.number]
            label = f'{program[0]:02X}:{program[1]:02X}'
            name = f'{"Drums" if kit else "Instrument"} {label}' if gm is None else f'{GM_INSTRUMENTS[gm]} ({label})'
            items = [(0, 0, meta(3, name.encode())), (0, 1, meta(0x21, bytes([port])))]
            if not kit:
                items += write_controls(track, notes, out, gm or 0)
            late = len(items) + 3
            for note in notes:
                level = note.velocity / FULL
                sample = samples[note.program]
                sounding = read_drums(song.data)[note.key][1] if note.program[2] else note.key
                key = keys[track.number, note] if kit else sounding + 12 * (settings['octaves'].get(sample.hash, 0) if sample else 0)
                if kit:  # Kits share a MIDI channel, so the volume goes into the note
                    level *= changes_in(track.volumes, note.start) / FULL
                items += [(note.start, late, bytes([0x90 | out, key, max(1, linear_to_midi(level))])), (note.end, -1, bytes([0x80 | out, key, 0]))]
            chunks.append(items)
    # Some songs have a few silent ticks before the first bar, to set things up
    lead = min((time for track in played.tracks for time in track.barlines), default=0)
    if lead < DIVISION and all(note.start >= lead for track in played.tracks for note in track.notes):
        chunks = [[(max(0, time - lead), *item) for time, *item in items] for items in chunks]
    write_midi_file(path, DIVISION, chunks)
    return missing


def write_controls(track: Track, notes: List[Note], out: int, program: int) -> List[Tuple[int, int, bytes]]:
    """Program, volume, pan and bends of an instrument. It states them again where the track comes back to it."""
    spans: List[List[int]] = []
    programs = {note.program for note in notes}
    others = sorted(note.start for note in track.notes if note.program not in programs)
    for note in notes:
        if spans and not any(spans[-1][1] <= start < note.start for start in others):
            spans[-1][1] = note.end
        else:
            spans.append([note.start, note.end])
    bends = [(time, bend) for time, bend in track.pitches if any(first <= time < stop for first, stop in spans)]
    widest = max(2, *(ceil(abs(bend)) for _, bend in bends)) if bends else 2
    messages: List[Tuple[int, bytes]] = [(spans[0][0], bytes([0xC0 | out, program]))]
    messages += [(spans[0][0], bytes([0xB0 | out, *values])) for values in ((101, 0), (100, 0), (6, widest), (38, 0))]
    for first, stop in spans:
        for number, items in ((7, track.volumes), (10, track.pans)):
            last = None
            for time, value in [(first, changes_in(items, first)), *((time, value) for time, value in items if first < time < stop)]:
                value = linear_to_midi(value / FULL) if number == 7 else round(value)
                if value != last:
                    messages.append((time, bytes([0xB0 | out, number, value])))
                last = value
    last = None
    for time, bend in bends:
        value = max(0, min(16383, 8192 + round(bend / widest * 8192)))
        if value != last:
            messages.append((time, bytes([0xE0 | out, value & 0x7F, value >> 7])))
        last = value
    return [(time, 2 + i, message) for i, (time, message) in enumerate(sorted(messages, key=lambda item: item[0]))]


def write_text(path: Path, song: Song, settings: Dict) -> None:
    """List the commands. Each line has its place in the sequence, its bytes, and its time in quarter notes."""
    data = song.data
    tracks = read_tracks(song)
    used = Counter()
    for track in tracks:
        track.play(None)
        used.update(note.program[:2] for note in track.notes)
    lines = [f'{song.id} {song.title}', '', 'Header', *(f'  {i:04X}  {data[i:i + 16].hex(" ")}' for i in range(0, TRACKS, 16)), '']
    for program in sorted(used):
        sample = find_sample(song, (*program, False))
        if sample:
            kind = 'drum' if sample.hash in settings['percussion'] or settings['instruments'].get(sample.hash, 0) < 0 else 'instrument'
            lines.append(f'Program {program[0]:02X}:{program[1]:02X}: {kind}, root {sample.root:6.2f}, envelope {"{:04X} {:04X}".format(*sample.envelope.registers())}, sample {sample.hash}'
                         + (f', {o:+} octaves' if (o := settings['octaves'].get(sample.hash)) else ''))
    if drums := read_drums(data):
        lines += ['', 'Drum table: key, program, its key, volume, pan', *(f'  {key:02X}  {" ".join(f"{value:02X}" for value in row)}' for key, row in sorted(drums.items()))]
    for track in tracks:
        lines += ['', f'Track {track.number}']
        seen = set()
        for event in track.events:
            if event.pos in seen:
                continue
            seen.add(event.pos)
            if event.code < 0x80:
                name = f'Note {NOTE_NAMES[event.key % 12]}{event.key // 12 - 1} length {event.values[1] if len(event.values) > 1 else LENGTHS[event.values[0] % 19]} velocity {event.code}'
            else:
                name = ' '.join([song.commands[event.code][0], ('/' if event.code == 0x97 else ' ').join(map(str, event.values))]).rstrip()
            lines.append(f'  {event.pos:04X}  {bytes([event.code, *event.values]).hex(" "):12}{event.time / DIVISION:9.3f}  {name}')
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def measure_pitch(sample: Sample) -> Tuple[Optional[int], float, bool]:
    from akao_octaves import measure
    if len(sample.data) < 32:
        return None, 0, False
    loop = next((i for i in range(0, len(sample.data), 16) if sample.data[i + 1] & 4), 0) if sample.data[-15] & 2 else len(sample.data)
    return measure({'data': sample.data, 'loop': loop, 'unity': sample.root, 'tune': 1})


def guess_drum(sample: Sample, key: int) -> int:
    """A General MIDI drum key for a sample, until someone names it by ear."""
    from akao_drums import KEYS, TOM_KEYS, TOM_LIMITS, kind_of, measure
    rate = 44100 * 2 ** ((key - sample.root) / 12)
    try:
        found = measure(sample.data, rate)
    except StopIteration:  # It begins with a long silence
        return 49
    if found is None:
        return 38
    found['decay'] = min(found['decay'], len(sample.data) // 16 * 28 / rate)
    kind = kind_of(found)
    if kind in KEYS:
        return KEYS[kind]
    if found['below 150'] > 0.75 and found['clear'] < 0.7:
        return 36
    if kind == 'tom' or found['below 600'] > 0.8 and found['clear'] > 0.7:
        return TOM_KEYS[sum(found['pitch'] > limit for limit in TOM_LIMITS)]
    if found['above 6000'] > 0.55:
        return 42 if found['decay'] < 0.12 else 46 if found['decay'] < 0.35 else 49
    if found['decay'] > 0.5:
        return 49
    return 37 if found['decay'] < 0.04 else 38


def measure_samples(songs: List[Song], unpitched_keys: float) -> Dict:
    """Measure the samples, for songs.yaml.

    Args:
        unpitched_keys: A sample without a clear pitch is a drum if no more keys play it

    Returns:
        octaves: by which samples sound above the written note
        percussion: samples of drums, with a guess at the General MIDI key
        groups: programs by bank that hold neighbouring keys of one instrument
    """
    from akao_octaves import octaves_to_move
    samples: Dict[str, Tuple[Sample, int]] = {}  # With a key that plays it
    hashes: Dict[Tuple[int, int], str] = {}
    keys: Dict[Tuple[int, int], Counter] = defaultdict(Counter)
    drums, switches = set(), Counter()
    for song in songs:
        for track in read_tracks(song):
            track.play(None)
            last = None
            for note in track.notes:
                sample = find_sample(song, note.program)
                if not sample:
                    continue
                if note.program[2]:
                    samples[sample.hash] = (sample, read_drums(song.data)[note.key][1])
                    drums.add(sample.hash)
                    continue
                program = note.program[:2]
                samples.setdefault(sample.hash, (sample, note.key))
                hashes[program] = sample.hash
                keys[program][note.key] += 1
                if last and last.program != note.program and note.start - last.end <= DIVISION:
                    switches[tuple(sorted((last.program[:2], program)))] += 1
                last = note
    with ProcessPoolExecutor(8) as pool:
        pitches = dict(zip(samples, pool.map(measure_pitch, (sample for sample, _ in samples.values()), chunksize=4)))
        used: Dict[str, set] = defaultdict(set)
        for program, name in hashes.items():
            used[name].update(keys[program])
        drums |= {name for name, found in used.items() if pitches[name][0] is None and len(found) <= unpitched_keys}
        drums = sorted(drums)
        percussion = dict(zip(drums, pool.map(guess_drum, *zip(*(samples[name] for name in drums)))))
    octaves = {}
    for name, (offset, odd, _) in sorted(pitches.items()):
        # Octaves are exact here, and samples of one instrument have different ones, so a large step counts too
        if name not in percussion and (move := octaves_to_move(offset, odd, True, False)):
            octaves[name] = move

    ranges = {}
    for program, counts in keys.items():
        sounding = sorted(key + 12 * octaves.get(hashes[program], 0) for key in counts.elements())
        ranges[program] = (sounding[len(sounding) // 50], sounding[len(sounding) * 49 // 50])
    group = {program: {program} for program in keys if hashes[program] not in percussion}
    for (one, other), count in switches.items():
        if one in group and other in group and one[0] == other[0] and count >= max(2, min(keys[one].total(), keys[other].total()) * 0.02):
            low, high = sorted((ranges[one], ranges[other]))
            if -6 <= high[0] - low[1] <= 7 and group[one] is not group[other]:
                group[one] |= group[other]
                for program in group[other]:
                    group[program] = group[one]
    groups = defaultdict(list)
    for programs in sorted({tuple(sorted(programs)) for programs in group.values() if len(programs) > 1}):
        groups[programs[0][0]].append([program for _, program in programs])
    return {'octaves': octaves, 'percussion': percussion, 'groups': dict(groups)}


def load_xenogears(image: Path, config: Dict, wanted: List[str]) -> Iterator[Song]:
    """Read songs from the disc image. Their IDs are file numbers in hexadecimal, and the songs' own samples are in the file before."""
    with image.open('rb') as disc:
        def read(sector: int, size: int) -> bytes:
            disc.seek(sector * 2352)
            raw = disc.read((size + SECTOR - 1) // SECTOR * 2352)
            return b''.join(raw[i + 24:i + 24 + SECTOR] for i in range(0, len(raw), 2352))[:size]

        table = read(FILE_TABLE, 7 * BANK_FILES.stop)
        places = {number: (int.from_bytes(table[7 * number:7 * number + 3], 'little'), struct.unpack_from('<I', table, 7 * number + 3)[0])
                  for number in BANK_FILES}
        # A bank that two songs share is on the disc twice
        starts = {number: read(sector, 0x30) for number, (sector, size) in places.items() if 0x30 <= size < 1 << 31}
        banks = {struct.unpack_from('<I', start, 0x20)[0]: number for number, start in reversed(starts.items()) if start[:4] == b'wds '}
        for name, title in config['songs'].items():
            if wanted and name not in wanted:
                continue
            data = read(*places[int(name, 16)])
            song = Song(name, title, data, {}, {**COMMANDS, **XENOGEARS})
            numbers = {struct.unpack_from('<H', data, 0x16)[0]}
            for track in read_tracks(song):
                track.play(None)
                numbers.update(event.values[0] for event in track.events if event.code in (0xFC, 0xFE))
            song.banks.update(read_bank(read(*places[banks[number]])) for number in numbers if number in banks)
            yield song


def load_fft(rip: Path, config: Dict, wanted: List[str]) -> Iterator[Song]:
    """Read songs from the PSF rip. Their IDs are the numbers that the game's files have."""
    bank = None
    for path in psf.list_psfs(rip):
        memory = psf.memory_of(path)
        data = memory[RAM_SONG:RAM_SONG + struct.unpack_from('<H', memory, RAM_SONG + 8)[0]]
        start, = struct.unpack_from('<H', data, 0x1E)
        name = data[start:struct.unpack_from('<H', data, 0x20)[0]].split(b'\0')[0].decode('ascii')
        number = name.lower().removeprefix('music_').removesuffix('.mid')
        if wanted and number not in wanted:
            continue
        bank = bank or read_bank(memory[RAM_BANK:RAM_SONG])
        title = config['songs'].get(number) or path.stem.partition(' ')[2]
        yield Song(number, title, data, dict([bank]), COMMANDS)


UNPITCHED_KEYS = {'xenogears': 2, 'fft': 128}  # In Xenogears, samples of noise with more keys are breath, or sounds of a jungle
GAMES = {'xenogears': load_xenogears, 'fft': load_fft}


def read_settings(game: str) -> Tuple[Dict, Dict]:
    """The songs.yaml of a game, and its settings about samples."""
    config = yaml.safe_load((REPO / 'psx' / game / 'songs.yaml').read_text(encoding='utf-8'))
    return config, {name: config.get(name) or {} for name in ('octaves', 'instruments', 'percussion', 'groups')}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('game', choices=GAMES)
    parser.add_argument('source', type=Path, metavar='IMAGE or RIP')
    parser.add_argument('songs', nargs='*')
    parser.add_argument('--measure', action='store_true')
    args = parser.parse_args()
    folder = REPO / 'psx' / args.game
    config, settings = read_settings(args.game)
    songs = list(GAMES[args.game](args.source, config, args.songs))
    if args.measure:
        print(yaml.safe_dump(measure_samples(songs, UNPITCHED_KEYS[args.game]), default_flow_style=None, width=150), end='')
        return
    for name in ('mid', 'txt'):
        (folder / name).mkdir(exist_ok=True)
    for song in sorted(songs, key=lambda song: song.id):
        stem = f'{song.id}-' + ''.join('_' if c in '<>:"/\\|?*' else c for c in song.title)
        missing = write_midi(folder / 'mid' / f'{stem}.mid', song, settings)
        write_text(folder / 'txt' / f'{stem}.txt', song, settings)
        print(stem + (f': notes without a sample: {dict(missing)}' if missing else ''))


if __name__ == '__main__':
    main()
