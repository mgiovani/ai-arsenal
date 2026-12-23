import json
import subprocess
import sys
from pathlib import Path

import pytest
from anything_to_skill.core.workspace import Ctx

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import PLAIN_ROBOTS, Site, crawl, page, para, seed

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)


def test_cli_imports_without_web_dependencies() -> None:
    # Stdlib shims must not import crawler packages.
    code = (
        'import sys\n'
        "for m in ('curl_cffi', 'defusedxml', 'protego', 'trafilatura'):\n"
        '    sys.modules[m] = None\n'
        f'sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n'
        'import anything_to_skill.cli\n'
    )
    done = subprocess.run(
        [sys.executable, '-c', code],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(
    'shim', sorted(p.name for p in SCRIPTS_DIR.glob('*.py')), ids=lambda n: n
)
def test_every_shim_answers_help(shim: str) -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / shim), '--help'],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr


def test_ingest_web_shim_exposes_web_flags() -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / 'ingest_web.py'), '--help'],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0
    for flag in (
        '--brain',
        '--discover-only',
        '--min-delay',
        '--no-browser',
        '--max-pages',
    ):
        assert flag in done.stdout


def test_run_summary_shape_is_serialisable(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.html('/docs/', page('Home', para('Homes')))
    seed(ctx, site.url + '/docs/')
    payload = json.loads(crawl(ctx).to_json())
    assert payload['done'] == 1
    assert payload['errors'] == []
