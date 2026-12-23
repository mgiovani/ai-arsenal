import argparse

from anything_to_skill import sources
from anything_to_skill.sources.youtube import (
    run as yt_run,
    vtt,
)

from scripts.tests.a2s_youtube_support import CHAPTERS, fixture


def test_detect_routes_youtube_urls() -> None:
    assert sources.route('https://youtu.be/aaaaaaaaaaa') == ('youtube', 10)
    assert sources.route('https://example.com/watch?v=1') == ('web', 1)


def test_add_args_declares_the_shim_flags() -> None:
    parser = argparse.ArgumentParser()
    yt_run.add_args(parser)
    parsed = parser.parse_args(['--asr', '--frames', '--max-videos', '3'])
    assert (parsed.asr, parsed.frames, parsed.max_videos) == (True, True, 3)
    assert (parsed.rank_meta, parsed.rank_transcripts) == (None, None)
    sized = parser.parse_args(['--rank-meta', '20', '--rank-transcripts', '0'])
    assert (sized.rank_meta, sized.rank_transcripts) == (20, 0)


def test_parse_manual_vtt_strips_tags_and_entities() -> None:
    cues = vtt.parse_vtt(fixture('manual.vtt'))
    assert cues == [
        (1.0, 'Welcome to the talk & thanks.'),
        (4.5, 'Today: indexes.'),
        (66.0, 'A B-tree keeps keys sorted.'),
    ]


def test_parse_auto_vtt_removes_rolling_duplicates() -> None:
    cues = vtt.parse_vtt(fixture('auto_rolling.vtt'))
    assert [t for _, t in cues] == ['so today we talk', 'about indexes', 'and B-trees']
    assert [round(s) for s, _ in cues] == [0, 4, 6]


def test_parse_vtt_empty_input() -> None:
    assert vtt.parse_vtt('WEBVTT\n\n') == []


def test_chapters_become_headings_with_anchors() -> None:
    cues = vtt.parse_vtt(fixture('manual.vtt'))
    md = vtt.to_markdown(cues, CHAPTERS, 'Talk')
    assert md.startswith('# Talk\n\n## Intro [00:00]\n\n[00:01] Welcome')
    assert '## B-trees [01:05]\n\n[01:06] A B-tree keeps keys sorted.' in md
    assert md.index('## Intro') < md.index('## B-trees')


def test_paragraph_never_straddles_a_chapter() -> None:
    cues = [(60.0, 'before'), (66.0, 'after')]
    md = vtt.to_markdown(cues, CHAPTERS, 'T')
    assert '[01:00] before\n\n## B-trees [01:05]\n\n[01:06] after' in md


def test_no_chapters_means_no_sections_and_hour_anchors() -> None:
    md = vtt.to_markdown([(0.0, 'a'), (3700.0, 'b')], [], 'T')
    assert '## ' not in md.replace('# T', '')
    assert '[1:01:40] b' in md


def test_frames_land_after_their_paragraph() -> None:
    cues = [(0.0, 'one'), (40.0, 'two')]
    md = vtt.to_markdown(cues, [], 'T', {41.0: 'assets/frames/a-00041.png'})
    assert md.rstrip().endswith('![frame at 00:41](assets/frames/a-00041.png)')
    assert md.index('[00:40] two') < md.index('![frame')
