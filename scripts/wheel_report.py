#!/usr/bin/env python3
"""Report wheel size and the symbols each wheel's extension exports.

  wheel_report.py WHEEL...          print a Markdown table
  wheel_report.py --check WHEEL...  also fail if an extension exports anything
                                    besides the Python init function

The extension links SQLite and OpenSSL statically. If their symbols were
exported, calls inside the module could bind to a plain SQLite or another
libcrypto already loaded in the process. setup.py hides them; --check keeps
it that way on every platform.

ELF (Linux) and Mach-O (macOS) exports are read with `nm`; PE (Windows)
exports are parsed directly, so no MSVC tools are needed.
"""
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ALLOWED = {'PyInit__sqlite3'}
EXTENSION_SUFFIXES = ('.so', '.pyd')


def pe_exports(data: bytes) -> list[str]:
    pe_offset = struct.unpack_from('<I', data, 0x3C)[0]
    if data[pe_offset:pe_offset + 4] != b'PE\0\0':
        raise ValueError('not a PE file')
    coff = pe_offset + 4
    number_of_sections, = struct.unpack_from('<H', data, coff + 2)
    optional_size, = struct.unpack_from('<H', data, coff + 16)
    optional = coff + 20
    magic, = struct.unpack_from('<H', data, optional)
    data_directories = optional + (112 if magic == 0x20B else 96)
    export_rva, export_size = struct.unpack_from('<II', data, data_directories)
    if export_size == 0:
        return []

    sections = []
    table = optional + optional_size
    for i in range(number_of_sections):
        entry = table + 40 * i
        virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from(
            '<IIII', data, entry + 8,
        )
        sections.append((virtual_address, max(virtual_size, raw_size), raw_offset))

    def offset(rva: int) -> int:
        for start, size, raw in sections:
            if start <= rva < start + size:
                return rva - start + raw
        raise ValueError(f'RVA {rva:#x} outside all sections')

    directory = offset(export_rva)
    number_of_names, = struct.unpack_from('<I', data, directory + 24)
    names_rva, = struct.unpack_from('<I', data, directory + 32)
    names = []
    for i in range(number_of_names):
        name_rva, = struct.unpack_from('<I', data, offset(names_rva) + 4 * i)
        start = offset(name_rva)
        names.append(data[start:data.index(b'\0', start)].decode())
    return names


def nm_exports(path: Path) -> list[str]:
    if sys.platform == 'darwin':
        command = ['nm', '-gUj', str(path)]
    else:
        command = ['nm', '-D', '--defined-only', '--format=just-symbols', str(path)]
    output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    # Mach-O prefixes C symbols with an underscore.
    return [
        name.removeprefix('_') if sys.platform == 'darwin' else name
        for name in output.split()
    ]


def inspect(wheel: Path) -> tuple[int, int, list[str]]:
    with zipfile.ZipFile(wheel) as archive, tempfile.TemporaryDirectory() as tmp:
        members = [m for m in archive.namelist() if m.endswith(EXTENSION_SUFFIXES)]
        if len(members) != 1:
            raise SystemExit(f'{wheel.name}: expected one extension module, found {members}')
        extension = Path(archive.extract(members[0], tmp))
        data = extension.read_bytes()
        exports = pe_exports(data) if data[:2] == b'MZ' else nm_exports(extension)
        return wheel.stat().st_size, len(data), sorted(exports)


def main() -> int:
    args = sys.argv[1:]
    check = '--check' in args
    wheels = [Path(a) for a in args if a != '--check']
    if not wheels:
        raise SystemExit(__doc__)

    failed = False
    print('| Wheel | Wheel size | Extension size | Exported symbols |')
    print('|---|---|---|---|')
    for wheel in wheels:
        wheel_size, extension_size, exports = inspect(wheel)
        unexpected = sorted(set(exports) - ALLOWED)
        shown = ', '.join(f'`{e}`' for e in exports[:5]) + (' ...' if len(exports) > 5 else '')
        print(
            f'| {wheel.name} | {wheel_size / 1e6:.1f} MB | {extension_size / 1e6:.1f} MB '
            f'| {len(exports)}: {shown} |'
        )
        if check and unexpected:
            failed = True
            print(
                f'{wheel.name}: {len(unexpected)} unexpected exported symbols, '
                f'e.g. {unexpected[:10]}',
                file=sys.stderr,
            )
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
