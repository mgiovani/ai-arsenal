import sys
from pathlib import Path

import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.youtube import asr, run as yt_run

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import (
    TWO,
    VIDEO_A,
    VIDEO_C,
    FakeYtDlp,
    args,
    fake_whisper,
    throttle_events,
)

ctx = a2s_youtube_support.ctx
ytdlp = a2s_youtube_support.ytdlp


@pytest.mark.usefixtures('ytdlp')
def test_asr_pass_transcribes_needs_asr_units(
    ctx: Ctx,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ctx.store.mark(uid, 'needs_asr')
    seen = fake_whisper(monkeypatch, [(0.0, 'hello'), (70.0, 'btrees')])
    summary = yt_run.run(ctx, args(asr=True, asr_model='tiny'))
    unit = ctx.store.get(uid)
    assert unit.status == 'done'
    assert unit.meta['text_from'] == 'asr'
    assert seen == [('audio.m4a', 'tiny')]
    assert '## B-trees [01:05]' in ctx.store.read_markdown(uid)
    assert (summary.done, summary.needs_asr) == (1, 0)


def test_asr_pass_ignores_pending_units(
    ctx: Ctx, ytdlp: FakeYtDlp, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    fake_whisper(monkeypatch, [(0.0, 'x')])
    yt_run.run(ctx, args(asr=True))
    assert ctx.store.get(uid).status == 'pending'
    assert ytdlp.calls == []


def test_missing_whisper_backend_stops_and_keeps_unit(
    ctx: Ctx, ytdlp: FakeYtDlp, monkeypatch: pytest.MonkeyPatch
) -> None:
    uids = [ctx.store.add_unit('youtube', u, kind='video') for u in (VIDEO_A, VIDEO_C)]
    for uid in uids:
        ctx.store.mark(uid, 'needs_asr')

    def boom(_audio: Path, _model: str | None = None) -> list:
        raise ImportError('mlx_whisper')

    monkeypatch.setattr(asr, 'transcribe', boom)
    summary = yt_run.run(ctx, args(asr=True))
    assert summary.needs_asr == TWO
    assert 'transcribe.py' in summary.errors[0]
    assert len(ytdlp.calls) == TWO  # one info+audio pair, then it stops


def _needs_asr(ctx: Ctx) -> int:
    uid = ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    ctx.store.mark(uid, 'needs_asr')
    return uid


@pytest.mark.usefixtures('ytdlp')
def test_asr_runtime_error_is_recorded_and_retried_not_fatal(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _needs_asr(ctx)

    def boom(_audio: Path, _model: str | None = None) -> list:
        raise RuntimeError('model download failed')

    monkeypatch.setattr(asr, 'transcribe', boom)
    summary = yt_run.run(ctx, args(asr=True))
    unit = ctx.store.get(uid)
    assert unit.status == 'needs_asr'
    assert unit.attempts >= 1
    assert unit.error is not None
    assert 'RuntimeError: model download failed' in unit.error
    assert 'transcription failed' in summary.errors[0]


@pytest.mark.usefixtures('ytdlp')
def test_silent_video_is_skipped_by_asr(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _needs_asr(ctx)
    fake_whisper(monkeypatch, [])
    summary = yt_run.run(ctx, args(asr=True))
    assert ctx.store.get(uid).status == 'skipped'
    assert summary.skipped == 1


def test_asr_download_failures_skip_permanent_and_retry_transient(
    ctx: Ctx, ytdlp: FakeYtDlp
) -> None:
    uid = _needs_asr(ctx)
    ytdlp.fail_stderr = 'ERROR: Private video'
    assert yt_run.run(ctx, args(asr=True)).skipped == 1
    assert ctx.store.get(uid).status == 'skipped'
    uid = ctx.store.add_unit('youtube', VIDEO_C, kind='video')
    ctx.store.mark(uid, 'needs_asr')
    ytdlp.fail_stderr = 'ERROR: no JavaScript runtime found'
    yt_run.run(ctx, args(asr=True))
    assert ctx.store.get(uid).status == 'needs_asr'
    assert ctx.store.get(uid).attempts >= 1


def test_asr_audio_403_is_logged_as_a_throttle_and_retried(
    ctx: Ctx, ytdlp: FakeYtDlp
) -> None:
    uid = _needs_asr(ctx)
    ytdlp.fail_stderr = 'ERROR: unable to download video data: HTTP Error 403: Forbidden'
    yt_run.run(ctx, args(asr=True))
    (event,) = throttle_events(ctx)
    assert (event['host'], event['event'], event['status']) == ('youtube.com', '403', 403)
    assert ctx.store.get(uid).status == 'needs_asr'


def test_asr_picks_mlx_only_on_apple_silicon(monkeypatch: pytest.MonkeyPatch) -> None:
    class Faster:
        def __init__(self, name: str, **_kw: object) -> None:
            self.name = name

        def transcribe(self, _path: str, **_kw: object) -> tuple[list, None]:
            seg = type('S', (), {'start': 2.0, 'text': ' hi '})()
            return [seg, type('S', (), {'start': 3.0, 'text': ' '})()], None

    fake = type(sys)('faster_whisper')
    fake.WhisperModel = Faster  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, 'faster_whisper', fake)
    monkeypatch.setattr(asr.platform, 'machine', lambda: 'x86_64')
    assert asr.transcribe(Path('a.m4a')) == [(2.0, 'hi')]

    mlx = type(sys)('mlx_whisper')
    mlx.transcribe = lambda _p, **_kw: {  # type: ignore[attr-defined]
        'segments': [{'start': 1, 'text': ' yo '}]
    }
    monkeypatch.setitem(sys.modules, 'mlx_whisper', mlx)
    monkeypatch.setattr(asr.sys, 'platform', 'darwin')
    monkeypatch.setattr(asr.platform, 'machine', lambda: 'arm64')
    assert asr.transcribe(Path('a.m4a')) == [(1.0, 'yo')]
