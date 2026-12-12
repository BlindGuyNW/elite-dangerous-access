"""Current registered UI manager -> Button Resource -> Movie/root diagnostics.

The upstream scheduler component must be read in the same packet. No Activity
address, fake wrapper, invented owner, input, or VM execution is used here.
"""
from __future__ import annotations

import struct

from native.current_menu_probe import BUILD_ID, MenuPacket, number
from native.ui_button_ownership import (read_ui_button_ownership, BUTTON_GROUP_VTABLE_RVA,
                                       MANAGER_VTABLE_RVA, COMPONENT_VTABLE_RVAS)
from native.ui_input_receiver_probe import InputReceiverPacket, ROOT_CLASSES


COCKPIT_ONLY_REGISTRATION = 'registered_cockpit_roots_without_menu'
_COCKPIT_ROOTS = frozenset({'ChatWindowApp', 'Elite4CockpitServicesPanelApp'})


def cockpit_registration_only(result):
    """Recognize the observed cockpit registrations without inferring UI activity."""
    candidates = result.get('candidates')
    count = result.get('candidate_count')
    if (result.get('kind') != 'addressless_registered_ui_research'
            or result.get('build_id') != BUILD_ID or result.get('complete') is not True
            or result.get('product_eligible') is not False or type(candidates) is not list
            or type(count) is not int or not 1 <= count == len(candidates) <= len(_COCKPIT_ROOTS)):
        return False
    classes = set()
    for candidate in candidates:
        if type(candidate) is not dict:
            return False
        root_class = candidate.get('root_class')
        chain = candidate.get('chain')
        if (type(root_class) is not str or root_class not in _COCKPIT_ROOTS
                or root_class in classes or 'details' in candidate
                or candidate.get('state') != 'unsupported_root_class'
                or candidate.get('target_mask_and_gate_pass') is not True
                or candidate.get('product_eligible') is not False or type(chain) is not dict
                or chain.get('source_scope') != 'registered_ui_button_group_resource'
                or chain.get('product_eligible') is not False):
            return False
        classes.add(root_class)
    return True


def pointer(value, label):
    if type(value) is not int or not 0 < value < 1 << 47 or value & 7:
        raise ValueError('registered_ui_invalid_' + label)
    return value


def read_registered_buttons(io, module_base, component):
    """Return the complete one-manager group, without selecting its first row."""
    manager = pointer(number(component['manager']), 'manager')
    slot = pointer(number(component['manager_owner_slot']), 'manager_slot')
    expected_component = pointer(number(component['component']), 'component')
    if struct.unpack('<Q', io.read(manager, 8, slot, manager, 0x798))[0] != module_base + MANAGER_VTABLE_RVA:
        raise ValueError('registered_ui_manager_type_mismatch')
    if (struct.unpack('<Q', io.read(manager + 0x760, 8, slot, manager, 0x798))[0] != expected_component or
            struct.unpack('<Q', io.read(manager + 0x790, 8, slot, manager, 0x798))[0] != expected_component + 0x58):
        raise ValueError('registered_ui_manager_component_mismatch')
    for offset, vtable in COMPONENT_VTABLE_RVAS:
        if struct.unpack('<Q', io.read(expected_component + offset, 8, manager + 0x760,
                                      expected_component, 0x158))[0] != module_base + vtable:
            raise ValueError('registered_ui_component_type_mismatch')
    if struct.unpack('<Q', io.read(expected_component + 0x150, 8, manager + 0x760,
                                  expected_component, 0x158))[0] != manager:
        raise ValueError('registered_ui_component_manager_backlink_mismatch')
    group = manager + 0x5b0
    raw = io.read(group, 0x60, slot, manager, 0x798)
    if struct.unpack_from('<5Q', raw) != (module_base + BUTTON_GROUP_VTABLE_RVA, 1, 2, 4, 8):
        raise ValueError('registered_ui_button_group_type_or_masks_mismatch')
    sentinel = group + 0x28
    first, last = struct.unpack_from('<2Q', raw, 0x28)
    if first == sentinel:
        if last != sentinel or struct.unpack_from('<I', raw, 0x3c)[0] != 0:
            raise ValueError('registered_ui_empty_group_inconsistent')
        return {'state': 'empty_button_group', 'component': hex(expected_component),
                'manager': hex(manager), 'group_raw_hex': raw.hex(), 'resources': [],
                'settled': raw[0x38] == 0, 'product_eligible': False}
    pointer(first, 'first_button_node')
    node = io.read(first, 24, sentinel, first, 24)
    if struct.unpack_from('<Q', node, 8)[0] != sentinel:
        raise ValueError('registered_ui_first_node_previous_mismatch')
    resource = pointer(struct.unpack_from('<Q', node, 16)[0], 'first_resource')
    ownership = read_ui_button_ownership(io.read, build_id=BUILD_ID, module_base=module_base,
        resource=resource, owner_slot=first + 16, deadline=io.started + io.limits.max_seconds)
    if (number(ownership['manager']) != manager or number(ownership['component']) != expected_component or
            ownership['group']['raw_hex'] != raw.hex()):
        raise ValueError('registered_ui_button_manager_or_group_disagrees')
    return {'state': 'current_button_group', 'component': hex(expected_component),
            'manager': hex(manager), 'ownership': ownership, 'resources': ownership['resources'],
            'settled': ownership['group']['settled'], 'product_eligible': False}


