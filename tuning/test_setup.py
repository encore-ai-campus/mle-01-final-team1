"""Offline tests for shared Linux setup. No real pip, API or GPU calls."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'Linux shell setup')
class SharedSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'path with spaces' / 'tuning'
        self.child = self.root / 'supervisor_tuning'
        self.child.mkdir(parents=True)
        for name in ('setup.sh', 'requirements.txt', '.env.example'):
            shutil.copy2(ROOT / name, self.root / name)
        self.log = Path(tmp.name) / 'calls.jsonl'
        self.fake = Path(tmp.name) / 'fake-python'
        import sys
        self.fake.write_text(f'#!{sys.executable}\n' + '''import json, os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ['MOCK_LOG'], 'a') as f:
    f.write(json.dumps({'args': args, 'cwd': os.getcwd(), 'hf': os.environ.get('HF_HOME'), 'exe': sys.argv[0]})+'\\n')
if args == ['-m', 'venv', '.venv']:
    p = Path('.venv/bin/python')
    p.parent.mkdir(parents=True)
    shutil.copy2(sys.argv[0], p)
''')
        self.fake.chmod(0o755)
        self.env = {**os.environ, 'PYTHON_BIN': str(self.fake), 'MOCK_LOG': str(self.log)}
        self.env.pop('HF_HOME', None)

    def setup(self, cwd=None):
        return subprocess.run(['bash', str(self.root / 'setup.sh')], cwd=cwd or self.child,
                              env=self.env, capture_output=True, text=True)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_shared_location_and_idempotence(self):
        first = self.setup()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual((self.root / '.env').read_bytes(), (self.root / '.env.example').read_bytes())
        self.assertTrue((self.root / '.venv/bin/python').is_file())
        self.assertFalse((self.child / '.venv').exists())
        self.assertFalse((self.child / '.env').exists())
        self.assertTrue(all(c['cwd'] == str(self.root) for c in self.calls()))
        kernel = next(c for c in self.calls() if c['args'][:3] == ['-m','ipykernel','install'])
        self.assertEqual(kernel['args'][kernel['args'].index('--name') + 1], 'mle-tuning')
        self.assertEqual(kernel['args'][-2:], ['HF_HOME', str(self.root / 'hf_cache')])
        self.assertEqual(kernel['exe'], str(self.root / '.venv/bin/python'))
        install = next(c for c in self.calls() if '-r' in c['args'])
        self.assertEqual(install['args'][-1], str(self.root / 'requirements.txt'))
        self.assertFalse(any('test_primary' in c['args'] for c in self.calls()))
        (self.root / '.env').write_text('OPENAI_API_KEY=test-preserved\nOPENAI_MODEL=mock-model\nOTHER=keep\n')
        second = self.setup(cwd=self.root.parent)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual((self.root / '.env').read_text(), 'OPENAI_API_KEY=test-preserved\nOPENAI_MODEL=mock-model\nOTHER=keep\n')
        self.assertEqual(sum(c['args'] == ['-m','venv','.venv'] for c in self.calls()), 1)

    def test_override_hf_home(self):
        self.env['HF_HOME'] = str(self.root.parent / 'external cache')
        result = self.setup()
        self.assertEqual(result.returncode, 0, result.stderr)
        kernel = next(c for c in self.calls() if c['args'][:3] == ['-m','ipykernel','install'])
        self.assertEqual(kernel['args'][-1], self.env['HF_HOME'])

    def test_invalid_existing_venv_is_not_overwritten(self):
        (self.root / '.venv').mkdir()
        (self.root / '.venv/marker').write_text('keep')
        result = self.setup()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid Linux venv', result.stderr)
        self.assertEqual((self.root / '.venv/marker').read_text(), 'keep')
        self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()
