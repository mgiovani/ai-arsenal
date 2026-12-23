from __future__ import annotations

import itertools
import os
from collections import Counter
from typing import TYPE_CHECKING

from optimize_ai_setup.io import fmt_num
from optimize_ai_setup.model import Finding, make_finding

if TYPE_CHECKING:
    from optimize_ai_setup.claude_code.transcript import SessionData, SessionRequest


REBUILD_MIN_PROMPT_TOKENS = 20_000
TTL_1H_SECONDS = 3600
TTL_5M_SECONDS = 300
REBUILD_HIGH_IDLE_COUNT = 20
REBUILD_WRITE_SHARE = 0.5
REBUILD_READ_SHARE = 0.5


def check_cache(sessions: list[SessionData]) -> tuple[list[Finding], dict[str, object]]:
    reqs = [r for s in sessions for r in s.requests]
    if not reqs:
        return [], {}
    prompt_total = sum(r.prompt_tok for r in reqs) or 1
    write_1h = sum(r.write_1h for r in reqs)
    write_5m = sum(r.write_5m for r in reqs)
    reads = sum(r.read_tok for r in reqs)
    uncached = sum(r.input_tok for r in reqs)

    hit_pct = 100 * reads / prompt_total
    write_pct = 100 * (write_1h + write_5m) / prompt_total

    cost = write_1h * 2.0 + write_5m * 1.25 + reads * 0.1 + uncached * 1.0
    write_cost = write_1h * 2.0 + write_5m * 1.25
    write_cost_share = 100 * write_cost / cost if cost else 0.0

    findings = []
    if write_1h and 'DISABLE_PROMPT_CACHING' in os.environ:
        findings.append(
            make_finding(
                'CC-CACHE',
                'high',
                'DISABLE_PROMPT_CACHING is set while cache writes are still happening',
                'unset DISABLE_PROMPT_CACHING*',
                write_cost,
            )
        )
    metrics = {
        'hit_pct': round(hit_pct, 1),
        'write_pct': round(write_pct, 1),
        'write_cost_share_pct': round(write_cost_share, 1),
    }
    return findings, metrics


def _rebuild_ttl(prev: SessionRequest) -> int:
    return TTL_1H_SECONDS if prev.write_1h > 0 else TTL_5M_SECONDS


def _rebuild_cause(prev: SessionRequest, cur: SessionRequest) -> str:
    if prev.model != cur.model:
        return 'model'
    if prev.effort != cur.effort:
        return 'effort'
    if prev.version != cur.version:
        return 'upgrade'
    if prev.prompt_tok and cur.prompt_tok < 0.6 * prev.prompt_tok:
        return 'compaction'
    if cur.ts - prev.ts > _rebuild_ttl(prev):
        return 'idle>ttl'
    return 'unknown'


def check_rebuilds(
    sessions: list[SessionData],
) -> tuple[list[Finding], dict[str, object]]:
    causes: Counter = Counter()
    total_waste = 0
    count = 0
    for session in sessions:
        main = [r for r in session.requests if not r.is_sidechain]
        for prev, cur in itertools.pairwise(main):
            if cur.prompt_tok <= REBUILD_MIN_PROMPT_TOKENS:
                continue
            if cur.write_tok <= REBUILD_WRITE_SHARE * cur.prompt_tok:
                continue
            if cur.read_tok >= REBUILD_READ_SHARE * prev.prompt_tok:
                continue
            count += 1
            total_waste += cur.write_tok
            causes[_rebuild_cause(prev, cur)] += 1

    if count == 0:
        return [], {}

    idle_count = causes.get('idle>ttl', 0)
    findings = []
    severity = (
        'high'
        if idle_count >= REBUILD_HIGH_IDLE_COUNT
        else 'med'
        if idle_count
        else 'low'
    )
    causes_str = ' · '.join(f'{k} {v}' for k, v in causes.most_common())
    findings.append(
        make_finding(
            'CC-REBUILD',
            severity,
            f'{count} rebuilds, {fmt_num(total_waste)} tok rewritten ({causes_str})',
            '/compact before breaks; pin model+effort at session start',
            total_waste,
        )
    )
    metrics = {'rebuilds': count, 'rewritten_tok': total_waste, 'causes': dict(causes)}
    return findings, metrics
