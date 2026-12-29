# Metre and pickup of songs whose data has none

SNES song data has no time signatures. `tools/metre_estimate.py` estimates them, and the results are the `time_signature` and `pickup`
settings in the YAML files of the SNES games. It can't tell 3/4 from 6/8 or 4/4 from 2/4.

It scores 3/4, 7/8, 4/4 and 5/4, each with every possible first barline in steps of an eighth, by:

- how well notes and rhythm repeat one, two and four bars later
- what falls on the barlines: long notes, a change of harmony, many notes. Bass and drums add next to nothing to these
- whether the loop is a whole number of bars and starts on a barline

The weights come from 363 PSX songs that state their metre (FF7, FF8, FF9, Chrono Cross, Vagrant Story). `--fit` computes them again.

## How good is it?

Each PSX game estimated with weights from the other four (2026-12-28):

| The model's certainty | Right | Wrong |
|---|---|---|
| 80% or more | 299 | 1 |
| 50 to 79% | 26 | 9 |
| below 50% | 14 | 14 |

"Right" means both the bar length and the first barline. Many of the Vagrant Story songs are variations of each other, so the numbers look a little better
than they are. Only one of the test songs is in 5/4 and one in 7/8, so those estimates are hardly tested.

On the 11 SNES songs that the owner had judged by then it agrees with all, with 95% or more. Before the loop was part of the
model, it chose a pickup in about 30 SNES songs, and in all but two the loop started exactly on one of the estimated barlines.

Estimates of 80% or more are in the YAML files. SoM `03` (Prophecy) isn't: 5/4 at 80%, but its loop of 64 quarters isn't a whole number of such bars.
