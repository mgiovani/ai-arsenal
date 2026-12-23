import argparse
import asyncio
import re
import shutil
import time
from http import HTTPStatus

from anything_to_skill.core.models import RunSummary, Unit
from anything_to_skill.core.ssrf import SSRFError
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import browser
from anything_to_skill.sources.web.boilerplate import strip_host_boilerplate
from anything_to_skill.sources.web.discover import discover
from anything_to_skill.sources.web.extract import (
    is_blocked,
    is_js_shell,
    to_markdown,
)
from anything_to_skill.sources.web.fetch import (
    FetchError,
    FetchResult,
    ResponseTooLargeError,
    RobotsDisallowedError,
    close_session,
)
from anything_to_skill.sources.web.frontier import (
    LinkScorer,
    extract_links,
    make_scorer,
)
from anything_to_skill.sources.web.link_boost import boost_linked, follow_links
from anything_to_skill.sources.web.outcomes import PageOutcomes
from anything_to_skill.sources.web.scope import crawl_scope
from anything_to_skill.sources.web.sitemap_rank import rerank_pending
from anything_to_skill.sources.web.throttle import (
    HostBlockedError,
)

MAX_IDLE_WAIT_S = 60.0
_H1 = re.compile(r'^#\s+(.+)$', re.M)


def add_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        '--brain',
        choices=['rules', 'laya'],
        default='rules',
        help='link scorer for the frontier; laya falls back to rules when unavailable',
    )
    parser.add_argument(
        '--discover-only',
        action='store_true',
        help='expand seeds into page units (for estimate) without fetching pages',
    )
    parser.add_argument('--workers', type=int, default=4, help='concurrent fetch tasks')
    parser.add_argument(
        '--min-delay',
        type=float,
        default=1.0,
        help='floor of the per-host delay in seconds (robots Crawl-delay wins when larger)',
    )
    parser.add_argument('--max-depth', type=int, default=4, help='BFS link depth limit')
    parser.add_argument(
        '--max-queue', type=int, default=5000, help='BFS pending-unit cap'
    )
    parser.add_argument(
        '--no-browser',
        action='store_true',
        help='never launch agent-browser; JS shells become needs_js',
    )


