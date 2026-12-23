import json
import re

from anything_to_skill.plan import render

from scripts.tests.a2s_plan_support import (
    FIVE,
    FOUR,
    THREE,
    TWO,
    Corpus,
    covered_ids,
    files_of,
    sectioned_corpus,
)

MAX_SECTIONS = 15


MAX_TREE_LINES = 100


def test_every_unit_is_in_a_file_or_dropped_exactly_once() -> None:
    c = sectioned_corpus()
    c.add('https://x.dev/pending', status='pending')
    c.add('https://x.dev/failed', status='failed')
    c.add('https://x.dev/seed', kind='seed', status='done')
    plan = c.plan()
    in_files = set(covered_ids(plan))
    expected = {u.id for u in c.units if u.kind != 'seed' and u.status == 'done'}
    assert in_files == expected
    assert plan['dropped'] == []
    assert plan['not_ingested'] == {'web': {'pending': 1, 'failed': 1}}
    assert plan['stats']['units_not_ingested'] == TWO


def test_depth_is_at_most_two_and_paths_unique() -> None:
    c = Corpus()
    for i in range(40):
        c.add(f'https://x.dev/docs/a/b/c/d/page{i % 5}.html', 1000)
    paths = [f['path'] for f in files_of(c.plan())]
    assert all(p.count('/') <= 1 for p in paths)
    assert len(set(paths)) == len(paths)


def test_plan_is_idempotent_and_json_safe() -> None:
    c = sectioned_corpus()
    a, b = c.plan(), c.plan()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert json.loads(json.dumps(a)) == a


def test_files_never_sit_flat_next_to_the_index() -> None:
    c = Corpus()
    for i in range(12):
        c.add(f'https://x.dev/{"ab"[i % 2]}/p{i}', 2000)
    plan = c.plan()
    assert all(s['slug'] for s in plan['sections'])
    assert all(f['path'].count('/') == 1 for f in files_of(plan))
    tiny = Corpus()
    tiny.add('https://x.dev/only', 2000)
    assert [f['path'] for f in files_of(tiny.plan())] == ['general/only.md']


def test_a_name_never_repeats_its_folder() -> None:
    c = Corpus()
    for i in range(3):
        c.add(f'https://x.dev/app-psql/app-psql-{("usage", "env", "intro")[i]}', 2000)
    paths = sorted(f['path'] for f in files_of(c.plan()))
    assert paths == ['app-psql/env.md', 'app-psql/intro.md', 'app-psql/usage.md']


def test_sections_use_first_hint_segment_and_orphans_go_general() -> None:
    plan = sectioned_corpus().plan()
    slugs = [s['slug'] for s in plan['sections']]
    assert slugs == ['api', 'guide', 'ops', 'tutorial', 'general']
    general = next(s for s in plan['sections'] if s['slug'] == 'general')
    assert len(general['files']) >= THREE


def test_thin_sections_fold_into_general() -> None:
    c = Corpus()
    for i in range(20):
        c.add(f'https://x.dev/big/p{i}', 1500)
    c.add('https://x.dev/tiny/only', 1500)
    for i in range(2):
        c.add(f'https://x.dev/small/p{i}', 1500)
    plan = c.plan()
    slugs = {s['slug'] for s in plan['sections']}
    assert 'tiny' not in slugs
    assert 'small' not in slugs
    assert 'general' in slugs


def test_big_section_splits_into_sibling_sections_of_at_most_25_files() -> None:
    c = Corpus()
    for i in range(30):
        c.add(f'https://x.dev/api/p{i:02d}', 2000)
    for i in range(5):
        c.add(f'https://x.dev/other/p{i}', 2000)
    plan = c.plan()
    api = [s for s in plan['sections'] if s['slug'].startswith('api')]
    assert [s['slug'] for s in api] == ['api-1', 'api-2']
    assert [len(s['files']) for s in api] == [25, 5]


def test_section_count_is_capped() -> None:
    c = Corpus()
    for s in range(20):
        for i in range(3):
            c.add(f'https://x.dev/s{s:02d}/p{i}', 1500)
    plan = c.plan()
    assert len(plan['sections']) <= MAX_SECTIONS
    assert any(s['slug'] == 'general' for s in plan['sections'])


def test_multi_source_sections_merge_by_slug_not_nested_by_source() -> None:
    c = Corpus()
    for i in range(10):
        c.add(f'https://x.dev/docs/guide/p{i}', 2000, source='web')
    for i in range(10):
        c.add(f'https://x.dev/api/p{i}', 2000, source='web')
    for i in range(4):
        c.add(
            f'/books/pg.pdf#{i}',
            2000,
            source='local',
            hint={'relpath': f'guide/ch{i}.md'},
        )
    plan = c.plan()
    slugs = [s['slug'] for s in plan['sections']]
    assert 'web' not in slugs
    assert 'local' not in slugs
    guide = next(s for s in plan['sections'] if s['slug'] == 'guide')
    sources = {c.units[u - 1].source for f in guide['files'] for u in f['units']}
    assert sources == {'web', 'local'}
    assert plan['stats']['by_source']['local']['units'] == FOUR


