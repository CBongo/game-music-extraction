"""
Parts of a score: the notes of a song by the instruments that play them.

The games' voices are channels of the sound chip, and one voice can play several instruments. arrange_parts() gives each
instrument as many parts as it has notes at the same time, and puts those of a piano or guitar together again as chords.
"""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from itertools import groupby, product
from statistics import mean, median, median_low
from typing import Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

from format_base import GM_INSTRUMENTS, NOISE, instrument_name

QUARTER = 96  # MIDI ticks per quarter note; also the MusicXML divisions value
SHIFT = 8  # Echo voices and some loops run up to this many ticks late

TWO_STAVES = {*range(9), *range(16, 21), 46}  # Pianos, harpsichord, clavi, celesta, organs, harp
GUITARS = range(24, 32)
LONGEST_ECHO = QUARTER * 2  # Ticks to the repeated note
ECHO_LEVEL = 0.95  # An echo has at most this part of the level of the voice it repeats
ECHO_NOTES, ECHO_PITCHES = 16, 3  # Fewest notes in a row, and different pitches among them, to be an echo rather than chance
WHOLE_ECHO = 8  # Fewest notes if the voice plays nothing else
NO_ECHO = QUARTER * 16  # Shortest passage to get "no echo"; other voices of the part can play a few notes alone
# Two instruments of a voice within this time alternate if at least so many follow each other like that; most names to write for them
ALTERNATING, ALTERNATIONS, ALTERNATING_NAMES = QUARTER * 8, 4, 3
STRUM_STEP = 3  # Ticks from string to string; less is inaccurate timing
STRUM_SIGNS = 4  # More strummed chords in a row are "simile"
GUITAR_NOTES, GUITAR_SPAN = 6, 28  # Most notes in a chord, and semitones between its lowest and highest
# GM program -> direction for notes cut at the next one: by pedal, or with the fingers if there is none
RING = {**dict.fromkeys((*range(6), 8), 'con pedale'), **dict.fromkeys((6, 7, *range(16, 21)), 'legatissimo'),
        **dict.fromkeys(GUITARS, 'let ring'), 46: 'l.v.'}
SECOND_VOICE, CROSSED_VOICES = 1.0, 0.5  # Cost of a bar with two voices, and with the higher one below, in quarter notes cut
RINGING, MOST_RINGING = 0.25, 0.75  # Cost of cutting notes that ring, compared with held ones, and its limit: they alone need no second voice
# Costs of dividing notes between the hands, in the same unit
HAND_SPAN = 12  # Semitones that a hand reaches easily
WIDE_CHORD = 0.1  # Per semitone more
LEDGER_LINE = 0.05
UNUSUAL_CLEF = 0.3  # Treble clef for the left hand in a bar, or bass clef for the right
BOTH_HANDS = 0.3
TORN = 0.15  # Per ringing note that goes on in the other hand, and per chord divided between them
CHANGED_HAND = 0.5  # Per line, or once if all lines change together
# Costs of giving single notes to a hand, see keyboard_hands()
HANDS = 52.0, 72.0  # Usual middle of the left and the right hand
HAND_MOVES = 0.05  # Per semitone
WIDTH = 0.03  # Per semitone between the lowest and highest note of a hand
OUT_OF_REACH = 0.3  # Per semitone, of a chord that is too wide, or of crossed hands
SECOND_RHYTHM = 0.8  # New notes while the hand holds others
OUTSIDE_CLEF = 0.1  # Per ledger line of the outermost note, with the bass clef for the left hand and the treble clef for the right
WAYS = 60  # Followed at the same time
# Ledger lines x quarter notes that a new clef must save: in general, after a bar of rest, or for a first clef that isn't the usual one
CLEF_CHANGE, CLEF_AFTER_REST, FIRST_CLEF = 12, 8, 8
RINGING_NOTES = 3  # As many cut notes within a whole note get the direction
SAME_RHYTHM = 0.6  # Guitar lines have one rhythm if this part of the shorter one's notes start together

# GM program -> semitones from the written to the sounding note, and sharps added to the key signature
QUICK_SLIDE = 24  # Ticks. Slides that take no longer are a change of note
HEARD_SLIDE = 12  # Shorter ones into a note are part of its attack, and not written
SHORTEST = 12  # Ticks. What a slide leaves of a note is not a note of its own if it is shorter
GRACE_TICKS = 12  # Longest grace note: a 32nd,
GRACE_SECONDS = 0.08  # or shorter in slow songs
GRACE_RATIO = 3  # The note after them lasts this many times as long as all of them
MOST_GRACES = 3
TREMOLO_STEP = 12  # Notes of one pitch repeated this fast (32nds) are a tremolo or drum roll
MEASURED_TREMOLO = 9  # Ticks. Slower strokes are 32nds, faster ones aren't counted
TREMOLO_STROKES = 4  # Fewer are written as they are
TREMOLO_ACCENT = 1.25  # A stroke this much louder than both neighbours starts another one
TRILL_NOTES = 6  # Fewer notes that alternate are written as they are
TRILL_TICKS = 16  # And so are longer ones: from sixteenths on it is a figure
TRANSPOSITIONS: Dict[int, Tuple[int, int]] = {
    56: (-2, 2), 59: (-2, 2), 71: (-2, 2), 64: (-2, 2), 66: (-14, 2),  # Trumpets, clarinet, soprano and tenor sax in Bb
    65: (-9, 3), 67: (-21, 3),  # Alto and baritone sax in Eb
    60: (-7, 1), 69: (-7, 1),  # French horn and English horn in F
    72: (12, 0), 8: (12, 0), 13: (12, 0), 9: (24, 0),  # Piccolo, celesta, xylophone, glockenspiel
    43: (-12, 0), **dict.fromkeys(range(32, 40), (-12, 0)), **dict.fromkeys(GUITARS, (-12, 0)),
}
BASSES = {43, *range(32, 40)}
LEDGER_READERS = {*range(40, 46), *range(48, 52), *range(64, 80)}  # Strings and woodwinds read high notes without an 8 on the clef

