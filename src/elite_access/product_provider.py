"""Typed connection point for automatic, current-process menu discovery.

There is deliberately no provider selector, address, enrollment or snapshot
argument in the product CLI. A production provider must be wired in code after
its semantic and supervised-cleanup contracts have been verified.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ProductContext:
    build_id: str
    session_id: str
    generation: int
    pid: int
    creation: int
    executable: str

    @classmethod
    def current(cls, build_id: str, session_id: str, generation: int, identity: dict):
        if (not build_id or not session_id or type(generation) is not int or generation < 1
                or type(identity.get('pid')) is not int or identity['pid'] <= 0
                or type(identity.get('creation')) is not int or identity['creation'] <= 0
                or not isinstance(identity.get('path'), str) or not identity['path']):
            raise ValueError('제품 관측의 현재 빌드·세션·프로세스 신원이 필요합니다.')
        return cls(build_id, session_id, generation, identity['pid'], identity['creation'], identity['path'])


@dataclass(frozen=True)
class MenuObservation:
    context: ProductContext
    kind: str
    payload: dict
    received_at: str


@dataclass(frozen=True)
class ProviderStopProof:
    # These fields describe this provider's resources, not the game's exit or
    # user acceptance. An instrumented implementation must derive restoration
    # from the existing supervised result validator, never a helper boolean.
    instrumentation_used: bool = False
    no_attach_verified: bool = False
    restoration_verified: bool = False
    recovery_required: bool = True
    pending_jobs: int = 0
    detail: str = 'unverified'

    @property
    def complete(self) -> bool:
        flags = (self.instrumentation_used, self.no_attach_verified,
                 self.restoration_verified, self.recovery_required)
        return (all(type(value) is bool for value in flags)
                and type(self.pending_jobs) is int and self.pending_jobs == 0
                and not self.recovery_required
                and ((not self.instrumentation_used and self.no_attach_verified and not self.restoration_verified)
                     or (self.instrumentation_used and self.restoration_verified and not self.no_attach_verified)))


class MenuProvider(Protocol):
    def start(self, context: ProductContext, *, owned_handle, stop) -> None: ...
    def status(self) -> dict: ...
    def poll(self) -> list[MenuObservation]: ...
    def stop(self) -> ProviderStopProof: ...


@dataclass
class UnavailableMenuProvider:
    """No process access or instrumentation; no product menu claim."""
    context: ProductContext | None = field(default=None, init=False)

    def start(self, context: ProductContext, *, owned_handle, stop) -> None:
        self.context = context

    def status(self) -> dict:
        return {'ready': False, 'product_eligible': False,
                'reason': 'automatic_menu_provider_not_implemented',
                'text': '자동 메뉴 안내는 아직 준비되지 않았습니다.'}

    def poll(self) -> list[MenuObservation]:
        return []

    def stop(self) -> ProviderStopProof:
        self.context = None
        return ProviderStopProof(no_attach_verified=True, recovery_required=False,
                                 detail='provider_did_not_open_or_instrument_game')
