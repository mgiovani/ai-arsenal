from itertools import pairwise

from anything_to_skill.plan import brief
from anything_to_skill.plan.pack import HARD_MAX, TOC_LINES, pack_files, render_file

from scripts.tests.a2s_plan_support import FOUR, THREE, TWO, Corpus, fenced_doc, prose


def test_small_pages_concatenate_with_source_lines_and_pages_stay_whole() -> None:
    c = Corpus()
    for i in range(4):
        c.add(f'https://x.dev/a/s{i}', 300)
    c.add('https://x.dev/a/mid', 2000)
    entries = pack_files(c.units, c.texts)
    assert len(entries) == TWO
    merged, single = entries
    assert merged['units'] == [1, 2, 3, 4]
    body = render_file(merged, {u.id: u for u in c.units}, c.texts)
    assert body.count('\n## ') == FOUR
    assert body.count('Source: https://x.dev/a/s') == FOUR
    assert single['units'] == [5]


def test_large_page_splits_into_bounded_parts_that_cover_the_text() -> None:
    c = Corpus()
    u = c.add('https://x.dev/big', text=fenced_doc(60))
    entries = pack_files(c.units, c.texts)
    assert len(entries) > 1
    parts = [p for e in entries for p in e['parts']]
    assert parts[0]['start'] == 0
    assert all(a['end'] == b['start'] for a, b in pairwise(parts))
    assert parts[-1]['end'] == len(c.texts[u.id])
    assert all(e['tokens'] <= HARD_MAX + 100 for e in entries)


def test_rendered_file_opens_with_title_summary_and_source() -> None:
    c = Corpus()
    c.add(
        'https://x.dev/a/one',
        text='# One\n\nFirst **real** sentence with [a link](http://y).\n\n'
        + prose(1500),
    )
    entry = pack_files(c.units, c.texts)[0]
    lines = render_file(entry, {1: c.units[0]}, c.texts).splitlines()
    assert lines[0] == '# Page 1'
    assert lines[2] == '> First real sentence with a link.'
    assert lines[4] == 'Source: https://x.dev/a/one'


def test_long_file_gets_a_toc() -> None:
    body = '# Long\n\n' + '\n'.join(f'## H{i}\nline\n' for i in range(200))
    c = Corpus()
    c.add('https://x.dev/long', text=body)
    entry = pack_files(c.units, c.texts)[0]
    text = render_file(entry, {1: c.units[0]}, c.texts)
    assert text.count('\n') > TOC_LINES
    assert '## Contents' in text
    assert '- [H5](#h5)' in text


def test_file_names_are_unique() -> None:
    c = Corpus()
    for i in range(3):
        c.add(f'https://x.dev/s{i}/index.html', 1000)
    names = [e['name'] for e in pack_files(c.units, c.texts)]
    assert len(set(names)) == len(names) == THREE


def test_split_page_parts_are_named_by_their_first_heading() -> None:
    c = Corpus()
    body = '# psql\n\nintro\n\n' + ''.join(
        f'## {name}\n\n{prose(3000, name)}\n\n'
        for name in ('Options', 'Meta-Commands', 'Prompting')
    )
    c.add('https://x.dev/docs/app-psql.html', text=body)
    entries = pack_files(c.units, c.texts)
    names = [e['name'] for e in entries]
    assert 'app-psql-meta-commands.md' in names
    assert not any('-part-' in n for n in names)
    assert any(e['title'] == 'Page 1: Meta-Commands' for e in entries)


def test_continuation_parts_are_numbered_not_repeated() -> None:
    c = Corpus()
    body = '# psql\n\nintro\n\n## Meta-Commands\n\n' + prose(20000)
    c.add('https://x.dev/docs/app-psql.html', text=body)
    entries = pack_files(c.units, c.texts)
    assert [e['name'] for e in entries[:3]] == [
        'app-psql-meta-commands.md',
        'app-psql-meta-commands-part-2.md',
        'app-psql-meta-commands-part-3.md',
    ]
    assert [e['title'] for e in entries[:3]] == [
        'Page 1: Meta-Commands',
        'Page 1: Meta-Commands (part 2)',
        'Page 1: Meta-Commands (part 3)',
    ]


def test_heading_inventory_lists_each_part_of_a_split_page_separately() -> None:
    c = Corpus()
    body = '# T\n\n' + ''.join(
        f'## {n}\n\n{prose(3000, n)}\n\n' for n in ('Alpha', 'Beta', 'Gamma')
    )
    c.add('https://x.dev/big', text=body)
    entries = pack_files(c.units, c.texts)
    section = {'files': [{**e, 'path': e['name']} for e in entries]}
    inventory = brief._inventory([section], c.texts, 5000)  # noqa: SLF001
    lines = inventory.splitlines()
    assert len(lines) == len(entries) == THREE
    assert 'Alpha' in lines[0]
    assert 'Alpha' not in lines[-1]
    assert 'Gamma' in lines[-1]
    assert len(set(lines)) == len(lines)
