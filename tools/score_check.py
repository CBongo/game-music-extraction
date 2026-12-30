#!/usr/bin/env python3
"""Check many scores at once and rank them by signs of bad notation (gme-9rr.59).

    python tools/score_check.py ff8/xml ct/xml --schema path/to/musicxml.xsd

Every MusicXML file in the folders gets the bar arithmetic of akao/tests/regression.py and, with --schema, a validation by
xmllint. The schema (musicxml.xsd, xlink.xsd, xml.xsd) is in https://github.com/w3c/musicxml/tree/v4.0/schema; change the
addresses at the top of musicxml.xsd to plain file names, or xmllint fetches them each time.

The signs don't prove anything: they say which scores to look at first. --csv writes them for all songs, to compare two runs.
"""

import argparse
import csv
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'akao' / 'tests'))
from regression import check_score  # noqa: E402

STEPS = 'CDEFGAB'
BOTTOM_LINE = {'G': 30, 'F': 18, 'C': 24}  # E4, G2, F3 in steps from C0, on the usual lines
MANY_LINES = 3  # More ledger lines than this are hard to read
SIGNS = {
    'odd_bars': 'bars in another metre than most, in % of bars',
    'tuplets': 'notes in tuplets, in % of notes (many: 6/8, 9/8 or 12/8?)',
    'ties': 'ties per 100 notes (many: beat shifted, or lengths not clean?)',
    'tiny': '32nds and shorter, in % of notes (many: half the tempo?)',
    'ledger': f'notes with more than {MANY_LINES} ledger lines, in % (octave or clef?)',
    'accidentals': 'accidentals per 100 notes (key?)',
    'voices': 'bars with 3 or more voices on a staff, in % of bars that have notes',
    'rests': 'short rests per 100 notes (staccato, or lengths not clean?)',
}


def measure_song(path: Path) -> dict:
    """The signs of one score, and its error if the bars, ties or tuplets don't add up."""
    result = {'file': path, 'error': ''}
    try:
        check_score(path)
    except (ValueError, ET.ParseError) as error:
        result['error'] = str(error)
    total = Counter()
    metres = Counter()
    for number, part in enumerate(ET.parse(path).getroot().findall('part')):
        clefs = {}
        key = {}
        length = 0
        for index, bar in enumerate(part.findall('measure')):
            used = {}
            shown = {}
            for item in bar:
                if item.tag == 'attributes':
                    time = item.find('time')
                    if time is not None:
                        length = 384 * int(time.findtext('beats')) // int(time.findtext('beat-type'))
                    for clef in item.findall('clef'):
                        sign = clef.findtext('sign')
                        clefs[clef.get('number', '1')] = (
                            BOTTOM_LINE[sign] + 7 * int(clef.findtext('clef-octave-change', '0')) if sign in BOTTOM_LINE else None)
                    fifths = item.findtext('key/fifths')
                    if fifths is not None:
                        count = int(fifths)
                        key = dict.fromkeys('FCGDAEB'[:count] if count > 0 else 'BEADGCF'[:-count], 1 if count > 0 else -1)
                if item.tag != 'note' or item.find('grace') is not None:
                    continue
                kind = item.findtext('type')
                if item.find('rest') is not None:
                    total['rests'] += kind in ('16th', '32nd', '64th', '128th')
                    continue
                staff = item.findtext('staff', '1')
                used.setdefault(staff, set()).add(item.findtext('voice'))
                if item.find("tie[@type='start']") is not None:
                    total['ties'] += 1
                if item.find("tie[@type='stop']") is not None:
                    continue
                total['notes'] += 1
                total['tuplets'] += item.find('time-modification') is not None
                total['tiny'] += kind in ('32nd', '64th', '128th')
                pitch = item.find('pitch')
                if pitch is None:
                    continue
                total['pitched'] += 1
                step, octave = pitch.findtext('step'), int(pitch.findtext('octave'))
                alter = int(pitch.findtext('alter', '0'))
                if shown.get((staff, step, octave), key.get(step, 0)) != alter:
                    total['accidentals'] += 1
                    shown[staff, step, octave] = alter
                bottom = clefs.get(staff)
                if bottom is not None:
                    line = octave * 7 + STEPS.index(step) - bottom
                    total['ledger'] += max(-line, line - 8) // 2 > MANY_LINES
            for voices in used.values():
                total['staff_bars'] += 1
                total['voices'] += len(voices) > 2
            if number == 0 and index:  # The first bar can be a pickup
                metres[length] += 1
    bars = sum(metres.values())
    result['bars'], result['notes'] = bars, total['notes']
    result['odd_bars'] = 100 * (1 - max(metres.values()) / bars) if bars else 0
    for sign in ('ties', 'tuplets', 'tiny', 'rests'):
        result[sign] = 100 * total[sign] / max(total['notes'], 1)
    for sign in ('ledger', 'accidentals'):
        result[sign] = 100 * total[sign] / max(total['pitched'], 1)
    result['voices'] = 100 * total['voices'] / max(total['staff_bars'], 1)
    return result


