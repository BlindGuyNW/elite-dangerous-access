"""Compile a standard-library-only fixture from the actual collector formatters.

No collector/game process is opened. No captured corpus or runtime path is used.
The C++ fixture holds the original stream algorithm as a small independent
oracle; the functions under test are extracted verbatim from collector.cpp.
"""
from pathlib import Path
import argparse,json,os,subprocess,tempfile,unittest,sys,hashlib

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'collector.cpp'
WORK=None
RECEIPT=None

def extract_formatters(source):
    starts=[source.find(s) for s in ('std::string quoteStream(', 'std::string quote(')]
    begin=min(i for i in starts if i>=0)
    end=source.index('std::string failureRange(',begin)
    block=source[begin:end]
    if 'std::string bytesHex(' not in block:raise ValueError('collector_formatter_block_missing')
    return block

def compiler_environment():
    vswhere=Path(os.environ.get('ProgramFiles(x86)',''))/'Microsoft Visual Studio/Installer/vswhere.exe'
    if not vswhere.is_file():return None
    result=subprocess.run([str(vswhere),'-latest','-products','*','-requires',
        'Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],
        capture_output=True,text=True,check=True,timeout=30)
    location=result.stdout.strip()
    return Path(location)/'VC/Auxiliary/Build/vcvars64.bat' if location else None

class CollectorFormatTests(unittest.TestCase):
    def test_actual_formatters_match_original_oracle_all_bytes_and_locales(self):
        if sys.platform!='win32':self.skipTest('MSVC Windows fixture')
        vcvars=compiler_environment()
        if vcvars is None:self.skipTest('Visual Studio C++ x64 Build Tools unavailable')
        self.assertTrue(vcvars.is_file())
        source_raw=SOURCE.read_bytes()
        source=source_raw.decode('utf-8-sig')
        body=extract_formatters(source)
        body_raw=body.encode('utf8')
        fixture_path=HERE/'test_collector_format.cpp'
        fixture_raw=fixture_path.read_bytes()
        base=Path(WORK).resolve() if WORK else None
        if base:base.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='collector-format-',dir=base) as directory:
            root=Path(directory).resolve()
            if base:self.assertTrue(root.is_relative_to(base))
            (root/'collector_format_under_test.inc').write_bytes(body_raw)
            (root/'format_unit.cpp').write_bytes(fixture_raw)
            executable=root/'format-unit.exe'
            command=f'call "{vcvars}" >nul && cl /nologo /std:c++17 /EHsc /W4 /WX /O2 "{root / "format_unit.cpp"}" /Fe:"{executable}"'
            # Match build.ps1's native cmd invocation; list2cmdline escaping of
            # embedded quotes is not cmd.exe's command-language escaping.
            script=root/'build_format.ps1'
            script.write_text("$formatCommand = '"+command.replace("'","''")+"'\n& $env:ComSpec /d /s /c $formatCommand\nexit $LASTEXITCODE\n",encoding='utf8')
            built=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(script)],
                cwd=root,capture_output=True,text=True,timeout=90)
            self.assertEqual(built.returncode,0,built.stdout+built.stderr)
            result=subprocess.run([str(executable)],cwd=root,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            record=json.loads(result.stdout)
            self.assertGreaterEqual(record['equivalence_cases'],1404)
            self.assertTrue(record['control_escaping_and_high_bytes_verified'])
            for mandatory in ('C','custom_group_every_digit','custom_num_put'):self.assertIn(mandatory,record['locales'])
            digest=lambda raw:hashlib.sha256(raw).hexdigest()
            self.assertEqual(SOURCE.read_bytes(),source_raw,'collector_source_changed_during_test')
            self.assertEqual(fixture_path.read_bytes(),fixture_raw,'formatter_fixture_changed_during_test')
            self.assertEqual((root/'collector_format_under_test.inc').read_bytes(),body_raw)
            self.assertEqual((root/'format_unit.cpp').read_bytes(),fixture_raw)
            receipt={'kind':'collector_formatter_standard_library_fixture','source':str(SOURCE.resolve()),
                'source_sha256':digest(source_raw),'formatter_block_sha256':digest(body_raw),
                'fixture_source_sha256':digest(fixture_raw),
                'unit_executable_sha256':digest(executable.read_bytes()),'source_unchanged':True,'fixture_source_unchanged':True,
                'collector_executed':False,'game_process_opened':False,'result':record}
            print('[collector-format] '+json.dumps(receipt,ensure_ascii=False),flush=True)
            if RECEIPT:
                Path(RECEIPT).write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
            # TemporaryDirectory owns this exact resolved tree before cleanup.
            if base:self.assertTrue(root.is_relative_to(base))

if __name__=='__main__':
    parser=argparse.ArgumentParser(add_help=False)
    parser.add_argument('--source',type=Path,default=SOURCE)
    parser.add_argument('--work-dir',type=Path)
    parser.add_argument('--receipt',type=Path)
    args,remaining=parser.parse_known_args()
    SOURCE=args.source;WORK=args.work_dir;RECEIPT=args.receipt
    unittest.main(argv=[sys.argv[0],*remaining],verbosity=2)
