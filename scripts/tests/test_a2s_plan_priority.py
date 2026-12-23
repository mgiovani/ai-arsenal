from anything_to_skill.core.models import Unit
from anything_to_skill.plan.priority import goal_keywords, hints, priority


def test_hints_strip_noise_segments_and_extension() -> None:
    u = Unit(1, 'web', 'https://x.dev/docs/en/latest/v2/Guide/Getting_Started.html')
    assert hints(u) == ['guide', 'getting-started']


def test_hints_local_relpath_and_explicit_section() -> None:
    assert hints(Unit(1, 'local', '/abs/notes.md', hint={'relpath': 'ch1/intro.md'})) == [
        'ch1',
        'intro',
    ]
    assert hints(Unit(2, 'local', '/abs/notes.md')) == ['notes']
    explicit = Unit(
        3,
        'youtube',
        'https://youtube.com/watch?v=abc',
        title='Big Talk',
        hint={'section': 'Talks'},
    )
    assert hints(explicit) == ['talks', 'big-talk']


def test_hints_read_the_hints_real_sources_write() -> None:
    local = Unit(
        1, 'local', 'file:///abs/docs/guide/setup.md', hint={'path': 'guide/setup.md'}
    )
    assert hints(local) == ['guide', 'setup']
    video = Unit(
        2,
        'youtube',
        'https://www.youtube.com/watch?v=abc',
        title='Big Talk',
        hint={'path': ['Some Channel'], 'headings': ['Intro']},
    )
    assert hints(video) == ['big-talk']


def test_hints_fall_back_to_unit_id_without_name() -> None:
    assert hints(Unit(7, 'web', 'https://x.dev/docs/latest/')) == ['unit-7']


def test_priority_rewards_llms_txt_shallow_and_goal_hits() -> None:
    kw = goal_keywords('best practices for indexing and query performance')
    assert kw == {'indexing', 'query', 'performance'}
    base = Unit(1, 'web', 'https://x.dev/misc/page', depth=3)
    assert priority(base, kw, in_llms_txt=True) > priority(base, kw, in_llms_txt=False)
    assert priority(
        Unit(2, 'web', 'https://x.dev/misc/page', depth=0), kw, in_llms_txt=False
    ) > priority(base, kw, in_llms_txt=False)
    hit = Unit(3, 'web', 'https://x.dev/query-performance', depth=3)
    assert priority(hit, kw, in_llms_txt=False) > priority(base, kw, in_llms_txt=False)
