"""Short operational notices, separate from game semantics and milestones."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Iterator

from .i18n import pick, t


class _LocalizedMapping(Mapping[str, str]):
    def __init__(self, pairs: dict[str, tuple[str, str]]) -> None:
        self._pairs = pairs

    def __getitem__(self, key: str) -> str:
        ko, en = self._pairs[key]
        return pick(ko, en)

    def __iter__(self) -> Iterator[str]:
        return iter(self._pairs)

    def __len__(self) -> int:
        return len(self._pairs)

    def __contains__(self, key: object) -> bool:
        return key in self._pairs


_PHRASE_PAIRS: dict[str, tuple[str, str]] = {
    'launching': (
        '연구 시험. 런처에서 게임을 시작합니다.',
        'Research test. Starting the game from the launcher.',
    ),
    'waiting_for_game': (
        '연구 시험. 게임 실행을 기다리고 있습니다.',
        'Research test. Waiting for the game to launch.',
    ),
    'observing': (
        '연구 시험. 게임 연결과 수집을 시작했습니다.',
        'Research test. Connected to the game and started observation.',
    ),
    'waiting_for_stopped_launch': (
        '연구 중지. 이미 전달된 실행 요청의 결과를 확인하고 있습니다.',
        'Research stop. Checking the outcome of the already sent launch request.',
    ),
    'stopping': (
        '연구 입력과 수집을 중지합니다.',
        'Stopping research input and observation.',
    ),
    'closed': (
        '연구 시험을 종료했습니다.',
        'Research test closed.',
    ),
}
PHRASES: Mapping[str, str] = _LocalizedMapping(_PHRASE_PAIRS)

_FAILURE_DETAILS: dict[str, tuple[str, str]] = {
    'state_file': (
        '실행 상태 기록 파일을 갱신하지 못했습니다.',
        'Could not update the runner state record file.',
    ),
    'key_release': (
        '눌린 키의 해제를 확인하지 못했습니다.',
        'Could not confirm release of a held key.',
    ),
    'game_exited': (
        '게임이 예기치 않게 종료됐습니다.',
        'The game exited unexpectedly.',
    ),
    'foreground': (
        '입력 대상 창이 바뀌었습니다.',
        'The foreground target window changed.',
    ),
    'build': (
        '게임 실행파일 검사를 통과하지 못했습니다.',
        'Game executable verification failed.',
    ),
    'launcher': (
        '런처와 게임 시작 상태를 확인하지 못했습니다.',
        'Could not confirm launcher or game launch state.',
    ),
    'multiple_games': (
        '여러 게임 프로세스가 감지됐습니다.',
        'Multiple game processes were detected.',
    ),
    'unclassified': (
        '시험 실행 중 오류가 발생했습니다.',
        'An error occurred during the test run.',
    ),
}

_FAILURE_CODE_ALIASES: dict[str, str] = {
    'state_file': 'state_file',
    'key_release': 'key_release',
    'key_release_failed': 'key_release',
    'game_exited': 'game_exited',
    'foreground': 'foreground',
    'foreground_changed': 'foreground',
    'build': 'build',
    'build_mismatch': 'build',
    'executable_verification_failed': 'build',
    'launcher': 'launcher',
    'launcher_authentication_required': 'launcher',
    'launcher_not_ready': 'launcher',
    'launch_timeout': 'launcher',
    'multiple_games': 'multiple_games',
    'unclassified': 'unclassified',
}


def _detail_for(reason: str) -> tuple[str, str]:
    ko, en = _FAILURE_DETAILS[reason]
    return reason, pick(ko, en)


def failure_reason(error: str | BaseException | None, *, code: str | None = None) -> tuple[str, str]:
    """Describe a bounded known category; never speak paths or arbitrary errors."""
    raw_code = code if isinstance(code, str) and code.strip() else (
        getattr(error, 'code', None) if error is not None and not isinstance(error, str) else None
    )
    if isinstance(raw_code, str) and raw_code.strip():
        mapped = _FAILURE_CODE_ALIASES.get(raw_code.strip().casefold())
        if mapped is not None:
            return _detail_for(mapped)
    text = '' if error is None else str(error)
    low = text.casefold()
    if 'active.json' in low and (
        'winerror 5' in low
        or 'winerror 32' in low
        or 'access is denied' in low
        or 'being used by another process' in low
    ):
        return _detail_for('state_file')
    if 'key_release_failed' in low:
        return _detail_for('key_release')
    if 'game_exited' in low:
        return _detail_for('game_exited')
    if '전경' in text or 'foreground' in low:
        return _detail_for('foreground')
    if (
        '해시' in text
        or '게임 파일' in text
        or '실행파일' in text
        or 'executable' in low
        or 'sha-256' in low
        or 'sha256' in low
        or 'hash' in low
        or 'build_id' in low
        or 'game file' in low
    ):
        return _detail_for('build')
    if (
        '로그인' in text
        or '런처' in text
        or 'launcher' in low
        or 'log in' in low
        or 'login' in low
        or 'authentication' in low
    ):
        return _detail_for('launcher')
    if ('여러' in text and '프로세스' in text) or ('multiple' in low and ('process' in low or 'game' in low)):
        return _detail_for('multiple_games')
    return _detail_for('unclassified')


class RunnerFeedback:
    def __init__(self, transport, record_callback=None):
        self.transport = transport
        self.record_callback = record_callback
        self.last_key = None

    def publish(self, state: dict) -> dict | None:
        phase = state.get('phase')
        reason = None
        if phase == 'failed':
            raw_error = state.get('last_error')
            raw_code = state.get('last_error_code')
            reason, detail = failure_reason(raw_error, code=raw_code)
            message = t(
                '연구 시험 오류. {detail} 추가 입력을 중단했습니다.',
                'Research test error. {detail} Further input has been stopped.',
                detail=detail,
            )
        else:
            message = PHRASES.get(phase)
        if message is None:
            return None
        key = (phase, reason)
        if key == self.last_key:
            return None
        self.last_key = key
        result = {
            'channel': 'runner_notice', 'phase': phase, 'reason': reason,
            'text': message, 'observed_at': datetime.now(timezone.utc).isoformat(),
            'speech_result': None, 'braille_result': None, 'user_heard': None,
            'product_semantics': False,
        }
        # A broken trace, speech transport, or Braille display must not prevent
        # the other channel or process/input cleanup from being attempted.
        if self.transport is not None:
            for channel, method in [('speech', 'speak'), ('braille', 'braille')]:
                try:
                    result[channel + '_result'] = getattr(self.transport, method)(message)
                except Exception as error:
                    result[channel + '_error_type'] = type(error).__name__
        if self.record_callback:
            try:
                self.record_callback(result.copy())
            except Exception as error:
                result['record_error_type'] = type(error).__name__
        return result
