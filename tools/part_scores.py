#!/usr/bin/env python3
"""Write each part of a score as a file of its own, shortened with repeats and voltas (gme-9rr.62).

All staves of a score repeat together, so little of it can be folded; a single part shrinks far more. Works on the
MusicXML files of all extractors here, best on those made with --patch-based-tracks:

    python tools/part_scores.py "akao/xml/06 Terra.musicxml"

writes "akao/xml/parts/06 Terra/1 Grand Piano.musicxml" and so on. Bars keep the numbers of the full score.

Folded are sections of whole bars that come again at once with the same notes, marks, clefs, key, metre and tempo:

- of four bars or more, played at least twice
- of two or three bars, at least three times, and single bars, at least four times
- of four bars or more with another ending: voltas

A tie, slur, slide or hairpin never crosses a repeat sign. Repeats can't be nested, so if there are any within the main loop
of the song, that becomes a D.S. (or D.C.), "with repeats". MuseScore prints this, but plays the jump only if its import
preference to infer text types is on, and then without the repeats.

Every file is unfolded again and compared with the score before it is written.
"""

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple, Optional

SIGN_COST = 2  # Bars that a pair of repeat signs must save to be worth reading
MISPLACED = 0.5  # The same for a section that doesn't start 4, 8, ... bars after the start of the loop
MIN_PASSES = {1: 4, 2: 3, 3: 3}  # For short sections; others need two
MIN_VOLTA_SECTION = 4
MIN_COMMON = 3  # Bars before the voltas
MAX_ENDING = 4
SEGNO = "\U0001D10B"
STAFF_MM = 7.0
ECHO = ("with echo", "no echo")
QUARTERS = """<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>100</per-minute>
</metronome></direction-type><sound tempo="100"/></direction>"""
LASTING = ("clef", "key", "time", "tempo", "swing")  # Written even in a bar of rests. The other kinds of marks wait for the next note


class Fold(NamedTuple):
    """Bars start to end, written as one section."""
    start: int
    end: int
    length: int  # Of the section, with its first ending
    passes: int
    ending: int = 0  # Bars of the first ending
    last_ending: int = 0


@dataclass
class Bar:
    """One bar of a part."""
    number: str
    implicit: bool
    content: list[ET.Element]
    setup: list[ET.Element]  # Attributes that stand only in the first bar
    marks: dict[str, ET.Element]  # Written at the start of the bar: the clefs, key, metre, tempo, dynamic in force from there
    after: dict[str, ET.Element]  # In force at its end
    rest: bool
    forward: bool
    backward: bool
    ticks: int = 0
    crossed: bool = False  # Something is held across its start
    before: dict[str, ET.Element] = field(default_factory=dict)  # In force from its start
    key: tuple = ()


def text_of(elem: Optional[ET.Element]) -> str:
    """The XML of an element without its layout."""
    return "" if elem is None else re.sub(r"\s*\n\s*", "", ET.tostring(elem, encoding="unicode")).strip()


def mark_kind(elem: ET.Element) -> Optional[str]:
    """The kind of mark that stays in force until the next of its kind, if a direction is one."""
    if elem.tag == "sound" and elem.get("tempo") or elem.find("sound[@tempo]") is not None:
        return "tempo"
    if elem.find("sound/swing") is not None:
        return "swing"
    if elem.find("direction-type/dynamics") is not None:
        return "dynamics"
    return "echo" if elem.findtext("direction-type/words") in ECHO else None


def lasting(elem: ET.Element, tempo: Optional[ET.Element]) -> ET.Element:
    """A mark as it is written at the start of a later bar. A change of tempo in words becomes a number.

    Args:
        elem: The mark
        tempo: The last tempo mark, for its beat
    """
    if mark_kind(elem) == "tempo" and elem.find("direction-type/metronome") is None:
        bpm = elem.get("tempo") or elem.find("sound").get("tempo")
        elem = deepcopy(tempo) if tempo is not None else ET.fromstring(QUARTERS)
        count, sound = elem.find("direction-type/metronome/per-minute"), elem.find("sound")
        count.text = str(round(float(count.text) * float(bpm) / float(sound.get("tempo"))))
        sound.set("tempo", bpm)
    elif elem.find("offset") is not None:
        elem = deepcopy(elem)
        elem.remove(elem.find("offset"))
    return elem


def value(kind: str, elem: ET.Element) -> str:
    """What two marks in force have in common if they mean the same."""
    return f"{float(elem.find('sound').get('tempo')):.0f}" if kind == "tempo" else text_of(elem)


