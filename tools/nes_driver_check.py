#!/usr/bin/env python3
"""Compare the songs of a NES extractor with what the game's own sound driver plays (gme-cq9.9).

A game's sound code has one entry to start a song and one to call per frame. This runs that code, from an NSF or .nes file, in
a small 6502 emulator, notes when the driver starts a note, and takes its pitch from the sound chip's registers.
Then it matches the notes of each voice with the MIDI file, in order. Length means the time until the driver's next note
or rest; slides and the choice of drums aren't compared, and volume only where GAMES says so.

Usage: python tools/nes_driver_check.py GAME FILE MIDI_FOLDER [--songs 0 a ...] [--jobs 8] [--show 5]
  GAME is mm1 (Mega Man, .nes), mm2 (Mega Man 2, NSF), bionic (Bionic Commando, .nes), lwings (Legendary Wings, .nes),
  smb (Super Mario Bros., .nes), wizwarr (Wizards & Warriors, .nes), tetris (Nintendo's, .nes), drmario (Dr. Mario, .nes),
  mario2, mario3 (Super Mario Bros. 2 and 3), zelda2 (Zelda II), punchout (Punch-Out!!), rcransom (River City Ransom), dodge (Super Dodge Ball),
  or of Konami's games lifeforce, contra, cv2 (Castlevania II) and tmnt (all .nes).
  The NSF must take the game's own song numbers. MIDI_FOLDER holds the extractor's mid files.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import math
from pathlib import Path
from statistics import median
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vgmtrans_compare import midi_events  # noqa: E402

CPU_CLOCK = 1789773
FRAME = 1 / 60
VOICES = ("Square 1", "Square 2", "Triangle", "Noise", "Samples")
TOM_SLIDE = 14  # Triangle notes whose period grows this much per frame are drums, on a track "Toms"

# start: function(cpu, song) for a driver without an entry to start a song.
# notes: address of the driver -> function(cpu) giving (voice, address of the note in the song, whether it is a note and no
# rest, how much the note's period changes per frame).
# bank, init, update: for a .nes file, the 16 KB bank with the sound code, seen at $8000, and the two entries.
# last: the bank at $C000, if it isn't the last one.
# drum_lengths: False if the drums are commands between notes.
# levels: compare the loudest level of the squares in the first frames of a note with the velocity.
# flat: semitones by which the driver's notes are lower than their names.
# early: the driver's first tick is shorter than the others, so its notes come up to 2 frames before those of the file. They are moved.
# delay: frames from the start of a note until the driver writes its pitch, if not 1.


def capcom(note: int, rest: int, ram: int = 0xE0) -> dict:
    """The hooks for Capcom's driver, with its variables from ram on: 0E counts the voices down, 0C points to the voice's data,
    which starts with its position."""
    count, data = ram + 0xE, ram + 0xC
    return {note: lambda c: (4 - c.ram[count], (c.word(c.word(data)) - 1) & 0xFFFF, bool(c.a | c.x),
                             (c.ram[c.word(data) + 9] ^ 0x80) - 0x80),
            rest: lambda c: (4 - c.ram[count], (c.word(c.word(data)) - 1) & 0xFFFF, False, 0)}


def mario(voice: int, position: int, sounds) -> object:
    """A hook for Super Mario Bros., where A holds the note, $F5 points to the song, and position is the place of the voice in it."""
    return lambda c: (voice, c.word(0xF5) + c.ram[position] - 1 & 0xFFFF, sounds(c.a), 0)


def mario_start(cpu, song: int) -> None:
    """Songs 0 to 7 are the bits of $FC (events), 8 to F those of $FB (levels). The level theme, bit 0 of $FB, is a chain from song 10 on."""
    cpu.ram[0x770] = 1  # sound on
    cpu.ram[0xFC if song < 8 else 0xFB] = 1 if song == 0x10 else 1 << (song & 7)


def wizards(cpu) -> tuple | None:
    """The hook for Wizards & Warriors, where X is 4 times the voice. A rest changes nothing in the sound chip, so it is only
    one if the note fades or has a time limit. A note with volume 0 is a rest."""
    volume, square = cpu.ram[0x7C0 + cpu.x], cpu.x != 8
    held = (volume & 0x30) == 0x30 if square else volume & 0x80
    note = cpu.a & 0x7F
    if not note and held:
        return None
    return cpu.x >> 2, cpu.word(0xC1) + cpu.y, bool(note and not (square and volume & 0x1F == 0x10)), 0


def tanaka(note: int, drums: int, sample: int) -> dict:
    """The hook for Tetris and Dr. Mario, where A is the byte of the note and X the voice. In drums is the volume of each noise.
    The bits of sample say which sample sounds with it, as voice 4."""
    def hook(cpu) -> None:
        address = cpu.word(0xE6) + cpu.ram[0x6AC + cpu.x] - 1 & 0xFFFF
        cpu.log.append((cpu.x, address, cpu.a != 2 if cpu.x < 3 else cpu.ram[drums + (cpu.a & ~sample)] != 0x10, 0))
        if cpu.x == 3:
            cpu.log.append((4, address, bool(cpu.a & sample), 0))
    return {note: hook}


def tanaka_start(cpu, song: int) -> None:
    """The game puts the number of the song in $6F5."""
    cpu.ram[0x6F5] = song


def konami(note: int, rest: int, drum: int, noises: str, samples: str, pointer: int = 0xE0, percussion: int = 3) -> dict:
    """The hooks for Konami's driver, where Y is the place of the command from the address at pointer, and X the channel.
    noises and samples say which drums play on which of the two channels, the samples as voice 4."""
    def hook(cpu) -> None:
        address = cpu.word(pointer) + cpu.y & 0xFFFF
        command = cpu.ram[address] >> 4
        drum = f"{command:X}"
        if cpu.x < 3:
            cpu.log.append((cpu.x, address, command < 0xC, 0))
        elif cpu.x == percussion:
            cpu.log.append((3, address, drum in noises, 0))
            cpu.log.append((4, address, drum in samples, 0))
    return {note: hook, rest: hook, drum: hook}


def konami_life_force(cpu) -> tuple | None:
    """The hook for Life Force, where the drums are commands among those of the other voices."""
    address, command = cpu.word(0xE6) + cpu.y & 0xFFFF, cpu.ram[cpu.word(0xE6) + cpu.y & 0xFFFF]
    if cpu.x > 2:
        return None
    return (3, address, True, 0) if command >= 0xE0 else (cpu.x, address, command < 0xC0, 0)


def kondo(base: int, hooks: dict) -> dict:
    """The hooks for Super Mario Bros. 2 and 3, where A is the byte of the note and base points to the segment. hooks has the voice
    and its place in the segment for each address. Mario 2's second one for the triangle is also passed after notes."""
    def hook(voice: int, position: int, silence: bool) -> object:
        rests = ((0x7E,), (0x7E,), (0, 0x7E), (1, 0x7E), (0x7E,))[voice]
        return lambda c: None if silence and c.a else (voice, c.word(base) + c.ram[position] - 1 & 0xFFFF, c.a not in rests, 0)
    return {address: hook(*values) for address, values in hooks.items()}


