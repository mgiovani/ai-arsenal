# yt-dlp, whisper, ffmpeg are faked.
import argparse
import json
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from anything_to_skill.core.models import RunSummary
from anything_to_skill.core.workspace import Ctx, Workspace
from anything_to_skill.laya import brain
from anything_to_skill.sources.youtube import (
    asr,
    funnel,
    listing,
    run as yt_run,
)

FIXTURES = Path(__file__).parent / 'fixtures' / 'anything_to_skill' / 'youtube'


PLAYLIST = 'https://www.youtube.com/playlist?list=PLdemo'


VIDEO_A = 'https://www.youtube.com/watch?v=aaaaaaaaaaa'


VIDEO_C = 'https://www.youtube.com/watch?v=ccccccccccc'


THREE = 3


TWO = 2


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text('utf-8')


class FakeYtDlp:
    # Replaces subprocess.run inside listing.py.

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.list_json = fixture('playlist_flat.json')
        self.info_json = fixture('video_info.json')
        self.vtt: str | None = fixture('manual.vtt')
        self.stderr = ''
        self.fail_stderr: str | None = None
        self.subs_stderr: str | None = None
        # Keyed by the URL's 11-character video id.
        self.infos: dict[str, str] = {}
        self.vtts: dict[str, str] = {}
        self.info_stderr: str | None = None
        self.info_429_once = False
        self.list_fail: dict[str, str] = {}

    def __call__(self, cmd: list[str], **_kw: object) -> subprocess.CompletedProcess:
        args = cmd[3:] if cmd[1] == '-m' else cmd[1:]
        self.calls.append(args)
        if self.fail_stderr:
            return subprocess.CompletedProcess(cmd, 1, '', self.fail_stderr)
        out = ''
        vid = re.search(r'([\w-]{11})$', args[-1])
        video = vid.group(1) if vid else ''
        if '--flat-playlist' in args:
            for tab, stderr in self.list_fail.items():
                if args[-1].endswith(tab):
                    return subprocess.CompletedProcess(cmd, 1, '', stderr)
            out = self.list_json
        elif '-J' in args:
            if self.info_429_once:
                self.info_429_once = False
                return subprocess.CompletedProcess(cmd, 1, '', 'HTTP Error 429')
            if self.info_stderr:
                return subprocess.CompletedProcess(cmd, 1, '', self.info_stderr)
            out = self.infos.get(video, self.info_json)
        elif '--write-subs' in args:
            if self.subs_stderr:
                return subprocess.CompletedProcess(cmd, 1, '', self.subs_stderr)
            text = self.vtts.get(video, self.vtt)
            if text is not None:
                target = Path(
                    args[args.index('-o') + 1].replace('%(id)s.%(ext)s', 'x.en.vtt')
                )
                target.write_text(text, 'utf-8')
        elif '-f' in args and args[args.index('-o') + 1].endswith('audio.%(ext)s'):
            Path(args[args.index('-o') + 1].replace('%(ext)s', 'm4a')).write_bytes(b'x')
        return subprocess.CompletedProcess(cmd, 0, out, self.stderr)


@pytest.fixture
def ytdlp(monkeypatch: pytest.MonkeyPatch) -> FakeYtDlp:
    fake = FakeYtDlp()
    monkeypatch.setattr(listing.subprocess, 'run', fake)
    monkeypatch.setattr(listing, '_command', lambda: ['yt-dlp'])
    return fake


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[Ctx]:
    ws = Workspace.create('demo', tmp_path)
    store = ws.open_store()
    store.set_meta('goal', 'postgres index performance')
    yield Ctx.open(ws, store)
    store.close()


def args(**over: object) -> argparse.Namespace:
    base = {
        'asr': False,
        'asr_model': None,
        'frames': False,
        'max_videos': None,
        'brain': 'rules',
        'rank_meta': None,
        'rank_transcripts': None,
    }
    return argparse.Namespace(**{**base, **over})


def seed(ctx: Ctx, uri: str = PLAYLIST) -> int:
    return ctx.store.add_unit('youtube', uri, kind='seed', priority=100.0)


CHAPTERS = [
    {'start_time': 0.0, 'title': 'Intro'},
    {'start_time': 65.0, 'title': 'B-trees'},
]


def fake_whisper(monkeypatch: pytest.MonkeyPatch, cues: list[tuple[float, str]]) -> list:
    seen: list = []

    def transcribe(audio: Path, model: str | None = None) -> list[tuple[float, str]]:
        seen.append((audio.name, model))
        return cues

    monkeypatch.setattr(asr, 'transcribe', transcribe)
    return seen


def throttle_events(ctx: Ctx) -> list[dict]:
    return ctx.store.throttle_events()


GOAL = 'backpropagation'


CLICKBAIT, HIDDEN, FILLER = 'aaaaaaaaaaa', 'bbbbbbbbbbb', 'ccccccccccc'


ONE_FIVE_TWO = '\n\n'.join(
    f'00:00:{i:02d}.000 --> 00:00:{i + 1:02d}.000\n{line}'
    for i, line in enumerate(
        ['welcome', 'today backpropagation', 'gradients flow back'], 1
    )
)


DEEP_LISTING = {
    '_type': 'playlist',
    'entries': [
        {'id': CLICKBAIT, 'title': 'Deep learning crash course'},
        {'id': HIDDEN, 'title': 'Episode 12'},
        {'id': FILLER, 'title': 'Cooking pasta'},
    ],
}


def info_for(video: str, description: str) -> str:
    return json.dumps(
        {'id': video, 'title': video, 'description': description, 'language': 'en'}
    )


class FunnelRanker:
    # Titles favor clickbait; later stages, the gem.

    def __init__(self, _goal: str = GOAL) -> None:
        self.judged: list[str] = []

    def score(self, entries: list[dict], _hits: list[int]) -> tuple[list, list[bool]]:
        by_title = {'Deep learning crash course': 0.9, 'Episode 12': 0.3}
        return [by_title.get(e['title'], 0.1) for e in entries], [True] * len(entries)

    def judge(self, evidence: list[str]) -> list[float]:
        self.judged += evidence
        return [0.9 if GOAL in text else 0.1 for text in evidence]


@pytest.fixture
def deep(ytdlp: FakeYtDlp) -> FakeYtDlp:
    ytdlp.list_json = json.dumps(DEEP_LISTING)
    ytdlp.infos = {
        CLICKBAIT: info_for(CLICKBAIT, 'a general overview'),
        HIDDEN: info_for(HIDDEN, 'we derive backpropagation step by step'),
        FILLER: info_for(FILLER, 'pasta'),
    }
    ytdlp.vtts = {HIDDEN: ONE_FIVE_TWO}
    ytdlp.vtt = 'WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nsmalltalk about nothing'
    return ytdlp


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(funnel.time, 'sleep', slept.append)
    return slept


@pytest.fixture
def funnel_ranker(monkeypatch: pytest.MonkeyPatch) -> type[FunnelRanker]:
    monkeypatch.setattr(brain, 'LayaVideoRanker', FunnelRanker)
    return FunnelRanker


def expand(ctx: Ctx, **over: object) -> RunSummary:
    seed(ctx)
    summary = RunSummary()
    yt_run.expand_seeds(ctx, args(max_videos=1, brain='laya', **over), summary)
    return summary


def chosen_ids(ctx: Ctx) -> list[str]:
    return [v.meta['video_id'] for v in ctx.store.units('youtube', kind='video')]


def cues(count: int, words: int = 12) -> list[tuple[float, str]]:
    return [
        (float(i * 10), ' '.join(f'w{i}x{j}' for j in range(words))) for i in range(count)
    ]
