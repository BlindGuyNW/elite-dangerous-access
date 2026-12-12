"""Exact-type, order and mutation regressions for the sealed comparators."""
from dataclasses import replace
from unittest import TestCase

from native.current_focus_literal_metadata import _Literal, _role_snapshot, _roles_match
from native.current_literal_projection import _ledger, _ledger_matches
from native.module_watch import ModuleWatchReads
from native import test_current_options_focus_refresh as options_tests


def io_fixture():
    io=object.__new__(ModuleWatchReads)
    io.count=5
    io.saved={(1,1,8,1,1):b'a', (2,1,16,2,1):b'b'}
    io.modules={(3,1):b'c',(4,1):b'd'}
    io.objects={(32,40,((1,1),(2,1))):{(1,1):b'e',(2,1):b'f'}}
    return io


def typed_copy(entries):
    return {tuple(list(k)):memoryview(v).tobytes() for k,v in entries.items()}


class LiteralSnapshotComparisonTests(TestCase):
    def test_typed_equal_rebuilt_maps_are_accepted(self):
        io=io_fixture()
        snapshot=_ledger(io)
        io.saved=typed_copy(io.saved)
        io.modules=typed_copy(io.modules)
        io.objects={tuple(list(key)):typed_copy(fields) for key,fields in io.objects.items()}
        self.assertEqual(_ledger(io),snapshot)
        self.assertTrue(_ledger_matches(io,snapshot))

    def test_each_ledger_kind_type_order_and_content_change_rejected(self):
        for mutation in ('heap_order','heap_raw','heap_numeric','heap_subclass','module_numeric',
                         'module_order','object_fields','object_key','object_raw','count','container'):
            with self.subTest(mutation=mutation):
                io=io_fixture()
                snapshot=_ledger(io)
                if mutation=='heap_order':
                    io.saved=dict(reversed(tuple(io.saved.items())))
                elif mutation=='heap_raw':
                    key=next(iter(io.saved));io.saved[key]=bytearray(io.saved[key])
                elif mutation=='heap_numeric':
                    (key,value),*tail=io.saved.items()
                    io.saved={((float(key[0]),)+key[1:]):value,**dict(tail)}
                elif mutation=='heap_subclass':
                    class IntSubclass(int):pass
                    (key,value),*tail=io.saved.items()
                    io.saved={((IntSubclass(key[0]),)+key[1:]):value,**dict(tail)}
                elif mutation=='module_numeric':
                    io.modules={(float(rva),size):raw for (rva,size),raw in io.modules.items()}
                elif mutation=='module_order':
                    io.modules=dict(reversed(tuple(io.modules.items())))
                elif mutation=='object_fields':
                    key=next(iter(io.objects))
                    io.objects[key]=dict(reversed(tuple(io.objects[key].items())))
                elif mutation=='object_key':
                    (a,vt,fields),=io.objects
                    io.objects={(a,vt,((True,1),fields[1])):io.objects[(a,vt,fields)]}
                elif mutation=='object_raw':
                    key=next(iter(io.objects));io.objects[key][(1,1)]=b'X'
                elif mutation=='count':
                    io.count=5.0
                else:
                    class DictSubclass(dict):pass
                    io.saved=DictSubclass(io.saved)
                try:
                    same_as_before=_ledger(io)==snapshot
                except ValueError:
                    same_as_before=False
                self.assertFalse(same_as_before)
                self.assertFalse(_ledger_matches(io,snapshot))

    def test_role_comparison_matches_previous_exact_snapshot(self):
        role=_Literal(1,((1,40,8,1,40),),bytes(40),(2,1,16,2,1),b'x','{}')
        expected=_role_snapshot((role,))
        equal=replace(role,owners=(tuple(list(role.owners[0])),),char_key=tuple(list(role.char_key)))
        self.assertEqual(_role_snapshot((equal,)),expected)
        self.assertTrue(_roles_match((equal,),expected))
        for field,value in (('node',True),('node',1.0),('owners',((True,40,8,1,40),)),
                            ('char_key',(2.0,1,16,2,1)),('header',bytearray(40)),
                            ('parser_proofs_json','[]'),('literal',b'y')):
            with self.subTest(field=field,value=value):
                record=replace(role,**{field:value})
                try:
                    same_as_before=_role_snapshot((record,))==expected
                except ValueError:
                    same_as_before=False
                self.assertFalse(same_as_before)
                self.assertFalse(_roles_match((record,),expected))


class LiteralSnapshotBoundaryTests(TestCase):
    setUp=options_tests.OptionsFocusRefreshTests.setUp
    refresh=options_tests.OptionsFocusRefreshTests.refresh
    moved=options_tests.OptionsFocusRefreshTests.moved

    def test_mutation_from_take_source_gate_is_rejected_before_pair(self):
        ticket=None
        def source(stage):
            if stage=='take':
                io=ticket._attempt.io
                (key,raw),*rest=io.saved.items()
                io.saved={(float(key[0]),*key[1:]):raw,**dict(rest)}
            return True
        self.moved()
        ticket=self.refresh(source_gate=source)
        with self.assertRaisesRegex(ValueError,'proof_source_or_operation_disagrees'):
            ticket.take()
        self.assertTrue(self.program._retired)

    def test_mutation_after_callback_is_rejected_by_role_comparison(self):
        self.moved()
        def callback(*args):
            role=self.cap._roles[0]
            owners=tuple((float(key[0]),*key[1:]) for key in role.owners)
            object.__setattr__(role,'owners',owners)
        with self.assertRaisesRegex(ValueError,'executor_incomplete') as caught:
            self.refresh(on_prepared=callback)
        self.assertRegex(caught.exception.record['error']['message'],
                         'proof_source_or_operation_disagrees|composition_changed')
        self.assertTrue(self.program._retired)
        self.assertEqual(self.peer.ends,1)
