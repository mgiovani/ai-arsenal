import json

import pytest
from anything_to_skill import cli
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.plan import tree

from scripts.tests import a2s_plan_support
from scripts.tests.a2s_plan_support import (
    FIVE,
    FOUR,
    THREE,
    TWO,
    Corpus,
    covered_ids,
    files_of,
)

workspace = a2s_plan_support.workspace


QUICK_BUDGET = 50_000


STANDARD_BUDGET = 200_000


def test_user_drop_is_honoured_at_every_effort() -> None:
    c = override_corpus()
    for effort in ('quick', 'standard', 'complete'):
        plan = tree.build_plan(
            c.units,
            '',
            effort,
            {'annotate_only': True},
            texts=c.texts,
            user_drops={4: 'stale'},
        )
        assert {'id': 4, 'reason': 'dropped: stale'} in plan['dropped']
        assert FOUR not in covered_ids(plan)


def test_drop_and_undrop_commands_feed_the_plan(workspace: Workspace) -> None:
    base = ['--slug', 'demo', '--base', str(workspace.dir.parent)]
    assert (
        cli.main(
            ['drop', '2', 'https://x.dev/docs/api/p0.html', '--reason', 'stale', *base]
        )
        == 0
    )
    assert cli.main(['plan', *base]) == 0
    plan = json.loads(workspace.plan_path.read_text())
    reasons = {d['id']: d['reason'] for d in plan['dropped']}
    with workspace.open_store() as store:
        api0 = store.get_by_uri('https://x.dev/docs/api/p0.html')
    assert api0
    assert reasons == {2: 'dropped: stale', api0.id: 'dropped: stale'}
    assert cli.main(['undrop', '2', *base]) == 0
    assert cli.main(['plan', *base]) == 0
    assert [d['id'] for d in json.loads(workspace.plan_path.read_text())['dropped']] == [
        api0.id
    ]


def test_drop_refuses_unknown_pages_and_needs_a_reason(
    workspace: Workspace, capsys: pytest.CaptureFixture
) -> None:
    base = ['--slug', 'demo', '--base', str(workspace.dir.parent)]
    assert cli.main(['drop', '2', '9999', '--reason', 'x', *base]) == TWO
    assert '9999' in capsys.readouterr().err
    assert cli.main(['drop', '1', '--reason', 'seed', *base]) == TWO
    with workspace.open_store() as store:
        assert store.get_meta(tree.USER_DROPS_KEY) is None
    with pytest.raises(SystemExit):
        cli.main(['drop', '2', *base])


def test_dropped_pages_are_dropped_whatever_their_status() -> None:
    c = Corpus()
    for i in range(3):
        c.add(f'https://x.dev/a/p{i}', 1000)
    asr = c.add('https://x.dev/a/asr', status='needs_asr')
    pending = c.add('https://x.dev/a/pend', status='pending')
    c.add('https://x.dev/a/other', status='pending')
    plan = tree.build_plan(
        c.units,
        '',
        'complete',
        None,
        texts=c.texts,
        user_drops={1: 'stale', asr.id: 'off', pending.id: 'off'},
    )
    assert {d['id']: d['reason'] for d in plan['dropped']} == {
        1: 'dropped: stale',
        asr.id: 'dropped: off',
        pending.id: 'dropped: off',
    }
    assert plan['not_ingested'] == {'web': {'pending': 1}}
    assert plan['stats']['units_dropped'] == THREE
    assert plan['stats']['units_not_ingested'] == 1
    assert 1 not in covered_ids(plan)


def budget_corpus() -> Corpus:
    c = Corpus()
    for i in range(60):
        hint = {'llms': True} if i < FIVE else {}
        c.add(f'https://x.dev/s{i % 6}/p{i}', 5000, hint=hint)
    return c


def kept_tokens(plan: dict) -> int:
    return sum(f['tokens'] for f in files_of(plan))


def test_effort_tiers_bound_the_corpus() -> None:
    c = budget_corpus()
    quick = c.plan('quick')
    standard = c.plan('standard')
    complete = c.plan('complete')
    assert kept_tokens(quick) <= QUICK_BUDGET * 1.1
    assert kept_tokens(quick) < kept_tokens(standard) <= STANDARD_BUDGET * 1.1
    assert kept_tokens(standard) < kept_tokens(complete)
    assert len(set(covered_ids(complete))) == len(c.units)
    assert all(d['reason'].startswith('over ') for d in quick['dropped'])


def test_budget_prefers_llms_txt_pages() -> None:
    c = budget_corpus()
    kept = set(covered_ids(c.plan('quick')))
    assert {1, 2, 3, 4, 5} <= kept


def override_corpus() -> Corpus:
    c = Corpus()
    for i in range(20):
        c.add(f'https://x.dev/guide/p{i}', 1500)
    return c


def test_judge_drop_section_and_kind_apply() -> None:
    c = override_corpus()
    ov = {
        'annotate_only': False,
        'drop': [{'id': 3, 'reason': 'off topic'}],
        'section': {'4': 'ops', '6': 'ops', '7': 'ops'},
        'kind': {'5': 'tutorial'},
    }
    plan = c.plan('standard', ov)
    assert {'id': 3, 'reason': 'judge: off topic'} in plan['dropped']
    assert THREE not in covered_ids(plan)
    five = next(f for f in files_of(plan) if FIVE in f['units'])
    assert five['kind'] == 'tutorial'
    ops = next(sec for sec in plan['sections'] if sec['slug'] == 'ops')
    assert {u for f in ops['files'] for u in f['units']} == {4, 6, 7}


def test_annotate_only_and_complete_effort_ignore_drops() -> None:
    c = override_corpus()
    drop = {'drop': [{'id': 3, 'reason': 'off topic'}], 'kind': {'5': 'example'}}
    for effort, ov in (('standard', {**drop, 'annotate_only': True}), ('complete', drop)):
        plan = c.plan(effort, ov)
        assert THREE in covered_ids(plan), effort
    kind = next(
        f
        for f in files_of(c.plan('standard', {**drop, 'annotate_only': True}))
        if FIVE in f['units']
    )['kind']
    assert kind == 'example'