# GM programs from the top of a score to the bottom. None stands for the drums; unnamed instruments come last
SCORE_ORDER = [72, 73, 74, 75, 76, 77, 78, 79, 68, 69, 111, 71, 64, 65, 66, 67, 70, 109,  # Woodwinds
               60, 56, 59, 57, 58, 61, 62, 63,  # Brass
               47, None, *range(112, 128), *range(9, 16), 108, 8,  # Percussion
               46, *range(8), *range(16, 24), *GUITARS, *range(104, 108),  # Harp, keyboards, plucked instruments
               52, 53, 54, *range(80, 104),  # Voices, synthesizers
               40, 110, 41, 42, 44, 45, *range(48, 52), 55, 43, *range(32, 40)]  # Strings, basses

ABBREVIATIONS = {
    'Piccolo': 'Picc.', 'Flute': 'Fl.', 'Recorder': 'Rec.', 'Oboe': 'Ob.', 'English Horn': 'E.H.', 'Clarinet': 'Cl.',
    'Bassoon': 'Bsn.', 'French Horn': 'Hn.', 'Trumpet': 'Tpt.', 'Muted Trumpet': 'M. Tpt.', 'Trombone': 'Tbn.',
    'Timpani': 'Timp.', 'Drums': 'Dr.', 'Orchestral Harp': 'Hp.', 'Violin': 'Vln.', 'Viola': 'Vla.', 'Cello': 'Vc.',
    'Contrabass': 'Cb.',
}


class Span(NamedTuple):
    """A note as played, unquantized."""
    start: int
    end: int
    pitch: int
    levels: Tuple[int, int]  # Volume (0-127) at the start and end
    slurred: bool = False  # Into the next note
    voice: int = 0  # The game's voice, or the line of a player who has several
    program: int = 0  # GM program; 0 if the instrument has no name yet
    instrument: str = ''  # The game's own number of the sample, as text
    named: bool = True  # Whether it has a GM instrument yet
    strum: str = ''  # 'up' or 'down' if it belongs to a chord strummed from the lowest or highest note
    echoed: bool = False  # By a voice that is left out
    change: Optional[Tuple[int, int]] = None  # When the level begins and stops changing, if known
    slide: int = 0  # Semitones by which the pitch slides up to the end, slowly enough to be written
    approach: int = 0  # Semitones by which the pitch slides into the note
    graces: Tuple[int, ...] = ()  # Pitches of the grace notes before it
    tremolo: int = 0  # Ticks from stroke to stroke, if it is a tremolo or roll
    fermata: bool = False
    pedal: int = 0  # Time at which the pedal is let go, if it holds the note after its end
    staccato: bool = False  # Sounds for at most half of its written length


def split_slides(span: Span, slides: List[Tuple[int, int, int]]) -> List[Span]:
    """Divide a note whose pitch slides into the notes it is heard as.

    Most slides start inside a held note and are over at once: a new note, played without a new attack. A slower one ends in the
    new note, or at the end of the old one if nothing is left of it. A pitch that quickly moves on before it is steady is no note.

    Args:
        span: The note, with the pitch it starts at
        slides: (start after that of the note, length, semitones) of the slides. They add up
    """
    pieces: List[Span] = []
    current = span
    moving: Optional[int] = None  # Start of quick slides that haven't come to rest
    pitch = span.pitch
    for idx, (after, length, semitones) in enumerate(slides):
        start = span.start + after
        limit = span.start + slides[idx + 1][0] if idx + 1 < len(slides) else span.end
        if start >= span.end:
            break
        pitch = max(0, min(127, pitch + semitones))
        if length <= QUICK_SLIDE and limit < span.end and limit - start - length < SHORTEST:
            moving = start if moving is None else moving
            continue
        if moving is not None:
            start, moving = moving, None
        if length <= QUICK_SLIDE or limit - start <= SHORTEST:
            if start - current.start < SHORTEST:
                current = current._replace(pitch=pitch, approach=semitones if length >= HEARD_SLIDE else 0)
            elif pitch != current.pitch:
                pieces.append(current._replace(end=start, slurred=True))
                current = current._replace(start=start, pitch=pitch, approach=0)
        elif start + length <= limit - SHORTEST or limit < span.end:
            arrival = min(start + length, limit)
            pieces.append(current._replace(end=arrival, slurred=True, slide=semitones))
            current = current._replace(start=arrival, pitch=pitch, approach=0)
        else:
            current = current._replace(slide=round(semitones * min(1, (limit - start) / length)))
    pieces.append(current)
    if len(pieces) == 1:
        return pieces
    first, last = span.levels

    def level(time: int) -> int:
        return round(first + (last - first) * (time - span.start) / max(1, span.end - span.start))

    return [piece._replace(levels=(level(piece.start), level(piece.end)), change=None) for piece in pieces]


def find_graces(part: 'Part', tempos: List[Tuple[int, float]]) -> None:
    """Turn up to three very short notes that lead into a long one into its grace notes.

    The long note is written on the beat, or the roundest fraction of it, that it or the first grace note starts on. In the
    second case it starts earlier than played, in the first one the note before the grace notes lasts longer.
    """
    lines: Dict[int, List[Span]] = defaultdict(list)
    for span in sorted(part.notes, key=lambda span: span.start):
        lines[span.voice if part.ring else 0].append(span)
    times = [time for time, _ in tempos]

    def is_short(span: Span) -> bool:
        bpm = tempos[max(0, bisect_right(times, span.start) - 1)][1] if tempos else 120
        return span.end - span.start <= min(GRACE_TICKS, GRACE_SECONDS * bpm / 60 * QUARTER)

    def roundness(time: int) -> int:
        return next((step for step in (96, 48, 24, 32, 12, 16) if time % step == 0), 0)

    part.notes = []
    for line in lines.values():
        result: List[Span] = []
        first = 0
        while first < len(line):
            last = first  # The long note
            while last + 1 < len(line) and is_short(line[last]) and abs(line[last + 1].start - line[last].end) <= 1:
                last += 1
            run, main = line[first:last], line[last]
            if (run and len(run) <= MOST_GRACES and main.end - main.start >= GRACE_RATIO * (main.start - run[0].start)
                    and all(a.pitch != b.pitch for a, b in zip(run, line[first + 1:last + 1]))
                    and (last + 1 == len(line) or line[last + 1].start >= main.end - 1)
                    and (not result or result[-1].end <= run[0].start + 1)):
                if roundness(run[0].start) >= roundness(main.start):
                    main = main._replace(start=run[0].start)
                elif result and result[-1].end >= run[0].start - 1:
                    result[-1] = result[-1]._replace(end=main.start)
                result.append(main._replace(graces=tuple(span.pitch for span in run)))
            else:
                result.extend([*run, main])
            first = last + 1
        part.notes += result


