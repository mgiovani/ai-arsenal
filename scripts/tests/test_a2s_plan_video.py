import re

from anything_to_skill.plan.pack import render_file
from anything_to_skill.plan.priority import SHORT_SLUG_CHARS, slugify, video_slug

from scripts.tests.a2s_plan_support import Corpus, files_of, prose


def chaptered(title: str, chapters: list[str], n_tokens: int = 500) -> str:
    body = ''.join(
        f'## {ch} [{i:02d}:00]\n\n[{i:02d}:00] {prose(n_tokens, ch)}\n\n'
        for i, ch in enumerate(chapters)
    )
    return f'# {title}\n\n{body}'


def video_corpus() -> Corpus:
    c = Corpus()
    c.add(
        'https://youtu.be/zcLPGC-tvgk',
        kind='video',
        source='youtube',
        title='LIVE: Uncle Bob on Software Fundamentals in the Age of AI',
        hint={'path': ['Matt Pocock']},
        text=chaptered(
            'LIVE: Uncle Bob',
            ["Uncle Bob's career path", 'Agent loop dynamics', 'Software fundamentals'],
        ),
    )
    c.add(
        'https://www.youtube.com/watch?v=abc',
        kind='video',
        source='youtube',
        title="Most devs don't understand how context windows work",
        hint={'path': ['Matt Pocock']},
        text=chaptered('t', ['Intro']),
    )
    c.add(
        'https://www.youtube.com/watch?v=def',
        kind='video',
        source='youtube',
        title='Dynamic objects should NOT be this hard',
        hint={'path': ['Matt Pocock']},
        text='# Dynamic objects\n\n[00:00] ' + prose(600),
    )
    return c


def test_video_slug_is_short_readable_and_free_of_artifacts() -> None:
    assert (
        video_slug('LIVE: Uncle Bob on Software Fundamentals in the Age of AI')
        == 'uncle-bob-software-fundamentals'
    )
    assert video_slug('Build An MCP Server In 5 Prompts // Vibe Coding') == (
        'build-mcp-server-5-prompts'
    )
    assert slugify("Don't \u2019quote\u2019 it") == 'dont-quote-it'
    long = video_slug('Integrating Form Libraries (in React/Vue/Svelte) with XState')
    assert len(long) <= SHORT_SLUG_CHARS
    assert not long.endswith(('-with', '-in', '-and'))


def test_a_chaptered_video_gets_a_folder_and_one_file_per_chapter() -> None:
    plan = video_corpus().plan()
    slug = 'uncle-bob-software-fundamentals'
    folder = next(s for s in plan['sections'] if s['slug'] == slug)
    assert [f['path'] for f in folder['files']] == [
        'uncle-bob-software-fundamentals/uncle-bobs-career-path.md',
        'uncle-bob-software-fundamentals/agent-loop-dynamics.md',
        'uncle-bob-software-fundamentals/software-fundamentals.md',
    ]
    assert folder['title'].startswith('LIVE: Uncle Bob')


def test_video_files_keep_timestamps_inside_and_never_carry_channel_or_id() -> None:
    c = video_corpus()
    plan = c.plan()
    paths = [f['path'] for f in files_of(plan)]
    assert not any(
        'matt-pocock' in p or 'zclpgc' in p or re.search(r'\d\d-\d\d', p) for p in paths
    )
    entry = next(f for f in files_of(plan) if 'agent-loop' in f['path'])
    assert '[01:00]' in render_file(entry, {u.id: u for u in c.units}, c.texts)


def test_chapterless_videos_share_a_videos_folder_named_by_title() -> None:
    plan = video_corpus().plan()
    videos = next(s for s in plan['sections'] if s['slug'] == 'videos')
    assert [f['path'] for f in videos['files']] == [
        'videos/dynamic-objects-should-not-be-this-hard.md'
    ]
    assert [s['slug'] for s in plan['sections']][-1] == 'videos'


def test_plan_records_each_videos_short_name_for_its_frames() -> None:
    c = video_corpus()
    assert c.plan()['videos'] == {
        '1': 'uncle-bob-software-fundamentals',
        '2': 'most-devs-dont-understand-how-context',
        '3': 'dynamic-objects-should-not-be-this-hard',
    }


def test_a_video_shares_a_section_with_docs_on_the_same_topic() -> None:
    c = Corpus()
    for i in range(3):
        c.add(f'https://x.dev/docs/indexing/p{i}', 2000)
    c.add(
        'https://youtu.be/v',
        kind='video',
        source='youtube',
        title='Indexing talk',
        hint={'section': 'Indexing'},
        text='# Indexing talk\n\n[00:00] ' + prose(2000),
    )
    plan = c.plan()
    assert [s['slug'] for s in plan['sections']] == ['indexing']
    assert 'indexing/talk.md' in [f['path'] for f in files_of(plan)]
