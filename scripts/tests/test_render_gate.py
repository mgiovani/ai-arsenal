import pytest

from scripts.tests.render_assemble_support import _wrap_style, assemble

CLEAN_PAGE = """<!doctype html>
<html>
<head>
<style>
  :root { --bg: #fafafa; --ink: #0f0f0f; --hair: 1px; }
  body { background: var(--bg); color: var(--ink); border-radius: 0; }
  .btn { box-shadow: inset 0 0 0 var(--hair) var(--ink); }
  .mix { background: color-mix(in srgb, var(--ink) 20%, var(--bg)); }
</style>
</head>
<body>
  <p>issue #123 tracked here</p>
</body>
</html>
"""


def test_clean_neutral_page_passes() -> None:
    assert assemble.check(CLEAN_PAGE) == []


def test_teal_hex_fails() -> None:
    violations = assemble.check(_wrap_style('a { color: #008080; }'))
    assert any(v.rule == 'hex' and v.snippet == '#008080' for v in violations)


def test_rgb_function_fails() -> None:
    violations = assemble.check(_wrap_style('a { background: rgb(0,0,0); }'))
    assert any(v.rule == 'color-function' for v in violations)


def test_named_color_fails() -> None:
    violations = assemble.check(_wrap_style('a { color: teal; }'))
    assert any(v.rule == 'named-color' and v.snippet == 'teal' for v in violations)


def test_named_color_allowed_keyword_passes() -> None:
    violations = assemble.check(
        _wrap_style('a { color: currentColor; background: none; }')
    )
    assert violations == []


def test_border_radius_fails() -> None:
    violations = assemble.check(_wrap_style('.card { border-radius: 4px; }'))
    assert any(v.rule == 'radius' for v in violations)


def test_box_shadow_blur_fails() -> None:
    violations = assemble.check(
        _wrap_style('.card { box-shadow: 0 2px 8px var(--ink); }')
    )
    assert any(v.rule == 'shadow' for v in violations)


def test_box_shadow_allowed_inset_passes() -> None:
    violations = assemble.check(
        _wrap_style(
            ':root { --hair: 1px; }'
            ' .card { box-shadow: inset 0 0 0 var(--hair) var(--line); }'
        )
    )
    assert violations == []


def test_svg_rx_attribute_fails() -> None:
    violations = assemble.check('<svg><rect rx="6" ry="0"/></svg>')
    assert any(v.rule == 'radius' and 'rx' in v.snippet for v in violations)
    assert not any('ry' in v.snippet for v in violations)


def test_presentation_attribute_named_color_fails() -> None:
    violations = assemble.check('<svg><path fill="teal"/></svg>')
    assert any(v.rule == 'named-color' and v.snippet == 'teal' for v in violations)


def test_sample_marker_fails_without_flag() -> None:
    html = '<script>const DATA = /*SAMPLE*/{"a":1}/*SAMPLE*/;</script>'
    violations = assemble.check(html)
    sample_hits = sum(1 for v in violations if v.rule == 'sample')
    expected_markers = 2
    assert sample_hits == expected_markers


def test_issue_number_in_body_text_does_not_fail() -> None:
    assert assemble.check('<body><p>see issue #123 and #4567</p></body>') == []


# TC-1: text-shadow other than none fails.
def test_text_shadow_non_none_fails() -> None:
    violations = assemble.check(_wrap_style('.t { text-shadow: 0 1px 0 var(--ink); }'))
    assert any(v.rule == 'shadow' for v in violations)


# TC-2: filter: drop-shadow(...) fails.
def test_filter_drop_shadow_fails() -> None:
    violations = assemble.check(
        _wrap_style('.card { filter: drop-shadow(0 2px 4px var(--ink)); }')
    )
    assert any(v.rule == 'shadow' for v in violations)


# TC-3: filter: blur(...) fails too, not just drop-shadow.
def test_filter_blur_fails() -> None:
    violations = assemble.check(_wrap_style('.card { filter: blur(4px); }'))
    assert any(v.rule == 'shadow' for v in violations)


# TC-4: any backdrop-filter fails.
def test_backdrop_filter_fails() -> None:
    violations = assemble.check(_wrap_style('.card { backdrop-filter: blur(2px); }'))
    assert any(v.rule == 'shadow' for v in violations)


def test_svg_ry_attribute_fails() -> None:
    violations = assemble.check('<svg><rect rx="0" ry="6"/></svg>')
    assert any(v.rule == 'radius' and 'ry' in v.snippet for v in violations)


def test_presentation_attribute_hex_fails() -> None:
    violations = assemble.check('<svg><path fill="#008080"/></svg>')
    assert any(v.rule == 'hex' and v.snippet == '#008080' for v in violations)


# TC-7: rgb() in an SVG presentation attribute fails.
def test_presentation_attribute_rgb_fails() -> None:
    violations = assemble.check('<svg><path stroke="rgb(0,128,128)"/></svg>')
    assert any(v.rule == 'color-function' for v in violations)


def test_font_size_px_below_floor_fails() -> None:
    violations = assemble.check(_wrap_style('.meta { font-size: 12px; }'))
    assert any(v.rule == 'font-size' for v in violations)


# Floor in rem: 0.9375rem == 15px.
def test_font_size_rem_below_floor_fails() -> None:
    violations = assemble.check(_wrap_style('.meta { font-size: 0.8rem; }'))
    assert any(v.rule == 'font-size' for v in violations)


