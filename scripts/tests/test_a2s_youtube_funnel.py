import json

import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.youtube import (
    run as yt_run,
    transcripts,
)

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import (
    CLICKBAIT,
    GOAL,
    HIDDEN,
    PLAYLIST,
    TWO,
    VIDEO_A,
    FakeYtDlp,
    args,
    chosen_ids,
    expand,
    fixture,
    seed,
)

ctx = a2s_youtube_support.ctx
deep = a2s_youtube_support.deep
funnel_ranker = a2s_youtube_support.funnel_ranker
sleeps = a2s_youtube_support.sleeps
ytdlp = a2s_youtube_support.ytdlp


def info_calls(ytdlp: FakeYtDlp) -> list[str]:
    return [c[-1] for c in ytdlp.calls if '-J' in c and '--flat-playlist' not in c]


@pytest.mark.usefixtures('funnel_ranker', 'sleeps')
def test_titles_alone_pick_the_clickbait(ctx: Ctx, deep: FakeYtDlp) -> None:
    ctx.goal = GOAL
    expand(ctx, rank_meta=0, rank_transcripts=0)
    assert chosen_ids(ctx) == [CLICKBAIT]
    assert not info_calls(deep)


@pytest.mark.usefixtures('funnel_ranker', 'sleeps', 'deep')
def test_description_and_captions_promote_the_video_the_title_hid(ctx: Ctx) -> None:
    ctx.goal = GOAL
    expand(ctx, rank_meta=3, rank_transcripts=2)
    assert chosen_ids(ctx) == [HIDDEN]
    record = ctx.store.all_meta()['youtube.ranking'][PLAYLIST]
    top = record['chosen'][0]
    assert (top['laya'], top['meta'], top['transcript']) == (0.3, 0.9, 0.9)
    assert record['funnel']['meta'] == {'asked': 3, 'scored': 3}
    assert record['funnel']['transcripts'] == {'asked': 2, 'scored': 2}
    assert 'throttled' not in record['funnel']
    clickbait = next(r for r in record['skipped'] if r['id'] == CLICKBAIT)
    assert clickbait['meta'] == pytest.approx(0.1)
    assert clickbait['transcript'] == pytest.approx(0.1)


@pytest.mark.usefixtures('funnel_ranker', 'sleeps')
def test_only_the_top_n_are_read_at_each_stage(ctx: Ctx, deep: FakeYtDlp) -> None:
    ctx.goal = GOAL
    expand(ctx, rank_meta=2, rank_transcripts=1)
    sub_calls = [c[-1] for c in deep.calls if '--write-subs' in c]
    assert len(info_calls(deep)) == TWO
    assert len(sub_calls) == 1


@pytest.mark.usefixtures('funnel_ranker', 'sleeps')
def test_chosen_video_is_ingested_from_the_funnels_download_and_the_rest_are_discarded(
    ctx: Ctx, deep: FakeYtDlp
) -> None:
    ctx.goal = GOAL
    seed(ctx)
    summary = yt_run.run(
        ctx, args(max_videos=1, brain='laya', rank_meta=3, rank_transcripts=2)
    )
    assert summary.done == 1
    (unit,) = ctx.store.units('youtube', kind='video')
    assert unit.meta['video_id'] == HIDDEN
    assert 'gradients flow back' in ctx.store.read_markdown(unit.id)
    downloads = info_calls(deep)
    downloads += [c[-1] for c in deep.calls if '--write-subs' in c]
    assert (
        sum(u.endswith(HIDDEN) for u in downloads) == TWO
    )  # once for info, once for captions
    assert not (ctx.ws.dir / transcripts.CACHE_DIR).exists()
    assert all(
        'smalltalk' not in ctx.store.read_markdown(u.id)
        for u in ctx.store.units('youtube', 'done')
    )


@pytest.mark.usefixtures('sleeps')
def test_ingest_reuses_cached_info_and_fetches_only_the_captions(
    ctx: Ctx, ytdlp: FakeYtDlp
) -> None:
    uid = ctx.store.add_unit(
        'youtube', VIDEO_A, kind='video', meta={'video_id': 'aaaaaaaaaaa'}
    )
    cache = ctx.ws.dir / transcripts.CACHE_DIR
    cache.mkdir()
    (cache / 'aaaaaaaaaaa.json').write_text(
        json.dumps({'info': json.loads(fixture('video_info.json')), 'vtt': None})
    )
    yt_run.run(ctx, args())
    assert ctx.store.get(uid).status == 'done'
    assert not info_calls(ytdlp)
    assert any('--write-subs' in c for c in ytdlp.calls)
    assert not (cache / 'aaaaaaaaaaa.json').exists()


@pytest.mark.usefixtures('sleeps')
def test_cached_no_captions_goes_straight_to_needs_asr(
    ctx: Ctx, ytdlp: FakeYtDlp
) -> None:
    uid = ctx.store.add_unit(
        'youtube', VIDEO_A, kind='video', meta={'video_id': 'aaaaaaaaaaa'}
    )
    cache = ctx.ws.dir / transcripts.CACHE_DIR
    cache.mkdir()
    (cache / 'aaaaaaaaaaa.json').write_text(
        json.dumps({'info': json.loads(fixture('video_info.json')), 'vtt': ''})
    )
    yt_run.run(ctx, args())
    assert ctx.store.get(uid).status == 'needs_asr'
    assert not ytdlp.calls


def test_a_hostile_video_id_never_becomes_a_cache_path(ctx: Ctx) -> None:
    assert transcripts.cache_path(ctx, '../../etc/passwd') is None
    assert transcripts.cache_path(ctx, None) is None
    assert transcripts.cache_path(ctx, 'aaaaaaaaaaa') is not None
