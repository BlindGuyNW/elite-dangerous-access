"""Process ownership evidence and exact-handle recovery primitives for Windows.

OwnedProcessHandle retains the capability acquired from a verified launch or
an original child handle. ProcessExitWitness remains a read-only observer.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as W
from dataclasses import dataclass
from enum import Enum
import json
import math
import os
from pathlib import Path
import subprocess
import threading

from . import windows as win
from .i18n import pick


def same_identity(left: dict | None, right: dict | None) -> bool:
    return bool(left and right and left.get('pid') == right.get('pid')
                and left.get('creation') == right.get('creation')
                and isinstance(left.get('path'), str) and isinstance(right.get('path'), str)
                and left['path'].casefold() == right['path'].casefold())


class ProcessExitWitness:
    """Retain one identity-verified handle; failed queries never prove exit.

    This grants no termination authority and sends no input. Holding the same
    handle prevents PID reuse or a later access-denied lookup from being
    mistaken for completion of the observed process.
    """

    def __init__(self, target: dict):
        if os.name != 'nt':
            raise RuntimeError('프로세스 종료 확인은 Windows에서만 지원합니다.')
        if (type(target.get('pid')) is not int or target['pid'] <= 0
                or type(target.get('creation')) is not int or target['creation'] <= 0
                or not isinstance(target.get('path'), str) or not target['path']):
            raise ValueError('종료 확인 대상의 신원이 유효하지 않습니다.')
        self.identity = {key: target[key] for key in ('pid', 'creation', 'path')}
        self._kernel = win.kernel
        self._kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
        self._kernel.WaitForSingleObject.restype = W.DWORD
        self._handle = self._kernel.OpenProcess(0x1000 | 0x00100000, False, target['pid'])
        if not self._handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            creation, exited, kern, usr = W.FILETIME(), W.FILETIME(), W.FILETIME(), W.FILETIME()
            path = ctypes.create_unicode_buffer(32768)
            size = W.DWORD(len(path))
            if (not self._kernel.GetProcessTimes(self._handle, ctypes.byref(creation), ctypes.byref(exited),
                                                ctypes.byref(kern), ctypes.byref(usr))
                    or not self._kernel.QueryFullProcessImageNameW(self._handle, 0, path, ctypes.byref(size))):
                raise RuntimeError('종료 확인 핸들의 프로세스 신원을 확인하지 못했습니다.')
            actual = {'pid': target['pid'], 'creation': (creation.dwHighDateTime << 32) | creation.dwLowDateTime,
                      'path': path.value}
            if not same_identity(actual, self.identity):
                raise RuntimeError('종료 확인 대상의 프로세스 신원이 변경됐습니다.')
        except Exception:
            self._kernel.CloseHandle(self._handle)
            self._handle = None
            raise

    def probe(self) -> dict:
        result = {'identity': self.identity.copy(), 'status': 'unknown', 'running': None,
                  'method': 'verified_handle_wait', 'handle_verified': self._handle is not None,
                  'signaled': None, 'exit_code': None}
        if self._handle is None:
            return {**result, 'error': 'witness_handle_closed'}
        waited = self._kernel.WaitForSingleObject(self._handle, 0)
        if waited == 0x102:  # WAIT_TIMEOUT: the retained process object is not signaled.
            return {**result, 'status': 'running', 'running': True, 'signaled': False}
        if waited != 0:  # WAIT_FAILED and any unexpected result are not exit evidence.
            return {**result, 'error': 'process_wait_failed', 'wait_result': waited,
                    'winerror': ctypes.get_last_error()}
        result['signaled'] = True
        code = W.DWORD()
        if not self._kernel.GetExitCodeProcess(self._handle, ctypes.byref(code)):
            return {**result, 'error': 'exit_code_unavailable', 'winerror': ctypes.get_last_error()}
        return {**result, 'status': 'exited', 'running': False, 'exit_code': code.value}

    def close(self):
        if self._handle is not None:
            if not self._kernel.CloseHandle(self._handle):
                raise ctypes.WinError(ctypes.get_last_error())
            self._handle = None


_PROCESS_TERMINATE = 0x0001
_PROCESS_VM_READ = 0x0010
_PROCESS_QUERY_INFORMATION = 0x0400
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_PROCESS_OBSERVE_ACCESS = _PROCESS_QUERY_INFORMATION | _SYNCHRONIZE
_WAIT_TIMEOUT = 0x102
_STATUS_PROCESS_IS_TERMINATING = 0xc000010a


class _ObjectBasicInformation(ctypes.Structure):
    # PUBLIC_OBJECT_BASIC_INFORMATION, Windows SDK winternl.h. No private fields
    # or process addresses are inspected; only this handle's GrantedAccess.
    _fields_ = [('Attributes', W.ULONG), ('GrantedAccess', W.DWORD),
                ('HandleCount', W.ULONG), ('PointerCount', W.ULONG),
                ('Reserved', W.ULONG * 10)]


def _owned_process_api():
    """Use private function objects; do not change windows.kernel signatures."""
    if os.name != 'nt':
        raise RuntimeError('보유 프로세스 핸들은 Windows에서만 지원합니다.')
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    declarations = {
        'GetCurrentProcess': ([], W.HANDLE),
        'OpenProcess': ([W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
        'DuplicateHandle': ([W.HANDLE, W.HANDLE, W.HANDLE, ctypes.POINTER(W.HANDLE),
                             W.DWORD, W.BOOL, W.DWORD], W.BOOL),
        'CloseHandle': ([W.HANDLE], W.BOOL),
        'GetProcessId': ([W.HANDLE], W.DWORD),
        'GetProcessTimes': ([W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4, W.BOOL),
        'QueryFullProcessImageNameW': ([W.HANDLE, W.DWORD, W.LPWSTR,
                                       ctypes.POINTER(W.DWORD)], W.BOOL),
        'WaitForSingleObject': ([W.HANDLE, W.DWORD], W.DWORD),
        'GetExitCodeProcess': ([W.HANDLE, ctypes.POINTER(W.DWORD)], W.BOOL),
        'TerminateProcess': ([W.HANDLE, W.UINT], W.BOOL),
    }
    for name, (arguments, result) in declarations.items():
        function = getattr(api, name)
        function.argtypes, function.restype = arguments, result
    api._object_api = ctypes.WinDLL('ntdll', use_last_error=True)
    api.NtQueryObject = api._object_api.NtQueryObject
    api.NtQueryObject.argtypes = [W.HANDLE, W.ULONG, ctypes.c_void_p, W.ULONG,
                                  ctypes.POINTER(W.ULONG)]
    api.NtQueryObject.restype = ctypes.c_long
    # Optional: the ordinary capability/Win32 path remains usable if this
    # export is unavailable. The explicit native request then fails closed.
    api.NtTerminateProcess = getattr(api._object_api, 'NtTerminateProcess', None)
    if api.NtTerminateProcess is not None:
        api.NtTerminateProcess.argtypes = [W.HANDLE, ctypes.c_int32]
        api.NtTerminateProcess.restype = ctypes.c_int32
    return api


def _owned_identity(target: dict) -> dict:
    if (not isinstance(target, dict)
            or type(target.get('pid')) is not int or not 0 < target['pid'] <= 0xffffffff
            or type(target.get('creation')) is not int or not 0 < target['creation'] < 1 << 64
            or not isinstance(target.get('path'), str) or not target['path']
            or '\0' in target['path']):
        raise ValueError('프로세스의 PID·생성 시각·경로가 유효하지 않습니다.')
    return {key: target[key] for key in ('pid', 'creation', 'path')}


def _owned_rights(termination: bool, read_memory: bool) -> int:
    if type(termination) is not bool or type(read_memory) is not bool:
        raise ValueError('프로세스 핸들 권한은 명시적인 bool 값이어야 합니다.')
    return (_PROCESS_OBSERVE_ACCESS | (_PROCESS_TERMINATE if termination else 0)
            | (_PROCESS_VM_READ if read_memory else 0))


class _OwnerQueryAPI(Enum):
    GET_PROCESS_ID = 'GetProcessId'
    GET_PROCESS_TIMES = 'GetProcessTimes'


def _owner_query_error(api):
    error = ctypes.WinError(ctypes.get_last_error())
    error._owner_query_api = api
    return error


def _handle_pid_creation(api, handle: int) -> tuple[int, int]:
    pid = api.GetProcessId(handle)
    if not pid:
        raise _owner_query_error(_OwnerQueryAPI.GET_PROCESS_ID)
    creation, exited, kernel, user = (W.FILETIME() for _ in range(4))
    if not api.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exited),
                               ctypes.byref(kernel), ctypes.byref(user)):
        raise _owner_query_error(_OwnerQueryAPI.GET_PROCESS_TIMES)
    return pid, (creation.dwHighDateTime << 32) | creation.dwLowDateTime


def _handle_image_path(api, handle: int) -> str:
    path, length = ctypes.create_unicode_buffer(32768), W.DWORD(32768)
    if not api.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length)):
        raise ctypes.WinError(ctypes.get_last_error())
    return path.value


def _handle_identity(api, handle: int) -> dict:
    pid, creation = _handle_pid_creation(api, handle)
    return _owned_identity({'pid': pid, 'creation': creation, 'path': _handle_image_path(api, handle)})


class _RunningOwnerStage(Enum):
    CAPABILITY_UNVERIFIED = 'capability_unverified'
    PID_CREATION_QUERY_FAILED = 'pid_creation_query_failed'
    PID_CREATION_MISMATCH = 'pid_creation_mismatch'
    IMAGE_QUERY_FAILED = 'image_query_failed'
    IMAGE_PATH_MISMATCH = 'image_path_mismatch'


class _TerminalRecheck(Enum):
    NOT_ATTEMPTED = 'not_attempted'
    STILL_RUNNING = 'still_running'
    WAIT_FAILED = 'wait_failed'
    EXIT_CODE_UNAVAILABLE = 'exit_code_unavailable'
    IDENTITY_QUERY_FAILED = 'identity_query_failed'
    IDENTITY_MISMATCH = 'identity_mismatch'
    VERIFIED = 'verified'


@dataclass(frozen=True)
class _RunningOwnerResult:
    stage: _RunningOwnerStage
    winerror: int | None = None
    terminal_recheck: _TerminalRecheck = _TerminalRecheck.NOT_ATTEMPTED
    terminal_winerror: int | None = None
    exit_code: int | None = None
    failed_numeric_api: _OwnerQueryAPI | None = None

    @property
    def exit_pending(self):
        return (self.stage is _RunningOwnerStage.IMAGE_QUERY_FAILED
                and type(self.winerror) is int and self.winerror == 5
                and self.terminal_recheck is _TerminalRecheck.STILL_RUNNING)

    @property
    def exit_verified(self):
        return (self.stage is _RunningOwnerStage.IMAGE_QUERY_FAILED
                and type(self.winerror) is int and 0 < self.winerror <= 0xffffffff
                and self.terminal_recheck is _TerminalRecheck.VERIFIED
                and type(self.exit_code) is int and 0 <= self.exit_code <= 0xffffffff)


def _winerror(value):
    return value if type(value) is int and 0 < value <= 0xffffffff else None


def _handle_access(api, handle: int) -> int:
    info, length = _ObjectBasicInformation(), W.ULONG()
    status = api.NtQueryObject(handle, 0, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(length))
    if status != 0 or length.value < ctypes.sizeof(info):
        raise RuntimeError(f'프로세스 핸들의 실제 권한을 확인하지 못했습니다: {status:#x}')
    return info.GrantedAccess


def _duplicate_process_handle(api, handle: int, access: int, *, inheritable: bool,
                              check_source: bool = True) -> int:
    # DuplicateHandle can grant rights absent from the source. Verify the source
    # rather than relying on dwDesiredAccess to enforce capability attenuation.
    if check_source and access & ~_handle_access(api, handle):
        raise PermissionError('원래 프로세스 핸들에 없는 권한은 추가할 수 없습니다.')
    duplicate = W.HANDLE()
    current = api.GetCurrentProcess()
    if not api.DuplicateHandle(current, handle, current, ctypes.byref(duplicate), access, inheritable, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return duplicate.value


def _verify_launch_ownership(target: dict, launch: dict, provenance: dict) -> dict:
    """Validate the coordinator's already-established launch/ancestry evidence.

    This is evidence validation, not a fresh ancestry query or authentication of
    arbitrary JSON. The acquiring coordinator must own the launch transaction.
    """
    if not isinstance(launch, dict) or not isinstance(provenance, dict):
        raise ValueError('검증된 실행 소유 기록이 필요합니다.')
    launcher = _owned_identity(launch.get('launcher'))
    claimed_game = _owned_identity(provenance.get('game'))
    claimed_launcher = _owned_identity(provenance.get('launcher'))
    if (provenance.get('verified') is not True or provenance.get('parent_link_verified') is not True
            or not isinstance(launch.get('id'), str) or not launch['id']
            or provenance.get('launch_id') != launch['id']
            or not same_identity(claimed_game, target) or not same_identity(claimed_launcher, launcher)
            or launch.get('preexisting_games') != []
            or type(launch.get('requested_filetime')) is not int
            or not 0 < launch['requested_filetime'] <= target['creation']
            or not isinstance(launch.get('executable'), str)
            or launch['executable'].casefold() != target['path'].casefold()):
        raise ValueError('게임과 해당 실행 요청의 소유 관계가 검증되지 않았습니다.')
    ancestry = provenance.get('ancestry')
    if not isinstance(ancestry, list) or not 1 <= len(ancestry) <= 64:
        raise ValueError('검증된 실행 부모 경로가 필요합니다.')
    child, seen, linked = target, {target['pid']}, False
    for entry in ancestry:
        parent = _owned_identity(entry)
        if (type(entry.get('child_pid')) is not int or entry['child_pid'] != child['pid']
                or parent['creation'] > child['creation'] or parent['pid'] in seen):
            raise ValueError('실행 부모 경로의 프로세스 신원이 일치하지 않습니다.')
        seen.add(parent['pid'])
        linked = linked or same_identity(parent, launcher)
        child = parent
    if not linked:
        raise ValueError('요청한 런처로 이어지는 소유 경로가 없습니다.')
    return {'kind': 'verified_launch', 'launch_id': launch['id'], 'launcher': launcher,
            'launch_evidence_verified': True}


class OwnedProcessHandle:
    """A retained process capability, never a PID-based termination recipe.

    Use acquire only for a coordinator-owned, proven launch; from_child only
    for an original Popen child; from_inherited only for a capability explicitly
    transferred by that coordinator. JSON identity alone grants no authority.
    A duplicate has its own local request ledger; another holder's termination
    is observable as exit, but is never reported as this holder's accepted call.
    """

    def __init__(self):
        raise TypeError('acquire, from_child, current_readonly 또는 from_inherited를 사용하십시오.')

    @classmethod
    def _adopt(cls, api, handle: int, expected: dict | None, access: int, ownership: dict):
        result = object.__new__(cls)
        result._api, result._handle, result._access = api, handle, access
        result._lock = threading.RLock()
        result._request_accepted, result._requested_exit_code = False, None
        result._native_status, result._termination_pending_verified = None, False
        result._ownership = ownership.copy()
        try:
            granted = _handle_access(api, handle)
            if access & ~granted or granted & ~(access | _PROCESS_QUERY_LIMITED_INFORMATION):
                raise PermissionError('보유 프로세스 핸들의 권한 범위가 일치하지 않습니다.')
            actual = _handle_identity(api, handle)
            if expected is not None and not same_identity(actual, expected):
                raise RuntimeError('보유 프로세스 핸들의 신원이 변경됐습니다.')
            if access & _PROCESS_TERMINATE and actual['pid'] == os.getpid():
                raise RuntimeError('현재 프로세스의 종료 capability는 만들 수 없습니다.')
            result._identity, result._granted_access = actual, granted
            return result
        except Exception:
            result.close()
            raise

    @classmethod
    def acquire(cls, target: dict, *, launch: dict, provenance: dict):
        """Open the proven game once with query/read/synchronize/terminate rights."""
        expected = _owned_identity(target)
        ownership = _verify_launch_ownership(expected, launch, provenance)
        if expected['pid'] == os.getpid():
            raise ValueError('현재 프로세스는 게임 종료 대상으로 사용할 수 없습니다.')
        api, access = _owned_process_api(), _owned_rights(True, True)
        handle = api.OpenProcess(access, False, expected['pid'])
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        return cls._adopt(api, handle, expected, access, ownership)

    @classmethod
    def attach_readonly(cls, target: dict, *, expected_executable: str):
        """Open a running verified game process with query/read/synchronize rights only.

        Never requests PROCESS_TERMINATE (``can_terminate`` is strictly False) and
        requires ``target['path']`` to match ``expected_executable``.
        """
        expected = _owned_identity(target)
        if not isinstance(expected_executable, str) or not expected_executable.strip() or '\0' in expected_executable:
            raise ValueError(pick(
                '연결 대상 실행파일 경로가 유효하지 않습니다.',
                'The target executable path is invalid.',
            ))
        norm_target = os.path.normcase(os.path.normpath(expected['path']))
        norm_expected = os.path.normcase(os.path.normpath(expected_executable))
        if norm_target != norm_expected:
            try:
                same_real = Path(expected['path']).resolve(strict=True) == Path(expected_executable).resolve(strict=True)
            except OSError:
                same_real = False
            if not same_real:
                raise ValueError(pick(
                    '실행 중인 게임 경로가 검증된 설치 경로와 일치하지 않습니다.',
                    'The running game path does not match the verified install path.',
                ))
        if expected['pid'] == os.getpid():
            raise ValueError(pick(
                '현재 프로세스는 게임 연결 대상으로 사용할 수 없습니다.',
                'The current process cannot be used as the game attach target.',
            ))
        api, access = _owned_process_api(), _owned_rights(False, True)
        handle = api.OpenProcess(access, False, expected['pid'])
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        return cls._adopt(api, handle, expected, access, {
            'kind': 'attached_readonly',
            'executable': expected['path'],
        })

    @classmethod
    def from_child(cls, child: subprocess.Popen, *, termination: bool = True,
                   read_memory: bool = False):
        """Duplicate the original Popen handle; never look the child up by PID."""
        if not isinstance(child, subprocess.Popen):
            raise TypeError('직접 생성한 Popen 자식 프로세스가 필요합니다.')
        access, api = _owned_rights(termination, read_memory), _owned_process_api()
        handle = _duplicate_process_handle(api, int(child._handle), access, inheritable=False)
        result = cls._adopt(api, handle, None, access, {'kind': 'popen_child'})
        if result._identity['pid'] != child.pid:
            result.close()
            raise RuntimeError('원래 Popen 자식과 보유 핸들의 PID가 일치하지 않습니다.')
        return result

    @classmethod
    def current_readonly(cls):
        """A query/synchronize capability for peer-death monitoring only."""
        api, access = _owned_process_api(), _owned_rights(False, False)
        handle = _duplicate_process_handle(api, api.GetCurrentProcess(), access,
                                           inheritable=False, check_source=False)
        return cls._adopt(api, handle, None, access, {'kind': 'current_readonly'})

    @classmethod
    def from_inherited(cls, handle: int, identity: dict, *, termination: bool = True,
                       read_memory: bool = False):
        """Consume a local transferred handle, including on validation failure.

        The sender must pass it in STARTUPINFO.lpAttributeList['handle_list']
        and transfer its ownership/identity context over the trusted launch
        channel. The numeric handle is process-local, not a portable PID token.
        The returned handle is a distinct, noninheritable, restricted duplicate.
        """
        if type(handle) is not int or not 0 < handle < (1 << (ctypes.sizeof(W.HANDLE) * 8)) - 16:
            raise ValueError('실제 상속받은 프로세스 핸들 값이 필요합니다.')
        api = _owned_process_api()
        duplicate = None
        try:
            expected = _owned_identity(identity)
            access = _owned_rights(termination, read_memory)
            if access & ~_handle_access(api, handle):
                raise PermissionError('상속된 핸들에 필요한 프로세스 권한이 없습니다.')
            if not same_identity(_handle_identity(api, handle), expected):
                raise RuntimeError('상속된 프로세스 핸들의 신원이 일치하지 않습니다.')
            duplicate = _duplicate_process_handle(api, handle, access, inheritable=False)
        finally:
            if not api.CloseHandle(handle):
                close_error = ctypes.get_last_error()
                if duplicate is not None:
                    api.CloseHandle(duplicate)
                raise ctypes.WinError(close_error)
        return cls._adopt(api, duplicate, expected, access, {'kind': 'inherited_capability'})

    @property
    def handle(self) -> int | None:
        with self._lock:
            return self._handle

    @property
    def identity(self) -> dict:
        return self._identity.copy()

    @property
    def can_terminate(self) -> bool:
        return bool(self._access & _PROCESS_TERMINATE)

    @property
    def can_read_memory(self) -> bool:
        return bool(self._access & _PROCESS_VM_READ)

    @property
    def granted_access(self) -> int:
        return self._granted_access

    @property
    def termination_requested(self) -> bool:
        return self._request_accepted

    @property
    def ownership(self) -> dict:
        # Contains provenance descriptors, not a serializable substitute for
        # the actual handle. Keep even nested launch identity immutable to callers.
        return json.loads(json.dumps(self._ownership))

    def duplicate(self, *, termination: bool = False, read_memory: bool = False,
                  inheritable: bool = True):
        access = _owned_rights(termination, read_memory)
        if type(inheritable) is not bool:
            raise ValueError('핸들 상속 여부는 명시적인 bool 값이어야 합니다.')
        with self._lock:
            if self._handle is None:
                raise RuntimeError('프로세스 핸들이 이미 닫혔습니다.')
            if access & ~self._access:
                raise PermissionError('보유 capability에 없는 프로세스 권한은 추가할 수 없습니다.')
            handle = _duplicate_process_handle(self._api, self._handle, access, inheritable=inheritable)
            return type(self)._adopt(self._api, handle, self._identity, access,
                                     {'kind': 'duplicated_capability', 'origin': self.ownership})

    def _probe_wait(self, milliseconds: int) -> dict:
        result = {'identity': self.identity, 'status': 'unknown', 'running': None,
                  'method': 'owned_handle_wait', 'handle_verified': self._handle is not None,
                  'signaled': None, 'exit_code': None, 'request_accepted': self._request_accepted,
                  'requested_exit_code': self._requested_exit_code, 'termination_confirmed': False,
                  'native_status': self._native_status,
                  'native_status_hex': None if self._native_status is None else f'0x{self._native_status:08x}',
                  'termination_pending_verified': self._handle is not None and self._termination_pending_verified}
        if self._handle is None:
            return {**result, 'error': 'owned_handle_closed'}
        waited = self._api.WaitForSingleObject(self._handle, milliseconds)
        if waited == _WAIT_TIMEOUT:
            return {**result, 'status': 'running', 'running': True, 'signaled': False}
        if waited != 0:
            return {**result, 'error': 'process_wait_failed', 'wait_result': waited,
                    'winerror': ctypes.get_last_error()}
        result['signaled'] = True
        code = W.DWORD()
        if not self._api.GetExitCodeProcess(self._handle, ctypes.byref(code)):
            return {**result, 'error': 'exit_code_unavailable', 'winerror': ctypes.get_last_error()}
        return {**result, 'status': 'exited', 'running': False, 'exit_code': code.value,
                'termination_confirmed': self._request_accepted}

    def probe(self) -> dict:
        with self._lock:
            return self._probe_wait(0)

    def status(self) -> str:
        return self.probe()['status']

    def matches(self, expected: dict | None = None, *, _exited_with_code: int | None = None) -> bool:
        with self._lock:
            try:
                wanted = self._identity if expected is None else _owned_identity(expected)
                if self._handle is None or not same_identity(wanted, self._identity):
                    return False
                if _exited_with_code is not None:
                    if type(_exited_with_code) is not int or not 0 <= _exited_with_code <= 0xffffffff:
                        return False
                    # Recheck the terminal state and the adopted PID/creation
                    # on the same handle under the close lock. Only the image
                    # path query is omitted after the process signals.
                    final = self._probe_wait(0)
                    return (final['status'] == 'exited' and final['signaled'] is True
                            and final['running'] is False and final['handle_verified'] is True
                            and type(final['exit_code']) is int and final['exit_code'] == _exited_with_code
                            and _handle_pid_creation(self._api, self._handle) == (wanted['pid'], wanted['creation']))
                return same_identity(_handle_identity(self._api, self._handle), self._identity)
            except (OSError, ValueError, RuntimeError):
                return False

    def _check_running_input_owner(self, expected: dict, *, _pending_exit_only=False) -> bool | _RunningOwnerResult:
        """After a running probe, check the original identity under its close lock."""
        with self._lock:
            try:
                wanted = _owned_identity(expected)
            except ValueError:
                return _RunningOwnerResult(_RunningOwnerStage.CAPABILITY_UNVERIFIED)
            if self._handle is None or not same_identity(wanted, self._identity):
                return _RunningOwnerResult(_RunningOwnerStage.CAPABILITY_UNVERIFIED)
            numeric_identity = (wanted['pid'], wanted['creation'])
            try:
                current = _handle_pid_creation(self._api, self._handle)
            except OSError as error:
                return _RunningOwnerResult(_RunningOwnerStage.PID_CREATION_QUERY_FAILED,
                                           _winerror(getattr(error, 'winerror', None)),
                                           failed_numeric_api=getattr(error, '_owner_query_api', None))
            if current != numeric_identity:
                return _RunningOwnerResult(_RunningOwnerStage.PID_CREATION_MISMATCH)
            if _pending_exit_only:
                # Only after an observed image-query error 5 with an
                # unsignaled handle. A later image success cannot rearm input.
                return self._recheck_input_exit(numeric_identity, 5)
            try:
                path = _handle_image_path(self._api, self._handle)
            except OSError as error:
                code = _winerror(getattr(error, 'winerror', None))
                if code is None:
                    return _RunningOwnerResult(_RunningOwnerStage.IMAGE_QUERY_FAILED)
                return self._recheck_input_exit(numeric_identity, code)
            if path.casefold() != wanted['path'].casefold():
                return _RunningOwnerResult(_RunningOwnerStage.IMAGE_PATH_MISMATCH)
            return True

    def _recheck_input_exit(self, numeric_identity, image_winerror):
        # The caller holds the original capability lock across both queries.
        stage = _RunningOwnerStage.IMAGE_QUERY_FAILED
        final = self._probe_wait(0)
        if final['status'] == 'running':
            return _RunningOwnerResult(stage, image_winerror, _TerminalRecheck.STILL_RUNNING)
        code = final['exit_code']
        if (final['status'] != 'exited' or final['signaled'] is not True or final['running'] is not False
                or final['handle_verified'] is not True or type(code) is not int or not 0 <= code <= 0xffffffff):
            status = (_TerminalRecheck.EXIT_CODE_UNAVAILABLE if final.get('error') == 'exit_code_unavailable'
                      else _TerminalRecheck.WAIT_FAILED)
            return _RunningOwnerResult(stage, image_winerror, status, _winerror(final.get('winerror')))
        try:
            current = _handle_pid_creation(self._api, self._handle)
        except OSError as error:
            return _RunningOwnerResult(stage, image_winerror, _TerminalRecheck.IDENTITY_QUERY_FAILED,
                                       _winerror(getattr(error, 'winerror', None)),
                                       failed_numeric_api=getattr(error, '_owner_query_api', None))
        if current != numeric_identity:
            return _RunningOwnerResult(stage, image_winerror, _TerminalRecheck.IDENTITY_MISMATCH)
        return _RunningOwnerResult(stage, image_winerror, _TerminalRecheck.VERIFIED, exit_code=code)

    def request_termination(self, expected: dict | None = None, *, exit_code: int = 1) -> dict:
        """Request once on this capability; accepted and signaled are separate.

        A failed request followed by a signaled handle proves exit only. A peer's
        accepted request is not inferable here, even if its exit code matches.
        """
        if type(exit_code) is not int or not 0 <= exit_code <= 0xffffffff:
            raise ValueError('종료 코드는 unsigned 32-bit 정수여야 합니다.')
        with self._lock:
            wanted = self._identity if expected is None else _owned_identity(expected)
            if not same_identity(wanted, self._identity):
                return {**self._probe_wait(0), 'termination_confirmed': False,
                        'termination_pending_verified': False,
                        'error': 'termination_identity_mismatch'}
            if not self.can_terminate:
                return {**self._probe_wait(0), 'error': 'termination_not_authorized'}
            before = self._probe_wait(0)
            if before['status'] != 'running' or self._request_accepted:
                return {**before, 'already_signaled': before['signaled'] is True}
            try:
                actual = _handle_identity(self._api, self._handle)
            except (OSError, ValueError, RuntimeError) as error:
                after = self._probe_wait(0)
                return {**after, 'error': 'termination_identity_unavailable',
                        'identity_error': str(error), 'already_signaled': after['signaled'] is True}
            if not same_identity(actual, self._identity):
                return {**self._probe_wait(0), 'error': 'termination_identity_mismatch'}
            if not self._api.TerminateProcess(self._handle, exit_code):
                error = ctypes.get_last_error()
                after = self._probe_wait(0)
                return {**after, 'error': 'termination_request_failed', 'winerror': error,
                        'already_signaled': after['signaled'] is True}
            self._request_accepted, self._requested_exit_code = True, exit_code
            after = self._probe_wait(0)
            return {**after, 'already_signaled': after['signaled'] is True}

    def request_termination_native(self, expected: dict | None = None, *, exit_code: int = 1) -> dict:
        """Request termination and preserve the documented raw NTSTATUS.

        This is a mutating operation, not a status query. Exactly STATUS_SUCCESS
        records this holder's accepted request. STATUS_PROCESS_IS_TERMINATING
        proves a terminal transition on this same held process object without
        fabricating another holder's acceptance or a completed exit. All other
        native statuses remain errors, even when their Win32 mapping is 5.
        """
        if type(exit_code) is not int or not 0 <= exit_code <= 0xffffffff:
            raise ValueError('종료 코드는 unsigned 32-bit 정수여야 합니다.')
        with self._lock:
            wanted = self._identity if expected is None else _owned_identity(expected)
            before = {**self._probe_wait(0), 'native_call_performed': False}
            if not same_identity(wanted, self._identity):
                return {**before, 'termination_confirmed': False, 'termination_pending_verified': False,
                        'error': 'termination_identity_mismatch'}
            if not self.can_terminate:
                return {**before, 'termination_pending_verified': False, 'error': 'termination_not_authorized'}
            if (before['status'] != 'running' or self._request_accepted
                    or self._termination_pending_verified):
                # Neither a recorded request nor an observed terminating state
                # needs another image query while the process is tearing down.
                return before
            native = getattr(self._api, 'NtTerminateProcess', None)
            if native is None:
                return {**before, 'error': 'native_termination_api_unavailable'}
            try:
                actual = _handle_identity(self._api, self._handle)
            except (OSError, ValueError, RuntimeError) as error:
                return {**self._probe_wait(0), 'native_call_performed': False,
                        'error': 'termination_identity_unavailable', 'identity_error': str(error)}
            if not same_identity(actual, self._identity):
                return {**self._probe_wait(0), 'native_call_performed': False,
                        'error': 'termination_identity_mismatch'}
            try:
                status = native(self._handle, ctypes.c_int32(exit_code).value) & 0xffffffff
            except OSError as error:
                return {**self._probe_wait(0), 'native_call_performed': True,
                        'error': 'native_termination_call_failed', 'native_error': str(error)}
            self._native_status = status
            if status == 0:
                self._request_accepted, self._requested_exit_code = True, exit_code
            elif status == _STATUS_PROCESS_IS_TERMINATING:
                self._termination_pending_verified = True
            after = {**self._probe_wait(0), 'native_call_performed': True}
            if status not in (0, _STATUS_PROCESS_IS_TERMINATING):
                after['error'] = 'native_termination_request_failed'
            return after

    def wait_exit(self, timeout: float = 3) -> dict:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 <= timeout <= 30:
            raise ValueError('종료 확인 시간은 유한한 0~30초 값이어야 합니다.')
        with self._lock:
            result = self._probe_wait(math.ceil(timeout * 1000))
            return {**result, 'error': 'process_exit_timeout'} if result['status'] == 'running' else result

    def close(self):
        with self._lock:
            if self._handle is not None:
                if not self._api.CloseHandle(self._handle):
                    raise ctypes.WinError(ctypes.get_last_error())
                self._handle = None

    def __enter__(self):
        if self.handle is None:
            raise RuntimeError('프로세스 핸들이 이미 닫혔습니다.')
        return self

    def __exit__(self, *_):
        self.close()


def process_ancestry(target: dict, *, limit: int = 12) -> list[dict]:
    """Return live parent identities; a recycled/dead parent breaks the chain."""
    if os.name != 'nt' or not win.same_process(target):
        return []
    kernel = win.kernel
    kernel.Process32FirstW.argtypes = [W.HANDLE, ctypes.POINTER(win.PROCESSENTRY32W)]
    kernel.Process32NextW.argtypes = [W.HANDLE, ctypes.POINTER(win.PROCESSENTRY32W)]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    parents = {}
    try:
        entry = win.PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        good = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while good:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            good = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    result = []
    child = target
    visited = {target['pid']}
    for _ in range(limit):
        parent_pid = parents.get(child['pid'])
        if not parent_pid or parent_pid in visited:
            break
        visited.add(parent_pid)
        parent = win.process_identity(parent_pid)
        if not parent or parent['creation'] > child['creation']:
            break
        result.append({**parent, 'child_pid': child['pid']})
        child = parent
    return result if win.same_process(target) else []


def split_windows_command_line(command: str) -> list[str]:
    if os.name != 'nt' or not command:
        return []
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    shell.CommandLineToArgvW.argtypes = [W.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    shell.CommandLineToArgvW.restype = ctypes.POINTER(W.LPWSTR)
    win.kernel.LocalFree.argtypes = [ctypes.c_void_p]
    win.kernel.LocalFree.restype = ctypes.c_void_p
    count = ctypes.c_int()
    args = shell.CommandLineToArgvW(command, ctypes.byref(count))
    if not args:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return [args[index] for index in range(count.value)]
    finally:
        win.kernel.LocalFree(ctypes.cast(args, ctypes.c_void_p))


def worker_command_line_matches(target: dict, project: Path, config_path: Path) -> bool:
    """Read just the requested worker's command line, never enumerate secrets."""
    if os.name != 'nt' or not win.same_process(target):
        return False
    pid = target.get('pid')
    if type(pid) is not int or pid <= 0:
        return False
    powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    script = ("[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
              f"Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}' | "
              "Select-Object -ExpandProperty CommandLine | ConvertTo-Json -Compress")
    result = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', script],
                            capture_output=True, text=True, encoding='utf-8', timeout=10,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode or not result.stdout.strip() or not win.same_process(target):
        return False
    command = json.loads(result.stdout)
    if not isinstance(command, str):
        return False
    argv = split_windows_command_line(command)
    if len(argv) != 4:
        return False
    if Path(argv[0]).resolve() != Path(target['path']).resolve():
        return False
    if Path(argv[3]).resolve() != config_path.resolve():
        return False
    if argv[2] == '_worker' and Path(argv[1]).resolve() == (project / 'research.py').resolve():
        return True
    return argv[1] == '-m' and argv[2] == 'elite_access._product_worker'


