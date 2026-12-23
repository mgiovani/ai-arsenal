from typing import Any

import pytest
from anything_to_skill.plan.pack import pack_files

from scripts.tests.a2s_plan_support import Corpus, files_of, prose


def summary_of(body: str, **kw: Any) -> str:
    c = Corpus()
    c.add('https://x.dev/a/one', text=body + '\n\n' + prose(1500))
    return pack_files(c.units, c.texts, **kw)[0]['summary']


@pytest.mark.parametrize(
    'banner',
    [
        'PostgreSQL 18.3 Released 2026-02-26',
        'February 26, 2026',
        'Posted on 2026-01-03 by admin',
        '[Home](/) [Docs](/docs) [Blog](/blog)',
        '24.1.1. Vacuuming Basics',
        'Takahiro Itagaki <<itagaki.takahiro@oss.ntt.co.jp>>.',
        'Seq Scan',
    ],
)
def test_summary_skips_banners_dates_and_nav_rows(banner: str) -> None:
    body = f'# T\n\n{banner}\n\nIndexes speed up lookups. They cost writes.'
    assert summary_of(body) == 'Indexes speed up lookups.'


def test_summary_skips_lines_repeated_across_the_hosts_pages() -> None:
    c = Corpus()
    for i in range(6):
        c.add(
            f'https://x.dev/a/p{i}',
            text=f'# T{i}\n\nSee also our newsletter for updates today.\n\n'
            f'Real content number {i} lives here in the body.\n\n{prose(1500)}',
        )
    plan = c.plan()
    assert all('newsletter' not in f['summary'] for f in files_of(plan))
    assert files_of(plan)[0]['summary'] == 'Real content number 0 lives here in the body.'


def test_summary_skips_greetings_and_timestamps_and_prefers_goal_keywords() -> None:
    body = (
        '[00:00] Hey folks, welcome back to the channel today.\n\n'
        '## Setup\n\n'
        '[00:20] We install the tools and configure them for the project first.\n\n'
        '## Indexing\n\n'
        '[01:10] A partial index keeps the query planner fast on large tables.'
    )
    assert summary_of(body) == (
        'We install the tools and configure them for the project first.'
    )
    assert summary_of(body, keywords=frozenset({'query'})) == (
        'A partial index keeps the query planner fast on large tables.'
    )


def test_summary_matches_goal_keywords_by_stem_and_skips_site_chrome() -> None:
    body = (
        'A Japanese translation of this article is available here.\n\n'
        'Markus offers SQL training and consulting for developers at all sizes.\n\n'
        'The database does not index rows whose indexed columns are all NULL.'
    )
    assert summary_of(body, keywords=frozenset({'indexing'})).startswith('The database')


def test_video_summary_is_its_chapters_else_its_title() -> None:
    c = Corpus()
    c.add(
        'https://youtu.be/a',
        kind='video',
        title='Talk A',
        text='# Talk A\n\n## Intro [00:00]\n\n[00:00] yeah so hi\n\n'
        '## Basics [02:10]\n\n[02:10] more\n\n' + prose(1500),
    )
    c.add(
        'https://youtu.be/b',
        kind='video',
        title='Talk B',
        text='# Talk B\n\n[00:00] and then we go on with it and it never ends\n\n'
        + prose(1500),
    )
    intro, basics, b = pack_files(c.units, c.texts)
    assert intro['summary'] == 'Chapters: Intro'
    assert basics['summary'] == 'Chapters: Basics'
    assert b['summary'] == 'Talk B'
