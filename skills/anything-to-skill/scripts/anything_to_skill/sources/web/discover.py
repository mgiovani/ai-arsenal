import re
from http import HTTPStatus
from urllib.parse import urlsplit

from defusedxml import ElementTree as SafeET

from anything_to_skill.core.ssrf import SSRFError
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web.fetch import (
    MAX_LIST_BYTES,
    FetchError,
    Net,
    RobotsDisallowedError,
)
from anything_to_skill.sources.web.frontier import (
    Link,
)
from anything_to_skill.sources.web.scope import (
    _language,
    _record_scope,
    in_scope,
    locale_of,
    normalize,
    normalize_scope,
    same_locale,
)
from anything_to_skill.sources.web.sitemap_rank import (
    MAX_URLS,
    _rank_priorities,
    _rank_sitemap,
)
from anything_to_skill.sources.web.throttle import HostBlockedError

NAME = 'web'
LLMS_PATHS = ('/llms.txt', '/.well-known/llms.txt')
LLMS_PRIORITY = 50.0
MAX_SITEMAPS = 50
LOCALE_SKIPPED_KEY = 'web.locale_skipped'
_MD_LINK = re.compile(r'\[[^\]]*\]\(\s*<?([^)\s>]+)>?[^)]*\)')
_GROUP = re.compile(r'^#{1,6}\s+(.+?)\s*$')
_SOFT = (FetchError, RobotsDisallowedError, SSRFError, HostBlockedError)


def parse_alternate_langs(xml: str) -> dict[str, str]:
    try:
        root = SafeET.fromstring(xml)
    except (SafeET.ParseError, ValueError):
        return {}
    return {
        el.get('href', '').strip(): el.get('hreflang', '').lower()
        for el in root.iter()
        if el.tag.rsplit('}', 1)[-1] == 'link'
        and el.get('href')
        and el.get('hreflang', 'x-default').lower() != 'x-default'
    }


def parse_llms(text: str, base: str) -> list[tuple[str, str]]:
    out, group = [], ''
    for line in text.splitlines():
        if m := _GROUP.match(line):
            group = m.group(1)
        out += [
            (url, group) for u in _MD_LINK.findall(line) if (url := normalize(u, base))
        ]
    return out


def parse_sitemap(xml: str) -> tuple[list[str], list[str]]:
    try:
        root = SafeET.fromstring(xml)
    except (SafeET.ParseError, ValueError):
        return [], []
    locs = [
        (el.text or '').strip()
        for el in root.iter()
        if el.tag.rsplit('}', 1)[-1] == 'loc' and el.text
    ]
    if root.tag.rsplit('}', 1)[-1] == 'sitemapindex':
        return [], locs
    return locs, []


def _retype_seed(ctx: Ctx, seed_uri: str) -> None:
    # units unique by uri: retype the seed
    store = ctx.store
    unit = store.get_by_uri(seed_uri)
    if unit is None:
        store.add_unit('web', seed_uri, priority=100.0)
    elif unit.kind == 'seed':
        store.set_kind(unit.id, 'page')


async def _text(net: Net, url: str) -> str | None:
    try:
        res = await net.get(url, max_bytes=MAX_LIST_BYTES)
    except _SOFT:
        return None
    ctype = res.content_type.lower()
    if res.status != HTTPStatus.OK or 'html' in ctype:
        return None
    return res.body


async def _llms(net: Net, origin: str) -> list[tuple[str, str]]:
    if ('llms', origin) not in net.origin_lists:
        net.origin_lists['llms', origin] = await _fetch_llms(net, origin)
    return net.origin_lists['llms', origin]


async def _fetch_llms(net: Net, origin: str) -> list[tuple[str, str]]:
    for path in LLMS_PATHS:
        if (body := await _text(net, origin + path)) and (
            links := parse_llms(body, origin + path)
        ):
            return links
    return []


