# /// script
# requires-python = ">=3.10"
# dependencies = ["pyghidra==3.2.0", "jpype1==1.5.2"]  # the versions that Ghidra 12.2 comes with
# ///
"""Show a sound driver's routines as C with Ghidra, or find which of them touch something (gme-gib.3).

    uv run tools/ghidra_ask.py PROJECT SCUS_941.63 8003145c
    uv run tools/ghidra_ask.py PROJECT SCUS_941.63 --table 80049aa8 --first-opcode a0 --count 96 --listing --grep "0x38\\("
    uv run tools/ghidra_ask.py PROJECT song.spc 0554
    uv run tools/ghidra_ask.py PROJECT mario2.nes 8361 --listing

PROJECT is a folder for the Ghidra project, outside the repository. The first run imports and analyses the file
(about half a minute); later runs open the saved result. FILE is a PS-X EXE, or any file that Ghidra recognises.
SPC and .nes files need the ghidra-retro-machines extension. Addresses are in hexadecimal. One in a switched bank is
shown in every bank that has a function there, or give the bank as Ghidra names it: WA000_B28::a084.

--table names a table of handler addresses. Ghidra doesn't follow such tables, so it has no functions for the
handlers until this makes them; they are saved in the project. With --table, --grep looks only at the handlers,
not at routines they call. --listing uses instructions instead of C. Search those for a field of a structure: the
C shows offset 0x38 as [0xe] in one function and + 0x38 in another, so a search in C can miss some.

Set GHIDRA_INSTALL_DIR to the Ghidra folder. See docs/ghidra-for-drivers.md.
"""
import argparse
from pathlib import Path
import re

import pyghidra


def import_file(project, path: Path):
    """Import and analyse one file, and save it in the project."""
    from java.lang import Object

    loader = pyghidra.program_loader().project(project).source(str(path)).name(path.name)
    header = path.read_bytes()[:0x20]
    playstation = header.startswith(b"PS-X EXE")
    if playstation:
        base = int.from_bytes(header[0x18:0x1C], "little")
        loader = (loader.loaders("BinaryLoader").language("MIPS:LE:32:default")
                  .addLoaderArg("-loader-fileOffset", "0x800").addLoaderArg("-loader-baseAddr", hex(base)))
    with loader.load() as results:
        program = results.getPrimaryDomainObject(Object())
        if playstation:
            start = int.from_bytes(header[0x10:0x14], "little")
            with pyghidra.transaction(program, "Entry point"):
                make_function(program, program.getAddressFactory().getAddress(f"{start:x}"))
        pyghidra.analyze(program)
        results.save(pyghidra.task_monitor())


def make_function(program, address) -> bool:
    """Disassemble at an address and make a function there. Returns whether there is one now."""
    from ghidra.program.flatapi import FlatProgramAPI

    api = FlatProgramAPI(program)
    if program.getFunctionManager().getFunctionAt(address) is None:
        api.disassemble(address)
        api.createFunction(address, None)
    return program.getFunctionManager().getFunctionAt(address) is not None


def read_table(program, table: str, first_opcode: int, count: int) -> dict:
    """Return the opcodes of each handler address, making the functions that are missing."""
    space = program.getAddressFactory()
    size = program.getDefaultPointerSize()
    start = space.getAddress(table)
    handlers = {}
    for index in range(count):
        entry = start.add(index * size)
        value = sum((program.getMemory().getByte(entry.add(i)) & 0xFF) << 8 * i for i in range(size))
        address = space.getAddress(f"{value:x}")
        handlers.setdefault(address, []).append(f"{first_opcode + index:02X}")
    with pyghidra.transaction(program, "Handler table"):
        failed = [str(address) for address in handlers if not make_function(program, address)]
    program.save("Handler table", pyghidra.task_monitor())
    print(f"{len(handlers)} handlers" + (f", no function at: {' '.join(failed)}" if failed else ""))
    return handlers


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", type=Path)
    parser.add_argument("file", type=Path)
    parser.add_argument("addresses", nargs="*", help="show the function that holds each address")
    parser.add_argument("--table", help="address of the first entry of a handler table")
    parser.add_argument("--first-opcode", type=lambda text: int(text, 16), default=0)
    parser.add_argument("--count", type=int, default=0, help="number of entries in the table")
    parser.add_argument("--listing", action="store_true", help="instructions instead of C")
    parser.add_argument("--grep", help="print the lines that match this expression")
    args = parser.parse_args()
    if args.table and not args.count:
        parser.error("--table needs --count")

    args.project.mkdir(parents=True, exist_ok=True)
    pyghidra.start()
    from ghidra.app.decompiler import DecompInterface

    project = pyghidra.open_project(str(args.project.resolve()), "drivers", create=True)
    try:
        if project.getProjectData().getFile(f"/{args.file.name}") is None:
            import_file(project, args.file.resolve())
        with pyghidra.program_context(project, f"/{args.file.name}") as program:
            functions = program.getFunctionManager()
            handlers = read_table(program, args.table, args.first_opcode, args.count) if args.table else {}
            decompiler = DecompInterface()
            decompiler.openProgram(program)

            def code(function) -> str:
                if args.listing:
                    instructions = program.getListing().getInstructions(function.getBody(), True)
                    return "\n".join(f"{i.getAddress()}  {i}" for i in instructions)
                result = decompiler.decompileFunction(function, 60, pyghidra.task_monitor())
                if not result.decompileCompleted():
                    return f"no C code: {result.getErrorMessage()}"
                return result.getDecompiledFunction().getC()

            for text in args.addresses:
                found = [f for f in map(functions.getFunctionContaining, program.getAddressFactory().getAllAddresses(text)) if f]
                if not found:
                    print(f"\n{text}: no function here. Is it a handler? Then use --table.")
                for function in found:
                    entry = function.getEntryPoint()
                    callers = [str(r.getFromAddress()) for r in program.getReferenceManager().getReferencesTo(entry)]
                    print(f"\n{text}: function at {entry}, reached from {' '.join(callers) or 'nowhere known'}")
                    print(code(function))
            if args.grep:
                chosen = [functions.getFunctionAt(a) for a in handlers] or list(functions.getFunctions(True))
                for function in filter(None, chosen):
                    entry = function.getEntryPoint()
                    lines = [line.strip() for line in code(function).splitlines()]
                    for line in lines:
                        if re.search(args.grep, line) or line.startswith("no C code"):
                            print(entry, ",".join(handlers.get(entry, [])), line)
            decompiler.dispose()
    finally:
        project.close()


if __name__ == "__main__":
    main()