def read_bars(part: ET.Element, first_part: ET.Element) -> list[Bar]:
    """Read a part. The tempo marks and "Swing" are in the first part of the score only."""
    bars: list[Bar] = []
    tempo: Optional[ET.Element] = None
    for measure, leader in zip(part, first_part, strict=True):
        elements = [] if part is first_part else [e for e in leader if e.tag in ("direction", "sound") and mark_kind(e) in ("tempo", "swing")]
        repeats = [e.get("direction") for e in measure.findall("barline/repeat")]
        elements += [e for e in measure if e.tag != "barline"]
        bar = Bar(measure.get("number", ""), measure.get("implicit") == "yes", [], [], {}, {},
                  all(note.find("rest") is not None for note in measure.iter("note")), "forward" in repeats, "backward" in repeats)
        started = False
        for elem in elements:
            if elem.tag == "attributes" and not started:
                for child in elem:
                    if child.tag in ("clef", "key", "time"):
                        bar.marks[f"clef {child.get('number', '1')}" if child.tag == "clef" else child.tag] = child
                    else:
                        bar.setup.append(child)
                continue
            kind = mark_kind(elem) if elem.tag in ("direction", "sound") else None
            begins = not started and elem.find("offset") is None
            if kind:
                bar.after[kind] = lasting(elem, tempo)
                tempo = bar.after[kind] if kind == "tempo" else tempo
            wedge = elem.find("direction-type/wedge")
            if begins and bars and wedge is not None and wedge.get("type") == "stop":
                bars[-1].content.append(elem)  # A hairpin up to the barline ends in the bar before
            elif begins and kind and (kind != "tempo" or elem.find("direction-type/metronome") is not None):
                bar.marks[kind] = elem
            else:
                bar.content.append(elem)
                started = started or elem.tag in ("note", "backup", "forward")
        first_voice = measure.findtext("note/voice")
        bar.ticks = sum(int(note.findtext("duration", "0")) for note in measure.findall("note")
                        if note.find("chord") is None and note.findtext("voice") == first_voice)
        bars.append(bar)

    force: dict[str, ET.Element] = {}
    held: set[tuple] = set()
    for bar in bars:
        bar.crossed = bool(held)
        force = force | bar.marks
        bar.before = force
        force = force | bar.after
        bar.after = force
        for elem in bar.content:
            pitch, voice = text_of(elem.find("pitch")), elem.findtext("voice")
            # Stops first: a note can end one tie or slur and begin the next
            signs = sorted((*(("tie", pitch, voice, e.get("type")) for e in elem.findall("tie")),
                            *(("slide", e.get("number"), voice, e.get("type")) for e in elem.iter("slide")),
                            *(("slur", e.get("number"), voice, e.get("type")) for e in elem.iter("slur")),
                            *(("wedge", "", "", e.get("type")) for e in elem.iter("wedge"))), key=lambda sign: sign[3] != "stop")
            for *sign, action in signs:
                (held.discard if action == "stop" else held.add)(tuple(sign))
        bar.key = (tuple(map(text_of, bar.content)), needed(bar))
    return bars


def needed(bar: Bar) -> tuple:
    """The marks that must be in force in a bar. Loudness doesn't matter where nothing is played."""
    return tuple((kind, value(kind, elem)) for kind, elem in sorted(bar.before.items()) if not bar.rest or kind.split()[0] in LASTING)


