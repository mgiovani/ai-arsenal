# Hyphenated skill dir: import via sys.path.

import json
import os
import sys
from pathlib import Path
from typing import cast

import pytest

from scripts.tests.optimize_ai_setup_support import (
    EXPECTED_TWO,
    OPUS_HIGH_2280,
    SCRIPTS_DIR,
    _usage_line,
    _write_jsonl,
)

sys.path.insert(0, str(SCRIPTS_DIR))

from optimize_ai_setup.claude_code.memory import (
    MEMORY_FILE_LINE_LIMIT,
    check_memory,
    collect_memory_files,
)
from optimize_ai_setup.claude_code.settings import check_env_and_settings
from optimize_ai_setup.claude_code.skills_mcp import (
    check_mcp_unused,
    check_plugins,
    check_skill_descriptions,
)
from optimize_ai_setup.claude_code.transcript import (
    SessionData,
    load_all_sessions,
)
from optimize_ai_setup.cli import run
from optimize_ai_setup.constants import UNUSED_MIN_SESSIONS
from optimize_ai_setup.io import (
    chars_to_tokens,
)


def test_claude_md_250_lines_triggers_memory_finding_import_counted_once(
    home: Path,
) -> None:
    claude_dir = home / '.claude'
    claude_dir.mkdir(parents=True, exist_ok=True)
    imported_text = 'Shared workflow rules.\n' * 20
    (claude_dir / 'extra-memory.md').write_text(imported_text, encoding='utf-8')

    body_lines = [f'line {i}' for i in range(245)]
    claude_md_text = (
        '# Memory\n\n@extra-memory.md\n\nSee also @extra-memory.md again.\n'
        + '\n'.join(body_lines)
        + '\n'
    )
    (claude_dir / 'CLAUDE.md').write_text(claude_md_text, encoding='utf-8')
    expected_line_count = claude_md_text.count('\n') + 1
    assert expected_line_count > MEMORY_FILE_LINE_LIMIT

    project = home / 'project'
    project.mkdir()

    findings, metrics, _texts = check_memory(home, project)
    memory_findings = [f for f in findings if f.id == 'CC-MEMORY']
    assert len(memory_findings) == 1
    assert memory_findings[0].severity == 'med'
    assert f'{expected_line_count} lines' in memory_findings[0].evidence

    expected_tokens = chars_to_tokens(len(claude_md_text) + len(imported_text))
    assert metrics['always_loaded_tok'] == expected_tokens
    # CLAUDE.md + extra-memory.md, imported only once despite two @-references.
    assert metrics['files'] == EXPECTED_TWO


def test_memory_walk_reaches_claude_md_above_git_root(tmp_path: Path) -> None:
    home = tmp_path / 'home'
    home.mkdir()

    root_area = tmp_path / 'workspace'
    root_area.mkdir()
    (root_area / 'CLAUDE.md').write_text('Root-level memory.\n', encoding='utf-8')

    repo = root_area / 'repo'
    (repo / '.git').mkdir(parents=True)
    project = repo / 'nested' / 'project'
    project.mkdir(parents=True)

    files = collect_memory_files(home, project)
    assert files[root_area / 'CLAUDE.md'] == 'Root-level memory.\n'


def test_mcp_unused_includes_deferred_tool_names_from_latest_session(home: Path) -> None:
    project_dir = home / '.claude' / 'projects' / 'testproj'
    for i in range(4):
        _write_jsonl(
            project_dir / f'session-{i}.jsonl',
            [
                _usage_line(
                    request_id=f'req-{i}',
                    meta=OPUS_HIGH_2280,
                    ts=f'2026-09-0{i + 1}T10:00:00Z',
                    usage={'input_tok': 100, 'write_1h': 100, 'read_tok': 100},
                )
            ],
        )
    _write_jsonl(
        project_dir / 'session-latest.jsonl',
        [
            {
                'type': 'attachment',
                'isSidechain': False,
                'attachment': {
                    'type': 'deferred_tools_delta',
                    'addedNames': ['mcp__claude_ai_Vercel__deploy'],
                    'addedLines': ['tool spec'],
                },
            },
            _usage_line(
                request_id='req-latest',
                meta=OPUS_HIGH_2280,
                ts='2026-09-10T10:00:00Z',
                usage={'input_tok': 100, 'write_1h': 100, 'read_tok': 100},
            ),
        ],
    )

    project = home / 'project'
    project.mkdir()

    sessions, _sampled = load_all_sessions(home / '.claude', 14)
    assert len(sessions) == UNUSED_MIN_SESSIONS

    findings, metrics = check_mcp_unused(home, project, sessions)
    mcp_finding = next(f for f in findings if f.id == 'CC-MCP-UNUSED')
    assert mcp_finding.names == ['claude_ai_Vercel']
    assert cast('int', metrics['mcp_servers_configured']) >= 1


