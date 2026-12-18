"""Read the current ABC/domain route for core.focus::FocusManager.

This is a bounded diagnostic, not an implementation of getlex, an AS3 call,
or proof that a singleton/current input target has been found. The caller
must bind ``method`` to its current callback, recheck, and finish its packet.
"""
from __future__ import annotations

import math
import struct
import time

from native.as3_catalog import BUILD_ID, _namespace_uri_header, qualified_class_name

VT = {'file': 0x04ea0118, 'abc': 0x04ea1ff8, 'namespace': 0x04ea78c0,
      'domain': 0x04ea01e0, 'class_descriptor': 0x04eaa608,
      'instance_traits': 0x04eaa590, 'class': 0x04eaa310,
      'class_object_traits': 0x04eaa518}
LIMIT = 1 << 47


def _ptr(value, name, alignment=8):
    if type(value) is not int or not 0 < value < LIMIT or value % alignment:
        raise ValueError('focus_domain_invalid_' + name)
    return value


def focus_qname(method):
    """Select the current original instruction's name, never a cached address."""
    instructions = method['instruction_symbols']['instructions']
    hits = []
    for row in instructions:
        name = row.get('multiname', {})
        if row.get('name') != 'getlex':
            continue
        if name.get('string', {}).get('text') == 'FocusManager':
            if (name.get('kind') != 0 or
                    name.get('original_namespace', {}).get('uri_text') != 'core.focus' or
                    name.get('original_namespace', {}).get('native_kind') != 0):
                raise ValueError('focus_domain_original_qname_mismatch')
            hits.append(name)
    if not hits or any(row != hits[0] for row in hits[1:]):
        raise ValueError('focus_domain_original_qname_missing_or_ambiguous')
    return hits[0]


