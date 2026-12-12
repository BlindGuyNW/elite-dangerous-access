"""Validate the current Options card's declared local action state."""
from dataclasses import dataclass

from native.current_enabled_contract import _EnabledReads, _collect
from native.current_options_local_enabled import _require_local_aliases
from native.current_object_methods import _number


def _require(condition, reason):
    if not condition:
        raise ValueError('current_hmenu_options_enabled_' + reason)


@dataclass(frozen=True)
class _SelectedEnabled:
    packet: int
    keys: tuple
    raw: bytes

    @property
    def enabled(self):
        return self.raw == b'\1'

    def recheck(self, io):
        _require(io.session.packet_id == self.packet
                 and all(io.read(*key) == self.raw for key in reversed(self.keys)),
                 'late_owned_value_changed')
        _require_local_aliases(io, self.keys[0][0], self.raw[0])


def read_selected_enabled(io, row, named, *, guard):
    """Resolve the declared getter against the newly selected receiver and owners."""
    session, packet = io.session, io.session.packet_id
    phase = io.phase

    def current():
        _require(type(packet) is int and packet > 0 and session is io.session
                 and session.packet_id == packet and io.phase == phase, 'packet_changed')

    guard()
    current()
    _require(all(named[key] == row[key] for key in ('as3', 'traits', 'display', 'class', 'instance_vtable_rva'))
             and named['class'] == 'components::HMenuGlowButton'
             and named['owner_slot'] != row['owner_slot'], 'selected_owner_disagrees')
    view = _EnabledReads(io.read, io.module_read, session.module_base, current=current)
    # The card reader repeats the whole structural ledger after the text reads.
    # This pass contributes the selected receiver's getter and slot dependencies.
    local = _collect(view, named, local_value=True)['local_enabled_evidence']
    field = local['current_field']
    address, owner_slot, owner = (_number(field[name]) for name in ('address', 'owner_slot', 'expected_owner'))
    offset = field['binding']['offset_or_index']
    _require(type(offset) is int and 0x90 <= offset < 4096
             and (address, owner_slot, owner, field['size'], field['span']) ==
                 (row['as3'] + offset, named['owner_slot'], row['as3'], 1, offset + 1),
             'declared_slot_disagrees')
    named_key = (address, 1, owner_slot, owner, offset + 1)
    vector_key = (address, 1, row['owner_slot'], owner, offset + 1)
    raw = view.dependencies.get(named_key)
    _require(type(raw) is bytes and raw in (b'\0', b'\1')
             and local['local_enabled'] is (raw == b'\1')
             and io.read(*vector_key) == raw, 'dual_owner_value_disagrees')
    current()
    guard()
    return _SelectedEnabled(packet, (named_key, vector_key), raw)
