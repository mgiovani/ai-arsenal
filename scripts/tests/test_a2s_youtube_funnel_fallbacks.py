import subprocess
from typing import Any

import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.laya import brain
from anything_to_skill.sources.youtube import funnel, listing

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import (
    CLICKBAIT,
    GOAL,
    HIDDEN,
    PLAYLIST,
    THREE,
    TWO,
    FakeYtDlp,
    FunnelRanker,
    chosen_ids,
    expand,
    throttle_events,
)

ctx = a2s_youtube_support.ctx
deep = a2s_youtube_support.deep
funnel_ranker = a2s_youtube_support.funnel_ranker
sleeps = a2s_youtube_support.sleeps
ytdlp = a2s_youtube_support.ytdlp


@pytest.mark.usefixtures('funnel_ranker')
def test_a_throttled_caption_stage_keeps_the_metadata_ranking(
    ctx: Ctx, deep: FakeYtDlp, sleeps: list[float]
) -> None:
    ctx.goal = GOAL
    deep.subs_stderr = (
        "ERROR: Unable to download video subtitles for 'en': HTTP Error 429"
    )
    summary = expand(ctx, rank_meta=3, rank_transcripts=2)
    assert chosen_ids(ctx) == [HIDDEN]  # stage 2 alone already finds it
    record = ctx.store.all_meta()['youtube.ranking'][PLAYLIST]
    assert record['funnel']['throttled'] == 'transcripts'
    assert record['funnel']['transcripts']['scored'] == 0
    assert record['chosen'][0]['transcript'] is None
    assert funnel.BACKOFF_S in sleeps
    events = throttle_events(ctx)
    assert {(e['host'], e['event']) for e in events} == {('youtube.com', '429')}
    assert len(events) == TWO  # first try plus the retry after back-off
    assert any('stage transcripts throttled' in e for e in summary.errors)


@pytest.mark.usefixtures('funnel_ranker')
def test_a_throttled_metadata_stage_falls_back_to_the_title_ranking(
    ctx: Ctx, deep: FakeYtDlp, sleeps: list[float]
) -> None:
    ctx.goal = GOAL
    deep.info_stderr = 'HTTP Error 429'
    expand(ctx, rank_meta=3, rank_transcripts=0)
    assert chosen_ids(ctx) == [CLICKBAIT]
    record = ctx.store.all_meta()['youtube.ranking'][PLAYLIST]
    assert record['funnel']['throttled'] == 'meta'
    assert funnel.BACKOFF_S in sleeps


@pytest.mark.usefixtures('funnel_ranker')
def test_one_throttle_is_waited_out_and_the_stage_completes(
    ctx: Ctx, deep: FakeYtDlp, sleeps: list[float]
) -> None:
    ctx.goal = GOAL
    deep.info_429_once = True
    expand(ctx, rank_meta=3, rank_transcripts=0)
    record = ctx.store.all_meta()['youtube.ranking'][PLAYLIST]
    assert record['funnel']['meta']['scored'] == THREE
    assert 'throttled' not in record['funnel']
    assert funnel.BACKOFF_S in sleeps
    assert len(throttle_events(ctx)) == 1


@pytest.mark.usefixtures('funnel_ranker', 'deep')
def test_every_yt_dlp_call_of_a_stage_follows_a_pause(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx.goal = GOAL
    seen: list[str] = []
    fake = listing.subprocess.run

    def spy(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.append('call')
        return fake(cmd, **kw)

    monkeypatch.setattr(funnel.time, 'sleep', lambda _s: seen.append('sleep'))
    monkeypatch.setattr(listing.subprocess, 'run', spy)
    expand(ctx, rank_meta=3, rank_transcripts=0)
    stages = seen[seen.index('sleep') :]
    assert stages == ['sleep', 'call'] * (len(stages) // 2)
    assert len(stages) == 2 * THREE


@pytest.mark.usefixtures('sleeps', 'deep')
def test_a_model_failure_in_a_later_stage_keeps_the_title_ranking(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken(FunnelRanker):
        def judge(self, evidence: list[str]) -> list[float]:
            raise RuntimeError(f'model gone for {len(evidence)} texts')

    monkeypatch.setattr(brain, 'LayaVideoRanker', Broken)
    ctx.goal = GOAL
    expand(ctx, rank_meta=3, rank_transcripts=2)
    assert chosen_ids(ctx) == [CLICKBAIT]
    record = ctx.store.all_meta()['youtube.ranking'][PLAYLIST]
    assert any('model gone' in e for e in record['funnel']['errors'])


@pytest.mark.usefixtures('funnel_ranker')
def test_a_video_without_captions_gets_no_transcript_score(
    ctx: Ctx, deep: FakeYtDlp, sleeps: list[float]
) -> None:
    ctx.goal = GOAL
    deep.vtts = {}
    deep.vtt = None
    expand(ctx, rank_meta=3, rank_transcripts=3)
    record = ctx.store.all_meta()['youtube.ranking'][PLAYLIST]
    assert all(r['transcript'] is None for r in record['chosen'] + record['skipped'])
    assert record['funnel']['transcripts']['scored'] == 0
    assert 'throttled' not in record['funnel']
    assert sleeps
