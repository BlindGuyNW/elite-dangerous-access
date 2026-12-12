"""Join named PE imports from REA to the same build's static function index."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3


def find_references(bundle_path, index_path, names):
    bundle = json.loads(bundle_path.read_bytes())
    with closing(sqlite3.connect(index_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        metadata = {key: json.loads(value) for key, value in db.execute('SELECT key, value FROM metadata')}
        if metadata.get('schema') != 1 or metadata.get('source') != 'static_disk':
            raise ValueError('Expected a version 1 static function index')
        build_id = metadata['build_id']
        evidence = [
            record for record in bundle['records']
            if record['operation'] == 'inspect_pe_imports'
            and record['provider']['id'] == 'rea-pe-imports'
            and record['subject']['digest']['sha256'] == build_id
        ]
        if len(evidence) != 1:
            raise ValueError('Expected one REA PE import evidence record for the indexed build')
        record = evidence[0]
        imports = record['normalized_result']
        artifact = imports['artifact']
        if (artifact['sha256'] != build_id or artifact['bytes'] != metadata['image_file_bytes']
                or imports['format'] != 'pe32-plus' or imports['architecture'] != 'amd64'):
            raise ValueError('REA artifact does not match the indexed x64 PE image')
        lookup = {}
        for table in ('imports', 'delay_imports'):
            for dll in imports[table]:
                for entry in dll['functions']:
                    symbol = entry['name']
                    if symbol is None:
                        continue
                    lookup.setdefault((dll['name'].casefold(), symbol), []).append(
                        (table, entry['iat_rva']))

        results = []
        for name in names:
            dll, separator, symbol = name.partition('!')
            if not separator or not dll or not symbol or '!' in symbol:
                raise ValueError('Use DLL!Symbol for each named import')
            slots = []
            for table, rva in lookup.get((dll.casefold(), symbol), ()):
                if type(rva) is not int or not 0 < rva < metadata['image_size']:
                    raise ValueError(f'Invalid import address table RVA for {name}')
                rows = db.execute(
                    '''SELECT ref.instruction_rva, ref.function_rva, ref.mnemonic, f.decode_status
                       FROM rip_references AS ref
                       JOIN function_ranges AS f ON f.start_rva = ref.function_rva
                       WHERE ref.target_rva = ? ORDER BY ref.instruction_rva, ref.operand_index''',
                    (rva,))
                slots.append({
                    'table': table, 'iat_rva': hex(rva),
                    'references': [
                        {'instruction_rva': hex(instruction), 'function_rva': hex(function),
                         'mnemonic': mnemonic, 'decode_status': status}
                        for instruction, function, mnemonic, status in rows
                    ],
                })
            results.append({'name': name, 'slots': slots})
    counts = metadata['counts']
    return {
        'build_id': build_id, 'rea_evidence_id': record['evidence_id'],
        'import_coverage': imports['coverage'], 'index_counts': counts, 'results': results,
        'limitations': [
            'Missing slots are limited to the captured import tables.',
            'References are static RIP/EIP-relative operands, including non-call operands.',
            'Missing references do not rule out calls through registers, dynamic resolution, or unindexed code.',
            'Neither PE imports nor references establish runtime execution.',
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rea_bundle', type=Path)
    parser.add_argument('function_index', type=Path)
    parser.add_argument('names', nargs='+', metavar='DLL!Symbol')
    args = parser.parse_args(argv)
    try:
        report = find_references(args.rea_bundle, args.function_index, args.names)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
