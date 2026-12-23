import re
from typing import Any

MAX_DESCRIPTION = 1024
ROUTING_ROWS = 25
ROUTING_FILES_SHOWN = 3
GENERIC_DESCRIPTION = re.compile(
    r'^Reference for .+, built from \d+ source pages\..* Use when the user asks about .+ or needs its documentation\.$'
)


def _frontmatter_description(text: str) -> tuple[str | None, str]:
    # other frontmatter keys are dropped
    m = re.match(r'^---\n(.*?)\n---\n?', text, re.DOTALL)
    if not m:
        return None, text
    lines = m.group(1).split('\n')
    desc = None
    for i, line in enumerate(lines):
        if line.startswith('description:'):
            value = line.split(':', 1)[1].strip()
            continuation = []
            for nxt in lines[i + 1 :]:
                if nxt and not nxt.startswith((' ', '\t')):
                    break
                continuation.append(nxt.strip())
            if value in ('|', '>', '|-', '>-'):
                value = ''
            value = ' '.join(filter(None, [value, *continuation]))
            if len(value) > 1 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
            desc = value
            break
    return desc, text[m.end() :].lstrip('\n')


def _clean_description(text: str) -> str:
    return ' '.join(text.replace('<', '').replace('>', '').split())[:MAX_DESCRIPTION]


def _ref_path(entry: dict[str, Any]) -> str:
    return str(entry['path']).removeprefix('references/').lstrip('/')


def _routing_table(plan: dict[str, Any]) -> str:
    rows = ['| Topic | Read |', '|---|---|']
    for section in plan.get('sections', [])[:ROUTING_ROWS]:
        files = section.get('files', [])
        shown = ', '.join(
            f'`references/{_ref_path(f)}`' for f in files[:ROUTING_FILES_SHOWN]
        )
        more = (
            f' (+{len(files) - ROUTING_FILES_SHOWN} more in `references/INDEX.md`)'
            if len(files) > ROUTING_FILES_SHOWN
            else ''
        )
        rows.append(f'| {section.get("title") or section.get("slug")} | {shown}{more} |')
    return '\n'.join(rows)


def _default_body(name: str, topic: str, plan: dict[str, Any], has_best: bool) -> str:
    best = (
        '- `references/best-practices.md` holds the distilled guidance.\n'
        if has_best
        else ''
    )
    return (
        f'# {name}\n\n'
        f'Reference material on {topic}, mirrored from the sources in `references/SOURCES.md`.\n\n'
        '## How to use\n\n'
        '1. Read `references/INDEX.md` and pick the file whose summary matches the question.\n'
        '2. Open only that file; each is small enough to read whole.\n'
        f'{best}'
        '3. Quote or link the file you used when you answer.\n\n'
        '## Routing\n\n'
        f'{_routing_table(plan)}\n'
    )


def _default_description(topic: str, plan: dict[str, Any], count: int) -> str:
    titles = [s.get('title') or s.get('slug') for s in plan.get('sections', [])[:4]]
    covers = f' Covers {", ".join(t for t in titles if t)}.' if any(titles) else ''
    return (
        f'Reference for {topic}, built from {count} source pages.{covers} '
        f'Use when the user asks about {topic} or needs its documentation.'
    )
