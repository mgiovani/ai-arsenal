import math
import re
import sys
from typing import Any
from urllib.parse import urlparse

from anything_to_skill.laya import client
from anything_to_skill.laya.questions import agree, ask_probs
from anything_to_skill.sources.web.frontier import Link

# one 100-way choice was uncalibrated; ask pairwise
PAGE_INSTRUCTIONS = 'Does this page match the goal?'
# page first, goal last ranked best
PAGE_MATCH = ['The page matches the goal.', 'The page does not match the goal.']
# asking about the video, title first, ranked better
VIDEO_INSTRUCTIONS = 'Is this video about the topic?'
VIDEO_ON_TOPIC = ['The video is about the topic.', 'The video is not about the topic.']
CANDIDATES_PER_SIGNAL = 100
ANCHOR_CHARS = 50
PATH_CHARS = 40
TITLE_CHARS = 70
_PATH_SEPARATORS = re.compile(r'[-_/.]+')
_EXTENSION = re.compile(r'\.(html?|php|aspx?|md)$', re.I)


def _describe(link: Link) -> str:
    path = _PATH_SEPARATORS.sub(' ', _EXTENSION.sub('', urlparse(link.url).path)).strip()
    parts = [
        link.anchor.strip()[:ANCHOR_CHARS],
        path[-PATH_CHARS:],
        link.heading.strip()[:ANCHOR_CHARS],
    ]
    return ' | '.join(p for p in parts if p) or link.url[:PATH_CHARS]


def _match_prob(
    name: str, state: str, instructions: str, options: list[str]
) -> tuple[float, bool]:
    forward, backward = ask_probs(state, {name: (instructions, options)})[name]
    return (forward[0] + backward[0]) / 2, agree(forward, backward) is not None


def _video_title(entry: dict[str, Any]) -> str:
    title = ' '.join(str(entry.get('title') or '').split())[:TITLE_CHARS]
    return title or str(entry.get('url', ''))[:PATH_CHARS]


class LayaScorer:
    def __init__(self, goal: str) -> None:
        # later failures give neutral scores: order only
        self.goal = goal
        client.get_router()
        self._warned = False

    # keep raw probability: unsure ranks between
    def score(
        self,
        goal: str,
        page_title: str,  # noqa: ARG002 - the linking page says nothing about the candidate
        heading_path: str,  # noqa: ARG002
        candidates: list[Link],
    ) -> list[float]:
        try:
            scores = [
                _match_prob(
                    'page',
                    f'Page: {_describe(link)}\nGoal: {goal or self.goal}',
                    PAGE_INSTRUCTIONS,
                    PAGE_MATCH,
                )[0]
                for link in candidates
            ]
        except Exception as exc:  # noqa: BLE001 - benign by design, see class docstring
            if not self._warned:
                print(
                    f'laya brain: falling back to neutral scores ({exc})', file=sys.stderr
                )
                self._warned = True
            return [0.5] * len(candidates)
        return scores


class LayaVideoRanker:
    def __init__(self, goal: str) -> None:
        # failures raise: ranking decides what gets fetched
        self.goal = goal
        client.get_router()

    # 20-way choice is uncalibrated; ask pairwise
    def candidates(self, options: list[str], hits: list[int]) -> list[int]:
        if len(options) <= 2 * CANDIDATES_PER_SIGNAL:
            return list(range(len(options)))
        by_keywords = sorted(
            (i for i, h in enumerate(hits) if h > 0), key=lambda i: (-hits[i], i)
        )[:CANDIDATES_PER_SIGNAL]
        return sorted({*by_keywords, *self._nearest(options, CANDIDATES_PER_SIGNAL)})

    def _nearest(self, options: list[str], k: int) -> list[int]:
        query, *rows = (
            [float(x) for x in v] for v in client.embed_fn()([self.goal, *options])
        )
        norm = math.sqrt(sum(x * x for x in query)) or 1.0
        sims = [
            sum(a * b for a, b in zip(query, row, strict=True))
            / (norm * (math.sqrt(sum(x * x for x in row)) or 1.0))
            for row in rows
        ]
        return sorted(range(len(rows)), key=lambda i: -sims[i])[:k]

    def score(
        self, entries: list[dict[str, Any]], hits: list[int]
    ) -> tuple[list[float | None], list[bool]]:
        # raw mean: 0.5 on disagreement buried real differences
        options = [_video_title(e) for e in entries]
        scores: list[float | None] = [None] * len(entries)
        agreed = [False] * len(entries)
        for i in self.candidates(options, hits):
            scores[i], agreed[i] = _match_prob(
                'video',
                f'Video title: {options[i]}\nTopic: {self.goal}',
                VIDEO_INSTRUCTIONS,
                VIDEO_ON_TOPIC,
            )
        return scores, agreed

    def judge(self, evidence: list[str]) -> list[float]:
        # same question as `score`: scores comparable
        return [
            _match_prob(
                'video', f'{text}\nTopic: {self.goal}', VIDEO_INSTRUCTIONS, VIDEO_ON_TOPIC
            )[0]
            for text in evidence
        ]
