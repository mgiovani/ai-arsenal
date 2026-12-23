#!/usr/bin/env python3

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from requirement_checks import (
    check_links,
    check_non_goals,
    check_placeholders,
    check_requirement_blocks,
)

USAGE = """Validate a PRD: bad/duplicate IDs, missing acceptance criteria, leftover
placeholders, dangling links, vague requirement terms, a missing Non-Goals
section (mandatory at medium+), unresolved [NEEDS CLARIFICATION] tags, and
compound requirements that pack multiple behaviours into one statement.
Findings print as `SEVERITY  file:line  message`; exits nonzero on
CRITICAL/MAJOR."""

DEFAULT_DIR = 'docs/specs/prd'

SEVERITY_ORDER = {'CRITICAL': 0, 'MAJOR': 1, 'MINOR': 2}


def validate_tree(target_dir: Path, tier: str | None = None) -> list[tuple]:
    findings: list[tuple] = []
    id_locations: dict[str, list[tuple[Path, int]]] = {}
    if not target_dir.is_dir():
        return findings

    md_paths = sorted(target_dir.rglob('*.md'))
    texts: dict[Path, str] = {}
    for path in md_paths:
        text = path.read_text(errors='replace')
        texts[path] = text
        lines = text.splitlines()
        findings.extend(check_placeholders(path, lines))
        findings.extend(check_links(path, lines))
        block_findings, id_hits = check_requirement_blocks(path, lines)
        findings.extend(block_findings)
        for req_id, hit_path, line in id_hits:
            id_locations.setdefault(req_id, []).append((hit_path, line))

    findings.extend(check_non_goals(md_paths, texts, tier))

    for req_id, locations in id_locations.items():
        if len(locations) > 1:
            first_path, first_line = locations[0]
            for hit_path, line in locations[1:]:
                findings.append(
                    (
                        'CRITICAL',
                        hit_path,
                        line,
                        f'duplicate requirement ID {req_id} (first seen {first_path.name}:{first_line})',
                    )
                )
    return findings


def format_findings(findings: list[tuple], root: Path) -> tuple[str, dict]:
    ordered = sorted(findings, key=lambda f: (SEVERITY_ORDER[f[0]], str(f[1]), f[2]))
    lines = [
        f'{sev:<8} {path.relative_to(root)}:{line}  {msg}'
        for sev, path, line, msg in ordered
    ]

    counts = {'CRITICAL': 0, 'MAJOR': 0, 'MINOR': 0}
    for sev, *_ in findings:
        counts[sev] += 1
    lines.append('')
    lines.append(
        f'CRITICAL={counts["CRITICAL"]}  MAJOR={counts["MAJOR"]}  MINOR={counts["MINOR"]}'
    )
    lines.append(
        'READY' if counts['CRITICAL'] == 0 and counts['MAJOR'] == 0 else 'NOT READY'
    )
    return '\n'.join(lines), counts


def _selftest() -> bool:
    good = """# PRD

## Non-Goals

- Offline mode is out of scope for v1.

## Functional Requirements

### PRD-FR-001: User login

The system MUST authenticate the user via email and password.

**Acceptance criteria**

1. Given a registered user, when they submit valid credentials, then they are logged in.

### PRD-FR-002: Password reset

The system MUST send a password-reset email on request.

#### Detail notes

1. Given a registered user, when they request a reset, then an email is sent.
"""
    bad = """# PRD

## Functional Requirements

### PRD-FR-001: Login and notify

The system MUST log the user in and MUST send a confirmation email.
This should be fast and scalable. [NEEDS CLARIFICATION: which provider?]

**Acceptance criteria**

1. Given a user, when they log in, then a session starts.

### Bare Heading

Some text with a {{placeholder}} and a link to [notes](missing-notes.md).
"""
    with tempfile.TemporaryDirectory() as tmp:
        good_dir = Path(tmp) / 'good'
        good_dir.mkdir()
        (good_dir / 'PRD.md').write_text(good)
        good_findings = validate_tree(good_dir)
        good_counts = {'CRITICAL': 0, 'MAJOR': 0, 'MINOR': 0}
        for sev, *_ in good_findings:
            good_counts[sev] += 1
        assert good_counts == {'CRITICAL': 0, 'MAJOR': 0, 'MINOR': 0}, good_findings

        bad_dir = Path(tmp) / 'bad'
        bad_dir.mkdir()
        (bad_dir / 'PRD.md').write_text(bad)
        bad_findings = validate_tree(bad_dir)
        bad_sevs = [f[0] for f in bad_findings]
        # CRITICAL: {{placeholder}} + bare no-ID heading = 2
        assert bad_sevs.count('CRITICAL') == 2, bad_findings
        # Link, compound, clarification, Non-Goals: 4 MAJOR.
        assert bad_sevs.count('MAJOR') == 4, bad_findings
        # MINOR: vague 'fast' + vague 'scalable' = 2
        assert bad_sevs.count('MINOR') == 2, bad_findings
        text, counts = format_findings(bad_findings, bad_dir)
        assert 'NOT READY' in text

        # small tier downgrades the missing-Non-Goals finding to MINOR
        small_findings = validate_tree(bad_dir, tier='small')
        assert [f for f in small_findings if 'Non-Goals' in f[3]][0][0] == 'MINOR', (
            small_findings
        )

        # Brief tier: non-goal ID mentions are ignored.
        brief = """# Feature brief

## Non-Goals

- Bulk import lives in PRD-FR-050.

## Acceptance criteria

1. **PRD-FR-001** - Given a user, when they click export, then a CSV downloads.
2. **PRD-FR-002** - the system exports data.
"""
        brief_dir = Path(tmp) / 'brief'
        brief_dir.mkdir()
        (brief_dir / 'PRD.md').write_text(brief)
        brief_findings = validate_tree(brief_dir, tier='small')
        assert [f[0] for f in brief_findings].count('CRITICAL') == 0, brief_findings
        # Only FR-002 lacks AC; FR-050 ignored.
        major = [f for f in brief_findings if f[0] == 'MAJOR']
        assert len(major) == 1, brief_findings
        assert 'PRD-FR-002' in major[0][3], major
        assert not any('PRD-FR-050' in f[3] for f in brief_findings), brief_findings

    print('OK')
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument('--dir', default=DEFAULT_DIR, help='PRD directory to validate')
    parser.add_argument(
        '--tier',
        choices=['small', 'medium', 'big'],
        default=None,
        help='downgrades the missing-Non-Goals finding to MINOR at the small tier',
    )
    parser.add_argument('--selftest', action='store_true')
    args = parser.parse_args()

    if args.selftest:
        return 0 if _selftest() else 1

    target = Path(args.dir)
    findings = validate_tree(target, tier=args.tier)
    text, counts = format_findings(findings, target)
    print(text)
    return 1 if (counts['CRITICAL'] or counts['MAJOR']) else 0


if __name__ == '__main__':
    sys.exit(main())
