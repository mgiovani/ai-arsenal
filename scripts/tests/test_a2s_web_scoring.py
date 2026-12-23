from types import SimpleNamespace

import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import discover, frontier, sitemap_rank

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import (
    PLAIN_ROBOTS,
    BoostZzz,
    Site,
    by_priority,
    make_net,
    run_async,
    seed,
    urlset,
)

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def test_rules_scorer_prefers_keyword_scope_and_docs() -> None:
    scorer = frontier.RulesScorer('postgres indexing performance', '/docs/')
    links = [
        frontier.Link('http://x/docs/indexing-performance.html', 'Indexing'),
        frontier.Link('http://x/docs/misc.html', 'Misc'),
        frontier.Link('http://x/blog/indexing.html', 'Indexing'),
        frontier.Link('http://x/docs/logo.png', 'Indexing'),
    ]
    good, plain, out_of_scope, image = scorer.score('', '', '', links)
    assert good > plain
    assert good > out_of_scope
    assert image == 0.0
    assert all(0.0 <= s <= 1.0 for s in (good, plain, out_of_scope))


def test_rules_scorer_ranks_site_chrome_behind_content() -> None:
    scorer = frontier.RulesScorer('postgres indexing performance')
    paths = ['contact', 'privacy-policy', 'shop/cart', 'tag/sql', 'author/jane', 'about']
    chrome = scorer.score('', '', '', [frontier.Link(f'http://x/{p}') for p in paths])
    content = scorer.score('', '', '', [frontier.Link('http://x/docs/tutorial/basics')])[
        0
    ]
    assert all(c < content for c in chrome)
    assert all(0.0 <= c <= 1.0 for c in chrome)


def test_rules_scorer_keeps_chrome_paths_the_goal_asks_for() -> None:
    scorer = frontier.RulesScorer('privacy policy design')
    asked, other = scorer.score(
        '', '', '', [frontier.Link('http://x/privacy'), frontier.Link('http://x/contact')]
    )
    assert asked > other


def test_rules_scorer_weighs_goal_terms_by_rarity_and_stems_plurals() -> None:
    # 'sql' is everywhere here; rare terms decide.
    scorer = frontier.RulesScorer('psql SQL indexing query performance', '/docs/')
    names = [f'sql-cmd{i}' for i in range(40)]
    names += ['performance-tips', 'indexes-types', 'psql-tricks', 'unrelated-page']
    links = [frontier.Link(f'http://x/docs/{n}.html') for n in names]
    by_name = dict(zip(names, scorer.score('', '', '', links), strict=True))
    common = by_name['sql-cmd0']
    assert len({by_name[n] for n in names[:40]}) == 1
    assert by_name['performance-tips'] > common
    assert by_name['indexes-types'] > common
    assert by_name['psql-tricks'] > common
    assert common > by_name['unrelated-page']


def test_rules_hits_are_the_idf_weighted_share_of_goal_terms_present() -> None:
    scorer = frontier.RulesScorer('psql indexing performance', '/docs/')
    names = [f'sql-cmd{i}' for i in range(30)] + ['performance-tips', 'indexes-tuning']
    links = [frontier.Link(f'http://x/docs/{n}.html') for n in names]
    links.append(frontier.Link('http://x/docs/using-explain.html', '14.1 Indexing'))
    hits = scorer.hits('', links)
    assert hits[0] == 0.0
    assert all(0 < h <= 1 for h in hits[-3:])
    assert hits[-1] == pytest.approx(hits[-2])
    assert hits[-1] != pytest.approx(hits[-3])


def test_make_scorer_rules_and_laya_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    logs: list[str] = []
    assert isinstance(
        frontier.make_scorer('g', 'rules', None, logs.append), frontier.RulesScorer
    )

    def missing(_name: str) -> None:
        raise ImportError('no laya')

    monkeypatch.setattr(frontier.importlib, 'import_module', missing)
    scorer = frontier.make_scorer('sql indexing', 'laya', '/docs/', logs.append)
    assert isinstance(scorer, frontier.RulesScorer)
    assert 'unavailable' in logs[-1]

    class Broken:
        def __init__(self, _goal: str) -> None:
            pass

        def score(self, *_a: object) -> list[float]:
            raise RuntimeError('model exploded')

    monkeypatch.setattr(
        frontier.importlib, 'import_module', lambda _n: SimpleNamespace(LayaScorer=Broken)
    )
    logs.clear()
    guarded = frontier.make_scorer('sql indexing', 'laya', '/docs/', logs.append)
    links = [frontier.Link('http://x/docs/sql-indexing.html')]
    first = guarded.score('sql indexing', '', '', links)
    guarded.score('sql indexing', '', '', links)
    assert first[0] > 0
    assert len(logs) == 1
    assert 'failed' in logs[0]


def test_brain_laya_breaks_rules_ties_but_cannot_outweigh_a_rules_lead(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression: Laya's score swamped the rules lead.
    monkeypatch.setattr(sitemap_rank, 'make_scorer', lambda *_a, **_k: BoostZzz())
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/sitemap.xml',
        urlset('/d/indexing.html', '/d/aaa.html', '/d/zzz.html', '/d/o.html'),
        'application/xml',
    )
    seed(ctx, site.url + '/d/', '/d/')
    run_async(discover.discover(ctx, site.url + '/d/', '/d/', make_net(), 'laya'))
    assert by_priority(ctx, site) == ['indexing', 'zzz', 'aaa', 'o']


def test_brain_laya_only_reorders_the_rules_shortlist_and_logs_overlap_only(
    site: Site, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sitemap_rank, 'make_scorer', lambda *_a, **_k: BoostZzz())
    monkeypatch.setattr(sitemap_rank, 'LAYA_SHORTLIST', 2)
    site.text('/robots.txt', PLAIN_ROBOTS)
    site.text(
        '/sitemap.xml',
        urlset('/d/indexing.html', '/d/aaa.html', '/d/o.html', '/d/zzz.html'),
        'application/xml',
    )
    seed(ctx, site.url + '/d/', '/d/')
    run_async(discover.discover(ctx, site.url + '/d/', '/d/', make_net(), 'laya'))
    assert by_priority(ctx, site)[2:] == ['o', 'zzz']
    log = ctx.store.get_meta('web.sitemap_rank')[site.url + '/d/']
    assert log == {
        'n': sitemap_rank.RANK_N,
        'candidates': 4,
        'shortlist': 2,
        'overlap': 0.4,
    }