def merge_tremolos(part: 'Part', bars: List[int], unit: int, boundary: Optional[int] = None) -> None:
    """Turn quick repetitions of a pitch into tremolos, or drum rolls, in place.

    A tremolo starts and ends on multiples of `unit`. Strokes before and after that, such as the hit that ends a drum roll, stay notes.

    Args:
        part: Part with unquantized notes: one voice, or all drums
        bars: Start of each bar
        unit: Shortest note value, in ticks, that a tremolo starts or ends on
        boundary: Time that no tremolo crosses, because the song repeats from there
    """
    slack = TREMOLO_STEP // 3  # Ticks that strokes can be off
    lines: Dict[int, List[Span]] = defaultdict(list)
    for span in sorted(part.notes, key=lambda span: span.start):
        lines[span.pitch if part.percussion else 0].append(span)

    def level(line: List[Span], idx: int) -> int:
        return line[idx].levels[0] if idx < len(line) else 0

    def follows(line: List[Span], idx: int, first: int) -> bool:
        """Whether a note goes on with the tremolo that starts at `first`."""
        before, span = line[idx - 1], line[idx]
        step = span.start - before.start
        accent = level(line, idx) > TREMOLO_ACCENT * max(level(line, idx - 1), level(line, idx + 1), 1)
        return (span.pitch == before.pitch and 2 <= step <= TREMOLO_STEP + 1 and abs(step - (line[first + 1].start - line[first].start)) <= 1
                and not (span.slide or span.approach or span.graces or before.slide or accent and idx > first + 1)
                and (boundary is None or not before.start < boundary - slack <= span.start))

    def as_tremolo(line: List[Span], first: int, stop: int) -> Optional[Tuple[Span, int]]:
        """The tremolo that begins with a stroke, and the index of the first note after it."""
        start = line[first].start
        bar = bars[max(0, bisect_right(bars, start + slack) - 1)]
        begin = bar + round((start - bar) / unit) * unit
        step = (line[stop - 1].start - start) / (stop - 1 - first)
        if abs(begin - start) > (slack if step > MEASURED_TREMOLO else SHIFT):
            return None
        last = line[stop - 1]
        limit = last.start + (step if part.percussion or last.end - last.start <= step + 2 else 0) + slack
        end = begin + int((limit - begin) // unit) * unit
        after = next((idx for idx in range(first, stop) if line[idx].start >= end - slack), stop)
        if after - first < TREMOLO_STROKES:
            return None
        levels = level(line, first), level(line, after - 1)
        if levels[0] > TREMOLO_ACCENT * level(line, first + 1):
            levels = levels[0], levels[0]  # Just the first stroke is loud
        return line[first]._replace(start=begin, end=end, levels=levels, tremolo=round(step), slurred=False,
                                    change=(begin, end) if levels[0] != levels[1] else None), after

    part.notes = []
    for line in lines.values():
        first = 0
        while first < len(line):
            stop = first + 1
            while stop < len(line) and follows(line, stop, first):
                stop += 1
            tremolo = as_tremolo(line, first, stop) if stop - first >= TREMOLO_STROKES else None
            if tremolo:
                part.notes.append(tremolo[0])
                first = tremolo[1]
            else:
                part.notes.append(line[first])
                first += 1
    part.notes.sort(key=lambda span: span.start)


def merge_trills(voice: List['ScoreNote']) -> List['ScoreNote']:
    """Write fast alternation between neighbouring notes as a trill on the lower one."""
    merged: List[ScoreNote] = []
    first = 0
    while first < len(voice):
        last = first + 1  # After the passage
        while last < len(voice) and voice[last].start == voice[last - 1].end and all(
                len(note.pitches) == 1 and note.end - note.start <= TRILL_TICKS and not note.slide for note in voice[last - 1:last + 1]) \
                and 1 <= abs(voice[last].pitches[0] - voice[last - 1].pitches[0]) <= 2 \
                and (last < first + 2 or voice[last].pitches == voice[last - 2].pitches) \
                and voice[last].instrument == voice[first].instrument and not voice[last].graces:
            last += 1
        if last - first < TRILL_NOTES:
            merged.append(voice[first])
            first += 1
            continue
        run = voice[first:last]
        low, high = sorted(note.pitches[0] for note in run[:2])
        merged.append(replace(run[0], end=run[-1].end, pitches=[low], levels=(run[0].levels[0], run[-1].levels[1]),
                              slurred=run[-1].slurred, change=None, trill=high - low))
        first = last
    return merged


def link_slides(part: 'Part'):
    """Find the notes between which slides are written as lines, in place."""
    for staff in part.staves:
        for voice in staff.voices:
            for note, following in zip(voice, voice[1:]):
                if note.slide and following.start == note.end and len(note.pitches) == len(following.pitches) == 1 \
                        and (following.pitches[0] - note.pitches[0]) * note.slide > 0:
                    note.line_to = following.line_from = True


@dataclass
class ScoreNote:
    """A chord (or single note) with quantized absolute times."""
    start: int
    end: int
    pitches: List[int]
    levels: Tuple[int, int] = (0, 0)
    slurred: bool = False  # Played legato into the next note
    staccato: bool = False
    accent: bool = False
    line: int = 0  # Of the player, see divide()
    strum: str = ''  # As in Span; signs are written on these
    held: bool = False  # Outlasts other notes on the staff
    ringing: bool = False  # Cut at the next note, but held into it by the game
    echoed: bool = False  # As in Span
    change: Optional[Tuple[int, int]] = None  # As in Span
    instrument: Tuple[int, str, bool] = (0, '', True)  # Program, instrument and named, as in Span
    slur: str = ''  # 'start' or 'stop' if a written slur begins or ends here
    slide: int = 0  # As in Span
    approach: int = 0  # As in Span
    graces: List[List[int]] = field(default_factory=list)  # Pitches of the grace notes (or chords) before it
    trill: int = 0  # Semitones up to the other note, if it is a trill
    tremolo: int = 0  # As in Span
    fermata: bool = False
    pedal: int = 0  # As in Span
    line_from: bool = False  # A slide line from the note before ends here
    line_to: bool = False  # And one to the next note begins here


class Mark(NamedTuple):
    """A dynamic, hairpin end or word below the staff. Sorted in the order to write them."""
    time: int
    order: int
    kind: str  # 'stop', 'dynamics', 'crescendo', 'diminuendo' or 'words'
    text: str = ''


@dataclass
class Part:
    """One staff of the score, or two."""
    name: str
    notes: List[Span]
    percussion: bool = False
    program: int = 0  # GM program used most
    voices: List[List[ScoreNote]] = field(default_factory=list)
    triplet_cells: Dict[int, int] = field(default_factory=dict)  # Absolute start -> length
    marks: List[Mark] = field(default_factory=list)
    abbreviation: str = ''
    transposition: Tuple[int, int] = (0, 0)  # As in TRANSPOSITIONS
    clef: Optional[Tuple[str, str, int]] = None  # If it doesn't depend on the notes
    keyboard: bool = False  # Its clef can change
    ring: str = ''  # Direction for notes held into the next. If set, a staff has two voices at most
    lower: Optional['Part'] = None  # Lower staff of a keyboard instrument; its marks are on the upper one

    @property
    def unpitched(self) -> bool:
        """Whether it is the noise generator, which has a staff of one line."""
        return all(note.instrument == NOISE for note in self.notes)

    @property
    def staves(self) -> List['Part']:
        return [self, self.lower] if self.lower else [self]


def arrange_parts(parts: List[Part], bars: List[int]) -> List[Part]:
    """Regroup the notes of parts per voice into parts for players.

    Args:
        parts: One part per voice, and one for the drums
        bars: Start of each bar

    Returns:
        Parts in score order, numbered if an instrument has several
    """
    instruments: Dict[Tuple[int, str, bool], List[Span]] = defaultdict(list)
    result = []
    for part in parts:
        if part.percussion:
            result.append((SCORE_ORDER.index(None), replace(part, abbreviation=ABBREVIATIONS['Drums'])))
            continue
        for span in part.notes:
            instruments[span.program, span.instrument, span.named].append(span)

    # Samples with the same GM instrument have the same short name
    short = {key: abbreviate(GM_INSTRUMENTS[key[0]].split(' (')[0]) if key[2] else f"Inst. {key[1]}" for key in instruments}
    for (program, instrument, named), spans in sorted(instruments.items()):
        spans = drop_echoes(spans)
        abbreviation = short[program, instrument, named]
        number = f" ({instrument})" if named and list(short.values()).count(abbreviation) > 1 else ''
        ring = RING.get(program, '') if named else ''
        two_staves = program in TWO_STAVES and named
        transposition = TRANSPOSITIONS.get(program, (0, 0))
        if spans and transposition[0] > 0 and sum(span.pitch for span in spans) < (60 + transposition[0]) * len(spans):
            transposition = (0, 0)  # Below the range of the real instrument, writing it lower still would only add ledger lines
        lines = divide(align_strums(spans) if ring else spans)
        if ring:
            lines = [[note._replace(voice=idx) for note in line] for idx, line in enumerate(lines)]
        if two_staves and chordal_voices(spans):
            players = [keyboard_hands(align_strums(spans))]
        elif two_staves and len(lines) > 1:
            players = [keyboard_staves(lines, bars)]
        else:
            players = [Part('', line) for line in (join_guitars(lines) if program in GUITARS else lines)]
        for idx, player in enumerate(players, 1):
            suffix = '' if len(players) == 1 else f" #{idx}" if any(c.isdigit() for c in abbreviation) else f" {idx}"
            for staff in player.staves:
                staff.name, staff.program = instrument_name(program, instrument, named, suffix), program
                staff.abbreviation = abbreviation + suffix + number
                staff.ring = ring
                staff.transposition = transposition
                staff.keyboard = two_staves
                if transposition[0] and program not in BASSES and len(player.staves) == 1:
                    staff.clef = ('G', '2', 0)
            result.append((SCORE_ORDER.index(program) if named else len(SCORE_ORDER), player))
    return [part for _, part in sorted(result, key=lambda item: item[0])]


def abbreviate(name: str) -> str:
    """Short instrument name for all systems after the first."""
    words = [ABBREVIATIONS.get(word) or (word if len(word) <= 5 else f"{word[:4]}.") for word in name.split()]
    return ABBREVIATIONS.get(name) or ' '.join(words)


def drop_echoes(spans: List[Span]) -> List[Span]:
    """Leave out passages in which a voice repeats a louder one of the same instrument a moment later.

    The games' composers did this to imitate an echo. The notes that remain are marked as echoed.
    """
    voices: Dict[int, List[Span]] = defaultdict(list)
    for span in sorted(spans, key=lambda s: s.start):
        voices[span.voice].append(span)
    found = []  # Delay, notes of the source, their echoes
    for source, echo in product(voices, voices):
        if source == echo:
            continue
        played = {(span.start, span.pitch): span for span in voices[source]}
        by_pitch: Dict[int, List[int]] = defaultdict(list)
        for start, pitch in played:
            by_pitch[pitch].append(start)
        delays: Counter = Counter()
        for span in voices[echo]:
            starts = by_pitch[span.pitch]
            delays.update(span.start - start for start in
                          starts[bisect_left(starts, span.start - LONGEST_ECHO):bisect_right(starts, span.start)])
        if not delays:
            continue
        # A pattern that repeats fits several delays. If it fits none best, the voices play together
        delay = min(d for d, count in delays.items() if count >= 0.9 * max(delays.values()))
        if delay == 0:
            continue
        # A voice may begin together with the source, and fall behind by holding that note longer
        repeats = [(span.start - delay, span.pitch) in played or (span.start, span.pitch) in played for span in voices[echo]]
        for idx, span in enumerate(voices[echo][1:-1], 1):
            if repeats[idx - 1] and repeats[idx + 1] and any(0 < span.start - start <= LONGEST_ECHO for start in by_pitch[span.pitch]):
                repeats[idx] = True  # A single note with another delay
        for is_echo, run in groupby(zip(repeats, voices[echo]), lambda item: item[0]):
            echoes = [span for _, span in run]
            pairs = [(played[span.start - delay, span.pitch], span) for span in echoes if (span.start - delay, span.pitch) in played]
            sources = [first for first, _ in pairs]
            if (is_echo and len(pairs) >= (WHOLE_ECHO if all(repeats) else ECHO_NOTES)
                    and len({span.pitch for span in sources}) >= ECHO_PITCHES
                    and median(max(b.levels) / max(1, *a.levels) for a, b in pairs) <= ECHO_LEVEL):
                found.append((delay, sources, echoes))

    left_out, echoed = set(), set()
    for delay, sources, echoes in found:
        # Strings of a chord that is strummed twice have slightly different delays
        if not any(0 < abs(delay - other_delay) <= SHIFT and echoes[0].start < theirs[-1].start
                   and theirs[0].start < echoes[-1].start for other_delay, _, theirs in found):
            left_out.update(echoes)
            echoed.update(sources)
    return [span._replace(echoed=span in echoed) for span in spans if span not in left_out]


def align_strums(spans: List[Span]) -> List[Span]:
    """Let the notes of a chord start together if the voices begin them up to SHIFT ticks apart.

    If they begin one after the other in equal steps, from the lowest up or the highest down, the chord is strummed. That can
    take longer, as long as all of them sound together.
    """
    chords: List[List[Span]] = []
    for span in sorted(spans, key=lambda s: (s.start, s.pitch)):
        chord = chords[-1] if chords else []
        if (chord and all(span.voice != other.voice for other in chord)
                and (span.start - chord[0].start <= SHIFT
                     or strum_direction([*chord, span]) and min(other.end for other in chord) > span.start)):
            chord.append(span)
        else:
            chords.append([span])
    # Notes that end where a strummed one begins move with it
    times = {span.start: median_low(other.start for other in chord) for chord in chords for span in chord}
    result = []
    for before, chord, after in zip([None, *chords], chords, [*chords[1:], None]):
        # If other notes follow at the same pace, it is a run, or voices that echo each other
        step = max((b.start - a.start for a, b in zip(chord, chord[1:])), default=0)
        alone = ((not before or chord[0].start - before[-1].start > step)
                 and (not after or after[0].start - chord[-1].start > step))
        strum = strum_direction(chord) if alone else ''
        for span in chord:
            start, end = times[span.start], times.get(span.end, span.end)
            result.append(span._replace(start=start, end=end if end > start else span.end + start - span.start, strum=strum or span.strum))
    return result


def strum_direction(chord: List[Span]) -> str:
    """'up' if the notes (sorted by start) begin in equal steps from the lowest to the highest, 'down' the other way, or ''."""
    steps = {b.start - a.start for a, b in zip(chord, chord[1:])} - {0}
    pitches = [span.pitch for span in chord]
    if len({span.start for span in chord}) < 3 or len(steps) != 1 or not STRUM_STEP <= min(steps) <= SHIFT:
        return ''
    return 'up' if pitches == sorted(pitches) else 'down' if pitches == sorted(pitches, reverse=True) else ''


def divide(spans: List[Span]) -> List[List[Span]]:
    """Share the notes of an instrument among as few players as can each play one note at a time.

    A player follows one voice of the game where possible, and takes over notes of others close to their last one. A voice that
    plays chords is no line to follow.

    Returns:
        Notes of each player, the highest player first
    """
    notes: List[Span] = []
    latest: Dict[int, int] = {}  # Pitch -> index of its last note
    for span in sorted(spans, key=lambda s: (s.start, -s.pitch, s.voice)):
        idx = latest.get(span.pitch)
        if idx is not None and span.start - notes[idx].start <= SHIFT:
            # Two voices double the note
            other = notes[idx]
            longest = max(other, span, key=lambda s: s.end)
            notes[idx] = other._replace(end=longest.end, slurred=longest.slurred,
                                        levels=(max(other.levels[0], span.levels[0]), max(other.levels[1], span.levels[1])))
            continue
        latest[span.pitch] = len(notes)
        notes.append(span)

    def is_over(last: Span, note: Span) -> bool:
        # A note can be shorter than SHIFT, so notes of one chord need a player each
        return last.end <= note.start + SHIFT and last.start < note.start

    sounding: List[Span] = []
    count = 0
    for note in notes:
        sounding = [last for last in sounding if not is_over(last, note)] + [note]
        count = max(count, len(sounding))

    lines: List[List[Span]] = [[] for _ in range(count)]
    last_of_voice = {note.voice: note.start for note in notes}
    chordal = chordal_voices(notes)
    seat: Dict[int, int] = {}  # Voice -> the line that played it last
    for _, chord in groupby(notes, lambda note: note.start):
        # Voices that keep their player come first
        for note in sorted(chord, key=lambda n: (n.voice not in seat, -n.pitch)):
            free = [i for i, line in enumerate(lines) if not line or is_over(line[-1], note)]

            idx = seat.get(note.voice)
            if idx not in free:
                waiting = {seat[v] for v in seat if v != note.voice and last_of_voice[v] > note.start}  # For their voices
                idx = min((i in waiting, abs(lines[i][-1].pitch - note.pitch) if lines[i] else 0, i) for i in free)[2]
            line = lines[idx]
            if line:
                last = line[-1]
                line[-1] = last._replace(end=min(last.end, note.start), slurred=last.slurred and last.voice == note.voice)
            line.append(note)
            if note.voice not in chordal:
                seat[note.voice] = idx
    return sorted(lines, key=lambda line: -median(note.pitch for note in line))


def chordal_voices(spans: List[Span]) -> Set[int]:
    """Voices that start several notes at once. The sound channels of a game never do, but a track of a MIDI-like format can."""
    return {voice for (_, voice), count in Counter((span.start, span.voice) for span in spans).items() if count > 1}


def keyboard_hands(spans: List[Span]) -> Part:
    """Share the notes of a voice that plays chords between the hands, note by note.

    At each time the lowest new notes go to the left hand. How many is decided over the whole song, so that the hands move little,
    reach their notes, and don't cross.
    """
    # Ways to play the song so far: cost, middle of the last notes of the left and the right hand, their sounding notes, and the left hand's notes
    ways: List[Tuple[float, Tuple[float, float], Tuple[List[Span], List[Span]], Optional[tuple]]] = [(0.0, HANDS, ([], []), None)]
    chords = [list(group) for _, group in groupby(sorted(spans, key=lambda s: (s.start, s.pitch)), key=lambda s: s.start)]
    for chord in chords:
        following = []
        for cost, places, sounding, path in ways:
            held = [[span for span in hand if span.end > chord[0].start + SHIFT] for hand in sounding]
            for count in range(len(chord) + 1):
                new = chord[:count], chord[count:]
                total, middles = cost, list(places)
                for hand in (0, 1):
                    if not new[hand]:
                        continue
                    middles[hand] = mean(span.pitch for span in new[hand])
                    pitches = [span.pitch for span in (*new[hand], *held[hand])]
                    width = max(pitches) - min(pitches)
                    total += HAND_MOVES * abs(middles[hand] - places[hand]) + WIDTH * width + OUT_OF_REACH * max(0, width - HAND_SPAN)
                    total += SECOND_RHYTHM * bool(held[hand]) + OUTSIDE_CLEF * max(ledger_lines(span.pitch, hand == 0) for span in new[hand])
                lower, upper = ([span.pitch for span in (*new[hand], *held[hand])] for hand in (0, 1))
                if lower and upper:
                    total += OUT_OF_REACH * max(0, max(lower) - min(upper))
                following.append((total, (middles[0], middles[1]), (held[0] + new[0], held[1] + new[1]), (path, count)))
        ways = sorted(following, key=lambda way: way[0])[:WAYS]

    counts, path = [], ways[0][3]
    while path:
        path, count = path
        counts.append(count)
    staves = []
    for hand in (1, 0):
        notes = [span for chord, count in zip(chords, reversed(counts)) for span in (chord[count:] if hand else chord[:count])]
        staves.append(Part('', sorted(note._replace(voice=idx) for idx, line in enumerate(divide(notes)) for note in line)))
    upper, lower = staves
    if not upper.notes or not lower.notes:
        return upper if upper.notes else lower
    upper.lower = lower
    return upper


def keyboard_staves(lines: List[List[Span]], bars: List[int]) -> Part:
    """Share the lines of a keyboard instrument between the hands, bar by bar.

    The lowest lines of a bar go to the left hand. How many costs least is decided over the whole song, in the unit of
    cutting_cost(): two rhythms in one hand, wide chords, ledger lines, and lines that change hands or are torn apart.
    """
    in_bar: Dict[int, Dict[int, List[ScoreNote]]] = defaultdict(lambda: defaultdict(list))
    notes = []
    for number, line in enumerate(lines):
        for span in line:
            start, end = (round(time / 12) * 12 for time in (span.start, span.end))
            note = ScoreNote(start, max(end, start + 6), [span.pitch], line=number)
            notes.append(note)
            in_bar[bisect_right(bars, span.start) - 1][number].append(note)
    mark_held(sorted(notes, key=lambda note: (note.start, note.end)))

    # Cheapest way to each choice for a bar: its cost, and the lines in the left hand in all bars so far
    ways: List[Tuple[float, List[Set[int]]]] = [(0.0, [])]
    previous: Dict[int, List[ScoreNote]] = {}
    for bar in sorted(in_bar):
        current = in_bar[bar]
        by_pitch = sorted(current, key=lambda number: mean(note.pitches[0] for note in current[number]))
        choices = []
        for count in range(len(by_pitch) + 1):
            left = set(by_pitch[:count])
            hands = [sorted((note for number in by_pitch if (number in left) == is_left for note in current[number]),
                            key=lambda note: note.start) for is_left in (False, True)]
            cost = sum(hand_cost(hand, is_left) for is_left, hand in enumerate(hands)) + torn_cost(*hands)
            if not all(hands):
                # One hand alone plays in its own clef, or the other hand would do it
                hand = hands[0] or hands[1]
                alone = [sum(ledger_lines(note.pitches[0], bass) for note in hand) for bass in (not hands[0], bool(hands[0]))]
                cost += SECOND_VOICE * (alone[1] < alone[0])
            cheapest = min(((so_far + change_cost(previous, chosen[-1] if chosen else None, current, left, hands), chosen)
                            for so_far, chosen in ways), key=lambda way: way[0])
            choices.append((cost + cheapest[0], [*cheapest[1], left]))
        ways, previous = choices, current

    lefts = dict(zip(sorted(in_bar), min(ways, key=lambda way: way[0])[1]))
    staves: Tuple[List[Span], List[Span]] = ([], [])
    for number, line in enumerate(lines):
        for span in line:
            staves[number in lefts[bisect_right(bars, span.start) - 1]].append(span)
    upper, lower = (Part('', sorted(staff)) for staff in staves)
    if not upper.notes or not lower.notes:
        return upper if upper.notes else lower
    upper.lower = lower
    return upper


def hand_cost(notes: List[ScoreNote], is_left: bool) -> float:
    """How hard one bar of a hand is to read and play. Notes are sorted by start."""
    if not notes:
        return 0.0
    cost = cutting_cost(notes)
    if cost > SECOND_VOICE:
        cost = min(cost, SECOND_VOICE + min(sum(map(cutting_cost, layers)) for layers in layer_choices(notes)))
    ledgers = [sum(ledger_lines(note.pitches[0], bass) for note in notes) * LEDGER_LINE for bass in (is_left, not is_left)]
    cost += min(ledgers[0], ledgers[1] + UNUSUAL_CLEF)
    for start, group in groupby(notes, lambda note: note.start):
        chord = [note.pitches[0] for note in group]
        chord += [note.pitches[0] for note in notes if note.held and note.start < start < note.end]
        cost += WIDE_CHORD * max(0, max(chord) - min(chord) - HAND_SPAN)
    return cost


def torn_cost(right: List[ScoreNote], left: List[ScoreNote]) -> float:
    """Cost of using both hands in a bar, and of an arpeggio or chords divided between them."""
    if not right or not left:
        return 0.0
    order = sorted([(note.start, note.end, note.held, 0) for note in right] + [(note.start, note.end, note.held, 1) for note in left])
    torn = sum(a[3] != b[3] and a[0] < b[0] < a[1] < b[1] and not a[2] and not b[2] for a, b in zip(order, order[1:]))
    # Nor should notes of one chord be divided, least of all close ones
    chords: Dict[Tuple[int, int], int] = {}
    for note in right:
        chords[note.start, note.end] = min(chords.get((note.start, note.end), 127), note.pitches[0])
    gaps: Dict[Tuple[int, int], int] = {}
    for note in left:
        if (note.start, note.end) in chords:
            gaps[note.start, note.end] = min(gaps.get((note.start, note.end), 127), abs(chords[note.start, note.end] - note.pitches[0]))
    return BOTH_HANDS + TORN * (torn + sum(max(0, 1 - gap / HAND_SPAN) for gap in gaps.values()))


def change_cost(previous: Dict[int, List[ScoreNote]], previous_left: Optional[Set[int]], current: Dict[int, List[ScoreNote]],
                left: Set[int], hands: List[List[ScoreNote]]) -> float:
    """Cost of lines that change hands at a barline, and of notes held across it below or above new ones in the same hand."""
    if previous_left is None:
        return 0.0
    changed = [(number in left) != (number in previous_left) for number in current if number in previous]
    cost = CHANGED_HAND * (1 if changed and all(changed) else sum(changed))
    for is_left, hand in enumerate(hands):
        if hand and any(line[-1].end > hand[0].start for number, line in previous.items() if (number in previous_left) == is_left):
            cost += SECOND_VOICE
    return cost


def ledger_lines(pitch: int, bass: bool) -> float:
    """About how many ledger lines a note needs in the bass or treble clef. Middle C is free in both."""
    lowest, highest = (40, 60) if bass else (60, 81)
    return max(lowest - pitch, pitch - highest, 0) / 3.5


def choose_clefs(voices: List[List[ScoreNote]], bars: List[int], usual_bass: bool, repeat: Optional[int] = None) -> List[bool]:
    """Choose the clef of a keyboard staff for each bar. It changes only where that saves enough ledger lines.

    Args:
        voices: Notes of the staff
        bars: Start of each bar
        usual_bass: Whether a staff like this normally has the bass clef
        repeat: Index of the bar to which the song goes back at the end. Another clef there is one more change

    Returns:
        For each bar, whether it has the bass clef
    """
    lines = [[0.0, 0.0] for _ in bars]
    resting = [True] * len(bars)
    for voice in voices:
        for note in voice:
            for bar in range(bisect_right(bars, note.start) - 1, bisect_left(bars, note.end)):
                for bass in (False, True):
                    lines[bar][bass] += (max(ledger_lines(pitch, bass) for pitch in note.pitches)
                                         * min(1, (note.end - note.start) / QUARTER))
                    resting[bar] = False
    # Bars of rest before the first note have its clef
    first = resting.index(False) if False in resting else 0

    def cheapest(again: Optional[bool]) -> Tuple[float, List[bool]]:
        """Cost and clefs, with a given clef at the repeat if there is one."""
        costs = [0.0 if bass == usual_bass else FIRST_CLEF for bass in (False, True)]
        came_from = []
        for idx, (bar, after_rest) in enumerate(zip(lines[first:], [False, *resting[first:]]), first):
            change = CLEF_AFTER_REST if after_rest else CLEF_CHANGE
            # If both are equal, change as late as possible
            origin = [(not bass) if costs[not bass] + change <= costs[bass] else bass for bass in (False, True)]
            costs = [costs[origin[bass]] + change * (origin[bass] != bass) + bar[bass] for bass in (False, True)]
            if again is not None and idx == max(first, repeat or 0):
                costs[not again] = float('inf')
            came_from.append(origin)
        if again is not None:
            costs[not again] += CLEF_CHANGE
        path = [costs[True] < costs[False]]
        for origin in reversed(came_from[1:]):
            path.append(origin[path[-1]])
        return min(costs), path[-1:] * first + path[::-1]

    return min((cheapest(again) for again in ((None,) if repeat is None else (False, True))), key=lambda way: way[0])[1]


def join_guitars(lines: List[List[Span]]) -> List[List[Span]]:
    """Join lines for one player: any that share a rhythm, but no more than two rhythms, and only within reach."""
    players: List[Tuple[List[Span], List[Set[int]]]] = []  # Notes, and the starts of each rhythm
    for line in lines:
        starts = {note.start for note in line}
        for idx, (notes, rhythms) in enumerate(players):
            known = any(len(starts & other) >= SAME_RHYTHM * min(len(starts), len(other)) for other in rhythms)
            together = sorted([*notes, *line])
            if (known or len(rhythms) < 2) and playable_chords(together):
                players[idx] = together, rhythms if known else [*rhythms, starts]
                break
        else:
            players.append((line, [starts]))
    return [notes for notes, _ in players]


def playable_chords(notes: List[Span]) -> bool:
    """Whether a guitar can play all of these notes (sorted by start), going by their number and span."""
    sounding: List[Span] = []
    for note in notes:
        sounding = [other for other in sounding if other.end > note.start + SHIFT] + [note]
        pitches = [other.pitch for other in sounding]
        if len(pitches) > GUITAR_NOTES or max(pitches) - min(pitches) > GUITAR_SPAN:
            return False
    return True


def two_voices(notes: List[ScoreNote], bars: List[int]) -> List[List[ScoreNote]]:
    """Write the lines of a staff as at most two voices, cutting notes that ring into the next one.

    Each bar of a line goes into one voice. Of all ways to do that, take the one that costs least: sound that is cut off, and
    the second voice, which makes a bar harder to read.

    Args:
        notes: Notes of all lines, sorted by start and end
        bars: Start of each bar

    Returns:
        One or two voices, the upper one first
    """
    mark_held(notes)
    starts = [note.start for note in notes]
    voices: Tuple[List[ScoreNote], List[ScoreNote]] = ([], [])
    for bar, following in zip(bars, [*bars[1:], None]):
        in_bar = notes[bisect_left(starts, bar):bisect_left(starts, following) if following is not None else None]
        best = None
        for layers in layer_choices(in_bar):
            cost = SECOND_VOICE if layers[1] else 0.0
            if all(layers) and mean(n.pitches[0] for n in layers[0]) < mean(n.pitches[0] for n in layers[1]):
                cost += CROSSED_VOICES
            cost += sum(cutting_cost(voice[-1:] + layer) for voice, layer in zip(voices, layers))
            if best is None or cost < best[0]:
                best = cost, layers
        assert best is not None
        for voice, layer in zip(voices, best[1]):
            for start, group in groupby(layer, lambda note: note.start):
                together = list(group)
                chord = max(together, key=lambda note: note.end)
                chord.pitches = sorted({note.pitches[0] for note in together})
                chord.strum = next((note.strum for note in together if note.strum), '')
                chord.fermata = any(note.fermata for note in together)
                chord.pedal = max(note.pedal for note in together)
                chord.levels = max(note.levels[0] for note in together), max(note.levels[1] for note in together)
                if voice:
                    cut(voice[-1], start)
                voice.append(chord)
    return [voice for voice in voices if voice]


def layer_choices(notes: List[ScoreNote]) -> Iterator[List[List[ScoreNote]]]:
    """Every way to give each line of a bar to one of two voices. Notes are sorted by start."""
    lines = sorted({note.line for note in notes})
    for choice in product((0, 1), repeat=len(lines)):
        voice_of = dict(zip(lines, choice))
        yield [[note for note in notes if voice_of[note.line] == number] for number in (0, 1)]


def mark_held(notes: List[ScoreNote]):
    """Find the notes that are really held, and don't just ring, in place. Notes are sorted by start and end."""
    starts = [note.start for note in notes]
    longest = max((note.end - note.start for note in notes), default=0)
    for note in notes:
        # A bass below a melody outlasts notes that began with it or later. Notes of an arpeggio end in the order they
        # began, except where the game needs a voice again: such a note begins while another rings.
        earlier = notes[bisect_left(starts, note.start - longest):bisect_left(starts, note.start)]
        note.held = (any(other.end < note.end for other in notes[bisect_left(starts, note.start):bisect_left(starts, note.end)])
                     and not any(note.start < other.end < note.end for other in earlier))


def cutting_cost(notes: List[ScoreNote]) -> float:
    """What is lost, in quarter notes, by writing notes (sorted by start) as one voice. Ringing notes lose little."""
    held = ringing = 0.0
    following = None
    for _, group in groupby(reversed(notes), lambda note: note.start):
        chord = list(group)
        end = max(note.end for note in chord)
        if following is not None:
            end = min(end, following)
        for note in chord:
            if note.held or note.end < end:
                held += abs(note.end - end)
            else:
                ringing += note.end - end
        following = chord[0].start
    return held / QUARTER + min(MOST_RINGING, RINGING * ringing / QUARTER)


def cut(note: ScoreNote, end: int):
    """End a note at the next one if it lasts longer, in place."""
    if note.end > end:
        first, last = note.levels
        start, stop = note.change or (note.start, note.end)
        done = min(1, max(0, end - start) / (stop - start)) if stop > start else end > start
        note.levels = first, round(first + (last - first) * done)
        note.end, note.ringing, note.slurred = end, True, False


def mark_strums(part: Part):
    """Keep the strum signs on the first chords of a passage, and write "simile" after them."""
    for staff in part.staves:
        for voice in staff.voices:
            run = 0
            for note in voice:
                if len(note.pitches) == 1:
                    note.strum = ''
                    continue
                run = run + 1 if note.strum else 0
                if run > STRUM_SIGNS:
                    note.strum = ''
                if run == STRUM_SIGNS + 1:
                    part.marks.append(Mark(note.start, 3, 'words', 'simile'))


def mark_ringing(part: Part):
    """Write the direction for notes held into the next where the first passage of them begins."""
    times = sorted({note.start for staff in part.staves for voice in staff.voices for note in voice if note.ringing})
    first = next((a for a, b in zip(times, times[RINGING_NOTES - 1:]) if b - a <= QUARTER * 4), None)
    if first is not None:
        part.marks.append(Mark(first, 3, 'words', part.ring))


def mark_instruments(part: Part, repeat: Optional[int]):
    """Write the instrument at each change, if the part (a voice of the game) has several.

    Where they alternate quickly, the passage gets one text with all of them.

    Args:
        part: A quantized part
        repeat: Time at which a repeated section starts
    """
    notes = sorted((note for voice in part.voices for note in voice), key=lambda n: n.start)
    runs = [(instrument, next(run).start) for instrument, run in groupby(notes, lambda note: note.instrument)]
    if len(runs) < 2:
        return
    starts = [start for _, start in runs] + [notes[-1].end]
    texts: Dict[int, str] = {}
    first = 0
    while first < len(runs):
        last = first + 1  # After the passage
        while last < len(runs) and starts[last + 1] - starts[last - 1] <= ALTERNATING:
            last += 1
        if last - first < ALTERNATIONS:
            last = first + 1
        names = [instrument_name(*i) for i, _ in Counter(i for i, _ in runs[first:last]).most_common()]
        if len(names) > 1:
            # On lines of their own, so that they don't run off the page
            names[ALTERNATING_NAMES:] = ['others'] if len(names) > ALTERNATING_NAMES else []
            texts[starts[first]] = '\n'.join(['alternating:', *names])
        else:
            texts[starts[first]] = names[0]
        first = last
    if repeat is not None:
        # The instrument at the end may be another one
        again = next((note.start for note in notes if note.start >= repeat), None)
        if again is not None:
            text = texts[max(time for time in texts if time <= again)]
            if text != texts[max(texts)]:
                texts[again] = text
    part.marks += [Mark(time, 3, 'words', text) for time, text in texts.items()]


def mark_echo(part: Part):
    """Write where echoes that are left out begin and end."""
    notes = sorted((note for staff in part.staves for voice in staff.voices for note in voice), key=lambda n: n.start)
    now = False
    for echoed, run in groupby(notes, lambda note: note.echoed):
        passage = list(run)
        if echoed != now and (echoed or passage[-1].end - passage[0].start >= NO_ECHO):
            part.marks.append(Mark(passage[0].start, 3, 'words', 'with echo' if echoed else 'no echo'))
            now = echoed
