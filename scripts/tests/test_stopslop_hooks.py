"""Tests for the stopslop skill's edit hook and its installer."""

# ruff: noqa: S607

import json
import os
import shutil
import subprocess
import sys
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


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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


def hook(payload: dict) -> str:
    result = subprocess.run(
        [sys.executable, str(LINT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
    )
    if not result.stdout:
        return ''
    output = json.loads(result.stdout)['hookSpecificOutput']
    assert output['hookEventName'] == 'PostToolUse'
    return output['additionalContext']


def claude_edit(repo: Path, name: str) -> dict:
    return {
        'cwd': str(repo),
        'tool_name': 'Edit',
        'tool_input': {'file_path': str(repo / name)},
    }


def codex_patch(repo: Path, patch: str) -> dict:
    return {
        'cwd': str(repo),
        'tool_name': 'apply_patch',
        'tool_input': {'command': patch},
    }


def linted(repo: Path) -> list[str]:
    log = repo.parent / 'log'
    return log.read_text().splitlines() if log.exists() else []


def test_exit_zero_findings_reach_the_agent_from_the_repo_root(repo: Path) -> None:
    payload = {**claude_edit(repo, 'docs/a.md'), 'cwd': str(repo.parent)}
    assert 'SLOP018' in hook(payload)
    assert linted(repo) == [f'{repo.resolve()} -- docs/a.md']


def test_codex_patch_lints_each_surviving_file(repo: Path) -> None:
    (repo / 'new.md').write_text('text\n')
    (repo / 'moved.md').write_text('text\n')
    patch = (
        '*** Begin Patch\n*** Add File: new.md\n+text\n'
        '*** Update File: old.md\n*** Move to: moved.md\n@@\n-a\n+b\n'
        '*** Delete File: gone.md\n*** End Patch\n'
    )
    assert 'SLOP018' in hook(codex_patch(repo, patch))
    assert [line.rsplit(' ', 1)[1] for line in linted(repo)] == ['new.md', 'moved.md']


def test_skips_deleted_ignored_and_non_repo_files(repo: Path) -> None:
    (repo / '.gitignore').write_text('build/\n')
    (repo / 'build').mkdir()
    (repo / 'build' / 'out.md').write_text('text\n')
    outside = repo.parent / 'note.md'
    outside.write_text('text\n')
    assert hook(claude_edit(repo, 'missing.md')) == ''
    assert hook(claude_edit(repo, 'build/out.md')) == ''
    assert hook(claude_edit(repo, str(outside))) == ''
    assert hook({'cwd': str(repo), 'tool_name': 'Edit'}) == ''
    assert linted(repo) == []


def test_clean_and_unsupported_files_are_silent(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('STOPSLOP_OUT', '')
    monkeypatch.setenv('STOPSLOP_ERR', 'stopslop: skipping docs/a.md')
    assert hook(claude_edit(repo, 'docs/a.md')) == ''


def test_config_error_is_reported(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('STOPSLOP_EXIT', '2')
    monkeypatch.setenv('STOPSLOP_ERR', 'bad key in stopslop.toml')
    assert 'bad key in stopslop.toml' in hook(claude_edit(repo, 'docs/a.md'))


def test_output_stays_under_the_context_cap(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('STOPSLOP_OUT', 'x' * 50_000)
    context = hook(claude_edit(repo, 'docs/a.md'))
    claude_code_cap = 10_000
    assert len(context) < claude_code_cap
    assert '[cut:' in context


def test_missing_stopslop_is_silent(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / 'empty'
    empty.mkdir()
    monkeypatch.setenv('PATH', str(empty))
    assert hook(claude_edit(repo, 'docs/a.md')) == ''


def test_only_the_plugins_that_ship_stopslop_as_a_gate_carry_the_hook() -> None:
    plugins = json.loads(MARKETPLACE.read_text())['plugins']
    hooked = {p['name']: p['hooks'] for p in plugins if 'hooks' in p}
    assert set(hooked) == {'cc-arsenal', 'cc-arsenal-review'}
    assert hooked['cc-arsenal'] == hooked['cc-arsenal-review']
    command = hooked['cc-arsenal']['PostToolUse'][0]['hooks'][0]['command']
    script = command.split('${CLAUDE_PLUGIN_ROOT}/')[1].rstrip('"')
    assert REPO / script == LINT


def setup(*args: str, script: Path = SETUP, ok: bool = True) -> str:
    result = subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, check=False
    )
    assert (result.returncode == 0) is ok, result.stderr
    return result.stdout + result.stderr


OTHER_HOOK = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'mine'}]}


@pytest.mark.parametrize(
    ('agent', 'variable', 'name'),
    [
        ('claude', 'CLAUDE_CONFIG_DIR', 'settings.json'),
        ('codex', 'CODEX_HOME', 'hooks.json'),
    ],
)
def test_install_reinstall_uninstall(
    agent: str, variable: str, name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(variable, str(tmp_path))
    config = tmp_path / name
    original = {'model': 'é', 'hooks': {'PostToolUse': [OTHER_HOOK]}}
    config.write_text(json.dumps(original))

    assert 'Preview only' in setup('--agent', agent)
    assert json.loads(config.read_text()) == original

    setup('--agent', agent, '--apply')
    installed = json.loads(config.read_text())
    assert installed['model'] == 'é'
    assert installed['hooks']['PostToolUse'][0] == OTHER_HOOK
    assert str(LINT) in installed['hooks']['PostToolUse'][1]['hooks'][0]['command']
    backups = list(tmp_path.glob('*.bak-*'))
    assert [json.loads(b.read_text()) for b in backups] == [original]

    assert 'nothing to change' in setup('--agent', agent, '--apply')
    assert json.loads(config.read_text()) == installed

    setup('--agent', agent, '--uninstall', '--apply')
    assert json.loads(config.read_text()) == original


def test_moved_skill_replaces_the_old_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    old = {'type': 'command', 'command': 'python3 /old/stopslop/scripts/lint_edit.py'}
    config = tmp_path / 'hooks.json'
    config.write_text(json.dumps({'hooks': {'PostToolUse': [{'hooks': [old]}]}}))
    setup('--agent', 'codex', '--apply')
    text = config.read_text()
    assert '/old/' not in text
    assert text.count('lint_edit.py') == 1


def test_project_scope_needs_the_skill_inside_the_project(tmp_path: Path) -> None:
    args = ('--agent', 'claude', '--scope', 'project', '--project', str(tmp_path))
    assert 'is outside' in setup(*args, '--apply', ok=False)
    assert not (tmp_path / '.claude').exists()

    copied = tmp_path / '.agents' / 'skills' / 'stopslop' / 'scripts'
    shutil.copytree(SCRIPTS, copied)
    setup(*args, '--apply', script=copied / 'setup_hooks.py')
    written = (tmp_path / '.claude' / 'settings.json').read_text()
    assert str(tmp_path) not in written
    assert '/.agents/skills/stopslop/scripts/lint_edit.py' in written


@pytest.mark.parametrize('content', ['{not json', '[]', '{"hooks": {"PostToolUse": {}}}'])
def test_unreadable_config_is_left_alone(
    content: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path))
    config = tmp_path / 'settings.json'
    config.write_text(content)
    assert 'Nothing was changed' in setup('--agent', 'claude', '--apply', ok=False)
    assert config.read_text() == content
