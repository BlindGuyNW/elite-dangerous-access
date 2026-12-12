from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import time
import re

from .runtime_manager import start, read_state, send_command, run_worker, recover, read_json
from .environment import discover_install, journal_directory, read_bindings
from .coverage import CoverageStore
from .accessibility_replay import replay_accessibility


def wait_receipt(project: Path, result: dict, timeout: float = 10.0) -> dict:
    """Wait for this queued command only; never retry input or infer a response."""
    command_id, session_id = result.get('queued'), result.get('session_id')
    if not command_id:
        return result
    if (not re.fullmatch('[0-9a-f]{32}', str(command_id))
            or not re.fullmatch('[A-Za-z0-9_-]{1,128}', str(session_id))):
        raise ValueError('명령 영수증 식별자가 유효하지 않습니다.')
    path = project / 'runtime' / 'sessions' / session_id / 'receipts' / (command_id + '.json')
    deadline = time.monotonic() + timeout
    while True:
        try:
            receipt = read_json(path)
        except FileNotFoundError:
            receipt = None
        if receipt is not None:
            if receipt.get('id') != command_id or type(receipt.get('success')) is not bool:
                raise ValueError('명령 영수증이 요청과 일치하지 않습니다.')
            return {**result, 'acknowledgement': 'processed', 'receipt': receipt}
        if time.monotonic() >= deadline:
            return {**result, 'acknowledgement': 'receipt_timeout', 'input_retried': False}
        time.sleep(.05)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == '_ui-guardian':
        guardian = argparse.ArgumentParser(prog='research _ui-guardian')
        guardian.add_argument('config', type=Path)
        args = guardian.parse_args(argv[1:])
        from .ui_events import guardian_main
        return guardian_main(args.config)
    # The coordinator starts this private route with an exact config path. It
    # is not a public subcommand or a suggestion in keyboard help.
    if argv and argv[0] == '_worker':
        worker = argparse.ArgumentParser(prog='research _worker')
        worker.add_argument('config', type=Path)
        args = worker.parse_args(argv[1:])
        try:
            run_worker(json.loads(args.config.read_text(encoding='utf-8')))
            return 0
        except Exception as error:
            print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
            return 1
    parser = argparse.ArgumentParser(prog='research', description='Elite Dangerous 접근성 연구 실행기')
    parser.add_argument('--project', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--wait', action='store_true', help='요청 명령의 처리 영수증을 최대 10초 기다립니다. 게임 반응은 별도 확인합니다.')
    sub = parser.add_subparsers(dest='command', required=True)
    beginning = sub.add_parser('start', help='게임을 실행하고 상태 수집을 시작합니다.')
    beginning.add_argument('--install-root')
    beginning.add_argument('--observe-existing', action='store_true', help='이미 실행 중인 게임을 종료 권한 없이 관찰합니다.')
    beginning.add_argument('--nvda-dll')
    beginning.add_argument('--duration', type=float)
    beginning.add_argument('--foreground', action='store_true')
    sub.add_parser('stop', help='입력과 수집을 중지하고 소유한 게임의 종료를 요청합니다.')
    sub.add_parser('status', help='현재 상태와 실제 실행 여부를 표시합니다.')
    sub.add_parser('recover', help='응답 없는 실행기를 세션 소유 증거와 대조하여 복구합니다.')
    sub.add_parser('inventory', help='설치·빌드·키 설정을 읽습니다.')
    sub.add_parser('coverage', help='현재 빌드의 기능별 근거를 표시합니다.')
    playing = sub.add_parser('replay', help='기록을 검사합니다. 실제 발화·입력은 하지 않습니다.')
    playing.add_argument('path', type=Path)
    playing.add_argument('--strict', action='store_true')
    playing.add_argument('--state', type=Path, help='같은 기록의 명시적인 종료 상태 파일을 추가 대조합니다.')
    playing.add_argument('--require-official-receipts', action='store_true',
                         help='공식 상태 문서마다 원래 파일 읽기 기록을 요구합니다.')
    menu_audit = sub.add_parser('audit-menu', help='종료된 제품 세션의 메뉴 발화와 수집 종료 기록을 대조합니다.')
    menu_audit.add_argument('session', type=Path, help='state.json과 관측 기록이 있는 제품 세션 폴더')
    menu_audit.add_argument('reader', type=Path, help='같은 제품 세션의 메뉴 수집 세대 폴더')
    cycle = sub.add_parser('validate-cycle', help='종료된 실제 시나리오의 단계 근거와 파일 무결성을 검사합니다.')
    cycle.add_argument('trace', type=Path)
    cycle.add_argument('--state', type=Path, required=True)
    cycle.add_argument('--stages', type=Path, required=True)
    cycle.add_argument('--attest-coordinator', action='store_true')
    cycle.add_argument('--record', action='store_true', help='검증 통과 결과를 종료된 세션에 한 번 기록합니다.')
    action = sub.add_parser('action', help='활성 연구 세션에 관찰 근거가 있는 입력을 요청합니다.')
    group = action.add_mutually_exclusive_group(required=True)
    group.add_argument('--key')
    group.add_argument('--binding')
    group.add_argument('--focus', action='store_true')
    group.add_argument('--close', action='store_true')
    action.add_argument('--evidence', default='')
    action.add_argument('--seconds', type=float, default=.08)
    action.add_argument('--modifier', action='append', default=[], help='연구 키에 함께 누를 수정 키. 반복 지정할 수 있습니다.')
    action.add_argument('--context', choices=['general','ship','srv','on_foot'], default='general')
    note = sub.add_parser('observe', help='개발용 화면 관찰을 기록합니다. 제품 의미 정보가 아닙니다.')
    note.add_argument('screen')
    note.add_argument('--evidence', required=True)
    note.add_argument('--stage', choices=['menu', 'training', 'gameplay'])
    note.add_argument('--artifact', type=Path)
    note.add_argument('--response-to', help='직접 관찰한 게임 반응과 연결할 전달된 입력 요청 식별자')
    announce = sub.add_parser('announce', help='NVDA 도움말·현재 상태·안내량 명령을 실행합니다.')
    announce.add_argument('message', choices=['help', 'repeat', 'verbosity'])
    capture = sub.add_parser('capture', help='현재 세션에서 질문이 지정된 읽기 전용 내부 수집을 실행합니다.')
    capture.add_argument('request', type=Path, help='수집 모드·범위·질문 JSON 파일')
    ui_event = sub.add_parser('ui-event', help='소유한 게임의 UI 갱신·연결·해제 시점을 제한적으로 관측합니다.')
    ui_event.add_argument('request', type=Path, help='검증된 관측 종류와 연구 질문 JSON; 확인창 갱신 종류만 현재 객체 연결도 지정합니다.')
    from .progress import MILESTONES, SCOPES
    progress = sub.add_parser('progress', help='검증 근거가 있는 의미 있는 연구 변화를 NVDA로 알립니다.')
    progress.add_argument('milestone', choices=list(MILESTONES))
    progress.add_argument('--scope', choices=list(SCOPES), default='common_ui')
    progress.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args(argv)
    project = args.project.resolve()
    try:
        if args.command == 'start':
            if args.duration is not None and args.duration <= 0:
                raise ValueError('duration은 양수여야 합니다.')
            result = start(project, install_root=args.install_root, observe_existing=args.observe_existing,
                           nvda_dll=args.nvda_dll, duration=args.duration, foreground=args.foreground)
        elif args.command == 'status':
            result = read_state(project)
        elif args.command == 'recover':
            result = recover(project)
        elif args.command == 'stop':
            result = send_command(project, {'kind': 'stop'})
        elif args.command == 'inventory':
            install = discover_install()
            result = {'install': install, 'bindings': read_bindings(install_root=Path(install['install_root'])), 'journal_directory': str(journal_directory())}
        elif args.command == 'coverage':
            result = CoverageStore(project / 'runtime' / 'coverage.json', discover_install()['build_id']).report()
        elif args.command == 'replay':
            result = replay_accessibility(args.path, strict=args.strict, state_path=args.state,
                                          require_official_receipts=args.require_official_receipts)
            if args.require_official_receipts:
                details = result['accessibility']
                if (not result['complete'] or details['official_receipts'].get('unverified') or
                        any(item['code'] == 'unpaired_official_receipt' for item in details['diagnostics'])):
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                    return 2
        elif args.command == 'audit-menu':
            from .menu_archive_replay import audit_menu_archive
            result = audit_menu_archive(args.session, args.reader)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result['status'] != 'audited' or not result['counts'].get('completed'):
                return 2
            if any(item['status'] in {'partial', 'invalid', 'failed', 'unsupported'} for item in result['attempts']):
                return 2
            return 2 if any(item.get('status') == 'invalid' for item in result['diagnostics']) else 0
        elif args.command == 'validate-cycle':
            from .scenario import finalize_cycle, report_session
            stages = json.loads(args.stages.read_text(encoding='utf-8-sig'))
            operation = finalize_cycle if args.record else report_session
            result = operation(args.trace, args.state, stage_evidence=stages,
                               coordinator_attested=args.attest_coordinator, project_root=project)
            if not result['valid']:
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 2
        elif args.command == 'observe':
            result = send_command(project, {'kind':'observation','screen':args.screen,'evidence':args.evidence,
                                           'stage':args.stage,'artifact':str(args.artifact.resolve()) if args.artifact else None,
                                           'response_to':args.response_to})
        elif args.command == 'announce':
            result = send_command(project, {'kind':'announce','command':args.message})
        elif args.command == 'capture':
            from .captures import capture_arguments
            request = json.loads(args.request.read_text(encoding='utf-8-sig'))
            capture_arguments(request)
            result = send_command(project, {'kind':'capture','request':request})
        elif args.command == 'ui-event':
            from .ui_events import request_arguments
            request = json.loads(args.request.read_text(encoding='utf-8-sig'))
            request_arguments(request)
            result = send_command(project, {'kind': 'ui-event', 'request': request})
        elif args.command == 'progress':
            result = send_command(project, {'kind':'progress','milestone':args.milestone,
                                           'scope':args.scope,'evidence':str(args.evidence.resolve(strict=True))})
        elif args.command == 'action':
            if args.modifier and not args.key:
                raise ValueError('--modifier는 --key 연구 입력에만 지정할 수 있습니다.')
            if args.key:
                command = {'kind':'key','key':args.key,'modifiers':args.modifier,'evidence':args.evidence,'seconds':args.seconds}
            elif args.binding:
                command = {'kind':'binding','action':args.binding,'context':args.context,'evidence':args.evidence,'seconds':args.seconds}
            else:
                command = {'kind':'focus' if args.focus else 'close'}
            result = send_command(project, command)
        if args.wait:
            result = wait_receipt(project, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get('acknowledgement') == 'receipt_timeout' or result.get('receipt', {}).get('success') is False:
            return 1
        return 0
    except Exception as error:
        print(json.dumps({'error':str(error)},ensure_ascii=False),file=sys.stderr)
        return 1
