"""
MusicXML score generation for AKAO music sequences.

Turns Pass 2 events into readable notation: notes are snapped to a rhythmic grid,
split at barlines and beats with ties, and gaps are written as rests. Clefs and key
signatures are estimates from the notes, not facts from the song data.
"""

import sys
import xml.etree.ElementTree as ET
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import groupby
from pathlib import Path
from statistics import median_low
from typing import Callable, Container, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from chords import Beat, Chord, estimate_chords
from format_base import GM_DRUMS, GM_INSTRUMENTS, NOISE, NOISE_NOTE, instrument_name, merge_tempos
from output_generators import time_signatures
from score_parts import LEDGER_READERS, MEASURED_TREMOLO, QUARTER, SHIFT, Mark, Part, ScoreNote, Span, arrange_parts, choose_clefs, find_graces, link_slides, mark_echo, mark_instruments, mark_ringing, mark_strums, merge_tremolos, merge_trills, split_slides, two_voices

# Plain note values in ticks, and the same values inside a 3:2 tuplet
TYPES = {384: 'whole', 192: 'half', 96: 'quarter', 48: 'eighth', 24: '16th', 12: '32nd', 6: '64th', 3: '128th'}
FLAGS = {'eighth': 1, '16th': 2}
STRAIGHT = {ticks: (name, 0) for ticks, name in TYPES.items()}
STRAIGHT.update({ticks * 3 // 2: (name, 1) for ticks, name in TYPES.items() if ticks > 3})
TRIPLET = {ticks * 2 // 3: value for ticks, value in STRAIGHT.items() if ticks % 3 == 0 and ticks >= 6}

# Major scale position of each pitch class on the line of fifths (C = 0)
STEPS = 'FCGDAEB'

KEYS = range(-5, 7)  # Numbers of sharps to choose from
KEY_CHANGE = 2.0  # A change of key must save this much, in bars of nothing but accidentals
KEY_CHANGE_ODD = 0.25  # And this much more if it doesn't come 4, 8, ... bars after the start of the loop
KEY_BARS = 8  # A key lasts at least this long
KEYS_WORTH = 0.85  # All changes of a song together must leave no more than this part of its accidentals
NO_KEY = 0.2  # Without a key signature if more of the notes than this would need accidentals in every key
COMPOUND = 0.92  # A song in 4/4 and the like becomes 12/8 if this part of the divided beats are triplets
SWING = 0.9  # But if this part of those are just long-short, it is swing
SWUNG = QUARTER * 2 // 3  # Ticks from the beat to the short note of a pair
COMPOUND_BEATS = 24  # Divided beats needed to judge
HIGH_NOTE = 91  # From here on, notes have more than three ledger lines above the treble clef
HIGH_PART = 0.25  # A treble clef with an 8 above needs this part of the notes to be high
GRACE_SLUR = '4'  # Number of the slurs of grace notes. The voices have 1 to 3 and, on two staves, 5 and 6
COUNT_EIGHTHS = 45  # In 6/8 and the like, slower dotted quarters than this are counted in eighths
MOST_TAILS = 8  # Notes of an echo that may ring from the end of a loop into its first bar, and are left out there
TEMPO_STEP = 192  # Tempo changes in one direction, at most this far apart, are a ritardando or accelerando
TEMPO_HOLD = 192  # The tempo at its end is written if it lasts longer than this
SAME_TEMPO = 0.02  # Tempos this close are the same one again, "a tempo"
SMALL_CHANGE = 0.05  # A smaller change gets just the new tempo
POCO, MOLTO = 0.1, 0.35  # Changes smaller and larger than these are "poco" and "molto"
TEMPO_SWINGS = 4  # From this many in a row that alternate at regular distances, the third and later ones are "simile"
NEW_BEAT = 4  # Bars. A change to or from 6/8 and the like that lasts this long gets a tempo mark
STACCATO_RUN = 3  # Fewer short notes in a row are written as they are

# Levels are counted in dynamic marks from f, and each is this part of the game's forte_level
DYNAMICS = {-5: 'ppp', -4: 'pp', -3: 'p', -2: 'mp', -1: 'mf', 0: 'f', 1: 'ff'}
DYNAMIC_STEP = 0.16
MARK_COST = 5  # A new mark is written if notes are otherwise this far off, in marks x quarter notes
ACCENT = 1.3  # Marks above the usual level under the same dynamic
SWELL = 1.5  # Marks that a held note must rise or fall to get a hairpin of its own
SWELL_SIGNS, SWELL_RUN = 2, 4  # Of this many equal swells in a row, the first ones have hairpins, and a text says that it goes on
ACCENT_RUN = 3  # More accents in a row are a louder passage
LONG_SLUR = QUARTER * 16  # Longer ones are a setting of the voice rather than a phrase

# GM drum note -> (display step, display octave, x notehead)
DRUM_DISPLAY = {
    35: ('F', 4, False), 36: ('F', 4, False), 37: ('C', 5, True), 38: ('C', 5, False), 40: ('C', 5, False),
    41: ('A', 4, False), 43: ('A', 4, False), 45: ('B', 4, False), 47: ('B', 4, False),
    48: ('D', 5, False), 50: ('E', 5, False), 42: ('G', 5, True), 44: ('D', 4, True), 46: ('G', 5, True),
    60: ('E', 5, False), 61: ('D', 5, False), 62: ('D', 5, False), 63: ('D', 5, False), 64: ('B', 4, False), 76: ('E', 5, True), 77: ('D', 5, True),
    49: ('A', 5, True), 57: ('A', 5, True), 51: ('F', 5, True), 59: ('F', 5, True), 53: ('F', 5, True),
}


@dataclass
class Measure:
    """One bar: its position, length and the metre in force."""
    start: int
    length: int
    beats: int
    beat_type: int
    new_metre: bool
    repeat_start: bool = False
    repeat_end: bool = False
    pickup: bool = False
    cell: int = 0  # Unit that is either straight or a triplet
    group: int = 0  # Beamed beat; short notes don't cross it
    key: Optional[int] = None  # Number of sharps, negative for flats
    flat_sixth: bool = False  # See has_flat_sixth()
    new_key: bool = False

    def __post_init__(self):
        self.cell = QUARTER if self.beat_type <= 4 else QUARTER * 4 // self.beat_type
        self.group = self.cell
        if self.beat_type >= 8:
            self.group *= 3 if self.beats % 3 == 0 else 2

    @property
    def compound(self) -> bool:
        return self.beat_type == 8 and self.beats % 3 == 0


def build_measures(signatures: List[Tuple[int, int, int]], end: int, pickup: bool = False) -> List[Measure]:
    """Lay out bars from time signature events.

    Args:
        signatures: (time, beats, beat type) from all voices, in any order
        end: Time the last note ends
        pickup: The first bar is a pickup, written in the metre of the second

    Returns:
        Measures covering the song; a bar is cut short where a new metre starts inside it
    """
    # Voices repeat the same signatures, sometimes delayed by a tick or two
    votes: Dict[int, Counter] = defaultdict(Counter)
    for time, beats, beat_type in signatures:
        votes[round(time / 12) * 12][(beats, beat_type)] += 1
    changes = [(t, votes[t].most_common(1)[0][0]) for t in sorted(votes)]

    measures: List[Measure] = []
    metre = (4, 4)
    if changes and changes[0][0] == 0:
        metre = changes.pop(0)[1]
    time, is_new = 0, True
    while time < end or not measures:
        while changes and changes[0][0] <= time:
            new = changes.pop(0)[1]
            is_new = is_new or new != metre
            metre = new
        length = metre[0] * QUARTER * 4 // metre[1]
        if changes and changes[0][0] < time + length and changes[0][1] != metre:
            length = changes[0][0] - time
        measures.append(Measure(time, length, metre[0], metre[1], is_new))
        time += length
        is_new = False
    if pickup and len(measures) > 1:
        second = measures[1]
        measures[0] = replace(measures[0], beats=second.beats, beat_type=second.beat_type, pickup=True)
        second.new_metre = False
    return measures


def find_repeat(parts: List[Part], measures: List[Measure], intro: int, loop: int,
                voice_loops: List[Tuple[int, int]]) -> Optional[Tuple[int, int]]:
    """Find where the song loop can be written with repeat barlines.

    Compares the two loops that were played, so it only succeeds if all voices repeat together.

    Args:
        parts: Parts with unquantized notes covering the intro and two loops
        measures: Bars covering the same time
        intro: Intro time of the longest voice
        loop: Loop time of the longest voice
        voice_loops: (intro, loop) time of every looping voice that has notes

    Returns:
        (start, end) of the repeated section, or None. The start is a barline; the end
        is not when the metre is unknown, which leaves the last bar short.
    """
    if loop < QUARTER * 4 or any(loop % length for _, length in voice_loops):
        return None

    # Find where both loops become the same. Playback stops after the second one, which
    # cuts notes held into the next loop, so ignore how long those last.
    stop = intro + loop
    earliest = min((start for start, _ in voice_loops), default=intro)  # Echoes may begin their loop a little later
    missing, tails = [], []  # Starts of notes that only the first or only the second pass has
    for part in parts:
        first = {(start, min(end, stop), pitch) for start, end, pitch, *_ in part.notes if start < stop}
        second = {(start - loop, min(end - loop, stop), pitch) for start, end, pitch, *_ in part.notes if start >= loop}
        missing += [note[0] for note in first - second]
        tails += [note[0] for note in second - first]
    begin = max([earliest - SHIFT, *(time + 1 for time in missing + tails)])
    if begin > intro + loop // 2:
        return None

    def held(time: int) -> Set[Tuple[int, int, int]]:
        """Notes sounding across a time, relative to it."""
        return {(idx, end - time, pitch) for idx, part in enumerate(parts)
                for start, end, pitch, *_ in part.notes if start < time - SHIFT and end > time + SHIFT}

    def loses_only_tails(measure: Measure) -> bool:
        """Whether the loop begins here and the passes differ from this bar on only by what rings into it: held notes, or the last ones of an echo."""
        after, before = ([time - measure.start for time in times if time >= measure.start - SHIFT] for times in (tails, missing))
        return (measure.start >= intro - QUARTER and not held(measure.start) and len(after) + len(before) <= MOST_TAILS and max(after, default=0) < measure.length
                and max(before, default=0) < measure.length // 2)

    bars = [m for m in measures if earliest - SHIFT <= m.start < stop]
    start = next((m.start for m in bars if loses_only_tails(m) or m.start >= begin and held(m.start) == held(m.start + loop)), None)
    if start is None:
        return None
    length = round(loop / 48) * 48
    if abs(length - loop) > SHIFT:
        length = round(loop / 12) * 12
    return start, start + length


def choose_grid(points: List[int], cell: int, fixed: Sequence[int] = ()) -> Tuple[int, bool, int]:
    """Pick the simplest grid that fits the note boundaries inside one cell.

    Args:
        points: Offsets within the cell
        cell: Cell length in ticks
        fixed: Offsets that must stay where they are, if any grid allows it

    Returns:
        Tuple of (grid step in ticks, True if it is a triplet grid, shift of the
        notes against the grid)
    """
    grids = [(1, 0), (2, 0), (3, 1), (4, 1), (6, 3), (8, 3), (12, 6), (16, 12)]
    if cell not in (24, 48, 96):  # Remainder of a bar cut short by a new metre
        grids = [(cell // 12, 3), (cell // 6, 12)] if cell >= 12 else [(1, 0)]

    best = None
    for divisor, penalty in grids:
        step = cell // divisor
        if step < min(6, cell) or step not in STRAIGHT and any(p % 32 and p % 48 for p in fixed):  # Inside a triplet
            continue
        for shift in range(-SHIFT, SHIFT + 1):
            if any(round((p - shift) / step) * step != p for p in fixed):
                continue
            errors = (abs(p - shift - round((p - shift) / step) * step) for p in points)
            cost = penalty + abs(shift) / 2 + sum(errors)
            if best is None or cost < best[0]:
                best = (cost, step, step not in STRAIGHT, shift)
    if best is None:
        return choose_grid(points, cell)
    return best[1:]


def judge_feel(parts: List[Part], measures: List[Measure]) -> str:
    """How the beats of a song in 4/4 and the like are divided nearly everywhere.

    Returns:
        'compound' (in three), 'swing' (in long-short pairs) or 'straight' (anything else)
    """
    starts = [measure.start for measure in measures]
    kinds: Counter = Counter()
    for part in parts:
        cells: Dict[int, List[int]] = defaultdict(list)
        for start in {span.start for span in part.notes}:
            measure = measures[max(0, bisect_right(starts, start) - 1)]
            offset = (start - measure.start) % QUARTER
            if measure.cell == QUARTER and start - offset + QUARTER <= measure.start + measure.length:
                cells[start - offset].append(offset)
        for points in cells.values():
            step, triplet, shift = choose_grid(points, QUARTER)
            onsets = {round((point - shift) / step) * step for point in points} - {0, QUARTER}
            if onsets:
                kinds['straight' if not triplet else 'swing' if onsets == {64} else 'triplet'] += 1
    divided = sum(kinds.values())
    threes = divided - kinds['straight']
    if divided < COMPOUND_BEATS or threes < COMPOUND * divided:
        return 'straight'
    if kinds['swing'] >= SWING * threes:
        return 'swing'
    # Nobody wants to read 18/8
    return 'straight' if any(measure.beat_type == 4 and measure.beats > 4 for measure in measures) else 'compound'


def quantize(part: Part, measures: List[Measure], compound: bool = False) -> int:
    """Snap a part's notes to the grid and group them into voices.

    Args:
        compound: Whether make_compound() follows, after which triplets are plain notes

    Returns:
        Number of notes too short to notate
    """
    cells: Dict[int, List[int]] = {}
    fixed: Dict[int, List[int]] = defaultdict(list)  # Starts and ends of tremolos
    lengths: Dict[int, int] = {}
    starts: List[int] = []
    for measure in measures:
        for start in range(measure.start, measure.start + measure.length, measure.cell):
            lengths[start] = min(measure.cell, measure.start + measure.length - start)
            cells[start] = []
            starts.append(start)
    final = measures[-1].start + measures[-1].length

    def cell_of(time: int) -> int:
        return starts[bisect_right(starts, time) - 1]

    onsets = sorted(span.start for span in part.notes)

    def rings(start: int, end: int) -> bool:
        """Whether a note sounds into a later one, which may cut it."""
        following = bisect_right(onsets, start + SHIFT)
        return bool(part.ring) and following < len(onsets) and onsets[following] < end - SHIFT

    for span in part.notes:
        start, end, tremolo = span.start, span.end, span.tremolo
        # The end of a ringing note or drum says nothing about the rhythm
        for time in (start,) if not tremolo and (part.percussion or rings(start, end)) else (start, end):
            if time < final:
                cells[cell_of(time)].append(time - cell_of(time))
                if tremolo:
                    fixed[cell_of(time)].append(time - cell_of(time))
    grids = {start: choose_grid(points, lengths[start], fixed[start]) for start, points in cells.items()}

    def snap(time: int) -> int:
        if time >= final:
            return final
        start = cell_of(time)
        step, _, shift = grids[start]
        return start + max(0, int((time - start - shift) / step + 0.5) * step)

    chords: Dict[Tuple[int, ...], List[Span]] = defaultdict(list)  # (start, end, tremolo[, line]) -> notes
    dropped = 0
    if part.percussion:
        # One voice: a drum lasts to the next hit or beat, however long the game holds it. A roll with hits against it needs a second one
        hits = sorted({snap(span.start) for span in part.notes} | {snap(span.end) for span in part.notes if span.tremolo} | {final})
        for span in part.notes:
            first = snap(span.start)
            if first < final:
                cell = cell_of(first)
                last = snap(span.end) if span.tremolo else min(hits[bisect_right(hits, first)], cell + lengths[cell])
                chords[(first, last, span.tremolo)].append(span)
    for span in [] if part.percussion else part.notes:
        first, last = snap(span.start), snap(span.end)
        if first == final:
            continue  # Early first note of the next loop, already written at the repeat
        if last <= first and rings(span.start, span.end):
            last = first + grids[cell_of(first)][0]  # Strummed: the next note is in the same chord
        if last <= first:
            dropped += 1
            continue
        chords[(first, last, span.tremolo, span.voice) if part.ring else (first, last, span.tremolo)].append(span)

    notes: List[ScoreNote] = []
    for (start, end, tremolo, *line), spans in sorted(chords.items()):
        note = ScoreNote(start, end, sorted({span.pitch for span in spans}),
                         (max(span.levels[0] for span in spans), max(span.levels[1] for span in spans)),
                         any(span.slurred for span in spans), all(span.staccato for span in spans), line=line[0] if line else 0,
                         strum=next((span.strum for span in spans if span.strum), ''),
                         echoed=any(span.echoed for span in spans),
                         slide=next((span.slide for span in spans if span.slide), 0),
                         approach=next((span.approach for span in spans if span.approach), 0),
                         change=merge_changes(spans), tremolo=tremolo, fermata=any(span.fermata for span in spans),
                         pedal=max(span.pedal for span in spans),
                         graces=[sorted(set(chord)) for chord in zip(*(span.graces for span in spans if span.graces))],
                         instrument=(spans[0].program, spans[0].instrument, spans[0].named))
        dropped += len(spans) - len(note.pitches)
        notes.append(note)
    if part.ring:
        part.voices = two_voices(notes, [measure.start for measure in measures])
        dropped += len(notes) - sum(len(note.pitches) for voice in part.voices for note in voice)
        notes = []
        for voice in part.voices:
            for note, following in zip(voice, [*(other.start for other in voice[1:]), final]):
                note.end = max(note.end, min(note.pedal, following))
    for note in notes:
        for voice in part.voices:
            if voice[-1].end <= note.start:
                voice.append(note)
                break
        else:
            part.voices.append([note])
    if not part.percussion:
        part.voices = [merge_trills(voice) for voice in part.voices]
        straight = set() if compound else {start for start, (_, triplet, _) in grids.items() if not triplet}
        for voice in part.voices:
            mark_staccato(voice, measures, straight)

    used = {t for voice in part.voices for note in voice for t in (note.start, note.end) if t < final}
    for time in used:
        start = cell_of(time)
        if not grids[start][1] or time == start:
            continue
        half = start + QUARTER // 2
        if lengths[start] == QUARTER and half in used:
            # The beat divides at its middle, so each half is straight or its own triplet
            if time != half and (time - start) % 24:
                part.triplet_cells[start if time < half else half] = QUARTER // 2
        else:
            part.triplet_cells[start] = lengths[start]
    return dropped


def make_compound(part: Part):
    """Stretch the quantized notes of a part, in place, so that a beat of three triplet eighths becomes a dotted quarter."""
    part.voices = [[replace(note, start=note.start * 3 // 2, end=note.end * 3 // 2,
                            change=note.change and (note.change[0] * 3 // 2, note.change[1] * 3 // 2),
                            tremolo=note.tremolo * 3 // 2) for note in voice]
                   for voice in part.voices]
    part.triplet_cells = {}


def straighten_swing(part: Part):
    """Write the long-short pairs among the quantized notes of a part, in place, as plain eighths. Other triplets stay."""
    onsets = {note.start for voice in part.voices for note in voice}
    pairs = sorted(beat for beat, length in part.triplet_cells.items() if length == QUARTER
                   and onsets.isdisjoint({*range(beat + 1, beat + QUARTER)} - {beat + SWUNG}))

    def move(time: int) -> int:
        beat = pairs[max(0, bisect_right(pairs, time) - 1)]
        return beat + QUARTER // 2 if beat < time <= beat + SWUNG else beat + QUARTER if beat + SWUNG < time < beat + QUARTER else time

    if not pairs:
        return
    part.voices = [[replace(note, start=move(note.start), end=move(note.end), change=note.change and (move(note.change[0]), move(note.change[1])))
                    for note in voice] for voice in part.voices]
    for beat in pairs:
        del part.triplet_cells[beat]


def mark_staccato(voice: List[ScoreNote], measures: List[Measure], straight: Container[int] = ()):
    """Write runs of short notes with rests between them as longer notes with a dot, in place.

    Full notes of the same written length may alternate with them, as in a bass with short chords after the beat.

    Args:
        straight: Starts of the beats that can't hold a triplet note
    """
    bars = [measure.start for measure in measures]

    def fits(note: ScoreNote, ticks: int) -> bool:
        """Whether one plain note of this length can stand here and is at least twice as long as the sound."""
        if (note.end - note.start) * 2 > ticks or ticks > QUARTER or note.tremolo:
            return False
        measure = measures[bisect_right(bars, note.start) - 1]
        offset = note.start - measure.start
        if offset % ticks or offset + ticks > measure.length:
            return False
        # A plain value, or an eighth or 16th of a triplet
        return STRAIGHT.get(ticks, ('', 1))[1] == 0 or ticks in (32, 16)

    run: List[Tuple[ScoreNote, int]] = []
    full: List[ScoreNote] = []  # Those in the run that keep their length
    for note, following in zip(voice, [*voice[1:], None]):
        ticks = following.start - note.start if following else 0
        if fits(note, ticks):
            run.append((note, ticks))
            continue
        if run and (not full or run[-1][0] is not full[-1]) and note.end - note.start == ticks == run[-1][1]:
            run.append((note, ticks))
            full.append(note)
            continue
        if run and run[-1][0].start + run[-1][1] == note.start:
            # The last note of a run is followed by a longer rest
            ticks = run[-1][1]
            if ticks in (32, 16) and note.start in straight:
                ticks = ticks * 3 // 2  # On the beat after a triplet
            if fits(note, ticks) and (not following or note.start + ticks <= following.start):
                run.append((note, ticks))
        if len(run) - len(full) >= STACCATO_RUN:
            for short, length in run:
                if not any(short is other for other in full):
                    short.end = short.start + length
                    short.staccato = True
        run, full = [], []


def mark_slurs(part: Part):
    """Write slurs over the notes that the game plays legato, in place."""
    legato = False
    for voice in part.voices:
        run: List[ScoreNote] = []
        for note, following in zip(voice, [*voice[1:], None]):
            run.append(note)
            if note.slurred and following and following.start == note.end:
                continue
            if len(run) > 1:
                if note.end - run[0].start <= LONG_SLUR:
                    run[0].slur, note.slur = 'start', 'stop'
                elif not legato:
                    part.marks.append(Mark(run[0].start, 3, 'words', 'legato'))
                    legato = True
            run = []


def choose_dynamics(points: List[Tuple[int, float]], end: int) -> List[int]:
    """Choose the written dynamic at each point, as few changes as follow the levels well."""
    choices = list(DYNAMICS)
    costs = dict.fromkeys(choices, 0.0)
    came_from: List[Dict[int, int]] = []
    for (time, level), following in zip(points, [*(time for time, _ in points[1:]), end]):
        weight = max(0.25, min(2, (following - time) / QUARTER))
        cheapest = min(choices, key=costs.__getitem__)
        origin = {c: c if costs[c] <= costs[cheapest] + MARK_COST else cheapest for c in choices}
        costs = {c: costs[origin[c]] + (MARK_COST if origin[c] != c else 0) + weight * abs(level - c) for c in choices}
        came_from.append(origin)
    path = [min(choices, key=costs.__getitem__)]
    for origin in reversed(came_from[1:]):
        path.append(origin[path[-1]])
    return path[::-1]


def find_swell(points: List[Tuple[int, float]], at: int, sign: int) -> Optional[Tuple[int, int]]:
    """Find the gradual change in one direction around a point.

    Returns:
        Indices of its first and last point, or None if the level jumps
    """
    def extend(step: int) -> int:
        reached = i = at if step > 0 else at - 1
        while 0 <= i + step < len(points):
            rise = sign * step * (points[i + step][1] - points[i][1])
            if rise < -0.1 or abs(points[i + step][0] - points[reached][0]) > QUARTER * 4:
                break
            i += step
            if rise > 0.05:
                reached = i
        return reached

    first, last = extend(-1), extend(1)
    rises = [sign * (b[1] - a[1]) for a, b in zip(points[first:last], points[first + 1:last + 1])]
    # Points at the start and end of one held note are gradual by nature, and lie on either side of it
    if sum(rise > 0.05 for rise in rises) < 3 or max(rises) > 0.6 * sum(rises):
        return None
    return (first, last) if points[last][0] - points[first][0] >= QUARTER else None


class Swell(NamedTuple):
    """A held note that changes in volume on its own."""
    start: int
    stop: int  # Of the change
    end: int  # Of the note
    first: int  # Dynamic at the start
    last: int


def merge_changes(spans: List[Span]) -> Optional[Tuple[int, int]]:
    """When the level of a chord begins and stops changing, if known."""
    changes = [span.change for span in spans if span.change]
    return (min(a for a, _ in changes), max(b for _, b in changes)) if changes else None


def written_change(note: ScoreNote) -> Tuple[int, int]:
    """Where to write the start and end of a hairpin: at the ends of the note if they are near, or on a 16th."""
    if not note.change:
        return note.start, note.end
    grid = QUARTER // 4
    start, stop = (round(time / grid) * grid for time in note.change)
    return (start if start - note.start >= QUARTER // 2 else note.start,
            stop if note.end - stop >= QUARTER // 2 else note.end)


def swell_text(run: List[Swell]) -> Optional[str]:
    """One direction for several swells, or None if they aren't the same.

    A game often gives all notes a fade of one length: short notes swell to their end, longer ones stay at the new level.
    """
    if len({(swell.first, swell.last) for swell in run}) > 1:
        return None
    longest = max(swell.stop - swell.start for swell in run)
    held = [swell for swell in run if swell.stop < swell.end]
    if any(swell.stop - swell.start != longest for swell in held):
        return None
    first, last = run[0].first, run[0].last
    text = f"{'crescendo' if last > first else 'diminuendo'} {DYNAMICS[first]}\u2013{DYNAMICS[last]} on each note"
    return text + (f" in {longest / QUARTER:g} beat{'s' if longest != QUARTER else ''}" if held else '')


def mark_dynamics(part: Part, forte: float, repeat: Optional[int]):
    """Write dynamics, hairpins and accents that follow the volume of the notes.

    Args:
        part: A quantized part
        forte: Level (0-127) to write as f
        repeat: Time at which a repeated section starts
    """
    def scaled(level: int) -> float:
        return max(min(DYNAMICS), min(max(DYNAMICS), (level / forte - 1) / DYNAMIC_STEP))

    notes = sorted((note for voice in part.voices for note in voice), key=lambda note: note.start)
    loudest: Dict[int, float] = {}
    swelling: List[Swell] = []
    for note in notes:
        first, last = map(scaled, note.levels)
        # Drums differ in level from hit to hit, so take the loudest of each beat
        time = note.start - note.start % QUARTER if part.percussion else note.start
        start, stop = written_change(note)
        # A quicker change is the attack of the note
        long = (not part.percussion and note.end - note.start >= QUARTER * 2 and stop - start >= QUARTER
                and abs(last - first) >= SWELL)
        loudest[time] = max(loudest.get(time, -9), first if long else max(first, last))
        if long:
            swelling.append(Swell(start, stop, note.end, round(first), round(last)))
    if part.percussion:
        loudest = {max(time, notes[0].start): level for time, level in loudest.items()}
    points = sorted(loudest.items())
    chosen = choose_dynamics(points, max(note.end for note in notes))

    marks: Dict[int, int] = {points[0][0]: chosen[0]}
    hairpins: List[Tuple[int, int, int]] = []
    done = 0
    for i in range(1, len(points)):
        if chosen[i] == chosen[i - 1] or i <= done:
            continue
        sign = 1 if chosen[i] > chosen[i - 1] else -1
        swell = find_swell(points, i, sign)
        if swell and points[swell[0]][0] >= points[done][0]:
            done = swell[1]
            hairpins.append((points[swell[0]][0], points[done][0], sign))
            marks[points[done][0]] = chosen[done]
        else:
            marks[points[i][0]] = chosen[i]

    def in_force(time: int) -> int:
        return marks[max((t for t in marks if t <= time), default=points[0][0])]

    # A mark inside a hairpin says nothing new
    marks = {t: c for t, c in marks.items() if not any(a < t < b for a, b, _ in hairpins)}
    changing = [(a, b) for a, b, _ in hairpins]  # Also without a hairpin
    runs: List[List[Swell]] = []
    swelling_starts = {swell.start for swell in swelling}
    for swell in swelling:
        if any(a < swell.stop and swell.start < b for a, b in changing):
            continue
        changing.append((swell.start, swell.stop))
        if (runs and swell_text([*runs[-1], swell])
                and not any(runs[-1][-1].start < t < swell.start and t not in swelling_starts for t, _ in points)):
            runs[-1].append(swell)
        else:
            runs.append([swell])
    chosen_at = {time: choice for (time, _), choice in zip(points, chosen)}
    needed = set()  # Marks that end a text, to write even if they repeat the one before
    for run in runs:
        signs = SWELL_SIGNS if len(run) >= SWELL_RUN else len(run)
        if signs < len(run):
            part.marks.append(Mark(run[0].start, 3, 'words', swell_text(run) or ''))
        marks[run[0].start] = run[0].first
        for idx, swell in enumerate(run):
            following = next((t for t, _ in points if t >= swell.end), None)
            if idx < signs:
                hairpins.append((swell.start, swell.stop, 1 if swell.last > swell.first else -1))
            if following is not None and (idx < signs or idx == len(run) - 1):
                marks.setdefault(following, chosen_at[following])
                if idx >= signs:
                    needed.add(following)
            if idx < signs and swell.stop < swell.end:
                marks[swell.stop] = swell.last

    if not part.percussion:
        sections: Dict[int, List[ScoreNote]] = defaultdict(list)
        for note in notes:
            if not any(start <= note.start <= stop for start, stop in changing):
                sections[max(t for t in marks if t <= note.start)].append(note)
        for time, section in sections.items():
            levels = [scaled(max(note.levels)) for note in section]
            loud = [level - median_low(levels) >= ACCENT for level in levels]
            for is_loud, group in groupby(zip(section, loud), lambda pair: pair[1]):
                run = [note for note, _ in group]
                if len(run) <= ACCENT_RUN:
                    for note in run:
                        note.accent = is_loud
                elif is_loud:
                    marks[run[0].start] = round(median_low(scaled(max(note.levels)) for note in run))
                    if run[-1] is not section[-1]:
                        marks.setdefault(section[section.index(run[-1]) + 1].start, marks[time])

    # Leave out marks that repeat the one before, except after a hairpin
    current, previous = None, -1
    for time in sorted(marks):
        if marks[time] == current and time not in needed and not any(
                previous < stop <= time for _, stop, _ in hairpins):
            del marks[time]
            continue
        current, previous = marks[time], time
    # Going back to a repeat, the player needs the dynamic of the first time
    if repeat is not None and in_force(points[-1][0]) != in_force(repeat):
        following = next((t for t, _ in points if t >= repeat), None)
        if following is not None:
            marks.setdefault(following, in_force(following))

    for time, choice in marks.items():
        part.marks.append(Mark(time, 1, 'dynamics', DYNAMICS[choice]))
    for start, stop, sign in hairpins:
        part.marks.append(Mark(start, 2, 'crescendo' if sign > 0 else 'diminuendo'))
        part.marks.append(Mark(stop, 0, 'stop'))


def tempo_unit(measures: List[Measure], tempos: List[Tuple[int, int]]) -> Tuple[str, float]:
    """The note value that the tempo counts in 3/8, 6/8, 9/8 and 12/8, and its length in quarters. One for the song, so that it stays in a fade."""
    usual = [next((bpm for time, bpm in reversed(tempos) if time <= measure.start), tempos[0][1])
             for measure in measures if measure.compound]
    return ('eighth', 0.5) if usual and median_low(usual) / 1.5 < COUNT_EIGHTHS else ('quarter', 1.5)


def restate_tempos(measures: List[Measure], tempos: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """Add the tempo in force where the note value that it counts changes."""
    result = dict(tempos)
    for _, group in groupby(measures, lambda measure: measure.compound):
        run = list(group)
        if len(run) >= NEW_BEAT and run[0].start not in result:
            bpm = next((bpm for time, bpm in reversed(tempos) if time <= run[0].start), None)
            if bpm is not None:
                result[run[0].start] = bpm
    return sorted(result.items())


class TempoMark(NamedTuple):
    """A tempo for playback, and what is written: a number, a text or nothing."""
    time: int
    bpm: int
    text: Optional[str] = None  # Empty if nothing is written, None for the number
    again: bool = False  # Write the number even if it is the last one written


def write_tempos(tempos: List[Tuple[int, int]], end: int, texts: Dict[int, str]) -> List[TempoMark]:
    """Turn tempo changes into marks, gradual changes into "ritardando" or "accelerando".

    Args:
        tempos: (time, bpm) of all changes
        end: End of the song
        texts: Texts that the song has for changes at these times
    """
    marks = [TempoMark(*tempos[0])]
    usual = tempos[0][1]  # Last one written as a number
    swings: List[List[int]] = [[]]  # Marks with a text, in groups without another mark between them
    first = 1
    while first < len(tempos):
        before, (start, bpm) = tempos[first - 1][1], tempos[first]
        if bpm == before:
            # Stated again for a repeat
            marks.append(TempoMark(start, bpm, again=True))
            first += 1
            continue
        last = first
        while start not in texts and last + 1 < len(tempos) and tempos[last + 1][0] - tempos[last][0] <= TEMPO_STEP \
                and tempos[last + 1][1] != tempos[last][1] and (tempos[last + 1][1] > tempos[last][1]) == (bpm > before) \
                and tempos[last + 1][0] not in texts:
            last += 1
        stop, target = tempos[last]
        change = 1 - min(before, target) / max(before, target)
        gradual = start in texts or stop - start >= QUARTER // 2 and change >= SMALL_CHANGE
        if gradual:
            text = texts.get(start) or ('poco ' if change < POCO else 'molto ' if change >= MOLTO else '') \
                + ('accelerando' if target > before else 'ritardando')
            swings[-1].append(len(marks))
            marks.append(TempoMark(start, bpm, text))
        marks += [TempoMark(time, bpm, '') for time, bpm in tempos[first + gradual:last]]
        held = (tempos[last + 1][0] if last + 1 < len(tempos) else end) - stop
        if last > first or not gradual:
            if gradual and held <= TEMPO_HOLD:
                marks.append(TempoMark(stop, target, ''))
            else:
                back = (gradual or swings[-1]) and abs(target / usual - 1) <= SAME_TEMPO
                marks.append(TempoMark(stop, target, 'a tempo' if back else None))
                usual = usual if back else target
                swings.append([])
        first = last + 1
    for group in swings:
        waves = [marks[b].time - marks[a].time for a, b in zip(group, group[2:])]
        if len(group) >= TEMPO_SWINGS and max(waves) - min(waves) <= QUARTER // 2:
            for i in group[2:]:
                marks[i] = marks[i]._replace(text='simile' if i == group[2] else '')
    return marks


def split_duration(start: int, end: int, measure: Measure,
                   triplet_cells: Dict[int, int]) -> List[Tuple[int, int, Optional[int]]]:
    """Split a span inside one bar into writable note values.

    Returns:
        List of (start, ticks, start of the enclosing triplet or None), adding up to the span
    """
    def triplet_at(time: int) -> Optional[int]:
        """Find the triplet that a time falls inside or starts."""
        cell_start = time - (time - measure.start) % measure.cell
        for candidate in (cell_start, cell_start + QUARTER // 2):
            if candidate <= time < candidate + triplet_cells.get(candidate, 0):
                return candidate
        return None

    pieces = []
    pos = start
    while pos < end:
        rel = pos - measure.start
        off = rel % measure.cell
        in_group = rel % measure.group
        triplet = triplet_at(pos)
        if triplet == pos and end >= pos + triplet_cells[pos]:
            triplet = None  # Fills the triplet's time, so it is a plain note
        value = 0

        if triplet is not None:
            limit = min(end, triplet + triplet_cells[triplet]) - pos
            value = max((v for v in TRIPLET if v <= limit), default=0)
        else:
            for ticks in sorted(STRAIGHT, reverse=True):
                stop = pos + ticks
                if stop > end or triplet_at(stop) not in (None, stop):
                    continue  # Too long, or ends inside a triplet
                base = ticks if STRAIGHT[ticks][1] == 0 else ticks * 2 // 3
                if ticks > measure.group:
                    # Longer than a beat: start on a beat and cover whole beats,
                    # or be a dotted quarter
                    if in_group or (ticks % measure.group and ticks != QUARTER * 3 // 2):
                        continue
                    if base == QUARTER * 4 and rel:
                        continue
                elif in_group + ticks > measure.group:
                    continue  # Would hide the next beat
                elif ticks == base and off % ticks and off % ticks != ticks // 2:
                    continue
                value = ticks
                break
        if value == 0:
            raise ValueError(f"No note value for {pos}-{end} in measure at {measure.start}")
        pieces.append((pos, value, triplet))
        pos += value
    return pieces


def is_high(pitches: List[int]) -> bool:
    """Whether a part in the treble clef is easier to read an octave lower."""
    above = sum(p >= HIGH_NOTE for p in pitches)
    return above >= HIGH_PART * len(pitches) and sum(max(72 - p, p - 93, 0) - max(60 - p, p - 81, 0) for p in pitches) < 0


def choose_clef(pitches: List[int], can_raise: bool = True) -> Tuple[str, str, int]:
    """Pick the clef (sign, line, octave change) that needs the fewest ledger lines.

    Args:
        pitches: All notes as the player sees them
        can_raise: False for players who are used to notes high above the staff
    """
    treble = sum(max(60 - p, p - 81, 0) for p in pitches)
    bass = sum(max(40 - p, p - 60, 0) for p in pitches)
    low_bass = sum(max(28 - p, p - 48, 0) for p in pitches)
    if low_bass < bass < treble:
        return 'F', '4', -1
    return ('F', '4', 0) if bass < treble else ('G', '2', int(can_raise and is_high(pitches)))


def parse_key(name: str) -> int:
    """Number of sharps (negative for flats) of a key such as "D major" or "Bb minor"."""
    tonic, mode = name.split()
    if mode not in ('major', 'minor') or tonic[0] not in STEPS or tonic[1:] not in ('', '#', 'b'):
        raise ValueError(f"Unknown key {name!r}")
    fifths = STEPS.index(tonic[0]) - 1 + {'': 0, '#': 7, 'b': -7}[tonic[1:]] - (3 if mode == 'minor' else 0)
    if abs(fifths) > 7:
        raise ValueError(f"No key signature for {name!r}")
    return fifths


def estimate_key(parts: List[Part]) -> Optional[int]:
    """Estimate one key signature for the song from the pitched notes.

    Of keys that fit about equally, mostly two a fifth apart, C is kept if it fits best. Otherwise the tonic chord with the
    most weight decides. On songs with a clear key that is right in only about 64% of cases, but either key fits better than C.

    Returns:
        Number of sharps (negative for flats), or None if no key fits
    """
    weights = [0] * 12
    for part in parts:
        if not part.percussion:
            for start, end, pitch, *_ in part.notes:
                weights[pitch % 12] += min(end - start, QUARTER * 4)
    total = sum(weights)
    if not total:
        return None
    # Pitch classes of the major scale with k sharps: fifths k-1 to k+5
    scores = sorted(((sum(weights[f * 7 % 12] for f in range(k - 1, k + 6)) / total, -abs(k), k)
                     for k in range(-5, 7)), reverse=True)
    best, _, key = scores[0]
    if best < 0.85:
        return None

    def tonic_chord(sharps: int) -> int:
        """Weight of the tonic chord, with the root counted twice, in major or the relative minor."""
        minor, major, third, fifth = (weights[(sharps * 7 + step) % 12] for step in (9, 0, 4, 7))
        return max(2 * major + third + fifth, 2 * minor + major + third)

    return key and max((k for score, _, k in scores if best - score < 0.01), key=tonic_chord)


def scale(key: int) -> Set[int]:
    """Pitch classes of the major scale with this many sharps."""
    return {fifths * 7 % 12 for fifths in range(key - 1, key + 6)}


def pitches_by_bar(parts: List[Part], measures: List[Measure]) -> List[Set[Tuple[int, int]]]:
    """The different notes of each bar, as (part, pitch). Each needs one accidental at most."""
    starts = [measure.start for measure in measures]
    bars: List[Set[Tuple[int, int]]] = [set() for _ in measures]
    for number, part in enumerate(parts):
        if not part.percussion:
            for voice in part.voices:
                for note in voice:
                    bars[bisect_right(starts, note.start) - 1] |= {(number, pitch) for pitch in note.pitches}
    return bars


def find_key_changes(parts: List[Part], measures: List[Measure], anchor: int = 0) -> List[Tuple[int, Optional[int]]]:
    """Find the bars at which a song changes its key, so that few accidentals are left.

    Chooses the cheapest way through the song: every bar costs the share of its notes outside the scale, every change
    KEY_CHANGE. In a passage that fits no key, the bars cost NO_KEY instead.

    Args:
        parts: Quantized parts
        measures: Bars of the song
        anchor: Index of the bar from which phrases are counted

    Returns:
        First bar (as index) and key of all sections, beginning with 0; the key is None where none fits
    """
    bars = pitches_by_bar(parts, measures)
    options: List[Optional[int]] = [None, *KEYS]
    scales = {key: scale(key) for key in KEYS}
    spent = {key: [0.0] for key in options}  # Cost of all bars up to each
    for notes in bars:
        for key in options:
            share = NO_KEY if key is None else sum(pitch % 12 not in scales[key] for _, pitch in notes) / max(1, len(notes))
            spent[key].append(spent[key][-1] + (share if notes else 0))

    total = len(bars)
    least = [0.0] + [float('inf')] * total
    begins: List[Tuple[int, Optional[int]]] = [(0, None)] * (total + 1)  # The section that ends at each
    best = {key: (0.0, 0) for key in options}  # Cost before the section, less that of its key up to there
    for end in range(1, total + 1):
        start = end - KEY_BARS
        if start >= KEY_BARS:
            change = least[start] + KEY_CHANGE + KEY_CHANGE_ODD * ((start - anchor) % 4 > 0)
            for key in options:
                best[key] = min(best[key], (change - spent[key][start], start))
        if end >= KEY_BARS or end == total:
            key = min(options, key=lambda key: best[key][0] + spent[key][end])
            least[end], begins[end] = best[key][0] + spent[key][end], (best[key][1], key)
    sections, end = [], total
    while end:
        sections.append(begins[end])
        end = begins[end][0]
    return sections[::-1]


def set_keys(parts: List[Part], measures: List[Measure]):
    """Give the bars their estimated keys, with changes if they save enough accidentals."""
    repeat = next((idx for idx, measure in enumerate(measures) if measure.repeat_start), 0)
    sections = find_key_changes(parts, measures, repeat or int(measures[0].pickup))
    edges = [*(measures[first].start for first, _ in sections), measures[-1].start + measures[-1].length]
    # Of two keys that fit about equally, take the one with more of its tonic chord
    sections = [(first, key and (estimate_key(cut_parts(parts, start, end)) or key) or 0)
                for (first, key), start, end in zip(sections, edges, edges[1:])]
    whole = estimate_key(parts)
    if len(sections) > 1:
        bars = pitches_by_bar(parts, measures)

        def accidentals(changes: List[Tuple[int, int]]) -> int:
            return sum(pitch % 12 not in scale(key) for (first, key), (last, _) in zip(changes, [*changes[1:], (len(bars), 0)])
                       for notes in bars[first:last] for _, pitch in notes)

        if accidentals(sections) > KEYS_WORTH * accidentals([(0, whole or 0)]):
            sections = sections[:1]
    if len(sections) == 1:
        sections, edges = [(0, whole)], [edges[0], edges[-1]]
    previous = None
    for idx, (first, key) in enumerate(sections):
        if key == 6 and (previous is not None and previous < 0 or any(part.transposition[1] > 1 for part in parts)):
            key = -6  # Instruments in Bb and Eb would need 8 sharps or more
        flat_sixth = has_flat_sixth(cut_parts(parts, edges[idx], edges[idx + 1]), key or 0)
        for measure in measures[first:]:
            measure.key, measure.flat_sixth = key, flat_sixth
        measures[first].new_key = idx > 0 and key != previous
        previous = key
    if measures[-1].repeat_end and measures[repeat].key != measures[-1].key:
        measures[repeat].new_key = True


def cut_parts(parts: List[Part], start: int, end: int) -> List[Part]:
    """The notes of the parts that begin within a time."""
    return [replace(part, notes=[note for note in part.notes if start <= note.start < end],
                    voices=[[note for note in voice if start <= note.start < end] for voice in part.voices]) for part in parts]


def song_chords(parts: List[Part], measures: List[Measure]) -> List[Chord]:
    """Estimate the chords of the quantized, pitched parts, beat by beat. A repeated section states its first chord again."""
    beats = []
    for measure in measures:
        length = measure.group if measure.compound else max(QUARTER * 4 // measure.beat_type, QUARTER // 2)
        times = range(measure.start, measure.start + measure.length, length)
        for number, time in enumerate(times):
            middle = len(times) % 2 == 0 and number * 2 == len(times)
            beats.append(Beat(time, min(length, measure.start + measure.length - time), 2 if not number else int(middle)))
    notes = [(note.start, note.end, pitch) for part in parts for voice in part.voices for note in voice for pitch in note.pitches]
    chords = estimate_chords(notes, beats)
    for measure in measures:
        if measure.repeat_start:
            sounding = [chord for chord in chords if chord.start <= measure.start]
            if sounding and sounding[-1].start < measure.start:
                chords.insert(len(sounding), sounding[-1]._replace(start=measure.start))
    return chords


def has_flat_sixth(parts: List[Part], key: int) -> bool:
    """Whether the key between the 5th and 6th of the major scale is mostly a flat 6th (in C: Ab), not a sharp 5th (G#).

    The notes that sound with it tell: Ab belongs with C, Eb and F, G# with E, B and D.
    """
    tonic = key * 7 % 12
    notes = sorted((note.start, note.end, pitch % 12) for part in parts if not part.percussion
                   for voice in part.voices for note in voice for pitch in note.pitches)
    sixths = [(start, end) for start, end, pitch in notes if pitch == (tonic + 8) % 12]
    company = {0: 1, 3: 1, 5: 1, 4: -1, 11: -1, 2: -1}
    balance, first = 0, 0
    longest = max((end - start for start, end, _ in notes), default=0)
    for start, end in sixths:
        while notes[first][0] + longest <= start:
            first += 1
        for other_start, other_end, pitch in notes[first:]:
            if other_start >= end:
                break
            balance += company.get((pitch - tonic) % 12, 0) * max(0, min(end, other_end) - max(start, other_start))
    return balance > 0


def spell(pitch: int, key: int, flat_sixth: bool = False) -> Tuple[str, int, int]:
    """Spell a MIDI note for a key.

    Returns:
        Tuple of (step, alter, octave)
    """
    # Range of fifths holding the scale plus the usual accidentals (in C: Eb to G#, or Ab to C#)
    lowest = key - 4 if flat_sixth else key - 3
    fifths = next(f for f in range(lowest, lowest + 12) if f * 7 % 12 == pitch % 12)
    step = STEPS[(fifths + 1) % 7]
    alter = (fifths + 1) // 7
    return step, alter, (pitch - alter) // 12 - 1


def signature_alter(step: str, key: int) -> int:
    """1 or -1 if the key signature has a sharp or flat on a step, else 0."""
    place = STEPS.index(step)
    return 1 if place < key else -1 if 7 - place <= -key else 0


class MusicXmlGenerator:
    """Generates MusicXML files from parsed track data."""

    def __init__(self, format_handler, patch_based_tracks: bool, chords: bool = False):
        """Initialize MusicXML generator.

        Args:
            format_handler: Format handler instance (for Pass 2 parsing)
            patch_based_tracks: If True, write parts for the players of each instrument; if False, one per voice
            chords: If True, write estimated chord symbols above the first pitched part
        """
        self.format_handler = format_handler
        self.patch_based_tracks = patch_based_tracks
        self.chords = chords

    def generate(self, song, track_data: Dict, loop_analysis: Dict, output_path: Path):
        """Generate MusicXML from sequence data.

        Args:
            song: Song metadata (must have .id and .title attributes)
            track_data: Output from parse_all_tracks()
            loop_analysis: Output from analyze_song_structure()
            output_path: Path to write MusicXML file
        """
        # Same target as MIDI generation: intro + 2 loops of the longest track
        intro, loop = loop_analysis['longest_intro_time'], loop_analysis['longest_loop_time']
        target_time = intro + 2 * loop

        parsed_tracks = []
        for voice_num in sorted(track_data['tracks'].keys()):
            events = self.format_handler._parse_track_pass2(track_data, voice_num, target_time)
            parsed_tracks.append({'voice_num': voice_num, 'events': events})

        merge_tempos([track['events'] for track in parsed_tracks], self.format_handler.default_tempo)

        # Native ticks to MIDI ticks
        voice_loops = [(info['intro_time'] * 2, info['loop_time'] * 2)
                       for track in parsed_tracks if any(e['type'] == 'note' for e in track['events'])
                       for info in [loop_analysis['tracks'][track['voice_num']]['loop_info']]
                       if info['loop_time']]
        title = song.title if getattr(song, 'title', None) else f"AKAO_{song.id:02X}"
        self.write_score(title, parsed_tracks, time_signatures(song, parsed_tracks), intro * 2, loop * 2, voice_loops,
                         song.key, self.format_handler.config.get('forte_level', 100), output_path, bool(song.pickup), song.feel)

    def write_score(self, title: str, parsed_tracks: List[Dict], signatures: List[Tuple[int, int, int]],
                    intro: int, loop: int, voice_loops: List[Tuple[int, int]], key_name: Optional[str],
                    forte: float, output_path: Path, pickup: bool = False, feel: Optional[str] = None):
        """Write a score from the events of all voices, in MIDI ticks.

        Args:
            title: Title of the song
            parsed_tracks: Voices with 'voice_num' and Pass 2 'events' (notes, tempos, and texts for tempo changes) for the intro and
                two loops. 'name' replaces the usual name of the part
            signatures: (time, beats, beat type) of the time signatures; 4/4 if empty
            intro, loop: Intro and loop time of the longest voice
            voice_loops: The same for every looping voice that has notes
            key_name: Such as "D major", or None to estimate it
            forte: Level written as f
            output_path: Path to write MusicXML file
            pickup: The first bar is a pickup
            feel: 'compound' to write 4/4 with triplets as 12/8, and so on, 'swing' to write long-short pairs as eighths, 'straight' for
                neither; None to judge by the notes
        """
        parts = self._make_parts(parsed_tracks)
        all_events = [e for t in parsed_tracks for e in t['events']]
        end = max((note[1] for part in parts for note in part.notes), default=0)
        tempos = self._tempo_marks([(e['time'], e['tempo']) for e in all_events if e['type'] == 'tempo'])
        texts = {e['time']: e['text'] for e in all_events if e['type'] == 'text'}
        measures = build_measures(signatures, end, pickup)
        feel = feel or judge_feel(parts, measures)

        repeat = find_repeat(parts, measures, intro, loop, voice_loops)
        if repeat:
            measures, tempos = self._apply_repeat(parts, signatures, tempos, pickup, *repeat)
        for part in parts:
            # A beat in three parts is divided into eighths, others into sixteenths
            merge_tremolos(part, [measure.start for measure in measures], QUARTER // 4 if feel == 'straight' else QUARTER // 3, repeat[0] if repeat else None)
        if self.patch_based_tracks:
            # After the search for the repeat, so that both loops can't be shared out differently
            parts = arrange_parts(parts, [measure.start for measure in measures])
        for part in parts:
            for staff in part.staves:
                if not staff.percussion:
                    find_graces(staff, tempos)
        dropped = sum(quantize(staff, measures, feel == 'compound') for part in parts for staff in part.staves)
        parts = [part for part in parts if any(staff.voices for staff in part.staves)]
        staves = [staff for part in parts for staff in part.staves]
        if feel == 'swing':
            for staff in staves:
                straighten_swing(staff)
        if feel == 'compound':
            # Only now, because the steps before allow for a few ticks of lateness
            for staff in staves:
                make_compound(staff)
            tempos = [(time * 3 // 2, bpm * 1.5) for time, bpm in tempos]
            texts = {time * 3 // 2: text for time, text in texts.items()}
            measures = [replace(measure, start=measure.start * 3 // 2, length=measure.length * 3 // 2, beats=measure.beats * 3,
                                beat_type=measure.beat_type * 2) for measure in measures]
        if not parts:
            print(f"WARNING: MusicXML {output_path.stem.split()[0]}: no notes, so no score", file=sys.stderr)
            output_path.unlink(missing_ok=True)
            return
        if dropped:
            print(f"WARNING: MusicXML {output_path.stem.split()[0]}: {dropped} notes too short or duplicated, "
                  f"left out of the score", file=sys.stderr)
        pitched = [staff for staff in staves if not staff.percussion and not staff.unpitched]
        if key_name:
            key = parse_key(key_name)
            flat_sixth = has_flat_sixth(pitched, key)
            measures = [replace(measure, key=key, flat_sixth=flat_sixth) for measure in measures]
        elif measures:
            set_keys(pitched, measures)
        repeat_start = next((measure.start for measure in measures if measure.repeat_start), None)
        for part in parts:
            whole = replace(part, voices=[voice for staff in part.staves for voice in staff.voices])  # Shares the marks
            mark_slurs(whole)
            link_slides(part)
            mark_echo(whole)
            if not self.patch_based_tracks and not part.percussion:
                mark_instruments(part, repeat_start)
            if part.ring:
                mark_ringing(part)
                mark_strums(part)
            mark_dynamics(whole, forte, repeat_start)
            part.marks.sort()

        root = ET.Element('score-partwise', version='4.0')
        ET.SubElement(ET.SubElement(root, 'work'), 'work-title').text = title
        self._write_page_layout(root, len(staves))
        part_list = ET.SubElement(root, 'part-list')

        for idx, part in enumerate(parts, 1):
            score_part = ET.SubElement(part_list, 'score-part', id=f"P{idx}")
            ET.SubElement(score_part, 'part-name').text = part.name
            if part.abbreviation:
                ET.SubElement(score_part, 'part-abbreviation').text = part.abbreviation
            if part.percussion:
                drums = sorted({p for voice in part.voices for note in voice for p in note.pitches})
                for drum in drums:
                    inst = ET.SubElement(score_part, 'score-instrument', id=f"P{idx}-I{drum}")
                    ET.SubElement(inst, 'instrument-name').text = GM_DRUMS.get(drum, f"Drum {drum}")
                for drum in drums:
                    inst = ET.SubElement(score_part, 'midi-instrument', id=f"P{idx}-I{drum}")
                    ET.SubElement(inst, 'midi-channel').text = '10'
                    ET.SubElement(inst, 'midi-unpitched').text = str(drum + 1)
            else:
                inst = ET.SubElement(score_part, 'score-instrument', id=f"P{idx}-I1")
                ET.SubElement(inst, 'instrument-name').text = GM_INSTRUMENTS[part.program]
                inst = ET.SubElement(score_part, 'midi-instrument', id=f"P{idx}-I1")
                if part.unpitched:  # MuseScore would play it with the drums
                    ET.SubElement(inst, 'midi-channel').text = '1'
                ET.SubElement(inst, 'midi-program').text = str(part.program + 1)

        chords = song_chords(pitched, measures) if self.chords else []
        lead = next((part for part in parts if part.staves[0] in pitched), None)
        for idx, part in enumerate(parts, 1):
            part_elem = ET.SubElement(root, 'part', id=f"P{idx}")
            self._write_part(part_elem, f"P{idx}", part, measures, tempos if idx == 1 else [], texts, idx == 1 and feel == 'swing',
                             chords if part is lead else [])

        ET.indent(root, '  ')
        ET.ElementTree(root).write(output_path, encoding='utf-8', xml_declaration=True)

    @staticmethod
    def _apply_repeat(parts: List[Part], signatures: List[Tuple[int, int, int]], tempos: List[Tuple[int, int]],
                      pickup: bool, start: int, end: int) -> Tuple[List[Measure], List[Tuple[int, int]]]:
        """Cut the song after the first loop and mark the repeated section.

        Shortens the notes of the parts in place.

        Returns:
            Measures and tempo marks of the shortened song
        """
        for part in parts:
            part.notes = [span._replace(end=min(span.end, end)) for span in part.notes if span.start < end]

        measures = build_measures([s for s in signatures if s[0] < end - SHIFT], end, pickup)
        last = measures[-1]
        measures[-1] = replace(last, length=end - last.start, repeat_end=True)
        first = next(i for i, m in enumerate(measures) if m.start == start)
        # State the metre and tempo again if they have changed by the end of the loop
        changed = (measures[first].beats, measures[first].beat_type) != (last.beats, last.beat_type)
        measures[first] = replace(measures[first], repeat_start=True,
                                  new_metre=measures[first].new_metre or changed)

        def tempo_at(time: int) -> Optional[int]:
            return next((bpm for t, bpm in reversed(tempos) if t <= time), None)

        marks = [mark for mark in tempos if mark[0] < end]
        opening = tempo_at(start)
        if opening is not None and opening != tempo_at(end - 1) and opening == tempo_at(end):
            marks = sorted({*marks, (start, opening)})
        return measures, marks

    @staticmethod
    def _write_page_layout(root: ET.Element, num_parts: int):
        """Set letter paper and a staff size at which one system fits on a page."""
        # 40 tenths = staff height; allow 125 tenths per part and 60 mm for title and margins
        staff_mm = max(2.0, min(7.0, 40 * 220 / (125 * max(1, num_parts))))
        defaults = ET.SubElement(root, 'defaults')
        scaling = ET.SubElement(defaults, 'scaling')
        ET.SubElement(scaling, 'millimeters').text = f"{staff_mm:.2f}"
        ET.SubElement(scaling, 'tenths').text = '40'
        layout = ET.SubElement(defaults, 'page-layout')
        ET.SubElement(layout, 'page-height').text = f"{279.4 * 40 / staff_mm:.0f}"
        ET.SubElement(layout, 'page-width').text = f"{215.9 * 40 / staff_mm:.0f}"
        margins = ET.SubElement(layout, 'page-margins', type='both')
        for side in ('left', 'right', 'top', 'bottom'):
            ET.SubElement(margins, f"{side}-margin").text = f"{12 * 40 / staff_mm:.0f}"

    def _make_parts(self, parsed_tracks: List[Dict]) -> List[Part]:
        """Collect notes into parts: one per voice, one for the noise generator and one for all drums."""
        def spans(events: List[Dict]) -> List[Span]:
            extras = ('change', 'fermata', 'strum', 'graces', 'pedal', 'staccato', 'slide')
            return [span for e in events for span in split_slides(Span(e['time'], e['time'] + e['written_duration'], e['note'], e['levels'], e['slurred'],
                         track['voice_num'], e['program'], e['instrument'], e['named'], **{name: e[name] for name in extras if name in e}),
                                                                  e.get('slides', []))]

        parts = []
        noises: List[Span] = []
        drums: Dict[Tuple[int, int], Tuple[int, int]] = {}  # (time, drum) -> levels
        for track in parsed_tracks:
            notes = [e for e in track['events'] if e['type'] == 'note']
            # A hit is just its start: drums ring as long as they like
            for e in notes:
                if e['percussion']:
                    hit = (e['time'], e['note'])
                    drums[hit] = max(drums.get(hit, (0, 0)), (e['velocity'], e['velocity']))
            noises.extend(spans([e for e in notes if e['instrument'] == NOISE and e['velocity']]))
            melodic = [e for e in notes if not e['percussion'] and e['instrument'] != NOISE]
            if melodic:
                counts = Counter((e['program'], e['instrument'], e['named']) for e in melodic)
                name = track.get('name')
                if not name:
                    name = f"Voice {track['voice_num'] + 1}"
                    name += ': ' + ', '.join(instrument_name(*i) for i, n in counts.most_common(2) if n * 5 >= len(melodic))
                parts.append(Part(name, spans(melodic), program=counts.most_common(1)[0][0][0]))
        if noises:
            parts.append(Part(instrument_name(NOISE_NOTE['program'], NOISE, True), sorted(noises), program=NOISE_NOTE['program']))
        if drums:
            parts.append(Part("Drums", [Span(time, time + 1, drum, levels)
                                        for (time, drum), levels in sorted(drums.items())], True))
        return parts

    @staticmethod
    def _tempo_marks(tempos: List[Tuple[int, float]]) -> List[Tuple[int, int]]:
        """Reduce tempo events (including fades) to whole numbers, on beats or simple parts of one."""
        parts = (0, 24, 32, 48, 64, 72, QUARTER)
        marks: List[Tuple[int, int]] = []
        jumped = True
        since, previous, level = 0, 0, 0.0  # since: start of a fade whose steps are too small to see in whole numbers
        for time, exact in sorted(dict(tempos).items()):  # Of several at one time, the last one counts
            bpm = round(exact)
            jump = time - previous > 12 or abs(exact - level) >= SMALL_CHANGE * level
            if jump or abs(exact - level) >= 1:
                since = time
            previous, level = time, exact
            if marks and marks[-1][1] == bpm:
                continue
            beat, late = divmod(since, QUARTER)
            since = time
            # Voices may be a little late or early, so rather on the beat
            late = 0 if late < 20 else QUARTER if late > QUARTER - 20 else min(parts, key=lambda part: abs(part - late))
            time = beat * QUARTER + late
            if marks and marks[-1][0] == time:
                if not jump and jumped:
                    continue  # A fade begins here: keep the tempo it starts from
                marks.pop()
            jumped = jump
            if bpm > 0 and (not marks or marks[-1][1] != bpm):
                marks.append((time, bpm))
        return marks

    def _write_part(self, part_elem: ET.Element, part_id: str, part: Part, measures: List[Measure],
                    tempos: List[Tuple[int, int]], texts: Dict[int, str], swing: bool, chords: List[Chord]):
        """Write all measures of one part. The tempos and swing are for the first part only, the chords for the first pitched one."""
        compound_unit = tempo_unit(measures, tempos) if tempos else ('', 1)
        tempo_marks = write_tempos(tempos, measures[-1].start + measures[-1].length, texts) if tempos else []
        tempo_marks = sorted(tempo_marks + [TempoMark(*t) for t in restate_tempos(measures, tempos) if t not in tempos])
        shown: Optional[Tuple[str, float, int]] = None
        interval, sharps = part.transposition

        def written_key(measure: Measure) -> int:
            """The key as the player sees it."""
            key = measure.key or 0
            if measure.key is not None and sharps:
                key += sharps
                key -= 12 if key > 7 else 0
            return key

        starts = [measure.start for measure in measures]

        def spelling(time: int) -> Tuple[int, bool]:
            """Key by which to spell a note that starts at a time. A tied note keeps its spelling in a new key."""
            measure = measures[bisect_right(starts, time) - 1]
            return written_key(measure), measure.flat_sixth

        clefs = [staff.clef or choose_clef([p - interval for voice in staff.voices for note in voice for p in note.pitches],
                                             part.program not in LEDGER_READERS)
                 for staff in part.staves]
        clef_changes: Dict[int, List[Tuple[int, Tuple[str, str, int]]]] = defaultdict(list)  # Bar -> staff, clef
        for number, staff in enumerate(part.staves, 1):
            if staff.keyboard and not staff.clef:
                usual_bass = staff is part.lower or not part.lower and clefs[0][0] == 'F'
                again = next((idx for idx, measure in enumerate(measures) if measure.repeat_start), None)
                in_bass = choose_clefs(staff.voices, [measure.start for measure in measures], usual_bass, again)
                treble = [p - interval for voice in staff.voices for note in voice for p in note.pitches
                          if not in_bass[bisect_right(starts, note.start) - 1]]
                names = [('F', '4', 0) if bass else ('G', '2', int(is_high(treble))) for bass in in_bass]
                clefs[number - 1] = names[0]
                for idx in range(1, len(names)):
                    if names[idx] != names[idx - 1]:
                        clef_changes[idx + 1].append((number, names[idx]))
        # MusicXML numbers the voices of all staves together, and MuseScore expects four to a staff
        first_voices = [1, max(5, len(part.voices) + 1)]
        voices = [(staff, number, voice) for staff, first in zip(part.staves, first_voices)
                  for number, voice in enumerate(staff.voices or [[]], first)]
        cursors = [0] * len(voices)
        song_end = measures[-1].start + measures[-1].length

        for number, measure in enumerate(measures, 1):
            elem = ET.SubElement(part_elem, 'measure', number=str(number - measures[0].pickup))
            if measure.pickup:
                elem.set('implicit', 'yes')
            if measure.repeat_start:
                self._write_repeat(elem, 'left', 'heavy-light', 'forward')
            new_key = (measure.key is not None if number == 1 else measure.new_key) and not part.percussion and not part.unpitched
            if number == 1 or measure.new_metre or new_key or number in clef_changes:
                attributes = ET.SubElement(elem, 'attributes')
            if number == 1:
                ET.SubElement(attributes, 'divisions').text = str(QUARTER)
            if new_key:
                ET.SubElement(ET.SubElement(attributes, 'key'), 'fifths').text = str(written_key(measure))
            if number == 1 or measure.new_metre:
                time_elem = ET.SubElement(attributes, 'time')
                ET.SubElement(time_elem, 'beats').text = str(measure.beats)
                ET.SubElement(time_elem, 'beat-type').text = str(measure.beat_type)
                if number == 1:
                    if part.lower:
                        ET.SubElement(attributes, 'staves').text = '2'
                    for staff_number, clef in enumerate(clefs, 1):
                        self._write_clef(attributes, part, staff_number, clef)
                    if part.unpitched:
                        ET.SubElement(ET.SubElement(attributes, 'staff-details'), 'staff-lines').text = '1'
                    if interval:
                        octaves = int(interval / 12)
                        transpose = ET.SubElement(attributes, 'transpose')
                        # Steps of the staff: 2 semitones are a second, 7 a fifth, 9 a sixth
                        steps = {0: 0, -2: -1, -7: -4, -9: -5}[interval - octaves * 12]
                        ET.SubElement(transpose, 'diatonic').text = str(steps)
                        ET.SubElement(transpose, 'chromatic').text = str(interval - octaves * 12)
                        if octaves:
                            ET.SubElement(transpose, 'octave-change').text = str(octaves)
            for staff_number, clef in clef_changes[number]:
                self._write_clef(attributes, part, staff_number, clef)

            if number == 1 and swing:
                self._write_swing(elem)
            stop = measure.start + measure.length
            for time, bpm, text, again in tempo_marks:
                if measure.start <= time < stop:
                    unit, quarters = compound_unit if measure.compound else ('quarter', 1)
                    count = round(bpm / quarters)
                    if text is None and (unit, quarters, count) == shown and not again:
                        continue
                    if text == '':
                        sound = ET.SubElement(elem, 'sound', tempo=str(bpm))
                        if time > measure.start:
                            ET.SubElement(sound, 'offset').text = str(time - measure.start)
                        continue
                    shown = (unit, quarters, count) if text is None else None
                    direction = ET.SubElement(elem, 'direction', placement='above')
                    if text:
                        ET.SubElement(ET.SubElement(direction, 'direction-type'), 'words').text = text
                        if time > measure.start:
                            ET.SubElement(direction, 'offset').text = str(time - measure.start)
                        ET.SubElement(direction, 'sound', tempo=str(bpm))
                        continue
                    metronome = ET.SubElement(ET.SubElement(direction, 'direction-type'), 'metronome')
                    ET.SubElement(metronome, 'beat-unit').text = unit
                    if quarters == 1.5:
                        ET.SubElement(metronome, 'beat-unit-dot')
                    ET.SubElement(metronome, 'per-minute').text = str(count)
                    if time > measure.start:
                        ET.SubElement(direction, 'offset').text = str(time - measure.start)
                    ET.SubElement(direction, 'sound', tempo=str(bpm))

            for chord in chords:
                if measure.start <= chord.start < stop:
                    self._write_chord(elem, chord, interval, spelling(chord.start), chord.start - measure.start)

            marks = [mark for mark in part.marks if measure.start <= mark.time < stop or mark.time == stop == song_end]
            written = False
            for voice_idx, (staff, voice_number, voice) in enumerate(voices):
                while cursors[voice_idx] < len(voice) and voice[cursors[voice_idx]].end <= measure.start:
                    cursors[voice_idx] += 1
                spans: List[Tuple[int, int, Optional[ScoreNote]]] = []
                pos = measure.start
                for note in voice[cursors[voice_idx]:]:
                    if note.start >= stop:
                        break
                    if note.start > pos:
                        spans.append((pos, note.start, None))
                    pos = min(note.end, stop)
                    spans.append((max(note.start, measure.start), pos, note))
                if voice_number not in first_voices and not spans:
                    continue
                if pos < stop:
                    spans.append((pos, stop, None))
                if written:
                    ET.SubElement(ET.SubElement(elem, 'backup'), 'duration').text = str(measure.length)
                self._write_voice(elem, part_id, staff, measure, spans, str(voice_number), spelling,
                                  [] if written else marks, (2 if staff is part.lower else 1) if part.lower else None)
                written = True
            if measure.repeat_end:
                self._write_repeat(elem, 'right', 'light-heavy', 'backward')

    @staticmethod
    def _write_clef(attributes: ET.Element, part: Part, staff_number: int, clef: Tuple[str, str, int]):
        """Write a clef (sign, line, octave change)."""
        sign, line, octave_change = clef
        elem = ET.SubElement(attributes, 'clef', {'number': str(staff_number)} if part.lower else {})
        ET.SubElement(elem, 'sign').text = 'percussion' if part.percussion or part.unpitched else sign
        if not part.percussion and not part.unpitched:
            ET.SubElement(elem, 'line').text = line
            if octave_change:
                ET.SubElement(elem, 'clef-octave-change').text = str(octave_change)

    @staticmethod
    def _write_repeat(elem: ET.Element, location: str, style: str, direction: str):
        """Write a repeat barline."""
        barline = ET.SubElement(elem, 'barline', location=location)
        ET.SubElement(barline, 'bar-style').text = style
        ET.SubElement(barline, 'repeat', direction=direction)

    @staticmethod
    def _write_swing(elem: ET.Element):
        """Write "Swing", for all parts."""
        direction = ET.SubElement(elem, 'direction', placement='above', system='only-top')
        ET.SubElement(ET.SubElement(direction, 'direction-type'), 'words').text = 'Swing'
        # MuseScore 4.7 divides these the wrong way round: 2:1 is straight there, and 3:2 is two thirds (its issue 36315, gme-9rr.78).
        # It crashes if the sound has a tempo too (36316)
        swing = ET.SubElement(ET.SubElement(direction, 'sound'), 'swing')
        ET.SubElement(swing, 'first').text = '3'
        ET.SubElement(swing, 'second').text = '2'
        ET.SubElement(swing, 'swing-type').text = 'eighth'

    @staticmethod
    def _write_mark(elem: ET.Element, mark: Mark, position: int):
        """Write a dynamic, hairpin end or word that belongs at a time from this position on."""
        direction = ET.SubElement(elem, 'direction', placement='above' if mark.kind == 'words' else 'below')
        kind = ET.SubElement(direction, 'direction-type')
        if mark.kind == 'dynamics':
            ET.SubElement(ET.SubElement(kind, 'dynamics'), mark.text)
        elif mark.kind == 'words':
            ET.SubElement(kind, 'words').text = mark.text
        else:
            ET.SubElement(kind, 'wedge', type=mark.kind)
        if mark.time > position:
            ET.SubElement(direction, 'offset').text = str(mark.time - position)

    @staticmethod
    def _write_pitch(note_elem: ET.Element, pitch: int, key: Tuple[int, bool]):
        """Write a pitch as the player sees it."""
        step, alter, octave = spell(pitch, *key)
        pitch_elem = ET.SubElement(note_elem, 'pitch')
        ET.SubElement(pitch_elem, 'step').text = step
        if alter:
            ET.SubElement(pitch_elem, 'alter').text = str(alter)
        ET.SubElement(pitch_elem, 'octave').text = str(max(0, octave))  # Below 16 Hz, only in effects; MusicXML has no lower one

    @staticmethod
    def _write_chord(elem: ET.Element, chord: Chord, interval: int, key: Tuple[int, bool], offset: int):
        """Write a chord symbol as the player of a transposing instrument sees it."""
        harmony = ET.SubElement(elem, 'harmony')

        def write_note(tag: str, pitch_class: int):
            step, alter, _ = spell(60 + pitch_class - interval, *key)
            note = ET.SubElement(harmony, tag)
            ET.SubElement(note, f"{tag}-step").text = step
            if alter:
                ET.SubElement(note, f"{tag}-alter").text = str(alter)

        write_note('root', chord.root)
        kind = ET.SubElement(harmony, 'kind')
        sus7 = chord.kind == 'seventh-suspended-fourth'
        kind.text = 'suspended-fourth' if sus7 else chord.kind
        if sus7:
            kind.set('text', '7sus4')
        if chord.kind == 'none':
            kind.set('text', 'N.C.')
        elif chord.bass is not None:
            write_note('bass', chord.bass)
        if sus7:
            degree = ET.SubElement(harmony, 'degree', {'print-object': 'no'})
            for tag, text in (('degree-value', '7'), ('degree-alter', '0'), ('degree-type', 'add')):
                ET.SubElement(degree, tag).text = text
        if offset:
            ET.SubElement(harmony, 'offset').text = str(offset)

    def _write_voice(self, elem: ET.Element, part_id: str, part: Part, measure: Measure,
                     spans: List[Tuple[int, int, Optional[ScoreNote]]], voice: str, spelling: Callable, marks: List[Mark],
                     staff: Optional[int]):
        """Write one voice of one measure, with the marks of the part before the notes they belong to."""
        marks = list(marks)
        if len(spans) == 1 and spans[0][2] is None:
            for mark in marks:
                self._write_mark(elem, mark, measure.start)
            note_elem = ET.SubElement(elem, 'note')
            ET.SubElement(note_elem, 'rest', measure='yes')
            ET.SubElement(note_elem, 'duration').text = str(measure.length)
            ET.SubElement(note_elem, 'voice').text = voice
            if staff:
                ET.SubElement(note_elem, 'staff').text = str(staff)
            return

        # A drum hit is one note, with rests for any time left over. A roll lasts
        pieces = [(pos, ticks, triplet, None if note and part.percussion and pos > note.start and not note.tremolo else note)
                  for start, end, note in spans
                  for pos, ticks, triplet in split_duration(start, end, measure, part.triplet_cells)]

        for i, (pos, ticks, triplet, note) in enumerate(pieces):
            while marks and (marks[0].time < pos + ticks or i == len(pieces) - 1):
                self._write_mark(elem, marks.pop(0), pos)
            for grace_idx, grace in enumerate(note.graces if note and pos == note.start else []):
                for chord_idx, pitch in enumerate(grace):
                    note_elem = ET.SubElement(elem, 'note')
                    ET.SubElement(note_elem, 'grace', {'slash': 'yes'} if len(note.graces) == 1 else {})
                    if chord_idx:
                        ET.SubElement(note_elem, 'chord')
                    self._write_pitch(note_elem, pitch - part.transposition[0], spelling(note.start))
                    ET.SubElement(note_elem, 'voice').text = voice
                    ET.SubElement(note_elem, 'type').text = 'eighth' if len(note.graces) == 1 else '16th'
                    if staff:
                        ET.SubElement(note_elem, 'staff').text = str(staff)
                    if not grace_idx and not chord_idx:
                        ET.SubElement(ET.SubElement(note_elem, 'notations'), 'slur', type='start', number=GRACE_SLUR)
            for chord_idx, pitch in enumerate(note.pitches if note else [None]):
                note_elem = ET.SubElement(elem, 'note')
                if chord_idx:
                    ET.SubElement(note_elem, 'chord')
                notehead_x = False
                if pitch is None:
                    ET.SubElement(note_elem, 'rest')
                elif part.percussion:
                    step, octave, notehead_x = DRUM_DISPLAY.get(pitch, ('E', 4, False))
                    unpitched = ET.SubElement(note_elem, 'unpitched')
                    ET.SubElement(unpitched, 'display-step').text = step
                    ET.SubElement(unpitched, 'display-octave').text = str(octave)
                elif part.unpitched:
                    # On the line. MuseScore 4 often crashes if the position is left out (its issue 36317)
                    unpitched = ET.SubElement(note_elem, 'unpitched')
                    ET.SubElement(unpitched, 'display-step').text = 'E'
                    ET.SubElement(unpitched, 'display-octave').text = '4'
                else:
                    self._write_pitch(note_elem, pitch - part.transposition[0], spelling(note.start))
                ET.SubElement(note_elem, 'duration').text = str(ticks)

                ties = []
                if note and (note.tremolo or not part.percussion):
                    if pos > note.start:
                        ties.append('stop')
                    if pos + ticks < note.end:
                        ties.append('start')
                for tie in ties:
                    ET.SubElement(note_elem, 'tie', type=tie)
                if pitch is not None and part.percussion:
                    ET.SubElement(note_elem, 'instrument', id=f"{part_id}-I{pitch}")
                ET.SubElement(note_elem, 'voice').text = voice

                name, dots = (STRAIGHT if triplet is None else TRIPLET)[ticks]
                ET.SubElement(note_elem, 'type').text = name
                for _ in range(dots):
                    ET.SubElement(note_elem, 'dot')
                if triplet is not None:
                    modification = ET.SubElement(note_elem, 'time-modification')
                    ET.SubElement(modification, 'actual-notes').text = '3'
                    ET.SubElement(modification, 'normal-notes').text = '2'
                if notehead_x:
                    ET.SubElement(note_elem, 'notehead').text = 'x'
                if staff:
                    ET.SubElement(note_elem, 'staff').text = str(staff)

                tuplet = []
                if triplet is not None and not chord_idx:
                    if i == 0 or pieces[i - 1][2] != triplet:
                        tuplet.append('start')
                    if i == len(pieces) - 1 or pieces[i + 1][2] != triplet:
                        tuplet.append('stop')
                slur, articulations = '', []
                if note and not chord_idx:
                    if note.slur == 'start' and pos == note.start or note.slur == 'stop' and pos + ticks == note.end:
                        slur = note.slur
                    if note.accent and pos == note.start:
                        articulations.append('accent')
                    if note.staccato:
                        articulations.append('staccato')
                lines = []
                if note and not chord_idx:
                    starts, ends = pos == note.start, pos + ticks == note.end
                    lines = ['stop'] * (note.line_from and starts) + ['start'] * (note.line_to and ends)
                    if note.approach and starts:
                        articulations.append('scoop' if note.approach > 0 else 'plop')
                    if note.slide and not note.line_to and ends:
                        articulations.append('doit' if note.slide > 0 else 'falloff')
                trill = note.trill if note and not chord_idx else 0
                tremolo = note.tremolo if note and not chord_idx else 0
                strum = note.strum if note and pos == note.start else ''
                after_grace = note and note.graces and pos == note.start and not chord_idx
                fermata = note and note.fermata and not chord_idx and pos + ticks == note.end
                if ties or tuplet or slur or after_grace or lines or articulations or strum or trill or tremolo or fermata:
                    notations = ET.SubElement(note_elem, 'notations')
                    for tie in ties:
                        ET.SubElement(notations, 'tied', type=tie)
                    for kind in tuplet:
                        ET.SubElement(notations, 'tuplet', type=kind)
                    if slur:
                        ET.SubElement(notations, 'slur', type=slur, number=voice)
                    if after_grace:
                        ET.SubElement(notations, 'slur', type='stop', number=GRACE_SLUR)
                    for kind in lines:
                        ET.SubElement(notations, 'slide', {'line-type': 'solid', 'number': voice, 'type': kind})
                    if trill:
                        ornaments = ET.SubElement(notations, 'ornaments')
                        if pos == note.start:
                            ET.SubElement(ornaments, 'trill-mark')
                            sharps, flat_sixth = spelling(note.start)
                            other, alter, _ = spell(pitch + trill - part.transposition[0], sharps, flat_sixth)
                            if alter != signature_alter(other, sharps):
                                ET.SubElement(ornaments, 'accidental-mark').text = {-1: 'flat', 0: 'natural', 1: 'sharp'}.get(alter, 'double-sharp')
                        if pos == note.start and pos + ticks < note.end:
                            ET.SubElement(ornaments, 'wavy-line', type='start', number=voice)
                        elif pos > note.start and pos + ticks == note.end:
                            ET.SubElement(ornaments, 'wavy-line', type='stop', number=voice)
                    if tremolo:
                        # Strokes and flags together say how fast: three for 32nds. Faster ones are just as fast as possible
                        strokes = 3 - FLAGS.get(name, 0) if tremolo > MEASURED_TREMOLO else 3
                        ET.SubElement(ET.SubElement(notations, 'ornaments'), 'tremolo', type='single').text = str(max(1, strokes))
                    if strum:
                        # Without an arrow, the sign means from the lowest note up
                        ET.SubElement(notations, 'arpeggiate', {'direction': 'down'} if strum == 'down' else {})
                    if articulations:
                        group = ET.SubElement(notations, 'articulations')
                        for articulation in articulations:
                            ET.SubElement(group, articulation)
                    if fermata:
                        ET.SubElement(notations, 'fermata')
