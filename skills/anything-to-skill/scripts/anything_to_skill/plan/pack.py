from typing import Any

from anything_to_skill.core import tokens
from anything_to_skill.core.models import Unit
from anything_to_skill.plan.markdown import (
    TARGET_MAX,
    _demote,
    _strip_h1,
    _toc,
    chapters_of,
    split_text,
)
from anything_to_skill.plan.priority import hints, short_slug
from anything_to_skill.plan.summary import SUMMARY_CHARS, _describe, real_headings

SMALL = 800  # pages below this are concatenated with neighbours
MIN_FILE = 1500
HARD_MAX = 8000
TOC_LINES = 300
SPLIT_SLUG_CHARS = 40


def _title(unit: Unit, text: str) -> str:
    return unit.title or _strip_h1(text)[0] or hints(unit)[-1].replace('-', ' ')


def render_file(
    entry: dict[str, Any], units: dict[int, Unit], texts: dict[int, str]
) -> str:
    slices = [
        (units[p['unit']], texts[p['unit']][p['start'] : p['end']])
        for p in entry['parts']
    ]
    multi = len({u.id for u, _ in slices}) > 1
    if multi:
        body = ''.join(
            f'## {_title(u, texts[u.id])}\n\nSource: {u.source_label()}\n\n{_demote(_strip_h1(s)[1]).strip()}\n\n'
            for u, s in slices
        )
        head = f'# {entry["title"]}\n\n> {entry["summary"]}\n\n'
    else:
        unit, s = slices[0]
        body = _strip_h1(s)[1].strip() + '\n'
        head = f'# {entry["title"]}\n\n> {entry["summary"]}\n\nSource: {unit.source_label()}\n\n'
    toc = _toc(body) if (head + body).count('\n') > TOC_LINES else ''
    return (head + toc + body).rstrip() + '\n'


class Namer:
    def __init__(self) -> None:
        self.taken: set[str] = set()

    def __call__(self, base: str) -> str:
        name, n = f'{base}.md', 1
        while name in self.taken:
            n += 1
            name = f'{base}-{n}.md'
        self.taken.add(name)
        return name


def _kind(units: list[Unit]) -> str:
    kinds = sorted(str(u.hint.get('kind') or u.kind) for u in units)
    return max(kinds, key=kinds.count)


def pack_files(
    units: list[Unit],
    texts: dict[int, str],
    *,
    names: dict[int, str] | None = None,
    boilerplate: frozenset[str] = frozenset(),
    keywords: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    # order preserved; videos are never packed together
    by_id = {u.id: u for u in units}
    name_for = Namer()
    entries: list[dict[str, Any]] = []

    def add(
        members: list[Unit],
        parts: list[dict[str, int]],
        base: str,
        title: str,
        summary: str,
    ) -> None:
        entry = {
            'name': name_for(base),
            'title': title,
            'summary': summary,
            'kind': _kind(members),
            'units': [u.id for u in members],
            'parts': parts,
        }
        entry['tokens'] = tokens.count(render_file(entry, by_id, texts))
        entries.append(entry)

    def whole(u: Unit) -> dict[str, int]:
        return {'unit': u.id, 'start': 0, 'end': len(texts[u.id])}

    def base(u: Unit) -> str:
        return (names or {}).get(u.id) or hints(u)[-1]

    def add_video(u: Unit) -> None:
        text, title = texts[u.id], _title(u, texts[u.id])
        root = base(u)
        chapters = chapters_of(text) or [(0, len(text), '')]
        for start, end, chapter in chapters:
            body = text[start:end]
            pieces = split_text(body) if tokens.count(body) > HARD_MAX else [body]
            stem = short_slug(chapter) or root
            offset = start
            for n, piece in enumerate(pieces, 1):
                part = {'unit': u.id, 'start': offset, 'end': offset + len(piece)}
                offset += len(piece)
                more = len(pieces) > 1
                add(
                    [u],
                    [part],
                    f'{stem}-part-{n}' if more else stem,
                    f'{title}: {chapter}' if chapter else title,
                    _describe(u, piece, title, boilerplate, keywords, chapter),
                )

    sizes = {u.id: tokens.count(texts[u.id]) for u in units}
    pending: list[Unit] = []

    def flush() -> None:
        if not pending:
            return
        group = list(pending)
        pending.clear()
        if len(group) == 1:
            u = group[0]
            add(
                group,
                [whole(u)],
                base(u),
                _title(u, texts[u.id]),
                _describe(u, texts[u.id], _title(u, texts[u.id]), boilerplate, keywords),
            )
            return
        titles = [_title(u, texts[u.id]) for u in group]
        summary = 'Covers: ' + '; '.join(titles)
        if len(summary) > SUMMARY_CHARS:
            summary = summary[: SUMMARY_CHARS - 3].rsplit(' ', 1)[0] + '...'
        add(
            group,
            [whole(u) for u in group],
            f'{base(group[0])}-etc',
            titles[0] + ' and related',
            summary,
        )

    for u in units:
        if u.kind == 'video':
            flush()
            add_video(u)
            continue
        size = sizes[u.id]
        if size < SMALL:
            if pending and sum(sizes[p.id] for p in pending) + size > TARGET_MAX:
                flush()
            pending.append(u)
            if sum(sizes[p.id] for p in pending) >= MIN_FILE:
                flush()
            continue
        flush()
        text, title = texts[u.id], _title(u, texts[u.id])
        if size <= HARD_MAX:
            add(
                [u],
                [whole(u)],
                base(u),
                title,
                _describe(u, text, title, boilerplate, keywords),
            )
            continue
        offset = 0
        current = ''
        seen: dict[str, int] = {}
        for piece in split_text(text):
            part = {'unit': u.id, 'start': offset, 'end': offset + len(piece)}
            offset += len(piece)
            heads = real_headings(piece)
            heading = heads[0] if heads else current
            current = heads[-1] if heads else current
            nth = seen[current] = seen.get(current, 0) + 1
            slug = short_slug(heading, SPLIT_SLUG_CHARS)
            if not slug or base(u).endswith(slug):
                slug = 'overview'
            if not heads and heading:
                slug, label = f'{slug}-part-{nth}', f' (part {nth})'
            else:
                label = ''
            add(
                [u],
                [part],
                f'{base(u)}-{slug}',
                f'{title}: {heading}{label}' if heading else title,
                _describe(u, piece, title, boilerplate, keywords, current),
            )
    flush()
    return entries
