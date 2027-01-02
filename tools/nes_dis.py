#!/usr/bin/env python3
"""Disassemble a part of a .nes file, or find its tables of note periods (gme-55b.18).

Usage: python tools/nes_dis.py FILE --find-notes
       python tools/nes_dis.py FILE BANK START END
  BANK is the number of a 16 KB bank in hexadecimal. START and END are addresses as the game sees them (8000-BFFF or C000-FFFF).
  Everything in between is read as code, also data.
"""
import argparse
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nes_driver_check import MODES, OPCODES  # noqa: E402

FORMS = {"imm": "#${0:02X}", "zp": "${0:02X}", "zpx": "${0:02X},x", "zpy": "${0:02X},y", "izx": "(${0:02X},x)", "izy": "(${0:02X}),y",
         "abs": "${0:04X}", "abx": "${0:04X},x", "aby": "${0:04X},y", "ind": "(${0:04X})", "rel": "${0:04X}", "imp": "", "acc": "a"}


def disassemble(code: bytes, start: int) -> list[str]:
    lines, pos = [], 0
    while pos < len(code):
        name, mode = OPCODES.get(code[pos], (".byte", None))
        size = 1 + MODES.get(mode, 0)
        raw = code[pos:pos + size]
        if mode is None or len(raw) < size:
            text = ".byte " + " ".join(f"${byte:02X}" for byte in raw)
        else:
            value = int.from_bytes(raw[1:], "little")
            if mode == "rel":
                value = start + pos + 2 + (value ^ 0x80) - 0x80
            text = f"{name} {FORMS[mode].format(value)}"
        lines.append(f"{start + pos:04X}  {raw.hex(' '):8}  {text}")
        pos += size
    return lines


def find_notes(banks: bytes) -> list[str]:
    """Tables of 12 or more periods that fall by a semitone each. Their two bytes can be together, in either order, or in two tables."""
    found = []
    for name, step, low, high in (("low, high", 2, 0, 1), ("high, low", 2, 1, 0), *((f"split {size}", 1, 0, size) for size in range(12, 97))):
        pos = 0
        while pos + high + 12 * step < len(banks):
            size = 0
            before = None
            while pos + size * step + max(low, high) < len(banks):
                period = banks[pos + size * step + low] | (banks[pos + size * step + high] & 7) << 8
                if period < 20 or before and abs(12 * math.log2(before / period) - 1) > .25:
                    break
                before, size = period, size + 1
            if size >= 12 and not (step == 1 and size > high):
                found.append(f"bank {pos >> 14:X} at {pos & 0x3FFF | 0x8000:04X} ({name}): {size} notes")
                pos += size * step
            else:
                pos += 1
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    parser.add_argument("range", nargs="*", type=lambda s: int(s, 16), metavar="BANK START END")
    parser.add_argument("--find-notes", action="store_true")
    args = parser.parse_args()
    data = args.file.read_bytes()
    banks = data[16:16 + data[4] * 0x4000]
    if args.find_notes:
        print("\n".join(find_notes(banks)))
    elif len(args.range) == 3:
        bank, start, end = args.range
        offset = bank * 0x4000 + (start & 0x3FFF)
        print("\n".join(disassemble(banks[offset:offset + end - start], start)))
    else:
        parser.error("give BANK START END, or --find-notes")


if __name__ == "__main__":
    main()
