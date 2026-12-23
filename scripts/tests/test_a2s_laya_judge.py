import argparse
import json
from pathlib import Path
from typing import Any

import pytest
from anything_to_skill.laya import client, judge

from scripts.tests import a2s_laya_support
from scripts.tests.a2s_laya_support import (
    Install,
    build_workspace,
)

fake = a2s_laya_support.fake


def judge_policy(state: str, q: dict[str, Any]) -> str | None:
    crit = q['criteria']
    if q['name'] == 'on_topic':
        return judge.ON_TOPIC[1] if 'cooking' in state else judge.ON_TOPIC[0]
    if q['name'] == 'kind':
        return (
            judge.KINDS['tutorial'] if '/tutorial/' in state else judge.KINDS['reference']
        )
    if q['name'] == 'cohesive':
        return judge.COHESIVE[0]
    return next(v for v in crit.values() if 'Indexing' in v)


PAGES = [
    (f'https://x.dev/tutorial/p{i}', f'Page {i}', f'postgres indexing guide {i}')
    for i in range(6)
] + [('https://x.dev/blog/cake', 'Cake', 'cooking pasta at home')]


def test_judge_writes_judge_json_with_drop_and_kinds(
    tmp_path: Path, fake: Install
) -> None:
    ws = build_workspace(tmp_path, PAGES)
    fake(judge_policy)
    assert judge.run(ws, argparse.Namespace(tau=0.8)) == 0
    out = json.loads(ws.judge_path.read_text('utf-8'))
    assert out['annotate_only'] is False
    assert out['agreement'] == 1.0
    assert [d['id'] for d in out['drop']] == [7]
    assert out['kind']['1'] == 'tutorial'
    assert out['kind']['7'] == 'reference'


def test_keyword_hit_protects_an_off_topic_page(tmp_path: Path, fake: Install) -> None:
    pages = [
        *PAGES[:6],
        ('https://x.dev/blog/cake', 'Cake', 'cooking with postgres indexing'),
    ]
    ws = build_workspace(tmp_path, pages)
    fake(judge_policy)
    judge.run(ws, argparse.Namespace(tau=0.8))
    out = json.loads(ws.judge_path.read_text('utf-8'))
    assert out['drop'] == []
    assert 'keywords' in out['deferred'][0]['note']


def test_a_goal_too_short_for_keywords_never_authorizes_a_drop(
    tmp_path: Path, fake: Install
) -> None:
    ws = build_workspace(tmp_path, PAGES)
    with ws.open_store() as store:
        store.set_meta('goal', 'AI')
    fake(judge_policy)
    judge.run(ws, argparse.Namespace(tau=0.8))
    assert json.loads(ws.judge_path.read_text('utf-8'))['drop'] == []


def test_calibration_downgrades_to_annotate_only(tmp_path: Path, fake: Install) -> None:
    ws = build_workspace(tmp_path, PAGES)

    def biased_kind(state: str, q: dict[str, Any]) -> str | None:
        return 'A' if q['name'] == 'kind' else judge_policy(state, q)

    fake(biased_kind)
    judge.run(ws, argparse.Namespace(tau=0.8))
    out = json.loads(ws.judge_path.read_text('utf-8'))
    assert out['annotate_only'] is True
    assert out['agreement'] < judge.MIN_AGREEMENT
    assert out['drop'] == []
    assert out['kind'] == {}


def test_consistently_wrong_kind_answers_trip_the_guard(
    tmp_path: Path, fake: Install
) -> None:
    ws = build_workspace(tmp_path, PAGES)

    def wrong_but_steady(state: str, q: dict[str, Any]) -> str | None:
        return judge.KINDS['example'] if q['name'] == 'kind' else judge_policy(state, q)

    fake(wrong_but_steady)
    judge.run(ws, argparse.Namespace(tau=0.8))
    out = json.loads(ws.judge_path.read_text('utf-8'))
    assert out['order_agreement'] == 1.0
    assert out['agreement'] == 0.0
    assert out['annotate_only'] is True


def test_guard_is_unmeasured_without_url_typed_pages(
    tmp_path: Path, fake: Install
) -> None:
    pages = [(f'https://x.dev/misc/{i}', 'm', 'postgres indexing') for i in range(8)]
    ws = build_workspace(tmp_path, pages)
    fake(judge_policy)
    judge.run(ws, argparse.Namespace(tau=0.8))
    out = json.loads(ws.judge_path.read_text('utf-8'))
    assert out['agreement'] is None
    assert out['annotate_only'] is True


def test_calibration_prefers_url_typed_pages(tmp_path: Path) -> None:
    pages = [
        (f'https://x.dev/misc/{i}', 'm', 'postgres indexing') for i in range(30)
    ] + PAGES
    ws = build_workspace(tmp_path, pages)
    with ws.open_store() as store:
        units = store.units(status='done')
    sample = judge.calibration_sample(units)
    assert {u.uri for u in sample} <= {u.uri for u in units if '/tutorial/' in u.uri}


def test_section_question_only_for_orphans_from_the_plan(
    tmp_path: Path, fake: Install
) -> None:
    plan = {
        'sections': [
            {'slug': 'indexing', 'title': 'Indexing', 'files': [{'units': [1]}]},
            {'slug': 'general', 'title': 'General', 'files': [{'units': [2]}]},
        ]
    }
    ws = build_workspace(tmp_path, PAGES[:6], plan)
    router = fake(judge_policy)
    judge.run(ws, argparse.Namespace(tau=0.8))
    asked = [(c[0]['request'], 'section' in c[1]) for c in router.calls]
    assert {'Page 0' in s for s, has in asked if has} == {False}
    assert any('Page 1' in s and has for s, has in asked)
    out = json.loads(ws.judge_path.read_text('utf-8'))
    assert out['section'] == {'2': 'indexing'}


def test_video_leftovers_are_orphans_like_general(tmp_path: Path) -> None:
    plan = {
        'sections': [
            {'slug': 'indexing', 'title': 'Indexing', 'files': [{'units': [1]}]},
            {'slug': 'videos', 'title': 'Videos', 'files': [{'units': [2]}]},
        ]
    }
    ws = build_workspace(tmp_path, PAGES[:6], plan)
    named, orphans = judge._section_options(ws)  # noqa: SLF001
    assert named == [('indexing', 'Indexing')]
    assert orphans == {2}


def test_judge_skips_pages_the_user_dropped(tmp_path: Path, fake: Install) -> None:
    ws = build_workspace(tmp_path, PAGES)
    with ws.open_store() as store:
        store.set_meta('dropped_units', {'7': 'off goal', '1': 'stale'})
    fake(judge_policy)
    assert judge.run(ws, argparse.Namespace(tau=0.8)) == 0
    out = json.loads(ws.judge_path.read_text('utf-8'))
    assert out['drop'] == []
    assert sorted(out['kind'], key=int) == ['2', '3', '4', '5', '6']


def test_judge_skips_with_warning_when_laya_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = build_workspace(tmp_path, PAGES[:1])

    def missing() -> None:
        raise client.LayaUnavailableError('no laya')

    monkeypatch.setattr(client, 'get_router', missing)
    assert judge.run(ws, argparse.Namespace(tau=0.8)) == 0
    assert 'skipped' in capsys.readouterr().err
    assert not ws.judge_path.exists()


def test_judge_main_finds_the_workspace(tmp_path: Path, fake: Install) -> None:
    build_workspace(tmp_path, PAGES[:1])
    fake(judge_policy)
    assert judge.main(['--base', str(tmp_path)]) == 0
