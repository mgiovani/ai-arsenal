# Hyphenated skill dir: loaded by path.

import re
from pathlib import Path

import pytest

from scripts.tests.render_assemble_support import _wrap_style, assemble


def test_inline_assets_inlines_local_css_and_js(tmp_path: Path) -> None:
    (tmp_path / 'page.css').write_text('body { color: var(--ink); }')
    (tmp_path / 'page.js').write_text('const x = 1;')
    html = (
        '<link rel="stylesheet" href="page.css">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2">'
        '<script src="page.js"></script>'
    )

    out = assemble.inline_assets(html, tmp_path)

    assert '<style>body { color: var(--ink); }</style>' in out
    assert '<script>const x = 1;</script>' in out
    assert 'href="page.css"' not in out
    assert 'src="page.js"' not in out
    assert 'href="https://fonts.googleapis.com/css2"' in out


def test_inline_assets_missing_file_raises_clearly(tmp_path: Path) -> None:
    html = '<link rel="stylesheet" href="missing.css">'
    with pytest.raises(FileNotFoundError, match='missing.css'):
        assemble.inline_assets(html, tmp_path)


def test_main_reports_violations_and_exits_nonzero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    input_path = tmp_path / 'input.html'
    input_path.write_text(_wrap_style('a { color: teal; }'))
    monkeypatch.setattr('sys.argv', ['assemble.py', str(input_path), '--check-only'])

    assert assemble.main() == 1


def test_main_allow_sample_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    input_path = tmp_path / 'input.html'
    input_path.write_text('<script>const DATA = /*SAMPLE*/{}/*SAMPLE*/;</script>')
    monkeypatch.setattr(
        'sys.argv', ['assemble.py', str(input_path), '--check-only', '--allow-sample']
    )

    assert assemble.main() == 0


def test_main_writes_assembled_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / 'page.css').write_text('a { color: var(--ink); }')
    input_path = tmp_path / 'input.html'
    input_path.write_text('<link rel="stylesheet" href="page.css">')
    output_path = tmp_path / 'out.html'
    monkeypatch.setattr(
        'sys.argv', ['assemble.py', str(input_path), '-o', str(output_path)]
    )

    assert assemble.main() == 0
    assert '<style>a { color: var(--ink); }</style>' in output_path.read_text()


def test_main_missing_input_exits_with_clear_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / 'nope.html'
    monkeypatch.setattr('sys.argv', ['assemble.py', str(missing)])

    with pytest.raises(SystemExit, match='input not found'):
        assemble.main()


# It would prematurely close the wrapper tag.
def test_inline_assets_raises_on_literal_closing_style_tag(tmp_path: Path) -> None:
    (tmp_path / 'page.css').write_text('a::after { content: "</style>"; }')
    html = '<link rel="stylesheet" href="page.css">'
    with pytest.raises(ValueError, match='</style'):
        assemble.inline_assets(html, tmp_path)


def test_inline_assets_raises_on_literal_closing_script_tag(tmp_path: Path) -> None:
    (tmp_path / 'page.js').write_text('const s = "</script>";')
    html = '<script src="page.js"></script>'
    with pytest.raises(ValueError, match='</script'):
        assemble.inline_assets(html, tmp_path)


def test_inline_assets_falls_back_to_skill_assets_by_basename(
    tmp_path: Path,
) -> None:
    # Like a template copied to .cc-arsenal/renders/.
    html = '<link rel="stylesheet" href="../page.css">'

    out = assemble.inline_assets(html, tmp_path)

    real_css = assemble.ASSETS_DIR.joinpath('page.css').read_text(encoding='utf-8')
    assert f'<style>{real_css}</style>' in out


def test_main_in_place_output_same_as_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / 'page.css').write_text('a { color: var(--ink); }')
    page = tmp_path / 'review-x.html'
    page.write_text('<link rel="stylesheet" href="page.css">')
    monkeypatch.setattr('sys.argv', ['assemble.py', str(page), '-o', str(page)])

    assert assemble.main() == 0
    assert '<style>a { color: var(--ink); }</style>' in page.read_text()


# --- every shipped page must pass


RENDER_ASSETS_DIR = Path(__file__).resolve().parents[2] / 'skills' / 'render' / 'assets'


def _shipped_html_pages() -> list[Path]:
    pages = sorted(RENDER_ASSETS_DIR.glob('*.html'))
    pages += sorted((RENDER_ASSETS_DIR / 'templates').glob('*.html'))
    return pages


@pytest.mark.parametrize('page', _shipped_html_pages(), ids=lambda p: p.name)
def test_shipped_page_passes_gate(page: Path) -> None:
    assembled = assemble.inline_assets(page.read_text(encoding='utf-8'), page.parent)
    violations = [v for v in assemble.check(assembled) if v.rule != 'sample']
    assert violations == [], f'{page.name}: {violations}'


def test_diagrams_js_has_no_direct_style_writes() -> None:
    diagrams_js = RENDER_ASSETS_DIR / 'diagrams.js'
    if not diagrams_js.is_file():
        pytest.skip('diagrams.js not landed yet')
    text = diagrams_js.read_text(encoding='utf-8')
    for m in re.finditer(r'\.style\.', text):
        tail = text[m.end() : m.end() + len("setProperty('--")]
        assert tail == "setProperty('--", (
            f".style. used outside setProperty('--...') near: "
            f'{text[max(0, m.start() - 20) : m.end() + 20]!r}'
        )
