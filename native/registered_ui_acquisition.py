"""Fixed read-only collector adapter for diagnostic menu acquisition.

No CLI, Activity address, selector, research command, debugger, VM call or
semantic enrollment. The host must supply frozen disk source/binary pins.
Only capture/close on the acquisition worker may own a collector session.
"""
from __future__ import annotations

import ast
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as W
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import re
from stat import S_ISREG
import sys
import threading
import time
from dataclasses import dataclass
from types import MappingProxyType
import uuid

if os.name == 'nt':
    import msvcrt

    _KERNEL32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _KERNEL32.GetFinalPathNameByHandleW.argtypes = [W.HANDLE, W.LPWSTR, W.DWORD, W.DWORD]
    _KERNEL32.GetFinalPathNameByHandleW.restype = W.DWORD
    _KERNEL32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
    _KERNEL32.CreateFileW.restype = W.HANDLE
    _KERNEL32.CloseHandle.argtypes = [W.HANDLE]

    _PIN_POOL = None
    _PIN_POOL_LOCK = threading.Lock()
    _FINAL_PATH_TLS = threading.local()

    def _pin_executor() -> ThreadPoolExecutor:
        global _PIN_POOL
        if _PIN_POOL is None:
            with _PIN_POOL_LOCK:
                if _PIN_POOL is None:
                    _PIN_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix='elite-pin-hash')
        return _PIN_POOL

    def _final_path_for_handle(handle) -> str:
        buf = getattr(_FINAL_PATH_TLS, 'buf', None)
        if buf is None:
            buf = ctypes.create_unicode_buffer(1024)
            _FINAL_PATH_TLS.buf = buf
        length = _KERNEL32.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
        if length >= len(buf):
            buf = ctypes.create_unicode_buffer(32768)
            length = _KERNEL32.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
        if not length or length >= len(buf):
            raise OSError(ctypes.get_last_error(), 'GetFinalPathNameByHandleW failed')
        return buf[:length].casefold()

    def _final_path_for_dir(path: Path) -> str:
        handle = _KERNEL32.CreateFileW(str(path), 0, 7, None, 3, 0x02000000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise OSError(ctypes.get_last_error(), 'CreateFileW failed')
        try:
            resolved = _final_path_for_handle(handle)
        finally:
            _KERNEL32.CloseHandle(handle)
        return resolved if resolved.endswith('\\') else resolved + '\\'

from elite_access.menu_acquisition import (
    AcquisitionError, AcquisitionNotReady, BackendCapture, CaptureControl,
)
from elite_access.product_provider import ProductContext, ProviderStopProof

COLLECTOR_RELATIVE = 'native/build-read-format-v4/elite-native-collector.exe'
_SHA = re.compile(r'[0-9a-f]{64}')
_SUPPORTED = frozenset({'supported_home', 'supported_help', 'supported_options',
                        'local_settings_focus', 'local_settings_choice_list', 'local_settings_dialog'})


@dataclass(frozen=True)
class ReadOnlyPins:
    build_id: str
    collector_sha256: str
    sources: dict[str, str]

    def __post_init__(self):
        if (not isinstance(self.build_id, str) or not _SHA.fullmatch(self.build_id)
                or not isinstance(self.collector_sha256, str) or not _SHA.fullmatch(self.collector_sha256)
                or not isinstance(self.sources, dict) or not 1 <= len(self.sources) <= 256):
            raise ValueError('read_only_pins_invalid')
        for path, digest in self.sources.items():
            if (not isinstance(path, str) or '\\' in path or Path(path).is_absolute()
                    or '..' in Path(path).parts or not path.endswith('.py')
                    or not path.startswith(('native/', 'src/elite_access/'))
                    or not isinstance(digest, str) or not _SHA.fullmatch(digest)):
                raise ValueError('read_only_source_pin_invalid')
        object.__setattr__(self, 'sources', MappingProxyType(dict(self.sources)))


# Cache only the pure parse of exact current source bytes, never path existence,
# resolved ownership, a file digest, an approved closure or any game value.
_IMPORT_PARSE_CACHE = OrderedDict()
_IMPORT_PARSE_LOCK = threading.Lock()
_IMPORT_PARSE_BYTES = 0
_IMPORT_PARSE_MAX_BYTES = 8 * 1024 * 1024
_IMPORT_PARSE_MAX_ENTRIES = 128


def _source_import_names(raw, package, check):
    global _IMPORT_PARSE_BYTES
    key = (package, raw)
    with _IMPORT_PARSE_LOCK:
        cached = _IMPORT_PARSE_CACHE.get(key)
        if cached is not None:
            _IMPORT_PARSE_CACHE.move_to_end(key)
    if cached is not None:
        check()
        return cached[0]
    syntax = ast.parse(raw.decode('utf-8-sig'))
    check()
    names = []
    for node in ast.walk(syntax):
        if isinstance(node, ast.Import):
            names.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ''
            if node.level:
                pieces = package.split('.')
                base = '.'.join(pieces[:len(pieces) - node.level + 1] + ([base] if base else []))
            names.append(base)
            names.extend(base + '.' + alias.name for alias in node.names if alias.name != '*')
    names = tuple(names)
    # Bounded conservative accounting for raw bytes, strings, tuples and keys.
    weight = len(raw) + 4 * len(package) + 512 + sum(4 * len(n) + 128 for n in names)
    if weight <= _IMPORT_PARSE_MAX_BYTES:
        with _IMPORT_PARSE_LOCK:
            previous = _IMPORT_PARSE_CACHE.pop(key, None)
            if previous is not None:
                _IMPORT_PARSE_BYTES -= previous[1]
            _IMPORT_PARSE_CACHE[key] = (names, weight)
            _IMPORT_PARSE_BYTES += weight
            while (len(_IMPORT_PARSE_CACHE) > _IMPORT_PARSE_MAX_ENTRIES or
                   _IMPORT_PARSE_BYTES > _IMPORT_PARSE_MAX_BYTES):
                _, (_, removed) = _IMPORT_PARSE_CACHE.popitem(last=False)
                _IMPORT_PARSE_BYTES -= removed
    return names


def required_source_paths(project: Path, *, check=lambda: None, entrypoints=()) -> tuple[str, ...]:
    """Static local import closure; returns paths, never creates trusted pins.

    The host freezes these files before creating its manifest. AST includes
    local imports inside optional branches; unpinned late imports are not used
    as an optimization. Namespace packages may have no __init__.py.
    """
    project = Path(project).resolve(strict=True)
    queued = ['native.registered_ui_acquisition', 'native.registered_ui_probe',
              'native.module_watch', 'elite_access.menu_acquisition']
    if (not isinstance(entrypoints, tuple) or len(entrypoints) > 8 or
            any(not isinstance(name, str) or not re.fullmatch(
                r'(?:native|elite_access)(?:\.[A-Za-z_][A-Za-z_0-9]*)+', name) for name in entrypoints)):
        raise ValueError('read_only_source_entrypoints_invalid')
    queued.extend(entrypoints)
    seen, files = set(), set()

    def location(module):
        if module == 'native' or module.startswith('native.'):
            stem = project.joinpath(*module.split('.'))
        elif module == 'elite_access' or module.startswith('elite_access.'):
            stem = project.joinpath('src', *module.split('.'))
        else:
            return None
        source = stem.with_suffix('.py')
        if not source.is_file():
            source = stem / '__init__.py'
        return source if source.is_file() else None

    while queued:
        check()
        module = queued.pop()
        if module in seen:
            continue
        seen.add(module)
        source = location(module)
        if source is None:
            if module in entrypoints:
                raise AcquisitionNotReady('source_entrypoint_missing:' + module)
            continue
        source = source.resolve(strict=True)
        if not source.is_relative_to(project):
            raise AcquisitionNotReady('source_path_outside_project')
        files.add(source.relative_to(project).as_posix())
        if len(files) > 256 or source.stat().st_size > 2 * 1024 * 1024:
            raise AcquisitionNotReady('source_manifest_limit')
        package = module if source.name == '__init__.py' else module.rpartition('.')[0]
        queued.extend('.'.join(module.split('.')[:i]) for i in range(1, len(module.split('.'))))
        raw = source.read_bytes()
        if len(raw) > 2 * 1024 * 1024:
            raise AcquisitionNotReady('source_manifest_limit')
        queued.extend(_source_import_names(raw, package, check))
        check()
    for seed in ('native/registered_ui_acquisition.py', 'native/registered_ui_probe.py', 'native/module_watch.py',
                 'src/elite_access/menu_acquisition.py'):
        if seed not in files:
            raise AcquisitionNotReady('required_source_missing:' + seed)
    return tuple(sorted(files))


class _GuardedSession:
    def __init__(self, session, control):
        self._session, self._control = session, control

    def __getattr__(self, name):
        return getattr(self._session, name)

    def _call(self, name, *args):
        self._control.check()
        result = getattr(self._session, name)(*args)
        self._control.check()
        return result

    def begin(self, *args): return self._call('begin', *args)
    def end(self): return self._call('end')
    def read(self, *args): return self._call('read', *args)
    def module_read(self, *args): return self._call('module_read', *args)
    def object_fields(self, *args): return self._call('object_fields', *args)

    @contextmanager
    def pipeline_reads(self, requests):
        self._control.check()
        with self._session.pipeline_reads(requests) as dispatched:
            self._control.check()
            yield dispatched
            self._control.check()


class RegisteredUiAcquisitionBackend:
    """One capture and its original collector; close is retryable by its worker.

    A new instance is created for each capture. This deliberately avoids any
    cross-packet Python heap cache. Verified source bytes are disk pins; the
    host must start a fresh worker environment when changing its approved code.
    """
    def __init__(self, project: Path, pins: ReadOnlyPins | None, *, read_timeout: float = 1):
        self.project = Path(project).resolve(strict=True)
        try:
            self._project_final_prefix = _final_path_for_dir(self.project) if os.name == 'nt' else None
        except OSError:
            self._project_final_prefix = None
        self.pins = pins
        self._cached_pin_targets = None
        self._pin_stat_snapshot = None
        if type(read_timeout) not in (int, float) or not math.isfinite(read_timeout) or not .01 <= read_timeout <= 2:
            raise ValueError('read_only_timeout_invalid')
        self.read_timeout = float(read_timeout)
        self.session = None
        self.worker_id = None
        self.capture_attempted = False
        self.no_attach_verified = True

    def _owner(self):
        current = threading.get_ident()
        if self.worker_id is None:
            self.worker_id = current
        if current != self.worker_id:
            raise AcquisitionError('read_only_backend_wrong_cleanup_thread')

    def _digest(self, path, control, *, binary=False):
        control.check()
        prefix = getattr(self, '_project_final_prefix', None)
        if prefix is not None:
            fd = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0))
            try:
                if not _final_path_for_handle(msvcrt.get_osfhandle(fd)).startswith(prefix):
                    raise AcquisitionNotReady('pin_path_outside_project')
                stat = os.fstat(fd)
                max_bytes = (16 if binary else 2) * 1024 * 1024
                if not S_ISREG(stat.st_mode) or not 1 <= stat.st_size <= max_bytes:
                    raise AcquisitionNotReady('pin_file_size_invalid')
                if binary and stat.st_size > 2 * 1024 * 1024:
                    digest = hashlib.sha256()
                    total = 0
                    while True:
                        chunk = os.read(fd, 262144)
                        control.check()
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            raise AcquisitionNotReady('pin_file_changed_during_hash')
                        digest.update(chunk)
                    if total != stat.st_size:
                        raise AcquisitionNotReady('pin_file_changed_during_hash')
                    hexdigest = digest.hexdigest()
                else:
                    read_target = min(stat.st_size + 1, max_bytes + 1)
                    raw = os.read(fd, read_target)
                    control.check()
                    if len(raw) < stat.st_size:
                        chunks = [raw]
                        total = len(raw)
                        while total <= max_bytes:
                            more = os.read(fd, max_bytes + 1 - total)
                            control.check()
                            if not more:
                                break
                            chunks.append(more)
                            total += len(more)
                        raw = b''.join(chunks)
                    if len(raw) != stat.st_size:
                        raise AcquisitionNotReady('pin_file_changed_during_hash')
                    hexdigest = hashlib.sha256(raw).hexdigest()
                control.check()
                final = os.fstat(fd)
                if (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns) != (
                        stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns):
                    raise AcquisitionNotReady('pin_file_changed_during_hash')
                return hexdigest
            finally:
                os.close(fd)
        actual = path.resolve(strict=True)
        if not actual.is_relative_to(self.project):
            raise AcquisitionNotReady('pin_path_outside_project')
        stat = actual.stat()
        if not S_ISREG(stat.st_mode) or not 1 <= stat.st_size <= (16 if binary else 2) * 1024 * 1024:
            raise AcquisitionNotReady('pin_file_size_invalid')
        with actual.open('rb') as source:
            if binary:
                digest = hashlib.sha256()
                for chunk in iter(lambda: source.read(65536), b''):
                    control.check()
                    digest.update(chunk)
                hexdigest = digest.hexdigest()
            else:
                raw = source.read(2 * 1024 * 1024 + 1)
                control.check()
                if len(raw) != stat.st_size:
                    raise AcquisitionNotReady('pin_file_changed_during_hash')
                hexdigest = hashlib.sha256(raw).hexdigest()
        control.check()
        final = actual.stat()
        if (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns) != (
                stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns):
            raise AcquisitionNotReady('pin_file_changed_during_hash')
        return hexdigest

    _PIN_STAT_FAST_TTL_NS = 15_000_000_000

    @staticmethod
    def _file_stat_key(path_str: str):
        st = os.stat(path_str)
        if not S_ISREG(st.st_mode):
            return None
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    def _verify_pins(self, control, *, allow_stat_fast: bool = False):
        try:
            return self._verify_available_pins(control, allow_stat_fast=allow_stat_fast)
        except (OSError, SyntaxError, UnicodeError) as error:
            raise AcquisitionNotReady('read_only_pin_files_unavailable:' + type(error).__name__) from error

    def _verify_available_pins(self, control, *, allow_stat_fast: bool = False):
        control.check()
        if not isinstance(self.pins, ReadOnlyPins):
            raise AcquisitionNotReady('read_only_pins_not_configured')
        required = self._source_paths(control)
        control.check()
        expected_sources = self.pins.sources
        if set(required) != set(expected_sources):
            raise AcquisitionNotReady('read_only_source_manifest_incomplete_or_extra')
        cached = self._cached_pin_targets
        if cached is not None and cached[0] == required:
            _, source_targets, collector_str = cached
        else:
            source_targets = tuple((rel, str(self.project / rel)) for rel in required)
            collector_str = str(self.project / COLLECTOR_RELATIVE)
            self._cached_pin_targets = (required, source_targets, collector_str)
        if allow_stat_fast and self._pin_stat_snapshot is not None:
            snap_ns, snap_req, snap_stats, snap_result = self._pin_stat_snapshot
            if (snap_req == required and snap_result['collector_sha256'] == self.pins.collector_sha256
                    and time.monotonic_ns() - snap_ns < self._PIN_STAT_FAST_TTL_NS):
                all_match = True
                for rel, full_str in (*source_targets, (None, collector_str)):
                    control.check()
                    current_stat = self._file_stat_key(full_str)
                    if current_stat is None or current_stat != snap_stats.get(rel):
                        all_match = False
                        break
                if all_match:
                    return snap_result
        observed = {}
        if getattr(self, '_project_final_prefix', None) is not None and len(required) >= 16:
            pool = _pin_executor()
            futures = [(rel, pool.submit(self._digest, full_str, control, binary=(rel is None)))
                       for rel, full_str in (*source_targets, (None, collector_str))]
            digest = None
            first_error = None
            for rel, future in futures:
                try:
                    value = future.result()
                except BaseException as error:
                    if first_error is None:
                        first_error = error
                    continue
                if rel is None:
                    digest = value
                else:
                    observed[rel] = value
            control.check()
            if first_error is not None:
                raise first_error
            for path in required:
                if observed[path] != expected_sources[path]:
                    raise AcquisitionNotReady('read_only_source_pin_mismatch')
            if digest != self.pins.collector_sha256:
                raise AcquisitionNotReady('read_only_collector_pin_mismatch')
            result = {'collector_path': collector_str, 'collector_sha256': digest, 'source_sha256': observed}
            snap_stats = {rel: self._file_stat_key(full_str) for rel, full_str in (*source_targets, (None, collector_str))}
            if all(v is not None for v in snap_stats.values()):
                self._pin_stat_snapshot = (time.monotonic_ns(), required, snap_stats, result)
            return result
        for path in required:
            digest_value = self._digest(self.project / path, control)
            if digest_value != expected_sources[path]:
                raise AcquisitionNotReady('read_only_source_pin_mismatch')
            observed[path] = digest_value
        collector = self.project / COLLECTOR_RELATIVE
        digest = self._digest(collector, control, binary=True)
        if digest != self.pins.collector_sha256:
            raise AcquisitionNotReady('read_only_collector_pin_mismatch')
        result = {'collector_path': str(collector), 'collector_sha256': digest, 'source_sha256': observed}
        snap_stats = {rel: self._file_stat_key(full_str) for rel, full_str in (*source_targets, (None, collector_str))}
        if all(v is not None for v in snap_stats.values()):
            self._pin_stat_snapshot = (time.monotonic_ns(), required, snap_stats, result)
        return result

    def _source_paths(self, control):
        return required_source_paths(self.project, check=control.check)

    def _load_module(self, name):
        module = importlib.import_module(name)
        # A pinned disk file is not evidence for a cached import from another
        # checkout. The host also restarts its Python environment on code changes.
        for local_name, loaded in tuple(sys.modules.items()):
            if not (local_name == 'native' or local_name.startswith('native.') or
                    local_name == 'elite_access' or local_name.startswith('elite_access.')):
                continue
            location = getattr(loaded, '__file__', None)
            if location is None:
                continue  # Namespace package; leaf modules are checked below.
            expected = self.project.joinpath(*local_name.split('.')) if local_name.startswith('native') else \
                self.project.joinpath('src', *local_name.split('.'))
            expected = expected / '__init__.py' if Path(location).name == '__init__.py' else expected.with_suffix('.py')
            if Path(location).resolve() != expected.resolve():
                raise AcquisitionNotReady('read_only_import_origin_mismatch:' + local_name)
        return module

    def _new_session(self, context, path, control):
        module = self._load_module('native.module_watch')
        timeout = min(self.read_timeout, control.deadline - control.clock())
        control.check()
        return module.ModuleWatchSession(self.project / COLLECTOR_RELATIVE,
            {'pid': context.pid, 'creation': context.creation, 'path': context.executable},
            context.build_id, output=path / 'reads.jsonl', timeout=timeout)

    def _probe(self, session, context, control, emit):
        module = self._load_module('native.registered_ui_probe')
        if module.BUILD_ID != context.build_id:
            raise AcquisitionNotReady('registered_probe_build_mismatch')
        remaining = min(20.0, control.deadline - control.clock())
        if remaining < 1:
            raise AcquisitionError('read_only_capture_budget_exhausted')
        # No optional focus path, address, selector or research mode is exposed.
        return module.probe_registered_ui(session,
            game={'pid': context.pid, 'creation': context.creation, 'path': context.executable},
            session_id=context.session_id, details=True, emit=emit,
            limits=module.Limits(max_requests=12000, max_seconds=remaining))

    def capture(self, context: ProductContext, control: CaptureControl) -> BackendCapture:
        self._owner()
        if self.capture_attempted:
            raise AcquisitionError('read_only_backend_capture_already_used')
        self.capture_attempted = True
        before = self._verify_pins(control)
        if context.build_id != self.pins.build_id:
            raise AcquisitionNotReady('read_only_context_build_mismatch')
        if self._load_module('native.registered_ui_probe').BUILD_ID != context.build_id:
            raise AcquisitionNotReady('registered_probe_build_mismatch')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', context.session_id):
            raise AcquisitionNotReady('read_only_session_id_invalid')
        output = self.project / 'runtime/menu-acquisition' / context.session_id / str(context.generation) / uuid.uuid4().hex
        output.mkdir(parents=True, exist_ok=False)
        self.session = self._new_session(context, output, control)
        control.check()
        self.session.__enter__()
        control.check()
        if self.session.digest != before['collector_sha256']:
            raise AcquisitionError('opened_collector_pin_mismatch')
        guarded = _GuardedSession(self.session, control)
        with (output / 'requests.jsonl').open('x', encoding='utf-8') as requests:
            def emit(item):
                control.check()
                requests.write(json.dumps(item, ensure_ascii=False, allow_nan=False) + '\n')
                requests.flush()
                control.check()
            result = self._probe(guarded, context, control, emit)
        control.check()
        after = self._verify_pins(control)
        if before != after:
            raise AcquisitionError('read_only_pins_changed_during_capture')
        if not isinstance(result, dict):
            raise AcquisitionError('read_only_probe_result_invalid')
        valid_identity = (result.get('build_id') == context.build_id and result.get('session_id') == context.session_id
            and result.get('game') == {'pid': context.pid, 'creation': context.creation, 'path': context.executable})
        fixed_scope = (result.get('product_eligible') is False and result.get('generation') is None
            and result.get('aba_excluded') is False and result.get('atomic_snapshot') is False
            and result.get('active_input_owner_verified') is False and result.get('modal_order_verified') is False
            and result.get('input_delivery_verified') is False and result.get('global_uniqueness_verified') is False
            and result.get('object_lifetime') == 'unproven' and result.get('manual_address_input') is False)
        if not valid_identity or not fixed_scope:
            raise AcquisitionError('read_only_probe_identity_or_scope_mismatch')
        fields = ()
        if result.get('complete') is True:
            end = result.get('packet_end', {})
            if end.get('validated') is not True or end.get('pending') is not False:
                raise AcquisitionError('read_only_probe_native_end_unverified')
            candidates = result.get('candidates')
            if (not isinstance(candidates, list) or type(result.get('candidate_count')) is not int
                    or result['candidate_count'] != len(candidates) or len(candidates) > 8):
                raise AcquisitionError('read_only_candidate_count_invalid')
            fields = tuple(sorted({str(c['root_class']) + '/' + c.get('details', {}).get('menu_state', '')
                for c in candidates if c.get('details', {}).get('menu_state') in _SUPPORTED}))
            outcome = 'captured' if fields else 'unsupported'
        elif result.get('complete') is False:
            if any(k in result for k in ('registry', 'button_groups', 'candidates', 'candidate_count')):
                raise AcquisitionError('invalidated_probe_retained_candidates')
            outcome = 'invalidated'
        else:
            raise AcquisitionError('read_only_probe_complete_not_boolean')
        diagnostic = {'raw_result': result, 'pins': before, 'output_directory': str(output),
                      'product_eligible': False, 'lifetime_generation': None,
                      'acquisition_complete': False,
                      'host_context_validation': 'caller_before_and_after_required',
                      'collector_cleanup_validation': 'caller_worker_close_required'}
        (output / 'summary.json').write_text(json.dumps(diagnostic, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        control.check()
        return BackendCapture(outcome, diagnostic, local_fields=fields, pins_verified=True)

    def close(self) -> ProviderStopProof:
        self._owner()
        if self.session is not None:
            self.session.close()  # Original child handle only; retry retains it.
            child = getattr(self.session, 'child', None)
            reader = getattr(self.session, 'reader_thread', None)
            if child is not None or reader is not None and reader.is_alive():
                return ProviderStopProof(pending_jobs=1, detail='read_only_collector_cleanup_pending')
            self.session = None
        return ProviderStopProof(instrumentation_used=False, no_attach_verified=True,
            restoration_verified=False, recovery_required=False,
            detail='read_only_collector_and_reader_closed_no_game_exit_requested')
