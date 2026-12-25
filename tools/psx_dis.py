"""Disassemble a range of a PlayStation executable, or print a table of addresses in it (gme-8lo.6.1).

    python tools/psx_dis.py SLUS_010.40 0x8001B20C 0x8001B250
    python tools/psx_dis.py SLUS_010.40 0x800305E0 --table 96 --first-opcode 0xA0

Covers the instructions sound drivers use; anything else prints as opNN. The executable must be a PS-X EXE
file. For a disc image, extract the file first. Driver tables already found are in docs/akao-psx-opcodes.md.
"""

import argparse
import struct
from pathlib import Path

REGISTERS = ('zero at v0 v1 a0 a1 a2 a3 t0 t1 t2 t3 t4 t5 t6 t7 '
             's0 s1 s2 s3 s4 s5 s6 s7 t8 t9 k0 k1 gp sp fp ra').split()
SHIFTS = {0: 'sll', 2: 'srl', 3: 'sra'}
VARIABLE_SHIFTS = {4: 'sllv', 6: 'srlv', 7: 'srav'}
JUMPS = {8: 'jr', 9: 'jalr'}
MOVES = {0x10: 'mfhi', 0x12: 'mflo'}
MULTIPLIES = {0x18: 'mult', 0x19: 'multu', 0x1A: 'div', 0x1B: 'divu'}
ARITHMETIC = {0x20: 'add', 0x21: 'addu', 0x22: 'sub', 0x23: 'subu', 0x24: 'and', 0x25: 'or', 0x26: 'xor',
              0x27: 'nor', 0x2A: 'slt', 0x2B: 'sltu'}
BRANCHES = {4: 'beq', 5: 'bne', 6: 'blez', 7: 'bgtz'}
REGIMM = {0: 'bltz', 1: 'bgez', 16: 'bltzal', 17: 'bgezal'}
IMMEDIATES = {8: 'addi', 9: 'addiu', 10: 'slti', 11: 'sltiu', 12: 'andi', 13: 'ori', 14: 'xori'}
MEMORY = {32: 'lb', 33: 'lh', 34: 'lwl', 35: 'lw', 36: 'lbu', 37: 'lhu', 38: 'lwr', 40: 'sb', 41: 'sh',
          42: 'swl', 43: 'sw', 46: 'swr'}


def disassemble(word: int, address: int) -> str:
    """Return the text of one instruction."""
    op, function = word >> 26, word & 63
    rs, rt, rd = (REGISTERS[word >> shift & 31] for shift in (21, 16, 11))
    immediate = word & 0xFFFF
    signed = immediate - 0x10000 if immediate & 0x8000 else immediate
    target = f'{address + 4 + signed * 4:08x}'
    if word == 0:
        return 'nop'
    if op == 0:
        if function in SHIFTS:
            return f'{SHIFTS[function]} {rd},{rt},{word >> 6 & 31}'
        if function in VARIABLE_SHIFTS:
            return f'{VARIABLE_SHIFTS[function]} {rd},{rt},{rs}'
        if function in JUMPS:
            return f'{JUMPS[function]} {rs}'
        if function in MOVES:
            return f'{MOVES[function]} {rd}'
        if function in MULTIPLIES:
            return f'{MULTIPLIES[function]} {rs},{rt}'
        return f"{ARITHMETIC.get(function, f'op0_{function:x}')} {rd},{rs},{rt}"
    if op in (2, 3):
        return f"{'j' if op == 2 else 'jal'} {(address + 4) & 0xF0000000 | (word & 0x3FFFFFF) << 2:08x}"
    if op == 1:
        kind = word >> 16 & 31
        return f"{REGIMM.get(kind, f'op1_{kind}')} {rs},{target}"
    if op in BRANCHES:
        return f'{BRANCHES[op]} {rs},{rt},{target}' if op < 6 else f'{BRANCHES[op]} {rs},{target}'
    if op == 15:
        return f'lui {rt},{immediate:#x}'
    if op in IMMEDIATES:
        return f'{IMMEDIATES[op]} {rt},{rs},{signed if op < 12 else hex(immediate)}'
    return f"{MEMORY.get(op, f'op{op:x}')} {rt},{signed:#x}({rs})"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('exe', type=Path)
    parser.add_argument('start', type=lambda text: int(text, 0))
    parser.add_argument('end', type=lambda text: int(text, 0), nargs='?')
    parser.add_argument('--table', type=int, metavar='COUNT', help='print COUNT addresses stored at START')
    parser.add_argument('--first-opcode', type=lambda text: int(text, 0), default=0, help='number of the first entry')
    args = parser.parse_args()
    if (args.end is None) == (args.table is None):
        parser.error('give either END or --table')

    data = args.exe.read_bytes()
    if data[:8] != b'PS-X EXE':
        parser.error('not a PS-X EXE file')
    base, size = struct.unpack_from('<II', data, 0x18)
    end = args.end if args.table is None else args.start + 4 * args.table
    if not base <= args.start < end <= base + size:
        parser.error(f'the range must lie in {base:#x}-{base + size:#x}')
    offset = args.start - base + 0x800
    for index, (word,) in enumerate(struct.iter_unpack('<I', data[offset:offset + (end - args.start) // 4 * 4])):
        if args.table is None:
            address = args.start + 4 * index
            print(f'{address:08x}  {disassemble(word, address)}')
        else:
            print(f'{args.first_opcode + index:02X}  {word:08x}')


if __name__ == '__main__':
    main()
