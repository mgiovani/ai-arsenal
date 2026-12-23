# ruff: noqa: PLR2004
import json

import pytest
from anything_to_skill import cli
from anything_to_skill.core import store as store_module
from anything_to_skill.core.store import Store
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import fetch, run as web_run

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import (
    PLAIN_ROBOTS,
    Response,
    Site,
    crawl,
    fixture_text,
    page,
    para,
    seed,
    unit_at,
)

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def statuses(store: Store) -> dict[str, str]:
    return {u.uri.split('/', 3)[-1]: u.status for u in store.units(source='web')}


def docs_site(site: Site) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text('/llms.txt', fixture_text('llms.txt'))
    site.html('/docs/', page('Docs home', links=('/docs/start.html',)))
    site.html('/docs/start.html', page('Getting started', para('Bootstrapping')))
    site.routes['/docs/indexing.md'] = (
        200,
        {'Content-Type': 'text/markdown; charset=utf-8'},
        '# Indexing guide\n\nUse `CREATE INDEX` on selective columns.\n',
    )


def test_llms_site_end_to_end_with_markdown_negotiation(site: Site, ctx: Ctx) -> None:
    docs_site(site)
    seed(ctx, site.url + '/docs/')
    summary = crawl(ctx)
    assert (summary.done, summary.failed, summary.blocked) == (3, 0, 0)
    by_path = {u.uri.replace(site.url, ''): u for u in ctx.store.units(source='web')}
    assert {u.status for u in by_path.values()} == {'done'}
    md = ctx.store.read_markdown(by_path['/docs/indexing.md'].id)
    assert md.startswith('# Indexing guide')
    assert by_path['/docs/indexing.md'].title == 'Indexing guide'
    assert by_path['/docs/indexing.md'].meta['content_type'] == 'text/markdown'
    start = by_path['/docs/start.html']
    assert start.title == 'Getting started'
    assert 'Bootstrapping' in ctx.store.read_markdown(start.id)
    assert start.tokens > 0
    assert '/blog/post.html' not in by_path


