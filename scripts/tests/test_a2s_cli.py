import io
import json
import sys
from pathlib import Path

import pytest
from anything_to_skill import cli
from anything_to_skill.core.models import MAX_ERRORS, RunSummary
from anything_to_skill.core.workspace import Workspace

from scripts.tests.a2s_core_support import THREE, TWO


def test_cli_init_seed_status_estimate(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = str(tmp_path / '.cc-arsenal' / 'a2s')
    doc = tmp_path / 'notes'
    doc.mkdir()
    code = cli.main(['init', 'pg', '--base', base, '--goal', 'psql', '--effort', 'quick'])
    assert code == 0
    assert json.loads(capsys.readouterr().out)['slug'] == 'pg'

    monkeypatch.setattr(
        sys,
        'stdin',
        io.StringIO('https://a.test/docs#frag\n# c\n\nnot a url\n'),
    )
    code = cli.main(
        [
            'seed',
            '--base',
            base,
            '--slug',
            'pg',
            str(doc),
            'https://youtu.be/x',
            '--urls',
            '-',
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert (code, out['added'], out['rejected']) == (0, THREE, ['not a url'])

    cli.main(['seed', '--base', base, 'https://a.test/docs'])
    assert json.loads(capsys.readouterr().out)['existing'] == 1

    with Workspace.find('pg', Path(base)).open_store() as s:
        uris = {u.uri: u for u in s.units()}
        assert 'https://a.test/docs' in uris
        assert uris['https://a.test/docs'].kind == 'seed'
        assert uris[str(doc.resolve())].source == 'local'
        wid = s.add_unit('web', 'https://a.test/p1')
        s.finish(wid, 'x' * 400)
        s.log_throttle('a.test', '429', status=429, wait=3)
        s.add_unit('web', 'https://a.test/p2')

    assert cli.main(['status', '--base', base, '--json']) == 0
    status = json.loads(capsys.readouterr().out)
    assert status['sources']['web']['by_status']['done'] == 1
    assert status['sources']['web']['tokens'] == 100  # noqa: PLR2004
    assert status['throttle']['per_host'] == {'a.test': {'429': 1}}
    assert status['effort'] == 'quick'

    assert cli.main(['estimate', '--base', base, '--json']) == 0
    est = json.loads(capsys.readouterr().out)
    web = est['sources']['web']
    assert (web['done'], web['pending'], web['avg_tokens']) == (1, 1, 100)
    assert web['corpus_tokens'] == 200  # noqa: PLR2004
    assert est['token_budget'] == 50_000  # noqa: PLR2004
    assert est['projected_llm_tokens']['total'] > 0
    assert any('Laya' in d for d in est['first_run_downloads'])

    assert cli.main(['status', '--base', base]) == 0
    assert 'web:' in capsys.readouterr().out


def test_estimate_projects_what_the_effort_budget_will_fetch(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    ws = Workspace.create('pg', base=tmp_path)
    with ws.open_store() as s:
        s.set_meta('effort', 'quick')
        s.finish(s.add_unit('web', 'https://a.test/done'), 'x' * 40_000)
        for i in range(400):
            s.add_unit('web', f'https://a.test/p{i}')

    def estimate(*extra: str) -> dict:
        cli.main(['estimate', '--base', str(tmp_path), '--slug', 'pg', '--json', *extra])
        return json.loads(capsys.readouterr().out)

    capped = estimate()
    assert capped['uncapped_tokens'] == 10_000 + 400 * 10_000
    assert capped['fetched_tokens'] == 10_000  # noqa: PLR2004
    assert (capped['pending'], capped['will_fetch']) == (400, 4)
    assert capped['corpus_tokens'] == 50_000  # noqa: PLR2004
    assert capped['capped_by'] == ['budget']
    limited = estimate('--max-pages', '3')
    assert (limited['will_fetch'], limited['capped_by']) == (3, ['max_pages'])
    assert limited['corpus_tokens'] == 40_000  # noqa: PLR2004
    assert cli.main(['estimate', '--base', str(tmp_path), '--slug', 'pg']) == 0
    assert 'crawl stops at budget 50000' in capsys.readouterr().out


def test_estimate_and_requeue_honor_drops(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    ws = Workspace.create('pg', base=tmp_path)
    with ws.open_store() as s:
        done = s.add_unit('web', 'https://a.test/done')
        s.finish(done, 'x' * 40_000)
        for i in range(4):
            s.add_unit('web', f'https://a.test/p{i}')
        video = s.add_unit('youtube', 'https://youtu.be/v1', kind='video')
        s.mark(video, 'needs_asr')
    base = ['--base', str(tmp_path), '--slug', 'pg']

    def web() -> dict:
        cli.main(['estimate', '--json', *base])
        return json.loads(capsys.readouterr().out)['sources']['web']

    before = web()
    assert (before['done'], before['pending'], before['done_tokens']) == (1, 4, 10_000)
    assert cli.main(['drop', str(done), 'https://a.test/p0', '--reason', 'x', *base]) == 0
    capsys.readouterr()
    after = web()
    assert (after['done'], after['pending'], after['done_tokens']) == (0, 3, 0)
    cli.main(['status', '--json', *base])
    assert json.loads(capsys.readouterr().out)['corpus_tokens'] == 0

    assert cli.main(['requeue', 'https://youtu.be/v1', '--status', 'pending', *base]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {
        'requeued': [video],
        'status': 'pending',
    }
    with ws.open_store() as s:
        assert s.get(video).status == 'pending'
    assert cli.main(['requeue', '999', *base]) == TWO
    assert '999' in capsys.readouterr().err


def test_cli_detect_prints_routes(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert (
        cli.main(
            [
                'detect',
                '--json',
                'https://youtu.be/a',
                'https://a.test',
                'nothing',
                str(tmp_path),
            ]
        )
        == 0
    )
    rows = json.loads(capsys.readouterr().out)
    assert [r['source'] for r in rows] == ['youtube', 'web', None, 'local']


def test_cli_reports_missing_workspace(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert cli.main(['status', '--base', str(tmp_path / 'none')]) == TWO
    assert 'run init first' in capsys.readouterr().err


def test_cli_plan_and_verify_dispatch_on_empty_workspace(tmp_path: Path) -> None:
    base = str(tmp_path / '.cc-arsenal' / 'a2s')
    cli.main(['init', 'pg', '--base', base])
    assert cli.main(['plan', '--base', base]) == 0
    assert cli.main(['verify', '--base', base]) == TWO


def test_cli_seed_rejects_urls_with_userinfo(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    base = str(tmp_path / '.cc-arsenal' / 'a2s')
    cli.main(['init', 'pg', '--base', base])
    capsys.readouterr()
    cli.main(['seed', '--slug', 'pg', '--base', base, 'https://u:pw@docs.test/a'])
    out = json.loads(capsys.readouterr().out)
    assert out['added'] == 0
    assert out['rejected'] == ['https://docs.test/a']


def test_run_summary_notes_dedupe_and_cap() -> None:
    summary = RunSummary()
    for i in range(MAX_ERRORS * 2):
        summary.note(f'e{i % (MAX_ERRORS + 5)}')
    assert len(summary.errors) == MAX_ERRORS
    assert len(set(summary.errors)) == MAX_ERRORS
