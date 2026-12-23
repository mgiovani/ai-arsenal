from typing import Any

import pytest
from anything_to_skill.laya import brain, client
from anything_to_skill.sources.web.frontier import Link

from scripts.tests import a2s_laya_support
from scripts.tests.a2s_laya_support import CONFIDENT, Install

fake = a2s_laya_support.fake


LINKS = [
    Link('https://x.dev/docs/indexes', 'B-tree indexes', 'Indexing'),
    Link('https://x.dev/careers', 'Jobs', 'Footer'),
    Link('https://x.dev/docs/planner', 'Query planner', 'Performance'),
]


def page_policy(state: str, _q: dict[str, Any]) -> str:
    return brain.PAGE_MATCH[0 if 'B-tree' in state else 1]


def test_scorer_ranks_the_relevant_link_first(fake: Install) -> None:
    fake(page_policy)
    scores = brain.LayaScorer('index tuning').score('index tuning', 'Docs', 'Docs', LINKS)
    assert scores == pytest.approx([CONFIDENT, 1 - CONFIDENT, 1 - CONFIDENT])


def test_scorer_asks_each_link_alone_as_a_neutral_two_option_pair(fake: Install) -> None:
    router = fake(page_policy)
    brain.LayaScorer('g').score('g', 'Docs', 'Docs', LINKS)
    assert len(router.calls) == 2 * len(LINKS)
    forward, backward = (c[1]['page']['criteria'] for c in router.calls[:2])
    assert forward == {'A': brain.PAGE_MATCH[0], 'B': brain.PAGE_MATCH[1]}
    assert backward == {'A': brain.PAGE_MATCH[1], 'B': brain.PAGE_MATCH[0]}
    assert router.calls[0][1]['page']['instructions'] == brain.PAGE_INSTRUCTIONS


def test_scorer_describes_a_link_by_anchor_path_words_and_heading(fake: Install) -> None:
    router = fake(page_policy)
    brain.LayaScorer('g').score('g', 'Docs', 'Docs', LINKS[:1])
    assert router.calls[0][0]['request'] == (
        'Page: B-tree indexes | docs indexes | Indexing\nGoal: g'
    )


def test_scorer_describes_a_bare_sitemap_url_by_its_path_words(fake: Install) -> None:
    router = fake(page_policy)
    link = Link('https://x.dev/docs/current/performance-tips.html')
    brain.LayaScorer('g').score('g', '', '', [link])
    assert router.calls[0][0]['request'] == 'Page: docs current performance tips\nGoal: g'


def test_scorer_keeps_the_raw_probability_when_the_orders_disagree(
    fake: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake(page_policy)
    answers = iter([([0.8, 0.2], [0.4, 0.6]), ([0.5, 0.5], [0.5, 0.5])])
    monkeypatch.setattr(brain, 'ask_probs', lambda *_a: {'page': next(answers)})
    scores = brain.LayaScorer('g').score('g', '', '', LINKS[:2])
    assert scores == pytest.approx([0.6, 0.5])


def test_scorer_falls_back_to_neutral_scores_on_error(
    fake: Install, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    router = fake(page_policy)
    scorer = brain.LayaScorer('g')

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError('torch died')

    monkeypatch.setattr(router, 'predict', boom)
    assert scorer.score('g', 't', 'h', LINKS) == [0.5, 0.5, 0.5]
    scorer.score('g', 't', 'h', LINKS)
    assert capsys.readouterr().err.count('neutral') == 1


def test_scorer_construction_raises_when_laya_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing() -> None:
        raise client.LayaUnavailableError('no laya')

    monkeypatch.setattr(client, 'get_router', missing)
    with pytest.raises(client.LayaUnavailableError):
        brain.LayaScorer('g')


def test_scorer_handles_no_candidates(fake: Install) -> None:
    fake(page_policy)
    assert brain.LayaScorer('g').score('g', 't', 'h', []) == []
