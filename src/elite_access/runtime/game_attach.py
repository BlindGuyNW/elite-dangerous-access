"""ProductWorker game process retention, attachment, and launcher Horizons selection."""
from __future__ import annotations

import time
from pathlib import Path

from .. import runtime_common as common
from ..desktop import Desktop, DesktopCancelled
from ..i18n import pick, t
from ..process_control import OwnedProcessHandle, same_identity
from ..windows import processes

_ORIG_VERIFY_EXECUTABLE = common.verify_executable
_ORIG_SHA256 = common.sha256


def _verify_session_executable(
    worker: object,
    path: Path,
    build_id: str,
    expected: dict | None = None,
) -> dict:
    """Verify executable build ID, reusing stat-validated session cache when unpatched."""
    if common.verify_executable is not _ORIG_VERIFY_EXECUTABLE or common.sha256 is not _ORIG_SHA256:
        if expected is None:
            return common.verify_executable(path, build_id)
        return common.verify_executable(path, build_id, expected)
    sig = common.executable_signature(path)
    if expected is not None and sig != expected:
        raise RuntimeError(pick(
            '시험 전후 게임 파일이 변경되었습니다.',
            'The game executable changed during verification.',
        ))
    path_key = str(path)
    cached = getattr(worker, '_verified_executable_cache', None)
    if (
        isinstance(cached, tuple)
        and len(cached) == 3
        and cached[0] == path_key
        and cached[1] == build_id
        and cached[2] == sig
    ):
        return dict(sig)
    verified_sig = (
        common.verify_executable(path, build_id)
        if expected is None
        else common.verify_executable(path, build_id, expected)
    )
    if isinstance(verified_sig, dict):
        worker._verified_executable_cache = (path_key, build_id, dict(verified_sig))
    return verified_sig


