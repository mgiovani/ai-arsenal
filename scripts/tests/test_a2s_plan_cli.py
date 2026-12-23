import json
import re
from pathlib import Path

import pytest
from anything_to_skill import cli
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.plan.index import render_index

from scripts.tests import a2s_plan_support
from scripts.tests.a2s_plan_support import (
    TWO,
    files_of,
    sectioned_corpus,
)

workspace = a2s_plan_support.workspace


def test_render_index_line_format_and_kind_override() -> None:
    plan = sectioned_corpus().plan()
    lines = [ln for ln in render_index(plan).splitlines() if ' — ' in ln]
    assert len(lines) == len(files_of(plan))
    pattern = re.compile(r'^[\w./-]+\.md — .+ \(~\d+\.\dk tok\) \[\w+\]$')
    assert all(pattern.match(ln) for ln in lines)
    first = files_of(plan)[0]
    override = render_index(plan, {first['units'][0]: 'tutorial'})
    assert f'{first["path"]} —' in override
    assert '[tutorial]' in override


def test_plan_command_writes_plan_json_deterministically(
    workspace: Workspace, capsys: pytest.CaptureFixture
) -> None:
    argv = [
        'plan',
        '--slug',
        'demo',
        '--base',
        str(workspace.dir.parent),
        '--skill-name',
        'demo-skill',
    ]
    assert cli.main(argv) == 0
    first = workspace.plan_path.read_text()
    assert 'demo-skill' in capsys.readouterr().out
    assert cli.main(argv) == 0
    assert workspace.plan_path.read_text() == first
    plan = json.loads(first)
    assert plan['skill_name'] == 'demo-skill'
    assert plan['stats']['files'] == len(files_of(plan))
    assert plan['not_ingested'] == {'web': {'pending': 1}}
    assert plan['dropped'] == []


def test_plan_command_applies_overrides_file(workspace: Workspace) -> None:
    judge = workspace.dir / 'judge.json'
    judge.write_text(
        json.dumps({'annotate_only': False, 'drop': [{'id': 2, 'reason': 'noise'}]})
    )
    base = ['plan', '--slug', 'demo', '--base', str(workspace.dir.parent)]
    assert cli.main([*base, '--overrides', str(judge)]) == 0
    dropped = json.loads(workspace.plan_path.read_text())['dropped']
    assert {'id': 2, 'reason': 'judge: noise'} in dropped


def test_unreadable_input_files_exit_2_with_a_message(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ['--slug', 'demo', '--base', str(workspace.dir.parent)]
    bad_json = tmp_path / 'bad.json'
    bad_json.write_text('{not json')
    assert cli.main(['plan', *base, '--overrides', str(bad_json)]) == TWO
    assert cli.main(['plan', *base, '--overrides', str(tmp_path / 'missing.json')]) == TWO
    assert cli.main(['seed', *base, '--urls', str(tmp_path / 'missing.txt')]) == TWO
    err = capsys.readouterr().err
    assert '--overrides' in err
    assert '--urls' in err
