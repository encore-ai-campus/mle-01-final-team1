"""Reproducible source identity; no Git writes and no content in the report."""
import hashlib
from pathlib import Path
import subprocess


def source_identity(repo):
    root = Path(repo).resolve()
    def git(*args):
        return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.DEVNULL, timeout=15)
    try:
        tree = git('rev-parse', 'HEAD^{tree}').decode().strip()
        dirty = bool(git('status', '--porcelain', '-z', '--untracked-files=normal'))
        files = git('ls-files', '-z', '--cached', '--others', '--exclude-standard', '--',
                    'backend/agent', 'backend/agent_test', 'backend/pyproject.toml',
                    'backend/uv.lock', 'pyproject.toml', 'uv.lock')
        paths = sorted(set(x for x in files.decode('utf-8').split('\0') if x))
        digest = hashlib.sha256()
        count = 0
        for name in paths:
            p = root / name
            if p.suffix not in {'.py', '.toml', '.lock', '.yaml', '.yml'}:
                continue
            if any(part in {'reports', 'results', '__pycache__', '.venv'} for part in p.parts):
                continue
            if p.is_symlink() or not p.resolve().is_relative_to(root):
                raise ValueError('SOURCE_IDENTITY_UNSAFE_PATH')
            payload = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else 'missing'
            digest.update(name.encode('utf-8') + b'\0' + payload.encode('ascii') + b'\0')
            count += 1
        return {'head_tree': tree, 'worktree_dirty': dirty, 'source_sha256': digest.hexdigest(),
                'source_file_count': count, 'source_identity_scope': 'backend_agent_and_evaluator_code_config_v1'}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {'head_tree': None, 'worktree_dirty': None, 'source_sha256': None,
                'source_identity_error': type(exc).__name__}
