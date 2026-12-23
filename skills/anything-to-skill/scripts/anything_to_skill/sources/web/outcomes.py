import argparse
import asyncio
from urllib.parse import urlsplit

from anything_to_skill.core.models import RunSummary, Unit
from anything_to_skill.core.ssrf import SSRFError
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import browser
from anything_to_skill.sources.web.fetch import (
    FetchResult,
    Net,
)
from anything_to_skill.sources.web.throttle import (
    HostBlockedError,
    HostThrottle,
    RobotsCache,
)


class PageOutcomes:
    def __init__(self, ctx: Ctx, args: argparse.Namespace) -> None:
        self.ctx = ctx
        self.args = args
        self.store = ctx.store
        self.summary = RunSummary()
        throttle = HostThrottle(self.store.log_throttle, floor=args.min_delay)
        self.net = Net(throttle, RobotsCache(), ctx.allow_private)
        self.browser_lock = asyncio.Lock()

    def error(self, message: str) -> None:
        self.ctx.log(message)
        self.summary.note(message)

    def finish_status(self, unit: Unit, status: str, reason: str) -> None:
        self.store.mark(unit.id, status, reason)
        if hasattr(self.summary, status):
            setattr(self.summary, status, getattr(self.summary, status) + 1)

    def retry(self, unit: Unit, reason: str) -> None:
        if self.store.fail(unit.id, reason) == 'failed':
            self.summary.failed += 1
            self.error(f'{unit.uri}: {reason}')

    async def rendered(
        self, unit: Unit, res: FetchResult, reason: str, unavailable: str
    ) -> None:
        # never solve CAPTCHAs, logins or paywalls
        host = urlsplit(res.url).netloc
        # callers never send 401/451 here
        state = self.net.throttle.host(host)
        if self.args.no_browser or state.tripped or state.dead:
            return self.finish_status(unit, unavailable, reason)
        async with self.browser_lock:
            try:
                await self.net.throttle.acquire(host)
            except HostBlockedError:  # host went dead while waiting on lock
                return self.finish_status(unit, unavailable, reason)
            rendered = None
            try:
                rendered = await asyncio.to_thread(browser.render, res.url)
            except browser.BrowserBlockedError:
                return self.finish_status(
                    unit, 'blocked', f'{reason}; blocked in browser'
                )
            finally:
                self.net.throttle.release(host, 200 if rendered else 0)
        if rendered is None or not await self.browsable(rendered[1]):
            return self.finish_status(unit, unavailable, reason)
        self.finish(unit, res, rendered[0], None)
        return None

    async def browsable(self, final_url: str) -> bool:
        # browser's final URL passes same SSRF/robots gates
        try:
            await self.net.check(final_url)
        except SSRFError:
            return False
        origin = f'{urlsplit(final_url).scheme}://{urlsplit(final_url).netloc}'
        return self.net.robots.allowed(origin, final_url)

    def finish(
        self, unit: Unit, res: FetchResult, markdown: str, title: str | None
    ) -> None:
        self.store.finish(
            unit.id,
            markdown,
            title=title,
            hint={'final_url': res.url} if res.url != unit.uri else None,
            meta={'content_type': res.content_type.split(';')[0].strip()},
            etag=res.etag,
            last_modified=res.last_modified,
        )
        self.summary.done += 1