def kondo_start(songs: int, jingles: int) -> object:
    """Songs from F1 on are the bits of one variable, the others the value of the other."""
    def start(cpu, song: int) -> None:
        cpu.ram[jingles if song > 0xF0 else songs] = 1 << song - 0xF1 if song > 0xF0 else song
    return start


def nintendo(base: int, hooks: dict) -> dict:
    """The hooks for Zelda II and Punch-Out!!, where A is the byte of the note, Y its place in the segment and base points to that.
    hooks has the voice and the byte of a rest for each address, and the bits of the byte that are the note."""
    def hook(voice: int, rest: int, bits: int) -> object:
        return lambda c: (voice, c.word(base) + c.y & 0xFFFF, c.a & bits != rest, 0)
    return {address: hook(*values) for address, values in hooks.items()}


def zelda2_start(cpu, song: int) -> None:
    """F1 is the title. In the others the high digit is the kind of place and the low one the song. Song 1 is the intro of 2."""
    if song == 0xF1:
        cpu.ram[0xEA] = 1
    else:
        cpu.ram[0x707], cpu.ram[0xEB] = song >> 4, 1 if song & 15 == 2 else 1 << (song & 15) - 1


def punchout_start(cpu, song: int) -> None:
    cpu.ram[0xF2] = song


