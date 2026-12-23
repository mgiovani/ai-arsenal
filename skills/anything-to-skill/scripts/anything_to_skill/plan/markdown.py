import re
from collections.abc import Iterator

from anything_to_skill.core import tokens
from anything_to_skill.plan.priority import slugify

MIN_SPLIT_SEGMENTS = 2
TARGET_MAX = 4000
FENCE = re.compile(
    r'^ {0,3}(?:> ?)* {0,3}(`{3,}|~{3,})(.*)$'
)  # fences may sit in blockquotes
_H1 = re.compile(r'^# +(.+?)\s*$')
_LINK = re.compile(r'\[([^\]]*)\]\([^)]*\)')
_STAMP = re.compile(r'\s*\[\d{1,2}:\d{2}(?::\d{2})?\]\s*')


def walk_lines(text: str) -> Iterator[tuple[str, bool]]:
    fence: tuple[str, int] | None = None
    for line in text.splitlines(keepends=True):
        m = FENCE.match(line.rstrip('\r\n'))
        if fence is None:
            if m:
                fence = (m.group(1)[0], len(m.group(1)))
            yield line, fence is not None
        else:
            yield line, True
            if (
                m
                and m.group(1)[0] == fence[0]
                and len(m.group(1)) >= fence[1]
                and not m.group(2).strip()
            ):
                fence = None


def _split_before_heading(text: str, level: int) -> list[str]:
    prefix = '#' * level + ' '
    segs: list[str] = []
    cur = ''
    for line, protected in walk_lines(text):
        if cur and not protected and line.startswith(prefix):
            segs.append(cur)
            cur = ''
        cur += line
    return [*segs, cur] if cur else segs


def _split_paragraphs(text: str) -> list[str]:
    segs: list[str] = []
    cur = ''
    for line, protected in walk_lines(text):
        cur += line
        if not protected and not line.strip():
            segs.append(cur)
            cur = ''
    return [*segs, cur] if cur else segs


def _merge(pieces: list[str], limit: int) -> list[str]:
    out: list[str] = []
    cur = ''
    for piece in pieces:
        if cur and tokens.count(cur) + tokens.count(piece) > limit:
            out.append(cur)
            cur = ''
        cur += piece
    return [*out, cur] if cur else out


def split_text(
    text: str, limit: int = TARGET_MAX, levels: tuple[int, ...] = (2, 3)
) -> list[str]:
    # pieces concatenate back exactly; never cut fences
    if tokens.count(text) <= limit:
        return [text]
    # one oversized paragraph or fence stays whole
    if not levels:
        return _merge(_split_paragraphs(text), limit)
    segs = _split_before_heading(text, levels[0])
    if len(segs) < MIN_SPLIT_SEGMENTS:
        return split_text(text, limit, levels[1:])
    return _merge([p for s in segs for p in split_text(s, limit, levels[1:])], limit)


def _demote(body: str) -> str:
    return ''.join(
        f'#{line}' if not prot and line.startswith('#') else line
        for line, prot in walk_lines(body)
    )


def _headings(body: str) -> list[str]:
    return [
        line.strip()
        for line, prot in walk_lines(body)
        if not prot and re.match(r'^#{2,3} \S', line)
    ]


def _toc(body: str) -> str:
    rows = []
    for h in _headings(body):
        level = len(h) - len(h.lstrip('#'))
        title = h.lstrip('#').strip()
        rows.append(f'{"  " * (level - 2)}- [{title}](#{slugify(title)})')
    return '## Contents\n\n' + '\n'.join(rows) + '\n\n' if rows else ''


def _strip_h1(text: str) -> tuple[str | None, str]:
    head, _, rest = text.partition('\n')
    m = _H1.match(head)
    return (m.group(1), rest.lstrip('\n')) if m else (None, text)


def chapters_of(text: str) -> list[tuple[int, int, str]]:
    # text before first chapter belongs to it
    out: list[tuple[int, int, str]] = []
    start = end = 0
    for seg in _split_before_heading(text, 2):
        end += len(seg)
        if seg.startswith('## '):
            title = _STAMP.sub(' ', seg.partition('\n')[0].lstrip('#')).strip()
            out.append((start, end, title))
            start = end
    return out
