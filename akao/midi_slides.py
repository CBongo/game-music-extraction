"""
Pitch slides in MIDI files (gme-9rr.64).

A quick slide inside a held note becomes a note of its own, as in the scores. Any other is written with pitch bends, up to
BEND_RANGE, which many synthesizers don't exceed. A bend moves the whole channel, so where another note of the track sounds, there is a
new note at the end of the slide instead.
"""

from bisect import bisect_left
from typing import Dict, List, Optional

from score_parts import QUICK_SLIDE, SHORTEST

BEND_RANGE = 24  # Semitones
STEP = 2  # Ticks between bends


def split_notes(events: List[Dict], scale_velocity: bool) -> List[Dict]:
    """Divide the notes of a voice at their slides.

    Args:
        events: Pass 2 events
        scale_velocity: Give the pieces of a note velocities that follow its level

    Returns:
        New events. The notes have 'bends': (time, length, semitones from the note before, after)
    """
    result: List[Dict] = []
    for event in events:
        if event['type'] == 'note':
            result.extend(_split_note(event, scale_velocity))
        else:
            result.append(event)
    return result


def _split_note(event: Dict, scale_velocity: bool) -> List[Dict]:
    """The notes and bends for one note. A slide goes from the pitch of the moment to its target, also if it interrupts another."""
    note = {**event, 'bends': []}
    if 'glide' in event and abs(event['glide'][1]) <= BEND_RANGE:
        length, semitones = event['glide']
        note['bends'].append((event['time'], length, -semitones, 0))
    pieces = [note]
    end, written_end = event['time'] + event['duration'], event['time'] + event['written_duration']
    slides = event.get('slides', ())
    pitch: float = event['note']
    target = event['note']
    for idx, (after, length, semitones) in enumerate(slides):
        start = event['time'] + after
        limit = min(end, event['time'] + slides[idx + 1][0]) if idx + 1 < len(slides) else end
        if start >= limit:
            target += semitones
            continue
        before, target = pitch, target + semitones
        pitch = target if start + length <= limit else before + (target - before) * (limit - start) / length
        settled = length <= QUICK_SLIDE and limit - start - length >= SHORTEST
        if settled and start - note['time'] < SHORTEST and all(abs(target - note['note'] - bend) <= BEND_RANGE
                                                              for *_, first, last in note['bends'] for bend in (first, last)):
            # The note begins with the slide, so it is the one the slide goes to
            shift = target - note['note']
            note['bends'] = [(time, ticks, first - shift, last - shift) for time, ticks, first, last in note['bends']]
            if start > note['time'] and not note['bends']:
                note['bends'].append((note['time'], 0, -shift, -shift))
            note['note'] = target
        elif settled or abs(target - note['note']) > BEND_RANGE:
            # A slide too wide for bends is a jump at its end
            cut = start if settled or abs(before - target) <= BEND_RANGE else min(start + length, limit)
            if cut >= end:
                continue
            note = {**event, 'time': cut, 'note': target, 'bends': []}
            pieces.append(note)
            if settled or cut > start:
                continue
        if start + length > note['time'] and abs(before - note['note']) <= BEND_RANGE:
            note['bends'].append((start, length, before - note['note'], target - note['note']))

    for piece, following in zip(pieces, [*pieces[1:], None]):
        if len(pieces) > 1:
            stop = following['time'] if following else end
            piece['duration'] = stop - piece['time']
            piece['written_duration'] = (following['time'] if following else written_end) - piece['time']
            piece['slurred'] = event['slurred'] or following is not None
            first, last = event['levels']
            piece['levels'] = tuple(round(first + (last - first) * (time - event['time']) / max(1, event['written_duration']))
                                    for time in (piece['time'], stop))
            if scale_velocity and max(first, last):
                piece['velocity'] = max(1, round(event['velocity'] * max(piece['levels']) / max(first, last)))
    return pieces


def unbend_chords(tracks: List[Dict]) -> None:
    """Replace the bends of notes that sound together with others of their channel by new notes."""
    notes: Dict[int, List[Dict]] = {}
    for track in tracks:
        notes.setdefault(track['channel'], []).extend(
            event for event in track['events'] if event['type'] == 'note' and event['duration'] > 0 and not event['percussion'])
    for track in tracks:
        track['events'] = _unbend(track['events'], notes[track['channel']])


def _unbend(events: List[Dict], notes: List[Dict]) -> List[Dict]:
    result: List[Dict] = []
    for event in events:
        if event['type'] != 'note' or not event.get('bends') or not any(
                other is not event and other['time'] < event['time'] + event['duration'] and event['time'] < other['time'] + other['duration']
                for other in notes):
            result.append(event)
            continue
        stop, written = event['time'] + event['duration'], event['time'] + event['written_duration']
        turns = [(event['time'], 0)] + [(time + length, after) for time, length, _, after in event['bends']
                                       if after and time + length < min([stop, *(other for other, *_ in event['bends'] if other > time)])]
        for (start, semitones), (following, _) in zip(turns, [*turns[1:], (stop, 0)]):
            result.append({**event, 'time': start, 'note': event['note'] + semitones, 'duration': following - start,
                           'written_duration': (written if following == stop else following) - start, 'bends': []})
    return sorted(result, key=lambda event: event['time'])


def write_bends(tracks: List[Dict]) -> None:
    """Add the events of the bends to the tracks, which have their channels."""
    starts: Dict[int, List[int]] = {}
    for track in tracks:
        starts.setdefault(track['channel'], []).extend(e['time'] for e in track['events'] if e['type'] == 'note' and not e['percussion'])
    for times in starts.values():
        times.sort()
    for track in tracks:
        added: List[Dict] = []
        for event in track['events']:
            if event['type'] != 'note' or not event.get('bends'):
                continue
            if not added:
                added.append({'type': 'bend_range', 'time': event['time'], 'semitones': BEND_RANGE})
            value: Optional[float] = None
            stop = event['time'] + event['duration']
            for idx, (start, length, before, after) in enumerate(event['bends']):
                limit = min(stop, event['bends'][idx + 1][0]) if idx + 1 < len(event['bends']) else stop
                for time in range(start, min(start + length, limit), STEP):
                    bend = before + (after - before) * (time - start) / length
                    if bend != value:
                        added.append({'type': 'pitch_bend', 'time': time, 'semitones': bend})
                        value = bend
                if start + length < limit and value != after:
                    added.append({'type': 'pitch_bend', 'time': start + length, 'semitones': after})
                    value = after
            times = starts[track['channel']]
            following = bisect_left(times, stop)
            if value and following < len(times):
                # Not earlier, because the note may still ring
                added.append({'type': 'pitch_bend', 'time': times[following], 'semitones': 0})
        if added:
            # Those of a note come before it, and the return to 0 before the bends of the next one
            track['events'] = sorted([*added, *track['events']], key=lambda event: event['time'])
