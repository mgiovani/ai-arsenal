import argparse
import importlib
import json
import time
from datetime import datetime
from typing import Any

from anything_to_skill.core.models import RunSummary, Unit
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.youtube import funnel, listing
from anything_to_skill.sources.youtube.listing import YtDlpError
from anything_to_skill.sources.youtube.ranking import _matcher, rank, select
from anything_to_skill.sources.youtube.transcripts import (
    NAME,
    _fetch,
    _log_throttle,
    _transcribe,
    cache_path,
)

VIDEO_CAP = {'quick': 10, 'standard': 30, 'complete': 500}
# (videos for metadata, for captions) by effort
FUNNEL_SIZES = {'quick': (15, 6), 'standard': (30, 12), 'complete': (60, 24)}
PRIORITY_SCALE = 10.0
RANKING_KEY = 'youtube.ranking'


def add_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        '--asr',
        action='store_true',
        help='transcribe videos without captions instead of fetching (transcribe.py)',
    )
    parser.add_argument('--asr-model', help='whisper model name or repo')
    parser.add_argument(
        '--frames', action='store_true', help='also save deduplicated video stills'
    )
    parser.add_argument(
        '--brain',
        choices=['rules', 'laya'],
        default='rules',
        help='rank channel/playlist videos with Laya when there are more than the cap; '
        'falls back to keywords when unavailable',
    )
    parser.add_argument(
        '--max-videos',
        type=int,
        help='videos kept per playlist or channel (default by effort)',
    )
    parser.add_argument(
        '--rank-meta',
        type=int,
        metavar='N1',
        help='with --brain laya: rank the best N1 titles again on their description and '
        'chapters (default 15/30/60 by effort, 0 to skip)',
    )
    parser.add_argument(
        '--rank-transcripts',
        type=int,
        metavar='N2',
        help='with --brain laya: rank the best N2 again on caption excerpts, never ASR '
        '(default 6/12/24 by effort, 0 to skip)',
    )


def _make_ranker(ctx: Ctx, args: argparse.Namespace, summary: RunSummary) -> Any:
    if args.brain != 'laya':
        return None
    try:
        brain = importlib.import_module('anything_to_skill.laya.brain')
        return brain.LayaVideoRanker(ctx.goal)
    except Exception as exc:  # noqa: BLE001 - laya is optional and heavy
        _warn(ctx, summary, f'--brain laya unavailable ({exc!r}); ranking by keywords')
        return None


def funnel_sizes(ctx: Ctx, args: argparse.Namespace) -> tuple[int, int]:
    quick, standard = FUNNEL_SIZES['quick'], FUNNEL_SIZES['standard']
    default = FUNNEL_SIZES.get(ctx.effort, standard if ctx.effort != 'quick' else quick)
    meta, text = (
        default[i] if (given := getattr(args, name, None)) is None else given
        for i, name in enumerate(('rank_meta', 'rank_transcripts'))
    )
    return max(0, meta), max(0, text)


def _keep_evidence(
    ctx: Ctx, fun: funnel.Funnel, chosen: list[tuple[dict, float]]
) -> None:
    # cache for chosen videos: no second download
    for entry, _ in chosen:
        ev = fun.get(entry)
        path = cache_path(ctx, entry.get('id'))
        if path and ev.info:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'info': ev.info, 'vtt': ev.vtt}), 'utf-8')


def choose(
    ctx: Ctx,
    args: argparse.Namespace,
    summary: RunSummary,
    seed: Unit,
    entries: list[dict[str, Any]],
    cap: int,
) -> list[tuple[dict, float]]:
    if len(entries) > cap and (ranker := _make_ranker(ctx, args, summary)):
        sizes = funnel_sizes(ctx, args)
        fun = funnel.Funnel(
            ranker,
            _matcher(ctx.goal),
            lambda exc, wait: _log_throttle(ctx, exc, wait),
            ctx.log,
        )
        try:
            chosen, record = rank(entries, ctx.goal, cap, ranker, fun, sizes)
        except Exception as exc:  # noqa: BLE001 - a broken model must not lose the run
            _warn(ctx, summary, f'laya ranking failed ({exc!r}); ranking by keywords')
        else:
            if throttled := fun.report.get('throttled'):
                _warn(
                    ctx,
                    summary,
                    f'ranking stage {throttled} throttled: kept the earlier stages',
                )
            _keep_evidence(ctx, fun, chosen)
            ranking = ctx.store.get_meta(RANKING_KEY, {})
            ranking[seed.uri] = record
            ctx.store.set_meta(RANKING_KEY, ranking)
            return [(e, round(score * PRIORITY_SCALE, 3)) for e, score in chosen]
    return select(entries, ctx.goal, cap)


def _warn(ctx: Ctx, summary: RunSummary, message: str) -> None:
    if message not in summary.errors:
        ctx.log(f'warning: {message}')
    summary.note(message)


def expand_seeds(ctx: Ctx, args: argparse.Namespace, summary: RunSummary) -> None:
    cap = args.max_videos or VIDEO_CAP.get(ctx.effort, VIDEO_CAP['standard'])
    if ctx.max_pages:
        cap = min(cap, ctx.max_pages)
    for seed in ctx.store.units(NAME, 'pending', 'seed'):
        try:
            entries = listing.list_videos(seed.uri)
        except YtDlpError as exc:
            _log_throttle(ctx, exc)
            ctx.store.mark(seed.id, 'failed', str(exc))
            summary.failed += 1
            summary.note(str(exc))
            continue
        for entry, score in choose(ctx, args, summary, seed, entries, cap):
            uri = entry['url']
            # canonical watch URL would collide with seed uri
            if uri == seed.uri and entry.get('id'):
                uri = f'https://youtu.be/{entry["id"]}'
            ctx.store.add_unit(
                NAME,
                uri,
                kind='video',
                parent=seed.id,
                priority=float(score),
                meta={'video_id': entry.get('id'), 'title': entry.get('title')},
            )
        ctx.store.mark(seed.id, 'skipped')


def _at_page_cap(ctx: Ctx) -> bool:
    return (
        ctx.max_pages is not None
        and ctx.store.counts().get(NAME, {}).get('done', 0) >= ctx.max_pages
    )


def _work(ctx: Ctx, args: argparse.Namespace, summary: RunSummary) -> None:
    status = 'needs_asr' if args.asr else 'pending'
    # count stored videos: resumes respect --max-pages
    while not ctx.over_budget() and not _at_page_cap(ctx):
        claimed = ctx.store.claim(NAME, status)
        if not claimed:
            return
        if args.asr:
            if not _transcribe(ctx, args, claimed[0], summary):
                return
        else:
            _fetch(ctx, args, claimed[0], summary)


def _report_waiting(ctx: Ctx, summary: RunSummary, status: str) -> None:
    # else early re-runs look like silent no-ops
    now = time.time()
    waiting = [u.next_at for u in ctx.store.units(NAME, status) if u.next_at > now]
    if waiting:
        until = (
            datetime.fromtimestamp(min(waiting))
            .astimezone()
            .strftime('%Y-%m-%d %H:%M:%S')
        )
        _warn(ctx, summary, f'{len(waiting)} units waiting until {until} (retry backoff)')


def run(ctx: Ctx, args: argparse.Namespace) -> RunSummary:
    summary = RunSummary()
    if not args.asr:
        expand_seeds(ctx, args, summary)
    _work(ctx, args, summary)
    _report_waiting(ctx, summary, 'needs_asr' if args.asr else 'pending')
    summary.needs_asr = len(ctx.store.units(NAME, 'needs_asr'))
    return summary