def technos(note: int, rest: int, pointer: int, flags: int, pitch: int) -> dict:
    """The hooks for River City Ransom and Super Dodge Ball, where X is the voice and Y the place of the command from the address at
    pointer. flags and pitch are variables of the voices; 8 bytes after the flags is whether the voice sounds."""
    transposition = pitch + (0x50 if flags == 0x706 else 0x58)

    def hook(cpu) -> tuple | None:
        # Without a new start, the same pitch goes on
        sounds = cpu.ram[flags + 8 + cpu.x] & 0x80 and not cpu.ram[flags + cpu.x] & 0x80
        if sounds and (cpu.a + cpu.ram[transposition + cpu.x]) & 0x3F == cpu.ram[pitch + cpu.x]:
            return None
        return cpu.x, cpu.word(pointer) + cpu.y & 0xFFFF, True, 0
    return {note: lambda c: hook(c) if c.x < 4 else None,
            rest: lambda c: (c.x, c.word(pointer) + c.y - 1 & 0xFFFF, False, 0) if c.x < 4 else None}


def technos_start(variable: int) -> object:
    def start(cpu, song: int) -> None:
        for number in (0, song):  # 0 silences everything
            cpu.ram[variable] = number
            cpu.call(0x8000)
    return start


GAMES = {
    "mm1": {"notes": capcom(0x9789, 0x9923), "bank": 4, "init": 0x9003, "update": 0x9000},
    "mm2": {"notes": capcom(0x877D, 0x8917)},
    "bionic": {"notes": capcom(0x877D, 0x8917, 0x00), "bank": 12, "init": 0x8003, "update": 0x8000},
    "lwings": {"notes": capcom(0x977D, 0x9917, 0xDA), "bank": 5, "init": 0x9003, "update": 0x9000},
    "smb": {"notes": {0xF78A: mario(1, 0xF7, lambda a: a != 4), 0xF7E9: mario(0, 0xF8, lambda a: a != 4),
                      0xF83E: mario(2, 0xF9, lambda a: a != 4), 0xF893: mario(3, 0x7B0, lambda a: a == 0x20 or bool(a & 0x10)),
                      0xF86A: lambda c: None if c.a else (2, c.word(0xF5) + c.ram[0xF9] - 1, False, 0)},
            "bank": 0, "start": mario_start, "update": 0xF2D0},
    "tetris": {"notes": tanaka(0xE91B, 0xE5AB, 0xC0), "bank": 0, "last": 1, "start": tanaka_start, "update": 0xE000, "delay": 0},
    "drmario": {"notes": tanaka(0xDECD, 0xDB3A, 0xE0), "bank": 0, "last": 1, "start": tanaka_start, "update": 0xD470, "delay": 0},
    "wizwarr": {"notes": {0xEDD8: wizards}, "bank": 0, "last": 1, "init": 0xECEF, "update": 0xEE55},
    "lifeforce": {"notes": {0x84E8: konami_life_force, 0x84A5: konami_life_force}, "bank": 3, "init": 0xFDAC, "update": 0x8001, "delay": 0, "levels": True, "drum_lengths": False},
    "contra": {"notes": konami(0x8395, 0x8500, 0x82A9, "034567", "123467"), "bank": 1, "init": 0x879B, "update": 0x80D5, "delay": 0, "levels": True},
    "cv2": {"notes": konami(0x9A53, 0x9A53, 0x9A53, "0123456789", "AB", 0xA1, 5), "bank": 0, "init": 0xA29B, "update": 0x967D, "delay": 0, "levels": True},
    "mario2": {"notes": kondo(0xBB, {0x847D: (1, 0x613, False), 0x84F5: (0, 0x614, False), 0x8566: (2, 0x615, False), 0x8582: (2, 0x615, True),
                                     0x85B2: (3, 0x616, False), 0x8606: (4, 0x5FF, False)}),
               "pages": {0x8000: 4, 0xA000: 5, 0xC000: 14, 0xE000: 15}, "start": kondo_start(0x600, 0x603), "update": 0x8000, "delay": 0, "levels": True},
    "mario3": {"notes": kondo(0x6B, {0xE53D: (1, 0x4FE, False), 0xE5EC: (0, 0x4FF, False), 0xE68E: (2, 0x4D0, False), 0xE6B4: (2, 0x4D0, True),
                                     0xE6E3: (3, 0x4D1, False), 0xE72F: (4, 0x4D2, False)}),
               "pages": {0x8000: 30, 0xA000: 28, 0xC000: 29, 0xE000: 31}, "start": kondo_start(0x4F5, 0x4F4), "update": 0xA000, "delay": 0, "levels": True},
    "zelda2": {"notes": nintendo(0xE0, {0x9CA0: (1, 2, 0x3E), 0x9CF8: (0, 2, 0x3E), 0x9D49: (2, 2, 0x3E), 0x9D87: (3, 0, 0x3E),
                                        0x839A: (1, 2, 0xFF), 0x8422: (0, 2, 0xFF), 0x8473: (2, 2, 0xFF), 0x84BC: (3, 0x16, 0xFF),
                                        0x835D: (0, 2, 0xFF)}),
               "pages": {0x8000: 12, 0xA000: 13, 0xC000: 14, 0xE000: 15}, "start": zelda2_start,
               "update": lambda song: 0x8000 if song == 0xF1 else 0x9000, "delay": 0, "levels": True},
    "punchout": {"notes": nintendo(0xF8, {0x8A42: (1, 2, 0xFF), 0x8AF6: (0, 2, 0xFF), 0x8B82: (2, 2, 0xFF), 0x8C4B: (3, 0x16, 0xFF)}),
                 "pages": {0x8000: 8, 0xA000: 13, 0xC000: 14, 0xE000: 15}, "start": punchout_start, "update": 0x8000, "delay": 0, "levels": True},
    "rcransom": {"notes": technos(0x823F, 0x8341, 0x00, 0x740, 0x76B), "bank": 5, "start": technos_start(0x7FF), "update": 0x8003, "levels": True, "flat": 0.25, "early": True},
    "dodge": {"notes": technos(0x81DF, 0x82ED, 0x61, 0x706, 0x731), "bank": 0, "start": technos_start(0x701), "update": 0x8003, "levels": True, "flat": 0.25, "early": True},
    "tmnt": {"notes": konami(0x8B3E, 0x8CFB, 0x8972, "0123456789A", "B"), "bank": 0, "init": 0x9057, "update": 0x8644, "delay": 0, "levels": True},
}

