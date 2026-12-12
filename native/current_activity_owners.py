"""Current Resource-owned Activity receiver lists, for read-only research.

Resource virtual +0x68 registers A+0x80 in the pending E+0x18 list.
The native transfer copies these registrations into the published E+0x08
list. Published nodes may remain after their receiver is cleared. The caller
must validate native end and its coordinator after this provisional result.
"""
from dataclasses import dataclass
import math
import struct
import time

from native.current_menu_probe import BUILD_ID, VT
from native.registered_ui import RegisteredResourceChain


@dataclass(frozen=True)
class _ActivityType:
    name: str
    primary: int
    initializer: int
    cleanup: int
    handle_offset: int


# The keys are the exact vptrs stored at A+0x80 by the constructors.
_TYPES = {
    0x56150d0: _ActivityType('MainMenuActivity', 0x5615010, 0x482e6e0, 0x481ec60, 0x190),
    0x5616a18: _ActivityType('PauseMenuActivity', 0x5616958, 0x482f7c0, 0x481ee00, 0xb8),
    0x561a388: _ActivityType('TrainingMissionSelectorActivity', 0x561a2c8, 0x4834210, 0x481ef60, 0xe0),
}


def _fail(reason):
    raise ValueError('current_activity_owners_' + reason)


def _pointer(value):
    if isinstance(value, str):
        value = int(value, 16)
    if type(value) is not int or not 0x10000 <= value < 1 << 47 or value % 8:
        _fail('invalid_pointer')
    return value


class _Reads:
    def __init__(self, io, maximum, seconds):
        self.io, self.limits = io, io.limits
        self.session, self.packet_id = io.session, io.session.packet_id
        if type(self.packet_id) is not int or self.packet_id <= 0 or io.phase == 'discovery':
            _fail('open_uncached_packet_required')
        self.maximum, self.seconds = maximum, seconds
        self.started, self.count = time.monotonic(), 0
        self.saved = {}

    def _check(self):
        if self.io.session is not self.session or self.session.packet_id != self.packet_id:
            _fail('native_packet_changed')
        if self.io.phase == 'discovery':
            _fail('open_uncached_packet_required')
        if not 0 <= time.monotonic() - self.started < self.seconds:
            _fail('deadline')

    def _observe(self, kind, args):
        self._check()
        if self.count >= self.maximum:
            _fail('read_budget_exceeded')
        self.count += 1
        value = getattr(self.io, kind)(*args)
        self._check()
        if kind == 'object_fields':
            fields = args[2]
            if (not isinstance(value, dict) or set(value) != set(fields) or
                    any(type(value[key]) is not bytes or len(value[key]) != key[1] for key in fields)):
                _fail('object_fields_invalid')
            value = dict(value)
        elif type(value) is not bytes or len(value) != args[1]:
            _fail('read_bytes_invalid')
        key = kind, args
        if self.saved.setdefault(key, value) != value:
            _fail('dependency_changed')
        return value

    def read(self, *args):
        return self._observe('read', args)

    def object_fields(self, *args):
        return self._observe('object_fields', args)

    def module_read(self, *args):
        return self._observe('module_read', args)

    def finish(self):
        for kind, args in tuple(self.saved):
            self._observe(kind, args)


def _q(reads, address, slot, owner, span):
    return struct.unpack('<Q', reads.read(address, 8, slot, owner, span))[0]


def _module_slot(reads, base, table, offset, target):
    if reads.module_read(table + offset, 8) != struct.pack('<Q', base + target):
        _fail('virtual_slot_changed')


def _receiver(reads, base, resource, node, receiver):
    slot = node + 0x10
    receiver_vtable = _q(reads, receiver, slot, receiver, 8) - base
    profile = _TYPES.get(receiver_vtable)
    row = {'receiver': hex(receiver), 'receiver_owner_slot': hex(slot),
           'receiver_vtable_rva': hex(receiver_vtable), 'activity_class': None}
    if profile is None:
        return row

    activity = _pointer(receiver - 0x80)
    for offset, target in ((0x78, 0x9c3290), (0x88, profile.initializer), (0xa0, profile.cleanup)):
        _module_slot(reads, base, profile.primary, offset, target)
    fields = reads.object_fields(activity, profile.primary,
        ((0x70, 8), (0x79, 1), (0x80, 8), (profile.handle_offset, 8)))
    if (fields[0x80, 8] != struct.pack('<Q', base + receiver_vtable) or
            fields[0x79, 1] not in (b'\0', b'\1')):
        _fail('activity_receiver_or_latch_disagrees')
    handle_slot = activity + profile.handle_offset
    handle = _pointer(_q(reads, handle_slot, slot, receiver, profile.handle_offset - 0x80 + 8))
    if fields[profile.handle_offset, 8] != struct.pack('<Q', handle):
        _fail('activity_handle_disagrees')
    if (_q(reads, handle, handle_slot, handle, 0x18) != base + VT['handle'] or
            _q(reads, handle + 8, handle_slot, handle, 0x18) != resource):
        _fail('activity_handle_resource_disagrees')
    wrapper_slot = activity + 0x70
    wrapper = _pointer(struct.unpack('<Q', fields[0x70, 8])[0])
    if (_q(reads, wrapper, wrapper_slot, wrapper, 0x30) != base + VT['wrapper'] or
            _q(reads, wrapper + 0x28, wrapper_slot, wrapper, 0x30) != resource):
        _fail('activity_wrapper_resource_disagrees')
    return {**row, 'activity': hex(activity), 'activity_class': profile.name,
            'activity_vtable_rva': hex(profile.primary), 'resource': hex(resource),
            'activation_latch_candidate': fields[0x79, 1] == b'\1',
            'handle': hex(handle), 'handle_owner_slot': hex(handle_slot),
            'wrapper': hex(wrapper), 'wrapper_owner_slot': hex(wrapper_slot)}


