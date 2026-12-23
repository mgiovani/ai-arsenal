# ruff: noqa: PLR2004
import json

import pytest
from anything_to_skill.core.models import EFFORT_BUDGET
from anything_to_skill.core.workspace import Ctx

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import PLAIN_ROBOTS, Site, crawl, page, para, seed

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def test_crawl_stops_before_the_token_budget_is_passed(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f'p{i}' for i in range(12)]
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/llms.txt',
        '# D\n\n' + ''.join(f'- [{n}]({{BASE}}/docs/{n}.html)\n' for n in names),
    )
    for name in names:
        site.html(
            f'/docs/{name}.html',
            page(name, ''.join(para(f'{name}{k}') for k in range(6))),
        )
    site.html('/docs/', page('Home', para('home')))
    seed(ctx, site.url + '/docs/')
    ctx.effort = 'quick'
    monkeypatch.setitem(EFFORT_BUDGET, 'quick', 1500)
    crawl(ctx, '--workers', '4')
    total = ctx.store.token_total()
    assert 0 < total <= 1500
    assert len(ctx.store.units(source='web', status='pending')) > 0


def big_dropped_page(ctx: Ctx, tokens_of: str = 'word ') -> int:
    uid = ctx.store.add_unit('web', 'https://elsewhere.test/big')
    ctx.store.finish(uid, tokens_of * 3000)
    return uid


def budget_site(site: Site) -> None:
    names = [f'p{i}' for i in range(6)]
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/llms.txt',
        '# D\n\n' + ''.join(f'- [{n}]({{BASE}}/docs/{n}.html)\n' for n in names),
    )
    for name in names:
        site.html(f'/docs/{name}.html', page(name, para(name)))
    site.html('/docs/', page('Home', para('home')))


def test_dropped_pages_do_not_count_against_the_crawl_budget(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression: user-dropped pages consumed the crawl budget.
    budget_site(site)
    monkeypatch.setitem(EFFORT_BUDGET, 'standard', 3000)
    dropped = big_dropped_page(ctx)
    assert ctx.store.token_total() > 3000
    seed(ctx, site.url + '/docs/')
    assert crawl(ctx).done == 0
    ctx.store.set_meta('dropped_units', {str(dropped): 'off-goal'})
    assert crawl(ctx, '--workers', '1').done > 0


def test_judge_drops_do_not_count_against_the_crawl_budget(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    budget_site(site)
    monkeypatch.setitem(EFFORT_BUDGET, 'standard', 3000)
    dropped = big_dropped_page(ctx)
    ctx.ws.judge_path.write_text(json.dumps({'drop': [{'id': dropped, 'reason': 'x'}]}))
    seed(ctx, site.url + '/docs/')
    assert crawl(ctx, '--workers', '1').done > 0
    ctx.ws.judge_path.write_text(
        json.dumps({'annotate_only': True, 'drop': [{'id': dropped, 'reason': 'x'}]})
    )
    assert ctx.dropped_ids() == set()
