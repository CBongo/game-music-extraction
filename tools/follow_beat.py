"""Find the written rhythm of a song that was played freely, for midi_scores.py (gme-9rr.74).

A song that somebody played live, such as "In Zanarkand" of Final Fantasy X, has a steady tempo in its data, but the notes don't keep to it. Each
pause moves everything after it off the barlines. This gives each onset a place in the written music, and the time in between follows.
"""
from bisect import bisect_left, bisect_right
from statistics import median
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

TOGETHER = 5 / 48  # Quarter notes. Notes that start within this time are one chord
OVERLAP = 1 / 6  # Quarter notes. A key can be let go so long after the next one is struck
GRACE = 0.3  # Quarter notes. Onsets this close before another one can be grace notes or the start of a rolled chord
HELD = 1 / 4  # Quarter notes. A note that lasts so much longer than written has a fermata
AROUND = 4  # Notes before and after it to compare with
SHORTEST_HELD = 1  # Quarter notes. And it is at least this long
# Costs
UNEVEN, UNEVEN_PER_QUARTER = 2 / 48, 0.04  # Usual inaccuracy of a gap, in quarter notes: at least, and more for each quarter note of it
PAUSE = 2  # An eighth or longer note that is held, instead of the square of the inaccuracy, and
PAUSE_PER_QUARTER = 4  # for each quarter note that it is held
OFF_BEAT = 2  # Onset on a sixteenth between the eighths
GRACE_COST = 2  # Onset that isn't counted
MISSED_BAR = 2  # A pedal change that isn't at a barline. Pianists change it with the harmony
PICKUP = 3  # The song starts inside a bar
SLOWER = 1.1  # Least pace at the end of a ritardando
NEW_PACE = 1.5  # For each step to the next of these
PACES = [0.9, 0.95, 1, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3]  # Played length of a note, compared with the tempo in the file


class Beats(NamedTuple):
    played: List[float]  # Quarter notes in the file, of the onsets that have a place in a bar
    written: List[float]  # Their places in the score
    held: List[float]  # Places in the score of onsets with a fermata
    paces: List[float]  # Of the time before each onset, see PACES

    def place(self, time: float) -> float:
        """The place in the score of any time in the file."""
        idx = bisect_right(self.played, time) - 1
        if idx < 0:
            return max(0.0, self.written[0] + time - self.played[0])
        if idx + 1 == len(self.played):
            return self.written[-1] + time - self.played[-1]
        start, end = self.played[idx], self.played[idx + 1]
        first, last = self.written[idx], self.written[idx + 1]
        if time - start <= TOGETHER:
            return first
        if end - time <= GRACE:  # As close to the next onset as it was played
            return max(first, last - (end - time))
        return first + (last - first) * (time - start) / (end - start)

    def end(self, start: float, release: float, lift: Optional[float]) -> float:
        """The place in the score where a note ends.

        Args:
            start, release: Times in the file at which the key goes down and up
            lift: Time at which the pedal is let go, if it is down at the release. The note sounds until then, but is written up to the next one
        """
        first = self.place(start)
        idx = bisect_left(self.played, release - OVERLAP)
        while idx < len(self.played) and self.written[idx] <= first:
            idx += 1
        following = self.written[idx] if idx < len(self.played) else float('inf')
        end = self.place(release if lift is None else lift)
        if lift is not None or idx < len(self.played) and self.played[idx] <= release:
            end = min(end, following)
        end = end if end == following else round(end * 2) / 2
        return end if end > first else min(following, first + 0.5)

    def leads_to(self, start: float) -> Optional[float]:
        """For a note that has no place of its own, the onset that it leads to."""
        idx = bisect_left(self.played, start - TOGETHER)
        after = bisect_right(self.played, start)
        return self.played[after] if idx == after < len(self.played) else None

    def slowing(self) -> List[Tuple[float, float]]:
        """(place in the score, pace) of the steps by which the song slows down at the end, or nothing."""
        steps: List[Tuple[float, float]] = []
        for place, pace, before in zip(self.written[::-1], self.paces[::-1], [*self.paces[-2::-1], 1]):
            if pace < before or pace <= 1:
                break
            if pace > before:
                steps.append((place, pace))
        # Pauses are no ritardando
        slower = steps and steps[0][1] >= SLOWER and not any(place >= steps[-1][0] for place in self.held)
        return steps[::-1] if slower else []


