"""Capture an explicitly identified display tree as research candidates."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from elite_access.native_client import NativeReadSession
from elite_access.scenegraph import ScenegraphParser, BUILD_ID, Limits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', required=True, type=int)
    parser.add_argument('--path', required=True)
    parser.add_argument('--creation', required=True, type=int)
    parser.add_argument('--build', required=True)
    parser.add_argument('--root', required=True, type=lambda value: int(value, 0))
    parser.add_argument('--owner-slot', required=True, type=lambda value: int(value, 0))
    parser.add_argument('--type', action='append', default=[], help='build-relative RVA:container or RVA:text_field; research hint only')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--nodes', default=128, type=int)
    parser.add_argument('--depth', default=12, type=int)
    args = parser.parse_args()
    if args.build != BUILD_ID:
        raise ValueError('This research layout is not validated for another build')
    types = {}
    for entry in args.type:
        rva, kind = entry.split(':', 1)
        types[int(rva, 0)] = kind
    args.output.mkdir(parents=True, exist_ok=False)
    game = {'pid': args.pid, 'path': args.path, 'creation': args.creation}
    binary = Path(__file__).resolve().parent / 'build' / 'elite-native-collector.exe'
    with NativeReadSession(binary, game, args.build, output=args.output / 'reads.jsonl') as reader:
        result = ScenegraphParser(reader.read, build_id=args.build, module_base=reader.module_base,
                                 type_by_vtable=types, limits=Limits(nodes=args.nodes, depth=args.depth)).snapshot(
                                     args.root, owner_slot=args.owner_slot, expected_owner=args.root)
        result['provenance'] = {'game': game, 'collector_sha256': reader.digest,
                                'module_base': hex(reader.module_base), 'type_hints': types}
        (args.output / 'scenegraph.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    summary = {'status': result['status'], 'diagnostics': result['diagnostics'], 'reads': result['reads'], 'nodes': []}
    def walk(node, depth=0):
        if not node:
            return
        summary['nodes'].append({'depth': depth, 'address': node['display_address'], 'vtable': node['vtable_address'],
                                 'name': node['name'], 'text': node['text'], 'children': node.get('child_count')})
        for child in node.get('children') or []:
            walk(child, depth+1)
    walk(result['root'])
    print(json.dumps(summary, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
