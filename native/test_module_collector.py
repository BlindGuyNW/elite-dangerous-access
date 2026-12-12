"""Exercise packet module reads against children created by this test only."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]

from native.test_collector import packet_fixture
from native.current_menu_probe import Limits
from native.module_watch import ModuleWatchReads, ModuleWatchSession


def run(collector, output):
    if output.exists():
        raise ValueError('test_output_already_exists')
    collector = collector.resolve(strict=True)
    digest = hashlib.sha256(collector.read_bytes()).hexdigest()
    tests = []
    source = Path(__file__).with_name('collector.cpp')
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    def invalid(server, row, reason):
        assert row['kind'] == 'native_error', row
        value = row['payload']
        assert value['reason'] == reason and value['terminal'] and value['packet_invalidated'], value
        assert value['validated'] is False and value['packet_id'] == 1
        assert server.next()['kind'] == 'native_metrics'
        server.process.wait(timeout=5)
        assert server.process.returncode == 2

    with packet_fixture(collector, digest) as (_, ready, _, server):
        rejected = server.send('module 0 2')
        assert rejected['payload']['reason'] == 'module_requires_active_packet'
        assert rejected['payload']['terminal'] is False
        start = server.send('begin 3 10000')['payload']
        packet = start['packet_id']
        row = server.send('module 0 2')
        p = row['payload']
        assert row['kind'] == 'native_pending_module_sample'
        assert p['packet_id'] == packet and p['pending'] is True and p['validated'] is False
        assert p['main_image_mapping_verified'] is True and p['owner_anchor_checked'] is False
        assert 'owner_address' not in p and 'expected_owner' not in p
        assert p['bytes_hex'] == '4d5a' and p['double_read_equal'] is True
        assert int(p['module_base'], 0) == int(p['address'], 0) and int(p['rva'], 0) == 0
        assert p['pid'] == ready['pid'] and p['creation_filetime'] == ready['creation_filetime']
        vtable = server.send(f"module {ready['vtable_rva']} 16")['payload']
        assert struct.unpack('<2Q', bytes.fromhex(vtable['bytes_hex'])) == (0x1122334455667788, 0x8877665544332211)
        read = server.send(f"read {ready['address']} 4 {ready['heap_owner_address']} {ready['address']} 4096")
        assert read['kind'] == 'native_pending_sample'
        end = server.send(f'end {packet}')['payload']
        assert end['commands'] == 3 and end['validated'] is True and end['pending'] is False
        tests.append('same_packet_module_header_and_exact_static_table_and_heap_owner')

    for command, reason in (
            ('module 18446744073709551615 1', 'rva_outside_main_image'),
            ('module 0 0', 'read_size_must_be_1_to_65536'),
            ('module 0 65537', 'read_size_must_be_1_to_65536'),
            ('module 0 2 extra', 'module_requires_rva_and_size')):
        with packet_fixture(collector, digest) as (_, ready, _, server):
            server.send('begin 2 10000')
            assert server.send('module 0 2')['kind'] == 'native_pending_module_sample'
            invalid(server, server.send(command), reason)
            tests.append('reject_' + command)

    with packet_fixture(collector, digest) as (fixture, ready, _, server):
        server.send('begin 2 10000')
        server.send('module 0 2')
        server.send(f"read {ready['address']} 4 {ready['heap_owner_address']} {ready['address']} 4096")
        fixture.send('invalidate')
        invalid(server, server.send('end 1'), 'packet_anchor_changed_at_end')
        tests.append('module_results_invalidated_with_heap_anchor_change')

    with packet_fixture(collector, digest) as (_, ready, _, server):
        server.send('begin 1 10000')
        server.send('module 0 2')
        invalid(server, server.send('module 0 2'), 'packet_command_limit_exceeded')
        tests.append('module_reads_share_packet_command_budget')

    with packet_fixture(collector, digest) as (fixture, ready, _, server):
        server.send('begin 2 10000')
        server.send('module 0 2')
        fixture.process.stdin.write('exit\n')
        fixture.process.stdin.flush()
        fixture.process.wait(timeout=5)
        invalid(server, server.next(), 'process_exited_or_identity_changed')
        tests.append('pending_module_is_invalidated_on_exact_child_exit')

    with packet_fixture(collector, digest) as (_, ready, _, server):
        game = {'pid': ready['pid'], 'creation': int(ready['creation_filetime']), 'path': str(collector)}
        with ModuleWatchSession(collector, game, digest,
                output=output.with_name(output.stem + '-adapter.jsonl')) as session:
            session.begin(5, 10000)
            io = ModuleWatchReads(session, Limits(max_requests=5, max_seconds=10))
            assert io.module_read(0, 2) == b'MZ'
            assert io.read(int(ready['address'], 16), 4, int(ready['heap_owner_address'], 16),
                           int(ready['address'], 16), 4096) == b'Elit'
            io.recheck()
            result = session.end()
            assert result['validated'] is True and result['commands'] == 5
        tests.append('python_adapter_rechecks_image_heap_image_under_same_identity_packet')

    after = hashlib.sha256(source.read_bytes()).hexdigest()
    assert before == after and digest == hashlib.sha256(collector.read_bytes()).hexdigest()
    result = {'scope': 'owned_fixture_only', 'game_observed': False, 'passed': len(tests),
        'tests': tests, 'collector_sha256': digest, 'source_sha256': before,
        'source_unchanged': True, 'test_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'adapter_sha256': hashlib.sha256(Path(__file__).with_name('module_watch.py').read_bytes()).hexdigest()}
    with output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print(json.dumps(result))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.collector, args.output)
