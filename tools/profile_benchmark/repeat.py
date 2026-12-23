"""Isolated ABABAB Profile evaluation. No network unless --execute is supplied."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from uuid import uuid4


def write(path, value):
    with Path(path).open('x', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args])


def prepare(repo, output, baseline):
    repo = repo.resolve()
    if git(repo, 'branch', '--show-current').decode().strip() != 'jo/profile-memory-improvement':
        raise ValueError('Expected jo/profile-memory-improvement')
    sha = git(repo, 'rev-parse', baseline + '^{commit}').decode().strip()
    if git(repo, 'rev-parse', 'HEAD').decode().strip() != sha:
        raise ValueError('V1 HEAD must equal the requested baseline; working changes are snapshotted')
    output.mkdir(parents=True, exist_ok=False)
    roots = {}
    for version in ('v0', 'v1'):
        root = output / version
        subprocess.run(['git', 'clone', '--quiet', '--no-hardlinks', '--no-checkout', str(repo), str(root)], check=True)
        subprocess.run(['git', '-C', str(root), 'checkout', '--quiet', '--detach', sha], check=True)
        roots[version] = root
    # Include uncommitted V1 source and new gate without copying ignored env/venv/results.
    names = git(repo, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').decode('utf-8').split('\0')
    for name in filter(None, names):
        source, dest = repo / name, roots['v1'] / name
        if source.is_symlink():
            raise ValueError('Symlink source requires manual review: ' + name)
        if source.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
        elif dest.is_file():
            dest.unlink()  # Only the fresh isolated snapshot reflects tracked deletions.
    config_paths = ['backend/agent_test/profile_agent', 'backend/agent_test/common', 'backend/agent_test/run.py']
    def fingerprint(root, paths):
        result = {}
        for name in paths:
            p = root / name
            files = sorted(p.rglob('*')) if p.is_dir() else [p]
            for f in files:
                if f.is_file() and '__pycache__' not in f.parts:
                    result[str(f.relative_to(root)).replace('\\', '/')] = hashlib.sha256(f.read_bytes()).hexdigest()
        return result
    h0, h1 = (fingerprint(roots[v], config_paths) for v in ('v0', 'v1'))
    if h0 != h1:
        raise ValueError('Golden set/evaluator/config changed between versions')
    from dotenv import dotenv_values
    env = dict(os.environ)
    # Resolve once: parent environment takes precedence, just like load_dotenv(override=False).
    for key, value in dotenv_values(repo / 'backend/.env').items():
        if value is not None:
            env.setdefault(key, value)
    if not (env.get('OPENAI_API_KEY') and env.get('PROFILE_FALLBACK_MODEL', env.get('OPENAI_MODEL'))
            and env.get('PROFILE_CLASSIFICATION_MODEL', env.get('OPENAI_MODEL'))):
        raise ValueError('Missing API key or model configuration')
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env.pop('PYTHONPATH', None)
    settings = {k: v for k, v in env.items() if k in ('OPENAI_MODEL',) or
                (k.startswith('PROFILE_') and k.endswith(('_MODEL', '_SECONDS', '_TOKENS', '_EFFORT')))}
    identity = {v: fingerprint(root, ['backend/agent/profile', 'backend/agent_test'])
                for v, root in roots.items()}
    write(output / 'identity.json', {'baseline': sha, 'python': sys.version, 'executable': sys.executable,
                                    'settings': settings, 'files': identity, 'evaluator_equal': True})
    return roots, env


def has_error(rows):
    return any(r.get('status') in ('execution_error', 'not_run') or r.get('runtime_execution_error') or
               r.get('observations', {}).get('model_errors') for r in rows)


BRIDGE = '''
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from agent_test.common.runner import execute
from agent_test.common.options import Options
before=set(Path('agent_test/reports').glob('profile_agent_live_*'))
execute(['profile_agent'], Options(mode='live',judge=False,timeout=180,trace_level='summary'))
after=set(Path('agent_test/reports').glob('profile_agent_live_*'))-before
if len(after)!=1: raise RuntimeError('Ambiguous new report')
Path(sys.argv[1]).write_text(str(next(iter(after)).resolve()),encoding='utf-8')
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True, help='New, nonexistent directory')
    p.add_argument('--baseline', default='2addb81')
    p.add_argument('--execute', action='store_true')
    a = p.parse_args()
    if not a.execute:
        print('Plan only: V0,V1,V0,V1,V0,V1; expected 126 logical model calls; no API requests.')
        return
    output = a.out.resolve()
    roots, env = prepare(a.repo, output, a.baseline)
    manifest = {'order': ['v0', 'v1'] * 3, 'runs': [], 'stop_on_error': True}
    for i, version in enumerate(manifest['order']):
        pointer, log = output / f'{i+1:02}_{version}.pointer', output / f'{i+1:02}_{version}.log'
        with log.open('x', encoding='utf-8') as f:
            code = subprocess.run([sys.executable, '-c', BRIDGE, str(pointer)],
                                  cwd=roots[version] / 'backend', env=env, stdout=f, stderr=subprocess.STDOUT).returncode
        path = Path(pointer.read_text(encoding='utf-8')) / 'profile_agent' if pointer.exists() else None
        rows = read(path / 'results.json') if path and (path / 'results.json').exists() else []
        invalid = code != 0 or len(rows) != 52 or has_error(rows)
        manifest['runs'].append({'version': version, 'round': i//2+1, 'report': str(path) if path else None,
                                 'exit_code': code, 'excluded': invalid, 'log': str(log)})
        # Atomic new checkpoint name, never replaces older manifests/results.
        write(output / f'manifest_{i+1:02}.json', manifest)
        if invalid:
            print('Stopped after invalid/API error run. No retry; inspect log:', log)
            break
    write(output / 'manifest.json', manifest)
    print(output / 'manifest.json')


if __name__ == '__main__':
    main()
