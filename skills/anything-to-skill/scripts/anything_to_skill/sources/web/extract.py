import html as htmllib
import re
from urllib.parse import urldefrag, urljoin

SHELL_TEXT_MAX = 200
BLOCKED_TEXT_MAX = 3000
_PRE = re.compile(r'<pre[\s>]', re.I)
_NAMES = r'(?:docContent|doc-content|main-content|markdown-body|md-content|content|main)'
# priority order: first matching tier wins
_CONTAINERS = [
    re.compile(r'<(main|article)\b[^>]*>', re.I),
    re.compile(r'<(div|section)\b[^>]*\brole="main"[^>]*>', re.I),
    re.compile(rf'<(div|section)\b[^>]*\bid="{_NAMES}"[^>]*>', re.I),
    re.compile(
        rf'<(div|section)\b[^>]*\bclass="(?:[^"]*\s)?{_NAMES}(?:\s[^"]*)?"[^>]*>', re.I
    ),
]
_TITLE = re.compile(r'<title[^>]*>(.*?)</title>', re.I | re.S)
_H1 = re.compile(r'^#\s+(.+)$', re.M)
_DROP = re.compile(r'<(script|style|noscript|template)\b.*?</\1>|<!--.*?-->', re.I | re.S)
_TAG = re.compile(r'<[^>]+>')
_BLOCKED = re.compile(
    r'just a moment|attention required|verify you are (a )?human|are you a robot'
    r'|access denied|captcha|checking your browser|request blocked|unusual traffic',
    re.I,
)
_LINK = re.compile(r'(?<!!)\[([^\]]*)\]\(\s*<?([^)\s>]*)>?(\s+"[^"]*")?\s*\)')
_EXCLUDED = ['nav', 'aside', 'footer', 'script', 'style']


def visible_text(html: str) -> str:
    return ' '.join(htmllib.unescape(_TAG.sub(' ', _DROP.sub(' ', html))).split())


def is_js_shell(html: str) -> bool:
    return len(visible_text(html)) < SHELL_TEXT_MAX and '<script' in html.lower()


def is_blocked(text: str) -> bool:
    # long pages may merely mention a captcha
    plain = visible_text(text)
    return len(plain) < BLOCKED_TEXT_MAX and bool(_BLOCKED.search(plain))


def _fences(md: str) -> int:
    return sum(1 for line in md.splitlines() if line.lstrip().startswith('```')) // 2


def _title(html: str, md: str) -> str | None:
    if m := _TITLE.search(html):
        text = ' '.join(htmllib.unescape(m.group(1)).split())
        if text:
            return text
    m = _H1.search(md)
    return (m.group(1) or '').strip() or None if m else None


def content_container(html: str) -> str:
    for pattern in _CONTAINERS:
        if m := pattern.search(html):
            tag = re.compile(rf'<{m.group(1)}\b|</{m.group(1)}\s*>', re.I)
            depth = 0
            for t in tag.finditer(html, m.start()):
                depth += 1 if t.group(0)[1] != '/' else -1
                if depth == 0:
                    return html[m.start() : t.end()]
            return html[m.start() :]
    return html


def _via_html_to_markdown(html: str, url: str) -> str:
    from html_to_markdown import (  # noqa: PLC0415 - lazy heavy dep
        ConversionOptions,
        convert,
    )

    fragment = content_container(html)
    options = ConversionOptions(
        heading_style='atx',
        exclude_selectors=_EXCLUDED,
        skip_images=True,
        extract_metadata=False,
        base_url=url,
    )
    return (convert(fragment, options).content or '').strip()


def resolve_links(md: str, url: str) -> str:
    # trafilatura resolves `../x/` against the wrong base
    page = urldefrag(url)[0]

    def fix(m: re.Match[str]) -> str:
        text, href, title = m.group(1), m.group(2), m.group(3) or ''
        target = urljoin(url, href) if href else url
        return text if urldefrag(target)[0] == page else f'[{text}]({target}{title})'

    out, in_fence = [], False
    for line in md.split('\n'):
        if line.lstrip().startswith('```'):
            in_fence = not in_fence
        out.append(line if in_fence else _LINK.sub(fix, line))
    return '\n'.join(out)


def to_markdown(html: str, url: str) -> tuple[str, str | None]:
    import trafilatura  # noqa: PLC0415 - lazy heavy dep

    md = (
        trafilatura.extract(
            html,
            output_format='markdown',
            include_formatting=True,
            include_links=True,
            include_tables=True,
            include_comments=False,
            with_metadata=False,
            favor_recall=True,
        )
        or ''
    ).strip()
    # trafilatura can lose code fences
    if not md or len(_PRE.findall(html)) > _fences(md):
        alt = _via_html_to_markdown(html, url)
        if len(alt) >= len(md) // 2 or not md:
            md = alt
    md = resolve_links(md, url)
    return md, _title(html, md)
