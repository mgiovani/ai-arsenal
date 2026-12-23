#!/usr/bin/env python3

from __future__ import annotations

import re
from typing import NamedTuple

from style_rules import (
    SHADOW_PROPS,
    _find_named_colors,
    _font_size_below_floor,
    _font_size_token,
    _is_all_zero,
    _is_color_bearing_prop,
    _is_radius_prop,
    _shadow_ok,
    _svg_font_size_below_floor,
)

STYLE_BLOCK_RE = re.compile(r'<style\b[^>]*>(.*?)</style>', re.IGNORECASE | re.DOTALL)
STYLE_ATTR_RE = re.compile(
    r"""(?<![\w-])style\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE
)
PRESENTATION_ATTR_RE = re.compile(
    r"""(?<![\w-])(fill|stroke|stop-color|color|flood-color|lighting-color)"""
    r"""\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.IGNORECASE,
)
RADIUS_ATTR_RE = re.compile(
    r"""(?<![\w-])(rx|ry)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE
)
SVG_FONT_SIZE_ATTR_RE = re.compile(
    r"""(?<![\w-])font-size\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE
)
DECL_RE = re.compile(r'([a-zA-Z-][\w-]*)\s*:\s*([^;{}]+)(?=[;}])')
LENGTH_RE = re.compile(
    r'(?<![\w.-])(-?(?:\d*\.)?\d+)'
    r'(px|rem|em|ch|ex|lh|rlh|vw|vh|vmin|vmax|vi|vb|dvh|svh|lvh|dvw|svw|lvw|'
    r'cqw|cqh|cqi|cqb|cqmin|cqmax|cm|mm|in|pt|pc|q)\b',
    re.IGNORECASE,
)
BREAKPOINTS = frozenset({'600px', '720px', '860px', '1100px'})
AT_PRELUDE_RE = re.compile(r'@(?:media|container)[^{]*')
CSS_COMMENT_RE = re.compile(r'/\*.*?\*/', re.DOTALL)
CSS_STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'')
STYLE_ATTR_INTERP_RE = re.compile(r'\$\{[^}]*\}')
STYLE_ATTR_UNITLESS_RE = re.compile(r'^-?(\d*\.)?\d+$')
HEX_RE = re.compile(r'#([0-9a-fA-F]{3,8})\b')
COLOR_FUNC_RE = re.compile(
    r'\b(rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\(', re.IGNORECASE
)
SAMPLE_MARKER = '/*SAMPLE*/'
HEX_FULL_LEN = 6


class Violation(NamedTuple):
    line: int
    rule: str
    snippet: str


def _line_at(html: str, pos: int) -> int:
    return html.count('\n', 0, pos) + 1


def _hex_violations(html: str, text: str, offset: int) -> list[Violation]:
    out = []
    for m in HEX_RE.finditer(text):
        digits = m.group(1)
        if (
            len(digits) == HEX_FULL_LEN
            and digits[0:2].lower() == digits[2:4].lower() == digits[4:6].lower()
        ):
            continue
        out.append(Violation(_line_at(html, offset + m.start()), 'hex', m.group(0)))
    return out


def _color_function_violations(html: str, text: str, offset: int) -> list[Violation]:
    # color-mix( never matches: '-' breaks COLOR_FUNC_RE.
    return [
        Violation(_line_at(html, offset + m.start()), 'color-function', m.group(0))
        for m in COLOR_FUNC_RE.finditer(text)
    ]


def _style_block_regions(html: str) -> list[tuple[str, int]]:
    return [(m.group(1), m.start(1)) for m in STYLE_BLOCK_RE.finditer(html)]


def _css_regions(html: str) -> list[tuple[str, int]]:
    regions = _style_block_regions(html)
    for m in STYLE_ATTR_RE.finditer(html):
        group_index = 1 if m.group(1) is not None else 2
        regions.append((m.group(group_index), m.start(group_index)))
    return regions


def _scrub_css_text(text: str) -> str:
    # Same length, newlines kept: line numbers hold.

    def _blank(match: re.Match[str]) -> str:
        return ''.join(ch if ch == '\n' else ' ' for ch in match.group(0))

    text = CSS_COMMENT_RE.sub(_blank, text)
    return CSS_STRING_RE.sub(_blank, text)


def _root_exempt_spans(scrubbed: str) -> list[tuple[int, int]]:
    # Depth-0 :root rules exempt, nested blocks included.
    spans: list[tuple[int, int]] = []
    depth = 0
    prelude_start = 0
    open_pos: int | None = None
    for i, ch in enumerate(scrubbed):
        if ch == '{':
            if depth == 0:
                prelude = scrubbed[prelude_start:i].strip()
                open_pos = i if prelude.startswith(':root') else None
            depth += 1
        elif ch == '}':
            depth = max(depth - 1, 0)
            if depth == 0:
                if open_pos is not None:
                    spans.append((open_pos, i))
                    open_pos = None
                prelude_start = i + 1
    return spans


def _in_spans(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= pos < end for start, end in spans)


