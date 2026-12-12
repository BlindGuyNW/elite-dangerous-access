"""Invented owned memory plus pinned small disk/closed-code fixtures; no process."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from native.as3_catalog import BUILD_ID
from native.input_route_gate import (read_input_route_gate, GateReads, _input_cfg,
    DISPATCH_DESCRIPTOR, DISPATCH_THUNK, DISPATCH_TYPE, DISPATCH_NAME,
    DISPATCH_SLOT, DISPATCH_TARGET, CODE_GATES)
from native.test_focus_input_scope import ScopeMemory221
from native.ui_input_callback_registry import (read_input_callback_registry, handle_hash,
    RESOURCE_VTABLE, INTERFACE_VTABLE, REGISTRY_VTABLE)
from native.ui_input_bound_receiver import read_bound_callback_target

# Pinned 398-byte original method/current symbol labels and 1599 native code
# bytes from the owning build's existing static dossiers. No captured addresses,
# object values or runtime identity are used by the synthetic memory fixture.
BUNDLE = (
'c-oy<*=`$07X1~WpC$ky)V}yJaT55!aS$k&2SX5Ql@!pVAyQ5TgZ%rPTUFg`N=)F10GhSj_1vW{{ojfGp-f<&O>ZXUoYzSx=Cs9H'
'mZTZJqf-K3to<qPV)lwjQEQ{eon$JznB2@S9Yi>bm0~Kns2HbjuRyDCCtVD2$g^5#<&0#x=;}jY*ttwn!Rwh+p0irHPGz}`T_>y2'
'3>|dV^g4EuOtPhMkww_X;SJ+eCg!c-Hu2(_uO@NEi91EBm@Q7nAWNyWM5c>NDhS#+DP(~J7C}8c6VMN@)L3yP`C^Bml}t)AU6Y(P'
'gt4~y4C6-aE%>?98hCSU$a90c=&|A@)!_$8vtGN7er=dm3Q4S<Ri~opbVOwm{LYMGley-ZCm)$A4oAA;4^gltfwB@MxRaNQmYACj'
'Do0?UY%qm5q6SAh*U?IuBU#=(hb1`87Cz-{8<IUMa;^w<RzR#cE2<&gU3P}-<U{GQX%7e-Gq0i)UPP(!_BctOnr(;^c0nXfJ7YW}'
'iP4_Rf|tf3mC4K3G9$?h#j!eMdR;p$EZ1E!&IUhtbcHnOTC{7+K1e|*5tSrkKw8MojkK0kHos$LJ<nimG|MUYkX?#%S1YX4Ld=?h'
'Q9?yPGk1&Tm<r(!TYZcznkrEYRaQ*QG|C7^wc*@cvx&iH)qN&vV^7p`#3?GOgywCN0#I56CDRm7Z+k{L081IwqwK5FQYKI9X!}|0'
'{I1u7Bm2d`qvYmO%O7o;L_NM$t`;|p!}Az|n(fe5jV!B!j<-DXB0G4~<a*(Nde5e6U*(Z|9rHT!h|lqD^=?aA^r~#^92w*eZh1|!'
'^^uuo6Zzb1>o%n_dsM4t!bu0;fp;mV3R82&fGQcPA_+gbG;fhysrA!QS97-zu1oG1_u3<@4Sev@r6r##byx3~?y78@QA6ex6A9%@'
'HF6oJIB;^jBhzszA<4OV{a4BHLypdCImw*l<O?;6JQJ5|He13~q)O}+{b07wBkdXwWNO$p%S(7?O3OzMyyb`n5bbq~@^O@(c+_OC'
'Dl{e25Y>S&*L1=%WhiTvpMi<Ny0$;pd=OuSg&0_5+r95tDAsp9_jqkO>3tBL7d&_sYE8an04Pd?z=(&$1y44}O7Ug^G(>@ONYz#R'
'!-%`Jb(JUa&mxXOS;<NHB<E7Z=coH`I)9qwnT(9qT^@F3)a9wCpdKq8$b5Q5A;$t)3B8CfAsJhj(g=z|BZ(?dL}3*#e2J{5(?;v&'
'&agx$j_7D%UdMu`bu17DPO(7TC_Bx_BiNXj&?{~I291<n1k}K(cdUAH@4LMx7a{ZL$rt->7TJGI->oI^zwUn?xi|N}OYa_P(sq3;'
'NcQ^OLn5<F?_QT~S(kpPhqqp!|0*+T?**o&-U~#WbHcWMtYV*H>4o!{hXC^Em7?_n&*teV(HkYJL$|P)g6R$At2fkPoHLmPN7cv`'
'`R(j77n26rCm@<{N{c9BjmKEgRLEMyUeHNhTE37jC3R|A1ZjbO-sd9tDk;M_P(kF+t36YOb%YUH*=imWVv8x>5RbQGnIbVe>WG&F'
'-x%ZCz90q~rlK#;bE-ke<~fz7Q-<l(wE0xy({d(2DnKt|ro*HP3|p>A+4RO5@WE6VGv<@_O4DgUzDjQqH+aL5*c3r@?wK3%D?S<a'
'6tbvS6x9c8d)$3~KEkk!?v2NfK{ChB26_lJzAc?GTDi8OpA<ebV^D1tiDy7<Lga}{-jv~Pb!w;+*hVjaYfXjBZhPR&1y_To?K5#1'
'AuzB7(#^-%X26TW)%XEmjY04O7f?=|!mt>b#3@H_!Q0g6Su%_$0}sk%O$9_=G^vgYIZJi))F9c0Ul^}BuObC6Oy+@!l)2CWT0*B5'
'%)_QIxIL^!(mDZ`+S4Zz?NlWx3_n~tB7Y}!&~ic`VCd$&OJ8_`FbmDeS3$mVH)9vd3cD7;=Ba{yGi+6=7CU1<H1!0sfD(=GC6Zh('
'((6gOFf?X^dN~&czbJ6?(mLkP`GxIt=)a&s>*QI&F0BIXQNNvAGNW@fyy6a?(+asnYs^>#Cwv-qucO?lQRnsyr|wDamZ*w(#QtB1'
'8PcUJ%48QlmBaMr<43)j-u<vo&xh}~<x|-mrw!XoY5!ENE1hC{yZPug)7!_x=WY1Uhxl7bov3cZ;o&;>^G;{^W_rK>@>qV{?qk><'
'7GeDw4`bKd&ife*+)N}S9Mi-4TwwW*iusrFxrAeRI$73hypu^B?stvw+j9T7TZ@o<x%+;X*Eh-x;qS}wVV^IGR!VNBZ=a9HS;Ut!'
'cnWO?K3@9GbXRsEZVQCTS&vr&=Z|YI4rkX`-o>Wk?f&=O4e_7dtL6SD!1g|TKD$Ni?mq1gkey)5nLjHkxOz8S=(pcJgx&oMI}zch'
'awx}lFKk^PLvz?nEm7WwUASL|W0ff0!r}NF;YX8n^YFBPzJF+ZP<s|0%;1~pz8rrT?DM%)Qc)j29K$Y^^9y+Vr98#`q1-%$^GhQv'
'!u9LT&4-`X$6hYScW*!Z`^BAG?tcAwbwmHBw3&`CR48=JQ?8!UVcc>Jp2x%6Qp5B1`14askg`rYB|Y2hp10f8Kj!v!GaZgkkGuO;'
'kHBOiQpaKU)tjrf@l4P8+QGk`Q@-WKzrHyUnsdUd$HNsYZi#t)_3nPRCr#JW?d_lc10ugo6a'
)
PINNED = json.loads(zlib.decompress(base64.b85decode(BUNDLE)))


class RouteMemory(ScopeMemory221):
    def alloc(self, size):
        # The native registry reader rejects the Windows low-address guard range.
        # All fixture owners, including the inherited domain fixture, use heap-like
        # addresses; this changes no production pointer validation.
        if self.next < 0x10000:
            self.next = 0x10000
        return super().alloc(size)

    def __init__(self):
        super().__init__()
        self.data.extend(bytes(0x80000))
        old_names, self.names = self.names, self.alloc(128 * 8)
        self.data[self.names:self.names + 32 * 8] = self.data[old_names:old_names + 32 * 8]
        self.pack(self.file + 0x58, '<3Q', self.names, 128, 128)
        old_ns, self.original_namespaces = self.original_namespaces, self.alloc(700 * 24)
        self.data[self.original_namespaces:self.original_namespaces + 573 * 24] = self.data[old_ns:old_ns + 573 * 24]
        self.pack(self.abc + 0x118, '<3Q', self.original_namespaces, 700, 700)
        self.input_ns_ids = {(kind, uri): nsid for nsid, (kind, uri, _) in self.namespace_rows.items()}
        for uri in ('flash.display', 'core', 'core.input', 'core.events'):
            nsid = 600 + len(self.input_ns_ids)
            pointer = self.namespace(self.text(uri, nsid))
            self.input_ns_ids[(0, uri)] = nsid
            self.namespace_rows[nsid] = (0, uri, pointer)
        self.nsmap = self.alloc(16 + 40 * 1024)
        self.pack(self.nsmap, '<2Q', len(self.namespace_rows), 1023)
        self.pack(self.file + 0x38, '<Q', self.nsmap)
        for i in range(1024): self.pack(self.nsmap + 16 + 40 * i, '<q', -2)
        homes = set()
        for nsid, (kind, uri, pointer) in self.namespace_rows.items():
            text = uri.encode(); a = self.record_next; self.record_next += max(len(text), 1)
            self.data[a:a + len(text)] = text
            self.pack(self.original_namespaces + 24 * nsid, '<II2Q', kind, 0, a, len(text))
            h = 0x1505
            for b in reversed(struct.pack('<Qq', nsid, -1)): h = (h * 0x1003f + b) & ((1 << 64) - 1)
            home = h & 1023
            if home in homes: raise AssertionError('fixture namespace collision')
            homes.add(home); self.entry(self.nsmap, home, -1, home, nsid, (1 << 64) - 1, pointer)
        shared_nodes = {'FocusManager': self.name, 'instance': self.instance_name,
            'bubbleInputThroughFocusChain': struct.unpack_from('<Q', self.data, self.current_rows + 320)[0]}
        self.input_nodes = {}
        for sid, (index, name, ns_kind, uri, kind) in enumerate(PINNED['names'], 40):
            if kind != 0:
                self.pack(self.pool + index * 16, '<4I', 0, 0xffffffff, 0, kind)
                continue
            nsid = self.input_ns_ids[(ns_kind, uri)]
            node = shared_nodes.get(name) or self.nodes_by_name.get(name) or self.text(name, sid)
            self.input_nodes[name] = node
            self.pack(self.pool + index * 16, '<4I', nsid, 0xffffffff, sid, 0)
            self.install_string(sid, name); self.pack(self.names + sid * 8, '<Q', node)
        for sid, value in PINNED['strings']: self.install_string(sid, value)
        old_bodies, old_runtime, old_map = self.bodies, self.runtime, self.mapping
        self.bodies, self.runtime, self.mapping = self.alloc(32), self.alloc(320), self.alloc(21 * 4)
        self.data[self.bodies:self.bodies + 24] = self.data[old_bodies:old_bodies + 24]
        self.data[self.runtime:self.runtime + 240] = self.data[old_runtime:old_runtime + 240]
        for i in range(21): self.pack(self.mapping + i * 4, '<I', 0xffffffff)
        self.data[self.mapping:self.mapping + 18 * 4] = self.data[old_map:old_map + 18 * 4]
        self.pack(self.abc + 0x90, '<3Q', self.bodies, 4, 4)
        self.pack(self.abc + 0xa8, '<2Q', self.mapping, 21)
        self.pack(self.file + 0x130, '<3Q', self.runtime, 4, 4)
        self.pack(self.mapping + 20 * 4, '<I', 3)
        self.install_scope_body(3, 20, bytes.fromhex(PINNED['input']), 5, 10)
        self.input_s, self.input_t, self.native_parent = self.alloc(4096), self.alloc(0xf0), self.alloc(0x94)
        self.pack(self.input_s, '<Q', self.base + 0x04e0a3d0)
        self.pack(self.input_s + 0x28, '<Q', self.input_t)
        self.pack(self.input_s + 0x40, '<Q', self.alloc(0x200))
        self.pack(self.input_s + 0x80, '<B', 1)
        self.pack(self.input_t, '<Q', self.base + 0x04dfc0b0)
        self.pack(self.native_parent, '<Q', self.base + 0x04e0a4a0)
        self.pack(self.input_t + 0xb0, '<Q', self.native_parent)
        input_ns = self.namespace_rows[self.input_ns_ids[(0, 'core.input')]][2]
        self.pack(self.input_t + 0xd8, '<3Q', input_ns, self.text('InputManager', 77), self.global_object)
        self.pack(self.input_t + 0x90, '<I', 0x11)
        self.input_rows, self.parent_rows = self.alloc(3 * 64), self.alloc(2 * 64)
        self.pack(self.input_t + 0x28, '<4Q', 1, self.native_parent + 0x28, self.input_rows, 2)
        self.pack(self.native_parent + 0x28, '<4Q', 0, 0, self.parent_rows, 1)
        self.make_row(self.input_rows, self.input_nodes['_enabled'], self.protected_ns, 5, 0x80, self.file)
        self.make_row(self.input_rows + 64, self.text('onInputButton', 78), self.public_ns, 11, 22, self.file)
        self.make_row(self.parent_rows, self.input_nodes['dispatchEvent'], self.public_ns, 11, 4)
        self.input_table, self.input_values = self.alloc(24), self.alloc(24 * 32)
        self.pack(self.input_t + 0xb8, '<Q', self.input_table)
        self.pack(self.input_table, '<3Q', self.input_t, self.input_values, 24)
        self.pack(self.input_values + 22 * 32, '<I', 6)
        self.pack(self.input_values + 22 * 32 + 16, '<IIQ', 20, 0xffffffff, self.input_t)
        self.pack(self.input_values + 4 * 32, '<I', 5)
        self.pack(self.input_values + 4 * 32 + 16, '<Q', self.base + DISPATCH_DESCRIPTOR)
        self.resource_slot, self.resource, self.registry, self.buckets = self.alloc(8), self.alloc(0x800), self.alloc(0x98), self.alloc(17 * 8)
        self.pack(self.resource_slot, '<Q', self.resource)
        self.pack(self.resource, '<Q', self.base + RESOURCE_VTABLE)
        self.pack(self.resource + 0x4e0, '<Q', self.base + INTERFACE_VTABLE)
        self.pack(self.resource + 0x5c0, '<Q', self.resource)
        self.pack(self.resource + 0x600, '<Q', self.registry)
        self.pack(self.resource + 0x648, '<2H', 19825, 19824)
        self.pack(self.registry, '<Q', self.base + REGISTRY_VTABLE)
        self.pack(self.registry + 0x10, '<Q', self.resource + 0x4e0)
        self.pack(self.registry + 0x30, '<2Q', self.buckets, 17)
        self.pack(self.registry + 0x48, '<Q', 2); self.pack(self.registry + 0x58, '<B', 1)
        for i in range(17): self.pack(self.buckets + 8 * i, '<Q', self.buckets + 8 * i)
        self.entries = []
        for handle in (19825, 19824):
            entry = self.alloc(32); self.entries.append(entry)
            bucket = self.buckets + 8 * (handle_hash(handle) % 17)
            previous = struct.unpack_from('<Q', self.data, bucket)[0]
            self.pack(bucket, '<Q', entry); self.pack(entry, '<QH', previous, handle)
            self.pack(entry + 16, '<2Q', entry + 16, entry + 16)
        self.cb = self.alloc(64); self.cb_slot = self.entries[0] + 16
        self.pack(self.cb_slot, '<2Q', self.cb, self.cb)
        self.pack(self.cb, '<2Q', self.cb_slot, self.cb_slot)
        self.pack(self.cb + 0x28, '<I', 0x4b)
        self.pack(self.cb + 0x30, '<2Q', self.input_s | 2, 22)
        self.modules = {rva: bytes.fromhex(PINNED[hex(rva)]) for rva, _, _ in CODE_GATES}
        self.modules[DISPATCH_DESCRIPTOR] = struct.pack('<6Q', self.base + DISPATCH_THUNK,
            self.base + DISPATCH_TYPE, self.base + DISPATCH_NAME, 0, 0x240, 0)
        self.modules[DISPATCH_NAME] = b'dispatchEvent\0'
        self.modules[DISPATCH_SLOT] = struct.pack('<QiI', self.base + DISPATCH_TARGET, 0, 0)
        self.phase = 'input_route_gate'

    def object_fields(self, address, vtable, fields):
        if struct.unpack_from('<Q', self.data, address)[0] != self.base + vtable:
            raise ValueError('fixture_object_vtable')
        return {(offset, size): bytes(self.data[address + offset:address + offset + size]) for offset, size in fields}

    def module_read(self, rva, size):
        raw = self.modules[rva]
        if len(raw) != size: raise ValueError('fixture_module_size')
        return raw

    def prepare(self):
        registry = read_input_callback_registry(self.read, build_id=BUILD_ID, module_base=self.base,
            resource=self.resource, owner_slot=self.resource_slot)
        for callback in registry['methods']['OnInputButton']['callbacks']:
            callback['target'] = read_bound_callback_target(self.read, self.object_fields,
                build_id=BUILD_ID, module_base=self.base, callback=callback,
                include_original_abc=True, include_symbols=True)
        route = {'chain': {'resource': hex(self.resource), 'resource_owner_slot': hex(self.resource_slot)},
                 'callback_registry': registry}
        return route, self.inspect()

    def gate(self, prepared=None, **kwargs):
        route, scope = prepared or self.prepare()
        return read_input_route_gate(self, build_id=BUILD_ID, module_base=self.base,
            input_route=route, focus_scope=scope, **kwargs)


class RouteGateTests(unittest.TestCase):
    def test_default_prevention_branch_does_not_require_current_name_cache(self):
        m = RouteMemory()
        sid = next(sid for sid, (_, name, *_rest) in enumerate(PINNED['names'], 40)
                   if name == 'isDefaultPrevented')
        m.pack(m.names + sid * 8, '<Q', 0)
        result = m.gate()
        self.assertTrue(result['current_conditional_route_qualified'])
        self.assertIn('isDefaultPrevented', result['original_cfg']['symbols'])
        self.assertNotIn('isDefaultPrevented', result['current_qnames'])
        self.assertTrue(result['default_prevention_branch_verified'])
        self.assertFalse(result['is_default_prevented_dispatch_implementation_verified'])
        self.assertIsNone(result['default_prevented_value'])

    def test_current_owned_route_qnames_native_slot_and_scope_are_read(self):
        m = RouteMemory(); r = m.gate()
        self.assertTrue(r['current_conditional_route_qualified'])
        self.assertTrue(r['enabled']['value'])
        self.assertTrue(r['native_dispatch']['native_non_display_self_route_selected'])
        self.assertTrue(r['same_current_focus_manager_and_bubble_verified'])
        self.assertTrue(r['current_self_listener_and_delegate_absent'])
        self.assertIsNone(r['default_prevented_value'])
        for key in ('no_default_prevention_verified', 'actual_event_delivery_verified',
                'global_focus_verified', 'modal_order_verified', 'product_eligible', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(r[key], False)
        self.assertTrue(r['pending']); self.assertTrue(r['caller_native_end_required'])
        json.dumps(r)

    def test_narrow_receiver_type_keeps_current_scope_and_route(self):
        memory = RouteMemory()
        prepared = memory.prepare()
        original = memory.gate(prepared)
        current = memory.gate(prepared, _receiver_type_fields_only=True)
        self.assertTrue(current['current_conditional_route_qualified'])
        self.assertIn('traits_vptr_hex', current['current_receiver']['native_base_proof'])
        self.assertIn('receiver_traits_hex', current['current_receiver'])
        self.assertEqual(current['current_scope_fields'], original['current_scope_fields'])
        self.assertEqual(current['current_qnames'], original['current_qnames'])

    def test_narrow_focus_traits_keep_owner_and_rechecks_in_all_routes(self):
        memory = RouteMemory()
        route, _ = memory.prepare()
        traits = memory.it
        descriptor, = struct.unpack_from('<Q', memory.data, memory.cls + 0x28)
        wide = (traits, 240, descriptor + 0xd8, traits, 240)
        fields = (traits + 0xd8, 24, *wide[2:])
        vtable = (traits, 8, *wide[2:])
        mode = {'_focus_type_fields_only': True}
        with patch.object(memory, 'read', wraps=memory.read) as read:
            named = memory.current(**mode)
            named_reads = [call.args for call in read.call_args_list]
            read.reset_mock()
            scope = memory.inspect(prior=named, **mode)
            scope_reads = [call.args for call in read.call_args_list]
            read.reset_mock()
            gate = memory.gate((route, scope), **mode)
            gate_reads = [call.args for call in read.call_args_list]
        for calls in (named_reads, scope_reads, gate_reads):
            self.assertNotIn(wide, calls)
            self.assertGreaterEqual(calls.count(fields), 2)
            self.assertGreaterEqual(calls.count(vtable), 2)
        original = memory.current()['focus_manager_static']['domain']['class_anchors'].copy()
        narrowed = named['focus_manager_static']['domain']['class_anchors'].copy()
        raw = bytes.fromhex(original.pop('instance_traits_raw_hex'))
        self.assertEqual(len(raw), 240)
        self.assertEqual(narrowed.pop('instance_traits_qname_and_link_read'),
                         {'request': list(fields), 'raw_hex': raw[0xd8:].hex()})
        original_link = original['linked_object'].copy()
        narrowed_link = narrowed['linked_object'].copy()
        link = int(original_link['address'], 0)
        link_key = (link, 8, traits + 0xe8, link, 0x30)
        for calls in (named_reads, scope_reads, gate_reads):
            self.assertGreaterEqual(calls.count(link_key), 2)
            self.assertNotIn((link, 0x30, traits + 0xe8, link, 0x30), calls)
        expected_vtable = original_link.pop('raw_hex')[:16]
        self.assertEqual(narrowed_link.pop('vtable_read'),
                         {'request': list(link_key), 'raw_hex': expected_vtable})
        original['linked_object'] = original_link
        narrowed['linked_object'] = narrowed_link
        self.assertEqual(narrowed, original)

    def test_disabled_delegate_storage_and_display_route_remain_unqualified(self):
        for change in ('enabled', 'delegate', 'storage', 'display'):
            m = RouteMemory(); p = m.prepare()
            if change == 'enabled': m.pack(m.input_s + 0x80, '<B', 0)
            elif change == 'delegate': m.pack(m.input_s + 0x58, '<Q', m.scope_s)
            elif change == 'storage': m.pack(m.input_s + 0x48, '<Q', m.alloc(24))
            else: m.pack(m.input_t + 0x90, '<I', 0x19)
            r = m.gate(p)
            with self.subTest(change=change):
                self.assertFalse(r['current_conditional_route_qualified'])
                self.assertTrue(r['unqualified_reasons'])
                self.assertIsNone(r['default_prevented_value'])

    def test_multiple_callbacks_not_selected_even_if_second_target_is_same(self):
        m = RouteMemory(); p = m.prepare(); extra = m.alloc(64)
        m.data[extra:extra + 64] = m.data[m.cb:m.cb + 64]
        m.pack(m.cb, '<Q', extra); m.pack(extra, '<2Q', m.cb_slot, m.cb)
        m.pack(m.cb_slot + 8, '<Q', extra)
        with self.assertRaisesRegex(ValueError, 'exactly_one_current_callback'):
            m.gate(p)

    def test_current_namespace_alias_code_and_noncanonical_enabled_rejected(self):
        for change in ('name', 'namespace', 'boolean', 'code', 'receiver', 'trait'):
            m = RouteMemory(); p = m.prepare()
            if change == 'name': m.pack(m.input_rows, '<Q', m.text('_enabled', 99))
            elif change == 'namespace':
                other = m.namespace(m.public_uri); m.pack(other + 0x28, '<B', 3)
                m.pack(m.input_rows + 24, '<Q', other)
            elif change == 'boolean': m.pack(m.input_s + 0x80, '<B', 2)
            elif change == 'code':
                code = bytearray.fromhex(PINNED['input']); code[248] = 0x12
                m.install_scope_body(3, 20, bytes(code), 5, 10)
            elif change == 'receiver': m.pack(m.cb + 0x30, '<Q', m.input_s + 0x12)
            else: m.pack(m.input_t + 0xe0, '<Q', m.text('Different', 99))
            with self.subTest(change=change), self.assertRaises(ValueError): m.gate(p)

    def test_native_override_descriptor_target_and_code_changes_are_rejected(self):
        for change in ('value', 'descriptor', 'adjust', 'target', 'code', 'row_file'):
            m = RouteMemory(); p = m.prepare()
            if change == 'value': m.pack(m.input_values + 128, '<I', 6)
            elif change == 'descriptor': m.pack(m.input_values + 128 + 16, '<Q', m.base + DISPATCH_DESCRIPTOR + 48)
            elif change == 'adjust': m.modules[DISPATCH_SLOT] = struct.pack('<QiI', m.base + DISPATCH_TARGET, 8, 0)
            elif change == 'target': m.modules[DISPATCH_SLOT] = struct.pack('<QiI', m.base + DISPATCH_TARGET + 16, 0, 0)
            elif change == 'code': m.modules[DISPATCH_TARGET] = b'\x90' + m.modules[DISPATCH_TARGET][1:]
            else: m.pack(m.parent_rows + 40, '<Q', m.file)
            with self.subTest(change=change), self.assertRaises(ValueError): m.gate(p)

    def test_scope_identity_value_and_bubble_dispatch_cannot_be_carried(self):
        for change in ('instance', 'focus', 'bubble', 'scope_claim'):
            m = RouteMemory(); route, scope = m.prepare()
            if change == 'instance': m.pack(m.cls + 0x58, '<Q', m.instance + 16)
            elif change == 'focus': m.pack(m.instance + m.focus_offset, '<Q', m.scope_s)
            elif change == 'bubble': m.pack(m.method_values + m.method_indices[2] * 32 + 16, '<I', m.method_ids[0])
            else: scope['all_helper_callback_dependencies_rechecked'] = False
            with self.subTest(change=change), self.assertRaises(ValueError): m.gate((route, scope))

    def test_scope_fields_are_derived_from_current_cfg_not_prior_read_tuples(self):
        for change in ('missing', 'extra', 'address', 'owner', 'focus_identity', 'ceiling_identity', 'namespace'):
            m = RouteMemory(); route, scope = m.prepare()
            if change == 'missing': del scope['current_fields']['_currentFocus']
            elif change == 'extra': scope['current_fields']['ignored'] = {}
            elif change == 'address': scope['current_fields']['_currentFocus']['address'] = hex(m.scope_s)
            elif change == 'owner': scope['current_fields']['_currentFocus']['owner_slot'] = hex(m.resource_slot)
            elif change == 'focus_identity': scope['current_focus']['as3'] = hex(m.scope_s)
            elif change == 'ceiling_identity': scope['propagation_ceiling']['as3'] = hex(m.focus_s)
            else:
                other = m.namespace(m.public_uri); m.pack(other + 0x28, '<B', 3)
                m.pack(m.current_rows + 24, '<Q', other)
                scope['current_fields']['_currentFocus']['binding']['raw_hex'] = bytes(m.data[m.current_rows:m.current_rows+64]).hex()
            with self.subTest(change=change), self.assertRaises(ValueError): m.gate((route, scope))

    def test_duplicate_current_name_namespace_and_empty_callback_are_rejected(self):
        for change in ('duplicate', 'empty'):
            m = RouteMemory(); p = m.prepare()
            if change == 'duplicate':
                m.pack(m.input_t + 0x40, '<Q', 3)
                m.data[m.input_rows + 128:m.input_rows + 192] = m.data[m.input_rows:m.input_rows + 64]
            else: m.pack(m.cb_slot, '<2Q', m.cb_slot, m.cb_slot)
            with self.subTest(change=change), self.assertRaises(ValueError): m.gate(p)

    def test_native_type_range_and_flag_drive_only_local_dispatch_branch(self):
        for native_type, flag, expected in ((0x18, 0, False), (0x24, 0, False), (0x18, 0x20, True),
                                            (0x25, 0, True), (0x17, 0, True)):
            m = RouteMemory(); p = m.prepare()
            m.pack(m.input_t + 0x90, '<I', native_type); m.pack(m.input_t + 0x88, '<B', flag)
            with self.subTest(native_type=native_type, flag=flag):
                r = m.gate(p)
                self.assertEqual(r['current_conditional_route_qualified'], expected)
                self.assertFalse(r['no_default_prevention_verified'])

    def test_last_uncached_owner_and_module_changes_invalidate(self):
        for change in ('owner', 'module'):
            m = RouteMemory(); p = m.prepare(); counter = [0]
            if change == 'owner':
                original = m.read
                def altered(a, n, *rest):
                    if a == m.registry:
                        counter[0] += 1
                        if counter[0] > 1: m.pack(m.resource_slot, '<Q', m.resource + 8)
                    return original(a, n, *rest)
                m.read = altered
            else:
                original = m.module_read
                def altered(rva, size):
                    if rva == DISPATCH_SLOT:
                        counter[0] += 1
                        if counter[0] > 1: return bytes(size)
                    return original(rva, size)
                m.module_read = altered
            with self.subTest(change=change), self.assertRaises(ValueError): m.gate(p)

    def test_limits_late_module_and_missing_module_reader_fail(self):
        m = RouteMemory(); p = m.prepare()
        with self.assertRaisesRegex(ValueError, 'read_limit'): m.gate(p, max_reads=20)
        with self.assertRaisesRegex(ValueError, 'read_limit'): m.gate(p, max_reads=3001)
        with self.assertRaisesRegex(ValueError, 'time_limit'): m.gate(p, max_seconds=float('nan'))
        clock = [0.0]
        io = SimpleNamespace(read=m.read, object_fields=m.object_fields,
                             module_read=lambda r,n: (clock.__setitem__(0, 2.0) or bytes(n)))
        with patch('native.focus_manager_domain.time.monotonic', side_effect=lambda: clock[0]):
            v = GateReads(io, m.base, 10, 1)
            with self.assertRaisesRegex(ValueError, 'deadline'): v.module(DISPATCH_SLOT, 16)
        with self.assertRaisesRegex(ValueError, 'object_and_module'):
            GateReads(SimpleNamespace(read=m.read), m.base, 10, 1)

    def test_supplied_original_instruction_and_qname_forgery_rejected(self):
        m = RouteMemory(); route, _ = m.prepare()
        method = route['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']['method']
        for change in ('branch', 'qname', 'namespace'):
            bad = copy.deepcopy(method)
            row = next(r for r in bad['instruction_symbols']['instructions'] if r['offset'] == (248 if change == 'branch' else 245))
            if change == 'branch': row['target'] = 252
            elif change == 'qname': row['multiname']['index'] = 0
            else: row['multiname']['original_namespace']['native_kind'] = 0
            with self.subTest(change=change), self.assertRaises(ValueError): _input_cfg(bad)

    def test_closed_actual_original_profiles_are_diagnostics_not_new_gate_success(self):
        directory = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261104T035612Z-6f9012bf/internal'
        count = 0
        for name in ('graphics-discard-scope-listeners-cancel-01', 'options-221-current-scope-02'):
            path = directory / name / 'summary.json'
            if not path.is_file(): continue
            value = json.loads(path.read_text(encoding='utf-8'))
            self.assertTrue(value['complete'])
            method = value['candidates'][0]['details']['input_route']['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']['method']
            cfg = _input_cfg(method)
            self.assertEqual(cfg['code_length'], 398); self.assertNotIn('actual_event_delivery_verified', cfg)
            count += 1
        if not count: self.skipTest('closed local artifacts are not distributed')

    def test_closed_packets_missing_current_qname_and_module_reads_are_not_gate_success(self):
        from native.menu_watch_probe import SavedReads
        directory = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261104T035612Z-6f9012bf/internal'
        count = 0
        for name in ('graphics-discard-scope-listeners-cancel-01', 'options-221-current-scope-02'):
            path = directory / name
            if not path.is_dir(): continue
            summary = json.loads((path / 'summary.json').read_text(encoding='utf-8'))
            self.assertTrue(summary['complete'])
            records = [json.loads(line) for line in (path / 'reads.jsonl').read_text(encoding='utf-8').splitlines()]
            saved = SavedReads(records, summary['game'], BUILD_ID)
            io = SimpleNamespace(read=lambda a,n,*rest: saved.get(a,n), phase='input_route_gate',
                object_fields=lambda a,vt,fields: {f: saved.get(a+f[0],f[1]) for f in fields},
                module_read=saved.module_read)
            details = summary['candidates'][0]['details']
            with self.subTest(capture=name), self.assertRaisesRegex(ValueError, 'source_required_bytes_missing'):
                read_input_route_gate(io, build_id=BUILD_ID, module_base=int(summary['module_base'], 0),
                    input_route=details['input_route'], focus_scope=details['focus_input_scope'])
            # Adding an end marker to an incomplete stream is not this helper's
            # responsibility; its source decoder must also reject missing end.
            with self.assertRaisesRegex(ValueError, 'source_packet_unfinished'):
                SavedReads([row for row in records if row['kind'] not in
                    ('native_packet_finished', 'native_server_stopped')], summary['game'], BUILD_ID)
            count += 1
        if not count: self.skipTest('closed local artifacts are not distributed')


if __name__ == '__main__':
    unittest.main()
