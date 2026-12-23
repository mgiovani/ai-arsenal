import argparse
import json
import math
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from anything_to_skill.core.models import EFFORT_BUDGET, Unit
from anything_to_skill.core.store import USER_DROPS_KEY
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.plan.priority import goal_keywords, hints, priority
from anything_to_skill.plan.render import render_tree
from anything_to_skill.plan.sections import _finish_files, _layout, _sorted
from anything_to_skill.sources.web.boilerplate import strip_host_boilerplate

BOILERPLATE_HEAD_LINES = 30
BOILERPLATE_MIN_PAGES = 3
BOILERPLATE_SHARE = 0.25
AUTHORED = [
    {'path': 'SKILL.md', 'purpose': 'hub: when to use, core workflow, routing table'},
    {
        'path': 'references/best-practices.md',
        'purpose': 'top best practices with sources',
    },
    {'path': 'references/examples/*.md', 'purpose': 'grounded worked examples'},
    {'path': 'evals/evals.json', 'purpose': 'task-completion evals'},
    {'path': 'evals/trigger-eval.json', 'purpose': 'description-triggering evals'},
]


def add_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        '--overrides', help='judge.json to apply (drops, section moves, kinds)'
    )
    parser.add_argument(
        '--skill-name', help='skill name (default: init --name, else the slug)'
    )
    parser.add_argument(
        '--json', action='store_true', help='print plan.json instead of the tree'
    )


def _int_keys(mapping: dict[str, Any] | None) -> dict[int, Any]:
    return {int(k): v for k, v in (mapping or {}).items()}


def _select(
    units: list[Unit], rank: dict[int, float], effort: str
) -> tuple[list[Unit], list[dict[str, Any]]]:
    budget = EFFORT_BUDGET.get(effort)
    ordered = sorted(units, key=lambda u: (-rank[u.id], u.id))
    kept: list[Unit] = []
    dropped: list[dict[str, Any]] = []
    used = 0
    for u in ordered:
        if budget is not None and used + u.tokens > budget:
            dropped.append({'id': u.id, 'reason': f'over {effort} budget ({budget} tok)'})
            continue
        used += u.tokens
        kept.append(u)
    return kept, dropped


def _dedupe(
    units: list[Unit], rank: dict[int, float]
) -> tuple[list[Unit], list[dict[str, Any]]]:
    # ponytail: exact-SHA dedupe only; simhash if noisy
    best: dict[str, Unit] = {}
    for u in sorted(units, key=lambda u: (-rank[u.id], u.id)):
        if u.sha:
            best.setdefault(u.sha, u)
    dropped = [
        {'id': u.id, 'reason': f'duplicate of {best[u.sha].id}'}
        for u in units
        if u.sha and best[u.sha].id != u.id
    ]
    gone = {d['id'] for d in dropped}
    return [u for u in units if u.id not in gone], dropped


def _video_names(units: list[Unit]) -> dict[int, str]:
    seen: Counter[str] = Counter()
    out: dict[int, str] = {}
    for u in units:
        if u.kind == 'video':
            stem = hints(u)[-1]
            seen[stem] += 1
            out[u.id] = stem if seen[stem] == 1 else f'{stem}-{seen[stem]}'
    return out


def _repeated_lines(units: list[Unit], texts: dict[int, str]) -> frozenset[str]:
    by_host: dict[str, list[Unit]] = {}
    for u in units:
        by_host.setdefault(urlsplit(u.uri).netloc or u.source, []).append(u)
    out: set[str] = set()
    for group in by_host.values():
        need = max(BOILERPLATE_MIN_PAGES, math.ceil(BOILERPLATE_SHARE * len(group)))
        seen: Counter[str] = Counter()
        for u in group:
            lines = texts[u.id].splitlines()[:BOILERPLATE_HEAD_LINES]
            seen.update({' '.join(ln.split()) for ln in lines if ln.strip()})
        out |= {ln for ln, n in seen.items() if n >= need}
    return frozenset(out)


