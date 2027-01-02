# /// script
# requires-python = ">=3.10"
# dependencies = ["unicorn==2.1.4", "pyyaml"]
# ///
"""Do the extracted songs of Xenogears and Final Fantasy Tactics match what the games' own driver plays (gme-55b.22)?

    uv run tools/smds_driver_check.py GAME SOURCE RIP [SONG ...] [--verbose]

GAME is xenogears or fft, SOURCE what psx/smds/smdsmus.py takes, RIP a folder of PSF files of the game, which hold its driver. The tool runs the
driver's routines for the start of a song and for one tick in an emulated processor, on every song, once through and through the repeat. After each
tick it compares which voices sound, new attacks, key, pitch, velocity, volume, pan, sample, envelope (at attacks) and tempo with what smdsmus.py made of the song.
Pans after a slide differ in Xenogears: its driver ends a slide at the distance to the new pan instead of at the pan, and smdsmus.py doesn't copy that.
Not checked: vibrato, tremolo and the sound chip, which come after these routines, and whether the notes reach the MIDI files.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
import struct
import sys
from typing import NamedTuple

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "psx" / "smds"), str(REPO / "akao")]
import psf  # noqa: E402
import smdsmus  # noqa: E402

RAM = 0x80000000
SONG = 0x80100000  # Free in both games when the song is there. The banks follow it, then the driver's record of the song and the stack
BANKS = 0x80110000
RECORD = 0x801E0000
STACK = 0x801FF000
STOP = 0x801FFF00  # Return address of the calls
TUNE = 6  # Bytes into a sample's entry


class Driver(NamedTuple):
    """Addresses of routines, and places in the records of a song and a track."""
    setup: int
    drums: int | None  # Routine that reads the drum table
    ticks: tuple  # Routines of a tick, without those that write to the sound chip
    banks: int  # Pointer to the first bank
    count: int  # Number of tracks, in the record of the song
    first: int
    size: int  # Of a track's record
    pitch: int
    velocity: int
    volume: int
    pan: int
    key: int
    tune: int
    tempo: int
    reverb: int  # Routine that waits for the sound chip
    sample: int
    envelope: tuple  # Fields in the order of smdsmus.Envelope


DRIVERS = {
    "xenogears": Driver(0x8003B424, 0x8003B0AC, (0x8003C4C4, 0x8003C6E8), 0x80059558, 0x14, 0x94, 0x158, 0x6A, 0x76, 0x78, 0x74, 0x65, 0x6C, 0x5A, 0x80038934, 0x4C,
                        (0x57, 0x58, 0x59, 0x5A, 0x5B, 0x54, 0x55, 0x56)),
    "fft": Driver(0x800138AC, None, (0x80015138, 0x80015324), 0x80032A44, 0x16, 0xB8, 0x160, 0x82, 0x94, 0x98, 0x92, 0x7D, 0x84, 0x7E, 0x80018140, 0x50,
                  (0x64, 0x66, 0x68, 0x6A, 0x6C, 0x58, 0x5C, 0x60)),
}


def check(song: smdsmus.Song, raw: dict, game: str, memory: bytes) -> tuple[str, Counter, list]:
    """Returns the differences by kind, with the number of ticks and attacks compared, and the first ones."""
    import unicorn
    from unicorn import mips_const as mips
    driver = DRIVERS[game]
    machine = unicorn.Uc(unicorn.UC_ARCH_MIPS, unicorn.UC_MODE_MIPS32 | unicorn.UC_MODE_LITTLE_ENDIAN)
    machine.mem_map(0, 0x200000)
    machine.mem_write(0, memory)
    physical = 0x1FFFFFFF

    def write(address: int, data: bytes) -> None:
        machine.mem_write(address & physical, data)

    def call(routine: int, *arguments: int) -> None:
        for register, value in zip((mips.UC_MIPS_REG_A0, mips.UC_MIPS_REG_A1, mips.UC_MIPS_REG_A2), arguments):
            machine.reg_write(register, value)
        machine.reg_write(mips.UC_MIPS_REG_SP, STACK)
        machine.reg_write(mips.UC_MIPS_REG_RA, STOP)
        machine.emu_start(routine, STOP)

    write(SONG, bytes(STOP - SONG))
    write(SONG, song.data)
    place = BANKS
    link = driver.banks
    for data in raw.values():
        write(place, data[:0x30 + 16 * (struct.unpack_from("<I", data, 0x1C)[0] + 1)])
        write(place + 0x2C, bytes(4))
        write(link, struct.pack("<I", place))
        link = place + 0x2C
        place += 0x2000
    write(driver.reverb, struct.pack("<2I", 0x03E00008, 0))  # Return at once
    count = song.data[0x14]
    write(RECORD + 8, struct.pack("<I", SONG))
    write(RECORD + driver.count, bytes([count]))
    write(RECORD + driver.count + 2, song.data[0x16:0x18])  # Bank
    if driver.drums is None:
        write(RECORD + 0x15, b"\1")  # Parts of a beat, for the time signature
    elif song.data[0x15]:
        write(RECORD + 0x14, bytes([count]))
        call(driver.drums, RECORD, SONG)
    call(driver.setup, RECORD)

    played = smdsmus.perform(song)
    tempos = smdsmus.find_tempos(played.tracks, played.end)
    ours = {track.number: expected(track, song, played.end) for track in played.tracks}
    starts = {track.number: {note.start for note in track.notes} for track in played.tracks}
    envelopes = {track.number: track.envelopes for track in played.tracks}
    slid = {track.number: min((event.time for event in track.events if event.code == 0xEA), default=played.end) for track in read_once(song)}
    size, results, examples = driver.size, Counter(), []
    sounding = [False] * count
    started: dict = {}  # Sample and tuning at the start of the note. A program change counts from the next note
    tempo = None
    for time in range(played.end):
        for routine in driver.ticks:
            call(routine, RECORD, RECORD + driver.first, count)
        records = bytes(machine.mem_read(RECORD + driver.first & physical, size * count))
        results["ticks"] += 1
        tempo = tempos.get(time, tempo)
        played_tempo = struct.unpack("<h", machine.mem_read(RECORD + driver.tempo & physical, 2))[0]
        sliding = any(code == 0xA2 for track in played.tracks for _, code, _ in track.tempos)
        if time in tempos and played_tempo and not sliding and abs(played_tempo * smdsmus.TEMPO - tempo) > 0.01:
            results["tempo"] += 1
        for number in range(count):
            if number not in ours:
                continue
            base = number * size
            flags, = struct.unpack_from("<H", records, base + 2)
            if records[base:base + 2] == b"\0\0":
                flags = 2
            if flags & 2:
                sounding[number] = False
            if flags & 1:
                sounding[number] = True
                results["attacks"] += 1
            if flags & 0x303:
                write(RECORD + driver.first + base + 2, struct.pack("<H", flags & ~0x303))
            mine = ours[number].get(time) if time in ours[number] else None
            if flags & 1 or time in starts[number]:
                started[number] = (struct.unpack_from("<I", records, base + driver.sample)[0],
                                   struct.unpack_from("<h", records, base + driver.tune)[0])
            differences = []
            if (mine is not None) != sounding[number]:
                differences.append("sounding")
            elif mine:
                attack, key, pitch, velocity, program, volume, pan = mine
                if attack != bool(flags & 1):
                    differences.append("attack")
                if key is not None and key != records[base + driver.key]:
                    differences.append("key")
                if pitch is not None:
                    theirs = struct.unpack_from("<h", records, base + driver.pitch)[0] - started[number][1]
                    if abs(theirs - pitch) > 1.01:
                        differences.append("pitch")
                sample = smdsmus.find_sample(song, program)
                if flags & 1 and sample:
                    envelope = sample.envelope._replace(**smdsmus.changes_in(envelopes[number], time))
                    if envelope != tuple(records[base + place] for place in driver.envelope):
                        differences.append("envelope")
                if velocity != records[base + driver.velocity + 1]:
                    differences.append("velocity")
                theirs = struct.unpack_from("<I", records, base + driver.volume)[0] / (1 << 24)
                if abs(theirs - volume) > 0.01:
                    differences.append("volume")
                if pan != records[base + driver.pan + 1]:
                    differences.append("pan after a slide" if time >= slid[number] else "pan")
                if sample and started[number][0] != place_of(raw[program[0]], program[1]):
                    differences.append("sample")
            for kind in differences:
                results[kind] += 1
                if len(examples) < 8:
                    examples.append((kind, f"track {number} tick {time}", mine, records[base:base + 4].hex(), records[base + 0x54:base + 0x9C].hex()))
    return f"{song.id} {song.title}", results, examples


def place_of(bank: bytes, program: int) -> int:
    """Where the driver takes the sample of a program from."""
    return struct.unpack_from("<I", bank, 0x30 + 16 * program)[0] * (8 if bank[:4] == b"wds " else 1) + struct.unpack_from("<I", bank, 0x28)[0]


def read_once(song: smdsmus.Song) -> list:
    tracks = smdsmus.read_tracks(song)
    for track in tracks:
        track.play(None)
    return tracks


def expected(track: smdsmus.Track, song: smdsmus.Song, end: int) -> dict:
    """Tick -> (attack, key, pitch in 1/256 semitones, velocity, program, volume, pan) while the track sounds."""
    def spread(items: list) -> list:
        values, value, i = [], items[0][1], 0
        for time in range(end):
            while i < len(items) and items[i][0] <= time:
                value = items[i][1]
                i += 1
            values.append(value)
        return values

    volumes, pans = spread(track.volumes), spread(track.pans)
    bends = spread(track.pitches) if track.pitches else []
    found = {}
    for note in track.notes:
        drum = note.program[2]
        for time in range(note.start, note.end):
            found[time] = (not note.slurred and time == note.start, note.key if drum else None, None if drum else (note.key + bends[time]) * 256,
                           note.velocity, note.program[:2], volumes[time], pans[time])
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=DRIVERS)
    parser.add_argument("source", type=Path)
    parser.add_argument("rip", type=Path)
    parser.add_argument("songs", nargs="*")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    config = yaml.safe_load((REPO / "psx" / args.game / "songs.yaml").read_text(encoding="utf-8"))
    memory = psf.memory_of(psf.list_psfs(args.rip)[0])
    raw = []
    keep = smdsmus.read_bank

    def remember(data: bytes) -> tuple:
        number, bank = keep(data)
        found[number] = data
        return number, bank

    smdsmus.read_bank = remember
    found: dict = {}
    songs = []
    for song in smdsmus.GAMES[args.game](args.source, config, args.songs):
        songs.append(song)
        raw.append({number: found[number] for number in song.banks})
    total = Counter()
    with ProcessPoolExecutor(8) as pool:
        for name, results, examples in pool.map(partial(check, game=args.game, memory=memory), songs, raw):
            total.update(results)
            different = {kind: count for kind, count in results.items() if kind not in ("ticks", "attacks")}
            if different or args.verbose:
                print(f"{name}: {results['ticks']} ticks, {results['attacks']} attacks, different: {different or 'nothing'}")
            if args.verbose:
                print(*(f"    {example}" for example in examples), sep="\n")
    print(f"{len(songs)} songs, total: {dict(total)}")


if __name__ == "__main__":
    main()
