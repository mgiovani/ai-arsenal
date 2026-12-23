from urllib.parse import urlsplit

from anything_to_skill.core.models import Unit
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web.frontier import (
    Link,
    LinkScorer,
    RulesScorer,
    priority,
)
from anything_to_skill.sources.web.scope import in_scope, normalize, same_locale

# anchors lacking goal terms still partly count
LINK_BASE = 0.85
MAX_BOOST = 0.97
# power 3 reaches key pages far sooner
BOOST_POWER = 3
# "see also" lists dilute each link's share
FULL_SHARE_LINKS = 10
MAX_ANCHORS = 3
ANCHOR_CHARS = 80
# nav-bar anchors are no evidence about targets
_NAV_ANCHORS = frozenset(['next', 'prev', 'previous', 'up', 'home', 'top', 'current'])


def follow_links(
    ctx: Ctx,
    parent_id: int,
    depth: int,
    links: list[Link],
    scorer: LinkScorer,
    scope: str,
    page_title: str,
    *,
    max_depth: int,
    max_queue: int,
) -> int:
    if depth >= max_depth:
        return 0
    store = ctx.store
    parent_uri = store.get(parent_id).uri
    host = urlsplit(parent_uri).netloc.lower()
    candidates = {
        n: Link(n, link.anchor, link.heading)
        for link in links
        if in_scope(link.url, host, scope)
        and same_locale(link.url, parent_uri)
        and (n := normalize(link.url))
    }
    fresh = [link for url, link in candidates.items() if store.get_by_uri(url) is None]
    room = max_queue - store.counts().get('web', {}).get('pending', 0)
    fresh = fresh[: max(0, room)]
    if not fresh:
        return 0
    scores = scorer.score(ctx.goal, page_title, page_title, fresh)
    for link, score in zip(fresh, scores, strict=True):
        store.add_unit(
            'web',
            link.url,
            depth=depth + 1,
            parent=parent_id,
            priority=priority(score),
            hint={'bfs': True},
        )
    return len(fresh)


def _anchor(text: str) -> str:
    anchor = ' '.join(text.split())[:ANCHOR_CHARS]
    return '' if anchor.lower() in _NAV_ANCHORS else anchor


def boost_linked(
    ctx: Ctx, page: Unit, page_title: str, links: list[Link], scope: str
) -> int:
    # URL-only ranking buries linked pages; boost them
    store = ctx.store
    host = urlsplit(page.uri).netloc.lower()
    group = sorted(
        (
            u
            for u in store.units(source='web', status='pending')
            if (u.hint.get('sitemap') or u.hint.get('llms'))
            and u.id != page.id
            and in_scope(u.uri, host, scope)
        ),
        key=lambda u: (-u.priority, u.id),
    )
    best: dict[str, str] = {}
    for link in links:
        target = normalize(link.url)
        if (anchor := _anchor(link.anchor)) and target != page.uri:
            best[target] = max(best.get(target, ''), anchor, key=len)
    linked = [i for i, u in enumerate(group) if u.uri in best]
    if not linked:
        return 0
    names = [list(u.hint.get('anchors', [])) for u in group]
    for i in linked:
        names[i] = [*dict.fromkeys([*names[i], best[group[i].uri]])][:MAX_ANCHORS]
    pool = [Link(page.uri, '', page_title)] + [
        Link(u.uri, ' / '.join(n)) for u, n in zip(group, names, strict=True)
    ]
    hits = RulesScorer(ctx.goal, scope).hits(ctx.goal, pool)
    top = max(hits) or 1.0
    share = min(1.0, FULL_SHARE_LINKS / len(linked))
    place = [float(i + 1) for i in range(len(group))]
    for i in linked:
        u = group[i]
        before = u.hint.get('boost', 0.0)
        # squared: a mediocre parent counts little
        evidence = (
            share
            * (hits[0] / top) ** 2
            * (LINK_BASE + (1 - LINK_BASE) * hits[i + 1] / top)
        )
        after = max(before, min(MAX_BOOST, 1 - (1 - before) * (1 - evidence)))
        place[i] = (i + 1) * ((1 - after) / (1 - before)) ** BOOST_POWER
        store.set_hint(u.id, {**u.hint, 'anchors': names[i], 'boost': round(after, 4)})
    # only permute priorities: seeds keep fair share
    moved = sorted(range(len(group)), key=lambda i: (place[i], i))
    for i, priority_ in zip(moved, (u.priority for u in group), strict=True):
        if group[i].priority != priority_:
            store.set_priority(group[i].id, priority_)
    return len(linked)
