#!/usr/bin/env python3
"""Check where vgmtrans ends notes against the sound driver itself, for any game with SPC files (gme-8lo.6.6).

Runs each SPC in MAME and logs when the driver releases a voice (a key-off, or a switch to the release rate in ADSR 2).
Then it compares how many ticks each note sounds with vgmtrans's MIDI file of that SPC.

Usage: python tools/spc_release_check.py SPC_DIR TRACES MIDI_DIR [MIDI_DIR ...] [--glob 'smr*.spc'] [--seconds 30]
  TRACES keeps the logs, so a rerun only compares again. MIDI_DIR comes from: vgmtrans_compare.py export
  Notes that the driver doesn't start again, as in a slur, count as one. A voice that no MIDI track matches is left out,
  and counted. --verbose shows the most common differences: (ticks between the key-ons, driver's length, MIDI's length).
"""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tools")]

from instrument_analysis.snes_rendering import _extract_ipl, _make_test_lorom  # noqa: E402
from snes_driver_check import IPL_OFFSET  # noqa: E402
from snes_make_spc import run  # noqa: E402
from vgmtrans_compare import midi_events  # noqa: E402

NO_NOTES = {"first": 0, "size": 2, "pc": 0xFFFF, "voice": 0, "pointer": 0, "octave": 0, "song": 0x2000}  # Log the DSP only
TICKS = 48  # Per quarter note, in the driver


def record(spc: Path, trace: Path, seconds: float, mame, ipl: bytes) -> None:
    if trace.is_file():
        return
    with tempfile.TemporaryDirectory(prefix="gme-") as folder:
        stopped = Path(folder) / "stopped.sfc"
        _make_test_lorom(stopped)
        text = run(stopped.read_bytes(), mame, ipl, seconds, NO_NOTES, script=REPO / "snes" / "replay_spc.lua",
                   extra_env={"GME_SPC_FILE": str(spc), "GME_SPC_CAPTURE": str(REPO / "snes" / "capture_sequence.lua")})
    trace.write_text(text, encoding="ascii")


def driver_notes(trace: str) -> dict:
    """For each voice, [key-on, release or None] in seconds.

    The driver releases voices one by one, and ends its pass over them with one write to the key-on register, even if
    no voice starts. Both get the time of that write.
    """
    voices, released = defaultdict(list), []
    for line in trace.splitlines():
        p = line.split()
        if p[0] != "D":
            continue
        time, register, value = float(p[1]), int(p[2], 16), int(p[3], 16)
        if register == 0x4C:
            for note in released:
                note[1] = time
            released = []
        for voice in range(8):
            notes = voices[voice]
            if register == 0x4C and value >> voice & 1:
                notes.append([time, None])
            elif notes and notes[-1][1] is None and (register == 0x5C and value >> voice & 1
                                                     or register == voice * 16 + 6 and value & 0x1F):
                notes[-1][1] = time
                released.append(notes[-1])
    return voices


def midi_notes(path: Path) -> tuple[dict, list]:
    """For each track, [start, end] of its notes in seconds, and the tempo changes as (seconds, seconds per tick)."""
    division = int.from_bytes(path.read_bytes()[12:14], "big")
    events = sorted(midi_events(path), key=lambda e: e[1])
    tracks, sounding, tempos = defaultdict(list), {}, [(0.0, 0.5 / TICKS)]
    now = last = 0
    for track, tick, status, data in events:
        now += (tick - last) * tempos[-1][1] * TICKS / division
        last = tick
        if status == 0xFF and data[0] == 0x51:
            tempos.append((now, int.from_bytes(data[2:5], "big") / 1e6 / TICKS))
        elif status >> 4 == 9 and data[1]:
            sounding[track, data[0]] = [now, now]
            tracks[track].append(sounding[track, data[0]])
        elif status >> 4 in (8, 9) and (track, data[0]) in sounding:
            sounding.pop((track, data[0]))[1] = now
    return tracks, tempos