# TC-11: a small-size keyword fails regardless of unit.
def test_font_size_keyword_fails() -> None:
    violations = assemble.check(_wrap_style('.meta { font-size: small; }'))
    assert any(v.rule == 'font-size' for v in violations)


def test_font_shorthand_below_floor_fails() -> None:
    violations = assemble.check(
        _wrap_style('.meta { font: 600 12px/1.4 Geist, sans-serif; }')
    )
    assert any(v.rule == 'font-size' for v in violations)


def test_svg_font_size_attribute_fails() -> None:
    violations = assemble.check('<svg><text font-size="12">hi</text></svg>')
    assert any(v.rule == 'font-size' for v in violations)


def test_font_size_at_and_above_floor_passes() -> None:
    violations = assemble.check(
        _wrap_style('.body { font-size: 15px; } .h2 { font-size: 20px; }')
    )
    assert not any(v.rule == 'font-size' for v in violations)


def test_font_size_var_and_calc_allowed() -> None:
    violations = assemble.check(
        _wrap_style(
            '.a { font-size: var(--fs-body); } .b { font-size: calc(1rem - 2px); }'
        )
    )
    assert not any(v.rule == 'font-size' for v in violations)


# --- raw-length / style-attr gate -------------------------------------------


@pytest.mark.parametrize(
    ('css', 'expect_raw_length'),
    [
        ('.a{padding:12px}', True),
        ('.a{padding:var(--space-3)}', False),
        (':root{--space-3:12px}', False),
        (
            ':root:not([data-theme="light"])'
            '{@media (prefers-color-scheme: dark){--x:3px}}',
            False,
        ),
        ('.a{--mark-top:8px}', True),
        (
            '.a{margin:0px; flex:1 1 0; line-height:1.25; width:50%; '
            'transition:opacity 120ms; transform:rotate(45deg);}',
            False,
        ),
        ('.a{letter-spacing:-0.02em}', True),
        ('.a{max-width:62ch}', True),
        ('.a{height:70vh}', True),
        ('.a{font-size:1rem}', True),
        ('.a{width:calc(100% - 16px)}', True),
        ('.a{width:calc(100% - var(--space-4))}', False),
        ('@media (max-width:720px){.a{color:red}}', False),
        ('@media (max-width:700px){.a{color:red}}', True),
        ('/* by 1px */ .a{content:"12px"}', False),
    ],
)
def test_raw_length_case_table(css: str, expect_raw_length: bool) -> None:
    violations = assemble.check(_wrap_style(css))
    hit = any(v.rule == 'raw-length' for v in violations)
    assert hit == expect_raw_length


@pytest.mark.parametrize(
    ('style_value', 'expect_violation'),
    [
        ('--v:.42', False),
        ('--v:${n}', False),
        ('width:12px', True),
        ('--x:12px', True),
        ('color:var(--ink)', True),
        ('--v:${n}px', True),
    ],
)
def test_style_attr_case_table(style_value: str, expect_violation: bool) -> None:
    violations = assemble.check(f'<div style="{style_value}"></div>')
    hit = any(v.rule == 'style-attr' for v in violations)
    assert hit == expect_violation


def test_text_custom_property_below_floor_fails() -> None:
    violations = assemble.check(_wrap_style(':root{--text-sm:12px}'))
    assert any(v.rule == 'font-size' for v in violations)


def test_box_shadow_allows_hair_token_shadow_literal_still_rejected() -> None:
    # Bare 1px shadow also violates raw-length.
    violations = assemble.check(
        _wrap_style('.a { box-shadow: inset 0 0 0 1px var(--ink); }')
    )
    assert any(v.rule == 'raw-length' for v in violations)


# --- diagrams.js guard: only allowed .style. use is setProperty('--...')


# CL-4: RADIUS_ATTR_RE matches rx/ry case-insensitively, like its siblings.
def test_svg_uppercase_rx_attribute_fails() -> None:
    violations = assemble.check('<svg><rect RX="4"/></svg>')
    assert any(v.rule == 'radius' and 'RX' in v.snippet for v in violations)


def test_grayscale_hex_passes() -> None:
    assert assemble.check(_wrap_style('a { color: #7a7a7a; }')) == []


# Only 6-digit hex is checked for grayness.
def test_short_hex_fails_even_when_grayscale() -> None:
    violations = assemble.check(_wrap_style('a { color: #fff; }'))
    assert any(v.rule == 'hex' and v.snippet == '#fff' for v in violations)


def test_svg_font_size_var_allowed() -> None:
    violations = assemble.check('<svg><text font-size="var(--text-body)">hi</text></svg>')
    assert not any(v.rule == 'font-size' for v in violations)


def test_svg_font_size_unitless_at_floor_passes() -> None:
    violations = assemble.check('<svg><text font-size="20">hi</text></svg>')
    assert not any(v.rule == 'font-size' for v in violations)


def test_border_radius_multi_token_nonzero_fails() -> None:
    violations = assemble.check(_wrap_style('.card { border-radius: 0 0 4px 0; }'))
    assert any(v.rule == 'radius' for v in violations)


# TC-5: an all-zero border-radius with `!important` still passes.
def test_border_radius_important_zero_passes() -> None:
    violations = assemble.check(_wrap_style('.card { border-radius: 0 !important; }'))
    assert not any(v.rule == 'radius' for v in violations)