def find_folds(bars: list[Bar], cuts: set[int]) -> list[Fold]:
    """Find the sections to write once so that the part becomes as short as possible.

    Args:
        bars: The part
        cuts: Indexes of bars where a section must begin or end, if it would otherwise contain them
    """
    total = len(bars)
    names: dict[tuple, int] = {}
    keys = [names.setdefault(bar.key, len(names)) for bar in bars]
    silent = [bar.rest and not bar.marks for bar in bars]
    same = [[0] * (total + 1) for _ in range(total + 1)]  # Number of equal bars from two bars on
    for i in range(total - 1, -1, -1):
        for j in range(total - 1, i, -1):
            if keys[i] == keys[j]:
                same[i][j] = same[i + 1][j + 1] + 1

    written = [0]  # Bars up to each, with one for a row of rests
    for i in range(total):
        written.append(written[-1] + (not (silent[i] and i and bars[i - 1].rest)))

    def cost(start: int, end: int) -> int:
        return written[end] - written[start + 1] + 1 if end > start else 0

    clean = [not bar.crossed for bar in bars] + [True]
    limits, limit = [total] * (total + 1), total
    for i in range(total, -1, -1):
        limits[i] = limit
        if i in cuts:
            limit = i
    anchor = min(cuts - {total}, default=int(bars[0].implicit))

    best: list[float] = [0.0] + [float("inf")] * total
    chosen: list[Optional[Fold]] = [None] * (total + 1)
    for i in range(total):
        joined = silent[i] and i and bars[i - 1].rest and not chosen[i] and i not in cuts
        if best[i] + (not joined) < best[i + 1]:
            best[i + 1], chosen[i + 1] = best[i] + (not joined), None
        if not clean[i] or bars[i].implicit:
            continue
        signs = SIGN_COST + MISPLACED * ((i - anchor) % 4 > 0)
        for length in range(1, limits[i] - i):
            equal = same[i][i + length]
            if not equal or all(bar.rest for bar in bars[i:i + length]):
                continue
            options = [Fold(i, i + length * passes, length, passes)
                       for passes in range(MIN_PASSES.get(length, 2), equal // length + 2)]
            common = equal % length
            if length >= MIN_VOLTA_SECTION and common >= MIN_COMMON:
                passes = equal // length + 2
                # The voltas may begin before the notes differ, if something is held there
                while common >= MIN_COMMON and not clean[i + common]:
                    common -= 1
                ending, last = length - common, i + (passes - 1) * length + common
                if common >= MIN_COMMON and ending <= min(MAX_ENDING, common):
                    options += [Fold(i, last + bars_after, length, passes, ending, bars_after) for bars_after in range(1, ending + 1)]
            for fold in options:
                if fold.end > limits[i] or not clean[fold.end] or not clean[i + length]:
                    continue
                price = cost(i, i + length) + cost(fold.end - fold.last_ending, fold.end) + signs
                price += 0.1 * abs(fold.ending - fold.last_ending)
                if best[i] + price < best[fold.end]:
                    best[fold.end], chosen[fold.end] = best[i] + price, fold
    folds, end = [], total
    while end:
        fold = chosen[end]
        if fold:
            folds.append(fold)
        end = fold.start if fold else end - 1
    return folds[::-1]


def words(text: str, **sound: str) -> ET.Element:
    """Text above the staff."""
    direction = ET.Element("direction", placement="above")
    ET.SubElement(ET.SubElement(direction, "direction-type"), "words").text = text
    if sound:
        ET.SubElement(direction, "sound", sound)
    return direction


def barline(location: str, style: str = "", ending: tuple[str, str] = ("", ""), repeat: str = "", times: int = 2) -> ET.Element:
    """A repeat sign, the start or end of a volta, or both."""
    elem = ET.Element("barline", location=location)
    if style:
        ET.SubElement(elem, "bar-style").text = style
    if ending[0]:
        ET.SubElement(elem, "ending", number=ending[0], type=ending[1])
    if repeat:
        ET.SubElement(elem, "repeat", {"direction": repeat} | ({"times": str(times)} if times > 2 else {}))
    return elem


def write_bars(bars: list[Bar], folds: list[Fold], loop: Optional[tuple[int, int]]) -> list[ET.Element]:
    """Write the bars that remain, with their signs, as measures.

    Args:
        bars: The part
        folds: From find_folds()
        loop: Main loop of the song, as indexes of its first bar and the bar after it
    """
    begins, ends, texts, played_after = {}, {}, {}, {}
    written = set(range(len(bars)))
    jump = loop and any(loop[0] <= fold.start < loop[1] for fold in folds)
    if loop and not jump:
        begins[loop[0]], ends[loop[1] - 1] = [barline("left", "heavy-light", repeat="forward")], [barline("right", "light-heavy", repeat="backward")]
    for start, end, length, passes, ending, last_ending in folds:
        back, last = start + length - 1, end - last_ending
        written -= set(range(start + length, last))
        begins[start] = [barline("left", "heavy-light", repeat="forward")]
        numbers = ", ".join(map(str, range(1, passes))) if ending else ""
        ends[back] = [barline("right", "light-heavy", (numbers, "stop"), "backward", passes)]
        played_after.setdefault(start, []).append(back)
        if ending:
            begins.setdefault(back - ending + 1, []).append(barline("left", ending=(numbers, "start")))
            begins[last] = [barline("left", ending=(str(passes), "start"))]
            ends.setdefault(end - 1, []).append(barline("right", ending=(str(passes), "discontinue")))
            played_after.setdefault(last, []).append(back - ending)
        if passes > 2:
            texts[start] = f"Play {passes} times (bars {bars[start].number}\u2013{bars[end - 1].number})"
    if loop:
        turn = max(i for i in written if i < loop[1])  # The loop's last bar may be a folded one
        played_after.setdefault(loop[0], []).append(turn)

    # What is in force when a bar is reached, by reading on or jumping back. Bars of rests pass it on
    order = sorted(written)
    arriving: dict[int, list[dict[str, str]]] = {}
    leaving: dict[int, list[dict[str, str]]] = {}
    for _ in range(2):
        for position, i in enumerate(order):
            sources = order[position - 1:position] + played_after.get(i, [])
            arriving[i] = [state for source in sources for state in leaving.get(source, [])]
            own = {kind: value(kind, elem) for kind, elem in bars[i].after.items()}
            kept = [kind for kind in own if bars[i].rest and kind.split()[0] not in LASTING]
            leaving[i] = [own | {kind: state.get(kind, "") for kind in kept} for state in arriving[i] or [{}]]
            leaving[i] = [state for n, state in enumerate(leaving[i]) if state not in leaving[i][:n]]

    measures, resting = [], 0
    for position, i in enumerate(order):
        bar = bars[i]
        elem = ET.Element("measure", {"number": bar.number} | ({"implicit": "yes"} if bar.implicit else {}))
        elem.extend(begins.get(i, []))
        in_force = dict(needed(bar))
        marks = {kind: bar.before[kind] for kind, text in in_force.items()
                 if kind in bar.marks or any(state.get(kind) != text for state in arriving[i])}
        clefs = [mark for kind, mark in sorted(marks.items()) if kind.startswith("clef")]
        attributes = ET.Element("attributes")
        attributes.extend([e for e in bar.setup if e.tag == "divisions"] + [marks[kind] for kind in ("key", "time") if kind in marks])
        attributes.extend([e for e in bar.setup if e.tag == "staves"] + clefs + [e for e in bar.setup if e.tag == "transpose"])
        if resting:
            resting -= 1
        else:
            row = 0
            while position + row < len(order) and bars[order[position + row]].rest and not bars[order[position + row]].implicit \
                    and not any(e.tag in ("direction", "sound") for e in bars[order[position + row]].content) \
                    and (not row or not (bars[order[position + row]].marks or order[position + row] in begins
                                         or order[position + row - 1] in ends)):
                row += 1
            if row > 1:
                ET.SubElement(ET.SubElement(attributes, "measure-style"), "multiple-rest").text = str(row)
                resting = row - 1
        if len(attributes):
            elem.append(attributes)
        if jump and i == loop[0] and i:
            sign = words(SEGNO, segno="segno")  # As text, because MuseScore draws the element very small
            sign.find("direction-type/words").set("font-size", "20")
            elem.append(sign)
        if i in texts:
            elem.append(words(texts[i]))
        elem.extend(marks[kind] for kind in ("swing", "tempo", "dynamics", "echo") if kind in marks)
        elem.extend(bar.content)
        if jump and i == turn:
            again = words("D.S.\nwith repeats", dalsegno="segno") if loop[0] else words("D.C.\nwith repeats", dacapo="yes")
            # From the middle of the bar, or it runs off the page
            again.insert(1, ET.Element("offset"))
            again[1].text = str(-(bar.ticks // 2))
            elem.append(again)
            if i not in ends:
                elem.append(barline("right", "light-heavy"))
        elem.extend(ends.get(i, []))
        measures.append(elem)
    return measures


def printed(measures: list[ET.Element]) -> int:
    """Number of bars on paper, where a row of rests is one."""
    return len(measures) - sum(int(e.text) - 1 for m in measures for e in m.iter("multiple-rest"))


def unfold(measures: list[ET.Element]) -> list[ET.Element]:
    """The measures in the order they are played, without the main loop's jump back."""
    played, start, number, i = [], 0, 1, 0
    while i < len(measures):
        measure = measures[i]
        if measure.find("barline/repeat[@direction='forward']") is not None and start != i:
            start, number = i, 1
        ending = measure.find("barline/ending[@type='start']")
        if ending is not None and str(number) not in ending.get("number", "").split(", "):
            while measures[i].find("barline/ending[@type='stop']") is None:
                i += 1
            i += 1
            continue
        played.append(measure)
        back = measure.find("barline/repeat[@direction='backward']")
        if back is not None and number < int(back.get("times", "2")):
            number, i = number + 1, start
        else:
            i += 1
    return played


def check(bars: list[Bar], measures: list[ET.Element], loop: Optional[tuple[int, int]]) -> bool:
    """Whether playing the measures gives the bars again, with the same marks in force."""
    played = unfold(measures)
    if loop and len(played) > len(bars):  # The main loop has kept its repeat signs
        if [m.get("number") for m in played[loop[1]:]] != [m.get("number") for m in played[loop[0]:loop[1]]]:
            return False
    elif loop:
        jump = "direction/sound[@dalsegno]" if loop[0] else "direction/sound[@dacapo]"
        if played[loop[1] - 1].find(jump) is None or loop[0] and played[loop[0]].find("direction/sound[@segno]") is None:
            return False
    force: dict[str, str] = {}
    for i, measure in enumerate(played):
        if i >= len(bars) and not loop:
            return False
        bar = bars[i if i < len(bars) else i - len(bars) + loop[0]]
        copy = ET.Element("part")
        copy.append(measure)
        read = read_bars(copy, copy)[0]
        force |= {kind: value(kind, elem) for kind, elem in read.marks.items()}
        if any(force.get(kind) != text for kind, text in needed(bar)):
            return False
        extra = [e for e in read.content if e.find("sound[@dalsegno]") is None and e.find("sound[@dacapo]") is None
                 and e.find("sound[@segno]") is None and not (e.findtext("direction-type/words") or "").startswith("Play ")]
        if list(map(text_of, extra)) != list(map(text_of, bar.content)):
            return False
        force |= {kind: value(kind, elem) for kind, elem in read.after.items()}
    return len(played) >= len(bars)


def write_parts(path: Path, folder: Path) -> list[tuple[str, int, int]]:
    """Write the parts of a score into a folder.

    Returns:
        Name, bars before and bars after shortening of every part. A row of rests counts as one
    """
    score = ET.parse(path).getroot()
    parts = score.findall("part")
    folder.mkdir(parents=True, exist_ok=True)
    results = []
    for index, (part, entry) in enumerate(zip(parts, score.findall("part-list/score-part"), strict=True), 1):
        bars = read_bars(part, parts[0])
        ends = [i for i, bar in enumerate(bars) if bar.backward]
        loop = (next((i for i, bar in enumerate(bars) if bar.forward), 0), ends[-1] + 1) if ends else None
        measures = write_bars(bars, find_folds(bars, set(loop or ())), loop)
        name = entry.findtext("part-name") or f"Part {index}"
        if not check(bars, measures, loop):
            raise ValueError(f"{path.name}, {name}: the shortened part doesn't play the same bars")

        root = ET.Element("score-partwise", version="4.0")
        ET.SubElement(ET.SubElement(root, "work"), "work-title").text = score.findtext("work/work-title")
        defaults = score.find("defaults")
        if defaults is not None:
            root.append(resized(defaults))
        ET.SubElement(root, "part-list").append(entry)
        ET.SubElement(root, "part", id=part.get("id", "P1")).extend(deepcopy(measures))
        ET.indent(root, "  ")
        file = re.sub(r'[<>:"/\\|?*\n]+', " ", name).strip()
        ET.ElementTree(root).write(folder / f"{index} {file}.musicxml", encoding="utf-8", xml_declaration=True)
        results.append((name, printed(write_bars(bars, [], loop)), printed(measures)))
    return results


def resized(defaults: ET.Element) -> ET.Element:
    """The page layout of the score, with staves of the usual size for a part."""
    defaults = deepcopy(defaults)
    staff = defaults.find("scaling/millimeters")
    factor = float(staff.text) / STAFF_MM
    staff.text = f"{STAFF_MM:.2f}"
    for elem in defaults.find("page-layout").iter():
        if elem.text and elem.text.strip():
            elem.text = f"{float(elem.text) * factor:.0f}"
    return defaults


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scores", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, help="folder for the songs' folders; by default 'parts' next to each score")
    args = parser.parse_args()
    failed = 0
    for path in args.scores:
        try:
            results = write_parts(path, (args.output or path.parent / "parts") / path.stem)
        except ValueError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            failed += 1
            continue
        print(f"{path.stem}: {sum(r[1] for r in results)} bars, {sum(r[2] for r in results)} written")
        for name, before, after in results:
            print(f"  {name}: {before} -> {after}")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
