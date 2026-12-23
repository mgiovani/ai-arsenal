# ruff: noqa: E501, ARG005
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from anything_to_skill import cli
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.emit import write

SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)


FENCE = '`' * 3


SQL = 'CREATE INDEX idx_orders_customer ON orders (customer_id);'


PAGE_A = f"""# Indexes

Welcome to this guide about indexes in the database.

Use a B-tree index for equality and range queries. Partial indexes must be rebuilt
after a schema change unless the predicate is unchanged, and the default fillfactor is 90.

{FENCE}sql
{SQL}
{FENCE}
"""


PAGE_B = """# Vacuum

Autovacuum reclaims dead tuples so that tables do not bloat over time.
"""


FULL_HUB = """---
name: ignored
description: Reference for postgres indexing and vacuum. Use when tuning indexes.
---

# Postgres

## Routing

| Topic | Read |
|---|---|
| Indexes | `references/indexes/btree.md` |
"""


COMPACT_HUB = f"""---
name: pg-best-practices
description: Postgres indexing and vacuum rules. Use when tuning indexes or autovacuum. Not for schema design.
---

# Postgres tuning

- Use B-trees for equality and range queries; rebuild partial indexes after a schema change.
- Let autovacuum run; tune it per table rather than disabling it.

{FENCE}sql
{SQL}
{FENCE}

Read `references/tuning.md` for the rules by task.
"""


EVALS = {
    'skill': 'pg-best-practices',
    'evals': [
        {
            'id': 'index',
            'prompt': 'Which index for range queries?',
            'assertions': [
                'Recommends a B-tree index',
                'States the default fillfactor is 90',
            ],
        }
    ],
}


COMPACT_EVALS = EVALS


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspace:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        write,
        'render_index',
        lambda plan, kinds=None: '\n'.join(
            f'{f["path"]} - {f["summary"]}' for s in plan['sections'] for f in s['files']
        )
        + '\n',
    )
    workspace = Workspace.create('demo', tmp_path / '.cc-arsenal' / 'a2s')
    with workspace.open_store() as st:
        st.set_meta('goal', 'postgres indexing and vacuum')
        st.set_meta('name', 'pg-best-practices')
        st.set_meta('out', str(tmp_path / 'out' / 'pg-best-practices'))
        st.set_meta('inputs', [{'input': 'https://example.com/docs', 'source': 'web'}])
        st.finish(
            st.add_unit('web', 'https://example.com/docs/indexes'),
            PAGE_A,
            title='Indexes',
        )
        st.finish(
            st.add_unit('web', 'https://example.com/docs/vacuum'), PAGE_B, title='Vacuum'
        )
    plan: dict[str, Any] = {
        'sections': [
            {
                'slug': 'indexes',
                'title': 'Indexes',
                'files': [
                    {
                        'path': 'indexes/btree.md',
                        'units': [1],
                        'tokens': 40,
                        'kind': 'reference',
                        'summary': 'B-tree indexes',
                    }
                ],
            },
            {
                'slug': 'ops',
                'title': 'Operations',
                'files': [
                    {
                        'path': 'ops/vacuum.md',
                        'units': [2],
                        'tokens': 20,
                        'kind': 'concept',
                        'summary': 'Autovacuum',
                    }
                ],
            },
        ],
    }
    workspace.plan_path.write_text(json.dumps(plan))
    (workspace.authored_dir / 'SKILL.md').write_text(FULL_HUB)
    (workspace.authored_dir / 'evals.json').write_text(json.dumps(EVALS))
    assert cli.main(['emit', '--slug', 'demo', '--base', str(workspace.dir.parent)]) == 0
    return workspace


def skill(ws: Workspace) -> Path:
    with ws.open_store() as st:
        return Path(st.get_meta('out'))


def stage(
    ws: Workspace, hub: str = COMPACT_HUB, evals: dict[str, Any] | None = None
) -> Path:
    root = ws.compact_dir
    shutil.rmtree(root, ignore_errors=True)
    (root / 'references').mkdir(parents=True)
    (root / 'evals').mkdir()
    (root / 'SKILL.md').write_text(hub)
    (root / 'references' / 'tuning.md').write_text(
        f'# Tuning\n\nRebuild partial indexes after schema changes.\n\n{FENCE}sql\n{SQL}\n{FENCE}\n'
    )
    (root / 'evals' / 'evals.json').write_text(json.dumps(evals or COMPACT_EVALS))
    (root / 'evals' / 'trigger-eval.json').write_text('[]')
    return root


def cli_run(ws: Workspace, command: str, *extra: str) -> int:
    return cli.main([command, '--slug', ws.slug, '--base', str(ws.dir.parent), *extra])
