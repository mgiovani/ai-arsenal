# ruff: noqa: S607

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / 'skills' / 'stopslop' / 'scripts'
LINT, SETUP = SCRIPTS / 'lint_edit.py', SCRIPTS / 'setup_hooks.py'
MARKETPLACE = REPO / '.claude-plugin' / 'marketplace.json'

FAKE_STOPSLOP = """#!/bin/sh
[ -n "$STOPSLOP_NO_UPDATE_CHECK" ] || exit 9
echo "$PWD $*" >> "$STOPSLOP_LOG"
[ -z "$STOPSLOP_ERR" ] || echo "$STOPSLOP_ERR" >&2
printf '%s' "$STOPSLOP_OUT"
exit "${STOPSLOP_EXIT:-0}"
"""


def make_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    binaries = tmp_path / 'bin'
    binaries.mkdir()
    fake = binaries / 'stopslop'
    fake.write_text(FAKE_STOPSLOP)
    fake.chmod(0o755)
    monkeypatch.setenv('PATH', f'{binaries}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('STOPSLOP_LOG', str(tmp_path / 'log'))
    monkeypatch.setenv('STOPSLOP_OUT', 'a.md:1:1 SLOP018 dash\n')
    root = tmp_path / 'repo'
    (root / 'docs').mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    (root / 'docs' / 'a.md').write_text('text\n')
    return root


def claude_edit(repo: Path, name: str) -> dict:
    return {
        'cwd': str(repo),
        'tool_name': 'Edit',
        'tool_input': {'file_path': str(repo / name)},
    }


def run_hook_command(command: str, repo: Path, cwd: Path, **env: str) -> str:
    result = subprocess.run(
        ['/bin/sh', '-c', command],
        input=json.dumps(claude_edit(repo, 'docs/a.md')),
        capture_output=True,
        text=True,
        check=True,
        cwd=cwd,
        env={**os.environ, **env},
    )
    assert result.stderr == ''
    return result.stdout
