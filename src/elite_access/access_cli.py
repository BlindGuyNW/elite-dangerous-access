"""Small product interface; research commands are deliberately absent."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import time

from . import i18n
from .cli import wait_receipt as _cli_wait_receipt
from .keyboard_preset import apply_keyboard_preset, keyboard_preset_status, restore_keyboard_preset
from .runtime import ProductWorker
from .runtime_manager import read_json, read_state, send_command, start

STATE_FRESHNESS_MARGIN_S = 5.5
STATE_FRESHNESS_WINDOW_S = max(
    3.0,
    float(ProductWorker.HEARTBEAT_PUBLISH_INTERVAL_S) + STATE_FRESHNESS_MARGIN_S,
)


def _clean_broker_close_state(project: Path, session_id: str) -> dict | None:
    """Return verified clean-close session state when the product broker already closed cleanly."""
    state_path = project / 'runtime' / 'sessions' / session_id / 'state.json'
    try:
        saved = read_json(state_path)
    except (FileNotFoundError, OSError, ValueError):
        return None
    if not isinstance(saved, dict):
        return None
    if (saved.get('mode') != 'product'
            or saved.get('session_id') != session_id
            or saved.get('phase') != 'closed'
            or saved.get('cleanup_state') != 'complete'
            or saved.get('cleanup_pending') is True
            or saved.get('last_error') is not None
            or saved.get('product_running') is not False):
        return None
    return saved


def wait_receipt(
    project: Path,
    result: dict,
    timeout: float = 10.0,
    *,
    allow_clean_close: bool = False,
) -> dict:
    """Wait for a queued product command receipt, returning promptly on clean broker close for stop."""
    if not allow_clean_close:
        return _cli_wait_receipt(project, result, timeout=timeout)
    command_id, session_id = result.get('queued'), result.get('session_id')
    if not command_id:
        return result
    if (not re.fullmatch('[0-9a-f]{32}', str(command_id))
            or not re.fullmatch('[A-Za-z0-9_-]{1,128}', str(session_id))):
        raise ValueError(i18n.pick(
            '명령 영수증 식별자가 유효하지 않습니다.',
            'Command receipt identifier is invalid.',
        ))
    receipt_path = project / 'runtime' / 'sessions' / session_id / 'receipts' / (command_id + '.json')
    deadline = time.monotonic() + timeout
    while True:
        try:
            receipt = read_json(receipt_path)
        except FileNotFoundError:
            receipt = None
        if receipt is not None:
            if receipt.get('id') != command_id or type(receipt.get('success')) is not bool:
                raise ValueError(i18n.pick(
                    '명령 영수증이 요청과 일치하지 않습니다.',
                    'Command receipt does not match the request.',
                ))
            return {**result, 'acknowledgement': 'processed', 'receipt': receipt}
        closed_state = _clean_broker_close_state(project, str(session_id))
        if closed_state is not None:
            # Prefer a real receipt if it landed just before state.json was observed.
            try:
                receipt = read_json(receipt_path)
            except FileNotFoundError:
                receipt = None
            if receipt is not None:
                if receipt.get('id') != command_id or type(receipt.get('success')) is not bool:
                    raise ValueError(i18n.pick(
                        '명령 영수증이 요청과 일치하지 않습니다.',
                        'Command receipt does not match the request.',
                    ))
                return {**result, 'acknowledgement': 'processed', 'receipt': receipt}
            return {
                **result,
                'acknowledgement': 'broker_closed_cleanly',
                'phase': 'closed',
                'cleanup_state': 'complete',
                'cleanup_pending': False,
                'receipt': {
                    'id': command_id,
                    'processed_at': closed_state.get('updated_at'),
                    'success': True,
                    'stop_requested': True,
                    'cleanup_complete': True,
                    'cleanup_pending': False,
                    'acknowledged_by': 'clean_broker_close',
                },
            }
        if time.monotonic() >= deadline:
            return {**result, 'acknowledgement': 'receipt_timeout', 'input_retried': False}
        time.sleep(.05)


def product_status(project: Path) -> dict:
    return _status_from_state(read_state(project))


def _status_from_state(state: dict) -> dict:
    if state.get('mode') != 'product':
        return {
            'mode': 'product',
            'phase': 'idle',
            'running': False,
            'broker_running': False,
            'occupied_by_research': bool(state.get('running')),
            'text': (
                i18n.pick('연구 실행기가 사용 중입니다.', 'The research runner is currently in use.')
                if state.get('running')
                else i18n.pick('접근성 실행기가 중지되어 있습니다.', 'The accessibility runner is stopped.')
            ),
        }
    try:
        stamp = datetime.fromisoformat(state.get('updated_at', ''))
        fresh = (
            stamp.tzinfo is not None
            and 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() <= STATE_FRESHNESS_WINDOW_S
        )
    except (ValueError, TypeError):
        fresh = False
    broker = state['running']
    running = bool(state.get('product_running')) if broker and fresh else (None if broker else False)
    phase = state['phase']
    pending = state.get('cleanup_state') == 'pending' and state.get('cleanup_pending') is True
    texts = {
        'product_observing': i18n.pick(
            '접근성 실행기가 연결되어 있습니다.',
            'The accessibility runner is connected.',
        ),
        'closed': i18n.pick(
            '접근성 실행이 종료되었습니다.',
            'The accessibility session has ended.',
        ),
        'product_stopped': i18n.pick(
            '접근성 안내가 중지되었습니다. 게임 소유 관리자는 유지됩니다.',
            'Accessibility guidance is stopped. The game owner manager remains active.',
        ),
        'product_recovery_required': i18n.pick(
            '접근성 정리가 확인되지 않아 복구 관리자를 유지하고 있습니다.',
            'Accessibility cleanup is unconfirmed; keeping the recovery manager active.',
        ),
        'failed': i18n.pick(
            '접근성 실행기에 오류가 있습니다.',
            'The accessibility runner encountered an error.',
        ),
        'interrupted': i18n.pick(
            '접근성 실행기와의 연결이 끊겼습니다.',
            'Lost connection to the accessibility runner.',
        ),
    }
    if phase == 'product_recovery_required' and pending:
        texts[phase] = i18n.pick(
            '접근성 안내를 중지했습니다. 수집 작업을 정리하고 있습니다.',
            'Stopped accessibility guidance. Cleaning up collection tasks.',
        )
    if state.get('required_user_action') == 'launcher_login':
        texts[phase] = i18n.pick(
            '런처에서 직접 로그인한 뒤 access start로 다시 시작하십시오.',
            'Sign in directly through the launcher, then run access start again.',
        )
    return {
        'mode': 'product',
        'session_id': state['session_id'],
        'phase': phase,
        'running': running,
        'broker_running': broker,
        'state_current': fresh and broker,
        'generation': state.get('generation'),
        'menus': state.get('menus'),
        'nvda': state.get('nvda'),
        'menu_acquisition': state.get('menu_acquisition'),
        'cleanup_state': state.get('cleanup_state'),
        'cleanup_pending': pending,
        'reported_game_running': state.get('game_still_running'),
        'observed_at': state.get('updated_at'),
        'instrumentation_restored': state.get('instrumentation_restored'),
        'stop_policy': 'leave_game_running',
        'last_error': state.get('last_error'),
        'required_user_action': state.get('required_user_action'),
        'text': (
            texts.get(phase, i18n.pick('접근성 실행기를 준비하고 있습니다.', 'Preparing the accessibility runner.'))
            if fresh or not broker
            else i18n.pick(
                '접근성 실행기의 최신 상태를 확인하지 못했습니다.',
                'Could not confirm the latest status of the accessibility runner.',
            )
        ),
    }


def _spoken_status(status: dict) -> str:
    text = status['text']
    if not status.get('running') or status.get('phase') != 'product_observing':
        return text
    if status.get('nvda') == 'unavailable':
        return text + i18n.pick(' NVDA에 연결되지 않았습니다.', ' Not connected to NVDA.')
    if status.get('nvda') == 'delivery_failed':
        return text + i18n.pick(
            ' NVDA 음성 전달 중 오류가 발생했습니다.',
            ' An error occurred while delivering speech to NVDA.',
        )
    menu = status.get('menus') or {}
    if menu.get('current_focus_available') is True:
        return text + i18n.pick(' 현재 메뉴 항목을 읽을 수 있습니다.', ' Current menu items are readable.')
    if menu.get('reason') == 'home_no_named_focus':
        return text + i18n.pick(' 현재 메뉴 항목을 확인할 수 없습니다.', ' Could not identify the current menu item.')
    if menu.get('reason') == 'registered_target_root_absent':
        return text + i18n.pick(' 현재 읽을 수 있는 메뉴를 찾지 못했습니다.', ' No readable menu was found right now.')
    return text + i18n.pick(' 현재 메뉴 항목을 확인하고 있습니다.', ' Checking the current menu item.')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog='access',
        description=i18n.pick('Elite Dangerous 접근성 실행기', 'Elite Dangerous Accessibility Runner'),
    )
    parser.add_argument('--project', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument(
        '--check-update',
        action='store_true',
        help=i18n.pick(
            '최신 릴리즈 또는 같은 태그 핫픽스 여부를 읽기 전용으로 확인합니다.',
            'Check read-only whether a newer release or same-tag hotfix is available.',
        ),
    )
    parser.add_argument(
        '--text',
        action='store_true',
        help=i18n.pick(
            '--check-update 결과를 읽기 쉬운 문장으로 출력합니다.',
            'Print --check-update output as a plain-language sentence.',
        ),
    )
    sub = parser.add_subparsers(dest='command', required=False)
    beginning = sub.add_parser(
        'start',
        help=i18n.pick(
            '실행 중인 게임에 바로 연결하거나 게임을 시작합니다.',
            'Attach directly to a running game or launch the game.',
        ),
    )
    beginning.add_argument('--install-root')
    beginning.add_argument('--nvda-dll')
    sub.add_parser(
        'stop',
        help=i18n.pick(
            '접근성 안내를 중지하고 게임을 계속 실행합니다.',
            'Stop accessibility guidance while keeping the game running.',
        ),
    )
    restarting = sub.add_parser(
        'restart',
        help=i18n.pick(
            '게임을 유지한 채 접근성 실행기만 다시 시작해 재연결합니다.',
            'Restart only the accessibility runner and reconnect while keeping the game running.',
        ),
    )
    restarting.add_argument('--install-root')
    restarting.add_argument('--nvda-dll')
    status_command = sub.add_parser(
        'status',
        help=i18n.pick(
            '접근성 안내·게임 연결·메뉴 준비 상태를 확인합니다.',
            'Check accessibility guidance, game connection, and menu readiness.',
        ),
    )
    status_command.add_argument(
        '--text',
        action='store_true',
        help=i18n.pick(
            '스크린 리더로 읽기 쉬운 문장으로 표시합니다.',
            'Output a screen-reader-friendly status sentence.',
        ),
    )
    preset_command = sub.add_parser(
        'preset',
        help=i18n.pick(
            '비시각 키보드 전용 비행 프리셋(EliteAccessKeyboard)을 관리합니다.',
            'Manage the non-visual keyboard-only flight preset (EliteAccessKeyboard).',
        ),
    )
    preset_command.add_argument('preset_action', choices=('status', 'apply', 'restore'))
    preset_command.add_argument('--install-root')
    gui_command = sub.add_parser(
        'gui',
        help=i18n.pick(
            '창 전용 wxPython 접근성 실행기를 엽니다.',
            'Open the window-only wxPython accessibility launcher.',
        ),
    )
    gui_command.add_argument('--install-root')
    args = parser.parse_args(argv)
    project = args.project.resolve()
    if args.check_update:
        from .updater import check_for_update, format_update_check_summary, update_check_exit_code
        res = check_for_update(project)
        payload = {
            'status': res.status,
            'reason': res.reason,
            'can_apply': res.can_apply,
            'installed_version': res.installed.version,
            'remote_tag': res.remote.tag if res.remote else None,
            'remote_version': res.remote.version if res.remote else None,
            'revocation_soft_failed': res.revocation_soft_failed,
            'error': res.error,
            'text': format_update_check_summary(res),
        }
        print(payload['text'] if args.text else json.dumps(payload, ensure_ascii=False, indent=2))
        return update_check_exit_code(res)
    if not args.command:
        parser.error('the following arguments are required: command')
    try:
        if args.command == 'gui':
            from .launcher_window import main as gui_main
            gui_argv = ['--project', str(project)]
            if args.install_root:
                gui_argv.extend(['--install-root', args.install_root])
            return int(gui_main(gui_argv))
        if args.command == 'start':
            result = start(project, mode='product', install_root=args.install_root, nvda_dll=args.nvda_dll)
        elif args.command == 'restart':
            state = read_state(project)
            if state.get('mode') == 'product' and state.get('running'):
                if state.get('phase') != 'product_stopped':
                    stop_res = send_command(project, {'kind': 'stop'}, mode='product')
                    if stop_res.get('queued'):
                        wait_receipt(project, stop_res, allow_clean_close=True)
                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline:
                    cur = read_state(project)
                    if not cur.get('running'):
                        break
                    time.sleep(0.1)
            result = start(project, mode='product', install_root=args.install_root, nvda_dll=args.nvda_dll)
        elif args.command == 'stop':
            state = read_state(project)
            stopped = (state.get('mode') == 'product' and state.get('phase') == 'product_stopped'
                       and state.get('running'))
            status = _status_from_state(state) if stopped else None
            if status is not None and status.get('state_current') is True:
                result = status
                result['already_stopped'] = True
            else:
                result = send_command(project, {'kind': 'stop'}, mode='product')
        elif args.command == 'preset':
            inst = Path(args.install_root) if args.install_root else None
            if args.preset_action == 'apply':
                result = apply_keyboard_preset(install_root=inst)
            elif args.preset_action == 'restore':
                result = restore_keyboard_preset(install_root=inst)
            else:
                result = keyboard_preset_status(install_root=inst)
        else:
            result = product_status(project)
        if result.get('queued'):
            if args.command == 'stop':
                result = wait_receipt(project, result, allow_clean_close=True)
            else:
                result = wait_receipt(project, result)
        print(_spoken_status(result) if args.command == 'status' and args.text
              else json.dumps(result, ensure_ascii=False, indent=2))
        pending_cleanup = (result.get('cleanup_state') == 'pending' and result.get('cleanup_pending') is True
                           and result.get('state_current') is True and result.get('last_error') is None)
        if (result.get('acknowledgement') == 'receipt_timeout' or result.get('receipt', {}).get('success') is False
                or result.get('phase') in {'failed', 'interrupted'}
                or result.get('phase') == 'product_recovery_required' and not pending_cleanup):
            return 1
        return 0
    except Exception as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
