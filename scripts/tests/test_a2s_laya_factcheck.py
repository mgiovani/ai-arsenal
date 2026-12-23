import json
from pathlib import Path
from typing import Any

import pytest
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.laya import client, factcheck

from scripts.tests import a2s_laya_support
from scripts.tests.a2s_laya_support import (
    MIN_WORD,
    NEGATED_LINE,
    Install,
    build_workspace,
)

fake = a2s_laya_support.fake


PASSAGE = (
    'Autovacuum runs automatically. The default is to keep it enabled for all tables.'
)


def support_policy(state: str, q: dict[str, Any]) -> str | None:
    # Ideal model: 'not' must agree across both.
    if q['criteria'] and 'passage' in next(iter(q['criteria'].values())).lower():
        claim, _, passage = state.partition('\nPassage: ')
        same = (' not ' in claim) == (' not ' in passage)
        return factcheck.SUPPORT[0 if same else 1]
    if q['name'] == 'q' and 'file' in next(iter(q['criteria'].values())).lower():
        desc, _, file_text = state.partition('\nFile: ')
        ok = any(
            w in file_text.lower() for w in desc.lower().split() if len(w) > MIN_WORD
        )
        return factcheck.MATCH[0 if ok else 1]
    return None


def write_authored(ws: Workspace, name: str, text: str) -> None:
    path = ws.authored_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def factcheck_workspace(tmp_path: Path) -> Workspace:
    return build_workspace(
        tmp_path,
        [('https://x.dev/docs/vacuum', 'Vacuum', PASSAGE)],
        {
            'sections': [
                {
                    'slug': 'maintenance',
                    'title': 'Maintenance',
                    'files': [{'path': 'maintenance/vacuum.md', 'units': [1]}],
                }
            ]
        },
    )


def set_summary(ws: Workspace, summary: str) -> None:
    plan = json.loads(ws.plan_path.read_text('utf-8'))
    plan['sections'][0]['files'][0]['summary'] = summary
    ws.plan_path.write_text(json.dumps(plan), encoding='utf-8')


def test_support_check_flags_a_negated_claim_with_a_real_quote(
    tmp_path: Path, fake: Install
) -> None:
    ws = factcheck_workspace(tmp_path)
    write_authored(
        ws,
        'best-practices.md',
        '# Tips\n\n'
        'Autovacuum is on by default (src: 1 "keep it enabled for all tables").\n'
        'Autovacuum is not on by default (src: 1 "keep it enabled for all tables").\n',
    )
    fake(support_policy)
    findings = factcheck.run(ws)
    flagged = [f for f in findings if f.rule == 'laya-support']
    assert len(flagged) == 1
    assert flagged[0].line == NEGATED_LINE
    assert 'not on by default' in flagged[0].message
    assert {f.severity for f in findings} == {'warn'}


def test_order_disagreement_is_reported_not_flagged(
    tmp_path: Path, fake: Install
) -> None:
    ws = factcheck_workspace(tmp_path)
    write_authored(ws, 'best-practices.md', 'It is on (src: 1 "keep it enabled").\n')
    fake(lambda _s, _q: 'A')
    assert factcheck.run(ws) == []
    laya = json.loads(ws.verify_path.read_text('utf-8'))['laya']
    assert laya['order_agreement'] == 0.0
    assert laya['checks'] == 1


def test_quote_that_is_not_in_the_unit_is_left_to_the_quote_scanner(
    tmp_path: Path, fake: Install
) -> None:
    ws = factcheck_workspace(tmp_path)
    write_authored(ws, 'best-practices.md', 'Claim here (src: 1 "never said this").\n')
    router = fake(support_policy)
    assert factcheck.run(ws) == []
    assert router.calls == []