def test_settings_as_json_array_does_not_crash_the_claude_code_harness(
    home: Path,
) -> None:
    claude_dir = home / '.claude'
    claude_dir.mkdir(parents=True)
    (claude_dir / 'settings.json').write_text('[]', encoding='utf-8')
    project = home / 'project'
    project.mkdir()

    report = run(home, project, 14)
    assert 'claude-code' in report.detected
    assert 'claude-code' not in report.errors


def test_check_plugins_fires_for_unused_and_not_for_used(home: Path) -> None:
    claude_dir = home / '.claude'
    claude_dir.mkdir(parents=True)
    (claude_dir / 'settings.json').write_text(
        json.dumps(
            {'enabledPlugins': ['used-plugin@marketplace', 'unused-plugin@marketplace']}
        ),
        encoding='utf-8',
    )
    sessions = []
    for _ in range(UNUSED_MIN_SESSIONS):
        session = SessionData()
        session.skill_uses['used-plugin:some-skill'] += 1
        sessions.append(session)

    findings, metrics = check_plugins(home, sessions)
    unused = next(f for f in findings if f.id == 'CC-PLUGIN-UNUSED')
    assert unused.names == ['unused-plugin']
    assert metrics['plugins_enabled'] == EXPECTED_TWO


def test_check_plugins_does_not_fire_when_all_used(home: Path) -> None:
    claude_dir = home / '.claude'
    claude_dir.mkdir(parents=True)
    (claude_dir / 'settings.json').write_text(
        json.dumps({'enabledPlugins': ['used-plugin@marketplace']}), encoding='utf-8'
    )
    sessions = []
    for _ in range(UNUSED_MIN_SESSIONS):
        session = SessionData()
        session.skill_uses['used-plugin:some-skill'] += 1
        sessions.append(session)

    findings, _metrics = check_plugins(home, sessions)
    assert not any(f.id == 'CC-PLUGIN-UNUSED' for f in findings)


def test_check_env_and_settings_fires_for_stale_disable_caching(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, 'environ', {'DISABLE_PROMPT_CACHING': '1'})
    (home / '.claude').mkdir(parents=True)

    findings, _metrics = check_env_and_settings(home)
    assert any(f.id == 'CC-STALE-ENV' and f.severity == 'high' for f in findings)


def test_check_env_and_settings_does_not_fire_with_clean_env(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, 'environ', {})
    claude_dir = home / '.claude'
    claude_dir.mkdir(parents=True)
    (claude_dir / 'settings.json').write_text(
        json.dumps({'statusLine': {'type': 'command', 'command': 'true'}}),
        encoding='utf-8',
    )

    findings, _metrics = check_env_and_settings(home)
    assert findings == []


def test_check_skill_descriptions_fires_over_1536_chars(home: Path) -> None:
    skill_dir = home / '.claude' / 'skills' / 'big-skill'
    skill_dir.mkdir(parents=True)
    long_desc = 'x' * 1600
    (skill_dir / 'SKILL.md').write_text(
        f'---\nname: big-skill\ndescription: {long_desc}\n---\nBody.\n',
        encoding='utf-8',
    )
    project = home / 'project'
    project.mkdir()

    findings, _texts = check_skill_descriptions(home, project)
    matches = [f for f in findings if f.id == 'CC-SKILL-LISTING']
    assert len(matches) == 1
    assert 'big-skill' in matches[0].evidence


def test_check_skill_descriptions_does_not_fire_under_the_limit(home: Path) -> None:
    skill_dir = home / '.claude' / 'skills' / 'small-skill'
    skill_dir.mkdir(parents=True)
    (skill_dir / 'SKILL.md').write_text(
        '---\nname: small-skill\ndescription: short.\n---\nBody.\n', encoding='utf-8'
    )
    project = home / 'project'
    project.mkdir()

    findings, _texts = check_skill_descriptions(home, project)
    assert findings == []