def _receiver_lists(reads, base, resource, resource_slot, count, max_nodes):
    lists, rows, nodes, receivers = {}, [], set(), set()
    for role, offset in (('published', 0x08), ('pending', 0x18)):
        sentinel = resource + offset
        header = reads.read(sentinel, 16, resource_slot, resource, 0x3b0)
        node, tail = struct.unpack('<2Q', header)
        if (node == sentinel) != (tail == sentinel):
            _fail('receiver_list_unsettled_or_out_of_bounds')
        evidence = {'sentinel': hex(sentinel), 'header_raw_hex': header.hex(),
                    'node_count': 0, 'tombstones': []}
        lists[role] = evidence
        previous = sentinel
        while node != sentinel:
            _pointer(node)
            if resource <= node < resource + 0x3b0 or node in nodes or len(nodes) >= max_nodes:
                _fail('receiver_list_cycle_or_out_of_bounds')
            nodes.add(node)
            raw = reads.read(node, 24, previous, node, 24)
            following, backlink, receiver = struct.unpack('<3Q', raw)
            if backlink != previous:
                _fail('receiver_list_backlink_disagrees')
            node_evidence = {'list': role, 'node': hex(node), 'node_owner_slot': hex(previous),
                             'node_raw_hex': raw.hex()}
            evidence['node_count'] += 1
            if receiver == 0:
                if role != 'published':
                    _fail('pending_receiver_null')
                evidence['tombstones'].append(node_evidence)
            else:
                _pointer(receiver)
                if receiver in receivers:
                    _fail('receiver_duplicated')
                if len(rows) >= count:
                    _fail('receiver_list_tail_or_count_disagrees')
                receivers.add(receiver)
                rows.append({**node_evidence, **_receiver(reads, base, resource, node, receiver)})
            previous, node = node, following
        if previous != tail:
            _fail('receiver_list_tail_or_count_disagrees')
    if len(rows) != count:
        _fail('receiver_list_tail_or_count_disagrees')
    return lists, rows


def read_current_activity_owners(io, *, build_id, module_base, chain,
                                 max_nodes=16, max_reads=256, max_seconds=3.0):
    """Rejoin one current addressless registered Resource chain in its packet.

    ``chain`` is the current RegisteredResourceChain result, with its real
    upstream Resource owner slot. No Activity address or old result is a seed.
    Unknown or competing receivers prevent a unique typed-owner result.
    """
    if (build_id != BUILD_ID or io.session.build_id != BUILD_ID or
            io.session.module_base != module_base or _pointer(module_base) % 0x10000):
        _fail('unsupported_build_or_module')
    if (type(max_nodes) is not int or not 1 <= max_nodes <= 16 or
            type(max_reads) is not int or not 1 <= max_reads <= 256 or
            type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or not 0 < max_seconds <= 3):
        _fail('invalid_limits')
    if (not isinstance(chain, dict) or chain.get('source_scope') != 'registered_ui_button_group_resource'):
        _fail('current_registered_resource_chain_required')
    resource, resource_slot, manager = (_pointer(chain[key]) for key in ('resource', 'resource_owner_slot', 'manager'))
    reads = _Reads(io, max_reads, max_seconds)
    resource_chain = RegisteredResourceChain(reads, module_base, []).chain(resource, resource_slot, manager)
    if resource_chain != chain:
        _fail('current_registered_resource_chain_disagrees')
    _module_slot(reads, module_base, VT['resource'], 0x68, 0x45535b0)
    _module_slot(reads, module_base, VT['resource'], 0x70, 0x456dc40)
    # The E+0x28 RW lock's reader mask, writer token and recursion depth are
    # at lock+0x90/+0x98/+0xa0. The initialized idle writer token is -1.
    published_lock_key = resource + 0xb8, 20, resource_slot, resource, 0x3b0
    pending_lock_key = resource + 0xd0, 8, resource_slot, resource, 0x3b0
    published_lock = reads.read(*published_lock_key)
    pending_lock_count = reads.read(*pending_lock_key)
    readers, writer, depth = struct.unpack('<QqI', published_lock)
    lock, count = struct.unpack('<2I', pending_lock_count)
    if (readers, writer, depth) != (0, -1, 0) or lock or count > max_nodes:
        _fail('receiver_list_unsettled_or_out_of_bounds')

    lists, rows = _receiver_lists(reads, module_base, resource, resource_slot, count, max_nodes)
    reads.finish()
    reads.read(*published_lock_key)
    reads.read(*pending_lock_key)
    unique = len(rows) == 1 and rows[0]['activity_class'] is not None and rows[0]['activation_latch_candidate']
    return {'schema': 2, 'kind': 'current_registered_resource_activity_owners',
            'state': 'unique_current_typed_receiver_pending_end' if unique else 'current_typed_receiver_unverified',
            'build_id': build_id, 'native_packet_id': reads.packet_id, 'chain': resource_chain,
            'resource': hex(resource), 'movie': resource_chain['movie'], 'receiver_lists': lists,
            'published_lock_raw_hex': published_lock.hex(),
            'pending_lock_count_raw_hex': pending_lock_count.hex(),
            'receiver_count': count, 'receivers': rows, 'unique_receiver': rows[0] if unique else None,
            'all_dependencies_rechecked': True, 'read_count': reads.count,
            'activity_manager_ownership': 'not_observed', 'object_lifetime': 'unproven',
            'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
            'atomic_snapshot': False, 'aba_excluded': False, 'product_eligible': False}
