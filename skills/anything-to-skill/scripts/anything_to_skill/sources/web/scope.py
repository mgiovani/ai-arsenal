import re
from urllib.parse import urldefrag, urljoin, urlsplit

from anything_to_skill.core.store import Store
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.web.frontier import (
    is_doc_url,
)

SCOPES_KEY = 'web.scopes'
# a set, so "go" or "db" stay pages
_LANGS = frozenset(
    [
        'ar',
        'bg',
        'bn',
        'ca',
        'cs',
        'da',
        'de',
        'el',
        'en',
        'es',
        'et',
        'fa',
        'fi',
        'fr',
        'he',
        'hi',
        'hr',
        'hu',
        'id',
        'it',
        'ja',
        'ko',
        'lt',
        'lv',
        'nl',
        'no',
        'pl',
        'pt',
        'ro',
        'ru',
        'sk',
        'sl',
        'sr',
        'sv',
        'th',
        'tr',
        'uk',
        'vi',
        'zh',
    ]
)
_LOCALE = re.compile(r'([a-z]{2})(?:[-_][a-z]{2,4})?')


def normalize(url: str, base: str = '') -> str:
    try:
        parts = urlsplit(urldefrag(urljoin(base, url.strip()))[0])
    except ValueError:
        # malformed third-party URL: callers drop it
        return ''
    return parts._replace(netloc=parts.netloc.lower()).geturl()


def normalize_scope(seed_uri: str, scope: str | None) -> str:
    if scope:
        path = urlsplit(scope).path if '://' in scope else scope
        return path if path.startswith('/') else f'/{path}'
    path = urlsplit(seed_uri).path
    if path in ('', '/'):
        return '/'
    return path if path.endswith('/') else path.rsplit('/', 1)[0] + '/'


def in_scope(url: str, host: str, scope: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        parts.netloc.lower() == host and parts.path.startswith(scope) and is_doc_url(url)
    )


def locale_of(url: str) -> str | None:
    for seg in urlsplit(url).path.strip('/').lower().split('/')[:2]:
        if (m := _LOCALE.fullmatch(seg)) and m.group(1) in _LANGS:
            return seg.replace('_', '-')
    return None


def _language(locale: str | None) -> str:
    return (locale or 'en').split('-')[0]


def same_locale(url: str, seed_uri: str) -> bool:
    # no locale segment counts as English
    return _language(locale_of(url)) == _language(locale_of(seed_uri))


def crawl_scope(store: Store, uri: str) -> tuple[str, str] | None:
    parts = urlsplit(uri)
    site = f'{parts.scheme}://{parts.netloc.lower()}'
    for origin, scope, mode in store.get_meta(SCOPES_KEY, []):
        if site == origin and parts.path.startswith(scope):
            return scope, mode
    return None


def _record_scope(ctx: Ctx, origin: str, scope: str, mode: str) -> None:
    known = ctx.store.get_meta(SCOPES_KEY, [])
    entry = [origin, scope, mode]
    if entry not in known:
        ctx.store.set_meta(SCOPES_KEY, [*known, entry])
