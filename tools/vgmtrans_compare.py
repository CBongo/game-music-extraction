"""Compare the MIDI output of two vgmtrans builds over many AKAO sequences (written for gme-8lo.6.2).

    python tools/vgmtrans_compare.py corpus CONFIG IMAGE DIR     # sequences of every song in an akao/*.yaml
    python tools/vgmtrans_compare.py corpus --files DIR FILE...  # sequences already in files of their own
    python tools/vgmtrans_compare.py export SHELL_EXE DIR OUT    # MIDI for each, one process per sequence
    python tools/vgmtrans_compare.py compare OLD_OUT NEW_OUT     # new, lost and changed songs

SHELL_EXE is vgmtrans-shell: configure vgmtrans with -DENABLE_SHELL=ON and build the target vgmtrans-shell.
377 sequences export in well under a minute. Corpus files hold game data, so keep DIR outside the repository
or in an ignored folder.
"""

import argparse
import contextlib
import io
import json
import re
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PADDING = bytes(0x60)  # vgmtrans rejects a sequence that ends right at the end of the file


def build_corpus(config: str, image: str, out: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'akao'))
    from extractor import SequenceExtractor
    from format_base import SongMetadata

    with contextlib.redirect_stdout(io.StringIO()):
        extractor = SequenceExtractor(config, image)
        songs = [SongMetadata(**song) for song in extractor.config['songs']]
        data = {song.id: extractor.extract_sequence_data(song) for song in songs}
    for song_id, sequence in data.items():
        if sequence[:4] == b'AKAO':
            (out / f'{Path(config).stem}_{song_id:03X}.bin').write_bytes(sequence + PADDING)


def export(exe: str, corpus: Path, out: Path) -> None:
    def run(path: Path):
        midi = out / f'{path.stem}.mid'
        midi.unlink(missing_ok=True)
        # The shell needs LF line ends; CRLF becomes part of the file name
        commands = f'sequence export 0 {midi.resolve().as_posix()}\nexit\n'.encode()
        result = subprocess.run([exe, str(path.resolve())], input=commands, capture_output=True, timeout=50)
        log = (result.stdout + result.stderr).decode('utf-8', 'replace')
        unknown = sorted(set(re.findall(r'Event: (0x\w\w(?:  0x\w\w)?)', log)))
        return path.stem, {'exported': midi.exists(), 'unknown': unknown, 'exit': result.returncode}

    with ThreadPoolExecutor(8) as pool:
        results = dict(pool.map(run, sorted(corpus.glob('*.bin'))))
    (out / 'summary.json').write_text(json.dumps(results, indent=1))
    print(f"{len(results)} sequences, {sum(r['exported'] for r in results.values())} exported")
    print('not exported:', [name for name, r in results.items() if not r['exported']])
    print('bad exit code:', [name for name, r in results.items() if r['exit']])
    print('unknown events:', {name: r['unknown'] for name, r in results.items() if r['unknown']})


def midi_facts(path: Path) -> str:
    """Note count, last note tick, and whether tempo and time signature events are present."""
    data = path.read_bytes()
    pos, notes, end, metas = 14, 0, 0, set()

    def varlen(p: int):
        value = 0
        while True:
            value = value << 7 | data[p] & 127
            p += 1
            if data[p - 1] < 128:
                return value, p

    while pos < len(data):
        p = pos + 8
        pos = p + struct.unpack('>I', data[pos + 4:pos + 8])[0]
        time = status = 0
        while p < pos:
            delta, p = varlen(p)
            time += delta
            if data[p] >= 128:
                status = data[p]
                p += 1
            if status == 0xFF:
                metas.add(data[p])
                length, p = varlen(p + 1)
                p += length
            elif status in (0xF0, 0xF7):
                length, p = varlen(p)
                p += length
            else:
                if status >> 4 == 9 and data[p + 1]:
                    notes += 1
                    end = max(end, time)
                p += 1 if status >> 4 in (12, 13) else 2
    return f"{notes} notes, last at {end}, tempo {'yes' if 0x51 in metas else 'no'}, metre {'yes' if 0x58 in metas else 'no'}"


def compare(old: Path, new: Path) -> None:
    before, after = (json.loads((folder / 'summary.json').read_text()) for folder in (old, new))
    if before.keys() != after.keys():
        sys.exit('The two folders were not exported from the same corpus')
    groups = {'new': [], 'lost': [], 'changed': []}
    for name in before:
        a, b = before[name]['exported'], after[name]['exported']
        if a != b:
            groups['new' if b else 'lost'].append(name)
        elif a and (old / f'{name}.mid').read_bytes() != (new / f'{name}.mid').read_bytes():
            groups['changed'].append(name)
    print(f'{len(before)} sequences:', ', '.join(f'{len(names)} {kind}' for kind, names in groups.items()))
    for kind, names in groups.items():
        for name in names:
            facts = [midi_facts(folder / f'{name}.mid') if (folder / f'{name}.mid').exists() else 'none'
                     for folder in (old, new)]
            print(f'{kind:8}{name}: {facts[0]} -> {facts[1]}')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    sub = commands.add_parser('corpus')
    sub.add_argument('--files', action='store_true', help='arguments are DIR FILE... instead of CONFIG IMAGE DIR')
    sub.add_argument('args', nargs='+')
    sub = commands.add_parser('export')
    sub.add_argument('exe')
    sub.add_argument('corpus', type=Path)
    sub.add_argument('out', type=Path)
    sub = commands.add_parser('compare')
    sub.add_argument('old', type=Path)
    sub.add_argument('new', type=Path)
    options = parser.parse_args()

    if options.command == 'compare':
        compare(options.old, options.new)
    elif options.command == 'export':
        options.out.mkdir(parents=True, exist_ok=True)
        export(options.exe, options.corpus, options.out)
    elif options.files:
        out = Path(options.args[0])
        out.mkdir(parents=True, exist_ok=True)
        for name in options.args[1:]:
            (out / f'{Path(name).stem}.bin').write_bytes(Path(name).read_bytes() + PADDING)
    elif len(options.args) == 3:
        out = Path(options.args[2])
        out.mkdir(parents=True, exist_ok=True)
        build_corpus(options.args[0], options.args[1], out)
    else:
        parser.error('corpus needs CONFIG IMAGE DIR')


if __name__ == '__main__':
    main()
