#!/usr/bin/env python3

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# Six categories; DES owned by product-design-spec.
REQUIREMENT_ID_RE = re.compile(r'PRD-(FR|NFR|UX|SEC|DATA|DES)-\d{3,}')
HEADING_RE = re.compile(r'^(#{1,6})\s+(.*)$')
# Brief tier: requirements are bold-ID list items.
LIST_ITEM_ID_RE = re.compile(
    r'^\s*(?:[-*+]|\d+[.)])\s+\*\*(PRD-(?:FR|NFR|UX|SEC|DATA|DES)-\d{3,})\*\*'
)
PLACEHOLDER_RE = re.compile(r'\{\{[^}]*\}\}')
TODO_RE = re.compile(r'\b(TODO|TBD|FIXME)\b')
# Kept in sync with requirement-hygiene.md.
VAGUE_TERM_RE = re.compile(
    r'\b(fast|scalable|intuitive|robust|secure|seamless|user-friendly|performant)\b',
    re.IGNORECASE,
)
NEEDS_CLARIFICATION_RE = re.compile(r'\[NEEDS CLARIFICATION', re.IGNORECASE)
# Longest first: "MUST NOT" counts once.
OBLIGATION_RE = re.compile(r'\b(MUST NOT|MUST|SHALL NOT|SHALL|SHOULD NOT|SHOULD)\b')
COMMA_CONNECTOR_RE = re.compile(r',\s+(and|or)\s+', re.IGNORECASE)
NON_GOALS_HEADING_RE = re.compile(r'non[\s-]?goals?', re.IGNORECASE)
LINK_RE = re.compile(r'\]\(([^)]+)\)')
URL_SCHEME_RE = re.compile(r'^[a-zA-Z][a-zA-Z0-9+.-]*:')
GWT_KEYWORDS = ('given', 'when', 'then')


def _is_requirement_file(path: Path) -> bool:
    name = path.name.lower()
    return name == 'prd.md' or 'functional-requirements' in name


def find_requirement_blocks(lines: list[str]) -> list[dict]:
    # H4+ subheadings stay in the requirement body.
    blocks: list[dict] = []
    current: dict | None = None
    for i, line in enumerate(lines, start=1):
        m = HEADING_RE.match(line)
        if m and len(m.group(1)) <= 3:
            if current is not None:
                blocks.append(current)
                current = None
            if len(m.group(1)) == 3:
                current = {'line': i, 'heading': m.group(2).strip(), 'body': []}
            continue
        if current is not None:
            current['body'].append((i, line))
        elif LIST_ITEM_ID_RE.match(line):
            blocks.append({'line': i, 'heading': line.strip(), 'body': [(i, line)]})
    if current is not None:
        blocks.append(current)
    return blocks


def check_placeholders(path: Path, lines: list[str]) -> list[tuple]:
    findings = []
    for i, line in enumerate(lines, start=1):
        if PLACEHOLDER_RE.search(line):
            findings.append(
                ('CRITICAL', path, i, 'leftover template placeholder {{...}}')
            )
        if TODO_RE.search(line):
            findings.append(('CRITICAL', path, i, 'leftover TODO/TBD/FIXME marker'))
        if NEEDS_CLARIFICATION_RE.search(line):
            findings.append(
                (
                    'MAJOR',
                    path,
                    i,
                    'unresolved [NEEDS CLARIFICATION] tag — resolve before hand-off',
                )
            )
    return findings


def check_links(path: Path, lines: list[str]) -> list[tuple]:
    findings = []
    for i, line in enumerate(lines, start=1):
        for m in LINK_RE.finditer(line):
            target = m.group(1).strip()
            if not target or target.startswith('#') or URL_SCHEME_RE.match(target):
                continue
            target_path = target.split('#', 1)[0].strip()
            if not target_path:
                continue
            resolved = (path.parent / target_path).resolve()
            if not resolved.is_file():
                findings.append(('MAJOR', path, i, f'dangling link -> {target}'))
    return findings


def check_requirement_blocks(
    path: Path, lines: list[str]
) -> tuple[list[tuple], list[tuple[str, Path, int]]]:
    findings = []
    id_hits: list[tuple[str, Path, int]] = []
    is_req_file = _is_requirement_file(path)
    for block in find_requirement_blocks(lines):
        m = REQUIREMENT_ID_RE.search(block['heading'])
        if not m:
            if is_req_file:
                findings.append(
                    (
                        'CRITICAL',
                        path,
                        block['line'],
                        f'requirement heading with no valid ID: {block["heading"]!r}',
                    )
                )
            continue
        req_id = m.group(0)
        id_hits.append((req_id, path, block['line']))
        body_text = '\n'.join(text for _, text in block['body'])
        # Label-less Given/When/Then also counts as AC.
        has_label = bool(re.search(r'acceptance criteria', body_text, re.IGNORECASE))
        has_gwt = all(
            re.search(rf'\b{kw}\b', body_text, re.IGNORECASE) for kw in GWT_KEYWORDS
        )
        if not has_label and not has_gwt:
            findings.append(
                (
                    'MAJOR',
                    path,
                    block['line'],
                    f'{req_id}: missing Acceptance Criteria section',
                )
            )
        elif not has_gwt:
            findings.append(
                (
                    'MAJOR',
                    path,
                    block['line'],
                    f'{req_id}: acceptance criteria missing Given/When/Then',
                )
            )
        for line_no, text in block['body']:
            for vm in VAGUE_TERM_RE.finditer(text):
                findings.append(
                    ('MINOR', path, line_no, f'{req_id}: vague term {vm.group(0)!r}')
                )
            # Compound-requirement detection, scoped to normative (obligation) lines.
            obligations = OBLIGATION_RE.findall(text)
            if len(obligations) >= 2:
                findings.append(
                    (
                        'MAJOR',
                        path,
                        line_no,
                        f'{req_id}: compound requirement — {len(obligations)} obligations in one statement; split them',
                    )
                )
            elif obligations and COMMA_CONNECTOR_RE.search(text):
                findings.append(
                    (
                        'MINOR',
                        path,
                        line_no,
                        f'{req_id}: possible compound requirement (comma-joined clauses); consider splitting',
                    )
                )
    return findings, id_hits


def check_non_goals(
    md_paths: list[Path], texts: dict[Path, str], tier: str | None
) -> list[tuple]:
    if not md_paths:
        return []
    for text in texts.values():
        for line in text.splitlines():
            hm = HEADING_RE.match(line)
            if hm and NON_GOALS_HEADING_RE.search(hm.group(2)):
                return []
    severity = 'MINOR' if tier == 'small' else 'MAJOR'
    return [
        (
            severity,
            md_paths[0],
            1,
            'no Non-Goals section found — non-goals are mandatory at medium+ and expected at every tier',
        )
    ]
