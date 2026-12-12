"""Coordinator-attested screen observations; never product speech input."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

from .protocol import Observation


def development_observation(command: dict, project: Path, delivered: list[dict]) -> dict:
    screen, evidence = command.get('screen'), command.get('evidence')
    if not isinstance(screen, str) or not screen.strip() or len(screen) > 200:
        raise ValueError('관찰한 화면 이름이 필요합니다.')
    if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 8192:
        raise ValueError('에이전트가 직접 확인한 관찰 근거가 필요합니다.')
    stage = command.get('stage')
    if stage not in {None, 'menu', 'training', 'gameplay'}:
        raise ValueError('지원하지 않는 시나리오 관찰 단계입니다.')
    result = {'screen': screen, 'evidence': evidence, 'product_source': False,
              'observer': 'coordinator_direct_view', 'interpretation': 'coordinator_attested',
              'coordinator_attested': True}
    if stage:
        result['stage'] = stage
    if command.get('artifact'):
        artifact = Path(command['artifact']).resolve(strict=True)
        if (not artifact.is_relative_to(project.resolve()) or not artifact.is_file()
                or artifact.suffix.lower() not in {'.png', '.jpg', '.jpeg'}):
            raise ValueError('화면 근거는 현재 프로젝트 안의 이미지 파일이어야 합니다.')
        before = artifact.stat()
        if before.st_size > 10 * 1024 * 1024:
            raise ValueError('화면 근거 파일은 10 MiB 이하이어야 합니다.')
        raw = artifact.read_bytes()
        after = artifact.stat()
        if ((before.st_ino, before.st_size, before.st_mtime_ns)
                != (after.st_ino, after.st_size, after.st_mtime_ns) or len(raw) != before.st_size):
            raise ValueError('화면 근거 파일이 읽는 도중 변경됐습니다.')
        result['artifact'] = {'path': str(artifact.relative_to(project.resolve())),
                              'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
    reference = command.get('response_to')
    if reference is not None:
        # Menu and training input reactions need the same independent evidence.
        # Preserve their stage; a linked menu response is not gameplay coverage.
        if not re.fullmatch('[0-9a-f]{32}', str(reference)):
            raise ValueError('게임 반응 관찰에는 유효한 입력 요청 식별자가 필요합니다.')
        matches = [Observation.from_dict(row) for row in delivered
                   if row.get('source') == 'input' and row.get('kind') == 'key_delivered'
                   and row.get('payload', {}).get('command_id') == reference
                   and row.get('session_id') == command.get('session_id')]
        if len(matches) != 1:
            raise ValueError('현재 세션에서 전달된 입력 기록을 확인하지 못했습니다.')
        if 'artifact' not in result:
            raise ValueError('게임 반응 검증에는 직접 본 화면 근거 파일이 필요합니다.')
        result.update(game_response_verified=True, key_delivered_seq=matches[0].seq,
                      response_to=reference)
    elif stage == 'gameplay':
        raise ValueError('게임 반응 관찰을 실제 입력 전달 기록과 연결하십시오.')
    return result
