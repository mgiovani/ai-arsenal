import re
from collections import Counter
from urllib.parse import urlsplit

from anything_to_skill.core.store import Store
from anything_to_skill.sources.web.extract import _LINK

BOILERPLATE_KEY = 'web.boilerplate'
MIN_FENCE = 3  # shortest line length counted as prose
EDGE_HEAD = 3  # leading prose lines checked for site banners
EDGE_TAIL = 8  # trailing prose lines checked for footers
# linked banners repeat on far fewer pages
LINKED_EDGE_THRESHOLD = 0.05
LINKED_EDGE_MIN_PAGES = 3
MAX_STRIP_PASSES = 3
NAV_TEXT_MAX = 120  # room for chapter titles in nav bars
_RULE = re.compile(r'([-*_])(\s*\1){2,}')
_NAV_ANCHOR = re.compile(r'(prev(ious)?|next|up|home)( page)?', re.I)
_LINK_TARGET = re.compile(r'\]\([^)]*\)')


def _key(line: str) -> str:
    # link targets ignored: they differ per page
    return _LINK_TARGET.sub('](_)', line.strip())


def find_boilerplate(
    docs: dict[int, str],
    threshold: float = 0.5,
    min_docs: int = 5,
    edge_threshold: float = 0.3,
) -> tuple[set[str], set[str]]:
    if len(docs) < min_docs:
        return set(), set()
    # headings and fences repeat legitimately: exempt
    anywhere: Counter[str] = Counter()
    # banners/footers sit at edges: lower threshold
    edges: Counter[str] = Counter()
    for md in docs.values():
        lines = _prose_lines(md)
        anywhere.update({_key(ln) for ln in lines})
        edges.update({_key(ln) for ln in _edge(lines)})
    return (
        {k for k, n in anywhere.items() if n / len(docs) > threshold},
        {k for k, n in edges.items() if _edge_repeated(k, n, len(docs), edge_threshold)},
    )


def _edge_repeated(key: str, pages: int, total: int, threshold: float) -> bool:
    # extractor only sometimes keeps banners: lower bar
    if pages / total >= threshold:
        return True
    return (
        pages >= LINKED_EDGE_MIN_PAGES
        and pages / total >= LINKED_EDGE_THRESHOLD
        and bool(_LINK.search(key))
    )


def remove_boilerplate(
    docs: dict[int, str], anywhere: set[str], edge: set[str]
) -> dict[int, str]:
    if not anywhere and not edge:
        return {}
    out = {}
    for key, md in docs.items():
        drop = anywhere | (edge & {_key(ln) for ln in _edge(_prose_lines(md))})
        kept, in_fence, changed = [], False, False
        for line in md.splitlines():
            if line.lstrip().startswith('```'):
                in_fence = not in_fence
            elif not in_fence and _is_prose(line.strip()) and _key(line) in drop:
                changed = True
                continue
            kept.append(line)
        if changed:
            out[key] = _collapse_blanks(kept)
    return out


def _collapse_blanks(lines: list[str]) -> str:
    # blank runs inside code are content
    out, in_fence, blanks = [], False, 0
    for line in lines:
        if line.lstrip().startswith('```'):
            in_fence = not in_fence
        if not in_fence and not line.strip():
            blanks += 1
            if blanks > 1:
                continue
        else:
            blanks = 0
        out.append(line)
    return '\n'.join(out).strip() + '\n'


def _nav_anchors(line: str) -> int:
    return sum(
        bool(_NAV_ANCHOR.fullmatch(m.group(1).strip())) for m in _LINK.finditer(line)
    )


def _nav_items(lines: list[str]) -> list[range]:
    # a nav table's title row repeats heading
    items, in_fence, i = [], False, 0
    while i < len(lines):
        line = lines[i].strip()
        fence = line.startswith('```')
        in_fence ^= fence
        if in_fence or fence:
            i += 1
        elif line.startswith('|'):
            end = i
            while end < len(lines) and lines[end].strip().startswith('|'):
                end += 1
            if sum(_nav_anchors(ln) for ln in lines[i:end]) >= 2:  # noqa: PLR2004
                items.append(range(i, end))
            i = end
        else:
            if (
                _is_prose(line)
                and _nav_anchors(line)
                and not line.endswith(('.', '!', '?'))  # a nav bar is not a sentence
                and len(_LINK.sub('', line)) <= NAV_TEXT_MAX
            ):
                items.append(range(i, i + 1))
            i += 1
    return items


def strip_nav(md: str) -> str:
    # per page, so no repetition threshold needed
    lines = md.splitlines()
    items = _nav_items(lines)
    nav = {i for item in items for i in item}
    prose = [i for i, ln in enumerate(lines) if i not in nav and _is_prose(ln.strip())]
    drop = {
        i
        for item in items
        if sum(p < item.start for p in prose) < EDGE_HEAD
        or sum(p >= item.stop for p in prose) < EDGE_TAIL
        for i in item
    }
    if not drop:
        return md
    kept = [ln for i, ln in enumerate(lines) if i not in drop]
    while kept and (not kept[0].strip() or _RULE.fullmatch(kept[0].strip())):
        kept.pop(0)
    while kept and (not kept[-1].strip() or _RULE.fullmatch(kept[-1].strip())):
        kept.pop()
    return _collapse_blanks(kept)


def strip_host_boilerplate(store: Store) -> int:
    by_host: dict[str, dict[int, str]] = {}
    original: dict[int, str] = {}
    # all stored pages, covering multi-site workspaces
    for unit in store.units(source='web', status='done'):
        if unit.md_path:
            host = urlsplit(unit.uri).netloc.lower()
            original[unit.id] = store.read_markdown(unit.id)
            by_host.setdefault(host, {})[unit.id] = strip_nav(original[unit.id])
    # remembered: stripped lines stop looking repeated
    known = store.get_meta(BOILERPLATE_KEY, {})
    changed = 0
    for host, host_docs in by_host.items():
        docs = dict(host_docs)
        anywhere = set(known.get(host, {}).get('anywhere', []))
        edge = set(known.get(host, {}).get('edge', []))
        # stripping shifts lines into edges; iterate
        for _ in range(MAX_STRIP_PASSES):
            found_anywhere, found_edge = find_boilerplate(docs)
            anywhere |= found_anywhere
            edge |= found_edge
            if not (dropped := remove_boilerplate(docs, anywhere, edge)):
                break
            docs = {**docs, **dropped}
        known[host] = {'anywhere': sorted(anywhere), 'edge': sorted(edge)}
        for unit_id, markdown in docs.items():
            if markdown != original[unit_id]:
                store.finish(unit_id, markdown)
                changed += 1
    store.set_meta(BOILERPLATE_KEY, known)
    return changed


def _edge(lines: list[str]) -> list[str]:
    return [*lines[:EDGE_HEAD], *lines[max(EDGE_HEAD, len(lines) - EDGE_TAIL) :]]


def _is_prose(line: str) -> bool:
    # table rows and rules repeat; never boilerplate
    return (
        len(line) >= MIN_FENCE
        and not line.startswith(('#', '|'))
        and not _RULE.fullmatch(line)
    )


def _prose_lines(md: str) -> list[str]:
    lines, in_fence = [], False
    for raw in md.splitlines():
        line = raw.strip()
        if line.startswith('```'):
            in_fence = not in_fence
        elif not in_fence and _is_prose(line):
            lines.append(line)
    return lines
