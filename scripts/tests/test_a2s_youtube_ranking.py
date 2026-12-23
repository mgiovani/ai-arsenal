import pytest
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.youtube import funnel, ranking, run as yt_run

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import THREE, FunnelRanker, args, cues

ctx = a2s_youtube_support.ctx


@pytest.mark.parametrize(
    ('effort', 'given', 'expected'),
    [
        ('quick', {}, (15, 6)),
        ('standard', {}, (30, 12)),
        ('complete', {}, (60, 24)),
        ('standard', {'rank_meta': 20, 'rank_transcripts': 8}, (20, 8)),
        ('standard', {'rank_meta': 0}, (0, 12)),
    ],
)
def test_funnel_sizes_follow_effort_unless_flagged(
    ctx: Ctx, effort: str, given: dict, expected: tuple[int, int]
) -> None:
    ctx.effort = effort
    assert yt_run.funnel_sizes(ctx, args(**given)) == expected


def test_stage_scores_blend_by_weight_and_unjudged_stays_neutral() -> None:
    entries = [{'title': 'x', 'url': 'u'}]
    fun = funnel.Funnel(FunnelRanker(), lambda _t: 0, lambda _e, _w: None, print)
    ev = fun.get(entries[0])
    ev.meta, ev.text = 0.8, 0.2
    _, laya, _ = ranking.blend(entries, 'zzz', [0.5], fun)
    assert laya[0] == pytest.approx((1 * 0.5 + 2 * 0.8 + 3 * 0.2) / 6)
    _, neutral, _ = ranking.blend(entries, 'zzz', [None], None)
    assert neutral[0] == ranking.UNJUDGED_LAYA


def test_acronyms_and_plurals_in_the_goal_match_titles() -> None:
    hits = ranking.keyword_hits(
        [
            {'title': 'Never Trust An LLM'},
            {'title': 'Your codebase is NOT ready for AI'},
            {'title': 'Air quality'},
            {'title': 'Cooking'},
        ],
        'AI fundamentals: machine learning and LLMs',
    )
    assert hits == [1, 1, 0, 0]


def test_keywords_also_match_the_description_chapters_and_tags() -> None:
    entry = {
        'title': 'Episode 12',
        'description': 'backpropagation',
        'chapters': [{'title': 'gradient descent'}],
        'tags': ['optimizers'],
    }
    goal = 'gradient descent optimizers backpropagation'
    assert ranking.keyword_hits([entry], goal) == [4]


def test_description_text_drops_links_and_caps_its_length() -> None:
    info = {
        'description': 'Learn X https://sponsor.example/x ' + 'word ' * 500,
        'chapters': [{'title': f'c{i}'} for i in range(30)],
        'tags': ['a', 'b'],
    }
    text = funnel.describe('T', info)
    assert 'sponsor' not in text
    assert text.startswith('Video title: T\nDescription: Learn X word')
    assert len(text.splitlines()[1]) <= funnel.DESCRIPTION_CHARS + len('Description: ')
    assert text.count('c') <= funnel.CHAPTERS_SHOWN + 3
    assert text.endswith('Tags: a, b')
    assert funnel.describe('T', {}) == 'Video title: T'


def test_windows_cover_start_middle_and_the_chapter_that_mentions_the_goal() -> None:
    transcript = cues(200)
    chapters = [
        {'start_time': 0, 'title': 'Intro'},
        {'start_time': 1500, 'title': 'Backpropagation explained'},
    ]
    out = funnel.windows(transcript, chapters, lambda t: int('backprop' in t.lower()))
    assert len(out) == THREE
    assert out[0].startswith('w0x0 ')
    assert out[1].startswith('w100x0 ')
    assert out[2].startswith('w150x0 ')
    assert all(len(w) <= funnel.WINDOW_CHARS + 100 for w in out)


def test_windows_without_a_matching_chapter_use_the_three_quarter_mark() -> None:
    out = funnel.windows(cues(200), [{'start_time': 0, 'title': 'Intro'}], lambda _t: 0)
    assert out[2].startswith('w150x0 ')


def test_a_short_transcript_is_one_window_and_none_is_none() -> None:
    assert len(funnel.windows(cues(3), [], lambda _t: 0)) == 1
    assert funnel.windows([], [], lambda _t: 0) == []
