# Audio models that suggest instruments (`gme-0r4.8`)

Can a pretrained audio model name a game's samples? Tested on 2026-12-29 with `tools/instrument_models.py`.

**Result:** not by itself. For Square's games, `laion/clap-htsat-unfused` is good enough to suggest names to a listener: the right one
is among its first five for 62% of the melodic samples and 80% of the drums. For other games and FM sounds it is not.

## Test

The test set is the 288 samples with a name (188 melodic, 100 drums) in nine Square games: Chrono Trigger, FF4, FF5, FF6, Secret of Mana and
Seiken Densetsu 3 on the SNES, and FF8, FF9 and Chrono Cross on the PlayStation. The SNES names come from `patch_map`, the PlayStation names from a listener.
Each sample is played as the sound chip does, with its loop and envelope, at up to three pitches that the songs use. A model turns
each note into a vector, and the most alike instruments with a name give the answers. The game being tested is left out.
Notes of the General MIDI SoundFont (GeneralUser) are compared too, but only those within 8 semitones.

Families are the 16 groups of 8 programs. For drums they are nine kinds, such as bass drums or hi-hats.

| Melodic samples, compared with other games and the SoundFont | Right family first | Among 3 | Right name first | Among 5 |
|---|---|---|---|---|
| always the most common family | 16% | | | |
| our features (`instrument_analysis`) | 36% | 60% | 19% | 45% |
| mel spectrum in 12 slices of time | 31% | 62% | 22% | 48% |
| **CLAP, `laion/clap-htsat-unfused`** | **55%** | **72%** | **39%** | **62%** |
| CLAP, `laion/larger_clap_music` | 26% | 52% | 12% | 32% |
| AST, `MIT/ast-finetuned-audioset-10-10-0.4593` | 54% | 76% | 38% | 55% |
| MERT, `m-a-p/MERT-v1-95M`, the better of 4 layers | 42% | 71% | 30% | 55% |

| Drums, the same | Right kind first | Among 3 | Right name first | Among 5 |
|---|---|---|---|---|
| always the most common kind | 25% | | | |
| our features | 64% | 91% | 34% | 72% |
| **CLAP, `laion/clap-htsat-unfused`** | **79%** | **89%** | **50%** | **80%** |
| AST | 61% | 81% | 32% | 63% |

- `larger_clap_music` is the model of the first trial (2026-12-25, in `akao-psx-instruments.md`), and the worst of these.
- CLAP beats our features clearly: on 52 melodic samples only CLAP has the family right, on 16 only our features (drums: 21 and 6).
- Names from other games help more than the SoundFont: with the SoundFont alone, CLAP finds 38% of the melodic families.
- Only 9 samples have a near copy in another game. Without those copies the results are the same within 4 points.
- Mixing models changes little. A classifier trained on the vectors of CLAP and AST finds 60% of the melodic families, not enough to justify it.
- A high score isn't proof. Of the 10% of melodic samples with the clearest lead, 89% have the right name first; of the clearest 20%, 68%.

## Other sounds

The same model on listening pages that already have names, using the first sound of each sample on the page:

| Page | Samples | Right family first | Right name among 5 |
|---|---|---|---|
| Gradius III, arcade (nearly all FM) and SNES, melodic | 40 | 28% | 18% |
| Chrono Trigger, melodic, the samples that nobody had named before | 13 | 31% | 31% |

So samples that people found hard to name are hard for the model too, and expect less than the 62% above on them. By game, the 62% are 15 of 23
on the PlayStation; 4 of 8 in FF9 and 1 of 4 in Chrono Cross.

Not tested: sound effects and samples of whole chords, because none have a name to compare with, and OpenL3, PANNs and YAMNet. AST was trained on
the same data as the last two.

## Use

`instrument_models.py page PAGE DIR` adds five suggestions to each sample of a page made by the `*_instrument_page.py` tools. They stay folded away until
the listener opens them, because names chosen after seeing them no longer test the model. Labels are saved as before.

The model needs about 600 MB on disk and runs on the CPU: 48 notes take about 10 seconds, with loading. Everything it needs goes in an environment of its own:

```bash
uv venv models
uv pip install --python models/Scripts/python.exe torch --index-url https://download.pytorch.org/whl/cpu
uv pip install --python models/Scripts/python.exe transformers scipy soundfile pyyaml pycdlib midiutil
```

Licences: both CLAP models Apache 2.0, AST BSD 3-clause, MERT CC BY-NC 4.0. The tested revision of `clap-htsat-unfused` is `8fa0f1c6d0`.
The notes and vectors are in `instrument-renders/instrument-models/` (ignored: game audio).
