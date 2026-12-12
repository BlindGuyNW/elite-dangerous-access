from __future__ import annotations
import json
import os
from pathlib import Path
import re
import subprocess
import time
from .windows import processes, same_process

_STEAM_URI = 'steam://rungameid/359320'
LIVE_HORIZONS_PRODUCT = 'Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)'
_MANIFEST_LIMIT = 1024 * 1024


def is_live_horizons_product(product: str | None) -> bool:
    return isinstance(product, str) and product.strip().casefold() == LIVE_HORIZONS_PRODUCT.casefold()


def _is_transient_disabled_play(state: object) -> bool:
    return (
        isinstance(state, dict)
        and state.get('kind') == 'launcher'
        and is_live_horizons_product(state.get('product'))
        and isinstance(state.get('button'), str)
        and state['button'].casefold() == 'play'
        and state.get('enabled') is False
    )


def wait_for_play_ready(
    desktop: Desktop,
    target: dict,
    initial_state: dict | None = None,
    *,
    stop=None,
    timeout: float = 15.0,
    poll_interval: float = 0.25,
) -> dict:
    """Wait boundedly while Live Horizons Play transitions from disabled to enabled."""
    _check_stop(stop)
    deadline = time.monotonic() + max(0.0, float(timeout))
    if initial_state is None:
        remaining = max(0.1, deadline - time.monotonic())
        state = desktop.call('inspect', target, stop=stop, timeout=remaining)
    else:
        state = initial_state
    while _is_transient_disabled_play(state):
        _check_stop(stop)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        delay = min(poll_interval, remaining)
        if stop is not None:
            stop.wait(delay)
        else:
            time.sleep(delay)
        _check_stop(stop)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        state = desktop.call('inspect', target, stop=stop, timeout=remaining)
    return state


_ACF_TOKEN = re.compile(r'\s+|//[^\r\n]*|"(?:[^"\\\r\n]|\\[^\r\n])*"|[{}]')


def _steamapps(launcher: Path) -> Path | None:
    if not any(parent.name.casefold() == 'steamapps' for parent in launcher.parents):
        return None
    common = launcher.parent.parent
    if (launcher.name.casefold() != 'edlaunch.exe' or common.name.casefold() != 'common'
            or common.parent.name.casefold() != 'steamapps'):
        raise RuntimeError('Steam 런처의 설치 경로를 확인할 수 없습니다.')
    return common.parent


def _launcher_entry(path: str) -> tuple[str, Path | None]:
    requested = Path(path)
    lexical_apps = _steamapps(requested)
    resolved = requested.resolve()
    resolved_apps = _steamapps(resolved)
    if lexical_apps is not None and lexical_apps.resolve() != resolved_apps:
        raise RuntimeError('Steam 런처가 해당 Steam 라이브러리 밖을 가리킵니다.')
    return (str(resolved), resolved_apps) if resolved_apps is not None else (path, None)


def _acf_tokens(text: str):
    offset = 0
    while offset < len(text):
        match = _ACF_TOKEN.match(text, offset)
        if match is None:
            raise ValueError('invalid ACF token')
        token = match.group()
        if token[0] in '"{}':
            yield token
        offset = match.end()


def _app_state(text: str) -> dict[str, str]:
    tokens = _acf_tokens(text)
    if next(tokens, None) != '"AppState"' or next(tokens, None) != '{':
        raise ValueError('missing AppState')
    fields = {}
    depth = 1
    for key in tokens:
        if key == '}':
            depth -= 1
            if depth == 0:
                if next(tokens, None) is not None:
                    raise ValueError('trailing ACF data')
                return fields
            continue
        if not key.startswith('"'):
            raise ValueError('invalid ACF key')
        value = next(tokens, '')
        field = key[1:-1].casefold()
        if depth == 1 and field in ('appid', 'installdir'):
            if field in fields or not value.startswith('"'):
                raise ValueError('invalid AppState field')
            fields[field] = value[1:-1]
        if value == '{':
            depth += 1
        elif not value.startswith('"'):
            raise ValueError('invalid ACF value')
    raise ValueError('unclosed AppState')


