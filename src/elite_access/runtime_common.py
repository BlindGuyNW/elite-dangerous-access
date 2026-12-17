"""Shared pure runtime helpers used by both product and research coordinators.

Kept free of research-only imports (captures, scenario, progress, visual
evidence, ui_events) so product runtime pin closures only cover product code.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import uuid

from .environment import sha256
from .i18n import pick
from .process_control import process_ancestry, same_identity
from .windows import same_process

LAUNCH_TIMEOUT = 120
LATE_START_TIMEOUT = 10
CLOSE_TIMEOUT = 30
ATOMIC_REPLACE_TIMEOUT = 1.0
ATOMIC_REPLACE_MAX_ATTEMPTS = 16
STATE_READ_TIMEOUT = .25
STATE_READ_MAX_ATTEMPTS = 8


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def current_filetime() -> int:
    return time.time_ns() // 100 + 116444736000000000


def research_exit_classification(observation: dict, game: dict) -> str:
    """Classify an original retained witness result, independently of intent.

    This does not acquire a handle or infer exit from PID absence. Callers must
    use the witness retained when this worker first adopted the exact game.
    """
    identity = observation.get('identity') if isinstance(observation, dict) else None
    if (not isinstance(identity, dict) or not isinstance(game, dict)
            or any(type(item.get(key)) is not int or item[key] <= 0
                   for item in (identity, game) for key in ('pid', 'creation'))
            or any(not isinstance(item.get('path'), str) or not item['path'] for item in (identity, game))
            or not same_identity(identity, game) or observation.get('handle_verified') is not True
            or observation.get('method') != 'verified_handle_wait'):
        return 'unknown'
    if (observation.get('status') == 'running' and observation.get('running') is True
            and observation.get('signaled') is False and observation.get('exit_code') is None):
        return 'running'
    if (observation.get('status') != 'exited' or observation.get('running') is not False
            or observation.get('signaled') is not True or type(observation.get('exit_code')) is not int
            or not 0 <= observation['exit_code'] <= 0xffffffff):
        return 'unknown'
    return 'normal' if observation['exit_code'] == 0 else 'abnormal'


def executable_signature(path: Path) -> dict:
    info = path.stat()
    return {'device': info.st_dev, 'inode': info.st_ino, 'size': info.st_size,
            'mtime_ns': info.st_mtime_ns, 'ctime_ns': info.st_ctime_ns}


def verify_executable(path: Path, build_id: str, expected: dict | None = None, *,
                      digest_fn=None) -> dict:
    before = executable_signature(path)
    if expected is not None and before != expected:
        raise RuntimeError(pick(
            '시험 전후 게임 파일이 변경되었습니다.',
            'The game executable changed during verification.',
        ))
    digest = (sha256 if digest_fn is None else digest_fn)(path)
    after = executable_signature(path)
    if before != after or digest != build_id:
        raise RuntimeError(pick(
            '게임 실행파일 해시가 현재 시험 빌드와 다릅니다.',
            'The game executable hash does not match the current build.',
        ))
    return after


def game_launch_provenance(game: dict, launch: dict, executable: str, *,
                           ancestry_fn=None, same_process_fn=None) -> dict:
    ancestry = (process_ancestry if ancestry_fn is None else ancestry_fn)(game)
    linked = any(same_identity(parent, launch['launcher']) for parent in ancestry)
    verified = bool(game['path'].casefold() == executable.casefold()
                    and game['creation'] >= launch['requested_filetime']
                    and not launch['preexisting_games'] and linked
                    and (same_process if same_process_fn is None else same_process_fn)(game))
    return {'verified': verified, 'launch_id': launch['id'], 'game': game,
            'launcher': launch['launcher'], 'ancestry': ancestry, 'parent_link_verified': linked}


def atomic_json(path: Path, value: dict, *, replace_existing: bool = True,
                timeout: float | None = None, max_attempts: int | None = None):
    replace_timeout = ATOMIC_REPLACE_TIMEOUT if timeout is None else timeout
    replace_max_attempts = ATOMIC_REPLACE_MAX_ATTEMPTS if max_attempts is None else max_attempts
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    created = False
    try:
        with temporary.open('x', encoding='utf-8', newline='\n') as stream:
            created = True
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        deadline = time.monotonic() + replace_timeout
        delay = .01
        attempts = 0
        while True:
            attempts += 1
            try:
                if replace_existing:
                    os.replace(temporary, path)
                else:
                    # Publish complete bytes without replacing another writer's
                    # receipt. The link operation is exclusive and atomic; an
                    # exists-then-replace sequence would still race.
                    try:
                        os.link(temporary, path)
                    except FileExistsError:
                        return
                return
            except OSError as error:
                remaining = deadline - time.monotonic()
                # Windows readers can temporarily deny DELETE sharing, which
                # makes replacement fail with 5, 32 or 33. Never truncate the
                # destination as a fallback or retry unrelated I/O errors.
                if (getattr(error, 'winerror', None) not in {5, 32, 33}
                        or remaining <= 0 or attempts >= replace_max_attempts):
                    raise
                time.sleep(min(delay, remaining))
                delay = min(delay * 2, .1)
    finally:
        if created:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # Preserve the original write failure if another process also
                # holds the temporary file. It remains a named orphan, never
                # the published state.
                pass


def read_json(path: Path, *, encoding: str = 'utf-8',
              timeout: float | None = None, max_attempts: int | None = None) -> dict:
    """Retry only short Windows sharing/access collisions, never cached state.

    JSON/encoding errors and unrelated I/O errors are not retried. A timeout or
    attempt limit preserves the first access exception, including its path and
    Windows code. A file disappearing after denied access is not proof of an
    absent session, so that also preserves the first access exception. Reads
    never synthesize timestamps or write the file being observed.
    """
    read_timeout = STATE_READ_TIMEOUT if timeout is None else timeout
    read_max_attempts = STATE_READ_MAX_ATTEMPTS if max_attempts is None else max_attempts
    deadline = time.monotonic() + read_timeout
    delay, attempts, first_error = .01, 0, None
    while True:
        attempts += 1
        try:
            text = path.read_text(encoding=encoding)
            break
        except OSError as error:
            if isinstance(error, FileNotFoundError) and first_error is not None:
                raise first_error from error
            code = getattr(error, 'winerror', None)
            if code not in {5, 32, 33} and not (code is None and isinstance(error, PermissionError)):
                raise
            if first_error is None:
                first_error = error
            remaining = deadline - time.monotonic()
            if remaining <= 0 or attempts >= read_max_attempts:
                raise first_error
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, .05)
    return json.loads(text)
