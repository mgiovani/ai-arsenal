# Hyphenated skill dir: import via sys.path.

import json
import re
import sys
from pathlib import Path

import pytest

from scripts.tests.optimize_ai_setup_support import (
    OPUS_HIGH_2280,
    SCRIPTS_DIR,
    _usage_line,
    _write_jsonl,
)

sys.path.insert(0, str(SCRIPTS_DIR))

from optimize_ai_setup import (
    cli as cli_module,
)
from optimize_ai_setup.cli import run
from optimize_ai_setup.cross_tool import collect_cross_tool
from optimize_ai_setup.cursor import detect_cursor
from optimize_ai_setup.gemini import collect_gemini, detect_gemini
from optimize_ai_setup.io import (
    chars_to_tokens,
)
from optimize_ai_setup.report import render_json, render_text

PACKAGE_DIR = SCRIPTS_DIR / 'optimize_ai_setup'
CHECKS_MD_PATH = (
    Path(__file__).resolve().parents[2]
    / 'skills'
    / 'optimize-ai-setup'
    / 'references'
    / 'checks.md'
)


def test_empty_home_reports_no_harness_and_does_not_crash(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = run(home, home, 14)
    assert report.detected == []
    assert report.findings == []

    render_text(report, show_all=True)
    out = capsys.readouterr().out
    assert 'no harness detected' in out


def test_secrets_never_leak_and_inline_secret_finding_fires(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = home / 'project'
    project.mkdir()
    mcp_config = {
        'mcpServers': {
            'myserver': {
                'env': {'API_KEY': 'sk-ant-SECRET123'},
                'headers': {'Authorization': 'Bearer SECRET456'},
            }
        }
    }
    (project / '.mcp.json').write_text(json.dumps(mcp_config), encoding='utf-8')

    # Only server names may be read, never env.
    claude_json = {
        'mcpServers': {'homeserver': {'env': {'API_KEY': 'sk-ant-HOMESECRET111'}}}
    }
    (home / '.claude.json').write_text(json.dumps(claude_json), encoding='utf-8')

    # Same rule for headers: never surface.
    cursor_dir = home / '.cursor'
    cursor_dir.mkdir()
    cursor_mcp = {
        'mcpServers': {
            'cursorserver': {'headers': {'Authorization': 'Bearer CURSORSECRET222'}}
        }
    }
    (cursor_dir / 'mcp.json').write_text(json.dumps(cursor_mcp), encoding='utf-8')

    transcript_dir = home / '.claude' / 'projects' / 'testproj'
    _write_jsonl(
        transcript_dir / 'session-secret.jsonl',
        [
            {
                'type': 'user',
                'isSidechain': False,
                'timestamp': '2026-09-01T10:00:00Z',
                'message': {
                    'role': 'user',
                    'content': [{'type': 'text', 'text': 'here is PRIVATE_TEXT_789'}],
                },
            },
            _usage_line(
                request_id='req-1',
                meta=OPUS_HIGH_2280,
                ts='2026-09-01T10:00:05Z',
                usage={'input_tok': 100, 'write_1h': 1000, 'read_tok': 100},
            ),
        ],
    )

    report = run(home, project, 14)
    assert any(f.id == 'X-MCP-INLINE-SECRET' for f in report.findings)

    render_text(report, show_all=True)
    text_out = capsys.readouterr().out
    render_json(report)
    json_out = capsys.readouterr().out

    for secret in (
        'sk-ant-SECRET123',
        'SECRET456',
        'PRIVATE_TEXT_789',
        'sk-ant-HOMESECRET111',
        'CURSORSECRET222',
    ):
        assert secret not in text_out
        assert secret not in json_out


def test_bare_cursor_and_gemini_config_are_not_detected(home: Path) -> None:
    project = home / 'project'
    project.mkdir()

    cursor_dir = home / '.cursor'
    cursor_dir.mkdir()
    (cursor_dir / 'argv.json').write_text('{}', encoding='utf-8')

    gemini_dir = home / '.gemini'
    gemini_dir.mkdir()
    (gemini_dir / 'settings.json').write_text('{}', encoding='utf-8')

    assert detect_cursor(home, project) is False
    assert detect_gemini(home, project) is False


def test_gemini_context_filename_falls_back_when_not_str_or_list(home: Path) -> None:
    gemini_dir = home / '.gemini'
    gemini_dir.mkdir(parents=True)
    (gemini_dir / 'settings.json').write_text(
        json.dumps({'context': {'fileName': 42}}), encoding='utf-8'
    )
    (gemini_dir / 'GEMINI.md').write_text('x' * 100, encoding='utf-8')
    project = home / 'project'
    project.mkdir()

    _findings, metrics, _sampled = collect_gemini(home, project, 14)
    assert metrics['context_tok'] == chars_to_tokens(100)


def test_cross_tool_dup_instructions_fires_without_agents_import(
    tmp_path: Path,
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    shared = '\n'.join(f'rule {i}' for i in range(10))
    (project / 'CLAUDE.md').write_text(shared, encoding='utf-8')
    (project / 'AGENTS.md').write_text(shared, encoding='utf-8')

    findings, _sampled = collect_cross_tool(project)
    dup = [f for f in findings if f.id == 'X-DUP-INSTR']
    assert len(dup) == 1
    assert dup[0].severity == 'low'


def test_cross_tool_dup_instructions_skips_when_claude_md_imports_agents(
    tmp_path: Path,
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    shared = '\n'.join(f'rule {i}' for i in range(10))
    (project / 'CLAUDE.md').write_text(f'@AGENTS.md\n{shared}', encoding='utf-8')
    (project / 'AGENTS.md').write_text(shared, encoding='utf-8')

    findings, _sampled = collect_cross_tool(project)
    assert not any(f.id == 'X-DUP-INSTR' for f in findings)


def test_run_wraps_cross_tool_crash_into_an_error_entry(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = home / 'project'
    project.mkdir()

    def boom(_project: Path) -> tuple[list, list]:
        raise ValueError('boom')

    monkeypatch.setattr(cli_module, 'collect_cross_tool', boom)
    report = run(home, project, 14)
    assert report.errors.get('cross-tool') == 'ValueError'


def test_every_emitted_check_id_has_a_checks_md_entry_and_vice_versa() -> None:
    source = '\n'.join(
        p.read_text(encoding='utf-8') for p in sorted(PACKAGE_DIR.rglob('*.py'))
    )
    emitted_ids = set(re.findall(r"make_finding\(\s*'([A-Z][A-Z0-9-]+)'", source))
    assert emitted_ids, 'expected to find at least one make_finding(...) call'

    checks_text = CHECKS_MD_PATH.read_text(encoding='utf-8')
    heading_ids = {
        name
        for name in re.findall(r'^## ([A-Z][A-Z0-9-]+)$', checks_text, re.MULTILINE)
        if name != 'HABITS'
    }

    assert emitted_ids == heading_ids
