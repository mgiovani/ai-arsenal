# ruff: noqa: PLR2004, SLF001
import json
from pathlib import Path

import pytest
from anything_to_skill.core.tokens import count
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.emit import hub as emit_hub, stage as stage_io

from scripts.tests import a2s_emit_scan_support
from scripts.tests.a2s_emit_scan_support import DESC, SQL, author, hub, run_cli, skill_dir

ws = a2s_emit_scan_support.ws


class TestEmit:
    def test_default_body_layout(self, ws: Workspace) -> None:
        assert run_cli(ws, 'emit') == 0
        root = skill_dir(ws)
        assert {p.name for p in root.iterdir()} == {'SKILL.md', 'references', 'evals'}
        skill = (root / 'SKILL.md').read_text()
        assert skill.startswith('---\nname: pg-best-practices\ndescription: "')
        assert '`references/indexes/btree.md`' in skill
        assert (
            (root / 'references' / 'INDEX.md').read_text().startswith('indexes/btree.md')
        )
        first = (root / 'references' / 'indexes' / 'btree.md').read_text()
        assert 'Source: https://example.com/docs/indexes' in first
        assert SQL in first
        sources = (root / 'references' / 'SOURCES.md').read_text()
        assert 'https://example.com/docs/vacuum' in sources
        assert 'unit 9: off topic' in sources
        evals = json.loads((root / 'evals' / 'evals.json').read_text())
        assert evals['skill'] == 'pg-best-practices'
        assert all({'id', 'prompt', 'assertions'} <= set(e) for e in evals['evals'])
        trig = json.loads((root / 'evals' / 'trigger-eval.json').read_text())
        assert {t['should_trigger'] for t in trig} == {True, False}
        assert not list(root.parent.glob('.*a2s-*'))

    def test_plan_skill_name_reaches_emit_and_verify(self, ws: Workspace) -> None:
        with ws.open_store() as st:
            st.set_meta('out', '')
        plan = json.loads(ws.plan_path.read_text())
        plan['skill_name'] = 'Renamed Skill'
        ws.plan_path.write_text(json.dumps(plan))
        assert run_cli(ws, 'emit') == 0
        skill = Path.cwd() / '.agents' / 'skills' / 'renamed-skill' / 'SKILL.md'
        assert skill.read_text().startswith('---\nname: renamed-skill\n')
        assert run_cli(ws, 'verify') == 0

    @pytest.mark.parametrize(
        ('front', 'expected'),
        [
            ('description: plain text', 'plain text'),
            ('description: "quoted"', 'quoted'),
            ("description: 'single'", 'single'),
            (
                'description: Use when the user says "make a skill"',
                'Use when the user says "make a skill"',
            ),
            ('description: first line\n  second line', 'first line second line'),
            ('description: >-\n  folded one\n  folded two', 'folded one folded two'),
            (
                'description: |\n  literal one\n  literal two\nname: x',
                'literal one literal two',
            ),
            ('name: x', None),
        ],
    )
    def test_frontmatter_description_forms(
        self, front: str, expected: str | None
    ) -> None:
        assert (
            emit_hub._frontmatter_description(f'---\n{front}\n---\nbody')[0] == expected
        )
        assert emit_hub._frontmatter_description('no frontmatter') == (
            None,
            'no frontmatter',
        )

    def test_put_refuses_paths_that_escape_the_stage(self, tmp_path: Path) -> None:
        stage = tmp_path / 'stage'
        stage.mkdir()
        for bad in ('../escape.md', str(tmp_path / 'abs.md')):
            with pytest.raises(ValueError, match='escapes'):
                stage_io._put(stage, bad, 'x')
        assert not (tmp_path / 'escape.md').exists()
        assert not (tmp_path / 'abs.md').exists()

    def test_authored_evals_pass_through_and_bad_json_fails_cleanly(
        self, ws: Workspace
    ) -> None:
        author(ws, '{"skill": "mine", "evals": []}', 'evals.json')
        assert run_cli(ws, 'emit') == 0
        assert (
            json.loads((skill_dir(ws) / 'evals' / 'evals.json').read_text())['skill']
            == 'mine'
        )
        author(ws, '{not json', 'evals.json')
        with pytest.raises(json.JSONDecodeError):
            run_cli(ws, 'emit', '--replace')
        assert 'mine' in (skill_dir(ws) / 'evals' / 'evals.json').read_text()

    def test_failed_swap_restores_the_previous_skill(
        self, ws: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert run_cli(ws, 'emit') == 0
        root = skill_dir(ws)
        before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
        real_rename = Path.rename

        def flaky(self: Path, target: Path) -> Path:
            if self.name.endswith('.a2s-stage'):
                raise OSError('disk full')
            return real_rename(self, target)

        monkeypatch.setattr(Path, 'rename', flaky)
        with pytest.raises(OSError, match='disk full'):
            run_cli(ws, 'emit', '--replace')
        monkeypatch.undo()
        assert {p: p.read_bytes() for p in root.rglob('*') if p.is_file()} == before
        assert not list(root.parent.glob('.*a2s-*'))

    def test_sources_md_summarizes_never_ingested_units_and_caps_drops(
        self, ws: Workspace
    ) -> None:
        plan = json.loads(ws.plan_path.read_text())
        plan['dropped'] = [
            {'id': 100 + i, 'reason': 'over standard budget (200000 tok)'}
            for i in range(500)
        ]
        plan['not_ingested'] = {'web': {'pending': 1700, 'skipped': 400}}
        ws.plan_path.write_text(json.dumps(plan))
        assert run_cli(ws, 'emit') == 0
        sources = (skill_dir(ws) / 'references' / 'SOURCES.md').read_text()
        assert 'web: 1700 pending, 400 skipped' in sources
        assert '... and 470 more (470 over standard budget)' in sources
        assert count(sources) < 2000

    def test_weak_quotes_warn_at_emit_without_blocking(
        self, ws: Workspace, capsys: pytest.CaptureFixture
    ) -> None:
        author(ws, hub(body_extra='\nIndex it (src: 1 "Use a B-tree index").\n'))
        assert run_cli(ws, 'emit') == 0
        assert 'quote-short' in capsys.readouterr().err

    def test_sources_md_labels_dropped_pages_that_were_never_fetched(
        self, ws: Workspace
    ) -> None:
        with ws.open_store() as st:
            pending = st.add_unit('web', 'https://example.com/docs/later')
        plan = json.loads(ws.plan_path.read_text())
        plan['dropped'] = [{'id': pending, 'reason': 'dropped: off goal'}]
        ws.plan_path.write_text(json.dumps(plan))
        assert run_cli(ws, 'emit') == 0
        sources = (skill_dir(ws) / 'references' / 'SOURCES.md').read_text()
        assert 'https://example.com/docs/later: dropped: off goal' in sources

    def test_missing_description_warns_at_emit_and_verify(
        self, ws: Workspace, capsys: pytest.CaptureFixture
    ) -> None:
        assert run_cli(ws, 'emit') == 0
        assert 'no description' in capsys.readouterr().err
        assert run_cli(ws, 'verify') == 0
        report = json.loads(ws.verify_path.read_text())
        assert any(f['rule'] == 'description-generic' for f in report['findings'])

    def test_authored_description_is_neither_warned_nor_flagged(
        self, ws: Workspace, capsys: pytest.CaptureFixture
    ) -> None:
        author(
            ws,
            hub().replace(
                DESC, 'Postgres indexing and vacuum guidance. Use when tuning queries.'
            ),
        )
        assert run_cli(ws, 'emit') == 0
        assert 'no description' not in capsys.readouterr().err
        assert run_cli(ws, 'verify') == 0
        report = json.loads(ws.verify_path.read_text())
        assert not any(f['rule'] == 'description-generic' for f in report['findings'])