class _Crawl(PageOutcomes):
    def __init__(self, ctx: Ctx, args: argparse.Namespace) -> None:
        super().__init__(ctx, args)
        self.dropped = ctx.dropped_ids()
        self.dropped_web = sum(
            u.source == 'web' and u.id in self.dropped
            for u in self.store.units(status='done')
        )
        self.claimed = 0
        self.busy = 0
        self._scorers: dict[str, LinkScorer] = {}

    async def go(self) -> RunSummary:
        try:
            await self.expand_seeds()
            rerank_pending(self.ctx, self.args.brain)
            if not self.args.discover_only:
                if not self.args.no_browser and shutil.which(browser.BIN):
                    self.store.requeue('needs_js')
                await asyncio.gather(*(self.worker() for _ in range(self.args.workers)))
                strip_host_boilerplate(self.store)
        finally:
            await close_session()
        return self.summary

    async def expand_seeds(self) -> None:
        for seed in self.store.units(source='web', kind='seed', status='pending'):
            try:
                added = await discover(
                    self.ctx,
                    seed.uri,
                    seed.meta.get('scope'),
                    self.net,
                    self.args.brain,
                )
            except SSRFError as exc:
                self.finish_status(seed, 'skipped', f'ssrf: {exc}')
            except (FetchError, HostBlockedError) as exc:
                self.error(f'seed {seed.uri}: {exc}')
            else:
                self.ctx.log(f'seed {seed.uri}: {added} pages queued')

    def spent(self) -> int:
        return self.store.token_total(exclude=self.dropped)

    def stop(self) -> bool:
        limit = self.ctx.max_pages
        budget = self.ctx.token_budget
        return (limit is not None and self.claimed >= limit) or (
            budget is not None and self.spent() >= budget
        )

    def fits_budget(self) -> bool:
        # judge in-flight pages at largest size seen
        budget = self.ctx.token_budget
        if budget is None:
            return True
        done = self.store.counts().get('web', {}).get('done', 0) - self.dropped_web
        # no estimate yet: probe one page alone
        if not done:
            return not self.busy
        largest = self.store.token_max('web', self.dropped)
        return self.spent() + (self.busy + 1) * largest <= budget

    async def worker(self) -> None:
        while not self.stop():
            if not self.fits_budget():
                if not self.busy:
                    return
                await asyncio.sleep(0.1)
                continue
            claimed = self.store.claim('web')
            if not claimed:
                due = self.store.next_due('web')
                wait = None if due is None else due - time.time()
                if self.busy == 0 and (wait is None or wait > MAX_IDLE_WAIT_S):
                    return
                await asyncio.sleep(
                    0.1 if self.busy else min(max(wait or 0.0, 0.05), 1.0)
                )
                continue
            self.claimed += 1
            self.busy += 1
            try:
                await self.process(claimed[0])
            except Exception as exc:  # noqa: BLE001 - a poison page must not abort the crawl
                self.retry(claimed[0], f'{type(exc).__name__}: {exc}')
            finally:
                self.busy -= 1

    async def process(self, unit: Unit) -> None:
        referer = self.store.get(unit.parent).uri if unit.parent else None
        try:
            res = await self.net.get(unit.uri, unit.etag, unit.last_modified, referer)
        except SSRFError as exc:
            self.finish_status(unit, 'skipped', f'ssrf: {exc}')
        except RobotsDisallowedError:
            self.finish_status(unit, 'skipped', 'disallowed by robots.txt')
        except HostBlockedError:
            self.finish_status(unit, 'blocked', 'host circuit breaker open')
        except ResponseTooLargeError as exc:
            self.finish_status(unit, 'skipped', str(exc))
        except FetchError as exc:
            self.retry(unit, str(exc))
        else:
            await self.handle(unit, res)

    async def handle(self, unit: Unit, res: FetchResult) -> None:
        status = res.status
        if status == HTTPStatus.NOT_MODIFIED:
            self.store.not_modified(unit.id)
            self.summary.done += 1
        elif status in (404, 410):
            self.finish_status(unit, 'skipped', f'HTTP {status}')
        elif status == HTTPStatus.FORBIDDEN:
            await self.rendered(unit, res, f'HTTP {status}', 'blocked')
        elif status in (401, 451):
            self.finish_status(unit, 'blocked', f'HTTP {status}')
        elif status == HTTPStatus.OK:
            await self.content(unit, res)
        elif (
            status == HTTPStatus.TOO_MANY_REQUESTS
            or status >= HTTPStatus.INTERNAL_SERVER_ERROR
        ):
            self.retry(unit, f'HTTP {status}')
        else:
            self.finish_status(unit, 'skipped', f'HTTP {status}')

    async def content(self, unit: Unit, res: FetchResult) -> None:
        ctype = res.content_type.lower()
        if 'markdown' in ctype or ctype.startswith('text/plain'):
            m = _H1.search(res.body)
            self.finish(unit, res, res.body, m.group(1).strip() if m else None)
        elif 'html' in ctype or not ctype:
            if is_blocked(res.body):
                await self.rendered(unit, res, 'challenge page', 'blocked')
            elif is_js_shell(res.body):
                await self.rendered(unit, res, 'javascript shell', 'needs_js')
            else:
                md, title = to_markdown(res.body, res.url)
                if not md:
                    self.finish_status(unit, 'skipped', 'no extractable content')
                    return
                self.follow(unit, res, title)
                self.finish(unit, res, md, title)
        else:
            self.finish_status(unit, 'skipped', f'unsupported content-type {ctype}')

    def scorer(self, scope: str) -> LinkScorer:
        if scope not in self._scorers:
            self._scorers[scope] = make_scorer(
                self.ctx.goal, self.args.brain, scope, self.ctx.log
            )
        return self._scorers[scope]

    def follow(self, unit: Unit, res: FetchResult, title: str | None) -> None:
        found = crawl_scope(self.store, unit.uri)
        if found is None:
            return
        scope, mode = found
        links = extract_links(res.body, res.url)
        if mode == 'bfs':
            follow_links(
                self.ctx,
                unit.id,
                unit.depth,
                links,
                self.scorer(scope),
                scope,
                title or '',
                max_depth=self.args.max_depth,
                max_queue=self.args.max_queue,
            )
        else:
            boost_linked(self.ctx, unit, title or '', links, scope)


def run(ctx: Ctx, args: argparse.Namespace) -> RunSummary:
    return asyncio.run(_Crawl(ctx, args).go())
