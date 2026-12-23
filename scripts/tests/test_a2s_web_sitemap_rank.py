# ruff: noqa: PLR2004
import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import discover, scope as web_scope, sitemap_rank

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import (
    PLAIN_ROBOTS,
    BoostZzz,
    Site,
    crawl,
    make_net,
    run_async,
    seed,
    unit_at,
    urlset,
)

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def test_sitemap_seeds_share_the_crawl_by_rank_not_by_score(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    pg = [f'/pg/page{i}.html' for i in range(8)] + ['/pg/indexing.html']
    luke = [f'/luke/indexing-{i}.html' for i in range(8)]
    site.text('/sitemap.xml', urlset(*pg, *luke), 'application/xml')
    for base, scope in ((site.url + '/pg/', '/pg/'), (site.url + '/luke/', '/luke/')):
        seed(ctx, base, scope)
        run_async(discover.discover(ctx, base, scope, make_net()))
    queue = [
        u
        for u in sorted(ctx.store.units(source='web'), key=lambda u: -u.priority)
        if u.hint.get('sitemap')
    ]
    top = [u.uri.replace(site.url, '').split('/')[1] for u in queue[:8]]
    assert top.count('pg') == top.count('luke') == 4
    assert queue[0].uri.endswith('/pg/indexing.html') or queue[0].uri.endswith(
        '/luke/indexing-0.html'
    )
    assert (
        unit_at(ctx, site.url + '/pg/indexing.html').priority
        > unit_at(ctx, site.url + '/pg/page7.html').priority
    )


def test_sitemap_ranking_prefers_pages_near_the_seed_page(site: Site, ctx: Ctx) -> None:
    ctx.goal = 'unrelated words'
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/sitemap.xml',
        urlset('/d/zzz.html', '/d/app-pgdump.html', '/d/app-psql.html', '/d/yyy.html'),
        'application/xml',
    )
    seed(ctx, site.url + '/d/app-psql.html', '/d/')
    run_async(discover.discover(ctx, site.url + '/d/app-psql.html', '/d/', make_net()))
    by_priority = sorted(
        (u for u in ctx.store.units(source='web') if u.hint.get('sitemap')),
        key=lambda u: -u.priority,
    )
    assert by_priority[0].uri.endswith('/d/app-pgdump.html')


def test_sitemap_ranking_puts_rare_goal_terms_before_the_ubiquitous_one(
    site: Site, ctx: Ctx
) -> None:
    # Regression: ubiquitous 'sql' buried performance-tips.
    ctx.goal = 'best practices for psql, SQL, indexing and query performance'
    site.text('/robots.txt', PLAIN_ROBOTS)
    sql_pages = [f'/d/sql-{n}.html' for n in 'abcdefghijklmnopqrstuvwxyz']
    site.text(
        '/sitemap.xml',
        urlset(
            *sql_pages,
            '/d/psql-tricks.html',
            '/d/app-psql.html',
            '/d/performance-tips.html',
            '/d/indexes-types.html',
            '/d/zzz-other.html',
        ),
        'application/xml',
    )
    seed(ctx, site.url + '/d/app-psql.html', '/d/')
    run_async(discover.discover(ctx, site.url + '/d/app-psql.html', '/d/', make_net()))
    ranked = [
        u.uri.rsplit('/', 1)[-1]
        for u in sorted(ctx.store.units(source='web'), key=lambda u: -u.priority)
        if u.hint.get('sitemap')
    ]
    assert set(ranked[:3]) == {
        'performance-tips.html',
        'indexes-types.html',
        'psql-tricks.html',
    }
    assert ranked.index('zzz-other.html') > ranked.index('sql-z.html')


def test_crawl_brain_reranks_pending_sitemap_pages_ranked_by_rules(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression: Laya never ranked rules-discovered pending seeds.
    monkeypatch.setattr(sitemap_rank, 'make_scorer', lambda *_a, **_k: BoostZzz())
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/sitemap.xml',
        urlset('/d/indexing.html', '/d/o.html', '/d/zzz.html'),
        'application/xml',
    )
    seed(ctx, site.url + '/d/', '/d/')
    crawl(ctx, '--discover-only')
    assert ctx.store.get_meta('web.ranked_by') == {site.url + '/d/': 'rules'}
    assert ctx.store.get_meta('web.sitemap_rank') is None
    assert (
        unit_at(ctx, site.url + '/d/o.html').priority
        > unit_at(ctx, site.url + '/d/zzz.html').priority
    )
    crawl(ctx, '--discover-only', '--brain', 'laya')
    assert ctx.store.get_meta('web.ranked_by') == {site.url + '/d/': 'laya'}
    assert site.url + '/d/' in ctx.store.get_meta('web.sitemap_rank')
    assert (
        unit_at(ctx, site.url + '/d/zzz.html').priority
        > unit_at(ctx, site.url + '/d/o.html').priority
    )


def test_sitemap_drops_other_locales_by_path_and_hreflang(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    alt = (
        '<xhtml:link rel="alternate" hreflang="fr" href="{BASE}/docs/fr-only.html"/>'
        '<xhtml:link rel="alternate" hreflang="x-default" href="{BASE}/docs/a.html"/>'
    )
    xml = urlset('/docs/a.html', '/docs/b.html', '/docs/fr-only.html', '/de/docs/a.html')
    xml = xml.replace(
        '<url><loc>{BASE}/docs/a.html</loc>', f'<url><loc>{{BASE}}/docs/a.html</loc>{alt}'
    )
    site.text('/sitemap.xml', xml, 'application/xml')
    seed(ctx, site.url + '/docs/a.html', '/')
    added = run_async(discover.discover(ctx, site.url + '/docs/a.html', '/', make_net()))
    uris = {u.uri.replace(site.url, '') for u in ctx.store.units(source='web')}
    assert uris == {'/docs/a.html', '/docs/b.html'}
    assert added == 1
    assert ctx.store.get_meta('web.locale_skipped') == {site.url + '/docs/a.html': 2}


def test_locale_detection() -> None:
    assert web_scope.locale_of('https://x.test/de/sql/a') == 'de'
    assert web_scope.locale_of('https://x.test/docs/pt-BR/a') == 'pt-br'
    assert web_scope.locale_of('https://x.test/docs/go/a') is None
    assert web_scope.locale_of('https://x.test/sql/anatomy') is None
    assert web_scope.same_locale('https://x.test/en/a', 'https://x.test/a')
    assert not web_scope.same_locale('https://x.test/ja/a', 'https://x.test/a')
    assert web_scope.same_locale('https://x.test/ja/b', 'https://x.test/ja/a')