def validate(job: tuple) -> Counter:
    """Schema errors of some files, without the names and places."""
    schema, files, xmllint = job
    run = subprocess.run([xmllint, '--nonet', '--noout', '--schema', schema, *map(str, files)],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    errors = Counter()
    for line in run.stderr.splitlines():
        found = re.search(r'([^/\\]+):\d+: (element .*)', line)
        if found:
            errors[found[2], found[1]] += 1
        elif not line.endswith((' validates', ' fails to validate')):
            errors[line, ''] += 1
    if run.returncode and not errors:
        errors[f"xmllint ended with {run.returncode}", ''] += 1
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('folders', nargs='+', type=Path)
    parser.add_argument('--schema', type=Path, help="musicxml.xsd")
    parser.add_argument('--xmllint', default='xmllint')
    parser.add_argument('--top', type=int, default=12, help="songs to list per sign")
    parser.add_argument('--notes', type=int, default=50, help="list only songs with at least this many, not sound effects")
    parser.add_argument('--csv', type=Path, help="write all numbers here")
    parser.add_argument('--jobs', type=int, default=8)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')

    files = sorted(file for folder in args.folders for file in folder.glob('*.musicxml'))
    if not files:
        parser.error("no scores found")
    with ProcessPoolExecutor(args.jobs) as pool:
        batches = [(str(args.schema), files[i:i + 20], args.xmllint) for i in range(0, len(files), 20)] if args.schema else []
        validation = pool.map(validate, batches)
        songs = list(pool.map(measure_song, files, chunksize=4))
        invalid = sum(validation, Counter())

    def name(song: dict) -> str:
        return f"{song['file'].parent.parent.name}/{song['file'].stem}"

    broken = [song for song in songs if song['error']]
    print(f"{len(songs)} scores, {len(broken)} with wrong bars, ties or tuplets")
    for song in broken:
        print(f"  {name(song)}: {song['error']}")
    if args.schema:
        kinds, places = Counter(), {}
        for (message, file), count in invalid.items():
            kinds[message] += count
            places.setdefault(message, set()).add(file)
        print(f"{sum(kinds.values())} schema errors, {len(kinds)} kinds")
        for message, count in kinds.most_common(20):
            print(f"  {count} in {len(places[message])} files, such as {min(places[message])}: {message}")

    # Each sign counts in proportion to the value that 1 song in 10 exceeds
    usual = {sign: max(sorted(song[sign] for song in songs)[len(songs) * 9 // 10], 1) for sign in SIGNS}
    for song in songs:
        song['total'] = sum(min(song[sign] / usual[sign], 3) for sign in SIGNS)
    for sign, meaning in {**SIGNS, 'total': 'all signs together'}.items():
        ranked = sorted(songs, key=lambda song: -song[sign] * (song['notes'] >= args.notes))[:args.top * (2 if sign == 'total' else 1)]
        print(f"\n{sign}: {meaning}" + (f"; 1 in 10 songs has over {usual[sign]:.0f}" if sign in usual else ''))
        for song in [song for song in ranked if song[sign] > 0 and song['notes'] >= args.notes]:
            print(f"  {song[sign]:6.1f}  {name(song)} ({song['notes']} notes)")
    if args.csv:
        with args.csv.open('w', newline='', encoding='utf-8') as out:
            writer = csv.writer(out)
            columns = ['bars', 'notes', *SIGNS, 'total']
            writer.writerow(['song', *columns])
            writer.writerows([name(song), *(round(song[column], 1) for column in columns)] for song in songs)
    return 1 if broken or invalid else 0


if __name__ == '__main__':
    sys.exit(main())