MODES = {"imm": 1, "zp": 1, "zpx": 1, "zpy": 1, "izx": 1, "izy": 1, "abs": 2, "abx": 2, "aby": 2, "ind": 2, "rel": 1, "imp": 0, "acc": 0}
OPCODES = {}
for name, codes in {
    "ora": "09imm 05zp 15zpx 0Dabs 1Dabx 19aby 01izx 11izy", "and": "29imm 25zp 35zpx 2Dabs 3Dabx 39aby 21izx 31izy",
    "eor": "49imm 45zp 55zpx 4Dabs 5Dabx 59aby 41izx 51izy", "adc": "69imm 65zp 75zpx 6Dabs 7Dabx 79aby 61izx 71izy",
    "sbc": "E9imm E5zp F5zpx EDabs FDabx F9aby E1izx F1izy", "cmp": "C9imm C5zp D5zpx CDabs DDabx D9aby C1izx D1izy",
    "cpx": "E0imm E4zp ECabs", "cpy": "C0imm C4zp CCabs", "bit": "24zp 2Cabs",
    "lda": "A9imm A5zp B5zpx ADabs BDabx B9aby A1izx B1izy", "ldx": "A2imm A6zp B6zpy AEabs BEaby", "ldy": "A0imm A4zp B4zpx ACabs BCabx",
    "sta": "85zp 95zpx 8Dabs 9Dabx 99aby 81izx 91izy", "stx": "86zp 96zpy 8Eabs", "sty": "84zp 94zpx 8Cabs",
    "asl": "0Aacc 06zp 16zpx 0Eabs 1Eabx", "rol": "2Aacc 26zp 36zpx 2Eabs 3Eabx", "lsr": "4Aacc 46zp 56zpx 4Eabs 5Eabx",
    "ror": "6Aacc 66zp 76zpx 6Eabs 7Eabx", "inc": "E6zp F6zpx EEabs FEabx", "dec": "C6zp D6zpx CEabs DEabx",
    "bpl": "10rel", "bmi": "30rel", "bvc": "50rel", "bvs": "70rel", "bcc": "90rel", "bcs": "B0rel", "bne": "D0rel", "beq": "F0rel",
    "jmp": "4Cabs 6Cind", "jsr": "20abs", "rts": "60imp", "rti": "40imp", "pha": "48imp", "pla": "68imp", "php": "08imp", "plp": "28imp",
    "tax": "AAimp", "tay": "A8imp", "txa": "8Aimp", "tya": "98imp", "tsx": "BAimp", "txs": "9Aimp", "inx": "E8imp", "iny": "C8imp",
    "dex": "CAimp", "dey": "88imp", "clc": "18imp", "sec": "38imp", "cli": "58imp", "sei": "78imp", "clv": "B8imp", "cld": "D8imp",
    "sed": "F8imp", "nop": "EAimp"}.items():
    for code in codes.split():
        OPCODES[int(code[:2], 16)] = (name, code[2:])
