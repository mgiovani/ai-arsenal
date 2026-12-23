# Hyphenated skill dir: import via sys.path.

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.tests.optimize_ai_setup_support import (
    EXPECTED_TWO,
    SCRIPTS_DIR,
    _write_jsonl,
)

sys.path.insert(0, str(SCRIPTS_DIR))

from optimize_ai_setup import (
    codex as codex_module,
)
from optimize_ai_setup.codex import (
    CX_SKILLS_BUDGET_TOKEN_FRACTION,
    CX_SKILLS_CHAR_LIMIT,
    check_codex_effort,
    check_codex_mcp,
    check_codex_skills,
    codex_skills_budget_chars,
    collect_codex,
    detect_codex,
    read_codex_config,
)
from optimize_ai_setup.codex_sessions import (
    check_codex_sessions,
    codex_session_paths,
    latest_codex_context_window,
)
from optimize_ai_setup.io import (
    CHARS_PER_TOKEN,
    WindowedFiles,
    tokens_to_chars,
)


def test_codex_agents_md_cap_and_cache_metric(home: Path) -> None:
    codex_dir = home / '.codex'
    codex_dir.mkdir(parents=True)
    (codex_dir / 'config.toml').write_text('model = "gpt-6"\n', encoding='utf-8')
    (codex_dir / 'AGENTS.md').write_text('x' * 33_000, encoding='utf-8')

    today = datetime.now(tz=UTC)
    session_dir = (
        codex_dir
        / 'sessions'
        / f'{today.year:04d}'
        / f'{today.month:02d}'
        / f'{today.day:02d}'
    )
    session_dir.mkdir(parents=True)
    token_count_line = {
        'timestamp': today.isoformat(),
        'type': 'event_msg',
        'payload': {
            'type': 'token_count',
            'info': {
                'total_token_usage': {
                    'input_tokens': 10000,
                    'cached_input_tokens': 9000,
                    'cache_write_input_tokens': 0,
                    'output_tokens': 100,
                },
                'last_token_usage': {'input_tokens': 5000},
                'model_context_window': 200000,
            },
        },
    }
    _write_jsonl(session_dir / 'rollout-test.jsonl', [token_count_line])

    project = home / 'project'
    project.mkdir()

    assert detect_codex(home, project) is True
    findings, metrics, _sampled = collect_codex(home, project, 14)

    cap_findings = [f for f in findings if f.id == 'CX-AGENTSMD-CAP']
    assert len(cap_findings) == 1
    assert cap_findings[0].severity == 'med'
    assert metrics['cache_hit_pct'] == pytest.approx(90.0, abs=0.1)


def _write_codex_window_session(home: Path, window: int) -> None:
    today = datetime.now(tz=UTC)
    session_dir = (
        home
        / '.codex'
        / 'sessions'
        / f'{today.year:04d}'
        / f'{today.month:02d}'
        / f'{today.day:02d}'
    )
    session_dir.mkdir(parents=True, exist_ok=True)
    token_count_line = {
        'timestamp': today.isoformat(),
        'type': 'event_msg',
        'payload': {
            'type': 'token_count',
            'info': {
                'total_token_usage': {'input_tokens': 100, 'cached_input_tokens': 0},
                'last_token_usage': {'input_tokens': 100},
                'model_context_window': window,
            },
        },
    }
    _write_jsonl(session_dir / 'rollout-window.jsonl', [token_count_line])


def test_cx_skills_budget_from_config_max_context_tokens(home: Path) -> None:
    codex_dir = home / '.codex'
    codex_dir.mkdir(parents=True)
    (codex_dir / 'config.toml').write_text(
        '[skills]\nmax_context_tokens = 5000\n', encoding='utf-8'
    )
    config, config_ok = read_codex_config(home)
    assert config_ok

    budget = codex_skills_budget_chars(codex_session_paths(home, 14), config)
    assert budget == 5000 * CHARS_PER_TOKEN


def test_cx_skills_budget_is_2pct_of_latest_session_context_window(home: Path) -> None:
    codex_dir = home / '.codex'
    codex_dir.mkdir(parents=True)
    (codex_dir / 'config.toml').write_text('model = "gpt-6"\n', encoding='utf-8')
    _write_codex_window_session(home, 258_400)  # a real observed Codex window

    config, config_ok = read_codex_config(home)
    assert config_ok

    budget = codex_skills_budget_chars(codex_session_paths(home, 14), config)
    expected = tokens_to_chars(258_400 * CX_SKILLS_BUDGET_TOKEN_FRACTION)
    assert budget == expected
    assert 19_000 < budget < 21_000  # noqa: PLR2004 - ~20K chars, per the task description


def test_cx_skills_budget_falls_back_to_8000_chars_with_no_data(home: Path) -> None:
    budget = codex_skills_budget_chars(codex_session_paths(home, 14), {})
    assert budget == CX_SKILLS_CHAR_LIMIT


