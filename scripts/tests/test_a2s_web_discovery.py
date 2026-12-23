# ruff: noqa: PLR2004
import pytest
from anything_to_skill.core.ssrf import SSRFError
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import discover, scope as web_scope

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import (
    FIVE,
    PLAIN_ROBOTS,
    Site,
    fixture_text,
    make_net,
    run_async,
    seed,
    unit_at,
    urlset,
)

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


SITEMAP_ROBOTS = PLAIN_ROBOTS + 'Sitemap: {BASE}/sitemap_index.xml\n'


def test_normalize_scope_and_in_scope() -> None:
    assert (
        web_scope.normalize_scope('http://h/docs/current/app.html', None)
        == '/docs/current/'
    )
    assert web_scope.normalize_scope('http://h/', None) == '/'
    assert web_scope.normalize_scope('http://h/docs', 'guide') == '/guide'
    assert web_scope.normalize_scope('http://h/x', 'http://h/docs/') == '/docs/'
    assert web_scope.in_scope('http://H/docs/a.html', 'h', '/docs/')
    assert not web_scope.in_scope('http://h/blog/a.html', 'h', '/docs/')
    assert not web_scope.in_scope('http://other/docs/a.html', 'h', '/docs/')
    assert not web_scope.in_scope('http://h/docs/a.png', 'h', '/docs/')


def test_parse_sitemap_index_urlset_and_hostile_xml() -> None:
    pages, children = discover.parse_sitemap(fixture_text('sitemap_index.xml'))
    assert pages == []
    assert children == ['{BASE}/sitemap_docs.xml', '{BASE}/sitemap_more.xml']
    pages, children = discover.parse_sitemap(fixture_text('sitemap_docs.xml'))
    assert len(pages) == FIVE
    assert children == []
    bomb = (
        '<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa">]>'
        '<urlset><url><loc>&a;</loc></url></urlset>'
    )
    assert discover.parse_sitemap(bomb) == ([], [])
    assert discover.parse_sitemap('not xml') == ([], [])


def test_llms_txt_discovery_scope_priority_and_seed_retyped(site: Site, ctx: Ctx) -> None:
    site.text('/llms.txt', fixture_text('llms.txt'))
    seed(ctx, site.url + '/docs/')
    added = run_async(discover.discover(ctx, site.url + '/docs/', None, make_net()))
    units = {u.uri.replace(site.url, ''): u for u in ctx.store.units(source='web')}
    assert added == 2
    assert set(units) == {'/docs/', '/docs/start.html', '/docs/indexing.md'}
    assert units['/docs/start.html'].hint == {'llms': True, 'group': 'Guides'}
    assert units['/docs/start.html'].priority > units['/docs/indexing.md'].priority >= 50
    assert units['/docs/'].kind == 'page'
    assert units['/docs/'].status == 'pending'
    assert ctx.store.get_meta('web.scopes') == [[site.url, '/docs/', 'llms']]


def test_seeds_on_one_origin_fetch_origin_lists_once(site: Site, ctx: Ctx) -> None:
    site.text('/sitemap.xml', urlset('/d/a.html', '/e/b.html'), 'application/xml')
    net = make_net()
    for path in ('/d/a.html', '/e/b.html', '/d/c.html'):
        seed(ctx, site.url + path)
        run_async(discover.discover(ctx, site.url + path, None, net))
    assert site.hit_paths().count('/sitemap.xml') == 1
    assert site.hit_paths().count('/llms.txt') == 1
    assert {u.kind for u in ctx.store.units(source='web')} == {'page'}


def test_llms_txt_falls_back_to_well_known_and_ignores_html_soft_404(
    site: Site, ctx: Ctx
) -> None:
    site.html('/llms.txt', '<html>spa index</html>')
    site.text('/.well-known/llms.txt', fixture_text('llms.txt'))
    seed(ctx, site.url + '/docs/')
    added = run_async(discover.discover(ctx, site.url + '/docs/', '/docs/', make_net()))
    assert added == 2
    assert '/.well-known/llms.txt' in site.hit_paths()


def test_sitemap_index_via_robots_scope_filtered(site: Site, ctx: Ctx) -> None:
    sitemap_site(site)
    seed(ctx, site.url + '/docs/start.html')
    added = run_async(
        discover.discover(ctx, site.url + '/docs/start.html', '/docs/', make_net())
    )
    uris = {u.uri.replace(site.url, '') for u in ctx.store.units(source='web')}
    assert uris == {
        '/docs/start.html',
        '/docs/indexing.html',
        '/docs/tuning.html',
        '/docs/backup.html',
    }
    assert added == 3
    assert all(
        u.hint.get('sitemap')
        for u in ctx.store.units(source='web')
        if u.kind == 'page' and u.uri.endswith('tuning.html')
    )
    assert ctx.store.get_meta('web.scopes')[0][2] == 'sitemap'
    assert unit_at(ctx, site.url + '/docs/start.html').kind == 'page'


def test_default_sitemap_xml_used_when_robots_lists_none(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text('/sitemap.xml', fixture_text('sitemap_docs.xml'), 'application/xml')
    seed(ctx, site.url + '/')
    added = run_async(discover.discover(ctx, site.url + '/', None, make_net()))
    assert added >= 4


def test_bfs_fallback_when_nothing_is_published(site: Site, ctx: Ctx) -> None:
    seed(ctx, site.url + '/docs/')
    added = run_async(discover.discover(ctx, site.url + '/docs/', None, make_net()))
    assert added == 0
    assert ctx.store.get_meta('web.scopes') == [[site.url, '/docs/', 'bfs']]
    unit = unit_at(ctx, site.url + '/docs/')
    assert (unit.kind, unit.status) == ('page', 'pending')


def test_discover_rejects_private_seed(ctx: Ctx) -> None:
    seed(ctx, 'http://127.0.0.1:9/docs/')
    with pytest.raises(SSRFError):
        run_async(
            discover.discover(
                ctx, 'http://127.0.0.1:9/docs/', None, make_net(allow_private=False)
            )
        )


def sitemap_site(site: Site) -> None:
    site.text('/robots.txt', SITEMAP_ROBOTS)
    for name in ('sitemap_index.xml', 'sitemap_docs.xml', 'sitemap_more.xml'):
        site.text('/' + name, fixture_text(name), 'application/xml')


def test_discovery_drops_malformed_urls_instead_of_crashing(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/llms.txt',
        '# D\n\n- [bad](http://[oops/x)\n- [ok]({BASE}/docs/ok.html)\n',
    )
    seed(ctx, site.url + '/docs/')
    added = run_async(discover.discover(ctx, site.url + '/docs/', None, make_net()))
    assert added == 1
    assert not web_scope.in_scope('http://[oops/x', '127.0.0.1', '/')
    assert web_scope.normalize('http://[oops/x') == ''
