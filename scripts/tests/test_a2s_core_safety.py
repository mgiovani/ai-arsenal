import unicodedata
from collections.abc import Callable

import pytest
from anything_to_skill.core import tokens
from anything_to_skill.core.models import source_label
from anything_to_skill.core.sanitize import find_invisible, strip_invisible
from anything_to_skill.core.ssrf import SSRFError, check_url

from scripts.tests.a2s_core_support import RLO, TAG_A, TWO, ZWSP


def fake_resolver(*ips: str) -> Callable[[str, int], list]:
    def resolve(_host: str, _port: int) -> list:
        return [(2, 1, 6, '', (ip, 0)) for ip in ips]

    return resolve


def test_strip_invisible_removes_zero_width_tags_and_bidi() -> None:
    dirty = f'a{ZWSP}b{TAG_A}c{RLO}d'
    assert strip_invisible(dirty) == 'abcd'
    assert [cp for _, cp in find_invisible(dirty)] == [0x200B, 0xE0041, 0x202E]


def test_strip_invisible_keeps_normal_unicode() -> None:
    assert strip_invisible('naïve café 日本語 ✓') == 'naïve café 日本語 ✓'


def test_strip_invisible_covers_hidden_text_channels() -> None:
    hidden = [
        *(0xAD, 0x34F, 0x115F, 0x1160, 0x17B4, 0x180B, 0x180D, 0x2028, 0x2029),
        *(0x206A, 0x206F, 0x3164, 0xFFA0, 0xFFF9, 0xFFFB, 0xFE00, 0xFE0F),
        *(0xE0100, 0xE01EF),
    ]
    for cp in hidden:
        assert strip_invisible(f'a{chr(cp)}b') == 'ab', hex(cp)


def test_strip_invisible_covers_every_format_control() -> None:
    visible_prefixes = {*range(0x600, 0x606), 0x6DD, 0x70F, 0x890, 0x891, 0x8E2}
    visible_prefixes |= {0x110BD, 0x110CD}
    missed = [
        hex(cp)
        for cp in range(0x110000)
        if unicodedata.category(chr(cp)) == 'Cf'
        and cp not in visible_prefixes
        and strip_invisible(chr(cp))
    ]
    assert missed == []


def test_source_label_hides_credentials_and_local_paths() -> None:
    assert (
        source_label('https://u:p@x.test/d?token=abc&v=1&api_key=z#frag')
        == 'https://x.test/d?v=1'
    )
    assert source_label('file:///Users/me/proj/a%20b.md') == 'a b.md'
    assert source_label('file:///Users/me/proj/a.md', 'docs/a.md') == 'docs/a.md'
    assert source_label('/home/me/notes.txt') == 'notes.txt'


def test_token_count_is_chars_over_four() -> None:
    assert tokens.count('') == 0
    assert tokens.count('abcd') == 1
    assert tokens.count('abcde') == TWO


@pytest.mark.parametrize(
    'ip',
    [
        '127.0.0.1',
        '10.1.2.3',
        '192.168.0.9',
        '169.254.169.254',
        '::1',
        '::ffff:127.0.0.1',
        '100.64.0.1',
        '0.0.0.0',  # noqa: S104
    ],
)
def test_ssrf_denies_non_public_addresses(ip: str) -> None:
    with pytest.raises(SSRFError):
        check_url('https://evil.test/x', resolve=fake_resolver(ip))


def test_ssrf_allows_public_and_denies_mixed_answers() -> None:
    assert check_url('https://ok.test/x', resolve=fake_resolver('93.184.216.34')) == (
        'https://ok.test/x'
    )
    with pytest.raises(SSRFError):
        check_url('https://ok.test/x', resolve=fake_resolver('93.184.216.34', '10.0.0.1'))


@pytest.mark.parametrize(
    'url', ['file:///etc/passwd', 'ftp://x.test/', 'gopher://x', '//x.test', 'https://']
)
def test_ssrf_rejects_scheme_and_host(url: str) -> None:
    with pytest.raises(SSRFError):
        check_url(url, resolve=fake_resolver('93.184.216.34'))


def test_ssrf_allow_private_skips_host_but_not_scheme() -> None:
    assert check_url('http://127.0.0.1:8000/', allow_private=True)
    with pytest.raises(SSRFError):
        check_url('file:///etc/passwd', allow_private=True)


def test_ssrf_denies_nat64_embedding_private_ipv4() -> None:
    for embedded in ('64:ff9b::7f00:1', '64:ff9b::a9fe:a9fe'):
        with pytest.raises(SSRFError):
            check_url(
                'https://x.test/',
                resolve=lambda *_a, ip=embedded: [(10, 1, 6, '', (ip, 0))],
            )
    check_url(
        'https://x.test/', resolve=lambda *_a: [(10, 1, 6, '', ('64:ff9b::5db8:d822', 0))]
    )


def test_ssrf_unresolvable_host_is_denied() -> None:
    def boom(_host: str, _port: int) -> list:
        raise OSError('nxdomain')

    with pytest.raises(SSRFError, match='cannot resolve'):
        check_url('https://nope.test/', resolve=boom)
