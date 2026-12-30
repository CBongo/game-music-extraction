"""Check pitch slides in AKAO MIDI files against the slides of the song data (gme-9rr.64).

    cd SCRATCH_FOLDER
    python REPO/tools/akao_slide_check.py REPO/akao/ff7.yaml IMAGE

Extracts all songs into the current folder, reads the MIDI files back, and compares the pitch heard every 7 ticks with the one the
driver's rule gives: a slide goes from the pitch of the moment to its target, also if it interrupts another one. Moments of a slide too
quick for bends are left out. Known differences: slides wider than BEND_RANGE, and voices that have to share a channel.
"""

from bisect import bisect_right
from collections import Counter
from pathlib import Path
import runpy
import sys

AKAO = Path(__file__).resolve().parents[1] / 'akao'
sys.path[:0] = [str(AKAO), str(Path(__file__).resolve().parent)]
import output_generators  # noqa: E402
from midi_slides import BEND_RANGE  # noqa: E402
from score_parts import QUICK_SLIDE  # noqa: E402
from vgmtrans_compare import midi_events  # noqa: E402

voices = []  # Events of each voice of the song before its notes are divided
checked, wrong, examples = Counter(), Counter(), {}


def expected(note, time):
    """Pitch and tolerance at a time, or None during a quick slide."""
    current = target = note['note']
    slides = note.get('slides', [])
    for idx, (after, length, semitones) in enumerate(slides):
        start = note['time'] + after
        limit = note['time'] + slides[idx + 1][0] if idx + 1 < len(slides) else 10 ** 9
        if time < start:
            break
        before, target = current, target + semitones
        if time < limit:
            if time >= start + length + 4:
                return target, .05
            return None if length <= QUICK_SLIDE else (before + (target - before) * min(1, (time - start) / length),
                                                        abs(target - before) * 3 / length + .02)
        current = target if start + length <= limit else before + (target - before) * (limit - start) / length
    return current, .05


def read_track(events):
    """Notes (start, end, key) and bends (time, semitones) of a MIDI track."""
    notes, sounding, bends, bend_range = [], {}, [(0, 0)], 2
    for time, status, data in events:
        kind = status >> 4
        if status == 0xFF or status & 15 == 9:
            continue
        if kind == 9 and data[1]:
            sounding[data[0]] = time
        elif kind in (8, 9) and data[0] in sounding:
            notes.append((sounding.pop(data[0]), time, data[0]))
        elif kind == 11 and data[0] == 6:
            bend_range = data[1]
        elif kind == 14:
            bends.append((time, ((data[1] << 7 | data[0]) - 8192) / 8192 * bend_range))
    return sorted(notes), bends


def check(name, path):
    tracks = {}
    for track, time, status, data in midi_events(path):
        tracks.setdefault(track, []).append((time, status, data))
    played = [tracks[k] for k in sorted(tracks) if any(status >> 4 == 9 for _, status, _ in tracks[k])]
    written = [voice for voice in voices if any(e['type'] == 'note' for e in voice)]
    if len(played) != len(written):
        examples[name] = f'{len(played)} tracks for {len(written)} voices'
        return
    for voice, events in zip(written, played):
        notes, bends = read_track(events)
        for note in voice:
            if note['type'] != 'note' or note['percussion'] or not ('slides' in note or 'glide' in note):
                continue
            begin = note['time'] + max(14, note['glide'][0] + 4 if 'glide' in note else 0)
            for time in range(begin, note['time'] + note['duration'] - 2, 7):
                want = expected(note, time)
                if want is None:
                    continue
                idx = bisect_right(notes, (time, 10 ** 9)) - 1
                while idx >= 0 and notes[idx][1] <= time:
                    idx -= 1
                got = notes[idx][2] + bends[bisect_right(bends, (time, 99)) - 1][1] if idx >= 0 else None
                checked[name] += 1
                if got is None or abs(got - want[0]) > want[1]:
                    wrong[name] += 1
                    wide = any(abs(semitones) > BEND_RANGE for _, _, semitones in note.get('slides', []))
                    examples.setdefault(name, f'beat {time / 96:.2f}: {want[0]:.2f} expected, {got} found{", wide slide" * wide}')


def main():
    split_notes, generate = output_generators.split_notes, output_generators.MidiGenerator.generate

    def keep_voice(events, scale_velocity):
        voices.append(events)
        return split_notes(events, scale_velocity)

    def generate_and_check(self, song, track_data, loop_analysis, path):
        voices.clear()
        generate(self, song, track_data, loop_analysis, path)
        check(path.stem, path)

    output_generators.split_notes = keep_voice
    output_generators.MidiGenerator.generate = generate_and_check
    sys.argv = [str(AKAO / 'extract_akao.py'), *sys.argv[1:]]
    try:
        runpy.run_path(sys.argv[0], run_name='__main__')
    except SystemExit:
        pass
    print(f'{sum(checked.values())} pitches checked in {len(checked)} songs, {sum(wrong.values())} differ')
    for name, text in examples.items():
        print(f'  {name}: {wrong[name]} of {checked[name]}, first at {text}')


if __name__ == '__main__':
    main()
