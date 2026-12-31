"""Export PSX AKAO songs with the game's own instruments, as MIDI and SF2, through vgmtrans (gme-hbt).

    python tools/akao_soundfonts.py CONFIG IMAGE SHELL_EXE OUT [--song ID]... [--render SECONDS]

CONFIG is akao/ff8.yaml, ff9.yaml or chrono_cross.yaml. SHELL_EXE is vgmtrans-shell: configure vgmtrans with
-DENABLE_SHELL=ON and build the target vgmtrans-shell. Upstream builds since b63082c3 (2026-11-12) drop the
instruments of songs with several sample sets, most of FF8, unless they have the fix in gme-hbt's pull request. --render also writes a WAV file of each
song with FluidSynth (GME_FLUIDSYNTH). OUT will hold game data, so keep it outside the repository or in an
ignored folder.

vgmtrans pairs a sequence with sample sets it finds in the same file, so each song becomes one file: the
common sets that stay loaded in the game, then the song's own set, then the sequence.
"""

import argparse
import contextlib
import io
import os
import re
import struct
import subprocess
import sys
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'akao'))
from extractor import SequenceExtractor
from format_base import SongMetadata
from label_instruments import COMMON_SETS, read_sample_blocks
from psf import make_psf

PADDING = bytes(0x60)  # vgmtrans rejects a sequence that ends right at the end of the file


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('config')
    parser.add_argument('image', type=Path)
    parser.add_argument('shell')
    parser.add_argument('out', type=Path)
    parser.add_argument('--song', type=lambda s: int(s, 0), action='append', help='song ID (default: all)')
    parser.add_argument('--render', type=int, metavar='SECONDS', help='write WAV files, cut to this length')
    args = parser.parse_args()
    fluidsynth = os.environ.get('GME_FLUIDSYNTH', 'fluidsynth')

    with contextlib.redirect_stdout(io.StringIO()):
        extractor = SequenceExtractor(args.config, str(args.image))
        songs = [SongMetadata(**song) for song in extractor.config['songs']]
        songs = [song for song in songs if not args.song or song.id in args.song]
        sequences = {song.id: extractor.extract_sequence_data(song) for song in songs}
    blocks = read_sample_blocks(args.image)

    def export(song: SongMetadata) -> str:
        name = re.sub(r'[<>:"/\\|?*]', '_', f'{song.id:02X} {song.title}')
        folder = args.out / name
        files = export_song(sequences[song.id], extractor.format_handler.parse_header(sequences[song.id], song.id)['sample_set'], blocks, args.shell, folder,
                            game_title(extractor.config))
        if not files:
            return f'FAILED  {name}'
        if args.render:
            render(fluidsynth, *files, folder / f'{name}.wav', args.render)
        return f'ok      {name}'

    with ThreadPoolExecutor(6) as pool:
        for line in pool.map(export, songs):
            print(line)


def game_title(config: Dict) -> str:
    """The title for export_song(), or nothing if vgmtrans recognizes the version without it."""
    return config['game'] if config['format'] == 'akao_dungeon' else ''


def export_song(sequence: bytes, sample_set: int, blocks: Dict[int, Tuple[int, int, bytes]], shell: str, folder: Path,
                game: str = '') -> Optional[Tuple[Path, Path]]:
    """Write a song's MIDI and SF2 files. Returns their paths, or None if vgmtrans fails.

    AKAO versions before 3 need the title of the game.
    """
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / ('song.psf' if game else 'song.akao')
    numbers = [n for n in sorted(blocks) if n < COMMON_SETS and n != sample_set] + [sample_set] * (sample_set in blocks)
    memory = b''.join(blocks[n][2] for n in numbers) + sequence + PADDING
    source.write_bytes(make_psf(memory, 0x80010000, game) if game else memory)
    # The shell splits commands at spaces, so run it in the folder. It needs LF line ends
    subprocess.run([shell, source.name], cwd=folder, input=b'collection export 0 .\nexit\n', capture_output=True, timeout=120)
    midi, sf2 = (next(folder.glob(pattern), None) for pattern in ('*.mid', '*.sf2'))
    return (midi, sf2) if midi and sf2 else None


def split_ports(midi: bytes) -> List[bytes]:
    """Make a file for each MIDI port that has only the notes and controls of that port."""

    def varlen(p: int) -> Tuple[int, int]:
        value = 0
        while True:
            value = value << 7 | midi[p] & 127
            p += 1
            if midi[p - 1] < 128:
                return value, p

    tracks = []  # (port, whole track, track with only its meta events)
    pos = 14
    while pos < len(midi):
        start = p = pos + 8
        pos = start + struct.unpack_from('>I', midi, pos + 4)[0]
        port = status = skipped = 0
        metas = bytearray()
        while p < pos:
            delta, p = varlen(p)
            skipped += delta
            event = p
            if midi[p] >= 128:
                status = midi[p]
                p += 1
            if status in (0xFF, 0xF0, 0xF7):
                length, p = varlen(p + (status == 0xFF))
                p += length
                if status == 0xFF:
                    if midi[event + 1] == 0x21:
                        port = midi[p - 1]
                    encoded = [skipped & 127]
                    while skipped := skipped >> 7:
                        encoded.insert(0, skipped & 127 | 128)
                    metas += bytes(encoded) + midi[event:p]
            else:
                p += 1 if status >> 4 in (12, 13) else 2
        tracks.append((port, midi[start:pos], bytes(metas)))
    return [midi[:14] + b''.join(b'MTrk' + struct.pack('>I', len(data)) + data for data in (
        whole if port == wanted else metas for port, whole, metas in tracks))
        for wanted in sorted({port for port, _, _ in tracks})]


def render(fluidsynth: str, midi: Path, sf2: Path, wav: Path, seconds: int) -> None:
    """Render the start of a song. FluidSynth ignores MIDI ports, so render each by itself and mix them."""
    mix = array('h')
    for data in split_ports(midi.read_bytes()):
        part, sound = wav.with_suffix('.part.mid'), wav.with_suffix('.part.wav')
        part.write_bytes(data)
        subprocess.run([fluidsynth, '-ni', '-q', '-g', '0.4', '-r', '44100', '-F', str(sound), str(sf2), str(part)],
                       capture_output=True, timeout=600, check=True)
        with wave.open(str(sound), 'rb') as f:
            samples = array('h', f.readframes(seconds * 44100))
        if len(samples) < len(mix):
            samples, mix = mix, samples
        for i, value in enumerate(mix):
            samples[i] = max(-32768, min(32767, samples[i] + value))
        mix = samples
        part.unlink()
        sound.unlink()
    with wave.open(str(wav), 'wb') as f:
        f.setparams((2, 2, 44100, 0, 'NONE', ''))
        f.writeframes(mix.tobytes())


if __name__ == '__main__':
    main()
