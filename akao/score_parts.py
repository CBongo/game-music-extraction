"""
Parts of a score: the notes of a song by the instruments that play them.

The games' voices are channels of the sound chip, and one voice can play several instruments. arrange_parts() gives each
instrument as many parts as it has notes at the same time, and puts those of a piano or guitar together again as chords.
"""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field, replace
from heapq import heappop, heappush
from itertools import groupby, product
from statistics import mean, median
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from format_base import GM_INSTRUMENTS

QUARTER = 96  # MIDI ticks per quarter note; also the MusicXML divisions value
SHIFT = 8  # Echo voices and some loops run up to this many ticks late

TWO_STAVES = {*range(1, 9), *range(16, 21), 46}  # Pianos, harpsichord, clavi, celesta, organs, harp
GUITARS = range(24, 32)
GUITAR_NOTES, GUITAR_SPAN = 6, 28  # Most notes in a chord, and semitones between its lowest and highest
# GM program -> direction for notes cut at the next one: by pedal, or with the fingers if there is none
RING = {**dict.fromkeys((*range(1, 6), 8), 'con pedale'), **dict.fromkeys((6, 7, *range(16, 21)), 'legatissimo'),
        **dict.fromkeys(GUITARS, 'let ring'), 46: 'l.v.'}
SECOND_VOICE, CROSSED_VOICES = 1.0, 0.5  # Cost of a bar with two voices, and with the higher one below, in quarter notes cut
RINGING, MOST_RINGING = 0.25, 0.75  # Cost of cutting notes that ring, compared with held ones, and its limit: they alone need no second voice
RINGING_NOTES = 3  # As many cut notes within a whole note get the direction
SAME_RHYTHM = 0.6  # Guitar lines have one rhythm if this part of the shorter one's notes start together

# GM program -> semitones from the written to the sounding note, and sharps added to the key signature
TRANSPOSITIONS: Dict[int, Tuple[int, int]] = {
    56: (-2, 2), 59: (-2, 2), 71: (-2, 2), 64: (-2, 2), 66: (-14, 2),  # Trumpets, clarinet, soprano and tenor sax in Bb
    65: (-9, 3), 67: (-21, 3),  # Alto and baritone sax in Eb
    60: (-7, 1), 69: (-7, 1),  # French horn and English horn in F
    72: (12, 0), 8: (12, 0), 13: (12, 0), 9: (24, 0),  # Piccolo, celesta, xylophone, glockenspiel
    43: (-12, 0), **dict.fromkeys(range(32, 40), (-12, 0)), **dict.fromkeys(GUITARS, (-12, 0)),
}
BASSES = {43, *range(32, 40)}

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
    'Contrabass': 'Cb.', 'Instrument': 'Inst.',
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
    instrument: str = ''  # The game's own number, as text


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
    held: bool = False  # Outlasts other notes on the staff
    ringing: bool = False  # Cut at the next note, but held into it by the game
    slur: str = ''  # 'start' or 'stop' if a written slur begins or ends here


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
    ring: str = ''  # Direction for notes held into the next. If set, a staff has two voices at most
    lower: Optional['Part'] = None  # Lower staff of a keyboard instrument; its marks are on the upper one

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
    instruments: Dict[Tuple[int, str], List[Span]] = defaultdict(list)
    result = []
    for part in parts:
        if part.percussion:
            result.append((SCORE_ORDER.index(None), replace(part, abbreviation=ABBREVIATIONS['Drums'])))
            continue
        for span in part.notes:
            instruments[span.program, '' if span.program else span.instrument].append(span)

    for (program, number), spans in sorted(instruments.items()):
        name = GM_INSTRUMENTS[program] if program else f"Instrument {number}"
        lines = divide(spans)
        if program in RING:
            lines = [[note._replace(voice=idx) for note in line] for idx, line in enumerate(lines)]
        if program in TWO_STAVES and len(lines) > 1:
            players = [keyboard_staves(lines, bars)]
        else:
            players = [Part('', line) for line in (join_guitars(lines) if program in GUITARS else lines)]
        for idx, player in enumerate(players, 1):
            suffix = '' if len(players) == 1 else f" #{idx}" if any(c.isdigit() for c in name) else f" {idx}"
            for staff in player.staves:
                staff.name, staff.program = name + suffix, program
                staff.abbreviation = abbreviate(name) + suffix
                staff.ring = RING.get(program, '')
                staff.transposition = TRANSPOSITIONS.get(program, (0, 0))
                if program in TRANSPOSITIONS and program not in BASSES and len(player.staves) == 1:
                    staff.clef = ('G', '2', 0)
            result.append((SCORE_ORDER.index(program) if program else len(SCORE_ORDER), player))
    return [part for _, part in sorted(result, key=lambda item: item[0])]


