#!/usr/bin/env python3
"""Make a page for naming SNES samples by ear, with the game's own sound (gme-0r4.12).

For each sample that plays as piano for want of a name (gm_patch 0 in akao/GAME.yaml), it finds a busy passage in the
songs, and records it in MAME: the voice alone, and the whole band. The page saves the choices as GAME_labels.json:
sample -> General MIDI program (0-127), or minus the drum key, and a comment.

Usage: python tools/snes_instrument_page.py GAME ROM TRACES PAGE [--samples 11 2e ...] [--jobs 6]
  GAME is ct or another game whose songs list their samples. TRACES is the output folder of snes_driver_check.py.
  The page holds game audio, so keep it in an ignored folder such as akao/mid/review.
"""
import argparse
from array import array
import base64
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import contextlib
from functools import partial
import html
import io
from itertools import takewhile
import os
from pathlib import Path
import sys
import tempfile
import wave

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tools"), str(REPO / "akao")]

import yaml  # noqa: E402
from extractor import SequenceExtractor  # noqa: E402
from format_base import GM_DRUMS, GM_INSTRUMENTS  # noqa: E402
from instrument_analysis.snes_rendering import _extract_ipl  # noqa: E402
from instrument_analysis.snes_sequence import read_trace, run_capture  # noqa: E402
from snes_driver_check import GAMES, IPL_OFFSET, boot_cart  # noqa: E402

FIRST_SOURCE = 0x20  # The sample directory entry of a song's first sample
PASSAGE = 6.0  # Seconds
NOTE = 2.0
NAMES = "C C# D D# E F F# G G# A A# B".split()


def scan(trace: Path, table: list, note_pc: int, wanted: set) -> tuple[dict, dict]:
    """For one song, the best passage of each sample as (score, voice, start, index of its notes in the voice), and its keys."""
    best, keys, found = {}, defaultdict(Counter), defaultdict(list)
    for note in read_trace(trace.read_text(encoding="ascii"), note_pc, 0)["notes"]:
        slot = note["srcn"] - FIRST_SOURCE
        sample = table[slot] if 0 <= slot < len(table) else None
        found[note["voice"]].append((note, sample))
        if sample in wanted:
            keys[sample][note["key"]] += 1
    for voice, notes in found.items():
        for i, (first, sample) in enumerate(notes):
            if sample not in wanted:
                continue
            inside = list(takewhile(lambda n, end=first["on"] + PASSAGE: n[0]["on"] < end, notes[i:]))
            mine = [i + j for j, (_, s) in enumerate(inside) if s == sample]
            loud = max((min(v, 256 - v) for j in mine for _, sides in notes[j][0]["volume"] for v in sides), default=0)
            # Several notes, no other samples in between, loud, and early, because MAME has to play the song up to there
            score = min(len(mine), 8) / 8 + len(mine) / len(inside) + min(loud, 40) / 40 - first["on"] / 200
            if loud and (sample not in best or score > best[sample][0]):
                best[sample] = (score, voice, first["on"], mine)
    return best, keys


def find_passages(rom: Path, config: Path, traces: Path, game: dict, wanted: set, jobs: int) -> tuple[dict, dict, dict]:
    """The best passage of each sample as (song, voice, start, index of its notes in the voice), and how often each song and key uses it."""
    with contextlib.redirect_stdout(io.StringIO()):
        extractor = SequenceExtractor(str(config), str(rom))
    recorded = [s for s in extractor.config["songs"] if (traces / f"{s['id']:02x}" / "trace.txt").is_file()]
    best, songs, keys = {}, defaultdict(Counter), defaultdict(Counter)
    with ProcessPoolExecutor(jobs) as pool:
        results = pool.map(partial(scan, note_pc=game["note"]["pc"], wanted=wanted),
                           [traces / f"{s['id']:02x}" / "trace.txt" for s in recorded],
                           [extractor.format_handler._read_song_instrument_table(s["id"]) for s in recorded])
        for song, (passages, used) in zip(recorded, results):
            for sample, (score, *passage) in passages.items():
                if sample not in best or score > best[sample][0]:
                    best[sample] = (score, song, *passage)
            for sample, counts in used.items():
                songs[sample][song["id"]] += counts.total()
                keys[sample] += counts
    return {sample: passage[1:] for sample, passage in best.items()}, songs, keys


