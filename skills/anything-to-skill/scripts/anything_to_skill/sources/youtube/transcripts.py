import argparse
import contextlib
import json
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from anything_to_skill.core.models import RunSummary, Unit
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.youtube import asr, captions, frames, listing, vtt
from anything_to_skill.sources.youtube.captions import (
    CAPTIONS_429,
    CaptionsThrottledError,
)
from anything_to_skill.sources.youtube.listing import YtDlpError

NAME = 'youtube'
CACHE_DIR = 'yt-cache'
HOST = 'youtube.com'
CAPTIONS_429_LIMIT = 2
DESCRIPTION_CHARS = 1000
_VIDEO_ID = re.compile(r'[\w-]{1,32}')


def cache_path(ctx: Ctx, video_id: Any) -> Path | None:
    if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
        return None
    return ctx.ws.dir / CACHE_DIR / f'{video_id}.json'


def _log_throttle(ctx: Ctx, exc: YtDlpError, wait: float = 0.0) -> None:
    # yt-dlp bypasses web throttle; log for status
    if exc.status:
        ctx.store.log_throttle(HOST, str(exc.status), exc.status, wait, str(exc)[:200])


def _fail(ctx: Ctx, unit: Unit, exc: YtDlpError, summary: RunSummary) -> None:
    summary.note(str(exc))
    if exc.permanent:
        ctx.store.mark(unit.id, 'skipped', str(exc))
        summary.skipped += 1
        return
    if ctx.store.fail(unit.id, str(exc)) == 'failed':
        summary.failed += 1
    _log_throttle(ctx, exc, max(0.0, ctx.store.get(unit.id).next_at - time.time()))


def _captions_throttled(
    ctx: Ctx, unit: Unit, exc: CaptionsThrottledError, summary: RunSummary
) -> None:
    # second 429: ASR uses another endpoint
    if CAPTIONS_429 not in (unit.error or ''):
        _fail(ctx, unit, exc, summary)
        return
    ctx.store.mark(unit.id, 'needs_asr', str(exc))
    _log_throttle(ctx, exc)
    summary.note(
        f'captions throttled {CAPTIONS_429_LIMIT} times for {unit.uri}: '
        'moved to needs_asr, run transcribe.py',
    )


def _stills(
    ctx: Ctx,
    unit: Unit,
    info: dict[str, Any],
    cues: list[tuple[float, str]],
    summary: RunSummary,
) -> dict[float, str]:
    # optional frames: failure must not lose transcript
    stamps = frames.frame_timestamps(info.get('chapters') or [], cues)
    if not stamps:
        return {}
    video_id = info.get('id') or unit.meta.get('video_id') or unit.id
    try:
        paths = frames.extract_frames(
            unit.uri, stamps, ctx.ws.dir / 'frames', prefix=str(video_id)
        )
    except (YtDlpError, OSError, StopIteration) as exc:
        if isinstance(exc, YtDlpError):
            _log_throttle(ctx, exc)
        summary.note(f'frames skipped for {unit.uri}: {exc}')
        return {}
    return {float(frames.seconds_of(p)): f'assets/frames/{p.name}' for p in paths}


def _finish(
    ctx: Ctx,
    args: argparse.Namespace,
    unit: Unit,
    info: dict[str, Any],
    cues: list[tuple[float, str]],
    origin: str,
    summary: RunSummary,
) -> None:
    title = info.get('title') or unit.meta.get('title') or unit.uri
    chapters = info.get('chapters') or []
    shots = _stills(ctx, unit, info, cues, summary) if args.frames else {}
    channel = info.get('channel') or info.get('uploader')
    ctx.store.finish(
        unit.id,
        vtt.to_markdown(cues, chapters, title, shots),
        title=title,
        hint={
            'path': [channel] if channel else [],
            'headings': [c['title'] for c in chapters],
        },
        meta={
            'video_id': info.get('id'),
            'channel': channel,
            'upload_date': info.get('upload_date'),
            'duration': info.get('duration'),
            # plan/pack summarizes a chapterless video from its description
            'description': (info.get('description') or '')[:DESCRIPTION_CHARS],
            'text_from': origin,
            'frames': shots,
        },
    )
    summary.done += 1


def _read_cache(ctx: Ctx, unit: Unit) -> dict[str, Any]:
    path = cache_path(ctx, unit.meta.get('video_id'))
    try:
        return json.loads(path.read_text('utf-8')) if path else {}
    except (OSError, ValueError):
        return {}


def _drop_cache(ctx: Ctx, unit: Unit) -> None:
    if path := cache_path(ctx, unit.meta.get('video_id')):
        path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            path.parent.rmdir()


def _fetch(ctx: Ctx, args: argparse.Namespace, unit: Unit, summary: RunSummary) -> None:
    # the funnel may have cached these already
    cached = _read_cache(ctx, unit)
    try:
        info = cached.get('info') or listing.video_info(unit.uri)
        text = cached.get('vtt')
        if text is None:
            text = captions.read_captions(unit.uri, info.get('language') or 'en')
        cues = vtt.parse_vtt(text)
    except CaptionsThrottledError as exc:
        _captions_throttled(ctx, unit, exc, summary)
        return
    except YtDlpError as exc:
        _fail(ctx, unit, exc, summary)
        return
    if cues:
        _finish(ctx, args, unit, info, cues, 'captions', summary)
    else:
        ctx.store.mark(unit.id, 'needs_asr')
    _drop_cache(ctx, unit)


def _transcribe(
    ctx: Ctx, args: argparse.Namespace, unit: Unit, summary: RunSummary
) -> bool:
    # False: ASR cannot run, caller must stop
    try:
        info = listing.video_info(unit.uri)
        with tempfile.TemporaryDirectory() as tmp:
            cues = asr.transcribe(asr.fetch_audio(unit.uri, Path(tmp)), args.asr_model)
    except YtDlpError as exc:
        _fail(ctx, unit, exc, summary)
        return True
    except ImportError as exc:
        ctx.store.mark(unit.id, 'needs_asr')
        summary.note(f'no whisper backend installed ({exc}): run transcribe.py')
        return False
    except Exception as exc:  # noqa: BLE001 - whisper backends raise arbitrary types
        # else run dies; unit re-leased forever
        if ctx.store.fail(unit.id, f'{type(exc).__name__}: {exc}') == 'failed':
            summary.failed += 1
        summary.note(f'transcription failed for {unit.uri}: {exc}')
        return True
    if not cues:
        ctx.store.mark(unit.id, 'skipped', 'no speech detected')
        summary.skipped += 1
        return True
    _finish(ctx, args, unit, info, cues, 'asr', summary)
    return True