class RegisteredResourceChain(MenuPacket):
    def chain(self, resource, resource_slot, manager):
        for value, label in ((resource, 'resource'), (resource_slot, 'resource_slot'), (manager, 'manager')):
            pointer(value, label)
        self.typed(resource, resource_slot, 0x3b0, 'resource')
        if self.pointer(resource, 0x100, resource_slot, 0x3b0) != manager:
            raise ValueError('registered_ui_resource_manager_mismatch')
        holder = self.pointer(resource, 0x3a8, resource_slot, 0x3b0)
        self.typed(holder, resource + 0x3a8, 0x20, 'holder')
        movie = self.pointer(holder, 0x18, resource + 0x3a8, 0x20)
        self.typed(movie, holder + 0x18, 0x20, 'movie')
        script_root = self.pointer(movie, 0x18, holder + 0x18, 0x20)
        self.typed(script_root, movie + 0x18, 0x1a0, 'script_root')
        if self.pointer(script_root, 0x10, movie + 0x18, 0x1a0) != movie:
            raise ValueError('registered_ui_script_movie_backlink_mismatch')
        stage = self.pointer(script_root, 0x198, movie + 0x18, 0x1a0)
        if struct.unpack('<Q', self.io.read(stage, 8, script_root + 0x198, stage, 0x118))[0] != self.base + 0x04ea1938:
            raise ValueError('registered_ui_stage_type_unknown')
        root = self.pointer(stage, 0x110, script_root + 0x198, 0x118)
        self.typed(root, stage + 0x110, 0xe8, 'container')
        if self.pointer(root, 0x38, stage + 0x110, 0xe8) != stage:
            raise ValueError('registered_ui_root_stage_backlink_mismatch')
        return {'resource': hex(resource), 'resource_owner_slot': hex(resource_slot),
            'manager': hex(manager), 'holder': hex(holder), 'movie': hex(movie),
            'script_root': hex(script_root), 'stage': hex(stage), 'root': hex(root),
            'root_owner_slot': hex(stage + 0x110), 'source_scope': 'registered_ui_button_group_resource',
            'activity_manager_ownership': 'not_observed', 'active_view_verified': False,
            'input_delivery_verified': False, 'object_lifetime': 'unproven', 'product_eligible': False}


class RegisteredInputPacket(InputReceiverPacket):
    def __init__(self, io, base, seed, root_class, **kwargs):
        kinds = [kind for kind, name in ROOT_CLASSES.items() if name == root_class]
        if len(kinds) != 1:
            raise ValueError('registered_ui_root_class_unsupported')
        super().__init__(io, base, kinds[0], **kwargs)
        self.seed = {key: pointer(number(seed[key]), key)
                     for key in ('resource', 'resource_owner_slot', 'manager')}
        self.registered_chain = RegisteredResourceChain(io, base, [])

    def chain(self, owner=None):
        if owner is not None:
            raise ValueError('registered_ui_does_not_accept_activity_address')
        return self.registered_chain.chain(self.seed['resource'], self.seed['resource_owner_slot'], self.seed['manager'])

    def resource_owner_slot(self, owner, chain):
        return number(chain['resource_owner_slot'])
