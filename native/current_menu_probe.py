"""Coordinator-only current-menu research packet; never a product registration.

All heap addresses, child positions and AS3 field offsets are discovered again.
An old tree contributes names only. One owned collector session performs the
object/vtable and owner-anchored requests. No game function is called.
The CLI requires this project's canonical active observing session and a live
coordinator worker. Observation-only workers are allowed; game launch ownership
does not authorize or enable any input in this tool.
"""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import time
import types
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT))
from elite_access.native_client import NativeReadError, NativeReadSession
from elite_access.windows import same_process
from native.as3_catalog import BUILD_ID, catalog_slots, qualified_class_name, u64


VT = {'activity': 0x05615010, 'activity_80': 0x056150d0,
      'activity_a8': 0x05615118, 'wrapper': 0x05694020,
      'handle': 0x055e7848, 'resource': 0x05694af8,
      'holder': 0x051c30d0, 'movie': 0x04e9a810,
      'script_root': 0x04ea2000, 'container': 0x04e9d4c8,
      'text': 0x058bb970, 'movieclip_bridge': 0x04ea15a0}
HEAD_FIELDS = ((0x70, 8), (0x79, 1), (0x80, 8), (0xa8, 8), (0x190, 8))
FIELD_TYPES = {'_enabled': 'boolean', '_focusable': 'boolean',
               '_isFocused': 'boolean', '_selectable': 'boolean',
               '_toggled': 'boolean', '_disabledState': 'int32'}
HINT_NAMES = ('viewContainer', 'navigation', 'labelFieldContainer',
              'labelField', 'subLabelFieldContainer', 'popupContainer')


def number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError('invalid_integer')
    return int(value, 0) if isinstance(value, str) else value


def utc():
    return datetime.now(timezone.utc).isoformat()


def identity_key(identity):
    if (not isinstance(identity, dict) or type(identity.get('pid')) is not int or identity['pid'] <= 0 or
            type(identity.get('creation')) is not int or identity['creation'] <= 0 or
            not isinstance(identity.get('path'), str) or not Path(identity['path']).is_absolute()):
        raise ValueError('coordinator_identity_invalid')
    return identity['pid'], identity['creation'], str(Path(identity['path']).resolve()).casefold()


def state_key(state):
    return (state['session_id'], state['launch_token'], state['build_id'],
            identity_key(state['runner']), identity_key(state['game']))


