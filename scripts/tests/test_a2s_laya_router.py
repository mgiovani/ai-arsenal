import sys
from types import SimpleNamespace
from typing import Any

import pytest
from anything_to_skill.laya import client, questions

from scripts.tests import a2s_laya_support
from scripts.tests.a2s_laya_support import CONFIDENT, Install

fake = a2s_laya_support.fake


def test_ask_many_asks_both_orders_with_neutral_keys(fake: Install) -> None:
    router = fake(lambda _s, _q: 'second option')
    got = questions.ask_many('state', {'q': ('?', ['first option', 'second option'])})
    assert got['q'] == (1, CONFIDENT)
    forward, backward = (c[1]['q']['criteria'] for c in router.calls)
    assert forward == {'A': 'first option', 'B': 'second option'}
    assert backward == {'A': 'second option', 'B': 'first option'}


def test_ask_many_marks_only_the_disagreeing_question(fake: Install) -> None:
    fake(lambda _s, q: 'A' if q['name'] == 'biased' else 'good')
    got = questions.ask_many(
        's', {'biased': ('?', ['x', 'y']), 'steady': ('?', ['bad', 'good'])}
    )
    assert got['biased'] is None
    assert got['steady'] is not None
    assert got['steady'][0] == 1


def test_confidence_is_the_weaker_of_the_two_orders() -> None:
    assert questions.agree([0.9, 0.1], [0.6, 0.4]) == (0, 0.6)
    assert questions.agree([0.9, 0.1], [0.4, 0.6]) is None


def test_get_router_raises_unavailable_when_laya_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, 'laya', None)
    client.get_router.cache_clear()
    with pytest.raises(client.LayaUnavailableError):
        client.get_router()


def test_get_router_wraps_load_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**_kw: Any) -> None:
        raise OSError('offline')

    monkeypatch.setitem(sys.modules, 'laya', SimpleNamespace(Router=boom))
    client.get_router.cache_clear()
    with pytest.raises(client.LayaUnavailableError, match='offline'):
        client.get_router()


def test_predict_shortlists_only_past_k(
    monkeypatch: pytest.MonkeyPatch, fake: Install
) -> None:
    router = fake(lambda _s, _q: None)
    seen = {}

    def shortlist(*_a: object, k: int, **_kw: object) -> dict[str, dict]:
        seen['k'] = k
        return {'answers': {}}

    monkeypatch.setitem(
        sys.modules,
        'laya',
        SimpleNamespace(
            predict_shortlist=shortlist, embed_fn_from_agent=lambda _a: lambda _t: []
        ),
    )
    client.embed_fn.cache_clear()
    small = {'q': {'type': 'choice', 'criteria': {str(i): 'x' for i in range(20)}}}
    big = {'q': {'type': 'choice', 'criteria': {str(i): 'x' for i in range(21)}}}
    client.predict('s', small)
    assert not seen
    assert len(router.calls) == 1
    client.predict('s', big)
    assert seen == {'k': 20}
