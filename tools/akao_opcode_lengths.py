"""Compare the operand counts in an akao/*.yaml with the length tables in the PSX game itself (gme-9rr).

    python tools/akao_opcode_lengths.py akao/ff9.yaml IMAGE

Prints opcodes whose counts differ, and opcodes the game's table leaves at zero (jumps, track ends and
unused ones), whose length has to be read from their handlers. FF8, FF9 and Chrono Cross only.
"""

import argparse
import contextlib
import io
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('config')
    parser.add_argument('image')
    args = parser.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'akao'))
    from extractor import SequenceExtractor

    with contextlib.redirect_stdout(io.StringIO()):
        handler = SequenceExtractor(args.config, args.image).format_handler
    if not getattr(handler, 'oplen', None):
        parser.error('this format has no length table')

    for table, first, count in ((handler.oplen, 0xA0, 0x50), (handler.fe_oplen, 0xFE00, 0x20)):
        for index, stored in enumerate(table[:count]):
            opcode = handler.opcode_dispatch.get(first + index)
            params = opcode['params'] if opcode else None
            name = opcode['semantic'] if opcode else 'not in the YAML file'
            if stored == 0:
                print(f'zero      {first + index:X}: YAML has {params} ({name})')
            elif params != stored - 1:
                print(f'MISMATCH  {first + index:X}: YAML has {params}, the game {stored - 1} ({name})')


if __name__ == '__main__':
    main()
