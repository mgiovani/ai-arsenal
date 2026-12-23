import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.tests.stopslop_hooks_support import (
    LINT,
    SCRIPTS,
    SETUP,
    make_repo,
    run_hook_command,
)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return make_repo(tmp_path, monkeypatch)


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
