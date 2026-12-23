# Local http.server only; agent-browser never launches.
# ruff: noqa: PLR2004
import json
import subprocess

import pytest
from anything_to_skill.sources.web import browser
from curl_cffi.requests.impersonate import DEFAULT_CHROME

from scripts.tests import a2s_web_support

ctx = a2s_web_support.ctx
no_real_browser = a2s_web_support.no_real_browser


VERBS = ('read', 'open', 'wait', 'get', 'set', 'close')


class FakeAgentBrowser:
    def __init__(self, outputs: dict[str, list[str]]) -> None:
        self.calls: list[list[str]] = []
        self.outputs = outputs

    def __call__(self, cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(cmd)
        verb = next((t for t in cmd[1:] if t in VERBS), '')
        queue = self.outputs.get(verb, [])
        out = queue.pop(0) if len(queue) > 1 else (queue[0] if queue else '')
        return subprocess.CompletedProcess(cmd, 0, out, '')

    def verbs(self) -> list[str]:
        return [next(t for t in c[1:] if t in VERBS) for c in self.calls]

    def launches(self) -> list[list[str]]:
        return [c for c in self.calls if 'open' in c]


LONG = '# Rendered page\n\n' + 'content ' * 60


NO_READ = '{"success":false}'


def quick(text: str, final: str) -> str:
    return json.dumps({'success': True, 'data': {'content': text, 'finalUrl': final}})


def install_browser(
    monkeypatch: pytest.MonkeyPatch, outputs: dict[str, list[str]]
) -> FakeAgentBrowser:
    fake = FakeAgentBrowser(outputs)
    monkeypatch.setattr(browser.shutil, 'which', lambda _n: '/bin/agent-browser')
    monkeypatch.setattr(browser.subprocess, 'run', fake)
    return fake


def test_browser_unavailable_returns_none() -> None:
    assert browser.render('http://x.dev/') is None


def test_browser_quick_read_needs_no_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install_browser(monkeypatch, {'read': [quick(LONG, 'http://x.dev/docs/page')]})
    assert browser.render('http://x.dev/docs/page') == (
        LONG.strip(),
        'http://x.dev/docs/page',
    )
    assert fake.verbs() == ['read']
    call = fake.calls[0]
    assert call[call.index('--allowed-domains') + 1] == 'x.dev,*.x.dev'


def test_browser_launch_uses_stealth_identity_and_stays_pinned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_browser(
        monkeypatch,
        {'read': [NO_READ, LONG], 'get': ['http://x.dev/docs/page\n']},
    )
    assert browser.render('http://x.dev/docs/page') == (
        LONG.strip(),
        'http://x.dev/docs/page',
    )
    assert fake.verbs() == ['read', 'open', 'set', 'wait', 'get', 'read', 'close']
    (opened,) = fake.launches()
    assert opened[opened.index('--allowed-domains') + 1] == 'x.dev,*.x.dev'
    assert opened[opened.index('--args') + 1] == browser.STEALTH_ARGS
    agent = opened[opened.index('--user-agent') + 1]
    assert f'Chrome/{browser.chrome_major()}.0.0.0' in agent
    assert '--headed' not in opened
    assert opened[-2:] == ['open', 'http://x.dev/docs/page']
    setting = next(c for c in fake.calls if 'set' in c)
    assert setting[-3:] == ['viewport', '1440', '900']
    waiting = next(c for c in fake.calls if 'wait' in c)
    assert waiting[-2:] == ['--load', 'networkidle']
    # agent-browser refuses --allowed-domains together with --profile
    assert not any('--profile' in c for c in fake.calls)


def test_browser_user_agent_matches_the_fetcher_chrome() -> None:
    assert browser.chrome_major() in str(DEFAULT_CHROME)


def test_browser_discards_a_page_that_ended_on_another_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_browser(
        monkeypatch,
        {'read': [NO_READ, LONG], 'get': ['http://169.254.169.254/x']},
    )
    assert browser.render('http://x.dev/app') is None


def test_browser_discards_a_quick_read_from_another_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_browser(
        monkeypatch,
        {'read': [quick(LONG, 'http://evil.dev/x'), NO_READ], 'get': ['']},
    )
    assert browser.render('http://x.dev/app') is None
    assert 'open' in fake.verbs()


def test_browser_retries_headed_only_after_a_headless_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    challenge = 'Just a moment... Verify you are human. ' * 3
    fake = install_browser(
        monkeypatch,
        {'read': [NO_READ, challenge, LONG], 'get': ['http://x.dev/']},
    )
    assert browser.render('http://x.dev/') == (LONG.strip(), 'http://x.dev/')
    headless, headed = fake.launches()
    assert '--headed' not in headless
    assert '--headed' in headed
    assert headed[headed.index('--allowed-domains') + 1] == 'x.dev,*.x.dev'


def test_browser_challenge_after_the_headed_retry_raises_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    challenge = 'Just a moment... Verify you are human. ' * 3
    fake = install_browser(
        monkeypatch, {'read': [NO_READ, challenge], 'get': ['http://x.dev/']}
    )
    with pytest.raises(browser.BrowserBlockedError):
        browser.render('http://x.dev/')
    assert len(fake.launches()) == 2


def test_browser_plain_failure_is_not_retried_headed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_browser(monkeypatch, {'read': [NO_READ, ''], 'get': ['http://x.dev/']})
    assert browser.render('http://x.dev/') is None
    assert len(fake.launches()) == 1
