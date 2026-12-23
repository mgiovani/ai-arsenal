import re
import tempfile
from pathlib import Path

from anything_to_skill.sources.youtube.listing import YtDlpError, ytdlp

CAPTIONS_STATUS = 429
_LANG = re.compile(r'[A-Za-z]{2,3}')
CAPTIONS_429 = 'rate limited by YouTube (HTTP 429) fetching captions'
# bursts trip YouTube per-IP subtitle throttling
SLEEP_S = '2'


class CaptionsThrottledError(YtDlpError):
    # audio download (ASR) is a separate endpoint

    def __init__(self) -> None:
        super().__init__(f'{CAPTIONS_429}: retry later', status=CAPTIONS_STATUS)


def fetch_captions(url: str, workdir: Path, lang: str = 'en') -> Path | None:
    # --sub-langs matches primary tag: 'en-US' fails
    lang = lang.split('-')[0]
    # uploader-chosen tag reaches yt-dlp as regex: validate
    if not _LANG.fullmatch(lang):
        lang = 'en'
    try:
        # with both flags, manual overrides auto
        proc = ytdlp(
            [
                '--skip-download',
                '--no-playlist',
                '--write-subs',
                '--write-auto-subs',
                '--sub-langs',
                lang,
                '--sub-format',
                'vtt',
                '--sleep-subtitles',
                SLEEP_S,
                '--sleep-requests',
                SLEEP_S,
                '-o',
                str(workdir / '%(id)s.%(ext)s'),
            ],
            url,
        )
    except YtDlpError as exc:
        # yt-dlp exits non-zero when subtitles are throttled
        if exc.status == CAPTIONS_STATUS:
            raise CaptionsThrottledError from exc
        raise
    found = sorted(workdir.glob('*.vtt'))
    if found:
        return found[0]
    # throttled subtitles exit 0; ASR would hide it
    if 'HTTP Error 429' in proc.stderr:
        raise CaptionsThrottledError
    return None


def read_captions(url: str, lang: str = 'en') -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = fetch_captions(url, Path(tmp), lang)
        return path.read_text('utf-8', errors='replace') if path else ''