def test_codex_skills_excludes_disabled_config_entries(home: Path) -> None:
    skills_dir = home / '.agents' / 'skills'
    long_desc = 'Description long enough to matter for the char budget in this test.'
    for skill_name in ('foo', 'bar', 'baz'):
        skill_dir = skills_dir / skill_name
        skill_dir.mkdir(parents=True)
        (skill_dir / 'SKILL.md').write_text(
            f'---\nname: {skill_name}\ndescription: {long_desc}\n---\nBody.\n',
            encoding='utf-8',
        )

    codex_dir = home / '.codex'
    codex_dir.mkdir(parents=True)
    # Both disabled-path forms: SKILL.md and ~/folder.
    foo_skill_md = skills_dir / 'foo' / 'SKILL.md'
    (codex_dir / 'config.toml').write_text(
        f"""
[skills]
max_context_tokens = 1

[[skills.config]]
path = "{foo_skill_md}"
enabled = false

[[skills.config]]
path = "~/.agents/skills/baz"
enabled = false
""",
        encoding='utf-8',
    )

    config, config_ok = read_codex_config(home)
    assert config_ok

    findings, metrics = check_codex_skills(home, config, codex_session_paths(home, 14))
    assert metrics['skills'] == 1
    cx_finding = next(f for f in findings if f.id == 'CX-SKILLS')
    assert cx_finding.names == ['bar']


def test_check_codex_mcp_skips_non_dict_server_value() -> None:
    config = {'mcp_servers': {'good': {'enabled': True}, 'bad': 'x'}}
    findings, metrics = check_codex_mcp(config)
    assert metrics['mcp_servers'] == EXPECTED_TWO
    cx_finding = next(f for f in findings if f.id == 'CX-MCP')
    assert cx_finding.names == ['good']


def test_codex_sessions_skips_non_dict_json_lines(home: Path) -> None:
    codex_dir = home / '.codex'
    codex_dir.mkdir(parents=True)
    today = datetime.now(tz=UTC)
    session_dir = (
        codex_dir
        / 'sessions'
        / f'{today.year:04d}'
        / f'{today.month:02d}'
        / f'{today.day:02d}'
    )
    session_dir.mkdir(parents=True)
    lines = [
        json.dumps(['token_count', 'not a dict']),  # matches the needle, not a dict
        json.dumps(
            {
                'payload': {
                    'type': 'token_count',
                    'info': {
                        'total_token_usage': {
                            'input_tokens': 100,
                            'cached_input_tokens': 50,
                        },
                        'last_token_usage': {'input_tokens': 10},
                        'model_context_window': 1000,
                    },
                }
            }
        ),
    ]
    text = '\n'.join(lines) + '\n'
    (session_dir / 'rollout-x.jsonl').write_text(text, encoding='utf-8')

    windowed = codex_session_paths(home, 14)
    _findings, metrics, _sampled = check_codex_sessions(windowed)
    assert metrics['cache_hit_pct'] == pytest.approx(50.0)


def test_latest_codex_context_window_skips_non_dict_json_lines(home: Path) -> None:
    codex_dir = home / '.codex'
    codex_dir.mkdir(parents=True)
    today = datetime.now(tz=UTC)
    session_dir = (
        codex_dir
        / 'sessions'
        / f'{today.year:04d}'
        / f'{today.month:02d}'
        / f'{today.day:02d}'
    )
    session_dir.mkdir(parents=True)
    lines = [
        json.dumps(['token_count', 'bogus']),
        json.dumps(
            {'payload': {'type': 'token_count', 'info': {'model_context_window': 12345}}}
        ),
    ]
    text = '\n'.join(lines) + '\n'
    (session_dir / 'rollout-y.jsonl').write_text(text, encoding='utf-8')

    window = latest_codex_context_window(codex_session_paths(home, 14))
    assert window == 12345  # noqa: PLR2004 - the value written above


def test_codex_session_paths_computed_once_per_collect(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex_dir = home / '.codex'
    codex_dir.mkdir(parents=True)
    (codex_dir / 'config.toml').write_text('model = "gpt-6"\n', encoding='utf-8')
    project = home / 'project'
    project.mkdir()

    original = codex_module.codex_session_paths
    calls: list[int] = []

    def counting(home_arg: Path, days_arg: int) -> WindowedFiles:
        calls.append(days_arg)
        return original(home_arg, days_arg)

    monkeypatch.setattr(codex_module, 'codex_session_paths', counting)
    collect_codex(home, project, 14)
    assert len(calls) == 1


def test_check_codex_effort_fires_for_high_not_for_medium_or_unset() -> None:
    findings, metrics = check_codex_effort({'model_reasoning_effort': 'high'})
    assert any(f.id == 'CX-EFFORT' and f.severity == 'info' for f in findings)
    assert metrics['model_reasoning_effort'] == 'high'

    findings, metrics = check_codex_effort({'model_reasoning_effort': 'medium'})
    assert findings == []
    assert metrics['model_reasoning_effort'] == 'medium'

    findings, metrics = check_codex_effort({})
    assert findings == []
    assert metrics == {}
