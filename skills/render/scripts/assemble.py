#!/usr/bin/env python3

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from gate import check

USAGE = """Inline a render page's local stylesheet/script links into one file, then
gate the result against the skill's monochrome, square-corner, token-only
design contract (zero hue anywhere, radius 0, no shadows/blur, no raw CSS
length outside :root, no leftover sample data).

Usage: assemble.py INPUT.html [-o OUTPUT.html] [--allow-sample] [--check-only]
"""

LINK_RE = re.compile(r'<link\b([^>]*)>', re.IGNORECASE)
SCRIPT_SRC_RE = re.compile(r'<script\b([^>]*)>\s*</script>', re.IGNORECASE)
ATTR_RE = re.compile(r"""([a-zA-Z:_][a-zA-Z0-9:_.-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
REMOTE_HREF_RE = re.compile(r'^(?:[a-z][a-z0-9+.-]*:)?//', re.IGNORECASE)
ASSETS_DIR = Path(__file__).resolve().parent.parent / 'assets'


def _parse_attrs(attr_text: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in ATTR_RE.finditer(attr_text):
        name, dq, sq = match.groups()
        attrs[name.lower()] = dq if dq is not None else sq
    return attrs


def _is_local(href: str) -> bool:
    return bool(href) and not REMOTE_HREF_RE.match(href) and not href.startswith('data:')


def _read_local(base_dir: Path, href: str, kind: str) -> str:
    path = (base_dir / href).resolve()
    if path.is_file():
        return path.read_text(encoding='utf-8')
    # ponytail: copied templates fall back to assets/
    fallback = ASSETS_DIR / Path(href).name
    if fallback.is_file():
        return fallback.read_text(encoding='utf-8')
    raise FileNotFoundError(f'missing {kind} referenced by input: {href} ({path})')


def inline_assets(html: str, base_dir: Path) -> str:
    def repl_link(match: re.Match[str]) -> str:
        attrs = _parse_attrs(match.group(1))
        href = attrs.get('href', '')
        if attrs.get('rel', '').lower() != 'stylesheet' or not _is_local(href):
            return match.group(0)
        css = _read_local(base_dir, href, 'stylesheet')
        if '</style' in css.lower():
            raise ValueError(f'{href}: inlined CSS contains a literal "</style"')
        return f'<style>{css}</style>'

    def repl_script(match: re.Match[str]) -> str:
        attrs = _parse_attrs(match.group(1))
        src = attrs.get('src', '')
        if not _is_local(src):
            return match.group(0)
        js = _read_local(base_dir, src, 'script')
        if '</script' in js.lower():
            raise ValueError(f'{src}: inlined JS contains a literal "</script"')
        return f'<script>{js}</script>'

    html = LINK_RE.sub(repl_link, html)
    return SCRIPT_SRC_RE.sub(repl_script, html)


def main() -> int:
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument(
        'input', type=Path, help='source HTML with local <link>/<script> refs'
    )
    parser.add_argument(
        '-o', '--output', type=Path, help='write assembled HTML here (default: stdout)'
    )
    parser.add_argument(
        '--allow-sample', action='store_true', help='allow a leftover /*SAMPLE*/ marker'
    )
    parser.add_argument(
        '--check-only', action='store_true', help='gate only, never write output'
    )
    args = parser.parse_args()

    if not args.input.is_file():
        raise SystemExit(f'error: input not found: {args.input}')
    html = args.input.read_text(encoding='utf-8')

    try:
        assembled = inline_assets(html, args.input.resolve().parent)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(f'error: {exc}') from exc

    violations = [
        v for v in check(assembled) if not (args.allow_sample and v.rule == 'sample')
    ]
    if violations:
        report_path = args.output if args.output else args.input
        for v in violations:
            print(  # noqa: T201 -- CLI script, stdlib-only by design
                f'{report_path}:{v.line}: {v.rule}: {v.snippet}', file=sys.stderr
            )
        return 1

    if not args.check_only:
        if args.output:
            args.output.write_text(assembled, encoding='utf-8')
        else:
            print(assembled)  # noqa: T201 -- CLI script, stdlib-only by design
    return 0


if __name__ == '__main__':
    sys.exit(main())