def abbreviate(name: str) -> str:
    """Short instrument name for all systems after the first."""
    words = [ABBREVIATIONS.get(word) or (word if len(word) <= 5 else f"{word[:4]}.") for word in name.split()]
    return ABBREVIATIONS.get(name) or ' '.join(words)


def divide(spans: List[Span]) -> List[List[Span]]:
    """Share the notes of an instrument among as few players as can each play one note at a time.

    A player follows one voice of the game where possible, and takes over notes of others close to their last one.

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

    ends: List[int] = []
    count = 0
    for note in notes:
        if ends and ends[0] <= note.start + SHIFT:
            heappop(ends)
        heappush(ends, note.end)
        count = max(count, len(ends))

    lines: List[List[Span]] = [[] for _ in range(count)]
    last_of_voice = {note.voice: note.start for note in notes}
    seat: Dict[int, int] = {}  # Voice -> the line that played it last
    for _, chord in groupby(notes, lambda note: note.start):
        # Voices that keep their player come first
        for note in sorted(chord, key=lambda n: (n.voice not in seat, -n.pitch)):
            free = [i for i, line in enumerate(lines) if not line or line[-1].end <= note.start + SHIFT]

            idx = seat.get(note.voice)
            if idx not in free:
                waiting = {seat[v] for v in seat if v != note.voice and last_of_voice[v] > note.start}  # For their voices
                idx = min((i in waiting, abs(lines[i][-1].pitch - note.pitch) if lines[i] else 0, i) for i in free)[2]
            line = lines[idx]
            if line:
                last = line[-1]
                line[-1] = last._replace(end=min(last.end, note.start), slurred=last.slurred and last.voice == note.voice)
            line.append(note)
            seat[note.voice] = idx
    return sorted(lines, key=lambda line: -median(note.pitch for note in line))


def keyboard_staves(lines: List[List[Span]], bars: List[int]) -> Part:
    """Put the lines of a keyboard instrument on two staves, each whole bar of a line on the one nearest to it."""
    hands: Tuple[List[Span], List[Span]] = ([], [])
    for line in lines:
        hand = median(note.pitch for note in line) < 60
        remaining = iter([*bars[1:], None])
        bar_end = next(remaining)
        in_bar: Dict[Optional[int], List[Span]] = defaultdict(list)
        for note in line:
            while bar_end is not None and note.start >= bar_end:
                bar_end = next(remaining)
            in_bar[bar_end].append(note)
        for notes in in_bar.values():
            pitch = mean(note.pitch for note in notes)
            if abs(pitch - 60) > 3:
                hand = pitch < 60
            hands[hand].extend(notes)
    upper, lower = (Part('', sorted(hand)) for hand in hands)
    if not upper.notes or not lower.notes:
        return upper if upper.notes else lower
    upper.clef, lower.clef, upper.lower = ('G', '2', 0), ('F', '4', 0), lower
    return upper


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
    starts = [note.start for note in notes]
    longest = max((note.end - note.start for note in notes), default=0)
    for note in notes:
        # A bass below a melody outlasts notes that began with it or later. Notes of an arpeggio end in the order they
        # began, except where the game needs a voice again: such a note begins while another rings.
        earlier = notes[bisect_left(starts, note.start - longest):bisect_left(starts, note.start)]
        note.held = (any(other.end < note.end for other in notes[bisect_left(starts, note.start):bisect_left(starts, note.end)])
                     and not any(note.start < other.end < note.end for other in earlier))

    voices: Tuple[List[ScoreNote], List[ScoreNote]] = ([], [])
    for bar, following in zip(bars, [*bars[1:], None]):
        lines: Dict[int, List[ScoreNote]] = defaultdict(list)
        for note in notes[bisect_left(starts, bar):bisect_left(starts, following) if following is not None else None]:
            lines[note.line].append(note)
        best = None
        for choice in product((0, 1), repeat=len(lines)):
            layers = [sorted((note for line, layer in zip(lines.values(), choice) if layer == number for note in line),
                             key=lambda note: note.start) for number in (0, 1)]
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
                chord.levels = max(note.levels[0] for note in together), max(note.levels[1] for note in together)
                if voice:
                    cut(voice[-1], start)
                voice.append(chord)
    return [voice for voice in voices if voice]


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
        note.levels = first, round(first + (last - first) * (end - note.start) / (note.end - note.start))
        note.end, note.ringing, note.slurred = end, True, False


def mark_ringing(part: Part):
    """Write the direction for notes held into the next where the first passage of them begins."""
    times = sorted({note.start for staff in part.staves for voice in staff.voices for note in voice if note.ringing})
    first = next((a for a, b in zip(times, times[RINGING_NOTES - 1:]) if b - a <= QUARTER * 4), None)
    if first is not None:
        part.marks.append(Mark(first, 3, 'words', part.ring))
