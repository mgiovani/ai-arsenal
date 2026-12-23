from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from optimize_ai_setup.constants import UNUSED_MIN_SESSIONS
from optimize_ai_setup.io import (
    WindowedFiles,
    get_dict,
    iter_filtered_lines,
    percentile,
    select_in_window,
)
from optimize_ai_setup.model import Finding, make_finding

if TYPE_CHECKING:
    from pathlib import Path

CX_LONGCTX_FILL_THRESHOLD = 0.70
CX_CACHE_HIT_PCT_THRESHOLD = 80


def codex_session_paths(home: Path, days: int) -> WindowedFiles:
    sessions_root = home / '.codex' / 'sessions'
    if not sessions_root.is_dir():
        return WindowedFiles([], 0)
    candidates: list[Path] = []
    cutoff_date = datetime.fromtimestamp(time.time() - days * 86400, tz=UTC)
    day = cutoff_date
    now = datetime.now(tz=UTC)
    while day <= now:
        day_dir = (
            sessions_root / f'{day.year:04d}' / f'{day.month:02d}' / f'{day.day:02d}'
        )
        if day_dir.is_dir():
            candidates.extend(day_dir.glob('*.jsonl'))
        day += timedelta(days=1)
    return select_in_window(candidates, days)


def latest_codex_context_window(windowed: WindowedFiles) -> int | None:
    # Newest first; last token_count is final.
    for path in windowed.paths:
        window = None
        for line in iter_filtered_lines(path, ('"token_count"',)):
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            if not isinstance(obj, dict):
                continue
            info = get_dict(get_dict(obj, 'payload'), 'info')
            candidate = info.get('model_context_window')
            if isinstance(candidate, int | float) and candidate > 0:
                window = int(candidate)
        if window:
            return window
    return None


def check_codex_sessions(
    windowed: WindowedFiles,
) -> tuple[list[Finding], dict[str, object], list[str]]:
    sampled = []
    if windowed.sampled:
        sampled.append(f'codex {len(windowed.paths)}/{windowed.total_in_window} sessions')

    input_totals: list[int] = []
    cached_totals: list[int] = []
    fills: list[float] = []
    for path in windowed.paths:
        last: dict | None = None
        for line in iter_filtered_lines(path, ('"token_count"',)):
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            if not isinstance(obj, dict):
                continue
            info = get_dict(get_dict(obj, 'payload'), 'info')
            if info.get('total_token_usage'):
                last = info
        if not last:
            continue
        total = last['total_token_usage']
        if not isinstance(total, dict):
            continue
        input_totals.append(int(total.get('input_tokens') or 0))
        cached_totals.append(int(total.get('cached_input_tokens') or 0))
        window = last.get('model_context_window')
        last_usage = get_dict(last, 'last_token_usage')
        if isinstance(window, int | float) and window > 0:
            fills.append((last_usage.get('input_tokens') or 0) / window)

    findings: list[Finding] = []
    metrics: dict[str, object] = {'sessions': len(windowed.paths)}
    if input_totals:
        cache_pct = 100 * sum(cached_totals) / max(sum(input_totals), 1)
        metrics['cache_hit_pct'] = round(cache_pct, 1)
        if (
            len(input_totals) >= UNUSED_MIN_SESSIONS
            and cache_pct < CX_CACHE_HIT_PCT_THRESHOLD
        ):
            findings.append(
                make_finding(
                    'CX-CACHE',
                    'med',
                    f'cached/input {cache_pct:.0f}% across {len(input_totals)} sessions '
                    f'(<{CX_CACHE_HIT_PCT_THRESHOLD}%)',
                    'avoid mid-session model/effort switches; keep related work in one '
                    'session',
                    0,
                )
            )
    if fills:
        p90_fill = percentile(fills, 0.9)
        p90_fill_pct = round(100 * p90_fill, 1)
        metrics['longctx_p90_fill_pct'] = p90_fill_pct
        if p90_fill > CX_LONGCTX_FILL_THRESHOLD:
            findings.append(
                make_finding(
                    'CX-LONGCTX',
                    'med',
                    f'p90 context fill {p90_fill_pct:.1f}% of window '
                    f'(>{CX_LONGCTX_FILL_THRESHOLD * 100:.0f}%)',
                    'compact earlier; lower model_auto_compact_token_limit',
                    0,
                )
            )
    return findings, metrics, sampled