def follow_beat(starts: Sequence[float], bar: float, pedal: Sequence[float] = (), loop: Optional[Tuple[float, float]] = None) -> Beats:
    """Give every onset a place in the score: the cheapest one that makes the gaps even and puts pedal changes and the loop on barlines.

    Args:
        starts: Starts of the notes, in quarter notes
        bar: Length of a bar in quarter notes
        pedal: Times at which the pedal is let go
        loop: Start and end of the loop. Both are on barlines

    Returns:
        The places of the onsets, and of the end of the loop
    """
    barlines = list(loop or ())
    onsets: List[float] = []
    for start in sorted([*starts, *barlines]):
        if not onsets or start - onsets[-1] > TOGETHER:
            onsets.append(start)
    fixed = {onsets[bisect_right(onsets, time) - 1] for time in barlines}
    lifts = sorted(pedal)
    changes = {time for time in onsets if bisect_left(lifts, time - 2 * TOGETHER) < bisect_right(lifts, time + TOGETHER)}
    steps = round(bar * 4)  # Sixteenths in a bar

    def place_cost(idx: int, place: int) -> float:
        if onsets[idx] in fixed:
            return float('inf') if place else 0
        return OFF_BEAT * (place % 2) + MISSED_BAR * (onsets[idx] in changes and place != 0)

    def gap_cost(gap: float, length: float) -> float:
        late = gap - length
        cost = (late / (UNEVEN + UNEVEN_PER_QUARTER * length)) ** 2
        return min(cost, PAUSE + PAUSE_PER_QUARTER * late) if late > 0 and length >= 0.5 else cost

    # For each onset: (place in the bar, pace) -> cost, the onset before, its place and pace, and the sixteenths since
    normal = PACES.index(1)
    ways: List[Dict[Tuple[int, int], Tuple[float, int, Tuple[int, int], int]]] = [
        {(place, normal): (PICKUP * (place > 0) + place_cost(0, place), -1, (0, 0), place) for place in range(steps)}]
    for idx in range(1, len(onsets)):
        best: Dict[Tuple[int, int], Tuple[float, int, Tuple[int, int], int]] = {}
        for before in range(idx - 1, -1, -1):
            skipped = onsets[before + 1:idx]
            if skipped and (onsets[idx] - skipped[0] > GRACE or fixed & set(skipped)):
                break
            gap = onsets[idx] - onsets[before]
            # Cheapest way to each place and pace, before the next note
            arrivals: Dict[Tuple[int, int], Tuple[float, Tuple[int, int]]] = {}
            for state, way in ways[before].items():
                for pace in range(max(0, state[1] - 1), min(len(PACES), state[1] + 2)):
                    cost = way[0] + NEW_PACE * (pace != state[1])
                    if cost < arrivals.get((state[0], pace), (float('inf'),))[0]:
                        arrivals[state[0], pace] = cost, state
            for length in range(max(1, round(gap * 3)), round(gap * 4.4) + 2):
                # The last note rings for as long as the player likes
                last = loop and idx == len(onsets) - 1
                costs = [(abs(gap - length / 4) if last else gap_cost(gap, length / 4 * pace)) + GRACE_COST * len(skipped) for pace in PACES]
                for (place, pace), (so_far, state) in arrivals.items():
                    new = (place + length) % steps, pace
                    total = so_far + costs[pace] + place_cost(idx, new[0])
                    if total < best.get(new, (float('inf'),))[0]:
                        best[new] = total, before, state, length
        ways.append(best)

    idx, state = len(onsets) - 1, min(ways[-1], key=lambda state: ways[-1][state][0])
    chosen = []
    while idx >= 0:
        _, before, previous, length = ways[idx][state]
        chosen.append((onsets[idx], length / 4, PACES[state[1]]))
        idx, state = before, previous
    played, written, paces, position = [], [], [], 0.0
    for time, length, pace in reversed(chosen):
        position += length
        played.append(time)
        written.append(position)
        paces.append(pace)
    # Played length of each gap, compared with the written one. A held note is longer than those around it
    ratios = [(b - a) / (d - c) for a, b, c, d in zip(played, played[1:], written, written[1:])]
    held = []
    for idx, ratio in enumerate(ratios):
        usual = median(ratios[max(0, idx - AROUND):idx + AROUND + 1])
        length = written[idx + 1] - written[idx]
        if length >= SHORTEST_HELD and length * (ratio - usual) >= HELD:
            held.append(written[idx])
    return Beats(played, written, held, paces)
