"""Bounded original-ABC instruction/name diagnostics for input callbacks.

No VM execution or native/process access. Adobe's original opcodes.tbl names
the byte instructions; current-game body/constant-pool ownership comes from
OriginalABC and its on-disk consumers. Names are descriptive: property lookup,
the receiver chosen by dispatchEvent, and input delivery are not certified.
"""
from __future__ import annotations

import struct

from native.abc_original_body import OriginalABCError, u30
from native.dialog_focus_original_abc import OPS as FOCUS_OPS


OPS = dict(FOCUS_OPS)
OPS.update({
    0x08: ('kill', 'u30'),
    0x0c: ('ifnlt', 's24'), 0x0d: ('ifnle', 's24'), 0x0e: ('ifngt', 's24'),
    0x0f: ('ifnge', 's24'), 0x13: ('ifeq', 's24'), 0x14: ('ifne', 's24'),
    0x15: ('iflt', 's24'), 0x16: ('ifle', 's24'), 0x17: ('ifgt', 's24'),
    0x18: ('ifge', 's24'), 0x19: ('ifstricteq', 's24'), 0x1a: ('ifstrictne', 's24'),
    0x1b: ('lookupswitch', 'switch'),
    0x21: ('pushundefined', ''), 0x24: ('pushbyte', 's8'), 0x25: ('pushshort', 'u30'),
    0x26: ('pushtrue', ''), 0x27: ('pushfalse', ''), 0x2a: ('dup', ''), 0x2b: ('swap', ''),
    0x2d: ('pushint', 'u30'), 0x2e: ('pushuint', 'u30'), 0x2f: ('pushdouble', 'u30'),
    0x45: ('callsuper', 'u30,u30'),
    0x41: ('call', 'u30'), 0x42: ('construct', 'u30'), 0x49: ('constructsuper', 'u30'),
    0x4a: ('constructprop', 'u30,u30'), 0x55: ('newobject', 'u30'), 0x56: ('newarray', 'u30'),
    0x61: ('setproperty', 'u30'), 0x64: ('getglobalscope', ''), 0x68: ('initproperty', 'u30'),
    0x6a: ('deleteproperty', 'u30'), 0x6d: ('setslot', 'u30'),
    0x70: ('convert_s', ''), 0x73: ('convert_i', ''), 0x74: ('convert_u', ''),
    0x75: ('convert_d', ''), 0x76: ('convert_b', ''), 0x80: ('coerce', 'u30'),
    0x85: ('coerce_s', ''), 0x86: ('astype', 'u30'), 0x87: ('astypelate', ''),
    0x90: ('negate', ''), 0x91: ('increment', ''), 0x93: ('decrement', ''),
    0x96: ('not', ''), 0x97: ('bitnot', ''), 0xa0: ('add', ''), 0xa1: ('subtract', ''),
    0xa5: ('lshift', ''), 0xa6: ('rshift', ''), 0xa7: ('urshift', ''),
    0xa8: ('bitand', ''), 0xa9: ('bitor', ''), 0xaa: ('bitxor', ''),
    0xab: ('equals', ''), 0xac: ('strictequals', ''), 0xb3: ('istypelate', ''),
    0xd1: ('getlocal1', ''), 0xd2: ('getlocal2', ''), 0xd3: ('getlocal3', ''),
    0xd4: ('setlocal0', ''), 0xd5: ('setlocal1', ''),
    0xd6: ('setlocal2', ''), 0xd7: ('setlocal3', ''),
})
NAME_OPS = {'getproperty', 'setproperty', 'initproperty', 'deleteproperty',
    'findpropstrict', 'findproperty', 'getlex', 'callproperty', 'callpropvoid',
    'constructprop', 'callsuper', 'coerce', 'astype'}


