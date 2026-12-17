"""Compile a pure C++ byte-map harness; no process attachment or game access.

The only executed native program is built here in TemporaryDirectory and reads
invented bytes from stdin. The existing debugger helper and its pin are unused.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from native.test_ui_scheduler_discovery import DiscoveryMemory
from native.ui_scheduler_discovery import BUILD_ID

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    'resource-movie-bound': (0x460143d, 0x4601416, 'e8259316fc4c8bb424a80000004584ff4c8bbc24a00000004c8ba424e0000000488987a8030000744a'),
    'resource-movie-release': (0x4584fa1, 0x4584f88, '48399fa8030000741ce80ab41efc488b97a8030000488b4870e8fa261ffc48899fa8030000'),
    'button-targets': (0x45e896b, 0x45e8951, '488b461848f7d0482187e0000000488b1b493bdf0f8538ffffff488b06488bceff5008'),
    'resource-destructor': (0x4577b10, 0x4577b10, '48895c24185556574883ec20488d0515d31101488bf9488901488d0568d51101488981e8000000'),
}

HARNESS = r'''
#include "ui_lifetime_profile.h"
#include <iostream>
#include <map>
#include <string>
#include <vector>
using namespace elite_ui_lifetime;
void reqJson(const ReadRequest& r) {
    std::cout<<'['<<static_cast<int>(r.origin)<<','<<r.address<<','<<r.size<<','
             <<r.owner_slot<<','<<r.owner<<','<<r.span<<','<<static_cast<int>(r.reg)<<']';
}
int main() {
    std::string name,build,fault; uint64_t base=0,faultCall=0,faultAddress=0,clockFault=0;
    Registers reg;Limits limits;size_t memorySize=0;
    if(!(std::cin>>name>>build>>base>>reg.rip>>reg.rax>>reg.rcx>>reg.rdx>>reg.rbx>>reg.rsi>>reg.rdi>>reg.r15
         >>limits.max_reads>>limits.max_bytes>>limits.deadline_ns>>fault>>faultCall>>faultAddress>>clockFault>>memorySize)) return 10;
    std::map<uint64_t,uint8_t> memory;
    for(size_t i=0;i<memorySize;++i) { uint64_t address=0;unsigned value=0;if(!(std::cin>>address>>value)||value>255) return 11;memory[address]=static_cast<uint8_t>(value); }
    std::vector<ReadRequest> calls;uint64_t now=100,clocks=0;bool callbackContract=true;
    auto get=[&](uint64_t address,uint64_t size) { Bytes b;for(uint64_t i=0;i<size;++i)b.push_back(memory.at(address+i));return b; };
    Read reader=[&](const ReadRequest& r) {
        calls.push_back(r);
        // Independently enforce origins; a made-up heap owner is not a read.
        if(r.origin==Origin::Module) {
            if(r.address<base||r.address+r.size>base+kImageSize) callbackContract=false;
        } else if(r.origin==Origin::AnchoredHeap) {
            uint64_t owner=0;const auto slot=get(r.owner_slot,8);std::memcpy(&owner,slot.data(),8);
            if(owner!=r.owner) throw std::runtime_error("fixture_owner_changed");
            if(r.address<r.owner||r.address+r.size>r.owner+r.span||
               (r.address<base+kImageSize&&r.address+r.size>base)) callbackContract=false;
        } else if(r.origin==Origin::HitRegister) {
            const auto expected=r.reg==RegisterSource::Rcx?reg.rcx:r.reg==RegisterSource::Rdi?reg.rdi:0;
            if(r.owner_slot||!expected||expected!=r.owner||r.address<r.owner||r.address+r.size>r.owner+0x818) callbackContract=false;
        } else if(r.origin!=Origin::PointerSlot||r.size!=8) callbackContract=false;
        if(!callbackContract) throw std::runtime_error("fixture_callback_origin_violation");
        if(calls.size()==faultCall) {
            if(fault=="mutate") memory.at(faultAddress)^=1;
            if(fault=="throw") throw std::runtime_error("fixture_denied");
            if(fault=="late") now=limits.deadline_ns;
            if(fault=="reverse") now=0;
        }
        auto b=get(r.address,r.size);
        if(calls.size()==faultCall&&fault=="short") b.pop_back();
        return b;
    };
    Clock clock=[&] { ++clocks;return clocks==clockFault?limits.deadline_ns:now; };
    Result result;
    try {result=observe(profile_id(name),build,base,reg,reader,clock,limits);}
    catch(const std::exception& e) {result.error=e.what();}
    const auto& o=result.observation;std::cout<<std::boolalpha;
    std::cout<<"{\"accepted\":"<<result.accepted<<",\"error\":\""<<result.error<<"\",\"reads\":"<<result.read_count
             <<",\"bytes\":"<<result.byte_count<<",\"clock_calls\":"<<clocks<<",\"callback_contract\":"<<callbackContract
             <<",\"invalidate_tracked\":"<<result.caller_invalidate_tracked_bindings_required
             <<",\"component\":"<<o.component<<",\"manager\":"<<o.manager<<",\"resource\":"<<o.resource
             <<",\"holder\":"<<o.holder<<",\"movie\":"<<o.movie<<",\"group\":"<<o.group
             <<",\"registry_verified\":"<<o.registry_membership_verified<<",\"all_groups\":"<<o.all_group_pairs_read
             <<",\"rechecked\":"<<o.dependency_recheck_complete<<",\"settled\":"<<o.settled
             <<",\"retire\":"<<o.retire_existing_binding<<",\"initialization_complete\":"<<o.initialization_complete
             <<",\"target_count\":"<<o.target_count<<",\"product\":"<<o.product_eligible
             <<",\"generation\":"<<o.physical_generation_verified<<",\"lifetime\":"<<o.lifetime_proven
             <<",\"atomic\":"<<o.atomic_snapshot<<",\"aba\":"<<o.aba_excluded
             <<",\"active_input\":"<<o.active_input_owner_verified<<",\"input_delivery\":"<<o.input_delivery_verified
             <<",\"modal\":"<<o.modal_order_verified<<",\"global_unique\":"<<o.global_uniqueness_verified
             <<",\"pending_host\":"<<o.pending_caller_identity_and_event_validation<<",\"components\":[";
    bool first=true;
    for(const auto& c:o.registered_components) {
        if(!first)std::cout<<',';first=false;
        std::cout<<"{\"component\":"<<c.component<<",\"manager\":"<<c.manager<<",\"handle\":"<<c.handle
                 <<",\"handle_slot\":"<<c.handle_slot<<",\"manager_slot\":"<<c.manager_slot<<",\"record\":"<<c.record
                 <<",\"raw_handle\":"<<c.raw_handle<<",\"group\":"<<c.group_id<<",\"index\":"<<c.vector_index<<'}';
    }
    std::cout<<"],\"resources\":[";first=true;
    for(const auto& r:o.resources) {
        if(!first)std::cout<<',';first=false;
        std::cout<<"{\"address\":"<<r.address<<",\"node\":"<<r.node<<",\"mask\":"<<r.mask
                 <<",\"holder\":"<<r.holder<<",\"movie\":"<<r.movie<<",\"metadata\":"<<r.metadata
                 <<",\"priority\":"<<r.priority<<",\"order_value\":"<<r.order_value
                 <<",\"gate478\":"<<static_cast<unsigned>(r.gate478)<<",\"gate47c\":"<<static_cast<unsigned>(r.gate47c)
                 <<",\"target\":"<<r.target_mask_set<<",\"passes_gate\":"<<r.passes_resource_dispatch_gate<<'}';
    }
    std::cout<<"],\"dependencies\":[";first=true;
    for(const auto& d:result.dependencies){if(!first)std::cout<<',';first=false;reqJson(d.request);}
    std::cout<<"],\"calls\":[";first=true;
    for(const auto& r:calls){if(!first)std::cout<<',';first=false;reqJson(r);}
    std::cout<<"]}";
}
'''


class LifetimeMemory(DiscoveryMemory):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        shift = kwargs.get('shift', 0)
        self.resource, self.holder, self.movie = (x + shift for x in (0x8100000, 0x8200000, 0x8300000))
        self.metadata, self.node = (x + shift for x in (0x8400000, 0x8500000))
        for _, gate, raw in PROFILES.values(): self.write(self.base + gate, bytes.fromhex(raw))
        self.add_resource(self.resource, self.holder, self.movie, self.metadata, self.node)
        self.set_nodes([self.node])

    def add_resource(self, e, holder, movie, metadata, node, *, target=True, manager=None):
        manager = self.manager if manager is None else manager
        self.write(e, bytes(0x818)); self.pack(e, '<Q', self.base + 0x5694e38)
        self.pack(e + 0x100, '<2Q', manager, metadata)
        self.pack(e + 0xe0, '<Q', 8 if target else 0)
        self.pack(e + 0x478, '<B', 1); self.pack(e + 0x3a8, '<Q', holder)
        self.write(metadata, bytes(0x1c)); self.pack(metadata + 0x14, '<h2xf', -15, 1.25)
        if holder:
            self.write(holder, bytes(0x20)); self.pack(holder, '<Q', self.base + 0x51c30f0)
            self.pack(holder + 0x18, '<Q', movie); self.pack(movie, '<Q', self.base + 0x4e9a810)
        self.write(node, bytes(24)); self.pack(node + 16, '<Q', e)

    def set_nodes(self, nodes):
        g = self.manager + 0x5b0; sentinel = g + 0x28
        self.write(g, bytes(0x60)); self.pack(g, '<5Q', self.base + 0x5694788, 1, 2, 4, 8)
        self.pack(sentinel, '<2Q', nodes[0] if nodes else sentinel, nodes[-1] if nodes else sentinel)
        targets = 0
        for i, node in enumerate(nodes):
            self.pack(node, '<2Q', nodes[i + 1] if i + 1 < len(nodes) else sentinel, nodes[i - 1] if i else sentinel)
            targets += bool(self.q(self.q(node + 16) + 0xe0) & 8)
        self.pack(g + 0x3c, '<I', targets)


class UILifetimeProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != 'nt': raise unittest.SkipTest('Windows x64 MSVC fixture build required')
        vswhere = Path(os.environ['ProgramFiles(x86)']) / 'Microsoft Visual Studio/Installer/vswhere.exe'
        if not vswhere.is_file(): raise unittest.SkipTest('MSVC discovery tool unavailable')
        install = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires',
            'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
        if not install: raise unittest.SkipTest('MSVC x64 build tools unavailable')
        cls.temp = tempfile.TemporaryDirectory(prefix='elite-ui-lifetime-pure-')
        cls.addClassCleanup(cls.temp.cleanup)
        work = Path(cls.temp.name); cls.binary = work / 'lifetime-pure.exe'
        source = work / 'fixture.cpp'; source.write_text(HARNESS, encoding='utf-8')
        vcvars = Path(install) / 'VC/Auxiliary/Build/vcvars64.bat'
        script = work / 'build.cmd'
        script.write_text(f'@echo off\ncall "{vcvars}" >nul\nif errorlevel 1 exit /b 1\n'
            f'cl /nologo /std:c++17 /EHsc /W4 /WX /O2 /I"{ROOT / "native"}" '
            f'"{source}" /Fe:"{cls.binary}"\n', encoding='utf-8')
        compiled = subprocess.run([os.environ.get('ComSpec', 'cmd.exe'), '/d', '/s', '/c', str(script)],
            cwd=work, capture_output=True, text=True, errors='replace', timeout=90)
        if compiled.returncode: raise AssertionError(compiled.stdout + compiled.stderr)

    def run_fixture(self, m=None, profile='button-targets', *, fault='none', fault_call=0,
                    fault_address=0, clock_fault=0, build=BUILD_ID, base=None, reads=4096,
                    byte_limit=1048576, deadline=1000000000, registers=None):
        m = LifetimeMemory() if m is None else m
        base = m.base if base is None else base
        p = PROFILES.get(profile, PROFILES['button-targets'])
        g = m.manager + 0x5b0
        regs = {'rip': base + p[0], 'rax': m.holder, 'rcx': m.resource, 'rdx': m.holder,
                'rbx': g + 0x28, 'rsi': g, 'rdi': m.resource, 'r15': g + 0x28}
        regs.update(registers or {})
        first = [profile, build, base, *(regs[x] for x in ('rip','rax','rcx','rdx','rbx','rsi','rdi','r15')),
                 reads, byte_limit, deadline, fault, fault_call, fault_address, clock_fault, len(m.memory)]
        payload = ' '.join(map(str, first)) + '\n' + ''.join(f'{a} {b}\n' for a, b in sorted(m.memory.items()))
        result = subprocess.run([str(self.binary)], input=payload, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        decoded = json.loads(result.stdout)
        self.assertTrue(decoded['callback_contract'])
        return decoded

    def assert_rejected(self, result, error=None):
        self.assertFalse(result['accepted'], result)
        self.assertTrue(result['invalidate_tracked'])
        if error: self.assertIn(error, result['error'])
        for flag in ('registry_verified','all_groups','rechecked','product','generation','lifetime','settled'):
            self.assertFalse(result[flag], flag)
        self.assertEqual(result['components'], [])
        self.assertEqual(result['resources'], [])
        self.assertEqual(result['resource'], 0)

    def test_four_exact_sites_produce_provisional_bindings_only(self):
        m = LifetimeMemory()
        for profile in PROFILES:
            with self.subTest(profile=profile):
                r = self.run_fixture(m, profile)
                self.assertTrue(r['accepted'], r['error'])
                self.assertFalse(r['invalidate_tracked'])
                self.assertTrue(r['registry_verified'] and r['all_groups'] and r['rechecked'] and r['pending_host'])
                self.assertEqual((r['component'],r['manager']), (m.component,m.manager))
                for flag in ('product','generation','lifetime','atomic','aba','active_input','input_delivery','modal','global_unique','initialization_complete'):
                    self.assertFalse(r[flag], flag)
                self.assertEqual(r['retire'], profile != 'button-targets')
                if profile.startswith('resource-movie'):
                    self.assertEqual((r['resource'],r['holder'],r['movie']), (m.resource,m.holder,m.movie))

    def test_native_all_group_discovery_matches_independent_python_contract(self):
        for base, shift in ((0x180000000,0),(0x7ff600000000,0x100000000)):
            m = LifetimeMemory(base=base, shift=shift)
            m.add_group_component(component=0x7100000+shift, manager=0x7200000+shift, arrays=0x7300000+shift)
            py = m.run(); native = self.run_fixture(m)
            self.assertTrue(native['accepted'], native['error'])
            expected = [{'component':int(c['component'],16),'manager':int(c['manager'],16),
                'handle':int(c['handle_address'],16),'handle_slot':int(c['handle_owner_slot'],16),
                'manager_slot':int(c['manager_owner_slot'],16),'record':int(c['record'],16),
                'raw_handle':int(c['handle']['raw'],16),'group':c['group_id'],'index':c['vector_index']} for c in py['components']]
            self.assertEqual(native['components'], expected)
            self.assertEqual(len(expected), 2)

    def test_missing_or_pending_registration_cannot_be_supplied_as_a_boolean(self):
        for kind in ('pending','absent','other_group_bad'):
            m = LifetimeMemory()
            if kind == 'pending': m.set_vector('dispatch', []); m.set_vector('pending', [m.component + 0x80])
            elif kind == 'absent': m.pack(m.pairs+16, '<Q', m.k+8)
            else: m.add_group_component(); m.pack(0x7100000, '<Q', 0)
            with self.subTest(kind=kind): self.assert_rejected(self.run_fixture(m))

    def test_descriptor_and_all_typed_owner_backlinks_are_required(self):
        m = LifetimeMemory()
        addresses = [m.k-8,m.base+0x56bd1c0,m.component,m.component+8,m.component+0x58,
                     m.component+0x150,m.manager,m.manager+0x760,m.manager+0x790]
        for address in addresses:
            m = LifetimeMemory();m.pack(address,'<Q',0)
            with self.subTest(address=hex(address)): self.assert_rejected(self.run_fixture(m))

    def test_global_order_pairs_handles_and_locks_fail_closed(self):
        edits = [('group_order',lambda m:m.pack(m.groups+80,'<i',-3)),
                 ('pair_order',lambda m:m.pack(m.pairs,'<Q',m.k+32)),
                 ('duplicate_record',lambda m:m.pack(m.pairs+40,'<Q',m.record)),
                 ('handle_state',lambda m:m.pack(m.component+0x80,'<Q',m.handle(2,0))),
                 ('pending_state',lambda m:m.pack(m.other_pending,'<Q',m.handle(1,0))),
                 ('writer',lambda m:m.pack(m.g+0x60,'<I',0x10000000)),
                 ('exclusive_reader',lambda m:m.pack(m.record+0x48,'<I',1)),
                 ('bad_capacity',lambda m:m.pack(m.record+0x30,'<Q',129)),
                 ('overflow',lambda m:m.pack(m.record+0x30,'<3Q',128,1,0x7ffffffffff8))]
        for name, edit in edits:
            m=LifetimeMemory();edit(m)
            with self.subTest(name=name):
                self.assert_rejected(self.run_fixture(m))
                with self.assertRaises(ValueError):m.run()

    def test_reader_counts_holes_and_unknown_handle_bit31_are_preserved(self):
        m=LifetimeMemory();m.pack(m.g+0x60,'<I',2);m.pack(m.record+0x4c,'<I',1)
        m.pack(m.component+0x80,'<Q',m.handle(1,0,bit31=1))
        r=self.run_fixture(m);self.assertTrue(r['accepted'],r['error'])
        self.assertEqual(r['components'][0]['raw_handle'],m.handle(1,0,bit31=1))

    def test_empty_button_list_and_target_zero_are_valid_raw_observations(self):
        m=LifetimeMemory();m.set_nodes([]);r=self.run_fixture(m)
        self.assertTrue(r['accepted'],r['error']);self.assertTrue(r['settled'])
        self.assertEqual((r['target_count'],r['resources']),(0,[]))

    def test_button_list_maximum_is_supported_and_next_node_is_rejected(self):
        for count in (32,33):
            m=LifetimeMemory();nodes=[m.node]
            for i in range(1,count):
                delta=i*0x1000;node=m.node+delta
                m.add_resource(m.resource+delta,0,0,m.metadata+delta,node,target=False)
                nodes.append(node)
            m.set_nodes(nodes);r=self.run_fixture(m)
            if count==32:
                self.assertTrue(r['accepted'],r['error']);self.assertEqual(len(r['resources']),32)
            else:self.assert_rejected(r,'node_cycle_or_limit')

    def test_all_group_pair_arrays_are_bounded_even_without_ui_descriptor(self):
        for count in (64,65):
            m=LifetimeMemory();m.write(m.groups,bytes(count*40))
            for i in range(count):m.pack(m.groups+i*40,'<i',i-32)
            m.pack(m.g+0x30,'<2Q',count,m.groups)
            m.pack(m.groups+(m.group+32)*40+0x18,'<2Q',3,m.pairs)
            r=self.run_fixture(m)
            if count==64:self.assertTrue(r['accepted'],r['error'])
            else:self.assert_rejected(r,'group_count_bounds')
        m=LifetimeMemory();m.pack(m.groups+0x18,'<2Q',129,0x9100000)
        self.assert_rejected(self.run_fixture(m),'pair_count_bounds')

    def test_button_targets_and_resource_dispatch_gate_remain_separate(self):
        for gate478,gate47c,mask in ((1,0,8),(0,0,8),(1,1,8),(1,0,0),(2,0,8)):
            m=LifetimeMemory();m.pack(m.resource+0x478,'<B',gate478);m.pack(m.resource+0x47c,'<B',gate47c)
            m.pack(m.resource+0xe0,'<Q',mask);m.set_nodes([m.node])
            r=self.run_fixture(m);self.assertTrue(r['accepted'],r['error']);value=r['resources'][0]
            self.assertEqual(value['target'],bool(mask&8));self.assertEqual(value['passes_gate'],gate478!=0 and gate47c==0)
            self.assertEqual(value['priority'],-15);self.assertEqual(value['order_value'],1.25)

    def test_dirty_group_is_explicit_unsettled_without_invented_modal_meaning(self):
        m=LifetimeMemory();m.pack(m.manager+0x5b0+0x38,'<B',1)
        r=self.run_fixture(m);self.assertTrue(r['accepted'],r['error']);self.assertFalse(r['settled'])
        self.assertFalse(r['modal']);self.assertFalse(r['active_input'])

    def test_button_list_and_type_failures_discard_all_partial_resources(self):
        edits=[lambda m:m.pack(m.manager+0x5b0,'<Q',m.base+0x5694788+8),
            lambda m:m.pack(m.manager+0x5b0+0x20,'<Q',0x100),
            lambda m:m.pack(m.manager+0x5b0+0x38,'<B',2),
            lambda m:m.pack(m.manager+0x5b0+0x3c,'<I',2),
            lambda m:m.pack(m.node+8,'<Q',m.node),lambda m:m.pack(m.node,'<Q',m.node),
            lambda m:m.pack(m.manager+0x5b0+0x30,'<Q',m.node+8),
            lambda m:m.pack(m.resource+0x100,'<Q',m.manager+8),
            lambda m:m.pack(m.resource,'<Q',0),lambda m:m.pack(m.holder,'<Q',0),
            lambda m:m.pack(m.movie,'<Q',0),lambda m:m.pack(m.metadata+0x18,'<f',float('nan'))]
        for i,edit in enumerate(edits):
            m=LifetimeMemory();edit(m)
            with self.subTest(edit=i):self.assert_rejected(self.run_fixture(m))

    def test_multiple_resources_nullable_binding_and_duplicate_resource(self):
        m=LifetimeMemory();e=m.resource+0x1000;n=m.node+0x1000
        m.add_resource(e,0,0,m.metadata+0x1000,n,target=False);m.set_nodes([m.node,n])
        r=self.run_fixture(m);self.assertTrue(r['accepted'],r['error'])
        self.assertEqual((len(r['resources']),r['resources'][1]['holder'],r['target_count']),(2,0,1))
        m.pack(n+16,'<Q',m.resource);self.assert_rejected(self.run_fixture(m),'resource_duplicate')

    def test_register_origin_and_sentinel_validation_are_profile_specific(self):
        changes=[('resource-movie-bound',{'rax':0x8200008}),('resource-movie-release',{'rdx':0x8200008}),
                 ('resource-destructor',{'rcx':0}),('button-targets',{'rsi':0x2400000+0x5b8}),
                 ('button-targets',{'r15':0}),('button-targets',{'rbx':0})]
        for profile,regs in changes:
            with self.subTest(profile=profile,regs=regs):self.assert_rejected(self.run_fixture(profile=profile,registers=regs))
        r=self.run_fixture(profile='button-targets',registers={'rdi':0})
        self.assertTrue(r['accepted'],r['error'])  # RDI is not the current resource at this site.

    def test_destructor_retires_without_dereferencing_stale_holder_or_movie(self):
        m=LifetimeMemory();m.pack(m.resource+0x3a8,'<Q',0x99999998)
        r=self.run_fixture(m,'resource-destructor');self.assertTrue(r['accepted'],r['error'])
        self.assertTrue(r['retire']);self.assertEqual((r['holder'],r['movie']),(0,0))
        self.assertFalse(any(c[1]<=m.resource+0x3a8<c[1]+c[2] for c in r['calls']))
        m.set_vector('dispatch',[])
        self.assert_rejected(self.run_fixture(m,'resource-destructor'),'not_currently_registered')

    def test_release_and_destructor_do_not_require_removed_button_membership(self):
        m=LifetimeMemory();m.set_nodes([])
        for profile in ('resource-movie-release','resource-destructor'):
            with self.subTest(profile=profile):
                r=self.run_fixture(m,profile)
                self.assertTrue(r['accepted'],r['error']);self.assertTrue(r['retire'])
        m.set_vector('dispatch',[])
        for profile in ('resource-movie-release','resource-destructor'):
            with self.subTest(unregistered=profile):
                self.assert_rejected(self.run_fixture(m,profile),'not_currently_registered')

    def test_fixed_build_profile_rip_and_code_are_required(self):
        for kwargs in ({'build':'wrong'},{'profile':'0x761915'},{'base':0x180000008},
                       {'reads':0},{'deadline':100},{'deadline':2000000101}):
            r=self.run_fixture(**kwargs);self.assert_rejected(r);self.assertEqual(r['calls'],[])
        self.assert_rejected(self.run_fixture(registers={'rip':0}),'hit_rip')
        for profile,(_,gate,_) in PROFILES.items():
            m=LifetimeMemory();m.memory[m.base+gate]^=1
            with self.subTest(profile=profile):self.assert_rejected(self.run_fixture(m,profile),'code_gate')

    def test_exact_read_byte_and_final_recheck_budgets(self):
        baseline=self.run_fixture()
        r=self.run_fixture(reads=baseline['reads'],byte_limit=baseline['bytes'])
        self.assertTrue(r['accepted'],r['error'])
        self.assert_rejected(self.run_fixture(reads=baseline['reads']-1),'read_budget')
        self.assert_rejected(self.run_fixture(byte_limit=baseline['bytes']-1),'byte_budget')
        self.assert_rejected(self.run_fixture(fault='late',fault_call=baseline['reads']),'deadline')
        self.assert_rejected(self.run_fixture(clock_fault=baseline['clock_calls']),'deadline')

    def test_short_denied_clock_reverse_reads_are_not_candidates(self):
        for fault in ('short','throw','reverse'):
            with self.subTest(fault=fault):self.assert_rejected(self.run_fixture(fault=fault,fault_call=10))

    def test_every_dependency_is_reread_and_a_late_mutation_discards(self):
        baseline=self.run_fixture();calls=baseline['calls'];deps=baseline['dependencies']
        for dependency in deps:
            occurrences=[i+1 for i,c in enumerate(calls) if c==dependency]
            self.assertGreaterEqual(len(occurrences),2)
            with self.subTest(origin=dependency[0],address=hex(dependency[1])):
                r=self.run_fixture(fault='mutate',fault_call=occurrences[-1],fault_address=dependency[1])
                self.assert_rejected(r)

    def test_owner_slot_change_during_heap_read_is_rejected_before_following(self):
        m=LifetimeMemory();r=self.run_fixture(m)
        selected=next(i+1 for i,c in enumerate(r['calls']) if c[0]==2 and c[1]==m.record+4)
        result=self.run_fixture(m,fault='mutate',fault_call=selected,fault_address=m.pairs+24)
        self.assert_rejected(result)


if __name__ == '__main__': unittest.main(verbosity=2)
