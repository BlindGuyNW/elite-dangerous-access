"""Current dropdown skin method bodies for research, never VM execution.

The caller supplies metadata just read from its current Display object in the
same native packet. Names come from a closed live observation, not guessed IDs.
All packet/owner/end checks remain the caller's responsibility.
"""
from native.abc_original_body import BUILD_ID, OriginalABC, OriginalABCError
from native.abc_input_instructions import read_input_instruction_symbols

NAMES = ('toggleDropDown', 'showDropDown', 'isDropDownShowing', 'hideDropDown')
NAMESPACE = 'core.skins:AbstractComboBoxSkin'
DECLARING_CLASS = 'core.skins::AbstractComboBoxSkin'


def read_dropdown_original_abc(read, *, build_id, module_base, metadata):
    if (build_id != BUILD_ID or metadata.get('build_id') != build_id or
            metadata.get('kind') != 'current_display_object_method_metadata' or
            metadata.get('source') != 'native_research' or
            metadata.get('class', {}).get('qualified_name') != 'frontend.skins::OptionComboBoxSkin' or
            metadata.get('full_slot_ancestry_verified') is not True or
            metadata.get('display_bridge_roundtrip_verified') is not True):
        raise ValueError('dropdown_abc_current_skin_metadata_required')
    selected = []
    for name in NAMES:
        rows = [row for row in metadata.get('methods', [])
                if row.get('qname', {}).get('name') == name and
                row['qname'].get('namespace_kind_low4') == 1 and
                row['qname'].get('namespace_uri') == NAMESPACE]
        if len(rows) != 1:
            raise ValueError('dropdown_abc_exact_private_name_not_unique:' + name)
        row = rows[0]
        declaration = row.get('declaration', {})
        if (row.get('state') != 'current_abc_method_id_metadata' or
                row.get('declaring_relationship_verified') is not True or
                row.get('binding', {}).get('storage_kind') != 11 or
                declaration.get('class', {}).get('qualified_name') != DECLARING_CLASS or
                type(row.get('method_id')) is not int or row['method_id'] < 0):
            raise ValueError('dropdown_abc_current_declaring_method_required:' + name)
        selected.append(row)
    views, result = {}, []
    for row in selected:
        declaration = row['declaration']
        key = tuple(int(declaration[field], 0) for field in ('abc_file', 'abc_file_owner_slot'))
        if key not in views:
            views[key] = OriginalABC(read, build_id=build_id, module_base=module_base,
                abc_file=key[0], file_owner_slot=key[1], max_reads=1500, max_seconds=3)
        view = views[key]
        body = view.method(row['method_id'], max_code_bytes=4096)
        try:
            symbols = read_input_instruction_symbols(view, body)
            state = 'original_instructions_and_current_names'
        except OriginalABCError as error:
            if not str(error).startswith(('input_opcode_unsupported:',
                    'input_instruction_limit_exceeded', 'input_symbol_limit_exceeded')):
                raise
            state = 'original_body_only_symbols_unsupported'
            symbols = {'state': 'unsupported', 'reason': str(error),
                       'execution_verified': False, 'property_lookup_verified': False}
        result.append({'qname': row['qname'], 'metadata_index': row['metadata_index'],
            'method_id': row['method_id'], 'declaration': declaration,
            'state': state, 'original_body': body, 'instruction_symbols': symbols,
            'executed': False, 'expanded_semantics_verified': False})
    return {'kind': 'current_dropdown_original_abc_research', 'methods': result,
            'original_files': [view.evidence() for view in views.values()],
            'caller_uncached_recheck_required': True, 'caller_packet_end_required': True,
            'caller_current_owner_recheck_required': True, 'caller_coordinator_recheck_required': True,
            'product_eligible': False, 'expanded': None, 'expanded_semantics_verified': False}
