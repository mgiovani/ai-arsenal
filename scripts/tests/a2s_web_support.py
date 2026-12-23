# ruff: noqa: PLR2004
import argparse
import asyncio
import threading
from collections.abc import Coroutine, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import pytest
from anything_to_skill.core.models import RunSummary, Unit
from anything_to_skill.core.workspace import Ctx, Workspace
from anything_to_skill.sources.web import (
    browser,
    fetch,
    run as web_run,
)
from anything_to_skill.sources.web.throttle import (
    HostThrottle,
    RobotsCache,
)

FIXTURES = Path(__file__).parent / 'fixtures' / 'anything_to_skill' / 'web'


FIVE = 5


PLAIN_ROBOTS = 'User-agent: *\nAllow: /\n'


Response = tuple[int, dict[str, str], str]


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding='utf-8')


def para(topic: str) -> str:
    return (
        f'<p>{topic} matters when a table grows large. The planner weighs {topic} vs '
        f'sequential scans, statistics, and available memory before choosing a plan for '
        f'the query. Measure {topic} with EXPLAIN ANALYZE rather than guessing.</p>'
    )


def page(title: str, body: str = '', links: tuple[str, ...] = (), nav: str = '') -> str:
    anchors = ''.join(
        f'<li><a href="{href}">{href.strip("/")}</a></li>' for href in links
    )
    return (
        f'<html><head><title>{title}</title></head><body><nav>{nav}</nav>'
        f'<main><h1>{title}</h1>{para(title)}{body}<ul>{anchors}</ul></main>'
        f'<footer>copyright</footer></body></html>'
    )


class Site:
    # Route lists: consumed in order, last repeats.

    def __init__(self) -> None:
        self.routes: dict[str, Any] = {}
        self.hits: list[tuple[str, dict[str, str]]] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_GET(self) -> None:
                path = self.path.split('?')[0]
                headers = {k.lower(): v for k, v in self.headers.items()}
                site.hits.append((path, headers))
                status, out_headers, body = site.respond(path, headers)
                data = body.replace('{BASE}', site.url).encode()
                self.send_response(status)
                for key, value in out_headers.items():
                    self.send_header(key, value)
                self.send_header(
                    'Content-Length', str(len(data)) if status != 304 else '0'
                )
                self.end_headers()
                if status != 304:
                    self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def respond(self, path: str, headers: dict[str, str]) -> Response:
        route = self.routes.get(path)
        if callable(route):
            return cast('Response', route(headers))
        if isinstance(route, list):
            return route.pop(0) if len(route) > 1 else route[0]
        return route or (404, {}, 'not found')

    def html(self, path: str, body: str) -> None:
        self.routes[path] = (200, {'Content-Type': 'text/html; charset=utf-8'}, body)

    def text(self, path: str, body: str, ctype: str = 'text/plain') -> None:
        self.routes[path] = (200, {'Content-Type': ctype}, body)

    def hit_paths(self) -> list[str]:
        return [p for p, _ in self.hits]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def site() -> Iterator[Site]:
    s = Site()
    yield s
    s.close()


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser.shutil, 'which', lambda _name: None)


def run_async[T](coro: Coroutine[Any, Any, T]) -> T:
    async def wrapped() -> T:
        try:
            return await coro
        finally:
            await fetch.close_session()

    return asyncio.run(wrapped())


def make_net(*, allow_private: bool = True, events: list | None = None) -> fetch.Net:
    log = (lambda *a, **_k: events.append(a)) if events is not None else None
    return fetch.Net(HostThrottle(log, floor=0.0), RobotsCache(), allow_private)


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[Ctx]:
    ws = Workspace.create('t', base=tmp_path)
    with ws.open_store() as store:
        store.set_meta('goal', 'indexing performance')
        yield Ctx.open(ws, store, allow_private=True)


def args_for(*extra: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    web_run.add_args(parser)
    return parser.parse_args(['--min-delay', '0', '--workers', '2', *extra])


def seed(ctx: Ctx, uri: str, scope: str | None = None) -> None:
    ctx.store.add_unit(
        'web', uri, kind='seed', priority=100.0, meta={'scope': scope} if scope else {}
    )


def crawl(ctx: Ctx, *extra: str) -> RunSummary:
    return web_run.run(ctx, args_for(*extra))


def unit_at(ctx: Ctx, uri: str) -> Unit:
    unit = ctx.store.get_by_uri(uri)
    assert unit is not None, uri
    return unit


def urlset(*locs: str, extra: str = '') -> str:
    body = ''.join(f'<url><loc>{{BASE}}{loc}</loc>{extra}</url>' for loc in locs)
    return (
        '<?xml version="1.0"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        f'xmlns:xhtml="http://www.w3.org/1999/xhtml">{body}</urlset>'
    )


class BoostZzz:
    def score(self, _goal: str, _title: str, _heading: str, cands: list) -> list[float]:
        return [1.0 if 'zzz' in c.url else 0.0 for c in cands]


def by_priority(ctx: Ctx, site: Site) -> list[str]:
    return [
        u.uri.replace(site.url + '/d/', '').removesuffix('.html')
        for u in sorted(ctx.store.units(source='web'), key=lambda u: -u.priority)
        if u.hint.get('sitemap')
    ]


def queue(ctx: Ctx, host: str) -> list[str]:
    pending = ctx.store.units(source='web', status='pending')
    ranked = sorted(
        (u for u in pending if host in u.uri), key=lambda u: (-u.priority, u.id)
    )
    return [u.uri for u in ranked]
