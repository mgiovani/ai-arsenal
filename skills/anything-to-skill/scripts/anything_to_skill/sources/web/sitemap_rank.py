import re
from urllib.parse import urlsplit

from anything_to_skill.core.models import Unit
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web.frontier import (
    PRIORITY_SCALE,
    Link,
    RulesScorer,
    make_scorer,
)
from anything_to_skill.sources.web.scope import crawl_scope, in_scope, normalize_scope

MAX_URLS = 20000
SITEMAP_RANK_KEY = 'web.sitemap_rank'
RANKED_BY_KEY = 'web.ranked_by'
LAYA_SHORTLIST = 100
RANK_N = 10
# Laya only nudges and breaks rules ties
RRF_K = 10
# equal Laya weight wrecked the rules top-10
LAYA_WEIGHT = 0.5
AFFINITY_WEIGHT = 0.05  # tie-break only, never a match signal
_LEAF_NOISE = frozenset(['html', 'htm', 'php', 'md', 'index'])


def _rank_priorities(n: int, base: float = 0.0) -> list[float]:
    # rank-only priority: seeds round-robin, none swamps
    return [round(base + PRIORITY_SCALE * (1 - i / MAX_URLS), 4) for i in range(n)]


def _seed_affinity(seed_uri: str, url: str, scope: str) -> float:
    seed_path, path = urlsplit(seed_uri).path, urlsplit(url).path

    def tokens(p: str) -> set[str]:
        leaf = p.rstrip('/').rsplit('/', 1)[-1]
        return {
            t for t in re.split(r'[^a-z0-9]+', leaf.lower()) if len(t) > 1
        } - _LEAF_NOISE

    seed_tokens = tokens(seed_path)
    shared_name = (
        len(seed_tokens & tokens(path)) / len(seed_tokens) if seed_tokens else 0.0
    )
    seed_dir, own_dir = seed_path.rsplit('/', 1)[0], path.rsplit('/', 1)[0]
    shared_dir = own_dir.startswith(seed_dir) and len(seed_dir) > len(scope.rstrip('/'))
    return 0.5 * shared_name + 0.5 * shared_dir


def unit_link(unit: Unit) -> Link:
    return Link(unit.uri, ' / '.join(unit.hint.get('anchors', [])))


def _rank_sitemap(
    ctx: Ctx, links: list[Link], seed_uri: str, scope: str, brain: str
) -> list[str]:
    urls = [link.url for link in links]
    rules = RulesScorer(ctx.goal, scope).score(ctx.goal, '', '', links)
    blended = [
        s + AFFINITY_WEIGHT * _seed_affinity(seed_uri, u, scope)
        for s, u in zip(rules, urls, strict=True)
    ]
    order = sorted(range(len(urls)), key=lambda i: (-blended[i], i))
    by_rules = [urls[i] for i in order]
    scorer = make_scorer(ctx.goal, brain, scope, ctx.log)
    if brain != 'laya' or isinstance(scorer, RulesScorer):
        _record_ranked_by(ctx, seed_uri, 'rules')
        return by_rules
    short = order[:LAYA_SHORTLIST]
    laya = scorer.score(ctx.goal, '', '', [links[i] for i in short])
    laya_rank = {
        p: r for r, p in enumerate(sorted(range(len(short)), key=lambda p: -laya[p]))
    }
    fused = sorted(
        range(len(short)),
        key=lambda p: (-(1 / (RRF_K + p) + LAYA_WEIGHT / (RRF_K + laya_rank[p])), p),
    )
    by_laya = [urls[order[p]] for p in fused] + by_rules[len(short) :]
    # overlap only: true relevance is unknown
    ctx.store.set_meta(
        SITEMAP_RANK_KEY,
        {
            **(ctx.store.get_meta(SITEMAP_RANK_KEY) or {}),
            seed_uri: {
                'n': RANK_N,
                'candidates': len(urls),
                'shortlist': len(short),
                'overlap': len(set(by_rules[:RANK_N]) & set(by_laya[:RANK_N])) / RANK_N,
            },
        },
    )
    _record_ranked_by(ctx, seed_uri, 'laya')
    return by_laya


def _record_ranked_by(ctx: Ctx, seed_uri: str, brain: str) -> None:
    known = ctx.store.get_meta(RANKED_BY_KEY) or {}
    ctx.store.set_meta(RANKED_BY_KEY, {**known, seed_uri: brain})


def rerank_pending(ctx: Ctx, brain: str) -> int:
    # top priorities again, so seeds keep round-robining
    if brain != 'laya':
        return 0
    store = ctx.store
    ranked_by = {
        # old workspaces lack ranked_by: rules ranked
        **{
            i['input']: 'rules'
            for i in store.get_meta('inputs', [])
            if i['source'] == 'web'
            and (found := crawl_scope(store, i['input']))
            and found[1] == 'sitemap'
        },
        **(store.get_meta(RANKED_BY_KEY) or {}),
    }
    redone = 0
    for seed_uri, used in ranked_by.items():
        if used == brain or not (seed := store.get_by_uri(seed_uri)):
            continue
        host = urlsplit(seed_uri).netloc.lower()
        scope = normalize_scope(seed_uri, seed.meta.get('scope'))
        pending = [
            u
            for u in store.units(source='web', status='pending')
            if u.hint.get('sitemap') and in_scope(u.uri, host, scope)
        ]
        if not pending:
            continue
        by_uri = {u.uri: u for u in pending}
        ranked = _rank_sitemap(
            ctx, [unit_link(u) for u in pending], seed_uri, scope, brain
        )
        for uri, prio in zip(ranked, _rank_priorities(len(ranked)), strict=True):
            store.set_priority(by_uri[uri].id, prio)
        redone += 1
    return redone
