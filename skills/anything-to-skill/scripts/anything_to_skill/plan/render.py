import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from anything_to_skill.core.models import Unit

DROP_LIST_MAX = 30
LICENSE_NOTE = 'Verbatim mirrored pages are for private use; check each source license before sharing.'


def _plural(n: int, word: str) -> str:
    return f'{n} {word}' if n == 1 else f'{n} {word}s'


def drop_kind(reason: str) -> str:
    return re.sub(r'\s+of \d+|\s*[:(].*', '', reason).strip()


def drop_lines(
    dropped: list[dict[str, Any]], label: Callable[[int], str], limit: int = DROP_LIST_MAX
) -> list[str]:
    lines = [f'{label(d["id"])}: {d["reason"]}' for d in dropped[:limit]]
    rest = Counter(drop_kind(d['reason']) for d in dropped[limit:])
    if rest:
        lines.append(
            f'... and {sum(rest.values())} more ('
            + ', '.join(f'{n} {k}' for k, n in rest.most_common())
            + ')'
        )
    return lines


def not_ingested_lines(plan: dict[str, Any]) -> list[str]:
    return [
        f'{source}: ' + ', '.join(f'{n} {status}' for status, n in sorted(by.items()))
        for source, by in sorted(plan.get('not_ingested', {}).items())
    ]


def render_tree(plan: dict[str, Any], units: dict[int, Unit] | None = None) -> str:
    # human view for the approve-tree gate
    stats = plan['stats']
    lines = [
        f'skill name: {plan.get("skill_name", "?")}',
        f'{_plural(stats["files"], "file")} in {_plural(stats["sections"], "section")}, ~{stats["tokens"]} tok'
        f' ({_plural(stats["units_kept"], "page")} kept, {stats["units_dropped"]} dropped), effort={plan["effort"]}',
        '',
        'references/',
    ]
    for s in plan['sections']:
        lines.append(
            f'  {s["slug"]}/ ({len(s["files"])} files, ~{sum(f["tokens"] for f in s["files"])} tok)'
        )
        lines += [
            f'    {f["path"].rsplit("/", 1)[-1]}  ~{f["tokens"]} tok [{f["kind"]}]'
            for f in s['files']
        ]
    if plan['dropped']:
        lines += ['', 'dropped:']
        lines += [
            f'  {ln}'
            for ln in drop_lines(
                plan['dropped'],
                lambda i: units[i].uri if units and i in units else f'#{i}',
            )
        ]
    if plan.get('not_ingested'):
        lines += ['', 'not ingested (never fetched, not in the skill):']
        lines += [f'  {ln}' for ln in not_ingested_lines(plan)]
    lines += [
        '',
        'to be authored:',
        *(f'  {a["path"]}  {a["purpose"]}' for a in plan['authored']),
    ]
    lines += ['', f'note: {LICENSE_NOTE}']
    return '\n'.join(lines)
