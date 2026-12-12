"""Preserve the current named Home label's membership through sibling changes."""

from dataclasses import dataclass
import struct

from native.current_menu_probe import VT, number
from native.current_text_fence import _Ranges, current_text_exact_ranges


_CHILD_OFFSET = 0xd8
_DISPLAY_SPAN = 0xe8
_STRIDE = 16
_QWORD = struct.Struct('<Q')


def _overlaps(start, size, other_start, other_size):
    return start < other_start + other_size and other_start < start + size


@dataclass(frozen=True)
class _HomeLabelRelocation:
    key: tuple
    aliases: frozenset
    barriers: tuple
    protected: _Ranges

    def address(self, baseline, current):
        if type(current) is not bytes or len(baseline) != 16 or len(current) != 16 or baseline[8:] != current[8:]:
            return None
        address, = _QWORD.unpack_from(current)
        old, size = self.key[:2]
        if address == old:
            return address
        if not 0 < address < (1 << 47) - size or address & 7 or self.protected.overlaps(address, size):
            return None
        return address

    def rewrite(self, request, address):
        if request == self.key:
            _, size, header, _, span = request
            return address, size, header, address, span
        if request in self.aliases:
            at, size, slot, owner, span = request
            return at, size, address + (slot - self.key[0]), owner, span
        return request

    def text_overlap(self, request, address):
        at, size, slot, _, _ = request
        width = self.key[1]
        return _overlaps(address, width, at, size) or _overlaps(address, width, slot, 8)


@dataclass(frozen=True)
class _HomeLabelMembership:
    key: tuple
    header_key: tuple
    fixed_slots: tuple
    ancestry: frozenset
    relocation: _HomeLabelRelocation | None = None

    def matches(self, baseline, current):
        if (type(baseline) is not bytes or type(current) is not bytes
                or len(baseline) != self.key[1] or len(current) != self.key[1]):
            return False
        children = []
        for index, start in enumerate(range(0, len(current), _STRIDE)):
            child, = _QWORD.unpack_from(current, start)
            if not 0 < child < 1 << 47 or child & 7 or child in self.ancestry:
                return False
            if (index in self.fixed_slots and current[start:start+8] != baseline[start:start+8]
                    or current[start+8:start+_STRIDE] != baseline[start+8:start+_STRIDE]):
                return False
            children.append(child)
        return len(set(children)) == len(children)


def compile_home_label_membership(io, report, requests, text_refresh):
    """Only enroll the exact selected skin array used to prove named-text membership."""
    try:
        if text_refresh is None or len(text_refresh.fields) != 1:
            return None
        candidate, = report['candidates']
        details = candidate['details']
        if (candidate['root_class'] != 'MainMenuApp' or candidate['target_mask_and_gate_pass'] is not True
                or details['menu_state'] != 'supported_home' or details['named_and_content_focus_agree'] is not True):
            return None
        selected = details['menu']['focused_candidate']
        row = details['artifacts']['home-summary.json']['focused_candidate']
        label = row['label_source']
        skin, field = label['named_path']
        late = row['label_late_observation']['text_identity']
        path = tuple(map(number, label['display_path_to_root']))
        if (selected != row or details['named_focus']['current_focus']['as3'] != row['as3']
                or (skin['via'], field['via']) != ('_skin', 'labelField')
                or skin['instance'] != row['skin'] or field['instance'] != row['label_instance']
                or field['native_text_instance_verified'] is not True
                or skin['instance']['class']['qualified_name'] != 'skins::GlowingHomeButtonSkin'
                or label['source'] != 'current_named_text_field_pending_late_body_read'
                or late['display'] != field['instance']['display']
                or text_refresh.fields[0].document_key[2] != number(late['document_owner_slot'])
                or not path or path[0] != number(late['display'])
                or path[-1] != number(candidate['chain']['root'])
                or len(set(path)) != len(path)):
            return None
        display, control = number(skin['instance']['display']), number(row['display'])
        index = path.index(display)
        if not 1 < index < path.index(control):
            return None
        child = path[index - 1]
        header = display + _CHILD_OFFSET
        selected_headers = [(key, raw) for key, raw in io.saved.items()
                            if key[:2] == (header, 16) and key[3:] == (display, _DISPLAY_SPAN)]
        if len(selected_headers) != 1:
            return None
        (header_key, header_raw), = selected_headers
        array, count = struct.unpack('<2Q', header_raw)
        if not 1 < count <= 32 or not 0 < array < (1 << 47) - count * _STRIDE or array & 7:
            return None
        key = array, count * _STRIDE, header, array, count * _STRIDE
        raw = io.saved[key]
        if len(raw) != key[1]:
            return None
        fixed_slots = {i for i in range(count) if _QWORD.unpack_from(raw, i * _STRIDE)[0] == child}
        if len(fixed_slots) != 1:
            return None
        slot = array + next(iter(fixed_slots)) * _STRIDE
        child_vtable = (child, 8, slot, child, _DISPLAY_SPAN)
        child_parent = (child+0x38, 8, slot, child, _DISPLAY_SPAN)
        child_flags = (child+0x6a, 4, slot, child, _DISPLAY_SPAN)
        if (io.saved.get(child_vtable) != _QWORD.pack(io.session.module_base + VT['container'])
                or io.saved.get(child_parent) != _QWORD.pack(display)
                or not int.from_bytes(io.saved[child_flags][:2], 'little') & 0x4000
                or header_key[2] != child_parent[0]):
            return None
        exact = {request: i for i, (kind, request, _, _) in enumerate(requests) if kind == 'read'}
        known_aliases = frozenset((child_vtable, child_parent, child_flags))
        if not known_aliases | {key, header_key} <= exact.keys():
            return None
        aliases = set()
        for other in io.saved.keys() - {key}:
            if _overlaps(array, len(raw), *other[:2]):
                return None
            if _overlaps(array, len(raw), other[2], 8):
                delta = other[2] - array
                if not 0 <= delta < len(raw) or delta % _STRIDE:
                    return None
                fixed_slots.add(delta // _STRIDE)
                aliases.add(other)
        non_heap = current_text_exact_ranges(io)
        if any(_overlaps(array, len(raw), start, end-start) for start, end in non_heap):
            return None
        if len(fixed_slots) == count:
            return None
        relocation = None
        known_order = exact[header_key] < exact[key] < min(exact[alias] for alias in known_aliases)
        if aliases == known_aliases and known_order:
            # Include every observed data interval and every native owner slot,
            # including the old array, so distinct cannot mean partial overlap.
            protected = [*non_heap, (io.session.module_base, io.session.module_base + io.session.module_size)]
            for at, size, owner_slot, owner, span in io.saved:
                protected.extend(((at, at + size), (owner_slot, owner_slot + 8), (owner, owner + span)))
            relocation = _HomeLabelRelocation(key, known_aliases, (exact[header_key], exact[key]), _Ranges(protected))
        role = _HomeLabelMembership(key, header_key, tuple(sorted(fixed_slots)), frozenset(path) - {child}, relocation)
        if role.matches(raw, raw):
            return role
    except (KeyError, ValueError, AttributeError, TypeError, IndexError, struct.error):
        return None
    return None
