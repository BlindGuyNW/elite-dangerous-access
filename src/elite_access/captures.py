"""Bounded, replaceable read-only capture jobs owned by one research worker.

Raw native candidates are evidence, never an enrolled semantic producer.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import uuid

from .native_client import integer
from .windows import process_identity, same_process
from .protocol import Observation


def capture_arguments(request: dict) -> tuple[list[str], float]:
    """Translate data to an allowlisted argument vector, never a shell string."""
    if not isinstance(request, dict):
        raise ValueError('수집 요청은 JSON object여야 합니다.')
    mode = request.get('mode')
    modes = {
        'identity': set(), 'image': {'rva', 'size'},
        'owner': {'address', 'owner_address', 'expected_owner', 'owner_span', 'size'},
        'object': {'object_address', 'vtable_rva', 'fields'},
        'scan': {'vtables', 'start', 'end', 'budget_bytes', 'time_ms', 'max_hits', 'snapshot_size'},
    }
    shared = {'mode', 'questions', 'samples', 'interval_ms'}
    if not isinstance(mode, str) or mode not in modes or set(request) - modes[mode] - shared:
        raise ValueError('지원하지 않는 수집 모드 또는 필드입니다.')
    questions = request.get('questions', [])
    if not isinstance(questions, list) or not 1 <= len(questions) <= 16 or any(not isinstance(q, str) or not q.strip() or len(q) > 500 for q in questions):
        raise ValueError('수집할 연구 질문을 1~16개 지정하십시오.')
    arguments = ['--metrics']
    if mode == 'image':
        arguments += ['--rva', str(integer(request['rva'])), '--size', str(integer(request['size'], 1, 4096))]
    elif mode == 'owner':
        for field, option in [('address', '--address'), ('owner_address', '--owner-address'), ('expected_owner', '--expected-owner')]:
            arguments += [option, str(integer(request[field], 1))]
        arguments += ['--owner-span', str(integer(request['owner_span'], 1, 1048576)), '--size', str(integer(request['size'], 1, 4096))]
    elif mode == 'object':
        arguments += ['--object-address', str(integer(request['object_address'], 1)), '--expected-vtable-rva', str(integer(request['vtable_rva'], 1))]
        fields = request['fields']
        if not isinstance(fields, list) or not 1 <= len(fields) <= 64:
            raise ValueError('객체 필드는 1~64개여야 합니다.')
        total = 0
        for field in fields:
            if not isinstance(field, dict) or set(field) != {'offset', 'size'}:
                raise ValueError('필드는 offset과 size로 지정합니다.')
            offset, size = integer(field['offset'], 0, 1048575), integer(field['size'], 1, 4096)
            if offset + size > 1048576:
                raise ValueError('객체 읽기 범위를 벗어났습니다.')
            total += size
            arguments += ['--field', f'{offset}:{size}']
        if total > 4096:
            raise ValueError('한 표본의 총 필드 크기는 4096 bytes 이하입니다.')
    elif mode == 'scan':
        vtables = request['vtables']
        if not isinstance(vtables, list) or not 1 <= len(vtables) <= 16:
            raise ValueError('vtable은 1~16개여야 합니다.')
        for value in vtables:
            arguments += ['--scan-vtable-rva', str(integer(value, 1))]
        start = integer(request.get('start', 0))
        end = integer(request.get('end', 0x7FFFFFFF0000), 1)
        if start >= end:
            raise ValueError('검색 시작은 끝보다 작아야 합니다.')
        arguments += ['--scan-start', str(start), '--scan-end', str(end)]
        for field, option, default, low, high in [
            ('budget_bytes', '--scan-budget-bytes', 512*1024*1024, 8, 16*1024**3),
            ('time_ms', '--scan-time-ms', 15000, 1, 60000),
            ('max_hits', '--scan-max-hits', 64, 1, 128),
            ('snapshot_size', '--scan-snapshot-size', 128, 8, 4096),
        ]:
            arguments += [option, str(integer(request.get(field, default), low, high))]
    samples, interval = integer(request.get('samples', 1), 1, 100), integer(request.get('interval_ms', 0), 0, 5000)
    if (samples - 1) * interval > 30000 or mode == 'scan' and samples != 1:
        raise ValueError('반복 수집 시간은 30초 이하이며 scan은 한 번씩 수행합니다.')
    arguments += ['--samples', str(samples), '--interval-ms', str(interval)]
    timeout = (integer(request.get('time_ms', 15000)) / 1000 + 10) if mode == 'scan' else ((samples - 1) * interval / 1000 + 15)
    return arguments, timeout


class NativeJobs:
    def __init__(self, project: Path, session: Path, game: dict, build_id: str):
        self.project, self.session, self.game, self.build_id = project, session, game, build_id
        self.active = None

    def start(self, request: dict) -> dict:
        if self.active is not None:
            raise RuntimeError('이전 수집 작업이 아직 완료되지 않았습니다.')
        request = json.loads(json.dumps(request, ensure_ascii=False, allow_nan=False))
        arguments, timeout = capture_arguments(request)
        if not same_process(self.game):
            raise RuntimeError('수집 대상 게임의 생성 시각·경로가 달라졌습니다.')
        binary = (self.project / 'native' / 'build' / 'elite-native-collector.exe').resolve(strict=True)
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        job_id = uuid.uuid4().hex
        directory = self.session / 'captures' / job_id
        directory.mkdir(parents=True)
        command = [str(binary), '--pid', str(self.game['pid']), '--expected-path', self.game['path'],
                   '--expected-sha256', self.build_id, '--expected-creation', str(self.game['creation']), *arguments]
        metadata = {'job_id': job_id, 'collector_sha256': digest, 'target': self.game, 'build_id': self.build_id,
                    'questions': request['questions'], 'request': request, 'arguments': arguments,
                    'raw_path': str(directory / 'native.jsonl'), 'product_source': False}
        (directory / 'request.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
        with (directory / 'native.jsonl').open('wb') as output, (directory / 'stderr.txt').open('wb') as errors:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                                     cwd=str(self.project), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        identity = process_identity(child.pid)
        metadata['collector_process'] = identity
        metadata['worker_process'] = process_identity(os.getpid())
        self.active = {'child': child, 'identity': identity, 'deadline': time.monotonic() + timeout,
                       'directory': directory, 'metadata': metadata, 'binary': binary, 'digest': digest}
        try:
            (directory / 'request.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError:
            self._stop_child()
            raise
        return metadata

    def _stop_child(self):
        job = self.active
        if job and job['child'].poll() is None:
            if not job['identity'] or not same_process(job['identity']):
                raise RuntimeError('수집기 소유 프로세스를 재확인하지 못했습니다.')
            # Popen owns this exact process handle; PID lookup is not the termination target.
            job['child'].terminate()
            job['child'].wait(timeout=3)

    def poll(self) -> tuple[list[dict], list[dict]]:
        job = self.active
        if not job:
            return [], []
        diagnostics = []
        if job['child'].poll() is None and time.monotonic() > job['deadline']:
            self._stop_child()
            diagnostics.append({'job_id': job['metadata']['job_id'], 'error': 'collector_timeout'})
        if job['child'].poll() is None:
            return [], diagnostics
        self.active = None
        metadata = job['metadata']
        result = {**metadata, 'returncode': job['child'].returncode, 'completed': True}
        records = []
        try:
            if hashlib.sha256(job['binary'].read_bytes()).hexdigest() != job['digest']:
                raise ValueError('수집 중 collector 바이너리가 변경됐습니다.')
            raw = Path(metadata['raw_path'])
            if raw.stat().st_size > 8*1024*1024:
                raise ValueError('수집 출력 크기 제한을 넘었습니다.')
            data = raw.read_bytes()
            if data and not data.endswith(b'\n'):
                raise ValueError('불완전한 수집 출력입니다.')
            identity_verified = False
            for line in data.decode('utf-8-sig').splitlines():
                item = json.loads(line)
                if not isinstance(item, dict) or set(item) != {'schema', 'source', 'kind', 'observed_at', 'payload'}:
                    raise ValueError('지원하지 않는 수집 레코드입니다.')
                # Use the same finite-JSON / UTC contract as the trace writer so
                # corrupt helper output becomes a job diagnostic, not a worker
                # failure after it is forwarded to TraceStore.
                checked = Observation(self.build_id, self.session.name, 1, item['observed_at'], item['source'],
                                      item['kind'], item['payload'], item['schema'])
                if checked.source != 'native' or not checked.kind.startswith('native_'):
                    raise ValueError('native 연구 레코드가 아닙니다.')
                payload = item['payload']
                if ('pid' in payload and (type(payload['pid']) is not int or payload['pid'] != self.game['pid'])
                        or 'creation_filetime' in payload and str(payload['creation_filetime']) != str(self.game['creation'])
                        or 'build_id' in payload and payload['build_id'] != self.build_id):
                    raise ValueError('관측 레코드의 대상이 현재 세션과 다릅니다.')
                if item['kind'] == 'native_identity':
                    identity_verified = (payload.get('pid') == self.game['pid'] and
                                         str(payload.get('creation_filetime')) == str(self.game['creation']) and
                                         payload.get('image_sha256') == self.build_id and
                                         self._same_image_path(payload.get('image_path')))
                    if not identity_verified:
                        raise ValueError('수집기 대상이 현재 세션과 다릅니다.')
                elif item['kind'] not in {'native_error', 'native_metrics'} and not identity_verified:
                    raise ValueError('대상 식별 전에 관측이 나왔습니다.')
                payload = {**payload, 'capture_job_id': metadata['job_id'], 'collector_sha256': job['digest'],
                           'research_questions': metadata['questions'], 'product_source': False}
                records.append({**item, 'payload': payload})
            if result['returncode'] == 0 and not identity_verified:
                raise ValueError('성공 종료한 수집기의 대상 식별 기록이 없습니다.')
            result['record_count'] = len(records)
            result['success'] = result['returncode'] == 0 and identity_verified and not any(item['kind'] == 'native_error' for item in records)
            if result['returncode'] != 0:
                diagnostics.append({'job_id': metadata['job_id'], 'error': 'collector_failed', 'returncode': result['returncode']})
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
            records = []
            result['success'] = False
            result['error'] = str(error)
            diagnostics.append({'job_id': metadata['job_id'], 'error': str(error)})
        (job['directory'] / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        return records, diagnostics

    def _same_image_path(self, path) -> bool:
        if not isinstance(path, str) or not path:
            return False
        def normalize(value):
            value = str(Path(value).resolve()).casefold()
            if value.startswith('\\\\?\\unc\\'):
                return '\\\\' + value[8:]
            return value[4:] if value.startswith('\\\\?\\') else value
        return normalize(path) == normalize(self.game['path'])

    def close(self):
        self._stop_child()
        return self.poll()
