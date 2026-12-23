#!/usr/bin/env python3
"""Compare ELF runtime sections/relocations and module metadata; never load code.

Uses an isolated distribution copy of pyelftools for ELF parsing only. DWARF is
not parsed here: version 0.27 cannot read this build's GCC 15 debug information.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'analysis-runtime/usr/lib/python3/dist-packages'))
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection


def inspect(path):
    with path.open('rb') as stream:
        elf = ELFFile(stream)
        symtab = elf.get_section_by_name('.symtab')
        symbols = list(symtab.iter_symbols())
        runtime = {}
        relocations = {}
        for section in elf.iter_sections():
            if (section['sh_flags'] & 2 and section.name != '.modinfo'
                    and not section.name.startswith('.note')):
                runtime[section.name] = {
                    'size': section['sh_size'], 'flags': section['sh_flags'],
                    'sha256': hashlib.sha256(section.data()).hexdigest(),
                }
            if isinstance(section, RelocationSection):
                target = elf.get_section(section['sh_info'])
                if not target['sh_flags'] & 2 or target.name.startswith('.note'):
                    continue
                entries = []
                for reloc in section.iter_relocations():
                    symbol = symbols[reloc['r_info_sym']]
                    name = symbol.name
                    if symbol['st_info']['type'] == 'STT_SECTION':
                        name = elf.get_section(symbol['st_shndx']).name
                    entries.append([reloc['r_offset'], reloc['r_info_type'], name,
                                    reloc['r_addend'] if reloc.is_RELA() else None])
                relocations[target.name] = entries
        modinfo = {}
        for entry in elf.get_section_by_name('.modinfo').data().split(b'\0'):
            if b'=' not in entry:
                continue
            key, value = entry.decode().split('=', 1)
            modinfo.setdefault(key, []).append(value)
        for values in modinfo.values():
            values.sort()
        note = elf.get_section_by_name('.note.gnu.build-id')
        build_id = next((item['n_desc'] for item in note.iter_notes()
                         if item['n_type'] == 'NT_GNU_BUILD_ID'), None) if note else None
        functions = {s.name: s['st_size'] for s in symbols
                     if s['st_info']['type'] == 'STT_FUNC' and s['st_shndx'] != 'SHN_UNDEF'}
        return {
            'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'machine': elf['e_machine'], 'elf_type': elf['e_type'],
            'runtime_sections': runtime, 'runtime_relocations': relocations,
            'modinfo': modinfo, 'build_id': build_id,
            'undefined_symbols': sorted(s.name for s in symbols if s.name and s['st_shndx'] == 'SHN_UNDEF'),
            'function_sizes': functions,
            'has_btf': elf.get_section_by_name('.BTF') is not None,
        }


def differences(first, second):
    return [key for key in sorted(first.keys() | second.keys())
            if first.get(key) != second.get(key)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('other', type=Path)
    parser.add_argument('--require-runtime-equal', action='store_true')
    args = parser.parse_args()
    ref, other = inspect(args.reference), inspect(args.other)
    section_diff = differences(ref['runtime_sections'], other['runtime_sections'])
    reloc_diff = differences(ref['runtime_relocations'], other['runtime_relocations'])
    required_fields = ['name', 'license', 'depends', 'alias', 'vermagic']
    metadata_diff = [key for key in required_fields if ref['modinfo'].get(key) != other['modinfo'].get(key)]
    report = {
        'reference': ref, 'other': other,
        'runtime_section_differences': section_diff,
        'runtime_relocation_differences': reloc_diff,
        'required_metadata_differences': metadata_diff,
        'function_size_differences': differences(ref['function_sizes'], other['function_sizes']),
        'undefined_symbols_equal': ref['undefined_symbols'] == other['undefined_symbols'],
        'machine_equal': ref['machine'] == other['machine'],
        'runtime_equal': not section_diff and not reloc_diff,
        'loaded_or_hardware_tested': False,
    }
    print(json.dumps(report, indent=2))
    if args.require_runtime_equal and (not report['runtime_equal'] or metadata_diff
                                      or not report['undefined_symbols_equal']
                                      or not report['machine_equal']):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
