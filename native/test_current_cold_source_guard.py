import copy, struct, unittest
from dataclasses import replace
from native.current_cold_source_guard import _freeze, _same, seal_cold_source
from native.current_children_recipe import _program, ChildrenUnsupported
from native.fixtures.current_focus_children_test_fixture import whole_fixture as fixture

class GuardTests(unittest.TestCase):
    def test_immutable_identity_and_equal_copy_both_pass(self):
        s, c, recipe = fixture()
        io, fence = recipe._io, recipe._fence
        _program(io, fence)
        recipe._require_owner(s, c)
        io.saved = dict(io.saved)
        io.objects = copy.deepcopy(io.objects)
        io.modules = dict(io.modules)
        fence._requests = copy.deepcopy(fence._requests)
        _program(io, fence)
        recipe._require_owner(s, c)

    def test_mutable_descendants_never_use_identity_shortcut(self):
        original = (('immutable', b'x'), {'nested': {(8, 4): b'abcd'}})
        snapshot = _freeze(original)
        self.assertTrue(_same(original, snapshot))
        original[1]['nested'][8, 4] = b'abce'
        self.assertFalse(_same(original, snapshot))

    def test_equal_but_wrong_leaf_types_reject(self):
        for original, changed in (((1,), (True,)), ((1,), (1.0,)),
                                  (b'abc', bytearray(b'abc')), ({1: b'a'}, {True: b'a'}),
                                  (frozenset({(1,)}), frozenset({(True,)}))):
            with self.subTest(original=original):
                self.assertFalse(_same(changed, _freeze(original)))

    def test_raw_program_and_text_mutations_reject(self):
        for mode in ('saved', 'missing', 'extra', 'module', 'object', 'fence', 'text'):
            with self.subTest(mode=mode):
                s, c, recipe = fixture()
                io, fence = recipe._io, recipe._fence
                if mode == 'saved':
                    key = next(iter(io.saved)); io.saved[key] = bytes(len(io.saved[key]))
                elif mode == 'missing':
                    io.saved.pop(next(iter(io.saved)))
                elif mode == 'extra':
                    io.saved[(0x400000, 1, 0x500000, 0x400000, 1)] = b'A'
                elif mode == 'module':
                    key = next(iter(io.modules)); io.modules[key] = b'x' * len(io.modules[key])
                elif mode == 'object':
                    values = next(iter(io.objects.values())); key = next(iter(values)); values[key] = b'x' * len(values[key])
                elif mode == 'fence':
                    fence._requests = fence._requests[:-1]
                else:
                    fence.text_refresh = replace(fence.text_refresh, baseline_saved=())
                with self.assertRaises((ChildrenUnsupported, ValueError)):
                    _program(io, fence)
                with self.assertRaises(ValueError):
                    recipe._require_owner(s, c)

    def test_equal_dict_reorder_and_module_size_reject(self):
        for mode in ('order', 'module_size'):
            s, c, recipe = fixture()
            if mode == 'order':
                recipe._io.saved = dict(reversed(tuple(recipe._io.saved.items())))
            else:
                s.module_size += 1
            with self.assertRaises(ValueError):
                recipe._require_owner(s, c)

    def test_joint_ledger_and_compiled_plan_edit_does_not_reseal(self):
        s, c, recipe = fixture()
        io, fence = recipe._io, recipe._fence
        key = next(k for k, v in io.saved.items() if len(v) == 1)
        io.saved[key] = b'Z'
        from native.current_read_fence import CurrentReadFence
        heap, objects, modules = CurrentReadFence._compile(io, excluded=fence.text_refresh.dynamic_keys)
        fence._requests = (tuple(('module', (rva, len(raw)), raw, len(raw)) for rva, raw in modules)
            + tuple(('read', row.request, row.expected, len(row.expected)) for row in heap)
            + tuple(('object', (row.address, row.vtable_rva, row.fields), dict(zip(row.fields, row.expected)),
                     sum(map(len, row.expected))) for row in objects))
        object.__setattr__(fence.text_refresh, 'baseline_saved', tuple(io.saved.items()))
        _program(io, fence)
        # A joint rewrite accepted by old reconstruction still cannot reseal
        # the original issued snapshot. This is a stricter local invariant.
        with self.assertRaises(ValueError):
            recipe._require_owner(s, c)

    def test_identity_replacement_and_retirement_reject(self):
        for mode in ('io', 'fence', 'text', 'retire', 'count'):
            with self.subTest(mode=mode):
                s, c, recipe = fixture()
                if mode == 'io': recipe._io = copy.copy(recipe._io)
                elif mode == 'fence': recipe._fence = copy.copy(recipe._fence)
                elif mode == 'text': recipe._fence.text_refresh = replace(recipe._fence.text_refresh)
                elif mode == 'retire': recipe._fence.retire()
                else: recipe._io.count += 1
                with self.assertRaises(ValueError): recipe._require_owner(s, c)

    def test_invalid_initial_raw_type_is_rejected_by_original_compiler(self):
        s, c, recipe = fixture()
        key = next(iter(recipe._io.saved))
        recipe._io.saved[key] = bytearray(recipe._io.saved[key])
        with self.assertRaises(ValueError): seal_cold_source(recipe._io, recipe._fence)
