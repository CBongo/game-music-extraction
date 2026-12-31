"""Write standard MIDI files, for psx/lod/lodmus.py and ps2/ffx/ffxmus.py (gme-55b.15)."""
from pathlib import Path
import struct
from typing import Dict, Iterable, List, Tuple

DRUMS = 9  # MIDI channel
Item = Tuple[int, int, bytes]  # Time in ticks, order among the items at that time, message


def _packed(value: int) -> bytes:
    out = bytes([value & 0x7F])
    while value := value >> 7:
        out = bytes([value & 0x7F | 0x80]) + out
    return out


def meta(kind: int, content: bytes) -> bytes:
    return bytes([0xFF, kind]) + _packed(len(content)) + content


def tempo(bpm: float) -> bytes:
    return meta(0x51, round(6e7 / bpm).to_bytes(3, 'big'))


def assign_channels(voices: Iterable[int]) -> Dict[int, Tuple[int, int]]:
    """Give each voice a (port, channel). Channel 10 is for drums, so the 16th voice goes to a second port.

    Voices below 16 keep their own number, except the one on channel 10.
    """
    voices = sorted(voices, key=lambda voice: (voice == DRUMS or voice > 15, voice))
    taken = {voice: (0, voice) for voice in voices if voice < 16 and voice != DRUMS}
    places = ((port, channel) for port in range(len(voices) + 1) for channel in range(16) if channel != DRUMS)
    free = (place for place in places if place not in set(taken.values()))
    return {voice: taken.get(voice) or next(free) for voice in voices}


def write_midi_file(path: Path, division: int, tracks: List[List[Item]]) -> None:
    chunks = []
    for items in tracks:
        body, now = b'', 0
        for time, _, message in sorted(items):
            body, now = body + _packed(time - now) + message, time
        body += b'\0\xff\x2f\0'
        chunks.append(b'MTrk' + struct.pack('>I', len(body)) + body)
    path.write_bytes(b'MThd' + struct.pack('>IHHH', 6, 1, len(chunks), division) + b''.join(chunks))