async def _sitemap_urls(net: Net, origin: str) -> tuple[list[str], dict[str, str]]:
    # cached: many seeds share one origin
    if ('sitemap', origin) not in net.origin_lists:
        net.origin_lists['sitemap', origin] = await _fetch_sitemaps(net, origin)
    return net.origin_lists['sitemap', origin]


async def _fetch_sitemaps(net: Net, origin: str) -> tuple[list[str], dict[str, str]]:
    await net.ensure_robots(origin)
    queue = net.robots.sitemaps(origin) or [f'{origin}/sitemap.xml']
    seen, urls, alternates = set(), [], {}
    while queue and len(seen) < MAX_SITEMAPS and len(urls) < MAX_URLS:
        sitemap = queue.pop(0)
        if sitemap in seen:
            continue
        seen.add(sitemap)
        if body := await _text(net, sitemap):
            pages, children = parse_sitemap(body)
            urls += pages
            alternates |= {
                n: lang
                for h, lang in parse_alternate_langs(body).items()
                if (n := normalize(h))
            }
            queue += [n for c in children if (n := normalize(c, sitemap))]
    return urls, alternates


def _add_ranked(ctx: Ctx, items: list[tuple[str, dict]], *, base: float = 0.0) -> int:
    # list order becomes per-seed priority
    items = list({url: (url, hint) for url, hint in items}.values())[:MAX_URLS]
    added = 0
    for (url, hint), prio in zip(items, _rank_priorities(len(items), base), strict=True):
        added += ctx.store.get_by_uri(url) is None
        ctx.store.add_unit('web', url, priority=prio, hint=hint)
    return added


def _drop_other_locales(
    ctx: Ctx, seed_uri: str, urls: list[str], alternates: dict[str, str]
) -> list[str]:
    seed_lang = _language(locale_of(seed_uri))
    kept = [
        u
        for u in urls
        if same_locale(u, seed_uri)
        and _language(alternates.get(u) or seed_lang) == seed_lang
    ]
    if skipped := len(urls) - len(kept):
        ctx.log(f'seed {seed_uri}: skipped {skipped} other-locale pages')
        known = ctx.store.get_meta(LOCALE_SKIPPED_KEY) or {}
        ctx.store.set_meta(LOCALE_SKIPPED_KEY, {**known, seed_uri: skipped})
    return kept


async def discover(
    ctx: Ctx, seed_uri: str, scope: str | None, net: Net, brain: str = 'rules'
) -> int:
    await net.check(seed_uri)
    parts = urlsplit(seed_uri)
    host = parts.netloc.lower()
    origin = f'{parts.scheme}://{host}'
    scope = normalize_scope(seed_uri, scope)

    groups = dict(await _llms(net, origin))
    llms = _drop_other_locales(
        ctx, seed_uri, [u for u in groups if in_scope(u, host, scope)], {}
    )
    if llms:
        hints = [
            (u, {'llms': True, 'group': groups[u]} if groups[u] else {'llms': True})
            for u in llms
        ]
        added = _add_ranked(ctx, hints, base=LLMS_PRIORITY)
        _record_scope(ctx, origin, scope, 'llms')
        _retype_seed(ctx, seed_uri)
        return added
    urls, alternates = await _sitemap_urls(net, origin)
    pages = _drop_other_locales(
        ctx,
        seed_uri,
        [u for u in map(normalize, urls) if in_scope(u, host, scope)],
        alternates,
    )
    if pages:
        ranked = _rank_sitemap(
            ctx, [Link(u) for u in dict.fromkeys(pages)], seed_uri, scope, brain
        )
        added = _add_ranked(ctx, [(u, {'sitemap': True}) for u in ranked])
        _record_scope(ctx, origin, scope, 'sitemap')
        _retype_seed(ctx, seed_uri)
        return added
    # BFS: queue only seed; run() follows links
    _record_scope(ctx, origin, scope, 'bfs')
    _retype_seed(ctx, seed_uri)
    return 0
