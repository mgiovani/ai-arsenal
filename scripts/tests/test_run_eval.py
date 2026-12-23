import importlib.util
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / 'skills'
    / 'create-skill'
    / 'scripts'
    / 'run_eval.py'
)
spec = importlib.util.spec_from_file_location('run_eval', SCRIPT)
assert spec is not None
assert spec.loader is not None
run_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_eval)


@pytest.fixture
def skill(tmp_path: Path) -> Path:
    folder = tmp_path / 'demo'
    (folder / 'evals').mkdir(parents=True)
    (folder / 'evals' / 'evals.json').write_text('{}')
    (folder / 'references' / 'evals').mkdir(parents=True)
    (folder / 'references' / 'evals' / 'guide.md').write_text('keep')
    (folder / 'SKILL.md').write_text('demo skill')
    return folder


def test_only_the_with_skill_run_sees_the_skill(
    skill: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(cmd: list[str], cwd: Path, **_: object) -> SimpleNamespace:
        assert cmd[-2:] == ['--setting-sources', 'project']
        files = sorted(str(p.relative_to(cwd)) for p in cwd.rglob('*') if p.is_file())
        return SimpleNamespace(returncode=0, stdout=' '.join(files), stderr='')

    monkeypatch.setattr(subprocess, 'run', fake_run)
    case = {'id': 'one', 'prompt': 'hi'}
    result = run_eval.run_single_eval(case, skill, 'model', tmp_path / 'results')

    assert result['with_skill'].split() == [
        '.claude/skills/demo/SKILL.md',
        '.claude/skills/demo/references/evals/guide.md',
    ]
    assert result['baseline'] == ''
    assert result['success']


def test_a_failed_baseline_fails_the_eval(
    skill: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(_cmd: list[str], cwd: Path, **_: object) -> SimpleNamespace:
        code = 0 if (cwd / '.claude').exists() else 1
        return SimpleNamespace(returncode=code, stdout='ok', stderr='boom')

    monkeypatch.setattr(subprocess, 'run', fake_run)
    case = {'id': 'one', 'prompt': 'hi'}
    result = run_eval.run_single_eval(case, skill, 'model', tmp_path / 'results')
    assert not result['success']
