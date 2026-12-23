import argparse

from anything_to_skill.cli_args import _emit, _find
from anything_to_skill.core.models import EFFORT_BUDGET
from anything_to_skill.core.store import Store
from anything_to_skill.core.workspace import Ctx, Workspace
from anything_to_skill.plan import brief

DEFAULT_TOKENS = {'page': 2500, 'video': 6000, 'file': 4000}
RECENT_THROTTLE_EVENTS = 50
AUTHORING_TOKENS = {'quick': 6000, 'standard': 12000, 'complete': 20000}
DOWNLOADS = {
    'youtube': 'whisper model (0.1-3 GB), only for videos without captions',
    'local': 'docling models (~1 GB), only for PDF/DOCX/PPTX/EPUB/images',
}
LAYA_DOWNLOAD = 'Laya model (843 MB), only for the judge, --brain laya and verify --laya'


def _status_report(store: Store, ws: Workspace) -> dict:
    events = store.throttle_events(RECENT_THROTTLE_EVENTS)
    effort = store.get_meta('effort', 'standard')
    dropped = Ctx.open(ws, store).dropped_ids()
    return {
        'slug': ws.slug,
        'goal': store.get_meta('goal', ''),
        'effort': effort,
        'token_budget': EFFORT_BUDGET.get(effort),
        'corpus_tokens': store.token_total(exclude=dropped),
        'sources': {
            name: {
                'total': sum(by.values()),
                'tokens': store.token_total(name, dropped),
                'by_status': by,
            }
            for name, by in store.counts().items()
        },
        'throttle': {'events': events, 'per_host': store.throttle_counts()},
        'meta': store.all_meta(),
    }


def cmd_status(args: argparse.Namespace) -> int:
    ws = _find(args)
    with ws.open_store() as store:
        report = _status_report(store, ws)
    lines = [
        f'{report["slug"]}: effort={report["effort"]} goal={report["goal"]!r}',
        f'corpus tokens: {report["corpus_tokens"]} / {report["token_budget"] or "unbounded"}',
    ]
    for name, info in report['sources'].items():
        by = ' '.join(f'{k}={v}' for k, v in sorted(info['by_status'].items()))
        lines.append(f'  {name}: {info["total"]} units, {info["tokens"]} tok  ({by})')
    for host, evs in report['throttle']['per_host'].items():
        lines.append(
            f'  throttle {host}: ' + ' '.join(f'{k}={v}' for k, v in sorted(evs.items()))
        )
    _emit(report, args.json, '\n'.join(lines))
    return 0


def _estimate(store: Store, max_pages: int | None = None) -> dict:
    effort = store.get_meta('effort', 'standard')
    # dropped pages: the plan never keeps them
    dropped = store.user_drops()
    per_source: dict[str, dict] = {}
    for unit in store.units():
        if unit.id in dropped:
            continue
        info = per_source.setdefault(
            unit.source,
            {
                'units': 0,
                'done': 0,
                'pending': 0,
                'seeds_unexpanded': 0,
                'done_tokens': 0,
            },
        )
        if unit.kind == 'seed':
            info['seeds_unexpanded'] += unit.status == 'pending'
            continue
        info['units'] += 1
        if unit.status == 'done':
            info['done'] += 1
            info['done_tokens'] += unit.tokens
        elif unit.status in ('pending', 'needs_asr', 'needs_js', 'needs_convert'):
            info['pending'] += 1
    budget = EFFORT_BUDGET.get(effort)
    fetched = sum(info['done_tokens'] for info in per_source.values())
    room = None if budget is None else max(0, budget - fetched)
    capped_by: set[str] = set()
    totals = {
        'pending': 0,
        'will_fetch': 0,
        'uncapped_tokens': 0,
        'corpus_tokens': fetched,
    }
    for name, info in per_source.items():
        avg = info['done_tokens'] // info['done'] if info['done'] else None
        if avg is None:
            kinds = [u.kind for u in store.units(source=name) if u.kind != 'seed']
            avg = DEFAULT_TOKENS.get(kinds[0], 2500) if kinds else 0
        will = info['pending']
        if max_pages is not None and max_pages < will:
            will = max_pages
            capped_by.add('max_pages')
        if room is not None and avg and room // avg < will:
            will = room // avg
            capped_by.add('budget')
        if room is not None:
            room -= will * avg
        info.update(
            avg_tokens=avg,
            will_fetch=will,
            uncapped_tokens=info['done_tokens'] + info['pending'] * avg,
            corpus_tokens=info['done_tokens'] + will * avg,
        )
        totals['pending'] += info['pending']
        totals['will_fetch'] += will
        totals['uncapped_tokens'] += info['uncapped_tokens']
        totals['corpus_tokens'] += will * avg
    authoring = AUTHORING_TOKENS.get(effort, AUTHORING_TOKENS['standard'])
    return {
        'effort': effort,
        'sources': per_source,
        'fetched_tokens': fetched,
        **totals,
        'token_budget': budget,
        'max_pages': max_pages,
        'capped_by': sorted(capped_by),
        'projected_llm_tokens': {
            'brief': brief.TOTAL_TOKENS,
            'authoring': authoring,
            'total': brief.TOTAL_TOKENS + authoring,
        },
        'first_run_downloads': [DOWNLOADS[n] for n in per_source if n in DOWNLOADS]
        + [LAYA_DOWNLOAD],
    }


def cmd_estimate(args: argparse.Namespace) -> int:
    ws = _find(args)
    with ws.open_store() as store:
        report = _estimate(store, args.max_pages)
    lines = [f'effort={report["effort"]}']
    for name, info in report['sources'].items():
        lines.append(
            f'  {name}: {info["units"]} units ({info["done"]} done, {info["pending"]} pending), '
            f'will fetch {info["will_fetch"]} more (~{info["will_fetch"] * info["avg_tokens"]} tok), '
            f'{info["seeds_unexpanded"]} seeds not yet expanded'
        )
    cut = ' + '.join(
        {
            'budget': f'budget {report["token_budget"]}',
            'max_pages': f'--max-pages {report["max_pages"]}',
        }[c]
        for c in report['capped_by']
    )
    lines.append(
        f'fetched so far ~{report["fetched_tokens"]} tok; {report["will_fetch"]} of '
        f'{report["pending"]} pending pages will be fetched'
        + (f' (crawl stops at {cut})' if cut else '')
    )
    lines.append(
        f'corpus ~{report["corpus_tokens"]} tok projected'
        f' (budget {report["token_budget"] or "unbounded"};'
        f' mirroring every page would be ~{report["uncapped_tokens"]} tok)'
    )
    llm = report['projected_llm_tokens']
    lines.append(
        f'LLM pass ~{llm["total"]} tok (brief {llm["brief"]} + authoring {llm["authoring"]})'
    )
    lines.append('first-run downloads: ' + '; '.join(report['first_run_downloads']))
    _emit(report, args.json, '\n'.join(lines))
    return 0
