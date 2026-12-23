# ruff: noqa: PLR2004
import time

import pytest
from anything_to_skill.core.ssrf import SSRFError
from anything_to_skill.sources.web import fetch
from anything_to_skill.sources.web.throttle import RobotsCache

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import Site, fixture_text, make_net, run_async

no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def test_robots_rules_crawl_delay_and_sitemaps() -> None:
    robots = RobotsCache()
    robots.load('http://x', 200, fixture_text('robots.txt'))
    assert robots.allowed('http://x', 'http://x/docs/a.html')
    assert not robots.allowed('http://x', 'http://x/private/a.html')
    assert robots.crawl_delay('http://x') == 2.0
    assert robots.sitemaps('http://x') == ['{BASE}/sitemap_index.xml']


def test_robots_wildcards_and_longest_match() -> None:
    robots = RobotsCache()
    robots.load(
        'http://x',
        200,
        'User-agent: *\nDisallow: /*.pdf$\nDisallow: /*?session=\n'
        'Disallow: /private/\nAllow: /private/ok\n',
    )
    for url, allowed in (
        ('http://x/a.pdf', False),
        ('http://x/a.pdf?page=2', True),
        ('http://x/a?session=1', False),
        ('http://x/private/ok', True),
        ('http://x/private/no', False),
        ('http://x/docs', True),
    ):
        assert robots.allowed('http://x', url) is allowed, url


@pytest.mark.parametrize(
    ('status', 'allowed'),
    [
        (500, False),
        (503, False),
        (429, True),
        (401, True),
        (403, True),
        (404, True),
        (410, True),
    ],
)
def test_robots_status_policy(status: int, allowed: bool) -> None:
    robots = RobotsCache()
    robots.load('http://x', status, 'irrelevant')
    assert robots.allowed('http://x', 'http://x/a') is allowed


def test_robots_network_error_disallows_and_cache_expires_after_24h() -> None:
    now = [0.0]
    robots = RobotsCache(clock=lambda: now[0])
    robots.load('http://x', None)
    assert not robots.allowed('http://x', 'http://x/a')
    assert robots.fresh('http://x')
    now[0] = 86400 - 1
    assert robots.fresh('http://x')
    now[0] = 86400 + 1
    assert not robots.fresh('http://x')


def test_fetch_sends_negotiation_and_chrome_headers_only(site: Site) -> None:
    site.html('/a', '<p>hi</p>')
    site.html('/b', '<p>hi</p>')
    res = run_async(
        fetch.fetch(
            site.url + '/a',
            'W/"v1"',
            'Wed, 01 Jan 2025 00:00:00 GMT',
            referer=site.url + '/b',
            allow_private=True,
        )
    )
    headers = site.hits[0][1]
    assert res.status == 200
    assert headers['accept'] == 'text/markdown, text/html;q=0.8'
    assert headers['accept-language'].startswith('en')
    assert 'Chrome/' in headers['user-agent']
    assert 'sec-ch-ua' in headers
    assert headers['referer'] == site.url + '/b'
    assert headers['sec-fetch-site'] == 'same-origin'
    assert headers['if-none-match'] == 'W/"v1"'
    assert headers['if-modified-since'] == 'Wed, 01 Jan 2025 00:00:00 GMT'


def test_fetch_304_has_no_body_and_redirects_are_followed(site: Site) -> None:
    site.routes['/cached'] = (304, {'ETag': '"e1"'}, '')
    site.routes['/old'] = (301, {'Location': '/new'}, '')
    site.html('/new', '<p>fresh</p>')
    cached = run_async(
        fetch.fetch(site.url + '/cached', '"e1"', None, allow_private=True)
    )
    moved = run_async(fetch.fetch(site.url + '/old', None, None, allow_private=True))
    assert (cached.status, cached.body) == (304, '')
    assert moved.url == site.url + '/new'
    assert moved.history == [site.url + '/old']
    assert '<p>fresh</p>' in moved.body


def test_fetch_denies_private_hosts_without_allow_private(site: Site) -> None:
    site.html('/a', 'x')
    with pytest.raises(SSRFError):
        run_async(fetch.fetch(site.url + '/a', None, None))
    assert site.hits == []


def test_every_redirect_hop_is_vetted_before_it_is_requested(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.routes['/start'] = (302, {'Location': '/internal'}, '')
    site.html('/internal', 'secret')

    def deny_internal(url: str, **_kw: object) -> str:
        if '/internal' in url:
            raise SSRFError('private')
        return url

    monkeypatch.setattr(fetch, 'check_url', deny_internal)
    with pytest.raises(SSRFError):
        run_async(fetch.fetch(site.url + '/start', None, None))
    assert site.hit_paths() == ['/start']


@pytest.mark.parametrize('status', [429, 503])
def test_fetch_retries_throttled_responses_after_retry_after(
    site: Site, status: int
) -> None:
    site.routes['/a'] = [(status, {'Retry-After': '1'}, ''), (200, {}, 'ok')]
    events: list = []
    net = make_net(events=events)
    started = time.monotonic()
    res = run_async(net.get(site.url + '/a'))
    assert (res.status, res.body) == (200, 'ok')
    assert time.monotonic() - started >= 1.0
    assert [e[1] for e in events] == ['backoff']
    assert site.hit_paths().count('/a') == 2


def test_fetch_returns_the_throttled_response_when_retries_run_out(site: Site) -> None:
    site.routes['/a'] = (429, {}, '')
    res = run_async(make_net().get(site.url + '/a'))
    assert res.status == 429
    assert site.hit_paths().count('/a') == fetch.RETRIES


def test_fetch_wraps_network_errors() -> None:
    with pytest.raises(fetch.FetchError):
        run_async(fetch.fetch('http://127.0.0.1:1/', None, None, allow_private=True))


def test_net_honors_robots_including_after_redirects(site: Site) -> None:
    site.text('/robots.txt', 'User-agent: *\nDisallow: /private/\nCrawl-delay: 1\n')
    site.html('/private/x.html', 'x')
    site.routes['/go'] = (302, {'Location': '/private/x.html'}, '')
    net = make_net()
    with pytest.raises(fetch.RobotsDisallowedError):
        run_async(net.get(site.url + '/private/x.html'))
    with pytest.raises(fetch.RobotsDisallowedError):
        run_async(net.get(site.url + '/go'))
    assert '/private/x.html' not in site.hit_paths()
    assert net.throttle.host(site.url.split('//')[1]).crawl_delay == 1.0
