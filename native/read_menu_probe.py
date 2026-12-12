"""Read named AS3 fields on explicitly observed controls; research only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elite_access.native_client import NativeReadSession
from native.as3_catalog import catalog_slots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--reads', type=Path, required=True)
    parser.add_argument('--display', action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    state = json.loads(args.state.read_text(encoding='utf-8-sig'))
    tree = json.loads(args.tree.read_text(encoding='utf-8'))
    if tree['build_id'] != state['build_id'] or tree['provenance']['game'] != state['game']:
        raise ValueError('Saved tree and live session identities differ')
    rows = [json.loads(line) for line in args.reads.read_text(encoding='utf-8-sig').splitlines()]
    all_nodes = {}
    def walk(node):
        all_nodes[int(node['display_address'], 0)] = node
        for child in node.get('children') or []:
            walk(child)
    walk(tree['root'])
    args.output.mkdir(parents=True, exist_ok=False)
    fields = {'_enabled', '_focusable', '_isFocused', '_toggleable', '_toggled', '_selectable', '_disabledState'}
    results, catalogs = [], {}
    binary = Path(__file__).resolve().parent / 'build' / 'elite-native-collector.exe'
    with NativeReadSession(binary, state['game'], state['build_id'], output=args.output/'reads.jsonl') as reader:
        u = lambda value: int.from_bytes(value, 'little')
        for address in args.display:
            display = int(address, 0)
            if display not in all_nodes:
                raise ValueError('Target was not present in the independently collected tree')
            owner = next(int(row['payload']['owner_address'], 0) for row in rows if row.get('kind') == 'native_sample' and row['payload']['address'] == hex(display) and row['payload']['size'] == 8)
            index = u(reader.read(display+0x6D, 1, owner, display, 512))
            interface = display+4*index
            bridge = reader.read(interface, 32, owner, display, 512)
            if u(bridge[:8])-reader.module_base not in {0x04DF30E0, 0x04DF2D48, 0x04DF4BE8} or u(bridge[24:32]) != display:
                raise ValueError('Bridge type or native backlink is unknown')
            strong, weak = u(bridge[16:24]), u(bridge[8:16])
            instance = strong or weak
            if not instance or instance & 1:
                raise ValueError('Tagged/null AS3 owner is not supported by this probe')
            slot = interface+(16 if strong else 8)
            prefix = reader.read(instance, 0x90, slot, instance, 0x90)
            if u(prefix[0x88:0x90]) != display:
                raise ValueError('AS3 display backlink changed')
            traits = u(prefix[0x28:0x30])
            if traits not in catalogs:
                catalogs[traits] = catalog_slots(reader.read, build_id=state['build_id'], instance=instance,
                                                instance_owner_slot=slot, traits=traits, read_values=False)
            result = {'display': hex(display), 'owner_slot': hex(owner), 'as3': hex(instance), 'as3_owner_slot': hex(slot),
                      'traits': hex(traits), 'fields': {}, 'product_eligible': False}
            observations = []
            for container in catalogs[traits]['containers']:
                for field in container['slots']:
                    if field.get('name') not in fields:
                        continue
                    if field['storage'] not in {'boolean', 'int32'}:
                        raise ValueError('Named field has unexpected storage kind')
                    offset = field['offset_or_index']
                    size = 1 if field['storage'] == 'boolean' else 4
                    value = reader.read(instance+offset, size, slot, instance, offset+size)
                    number = int.from_bytes(value, 'little', signed=field['storage'] == 'int32')
                    if field['storage'] == 'boolean' and number not in {0, 1}:
                        raise ValueError('Non-boolean field value')
                    observations.append((instance+offset, size, slot, instance, offset+size, value))
                    result['fields'][field['name']] = {'offset': hex(offset), 'type': field['storage'],
                                                     'value': bool(number) if size == 1 else number}
            result['own_visible'] = bool(u(reader.read(display+0x6A, 2, owner, display, 512)) & 0x4000)
            for address, size, anchor, expected, span, before in observations:
                if reader.read(address, size, anchor, expected, span) != before:
                    raise ValueError('Fields changed during the sample')
            if reader.read(instance+0x28, 8, slot, instance, 0x90) != prefix[0x28:0x30]:
                raise ValueError('Traits changed during the sample')
            results.append(result)
        artifact = {'schema': 1, 'build_id': state['build_id'], 'session_id': state['session_id'],
                    'game': state['game'], 'source': 'native_research', 'kind': 'named_control_fields',
                    'runtime_semantics': None, 'controls': results, 'catalogs': catalogs}
        (args.output/'controls.json').write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(results, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
