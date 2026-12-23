# ruff: noqa: E501, ARG005
import json
from pathlib import Path
from typing import Any

import pytest
from anything_to_skill import cli
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.emit import write

FENCE = '`' * 3


SQL = 'CREATE INDEX idx_orders_customer ON orders (customer_id);'


PAGE_A = f"""# Indexes

Use a B-tree index for equality and range queries. Partial indexes keep the
index small when only a slice of rows is queried.

{FENCE}sql
{SQL}
{FENCE}
"""


PAGE_B = """# Vacuum

Autovacuum reclaims dead tuples so that tables do not bloat over time.
"""


ZWSP = chr(0x200B)


DESC = 'Reference for postgres indexing and vacuum, built from two source pages.'


def hub(extra_fm: str = '', body_extra: str = '') -> str:
    return (
        f'---\nname: ignored\ndescription: {DESC}\n{extra_fm}---\n\n'
        '# Postgres\n\n## Routing\n\n| Topic | Read |\n|---|---|\n'
        '| Indexes | `references/indexes/btree.md` |\n\n'
        'Use B-trees for ranges (src: 1 "Use a B-tree index for  equality and range queries").\n\n'
        f'{FENCE}sql\n{SQL}\n{FENCE}\n{body_extra}'
    )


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
        a = st.add_unit('web', 'https://example.com/docs/indexes')
        st.finish(a, PAGE_A, title='Indexes')
        b = st.add_unit('web', 'https://example.com/docs/vacuum')
        st.finish(b, PAGE_B, title='Vacuum')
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
                    },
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
                    },
                ],
            },
        ],
        'dropped': [{'id': 9, 'reason': 'off topic'}],
    }
    workspace.plan_path.write_text(json.dumps(plan))
    return workspace


def author(ws: Workspace, text: str, name: str = 'SKILL.md') -> None:
    (ws.authored_dir / name).write_text(text, encoding='utf-8')


def run_cli(ws: Workspace, command: str, *extra: str) -> int:
    return cli.main([command, '--slug', ws.slug, '--base', str(ws.dir.parent), *extra])


def skill_dir(ws: Workspace) -> Path:
    with ws.open_store() as st:
        return Path(st.get_meta('out'))
