from pathlib import Path

import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.youtube import captions, run as yt_run

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import (
    TWO,
    VIDEO_A,
    FakeYtDlp,
    args,
    fake_whisper,
    seed,
    throttle_events,
)

ctx = a2s_youtube_support.ctx
ytdlp = a2s_youtube_support.ytdlp


def test_nonzero_subtitle_429_is_a_captions_throttle(
    ytdlp: FakeYtDlp, tmp_path: Path
) -> None:
    ytdlp.subs_stderr = (
        "ERROR: Unable to download video subtitles for 'en': HTTP Error 429"
    )
    with pytest.raises(captions.CaptionsThrottledError) as caught:
        captions.fetch_captions(VIDEO_A, tmp_path)
    assert caught.value.throttled


def test_subtitle_429_is_logged_as_a_throttle_event(ctx: Ctx, ytdlp: FakeYtDlp) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.subs_stderr = (
        "ERROR: Unable to download video subtitles for 'en': HTTP Error 429"
    )
    yt_run.run(ctx, args())
    (event,) = throttle_events(ctx)
    assert (event['host'], event['event'], event['status']) == ('youtube.com', '429', 429)
    assert event['wait'] > 0


def test_exit_zero_subtitle_429_is_logged_too(ctx: Ctx, ytdlp: FakeYtDlp) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.vtt = None
    ytdlp.stderr = 'WARNING: Unable to download video subtitles: HTTP Error 429'
    yt_run.run(ctx, args())
    assert [e['event'] for e in throttle_events(ctx)] == ['429']


def test_listing_429_is_logged(ctx: Ctx, ytdlp: FakeYtDlp) -> None:
    seed(ctx)
    ytdlp.fail_stderr = 'ERROR: HTTP Error 429: Too Many Requests'
    yt_run.run(ctx, args())
    assert [e['event'] for e in throttle_events(ctx)] == ['429']


def test_other_failures_are_not_logged_as_throttles(ctx: Ctx, ytdlp: FakeYtDlp) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.fail_stderr = 'ERROR: no JavaScript runtime found'
    yt_run.run(ctx, args())
    assert throttle_events(ctx) == []


def test_second_consecutive_subtitle_429_hands_the_video_to_asr(
    ctx: Ctx, ytdlp: FakeYtDlp, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.subs_stderr = (
        "ERROR: Unable to download video subtitles for 'en': HTTP Error 429"
    )
    first = yt_run.run(ctx, args())
    assert ctx.store.get(uid).status == 'pending'
    assert first.needs_asr == 0
    ctx.store.requeue('pending')  # skip the backoff wait, keep the recorded error
    second = yt_run.run(ctx, args())
    unit = ctx.store.get(uid)
    assert (unit.status, unit.attempts) == ('needs_asr', 0)
    assert second.needs_asr == 1
    assert second.failed == 0
    assert any('needs_asr' in e for e in second.errors)
    assert len(throttle_events(ctx)) == TWO
    fake_whisper(monkeypatch, [(0.0, 'hello')])
    yt_run.run(ctx, args(asr=True))
    assert ctx.store.get(uid).status == 'done'


def test_a_non_throttle_failure_resets_the_consecutive_count(
    ctx: Ctx, ytdlp: FakeYtDlp
) -> None:
    uid = ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.subs_stderr = (
        "ERROR: Unable to download video subtitles for 'en': HTTP Error 429"
    )
    yt_run.run(ctx, args())
    ctx.store.requeue('pending')
    ytdlp.subs_stderr = None
    ytdlp.fail_stderr = 'ERROR: no JavaScript runtime found'
    yt_run.run(ctx, args())
    ctx.store.requeue('pending')
    ytdlp.fail_stderr = None
    ytdlp.subs_stderr = (
        "ERROR: Unable to download video subtitles for 'en': HTTP Error 429"
    )
    yt_run.run(ctx, args())
    assert ctx.store.get(uid).status == 'pending'


def test_rerun_during_backoff_says_how_many_units_wait_and_until_when(
    ctx: Ctx, ytdlp: FakeYtDlp, capsys: pytest.CaptureFixture[str]
) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ytdlp.fail_stderr = 'ERROR: no JavaScript runtime found'
    yt_run.run(ctx, args())
    ytdlp.calls.clear()
    capsys.readouterr()
    summary = yt_run.run(ctx, args())
    assert ytdlp.calls == []
    assert summary.done == 0
    assert any('1 units waiting until' in e for e in summary.errors)
    assert '1 units waiting until' in capsys.readouterr().err


@pytest.mark.usefixtures('ytdlp')
def test_no_waiting_note_when_nothing_is_backing_off(ctx: Ctx) -> None:
    seed(ctx)
    assert not any('waiting' in e for e in yt_run.run(ctx, args()).errors)