BRANCHES = {"bpl": ("n", 0), "bmi": ("n", 1), "bvc": ("v", 0), "bvs": ("v", 1), "bcc": ("c", 0), "bcs": ("c", 1), "bne": ("z", 0), "beq": ("z", 1)}
FLAGS = {"clc": ("c", 0), "sec": ("c", 1), "clv": ("v", 0), "cli": ("i", 0), "sei": ("i", 1), "cld": ("d", 0), "sed": ("d", 1)}
MOVES = {"tax": ("a", "x"), "tay": ("a", "y"), "txa": ("x", "a"), "tya": ("y", "a"), "tsx": ("s", "x")}
STOP = 0xFFFF  # Return address of a call from outside


class Cpu:
    """A 6502 with 64 KB of memory and no other devices. Writes to the sound chip stay in memory, those from rom on do nothing."""

    def __init__(self, hooks: dict, rom: int = 0x8000):
        self.rom = rom
        self.ram = bytearray(0x10000)
        self.a = self.x = self.y = 0
        self.s = 0xFF
        self.n = self.v = self.d = self.i = self.z = self.c = 0
        self.hooks = hooks
        self.log = []

    def word(self, address: int) -> int:
        return self.ram[address] | self.ram[address + 1 & 0xFFFF] << 8

    def push(self, value: int) -> None:
        self.ram[0x100 + self.s] = value
        self.s = self.s - 1 & 0xFF

    def pull(self) -> int:
        self.s = self.s + 1 & 0xFF
        return self.ram[0x100 + self.s]

    def flags(self, value: int) -> int:
        self.n, self.z = value >> 7, int(value == 0)
        return value

    def add(self, value: int) -> None:
        total = self.a + value + self.c
        self.v = (~(self.a ^ value) & (self.a ^ total)) >> 7 & 1
        self.c = total >> 8
        self.a = self.flags(total & 0xFF)

    def address(self, mode: str, pc: int) -> int:
        """Address of the operand at pc."""
        ram = self.ram
        if mode == "imm":
            return pc
        if mode == "zp":
            return ram[pc]
        if mode == "izy":
            low = ram[pc]
            return (ram[low] | ram[low + 1 & 0xFF] << 8) + self.y & 0xFFFF
        if mode == "abs":
            return self.word(pc)
        if mode == "abx":
            return self.word(pc) + self.x & 0xFFFF
        if mode == "aby":
            return self.word(pc) + self.y & 0xFFFF
        if mode == "zpx":
            return ram[pc] + self.x & 0xFF
        if mode == "zpy":
            return ram[pc] + self.y & 0xFF
        if mode == "izx":
            low = ram[pc] + self.x & 0xFF
            return ram[low] | ram[low + 1 & 0xFF] << 8
        low = self.word(pc)  # ind: the high byte comes from the same page
        return ram[low] | ram[low & 0xFF00 | low + 1 & 0xFF] << 8

    def call(self, pc: int, a: int = 0, x: int = 0) -> None:
        """Run a subroutine to its end."""
        ram, hooks = self.ram, self.hooks
        self.a, self.x, self.s = a, x, 0xFF
        self.push(STOP - 1 >> 8)
        self.push(STOP - 1 & 0xFF)
        for _ in range(200000):
            if pc == STOP:
                return
            if pc in hooks:
                event = hooks[pc](self)
                if event:
                    self.log.append(event)
            code = ram[pc]
            if code not in OPCODES:
                raise ValueError(f"opcode {code:02X} at {pc:04X} is not supported")
            op, mode = OPCODES[code]
            pc += 1
            at = self.address(mode, pc) if mode not in ("imp", "acc", "rel") else 0
            following = pc + MODES[mode]
            if op in BRANCHES:
                flag, wanted = BRANCHES[op]
                if getattr(self, flag) == wanted:
                    following += ram[pc] - (ram[pc] >> 7 << 8)
            elif op == "lda":
                self.a = self.flags(ram[at])
            elif op == "ldx":
                self.x = self.flags(ram[at])
            elif op == "ldy":
                self.y = self.flags(ram[at])
            elif op in ("sta", "stx", "sty"):
                if at < self.rom:
                    ram[at] = getattr(self, op[2])
            elif op == "adc":
                self.add(ram[at])
            elif op == "sbc":
                self.add(ram[at] ^ 0xFF)
            elif op in ("cmp", "cpx", "cpy"):
                register = {"cmp": self.a, "cpx": self.x, "cpy": self.y}[op]
                self.c = int(register >= ram[at])
                self.flags(register - ram[at] & 0xFF)
            elif op == "and":
                self.a = self.flags(self.a & ram[at])
            elif op == "ora":
                self.a = self.flags(self.a | ram[at])
            elif op == "eor":
                self.a = self.flags(self.a ^ ram[at])
            elif op == "bit":
                self.z, self.n, self.v = int(not self.a & ram[at]), ram[at] >> 7, ram[at] >> 6 & 1
            elif op in ("asl", "rol", "lsr", "ror", "inc", "dec"):
                value = self.a if mode == "acc" else ram[at]
                if op == "inc":
                    value = value + 1 & 0xFF
                elif op == "dec":
                    value = value - 1 & 0xFF
                elif op in ("asl", "rol"):
                    value = value << 1 | (self.c if op == "rol" else 0)
                    self.c, value = value >> 8, value & 0xFF
                else:
                    carry, value = value & 1, value >> 1 | (self.c << 7 if op == "ror" else 0)
                    self.c = carry
                self.flags(value)
                if mode == "acc":
                    self.a = value
                else:
                    ram[at] = value
            elif op == "jmp":
                following = at
            elif op == "jsr":
                self.push(pc + 1 >> 8)
                self.push(pc + 1 & 0xFF)
                following = at
            elif op == "rts":
                following = (self.pull() | self.pull() << 8) + 1
            elif op in ("inx", "iny", "dex", "dey"):
                value = getattr(self, op[2]) + (1 if op[0] == "i" else -1) & 0xFF
                setattr(self, op[2], self.flags(value))
            elif op in FLAGS:
                setattr(self, *FLAGS[op])
            elif op in MOVES:
                source, target = MOVES[op]
                setattr(self, target, self.flags(getattr(self, source)))
            elif op == "txs":
                self.s = self.x
            elif op == "pha":
                self.push(self.a)
            elif op == "pla":
                self.a = self.flags(self.pull())
            elif op == "php":
                self.push(self.n << 7 | self.v << 6 | 0x30 | self.d << 3 | self.i << 2 | self.z << 1 | self.c)
            elif op in ("plp", "rti"):
                p = self.pull()
                self.n, self.v, self.d, self.i, self.z, self.c = p >> 7, p >> 6 & 1, p >> 3 & 1, p >> 2 & 1, p >> 1 & 1, p & 1
                if op == "rti":
                    following = self.pull() | self.pull() << 8
            pc = following & 0xFFFF
        raise ValueError("the call doesn't return")


