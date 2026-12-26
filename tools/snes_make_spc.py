#!/usr/bin/env python3
"""Make SPC files of Square's SNES songs from the ROM (gme-8lo.6.3).

Plays each song in MAME with the game's own sound loader and driver, and saves the sound CPU at the first key-on.
So the files start at the first note, without the rest that some songs begin with.

Usage: python tools/snes_make_spc.py GAME ROM OUTPUT [--songs 1 2a ...] [--jobs 6] [--check SECONDS]
  GAME is ct, ff2, ff3 (FF6), ff5, sd3 or som. Files are named GAME_SONG.spc, as vgmtrans_compare.py expects.
  --check also plays each file in MAME and compares its notes with the cartridge's for that long.
"""
import argparse
import contextlib
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import io
import os
from pathlib import Path
import re
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tools")]

import yaml  # noqa: E402
from ff6_driver_check import extracted  # noqa: E402
from instrument_analysis.snes_rendering import _extract_ipl, _make_test_lorom  # noqa: E402
from instrument_analysis.snes_sequence import FF6_NOTES, run_capture  # noqa: E402
from snes_driver_check import GAMES, IPL_OFFSET, boot_cart  # noqa: E402

GAMES = {**GAMES, "ff3": {"init": 0xC50000, "call": 0xC50004, "command": (0x1300, "10 {song} ff"),
                          "note": {k: v for k, v in FF6_NOTES.items() if k != "song"}}}
TITLES = {"ct": "Chrono Trigger", "ff2": "Final Fantasy II (IV)", "ff3": "Final Fantasy III (VI)", "ff5": "Final Fantasy V",
          "sd3": "Seiken Densetsu 3", "som": "Secret of Mana"}
FADE_MS = 10000


def spc_file(dump: str, title: str, game: str, seconds: float) -> bytes:
    """An SPC file (v0.30, text tags) from the output of snes/dump_spc.lua."""
    lines = dict(line.split(" ", 1) for line in dump.splitlines())
    if lines.get("E") != "ok":
        raise RuntimeError(f"MAME: {lines.get('E', 'no output')}")
    pc, a, x, y, psw, sp = (int(value, 16) for value in lines["R"].split())
    dsp, io_page, ram = (bytes.fromhex(lines[key]) for key in "DIA")
    if (len(dsp), len(io_page), len(ram)) != (128, 16, 65536):
        raise RuntimeError("incomplete dump")
    if not io_page[1] & 7:
        raise RuntimeError("no timer is running")
    io_page = bytearray(io_page)
    io_page[0] = 0x0A  # The test register's normal value
    io_page[1] &= 0x8F  # Bits 4 and 5 would clear what the game sent
    io_page[3] = dsp[io_page[2] & 127]
    header = bytearray(256)

    def put(offset, data):
        header[offset:offset + len(data)] = data

    def text(offset, size, value):
        put(offset, value.encode("ascii", "replace")[:size])

    put(0, b"SNES-SPC700 Sound File Data v0.30\x1a\x1a\x1a\x1e")
    put(0x25, pc.to_bytes(2, "little") + bytes([a, x, y, psw, sp & 255]))
    text(0x2E, 32, title)
    text(0x4E, 32, game)
    text(0xA9, 3, str(min(round(seconds), 999)))
    text(0xAC, 5, str(FADE_MS))
    return bytes(header) + ram[:0xF0] + bytes(io_page) + ram[0x100:] + dsp + bytes(64) + ram[0xFFC0:]


def notes(trace: str, seconds: float) -> list:
    """(milliseconds since the first key-on, voice, key, pointer) of the notes after it."""
    lines = [line.split() for line in trace.splitlines()]
    start = next(float(p[1]) for p in lines if p[0] == "D" and p[2] == "4c" and int(p[3], 16))
    return [(1000 * (float(p[1]) - start), *p[2:5]) for p in lines if p[0] == "N" and 0 < float(p[1]) - start < seconds - 0.1]