class GameAttachMixin:
    def retained_game(self) -> dict:
        if self.owned_handle is None:
            self._set_owner_live_cache('unknown')
            raise RuntimeError(pick(
                '제품이 보유한 게임 핸들이 없습니다. 저장 기록으로 재취득하지 않습니다.',
                'Product has no retained game handle and will not reacquire from saved records.',
            ))
        transition = self._input_exit_transition()
        if transition is not None and transition['status'] == 'pending':
            self._set_owner_live_cache('owner_exit_pending')
            return {'status': 'owner_exit_pending'}
        result = self.owned_handle.probe()
        if not same_identity(result.get('identity'), self.state['game']):
            self._set_owner_live_cache('unknown')
            raise RuntimeError(pick(
                '보유한 게임 핸들과 현재 관측 대상의 신원이 다릅니다.',
                'Retained game handle identity does not match the current target.',
            ))
        if (transition is None and result['status'] == 'running'
                and not self.owned_handle.matches(self.state['game'])):
            # The process can begin teardown between the wait and identity
            # query. Its image query may then fail before the handle signals.
            # Observe this exact capability for a short, bounded interval; do
            # not reacquire a PID or infer exit from failed identity queries.
            final = self.owned_handle.wait_exit(.1)
            if (isinstance(final, dict) and final.get('status') == 'exited'
                    and final.get('signaled') is True and final.get('handle_verified') is True
                    and type(final.get('exit_code')) is int
                    and same_identity(final.get('identity'), self.state['game'])):
                result = final
            else:
                transition = self._input_exit_transition()
                if transition is not None and transition['status'] == 'pending':
                    self._set_owner_live_cache('owner_exit_pending')
                    return {'status': 'owner_exit_pending'}
                self._set_owner_live_cache('unknown')
                raise RuntimeError(pick(
                    '보유한 게임 핸들의 현재 신원을 확인하지 못했습니다.',
                    'Could not verify the current identity of the retained game handle.',
                ))
        transition = self._input_exit_transition()
        if transition is not None:
            if transition['status'] == 'pending':
                self._set_owner_live_cache('owner_exit_pending')
                return {'status': 'owner_exit_pending'}
            observer = self.input_observer
            if observer.owned_handle is not self.owned_handle or observer.context is not self.context:
                self._set_owner_live_cache('unknown')
                raise RuntimeError('product_input_observer_failed')
            if result['status'] == 'running':
                result = self.owned_handle.probe()
            code = result.get('exit_code')
            if (result['status'] != 'exited' or result.get('handle_verified') is not True
                    or result.get('signaled') is not True or result.get('running') is not False
                    or not same_identity(result.get('identity'), self.state['game'])
                    or type(code) is not int or not 0 <= code <= 0xffffffff
                    or (transition['status'] == 'verified' and code != transition['exit_code'])
                    or not self.owned_handle.matches(self.state['game'], _exited_with_code=code)):
                self._set_owner_live_cache('unknown')
                raise RuntimeError('product_input_observer_failed')
        self.state['game_exit'] = result
        self.state['game_still_running'] = result['running']
        self._set_owner_live_cache(result.get('status', 'unknown'))
        return result

    def adopt_launched_game(self):
        deadline = time.monotonic() + common.LAUNCH_TIMEOUT
        stop_deadline = None
        while True:
            if self.stop.is_set() and stop_deadline is None:
                stop_deadline = time.monotonic() + common.LATE_START_TIMEOUT
            found = processes('EliteDangerous64.exe')
            if found:
                if len(found) != 1:
                    raise RuntimeError(pick(
                        '게임 프로세스가 여러 개여서 소유 대상을 확인하지 못했습니다.',
                        'Multiple game processes detected; could not verify the owned target.',
                    ))
                game = found[0]
                proof = common.game_launch_provenance(game, self.state['launch'], self.install['executable'])
                if not proof['verified']:
                    raise RuntimeError(pick(
                        '요청한 런처와 새 게임의 소유 관계가 확인되지 않았습니다.',
                        'Ownership link between the requested launcher and the new game could not be verified.',
                    ))
                # Acquire once at launch. A subsequent start uses this object,
                # never acquire(game) based on the broker's saved JSON.
                self.owned_handle = OwnedProcessHandle.acquire(game, launch=self.state['launch'], provenance=proof)
                self.state.update(game=game, game_owned=True, game_provenance=proof,
                                  owned_game_handle_retained=True)
                self.retained_game()
                self.record('system', 'game_identified', {'identity': game, 'owned': True})
                return
            if time.monotonic() >= min(deadline, stop_deadline or deadline):
                self.state['late_launch_unconfirmed'] = bool(self.stop.is_set())
                raise RuntimeError(pick(
                    '게임 시작을 확인하지 못했습니다. 로그인·런처 상태를 확인하십시오.',
                    'Could not confirm game launch. Check launcher and login status.',
                ))
            self.publish('waiting_for_game')
            time.sleep(.1)

    def attach_running_game(self, found: list[dict] | None = None) -> None:
        """Attach read-only (no termination authority) to an already-running verified game."""
        candidates = processes('EliteDangerous64.exe') if found is None else list(found)
        if not candidates:
            raise RuntimeError(pick(
                '연결할 실행 중인 게임을 찾지 못했습니다.',
                'No running game process found to attach to.',
            ))
        if len(candidates) != 1:
            raise RuntimeError(pick(
                '게임 프로세스가 여러 개여서 연결 대상을 확인하지 못했습니다.',
                'Multiple game processes detected; could not select a target to attach to.',
            ))
        game = candidates[0]
        _verify_session_executable(self, Path(self.install['executable']), self.install['build_id'], self.signature)
        self.owned_handle = OwnedProcessHandle.attach_readonly(
            game, expected_executable=self.install['executable'],
        )
        self.state.update(
            game=game,
            game_owned=True,
            game_attach_mode='attached_readonly',
            owned_game_handle_retained=True,
        )
        self.retained_game()
        self.record('system', 'game_identified', {
            'identity': game,
            'owned': False,
            'attach_mode': 'attached_readonly',
        })

    def _proactively_select_horizons_if_launcher_open(self) -> None:
        """When Frontier Launcher is open while waiting for the game, switch Odyssey/other SKUs to Live Horizons once."""
        desktop = Desktop(self.project)
        if not desktop.helper.is_file():
            return
        expected_path = str(self.install.get('launcher') or '')
        if not expected_path:
            return
        launchers = [
            p for p in processes('EDLaunch.exe')
            if str(p.get('path') or '').casefold() == expected_path.casefold()
        ]
        if len(launchers) != 1:
            return
        target = launchers[0]
        pid = int(target['pid'])
        creation = int(target['creation'])
        hwnd = target.get('hwnd')
        key = (pid, creation, int(hwnd)) if hwnd is not None else (pid, creation)
        if key in self._launcher_horizons_checked:
            return
        try:
            result = desktop.ensure_live_horizons(target, stop=self.stop, timeout=15.0)
        except DesktopCancelled:
            return
        except Exception as exc:
            self._launcher_horizons_checked.add(key)
            self.record('system', 'launcher_horizons_switch_failed', {
                'identity': target,
                'error': str(exc),
            })
            self.notice(pick(
                'Frontier 런처에서 Live Horizons 자동 전환을 완료하지 못했습니다. 런처 VERSIONS에서 Elite Dangerous: Horizons를 직접 선택해 주세요.',
                'Could not switch the Frontier launcher to Live Horizons automatically. Please select Elite Dangerous: Horizons in the launcher VERSIONS menu.',
            ))
            return
        if not isinstance(result, dict):
            return
        status = result.get('status')
        obs = result.get('observation') if isinstance(result.get('observation'), dict) else {}
        if status == 'already_horizons':
            self._launcher_horizons_checked.add(key)
            self.record('system', 'launcher_horizons_verified', {
                'identity': target,
                'observation': obs,
            })
        elif status == 'switched':
            self._launcher_horizons_checked.add(key)
            raw_prev = result.get('previous_product')
            prev = raw_prev if isinstance(raw_prev, str) else ''
            self.record('system', 'launcher_horizons_switched', {
                'identity': target,
                'previous_product': prev,
                'observation': obs,
            })
            self.notice(t(
                'Frontier 런처가 {prev} 상태로 되어 있어 Live Horizons로 자동 전환했습니다.',
                'Frontier launcher was set to {prev}; switched automatically to Live Horizons.',
                prev=prev or 'Odyssey',
            ))