def build_plan(
    units: list[Unit],
    goal: str,
    effort: str,
    overrides: dict[str, Any] | None = None,
    *,
    texts: dict[int, str],
    user_drops: dict[int, str] | None = None,
) -> dict[str, Any]:
    # user drops apply always, even annotate-only
    ov = overrides or {}
    user_drops = user_drops or {}
    annotate_only = bool(ov.get('annotate_only'))
    judge_drop = (
        {}
        if annotate_only or effort == 'complete'
        else {d['id']: d['reason'] for d in ov.get('drop', [])}
    )
    moves = {} if annotate_only else _int_keys(ov.get('section'))
    kinds = _int_keys(ov.get('kind'))

    corpus = [u for u in units if u.kind != 'seed']
    dropped = [
        {'id': u.id, 'reason': f'dropped: {user_drops[u.id]}'}
        for u in corpus
        if u.id in user_drops
    ]
    corpus = [u for u in corpus if u.id not in user_drops]
    not_ingested: dict[str, dict[str, int]] = {}
    for u in corpus:
        if u.status != 'done' or u.id not in texts:
            by = not_ingested.setdefault(u.source, {})
            by[u.status] = by.get(u.status, 0) + 1
    live = [u for u in corpus if u.status == 'done' and u.id in texts]
    dropped += [
        {'id': u.id, 'reason': f'judge: {judge_drop[u.id]}'}
        for u in live
        if u.id in judge_drop
    ]
    live = [u for u in live if u.id not in judge_drop]
    boilerplate = _repeated_lines(live, texts)

    keywords = goal_keywords(goal)
    rank = {
        u.id: u.priority + priority(u, keywords, bool(u.hint.get('llms'))) for u in live
    }
    live, dup = _dedupe(live, rank)
    kept, over = _select(live, rank, effort)
    dropped += dup + over
    kept = _sorted(
        [
            replace(u, hint={**u.hint, 'kind': kinds[u.id]}) if u.id in kinds else u
            for u in kept
        ]
    )

    videos = _video_names(kept)
    sections = _layout(kept, moves, texts, boilerplate, frozenset(keywords), videos)
    _finish_files(sections)

    files = [f for s in sections for f in s['files']]
    by_source: dict[str, dict[str, int]] = {}
    for u in kept:
        info = by_source.setdefault(u.source, {'units': 0, 'tokens': 0})
        info['units'] += 1
        info['tokens'] += u.tokens
    return {
        'version': 1,
        'goal': goal,
        'effort': effort,
        'sections': sections,
        'videos': {str(uid): slug for uid, slug in videos.items()},
        'dropped': sorted(dropped, key=lambda d: d['id']),
        'not_ingested': not_ingested,
        'authored': AUTHORED,
        'stats': {
            'units_kept': len(kept),
            'units_dropped': len(dropped),
            'units_not_ingested': sum(sum(by.values()) for by in not_ingested.values()),
            'sections': len(sections),
            'files': len(files),
            'tokens': sum(f['tokens'] for f in files),
            'budget': EFFORT_BUDGET.get(effort),
            'by_source': by_source,
        },
    }


def run(ws: Workspace, args: argparse.Namespace) -> int:
    try:
        overrides = (
            json.loads(Path(args.overrides).read_text('utf-8'))
            if args.overrides
            else None
        )
    except (OSError, ValueError) as exc:
        print(f'a2s: cannot read --overrides {args.overrides}: {exc}', file=sys.stderr)
        return 2
    with ws.open_store() as store:
        strip_host_boilerplate(store)
        units = store.units()
        texts = {
            u.id: store.read_markdown(u.id)
            for u in units
            if u.status == 'done' and u.kind != 'seed'
        }
        plan = build_plan(
            units,
            store.get_meta('goal', ''),
            store.get_meta('effort', 'standard'),
            overrides,
            texts=texts,
            user_drops=_int_keys(store.get_meta(USER_DROPS_KEY)),
        )
        plan['skill_name'] = args.skill_name or store.get_meta('name') or ws.slug
    ws.plan_path.write_text(json.dumps(plan, indent=2) + '\n', 'utf-8')
    print(
        json.dumps(plan, indent=2)
        if args.json
        else render_tree(plan, {u.id: u for u in units})
    )
    return 0