def run(cart: bytes, mame, ipl: bytes, seconds: float, driver: dict, **options) -> str:
    with tempfile.TemporaryDirectory(prefix="gme-") as scratch:
        stage = Path(scratch) / "publish"
        stage.mkdir()
        run_capture(Path(scratch), stage, cart, mame=mame, ipl=ipl, seconds=seconds, driver=driver, driver_bytes=16,
                    song_bytes=16, wav=False, **options)
        return (stage / "trace.txt").read_text(encoding="ascii")


def check(cart: bytes, path: Path, game: dict, address: int, seconds: float, mame, ipl: bytes) -> str:
    """Compare what the SPC plays with what the cartridge plays."""
    driver = {**game["note"], "song": address}
    with tempfile.TemporaryDirectory(prefix="gme-") as folder:
        stopped = Path(folder) / "stopped.sfc"
        _make_test_lorom(stopped)
        replay = run(stopped.read_bytes(), mame, ipl, seconds, driver, script=REPO / "snes" / "replay_spc.lua",
                     extra_env={"GME_SPC_FILE": str(path), "GME_SPC_CAPTURE": str(REPO / "snes" / "capture_sequence.lua")})
    ours, theirs = notes(replay, seconds), notes(run(cart, mame, ipl, seconds, driver), seconds)
    shorter = min(len(ours), len(theirs))
    if all(n[0] > 1000 * (seconds - 0.2) for n in ours[shorter:] + theirs[shorter:]):
        ours, theirs = ours[:shorter], theirs[:shorter]  # A note at the end of the window can miss it in one run
    if [n[1:] for n in ours] != [n[1:] for n in theirs]:
        same = next((i for i, (a, b) in enumerate(zip(ours, theirs)) if a[1:] != b[1:]), min(len(ours), len(theirs)))
        return f"DIFFERENT after {same} notes ({len(ours)} against {len(theirs)})"
    worst = max((abs(a[0] - b[0]) for a, b in zip(ours, theirs)), default=0)
    return f"plays the same {len(ours)} notes, at most {worst:.1f} ms apart"


def make(name: str, rom: Path, output: Path, seconds: float, mame, ipl: bytes, song: dict) -> tuple[int, str, bool]:
    game = GAMES[name]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            ours = extracted(rom, song["id"], name)
        if ours is None or not any(ours["notes"].values()):
            return song["id"], "no notes", True
        cart = boot_cart(game, rom, song["id"])
        dump = run(cart, mame, ipl, 1, {**game["note"], "song": ours["load_address"]}, script=REPO / "snes" / "dump_spc.lua")
        data = spc_file(dump, song["title"], TITLES[name], ours["length"])
        path = output / f"{name}_{song['id']:03X}.spc"
        path.write_bytes(data)
        start = 0x100 + ours["load_address"]
        wrong = sum(a != b for a, b in zip(data[start:], ours["data"]))
        result = f"{song['title']}: {wrong} of {len(ours['data'])} song bytes differ from the ROM"
        if seconds:
            result += "; " + check(cart, path, game, ours["load_address"], seconds, mame, ipl)
        return song["id"], result, "DIFFERENT" not in result
    except (RuntimeError, OSError, ValueError, StopIteration) as error:
        return song["id"], "FAILED " + re.sub(r"\s+", " ", repr(error))[-300:], False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=sorted(GAMES))
    parser.add_argument("rom", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda v: int(v, 16))
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--check", type=float, default=0, metavar="SECONDS")
    parser.add_argument("--mame", type=Path, default=os.environ.get("GME_MAME", "mame"))
    parser.add_argument("--ipl-source", type=Path, default=os.environ.get("GME_SNES9X"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    ipl, _ = _extract_ipl(args.ipl_source, IPL_OFFSET)
    config = yaml.safe_load((REPO / "akao" / f"{args.game}.yaml").read_text(encoding="utf-8"))
    songs = [s for s in config["songs"] if not args.songs or s["id"] in args.songs]
    work = partial(make, args.game, args.rom.resolve(), args.output.resolve(), args.check, args.mame, ipl)
    failed = 0
    with ProcessPoolExecutor(args.jobs) as pool:
        for song, result, good in pool.map(work, songs):
            failed += not good
            print(f"{song:02X} {result}", flush=True)
    print(f"{len(songs)} songs, {failed} failed")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
