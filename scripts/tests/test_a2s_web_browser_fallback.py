# ruff: noqa: PLR2004
import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import browser

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import (
    PLAIN_ROBOTS,
    Site,
    crawl,
    fixture_text,
    page,
    seed,
    unit_at,
)

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def test_js_shell_without_browser_becomes_needs_js(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/app', fixture_text('js_shell.html'))
    seed(ctx, site.url + '/app')
    summary = crawl(ctx)
    assert (summary.needs_js, summary.done) == (1, 0)
    assert unit_at(ctx, site.url + '/app').status == 'needs_js'


def test_js_shell_uses_the_browser_when_available(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/app', fixture_text('js_shell.html'))
    seen: list[str] = []
    monkeypatch.setattr(
        browser,
        'render',
        lambda url: seen.append(url) or ('# Rendered\n\n' + 'body ' * 60, url),
    )
    seed(ctx, site.url + '/app')
    summary = crawl(ctx)
    assert summary.done == 1
    assert seen == [site.url + '/app']
    assert ctx.store.read_markdown(unit_at(ctx, site.url + '/app').id).startswith(
        '# Rendered'
    )


def test_403_and_challenge_pages_try_the_browser_but_login_walls_do_not(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/llms.txt',
        '# D\n\n- [a]({BASE}/a.html)\n- [b]({BASE}/b.html)\n- [c]({BASE}/c.html)\n',
    )
    site.html('/a.html', fixture_text('blocked.html'))
    site.routes['/b.html'] = (403, {}, 'forbidden')
    site.routes['/c.html'] = (401, {}, 'login required')
    site.html('/', page('Home'))
    calls: list[str] = []
    monkeypatch.setattr(browser, 'render', lambda url: calls.append(url))
    seed(ctx, site.url + '/')
    summary = crawl(ctx)
    assert summary.blocked == 3
    assert {
        u.status for u in ctx.store.units(source='web') if u.uri.endswith('.html')
    } == {'blocked'}
    assert sorted(calls) == [site.url + '/a.html', site.url + '/b.html']


def test_403_that_renders_in_the_browser_is_kept(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.routes['/walled'] = (403, {}, 'forbidden')
    monkeypatch.setattr(browser, 'render', lambda url: ('# Real\n\n' + 'body ' * 60, url))
    seed(ctx, site.url + '/walled')
    assert crawl(ctx).done == 1
    assert unit_at(ctx, site.url + '/walled').status == 'done'


def test_no_browser_keeps_a_403_blocked(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.routes['/walled'] = (403, {}, 'forbidden')
    calls: list[str] = []
    monkeypatch.setattr(browser, 'render', lambda url: calls.append(url))
    seed(ctx, site.url + '/walled')
    assert crawl(ctx, '--no-browser').blocked == 1
    assert calls == []


def test_challenge_in_the_browser_is_blocked(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/app', fixture_text('js_shell.html'))

    def refuse(_url: str) -> None:
        raise browser.BrowserBlockedError

    monkeypatch.setattr(browser, 'render', refuse)
    seed(ctx, site.url + '/app')
    assert crawl(ctx).blocked == 1
    assert unit_at(ctx, site.url + '/app').status == 'blocked'


def test_browser_result_that_ended_off_limits_is_dropped(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', 'User-agent: *\nDisallow: /private/\n')
    site.html('/app', fixture_text('js_shell.html'))
    monkeypatch.setattr(
        browser, 'render', lambda _u: ('x' * 300, site.url + '/private/page')
    )
    seed(ctx, site.url + '/app')
    assert crawl(ctx).needs_js == 1
    assert unit_at(ctx, site.url + '/app').status == 'needs_js'


def test_needs_js_units_are_retried_once_a_browser_exists(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/app', fixture_text('js_shell.html'))
    seed(ctx, site.url + '/app')
    assert crawl(ctx).needs_js == 1
    monkeypatch.setattr(browser.shutil, 'which', lambda _n: '/bin/agent-browser')
    monkeypatch.setattr(browser, 'render', lambda u: ('# R\n\n' + 'body ' * 60, u))
    assert crawl(ctx).done == 1
    assert unit_at(ctx, site.url + '/app').status == 'done'
