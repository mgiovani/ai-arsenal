# Hyphenated skill dir: import via sys.path.

import os
import sys
from typing import cast

import pytest

from scripts.tests.optimize_ai_setup_support import (
    SCRIPTS_DIR,
)

sys.path.insert(0, str(SCRIPTS_DIR))

from optimize_ai_setup.claude_code.cache_checks import (
    check_cache,
)
from optimize_ai_setup.claude_code.transcript import (
    SessionData,
    SessionRequest,
)
from optimize_ai_setup.claude_code.usage_checks import (
    LONGCTX_P90_TOKENS,
    check_effort,
    check_longctx,
    check_model_mix,
)


def test_effort_high_at_100pct_does_not_fire() -> None:
    session = SessionData()
    for i in range(10):
        session.requests.append(
            SessionRequest(
                ts=float(i),
                model='claude-opus-5-6',
                effort='high',
                version='2.1.280',
                is_sidechain=False,
                input_tok=10,
                write_1h=0,
                write_5m=0,
                read_tok=10,
            )
        )
    findings, metrics = check_effort([session])
    assert not any(f.id == 'CC-EFFORT' for f in findings)
    assert metrics['effort_share_pct'] == {'high': 100.0}


def test_effort_max_at_80pct_fires_cc_effort() -> None:
    session = SessionData()
    for i, effort in enumerate(['max'] * 8 + ['medium'] * 2):
        session.requests.append(
            SessionRequest(
                ts=float(i),
                model='claude-opus-5-6',
                effort=effort,
                version='2.1.280',
                is_sidechain=False,
                input_tok=10,
                write_1h=0,
                write_5m=0,
                read_tok=10,
            )
        )
    findings, _metrics = check_effort([session])
    matches = [f for f in findings if f.id == 'CC-EFFORT']
    assert len(matches) == 1
    assert 'xhigh/max effort on 80%' in matches[0].evidence


def test_check_longctx_fires_above_threshold() -> None:
    session = SessionData()
    session.requests.append(
        SessionRequest(
            ts=0.0,
            model='claude-opus-5-6',
            effort='high',
            version='2.1.280',
            is_sidechain=False,
            input_tok=1000,
            write_1h=0,
            write_5m=0,
            read_tok=0,
        )
    )
    session.requests.append(
        SessionRequest(
            ts=1.0,
            model='claude-opus-5-6',
            effort='high',
            version='2.1.280',
            is_sidechain=False,
            input_tok=LONGCTX_P90_TOKENS + 50_000,
            write_1h=0,
            write_5m=0,
            read_tok=0,
        )
    )
    findings, metrics = check_longctx([session])
    matches = [f for f in findings if f.id == 'CC-LONGCTX']
    assert len(matches) == 1
    assert metrics['peak_p90_tok'] == LONGCTX_P90_TOKENS + 50_000


def test_check_model_mix_fires_fable_and_subagent_opus() -> None:
    session = SessionData()
    session.requests.append(
        SessionRequest(
            ts=0.0,
            model='claude-fable-5-1',
            effort='high',
            version='v',
            is_sidechain=False,
            input_tok=1000,
            write_1h=0,
            write_5m=0,
            read_tok=0,
        )
    )
    session.requests.append(
        SessionRequest(
            ts=1.0,
            model='claude-sonnet-5',
            effort='high',
            version='v',
            is_sidechain=False,
            input_tok=100,
            write_1h=0,
            write_5m=0,
            read_tok=0,
        )
    )
    session.requests.append(
        SessionRequest(
            ts=2.0,
            model='claude-opus-5-6',
            effort='high',
            version='v',
            is_sidechain=True,
            input_tok=1000,
            write_1h=0,
            write_5m=0,
            read_tok=0,
        )
    )
    findings, metrics = check_model_mix([session])
    assert any(f.id == 'CC-MODEL-MIX' for f in findings)
    assert any(f.id == 'CC-SUBAGENT-MODEL' for f in findings)
    model_share = cast('dict[str, float]', metrics['model_share_pct'])
    assert model_share['claude-fable-5-1'] == pytest.approx(90.9, abs=0.1)


def test_check_cache_fires_when_disable_prompt_caching_set_with_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, 'environ', {'DISABLE_PROMPT_CACHING': '1'})
    session = SessionData()
    session.requests.append(
        SessionRequest(
            ts=0.0,
            model='m',
            effort='high',
            version='v',
            is_sidechain=False,
            input_tok=100,
            write_1h=1000,
            write_5m=0,
            read_tok=100,
        )
    )
    findings, metrics = check_cache([session])
    assert any(f.id == 'CC-CACHE' and f.severity == 'high' for f in findings)
    assert cast('float', metrics['hit_pct']) > 0


def test_check_cache_zero_cost_edge_case_does_not_divide_by_zero() -> None:
    session = SessionData()
    session.requests.append(
        SessionRequest(
            ts=0.0,
            model='m',
            effort='high',
            version='v',
            is_sidechain=False,
            input_tok=0,
            write_1h=0,
            write_5m=0,
            read_tok=0,
        )
    )
    findings, metrics = check_cache([session])
    assert findings == []
    assert metrics['write_cost_share_pct'] == 0.0
