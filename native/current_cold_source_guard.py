"""Exact sealed cold-ledger equality; never reuses native current samples.

The original compiler validates the entire source once. Every later check still
compares every mutable container and its typed content. Identity is a shortcut
only for recursively immutable values, never for dictionaries. This is a local
trusted-host invariant, not a boundary against hostile Python/ctypes code.
"""
from dataclasses import dataclass
from native.current_children_recipe import _program, ChildrenUnsupported
from native.current_read_fence import CurrentReadFence
from native.module_watch import ModuleWatchReads

_ISSUER = object()

def fail(reason):
    raise ChildrenUnsupported('sealed_cold_source_' + reason)

@dataclass(frozen=True)
class _Frozen:
    kind: type
    original: object
    children: tuple
    immutable: bool

_LEAF_TYPES = (int, str, bytes, type(None))


def _freeze(value, depth=0):
    if depth > 24:
        fail('nesting_limit')
    kind = type(value)
    if kind in _LEAF_TYPES:
        return _Frozen(kind, value, (), True)
    if kind in (tuple, frozenset):
        ordered = tuple(sorted(value)) if kind is frozenset else value
        # A flat, recursively immutable key or range can retain its exact
        # tuple. Replacement tuples still receive element-wise type checks.
        # Preserve the original 24-level validation even on this path.
        if depth < 24 and all(type(item) in _LEAF_TYPES for item in ordered):
            return _Frozen(kind, value, (), True)
        children = tuple(_freeze(item, depth + 1) for item in ordered)
        return _Frozen(kind, value, children, all(item.immutable for item in children))
    if kind is dict:
        children = tuple((_freeze(key, depth + 1), _freeze(item, depth + 1))
                         for key, item in value.items())
        return _Frozen(kind, value, children, False)
    fail('unsupported_source_type')

def _same(value, frozen):
    kind = type(value)
    if kind is not frozen.kind:
        return False
    if frozen.immutable and value is frozen.original:
        return True
    if kind in (int, str, bytes, type(None)):
        return value == frozen.original
    if kind in (tuple, frozenset):
        if len(value) != len(frozen.original):
            return False
        try:
            ordered = tuple(sorted(value)) if kind is frozenset else value
            if not frozen.children:
                original = tuple(sorted(frozen.original)) if kind is frozenset else frozen.original
                return all(type(item) is type(expected) and item == expected
                           for item, expected in zip(ordered, original))
            return all(_same(item, expected) for item, expected in zip(ordered, frozen.children))
        except (TypeError, ValueError):
            return False
    if kind is dict:
        if len(value) != len(frozen.children):
            return False
        # Inspect EVERY ordered mutable dictionary cell on EVERY check.
        # This is exactly _same's existing typed immutable-identity fast path,
        # inlined only to avoid two recursive calls for unchanged cells.
        for (key, item), (expected_key, expected_item) in zip(value.items(), frozen.children):
            if not (type(key) is expected_key.kind and expected_key.immutable
                    and key is expected_key.original):
                if not _same(key, expected_key):
                    return False
            if not (type(item) is expected_item.kind and expected_item.immutable
                    and item is expected_item.original):
                if not _same(item, expected_item):
                    return False
        return True
    return False

def _frame(io, fence):
    text = fence.text_refresh
    return (io.saved, io.objects, io.modules, io.session.module_size, fence._requests,
            getattr(fence, '_hmenu_dispatch_record', None),
            None if text is None else text.baseline_saved,
            frozenset() if text is None else text.dynamic_keys)

class _ColdSourceGuard:
    def __init__(self, issuer, io, fence):
        if issuer is not _ISSUER:
            fail('private_issuer_required')
        if type(io) is not ModuleWatchReads or type(fence) is not CurrentReadFence:
            fail('exact_source_required')
        _program(io, fence)  # Keep the original complete compiler/shape validation.
        self._io, self._fence, self._session, self._text = io, fence, io.session, fence.text_refresh
        self._snapshot = _freeze(_frame(io, fence))
        self.require(io, fence)

    def require(self, io, fence):
        if (io is not self._io or fence is not self._fence or io.session is not self._session
                or fence.text_refresh is not self._text):
            fail('source_identity_changed')
        if not _same(_frame(io, fence), self._snapshot):
            fail('source_content_or_type_changed')

def seal_cold_source(io, fence):
    return _ColdSourceGuard(_ISSUER, io, fence)