def require_current_state(project, state_path, *, runner_alive=None):
    """Read-only coordinator gate; observation-only workers are also permitted.

    This checks the worker's identity, never starts/stops it and never sends it
    a command. The native collector separately verifies the game's identity.
    """
    project = Path(project).resolve(strict=True)
    runtime = (project / 'runtime').resolve(strict=True)
    sessions = (runtime / 'sessions').resolve(strict=True)
    if not runtime.is_relative_to(project) or not sessions.is_relative_to(runtime):
        raise ValueError('runtime_path_outside_project')
    supplied = Path(state_path).resolve(strict=True)
    raw = supplied.read_bytes()
    state = json.loads(raw.decode('utf-8-sig'))
    session_id = state.get('session_id', '')
    if not isinstance(session_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', session_id):
        raise ValueError('state_session_id_invalid')
    session = (sessions / session_id).resolve(strict=True)
    canonical = (session / 'state.json').resolve(strict=True)
    if (session.parent != sessions or canonical.parent != session or supplied != canonical or
            Path(state.get('session_directory', '')).resolve() != session):
        raise ValueError('state_is_not_current_canonical_session_file')
    active_path = runtime / 'active.json'
    active_raw = active_path.read_bytes()
    active = json.loads(active_raw.decode('utf-8-sig'))
    for record in (active, state):
        token = record.get('launch_token')
        if not isinstance(token, str) or not re.fullmatch(r'[a-f0-9]{32}', token):
            raise ValueError('coordinator_launch_token_invalid')
        if record.get('build_id') != BUILD_ID:
            raise ValueError('coordinator_build_unsupported')
        if (record.get('phase') != 'observing' or record.get('accepting_commands') is not True or
                record.get('close_requested') or record.get('game_still_running') is False):
            raise ValueError('coordinator_not_accepting_observation')
        if Path(record.get('session_directory', '')).resolve() != session:
            raise ValueError('active_session_directory_mismatch')
    if state_key(active) != state_key(state):
        raise ValueError('active_and_session_identity_mismatch')
    if (session / 'stop.json').exists():
        raise ValueError('coordinator_stop_requested')
    if not (runner_alive or same_process)(state['runner']):
        raise ValueError('coordinator_worker_not_alive')
    # Check the marker again after the process query; do not ignore a queued stop.
    if (session / 'stop.json').exists():
        raise ValueError('coordinator_stop_requested')
    evidence = {'checked_at': utc(), 'state_path': str(canonical),
                'state_sha256': hashlib.sha256(raw).hexdigest(),
                'active_path': str(active_path), 'active_sha256': hashlib.sha256(active_raw).hexdigest(),
                'session_id': session_id, 'launch_token': state['launch_token'],
                'runner': state['runner'], 'phase': 'observing', 'worker_identity_verified': True,
                'game_owned': state.get('game_owned'), 'scope': 'observation_only_no_input_or_process_control'}
    return state, raw, evidence


class ProbeSession(NativeReadSession):
    """Local protocol extension; the shared adapter's read/close stay unchanged."""

    def _next(self):
        item = super()._next()
        self.latest_record = item
        return item

    def read(self, address, size, owner_slot, expected_owner, span):
        value = super().read(address, size, owner_slot, expected_owner, span)
        payload = self.latest_record['payload']
        if (number(payload.get('owner_address', 0)) != owner_slot or
                number(payload.get('expected_owner', 0)) != expected_owner):
            self.connection_failed = True
            raise NativeReadError('collector_owner_response_mismatch')
        return value

    def object_fields(self, address, vtable_rva, fields):
        fields = tuple((number(offset), number(size)) for offset, size in fields)
        if (not 0 < number(address) < 2**64 or not 0 <= number(vtable_rva) < 2**64 or
                not 1 <= len(fields) <= 64 or len(set(fields)) != len(fields) or
                sum(size for _, size in fields) > 4096 or
                any(not 0 <= offset <= 1048576 or not 1 <= size <= 4096 or
                    offset + size > 1048576 or address + offset + size >= 2**64
                    for offset, size in fields)):
            raise ValueError('object_request_invalid')
        with self.lock:
            if self.closed or self.child is None or self.child.poll() is not None:
                raise NativeReadError('collector_not_running')
            if self.connection_failed:
                raise NativeReadError('collector_connection_failed')
            self.command_id += 1
            line = f'object {address} {vtable_rva} ' + ' '.join(f'{off}:{size}' for off, size in fields)
            try:
                self.child.stdin.write(line + '\n')
                self.child.stdin.flush()
            except (OSError, ValueError) as error:
                self.connection_failed = True
                raise NativeReadError('collector_write_failed') from error
            item = self._next()
            payload = item['payload']
            if payload.get('command_id') != self.command_id:
                self.connection_failed = True
                raise NativeReadError('collector_response_out_of_order')
            if item.get('kind') == 'native_error':
                self.connection_failed = payload.get('terminal') is True
                raise NativeReadError(payload.get('reason', 'native_error'))
            try:
                if (item.get('kind') != 'native_object_snapshot' or
                        payload.get('pid') != self.game['pid'] or
                        str(payload.get('creation_filetime')) != str(self.game['creation']) or
                        payload.get('build_id') != self.build_id or
                        number(payload.get('object_address', 0)) != address or
                        number(payload.get('vtable_rva', -1)) != vtable_rva or
                        payload.get('vtable_checked_per_field') is not True or
                        payload.get('mapping_validation') != 'batch_start_and_end' or
                        payload.get('atomic_snapshot') is not False or
                        payload.get('owner_proven') is not False or
                        payload.get('runtime_semantics') is not None or
                        len(payload.get('fields', [])) != len(fields)):
                    raise ValueError('identity_or_shape')
                result = {}
                for expected, field in zip(fields, payload['fields']):
                    if (number(field['offset']), field['size']) != expected:
                        raise ValueError('field_shape')
                    if field.get('error') is not None or field.get('stable') is not True:
                        raise NativeReadError(f'object_field_unstable:{hex(expected[0])}:{field.get("error")}')
                    first, second = bytes.fromhex(field['first_hex']), bytes.fromhex(field['second_hex'])
                    if first != second or len(first) != expected[1]:
                        raise ValueError('field_bytes')
                    result[expected] = first
                return result
            except (KeyError, TypeError, ValueError) as error:
                self.connection_failed = True
                raise NativeReadError('collector_object_response_mismatch') from error


@dataclass(frozen=True)
class Limits:
    max_requests: int = 3200
    max_seconds: float = 90
    max_nodes: int = 192
    max_depth: int = 24
    max_children: int = 64
    max_string_bytes: int = 256
    max_paragraphs: int = 32
    max_text_units: int = 2048
    max_trait_depth: int = 16

    def validate(self):
        if (not 64 <= self.max_requests <= 12000 or not 1 <= self.max_seconds <= 300 or
                not 8 <= self.max_nodes <= 512 or not 1 <= self.max_depth <= 64 or
                not 1 <= self.max_children <= 256 or not 1 <= self.max_string_bytes <= 4096 or
                not 1 <= self.max_paragraphs <= 256 or not 1 <= self.max_text_units <= 2048 or
                not 1 <= self.max_trait_depth <= 16):
            raise ValueError('probe_limits_invalid')


def _noop_emit(_record):
    return None


_NOOP_LAMBDA = lambda _record: None
# Compare semantic code flags (reject *args, **kwargs, generators, coroutines) while
# ignoring CO_NESTED (0x10), CO_NOFREE (0x40), and module __future__ compiler flags.
_NOOP_FLAGS_MASK = 0x3FF & ~0x10 & ~0x40


def _is_noop_emit(fn) -> bool:
    if fn is None or fn is _noop_emit:
        return True
    if not isinstance(fn, types.FunctionType):
        return False
    code = getattr(fn, '__code__', None)
    if code is None or getattr(fn, '__closure__', None):
        return False
    ref = _NOOP_LAMBDA.__code__
    return (
        code.co_code == ref.co_code
        and code.co_consts == ref.co_consts
        and code.co_names == ()
        and code.co_argcount == 1
        and code.co_kwonlyargcount == 0
        and (code.co_flags & _NOOP_FLAGS_MASK) == (ref.co_flags & _NOOP_FLAGS_MASK)
    )


class PacketReads:
    """Log every attempted request before delivery, retaining exact comparison data."""

    def __init__(self, session, limits, emit=None):
        self.session, self.limits = session, limits
        self.emit = _noop_emit if _is_noop_emit(emit) else emit
        self.started = time.monotonic()
        self.count, self.phase = 0, 'discovery'
        self.saved, self.objects = {}, {}

    def call(self, kind, args, action):
        self.count += 1
        emit = self.emit
        if emit is None or emit is _noop_emit:
            if self.count > self.limits.max_requests:
                raise ValueError('request_budget_exceeded')
            if time.monotonic() - self.started > self.limits.max_seconds:
                raise ValueError('time_budget_exceeded')
            value = action()
            if time.monotonic() - self.started > self.limits.max_seconds:
                raise ValueError('time_budget_exceeded_after_request')
            return value
        logged_args = list(args) if kind == 'read' and isinstance(args, tuple) else args
        request = {'request_id': self.count, 'at': utc(), 'phase': self.phase,
                   'kind': kind, 'request': logged_args,
                   'collector_command_id_expected': getattr(self.session, 'command_id', 0) + 1}
        emit({**request, 'event': 'attempt'})
        try:
            if self.count > self.limits.max_requests:
                raise ValueError('request_budget_exceeded')
            if time.monotonic() - self.started > self.limits.max_seconds:
                raise ValueError('time_budget_exceeded')
            value = action()
            if time.monotonic() - self.started > self.limits.max_seconds:
                raise ValueError('time_budget_exceeded_after_request')
        except Exception as error:
            emit({**request, 'event': 'failed', 'error': str(error), 'error_type': type(error).__name__})
            raise
        emit({**request, 'event': 'completed'})
        return value

    def read(self, address, size, owner_slot, expected_owner, span):
        key = (address, size, owner_slot, expected_owner, span)
        batch_queue = getattr(self, '_batch_read_queue', None)
        if batch_queue:
            queued_key, value = batch_queue.pop(0)
            if queued_key != key:
                raise ValueError('batch_read_queue_key_mismatch')
            if len(value) != size:
                raise ValueError('short_read')
            if key in self.saved and self.saved[key] != value:
                raise ValueError(f'packet_value_changed:{hex(address)}:{size}')
            self.saved[key] = value
            return value
        def checked():
            value = self.session.read(*key)
            if len(value) != size:
                raise ValueError('short_read')
            if key in self.saved and self.saved[key] != value:
                raise ValueError(f'packet_value_changed:{hex(address)}:{size}')
            self.saved[key] = value
            return value
        return self.call('read', key, checked)

    def read_many(self, keys):
        """Read bounded owned ranges using session.read_batch when supported, else sequential."""
        keys = tuple(keys)
        if not keys:
            return ()
        if len(keys) == 1:
            return (self.read(*keys[0]),)
        check_abort = getattr(self, '_check_abort', None)
        if callable(check_abort):
            check_abort()
        session = self.session
        use_batch = (
            getattr(session, 'supports_read_batch', False) is True
            and callable(getattr(session, 'read_batch', None))
            and not getattr(self, '_batch_read_queue', None)
            and not getattr(self, '_abc_namespace_minimum', None)
        )
        if not use_batch:
            return tuple(self.read(*key) for key in keys)

        can_reuse = self.phase == 'discovery' and type(self).read is not PacketReads.read
        if can_reuse:
            missing = []
            missing_seen = set()
            for key in keys:
                if key not in self.saved and key not in missing_seen:
                    missing_seen.add(key)
                    missing.append(key)
            if not missing:
                return tuple(self.saved[key] for key in keys)
            if len(missing) == 1:
                self.read(*missing[0])
                return tuple(self.saved[key] for key in keys)
            to_fetch = missing
        else:
            to_fetch = list(keys)

        max_items = min(getattr(session, 'max_read_batch_items', 64), 64)
        max_bytes = min(getattr(session, 'max_read_batch_bytes', 32768), 32768)
        max_chars = getattr(session, 'max_read_batch_line_chars', 3960)
        fetched = []
        offset = 0
        total = len(to_fetch)
        while offset < total:
            if callable(check_abort):
                check_abort()
            group = []
            total_bytes = 0
            line_chars = 10  # len('read_batch')
            idx = offset
            while idx < total and len(group) < max_items:
                key = to_fetch[idx]
                item_bytes = key[1]
                token_len = 1 + len(f'{key[0]:#x}:{item_bytes}:{key[2]:#x}:{key[3]:#x}:{key[4]:#x}')
                if group and (total_bytes + item_bytes > max_bytes or line_chars + token_len > max_chars):
                    break
                group.append(key)
                total_bytes += item_bytes
                line_chars += token_len
                idx += 1
            if len(group) == 1:
                fetched.append(self.read(*group[0]))
            else:
                group_tuple = tuple(group)

                def checked_batch(g=group_tuple):
                    raws = session.read_batch(g)
                    if len(raws) != len(g):
                        raise ValueError('batch_read_count_mismatch')
                    for k, val in zip(g, raws):
                        if len(val) != k[1]:
                            raise ValueError('short_read')
                        if k in self.saved and self.saved[k] != val:
                            raise ValueError(f'packet_value_changed:{hex(k[0])}:{k[1]}')
                        self.saved[k] = val
                    return raws

                fetched.extend(self.call('read_batch', [len(group_tuple)], checked_batch))
            offset += len(group)

        if can_reuse:
            return tuple(self.saved[key] for key in keys)
        return tuple(fetched)

    def object_fields(self, address, vtable_rva, fields):
        fields = tuple(fields)
        key = (address, vtable_rva, fields)
        def checked():
            value = self.session.object_fields(address, vtable_rva, fields)
            if key in self.objects and self.objects[key] != value:
                raise ValueError(f'packet_object_changed:{hex(address)}')
            self.objects[key] = value
            return value
        return self.call('object', {'address': address, 'vtable_rva': vtable_rva, 'fields': fields}, checked)

    def recheck(self):
        self.phase = 'end_recheck'
        self._recheck_group('read', tuple(self.saved), self.read)
        self._recheck_group('object', tuple(self.objects), self.object_fields)

    def _recheck_group(self, kind, keys, read):
        """Only an already-discovered, ordered group may be sent ahead."""
        pipeline = getattr(self.session, 'pipeline_reads', None)
        window = getattr(self.session, 'max_pipeline_reads', 0)
        if not callable(pipeline) or type(window) is not int or window < 2:
            for key in keys:
                read(*key)
            return

        offset = 0
        while offset < len(keys):
            size = min(window, len(keys) - offset, self.limits.max_requests - self.count)
            if size < 2 or time.monotonic() - self.started >= self.limits.max_seconds:
                # Preserve per-request attempt/failure logging at the budget
                # boundary without sending any excess commands to the collector.
                read(*keys[offset])
                offset += 1
                continue
            group = keys[offset:offset + size]
            with pipeline(tuple((kind, key) for key in group)) as dispatched:
                if dispatched and self.emit is not None and self.emit is not _noop_emit:
                    self.emit({'event': 'dispatched', 'kind': 'pipeline', 'phase': self.phase,
                               'first_command_id_expected': self.session.command_id + 1,
                               'request_count': size})
                for key in group:
                    read(*key)
            offset += size


def name_hints(tree):
    """Discard every old address, index, text value, class and field offset."""
    names, stack, count = set(), [tree.get('root', {})], 0
    while stack:
        node = stack.pop()
        count += 1
        if count > 10000 or not isinstance(node, dict):
            raise ValueError('hint_tree_invalid_or_too_large')
        name = node.get('name', {})
        name = name.get('value') if isinstance(name, dict) else name
        if name in HINT_NAMES:
            names.add(name)
        stack.extend(node.get('children') or [])
    if not set(HINT_NAMES[:4]) <= names:
        raise ValueError('hint_tree_missing_required_names')
    return sorted(names)


class MenuPacket:
    def __init__(self, reads, module_base, hints):
        self.io, self.base, self.limits = reads, module_base, reads.limits
        self.hints, self.nodes, self.catalogs = set(hints), {}, {}
        self.catalog_shapes, self.classes = {}, {}
        self.diagnostics = []

    def typed(self, address, slot, span, kind):
        if not address:
            raise ValueError(f'{kind}_null')
        raw = self.io.read(address, 8, slot, address, span)
        if u64(raw) != self.base + VT[kind]:
            raise ValueError(f'{kind}_vtable_unverified')

    def pointer(self, owner, offset, slot, span):
        value = u64(self.io.read(owner + offset, 8, slot, owner, span))
        if not value or value & 7:
            raise ValueError(f'null_or_unaligned_pointer:{hex(owner + offset)}')
        return value

    def chain(self, activity):
        fields = self.io.object_fields(activity, VT['activity'], HEAD_FIELDS)
        if (u64(fields[(0x80, 8)]) != self.base + VT['activity_80'] or
                u64(fields[(0xa8, 8)]) != self.base + VT['activity_a8']):
            raise ValueError('activity_secondary_vtable_mismatch')
        latch = fields[(0x79, 1)][0]
        if latch not in (0, 1):
            raise ValueError('activity_latch_noncanonical')
        wrapper, handle = u64(fields[(0x70, 8)]), u64(fields[(0x190, 8)])
        self.typed(wrapper, activity + 0x70, 0x30, 'wrapper')
        resource = self.pointer(wrapper, 0x28, activity + 0x70, 0x30)
        self.typed(handle, activity + 0x190, 0x18, 'handle')
        if self.pointer(handle, 8, activity + 0x190, 0x18) != resource:
            raise ValueError('wrapper_handle_resource_disagree')
        self.typed(resource, wrapper + 0x28, 0x3b0, 'resource')
        holder = self.pointer(resource, 0x3a8, wrapper + 0x28, 0x3b0)
        self.typed(holder, resource + 0x3a8, 0x20, 'holder')
        movie = self.pointer(holder, 0x18, resource + 0x3a8, 0x20)
        self.typed(movie, holder + 0x18, 0x20, 'movie')
        script_root = self.pointer(movie, 0x18, holder + 0x18, 0x20)
        self.typed(script_root, movie + 0x18, 0x1a0, 'script_root')
        if self.pointer(script_root, 0x10, movie + 0x18, 0x1a0) != movie:
            raise ValueError('script_root_movie_backlink_mismatch')
        stage = self.pointer(script_root, 0x198, movie + 0x18, 0x1a0)
        stage_vtable = u64(self.io.read(stage, 8, script_root + 0x198, stage, 0x118))
        display = self.pointer(stage, 0x110, script_root + 0x198, 0x118)
        self.typed(display, stage + 0x110, 0xe8, 'container')
        if self.pointer(display, 0x38, stage + 0x110, 0xe8) != stage:
            raise ValueError('root_stage_backlink_mismatch')
        return {'activity': hex(activity), 'activation_latch_candidate': bool(latch),
                'wrapper': hex(wrapper), 'handle': hex(handle), 'resource': hex(resource),
                'holder': hex(holder), 'movie': hex(movie), 'script_root': hex(script_root),
                'stage': hex(stage), 'stage_vtable_rva': hex(stage_vtable - self.base),
                'root': hex(display), 'root_owner_slot': hex(stage + 0x110),
                'stage_visibility': None, 'active_view_verified': False,
                'activity_manager_ownership': 'unproven'}

    def string(self, address, slot):
        if not address:
            return None
        header = self.io.read(address, 40, slot, address, 40)
        pointer, count = u64(header), struct.unpack_from('<I', header, 32)[0]
        if count > self.limits.max_string_bytes or (count and not pointer):
            raise ValueError('name_string_invalid')
        return self.io.read(pointer, count, address, pointer, count).decode('utf-8', 'strict') if count else ''

    def _can_batch(self):
        return (
            callable(getattr(self.io, 'read_many', None))
            and getattr(getattr(self.io, 'session', None), 'supports_read_batch', False) is True
        )

    def node(self, address, slot, parent, path):
        if address in self.nodes:
            known = self.nodes[address]
            if known['owner_slot'] != slot or known['parent'] != parent:
                raise ValueError('display_reused_or_cycle')
            return known
        if len(self.nodes) >= self.limits.max_nodes or len(path) > self.limits.max_depth:
            raise ValueError('scene_discovery_budget_exceeded')
        vtable = u64(self.io.read(address, 8, slot, address, 0xe8)) - self.base
        node = {'address': address, 'owner_slot': slot, 'parent': parent, 'path': path,
                'vtable_rva': vtable, 'kind': 'unknown', 'name': None, 'own_visible': None}
        self.nodes[address] = node
        if vtable not in (VT['container'], VT['text']):
            self.diagnostics.append({'code': 'uninterpreted_display_type', 'display': hex(address), 'vtable_rva': hex(vtable)})
            return node
        node['kind'] = 'container' if vtable == VT['container'] else 'text'
        if self._can_batch():
            parent_raw, flags_raw, extra_raw = self.io.read_many((
                (address + 0x38, 8, slot, address, 0xe8),
                (address + 0x6a, 4, slot, address, 0xe8),
                (address + 0x70, 8, slot, address, 0xe8),
            ))
            actual_parent = u64(parent_raw)
            if actual_parent != parent:
                raise ValueError('display_parent_backlink_mismatch')
            node['own_visible'] = bool(int.from_bytes(flags_raw[:2], 'little') & 0x4000)
            node['bridge_index'] = flags_raw[3]
            extra = u64(extra_raw)
        else:
            actual_parent = u64(self.io.read(address + 0x38, 8, slot, address, 0xe8))
            if actual_parent != parent:
                raise ValueError('display_parent_backlink_mismatch')
            flags_raw = self.io.read(address + 0x6a, 4, slot, address, 0xe8)
            node['own_visible'] = bool(int.from_bytes(flags_raw[:2], 'little') & 0x4000)
            node['bridge_index'] = flags_raw[3]
            extra = u64(self.io.read(address + 0x70, 8, slot, address, 0xe8))
        if extra:
            name_node = u64(self.io.read(extra + 0x10, 8, address + 0x70, extra, 0x18))
            node['name'] = self.string(name_node, extra + 0x10)
        return node

    def children(self, node):
        if node['kind'] != 'container':
            return []
        if 'children' in node:
            return node['children']
        address, slot = node['address'], node['owner_slot']
        array, count = struct.unpack('<2Q', self.io.read(address + 0xd8, 16, slot, address, 0xe8))
        if count > self.limits.max_children or (count and not array):
            raise ValueError('child_array_invalid_or_exceeds_limit')
        raw = self.io.read(array, count * 16, address + 0xd8, array, count * 16) if count else b''
        child_path = node['path'] + [address]
        if count >= 2 and self._can_batch():
            specs = []
            new_specs = []
            seen_new = set()
            for index in range(count):
                child = u64(raw, index * 16)
                if not child or child & 7 or child == address or child in node['path']:
                    raise ValueError('child_pointer_invalid_or_cycle')
                cslot = array + index * 16
                if child in self.nodes:
                    known = self.nodes[child]
                    if known['owner_slot'] != cslot or known['parent'] != address:
                        raise ValueError('display_reused_or_cycle')
                else:
                    if child in seen_new:
                        raise ValueError('display_reused_or_cycle')
                    if len(self.nodes) + len(seen_new) >= self.limits.max_nodes or len(child_path) > self.limits.max_depth:
                        raise ValueError('scene_discovery_budget_exceeded')
                    seen_new.add(child)
                    new_specs.append((child, cslot))
                specs.append((child, cslot))
            if len(new_specs) >= 2:
                # Wave 1: vtables for all new children. Stage in pending_nodes until Wave 5 succeeds.
                vt_raws = self.io.read_many([(c, 8, s, c, 0xe8) for c, s in new_specs])
                pending_nodes = {}
                pending_diagnostics = []
                known_specs = []
                for (c, s), vt_raw in zip(new_specs, vt_raws):
                    vtable = u64(vt_raw) - self.base
                    child_node = {'address': c, 'owner_slot': s, 'parent': address, 'path': child_path,
                                  'vtable_rva': vtable, 'kind': 'unknown', 'name': None, 'own_visible': None}
                    pending_nodes[c] = child_node
                    if vtable not in (VT['container'], VT['text']):
                        pending_diagnostics.append({'code': 'uninterpreted_display_type',
                                                    'display': hex(c), 'vtable_rva': hex(vtable)})
                    else:
                        child_node['kind'] = 'container' if vtable == VT['container'] else 'text'
                        known_specs.append((c, s))
                # Wave 2: parent backlink, flags (+0x6a, 4 bytes), and extra pointer (+0x70).
                if known_specs:
                    field_keys = []
                    for c, s in known_specs:
                        field_keys.append((c + 0x38, 8, s, c, 0xe8))
                        field_keys.append((c + 0x6a, 4, s, c, 0xe8))
                        field_keys.append((c + 0x70, 8, s, c, 0xe8))
                    field_raws = self.io.read_many(field_keys)
                    extra_specs = []
                    for i, (c, _s) in enumerate(known_specs):
                        actual_parent = u64(field_raws[i * 3])
                        if actual_parent != address:
                            raise ValueError('display_parent_backlink_mismatch')
                        flags_raw = field_raws[i * 3 + 1]
                        child_node = pending_nodes[c]
                        child_node['own_visible'] = bool(int.from_bytes(flags_raw[:2], 'little') & 0x4000)
                        child_node['bridge_index'] = flags_raw[3]
                        extra = u64(field_raws[i * 3 + 2])
                        if extra:
                            extra_specs.append((c, extra))
                    # Wave 3: extra + 0x10 -> name_node.
                    if extra_specs:
                        nn_raws = self.io.read_many([(extra + 0x10, 8, c + 0x70, extra, 0x18)
                                                     for c, extra in extra_specs])
                        name_specs = []
                        for (c, extra), nn_raw in zip(extra_specs, nn_raws):
                            nn = u64(nn_raw)
                            if nn:
                                name_specs.append((c, extra, nn))
                        # Wave 4: string headers (40 bytes).
                        if name_specs:
                            hdr_raws = self.io.read_many([(nn, 40, extra + 0x10, nn, 40)
                                                          for c, extra, nn in name_specs])
                            str_specs = []
                            for (c, _extra, nn), hdr in zip(name_specs, hdr_raws):
                                ptr, cnt = u64(hdr), struct.unpack_from('<I', hdr, 32)[0]
                                if cnt > self.limits.max_string_bytes or (cnt and not ptr):
                                    raise ValueError('name_string_invalid')
                                if cnt:
                                    str_specs.append((c, nn, ptr, cnt))
                                else:
                                    pending_nodes[c]['name'] = ''
                            # Wave 5: UTF-8 string payloads.
                            if str_specs:
                                str_raws = self.io.read_many([(ptr, cnt, nn, ptr, cnt)
                                                              for c, nn, ptr, cnt in str_specs])
                                for (c, _nn, _ptr, _cnt), sraw in zip(str_specs, str_raws):
                                    pending_nodes[c]['name'] = sraw.decode('utf-8', 'strict')
                self.nodes.update(pending_nodes)
                if pending_diagnostics:
                    self.diagnostics.extend(pending_diagnostics)
                children = [self.nodes[c] for c, _s in specs]
                node['children'] = children
                return children
        children = []
        for index in range(count):
            child = u64(raw, index * 16)
            if not child or child & 7 or child == address or child in node['path']:
                raise ValueError('child_pointer_invalid_or_cycle')
            children.append(self.node(child, array + index * 16, address, child_path))
        node['children'] = children
        return children

    def find(self, root, target, prune=()):
        queue = deque([root])
        while queue:
            frontier = [queue.popleft() for _ in range(len(queue))]
            found = [node for node in frontier if node['name'] == target]
            if found:
                if len(found) != 1:
                    raise ValueError(f'named_path_missing_or_ambiguous:{target}:{len(found)}')
                # This bounds discovery. Deeper cached copies may still exist;
                # this is not proof that the first named view is foreground.
                return found[0]
            for node in frontier:
                if node['name'] not in prune:
                    queue.extend(self.children(node))
        raise ValueError(f'named_path_missing_or_ambiguous:{target}:0')

    def labels(self, navigation):
        queue, labels = deque([navigation]), []
        while queue:
            node = queue.popleft()
            if node['name'] == 'subLabelFieldContainer':
                # Its visibility is a negative-control observation, not a label.
                continue
            if node['name'] == 'labelFieldContainer':
                label = self.find(node, 'labelField')
                if label['kind'] != 'text':
                    raise ValueError('label_type_unverified')
                labels.append(label)
                continue
            queue.extend(self.children(node))
        if not labels:
            raise ValueError('navigation_has_no_label_candidates')
        return labels

    def bridge(self, node):
        if node['kind'] != 'container':
            return None
        address, slot = node['address'], node['owner_slot']
        index = self.io.read(address + 0x6d, 1, slot, address, 0x500)[0]
        if not index:
            return None
        interface = address + 4 * index
        raw = self.io.read(interface, 32, slot, address, 0x500)
        if u64(raw) != self.base + VT['movieclip_bridge']:
            return None
        if u64(raw, 24) != address:
            raise ValueError('as3_bridge_native_backlink_mismatch')
        weak, strong = u64(raw, 8), u64(raw, 16)
        instance = strong or weak
        if not instance:
            return None
        if instance & 7:
            raise ValueError('tagged_or_unaligned_as3_owner_not_supported')
        owner_slot = interface + (16 if strong else 8)
        instance_vtable = u64(self.io.read(instance, 8, owner_slot, instance, 0x90)) - self.base
        if instance_vtable not in (0x04ec3fc0, 0x04ec3e58):
            raise ValueError('as3_instance_type_unverified')
        traits = u64(self.io.read(instance + 0x28, 8, owner_slot, instance, 0x90))
        if u64(self.io.read(instance + 0x88, 8, owner_slot, instance, 0x90)) != address:
            raise ValueError('as3_instance_native_backlink_mismatch')
        if not traits:
            raise ValueError('as3_traits_absent')
        if traits not in self.catalogs:
            depth = self.check_slot_chain(traits, instance + 0x28)
            traits_vtable = u64(self.io.read(traits, 8, instance + 0x28, traits, 0xe8)) - self.base
            self.classes[traits] = {'qualified_name': None, 'vtable_rva': hex(traits_vtable),
                                    'reason': 'qualified_name_layout_unverified_for_traits_type'}
            if traits_vtable == 0x04eaa570:
                self.classes[traits] = qualified_class_name(self.io.read, build_id=BUILD_ID,
                    module_base=self.base, traits=traits, traits_owner_slot=instance + 0x28)
            self.catalogs[traits] = catalog_slots(self.io.read, build_id=BUILD_ID, instance=instance,
                instance_owner_slot=owner_slot, traits=traits, read_values=False, max_depth=depth)
        named = {}
        for container in self.catalogs[traits]['containers']:
            for field in container['slots']:
                name = field.get('name')
                if name not in FIELD_TYPES:
                    continue
                if name in named or field['storage'] != FIELD_TYPES[name]:
                    raise ValueError('named_field_ambiguous_or_wrong_storage')
                offset = field['offset_or_index']
                size = 1 if field['storage'] == 'boolean' else 4
                if offset < 0x90 or offset + size > 65536:
                    raise ValueError('named_field_offset_out_of_range')
                raw = self.io.read(instance + offset, size, owner_slot, instance, offset + size)
                value = int.from_bytes(raw, 'little', signed=size == 4)
                if size == 1 and value not in (0, 1):
                    raise ValueError('named_field_noncanonical_boolean')
                named[name] = {'offset': hex(offset), 'type': field['storage'],
                               'value': bool(value) if size == 1 else value,
                               'row_address': field['row_address']}
        if '_isFocused' not in named:
            return None
        return {'display': hex(address), 'owner_slot': hex(slot),
                'as3': hex(instance), 'as3_owner_slot': hex(owner_slot),
                'traits': hex(traits), 'fields': named, 'class': self.classes[traits]}

    def check_slot_chain(self, traits, traits_owner_slot):
        """Bound and validate the current inheritance shape before interpreting rows.

        A closed real capture on 2026-11-03 contains a 13-container skin chain:
        base/count 186/7 ... 3/10 -> 0/3. Every parent's base+own count equals
        its child's inherited base. The previous default 12 stopped one short.
        Sixteen is a local hard ceiling, not a retry that keeps growing it.
        """
        container, slot, owner, span = traits + 0x28, traits_owner_slot, traits, 0x48
        seen, child_base, total = set(), None, 0
        shape = {'containers': [], 'complete': False, 'slot_index_continuity': False}
        self.catalog_shapes[traits] = shape
        while container:
            if container in seen:
                raise ValueError('slot_container_cycle')
            if len(seen) >= self.limits.max_trait_depth:
                raise ValueError('slot_chain_depth_exceeds_16')
            seen.add(container)
            base, parent, array, count = struct.unpack('<4Q', self.io.read(container, 32, slot, owner, span))
            shape['containers'].append({'address': hex(container), 'base_index': base,
                                        'parent': hex(parent), 'slot_array': hex(array), 'own_count': count})
            total += count
            if base > 1000000 or total > 1024 or (count and not array):
                raise ValueError('slot_chain_count_or_array_invalid')
            if child_base is not None and base + count != child_base:
                raise ValueError('slot_inherited_index_discontinuity')
            if not parent and base != 0:
                raise ValueError('slot_terminal_base_not_zero')
            child_base = base
            slot, owner, span, container = container + 8, parent, 32, parent
        shape.update({'complete': True, 'slot_index_continuity': True, 'depth': len(seen), 'total_slots': total})
        return len(seen)

    def text(self, node):
        address, slot = node['address'], node['owner_slot']
        view = self.pointer(address, 0xe0, slot, 0xe8)
        doc = self.pointer(view, 0x10, address + 0xe0, 0x18)
        array, count = struct.unpack('<2Q', self.io.read(doc + 0x18, 16, view + 0x10, doc, 0x28))
        if count > self.limits.max_paragraphs or (count and not array):
            raise ValueError('paragraph_array_invalid')
        raw = self.io.read(array, count * 8, doc + 0x18, array, count * 8) if count else b''
        if count >= 2 and self._can_batch():
            paragraphs = [u64(raw, index * 8) for index in range(count)]
            hdr_raws = self.io.read_many([
                (p, 16, array + index * 8, p, 16) for index, p in enumerate(paragraphs)
            ])
            total = 0
            unit_specs = []
            text_keys = []
            for p, hdr in zip(paragraphs, hdr_raws):
                pointer, units = struct.unpack('<2Q', hdr)
                total += units
                if total > self.limits.max_text_units or (units and not pointer):
                    raise ValueError('text_size_invalid')
                unit_specs.append((p, pointer, units))
                if units:
                    text_keys.append((pointer, units * 2, p, pointer, units * 2))
            text_raws = iter(self.io.read_many(text_keys)) if text_keys else iter(())
            parts = []
            for _p, _pointer, units in unit_specs:
                text = next(text_raws).decode('utf-16-le', 'strict') if units else ''
                parts.append(text[:-1] if text.endswith('\0') else text)
            return ''.join(parts)
        parts, total = [], 0
        for index in range(count):
            paragraph = u64(raw, index * 8)
            pointer, units = struct.unpack('<2Q', self.io.read(paragraph, 16, array + index * 8, paragraph, 16))
            total += units
            if total > self.limits.max_text_units or (units and not pointer):
                raise ValueError('text_size_invalid')
            text = self.io.read(pointer, units * 2, paragraph, pointer, units * 2).decode('utf-16-le', 'strict') if units else ''
            parts.append(text[:-1] if text.endswith('\0') else text)
        return ''.join(parts)

    def describe_path(self, node):
        path = [self.nodes[address] for address in node['path']] + [node]
        return [{'display': hex(item['address']), 'owner_slot': hex(item['owner_slot']),
                 'name': item['name'], 'own_visible': item['own_visible'],
                 'vtable_rva': hex(item['vtable_rva'])} for item in path]

    def collect(self, activity, result):
        chain = self.chain(activity)
        result['chain'] = chain
        if not chain['activation_latch_candidate']:
            result['unknown_reasons'].append('activity_activation_latch_is_false')
            return
        root = self.node(number(chain['root']), number(chain['root_owner_slot']), number(chain['stage']), [])
        view = self.find(root, 'viewContainer', ('popupContainer', 'contentHeading'))
        result['view_container'] = self.describe_path(view)
        navigation = self.find(view, 'navigation', ('popupContainer', 'contentHeading'))
        result['navigation'] = self.describe_path(navigation)
        labels = self.labels(navigation)
        controls, row_addresses = [], set()
        for label in labels:
            candidates = [self.nodes[address] for address in reversed(label['path'])
                          if address != navigation['address'] and navigation['address'] in self.nodes[address]['path']]
            control = None
            for candidate in candidates:
                control = self.bridge(candidate)
                if control is not None:
                    break
            if control is None:
                raise ValueError('label_has_no_verified_named_focus_owner')
            if control['display'] in row_addresses:
                raise ValueError('multiple_primary_labels_for_control')
            row_addresses.add(control['display'])
            control['label_display'] = hex(label['address'])
            control['label'] = self.text(label)
            control['ancestor_path'] = self.describe_path(label)
            values = [part['own_visible'] for part in control['ancestor_path']]
            control['visible_within_root'] = False if False in values else (True if all(v is True for v in values) else None)
            control['visible_in_game'] = None  # Stage, modal ordering and clipping remain unproven.
            control['activation_available'] = None  # _enabled alone is insufficient.
            controls.append(control)
        result['controls'] = controls
        focused = [control for control in controls if control['fields']['_isFocused']['value']]
        if len(focused) != 1:
            result['unknown_reasons'].append(f'focus_candidate_count:{len(focused)}')
        else:
            result['focused_candidate'] = focused[0]
            if focused[0]['visible_within_root'] is not True:
                result['unknown_reasons'].append('focused_candidate_not_visible_within_root')
        result['negative_controls'] = [self.describe_path(node) for node in self.nodes.values()
                                       if node['name'] in ('subLabelFieldContainer', 'popupContainer')]


def probe(session, *, build_id, activity, hints, limits=Limits(), emit=lambda record: None):
    """Pure orchestration with an injected reader; tests supply private byte fixtures."""
    limits.validate()
    if build_id != BUILD_ID or not 0 < number(activity) < 2**64 or activity & 7:
        raise ValueError('unsupported_build_or_activity_address')
    if not set(HINT_NAMES[:4]) <= set(hints):
        raise ValueError('required_name_hints_absent')
    io = PacketReads(session, limits, emit)
    packet = MenuPacket(io, session.module_base, hints)
    result = {'schema': 1, 'source': 'native_research', 'kind': 'current_menu_packet',
              'build_id': build_id, 'capture_epoch': uuid.uuid4().hex, 'started_at': utc(),
              'module_base': hex(session.module_base), 'product_eligible': False,
              'runtime_semantics': None, 'atomic_snapshot': False, 'object_lifetime': 'unproven',
              'generation': None, 'active_view_verified': False, 'frame_verified': False,
              'packet_consistent': False, 'controls': [], 'focused_candidate': None,
              'name_hints': sorted(hints), 'unknown_reasons': [
                  'activity_manager_ownership_unproven', 'stage_and_modal_visibility_unproven',
                  'foreground_view_identity_unproven', 'frame_and_object_birth_generation_unproven',
                  'name_search_uses_first_matching_depth_not_global_view_uniqueness',
                  'endpoint_equality_does_not_exclude_ABA_or_intermediate_changes']}
    try:
        packet.collect(activity, result)
        io.recheck()
        io.phase = 'final_owner_chain'
        final_chain = packet.chain(activity)
        if final_chain != result['chain']:
            raise ValueError('final_owner_chain_changed')
        io.object_fields(activity, VT['activity'], HEAD_FIELDS)
        result['packet_consistent'] = True
    except Exception as error:
        result['error'] = {'type': type(error).__name__, 'message': str(error)}
        result['unknown_reasons'].append(str(error))
        # Partial observations remain in raw evidence; never expose an accepted candidate.
        result['focused_candidate'] = None
    result.update({'finished_at': utc(), 'request_count': io.count,
                   'elapsed_seconds': round(time.monotonic() - io.started, 6),
                   'nodes_discovered': len(packet.nodes), 'diagnostics': packet.diagnostics,
                   'catalogs': {hex(key): value for key, value in packet.catalogs.items()},
                   'catalog_shapes': {hex(key): value for key, value in packet.catalog_shapes.items()},
                   'classes': {hex(key): value for key, value in packet.classes.items()},
                   'controls_usable': False})
    return result


def probe_batched(session, *, build_id, activity, hints, limits=Limits(), emit=lambda record: None):
    """Keep discovery bytes provisional through the collector's matching end."""
    limits.validate()
    started = time.monotonic()
    result = {'schema': 1, 'kind': 'current_menu_packet', 'build_id': build_id,
              'product_eligible': False, 'packet_consistent': False, 'focused_candidate': None}
    try:
        session.begin(limits.max_requests, int(limits.max_seconds * 1000))
        result = probe(session, build_id=build_id, activity=activity, hints=hints, limits=limits, emit=emit)
        if result['packet_consistent']:
            result['packet_end'] = session.end()
            if time.monotonic() - started > limits.max_seconds:
                raise ValueError('packet_time_limit_exceeded_after_end')
    except Exception as error:
        result.update({'packet_consistent': False, 'focused_candidate': None,
                       'error': {'type': type(error).__name__, 'message': str(error)}})
    result['elapsed_seconds'] = time.monotonic() - started
    result['finished_at'] = utc()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True, help='current coordinator-owned state.json')
    parser.add_argument('--activity', type=number, required=True, help='newly discovered MainMenuActivity address')
    parser.add_argument('--output', type=Path, required=True, help='new output directory; must not exist')
    parser.add_argument('--collector', type=Path, required=True, help='explicit collector with object serve support')
    parser.add_argument('--batch', action='store_true', help='require begin/end packet protocol; do not accept pending bytes alone')
    parser.add_argument('--hint-tree', type=Path, default=ROOT / 'runtime/pilot/mainmenu-view-tree-01/scenegraph.json')
    parser.add_argument('--max-requests', type=int, default=Limits.max_requests)
    parser.add_argument('--max-seconds', type=float, default=Limits.max_seconds)
    parser.add_argument('--max-nodes', type=int, default=Limits.max_nodes)
    args = parser.parse_args(argv)
    state, state_bytes, coordinator_before = require_current_state(ROOT, args.state)
    hints_bytes = args.hint_tree.read_bytes()
    tree = json.loads(hints_bytes.decode('utf-8-sig'))
    hints = name_hints(tree)
    limits = Limits(max_requests=args.max_requests, max_seconds=args.max_seconds, max_nodes=args.max_nodes)
    limits.validate()
    args.output.mkdir(parents=True, exist_ok=False)
    provenance = {'session_id': state['session_id'], 'game': state['game'],
                  'state_path': str(args.state.resolve()), 'state_sha256': hashlib.sha256(state_bytes).hexdigest(),
                  'hint_tree_path': str(args.hint_tree.resolve()), 'hint_tree_sha256': hashlib.sha256(hints_bytes).hexdigest(),
                  'hint_scope': 'names_only_no_addresses_indices_traits_offsets_or_labels',
                  'collector': str(args.collector.resolve()),
                  'coordinator_before': coordinator_before,
                  'coordinator_gate_scope': 'before_collector_and_after_packet_not_a_worker_lease'}
    result = {'schema': 1, 'kind': 'current_menu_packet', 'build_id': BUILD_ID,
              'product_eligible': False, 'packet_consistent': False}
    with (args.output / 'requests.jsonl').open('w', encoding='utf-8', newline='\n') as request_log:
        def emit(item):
            request_log.write(json.dumps(item, ensure_ascii=False) + '\n')
            request_log.flush()
        try:
            latest, _, before_open = require_current_state(ROOT, args.state)
            if state_key(latest) != state_key(state):
                raise ValueError('coordinator_changed_before_collector_start')
            provenance['coordinator_before_open'] = before_open
            reader = ProbeSession
            if args.batch:
                from native.menu_watch_probe import BatchWatchSession
                reader = BatchWatchSession
            with reader(args.collector, state['game'], BUILD_ID, output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                collect = probe_batched if args.batch else probe
                result = collect(session, build_id=BUILD_ID, activity=args.activity, hints=hints, limits=limits, emit=emit)
                latest, _, after = require_current_state(ROOT, args.state)
                if state_key(latest) != state_key(state):
                    raise ValueError('coordinator_changed_during_packet')
                provenance['coordinator_after'] = after
        except Exception as error:
            result.update({'packet_consistent': False, 'focused_candidate': None,
                           'error': {'type': type(error).__name__, 'message': str(error)}})
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'packet_consistent': result['packet_consistent'],
                      'product_eligible': False, 'error': result.get('error')}, ensure_ascii=False))
    return 0 if result['packet_consistent'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