def _verify_steam_entry(path: str, steamapps: Path) -> None:
    manifest = steamapps / 'appmanifest_359320.acf'
    try:
        if manifest.resolve(strict=True) != manifest:
            raise ValueError('redirected app manifest')
        with manifest.open('rb') as stream:
            raw = stream.read(_MANIFEST_LIMIT + 1)
        if len(raw) > _MANIFEST_LIMIT:
            raise ValueError('app manifest too large')
        fields = _app_state(raw.decode('utf-8-sig'))
        directory = fields.get('installdir', '')
        if (fields.get('appid') != '359320' or not directory or directory in ('.', '..')
                or directory.endswith(('.', ' ')) or re.search(r'[<>:"/\\|?*\x00-\x1f]', directory)):
            raise ValueError('invalid Steam app or install directory')
        launcher = steamapps / 'common' / directory / 'EDLaunch.exe'
        if launcher.resolve(strict=True) != Path(path) or not launcher.is_file():
            raise ValueError('Steam launcher path mismatch')
    except (OSError, RuntimeError, ValueError) as error:
        raise RuntimeError('Steam 매니페스트에서 Elite Dangerous(359320) 런처 경로를 확인하지 못했습니다.') from error


class DesktopCancelled(RuntimeError):
    """The user stopped launcher work before its next operation."""


def _check_stop(stop):
    if stop is not None and stop.is_set():
        raise DesktopCancelled('중지 요청으로 런처 작업을 취소했습니다.')


