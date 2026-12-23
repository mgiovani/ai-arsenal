import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

from anything_to_skill.core.models import Finding
from anything_to_skill.core.store import Store
from anything_to_skill.emit.verify import (
    _images,
    _routing,
)
from anything_to_skill.scan import credentials, injection, quotes, unicode

AUTHORED_MARK = 'authored'
MAX_AUTHORED_BLOCKS = 5
_FENCE_OPEN = re.compile(r'^[\s>]*(`{3,}|~{3,})(.*)$')
_LINK = re.compile(r'\[[^\]]*\]\(([^)\s]+)[^)]*\)')
_SRC_MARKER = re.compile(r'\(src:')
_SRC_LINK = re.compile(r'\[source\]\(')
_MIRROR_NAME = re.compile(r'\b(?:SOURCES|INDEX)\.md\b')
_COMMENT = re.compile(r'^(?:#|//|--|;|%|/\*|\*|<!--)(?:\s|$)')


def code_blocks(text: str) -> Iterator[tuple[int, str, str]]:
    fence = ''
    start, info, body = 0, '', []
    for n, line in enumerate(text.split('\n'), 1):
        m = _FENCE_OPEN.match(line)
        if not fence:
            if m:
                fence, start, info, body = m.group(1), n, m.group(2).strip(), []
        elif (
            m
            and m.group(1)[0] == fence[0]
            and len(m.group(1)) >= len(fence)
            and not m.group(2).strip()
        ):
            yield start, info, '\n'.join(body)
            fence = ''
        else:
            body.append(line)
    if fence:
        yield start, info, '\n'.join(body)


def corpus_lines(store: Store) -> set[str]:
    lines: set[str] = set()
    for unit in store.units(status='done'):
        if unit.kind != 'seed' and unit.md_path:
            lines.update(
                ' '.join(ln.split()) for ln in store.read_markdown(unit.id).split('\n')
            )
    return lines


def _lines_verbatim(body: str, lines: set[str]) -> bool:
    # comment/punctuation lines exempt; need one code line
    matched = False
    for raw in body.split('\n'):
        line = ' '.join(raw.split())
        if not line or not re.search(r'\w', line) or _COMMENT.match(line):
            continue
        if line not in lines:
            return False
        matched = True
    return matched


def _code(
    text: str, corpus: dict[int, str], lines: set[str]
) -> tuple[list[Finding], list[int]]:
    findings: list[Finding] = []
    authored: list[int] = []
    for line, info, body in code_blocks(text):
        needle = quotes.normalize(body)
        if not needle:
            continue
        if AUTHORED_MARK in info.split():
            authored.append(line)
        elif not any(needle in hay for hay in corpus.values()) and not _lines_verbatim(
            body, lines
        ):
            findings.append(
                Finding(
                    'code-not-verbatim',
                    'code block is not in the corpus, even line by line; copy it from a source '
                    f'or mark the fence `{AUTHORED_MARK}` (max {MAX_AUTHORED_BLOCKS} in the skill)',
                    line,
                    'hard',
                )
            )
    return findings, authored


def _links(rel: str, text: str, root: Path) -> list[Finding]:
    prose, _ = quotes._split_fences(text)  # noqa: SLF001
    out = []
    for m in _LINK.finditer(prose):
        target = m.group(1).split('#')[0]
        if not target or '://' in target or target.startswith('mailto:'):
            continue
        if not (root / rel).parent.joinpath(target).resolve().exists():
            line = prose.count('\n', 0, m.start()) + 1
            out.append(Finding('link-missing', f'{target} does not exist', line, 'hard'))
    return out


def _attribution(text: str, uris: list[str]) -> list[Finding]:
    out = []
    if _SRC_MARKER.search(text) or _SRC_LINK.search(text):
        out.append(
            Finding(
                'source-marker',
                'src marker or [source] link left in the skill',
                None,
                'hard',
            )
        )
    if _MIRROR_NAME.search(text):
        out.append(
            Finding(
                'source-mention',
                'mentions SOURCES.md or INDEX.md, which a compact skill drops',
                None,
                'hard',
            )
        )
    out += [
        Finding('source-url', f'mentions a source URL: {uri[:80]}', None, 'warn')
        for uri in uris
        if uri in text
    ]
    return out


def _file(
    rel: str,
    text: str,
    root: Path,
    ctx: tuple[dict[int, str], set[str], list[str]],
) -> tuple[list[Finding], list[int]]:
    corpus, lines, uris = ctx
    hard = rel == 'SKILL.md'
    findings = unicode.scan(text) + injection.scan(text)
    if not hard:
        findings = [replace(f, severity='warn') for f in findings]
    findings += credentials.scan(text)
    findings += (
        _attribution(text, uris)
        + _links(rel, text, root)
        + _images(rel, text, root, 'hard')
    )
    code, authored = _code(text, corpus, lines)
    findings += code
    if hard:
        findings += _routing(rel, text, root, 'hard')
    return findings, authored
