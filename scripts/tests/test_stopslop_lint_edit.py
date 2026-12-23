# ruff: noqa: S607

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.tests.stopslop_hooks_support import (
    LINT,
    MARKETPLACE,
    REPO,
    claude_edit,
    make_repo,
    run_hook_command,
)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return make_repo(tmp_path, monkeypatch)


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


def codex_patch(repo: Path, patch: str) -> dict:
    return {
        'cwd': str(repo),
        'tool_name': 'apply_patch',
        'tool_input': {'command': patch},
    }


def git_only_path(tmp_path: Path) -> str:
    folder = tmp_path / 'git-only'
    folder.mkdir()
    git = shutil.which('git')
    assert git
    (folder / 'git').symlink_to(git)
    return str(folder)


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
    assert linted(repo) == [f'{repo.resolve()} -- new.md moved.md']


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
    context = hook(claude_edit(repo, 'docs/a.md'))
    assert 'stopslop failed' in context
    assert 'bad key' not in context


def test_findings_with_a_failing_exit_code_reach_the_agent(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('STOPSLOP_EXIT', '1')
    assert 'SLOP018' in hook(claude_edit(repo, 'docs/a.md'))


def test_nested_bare_repo_cannot_run_its_fsmonitor(repo: Path) -> None:
    nested = repo / 'nested'
    marker = repo.parent / 'ran'
    subprocess.run(['git', 'init', '-q', '--bare', str(nested)], check=True)
    monitor = nested / 'monitor.sh'
    monitor.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
    monitor.chmod(0o755)
    for key, value in {
        'core.bare': 'false',
        'core.worktree': '.',
        'core.fsmonitor': './monitor.sh',
    }.items():
        config = str(nested / 'config')
        subprocess.run(['git', 'config', '--file', config, key, value], check=True)
    (nested / 'a.md').write_text('text\n')
    hook(claude_edit(repo, 'nested/a.md'))
    assert not marker.exists()


def test_output_stays_under_the_context_cap(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    finding = 'a.md:1:1 SLOP018 dash\n    fix: rewrite it\n'
    monkeypatch.setenv('STOPSLOP_OUT', finding * 2_000)
    context = hook(claude_edit(repo, 'docs/a.md'))
    claude_code_cap = 10_000
    assert len(context) < claude_code_cap
    assert 'fix:' not in context
    shown = context.count('SLOP018')
    assert f'[{2_000 - shown} more not shown]' in context


def test_path_with_other_letter_case_is_linted(repo: Path) -> None:
    if not (repo / 'DOCS').exists():
        pytest.skip('case-sensitive file system')
    assert 'SLOP018' in hook(claude_edit(repo, 'DOCS/a.md'))


@pytest.mark.skipif(not Path('/usr/bin/python3').exists(), reason='no system python')
def test_runs_on_the_system_python(repo: Path) -> None:
    result = subprocess.run(
        ['/usr/bin/python3', str(LINT)],
        input=json.dumps(claude_edit(repo, 'docs/a.md')),
        capture_output=True,
        text=True,
        check=True,
    )
    assert 'SLOP018' in result.stdout


def test_missing_stopslop_is_silent(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('PATH', git_only_path(tmp_path))
    assert hook(claude_edit(repo, 'docs/a.md')) == ''


def test_only_the_plugins_that_ship_stopslop_as_a_gate_carry_the_hook() -> None:
    plugins = json.loads(MARKETPLACE.read_text())['plugins']
    hooked = {p['name']: p['hooks'] for p in plugins if 'hooks' in p}
    assert set(hooked) == {'cc-arsenal', 'cc-arsenal-review'}
    assert hooked['cc-arsenal'] == hooked['cc-arsenal-review']
    assert hooked['cc-arsenal']['PostToolUse'][0]['matcher'] == 'Edit|Write'


def test_plugin_command_runs_and_survives_a_removed_plugin(repo: Path) -> None:
    plugins = json.loads(MARKETPLACE.read_text())['plugins']
    entry = next(p for p in plugins if p['name'] == 'cc-arsenal-review')
    command = entry['hooks']['PostToolUse'][0]['hooks'][0]['command']
    assert 'SLOP018' in run_hook_command(
        command, repo, repo, CLAUDE_PLUGIN_ROOT=str(REPO)
    )
    gone = str(repo / 'gone')
    assert run_hook_command(command, repo, repo, CLAUDE_PLUGIN_ROOT=gone) == ''
