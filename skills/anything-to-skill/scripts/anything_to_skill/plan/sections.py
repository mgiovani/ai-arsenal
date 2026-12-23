import math
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from anything_to_skill.core.models import Unit
from anything_to_skill.plan.pack import HARD_MAX, Namer, chapters_of, pack_files
from anything_to_skill.plan.priority import hints, slugify

MIN_SECTION_FILES = 3
MAX_SECTION_FILES = 25
MAX_SECTIONS = 15
MIN_SUBSECTIONS = 2
NESTED_HINTS = 2
GENERAL = 'general'
VIDEOS = 'videos'


def _sorted(units: list[Unit]) -> list[Unit]:
    return sorted(units, key=lambda u: (hints(u), u.source, u.id))


def _titled(slug: str) -> str:
    return slug.replace('-', ' ').replace('_', ' ').title()


def _host(u: Unit) -> str:
    # videos merge with docs on same topic
    if u.kind == 'video':
        return ''
    host = urlsplit(u.uri).netloc.rpartition('@')[2].split(':')[0]
    labels = [p for p in host.split('.') if p and p != 'www']
    return slugify('-'.join(labels[:-1] or labels))


def _join(prefix: str, name: str) -> str:
    return name if name == prefix or name.startswith(f'{prefix}-') else f'{prefix}-{name}'


def _inside(parent: str, seg: str) -> bool:
    return parent == seg or parent.endswith(f'-{seg}')


def _subkey(u: Unit, parent: str) -> str:
    h = hints(u)
    if u.tokens > HARD_MAX:
        return h[-1]
    if len(h) > 1:
        if not _inside(parent, h[0]):
            return h[0]
        return h[1] if len(h) > NESTED_HINTS else ''
    return h[-1].split('-')[0] if '-' in h[-1] else ''


def _sub_name(
    slug: str, key: str, units: list[Unit], taken: set[str], leftovers: set[str]
) -> str:
    # leftovers colliding across sites get host-qualified
    options = []
    if slug in leftovers:
        hosts = {_host(u) for u in units} - {''}
        options = [key, *(_join(h, key) for h in hosts if len(hosts) == 1)]
    options.append(_join(slug, key))
    return next((n for n in options if n not in taken), options[-1])


def _subsections(
    slug: str,
    units: list[Unit],
    taken: set[str],
    room: int,
    pack: Callable[[list[Unit]], list[dict[str, Any]]],
    leftovers: set[str],
) -> dict[str, list[Unit]] | None:
    by_key: dict[str, list[Unit]] = {}
    for u in units:
        by_key.setdefault(_subkey(u, slug), []).append(u)
    big = sorted(
        (k for k, us in by_key.items() if k and len(pack(us)) >= MIN_SECTION_FILES),
        key=lambda k: (-len(by_key[k]), k),
    )[:room]
    if len(big) < MIN_SUBSECTIONS:
        return None
    out: dict[str, list[Unit]] = {}
    for k in sorted(big):
        name = _sub_name(slug, k, by_key[k], taken | set(out), leftovers)
        out[name] = by_key[k]
    rest = [u for u in units if _subkey(u, slug) not in big]
    if rest:
        out[slug] = rest
    return out


def _layout(
    units: list[Unit],
    sections_of: dict[int, str],
    texts: dict[int, str],
    boilerplate: frozenset[str] = frozenset(),
    keywords: frozenset[str] = frozenset(),
    names: dict[int, str] | None = None,
) -> list[dict[str, Any]]:
    # chaptered videos get own folder, never merged
    def pack(us: list[Unit]) -> list[dict[str, Any]]:
        return pack_files(
            us, texts, names=names, boilerplate=boilerplate, keywords=keywords
        )

    # sites stay apart where section names collide
    owned = [u for u in units if u.kind == 'video' and chapters_of(texts[u.id])]
    units = [u for u in units if u not in owned]
    multi_host = len({_host(u) for u in units} - {''}) > 1

    def leftover(u: Unit) -> str:
        if u.kind == 'video':
            return VIDEOS
        return _join(_host(u), GENERAL) if multi_host and _host(u) else GENERAL

    leftovers = {leftover(u) for u in units}
    keys = {
        u.id: sections_of.get(u.id) or (hints(u)[0] if len(hints(u)) > 1 else leftover(u))
        for u in units
    }
    hosts_of: dict[str, set[str]] = {}
    for u in units:
        hosts_of.setdefault(keys[u.id], set()).add(_host(u))
    explicit = set(sections_of.values())
    groups: dict[str, list[Unit]] = {}
    for u in units:
        key = keys[u.id]
        if key not in explicit | leftovers and len(hosts_of[key] - {''}) > 1 and _host(u):
            key = _join(_host(u), key)
        groups.setdefault(key, []).append(u)
    packed = {s: pack(us) for s, us in groups.items()}

    def total() -> int:
        return sum(math.ceil(len(f) / MAX_SECTION_FILES) for f in packed.values())

    while True:
        others = [s for s in packed if s not in leftovers]
        fold = [s for s in others if len(packed[s]) < MIN_SECTION_FILES]
        if not fold and others and total() > MAX_SECTIONS:
            fold = [min(others, key=lambda s: (len(packed[s]), s))]
        if not fold:
            break
        for s in fold:
            for u in groups.pop(s):
                groups.setdefault(leftover(u), []).append(u)
            del packed[s]
        for g in leftovers & groups.keys():
            groups[g] = _sorted(groups[g])
            packed[g] = pack(groups[g])

    for slug in [s for s in packed if len(packed[s]) > MAX_SECTION_FILES]:
        room = max(MAX_SECTIONS - len(packed), 0)
        subs = _subsections(slug, groups[slug], set(packed), room, pack, leftovers)
        if subs:
            del packed[slug], groups[slug]
            for name, us in subs.items():
                groups[name] = us
                packed[name] = pack(us)

    def section(
        slug: str, title: str, files: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        chunks = [
            files[i : i + MAX_SECTION_FILES]
            for i in range(0, len(files), MAX_SECTION_FILES)
        ]
        return [
            {
                'slug': f'{slug}-{i}' if len(chunks) > 1 else slug,
                'title': f'{title} {i}' if len(chunks) > 1 else title,
                'files': chunk,
            }
            for i, chunk in enumerate(chunks, 1)
        ]

    sections = []
    for slug in sorted(s for s in packed if s not in leftovers):
        sections += section(slug, _titled(slug), packed[slug])
    taken = set(packed)
    folders = []
    for u in owned:
        slug = (names or {}).get(u.id) or hints(u)[-1]
        while slug in taken:
            slug += '-video'
        taken.add(slug)
        folders += section(slug, u.title or _titled(slug), pack([u]))
    sections += sorted(folders, key=lambda s: s['slug'])
    for slug in sorted(leftovers & packed.keys()):
        sections += section(slug, _titled(slug), packed[slug])
    return sections


def _finish_files(sections: list[dict[str, Any]]) -> None:
    for section in sections:
        # drop filename prefix that repeats folder name
        folder = section['slug']
        name_for = Namer()
        for f in section['files']:
            stem = f.pop('name').removesuffix('.md')
            f['path'] = f'{folder}/{name_for(stem.removeprefix(folder + "-") or stem)}'
