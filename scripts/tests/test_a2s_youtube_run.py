import json

import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.laya import brain
from anything_to_skill.sources.youtube import ranking, run as yt_run

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import (
    PLAYLIST,
    TWO,
    VIDEO_A,
    VIDEO_C,
    FakeYtDlp,
    args,
    fixture,
    seed,
)

ctx = a2s_youtube_support.ctx
ytdlp = a2s_youtube_support.ytdlp


@pytest.mark.usefixtures('ytdlp')
def test_seed_expands_filters_by_goal_and_caps(ctx: Ctx) -> None:
    seed_id = seed(ctx)
    summary = yt_run.run(ctx, args(max_videos=1))
    videos = ctx.store.units('youtube', kind='video')
    assert [v.uri for v in videos] == [VIDEO_A]  # cat video filtered, cap of 1 applied
    assert ctx.store.get(seed_id).status == 'skipped'
    assert summary.done == 1


@pytest.mark.usefixtures('ytdlp')
def test_laya_brain_picks_the_ranked_video_and_shows_it_in_status(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Ranker:
        def __init__(self, _goal: str) -> None: ...

        def score(
            self, entries: list[dict], _hits: list[int]
        ) -> tuple[list[float | None], list[bool]]:
            scores = [0.9 if 'planner' in e['title'] else 0.1 for e in entries]
            return list(scores), [True] * len(entries)

    monkeypatch.setattr(brain, 'LayaVideoRanker', Ranker)
    seed_id = seed(ctx)
    yt_run.run(ctx, args(max_videos=1, brain='laya', rank_meta=0, rank_transcripts=0))
    assert [v.uri for v in ctx.store.units('youtube', kind='video')] == [VIDEO_C]
    record = ctx.store.all_meta()['youtube.ranking'][PLAYLIST]
    assert record['chosen'][0]['id'] == 'ccccccccccc'
    assert {r['id'] for r in record['skipped']} == {'aaaaaaaaaaa', 'bbbbbbbbbbb'}
    assert ctx.store.get(seed_id).status == 'skipped'


def test_goal_ending_in_a_period_still_matches_its_last_word() -> None:
    entries = [
        {'title': 'Query performance', 'url': 'u1'},
        {'title': 'Cooking pasta', 'url': 'u2'},
    ]
    picked = ranking.select(entries, 'Learn performance.', 5)
    assert [e['url'] for e, _ in picked] == ['u1']


def test_near_duplicate_picks_keep_the_longer_and_take_the_next_candidate() -> None:
    entries = [
        {'title': 'Attention explained #shorts', 'url': 'short', 'duration': 60},
        {'title': 'Attention explained in depth', 'url': 'long', 'duration': 1800},
        {'title': 'Attention: the math of attention', 'url': 'other', 'duration': 900},
    ]
    picked = ranking.select(entries, 'attention', 2)
    assert [e['url'] for e, _ in picked] == ['long', 'other']


def test_dedupe_pushes_losers_behind_and_keeps_distinct_titles() -> None:
    entries = [
        {'title': 'Rust ownership explained'},
        {'title': 'Rust ownership explained again'},
        {'title': 'Cargo workspaces'},
    ]
    assert ranking.dedupe(entries, [0, 1, 2]) == [0, 2, 1]
    assert ranking.dedupe(entries[:1] + entries[2:], [0, 1]) == [0, 1]


def test_a_short_on_the_topic_of_a_long_video_is_a_duplicate() -> None:
    short = {'title': 'Rust ownership #shorts', 'duration': 45}
    long = {
        'title': 'Rust ownership, borrowing and lifetimes in one hour',
        'duration': 3600,
    }
    assert ranking.near_duplicates(short, long)
    assert not ranking.near_duplicates({**short, 'duration': 600}, long)


@pytest.mark.usefixtures('ytdlp')
def test_no_goal_match_falls_back_to_first_videos(ctx: Ctx) -> None:
    ctx.goal = 'gardening'
    seed(ctx)
    yt_run.run(ctx, args(max_videos=2))
    assert len(ctx.store.units('youtube', kind='video')) == TWO


def test_captioned_video_becomes_markdown_with_chapters(
    ctx: Ctx, ytdlp: FakeYtDlp
) -> None:
    seed(ctx, VIDEO_A)
    ytdlp.list_json = fixture('video_info.json')
    summary = yt_run.run(ctx, args())
    unit = ctx.store.get_by_uri('https://youtu.be/aaaaaaaaaaa')
    assert unit is not None
    assert unit.status == 'done'
    assert (summary.done, summary.needs_asr) == (1, 0)
    md = ctx.store.read_markdown(unit.id)
    assert '## B-trees [01:05]' in md
    assert unit.title == 'Postgres index deep dive'
    assert unit.hint == {'path': ['Demo Channel'], 'headings': ['Intro', 'B-trees']}
    assert unit.meta['text_from'] == 'captions'
    assert unit.meta['description'].startswith('0:00 Intro')


def test_video_without_captions_is_needs_asr(ctx: Ctx, ytdlp: FakeYtDlp) -> None:
    ytdlp.vtt = None
    seed(ctx, VIDEO_A)
    ytdlp.list_json = fixture('video_info.json')
    summary = yt_run.run(ctx, args())
    assert ctx.store.get_by_uri('https://youtu.be/aaaaaaaaaaa').status == 'needs_asr'  # type: ignore[union-attr]
    assert (summary.done, summary.needs_asr) == (0, 1)


def test_transient_failure_retries_and_surfaces_deno_error(
    ctx: Ctx, ytdlp: FakeYtDlp
) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.fail_stderr = 'ERROR: no JavaScript runtime found'
    summary = yt_run.run(ctx, args())
    unit = ctx.store.get_by_uri(VIDEO_A)
    assert unit is not None
    assert unit.status == 'pending'
    assert unit.next_at > unit.updated - 1
    assert 'deno' in summary.errors[0]


def test_private_video_is_skipped_not_retried(ctx: Ctx, ytdlp: FakeYtDlp) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.fail_stderr = 'ERROR: Private video'
    summary = yt_run.run(ctx, args())
    assert ctx.store.get_by_uri(VIDEO_A).status == 'skipped'  # type: ignore[union-attr]
    assert summary.skipped == 1


def test_listing_failure_marks_the_seed_failed(ctx: Ctx, ytdlp: FakeYtDlp) -> None:
    seed_id = seed(ctx)
    ytdlp.fail_stderr = "ERROR: Sign in to confirm you're not a bot"
    summary = yt_run.run(ctx, args())
    assert ctx.store.get(seed_id).status == 'failed'
    assert summary.failed == 1
    assert 'bot' in summary.errors[0]


def _two_videos(ctx: Ctx) -> None:
    for uri in (VIDEO_A, VIDEO_C):
        ctx.store.add_unit('youtube', uri, kind='video')


@pytest.mark.usefixtures('ytdlp')
def test_max_pages_limits_a_run(ctx: Ctx) -> None:
    _two_videos(ctx)
    ctx.max_pages = 1
    summary = yt_run.run(ctx, args())
    assert summary.done == 1
    assert len(ctx.store.units('youtube', 'pending')) == 1


@pytest.mark.usefixtures('ytdlp')
def test_resumed_run_counts_stored_videos_against_max_pages(ctx: Ctx) -> None:
    _two_videos(ctx)
    ctx.max_pages = 1
    assert yt_run.run(ctx, args()).done == 1
    assert yt_run.run(ctx, args()).done == 0
    assert len(ctx.store.units('youtube', 'done')) == 1
    assert len(ctx.store.units('youtube', 'pending')) == 1


@pytest.mark.usefixtures('ytdlp')
def test_max_pages_also_caps_the_videos_kept_from_a_listing(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Ranker:
        def __init__(self, _goal: str) -> None: ...

        def score(
            self, entries: list[dict], _hits: list[int]
        ) -> tuple[list[float | None], list[bool]]:
            return [0.5] * len(entries), [True] * len(entries)

    monkeypatch.setattr(brain, 'LayaVideoRanker', Ranker)
    seed(ctx)
    ctx.max_pages = 1
    yt_run.run(ctx, args(max_videos=2, brain='laya'))
    assert len(ctx.store.units('youtube', kind='video')) == 1
    assert ctx.store.all_meta()['youtube.ranking'][PLAYLIST]['cap'] == 1


@pytest.mark.usefixtures('ytdlp')
def test_summary_json_round_trips(ctx: Ctx) -> None:
    seed(ctx)
    data = json.loads(yt_run.run(ctx, args()).to_json())
    assert data['done'] == TWO
