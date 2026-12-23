# ruff: noqa: PLR2004
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web import boilerplate, run as web_run

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import PLAIN_ROBOTS, Site, crawl, page, para, seed

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser
site = a2s_web_support.site


def strip_repeated_lines(docs: dict[int, str]) -> dict[int, str]:
    return boilerplate.remove_boilerplate(docs, *boilerplate.find_boilerplate(docs))


def test_boilerplate_keeps_table_headers_rules_and_code_blank_runs() -> None:
    table = '| Option | Description |\n| --- | --- |\n| a | b |'
    code = '```python\ndef f():\n    pass\n\n\ndef g():\n    pass\n```'
    nav = 'Subscribe to the newsletter'
    docs = {i: f'{nav}\n\n{table}\n\n---\n\n{code}\n\nUnique {i}\n' for i in range(6)}
    out = strip_repeated_lines(docs)
    assert set(out) == set(docs)
    assert nav not in out[0]
    assert '| Option | Description |' in out[0]
    assert '| --- | --- |' in out[0]
    assert '\n---\n' in out[0]
    assert 'pass\n\n\ndef g' in out[0]


def test_strip_repeated_lines_keeps_headings_code_and_unique_prose() -> None:
    nav = 'Subscribe to the newsletter'
    docs = {
        i: f'# Parameters\n\n{nav}\n\nUnique body {i}\n\n```\n{nav}\n```\n'
        for i in range(6)
    }
    out = strip_repeated_lines(docs)
    assert set(out) == set(docs)
    assert nav not in out[0].replace('```\n' + nav + '\n```', '')
    assert '# Parameters' in out[0]
    assert f'```\n{nav}\n```' in out[0]
    assert 'Unique body 3' in out[3]
    assert strip_repeated_lines({k: docs[k] for k in range(3)}) == {}


def test_strip_repeated_lines_takes_banners_and_footers_at_30_percent() -> None:
    banner = 'September 24, 2026: [Beta 4 Released!](https://x.test/news/1)'
    footer = (
        'use [this form](https://x.test/comments/{n}) to report a documentation issue.'
    )
    docs = {
        i: (f'{banner}\n\n' if i < 4 else '')
        + f'# T{i}\n\nBody {i}\n\n{footer.format(n=i)}\n'
        for i in range(10)
    }
    docs[0] += f'\nBody again\n\n{banner}\n'
    out = strip_repeated_lines(docs)
    assert set(out) == set(docs)
    assert all(banner not in out[i].split('Body')[0] for i in range(4))
    assert all('documentation issue' not in d for d in out.values())
    assert 'Body 7' in out[7]


def test_strip_host_boilerplate_is_per_host_over_all_stored_pages_and_idempotent(
    ctx: Ctx,
) -> None:
    banner = 'Site-wide banner: v19 Beta 4 Released!'
    ids = {}
    for host, count, has_banner in (('a.test', 6, True), ('b.test', 40, False)):
        for i in range(count):
            uid = ctx.store.add_unit('web', f'https://{host}/p{i}')
            top = f'{banner}\n\n' if has_banner else ''
            ctx.store.finish(uid, f'{top}# P{i}\n\nUnique {host} {i}\n')
            ids[host, i] = uid
    assert web_run.strip_host_boilerplate(ctx.store) == 6
    assert banner not in ctx.store.read_markdown(ids['a.test', 0])
    assert 'Unique a.test 0' in ctx.store.read_markdown(ids['a.test', 0])
    assert web_run.strip_host_boilerplate(ctx.store) == 0
    late = ctx.store.add_unit('web', 'https://a.test/late')
    ctx.store.finish(late, f'{banner}\n\n# Late\n\nUnique late\n')
    for i in range(40):
        ctx.store.finish(
            ctx.store.add_unit('web', f'https://a.test/x{i}'), f'# X{i}\n\nU{i}\n'
        )
    assert web_run.strip_host_boilerplate(ctx.store) == 1
    assert banner not in ctx.store.read_markdown(late)


PG_NAV = (
    '| [Prev](https://x.test/a "A") | [Up](https://x.test/u "U") | Cmds '
    '| [Home](https://x.test/ "H") | [Next](https://x.test/b "B") |'
)


def pg_page(title: str, *, banner: str = '') -> str:
    return (
        f'| {title:<20} | | | | |\n| {"-" * 20} | --- | --- | --- | --- |\n'
        f'{PG_NAV}\n\n---\n\n{banner}## {title}\n\n'
        f'Body text of {title} explaining {title}.\n\n'
        f'```\n{title} --flag\n```\n\nMore about {title}.\n\n---\n\n'
        f'- PREV [Home](https://x.test/ "H") NEXT\n'
    )