def test_unsourced_sentences_are_attributed_or_flagged(
    tmp_path: Path, fake: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = factcheck_workspace(tmp_path)
    write_authored(
        ws,
        'SKILL.md',
        '---\nname: x\n---\n\n# Hub\n\n'
        'Autovacuum runs automatically on every table in the database.\n'
        'Autovacuum is not enabled for any table in the database at all.\n',
    )

    def embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(client, 'embed_fn', lambda: embed)
    fake(support_policy)
    rules = {f.rule for f in factcheck.run(ws)}
    assert rules == {'laya-attributed', 'laya-unsupported'}


def test_a_supporting_chunk_among_the_nearest_three_clears_the_sentence(
    tmp_path: Path, fake: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = [
        ('https://x.dev/docs/a', 'A', 'Autovacuum is not run on this page at all.'),
        ('https://x.dev/docs/b', 'B', 'Autovacuum runs on every table by default.'),
        ('https://x.dev/docs/c', 'C', 'Autovacuum is not tuned on this page either.'),
    ]
    ws = build_workspace(tmp_path, pages)
    write_authored(
        ws,
        'SKILL.md',
        '---\nname: x\n---\n\n# Hub\n\n'
        'Autovacuum runs automatically on every table in the database.\n',
    )
    # Equal vectors: corpus order, wrong one first.
    monkeypatch.setattr(
        client, 'embed_fn', lambda: lambda texts: [[1.0, 0.0]] * len(texts)
    )
    fake(support_policy)
    assert {f.rule for f in factcheck.run(ws)} == {'laya-attributed'}


def test_routing_and_index_rows_are_checked(
    tmp_path: Path, fake: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = factcheck_workspace(tmp_path)
    write_authored(
        ws,
        'SKILL.md',
        '| When | Read |\n|---|---|\n'
        '| Tuning autovacuum | references/maintenance/vacuum.md |\n'
        '| Designing partitions | references/maintenance/vacuum.md |\n',
    )
    set_summary(ws, 'Autovacuum defaults and tuning')
    monkeypatch.setattr(client, 'embed_fn', lambda: lambda t: [[1.0] for _ in t])
    fake(support_policy)
    findings = factcheck.run(ws)
    routing = [f for f in findings if f.rule == 'laya-routing']
    assert [f.line for f in routing] == [4]
    assert not [f for f in findings if f.rule == 'laya-index']


def test_split_plan_file_is_checked_against_its_own_slice(tmp_path: Path) -> None:
    ws = factcheck_workspace(tmp_path)
    with ws.open_store() as store:
        text = store.read_markdown(1)
        cut = len(text) // 2
        entry = {'units': [1], 'parts': [{'unit': 1, 'start': cut, 'end': len(text)}]}
        assert factcheck._plan_text(store, entry) == text[cut:]  # noqa: SLF001


def test_mislabelled_index_row_is_flagged(tmp_path: Path, fake: Install) -> None:
    ws = factcheck_workspace(tmp_path)
    set_summary(ws, 'Replication topologies')
    fake(support_policy)
    assert [f.rule for f in factcheck.run(ws)] == ['laya-index']


def test_verify_json_is_merged_and_authored_files_are_untouched(
    tmp_path: Path, fake: Install
) -> None:
    ws = factcheck_workspace(tmp_path)
    body = 'Autovacuum is not on by default (src: 1 "keep it enabled for all tables").\n'
    write_authored(ws, 'best-practices.md', body)
    ws.verify_path.write_text(json.dumps({'hard_fails': 0}), encoding='utf-8')
    fake(support_policy)
    factcheck.run(ws)
    data = json.loads(ws.verify_path.read_text('utf-8'))
    assert data['hard_fails'] == 0
    assert data['laya']['flags'][0]['rule'] == 'laya-support'
    assert (ws.authored_dir / 'best-practices.md').read_text('utf-8') == body


def test_factcheck_skips_with_warning_when_laya_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = factcheck_workspace(tmp_path)

    def missing() -> None:
        raise client.LayaUnavailableError('offline')

    monkeypatch.setattr(client, 'get_router', missing)
    assert factcheck.run(ws) == []
    assert 'skipped' in capsys.readouterr().err
    assert 'offline' in json.loads(ws.verify_path.read_text('utf-8'))['laya']['skipped']


def testprose_lines_skip_frontmatter_fences_and_headings(tmp_path: Path) -> None:
    path = tmp_path / 'a.md'
    path.write_text('---\nname: x\n---\n# H\n```\ncode line\n```\nreal prose\n', 'utf-8')
    assert factcheck.prose_lines(path) == [(8, 'real prose')]
