"""Independent integrated constructor and retirement checks."""
import unittest
from copy import copy

from native.test_current_children_recipe import Fixture
from native.current_cold_source_guard import seal_cold_source
from native.current_children_recipe import ChildrenUnsupported
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe, _ISSUER, FocusChildrenUnsupported


class Independent(unittest.TestCase):
    def make(self, f, guard):
        return _IntegratedFocusChildrenRecipe(_ISSUER, io=f.cold, fence=f.fence,
            context=f.context, base=None, partitions=(), segments=(), objects=(),
            modules=(), protected=(), counts={}, source_count=f.cold.count,
            _shared_source=guard)

    def test_mutation_before_integrated_construction(self):
        f=Fixture(); g=seal_cold_source(f.cold, f.fence)
        key=next(iter(f.cold.saved)); raw=f.cold.saved[key]
        f.cold.saved[key]=bytes([raw[0]^1])+raw[1:]
        with self.assertRaisesRegex(ChildrenUnsupported, "source_content_or_type_changed"):
            self.make(f,g)

    def test_session_replacement_rejected_at_constructor(self):
        f=Fixture(); g=seal_cold_source(f.cold, f.fence)
        f.cold.session=copy(f.cold.session)
        with self.assertRaisesRegex(ChildrenUnsupported, "source_identity_changed"):
            self.make(f,g)

    def test_retirement_rejected_before_owner_acceptance(self):
        f=Fixture(); g=seal_cold_source(f.cold, f.fence)
        r=self.make(f,g); f.fence.retire()
        with self.assertRaisesRegex(FocusChildrenUnsupported, "source_fence_context_or_retirement_changed"):
            r._require_owner(f.cold.session,f.context)
