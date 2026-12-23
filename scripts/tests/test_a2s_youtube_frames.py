import subprocess
from pathlib import Path

import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.youtube import frames, listing, run as yt_run
from anything_to_skill.sources.youtube.listing import YtDlpError

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import CHAPTERS, TWO, VIDEO_A, args

ctx = a2s_youtube_support.ctx
ytdlp = a2s_youtube_support.ytdlp


SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)


CAP = 5


LAST_FRAME = 66


def test_frame_timestamps_chapters_first_then_cue_phrases_spaced() -> None:
    cues = [(30.0, 'as you can see here'), (33.0, 'this slide shows'), (100.0, 'plain')]
    stamps = frames.frame_timestamps(CHAPTERS, cues)
    assert stamps == [1.0, 31.0, 66.0]  # 34.0 is within the gap of 31.0


def test_frame_timestamps_respect_cap() -> None:
    chapters = [{'start_time': i * 60.0} for i in range(30)]
    assert len(frames.frame_timestamps(chapters, [], cap=CAP)) == CAP


class Hash(int):
    # imagehash stand-in: subtraction is hamming distance.

    def __sub__(self, other: int) -> int:
        return bin(int(self) ^ int(other)).count('1')


def test_dedupe_drops_near_duplicates(tmp_path: Path) -> None:
    paths = []
    for name in ('a-00001.png', 'a-00031.png', 'a-00066.png'):
        (tmp_path / name).write_bytes(b'x')
        paths.append(tmp_path / name)
    hashes = {
        'a-00001.png': Hash(0b0000),
        'a-00031.png': Hash(0b0001),
        'a-00066.png': Hash(0xFFFF),
    }
    kept = frames.dedupe(paths, lambda p: hashes[p.name])
    assert [p.name for p in kept] == ['a-00001.png', 'a-00066.png']
    assert not (tmp_path / 'a-00031.png').exists()
    assert frames.seconds_of(kept[1]) == LAST_FRAME


@pytest.mark.usefixtures('ytdlp')
def test_extract_frames_runs_ffmpeg_per_timestamp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ffmpeg_calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess:
        if cmd[0] == 'ffmpeg':
            ffmpeg_calls.append(cmd)
            Path(cmd[-1]).write_bytes(b'png')
            return subprocess.CompletedProcess(cmd, 0)
        Path(cmd[cmd.index('-o') + 1].replace('%(ext)s', 'mp4')).write_bytes(b'v')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    monkeypatch.setattr(frames.subprocess, 'run', fake_run)
    monkeypatch.setattr(listing.subprocess, 'run', fake_run)
    monkeypatch.setattr(frames.shutil, 'which', lambda _n: '/usr/bin/ffmpeg')
    monkeypatch.setattr(frames.importlib.util, 'find_spec', lambda _n: object())
    monkeypatch.setattr(frames, 'dedupe', lambda paths: paths)
    out = frames.extract_frames(VIDEO_A, [1.0, 66.0], tmp_path / 'f', prefix='vid')
    assert [p.name for p in out] == ['vid-00001.png', 'vid-00066.png']
    assert len(ffmpeg_calls) == TWO


@pytest.mark.usefixtures('ytdlp')
def test_a_hung_ffmpeg_skips_that_timestamp_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess:
        if cmd[0] == 'ffmpeg':
            assert kw['timeout'] == frames.FFMPEG_TIMEOUT_S
            if '-ss' in cmd and cmd[cmd.index('-ss') + 1] == '1.0':
                raise subprocess.TimeoutExpired(cmd, frames.FFMPEG_TIMEOUT_S)
            Path(cmd[-1]).write_bytes(b'png')
            return subprocess.CompletedProcess(cmd, 0)
        Path(cmd[cmd.index('-o') + 1].replace('%(ext)s', 'mp4')).write_bytes(b'v')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    monkeypatch.setattr(frames.subprocess, 'run', fake_run)
    monkeypatch.setattr(listing.subprocess, 'run', fake_run)
    monkeypatch.setattr(frames.shutil, 'which', lambda _n: '/usr/bin/ffmpeg')
    monkeypatch.setattr(frames.importlib.util, 'find_spec', lambda _n: object())
    monkeypatch.setattr(frames, 'dedupe', lambda paths: paths)
    out = frames.extract_frames(VIDEO_A, [1.0, 66.0], tmp_path / 'f', prefix='vid')
    assert [p.name for p in out] == ['vid-00066.png']


def test_frames_need_ffmpeg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(frames.shutil, 'which', lambda _n: None)
    with pytest.raises(YtDlpError, match='ffmpeg'):
        frames.extract_frames(VIDEO_A, [1.0], tmp_path)


@pytest.mark.usefixtures('ytdlp')
def test_run_with_frames_references_stills_in_markdown(
    ctx: Ctx,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')
    monkeypatch.setattr(
        frames,
        'extract_frames',
        lambda _url, stamps, out, prefix: [
            out / f'{prefix}-{int(s):05d}.png' for s in stamps
        ],
    )
    summary = yt_run.run(ctx, args(frames=True))
    unit = ctx.store.get_by_uri(VIDEO_A)
    assert unit is not None
    assert (
        '![frame at 00:01](assets/frames/aaaaaaaaaaa-00001.png)'
        in ctx.store.read_markdown(unit.id)
    )
    assert unit.meta['frames']['66.0'] == 'assets/frames/aaaaaaaaaaa-00066.png'
    assert summary.done == 1


@pytest.mark.usefixtures('ytdlp')
def test_frame_failure_keeps_the_transcript(
    ctx: Ctx,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx.store.add_unit('youtube', VIDEO_A, kind='video')

    def no_ffmpeg(*_a: object, **_k: object) -> list:
        raise YtDlpError('ffmpeg is required for --frames but was not found on PATH')

    monkeypatch.setattr(frames, 'extract_frames', no_ffmpeg)
    summary = yt_run.run(ctx, args(frames=True))
    assert ctx.store.get_by_uri(VIDEO_A).status == 'done'  # type: ignore[union-attr]
    assert 'ffmpeg' in summary.errors[0]


@pytest.mark.parametrize(
    'script', ['ingest_youtube.py', 'transcribe.py', 'youtube_brain.py']
)
def test_every_youtube_entry_point_declares_the_frames_dependencies(script: str) -> None:
    header = (SCRIPTS_DIR / script).read_text('utf-8').split('# ///')[1]
    assert '"pillow"' in header
    assert '"imagehash"' in header
