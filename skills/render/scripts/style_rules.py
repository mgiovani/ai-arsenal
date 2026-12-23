#!/usr/bin/env python3

from __future__ import annotations

import re

FONT_SIZE_TOKEN_RE = re.compile(r'^(-?\d*\.?\d+)(px|rem|em|%)$', re.IGNORECASE)
FONT_SIZE_SMALL_KEYWORDS = {'xx-small', 'x-small', 'small', 'smaller'}
FONT_SIZE_FLOOR_PX = 15
FONT_SIZE_FLOOR_EM = FONT_SIZE_FLOOR_PX / 16  # 0.9375rem/em at a 16px root
FONT_SIZE_FLOOR_PERCENT = FONT_SIZE_FLOOR_EM * 100  # 93.75%
VAR_RE = re.compile(r'var\([^)]*\)')
WORD_RE = re.compile(r'[a-zA-Z]+')
BOX_SHADOW_PART_RE = re.compile(
    r'^\s*inset\s+0\s+0\s+0\s+(?:1px|var\(--hair\))\s+var\(--[\w-]+\)\s*$'
)

ALLOWED_KEYWORDS = {
    'transparent',
    'currentcolor',
    'inherit',
    'initial',
    'unset',
    'revert',
    'none',
}

NAMED_COLORS = frozenset(
    """aliceblue antiquewhite aqua aquamarine azure beige bisque black
    blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse
    chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan
    darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta
    darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
    darkslateblue darkslategray darkslategrey darkturquoise darkviolet
    deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite
    forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green
    greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender
    lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
    lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon
    lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue
    lightyellow lime limegreen linen magenta maroon mediumaquamarine
    mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
    mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
    mistyrose moccasin navajowhite navy oldlace olive olivedrab orange
    orangered orchid palegoldenrod palegreen paleturquoise palevioletred
    papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red
    rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell
    sienna silver skyblue slateblue slategray slategrey snow springgreen
    steelblue tan teal thistle tomato turquoise violet wheat white
    whitesmoke yellow yellowgreen""".split()  # noqa: SIM905 -- readable as prose, not a list literal
)

COLOR_PROP_PREFIXES = ('border', 'outline', 'text-decoration', 'column-rule')
COLOR_PROPS = {
    'color',
    'background',
    'background-color',
    'fill',
    'stroke',
    'caret-color',
    'accent-color',
    'scrollbar-color',
    'stop-color',
}
SHADOW_PROPS = {'box-shadow', 'text-shadow', 'filter', 'backdrop-filter'}


def _is_color_bearing_prop(prop: str) -> bool:
    return prop in COLOR_PROPS or prop.startswith(COLOR_PROP_PREFIXES)


def _is_radius_prop(prop: str) -> bool:
    return (
        prop in ('rx', 'ry')
        or prop == 'border-radius'
        or (prop.startswith('border-') and prop.endswith('-radius'))
    )


def _is_all_zero(value: str) -> bool:
    tokens = value.replace('!important', '').split()
    return bool(tokens) and all(token in ('0', '0px') for token in tokens)


def _shadow_ok(prop: str, value: str) -> bool:
    v = value.strip()
    if prop == 'box-shadow':
        return v.lower() == 'none' or all(
            BOX_SHADOW_PART_RE.match(part) for part in v.split(',')
        )
    if prop == 'text-shadow':
        return v.lower() == 'none'
    if prop == 'filter':
        lowered = v.lower()
        return 'drop-shadow' not in lowered and 'blur(' not in lowered
    return prop != 'backdrop-filter'


def _font_size_token(value: str) -> str | None:
    # Skip family list: its words mimic tokens.
    meta = value.split(',', 1)[0]
    for raw_token in meta.split():
        token = raw_token.split('/', 1)[0]
        if FONT_SIZE_TOKEN_RE.match(token) or token.lower() in FONT_SIZE_SMALL_KEYWORDS:
            return token
    return None


def _font_size_below_floor(token: str) -> bool:
    m = FONT_SIZE_TOKEN_RE.match(token)
    if not m:
        return token.lower() in FONT_SIZE_SMALL_KEYWORDS
    num, unit = float(m.group(1)), m.group(2).lower()
    if unit == 'px':
        return num < FONT_SIZE_FLOOR_PX
    if unit in ('rem', 'em'):
        return num < FONT_SIZE_FLOOR_EM
    return num < FONT_SIZE_FLOOR_PERCENT  # unit == '%'


def _svg_font_size_below_floor(value: str) -> bool:
    # SVG bare numbers are px-equivalent.
    value = value.strip()
    if 'var(' in value or 'calc(' in value:
        return False
    if _font_size_token(value) is not None:
        return _font_size_below_floor(value)
    try:
        return float(value) < FONT_SIZE_FLOOR_PX  # unitless, SVG user units
    except ValueError:
        return False


def _find_named_colors(value: str) -> list[tuple[int, str]]:
    scrubbed = VAR_RE.sub(lambda m: ' ' * len(m.group(0)), value)
    return [
        (m.start(), m.group(0))
        for m in WORD_RE.finditer(scrubbed)
        if m.group(0).lower() in NAMED_COLORS
        and m.group(0).lower() not in ALLOWED_KEYWORDS
    ]
