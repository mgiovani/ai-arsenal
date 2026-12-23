# Hyphenated skill dir: import via sys.path.

import json
import sys
from pathlib import Path
from typing import cast

from scripts.tests.optimize_ai_setup_support import (
    EXPECTED_TWO,
    OPUS_HIGH_2280,
    SCRIPTS_DIR,
    _usage_line,
    _write_jsonl,
)

sys.path.insert(0, str(SCRIPTS_DIR))

from optimize_ai_setup.claude_code.cache_checks import (
    check_rebuilds,
)
from optimize_ai_setup.claude_code.skills_mcp import (
    check_skill_dup_and_unused,
)
from optimize_ai_setup.claude_code.transcript import (
    load_all_sessions,
    parse_transcript,
)
from optimize_ai_setup.claude_code.usage_checks import (
    check_hooks,
    check_startup,
)
from optimize_ai_setup.io import (
    chars_to_tokens,
    median,
)


def test_claude_code_transcript_dedupe_rebuilds_dup_and_startup(home: Path) -> None:
    project_dir = home / '.claude' / 'projects' / 'testproj'

    # Session A: duplicate requestId, then model switch.
    session_a = [
        {
            'type': 'attachment',
            'isSidechain': False,
            'attachment': {
                'type': 'skill_listing',
                'content': '- x\n- plugin:x\n- y',
                'names': ['x', 'plugin:x', 'y'],
            },
        },
        _usage_line(
            request_id='req-1',
            meta=OPUS_HIGH_2280,
            ts='2026-09-01T10:00:00Z',
            usage={'input_tok': 100, 'write_1h': 25000, 'read_tok': 5000},
        ),
        # Same requestId: must not double count.
        _usage_line(
            request_id='req-1',
            meta=OPUS_HIGH_2280,
            ts='2026-09-01T10:00:00Z',
            usage={'input_tok': 100, 'write_1h': 25000, 'read_tok': 5000},
        ),
        _usage_line(
            request_id='req-2',
            meta=('claude-sonnet-5', 'high', '2.1.280'),  # model switch -> 'model'
            ts='2026-09-01T10:00:10Z',
            usage={'input_tok': 100, 'write_1h': 20000, 'read_tok': 100},
        ),
    ]
    _write_jsonl(project_dir / 'session-a.jsonl', session_a)

    # Session B: idle gap beyond 300s TTL.
    session_b = [
        _usage_line(
            request_id='req-3',
            meta=OPUS_HIGH_2280,
            ts='2026-09-01T12:00:00Z',
            usage={'input_tok': 100, 'write_5m': 5000, 'read_tok': 0},
        ),
        _usage_line(
            request_id='req-4',
            meta=OPUS_HIGH_2280,
            ts='2026-09-01T12:06:40Z',  # 400s later, > 300s TTL for a 5m write
            usage={'input_tok': 100, 'write_5m': 25000, 'read_tok': 100},
        ),
    ]
    _write_jsonl(project_dir / 'session-b.jsonl', session_b)

    sessions, _sampled = load_all_sessions(home / '.claude', 14)
    assert len(sessions) == EXPECTED_TWO

    parsed_a = parse_transcript(project_dir / 'session-a.jsonl')
    assert len(parsed_a.requests) == EXPECTED_TWO  # dup usage line deduped by requestId

    findings, metrics = check_rebuilds(sessions)
    causes = cast('dict[str, int]', metrics['causes'])
    assert causes.get('model') == 1
    assert causes.get('idle>ttl') == 1
    assert metrics['rebuilds'] == EXPECTED_TWO

    dup_findings, dup_metrics = check_skill_dup_and_unused(sessions)
    dup_finding = next(f for f in dup_findings if f.id == 'CC-SKILL-DUP')
    assert dup_finding.names == ['x']  # names carries the real duplicate, not '<name>'
    assert dup_metrics['skills_listed'] == 3  # noqa: PLR2004 - x, plugin:x, y

    startup_findings, startup_metrics = check_startup(sessions)
    expected_median = median([10100, 5100])
    assert startup_metrics['startup_median_tok'] == int(expected_median)
    assert isinstance(startup_findings, list)


