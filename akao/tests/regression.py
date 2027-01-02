#!/usr/bin/env python3
"""
Regression check for the AKAO extractor.

Extracts sample songs from each game, checks that the MusicXML adds up, and compares
fingerprints with regression_baseline.json. The baseline holds hashes and counts only.
Games whose ROM or disc image is missing are reported as skipped.

Usage: python akao/tests/regression.py [--update] [--keep DIR] [game ...]
Image folders are searched below the repository and in GME_IMAGE_PATH (os.pathsep separated).
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AKAO_DIR = Path(__file__).resolve().parent.parent
REPO = AKAO_DIR.parent
BASELINE = Path(__file__).with_name('regression_baseline.json')

# config -> (image path below an image folder, song ids)
GAMES = {
    'ct': ('snes/ct/chrono.smc', [0x15, 0x2A, 0x32]),
    'ff2': ('snes/ff2/ff2.smc', [0x0D, 0x15]),
    'ff3': ('snes/ff3/f_fan3.fig', [0x06, 0x53]),
    'ff5': ('snes/ff5/ff5e.smc', [0x14, 0x2B]),
    'som': ('snes/som/som1.smc', [0x0D, 0x10]),
    'sd3': ('snes/sd3/seiken3e.smc', [0x0C]),
    'ff7': ('psx/ff7/ff7us-disc1.bin', [0x02, 0x08, 0x37, 0x3E, 0x61]),
    'ff8': ('psx/ff8/FF8_DISC1.BIN', [0x14, 0x1B, 0x43, 0x47, 0x4C]),
    'ff9': ('psx/ff9/ff9_disc1.bin', [0x01, 0x03, 0x0F, 0x2E, 0x53]),
    'chrono_cross': ('psx/cc/CHRONOCROSS1.BIN', [0x14, 0x18, 0x46]),
    'vs': ('psx/vs/SLUS-01040.BIN', [0x15, 0x1D, 0x2F, 0x59]),
    'chocobo_racing': ('PSFs/chocoboracing', [0x0D, 0x1C, 0x1E]),  # A folder of PSF files
    'chocobo_dungeon2': ("PSFs/Chocobo's Mysterious Dungeon 2", [0x33, 0x6F, 0x79]),
    'chocobo_dungeon': ("PSFs/Chocobo's Mysterious Dungeon", [0x11, 0x17, 0x1D]),
    'front_mission3': ('psx/fm3/Front Mission 3.bin', [0x0C, 0x0D, 0x2E]),
}
PLAYERS = {'ct/15', 'ff2/15', 'ff3/06', 'ff3/53', 'som/0D', 'ff7/08'}  # Also extracted with --patch-based-tracks


def check_score(path: Path) -> dict:
    """Check bar arithmetic, ties, tuplets, slurs and hairpins in a MusicXML file.

    Returns:
        Counts of measures, notes (tied notes counted once), and of the kinds of notation
    """
    counts = dict.fromkeys(('measures', 'notes', 'ties', 'rests', 'tuplets', 'repeats', 'slurs', 'accents',
                            'dynamics', 'hairpins'), 0)
    lengths = None
    for part in ET.parse(path).getroot().findall('part'):
        part_lengths = []
        open_ties = {}
        for measure in part.findall('measure'):
            where = f"{path.name} {part.get('id')} measure {measure.get('number')}"
            time = measure.find('attributes/time')
            if time is not None:
                full = 384 * int(time.findtext('beats')) // int(time.findtext('beat-type'))
            totals = {}
            tuplet_sum = 0
            for note in measure.findall('note'):
                if note.find('grace') is not None:
                    counts['graces'] = counts.get('graces', 0) + 1
                    continue
                counts['tremolos'] = counts.get('tremolos', 0) + (note.find('notations/ornaments/tremolo') is not None)
                duration, voice = int(note.findtext('duration')), note.findtext('voice')
                if duration <= 0:
                    raise ValueError(f"{where}: duration {duration}")
                chord = note.find('chord') is not None
                if not chord:
                    totals[voice] = totals.get(voice, 0) + duration
                    if note.find('time-modification') is not None:
                        tuplet_sum += duration
                        counts['tuplets'] += note.find("notations/tuplet[@type='start']") is not None
                if note.find('rest') is not None:
                    counts['rests'] += 1
                    continue
                pitch = (voice, *(e.text for e in note.find('pitch' if note.find('pitch') is not None else 'unpitched')))
                ties = {t.get('type') for t in note.findall('tie')}
                if ('stop' in ties) != bool(open_ties.pop(pitch, False)):
                    raise ValueError(f"{where}: unbalanced tie on {pitch}")
                if 'start' in ties:
                    open_ties[pitch] = True
                    counts['ties'] += 1
                counts['notes'] += 'stop' not in ties
            if len(set(totals.values())) != 1:
                raise ValueError(f"{where}: voices have different lengths {totals}")
            length = next(iter(totals.values()))
            if length > full:
                raise ValueError(f"{where}: {length} ticks in a {full} tick bar")
            if tuplet_sum % 8:
                raise ValueError(f"{where}: incomplete tuplet")
            part_lengths.append(length)
        if open_ties:
            raise ValueError(f"{path.name} {part.get('id')}: tie never ends")
        for path_, kind in (('measure/note/notations/slur', 'slurs'), ('measure/direction/direction-type/wedge', 'hairpins')):
            open_marks = set()
            for mark in part.findall(path_):
                number, stop = mark.get('number'), mark.get('type') == 'stop'
                if stop != (number in open_marks):
                    raise ValueError(f"{path.name} {part.get('id')}: unbalanced {kind}")
                open_marks ^= {number}
                counts[kind] += stop
            if open_marks:
                raise ValueError(f"{path.name} {part.get('id')}: {kind} never end")
        counts['accents'] += len(part.findall('measure/note/notations/articulations/accent'))
        counts['dynamics'] += len(part.findall('measure/direction/direction-type/dynamics'))
        if lengths not in (None, part_lengths):
            raise ValueError(f"{path.name} {part.get('id')}: bars differ from the first part")
        repeats = [r.get('direction') for r in part.findall('measure/barline/repeat')]
        if repeats not in ([], ['forward', 'backward']):
            raise ValueError(f"{path.name} {part.get('id')}: unbalanced repeats {repeats}")
        counts['repeats'] = len(repeats) // 2
        lengths = part_lengths
        counts['measures'] = len(part_lengths)
    return counts


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()[:16]


def run_song(game: str, image: Path, song: int, out_dir: Path, *options: str) -> dict:
    """Extract one song and return its fingerprints and score counts."""
    out_dir.mkdir(parents=True)
    result = subprocess.run(
        [sys.executable, str(AKAO_DIR / 'extract_akao.py'), str(AKAO_DIR / f'{game}.yaml'), str(image),
         '--song', hex(song), *options], cwd=out_dir, capture_output=True, text=True, timeout=300)
    log = result.stdout + result.stderr
    problems = [line for line in log.splitlines() if 'ERROR' in line or 'WARNING' in line]
    if result.returncode or 'ERROR' in log or 'OK: Generated' not in log:
        raise RuntimeError('\n'.join(problems) or log[-500:])

    entry = {'warnings': problems}
    for folder, suffix in (('txt', 'txt'), ('txt', 'ir'), ('mid', 'mid'), ('xml', 'musicxml')):
        files = sorted((out_dir / folder).glob(f'*.{suffix}'))
        entry[suffix] = [fingerprint(f) for f in files]
    entry['score'] = [check_score(f) for f in sorted((out_dir / 'xml').glob('*.musicxml'))]
    return entry


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--update', action='store_true', help='save the results as the new baseline')
    parser.add_argument('--keep', type=Path, help='keep the extracted files in this new directory')
    parser.add_argument('games', nargs='*', metavar='game', help=f"any of: {', '.join(GAMES)}")
    args = parser.parse_args()
    if unknown := set(args.games) - set(GAMES):
        parser.error(f"unknown game: {', '.join(sorted(unknown))}")

    folders = [REPO, *(Path(p) for p in os.environ.get('GME_IMAGE_PATH', '').split(os.pathsep) if p)]
    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    failed = skipped = 0

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        root = args.keep or Path(tmp)
        jobs = {}
        for game in args.games or GAMES:
            path, songs = GAMES[game]
            image = next((f / path for f in folders if (f / path).exists()), None)
            for song in songs:
                name = f'{game}/{song:02X}'
                if image is None:
                    print(f'SKIP  {name}: {path} not found')
                    skipped += 1
                else:
                    jobs[name] = pool.submit(run_song, game, image, song, root / name)
                    if name in PLAYERS:
                        jobs[f'{name}/players'] = pool.submit(run_song, game, image, song, root / f'{name}-players',
                                                              '--patch-based-tracks')

        for name, job in jobs.items():
            try:
                entry = job.result()
            except Exception as e:
                print(f'FAIL  {name}: {e}')
                failed += 1
                continue
            old = baseline.get(name)
            if args.update:
                baseline[name] = entry
            changed = [key for key in entry if old and entry[key] != old.get(key)]
            status = 'NEW ' if old is None else 'DIFF' if changed else 'ok  '
            print(f"{status}  {name}: {', '.join(changed) or entry['score']}")
            for key in ('score', 'warnings'):
                if key in changed:
                    print(f'        {key}: {old.get(key)} -> {entry[key]}')
            failed += status != 'ok  ' and not args.update

    if args.update:
        BASELINE.write_text(json.dumps(baseline, indent=1, sort_keys=True) + '\n')
    print(f'{len(jobs)} run, {failed} failed or changed, {skipped} skipped')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
