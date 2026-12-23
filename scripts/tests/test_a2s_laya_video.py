import argparse
import hashlib
import json
import sys
import warnings
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from anything_to_skill.core.workspace import Ctx, Workspace
from anything_to_skill.emit import sources_md
from anything_to_skill.laya import brain, client
from anything_to_skill.sources.youtube import ranking, run as yt_run

from scripts.tests import a2s_laya_support
from scripts.tests.a2s_laya_support import Install

fake = a2s_laya_support.fake


PAIR = 2


VIDEOS = [
    {'id': 'a', 'url': 'u/a', 'title': 'Cat compilation', 'duration': 300},
    {
        'id': 'b',
        'url': 'u/b',
        'title': 'B-tree index internals',
        'description': 'How\nindexes work',
        'duration': 1800,
        'upload_date': '20240102',
    },
    {'id': 'c', 'url': 'u/c', 'title': 'Vacuum and bloat'},
]


def video_policy(state: str, _q: dict[str, Any]) -> str | None:
    on_topic = 'B-tree' in state
    return brain.VIDEO_ON_TOPIC[0 if on_topic else 1]


def yt_ctx(tmp_path: Path, goal: str = 'index tuning') -> Ctx:
    ws = Workspace.create('v', tmp_path)
    store = ws.open_store()
    store.set_meta('goal', goal)
    return Ctx.open(ws, store)


def brain_args(brain: str = 'laya') -> argparse.Namespace:
    return argparse.Namespace(brain=brain)


def test_video_ranker_asks_one_two_option_title_question_per_video(
    fake: Install,
) -> None:
    router = fake(video_policy)
    scores, agreed = brain.LayaVideoRanker('index tuning').score(VIDEOS, [0, 0, 0])
    judged = [s if s is not None else -1.0 for s in scores]
    assert judged.index(max(judged)) == 1
    assert all(agreed)
    states = [c[0]['request'] for c in router.calls]
    assert 'title: B-tree index internals' in states[2]
    assert states[4].startswith('Video title: Vacuum and bloat')


def test_video_ranker_judges_evidence_texts_with_the_same_two_option_question(
    fake: Install,
) -> None:
    router = fake(video_policy)
    texts = [
        'Video title: X\nDescription: B-tree pages',
        'Video title: Y\nChapters: cats',
    ]
    high, low = brain.LayaVideoRanker('index tuning').judge(texts)
    assert high > low
    assert len(router.calls) == 2 * len(texts)
    assert router.calls[0][0]['request'] == f'{texts[0]}\nTopic: index tuning'
    assert router.calls[0][1]['video']['instructions'] == brain.VIDEO_INSTRUCTIONS


CHANNEL_GOAL = (
    'AI fundamentals: how large language models work, tokens, context windows, agents'
)


AI_TITLE = ('context window', 'token', 'agent', 'llm')


def channel_listing() -> list[dict]:
    path = Path(__file__).parent / 'fixtures' / 'anything_to_skill' / 'youtube'
    entries = json.loads((path / 'channel_listing.json').read_text('utf-8'))
    return [{**e, 'url': f'https://www.youtube.com/watch?v={e["id"]}'} for e in entries]


def channel_policy(state: str, _q: dict[str, Any]) -> str:
    title = state.split('title: ')[1].split('\n')[0].lower()
    return brain.VIDEO_ON_TOPIC[0 if any(w in title for w in AI_TITLE) else 1]


