"""Turn a PlayStation 2 IOP module (.irx) into a PS-X EXE file, for psx_dis.py and ghidra_ask.py (gme-55b.15).

    python -I tools/irx_to_exe.py MODULE.irx OUT.exe [--base 0x80010000]

The I/O processor of the PS2 is the CPU of the first PlayStation. A module is a relocatable ELF file, so this applies its relocations for BASE.
Prints the sections and the tables of code addresses, such as the handlers of a driver's commands.
"""
import argparse
import struct
from pathlib import Path


def convert(elf: bytes, base: int) -> tuple[bytes, list[tuple[str, int, int]], int]:
    """Return the memory image at base, the sections (name, start, size) and the entry address."""
    if elf[:4] != b'\x7fELF':
        raise ValueError('not an ELF file')
    entry, _, sections = struct.unpack_from('<3I', elf, 0x18)
    size, count, names = struct.unpack_from('<3H', elf, 0x2E)
    heads = [struct.unpack_from('<10I', elf, sections + size * i) for i in range(count)]
    texts = heads[names][4] if names < count else 0
    memory = bytearray(max(h[3] + h[5] for h in heads if h[2] & 2))
    found = []
    for name, kind, flags, address, offset, length, *_ in heads:
        if flags & 2:  # Takes up memory
            if kind != 8:  # Not .bss
                memory[address:address + length] = elf[offset:offset + length]
            found.append((elf[texts + name:].split(b'\0')[0].decode('latin-1') if texts else '', base + address, length))
    for _, kind, _, _, offset, length, *_ in heads:
        if kind != 9:  # REL
            continue
        high = []  # HI16 relocations wait for the LO16 that completes them
        for pos in range(offset, offset + length, 8):
            where, info = struct.unpack_from('<2I', elf, pos)
            word, = struct.unpack_from('<I', memory, where)
            if info & 255 == 2:  # MIPS_32
                word = word + base & 0xFFFFFFFF
            elif info & 255 == 4:  # MIPS_26
                word = word & 0xFC000000 | (word & 0x3FFFFFF) + (base >> 2) & 0x3FFFFFF
            elif info & 255 == 5:  # MIPS_HI16
                high.append(where)
                continue
            elif info & 255 == 6:  # MIPS_LO16
                low = (word & 0xFFFF ^ 0x8000) - 0x8000
                for place in high:
                    upper, = struct.unpack_from('<I', memory, place)
                    value = (upper << 16) + low + base & 0xFFFFFFFF
                    struct.pack_into('<I', memory, place, upper & 0xFFFF0000 | (value + 0x8000 >> 16) & 0xFFFF)
                high = []
                word = word & 0xFFFF0000 | low + base & 0xFFFF
            struct.pack_into('<I', memory, where, word)
    return bytes(memory), found, base + entry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('module', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--base', type=lambda text: int(text, 0), default=0x80010000)
    args = parser.parse_args()
    memory, sections, entry = convert(args.module.read_bytes(), args.base)
    memory += bytes(-len(memory) % 2048)
    header = b'PS-X EXE' + bytes(8) + struct.pack('<4I', entry, 0, args.base, len(memory))
    args.out.write_bytes(header.ljust(2048, b'\0') + memory)
    for name, start, length in sections:
        print(f'{name:12} {start:08X} {length:6X}')
    code = next((start, start + length) for name, start, length in sections if name in ('.text', ''))
    words = struct.unpack(f'<{len(memory) // 4}I', memory)
    first = None
    for i, word in enumerate((*words, 0)):
        inside = code[0] <= word < code[1] and not word & 3
        if inside and first is None:
            first = i
        elif not inside and first is not None:
            if i - first >= 8:
                print(f'table of {i - first:3} at {args.base + 4 * first:08X}')
            first = None


if __name__ == '__main__':
    main()
