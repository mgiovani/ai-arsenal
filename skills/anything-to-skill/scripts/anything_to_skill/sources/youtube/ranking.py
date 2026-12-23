import re
from collections.abc import Callable
from typing import Any

from anything_to_skill.sources.youtube import funnel

BRAIN_WEIGHT = 0.7
KEYWORD_SATURATION = 3  # title goal words that saturate keyword score
UNJUDGED_LAYA = 0.5
# later stages read more, so weigh more
STAGE_WEIGHT = {'title': 1.0, 'meta': 2.0, 'text': 3.0}
SKIPPED_KEPT = 30
_STOPWORDS = {
    'the', 'and', 'for', 'with', 'from', 'that', 'this', 'about', 'how', 'use',
    'using', 'best', 'practices', 'guide', 'into', 'your', 'are',
    'core', 'work', 'works', 'concept', 'concepts', 'fundamentals', 'basics',
}  # fmt: skip
_WORD = re.compile(r'[a-z0-9][a-z0-9+#.]{2,}')
_ACRONYM = re.compile(r'\b[A-Z]{2}\b')
PLURAL_MIN_LEN = 4
_TITLE_WORD = re.compile(r'(?<![#\w])[a-z0-9]{2,}')
DUPLICATE_JACCARD = 0.6
SHORT_SECONDS = 90
MIN_SHARED_WORDS = 2


def _keywords(goal: str) -> set[str]:
    # keeps node.js; drops a sentence-ending '.'
    words = {w.rstrip('.') for w in _WORD.findall(goal.lower())} - _STOPWORDS
    # plural goal word "LLMs" must hit "LLM"
    return {w[:-1] if len(w) >= PLURAL_MIN_LEN and w.endswith('s') else w for w in words}


def _matcher(goal: str) -> Callable[[str], int]:
    # word start: "core" must not hit "hardcore"
    patterns = [re.compile(rf'\b{re.escape(w)}') for w in _keywords(goal)]
    # acronyms match whole word, or "air" hits "AI"
    patterns += [re.compile(rf'\b{a.lower()}\b') for a in set(_ACRONYM.findall(goal))]
    return lambda text: sum(bool(p.search(text.lower())) for p in patterns)


def _title_words(entry: dict[str, Any]) -> frozenset[str]:
    return (
        frozenset(_TITLE_WORD.findall(str(entry.get('title') or '').lower())) - _STOPWORDS
    )


def _duration(entry: dict[str, Any]) -> float:
    value = entry.get('duration')
    return float(value) if isinstance(value, int | float) else 0.0


def near_duplicates(a: dict[str, Any], b: dict[str, Any]) -> bool:
    wa, wb = _title_words(a), _title_words(b)
    shared = len(wa & wb)
    if not shared:
        return False
    if shared / len(wa | wb) >= DUPLICATE_JACCARD:
        return True
    short_first = 0 < min(_duration(a), _duration(b)) <= SHORT_SECONDS
    return short_first and shared >= MIN_SHARED_WORDS and (wa <= wb or wb <= wa)


def dedupe(entries: list[dict[str, Any]], order: list[int]) -> list[int]:
    # longer copy keeps slot; losers move behind
    kept: list[int] = []
    losers: list[int] = []
    for i in order:
        twin = next((k for k in kept if near_duplicates(entries[i], entries[k])), None)
        if twin is None:
            kept.append(i)
        elif _duration(entries[i]) > _duration(entries[twin]):
            kept[kept.index(twin)] = i
            losers.append(twin)
        else:
            losers.append(i)
    return kept + losers


def keyword_hits(entries: list[dict[str, Any]], goal: str) -> list[int]:
    match = _matcher(goal)
    return [match(_searchable(e)) for e in entries]


def _searchable(entry: dict[str, Any]) -> str:
    chapters = ' '.join(c.get('title', '') for c in entry.get('chapters') or [])
    tags = ' '.join(entry.get('tags') or [])
    return f'{entry.get("title", "")} {entry.get("description", "")} {chapters} {tags}'