def test_channel_ranking_judges_keyword_hits_even_when_embeddings_miss_them(
    fake: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    router = fake(channel_policy)

    def unrelated_embeddings(texts: list[str]) -> list[list[float]]:
        return [list(hashlib.sha256(t.encode()).digest()[:8]) for t in texts]

    monkeypatch.setattr(client, 'embed_fn', lambda: unrelated_embeddings)
    monkeypatch.setattr(brain, 'CANDIDATES_PER_SIGNAL', 10)
    entries = channel_listing()
    chosen, record = ranking.rank(
        entries, CHANNEL_GOAL, 5, brain.LayaVideoRanker(CHANNEL_GOAL)
    )
    titles = [e['title'] for e, _ in chosen]
    assert any('context windows' in t for t in titles)
    assert any('LLM tokens' in t for t in titles)
    assert not any('TypeScript' in t for t in titles)
    assert 0 < record['judged'] < len(entries)
    assert all(row['laya'] > 0 for row in record['chosen'] + record['skipped'])
    # Neutral two-option questions, asked in both orders.
    assert all(len(q['criteria']) == PAIR for _, qs in router.calls for q in qs.values())
    assert len(router.calls) == 2 * record['judged']


def test_unjudged_videos_are_scored_neutral_never_zero() -> None:
    class Partial:
        def score(self, _entries: list[dict], _hits: list[int]) -> tuple[list, list]:
            return [None, 0.1, 0.9], [False, True, True]

    _, record = ranking.rank(VIDEOS, 'zzz', 3, Partial())
    by_id = {r['id']: r for r in record['chosen']}
    assert by_id['a']['laya'] == ranking.UNJUDGED_LAYA
    assert by_id['a']['score'] > by_id['b']['score']


def test_keyword_selection_matches_word_starts_not_substrings() -> None:
    entries = [{'title': 'Barcode scanner'}, {'title': 'Code review tips'}]
    assert [e['title'] for e, _ in ranking.select(entries, 'code', 5)] == [
        'Code review tips'
    ]


def test_router_load_hides_the_uncalibrated_bucket_warning_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Router:
        def __init__(self, **_kw: object) -> None: ...

        def load(self, _name: str) -> None:
            warnings.warn(
                'laya: this checkpoint ships invalid temperatures or values',
                RuntimeWarning,
                stacklevel=2,
            )
            warnings.warn('something else', RuntimeWarning, stacklevel=2)

    monkeypatch.setitem(sys.modules, 'laya', SimpleNamespace(Router=Router))
    client.get_router.cache_clear()
    with pytest.warns(RuntimeWarning, match='something else') as seen:
        client.get_router()
    assert [str(w.message) for w in seen] == ['something else']
    client.get_router.cache_clear()


def test_rank_blends_keywords_and_records_chosen_and_skipped(fake: Install) -> None:
    fake(lambda _s, _q: None)  # No model opinion: keywords must still order.
    ranker = brain.LayaVideoRanker('g')
    chosen, record = ranking.rank(VIDEOS, 'B-tree index', 1, ranker)
    assert [e['id'] for e, _ in chosen] == ['b']
    assert record['candidates'] == len(VIDEOS)
    assert [r['id'] for r in record['chosen']] == ['b']
    assert [r['id'] for r in record['skipped']] == ['a', 'c']
    assert record['skipped_total'] == len(VIDEOS) - 1
    assert record['chosen'][0]['keywords'] > 0
    assert record['chosen'][0]['score'] > record['skipped'][0]['score']


def test_choose_ranks_with_laya_and_stores_the_ranking(
    fake: Install, tmp_path: Path
) -> None:
    fake(video_policy)
    ctx = yt_ctx(tmp_path, goal='zzz')
    seed = ctx.store.get(ctx.store.add_unit('youtube', 'https://y/c', kind='seed'))
    picked = yt_run.choose(ctx, brain_args(), yt_run.RunSummary(), seed, VIDEOS, 1)
    assert [e['id'] for e, _ in picked] == ['b']
    stored = ctx.store.get_meta('youtube.ranking')['https://y/c']
    assert stored['method'] == 'laya'
    assert stored['chosen'][0]['id'] == 'b'


def test_choose_skips_laya_when_the_listing_fits_the_cap(
    fake: Install, tmp_path: Path
) -> None:
    router = fake(video_policy)
    ctx = yt_ctx(tmp_path)
    seed = ctx.store.get(ctx.store.add_unit('youtube', 'https://y/c', kind='seed'))
    yt_run.choose(ctx, brain_args(), yt_run.RunSummary(), seed, VIDEOS, len(VIDEOS))
    assert not router.calls
    assert ctx.store.get_meta('youtube.ranking') is None


def test_choose_falls_back_to_keywords_when_laya_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def missing() -> None:
        raise client.LayaUnavailableError('no laya')

    monkeypatch.setattr(client, 'get_router', missing)
    ctx = yt_ctx(tmp_path, goal='vacuum')
    seed = ctx.store.get(ctx.store.add_unit('youtube', 'https://y/c', kind='seed'))
    summary = yt_run.RunSummary()
    yt_run.choose(ctx, brain_args(), summary, seed, VIDEOS, 1)
    picked = yt_run.choose(ctx, brain_args(), summary, seed, VIDEOS, 1)
    assert [e['id'] for e, _ in picked] == ['c']
    assert capsys.readouterr().err.count('unavailable') == 1
    assert ctx.store.get_meta('youtube.ranking') is None


def test_choose_falls_back_to_keywords_when_ranking_raises(
    fake: Install, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    router = fake(video_policy)
    ctx = yt_ctx(tmp_path, goal='vacuum')
    seed = ctx.store.get(ctx.store.add_unit('youtube', 'https://y/c', kind='seed'))

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError('torch died')

    monkeypatch.setattr(router, 'predict', boom)
    summary = yt_run.RunSummary()
    picked = yt_run.choose(ctx, brain_args(), summary, seed, VIDEOS, 1)
    assert [e['id'] for e, _ in picked] == ['c']
    assert any('ranking failed' in e for e in summary.errors)


def test_choose_never_uses_laya_under_the_rules_brain(
    fake: Install, tmp_path: Path
) -> None:
    router = fake(video_policy)
    ctx = yt_ctx(tmp_path)
    seed = ctx.store.get(ctx.store.add_unit('youtube', 'https://y/c', kind='seed'))
    yt_run.choose(ctx, brain_args('rules'), yt_run.RunSummary(), seed, VIDEOS, 1)
    assert not router.calls


def test_sources_md_lists_kept_and_skipped_videos() -> None:
    row = {
        'id': 'a',
        'title': 'Cat compilation',
        'score': 0.12,
        'laya': 0.1,
        'keywords': 0,
    }
    top = {**row, 'id': 'b', 'title': 'B-tree internals', 'score': 0.9}
    record = {'candidates': 2, 'chosen': [top], 'skipped': [row]}
    text = '\n'.join(sources_md.ranking_lines({'https://y/c': record}))
    assert '1 of 2 videos kept' in text
    assert '- kept 0.9: B-tree internals' in text
    assert '- skipped 0.12: Cat compilation' in text
    assert sources_md.ranking_lines({}) == []
    read = {**top, 'meta': 0.8, 'transcript': 0.7}
    deep = '\n'.join(
        sources_md.ranking_lines(
            {
                'https://y/c': {
                    **record,
                    'chosen': [read],
                    'funnel': {
                        'meta': {'asked': 2, 'scored': 2},
                        'transcripts': {'asked': 1, 'scored': 1},
                        'throttled': 'transcripts',
                    },
                }
            }
        )
    )
    assert (
        '- kept 0.9 (title 0.1, description 0.8, transcript 0.7): B-tree internals'
        in deep
    )
    assert '2 on description and chapters, 1 on captions; transcripts throttled' in deep
    cut = '\n'.join(sources_md.ranking_lines({'https://y/c': record}, frozenset({'b'})))
    assert '0 of 2 videos kept' in cut
    assert '- dropped 0.9: B-tree internals' in cut