def play(game: str, path: Path, song: int, frames: int) -> list[list[tuple]]:
    """For each voice, the driver's (frame, address, MIDI key or noise period or None for a rest, slide, level of a square)."""
    data, info = path.read_bytes(), GAMES[game]
    cpu = Cpu(info["notes"])
    if data[:4] == b"NES\x1a" and "pages" in info:
        init, update = None, info["update"](song) if callable(info["update"]) else info["update"]
        for address, page in info["pages"].items():
            cpu.ram[address:address + 0x2000] = data[16 + page * 0x2000:16 + (page + 1) * 0x2000]
    elif data[:4] == b"NES\x1a" and "bank" in info:
        init, update = info.get("init"), info["update"]
        for address, bank in ((0x8000, info["bank"]), (0xC000, info.get("last", data[4] - 1))):
            cpu.ram[address:address + 0x4000] = data[16 + bank * 0x4000:16 + (bank + 1) * 0x4000]
    elif data[:5] == b"NESM\x1a" and not any(data[0x70:0x78]):
        load, init, update = struct.unpack_from("<3H", data, 8)
        cpu.ram[load:load + len(data) - 0x80] = data[0x80:]
    else:
        raise ValueError(f"{path} is not the kind of file that {game} needs, or it is an NSF with bank switching")
    if "start" in info:
        info["start"](cpu, song)
    else:
        cpu.call(init, song)
    voices = [[] for _ in VOICES]
    levels = defaultdict(int)
    delay, flat = info.get("delay", 1), info.get("flat", 0)

    def sound(voice: int, frame: int) -> None:
        """Take the pitch and level of the voice's last note from the sound chip."""
        notes = voices[voice]
        if not notes:
            return
        if notes[-1][0] == frame - delay and notes[-1][2] is True:
            period = cpu.word(0x4002 + voice * 4) & (0x0F if voice >= 3 else 0x7FF)
            hertz = CPU_CLOCK / (32 if voice == 2 else 16) / max(1, period - notes[-1][3] + 1)
            notes[-1] = (*notes[-1][:2], period if voice >= 3 else round(69 + flat + 12 * math.log2(hertz / 440)), notes[-1][3])
        if voice < 2 and delay <= frame - notes[-1][0] < delay + 8:
            start = voice, notes[-1][0]
            levels[start] = max(levels[start], cpu.ram[0x4000 + voice * 4] & 0x0F)

    for frame in range(frames):
        cpu.log = []
        cpu.call(update)
        # A voice can read several commands in a frame. The last note or rest is the one that sounds
        started = {v: rest for v, *rest in cpu.log}
        for voice, notes in enumerate(voices):
            # Most drivers silence the voice on the frame of a new note, and write the pitch on the next one
            if delay:
                sound(voice, frame)
            if voice in started:
                notes.append((frame, *started[voice]))
            if not delay:
                sound(voice, frame)
    return [[(frame, at, None if key is False else key, slide, levels.get((voice, frame))) for frame, at, key, slide in notes]
            for voice, notes in enumerate(voices)]