def test_startup_attribution_excludes_attachments_after_first_request(
    home: Path,
) -> None:
    project_dir = home / '.claude' / 'projects' / 'testproj'
    pre_line_chars = 400
    post_line_chars = 4000
    session = [
        {
            'type': 'attachment',
            'isSidechain': False,
            'attachment': {
                'type': 'deferred_tools_delta',
                'addedNames': ['mcp__foo__bar'],
                'addedLines': ['x' * pre_line_chars],
            },
        },
        _usage_line(
            request_id='req-1',
            meta=OPUS_HIGH_2280,
            ts='2026-09-01T10:00:00Z',
            usage={'input_tok': 100, 'write_1h': 1000, 'read_tok': 100},
        ),
        # After first request: not startup context.
        {
            'type': 'attachment',
            'isSidechain': False,
            'attachment': {
                'type': 'deferred_tools_delta',
                'addedNames': ['mcp__foo__baz'],
                'addedLines': ['y' * post_line_chars],
            },
        },
        _usage_line(
            request_id='req-2',
            meta=OPUS_HIGH_2280,
            ts='2026-09-01T10:01:00Z',
            usage={'input_tok': 100, 'write_1h': 100, 'read_tok': 100},
        ),
    ]
    _write_jsonl(project_dir / 'session.jsonl', session)

    parsed = parse_transcript(project_dir / 'session.jsonl')
    assert parsed.deferred_chars_by_server == {'foo': pre_line_chars}

    _findings, metrics = check_startup([parsed])
    assert metrics['mcp_tool_names_tok'] == chars_to_tokens(pre_line_chars)


def test_hook_stdout_fallback_does_not_overcount_sessionstart(home: Path) -> None:
    # Empty content: counting stdout overcounts injected context.
    project_dir = home / '.claude' / 'projects' / 'testproj'
    ponytail_chars = 5200
    raw_stdout_chars = 120_000
    placeholder_chars = 40
    session = [
        {
            'type': 'attachment',
            'isSidechain': False,
            'attachment': {
                'type': 'hook_success',
                'hookName': 'SessionStart:startup',
                'toolUseID': 'tool-1',
                'hookEvent': 'SessionStart',
                'content': 'x' * ponytail_chars,
                'stdout': 'x' * ponytail_chars,
            },
        },
        {
            'type': 'attachment',
            'isSidechain': False,
            'attachment': {
                'type': 'hook_success',
                'hookName': 'SessionStart:startup',
                'toolUseID': 'tool-1',
                'hookEvent': 'SessionStart',
                'content': '',
                'stdout': 'y' * raw_stdout_chars,
            },
        },
        {
            'type': 'attachment',
            'isSidechain': False,
            'attachment': {
                'type': 'hook_additional_context',
                'hookName': 'SessionStart',
                'toolUseID': 'SessionStart',
                'hookEvent': 'SessionStart',
                'content': ['z' * placeholder_chars],
            },
        },
        _usage_line(
            request_id='req-1',
            meta=OPUS_HIGH_2280,
            ts='2026-09-01T10:00:00Z',
            usage={'input_tok': 100, 'write_1h': 1000, 'read_tok': 100},
        ),
    ]
    _write_jsonl(project_dir / 'session.jsonl', session)

    sessions, _sampled = load_all_sessions(home / '.claude', 14)
    _findings, metrics = check_hooks(sessions)

    expected_tok = chars_to_tokens(ponytail_chars + placeholder_chars)
    assert metrics['session_start_hook_tok'] == expected_tok


def test_parse_transcript_skips_malformed_and_non_dict_json_lines(
    tmp_path: Path,
) -> None:
    path = tmp_path / 'session.jsonl'
    lines = [
        '{"usage": invalid json here',  # contains the needle, fails json.loads
        '["usage", 1, 2]',  # valid JSON, but not a dict
        json.dumps(
            _usage_line(
                request_id='req-1',
                meta=OPUS_HIGH_2280,
                ts='2026-09-01T10:00:00Z',
                usage={'input_tok': 100, 'read_tok': 0},
            )
        ),
    ]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    session = parse_transcript(path)
    assert len(session.requests) == 1