def test_strip_nav_removes_prev_up_home_tables_and_bars_at_page_edges() -> None:
    out = boilerplate.strip_nav(pg_page('psql'))
    assert out.startswith('## psql\n')
    assert 'Prev' not in out
    assert '| psql' not in out
    assert 'Home' not in out
    assert out.rstrip().endswith('More about psql.')
    assert '```\npsql --flag\n```' in out
    assert boilerplate.strip_nav(out) == out


def test_strip_nav_removes_link_only_bar_above_the_author_footer() -> None:
    bar = (
        '[Previous page](https://x.test/a "P")[](https://x.test/a "P")'
        '[Next page](https://x.test/b "N")'
    )
    md = '# T\n\n' + '\n\n'.join(f'Paragraph {i}.' for i in range(6))
    md += f'\n\n{bar}\n\n## About the Author\n\nShort bio.\n'
    out = boilerplate.strip_nav(md)
    assert 'Previous page' not in out
    assert 'Short bio.' in out
    assert 'Paragraph 5.' in out


def test_strip_nav_removes_a_bar_whose_chapter_titles_are_long() -> None:
    bar = (
        '- 7.2. Table Expressions [Home](https://x.test/ "Docs") '
        '7.4. Combining Queries (`UNION`, `INTERSECT`, `EXCEPT`)'
    )
    md = (
        '# T\n\n'
        + '\n\n'.join(f'Paragraph {i}.' for i in range(6))
        + f'\n\n---\n\n{bar}\n'
    )
    out = boilerplate.strip_nav(md)
    assert 'Home' not in out
    assert out.rstrip().endswith('Paragraph 5.')


def test_strip_nav_keeps_data_tables_and_single_word_mentions() -> None:
    table = '| Option | Meaning |\n| --- | --- |\n| next | [Next](https://x.test/n) |\n'
    md = f'# Opts\n\n{table}\nGo [home](https://x.test/) whenever you like, read on.\n'
    assert boilerplate.strip_nav(md) == md


def test_linked_banner_on_a_few_pages_is_boilerplate_but_plain_repeats_are_not() -> None:
    banner = 'September 24, 2026: [Beta 4 Released!](https://x.test/news/1)'
    plain = 'The scripts here are ready to run and were tested on MySQL.'
    docs = {i: f'# T{i}\n\nBody {i} of the page.\n' for i in range(60)}
    for i in range(4):
        docs[i] = f'{banner}\n\n{docs[i]}'
        docs[10 + i] = f'{plain}\n\n{docs[10 + i]}'
    for i in range(2):
        docs[20 + i] = f'[Two page link](https://x.test/two)\n\n{docs[20 + i]}'
    out = strip_repeated_lines(docs)
    assert all(banner not in out[i] for i in range(4))
    assert all(plain in docs[10 + i] and 10 + i not in out for i in range(4))
    assert 20 not in out


def test_strip_host_boilerplate_takes_nav_tables_and_banners_and_is_idempotent(
    ctx: Ctx,
) -> None:
    banner = (
        'September 24, 2026: [PostgreSQL 19 Beta 4 Released!](https://x.test/n/1)\n\n'
    )
    ids = []
    for i in range(30):
        uid = ctx.store.add_unit('web', f'https://x.test/docs/p{i}')
        ctx.store.finish(uid, pg_page(f'Page{i}', banner=banner if i < 3 else ''))
        ids.append(uid)
    before = ctx.store.token_total()
    assert web_run.strip_host_boilerplate(ctx.store) == 30
    docs = [ctx.store.read_markdown(uid) for uid in ids]
    assert all(d.startswith('## Page') for d in docs)
    assert not any('Prev' in d or 'Beta 4' in d for d in docs)
    assert ctx.store.token_total() < before
    assert web_run.strip_host_boilerplate(ctx.store) == 0


def test_repeated_boilerplate_is_stripped_after_the_crawl(site: Site, ctx: Ctx) -> None:
    site.text('/robots.txt', PLAIN_ROBOTS)
    names = [f'p{i}' for i in range(6)]
    site.text(
        '/llms.txt',
        '# D\n\n' + ''.join(f'- [{n}]({{BASE}}/docs/{n}.html)\n' for n in names),
    )
    boiler = '<p>Subscribe to our weekly newsletter today.</p>'
    for name in names:
        site.html(f'/docs/{name}.html', page(name.upper(), para(name) + boiler))
    site.html('/docs/', page('Home'))
    seed(ctx, site.url + '/docs/')
    crawl(ctx)
    docs = [
        ctx.store.read_markdown(u.id)
        for u in ctx.store.units(source='web', status='done')
    ]
    assert len(docs) == len(names) + 1
    assert not any('Subscribe to our weekly newsletter' in d for d in docs)
    assert all('matters when a table grows large' in d for d in docs)
