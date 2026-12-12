"""Explicit NVDA Controller Client transport; no download or NVDA settings changes."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable
from xml.sax.saxutils import escape

from .process_control import same_identity
from .windows import process_identity


# Controller Client has one callback pointer per loaded client DLL, not one
# callback per transport instance. All users of this wrapper share this gate.
_SSML_CALLBACK_GATE = threading.Lock()
_RETAINED_SSML_CALLBACKS: list[tuple[object, object]] = []
_MARK_CALLBACK = getattr(ctypes, 'WINFUNCTYPE', ctypes.CFUNCTYPE)(ctypes.c_ulong, ctypes.c_wchar_p)


class NvdaUnavailable(RuntimeError):
    pass


def _verified_settlement(peer, probe) -> bool:
    if not isinstance(peer, dict) or not isinstance(probe, dict):
        return False
    reported_peer = probe.get('nvda_peer')
    code = probe.get('status_code')
    return (type(peer.get('pid')) is int and peer['pid'] > 0
            and type(peer.get('creation')) is int and peer['creation'] > 0
            and isinstance(reported_peer, dict) and same_identity(peer, reported_peer)
            and type(code) is int
            and (code, probe.get('outcome')) in ((0, 'completed'), (1223, 'cancelled'))
            and all(probe.get(field) is True for field in (
                'submitted', 'sync_returned', 'start_mark_received', 'callback_released',
                'client_rpc_cleanup_verified'))
            and probe.get('callback_error') is None and probe.get('error_type') is None)


def has_nvda_queue_settlement(result: dict, utterance_token: str) -> bool:
    probe = result.get('queue_settlement')
    return (result.get('completion_basis') == 'ordered_silent_ssml'
            and result.get('completion_uncertainty') is None
            and result.get('client_rpc_cleanup_verified') is True
            and _verified_settlement(result.get('nvda_peer'), probe)
            and probe.get('utterance_token') == utterance_token
            and isinstance(probe.get('token'), str)
            and re.fullmatch('[0-9a-f]{32}', probe['token']) is not None
            and probe['token'] != utterance_token)


@contextmanager
def _locked_library_file(path: Path):
    """Prevent replacement/writes while validating and loading the selected DLL."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                          ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
    open_file.restype = ctypes.c_void_p
    close = kernel.CloseHandle
    close.argtypes, close.restype = [ctypes.c_void_p], ctypes.c_int
    handle = open_file(str(path), 0x80000000, 1, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise NvdaUnavailable(f"Cannot lock Controller Client for verified loading: {ctypes.get_last_error()}")
    try:
        yield
    finally:
        close(handle)


@dataclass(frozen=True)
class NvdaLibraryCandidate:
    path: str
    sha256: str
    machine: str
    signature_status: str
    publisher: str

    @property
    def trusted(self) -> bool:
        publisher = self.publisher.casefold()
        return (
            self.machine == "AMD64" and self.signature_status == "Valid"
            and any(part.strip() in {"cn=nv access limited", "cn=nv access ltd", "cn=nv access"}
                    for part in publisher.split(","))
        )

    def to_dict(self) -> dict[str, str | bool]:
        return {**asdict(self), "trusted": self.trusted}


def inspect_library(path: str | Path) -> NvdaLibraryCandidate:
    path = Path(path).expanduser().resolve(strict=True)
    data = path.read_bytes()
    if len(data) < 64 or data[:2] != b"MZ":
        raise NvdaUnavailable("Controller Client is not a PE library")
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if offset + 6 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        raise NvdaUnavailable("Controller Client has an invalid PE header")
    machine_code = struct.unpack_from("<H", data, offset + 4)[0]
    machine = "AMD64" if machine_code == 0x8664 else f"0x{machine_code:04x}"
    status, publisher = "Unavailable", ""
    if sys.platform == "win32":
        env = os.environ.copy()
        env["ELITE_ACCESS_NVDA_LIBRARY_TO_INSPECT"] = str(path)
        script = (
            "$ErrorActionPreference='Stop'; "
            "Import-Module ($PSHOME+'\\Modules\\Microsoft.PowerShell.Security\\Microsoft.PowerShell.Security.psd1'); "
            "Import-Module ($PSHOME+'\\Modules\\Microsoft.PowerShell.Utility\\Microsoft.PowerShell.Utility.psd1'); "
            "$s=Get-AuthenticodeSignature -LiteralPath $env:ELITE_ACCESS_NVDA_LIBRARY_TO_INSPECT; "
            "[pscustomobject]@{status=[string]$s.Status;publisher=[string]$s.SignerCertificate.Subject}"
            "|ConvertTo-Json -Compress"
        )
        try:
            result = subprocess.run(
                [str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
                 "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                timeout=20, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            signature = json.loads(result.stdout)
            status, publisher = signature.get("status", "Unavailable"), signature.get("publisher", "")
        except (OSError, subprocess.SubprocessError, ValueError):
            status = "InspectionFailed"
    return NvdaLibraryCandidate(str(path), hashlib.sha256(data).hexdigest(), machine, status, publisher)


def discover_libraries(extra_roots: Iterable[str | Path] = ()) -> list[NvdaLibraryCandidate]:
    """Read known NVDA/plugin folders only; never inspect credential/config files."""
    roots: list[Path] = []
    roots.append(Path(__file__).resolve().parents[2] / "vendor" / "nvda-controller")
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(variable):
            roots.append(Path(os.environ[variable]) / "NVDA")
    if os.environ.get("LOCALAPPDATA"):
        roots.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "NVDA")
    roots.append(Path.home() / ".codex" / "plugins" / "cache")
    roots.extend(Path(root).expanduser() for root in extra_roots)
    candidates: list[NvdaLibraryCandidate] = []
    seen: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        paths = [root] if root.is_file() else root.rglob("*.dll")
        for path in paths:
            if path.name.casefold() not in {"nvdacontrollerclient.dll", "nvdacontrollerclient64.dll"}:
                continue
            try:
                resolved = path.resolve(strict=True)
                if resolved in seen:
                    continue
                seen.add(resolved)
                candidates.append(inspect_library(resolved))
            except (OSError, NvdaUnavailable):
                continue
    return sorted(candidates, key=lambda item: (not item.trusted, item.path.casefold()))


class NvdaTransport:
    def __init__(self, dll_path: str | Path | None = None, *, expected_sha256: str | None = None) -> None:
        self.dll_path = Path(dll_path) if dll_path is not None else None
        self.expected_sha256 = expected_sha256.lower() if expected_sha256 else None
        self._library = None
        self.candidate: NvdaLibraryCandidate | None = None
        self.last_error: str | None = None

    def _load(self):
        if self._library is not None:
            return self._library
        if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8:
            raise NvdaUnavailable("NVDA transport requires Windows x64 Python")
        if self.dll_path is None:
            candidates = [candidate for candidate in discover_libraries() if candidate.trusted]
            if not candidates:
                raise NvdaUnavailable("No signed NV Access x64 Controller Client found; specify an existing DLL")
            self.dll_path = Path(candidates[0].path)
        self.dll_path = self.dll_path.expanduser().resolve(strict=True)
        with _locked_library_file(self.dll_path):
            candidate = inspect_library(self.dll_path)
            if not candidate.trusted:
                raise NvdaUnavailable("Controller Client requires a valid NV Access signature and AMD64 machine")
            if self.expected_sha256 is not None and candidate.sha256 != self.expected_sha256:
                raise NvdaUnavailable("Controller Client SHA-256 differs from the selected artifact")
            # Use an absolute path and safe dependency search. Discovery never loads a DLL.
            library = ctypes.WinDLL(candidate.path, winmode=0x00001100)
        for name, args in (
            ("nvdaController_testIfRunning", []),
            ("nvdaController_speakText", [ctypes.c_wchar_p]),
            ("nvdaController_brailleMessage", [ctypes.c_wchar_p]),
            ("nvdaController_cancelSpeech", []),
        ):
            try:
                function = getattr(library, name)
            except AttributeError as exc:
                raise NvdaUnavailable(f"Controller Client export is missing: {name}") from exc
            function.argtypes, function.restype = args, ctypes.c_ulong
        self.candidate, self._library = candidate, library
        return library

    def available(self) -> bool:
        """Calls testIfRunning only; does not speak, cancel speech, or write Braille."""
        try:
            status = self._load().nvdaController_testIfRunning()
            if status != 0:
                self.last_error = f"NVDA is unavailable (status {status})"
                return False
            self.last_error = None
            return True
        except (OSError, NvdaUnavailable) as exc:
            self.last_error = str(exc)
            return False

    @staticmethod
    def _validate_text(text: str) -> None:
        if not isinstance(text, str) or not text.strip() or "\0" in text or len(text) > 4096:
            raise ValueError("NVDA message must be nonempty text without NUL, at most 4096 characters")

    def speak(self, text: str, interrupt: bool = False) -> int:
        self._validate_text(text)
        library = self._load()
        if library.nvdaController_testIfRunning() != 0:
            raise NvdaUnavailable("NVDA is not running or Controller Client access failed")
        if interrupt:
            status = library.nvdaController_cancelSpeech()
            if status != 0:
                raise NvdaUnavailable(f"NVDA cancelSpeech failed: {status}")
        status = library.nvdaController_speakText(text)
        if status != 0:
            raise NvdaUnavailable(f"NVDA speakText failed: {status}")
        return int(status)

    def braille(self, text: str) -> int:
        self._validate_text(text)
        library = self._load()
        if library.nvdaController_testIfRunning() != 0:
            raise NvdaUnavailable("NVDA is not running or Controller Client access failed")
        status = library.nvdaController_brailleMessage(text)
        if status != 0:
            raise NvdaUnavailable(f"NVDA brailleMessage failed: {status}")
        return int(status)

    def cancel_speech(self) -> int:
        """Request NVDA-wide cancellation; zero means queued, not completed.

        The product queue calls this only after its own leading SSML mark, and
        keeps the synchronous speech call until completion/cancellation returns.
        NVDA offers no cancellation restricted to one client or utterance.
        """
        status = self._load().nvdaController_cancelSpeech()
        if status != 0:
            raise NvdaUnavailable(f"NVDA cancelSpeech failed: {status}")
        return int(status)

    def speak_ssml(self, text: str, *, token: str, on_started, priority: int = 0) -> dict:
        """Send marked speech. The caller retains its worker through settlement."""
        self._validate_text(text)
        if any(not (c in '\t\n\r' or '\x20' <= c <= '\ud7ff'
                       or '\ue000' <= c <= '\ufffd' or '\U00010000' <= c <= '\U0010ffff') for c in text):
            raise ValueError('Speech text contains an invalid XML character')
        result = self._marked_ssml(escape(text), token=token, on_started=on_started, priority=priority)
        peer = result.get('nvda_peer')
        if result['completion_uncertainty'] != 'cancel_may_precede_queued_speech' or peer is None:
            return result

        # NVDA queues speech.speak before returning CANCELLED. Its event queue
        # is FIFO, and the speech manager drains equal and higher priorities
        # before this NORMAL request. A distinct synth mark on the same server
        # shows that the earlier text cannot play after the probe.
        for _ in range(2):
            probe_token = uuid.uuid4().hex
            probe = self._marked_ssml('<break time="40ms"/>', token=probe_token, on_started=lambda: None,
                                      priority=0, required_peer=peer)
            result['queue_settlement'] = {'utterance_token': token, 'token': probe_token, **probe}
            if _verified_settlement(peer, probe):
                result.update(outcome='cancelled', completion_basis='ordered_silent_ssml',
                              completion_uncertainty=None)
                break
            if not (probe['completion_uncertainty'] == 'cancel_may_precede_queued_speech'
                    and same_identity(peer, probe.get('nvda_peer'))):
                break
        return result

    @staticmethod
    def _speech_peer(library) -> dict | None:
        try:
            get_pid = library.nvdaController_getProcessId
            get_pid.argtypes, get_pid.restype = [ctypes.POINTER(ctypes.c_ulong)], ctypes.c_ulong
            pid = ctypes.c_ulong()
            if get_pid(ctypes.byref(pid)) == 0 and pid.value:
                return process_identity(pid.value)
        except (AttributeError, OSError):
            pass
        return None

    def _marked_ssml(self, body: str, *, token: str, on_started, priority: int,
                     required_peer: dict | None = None) -> dict:
        if (not isinstance(token, str) or not re.fullmatch('[a-zA-Z0-9_-]{1,128}', token)
                or not callable(on_started) or type(priority) is not int or priority not in (0, 1, 2)):
            raise ValueError('Invalid synchronous speech request')
        result = {'outcome': 'not_submitted', 'submitted': False, 'sync_returned': False,
                  'status_code': None, 'start_mark_received': False, 'end_mark_received': False,
                  'callback_released': True, 'callback_error': None, 'error_type': None,
                  'completion_basis': None, 'completion_uncertainty': None,
                  'client_rpc_cleanup_verified': False,
                  'user_heard': None}
        try:
            library = self._load()
            speak = library.nvdaController_speakSsml
            register = library.nvdaController_setOnSsmlMarkReachedCallback
            speak.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_int, ctypes.c_bool]
            speak.restype = ctypes.c_ulong
            register.argtypes, register.restype = [ctypes.c_void_p], ctypes.c_ulong
            if library.nvdaController_testIfRunning() != 0:
                raise NvdaUnavailable('NVDA synchronous speech is unavailable')
            peer = self._speech_peer(library)
            if required_peer is not None and not same_identity(required_peer, peer):
                result['error_type'] = 'nvda_peer_changed'
                return result
        except Exception as error:
            result['error_type'] = type(error).__name__
            return result
        if not _SSML_CALLBACK_GATE.acquire(blocking=False):
            result['error_type'] = 'ssml_callback_in_use'
            return result
        first, last = 'start-' + token, 'end-' + token

        @_MARK_CALLBACK
        def reached(name):
            try:
                if name == first and not result['start_mark_received'] and not result['end_mark_received']:
                    result['start_mark_received'] = True
                    on_started()
                elif name == last and result['start_mark_received'] and not result['end_mark_received']:
                    result['end_mark_received'] = True
                else:
                    result['callback_error'] = 'unexpected_or_duplicate_mark'
                    return 1
                return 0
            except Exception as error:
                result['callback_error'] = type(error).__name__
                return 1

        # Keep a strong Python reference until registration is successfully
        # cleared. Dropping a live ctypes callback could leave a dangling DLL
        # function pointer, including after a failed RPC.
        result['callback_released'] = False
        try:
            if register(reached) != 0:
                raise NvdaUnavailable('NVDA mark callback registration failed')
            ssml = f'<speak><mark name="{first}"/>{body}<mark name="{last}"/></speak>'
            result['submitted'] = True
            result['status_code'] = int(speak(ssml, -1, priority, False))
            result['sync_returned'] = True
        except Exception as error:
            result['error_type'] = type(error).__name__
        finally:
            try:
                if register(None) != 0:
                    raise NvdaUnavailable('NVDA mark callback release failed')
                result['callback_released'] = True
            except Exception as error:
                result['error_type'] = type(error).__name__
                _RETAINED_SSML_CALLBACKS.append((library, reached))
            if result['callback_released']:
                _SSML_CALLBACK_GATE.release()
        if not result['submitted'] and result['callback_released']:
            result['outcome'] = 'not_submitted'
        elif (result['sync_returned'] and result['callback_released']
              and result['callback_error'] is None and result['error_type'] is None):
            result['client_rpc_cleanup_verified'] = result['status_code'] in (0, 1223)
            if result['status_code'] == 0:
                result['outcome'] = 'completed'
                result['completion_basis'] = 'synchronous_api_success'
            elif result['status_code'] == 1223 and result['start_mark_received']:
                result['outcome'] = 'cancelled'
                result['completion_basis'] = 'synchronous_api_cancelled_after_start_mark'
            else:
                result['outcome'] = 'unverified'
                if result['status_code'] == 1223:
                    # speechCanceled is registered before queueFunction(speak).
                    # An external cancel can return this RPC before the queued
                    # speak runs. Do not discard that unresolved sequence.
                    result['completion_uncertainty'] = 'cancel_may_precede_queued_speech'
            if (result['client_rpc_cleanup_verified'] and peer is not None
                    and (required_peer is not None or result['completion_uncertainty'] is not None)
                    and same_identity(peer, self._speech_peer(library))):
                result['nvda_peer'] = peer
        else:
            result['outcome'] = 'unverified'
        return result
