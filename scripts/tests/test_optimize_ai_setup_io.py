# Hyphenated skill dir: import via sys.path.

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.tests.optimize_ai_setup_support import (
    SCRIPTS_DIR,
)

sys.path.insert(0, str(SCRIPTS_DIR))

from optimize_ai_setup.claude_code.skills_mcp import (
    check_mcp_unused,
)
from optimize_ai_setup.claude_code.transcript import (
    parse_transcript,
)
from optimize_ai_setup.codex import (
    check_codex_mcp,
)
from optimize_ai_setup.codex_sessions import (
    check_codex_sessions,
    codex_session_paths,
    latest_codex_context_window,
)
from optimize_ai_setup.cross_tool import collect_cross_tool
from optimize_ai_setup.gemini import collect_gemini
from optimize_ai_setup.io import (
    get_dict,
    read_json_checked,
)


def test_read_json_checked_treats_non_dict_json_as_unparseable(tmp_path: Path) -> None:
    path = tmp_path / 'settings.json'
    path.write_text('[1, 2, 3]', encoding='utf-8')
    data, ok = read_json_checked(path)
    assert data == {}
    assert ok is False


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ({'k': {'a': 1}}, {'a': 1}),
        ({'k': 'a string'}, {}),
        ({'k': ['a', 'list']}, {}),
        ({'k': 42}, {}),
        ({}, {}),
        ('not a dict', {}),
        (['not', 'a', 'dict'], {}),
        (42, {}),
    ],
)
def test_get_dict_returns_empty_unless_source_and_value_are_both_dicts(
    source: object, expected: dict
) -> None:
    assert get_dict(source, 'k') == expected


@pytest.mark.parametrize('bad', ['a string', ['a', 'list'], 42])
def test_nested_dict_walks_tolerate_non_dict_intermediates(
    bad: object, tmp_path: Path
) -> None:
    home = tmp_path / 'home'
    home.mkdir()
    project = tmp_path / 'project'
    project.mkdir()

    # Covers codex.py JSONL walkers and check_codex_mcp.
    codex_dir = home / '.codex'
    today = datetime.now(tz=UTC)
    session_dir = (
        codex_dir
        / 'sessions'
        / f'{today.year:04d}'
        / f'{today.month:02d}'
        / f'{today.day:02d}'
    )
    session_dir.mkdir(parents=True)
    line = json.dumps({'payload': bad, 'token_count': 'x'})
    (session_dir / 'rollout-bad.jsonl').write_text(line + '\n', encoding='utf-8')
    windowed = codex_session_paths(home, 14)
    latest_codex_context_window(windowed)  # must not raise
    check_codex_sessions(windowed)  # must not raise
    check_codex_mcp({'mcp_servers': bad})  # must not raise

    # gemini.py: get_dict(settings, 'context').get('fileName').
    gemini_dir = home / '.gemini'
    gemini_dir.mkdir(parents=True)
    (gemini_dir / 'settings.json').write_text(
        json.dumps({'context': bad}), encoding='utf-8'
    )
    collect_gemini(home, project, 14)  # must not raise

    # cross_tool.py: get_dict(config, 'mcpServers').items().
    (project / '.mcp.json').write_text(json.dumps({'mcpServers': bad}), encoding='utf-8')
    collect_cross_tool(project)  # must not raise

    # claude_code/skills_mcp.py: claude_json['projects'][str(project)].
    (home / '.claude.json').write_text(json.dumps({'projects': bad}), encoding='utf-8')
    check_mcp_unused(home, project, [])  # must not raise

    # claude_code/transcript.py: message/attachment/tool_use-input chains.
    transcript_dir = home / '.claude' / 'projects' / 'testproj'
    transcript_dir.mkdir(parents=True)
    lines = [
        json.dumps({'type': 'assistant', 'message': bad, 'usage': 'x'}),
        json.dumps({'type': 'attachment', 'attachment': bad}),
        json.dumps(
            {
                'type': 'assistant',
                'message': {
                    'content': [{'type': 'tool_use', 'name': 'Skill', 'input': bad}]
                },
            }
        ),
    ]
    text = '\n'.join(lines) + '\n'
    (transcript_dir / 'session-bad.jsonl').write_text(text, encoding='utf-8')
    parse_transcript(transcript_dir / 'session-bad.jsonl')  # must not raise
