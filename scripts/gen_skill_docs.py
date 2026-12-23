import argparse
import difflib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from scripts.skill_doc_blocks import (
    Group,
    Skill,
    _require_markers,
    apply_counts,
    render_agents,
    render_features,
    render_readme,
    replace_block,
    split_feature_bodies,
)

USAGE = """Regenerate the skill lists in README.md, AGENTS.md and docs/features.md.

Single source of truth: skills.sh.json for group membership, plus each
skills/*/SKILL.md frontmatter for name, metadata.summary and
disable-model-invocation. Group and skill ordering is computed alphabetically,
never curated, so skills.sh.json is itself rewritten in sorted order.

Note: total skill counts are maintained by SKILL_COUNT_RE over an explicit
allowlist rather than inline markers, which would litter four prose sentences.
docs/troubleshooting.md is deliberately excluded -- its `head -20
~/.claude/skills/...` shell examples sit near the word "skills" but are not counts.

Usage: python -m scripts.gen_skill_docs [--check]
"""

ROOT = Path(__file__).resolve().parent.parent
GROUPS_PATH = ROOT / 'skills.sh.json'
SKILLS_DIR = ROOT / 'skills'
MARKETPLACE_PATH = ROOT / '.claude-plugin' / 'marketplace.json'
COUNT_FILES = (
    'README.md',
    'AGENTS.md',
    'docs/features.md',
    'docs/getting-started.md',
    'docs/onboarding.md',
    'CONTRIBUTING.md',
    '.claude-plugin/plugin.json',
    '.claude-plugin/marketplace.json',
)
SUMMARY_FALLBACK_LEN = 120
FRONTMATTER_PARTS = 3  # '', the YAML block, the body


def normalize(name: str) -> str:
    # Mirrors skills.sh's name matching.
    return re.sub(r'[\s_]+', '-', name.strip().lower())


def read_frontmatter(path: Path) -> dict[str, Any]:
    parts = path.read_text().split('---\n', 2)
    if len(parts) != FRONTMATTER_PARTS or parts[0] != '':
        raise SystemExit(f'error: {path}: missing or malformed YAML frontmatter')
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        raise SystemExit(f'error: {path}: invalid YAML frontmatter: {exc}') from exc
    if not isinstance(data, dict):
        raise SystemExit(f'error: {path}: frontmatter is not a mapping')
    return data


def summarize(description: str, override: str | None) -> str:
    if override:
        return override.strip()
    first = re.split(r'(?<=[.!?])\s', description.strip(), maxsplit=1)[0]
    if len(first) <= SUMMARY_FALLBACK_LEN:
        return first
    return first[:SUMMARY_FALLBACK_LEN].rsplit(' ', 1)[0] + '…'


def load_skills() -> dict[str, Skill]:
    skills: dict[str, Skill] = {}
    missing: list[str] = []
    for path in sorted(SKILLS_DIR.glob('*/SKILL.md')):
        dir_name = path.parent.name
        data = read_frontmatter(path)
        if data.get('name') != dir_name:
            raise SystemExit(
                f'error: {path}: frontmatter name {data.get("name")!r} '
                f'does not match directory {dir_name!r}'
            )
        description = data.get('description')
        if not isinstance(description, str) or not description.strip():
            raise SystemExit(f'error: {path}: frontmatter needs a non-empty description')
        metadata = data.get('metadata') or {}
        override = metadata.get('summary') if isinstance(metadata, dict) else None
        if not override:
            missing.append(dir_name)
        skills[dir_name] = Skill(
            name=dir_name,
            summary=summarize(description, override),
            manual=bool(data.get('disable-model-invocation')),
        )
    if missing:
        print(  # noqa: T201 -- CLI script, stdlib-only by design
            f'notice: {len(missing)} skill(s) missing metadata.summary: '
            f'{", ".join(missing)}'
        )
    return skills