def test_other_4xx_and_empty_pages_are_skipped_with_a_reason(
    site: Site, ctx: Ctx
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/docs/', page('Docs home', links=('/docs/teapot', '/docs/empty')))
    site.routes['/docs/teapot'] = (418, {}, 'short and stout')
    site.html('/docs/empty', '<html><body><main></main></body></html>')
    seed(ctx, site.url + '/docs/')
    summary = crawl(ctx)
    assert summary.skipped == 2
    reasons = {u.uri.rsplit('/', 1)[-1]: u.error for u in ctx.store.units(source='web')}
    assert reasons['teapot'] == 'HTTP 418'
    assert reasons['empty'] == 'no extractable content'


def test_a_page_that_keeps_failing_ends_as_failed(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store_module, 'BACKOFF_BASE_S', 0)
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/docs/', page('Docs home', links=('/docs/flaky',)))
    site.routes['/docs/flaky'] = (503, {}, 'down')
    seed(ctx, site.url + '/docs/')
    summary = crawl(ctx)
    assert summary.failed == 1
    flaky = unit_at(ctx, site.url + '/docs/flaky')
    assert (flaky.status, flaky.attempts) == ('failed', store_module.MAX_ATTEMPTS)
    assert any('HTTP 503' in e for e in summary.errors)


def test_malformed_href_does_not_abort_the_crawl(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/docs/', page('Docs home', links=('//[oops', '/docs/start.html')))
    site.html('/docs/start.html', page('Getting started'))
    seed(ctx, site.url + '/docs/')
    assert crawl(ctx).done == 2


def test_unexpected_error_on_a_page_is_recorded_not_fatal(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs_site(site)

    async def boom(*_args: object) -> None:
        raise ValueError('boom')

    monkeypatch.setattr(web_run._Crawl, 'content', boom)  # noqa: SLF001
    monkeypatch.setattr(web_run, 'MAX_IDLE_WAIT_S', 0.0)
    seed(ctx, site.url + '/docs/')
    crawl(ctx)
    failing = unit_at(ctx, site.url + '/docs/')
    assert failing.status != 'running'
    assert failing.error is not None
    assert 'ValueError: boom' in failing.error


def test_throttled_page_is_retried_and_events_reach_status_json(
    site: Site, ctx: Ctx, capsys: pytest.CaptureFixture[str]
) -> None:
    docs_site(site)
    site.routes['/docs/start.html'] = [
        (429, {'Retry-After': '1'}, ''),
        (
            200,
            {'Content-Type': 'text/html'},
            page('Getting started', para('Bootstrapping')),
        ),
    ]
    seed(ctx, site.url + '/docs/')
    summary = crawl(ctx)
    assert summary.done == 3
    assert (
        cli.main(['status', '--json', '--slug', 't', '--base', str(ctx.ws.dir.parent)])
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    host = site.url.split('//')[1]
    assert report['throttle']['per_host'][host]['backoff'] == 1
    assert report['throttle']['events'][0]['status'] == 429


def test_robots_disallow_marks_units_skipped_without_fetching(
    site: Site, ctx: Ctx
) -> None:
    site.text('/robots.txt', 'User-agent: *\nDisallow: /private/\n')
    site.text(
        '/llms.txt',
        '# Docs\n\n- [Secret]({BASE}/private/x.html)\n- [Ok]({BASE}/ok.html)\n',
    )
    site.html('/private/x.html', page('Secret', para('Secrets')))
    site.html('/ok.html', page('Fine', para('Fine things')))
    site.html('/', page('Home'))
    seed(ctx, site.url + '/')
    summary = crawl(ctx)
    private = unit_at(ctx, site.url + '/private/x.html')
    assert private.status == 'skipped'
    assert 'robots' in (private.error or '')
    assert '/private/x.html' not in site.hit_paths()
    assert summary.skipped == 1
    assert unit_at(ctx, site.url + '/ok.html').status == 'done'


def test_ssrf_denied_seed_is_skipped_and_nothing_is_requested(
    site: Site, ctx: Ctx
) -> None:
    ctx.allow_private = False
    seed(ctx, site.url + '/docs/')
    summary = crawl(ctx)
    unit = unit_at(ctx, site.url + '/docs/')
    assert (unit.status, summary.skipped) == ('skipped', 1)
    assert 'ssrf' in (unit.error or '')
    assert site.hits == []


def test_oversized_response_is_skipped(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/big', 'x' * 5000)
    monkeypatch.setattr(fetch, 'MAX_PAGE_BYTES', 1000)
    seed(ctx, site.url + '/big')
    assert crawl(ctx).skipped == 1
    assert 'over 1000 bytes' in (unit_at(ctx, site.url + '/big').error or '')


def test_bfs_crawl_stays_in_scope_and_fetches_best_first(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html(
        '/docs/',
        page(
            'Home',
            links=(
                '/docs/misc.html',
                '/docs/indexing-performance.html',
                '/blog/x.html',
                '/docs/logo.png',
            ),
        ),
    )
    site.html(
        '/docs/misc.html', page('Misc', para('Miscellany'), links=('/docs/deep.html',))
    )
    site.html(
        '/docs/indexing-performance.html', page('Indexing performance', para('Indexing'))
    )
    site.html('/docs/deep.html', page('Deep', para('Depth')))
    site.html('/blog/x.html', page('Blog', para('Blogging')))
    seed(ctx, site.url + '/docs/')
    ctx.max_pages = 2
    crawl(ctx)
    done = {p for p in statuses(ctx.store).items() if p[1] == 'done'}
    assert ('docs/', 'done') in done
    assert ('docs/indexing-performance.html', 'done') in done
    assert ('docs/misc.html', 'pending') in set(statuses(ctx.store).items())
    assert 'blog/x.html' not in statuses(ctx.store)
    assert 'docs/logo.png' not in statuses(ctx.store)
    ctx.max_pages = None
    crawl(ctx)
    final = statuses(ctx.store)
    assert final['docs/deep.html'] == 'done'
    assert set(final.values()) == {'done'}


def test_bfs_depth_limit(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/docs/', page('Home', links=('/docs/a.html',)))
    site.html('/docs/a.html', page('A', para('Alpha'), links=('/docs/b.html',)))
    site.html('/docs/b.html', page('B', para('Beta')))
    seed(ctx, site.url + '/docs/')
    crawl(ctx, '--max-depth', '1')
    assert 'docs/b.html' not in statuses(ctx.store)


def test_conditional_get_keeps_markdown_on_304(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    body = page('Stable', para('Stability'))

    def stable(headers: dict[str, str]) -> Response:
        if headers.get('if-none-match') == '"v1"':
            return 304, {'ETag': '"v1"'}, ''
        return 200, {'Content-Type': 'text/html', 'ETag': '"v1"'}, body

    site.routes['/docs/'] = stable
    seed(ctx, site.url + '/docs/')
    crawl(ctx)
    unit = unit_at(ctx, site.url + '/docs/')
    before = ctx.store.read_markdown(unit.id)
    assert unit.etag == '"v1"'
    assert ctx.store.requeue('done') == 1
    summary = crawl(ctx)
    again = unit_at(ctx, site.url + '/docs/')
    assert (summary.done, again.status) == (1, 'done')
    assert ctx.store.read_markdown(again.id) == before
    assert site.hits[-1][1]['if-none-match'] == '"v1"'


def test_discover_only_queues_pages_without_fetching_them(site: Site, ctx: Ctx) -> None:
    docs_site(site)
    seed(ctx, site.url + '/docs/')
    summary = crawl(ctx, '--discover-only')
    assert summary.done == 0
    pending = {
        u.uri.replace(site.url, '')
        for u in ctx.store.units(source='web', status='pending')
    }
    assert pending == {'/docs/', '/docs/start.html', '/docs/indexing.md'}
    assert all(not p.startswith('/docs/') for p in site.hit_paths() if p != '/docs/')


def test_unsupported_and_missing_pages_are_skipped(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text('/llms.txt', '# D\n\n- [pdf]({BASE}/a.html)\n- [gone]({BASE}/gone.html)\n')
    site.routes['/a.html'] = (200, {'Content-Type': 'application/pdf'}, '%PDF')
    site.html('/', page('Home'))
    seed(ctx, site.url + '/')
    summary = crawl(ctx)
    assert summary.skipped == 2
    assert (unit_at(ctx, site.url + '/a.html').error or '').startswith('unsupported')
    assert unit_at(ctx, site.url + '/gone.html').error == 'HTTP 404'


def test_server_errors_back_off_and_stay_pending_for_a_later_run(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_run, 'MAX_IDLE_WAIT_S', 0.0)
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.routes['/docs/'] = (500, {}, 'boom')
    seed(ctx, site.url + '/docs/')
    summary = crawl(ctx)
    unit = unit_at(ctx, site.url + '/docs/')
    assert unit.status == 'pending'
    assert unit.attempts == 1
    assert unit.error == 'HTTP 500'
    assert summary.done == 0