def terminate_verified(target: dict, *, timeout: float = 5) -> bool:
    """Terminate a previously owned process, rechecking its exact open handle."""
    if os.name != 'nt':
        raise RuntimeError('프로세스 복구는 Windows에서만 지원합니다.')
    if not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise ValueError('종료 확인 시간은 0초 초과 30초 이하입니다.')
    if target.get('pid') == os.getpid():
        raise RuntimeError('복구 명령 자신은 종료할 수 없습니다.')
    kernel = win.kernel
    kernel.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
    kernel.TerminateProcess.restype = W.BOOL
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.WaitForSingleObject.restype = W.DWORD
    handle = kernel.OpenProcess(0x1000 | 0x0001 | 0x00100000, False, target['pid'])
    if not handle:
        if not win.same_process(target):
            return False
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        creation, exited, kern, usr = W.FILETIME(), W.FILETIME(), W.FILETIME(), W.FILETIME()
        path = ctypes.create_unicode_buffer(32768)
        size, exit_code = W.DWORD(len(path)), W.DWORD()
        if (not kernel.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exited), ctypes.byref(kern), ctypes.byref(usr))
                or not kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))):
            raise RuntimeError('종료 핸들의 프로세스 신원을 확인하지 못했습니다.')
        actual = {'pid': target['pid'], 'creation': (creation.dwHighDateTime << 32) | creation.dwLowDateTime, 'path': path.value}
        if not same_identity(actual, target):
            raise RuntimeError('프로세스 신원이 변경되어 종료하지 않았습니다.')
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            raise RuntimeError('프로세스 실행 상태를 확인하지 못했습니다.')
        if exit_code.value != 259:
            return False
        if not kernel.TerminateProcess(handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())
        if kernel.WaitForSingleObject(handle, round(timeout * 1000)) != 0:
            raise RuntimeError('소유한 실행기의 종료 완료를 확인하지 못했습니다.')
        return True
    finally:
        kernel.CloseHandle(handle)