def decode_input_instructions(code: bytes, *, max_instructions=512) -> list[dict]:
    if type(code) is not bytes or not 1 <= len(code) <= 4096:
        raise OriginalABCError('input_code_size_invalid')
    if type(max_instructions) is not int or not 1 <= max_instructions <= 512:
        raise OriginalABCError('input_instruction_limit_invalid')
    offset, rows = 0, []
    while offset < len(code):
        if len(rows) >= max_instructions:
            raise OriginalABCError('input_instruction_limit_exceeded')
        start, op = offset, code[offset]
        offset += 1
        if op not in OPS:
            raise OriginalABCError(f'input_opcode_unsupported:{op:#x}:{start}')
        name, formats = OPS[op]
        values = []
        switch_targets = None
        if formats == 'switch':
            if offset + 3 > len(code):
                raise OriginalABCError('input_operand_truncated')
            default = int.from_bytes(code[offset:offset + 3], 'little', signed=True)
            count, offset = u30(code, offset + 3)
            if count > 512:
                raise OriginalABCError('input_switch_case_limit_exceeded')
            if offset + 3 * (count + 1) > len(code):
                raise OriginalABCError('input_operand_truncated')
            cases = [int.from_bytes(code[offset + i * 3:offset + i * 3 + 3], 'little', signed=True)
                     for i in range(count + 1)]
            offset += 3 * (count + 1)
            values = [default, count, *cases]
            switch_targets = [start + default, *(start + case for case in cases)]
        for fmt in formats.split(',') if formats and formats != 'switch' else ():
            if fmt == 'u30':
                value, offset = u30(code, offset)
            else:
                size = 3 if fmt == 's24' else 1
                if offset + size > len(code):
                    raise OriginalABCError('input_operand_truncated')
                value = int.from_bytes(code[offset:offset + size], 'little', signed=fmt != 'u8')
                offset += size
            values.append(value)
        row = {'offset': start, 'end': offset, 'opcode': hex(op), 'name': name, 'operands': values}
        if switch_targets is not None:
            row['default_target'], row['case_targets'] = switch_targets[0], switch_targets[1:]
        if formats == 's24':
            row['target'] = offset + values[0]
        rows.append(row)
    boundaries = {row['offset'] for row in rows}
    if any(row.get('target', row['offset']) not in boundaries or
           row.get('default_target', row['offset']) not in boundaries or
           any(target not in boundaries for target in row.get('case_targets', ()))
           for row in rows):
        raise OriginalABCError('input_branch_not_instruction_boundary')
    return rows


def read_input_instruction_symbols(view, body: dict) -> dict:
    """Annotate only current selected names; raw other multinames stay unknown.

    This uses the view's existing read/time budget. It never reads the entire
    pool, creates an interned string, or executes a method. A completed caller
    packet and uncached reread remain required after returning this value.
    """
    code = bytes.fromhex(body['code_hex'])
    if body['header']['code_length'] != len(code):
        raise OriginalABCError('input_body_length_mismatch')
    instructions = decode_input_instructions(code)
    names = sorted({row['operands'][0] for row in instructions if row['name'] in NAME_OPS})
    strings = sorted({row['operands'][0] for row in instructions if row['name'] == 'pushstring'})
    if len(names) + len(strings) > 128:
        raise OriginalABCError('input_symbol_limit_exceeded')

    def string(index):
        table, count, capacity = view.array(0x100, maximum=8192)
        if not 0 < index < count:
            raise OriginalABCError('input_string_index_invalid')
        slot = table + index * 8
        record = view.q(slot, view.abc + 0x100, table, count * 8)
        length, offset = view.record_u30(record, slot, 0)
        if length > 512:
            raise OriginalABCError('input_string_length_exceeded')
        raw = view.serialized(record, slot, offset, length) if length else b''
        value = raw.decode('utf-8', 'strict')
        if '\0' in value:
            raise OriginalABCError('input_string_embedded_null')
        return {'index': index, 'text': value, 'bytes_hex': raw.hex(),
                'record': hex(record), 'owner_slot': hex(slot), 'table_count': count,
                'table_capacity': capacity}

    multinames = {}
    for index in names:
        if index == 0:
            multinames[str(index)] = {'index': index, 'state': 'wildcard_index_zero',
                                     'semantic_lookup_verified': False}
            continue
        table, count, capacity = view.array(0x148, maximum=8192)
        if not 0 < index < count:
            raise OriginalABCError('input_multiname_index_invalid')
        raw = view.read(table + index * 16, 16, view.abc + 0x148, table, count * 16)
        ns, aux, name, kind = struct.unpack('<4I', raw)
        row = {'index': index, 'raw_hex': raw.hex(), 'kind': kind,
               'namespace_id': ns, 'auxiliary': aux, 'string_id': name,
               'state': 'raw_multiname_unknown', 'semantic_lookup_verified': False}
        if kind in (0, 2) and name:
            row.update(state='name_only', string=string(name))
            if kind == 0 and ns:
                row['original_namespace'] = view.namespace(ns, maximum_uri_bytes=512)
        multinames[str(index)] = row
    literals = {str(index): string(index) for index in strings}
    for row in instructions:
        if row['name'] in NAME_OPS:
            row['multiname'] = multinames[str(row['operands'][0])]
        elif row['name'] == 'pushstring':
            row['string'] = literals[str(row['operands'][0])]
    return {'schema': 1, 'instructions': instructions, 'multinames': multinames,
            'strings': literals, 'execution_verified': False, 'property_lookup_verified': False,
            'scope': 'original_bytecode_and_current_constant_names_only',
            'product_eligible': False, 'caller_uncached_recheck_required': True,
            'caller_packet_end_required': True}
