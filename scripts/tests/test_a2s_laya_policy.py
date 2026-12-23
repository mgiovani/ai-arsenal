from typing import Any

from anything_to_skill.core.models import Unit
from anything_to_skill.laya import apply

from scripts.tests.a2s_laya_support import FIFTH, FOURTH

HALF = 0.5


def unit(uid: int, uri: str = 'https://x.dev/docs/a', title: str = 't') -> Unit:
    return Unit(id=uid, source='web', uri=uri, title=title, status='done')


def j(label: str = 'off', conf: float = 0.95, kw: int = 0, **extra: Any) -> dict:
    return {'on_topic': {'label': label, 'conf': conf}, 'kw': kw, 'disagree': [], **extra}


def test_drop_needs_off_topic_confidence_and_zero_keywords() -> None:
    units = [unit(i) for i in range(1, 6)]
    out = apply.apply_rules(
        {
            1: j(),
            2: j(conf=0.7),
            3: j(kw=2),
            4: j(label='on'),
            5: {'disagree': ['on_topic'], 'kw': 0},
        },
        units,
        'standard',
    )
    assert [d['id'] for d in out['drop']] == [1]
    noted = {d['id']: d['note'] for d in out['deferred']}
    assert 'below' in noted[2]
    assert 'keywords' in noted[3]
    assert FOURTH not in noted
    assert 'disagreed' in noted[FIFTH]


def test_never_drops_at_complete_effort_or_when_annotate_only() -> None:
    units = [unit(1)]
    assert apply.apply_rules({1: j()}, units, 'complete')['drop'] == []
    out = apply.apply_rules(
        {1: j()}, units, 'standard', annotate_only=True, agreement=0.5
    )
    assert out['drop'] == []
    assert out['annotate_only'] is True
    assert out['agreement'] == HALF


def test_missing_keyword_count_blocks_the_drop() -> None:
    judgment = j()
    del judgment['kw']
    assert apply.apply_rules({1: judgment}, [unit(1)], 'standard')['drop'] == []


def test_only_orphans_get_a_section_override() -> None:
    units = [unit(1), unit(2)]
    section = {'label': 'indexing', 'conf': 0.4}
    judgments = {1: j(label='on', section=section), 2: j(label='on', section=section)}
    out = apply.apply_rules(judgments, units, 'standard', orphans={1})
    assert out['section'] == {'1': 'indexing'}
    assert apply.apply_rules(judgments, units, 'standard')['section'] == {}


def test_annotate_only_defers_section_moves_but_keeps_kind_labels() -> None:
    judgments = {
        1: j(
            label='on',
            kind={'label': 'tutorial', 'conf': 0.9},
            section={'label': 'indexing', 'conf': 0.9},
        )
    }
    out = apply.apply_rules(
        judgments, [unit(1)], 'standard', orphans={1}, annotate_only=True
    )
    assert out['section'] == {}
    assert out['kind'] == {'1': 'tutorial'}
    assert 'annotate-only' in out['deferred'][0]['note']


def test_multi_topic_pages_are_deferred() -> None:
    out = apply.apply_rules(
        {1: j(label='on', cohesive={'label': 'several', 'conf': 0.9})},
        [unit(1)],
        'standard',
    )
    assert out['deferred'][0]['id'] == 1


def test_unknown_unit_ids_are_ignored() -> None:
    assert apply.apply_rules({99: j()}, [unit(1)], 'standard')['drop'] == []