def test_duplicate_shas_keep_only_the_best_ranked() -> None:
    c = Corpus()
    a = c.add('https://x.dev/a/one', 1000, sha='same', depth=3)
    b = c.add('https://x.dev/a/two', 1000, sha='same', depth=0)
    plan = c.plan()
    assert plan['dropped'] == [{'id': a.id, 'reason': f'duplicate of {b.id}'}]
    assert covered_ids(plan) == [b.id]


def test_never_ingested_units_are_counted_not_listed() -> None:
    c = sectioned_corpus()
    for i in range(300):
        c.add(f'https://x.dev/never/p{i}', status='pending' if i % 3 else 'skipped')
    plan = c.plan()
    assert plan['dropped'] == []
    assert plan['not_ingested'] == {'web': {'pending': 200, 'skipped': 100}}
    text = render.render_tree(plan)
    assert 'web: 200 pending, 100 skipped' in text
    assert len(text.splitlines()) < MAX_TREE_LINES


def test_drop_list_is_capped_with_counts_for_the_rest() -> None:
    dropped = [{'id': i, 'reason': 'over quick budget (50000 tok)'} for i in range(100)]
    lines = render.drop_lines(dropped, lambda i: f'#{i}', limit=5)
    assert len(lines) == FIVE + 1
    assert lines[-1] == '... and 95 more (95 over quick budget)'


def test_render_tree_pluralizes_counts() -> None:
    c = Corpus()
    c.add('https://x.dev/a/one', 2000)
    header = render.render_tree(c.plan()).splitlines()[1]
    assert header.startswith('1 file in 1 section,')
    assert '1 page kept' in header


def test_oversize_general_splits_by_name_prefix_not_numbered() -> None:
    c = Corpus()
    for prefix in ('sql', 'ddl', 'runtime'):
        for i in range(12):
            c.add(f'https://x.dev/docs/current/{prefix}-topic{i}.html', 2000)
    for i in range(4):
        c.add(f'https://x.dev/docs/current/solo{i}.html', 2000)
    slugs = [s['slug'] for s in c.plan()['sections']]
    assert {'sql', 'ddl', 'runtime'} <= set(slugs)
    assert not any(re.search(r'-\d+$', s) for s in slugs)
    assert 'general' in slugs


def test_oversize_section_splits_by_second_path_segment() -> None:
    c = Corpus()
    for sub in ('alpha', 'beta'):
        for i in range(14):
            c.add(f'https://x.dev/guide/{sub}/p{i}', 2000)
    for i in range(4):
        c.add(f'https://x.dev/other/p{i}', 2000)
    slugs = [s['slug'] for s in c.plan()['sections']]
    assert 'guide-alpha' in slugs
    assert 'guide-beta' in slugs
    assert 'guide-1' not in slugs


def test_colliding_first_segments_are_host_qualified_and_never_doubled() -> None:
    c = Corpus()
    for sub in ('a', 'b'):
        for i in range(14):
            c.add(f'https://luke.example.com/sql/{sub}/p{i}', 2000)
    for i in range(6):
        c.add(f'https://luke.example.com/sql/leaf{i}', 2000)
    for prefix, count in (('sql', 12), ('ddl', 12), ('solo', 6)):
        for i in range(count):
            c.add(f'https://docs.example.org/current/{prefix}-t{i}.html', 2000)
    slugs = [s['slug'] for s in c.plan()['sections']]
    assert {'sql-a', 'sql-b', 'sql', 'docs-example-sql', 'ddl'} <= set(slugs)
    assert not any(
        re.fullmatch(r'(\w+)-\1', s) or s.startswith('general-') for s in slugs
    )
    sql = next(s for s in c.plan()['sections'] if s['slug'] == 'sql')
    assert {
        c.units[u - 1].uri.split('/')[2] for f in sql['files'] for u in f['units']
    } == {'luke.example.com'}


def test_leftover_pages_stay_with_their_own_host() -> None:
    c = Corpus()
    for i in range(20):
        c.add(f'https://a.dev/big/p{i}', 1500)
    for host in ('a.dev', 'b.dev'):
        for i in range(3):
            c.add(f'https://{host}/solo{i}', 1500)
    slugs = {s['slug'] for s in c.plan()['sections']}
    assert {'big', 'a-general', 'b-general'} <= slugs
    assert 'general' not in slugs
