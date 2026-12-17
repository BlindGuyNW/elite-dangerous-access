"""Coordinator-only, read-only class/method follow-up for a fresh control capture.

This does not launch the game, call its VM, or interpret a class as a UI role.
The coordinator must first re-establish the active scene's owner chain.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from native.as3_catalog import BUILD_ID, catalog_slots, qualified_class_name


def number(value):
    if isinstance(value, bool):
        raise ValueError('boolean_is_not_an_address')
    return int(value, 0) if isinstance(value, str) else int(value)


def probe_control(read, *, build_id, module_base, control, method_containers=None):
    """Recheck the observed native/AS3 bridge before and after metadata reads."""
    if build_id != BUILD_ID:
        raise ValueError('unsupported_build')
    display, owner = number(control['display']), number(control['owner_slot'])
    instance, traits = number(control['as3']), number(control['traits'])
    instance_owner = number(control['as3_owner_slot'])

    def exact(address, size, slot, expected, span):
        result = read(address, size, slot, expected, span)
        if len(result) != size:
            raise ValueError('bridge_short_read')
        return result

    def bridge():
        prefix = exact(display, 0x70, owner, display, 0x500)
        if struct.unpack_from('<Q', prefix)[0] != module_base + 0x04e9d4c8:
            raise ValueError('display_type_unverified')
        interface = display + prefix[0x6d] * 4
        raw = exact(interface, 32, owner, display, 0x500)
        vtable, weak, strong, backlink = struct.unpack('<4Q', raw)
        if vtable != module_base + 0x04ea15c0 or backlink != display:
            raise ValueError('bridge_type_or_backlink_changed')
        tagged, slot = (strong, interface + 16) if strong else (weak, interface + 8)
        if (tagged & ~1) != instance or slot != instance_owner:
            raise ValueError('bridge_instance_changed')
        span = 65536 - (tagged - instance)
        instance_traits = exact(instance + 0x28, 8, slot, tagged, span)
        instance_display = exact(instance + 0x88, 8, slot, tagged, span)
        if (struct.unpack('<Q', instance_traits)[0] != traits or
                struct.unpack('<Q', instance_display)[0] != display):
            raise ValueError('instance_traits_or_backlink_changed')
        return interface, tagged, raw, instance_traits, instance_display

    first = bridge()
    result = {
        'display': hex(display), 'owner_slot': hex(owner),
        'bridge': hex(first[0]), 'as3': hex(instance),
        'as3_owner_slot': hex(instance_owner), 'traits': hex(traits),
        'class': qualified_class_name(read, build_id=build_id, module_base=module_base,
                                      traits=traits, traits_owner_slot=instance + 0x28),
        'role': None, 'activation_guard': None, 'product_eligible': False,
        'active_scene_verified': False, 'object_lifetime': 'unproven',
    }
    if method_containers:
        result['catalog'] = catalog_slots(
            read, build_id=build_id, instance=instance, instance_owner_slot=instance_owner,
            traits=traits, expected_instance_owner=first[1], include_methods=True,
            method_containers=set(method_containers), read_values=False)
        visited = {int(item['address'], 0) for item in result['catalog']['containers']}
        if not set(method_containers) <= visited:
            raise ValueError('requested_method_container_not_in_owner_chain')
    if bridge() != first:
        raise ValueError('bridge_changed_during_probe')
    result['bridge_rechecked'] = True
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('controls', type=Path, help='fresh named_control_fields controls.json')
    parser.add_argument('output', type=Path, help='new local output directory; must not exist')
    parser.add_argument('--collector', type=Path,
                        default=Path(__file__).resolve().parent / 'build/elite-native-collector.exe')
    parser.add_argument('--control-index', type=int, action='append',
                        help='zero-based index; repeat to select controls, default all (max 32)')
    parser.add_argument('--method-container', type=number, action='append',
                        help='current verified slot-container address; repeat; names/indices only')
    args = parser.parse_args(argv)
    raw = args.controls.read_bytes()
    source = json.loads(raw.decode('utf-8-sig'))
    if (source.get('build_id') != BUILD_ID or source.get('schema') != 1 or
            source.get('kind') != 'named_control_fields'):
        raise ValueError('controls_capture_identity_unsupported')
    controls = source['controls']
    indices = list(range(len(controls))) if args.control_index is None else args.control_index
    if not 1 <= len(indices) <= 32 or any(i < 0 or i >= len(controls) for i in indices):
        raise ValueError('control_selection_invalid')
    if len(set(indices)) != len(indices):
        raise ValueError('control_selection_duplicate')
    if args.method_container and (len(args.method_container) > 32 or min(args.method_container) <= 0):
        raise ValueError('method_container_selection_invalid')
    # Only this executable entry point opens the owned, read-only collector.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    from elite_access.native_client import NativeReadSession

    args.output.mkdir(parents=True, exist_ok=False)
    summary = {
        'schema': 1, 'build_id': BUILD_ID, 'session_id': source['session_id'],
        'game': source['game'], 'source': 'native_research', 'kind': 'as3_class_method_probe',
        'input': str(args.controls.resolve()), 'input_sha256': hashlib.sha256(raw).hexdigest(),
        'product_eligible': False, 'runtime_semantics': None, 'atomic_snapshot': False,
        'controls': [],
    }
    try:
        with NativeReadSession(args.collector, source['game'], BUILD_ID,
                               output=args.output / 'reads.jsonl') as session:
            summary['module_base'] = hex(session.module_base)
            for index in indices:
                item = probe_control(session.read, build_id=BUILD_ID,
                                     module_base=session.module_base, control=controls[index],
                                     method_containers=args.method_container)
                item['input_control_index'] = index
                summary['controls'].append(item)
    except Exception as error:
        summary['complete'] = False
        summary['error'] = {'type': type(error).__name__, 'message': str(error)}
        (args.output / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        raise
    summary['complete'] = True
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'controls': len(summary['controls']),
                      'complete': True, 'product_eligible': False}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
