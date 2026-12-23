import re

from anything_to_skill.core.models import Unit
from anything_to_skill.plan.markdown import (
    _LINK,
    _STAMP,
    _headings,
    _strip_h1,
    walk_lines,
)

SUMMARY_CHARS = 160
_MONTH = r'(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?'
_DATE = re.compile(
    rf'\b(?:\d{{4}}-\d{{2}}-\d{{2}}|{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}}|\d{{1,2}} {_MONTH} \d{{4}}|{_MONTH} \d{{4}})\b',
    re.I,
)
_BANNER = re.compile(
    r'\b(?:released?|last (?:updated|modified)|published|posted on|copyright|'
    r'all rights reserved|unsupported version|this page in other versions|skip to)\b|\u00a9',
    re.I,
)
_TOC_LINE = re.compile(r'^(?:[A-Z]\.)?\d+(?:\.\d+)+\.?\s+[^.!?]*$')
_BYLINE = re.compile(r'\S+@\S+\.\w+')
_SENTENCE_END = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9`"])')
BANNER_MAX_CHARS = 120
DATE_LINE_MAX_CHARS = 60
MIN_SENTENCE_CHARS = 25
MIN_NAV_WORDS = 4
MIN_NAV_LINKS = 2
MIN_SUMMARY_WORDS = 4
SUBSTANTIVE_WORDS = 8
SUMMARY_SECTIONS = 6
MIN_STEM_CHARS = 5
# greeting and framing openers say nothing
_OPENER = re.compile(
    r"^(?:(?:hi|hello|hey|howdy|welcome|greetings|thanks|thank you|what'?s up|good (?:morning|afternoon|evening)"
    r"|(?:hey )?(?:friends|folks|guys|everyone|everybody)|my name is|i'?m \w+ and"
    r'|in this (?:video|tutorial|lesson|post|article)|today (?:we|i)\b)\b'
    r'|(?:ok|okay|alright|all right|so|well|yeah|um|uh)\b[,.!]?\s)',
    re.I,
)
# site chrome: translation notices, calls to action
_NOTICE = re.compile(
    r'\b(?:translation of this (?:article|page|post)|is available (?:here|in)'
    r'|(?:training|consulting) and (?:consulting|training)|subscribe to|sign up for'
    r'|follow (?:me|us) on)\b',
    re.I,
)
_SUFFIX = re.compile(r'(?:ing|es|s)$')


def _is_boilerplate(line: str, text: str, repeated: frozenset[str]) -> bool:
    if ' '.join(line.split()) in repeated:
        return True
    if len(text) <= BANNER_MAX_CHARS and (_BANNER.search(text) or _NOTICE.search(text)):
        return True
    if len(text) <= DATE_LINE_MAX_CHARS and _DATE.search(text):
        return True
    if (
        _TOC_LINE.match(text)
        or _BYLINE.search(text)
        or len(text.split()) < MIN_SUMMARY_WORDS
    ):
        return True
    links = len(_LINK.findall(line))
    return links >= MIN_NAV_LINKS and len(_LINK.sub('', line).split()) < MIN_NAV_WORDS


def _clip(text: str) -> str:
    return (
        text
        if len(text) <= SUMMARY_CHARS
        else text[: SUMMARY_CHARS - 3].rsplit(' ', 1)[0] + '...'
    )


def _lead_sentences(body: str, repeated: frozenset[str]) -> list[str]:
    # banners, dates, nav, openers never count
    leads: list[str] = []
    fresh = True
    for line, prot in walk_lines(body):
        if prot:
            continue
        if line.lstrip().startswith('#'):
            fresh = True
            if len(leads) >= SUMMARY_SECTIONS:
                break
            continue
        s = _STAMP.sub(
            ' ',
            _LINK.sub(r'\1', line)
            .strip()
            .lstrip('>*-+ ')
            .replace('`', '')
            .replace('*', ''),
        )
        s = re.sub(r'\s+', ' ', s).strip()
        if not fresh or not s or s.startswith(('|', '!')):
            continue
        if _is_boilerplate(line, s, repeated) or _OPENER.match(s):
            continue
        first = _SENTENCE_END.split(s, maxsplit=1)[0]
        leads.append(first if len(first) >= MIN_SENTENCE_CHARS else s)
        fresh = False
    return leads


def _summary(
    body: str,
    fallback: str,
    repeated: frozenset[str] = frozenset(),
    keywords: frozenset[str] = frozenset(),
) -> str:
    leads = _lead_sentences(body, repeated)
    solid = [s for s in leads if len(s.split()) >= SUBSTANTIVE_WORDS]
    stems = {_SUFFIX.sub('', k) if len(k) > MIN_STEM_CHARS else k for k in keywords}
    on_goal = [s for s in solid if any(k in s.lower() for k in stems)]
    pick = (on_goal or solid or leads or [fallback])[0]
    return _clip(pick)


def _describe(
    u: Unit,
    piece: str,
    fallback: str,
    repeated: frozenset[str],
    keywords: frozenset[str],
    carried: str = '',
) -> str:
    # chapter titles beat transcript sentences for videos
    if u.kind == 'video':
        chapters = real_headings(piece) or ([carried] if carried else [])
        if chapters:
            return _clip('Chapters: ' + '; '.join(chapters))
        if lead := _lead_sentences(str(u.meta.get('description') or ''), repeated):
            return _clip(lead[0])
        return _clip(fallback)  # transcript lines are fragments; titles are not
    return _summary(_strip_h1(piece)[1], fallback, repeated, keywords)


_ADMONITIONS = frozenset({'note', 'tip', 'caution', 'warning', 'important'})
_SECTION_NUMBER = re.compile(r'^(?:[A-Z]\.)?\d+(?:\.\d+)*\.?\s+')


def real_headings(piece: str) -> list[str]:
    # admonition boxes (Note, Tip) are not sections
    out = []
    for h in _headings(piece):
        text = _SECTION_NUMBER.sub(
            '', _STAMP.sub(' ', _LINK.sub(r'\1', h.lstrip('#'))).strip()
        )
        if text and text.lower() not in _ADMONITIONS:
            out.append(text)
    return out
