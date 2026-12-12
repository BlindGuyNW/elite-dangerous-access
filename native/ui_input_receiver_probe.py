"""Coordinator-only current root input-method research, with no input or VM calls.

The caller supplies a freshly found supported Activity. Each capture follows its
current Resource/movie/root links again; no old root, method index or file is an
argument. Resource handles and target-list membership are observations, not an
input-delivery or global modal-priority proof.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from native.abc_original_body import OriginalABC, OriginalABCError, pointer
from native.as3_catalog import IMAGE_SIZE, catalog_slots, qualified_class_name
from native.current_menu_probe import (BUILD_ID, Limits, MenuPacket, identity_key, number,
                                      require_current_state, state_key, utc)
from native.control_options_probe import ControlOptionsChain
from native.dialog_menu_probe import DialogPacket
from native.dialog_focus_behavior import VT
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import BatchWatchSession, WatchReads
from native.ui_button_ownership import read_ui_button_ownership
from native.ui_input_callback_registry import read_input_callback_registry
from native.ui_input_bound_receiver import read_bound_callback_target, read_bound_callback_types
from native.as3_event_listener import read_event_listener_storage

METHOD_NAMES = ('OnInputButton', 'ReceivingButtons')
ROOT_CLASSES = {'main_menu': 'MainMenuApp', 'control_options': 'OptionScreen2App', 'resync': 'DialogBoxApp'}
DISPATCH_SLOT_RVA = 0x05f19aa0


def capture_dispatch_slots(binary: Path, game: dict, output: Path) -> dict:
    """Coordinator-only separate module observation, never a heap owner claim.

    The unchanged collector supports --rva only outside --serve. Preserve that
    scope and its own identity/double-read evidence, then compare before/after
    captures around the heap packet. This does not make the packet atomic.
    """
    binary = binary.resolve(strict=True)
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    command = [str(binary), '--pid', str(game['pid']), '--expected-path', game['path'],
        '--expected-sha256', BUILD_ID, '--expected-creation', str(game['creation']),
        '--rva', hex(DISPATCH_SLOT_RVA), '--size', '32', '--metrics']
    try:
        completed = subprocess.run(command, capture_output=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        stdout, stderr = completed.stdout, completed.stderr
    except subprocess.TimeoutExpired as error:
        output.write_bytes(error.stdout or b'')
        output.with_suffix('.stderr.txt').write_bytes(error.stderr or b'')
        raise ValueError('dispatch_slots_collector_timeout') from error
    output.write_bytes(stdout)
    output.with_suffix('.stderr.txt').write_bytes(stderr)
    if completed.returncode != 0 or hashlib.sha256(binary.read_bytes()).hexdigest() != digest:
        raise ValueError('dispatch_slots_collector_failed_or_changed')
    rows = [json.loads(line, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
            for line in stdout.decode('utf-8', 'strict').splitlines() if line]
    if any(type(row) is not dict or row.get('schema') != 1 or row.get('source') != 'native' or
           type(row.get('payload')) is not dict for row in rows):
        raise ValueError('dispatch_slots_record_shape')
    if any(row['kind'] not in ('native_identity', 'native_sample', 'native_metrics') for row in rows):
        raise ValueError('dispatch_slots_unexpected_record')
    identities = [row['payload'] for row in rows if row['kind'] == 'native_identity']
    samples = [row['payload'] for row in rows if row['kind'] == 'native_sample']
    if len(identities) != 1 or len(samples) != 1 or not rows or rows[0]['kind'] != 'native_identity':
        raise ValueError('dispatch_slots_record_count_or_order')
    identity, sample = identities[0], samples[0]
    if (identity.get('pid') != game['pid'] or str(identity.get('creation_filetime')) != str(game['creation']) or
            identity.get('image_sha256') != BUILD_ID or identity.get('module_size') != IMAGE_SIZE or
            identity.get('identity_scope') != 'disk_file_and_remote_pe_headers'):
        raise ValueError('dispatch_slots_identity_mismatch')
    base = number(identity.get('module_base', 0))
    if base <= 0 or base % 65536:
        raise ValueError('dispatch_slots_base_invalid')
    if (sample.get('pid') != game['pid'] or str(sample.get('creation_filetime')) != str(game['creation']) or
            sample.get('build_id') != BUILD_ID or number(sample.get('rva', -1)) != DISPATCH_SLOT_RVA or
            number(sample.get('address', 0)) != base + DISPATCH_SLOT_RVA or sample.get('size') != 32 or
            sample.get('double_read_equal') is not True or sample.get('owner_anchor_checked') is not False):
        raise ValueError('dispatch_slots_sample_mismatch')
    raw = bytes.fromhex(sample['bytes_hex'])
    if len(raw) != 32:
        raise ValueError('dispatch_slots_size_mismatch')
    slots = {}
    for offset, name in ((0, 'addEventListener'), (16, 'dispatchEvent')):
        target, adjust = struct.unpack_from('<Qi', raw, offset)
        if not base < target < base + IMAGE_SIZE:
            raise ValueError('dispatch_slots_target_outside_main_image')
        slots[name] = {'slot_rva': hex(DISPATCH_SLOT_RVA + offset),
            'target_rva': hex(target - base), 'this_adjust': adjust,
            'raw_hex': raw[offset:offset + 16].hex(), 'target_semantics_verified': False}
    return {'scope': 'separate_module_observation', 'identity': identity,
        'sample': sample, 'slots': slots, 'collector_sha256': digest,
        'raw_path': str(output.resolve()), 'atomic_with_heap_packet': False,
        'product_eligible': False}


def verify_dispatch_pair(before, after, *, module_base, collector_sha256):
    if (number(before['identity']['module_base']) != module_base or
            number(after['identity']['module_base']) != module_base or
            before['collector_sha256'] != collector_sha256 or after['collector_sha256'] != collector_sha256 or
            before['sample']['bytes_hex'] != after['sample']['bytes_hex']):
        raise ValueError('dispatch_slots_changed_around_packet')
    return {'before': before, 'after': after, 'same_bytes_around_heap_packet': True,
            'atomic_with_heap_packet': False, 'product_eligible': False}


def read_root_input_methods(read, *, build_id, module_base, as3, owner_slot,
                            expected_display, expected_class, max_reads=2500, max_seconds=3.0):
    """Read current named method Values and original ABC, without execution.

    An inherited ABC method must point back to a currently enumerated declaring
    Traits container and that class's actual ABC file. Missing named methods or
    non-method properties are reported as such, not replaced by similar names.
    Native method descriptors are recorded without calling or naming their body.
    """
    if build_id != BUILD_ID or not callable(read):
        raise OriginalABCError('unsupported_build_or_reader')
    for value, label, align in ((module_base, 'module_base', 0x10000),
            (as3, 'as3', 8), (owner_slot, 'owner_slot', 8), (expected_display, 'display', 8)):
        pointer(value, label, align)
    if not isinstance(expected_class, str) or not 1 <= len(expected_class) <= 256:
        raise OriginalABCError('expected_class_invalid')
    if type(max_reads) is not int or not 1 <= max_reads <= 2500:
        raise OriginalABCError('invalid_read_limit')
    if type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or not 0 < max_seconds <= 3:
        raise OriginalABCError('invalid_time_limit')
    start, count, observed = time.monotonic(), 0, {}

    def elapsed():
        value = time.monotonic() - start
        if value < 0 or value >= max_seconds:
            raise OriginalABCError('time_limit_exceeded')
        return value

    def checked(address, size, slot, owner, span):
        nonlocal count
        elapsed()
        pointer(address, 'address', 1)
        pointer(slot, 'owner_slot')
        pointer(owner, 'owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47):
            raise OriginalABCError('read_range_invalid')
        if count >= max_reads:
            raise OriginalABCError('read_limit_exceeded')
        count += 1
        raw = read(address, size, slot, owner, span)
        elapsed()
        if not isinstance(raw, bytes) or len(raw) != size:
            raise OriginalABCError('short_or_nonbytes_read')
        for index, byte in enumerate(raw):
            if observed.setdefault(address + index, byte) != byte:
                raise OriginalABCError('observed_bytes_changed')
        return raw

    def q(address, slot, owner, span):
        return struct.unpack('<Q', checked(address, 8, slot, owner, span))[0]

    def typed(item, slot, span, kind):
        if q(item, slot, item, span) != module_base + VT[kind]:
            raise OriginalABCError(kind + '_vtable_mismatch')

    typed(as3, owner_slot, 0x90, 'instance')
    traits = pointer(q(as3 + 0x28, owner_slot, as3, 0x90), 'traits')
    if q(as3 + 0x88, owner_slot, as3, 0x90) != expected_display:
        raise OriginalABCError('root_display_backlink_mismatch')
    typed(expected_display, as3 + 0x88, 8, 'display')
    typed(traits, as3 + 0x28, 0xf0, 'traits')
    name = qualified_class_name(checked, build_id=build_id, module_base=module_base,
                               traits=traits, traits_owner_slot=as3 + 0x28)
    if name['qualified_name'] != expected_class:
        raise OriginalABCError('root_class_mismatch')
    catalog = catalog_slots(checked, build_id=build_id, instance=as3,
        instance_owner_slot=owner_slot, traits=traits, max_depth=16, max_slots=1024,
        include_methods=True, instance_span=4096)
    rows, containers, prior = [], set(), None
    for container in catalog['containers']:
        if prior is not None and container['base_index'] + container['own_count'] != prior:
            raise OriginalABCError('root_slot_chain_index_discontinuity')
        prior = container['base_index']
        containers.add(number(container['address']))
        rows.extend(container['slots'])
    if prior != 0:
        raise OriginalABCError('root_slot_chain_incomplete')
    table = pointer(q(traits + 0xb8, as3 + 0x28, traits, 0xf0), 'method_table')
    backlink, values, value_count = struct.unpack('<3Q', checked(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or not 1 <= value_count <= 2048:
        raise OriginalABCError('root_method_table_header_invalid')
    pointer(values, 'method_values')
    methods = {}
    for wanted in METHOD_NAMES:
        bindings = [row for row in rows if row['name'] == wanted]
        if not bindings:
            methods[wanted] = {'state': 'absent_in_complete_current_catalog', 'bindings': []}
            continue
        if any(row['storage_kind'] != 11 for row in bindings):
            methods[wanted] = {'state': 'unsupported_property_storage', 'bindings': bindings}
            continue
        namespaces = [number(row['namespace_pointer']) for row in bindings]
        indices = {row['offset_or_index'] for row in bindings}
        files = {struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0] for row in bindings}
        if len(set(namespaces)) != len(namespaces) or len(indices) != 1 or len(files) != 1:
            raise OriginalABCError('root_method_alias_ambiguous')
        for ns in namespaces:
            pointer(ns, 'method_namespace')
        index, row_file = indices.pop(), files.pop()
        if type(index) is not int or not 0 <= index < value_count:
            raise OriginalABCError('root_method_index_out_of_bounds')
        value_address = values + index * 32
        value = checked(value_address, 32, table + 8, values, value_count * 32)
        flags = struct.unpack_from('<I', value)[0]
        result = {'bindings': bindings, 'method_index': index, 'value_address': hex(value_address),
                  'value_hex': value.hex(), 'receiver': 'current_root_metadata_not_delivery_receipt'}
        if flags == 5 and row_file == 0:
            descriptor = struct.unpack_from('<Q', value, 16)[0]
            if not module_base <= descriptor < module_base + 104906752:
                raise OriginalABCError('native_method_descriptor_outside_image')
            methods[wanted] = {**result, 'state': 'native_method_descriptor',
                               'descriptor_rva': hex(descriptor - module_base)}
            continue
        if flags != 6 or not row_file:
            raise OriginalABCError('root_method_value_kind_or_file_unverified')
        method_id, upper, declaring_traits = struct.unpack_from('<IIQ', value, 16)
        if upper != 0xffffffff or declaring_traits + 0x28 not in containers:
            raise OriginalABCError('declaring_traits_not_current_ancestor')
        pointer(declaring_traits, 'declaring_traits')
        declaration_slot = value_address + 24
        typed(declaring_traits, declaration_slot, 0xf0, 'traits')
        cls = pointer(q(declaring_traits + 0xe8, declaration_slot, declaring_traits, 0xf0), 'class')
        typed(cls, declaring_traits + 0xe8, 0x30, 'class')
        ct = pointer(q(cls + 0x28, declaring_traits + 0xe8, cls, 0x30), 'class_traits')
        typed(ct, cls + 0x28, 0x108, 'class_traits')
        file = pointer(q(ct + 0x100, cls + 0x28, ct, 0x108), 'method_file')
        if row_file != file:
            raise OriginalABCError('root_method_current_declaring_file_mismatch')
        view = OriginalABC(checked, build_id=build_id, module_base=module_base,
                           abc_file=file, file_owner_slot=ct + 0x100, max_reads=1000,
                           max_seconds=max_seconds)
        body = view.method(method_id, max_code_bytes=4096)
        methods[wanted] = {**result, 'state': 'original_abc_body',
            'declaring_traits': hex(declaring_traits), 'declaring_traits_owner': hex(declaration_slot),
            'method': body, 'original_abc': view.evidence(), 'behavior_semantics_verified': False}
    hints = [{'name': row['name'], 'storage': row['storage'], 'offset_or_index': row['offset_or_index'],
              'row_address': row['row_address']} for row in rows
             if row['name'] and any(token in row['name'].lower() for token in ('input', 'receiv', 'focus', 'manager'))]
    return {'class': name, 'as3': hex(as3), 'owner_slot': hex(owner_slot), 'traits': hex(traits),
        'display': hex(expected_display), 'catalog': catalog, 'methods': methods, 'related_current_names': hints,
        'read_count': count, 'elapsed_seconds': elapsed(), 'caller_uncached_recheck_required': True,
        'caller_packet_end_required': True, 'input_delivery_verified': False, 'product_eligible': False}


class InputReceiverPacket:
    def __init__(self, io, base, owner_kind, callbacks=False, callback_targets=False,
                 callback_target_types=False, callback_metadata=False, callback_symbols=False,
                 event_listeners=False, _receiver_type_fields_only=False):
        if owner_kind not in ROOT_CLASSES:
            raise ValueError('unsupported_activity_kind')
        self.io, self.base, self.kind = io, base, owner_kind
        if sum(bool(value) for value in (callback_targets, callback_target_types, callback_metadata, callback_symbols)) > 1:
            raise ValueError('choose_callback_targets_or_type_diagnostic')
        if event_listeners and callback_target_types:
            raise ValueError('event_listeners_requires_current_typed_target')
        if event_listeners and not (callback_targets or callback_symbols):
            callback_metadata = True
        self.callbacks = callbacks or callback_targets or callback_target_types or callback_metadata or callback_symbols
        self.callback_targets = callback_targets or callback_metadata or callback_symbols
        self.callback_target_types = callback_target_types
        self.callback_metadata = callback_metadata
        self.callback_symbols = callback_symbols
        self.event_listeners = event_listeners
        self._receiver_type_fields_only = _receiver_type_fields_only
        self.graph = DiscoveryPacket(io, base)
        self.chain_reader = (DialogPacket(io, base) if owner_kind == 'resync' else
                             ControlOptionsChain(io, base, []) if owner_kind == 'control_options' else
                             MenuPacket(io, base, []))

    def chain(self, owner):
        return self.chain_reader.chain(owner)

    def resource_owner_slot(self, owner, chain):
        return owner + 0xb0 if self.kind == 'resync' else number(chain['wrapper']) + 0x28

    def collect(self, owner):
        chain = self.chain(owner)
        root = self.graph.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                       wanted_class=ROOT_CLASSES[self.kind])
        resource = number(chain['resource'])
        resource_slot = self.resource_owner_slot(owner, chain)
        backlink = self.io.read(resource + 0x110, 8, resource_slot, resource, 0x118)
        if struct.unpack('<Q', backlink)[0] != resource:
            raise ValueError('invoke_context_resource_backlink_mismatch')
        handles = self.io.read(resource + 0x648, 4, resource_slot, resource, 0x64c)
        name_hash = self.io.read(resource + 0x788, 4, resource_slot, resource, 0x78c)
        ownership = read_ui_button_ownership(self.io.read, build_id=BUILD_ID, module_base=self.base,
            resource=resource, owner_slot=resource_slot, deadline=self.io.started + self.io.limits.max_seconds)
        methods = read_root_input_methods(self.io.read, build_id=BUILD_ID, module_base=self.base,
            as3=root['as3'], owner_slot=root['owner_slot'], expected_display=root['display'],
            expected_class=ROOT_CLASSES[self.kind])
        result = {'chain': chain, 'root_methods': methods, 'button_ownership': ownership,
                'invoke_context': {'address': hex(resource + 0x110), 'backlink': hex(resource),
                    'on_input_button_handle': struct.unpack_from('<H', handles)[0],
                    'receiving_buttons_handle': struct.unpack_from('<H', handles, 2)[0],
                    'handles_raw_hex': handles.hex(), 'resource_name_hash_raw_hex': name_hash.hex(),
                    'resource_name_hash': int.from_bytes(name_hash, 'little'),
                    'resource_name_hash_semantics': 'ctor_ascii_lowercase_djb2_metadata_name',
                    'registry_name_currently_verified': False,
                    'native_to_as3_receiver_verified': False}}
        if self.callbacks:
            result['callback_registry'] = read_input_callback_registry(self.io.read,
                build_id=BUILD_ID, module_base=self.base, resource=resource, owner_slot=resource_slot)
            if self.callback_targets:
                for method in result['callback_registry']['methods'].values():
                    for callback in method['callbacks']:
                        callback['target'] = read_bound_callback_target(self.io.read, self.io.object_fields,
                            build_id=BUILD_ID, module_base=self.base, callback=callback,
                            include_original_abc=not self.callback_metadata,
                            read_field_values=self.callback_metadata or self.callback_symbols,
                            include_symbols=self.callback_symbols, _receiver_type_fields_only=self._receiver_type_fields_only)
                        if self.event_listeners:
                            callback['target']['event_dispatcher_listeners'] = read_event_listener_storage(
                                self.io.read, self.io.object_fields, build_id=BUILD_ID,
                                module_base=self.base, target=callback['target'],
                                _receiver_type_fields_only=self._receiver_type_fields_only)
            if self.callback_target_types:
                for method in result['callback_registry']['methods'].values():
                    for callback in method['callbacks']:
                        callback['type_diagnostic'] = read_bound_callback_types(self.io.read,
                            build_id=BUILD_ID, module_base=self.base, callback=callback)
        return result


def probe_input_receiver(session, *, owner, owner_kind, game, session_id, emit=lambda item: None,
                         limits=Limits(max_requests=6000, max_seconds=15), callbacks=False, callback_targets=False,
                         callback_target_types=False, callback_metadata=False, callback_symbols=False,
                         event_listeners=False):
    limits.validate()
    if limits.max_requests > 6000 or limits.max_seconds > 15:
        raise ValueError('input_receiver_limits_exceed_contract')
    result = {'schema': 1, 'kind': 'current_input_receiver_research', 'build_id': BUILD_ID,
        'game': game, 'session_id': session_id, 'owner_kind': owner_kind, 'complete': False,
        'product_eligible': False, 'input_delivery_verified': False, 'global_activity_verified': False,
        'modal_order_verified': False, 'atomic_snapshot': False, 'aba_excluded': False,
        'object_lifetime': 'unproven', 'started_at': utc()}
    io = WatchReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('input_receiver_collector_identity_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = InputReceiverPacket(io, session.module_base, owner_kind, callbacks=callbacks,
                                     callback_targets=callback_targets, callback_target_types=callback_target_types,
                                     callback_metadata=callback_metadata, callback_symbols=callback_symbols,
                                     event_listeners=event_listeners)
        current = packet.collect(owner)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.chain(owner) != current['chain']:
            raise ValueError('input_receiver_owner_changed_at_end')
        result['packet_end'] = session.end()
        if time.monotonic() - io.started >= limits.max_seconds:
            raise ValueError('input_receiver_deadline_exceeded_after_end')
        result.update(current, complete=True)
    except Exception as error:
        result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result.update(request_count=io.count, elapsed_seconds=time.monotonic() - io.started, finished_at=utc())
    return result


def invalidate(result):
    for key in ('chain', 'root_methods', 'button_ownership', 'invoke_context', 'callback_registry', 'dispatch_slots'):
        result.pop(key, None)
    result['complete'] = False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--owner', type=number, required=True)
    parser.add_argument('--owner-kind', choices=tuple(ROOT_CLASSES), required=True)
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--callbacks', action='store_true',
                        help='include bounded native callback Values; no AS3 receiver inference or execution')
    target_options = parser.add_mutually_exclusive_group()
    target_options.add_argument('--callback-targets', action='store_true',
                        help='include current tagged bound receiver class/catalog/original body; implies --callbacks')
    target_options.add_argument('--callback-target-types', action='store_true',
                        help='include only current tagged receiver and Traits raw type headers; semantics unknown')
    target_options.add_argument('--callback-metadata', action='store_true',
                        help='include current typed receiver/catalog/field values/method Value; do not decode ABC bodies')
    target_options.add_argument('--callback-symbols', action='store_true',
                        help='include original callback instruction/current pool names and fields; not execution proof')
    parser.add_argument('--dispatch-slots', action='store_true',
                        help='separate before/after current module observations of two EventDispatcher runtime slots')
    parser.add_argument('--event-listeners', action='store_true',
                        help='current typed InputManager listener storage and raw Values; implies metadata, not delivery')
    args = parser.parse_args(argv)
    state, _, before = require_current_state(ROOT, args.state)
    args.output.mkdir(parents=True, exist_ok=False)
    result = {'complete': False, 'product_eligible': False}
    provenance = {'coordinator_before': before, 'state_path': str(args.state.resolve())}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            current, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(current) != state_key(state):
                raise ValueError('input_receiver_coordinator_changed_before_open')
            dispatch_before = (capture_dispatch_slots(args.collector, state['game'],
                args.output / 'dispatch-slots-before.jsonl') if args.dispatch_slots else None)
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                result = probe_input_receiver(session, owner=args.owner, owner_kind=args.owner_kind,
                    game=state['game'], session_id=state['session_id'], emit=emit, callbacks=args.callbacks,
                    callback_targets=args.callback_targets, callback_target_types=args.callback_target_types,
                    callback_metadata=args.callback_metadata, callback_symbols=args.callback_symbols,
                    event_listeners=args.event_listeners)
                if args.dispatch_slots and result.get('complete') is True:
                    dispatch_after = capture_dispatch_slots(args.collector, state['game'],
                        args.output / 'dispatch-slots-after.jsonl')
                    result['dispatch_slots'] = verify_dispatch_pair(dispatch_before, dispatch_after,
                        module_base=session.module_base, collector_sha256=session.digest)
                current, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(current) != state_key(state):
                    raise ValueError('input_receiver_coordinator_changed_during_read')
        except Exception as error:
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'complete': result['complete'], 'error': result.get('error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
