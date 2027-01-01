"""Estimate the chords of a song from its notes, for the chord symbols of a score."""
from collections import defaultdict
from typing import Dict, List, NamedTuple, Optional, Tuple

# Kind, in MusicXML's words if it has one -> semitones above the root, and what it costs for being less usual than a triad
KINDS: Dict[str, Tuple[Tuple[int, ...], float]] = {
    'major': ((0, 4, 7), 0), 'minor': ((0, 3, 7), 0),
    'dominant': ((0, 4, 7, 10), 0.25), 'minor-seventh': ((0, 3, 7, 10), 0.25), 'major-seventh': ((0, 4, 7, 11), 0.25),
    'diminished': ((0, 3, 6), 0.3), 'augmented': ((0, 4, 8), 0.4),
    'half-diminished': ((0, 3, 6, 10), 0.4), 'diminished-seventh': ((0, 3, 6, 9), 0.4),
    'seventh-suspended-fourth': ((0, 5, 7, 10), 0.5),  # MusicXML has no kind for it
    'suspended-fourth': ((0, 5, 7), 0.4), 'suspended-second': ((0, 2, 7), 0.4),
    'power': ((0, 7), 0.4),
}
CHANGE = (0.7, 0.5, 0.3)  # Cost of a new chord within a half bar, in the middle of a bar and at a barline
BRIEF = 0.8  # Cost of a chord that lasts one beat: more often the bass leads to the next one
OUTSIDE = 1.0  # Cost of a beat of notes that aren't in the chord
FOURTH_NOTE = 0.08  # Cost of a beat of a chord of four notes, so that it doesn't stand for two triads in turn
MOST = 0.6  # Share of the sound that a chord must have
ABSENT = 0.05  # A note of the chord with a smaller share of the sound isn't really there
MISSING = (0.8, 0.6, 0.1, 0.8)  # Cost of a missing root, third, fifth and seventh
ROOT_IN_BASS = 0.6  # Bonus for each beat
STRANGE_BASS = 0.4  # Cost of each beat with a bass note outside the chord
NO_CHORD = 0.3  # What each beat of sound is worth without a chord
LONGEST = 8  # Beats that are judged as a whole. A chord can last longer


class Beat(NamedTuple):
    start: int
    length: int
    strength: int  # 2 at a barline, 1 in the middle of a bar, 0 elsewhere


class Chord(NamedTuple):
    start: int
    root: int  # Pitch class
    kind: str  # As in KINDS, or 'none'
    bass: Optional[int] = None  # Pitch class, if it isn't the root


def estimate_chords(notes: List[Tuple[int, int, int]], beats: List[Beat]) -> List[Chord]:
    """Divide a song into chords.

    A chord is judged by all its beats together, because arpeggios and melodies seldom have all of it at once. The best division is the
    one in which the notes belong to their chords and the chords change rarely, and rather at barlines.

    Args:
        notes: (start, end, pitch) of the pitched notes, in any order
        beats: All beats of the song, in order

    Returns:
        The chord changes. The kind is 'none' where the notes are no chord
    """
    if not beats:
        return []
    weights = [[0.0] * 12 for _ in beats]  # Beats of sound of each pitch class
    lowest: List[Dict[int, int]] = [defaultdict(int) for _ in beats]
    notes = sorted(notes)
    first = 0
    for start, end, pitch in notes:
        while first < len(beats) - 1 and beats[first].start + beats[first].length <= start:
            first += 1
        for number in range(first, len(beats)):
            beat = beats[number]
            overlap = min(end, beat.start + beat.length) - max(start, beat.start)
            if overlap <= 0:
                break
            weights[number][pitch % 12] += overlap / beat.length
            lowest[number][pitch] += overlap
    basses = [min((p for p, ticks in low.items() if ticks * 4 >= beat.length), default=None) for low, beat in zip(lowest, beats)]
    # The top of an arpeggio is no bass note
    near = [min((b for b in basses[max(0, i - 3):i + 4] if b is not None), default=0) for i in range(len(basses))]
    basses = [bass if bass is not None and bass <= low + 9 else None for bass, low in zip(basses, near)]
    # However many voices play, a beat counts as one
    weights = [[w / max(1.0, sum(beat)) for w in beat] for beat in weights]

    best: List[Tuple[float, int, int, str]] = [(0.0, 0, 0, 'none')]  # Up to each beat: score, start of the last chord, root, kind
    for end in range(1, len(beats) + 1):
        options = []
        profile, bass = [0.0] * 12, [0] * 12
        for start in range(end - 1, max(-1, end - 1 - LONGEST), -1):
            profile = [a + b for a, b in zip(profile, weights[start])]
            low = basses[start]
            if low is not None:
                bass[low % 12] += 1
            change = (CHANGE[beats[start].strength] if start else 0) + BRIEF * (end - start == 1 < len(beats))
            score, root, kind = judge(profile, bass)
            options.append((best[start][0] - change + score, start, root, kind))
        best.append(max(options))

    chords: List[Chord] = []
    end = len(beats)
    while end:
        _, start, root, kind = best[end]
        heard = [basses[i] % 12 for i in range(start, end) if basses[i] is not None]
        bass_note = max(set(heard), key=lambda pc: (heard.count(pc), -heard.index(pc))) if heard else None
        inverted = kind != 'none' and bass_note not in (None, root) and heard.count(bass_note) * 2 > end - start
        chords.append(Chord(beats[start].start, root, kind, bass_note if inverted else None))
        end = start
    chords.reverse()
    return [chord for i, chord in enumerate(chords) if not i or chord[1:] != chords[i - 1][1:]]


def judge(profile: List[float], bass: List[int]) -> Tuple[float, int, str]:
    """The best chord for some beats together, as (score, root, kind).

    Args:
        profile: Beats of sound of each pitch class
        bass: In how many beats each pitch class is the lowest
    """
    total, low = sum(profile), sum(bass)
    best = (NO_CHORD * total, 0, 'none')
    if not total:
        return best
    for root in range(12):
        if profile[root] < ABSENT * total and not bass[root]:
            continue  # Without its root, it sounds like another chord
        for kind, (steps, cost) in KINDS.items():
            if not {3, 4} & set(steps) and max(profile[(root + 3) % 12], profile[(root + 4) % 12]) >= ABSENT * total:
                continue
            inside = [profile[(root + step) % 12] for step in steps]
            if sum(inside) < MOST * total:
                continue
            score = total - (1 + OUTSIDE) * (total - sum(inside)) - cost - FOURTH_NOTE * total * (len(steps) > 3)
            names = (0, 2) if kind == 'power' else range(len(steps))
            score -= sum(MISSING[name] for name, share in zip(names, inside) if share < ABSENT * total)
            score += ROOT_IN_BASS * bass[root] - STRANGE_BASS * (low - sum(bass[(root + step) % 12] for step in steps))
            if score > best[0]:
                best = (score, root, kind)
    return best
