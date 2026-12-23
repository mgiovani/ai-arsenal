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


def setup(*args: str, script: Path = SETUP, ok: bool = True) -> str:
    result = subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, check=False
    )
    assert (result.returncode == 0) is ok, result.stderr
    return result.stdout + result.stderr


MINE = {'type': 'command', 'command': 'mine'}
OTHER_HOOK = {'matcher': 'Bash', 'hooks': [MINE]}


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
    original = {
        'env': {'TOKEN': 'sécret'},
        'hooks': {'PostToolUse': [OTHER_HOOK], 'Stop': [OTHER_HOOK]},
    }
    config.write_text(json.dumps(original))
    private = 0o600
    config.chmod(private)

    preview = setup('--agent', agent)
    assert 'Preview only' in preview
    assert 'sécret' not in preview
    assert json.loads(config.read_text()) == original

    setup('--agent', agent, '--apply')
    installed = json.loads(config.read_text())
    added = installed['hooks']['PostToolUse'].pop()
    assert installed == original
    assert added['matcher'] == 'Edit|Write'
    assert str(LINT) in added['hooks'][0]['command']
    assert config.stat().st_mode & 0o777 == private
    backups = list(tmp_path.glob('*.bak-*'))
    assert [json.loads(b.read_text()) for b in backups] == [original]

    after_install = config.read_text()
    assert 'nothing to change' in setup('--agent', agent, '--apply')
    assert 'Preview only' in setup('--agent', agent, '--uninstall')
    assert config.read_text() == after_install

    setup('--agent', agent, '--uninstall', '--apply')
    assert json.loads(config.read_text()) == original
    assert not list(tmp_path.glob('*.tmp-*'))


def test_moved_skill_replaces_the_old_entry_and_keeps_its_neighbour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    old = {'type': 'command', 'command': 'python3 /old/stopslop/scripts/lint_edit.py'}
    config = tmp_path / 'hooks.json'
    config.write_text(json.dumps({'hooks': {'PostToolUse': [{'hooks': [old, MINE]}]}}))
    setup('--agent', 'codex', '--apply')
    groups = json.loads(config.read_text())['hooks']['PostToolUse']
    assert groups[0] == {'hooks': [MINE]}
    assert [len(group['hooks']) for group in groups] == [1, 1]
    assert '/old/' not in config.read_text()


@pytest.fixture
def project(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'home'))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'home'))
    shutil.copytree(SCRIPTS, repo / '.agents' / 'skills' / 'stopslop' / 'scripts')
    return repo


def project_setup(project: Path, *args: str, ok: bool = True) -> str:
    script = project / '.agents' / 'skills' / 'stopslop' / 'scripts' / 'setup_hooks.py'
    return setup('--project', str(project), *args, script=script, ok=ok)


@pytest.mark.parametrize(
    ('agent', 'name'), [('claude', 'settings.json'), ('codex', 'hooks.json')]
)
def test_project_scope_writes_a_portable_working_command(
    agent: str, name: str, project: Path
) -> None:
    project_setup(project, '--agent', agent, '--scope', 'project', '--apply')
    written = (project / f'.{agent}' / name).read_text()
    assert str(project) not in written
    command = json.loads(written)['hooks']['PostToolUse'][0]['hooks'][0]['command']
    assert 'SLOP018' in run_hook_command(command, project, project / 'docs')
    assert run_hook_command(command, project, project.parent) == ''


def test_project_scope_refuses_a_command_that_could_not_work(project: Path) -> None:
    args = ('--agent', 'claude', '--scope', 'project', '--apply')
    outside = setup('--project', str(project), *args, ok=False)
    assert 'is outside' in outside
    folder = str(project / 'docs')
    assert 'not the root' in setup('--project', folder, *args, ok=False)
    assert not (project / '.claude').exists()


def test_local_scope_keeps_the_backup_out_of_the_project(
    project: Path, tmp_path: Path
) -> None:
    config = project / '.claude' / 'settings.local.json'
    config.parent.mkdir()
    config.write_text('{}')
    project_setup(project, '--agent', 'claude', '--scope', 'local', '--apply')
    assert 'lint_edit.py' in config.read_text()
    assert [p.name for p in config.parent.iterdir()] == ['settings.local.json']
    assert len(list((tmp_path / 'home').glob('settings.local.json.bak-*'))) == 1
    refused = project_setup(project, '--agent', 'codex', '--scope', 'local', ok=False)
    assert 'no local scope' in refused


def test_config_linking_out_of_the_project_is_refused(
    project: Path, tmp_path: Path
) -> None:
    target = tmp_path / 'target.json'
    target.write_text('{}')
    (project / '.claude').mkdir()
    (project / '.claude' / 'settings.json').symlink_to(target)
    args = ('--agent', 'claude', '--scope', 'project', '--apply')
    assert 'links outside' in project_setup(project, *args, ok=False)
    assert target.read_text() == '{}'


def test_symlinked_user_config_stays_a_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / 'home'
    home.mkdir()
    dotfile = tmp_path / 'dotfile.json'
    dotfile.write_text('{}')
    (home / 'settings.json').symlink_to(dotfile)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home))
    setup('--agent', 'claude', '--apply')
    assert (home / 'settings.json').is_symlink()
    assert 'lint_edit.py' in dotfile.read_text()


def test_install_path_is_not_expanded_by_the_shell(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'home'))
    copied = tmp_path / "it's $(touch ran) here" / 'stopslop' / 'scripts'
    shutil.copytree(SCRIPTS, copied)
    setup('--agent', 'claude', '--apply', script=copied / 'setup_hooks.py')
    config = json.loads((tmp_path / 'home' / 'settings.json').read_text())
    command = config['hooks']['PostToolUse'][0]['hooks'][0]['command']
    assert 'SLOP018' in run_hook_command(command, repo, repo)
    assert not (repo / 'ran').exists()
    assert 'nothing to change' in setup(
        '--agent', 'claude', script=copied / 'setup_hooks.py'
    )


@pytest.mark.parametrize(
    'content',
    [
        '{not json',
        '[]',
        '{"hooks": {"PostToolUse": {}}}',
        '{"hooks": {"PostToolUse": [{"hooks": ["text"]}]}}',
        '{"note": "\\ud800"}',
    ],
)
def test_unreadable_config_is_left_alone(
    content: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path))
    config = tmp_path / 'settings.json'
    config.write_text(content)
    assert 'Nothing was changed' in setup('--agent', 'claude', '--apply', ok=False)
    assert config.read_text() == content
