"""Independent Options checks against frozen candidate, with an invented peer."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import sys
from unittest.mock import Mock, patch
import unittest

from native.fixtures import current_focus_children_test_fixture as original_fixture
from native.current_read_fence import _Object
from native import test_current_options_focus_refresh as candidate_tests


def with_selected_object_alias():
    old = original_fixture.fixture

    def custom():
        session, context, recipe = old()
        chosen = recipe._roster[2]['as3']
        vtable = 0x180
        session.q(chosen, session.module_base+vtable)
        session.write(chosen+0xb9,b'\1')
        recipe._objects += (_Object(chosen,vtable,((0xb9,1),),(b'\1',)),)
        return session,context,recipe

    case = candidate_tests.OptionsFocusRefreshTests()
    # A separate fixture with an object alias in the source program.
    with patch.object(original_fixture,'fixture',side_effect=custom):
        case.setUp()
    return case


class IndependentChecks(unittest.TestCase):
    def fixture(self, *, alias=False):
        if alias:
            case=with_selected_object_alias()
        else:
            case=candidate_tests.OptionsFocusRefreshTests()
            case.setUp()
        self.addCleanup(case.doCleanups)
        case.moved()
        return case

    def test_full_executor_must_reject_conflicting_object_snapshot_alias(self):
        case = self.fixture(alias=True)
        addr,size,slot,owner,span=case.source.keys[2][0]
        raw_read=tuple(map(str,(addr,size,slot,owner,span)))
        object_reads, selected_reads = [],[]
        def change_between_commands(word,args):
            if word=='object' and int(args[0])==owner and '185:1' in args[2:]:
                case.peer.put(addr,b'\1')
                object_reads.append(case.peer.command_id)
            if word=='read' and args==raw_read:
                case.peer.put(addr,b'\0')
                selected_reads.append(case.peer.command_id)
        case.peer.before=change_between_commands
        try:
            ticket=case.refresh()
        except Exception as error:
            self.assertIn('selected_boolean_conflicting_alias', error.record['error']['message'])
            self.assertTrue(object_reads and selected_reads)
            self.assertEqual(case.peer.ends,1)
            self.assertTrue(case.program._retired)
            self.assertFalse(case.calls)
            return
        pair=ticket.take()
        attempt=ticket._attempt
        alias = [(key, body) for key,body in attempt.io.objects.items() if key[0]==owner and (0xb9,1) in body]
        actual={'object_command_ids':object_reads,'selected_stable_command_ids':selected_reads,
            'native_end_validated':attempt.end['validated'],'native_packet_id':attempt.end['packet_id'],
            'same_packet_object_field_hex':alias[0][1][(0xb9,1)].hex(),
            'same_packet_local_sample_hex':attempt._local_sample.raw.hex(),
            'fresh_owners':[list(k) for k in case.source.keys[2]],
            'prepared_label':pair.prepared.content.label,'prepared_local_enabled':pair.prepared.content.local_enabled}
        self.fail('accepted current local field conflicting with another sampled native object alias: '+repr(actual))

    def test_callback_cannot_forge_old_local_bool_in_current_prepared(self):
        case=self.fixture()
        def callback(prepared,binding):
            self.assertIs(prepared.content.local_enabled,False)
            object.__setattr__(prepared.content,'local_enabled',True)
            object.__setattr__(binding,'_local_enabled',True)
        with self.assertRaisesRegex(Exception,'executor_incomplete') as denied:
            case.refresh(on_prepared=callback)
        self.assertIn('local_sample_prepared_disagrees',denied.exception.record['error']['message'])
        self.assertEqual(case.peer.ends,1)
        self.assertTrue(case.program._retired)

    def test_second_actual_owner_drift_fails_without_old_focus(self):
        case=self.fixture()
        alias=case.source.keys[2][1]
        args=tuple(map(str,alias))
        def drift(word,request):
            if word=='read' and request==args:
                case.peer.q(alias[2],alias[3]+8)
        case.peer.before=drift
        with self.assertRaisesRegex(Exception,'executor_incomplete'):
            case.refresh()
        self.assertEqual(case.peer.ends,0)
        self.assertFalse(case.calls)
        self.assertTrue(case.program._retired)

    def test_detached_public_ticket_cannot_reissue_options_authority(self):
        case=self.fixture()
        ticket=case.refresh()
        record=json.loads(json.dumps(ticket.to_record()))
        self.assertFalse(record['product_eligible'])
        self.assertFalse(record['lease_issued'])
        from native.current_literal_projection import refresh_literal_selected_projection
        with self.assertRaisesRegex(Exception,'exact_program_required'):
            refresh_literal_selected_projection(record,case.s,case.context,
                source_gate=lambda _:True,host_gate=lambda _:True,stop=lambda:False)
        self.assertIs(ticket.take().prepared.content.local_enabled,False)
        with self.assertRaisesRegex(Exception,'ticket_consumed_or_incomplete'):
            ticket.take()


class AliasRoleChecks(unittest.TestCase):
    def test_all_native_data_and_implicit_anchors(self):
        from native.current_options_local_enabled import _require_local_aliases
        address = 0x150002
        base = 0x140000
        for kind in ('heap','heap-owner','module','object-field','object-vptr'):
            with self.subTest(kind=kind):
                io=SimpleNamespace(session=SimpleNamespace(module_base=base),saved={},modules={},objects={})
                if kind == 'heap':
                    io.saved[(address-1,3,0x160000,address-1,3)]=bytes((0,1,0))
                elif kind == 'heap-owner':
                    # Byte at owner slot+2 equals 1 from 0x010000.
                    io.saved[(0x10000,1,address-2,0x10000,1)]=bytes(1)
                elif kind == 'module':
                    io.modules[(address-base-1,3)]=bytes((0,1,0))
                elif kind == 'object-field':
                    io.objects[(address-0x90,0x600,((0x8f,3),))]={(0x8f,3):bytes((0,1,0))}
                else:
                    # Byte at vptr+2 equals 1 for module_base+RVA=0x10000.
                    io.session.module_base=0x10000
                    io.objects[(address-2,0,((0x20,1),))]={(0x20,1):bytes(1)}
                _require_local_aliases(io,address,1)
                with self.assertRaisesRegex(ValueError,'selected_boolean_conflicting_alias'):
                    _require_local_aliases(io,address,0)
                # Adjacent independent data is not compared to this field.
                _require_local_aliases(io,address+0x1000,0)


class ReaderFallbackChecks(unittest.TestCase):
    def directory(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(directory.name)

    def test_options_cold_unsupported_can_use_original_fence_but_pins_still_gate(self):
        from native import test_current_menu_reader_projection as fixture
        from native import current_focus_children_recipe, current_focus_runtime_dependencies
        from native import current_focus_literal_metadata, current_focus_projection_cold
        from native import current_options_local_enabled
        from elite_access.menu_acquisition import CaptureControl
        from elite_access.product_provider import ProductContext
        from elite_access.observation_context import ContextIdentity,ObservationContext,ReviewedSource

        class Reader(fixture.Reader):
            def _invented_probe(self,guarded,**options):
                plan=fixture.Plan(guarded)
                self.plans.append(plan)
                result={'complete':True,'candidates':[{'details':{'menu_state':'supported_options'}}]}
                options['_current_projection_cold_sink'](SimpleNamespace(session=guarded),result,plan)
                options['read_fence_sink'](plan)
                return result

            def _convert(self,result,*,context,expected_module_base,_local_fence):
                assert _local_fence is self.plans[-1]
                return self.prepared_value

            def _load_module(self,name):
                known={
                    'native.current_focus_children_recipe':('FocusChildrenUnsupported',current_focus_children_recipe),
                    'native.current_focus_runtime_dependencies':('RuntimeDependenciesUnsupported',current_focus_runtime_dependencies),
                    'native.current_focus_literal_metadata':('LiteralMetadataUnsupported',current_focus_literal_metadata),
                    'native.current_focus_projection_cold':('ProjectionColdUnsupported',current_focus_projection_cold),
                }
                if name == 'native.current_options_local_enabled':
                    return current_options_local_enabled
                result=super()._load_module(name)
                if name in known:
                    exception,module=known[name]
                    setattr(result,exception,getattr(module,exception))
                return result

            def compile(self,descriptor,literal,report,*,context):
                raise current_options_local_enabled.OptionsLocalUnsupported('fixture_unsupported_shape')

        reader=Reader(self.directory())
        self.addCleanup(reader.close)
        reader._menu_options_focus_refresh=reader._menu_local_enabled=True
        reader.prepared_value.scope='supported_options'
        c=ProductContext(fixture.BUILD,'fixture',1,9,99,'C:/fixture/game.exe')
        control=CaptureControl(threading.Event(),threading.Event(),100,clock=lambda:0.0)
        channel=object()
        host=lambda:None
        obs=ObservationContext(ContextIdentity(c.build_id,c.session_id,'options-review'),
            ReviewedSource('fixture','a'*64,'b'*64,'fixture'),channel=channel,
            ttl_ns=1_500_000_000,max_fence_span_ns=1_500_000_000,
            verify_fence=lambda request:reader.verify(request,control,host_check=host),clock_ns=lambda:0)
        reader.bind_observation_context(obs)
        reader.prepare(c,control,host_check=host)
        self.assertIsNone(reader._projection_program)
        self.assertTrue(obs.validate(obs.begin_observation(channel=channel),channel=channel).accepted)
        self.assertEqual(reader.plans[-1].checks,1)
        reader.after_pins=lambda n: (_ for _ in ()).throw(ValueError('source_changed'))
        self.assertFalse(obs.validate(obs.begin_observation(channel=channel),channel=channel).accepted)
        self.assertTrue(reader.plans[-1].retired)
        self.assertIsNone(reader.prepared)
        self.assertIsNone(obs.current())

    def test_options_failed_fast_never_returns_old_true_plain_certificate(self):
        from native import current_literal_projection
        from native.current_menu_reader import _InitialFocusCheck
        from native.test_current_menu_reader import Reader
        from elite_access.menu_acquisition import CaptureControl
        from elite_access.observation_context import ContextIdentity,ObservationContext,ReviewedSource
        case=candidate_tests.OptionsFocusRefreshTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        r=Reader(self.directory())
        self.addCleanup(r._clear_prepared)
        r._menu_options_focus_refresh=r._menu_local_enabled=True
        r.guarded,r.context,r._projection_program=case.s,case.context,case.program
        r.plan=case.program._recipe._fence
        r.prepared=case.program._descriptor._cold_prepared
        r._local_enabled_pair=(r.plan,r.prepared,r.guarded)
        r._initial_focus=_InitialFocusCheck(r.plan,r.prepared,case.program,r.context,r.guarded)
        r.plan.check=Mock(return_value={'complete':True})
        r._load_module=lambda name:current_literal_projection
        r.output=r.project
        channel=object()
        control=CaptureControl(threading.Event(),threading.Event(),2,clock=lambda:case.s.now)
        obs=ObservationContext(ContextIdentity(r.context.build_id,r.context.session_id,'options-review'),
            ReviewedSource('fixture','a'*64,'b'*64,'fixture'),channel=channel,
            ttl_ns=1_500_000_000,max_fence_span_ns=1_500_000_000,
            verify_fence=lambda request:r.verify(request,control,host_check=lambda:None),
            clock_ns=lambda:int(case.s.now*1_000_000_000))
        r.bind_observation_context(obs)
        validate=lambda:obs.validate(obs.begin_observation(channel=channel),channel=channel)
        first=validate()
        self.assertTrue(first.accepted,first)
        self.assertIs(first.current.content.local_enabled,True)
        case.moved()
        case.peer.put(case.source.keys[2][0][0],bytes([2]))
        second=validate()
        self.assertFalse(second.accepted,second)
        self.assertFalse(obs.lease_is_current(first.current.lease))
        self.assertIsNone(r.prepared)
        self.assertIsNone(obs.current())
        self.assertTrue(case.program._retired)



if __name__ == '__main__':
    unittest.main()
