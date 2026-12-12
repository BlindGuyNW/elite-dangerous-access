"""Reuse only a fully checked cold partition calculation, never current reads."""
from collections import Counter
from native.current_cold_source_guard import _freeze,_same
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe,_ChildrenPartition
from native.current_focus_recipe import _CurrentFocusRecipe,_Role
from native.current_children_recipe import _ChildrenRecipe,_KeyRole,ChildrenUnsupported
from native.current_read_fence import _Object,CurrentReadFence
from native.current_text_fence import CurrentTextFence
from native.module_watch import ModuleWatchReads

_ISSUER=object()


def fail(reason):
    from native.current_focus_runtime_dependencies import fail as reject
    reject('partition_guard_'+reason)


def exact(value,kind):
    if type(value) is not kind:fail('source_field_type_changed')
    return value


def _frame(cap):
    """Every input read by aliases/delegation, plus retained compiled owners.

    Dataclass objects are never passed to _freeze/_same: each is checked for its
    exact class and projected afresh into independently frozen primitive fields.
    Mutable dictionaries are always compared by contents, including nested data.
    """
    from native.current_focus_runtime_dependencies import LOCK_RVA
    original=exact(cap._original,_IntegratedFocusChildrenRecipe)
    io=exact(original._io,ModuleWatchReads);fence=exact(original._fence,CurrentReadFence)
    base=exact(original._base_recipe,_CurrentFocusRecipe)
    children=[]
    for part in exact(original._children,tuple):
        exact(part,_ChildrenPartition);child=exact(part.recipe,_ChildrenRecipe)
        roles=[]
        for role in exact(child._roles,tuple):
            exact(role,_KeyRole)
            roles.append((role.old_request,role.role,role.wrapper,role.expected))
        children.append((part.index,part.keys,tuple(roles)))
    objects=[]
    for obj in exact(original._objects,tuple):
        exact(obj,_Object)
        # address+0..8 is the implicit object vptr footprint even without a
        # (0,8) field. Preserve vtable and expected field bytes independently.
        objects.append((obj.address,obj.vtable_rva,obj.fields,obj.expected))
    focus=[]
    for role in exact(base._roles,tuple):
        exact(role,_Role)
        focus.append((role.name,role.address,role.size,role.owner_slot,role.owner,role.expected))
    text=exact(base._text_refresh,CurrentTextFence)
    return (cap._field,cap._node,cap._chars,cap._old_node_raw,cap._old_chars_raw,
        cap._source_keys,cap._proof_json,
        io.saved,io.modules,io.objects,io.count,original._source_count,
        io.session.module_base,io.session.module_size,LOCK_RVA,
        tuple(children),tuple(objects),original._modules,tuple(focus),
        text.baseline_other_exact_ranges,original._protected)


class _RuntimePartitionGuard:
    def __init__(self,issuer,cap):
        if issuer is not _ISSUER:fail('private_issuer_required')
        from native.current_focus_runtime_dependencies import (_RuntimeDependencies,_source_aliases,
            _protection_delegation,_ISSUER as runtime_issuer)
        if type(cap) is not _RuntimeDependencies or cap._issuer is not runtime_issuer:fail('private_runtime_required')
        original=cap._original
        original._require_owner(original._io.session,cap._context)
        io=original._io
        # Preserve the original complete checks at issue time, including the
        # exact original-key lookup and delegated-key set consistency.
        for key,raw in cap._source_keys:
            if io.saved.get(key)!=raw:fail('source_key_changed_at_issue')
        if set(k for k,_ in cap._source_keys)!=set(cap._field_keys+(cap._node,cap._chars)):
            fail('source_role_keyset_changed_at_issue')
        _source_aliases(io,tuple(k for k,_ in cap._source_keys))
        removed=_protection_delegation(original,cap._field_keys,cap._node,cap._chars)
        self._cap,self._original,self._io,self._fence,self._session=cap,original,io,original._fence,io.session
        self._base,self._text=original._base_recipe,original._base_recipe._text_refresh
        self._children=tuple(p.recipe for p in original._children)
        self._removed=tuple(removed.items()) # Counter data has no shared mutable alias.
        try:self._snapshot=_freeze(_frame(cap))
        except ChildrenUnsupported:fail('unsupported_source_type_at_issue')
        self.require(cap)
    def require(self,cap):
        original=cap._original
        if (cap is not self._cap or original is not self._original or original._io is not self._io or
                original._fence is not self._fence or original._io.session is not self._session or
                original._base_recipe is not self._base or self._base._text_refresh is not self._text or
                type(original._children) is not tuple or
                tuple(p.recipe for p in original._children)!=self._children):
            fail('source_identity_changed')
        if not _same(_frame(cap),self._snapshot):fail('source_content_or_type_changed')
    def removals(self,cap):
        self.require(cap)
        return Counter(dict(self._removed))


def seal_runtime_partition(cap):return _RuntimePartitionGuard(_ISSUER,cap)