def load_groups(skills: Mapping[str, Skill]) -> list[Group]:
    if not GROUPS_PATH.exists():
        raise SystemExit(f'error: {GROUPS_PATH.name} not found')
    try:
        config = json.loads(GROUPS_PATH.read_text())
    except json.JSONDecodeError as exc:
        raise SystemExit(f'error: invalid JSON in {GROUPS_PATH.name}: {exc}') from exc

    by_name = {normalize(name): name for name in skills}
    seen: dict[str, str] = {}
    groups: list[Group] = []
    for entry in config.get('groupings', []):
        title = entry['title']
        members: list[Skill] = []
        for raw in entry['skills']:
            key = normalize(raw)
            if key not in by_name:
                raise SystemExit(
                    f'error: {GROUPS_PATH.name}: group {title!r} lists unknown '
                    f'skill {raw!r}'
                )
            if key in seen:
                raise SystemExit(
                    f'error: {GROUPS_PATH.name}: skill {raw!r} is in both '
                    f'{seen[key]!r} and {title!r}'
                )
            seen[key] = title
            members.append(skills[by_name[key]])
        groups.append(
            Group(
                title=title,
                description=entry.get('description', ''),
                skills=tuple(sorted(members, key=lambda s: normalize(s.name))),
            )
        )

    ungrouped = sorted(set(skills) - {by_name[k] for k in seen})
    if ungrouped:
        raise SystemExit(
            f'error: {GROUPS_PATH.name}: not in any group: {", ".join(ungrouped)} '
            f'-- add them to a grouping'
        )
    return sorted(groups, key=lambda g: normalize(g.title))


def validate_marketplace(skills: Mapping[str, Skill]) -> None:
    config = json.loads(MARKETPLACE_PATH.read_text())
    covered: set[str] = set()
    for plugin in config['plugins']:
        listed = plugin.get('skills')
        if listed is None:
            continue
        for rel in listed:
            name = rel.strip('./').removeprefix('skills/')
            if name not in skills:
                raise SystemExit(
                    f'error: {MARKETPLACE_PATH.name}: plugin {plugin["name"]!r} '
                    f'lists unknown skill path {rel!r}'
                )
            covered.add(name)

    root = next(p for p in config['plugins'] if p['name'] == 'cc-arsenal')
    if 'skills' in root:
        raise SystemExit(
            f'error: {MARKETPLACE_PATH.name}: the cc-arsenal plugin must NOT have a '
            f'"skills" key -- unset means auto-load every skill'
        )
    uncovered = sorted(set(skills) - covered)
    if uncovered:
        raise SystemExit(
            f'error: {MARKETPLACE_PATH.name}: no plugin variant includes: '
            f'{", ".join(uncovered)}'
        )


def render_groups_json(groups: Sequence[Group]) -> str:
    config = json.loads(GROUPS_PATH.read_text())
    config['groupings'] = [
        {
            'title': group.title,
            'description': group.description,
            'skills': [skill.name for skill in group.skills],
        }
        for group in groups
    ]
    return json.dumps(config, indent=2) + '\n'


def build_targets(groups: Sequence[Group], total: int) -> dict[Path, str]:
    blocks = {
        ROOT / 'README.md': ('skills-readme', lambda _: render_readme(groups, total)),
        ROOT / 'AGENTS.md': ('skills-agents', lambda _: render_agents(groups, total)),
        ROOT / 'docs' / 'features.md': (
            'skills-features',
            lambda old: render_features(groups, split_feature_bodies(old), total),
        ),
    }
    targets: dict[Path, str] = {GROUPS_PATH: render_groups_json(groups)}
    for rel in COUNT_FILES:
        path = ROOT / rel
        text = path.read_text()
        entry = blocks.get(path)
        if entry is None:
            targets[path] = apply_counts(text, total, path)
            continue
        block_id, render = entry
        old = _require_markers(text, block_id, path).group(1)
        text = replace_block(text, block_id, render(old), path)
        targets[path] = apply_counts(text, total, path, block_id)
    return targets


def main() -> None:
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument(
        '--check', action='store_true', help='exit non-zero if docs are out of date'
    )
    args = parser.parse_args()

    skills = load_skills()
    groups = load_groups(skills)
    validate_marketplace(skills)
    targets = build_targets(groups, len(skills))

    stale = [path for path, text in targets.items() if path.read_text() != text]
    if args.check:
        for path in stale:
            rel = path.relative_to(ROOT)
            diff = difflib.unified_diff(
                path.read_text().splitlines(),
                targets[path].splitlines(),
                fromfile=f'{rel} (on disk)',
                tofile=f'{rel} (generated)',
                lineterm='',
                n=1,
            )
            print('\n'.join(list(diff)[:40]))  # noqa: T201 -- CLI script
            print(f'drift: {rel}')  # noqa: T201 -- CLI script
        if stale:
            print(  # noqa: T201 -- CLI script
                f'{len(stale)} file(s) out of date -- run: make docs'
            )
            sys.exit(1)
        print('skill docs are up to date')  # noqa: T201 -- CLI script
        return

    for path in stale:
        path.write_text(targets[path])
        print(f'{path.relative_to(ROOT)}: updated')  # noqa: T201 -- CLI script
    if not stale:
        print('skill docs already up to date')  # noqa: T201 -- CLI script


if __name__ == '__main__':
    main()
