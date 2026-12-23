from collections.abc import Iterator
from pathlib import Path

import pytest
from anything_to_skill.core import tokens
from anything_to_skill.core.store import (
    BACKOFF_BASE_S,
    LEASE_S,
    MAX_ATTEMPTS,
    USER_DROPS_KEY,
    Store,
    backoff,
)

from scripts.tests.a2s_core_support import RLO, TAG_A, TWO, ZWSP

NOW = 1_000_000.0


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    with Store(tmp_path / 'ws') as s:
        yield s


def test_add_unit_is_idempotent_on_uri(store: Store) -> None:
    a = store.add_unit('web', 'https://x.test/a')
    assert store.add_unit('web', 'https://x.test/a') == a
    assert len(store.units()) == 1


def test_claim_orders_by_priority_and_leases(store: Store) -> None:
    low = store.add_unit('web', 'https://x.test/low', priority=1)
    high = store.add_unit('web', 'https://x.test/high', priority=9)
    first = store.claim(limit=1, now=NOW)
    assert [u.id for u in first] == [high]
    assert first[0].attempts == 1
    assert [u.id for u in store.claim(limit=5, now=NOW)] == [low]
    assert store.claim(limit=5, now=NOW) == []
    assert [u.id for u in store.claim(limit=5, now=NOW + LEASE_S + 1)] == [high, low]


def test_claim_filters_by_source_and_status(store: Store) -> None:
    w = store.add_unit('web', 'https://x.test/a')
    y = store.add_unit('youtube', 'https://youtu.be/1', kind='video')
    store.mark(y, 'needs_asr')
    assert [u.id for u in store.claim(source='web', now=NOW)] == [w]
    assert [u.id for u in store.claim(status='needs_asr', now=NOW)] == [y]


def test_finish_sanitizes_counts_tokens_and_writes_md(store: Store) -> None:
    uid = store.add_unit(
        'web', 'https://x.test/a', hint={'path': 'guide'}, meta={'scope': '/d/'}
    )
    unit = store.finish(
        uid,
        f'# T{ZWSP}itle\n\nbody{TAG_A}!',
        title='T',
        hint={'crumb': 'x'},
        etag='"e1"',
        last_modified='Mon',
    )
    text = (store.root / 'md' / f'{uid}.md').read_text(encoding='utf-8')
    assert text == '# Title\n\nbody!'
    assert unit.status == 'done'
    assert unit.md_path == f'md/{uid}.md'
    assert unit.tokens == tokens.count(text)
    assert len(unit.sha or '') == 64  # noqa: PLR2004
    assert unit.hint == {'path': 'guide', 'crumb': 'x'}
    assert unit.meta == {'scope': '/d/'}
    assert store.read_markdown(uid) == text


def test_finish_cleans_title_hint_and_meta(store: Store) -> None:
    uid = store.add_unit('web', 'https://x.test/a', hint={'path': f'g{TAG_A}uide'})
    unit = store.finish(
        uid,
        'body',
        title=f'Docs{TAG_A}\n title',
        hint={'headings': [f'H{ZWSP}1']},
        meta={'channel': f'c{RLO}h'},
    )
    assert unit.title == 'Docs title'
    assert unit.hint == {'path': 'guide', 'headings': ['H1']}
    assert unit.meta == {'channel': 'ch'}


def test_finish_same_content_gives_same_sha(store: Store) -> None:
    a = store.add_unit('web', 'https://x.test/a')
    b = store.add_unit('web', 'https://x.test/b')
    assert store.finish(a, f'same{ZWSP}').sha == store.finish(b, 'same').sha


def test_resume_after_reopen_keeps_done_and_requeues_expired_lease(
    tmp_path: Path,
) -> None:
    root = tmp_path / 'ws'
    with Store(root) as s:
        done = s.add_unit('web', 'https://x.test/done')
        stuck = s.add_unit('web', 'https://x.test/stuck')
        s.claim(limit=2, now=NOW)
        s.finish(done, 'ok')
    with Store(root) as s:
        assert s.get(done).status == 'done'
        assert s.claim(now=NOW + 1) == []  # lease still held
        assert [u.id for u in s.claim(now=NOW + LEASE_S + 1)] == [stuck]


def test_fail_backs_off_then_gives_up(store: Store) -> None:
    uid = store.add_unit('web', 'https://x.test/a')
    store.claim(now=NOW)
    assert store.fail(uid, 'boom', now=NOW) == 'pending'
    unit = store.get(uid)
    assert unit.next_at == NOW + BACKOFF_BASE_S
    assert unit.error == 'boom'
    assert store.claim(now=NOW + BACKOFF_BASE_S - 1) == []
    assert store.claim(now=NOW + BACKOFF_BASE_S)[0].attempts == TWO
    assert store.fail(uid, 'boom', now=NOW + 60) == 'pending'
    assert store.get(uid).next_at == NOW + 60 + BACKOFF_BASE_S * TWO
    for i in range(MAX_ATTEMPTS):
        store.claim(now=NOW + 10_000 * (i + 1))
    assert store.fail(uid, 'final') == 'failed'
    assert store.get(uid).status == 'failed'


