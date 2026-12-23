import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

# Excluding / and " skips path digits.
SKILL_COUNT_RE = re.compile(r'\b\d{2,3}\b(?=[^\n\"/]{0,30}?\bskills?\b)', re.I)
# Group headings only, not any heading.
GROUP_HEADING_RE = re.compile(r'^#{2,3} .+\(\d+ skills?\)\s*$', re.M)

GENERATED_HINT = (
    '<!-- generated: edit skills.sh.json or SKILL.md frontmatter, '
    'then run `make docs` -->'
)


def _plural(count: int) -> str:
    return f'{count} skill' if count == 1 else f'{count} skills'


AGENTS_INTRO = (
    'All skills use progressive disclosure '
    '(SKILL.md + optional references/scripts/assets directories).'
)
FEATURES_INTRO = (
    'Every skill is callable as `/<name>` in Claude Code. **(auto)** marks skills '
    'that *also* trigger automatically when Claude detects a relevant task; '
    '**(manual)** marks slash-only skills (`disable-model-invocation: true`).'
)


class Skill(NamedTuple):
    name: str
    summary: str
    manual: bool


class Group(NamedTuple):
    title: str
    description: str
    skills: tuple[Skill, ...]


def render_readme(groups: Sequence[Group], total: int) -> str:
    lines = [GENERATED_HINT, '', f'**{total} Skills** organized by category:', '']
    for group in groups:
        lines += [
            '<details>',
            f'<summary><b>{group.title}</b> ({len(group.skills)}): '
            f'{group.description}</summary>',
            '',
            '| Skill | What it does |',
            '|---|---|',
        ]
        lines += [
            f'| [`{s.name}`](skills/{s.name}/) | {s.summary} |' for s in group.skills
        ]
        lines += ['', '</details>', '']
    return '\n'.join(lines).rstrip('\n')


def render_agents(groups: Sequence[Group], total: int) -> str:
    lines = [
        GENERATED_HINT,
        '',
        f'## Available Skills ({total} total)',
        '',
        AGENTS_INTRO,
    ]
    for group in groups:
        lines += [
            '',
            f'### {group.title} ({_plural(len(group.skills))})',
            '',
            group.description,
            '',
        ]
        lines += [f'- `{s.name}`: {s.summary}' for s in group.skills]
    return '\n'.join(lines)


def split_feature_bodies(block: str) -> dict[str, str]:
    bodies: dict[str, str] = {}
    # Inline `/foo` (manual) mentions aren't headings.
    matches = list(
        re.finditer(r'(?:(?<=\n\n)|\A)`/([a-z0-9-]+)` \((auto|manual)\)$', block, re.M)
    )
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(block)
        body = block[match.end() : end]
        # Only group headings; bodies keep own ###.
        heading = GROUP_HEADING_RE.search(body)
        if heading is not None:
            body = body[: heading.start()]
        bodies[match.group(1)] = body.strip('\n')
    return bodies


def render_features(
    groups: Sequence[Group], bodies: Mapping[str, str], total: int
) -> str:
    lines = [GENERATED_HINT, '', f'## Skills ({total} total)', '', FEATURES_INTRO]
    for group in groups:
        lines += ['', f'### {group.title} ({_plural(len(group.skills))})', '']
        lines.append(group.description)
        for skill in group.skills:
            tag = 'manual' if skill.manual else 'auto'
            lines += ['', f'`/{skill.name}` ({tag})']
            lines.append(bodies.get(skill.name) or skill.summary)
    return '\n'.join(lines)


def _block_re(block_id: str) -> re.Pattern[str]:
    marker = re.escape(block_id)
    return re.compile(
        rf'<!-- gen:{marker} start -->\n(.*?)\n<!-- gen:{marker} end -->', re.DOTALL
    )


def _require_markers(text: str, block_id: str, path: Path) -> re.Match[str]:
    starts = text.count(f'<!-- gen:{block_id} start -->')
    ends = text.count(f'<!-- gen:{block_id} end -->')
    if starts != 1 or ends != 1:
        raise SystemExit(
            f'error: {path.name}: {block_id}: expected 1 start and 1 end marker, '
            f'found {starts} and {ends}'
        )
    match = _block_re(block_id).search(text)
    if match is None:
        raise SystemExit(
            f'error: {path.name}: {block_id}: end marker precedes start marker'
        )
    return match


def replace_block(text: str, block_id: str, body: str, path: Path) -> str:
    match = _require_markers(text, block_id, path)
    return text[: match.start(1)] + body + text[match.end(1) :]


def apply_counts(text: str, total: int, path: Path, block_id: str | None = None) -> str:
    # Skips generated block: preserves hand-written counts.
    if block_id is None:
        spans = [(0, len(text))]
    else:
        match = _require_markers(text, block_id, path)
        spans = [(0, match.start(1)), (match.end(1), len(text))]

    pieces: list[str] = []
    cursor = 0
    count = 0
    for start, end in spans:
        pieces.append(text[cursor:start])
        chunk, found = SKILL_COUNT_RE.subn(str(total), text[start:end])
        pieces.append(chunk)
        count += found
        cursor = end
    pieces.append(text[cursor:])

    if count == 0:
        raise SystemExit(
            f'error: {path.name}: no skill count matched -- remove it from '
            f'COUNT_FILES or restore a "<N> skills" phrase'
        )
    return ''.join(pieces)