def _length_is_zero(number: str) -> bool:
    try:
        return float(number) == 0
    except ValueError:
        return False


def _raw_length_violations(html: str, text: str, offset: int) -> list[Violation]:
    scrubbed = _scrub_css_text(text)
    root_spans = _root_exempt_spans(scrubbed)
    prelude_spans = [(m.start(), m.end()) for m in AT_PRELUDE_RE.finditer(scrubbed)]

    out = []
    for m in LENGTH_RE.finditer(scrubbed):
        if _in_spans(m.start(), root_spans) or _in_spans(m.start(), prelude_spans):
            continue
        if _length_is_zero(m.group(1)):
            continue
        out.append(
            Violation(_line_at(html, offset + m.start()), 'raw-length', m.group(0))
        )

    for start, end in prelude_spans:
        if _in_spans(start, root_spans):
            continue
        for lm in LENGTH_RE.finditer(scrubbed[start:end]):
            if lm.group(0) not in BREAKPOINTS:
                pos = start + lm.start()
                out.append(
                    Violation(_line_at(html, offset + pos), 'raw-length', lm.group(0))
                )
    return out


def _style_attr_violations(html: str) -> list[Violation]:
    # Strip ${...} first: it may contain ';'.
    out = []
    for m in STYLE_ATTR_RE.finditer(html):
        group_index = 1 if m.group(1) is not None else 2
        value_text = m.group(group_index)
        base_offset = m.start(group_index)
        stripped = STYLE_ATTR_INTERP_RE.sub('', value_text)
        for raw_decl in stripped.split(';'):
            decl = raw_decl.strip()
            if not decl:
                continue
            prop, sep, value = decl.partition(':')
            prop = prop.strip()
            value = value.strip()
            ok = (
                bool(sep)
                and prop.startswith('--')
                and (value == '' or STYLE_ATTR_UNITLESS_RE.match(value))
            )
            if not ok:
                out.append(Violation(_line_at(html, base_offset), 'style-attr', decl))
    return out


def _presentation_attr_regions(html: str) -> list[tuple[str, int]]:
    regions = []
    for m in PRESENTATION_ATTR_RE.finditer(html):
        group_index = 2 if m.group(2) is not None else 3
        regions.append((m.group(group_index), m.start(group_index)))
    return regions


def _css_declaration_violations(html: str, text: str, offset: int) -> list[Violation]:
    out = []
    for m in DECL_RE.finditer(text):
        prop, value = m.group(1).lower(), m.group(2)
        value_offset = offset + m.start(2)
        if _is_color_bearing_prop(prop):
            for local_pos, word in _find_named_colors(value):
                out.append(
                    Violation(
                        _line_at(html, value_offset + local_pos), 'named-color', word
                    )
                )
        if _is_radius_prop(prop) and not _is_all_zero(value):
            out.append(
                Violation(
                    _line_at(html, value_offset), 'radius', f'{prop}: {value.strip()}'
                )
            )
        if prop in SHADOW_PROPS and not _shadow_ok(prop, value):
            out.append(
                Violation(
                    _line_at(html, value_offset), 'shadow', f'{prop}: {value.strip()}'
                )
            )
        if prop in ('font-size', 'font') or prop.startswith('--text'):
            token = _font_size_token(value)
            if token is not None and _font_size_below_floor(token):
                out.append(
                    Violation(
                        _line_at(html, value_offset),
                        'font-size',
                        f'{prop}: {value.strip()}',
                    )
                )
    return out


def check(html: str) -> list[Violation]:
    violations: list[Violation] = []

    for text, offset in _css_regions(html):
        violations += _hex_violations(html, text, offset)
        violations += _color_function_violations(html, text, offset)
        violations += _css_declaration_violations(html, text, offset)

    for text, offset in _style_block_regions(html):
        violations += _raw_length_violations(html, text, offset)

    violations += _style_attr_violations(html)

    for value, offset in _presentation_attr_regions(html):
        violations += _hex_violations(html, value, offset)
        violations += _color_function_violations(html, value, offset)
        for local_pos, word in _find_named_colors(value):
            violations.append(
                Violation(_line_at(html, offset + local_pos), 'named-color', word)
            )

    for m in RADIUS_ATTR_RE.finditer(html):
        group_index = 2 if m.group(2) is not None else 3
        value = m.group(group_index)
        if value.strip() != '0':
            violations.append(
                Violation(_line_at(html, m.start(1)), 'radius', f'{m.group(1)}="{value}"')
            )

    for m in SVG_FONT_SIZE_ATTR_RE.finditer(html):
        value = m.group(1) if m.group(1) is not None else m.group(2)
        if _svg_font_size_below_floor(value):
            violations.append(
                Violation(_line_at(html, m.start()), 'font-size', f'font-size="{value}"')
            )

    violations += [
        Violation(_line_at(html, m.start()), 'sample', SAMPLE_MARKER)
        for m in re.finditer(re.escape(SAMPLE_MARKER), html)
    ]

    violations.sort(key=lambda v: v.line)
    return violations