def compare(trace: str, midi: Path) -> tuple[Counter, Counter]:
    voices = {voice: notes for voice, notes in driver_notes(trace).items() if len(notes) > 2}
    tracks, tempos = midi_notes(midi)
    result, differences = Counter(), Counter()
    if not voices or not tracks:
        return Counter({"songs without notes": 1}), differences
    tick_at = lambda t: tempos[max(bisect_left(tempos, (t, 0)) - 1, 0)][1]  # noqa: E731
    # The SPC may start anywhere: find the shift that lines up the most note starts, voice by voice
    fits = Counter()
    for voice, notes in voices.items():
        best = Counter()
        for track in [tracks[voice]] if len(tracks) == 8 else tracks.values():
            best |= Counter(round((n[0] - m[0]) * 250) for n in notes[:80] for m in track[:1500])
        fits += best
    top = max(fits, key=lambda s: (fits[s - 1] + fits[s] + fits[s + 1], -abs(s)))
    exact = sorted(d for notes in voices.values() for track in tracks.values() for n in notes[:80] for m in track[:1500]
                   if abs((d := n[0] - m[0]) * 250 - top) <= 1.5)
    shift = exact[len(exact) // 2]
    starts = {track: [n[0] for n in notes] for track, notes in tracks.items()}

    def match(track, time):
        """The index of the track's note that starts at this time."""
        i = bisect_left(starts[track], time - 0.6 * tick_at(time))
        return i if i < len(starts[track]) and starts[track][i] < time + 0.6 * tick_at(time) else None

    for voice, notes in voices.items():
        mine = [(a - shift, b and b - shift) for a, b in notes]

        def score(track, mine=mine):
            both = [n[0] for n in mine if starts[track][0] - 0.1 < n[0] < starts[track][-1] + 0.1]
            return sum(match(track, t) is not None for t in both) / max(len(both), 3)
        # Tracks are in the order of the voices, but unused ones are missing. A busy track can fit a slower voice by chance.
        track = voice if voice in tracks and score(voice) >= 0.9 else max(tracks, key=score)
        if score(track) < 0.9:
            result["voices left out"] += 1
            continue
        result["voices"] += 1
        for (on, off), (following, _) in zip(mine, mine[1:]):
            first, last = match(track, on), match(track, following)
            if first is None or last is None or first == last:
                result["notes left out"] += 1
                continue
            tick, theirs = tick_at(on), tracks[track]
            period = round((theirs[last][0] - theirs[first][0]) / tick)
            # A tick that starts notes takes the driver longer, so key-ons are up to half a tick late
            driver = period - int((following - off) / tick + 0.1) if off else period
            end = next((theirs[i][1] for i in range(first, last) if theirs[i + 1][0] - theirs[i][1] > tick / 2), theirs[last][0])
            ours = round((end - theirs[first][0]) / tick)
            result["same" if driver == ours else "different"] += 1
            differences[period, driver, ours] += driver != ours
    return result, +differences


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spc_dir", type=Path)
    parser.add_argument("traces", type=Path)
    parser.add_argument("midi_dirs", type=Path, nargs="+")
    parser.add_argument("--glob", default="*.spc")
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--verbose", action="store_true", help="also print a line for each song")
    parser.add_argument("--mame", type=Path, default=os.environ.get("GME_MAME", "mame"))
    parser.add_argument("--ipl-source", type=Path, default=os.environ.get("GME_SNES9X"))
    args = parser.parse_args()
    args.traces.mkdir(parents=True, exist_ok=True)
    ipl, _ = _extract_ipl(args.ipl_source, IPL_OFFSET)
    songs = sorted(args.spc_dir.resolve().glob(args.glob))

    def work(spc):
        try:
            record(spc, args.traces / f"{spc.stem}.txt", args.seconds, args.mame, ipl)
        except RuntimeError as error:
            return f"{spc.stem} FAILED {str(error)[-200:]}"
    with ThreadPoolExecutor(args.jobs) as pool:
        for problem in filter(None, pool.map(work, songs)):
            print(problem)
    for folder in args.midi_dirs:
        total = Counter()
        for spc in songs:
            trace, midi = args.traces / f"{spc.stem}.txt", folder / f"{spc.stem}.mid"
            if not trace.is_file() or not midi.is_file():
                total["songs without a trace or MIDI file"] += 1
                continue
            result, differences = compare(trace.read_text(encoding="ascii"), midi)
            if args.verbose:
                print(folder.name, spc.stem, dict(result), differences.most_common(6))
            total += result + Counter(songs=1)
        print(folder.name, dict(total))


if __name__ == "__main__":
    main()