class DomainReader:
    def __init__(self, read, base, maximum, seconds, *, batch_recheck=None):
        if not callable(read):
            raise ValueError('focus_domain_reader_required')
        _ptr(base, 'module_base', 65536)
        if type(maximum) is not int or not 1 <= maximum <= 2000:
            raise ValueError('focus_domain_read_limit')
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 3:
            raise ValueError('focus_domain_time_limit')
        if batch_recheck is not None and not callable(batch_recheck):
            raise ValueError('focus_domain_batch_recheck_invalid')
        self.batch_recheck = batch_recheck
        self.reader, self.base, self.maximum, self.seconds = read, base, maximum, seconds
        self.started, self.count = time.monotonic(), 0
        self.dependencies, self.bytes = {}, {}

    def deadline(self):
        delta = time.monotonic() - self.started
        if delta < 0 or delta >= self.seconds:
            raise ValueError('focus_domain_deadline')

    def read(self, address, size, slot, owner, span):
        self.deadline()
        _ptr(address, 'address', 1)
        _ptr(slot, 'owner_slot')
        _ptr(owner, 'owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < LIMIT):
            raise ValueError('focus_domain_read_bounds')
        if self.count >= self.maximum:
            raise ValueError('focus_domain_read_limit')
        self.count += 1
        value = self._read_native(address, size, slot, owner, span)
        self.deadline()
        if not isinstance(value, bytes) or len(value) != size:
            raise ValueError('focus_domain_short_read')
        for i, byte in enumerate(value):
            if self.bytes.setdefault(address + i, byte) != byte:
                raise ValueError('focus_domain_bytes_changed')
        self.dependencies.setdefault((address, size, slot, owner, span), value)
        return value

    def _read_native(self, *key):
        return self.reader(*key)

    def q(self, address, slot, owner, span):
        return struct.unpack('<Q', self.read(address, 8, slot, owner, span))[0]

    def typed(self, address, slot, span, kind):
        _ptr(address, kind)
        if self.q(address, slot, address, span) != self.base + VT[kind]:
            raise ValueError('focus_domain_' + kind + '_type_mismatch')

    def string(self, node, slot, expected=None, *, namespace_uri=False):
        _ptr(node, 'string')
        if namespace_uri:
            data, length, hash_value = _namespace_uri_header(self.read, node, slot, with_hash=True)
        else:
            raw = self.read(node, 40, slot, node, 40)
            data, = struct.unpack_from('<Q', raw)
            hash_value, length = struct.unpack_from('<2I', raw, 0x1c)
        if length > 256:
            raise ValueError('focus_domain_string_too_long')
        text = self.read(data, length, node, data, length).decode('utf-8', 'strict') if length else ''
        if expected is not None and text != expected:
            raise ValueError('focus_domain_string_mismatch')
        return {'node': hex(node), 'owner_slot': hex(slot), 'text': text,
                'hash24': hash_value & 0xffffff}

    def namespace(self, address, slot, expected=None):
        self.typed(address, slot, 0x40, 'namespace')
        raw = self.read(address + 0x28, 24, slot, address, 0x40)
        kind = raw[0] & 15
        uri, = struct.unpack_from('<Q', raw, 16)
        text = self.string(uri, address + 0x38, expected, namespace_uri=True)
        return {'address': hex(address), 'owner_slot': hex(slot), 'kind_low4': kind, 'uri': text}

    def lookup(self, table, slot, hash_value, match):
        """Exact current-image coalesced hash lookup; does not scan for names."""
        if table == 0:
            return None, {'table': '0x0', 'state': 'not_materialized', 'entries': []}
        _ptr(table, 'hash_table')
        header = self.read(table, 16, slot, table, 16)
        used, mask = struct.unpack('<2Q', header)
        if mask >= 8192 or (mask + 1) & mask or used > mask + 1:
            raise ValueError('focus_domain_hash_bounds')
        bucket = hash_value & mask
        index, seen, rows = bucket, set(), []
        while True:
            if index in seen or not 0 <= index <= mask:
                raise ValueError('focus_domain_hash_cycle_or_index')
            seen.add(index)
            entry = table + 16 + 40 * index
            raw = self.read(entry, 40, slot, table, 16 + 40 * (mask + 1))
            next_index, stored_bucket, key1, key2, value = struct.unpack('<q4Q', raw)
            rows.append({'index': index, 'address': hex(entry), 'raw_hex': raw.hex()})
            if next_index == -2:
                if index != bucket:
                    raise ValueError('focus_domain_hash_chain_empty')
                found = None
                break
            if stored_bucket != bucket:
                if index != bucket:
                    raise ValueError('focus_domain_hash_foreign_chain')
                found = None
                break
            if match(key1, key2, entry):
                found = {'value': value, 'value_slot': entry + 32, 'entry': entry}
                break
            if next_index == -1:
                found = None
                break
            index = next_index
        return found, {'table': hex(table), 'owner_slot': hex(slot), 'used': used,
                       'mask': mask, 'bucket': bucket, 'entries': rows,
                       'state': 'matched' if found else 'not_found'}

    def lookup_abc_namespace(self, file, file_slot, table, hash_value, match):
        return self.lookup(table, file + 0x38, hash_value, match)

    def confirm_abc_namespace(self, lookup):
        """The caller has verified the selected namespace's kind and URI."""

    def finish(self):
        entries = tuple(reversed(list(self.dependencies.items())))

        def checked(request):
            if self.read(*request) != self.dependencies[request]:
                raise ValueError('focus_domain_dependency_changed')

        if self.batch_recheck is None:
            for request, _ in entries:
                checked(request)
        else:
            self.batch_recheck(tuple(request for request, _ in entries), checked,
                               lambda: self.maximum - self.count, self.deadline)
        self.deadline()

    @property
    def child_batch_recheck(self):
        """Let an inner reader pipeline through us without exceeding either budget."""
        if self.batch_recheck is None:
            return None

        def recheck(keys, checked, remaining, deadline):
            def check_deadlines():
                self.deadline()
                deadline()

            self.batch_recheck(keys, checked, lambda: min(remaining(), self.maximum - self.count),
                               check_deadlines)

        return recheck


def read_focus_manager_domain(read, *, build_id, module_base, abc_file,
                              file_owner_slot, method, include_class_anchors=False,
                              max_reads=2000, max_seconds=3.0, _focus_type_fields_only=False,
                              _batch_recheck=None):
    if build_id != BUILD_ID:
        raise ValueError('focus_domain_unsupported_build')
    _ptr(abc_file, 'file')
    _ptr(file_owner_slot, 'file_owner_slot')
    if (type(include_class_anchors) is not bool or type(_focus_type_fields_only) is not bool
            or _focus_type_fields_only and not include_class_anchors):
        raise ValueError('focus_domain_class_option_invalid')
    qname = focus_qname(method)
    number = lambda value: int(value, 0) if isinstance(value, str) else value
    if (number(method['abc_file']) != abc_file or
            number(method['abc_file_owner_slot']) != file_owner_slot):
        raise ValueError('focus_domain_method_file_mismatch')
    io = DomainReader(read, module_base, max_reads, max_seconds, batch_recheck=_batch_recheck)
    io.typed(abc_file, file_owner_slot, 0x148, 'file')
    abc = io.q(abc_file + 0xa0, file_owner_slot, abc_file, 0x148)
    io.typed(abc, abc_file + 0xa0, 0x188, 'abc')
    pool, count, cap = struct.unpack('<3Q', io.read(abc + 0x148, 24, abc_file + 0xa0, abc, 0x188))
    index = qname['index']
    if type(index) is not int or not 0 <= index < count <= cap <= 8192:
        raise ValueError('focus_domain_multiname_bounds')
    _ptr(pool, 'multiname_pool')
    row = io.read(pool + 16 * index, 16, abc + 0x148, pool, count * 16)
    nsid, aux, stringid, kind = struct.unpack('<4I', row)
    if row.hex() != qname['raw_hex'] or kind != 0 or aux != 0xffffffff:
        raise ValueError('focus_domain_current_multiname_changed')
    result = {'schema': 1, 'kind': 'focus_manager_domain_diagnostic', 'build_id': build_id,
              'abc_file': hex(abc_file), 'file_owner_slot': hex(file_owner_slot),
              'qname': qname, 'state': 'unknown', 'singleton': None,
              'singleton_verified': False, 'current_input_target_verified': False,
              'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
              'object_lifetime': 'unproven', 'caller_current_method_binding_required': True,
              'caller_uncached_recheck_required': True, 'caller_packet_end_required': True}
    domain = io.q(abc_file + 0x30, file_owner_slot, abc_file, 0x148)
    domains, seen, anchor = [], set(), abc_file + 0x30
    while domain:
        if domain in seen or len(domains) >= 8:
            raise ValueError('focus_domain_parent_cycle_or_limit')
        seen.add(domain)
        io.typed(domain, anchor, 0x38, 'domain')
        parent, table = struct.unpack('<2Q', io.read(domain + 0x28, 16, anchor, domain, 0x38))
        domains.append({'address': hex(domain), 'owner_slot': hex(anchor),
                        'parent': hex(parent), 'map': hex(table)})
        anchor, domain = domain + 0x28, parent
    result['domains'] = domains
    if not domains:
        raise ValueError('focus_domain_absent')
    cache, used, capacity = struct.unpack('<3Q', io.read(abc_file + 0x58, 24, file_owner_slot, abc_file, 0x148))
    if not used <= capacity <= 8192:
        raise ValueError('focus_domain_name_cache_bounds')
    if stringid >= used:
        result['reason'] = 'name_cache_not_materialized'
    else:
        _ptr(cache, 'name_cache')
        name_slot = cache + stringid * 8
        name = io.q(name_slot, abc_file + 0x58, cache, used * 8)
        if not name:
            result['reason'] = 'name_cache_not_materialized'
        else:
            result['name'] = io.string(name, name_slot, 'FocusManager')
            ns_table = io.q(abc_file + 0x38, file_owner_slot, abc_file, 0x148)
            hash_value = 0x1505
            for byte in reversed(struct.pack('<Qq', nsid, -1)):
                hash_value = (hash_value * 0x1003f + byte) & ((1 << 64) - 1)
            found, ns_lookup = io.lookup(ns_table, abc_file + 0x38, hash_value,
                lambda a, b, entry: a == nsid and b == (1 << 64) - 1)
            result['namespace_lookup'] = ns_lookup
            if not found or not found['value']:
                result['reason'] = 'namespace_cache_not_materialized'
            else:
                ns = io.namespace(found['value'], found['value_slot'], 'core.focus')
                if ns['kind_low4'] != 0:
                    raise ValueError('focus_domain_namespace_kind_mismatch')
                result['namespace'] = ns
                hash_value = result['name']['hash24'] ^ (ns['uri']['hash24'] << 2)
                def match(a, b, entry):
                    if a != name:
                        return False
                    candidate_ns = io.namespace(b, entry + 24)
                    return (candidate_ns['kind_low4'] == 0 and
                            candidate_ns['uri']['node'] == ns['uri']['node'])
                result['domain_lookups'] = []
                descriptor = None
                for current in reversed(domains):
                    address = number(current['address'])
                    descriptor, evidence = io.lookup(number(current['map']), address + 0x30, hash_value, match)
                    result['domain_lookups'].append({'domain': current['address'], **evidence})
                    if descriptor:
                        break
                if not descriptor or not descriptor['value']:
                    result['reason'] = 'class_descriptor_not_found_in_current_domain_chain'
                else:
                    target, slot = descriptor['value'], descriptor['value_slot']
                    _ptr(target, 'descriptor')
                    candidate = {'address': hex(target), 'owner_slot': hex(slot)}
                    if _focus_type_fields_only:
                        vtable_key = (target, 8, slot, target, 0xf0)
                        vtable_raw = io.read(*vtable_key)
                    else:
                        # The diagnostic retains the full original descriptor.
                        raw = io.read(target, 0xf0, slot, target, 0xf0)
                        vtable_raw = raw[:8]
                    vtable, = struct.unpack('<Q', vtable_raw)
                    candidate['vtable_rva'] = hex(vtable - module_base)
                    if not _focus_type_fields_only:
                        candidate['raw_hex'] = raw.hex()
                    result['class_descriptor_candidate'] = candidate
                    result.update(state='class_descriptor_candidate', reason='singleton_not_read')
                    if include_class_anchors:
                        if vtable != module_base + VT['class_descriptor']:
                            raise ValueError('focus_domain_descriptor_type_unverified')
                        if _focus_type_fields_only:
                            traits_key = (target + 0xd8, 8, slot, target, 0xf0)
                            pointer_raw = io.read(*traits_key)
                            traits, = struct.unpack('<Q', pointer_raw)
                            candidate.update(read_layout='owned_vtable_and_instance_traits_pointer',
                                vtable_read={'request': list(vtable_key), 'raw_hex': vtable_raw.hex()},
                                instance_traits_pointer_read={'request': list(traits_key), 'raw_hex': pointer_raw.hex()})
                        else:
                            traits = struct.unpack_from('<Q', raw, 0xd8)[0]
                        if not traits:
                            result['class_anchors'] = {'state': 'instance_traits_not_materialized'}
                        else:
                            io.typed(traits, target + 0xd8, 0xf0, 'instance_traits')
                            if _focus_type_fields_only:
                                fields_key = (traits + 0xd8, 24, target + 0xd8, traits, 0xf0)
                                fields_raw = io.read(*fields_key)
                                traits_ns, traits_name, link = struct.unpack('<3Q', fields_raw)
                            else:
                                traits_raw = io.read(traits, 0xf0, target + 0xd8, traits, 0xf0)
                                traits_ns, traits_name, link = struct.unpack_from('<3Q', traits_raw, 0xd8)
                            current_ns = io.namespace(traits_ns, traits + 0xd8, 'core.focus')
                            if (traits_name != name or current_ns['kind_low4'] != 0 or
                                    current_ns['uri']['node'] != ns['uri']['node']):
                                raise ValueError('focus_domain_traits_qname_identity_mismatch')
                            class_name = qualified_class_name(io.read, build_id=build_id, module_base=module_base,
                                traits=traits, traits_owner_slot=target + 0xd8)
                            if class_name['qualified_name'] != 'core.focus::FocusManager':
                                raise ValueError('focus_domain_traits_qualified_name_mismatch')
                            anchors = {'state': 'typed_instance_traits_and_raw_link', 'instance_traits': hex(traits),
                                'instance_traits_owner_slot': hex(target + 0xd8),
                                'class_name': class_name, 'qname_pointer_identity_matched': True,
                                'linked_object': None, 'linked_object_semantics': None}
                            if _focus_type_fields_only:
                                anchors['instance_traits_qname_and_link_read'] = {
                                    'request': list(fields_key), 'raw_hex': fields_raw.hex()}
                            else:
                                anchors['instance_traits_raw_hex'] = traits_raw.hex()
                            if link:
                                _ptr(link, 'linked_object')
                                link_key = (link, 8 if _focus_type_fields_only else 0x30, traits + 0xe8, link, 0x30)
                                link_raw = io.read(*link_key)
                                link_vtable = struct.unpack_from('<Q', link_raw)[0]
                                link_evidence = ({'vtable_read': {'request': list(link_key), 'raw_hex': link_raw.hex()}}
                                                 if _focus_type_fields_only else {'raw_hex': link_raw.hex()})
                                anchors['linked_object'] = {'address': hex(link), 'owner_slot': hex(traits + 0xe8),
                                    **link_evidence, 'vtable_rva': hex(link_vtable - module_base),
                                    'matches_previously_verified_class_vtable': link_vtable == module_base + VT['class']}
                            result['class_anchors'] = anchors
    io.finish()
    result.update(read_count=io.count, all_dependencies_rechecked=True,
                  elapsed_seconds=time.monotonic() - io.started)
    return result
