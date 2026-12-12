"""Meaningful research milestones, deliberately separate from game speech."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from .trace import FileLease
from .protocol import Observation, parse_timestamp
from .process_control import same_identity


MILESTONES = {
    'object_names': '게임 내부 화면 트리에서 객체 이름을 처음 읽었습니다. 메뉴 항목과의 연결을 확인하고 있습니다.',
    'display_text': '게임 내부 화면 트리에서 표시 문구를 읽었습니다. 선택 상태와 발화 연결은 검증 중입니다.',
    'selection_link': '실제 메뉴 선택 변화와 내부 상태의 연결을 검증했습니다.',
    'official_state': '현재 게임의 공식 상태 데이터를 받아 접근성 안내에 연결했습니다.',
    'scenario_pass': '런처에서 훈련과 게임 조작을 거쳐 정상 종료하는 흐름을 통과했습니다.',
    'three_scenarios': '런처부터 훈련과 정상 종료까지의 흐름을 연속 세 번 통과했습니다.',
}
SCOPES = {'common_ui': '공통 화면', 'main_menu': '메인 메뉴', 'new_commander': '첫 시작 화면',
          'settings': '설정 화면', 'training': '훈련', 'ship': '함선', 'station': '정거장',
          'combat': '전투', 'srv': '에스알브이', 'on_foot': '도보 활동', 'runner': '시험 실행기'}
INTERNAL_MILESTONES = {'object_names', 'display_text', 'selection_link'}


class ResearchProgress:
    def __init__(self, project: Path, build_id: str, game: dict, transport, *, current_session_id: str | None = None):
        self.project, self.build_id, self.game, self.transport = project.resolve(), build_id, game, transport
        self.path = self.project / 'runtime' / 'progress.json'
        self.current_session_id = current_session_id

    def _current_session(self) -> str | None:
        if self.current_session_id is not None:
            return self.current_session_id
        try:
            active = json.loads((self.project / 'runtime/active.json').read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return None
        if isinstance(active, dict) and active.get('build_id') == self.build_id and same_identity(active.get('game'), self.game):
            return active.get('session_id')
        return None

    def _scenario(self, result: dict, index: dict | None = None, identities: dict | None = None) -> dict:
        # Supplied rows and a validator name are not authority. Reopen the
        # canonical closed session and rerun the finalizer's read-only checks.
        from .scenario import verify_finalized_cycle
        result = Observation.from_dict(result).to_dict()
        session, payload = result['session_id'], result['payload']
        if (result['build_id'] != self.build_id or result['source'] != 'system'
                or result['kind'] != 'scenario_result' or payload.get('outcome') != 'pass'
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', session)):
            raise ValueError('현재 빌드의 확정된 시나리오 결과가 아닙니다.')
        sessions = (self.project / 'runtime' / 'sessions').resolve()
        try:
            directory = (sessions / session).resolve(strict=True)
            if directory.parent != sessions:
                raise ValueError('시나리오 원본 경로가 프로젝트 세션 밖입니다.')
            report = verify_finalized_cycle(directory / session / 'observations.jsonl', directory / 'state.json',
                                            project_root=self.project, expected_result_seq=result['seq'])
        except OSError as error:
            raise ValueError('확정된 시나리오의 원본 파일을 확인하지 못했습니다.') from error
        if report.get('valid') is not True or report.get('result_record') != result:
            raise ValueError('시나리오 원본·완결 기록·종료·반응 근거의 재검사를 통과하지 못했습니다.')
        began, ended = parse_timestamp(payload.get('started_at')), parse_timestamp(payload.get('ended_at'))
        if began > ended or parse_timestamp(result['observed_at']) < ended:
            raise ValueError('시나리오 시각이 일치하지 않습니다.')
        return {'session_id': session, 'game': payload['game'], 'started_at': began, 'ended_at': ended,
                'result_seq': result['seq'], 'trace': report['trace'],
                'finalization_manifest': report['finalization_manifest']}

    def _consecutive_sessions(self, verified: list[dict]):
        """Do not hide a failed/intervening trial by omitting it from an input list."""
        selected = {item['session_id'] for item in verified}
        began, ended = verified[0]['started_at'], verified[-1]['ended_at']
        sessions = (self.project / 'runtime' / 'sessions').resolve()
        for path in sessions.glob('*/state.json'):
            if path.parent.name in selected:
                continue
            if path.is_symlink() or path.parent.resolve().parent != sessions:
                raise ValueError('연속 실행 확인 대상의 상태 경로가 프로젝트 세션 밖입니다.')
            state = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(state, dict):
                raise ValueError('연속 실행 확인 대상의 상태 기록이 유효하지 않습니다.')
            if state.get('build_id') != self.build_id:
                continue
            stamp = state.get('started_at')
            if not stamp:
                raise ValueError('같은 빌드의 세션 시각이 없어 연속 실행 여부를 확인하지 못했습니다.')
            when = parse_timestamp(stamp)
            if began <= when <= ended:
                # An observation-only worker has no launch and does not start
                # another cycle. Unknown/failed owned launch records do count.
                config_path = path.parent / 'config.json'
                config = json.loads(config_path.read_text(encoding='utf-8-sig')) if config_path.exists() else {}
                observation_only = config.get('observe_existing') is True and not state.get('game_owned') and not state.get('launch')
                if not observation_only:
                    raise ValueError('선택한 시나리오 사이에 다른 실행 세션이 있어 연속 세 번의 성공이 아닙니다.')

    def _evidence(self, path: Path, milestone: str) -> dict:
        path = path.resolve(strict=True)
        if not path.is_relative_to(self.project) or path.stat().st_size > 16*1024*1024:
            raise ValueError('연구 진행 근거는 현재 프로젝트의 제한된 기록 파일이어야 합니다.')
        raw = path.read_bytes()
        if len(raw) > 16*1024*1024:
            raise ValueError('연구 진행 근거 크기 제한을 넘었습니다.')
        if path.suffix.casefold() == '.jsonl' and raw and not raw.endswith(b'\n'):
            raise ValueError('완결되지 않은 JSONL 근거입니다.')
        text = raw.decode('utf-8-sig')
        def finite(value):
            raise ValueError('유효하지 않은 수치입니다.')
        try:
            parsed = json.loads(text, parse_constant=finite)
            items = parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            items = [json.loads(line, parse_constant=finite) for line in text.splitlines() if line.strip()]
        normalized = []
        index = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            if set(item) == {'schema', 'source', 'kind', 'observed_at', 'payload'}:
                # Direct native collector output has no runner envelope yet.
                payload = item['payload']
                if not isinstance(payload, dict) or item['source'] != 'native':
                    continue
                build = payload.get('build_id') or payload.get('image_sha256')
                if not build:
                    continue
                observation = Observation(build, 'raw-native-evidence', 1, item['observed_at'], item['source'],
                                          item['kind'], payload, item['schema'])
            else:
                observation = Observation.from_dict(item)
            if observation.build_id != self.build_id:
                continue
            checked = observation.to_dict()
            normalized.append(checked)
            if checked['session_id'] != 'raw-native-evidence':
                key = checked['session_id'], checked['seq']
                if key in index and index[key] != checked:
                    raise ValueError('동일 세션·순번의 서로 다른 관측이 있습니다.')
                index[key] = checked
        identities = {}
        for item in normalized:
            if item['source'] == 'system' and item['kind'] == 'game_identified':
                previous = identities.get(item['session_id'])
                if previous and not same_identity(previous.get('identity'), item['payload'].get('identity')):
                    raise ValueError('한 세션의 게임 신원이 바뀌었습니다.')
                identities[item['session_id']] = item['payload']
        matching = []
        if milestone in INTERNAL_MILESTONES:
            matching = [item for item in normalized if item['source'] == 'native'
                        and item['kind'] in {'native_sample', 'native_object_snapshot', 'scenegraph_candidate'}
                        and item['payload'].get('pid') == self.game['pid']
                        and str(item['payload'].get('creation_filetime')) == str(self.game['creation'])]
        elif milestone == 'official_state':
            current_session = self._current_session()
            sessions = {session for session, payload in identities.items()
                        if session == current_session and same_identity(payload.get('identity'), self.game)}
            matching = [item for item in normalized if item['source'] in {'journal', 'status'} and item['session_id'] in sessions]
        else:
            trials = [item for item in index.values() if item['source'] == 'system' and item['kind'] == 'scenario_result']
            trials.sort(key=lambda item: parse_timestamp(item['payload'].get('ended_at')))
            count = 3 if milestone == 'three_scenarios' else 1
            if len(trials) < count:
                raise ValueError('필요한 횟수의 실제 시나리오 결과가 없습니다.')
            matching = trials[-count:]
            verified = [self._scenario(item) for item in matching]
            current_session = self._current_session()
            if (len({item['session_id'] for item in verified}) != count
                    or len({(item['game']['pid'], item['game']['creation']) for item in verified}) != count
                    or not same_identity(verified[-1]['game'], self.game)
                    or current_session is None or verified[-1]['session_id'] != current_session
                    or any(right['started_at'] < left['ended_at'] for left, right in zip(verified, verified[1:]))):
                raise ValueError('서로 다른 게임의 연속 시나리오 결과가 아닙니다.')
            if count == 3:
                self._consecutive_sessions(verified)
        if not matching:
            raise ValueError('현재 게임 빌드·프로세스와 연결된 실제 관측 근거가 없습니다.')
        # A live JSONL file will keep growing. Preserve exactly the validated
        # bytes so that a later reviewer can reproduce the announced evidence.
        digest = hashlib.sha256(raw).hexdigest()
        frozen = self.project / 'runtime' / 'progress_evidence' / (digest + path.suffix.lower())
        frozen.parent.mkdir(parents=True, exist_ok=True)
        try:
            with frozen.open('xb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            if frozen.read_bytes() != raw:
                raise ValueError('보존된 연구 진행 근거의 해시가 일치하지 않습니다.')
        # A coordinator attests the interpretation; bytes alone do not prove a label or role.
        proof = {'path': str(frozen), 'source_path': str(path), 'sha256': digest, 'bytes': len(raw),
                'matching_records': len(matching), 'interpretation': 'coordinator_attested',
                'current_session_id': self._current_session(),
                'product_semantics': False}
        if milestone in {'scenario_pass', 'three_scenarios'}:
            proof['scenario_verification'] = 'canonical_finalized_sessions_rechecked'
            proof['cycles'] = [{key: item[key] for key in ('session_id', 'game', 'result_seq', 'trace', 'finalization_manifest')}
                               for item in verified]
        return proof

    def announce(self, milestone: str, evidence: str | Path, scope: str = 'common_ui') -> dict:
        if milestone not in MILESTONES or scope not in SCOPES:
            raise ValueError('지원하지 않는 연구 진행 알림입니다.')
        proof = self._evidence(Path(evidence), milestone)
        key = f'{self.build_id}:{scope}:{milestone}'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with FileLease(self.path.with_suffix('.lock')):
            ledger = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {'schema': 1, 'milestones': {}}
            if key in ledger['milestones']:
                return {'key': key, 'announced': False, 'reason': 'already_announced', 'evidence': proof}
            message = f'연구 진행. {SCOPES[scope]}. {MILESTONES[milestone]}'
            result = {'key': key, 'milestone': milestone, 'scope': scope, 'channel': 'research_progress',
                      'text': message, 'evidence': proof, 'announced': False, 'user_heard': None,
                      'at': datetime.now(timezone.utc).isoformat()}
            if self.transport is None:
                return {**result, 'reason': 'nvda_unavailable'}
            result['speech_result'] = self.transport.speak(message)
            result['announced'] = result['speech_result'] == 0
            try:
                result['braille_result'] = self.transport.braille(message)
            except Exception as error:
                result['braille_error'] = str(error)
            if result['announced']:
                ledger['milestones'][key] = result
                temporary = self.path.with_name(self.path.name + '.' + uuid.uuid4().hex + '.tmp')
                temporary.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding='utf-8')
                os.replace(temporary, self.path)
            return result