def record(rom: Path, game: dict, song: int, voices: set, end: float, mame, ipl: bytes) -> tuple[int, array, dict]:
    """Mono sound of a song from the start of the machine, and the trace of the same run.

    The times of another run's trace can be off by a quarter of a second.
    """
    with tempfile.TemporaryDirectory(prefix="gme-") as scratch:
        stage = Path(scratch) / "publish"
        stage.mkdir()
        run_capture(Path(scratch), stage, boot_cart(game, rom, song), mame=mame, ipl=ipl, seconds=end,
                    driver={**game["note"], "song": 0x2000}, driver_bytes=16, song_bytes=16, dry=True,
                    muted=sum(1 << v for v in range(8) if v not in voices))
        trace = read_trace((stage / "trace.txt").read_text(encoding="ascii"), game["note"]["pc"], 0)
        with wave.open(str(stage / "capture.wav")) as sound:
            data, channels = array("h", sound.readframes(sound.getnframes())), sound.getnchannels()
            return sound.getframerate(), array("h", (sum(data[i:i + channels]) // channels
                                                     for i in range(0, len(data) - channels + 1, channels))), trace


def clip(rate: int, sound: array, start: float, seconds: float) -> str:
    """Part of a recording as an audio element, at half the rate and an even volume."""
    part = sound[int(start * rate):int((start + seconds) * rate)]
    half = [(a + b) / 2 for a, b in zip(part[::2], part[1::2])]
    peak = max(map(abs, half), default=0)
    if peak < 30:
        raise RuntimeError("silent recording")
    fade = rate // 40
    out = array("h", (int(v / peak * 22000 * min(1, (len(half) - i) / fade)) for i, v in enumerate(half)))
    file = io.BytesIO()
    with wave.open(file, "wb") as w:
        w.setparams((1, 2, rate // 2, 0, "NONE", ""))
        w.writeframes(out.tobytes())
    return f'<audio controls preload="none" src="data:audio/wav;base64,{base64.b64encode(file.getvalue()).decode()}"></audio>'


def row(sample: int, passage: tuple, songs: Counter, keys: Counter, titles: dict, options: str, make) -> str:
    song, voice, start, mine = passage
    clips = []
    for voices in {voice}, set(range(8)):
        rate, sound, trace = make(song["id"], voices, start + PASSAGE + 1)
        notes = [n for n in trace["notes"] if n["voice"] == voice]
        start_here = notes[mine[0]]["on"]
        if len(voices) == 1:
            ends = {i: min(notes[i + 1]["on"] if i + 1 < len(notes) else trace["end"], notes[i]["on"] + NOTE) for i in mine
                    if i < len(notes)}
            longest = max(ends, key=lambda i: ends[i] - notes[i]["on"])
            clips.append(clip(rate, sound, notes[longest]["on"], ends[longest] - notes[longest]["on"]))
        clips.append(clip(rate, sound, start_here, PASSAGE))
    used = ", ".join(f"{titles[s]} ({n})" for s, n in songs.most_common(5)) + (", ..." if len(songs) > 5 else "")
    low, high = min(keys) + 10, max(keys) + 10  # MIDI keys, before the octave in the YAML file
    span = " to ".join(dict.fromkeys(f"{NAMES[k % 12]}{k // 12 - 1}" for k in (low, high)))
    return (f'<section data-sample="{sample:02X}"><h2>Sample {sample:02X}</h2><p>{keys.total()} notes, {span}. '
            f'In {html.escape(used)}</p><p><b>One note</b> {clips[0]}</p>'
            f'<p><b>Alone</b> {clips[1]}</p><p><b>With the band</b> {clips[2]} '
            f'{html.escape(song["title"])}</p><p><select>{options}</select> <input placeholder="Comment, if any"></p></section>')


PAGE = '''<!DOCTYPE html><meta charset="utf-8"><title>Name the instruments: {game}</title>
<style>body{{font:16px system-ui;margin:2em auto;max-width:44em;padding:0 1em}}section{{border-top:1px solid #999;padding:.5em 0}}
p{{display:flex;gap:1em;align-items:center;flex-wrap:wrap;margin:.5em 0}}b{{width:7em}}h2{{margin:.3em 0}}input{{flex:1;font-size:1em}}
select{{font-size:1em}}button{{position:sticky;top:1em;font-size:1em;padding:.5em 1em}}</style>
<h1>Name the instruments: {game}</h1>
<p>Pick the closest General MIDI instrument or drum for each sample. Leave "?" if you are not sure. "No instrument" is for sound effects.</p>
<button id="save">Save {game}_labels.json</button>
{rows}
<script>
document.getElementById('save').onclick = () => {{
  const labels = {{}};
  for (const s of document.querySelectorAll('section')) {{
    const value = s.querySelector('select').value, comment = s.querySelector('input').value.trim();
    if (value || comment) labels[s.dataset.sample] = {{gm: value === '' ? null : isNaN(value) ? value : +value, comment}};
  }}
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(labels, null, 1)], {{type: 'application/json'}}));
  link.download = '{game}_labels.json';
  link.click();
}};
</script>
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=sorted(GAMES))
    parser.add_argument("rom", type=Path)
    parser.add_argument("traces", type=Path)
    parser.add_argument("page", type=Path)
    parser.add_argument("--samples", nargs="*", type=lambda v: int(v, 16))
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--mame", type=Path, default=os.environ.get("GME_MAME", "mame"))
    parser.add_argument("--ipl-source", type=Path, default=os.environ.get("GME_SNES9X"))
    args = parser.parse_args()
    config = REPO / "akao" / f"{args.game}.yaml"
    settings = yaml.safe_load(config.read_text(encoding="utf-8"))
    wanted = set(args.samples or (int(k) for k, v in settings["patch_map"].items() if v["gm_patch"] == 0))
    game, rom = GAMES[args.game], args.rom.resolve()
    ipl, _ = _extract_ipl(args.ipl_source, IPL_OFFSET)
    best, songs, keys = find_passages(rom, config, args.traces, game, wanted, args.jobs)
    options = '<option value="">?</option><option value="none">No instrument</option><optgroup label="Drums">' + "".join(
        f'<option value="{-key}">{key} {name}</option>' for key, name in GM_DRUMS.items()) + "</optgroup>" + "".join(
        f'<optgroup label="{first + 1}-{first + 8}">' + "".join(
            f'<option value="{p}">{p + 1} {GM_INSTRUMENTS[p]}</option>' for p in range(first, first + 8)) + "</optgroup>"
        for first in range(0, 128, 8))
    titles = {s["id"]: s["title"] for s in settings["songs"]}

    def work(sample):
        try:
            return row(sample, best[sample], songs[sample], keys[sample], titles, options,
                       lambda song, voices, end: record(rom, game, song, voices, end, args.mame, ipl))
        except RuntimeError as error:
            print(f"{sample:02X} FAILED {str(error)[-200:]}")
            return ""
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(work, sorted(best)))
    args.page.write_text(PAGE.format(game=args.game, rows="\n".join(rows)), encoding="utf-8")
    for sample in sorted(best):
        song, voice, start, mine = best[sample]
        print(f"{sample:02X}: {len(mine)} notes in song {song['id']:02X} voice {voice} at {start:.1f} s; {keys[sample].total()} in all")
    print(f"{sum(map(bool, rows))} samples in {args.page}; not in any song: {' '.join(f'{s:02X}' for s in sorted(wanted - set(best))) or 'none'}")


if __name__ == "__main__":
    main()