def midi_notes(path: Path) -> dict[str, list]:
    """Track name -> (start, end, key, velocity) of its notes in frames, in order of their start."""
    ticks = int.from_bytes(path.read_bytes()[12:14], "big")
    names, open_notes, spans, tempos = {}, defaultdict(list), defaultdict(list), []
    for track, time, status, data in midi_events(path):
        if status == 0xFF and data[0] == 3:
            names[track] = data[2:].decode("latin-1")
        elif status == 0xFF and data[0] == 0x51:
            tempos.append((time, int.from_bytes(data[2:5], "big")))
        elif status >> 4 == 9 and data[1]:
            open_notes[track, data[0]].append((time, data[1]))
        elif status >> 4 in (8, 9) and open_notes[track, data[0]]:
            start, velocity = open_notes[track, data[0]].pop(0)
            spans[track].append((start, time, data[0], velocity))

    def frames(tick: int) -> float:
        seconds, at, tempo = 0.0, 0, 500000
        for time, following in sorted(tempos, key=lambda t: t[0]):
            if time >= tick:
                break
            seconds, at, tempo = seconds + (time - at) * tempo, time, following
        return (seconds + (tick - at) * tempo) / ticks / 1e6 / FRAME

    return {names.get(track, str(track)): [(frames(a), frames(b), *rest) for a, b, *rest in sorted(items)]
            for track, items in spans.items()}


