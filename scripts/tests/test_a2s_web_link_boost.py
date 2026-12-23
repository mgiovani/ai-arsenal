# ruff: noqa: PLR2004
import pytest
from anything_to_skill.core.models import Unit
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import frontier, link_boost, sitemap_rank

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import (
    PLAIN_ROBOTS,
    Site,
    crawl,
    page,
    queue,
    seed,
    unit_at,
    urlset,
)

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def test_crawl_fetches_a_page_linked_from_a_relevant_page_before_ranked_filler(
    site: Site, ctx: Ctx
) -> None:
    # Regression: URL without goal words never fetched.
    fillers = [f'/docs/filler-{n:02}.html' for n in range(25)]
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/sitemap.xml',
        urlset(
            '/docs/start.html',
            '/docs/performance-tips.html',
            *fillers,
            '/docs/using-explain.html',
        ),
        'application/xml',
    )
    site.html('/docs/start.html', page('Start', links=('/docs/performance-tips.html',)))
    toc = '<ul><li><a href="/docs/using-explain.html">14.1. Using EXPLAIN</a></li></ul>'
    site.html('/docs/performance-tips.html', page('Performance Tips', toc))
    site.html('/docs/using-explain.html', page('Using EXPLAIN'))
    site.html(fillers[0], page('Filler'))
    seed(ctx, site.url + '/docs/start.html', '/docs/')
    ctx.max_pages = 3
    crawl(ctx, '--workers', '1')
    explain = unit_at(ctx, site.url + '/docs/using-explain.html')
    assert explain.status == 'done'
    assert explain.hint['anchors'] == ['14.1. Using EXPLAIN']
    assert unit_at(ctx, site.url + fillers[0]).status == 'pending'


def add_listed(
    ctx: Ctx, host: str, scope: str, n: int, key: str = 'sitemap'
) -> list[str]:
    # Priorities mimic what discovery leaves.
    uris = [f'http://{host}{scope}page{i:02}.html' for i in range(n)]
    for i, uri in enumerate(uris):
        ctx.store.add_unit('web', uri, priority=10 - i * 0.01, hint={key: True})
    return uris


def fetched(ctx: Ctx, uri: str) -> Unit:
    unit = unit_at(ctx, uri) if ctx.store.get_by_uri(uri) else None
    if unit is None:
        unit = ctx.store.get(ctx.store.add_unit('web', uri, hint={'sitemap': True}))
    ctx.store.mark(unit.id, 'done')
    return ctx.store.get(unit.id)


@pytest.mark.parametrize('key', ['sitemap', 'llms'])
def test_link_boost_promotes_linked_pages_within_their_own_seed(
    ctx: Ctx, key: str
) -> None:
    mine = add_listed(ctx, 'a.test', '/docs/', 40, key)
    other = add_listed(ctx, 'b.test', '/', 40)
    before = {u.uri: u.priority for u in ctx.store.units(source='web')}
    hub = fetched(ctx, 'http://a.test/docs/performance-tips.html')
    links = [
        frontier.Link(mine[-1], '14.1. Using EXPLAIN'),
        frontier.Link(mine[5], 'Next'),
        frontier.Link(other[3], 'Elsewhere'),
    ]
    assert link_boost.boost_linked(ctx, hub, 'Performance Tips', links, '/docs/') == 1
    assert queue(ctx, 'a.test')[0] == mine[-1]
    assert unit_at(ctx, mine[-1]).hint['anchors'] == ['14.1. Using EXPLAIN']
    assert 'anchors' not in unit_at(ctx, mine[5]).hint
    now = {u.uri: u.priority for u in ctx.store.units(source='web')}
    assert sorted(now[u] for u in mine) == sorted(before[u] for u in mine)
    assert {u: now[u] for u in other} == {u: before[u] for u in other}


def promoted_place(ctx: Ctx, scope: str, parent: str, n_linked: int) -> int:
    pages = add_listed(ctx, 'a.test', scope, 60)
    hub = fetched(ctx, f'http://a.test{scope}{parent}.html')
    links = [
        frontier.Link(u, f'Topic {j}') for j, u in enumerate(reversed(pages[-n_linked:]))
    ]
    link_boost.boost_linked(ctx, hub, parent.title(), links, scope)
    return queue(ctx, 'a.test' + scope).index(pages[-1])


def test_link_boost_scales_with_the_linking_pages_relevance_and_fan_out(ctx: Ctx) -> None:
    relevant = promoted_place(ctx, '/g/', 'indexing-performance', 3)
    irrelevant = promoted_place(ctx, '/i/', 'licence', 3)
    see_also = promoted_place(ctx, '/s/', 'indexing-performance', 30)
    assert irrelevant == 59
    assert relevant < 3
    assert relevant < see_also < irrelevant


def test_link_boost_accumulates_across_pages_and_stops_at_the_cap(ctx: Ctx) -> None:
    pages = add_listed(ctx, 'a.test', '/docs/', 60)
    target = pages[-1]
    for name in ('indexing', 'performance', 'indexing-performance'):
        hub = fetched(ctx, f'http://a.test/docs/{name}.html')
        link_boost.boost_linked(
            ctx, hub, name, [frontier.Link(target, 'Details')], '/docs/'
        )
    boost = unit_at(ctx, target).hint['boost']
    assert boost <= link_boost.MAX_BOOST
    assert queue(ctx, 'a.test')[0] == target


def test_link_boost_keeps_the_first_anchors_only(ctx: Ctx) -> None:
    (target,) = add_listed(ctx, 'a.test', '/docs/', 1)
    for n in range(link_boost.MAX_ANCHORS + 2):
        hub = fetched(ctx, f'http://a.test/docs/hub{n}.html')
        link_boost.boost_linked(
            ctx, hub, '', [frontier.Link(target, f'name {n}')], '/docs/'
        )
    assert unit_at(ctx, target).hint['anchors'] == [
        f'name {n}' for n in range(link_boost.MAX_ANCHORS)
    ]


def test_rerank_gives_the_scorer_the_anchors_stored_on_pending_pages(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[frontier.Link] = []

    class Recorder:
        def score(
            self, _goal: str, _title: str, _heading: str, cands: list
        ) -> list[float]:
            seen.extend(cands)
            return [0.0] * len(cands)

    monkeypatch.setattr(sitemap_rank, 'make_scorer', lambda *_a, **_k: Recorder())
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text('/sitemap.xml', urlset('/d/a.html', '/d/b.html'), 'application/xml')
    seed(ctx, site.url + '/d/', '/d/')
    crawl(ctx, '--discover-only')
    explain = unit_at(ctx, site.url + '/d/a.html')
    ctx.store.set_hint(explain.id, {'sitemap': True, 'anchors': ['Using EXPLAIN']})
    crawl(ctx, '--discover-only', '--brain', 'laya')
    assert {link.url.rsplit('/', 1)[-1]: link.anchor for link in seen} == {
        'a.html': 'Using EXPLAIN',
        'b.html': '',
    }