class Desktop:
    def __init__(self, project: Path):
        self.helper = project / 'build' / 'runner' / 'desktop-helper.exe'

    def call(self, action: str, target: dict, *, stop=None, timeout: float = 30, _deadline=None) -> dict:
        _check_stop(stop)
        confirmation_deadline = None
        if action == 'confirm-steam':
            confirmation_deadline = time.monotonic() + timeout
            if _deadline is not None:
                confirmation_deadline = min(confirmation_deadline, _deadline)
            path, steamapps = _launcher_entry(target['path'])
            if steamapps is None or path.casefold() != target['path'].casefold():
                raise RuntimeError('Steam 확인 요청의 런처 경로를 검증하지 못했습니다.')
            _verify_steam_entry(path, steamapps)
        if not self.helper.is_file():
            raise RuntimeError('runner/build.ps1을 먼저 실행하십시오.')
        if not same_process(target):
            raise RuntimeError('대상 프로세스가 변경되었습니다.')
        arguments = [str(self.helper), action, str(target['pid']), str(target['creation']), target['path']]
        if action == 'select-product':
            arguments.append(LIVE_HORIZONS_PRODUCT)
        if action == 'play':
            inspected = self.call('inspect', target, stop=stop)
            product = inspected.get('product', '')
            if not is_live_horizons_product(product):
                raise RuntimeError('검증한 Live Horizons 제품 선택과 다릅니다. 제품별 실행 경로를 먼저 확인하십시오.')
            arguments.append(product)
        _check_stop(stop)
        if not same_process(target):
            raise RuntimeError('대상 프로세스가 변경되었습니다.')
        if confirmation_deadline is not None:
            timeout = confirmation_deadline - time.monotonic()
            if timeout <= 0:
                raise RuntimeError('Steam 확인 요청 시간이 초과되었습니다.')
        _check_stop(stop)
        result = subprocess.run(arguments,
                                capture_output=True, text=True, encoding='utf-8', timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or 'Windows 조작 실패')
        _check_stop(stop)
        if action in ('inspect', 'confirm-steam') and not same_process(target):
            raise RuntimeError('대상 프로세스가 변경되었습니다.')
        return json.loads(result.stdout)

    def wait_for_play_ready(
        self,
        target: dict,
        initial_state: dict | None = None,
        *,
        stop=None,
        timeout: float = 15.0,
        poll_interval: float = 0.25,
    ) -> dict:
        """Bounded retry while Live Horizons Play transitions from disabled to enabled."""
        return wait_for_play_ready(
            self,
            target,
            initial_state,
            stop=stop,
            timeout=timeout,
            poll_interval=poll_interval,
        )

    def ensure_live_horizons(
        self,
        target: dict,
        *,
        stop=None,
        timeout: float = 15.0,
        initial_state: dict | None = None,
        wait_for_play: bool = False,
        play_timeout: float = 15.0,
        poll_interval: float = 0.25,
    ) -> dict:
        """Inspect a running Frontier Launcher and proactively switch it to Live Horizons if needed."""
        state = initial_state if initial_state is not None else self.call('inspect', target, stop=stop, timeout=timeout)
        kind = state.get('kind')
        if kind not in ('launcher', 'launcher_versions_page'):
            return {'status': kind or 'not_ready', 'observation': state}
        product = state.get('product')
        if kind == 'launcher' and is_live_horizons_product(product):
            observation = state
            if wait_for_play and _is_transient_disabled_play(state):
                observation = self.wait_for_play_ready(
                    target,
                    state,
                    stop=stop,
                    timeout=play_timeout,
                    poll_interval=poll_interval,
                )
            return {'status': 'already_horizons', 'observation': observation}
        switched = self.call('select-product', target, stop=stop, timeout=timeout)
        observation = switched
        if wait_for_play:
            post_initial = switched if _is_transient_disabled_play(switched) else None
            observation = self.wait_for_play_ready(
                target,
                post_initial,
                stop=stop,
                timeout=play_timeout,
                poll_interval=poll_interval,
            )
        return {'status': 'switched', 'previous_product': product, 'observation': observation}

    def launcher(self, path: str, *, stop=None, timeout: float = 30.0) -> dict:
        deadline = time.monotonic() + max(0.1, float(timeout))
        _check_stop(stop)
        path, steamapps = _launcher_entry(path)
        target = None
        launched = False
        waiting_for_play = False
        confirmation_requested = False

        def timeout_error():
            if waiting_for_play:
                return RuntimeError('런처 Play 버튼이 사용 가능해지기를 기다리는 시간이 초과되었습니다.')
            if confirmation_requested:
                return RuntimeError('Steam 확인 후 런처 준비를 기다리는 시간이 초과되었습니다.')
            return RuntimeError('런처 창을 기다리는 시간이 초과되었습니다.')

        def matching_launchers():
            found = [p for p in processes('EDLaunch.exe') if p['path'].casefold() == path.casefold()]
            if len(found) > 1:
                raise RuntimeError('런처 프로세스가 여러 개입니다.')
            return found

        while True:
            _check_stop(stop)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise timeout_error()
            found = matching_launchers()
            if target is not None:
                if not found or any(found[0][key] != target[key] for key in ('pid', 'creation')) \
                        or found[0]['path'].casefold() != target['path'].casefold():
                    raise RuntimeError('대상 런처 프로세스가 변경되었습니다.')
            elif found:
                target = dict(found[0])
            elif not launched:
                _check_stop(stop)
                # Start the launcher at most once per readiness attempt.
                if steamapps is not None:
                    _verify_steam_entry(path, steamapps)
                    _check_stop(stop)
                    if time.monotonic() >= deadline:
                        raise timeout_error()
                    # Manifest I/O can overlap another launch. Recheck before
                    # dispatching the fixed URI and keep the original deadline.
                    found = matching_launchers()
                    if found:
                        target = dict(found[0])
                    else:
                        _check_stop(stop)
                        if time.monotonic() >= deadline:
                            raise timeout_error()
                        try:
                            os.startfile(_STEAM_URI)
                        except OSError as error:
                            raise RuntimeError('Elite Dangerous Steam 링크를 열지 못했습니다.') from error
                        launched = True
                else:
                    subprocess.Popen([path], cwd=str(Path(path).parent))
                    launched = True
            if target is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise timeout_error()
                state = self.call('inspect', target, stop=stop, timeout=remaining)
                _check_stop(stop)
                if time.monotonic() >= deadline:
                    raise timeout_error()
                if state.get('kind') == 'launcher_login_required':
                    if (steamapps is None or state.get('steam_linked_confirmation') is not True
                            or state.get('enabled') is not True or state.get('button') != 'log in with steam'):
                        return target
                    waiting_for_play = False
                    if not confirmation_requested:
                        confirmation_requested = True
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise timeout_error()
                        response = self.call('confirm-steam', target, stop=stop, timeout=remaining,
                                             _deadline=deadline)
                        if (type(response) is not dict or response.get('kind') != 'launcher_steam_confirmation_requested'
                                or response.get('requested') is not True):
                            raise RuntimeError('Steam 확인 요청 결과를 확인하지 못했습니다.')
                else:
                    waiting_for_play = (state.get('kind') == 'launcher'
                        and is_live_horizons_product(state.get('product'))
                        and isinstance(state.get('button'), str) and state['button'].casefold() == 'play'
                        and state.get('enabled') is False)
                    if state.get('kind') in ('launcher', 'launcher_versions_page'):
                        # Only the exact known disabled Play state is transient.
                        # Update/install and another product remain for the
                        # caller's existing explicit rejection.
                        if not waiting_for_play:
                            return target
                    elif state.get('kind') != 'launcher_initializing' or state.get('reason') not in (
                             'no_visible_primary_window', 'missing_launcher_controls'):
                        raise RuntimeError('런처 준비 상태를 확인할 수 없습니다.')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise timeout_error()
            delay = min(0.25, remaining)
            if stop is not None:
                stop.wait(delay)
            else:
                time.sleep(delay)