def compare(theirs: list, ours: list, noise: bool) -> dict:
    """Match two lists of (start, end, key, ...) by start, to within a frame, and list the notes that differ."""
    pairs, missing, rest = [], [], list(ours)
    for note in theirs:
        while rest and rest[0][0] < note[0] - 1.01:
            missing.append((None, rest.pop(0)))
        if rest and rest[0][0] <= note[0] + 1.01:
            pairs.append((note, rest.pop(0)))
        else:
            missing.append((note, None))
    return {"driver": len(theirs), "ours": len(ours), "matched": len(pairs), "alone": missing + [(None, note) for note in rest],
            "length": [(a, b) for a, b in pairs if a[1] is not None and abs(a[1] - b[1]) > 1.01],
            "key": [(a, b) for a, b in pairs if a[2] != b[2] and not noise],
            "level": [(a, b) for a, b in pairs if a[4] is not None and round(127 * math.sqrt(a[4] / 15)) != b[3]]}


def check(game: str, rom: Path, item: tuple[int, Path]) -> tuple[str, dict]:
    song, path = item
    voices = midi_notes(path)
    end = max((end for notes in voices.values() for _, end, *_ in notes), default=0)
    played = play(game, rom, song, math.ceil(end) + 2)
    if GAMES[game].get("early"):
        starts = [[note[0] for note in notes if note[2] is not None] for notes in played]
        shift = median(ours[0] - start for name, theirs in zip(VOICES, starts) for ours, start in list(zip(voices.get(name, []), theirs))[1:20])
        end -= shift
        voices = {name: [(max(0, a - shift), b - shift, *rest) for a, b, *rest in notes] for name, notes in voices.items()}
    snares = [note for note in voices.get("Noise", []) if note[2] == 38]
    # The notes that a tom or a noise can be part of
    partners = {"Toms": snares, "Noise": voices.get("Toms", [])}

    def near(notes: list, frame: int) -> bool:
        return any(abs(frame - note[0]) <= 1.01 for note in notes)

    report = {}
    levels = GAMES[game].get("levels")
    for voice, name in enumerate(VOICES):
        theirs = defaultdict(list)
        for (frame, address, key, slide, level), following in zip(played[voice], [*played[voice][1:], None]):
            if key is not None and frame < end - 1 and not (levels and level == 0):
                track = "Toms" if voice == 2 and slide >= TOM_SLIDE else name
                # A tom with a snare drum is one sound, and the file may have only one of them
                if near(voices.get(track, []), frame) or not near(partners.get(track, []), frame):
                    theirs[track].append((frame, min(following[0], end) if following else None, key, address, level if levels else None))
        for track in (name, "Toms") if voice == 2 else (name,):
            if voice == 3 and not GAMES[game].get("drum_lengths", True):
                theirs[track] = [(start, None, *rest) for start, _, *rest in theirs[track]]
            report[track] = compare(theirs[track], voices.get(track, []), track in ("Noise", "Toms", "Samples"))
    return path.stem, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", choices=GAMES)
    parser.add_argument("rom", type=Path, metavar="FILE", help="NSF or .nes")
    parser.add_argument("midi", type=Path)
    parser.add_argument("--songs", nargs="*", type=lambda s: int(s, 16), help="hexadecimal")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--show", type=int, default=5, help="examples per voice and kind of difference")
    args = parser.parse_args()
    files = [(int(path.name[:2], 16), path) for path in sorted(args.midi.glob("*.mid"))]
    files = [item for item in files if not args.songs or item[0] in args.songs]
    totals = Counter()
    with ProcessPoolExecutor(args.jobs) as pool:
        for title, report in pool.map(partial(check, args.game, args.rom), files):
            print(title)
            for name, result in report.items():
                counts = {k: len(v) if isinstance(v, list) else v for k, v in result.items()}
                totals.update(counts)
                if not counts["driver"] and not counts["ours"]:
                    continue
                print(f"  {name:8} " + "  ".join(f"{k} {v:4}" for k, v in counts.items()))
                for kind in ("alone", "length", "key", "level"):
                    for theirs, ours in result[kind][:args.show]:
                        print(f"    {kind}: driver " + (f"{theirs[0]}-{theirs[1]} key {theirs[2]} at {theirs[3]:04X}" + (f" level {theirs[4]}" if theirs[4] else "") if theirs else "none")
                              + ", ours " + (f"{ours[0]:.1f}-{ours[1]:.1f} key {ours[2]} velocity {ours[3]}" if ours else "none"))
    print(f"{len(files)} songs: " + ", ".join(f"{k} {v}" for k, v in totals.items()))


if __name__ == "__main__":
    main()
