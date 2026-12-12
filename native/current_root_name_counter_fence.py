"""Private same-cold role partition for the plain current-menu fence."""
import struct
from types import MappingProxyType

from native.current_focus_literal_metadata import _collect_literals, _literal_word_index, number
from native.current_text_fence import current_text_exact_ranges
from native.module_watch import ModuleWatchReads


# Reviewed current build: 0x3d3d82 increments StringNode+0x18, 0x3d3e12
# decrements it and branches to release on zero. Keep zero, special/sentinel
# values, and all roles outside the verified SlotInfo names exact.
MAX_LATE_CHECKS = 16
COUNTER_OFFSET = 0x18
COUNTER_END = 0x1c


def current_counter(raw):
    if type(raw) is bytes and len(raw) == 40:
        value = struct.unpack_from('<I', raw, COUNTER_OFFSET)[0]
        if 0 < value <= 0x7fffffff:
            return value
    return None


def _same_cold_candidate(io, result):
    if type(io) is not ModuleWatchReads:
        return None
    start, end = result['packet_start'], result['packet_end']
    packet_id = io.module_packet_id
    if (type(start) is not dict or type(end) is not dict or
            type(packet_id) is not int or packet_id <= 0 or
            any(type(record.get('packet_id')) is not int or record['packet_id'] != packet_id
                for record in (start, end)) or
            start.get('pending') is not True or start.get('validated') is not False or
            end.get('identity_and_file_verified_at_end') is not True or
            end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3' or
            type(end.get('commands')) is not int or end['commands'] != io.count):
        return None
    candidate, = result['candidates']
    return candidate


def _compile_root_name_counters(io, result, requests, *, excluded):
    """Issue exact root method-name roles from the active probe's owned ledger."""
    try:
        candidate = _same_cold_candidate(io, result)
        if candidate is None:
            return MappingProxyType({})
        details = candidate['details']
        if details['menu_state'] not in ('supported_home', 'supported_help', 'supported_options',
                                        'supported_horizontal_back', 'supported_session_list',
                                        'supported_session_action', 'local_settings_focus',
                                        'local_settings_choice_list', 'local_settings_dialog'):
            return MappingProxyType({})
        root = candidate['root']
        route = details['input_route']
        methods = route['root_methods']
        catalog = methods['catalog']
        if (catalog['kind'] != 'as3_slot_catalog' or
                route['chain'] != candidate['chain'] or
                any(number(methods[key]) != number(root[key]) for key in ('as3', 'traits', 'display')) or
                number(catalog['instance']) != number(root['as3']) or
                number(catalog['traits']) != number(root['traits'])):
            return MappingProxyType({})
        known, value_strings, _ = _collect_literals(io, catalog, method_names_only=True)
    except (KeyError, TypeError, ValueError, OverflowError, struct.error):
        return MappingProxyType({})
    return _compile_owned_name_counters(io, requests, known, value_strings, excluded)


def _compile_hmenu_skin_name_counters(io, result, requests, *, excluded):
    """Classify the selected HMenu skin's owned notificationIcon slot name."""
    try:
        candidate = _same_cold_candidate(io, result)
        if candidate is None or candidate.get('root_class') != 'MainMenuApp':
            return MappingProxyType({})
        details = candidate['details']
        if (details['menu_state'] != 'supported_help' or
                details['named_and_content_focus_agree'] is not True):
            return MappingProxyType({})
        menu, artifacts = details['menu'], details['artifacts']
        if (menu['view_class'] != 'components.panels::HMenuPanel' or
                menu['chain'] != candidate['chain']):
            return MappingProxyType({})
        renderer, skins = artifacts['renderer-summary.json'], artifacts['skin-summary.json']
        index = menu['focused_index_zero_based']
        if (type(index) is not int or not 0 <= index < len(renderer['controls']) or
                index != renderer['focused_index_zero_based']):
            return MappingProxyType({})
        selected = renderer['controls'][index]
        if (selected['fields']['_isFocused']['value'] is not True or
                selected['as3'] != details['named_focus']['current_focus']['as3']):
            return MappingProxyType({})
        skin, = (row for row in skins['controls'] if row['as3'] == selected['as3']
                 and row['display'] == selected['display'] and row['_isFocused'] is True)
        skin_class = skin['skin_class']
        catalog = skins['catalogs'][skin['skin_traits']]
        if (skin_class['qualified_name'] != 'skins::HMenuGlowButtonSkin' or
                catalog['kind'] != 'as3_slot_catalog' or
                skin_class['traits'] != skin['skin_traits'] or
                catalog['traits'] != skin['skin_traits'] or catalog['instance'] != skin['skin']):
            return MappingProxyType({})
        slot, = (row for group in catalog['containers'] for row in group['slots']
                 if row['name'] == 'notificationIcon')
        if slot['storage_kind'] != 3:
            return MappingProxyType({})
        known, value_strings, _ = _collect_literals(io, {'catalog': catalog, 'skin_class': skin_class})
        node, owner_slot = number(slot['name_node']), number(slot['row_address'])
        key = (node, 40, owner_slot, node, 40)
        known = {key: known[key]}
    except (KeyError, IndexError, TypeError, ValueError, OverflowError, struct.error):
        return MappingProxyType({})
    return _compile_owned_name_counters(io, requests, known, value_strings, excluded)


def _compile_owned_name_counters(io, requests, known, value_strings, excluded):
    """Keep the original request program and reject any unclassified overlap."""
    nodes = sorted({key[0] for key in known})
    footprints = _literal_word_index(nodes, (((key[0], key[0]+key[1]), key) for key in io.saved))
    owner_hits = _literal_word_index(nodes, (((key[2], key[2]+8), key) for key in io.saved))
    protected = _literal_word_index(nodes, ((interval, True) for interval in current_text_exact_ranges(io)))
    program = {key: expected for kind, key, expected, _ in requests if kind == 'read'}
    roles = {}
    for node in nodes:
        aliases = footprints[node]
        if (not aliases or owner_hits[node] or protected[node] or
                any(key not in known or key in excluded or key in value_strings or
                    program.get(key) != io.saved[key] or current_counter(io.saved[key]) is None
                    for key in aliases)):
            continue
        if len({io.saved[key] for key in aliases}) != 1:
            continue
        name_uses = {proof[:2] for key in aliases for proof in known[key]}
        if len(name_uses) != 1:
            continue
        _, characters = next(iter(name_uses))
        if characters in excluded or program.get(characters) != io.saved[characters]:
            continue
        for key in aliases:
            roles[key] = node
    return MappingProxyType(roles)
