import json
from pathlib import Path

import pytest

from scripts import gen_skill_docs

# Count regex needs 2+ digit totals.
FILLER = tuple(f'filler-{index:02d}' for index in range(10))
ALL_SKILLS = ('alpha', 'beta', *FILLER)


def _marketplace(names: tuple[str, ...] = ALL_SKILLS) -> dict:
    return {
        'name': 'cc-arsenal-marketplace',
        'metadata': {'description': 'All 12 skills.'},
        'plugins': [
            {'name': 'cc-arsenal'},
            {
                'name': 'cc-arsenal-dev',
                'skills': [f'./skills/{name}/' for name in names],
            },
        ],
    }


def _skill(root: Path, name: str, summary: str, *, manual: bool = False) -> None:
    path = root / 'skills' / name
    path.mkdir(parents=True)
    (path / 'SKILL.md').write_text(
        f'---\nname: {name}\ndescription: A long description. And a second sentence.\n'
        f'disable-model-invocation: {str(manual).lower()}\n'
        f'metadata:\n  summary: {json.dumps(summary)}\n---\n\nBody.\n'
    )


def _setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, groupings: list[dict]
) -> None:
    _skill(tmp_path, 'alpha', 'Does alpha things')
    _skill(tmp_path, 'beta', 'Does beta things', manual=True)
    for name in FILLER:
        _skill(tmp_path, name, f'Does {name} things')

    groupings = [
        *groupings,
        {'title': 'Filler', 'description': 'Filler.', 'skills': list(FILLER)},
    ]
    (tmp_path / 'skills.sh.json').write_text(json.dumps({'groupings': groupings}))
    (tmp_path / '.claude-plugin').mkdir()
    (tmp_path / '.claude-plugin' / 'marketplace.json').write_text(
        json.dumps(_marketplace())
    )
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'description': '12 skills'})
    )
    (tmp_path / 'docs').mkdir()
    for rel, block in (
        ('README.md', 'skills-readme'),
        ('AGENTS.md', 'skills-agents'),
        ('docs/features.md', 'skills-features'),
    ):
        (tmp_path / rel).write_text(
            f'# Title\n\nHolds 12 skills.\n\n<!-- gen:{block} start -->\nold\n'
            f'<!-- gen:{block} end -->\n'
        )
    (tmp_path / 'docs' / 'getting-started.md').write_text('Ships 12 skills.\n')
    (tmp_path / 'docs' / 'onboarding.md').write_text('All 12 skills.\n')
    (tmp_path / 'CONTRIBUTING.md').write_text('Has 12 skills today.\n')

    monkeypatch.setattr(gen_skill_docs, 'ROOT', tmp_path)
    monkeypatch.setattr(gen_skill_docs, 'GROUPS_PATH', tmp_path / 'skills.sh.json')
    monkeypatch.setattr(gen_skill_docs, 'SKILLS_DIR', tmp_path / 'skills')
    monkeypatch.setattr(
        gen_skill_docs,
        'MARKETPLACE_PATH',
        tmp_path / '.claude-plugin' / 'marketplace.json',
    )
    monkeypatch.setattr('sys.argv', ['gen_skill_docs.py'])


def _one_group(skills: list[str]) -> list[dict]:
    return [{'title': 'Group', 'description': 'A group.', 'skills': skills}]
