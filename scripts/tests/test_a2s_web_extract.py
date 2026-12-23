# ruff: noqa: PLR2004
import pytest
import trafilatura
from anything_to_skill.sources.web import extract, frontier

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import fixture_text, page, para

no_real_browser = a2s_web_support.no_real_browser


def test_pre_blocks_survive_as_fences_via_the_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = fixture_text('pre_heavy.html')
    real = trafilatura.extract
    monkeypatch.setattr(
        trafilatura,
        'extract',
        lambda *_a, **_k: 'Indexes let the planner avoid scanning.',
    )
    md, title = extract.to_markdown(html, 'http://x/docs/cookbook.html')
    assert title == 'Indexing Cookbook'
    assert md.count('```') // 2 >= 3
    assert 'CREATE INDEX idx_orders_customer ON orders (customer_id);' in md
    assert 'Copyright Acme' not in md
    monkeypatch.setattr(trafilatura, 'extract', real)
    md2, _ = extract.to_markdown(html, 'http://x/docs/cookbook.html')
    assert 'CREATE INDEX idx_open_orders' in md2


def test_prose_only_pages_do_not_trigger_the_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = []
    monkeypatch.setattr(
        extract, '_via_html_to_markdown', lambda *a: called.append(a) or 'alt'
    )
    md, title = extract.to_markdown(page('Statistics'), 'http://x/docs/s.html')
    assert 'Statistics' in md
    assert title == 'Statistics'
    assert not called


def test_content_container_is_found_with_balanced_nesting() -> None:
    html = (
        '<div id="top"><nav>menu</nav><div id="docContent"><div><p>a</p></div>'
        '<pre>code</pre></div><footer>foot</footer></div>'
    )
    assert extract.content_container(html) == (
        '<div id="docContent"><div><p>a</p></div><pre>code</pre></div>'
    )
    with_main = '<div id="content">x</div><main><p>m</p></main>'
    assert extract.content_container(with_main) == '<main><p>m</p></main>'
    assert extract.content_container('<p>plain</p>') == '<p>plain</p>'


def test_resolve_links_absolutizes_and_unwraps_same_page_links() -> None:
    md = (
        '# [uv](https://h/uv/getting-started/#uv)\n'
        'See [guides](../guides/ "Guides") and [top](#top) and [ext](https://x.io/a).\n'
        '```\n[keep](../as-is/)\n```\n'
    )
    out = extract.resolve_links(md, 'https://h/uv/getting-started/')
    assert out.splitlines()[0] == '# uv'
    assert '[guides](https://h/uv/guides/ "Guides")' in out
    assert 'and top and' in out
    assert '[ext](https://x.io/a)' in out
    assert '[keep](../as-is/)' in out


def test_js_shell_and_blocked_detection() -> None:
    assert extract.is_js_shell(fixture_text('js_shell.html'))
    assert not extract.is_js_shell(page('Doc'))
    assert not extract.is_js_shell('<html><body>tiny</body></html>')
    assert extract.is_blocked(fixture_text('blocked.html'))
    long_doc = page('Doc', para('captcha handling') * 40)
    assert not extract.is_blocked(long_doc)


def test_extract_links_absolute_deduped_with_heading_context() -> None:
    html = (
        '<h2>Tuning</h2><a href="/docs/a.html#top">Tune <b>a</b></a>'
        '<a href="/docs/a.html#other">again</a><a href="mailto:x@y.z">mail</a>'
        '<h2>Backup</h2><a href="b.html">Backup</a>'
    )
    links = frontier.extract_links(html, 'http://x/docs/index.html')
    assert [(link.url, link.anchor, link.heading) for link in links] == [
        ('http://x/docs/a.html', 'Tune a', 'Tuning'),
        ('http://x/docs/b.html', 'Backup', 'Backup'),
    ]


def test_extract_links_keeps_the_named_anchor_over_the_nav_bar_one() -> None:
    # Regression: first-wins kept the nav-bar 'Next'.
    html = (
        '<a href="/d/using-explain.html">Next</a>'
        '<ul><li><a href="/d/using-explain.html">14.1. Using EXPLAIN</a></li></ul>'
    )
    (link,) = frontier.extract_links(html, 'http://x/d/performance-tips.html')
    assert link.anchor == '14.1. Using EXPLAIN'
