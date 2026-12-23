from pathlib import Path

import pytest
from anything_to_skill.sources.youtube import captions, listing
from anything_to_skill.sources.youtube.listing import YtDlpError

from scripts.tests import a2s_youtube_support
from scripts.tests.a2s_youtube_support import (
    PLAYLIST,
    THREE,
    TWO,
    VIDEO_A,
    VIDEO_C,
    FakeYtDlp,
    fixture,
)

ytdlp = a2s_youtube_support.ytdlp


def test_list_videos_dedupes_and_builds_watch_urls(ytdlp: FakeYtDlp) -> None:
    videos = listing.list_videos(PLAYLIST)
    assert [v['url'] for v in videos] == [
        VIDEO_A,
        'https://www.youtube.com/watch?v=bbbbbbbbbbb',
        VIDEO_C,
    ]
    assert '--flat-playlist' in ytdlp.calls[0]


def test_channel_root_lists_the_videos_tab_and_flattens_tabs(ytdlp: FakeYtDlp) -> None:
    ytdlp.list_json = fixture('channel_tabs.json')
    videos = listing.list_videos('https://www.youtube.com/@demo')
    assert ytdlp.calls[0][-1] == 'https://www.youtube.com/@demo/videos'
    assert len(videos) == TWO


CHANNEL = 'https://www.youtube.com/@demo'


def tab_calls(ytdlp: FakeYtDlp) -> list[str]:
    return [c[-1].rsplit('/', 1)[-1] for c in ytdlp.calls if '--flat-playlist' in c]


def test_channel_root_lists_videos_streams_and_shorts(ytdlp: FakeYtDlp) -> None:
    listing.list_videos(CHANNEL)
    assert tab_calls(ytdlp) == ['videos', 'streams', 'shorts']


@pytest.mark.usefixtures('ytdlp')
def test_channel_tabs_are_merged_without_duplicates() -> None:
    assert len(listing.list_videos(CHANNEL)) == THREE  # the fake answers every tab alike


def test_a_channel_without_a_streams_tab_still_lists_the_rest(ytdlp: FakeYtDlp) -> None:
    ytdlp.list_fail['streams'] = 'ERROR: This channel does not have a streams tab'
    assert len(listing.list_videos(CHANNEL)) == THREE
    assert tab_calls(ytdlp) == ['videos', 'streams', 'shorts']


def test_a_throttled_tab_is_not_a_silent_partial_listing(ytdlp: FakeYtDlp) -> None:
    ytdlp.list_fail['shorts'] = 'ERROR: HTTP Error 429: Too Many Requests'
    with pytest.raises(YtDlpError, match='429'):
        listing.list_videos(CHANNEL)


def test_a_channel_where_no_tab_lists_raises(ytdlp: FakeYtDlp) -> None:
    ytdlp.fail_stderr = 'ERROR: This channel does not exist'
    with pytest.raises(YtDlpError, match='does not exist'):
        listing.list_videos(CHANNEL)


def test_an_explicit_tab_or_playlist_url_is_listed_alone(ytdlp: FakeYtDlp) -> None:
    listing.list_videos(f'{CHANNEL}/shorts')
    listing.list_videos(PLAYLIST)
    assert len(ytdlp.calls) == TWO


def test_listing_and_metadata_calls_pause_between_requests(ytdlp: FakeYtDlp) -> None:
    listing.list_videos(PLAYLIST)
    listing.video_info(VIDEO_A)
    assert all('--sleep-requests' in call for call in ytdlp.calls)


def test_single_video_listing_returns_itself(ytdlp: FakeYtDlp) -> None:
    ytdlp.list_json = fixture('video_info.json')
    assert [v['url'] for v in listing.list_videos(VIDEO_A)] == [VIDEO_A]


@pytest.mark.usefixtures('ytdlp')
def test_video_info_keeps_only_useful_keys() -> None:
    info = listing.video_info(VIDEO_A)
    assert 'formats' not in info
    assert info['chapters'][1]['title'] == 'B-trees'
    assert info['upload_date'] == '20260101'


@pytest.mark.parametrize(
    ('stderr', 'needle', 'permanent'),
    [
        (
            'ERROR: n challenge solving failed: no JavaScript runtime',
            'install deno',
            False,
        ),
        ('WARNING: PO Token missing\nERROR: x', 'PO token', False),
        ("ERROR: Sign in to confirm you're not a bot", 'bot', False),
        ('ERROR: [youtube] abc: Private video. Sign in', 'Private video', True),
    ],
)
def test_error_messages_are_actionable(
    ytdlp: FakeYtDlp, stderr: str, needle: str, permanent: bool
) -> None:
    ytdlp.fail_stderr = stderr
    with pytest.raises(YtDlpError, match=needle) as exc:
        listing.video_info(VIDEO_A)
    assert exc.value.permanent is permanent


def test_missing_yt_dlp_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listing.importlib.util, 'find_spec', lambda _n: None)
    monkeypatch.setattr(listing.shutil, 'which', lambda _n: None)
    with pytest.raises(YtDlpError, match='not installed'):
        listing.ytdlp(['-J'], VIDEO_A)


def test_fetch_captions_returns_vtt_path(ytdlp: FakeYtDlp, tmp_path: Path) -> None:
    path = captions.fetch_captions(VIDEO_A, tmp_path)
    assert path is not None
    assert path.suffix == '.vtt'
    flags = ytdlp.calls[0]
    assert '--write-subs' in flags
    assert '--write-auto-subs' in flags


def test_regional_language_tag_is_reduced_to_the_track_key(
    ytdlp: FakeYtDlp, tmp_path: Path
) -> None:
    captions.fetch_captions(VIDEO_A, tmp_path, 'en-US')
    flags = ytdlp.calls[0]
    assert flags[flags.index('--sub-langs') + 1] == 'en'


def test_uploader_language_never_reaches_yt_dlp_as_a_regex(
    ytdlp: FakeYtDlp, tmp_path: Path
) -> None:
    captions.fetch_captions(VIDEO_A, tmp_path, '.*')
    flags = ytdlp.calls[0]
    assert flags[flags.index('--sub-langs') + 1] == 'en'


def test_url_follows_a_double_dash_so_it_cannot_be_an_option(
    ytdlp: FakeYtDlp, tmp_path: Path
) -> None:
    captions.fetch_captions('--exec=id', tmp_path)
    assert ytdlp.calls[0][-2:] == ['--', '--exec=id']


def test_fetch_captions_none_without_tracks(ytdlp: FakeYtDlp, tmp_path: Path) -> None:
    ytdlp.vtt = None
    assert captions.fetch_captions(VIDEO_A, tmp_path) is None


def test_throttled_subtitle_request_is_not_mistaken_for_no_captions(
    ytdlp: FakeYtDlp, tmp_path: Path
) -> None:
    ytdlp.vtt = None
    ytdlp.stderr = 'WARNING: Unable to download video subtitles: HTTP Error 429'
    with pytest.raises(YtDlpError, match='429'):
        captions.fetch_captions(VIDEO_A, tmp_path)


def test_captions_request_pauses_between_subtitle_downloads(
    ytdlp: FakeYtDlp, tmp_path: Path
) -> None:
    captions.fetch_captions(VIDEO_A, tmp_path)
    call = ytdlp.calls[0]
    assert call[call.index('--sleep-subtitles') + 1] == captions.SLEEP_S
    assert '--sleep-requests' in call