def test_backoff_grows_and_caps() -> None:
    assert [backoff(n) for n in (1, 2, 3)] == [30, 60, 120]
    assert backoff(50) == 3600  # noqa: PLR2004


def test_fail_keeps_needs_asr_status_while_retrying(store: Store) -> None:
    uid = store.add_unit('youtube', 'https://youtu.be/1', kind='video')
    store.mark(uid, 'needs_asr')
    store.claim(status='needs_asr', now=NOW)
    assert store.fail(uid, 'gpu busy', now=NOW) == 'needs_asr'


def test_etag_and_last_modified_survive_304_and_refetch(store: Store) -> None:
    uid = store.add_unit('web', 'https://x.test/a')
    store.finish(uid, 'v1', etag='"e1"', last_modified='Mon')
    store.mark(uid, 'pending')
    unit = store.claim(now=NOW)[0]
    assert (unit.etag, unit.last_modified) == ('"e1"', 'Mon')
    store.not_modified(uid)
    assert store.get(uid).status == 'done'
    assert store.get(uid).etag == '"e1"'
    store.finish(uid, 'v2')  # no new validators: keep the old ones
    assert store.get(uid).etag == '"e1"'
    store.finish(uid, 'v3', etag='"e2"')
    assert store.get(uid).etag == '"e2"'


def test_mark_rejects_unknown_status_and_resets_retry_budget(store: Store) -> None:
    uid = store.add_unit('web', 'https://x.test/a')
    store.claim(now=NOW)
    with pytest.raises(ValueError, match='unknown status'):
        store.mark(uid, 'weird')
    store.mark(uid, 'needs_js', error='shell')
    unit = store.get(uid)
    assert (unit.status, unit.attempts, unit.next_at) == ('needs_js', 0, 0)


def test_requeue_and_counts(store: Store) -> None:
    a = store.add_unit('web', 'https://x.test/a')
    b = store.add_unit('web', 'https://x.test/b')
    store.add_unit('local', '/tmp/f.md', kind='file')  # noqa: S108
    store.mark(a, 'failed')
    store.mark(b, 'needs_js')
    assert store.requeue('failed', 'needs_js') == TWO
    assert store.counts() == {'web': {'pending': TWO}, 'local': {'pending': 1}}


def test_next_due_reports_backed_off_units(store: Store) -> None:
    uid = store.add_unit('web', 'https://x.test/a')
    store.claim(now=NOW)
    store.fail(uid, 'x', now=NOW)
    assert store.next_due(source='web') == NOW + BACKOFF_BASE_S
    assert store.next_due(source='youtube') is None


def test_throttle_counts_cover_the_whole_log_not_the_recent_tail(store: Store) -> None:
    total = 260
    for _ in range(total):
        store.log_throttle('old.test', '429', status=429)
    store.log_throttle('new.test', 'backoff')
    assert store.throttle_counts() == {
        'old.test': {'429': total},
        'new.test': {'backoff': 1},
    }
    assert len(store.throttle_events()) < total


def test_meta_and_throttle_log_roundtrip(store: Store) -> None:
    store.set_meta('goal', 'psql')
    store.set_meta('goal', 'sql')
    assert store.get_meta('goal') == 'sql'
    assert store.get_meta('missing', 'd') == 'd'
    store.log_throttle('x.test', '429', status=429, wait=2.5, detail='Retry-After')
    store.log_throttle('x.test', 'breaker_open')
    events = store.throttle_events()
    assert [e['event'] for e in events] == ['429', 'breaker_open']
    assert events[0]['wait'] == pytest.approx(2.5)


def test_user_dropped_units_are_never_claimed_or_waited_for(store: Store) -> None:
    gone = store.add_unit('web', 'https://x.test/gone', priority=9)
    kept = store.add_unit('web', 'https://x.test/kept')
    store.set_meta(USER_DROPS_KEY, {str(gone): 'x'})
    assert [u.id for u in store.claim(limit=5, now=NOW)] == [kept]
    assert store.next_due('web') == store.get(kept).next_at


def test_set_priority_reorders_the_claim_queue(store: Store) -> None:
    a = store.add_unit('web', 'https://x.test/a', priority=1)
    b = store.add_unit('web', 'https://x.test/b', priority=2)
    store.set_priority(a, 5)
    assert [u.id for u in store.claim(limit=2, now=NOW)] == [a, b]


def test_token_total_counts_done_only(store: Store) -> None:
    a = store.add_unit('web', 'https://x.test/a')
    store.add_unit('web', 'https://x.test/b')
    store.finish(a, 'x' * 40)
    assert store.token_total() == 10  # noqa: PLR2004
    assert store.token_total('youtube') == 0
    assert store.token_total(exclude=[a]) == 0
