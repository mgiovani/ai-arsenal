import json
import re
import shutil
import subprocess
import uuid
from urllib.parse import urlsplit

from curl_cffi.requests.impersonate import DEFAULT_CHROME

from anything_to_skill.sources.web.extract import is_blocked

BIN = 'agent-browser'
MIN_CHARS = 200
STEP_TIMEOUT_S = 60
VIEWPORT = ('1440', '900')
STEALTH_ARGS = '--disable-blink-features=AutomationControlled'
FALLBACK_CHROME_MAJOR = '150'


class BrowserBlockedError(Exception):
    pass


def chrome_major() -> str:
    # match curl_cffi's Chrome: one identity
    m = re.search(r'\d+', str(DEFAULT_CHROME))
    return m.group() if m else FALLBACK_CHROME_MAJOR


def user_agent() -> str:
    return (
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
        f'(KHTML, like Gecko) Chrome/{chrome_major()}.0.0.0 Safari/537.36'
    )


def _run(args: list[str]) -> str | None:
    try:
        done = subprocess.run(
            [BIN, *args],
            capture_output=True,
            text=True,
            timeout=STEP_TIMEOUT_S,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    return done.stdout if done.returncode == 0 else None


def _usable(text: str | None) -> str | None:
    if not text:
        return None
    if is_blocked(text):
        raise BrowserBlockedError
    text = text.strip()
    return text if len(text) >= MIN_CHARS else None


def _same_host(final: str, host: str) -> bool:
    return urlsplit(final).hostname == host


def _quick(url: str, host: str, pin: str) -> tuple[str, str] | None:
    # cheap first try: launches no browser
    out = _run(['--allowed-domains', pin, 'read', url, '--json'])
    try:
        data = json.loads(out or '')['data']
        final, content = data['finalUrl'], data['content']
    except (ValueError, KeyError, TypeError):
        return None
    try:
        text = _usable(content)
    except BrowserBlockedError:
        return None
    return (text, final) if text and _same_host(final, host) else None


def _browse(url: str, host: str, pin: str, *, headed: bool) -> tuple[str, str] | None:
    session = ['--session', f'a2s-{uuid.uuid4().hex[:8]}']
    launch = [
        *session,
        '--allowed-domains',
        pin,
        '--user-agent',
        user_agent(),
        '--args',
        STEALTH_ARGS,
    ]
    if headed:
        launch.append('--headed')
    try:
        if _run([*launch, 'open', url]) is None:
            return None
        _run([*session, 'set', 'viewport', *VIEWPORT])
        _run([*session, 'wait', '--load', 'networkidle'])
        final = (_run([*session, 'get', 'url']) or '').strip()
        # never trust an off-host client-side redirect
        if not _same_host(final, host):
            return None
        text = _usable(_run([*session, 'read']))
        return (text, final) if text else None
    finally:
        _run([*session, 'close'])


def render(url: str) -> tuple[str, str] | None:
    host = urlsplit(url).hostname
    if not host or not shutil.which(BIN):
        return None
    # pin refuses off-host redirects and subresources
    pin = f'{host},*.{host}'
    # no --profile: conflicts with --allowed-domains
    if found := _quick(url, host, pin):
        return found
    try:
        return _browse(url, host, pin, headed=False)
    except BrowserBlockedError:
        found = _browse(url, host, pin, headed=True)
        # still challenged: raise, never solve it
        if found is None:
            raise
        return found