def select(
    entries: list[dict[str, Any]], goal: str, cap: int
) -> list[tuple[dict, float]]:
    # a lone video is explicit: never filtered
    if len(entries) == 1:
        return [(entries[0], 0)]
    scored = [
        (e, float(h)) for e, h in zip(entries, keyword_hits(entries, goal), strict=True)
    ]
    matched = sorted((pair for pair in scored if pair[1] > 0), key=lambda p: -p[1])
    ranked = matched or scored
    order = dedupe([e for e, _ in ranked], list(range(len(ranked))))
    return [ranked[i] for i in order[:cap]]


def _row(
    entry: dict[str, Any], score: float, laya: float, keywords: int, ev: Any
) -> dict:
    return {
        'id': entry.get('id'),
        'title': ' '.join(str(entry.get('title') or '').split())[:80],
        'score': round(score, 3),
        'laya': round(laya, 3),
        'meta': None if ev.meta is None else round(ev.meta, 3),
        'transcript': None if ev.text is None else round(ev.text, 3),
        'keywords': keywords,
    }


def blend(
    entries: list[dict[str, Any]],
    goal: str,
    title: list[float | None],
    fun: funnel.Funnel | None,
) -> tuple[list[float], list[float], list[int]]:
    # unjudged gets neutral, never 0: keywords order
    hits = keyword_hits([fun.merged(e) if fun else e for e in entries], goal)
    laya, blended = [], []
    for i, entry in enumerate(entries):
        ev = fun.get(entry) if fun else funnel.Evidence()
        parts = [
            (STAGE_WEIGHT[stage], score)
            for stage, score in (
                ('title', title[i]),
                ('meta', ev.meta),
                ('text', ev.text),
            )
            if score is not None
        ]
        weight = sum(w for w, _ in parts)
        value = sum(w * s for w, s in parts) / weight if weight else UNJUDGED_LAYA
        laya.append(value)
        blended.append(
            BRAIN_WEIGHT * value
            + (1 - BRAIN_WEIGHT) * min(1.0, hits[i] / KEYWORD_SATURATION)
        )
    return blended, laya, hits


def rank(
    entries: list[dict[str, Any]],
    goal: str,
    cap: int,
    ranker: Any,
    fun: funnel.Funnel | None = None,
    sizes: tuple[int, int] = (0, 0),
) -> tuple[list[tuple[dict, float]], dict[str, Any]]:
    # title, then metadata, then captions rerank best
    title, agreed = ranker.score(entries, keyword_hits(entries, goal))
    blended, laya, hits = blend(entries, goal, title, fun)
    order = sorted(range(len(entries)), key=lambda i: (-blended[i], i))
    if fun and sizes[0]:
        fun.read_metadata(entries, order[: sizes[0]])
        blended, laya, hits = blend(entries, goal, title, fun)
        order = sorted(range(len(entries)), key=lambda i: (-blended[i], i))
    if fun and sizes[1]:
        fun.read_transcripts(entries, order[: sizes[1]])
        blended, laya, hits = blend(entries, goal, title, fun)
        order = sorted(range(len(entries)), key=lambda i: (-blended[i], i))
    order = dedupe(entries, order)
    rows = [
        _row(
            entries[i],
            blended[i],
            UNJUDGED_LAYA if title[i] is None else title[i],
            hits[i],
            fun.get(entries[i]) if fun else funnel.Evidence(),
        )
        for i in order
    ]
    record = {
        'method': 'laya',
        'candidates': len(entries),
        'judged': sum(t is not None for t in title),
        'cap': cap,
        'top_orders_agree': all(agreed[i] for i in order[:cap] if title[i] is not None),
        'funnel': fun.report if fun else {},
        'chosen': rows[:cap],
        'skipped': rows[cap : cap + SKIPPED_KEPT],
        'skipped_total': max(0, len(rows) - cap),
    }
    return [(entries[i], blended[i]) for i in order[:cap]], record
