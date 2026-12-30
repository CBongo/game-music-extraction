"""Tests of tools/part_scores.py on small made-up parts."""

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

from part_scores import Fold, check, find_folds, printed, read_bars, write_bars  # noqa: E402

REPEAT = '<barline location="{}"><repeat direction="{}"/></barline>'


def part(bars: str, marks=None, loop=None, ties=()) -> ET.Element:
    """A part with a whole note per letter; '-' is a rest.

    Args:
        bars: Letters
        marks: Bar index -> dynamic at its start
        loop: Indexes of the first and last bar of the main loop
        ties: Indexes of bars tied to the next one
    """
    root = ET.Element("part")
    for i, letter in enumerate(bars):
        dynamic = (marks or {}).get(i)
        text = REPEAT.format("left", "forward") if loop and i == loop[0] else ""
        if dynamic:
            text += f"<direction><direction-type><dynamics><{dynamic}/></dynamics></direction-type></direction>"
        text += "<note>" + ("<rest/>" if letter == "-" else f"<pitch><step>{letter}</step><octave>4</octave></pitch>")
        text += "<duration>384</duration>"
        text += '<tie type="stop"/>' * (i - 1 in ties) + '<tie type="start"/>' * (i in ties) + "<voice>1</voice></note>"
        text += REPEAT.format("right", "backward") if loop and i == loop[1] else ""
        root.append(ET.fromstring(f'<measure number="{i + 1}">{text}</measure>'))
    return root


class TestPartScores(unittest.TestCase):
    def shorten(self, *args, **kwargs):
        """Folds and written measures of a part, which must play the same."""
        elem = part(*args, **kwargs)
        bars = read_bars(elem, elem)
        loop = kwargs.get("loop")
        loop = loop and (loop[0], loop[1] + 1)
        folds = find_folds(bars, set(loop or ()))
        measures = write_bars(bars, folds, loop)
        self.assertTrue(check(bars, measures, loop))
        return folds, measures

    def test_section_and_single_bars(self):
        self.assertEqual(self.shorten("ABCDABCD")[0], [Fold(0, 8, 4, 2)])
        self.assertEqual(self.shorten("AAAAAABC")[0], [Fold(0, 6, 1, 6)])
        self.assertEqual(self.shorten("AAABCBCD")[0], [])  # Too short to be worth the signs

    def test_bar_numbers_of_the_score(self):
        _, measures = self.shorten("ABCDABCDEF")
        self.assertEqual([m.get("number") for m in measures], ["1", "2", "3", "4", "9", "10"])

    def test_voltas(self):
        folds, measures = self.shorten("ABCDEABCDF")
        self.assertEqual(folds, [Fold(0, 10, 5, 2, 1, 1)])
        self.assertEqual([m.get("number") for m in measures], ["1", "2", "3", "4", "5", "10"])
        self.assertEqual(self.shorten("ABCDEABCDEABCDF")[0], [Fold(0, 15, 5, 3, 1, 1)])

    def test_no_sign_under_a_tie(self):
        self.assertEqual(self.shorten("ABCDABCD", ties=(3,))[0], [])

    def test_different_dynamics_are_not_folded(self):
        self.assertEqual(self.shorten("ABCDABCD", {0: "f", 4: "p"})[0], [])

    def test_dynamic_still_in_force(self):
        self.assertEqual(len(self.shorten("ABCDABCD", {0: "f"})[0]), 1)

    def test_dynamic_again_after_the_jump_back(self):
        # f is in force from the bar before; the section ends in p, so its first bar needs the mark
        folds, measures = self.shorten("GABCDABCD", {0: "f", 3: "p", 5: "f", 7: "p"})
        self.assertEqual(folds, [Fold(1, 9, 4, 2)])
        self.assertIsNotNone(measures[1].find("direction/direction-type/dynamics/f"))

    def test_swing_is_kept(self):
        elem = part("ABCDABCD")
        elem[0].insert(0, ET.fromstring('<direction><direction-type><words>Swing</words></direction-type><sound><swing/></sound></direction>'))
        bars = read_bars(part("--CDABCD"), elem)  # The direction is in the first part of the score only
        measures = write_bars(bars, [], None)
        self.assertTrue(check(bars, measures, None))
        self.assertEqual([len(m.findall("direction")) for m in measures], [1] + [0] * 7)

    def test_main_loop(self):
        _, measures = self.shorten("GABCD", loop=(1, 4))
        self.assertEqual(len(measures[1].findall("barline/repeat")), 1)
        _, measures = self.shorten("GABCDABCD", loop=(1, 8))
        self.assertEqual(measures[-1].find("direction/sound").get("dalsegno"), "segno")
        _, measures = self.shorten("ABCDABCD", loop=(0, 7))
        self.assertEqual(measures[-1].find("direction/sound").get("dacapo"), "yes")

    def test_no_section_across_the_start_of_the_loop(self):
        self.assertEqual(self.shorten("ABCDABCDEF", loop=(2, 9))[0], [])

    def test_check_finds_a_wrong_part(self):
        elem = part("ABCDABCE")
        bars = read_bars(elem, elem)
        self.assertFalse(check(bars, write_bars(bars, [Fold(0, 8, 4, 2)], None), None))

    def test_row_of_rests_is_one_bar(self):
        self.assertEqual(printed(self.shorten("A-----B")[1]), 3)


if __name__ == "__main__":
    unittest.main()
