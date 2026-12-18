"""Opt-in issuer filing registry for the free backend (HKEXnews only).

The registry locates an issuer's own results announcement for the asserted
period. Titles and registry metadata only choose a document; evidence is the
fetched filing body. Issuer identity comes from a code written in the deck or an
exact registry-name match, never from saved verdicts or earlier evidence URLs.
"""
import datetime
import functools
import json
import re
import unicodedata
import urllib.request
from urllib.parse import urlencode

try:
    from opencc import OpenCC
    _T2S = OpenCC('t2s')
    _S2HK = OpenCC('s2hk')
except ImportError:
    _T2S = _S2HK = None

HKEX = 'https://www1.hkexnews.hk'
USER_AGENT = 'Mozilla/5.0 (compatible; DeskEval-Slides/1.0)'
_CN_DIGIT = '〇一二三四五六七八九'
_CN_MONTH = {3: '三月', 6: '六月', 9: '九月', 12: '十二月'}
_CN_DAY = {30: '三十日', 31: '三十一日'}
_EN_MONTH = {3: 'March', 6: 'June', 9: 'September', 12: 'December'}
_PERIOD_END = {'q1': (3, 31), 'q2': (6, 30), 'h1': (6, 30), 'q3': (9, 30), 'q4': (12, 31), 'year': (12, 31)}
_HK_CODE = re.compile(r'(?<![\d.])(\d{4,5})\s*\.\s*HK\b|(?:港股|港交所|HKEX|SEHK)\s*[:：]?\s*(\d{4,5})(?!\d)', re.I)
_NAME_SUFFIX = re.compile(r'\s*-\s*(?:W|SW|S|B|R|SWR)$')


def normalization_available():
    return _T2S is not None


def deck_codes(claims, alias):
    """Stock codes written in the deck, shared only between identical source aliases."""
    codes = {}
    for claim in claims:
        structured = getattr(claim, 'structured', {}) or {}
        entity = str(getattr(claim, 'canonical_entity', '') or structured.get('entity') or '')
        text = ' '.join([entity, str(getattr(claim, 'text', '') or '')])
        found = {a or b for a, b in _HK_CODE.findall(text)}
        key = alias(entity).lower()
        if key and len(found) == 1:
            codes.setdefault(key, set()).update(found)
    return {key: next(iter(found)).zfill(5) for key, found in codes.items() if len(found) == 1}


def period_targets(time_label, grains):
    """Calendar period ends implied by an unambiguous single-year label."""
    years = sorted(set(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)', str(time_label))))
    if len(years) != 1:
        return []
    ends = []
    for grain in grains:
        end = _PERIOD_END.get(grain)
        if end and end not in ends:
            ends.append(end)
    return [datetime.date(int(years[0]), month, day) for month, day in ends]


def _cn_year(year):
    return ''.join(_CN_DIGIT[int(d)] for d in str(year))


def title_matches_period(title, end, lang):
    title = unicodedata.normalize('NFKC', str(title))
    if lang == 'zh':
        stamp = _cn_year(end.year)+'年'+_CN_MONTH[end.month]+_CN_DAY[end.day]
        return stamp in title or stamp.replace('〇', '零') in title
    month = _EN_MONTH[end.month]
    return bool(re.search(rf'{end.day}\s+{month},?\s+{end.year}|{month}\s+{end.day},?\s+{end.year}', title, re.I))


def _jsonp(text):
    match = re.search(r'\((\{.*\})\)\s*;?\s*$', text, re.S)
    if not match:
        raise ValueError('Invalid HKEX prefix response')
    return json.loads(match.group(1))


def http_get(url, timeout=15):
    request = urllib.request.Request(
        url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json, text/javascript, */*'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode('utf-8', errors='replace')


class HkexRegistry:
    """Two public HKEXnews endpoints: stock prefix lookup and title search."""
    def __init__(self, get=None):
        self.get = get or http_get

    def stocks(self, name, lang='ZH'):
        data = _jsonp(self.get(HKEX+'/search/prefix.do?'+urlencode(
            {'callback': 'callback', 'lang': lang, 'type': 'A', 'name': name, 'market': 'SEHK'})))
        return [item for item in data.get('stockInfo') or [] if isinstance(item, dict)]

    def resolve(self, *, code='', names=()):
        if code:
            for item in self.stocks(code):
                if str(item.get('code')) == code:
                    return {'stock_id': item['stockId'], 'code': code, 'name': item.get('name', '')}
            return None
        for name in names:
            wanted = _NAME_SUFFIX.sub('', unicodedata.normalize('NFKC', name)).strip()
            for item in self.stocks(name):
                listed = _NAME_SUFFIX.sub('', unicodedata.normalize('NFKC', str(item.get('name', '')))).strip()
                if listed == wanted:
                    return {'stock_id': item['stockId'], 'code': str(item.get('code')), 'name': item.get('name', '')}
        return None

    def results_announcements(self, stock_id, end, lang='zh', today=None):
        today = today or datetime.date.today()
        start = end+datetime.timedelta(days=1)
        stop = min(end+datetime.timedelta(days=150), today)
        if stop < start:
            return []
        data = json.loads(self.get(HKEX+'/search/titleSearchServlet.do?'+urlencode({
            'sortDir': 0, 'sortByOptions': 'DateTime', 'category': 0, 'market': 'SEHK',
            'stockId': stock_id, 'documentType': -1, 'fromDate': start.strftime('%Y%m%d'),
            'toDate': stop.strftime('%Y%m%d'), 'title': '業績' if lang == 'zh' else 'Results',
            'searchType': 0, 't1code': -2, 't2Gcode': -2, 't2code': -2, 'rowRange': 100, 'lang': lang})))
        rows = json.loads(data['result']) if isinstance(data.get('result'), str) and data['result'] != 'null' else []
        out = []
        for row in rows:
            title = str(row.get('TITLE') or '')
            link = str(row.get('FILE_LINK') or '')
            if not link.lower().endswith('.pdf') or not title_matches_period(title, end, lang):
                continue
            out.append({'url': HKEX+link if link.startswith('/') else link, 'title': title,
                        'category': unicodedata.normalize('NFKC', str(row.get('LONG_TEXT') or '')),
                        'published': str(row.get('DATE_TIME') or ''), 'period_end': end.isoformat()})
        return out


def _cn_number(match):
    return ''.join(str(_CN_DIGIT.index(c)) if c in _CN_DIGIT else '0' for c in match.group(1))+'年'
_CN_YEAR = re.compile(r'([一二][〇零○一二三四五六七八九]{3})\s*年')


_CN_PERIOD = re.compile(r'(三月三十一日|六月三十日|九月三十日|十二月三十一日)止\s*(三个月|六个月|九个月|十二个月|年度)(?:\s*及\s*(六个月|九个月))?')
_CN_PERIOD_TAG = {('三月三十一日', '三个月'): '第一季度', ('六月三十日', '三个月'): '第二季度',
                  ('九月三十日', '三个月'): '第三季度', ('十二月三十一日', '三个月'): '第四季度',
                  ('六月三十日', '六个月'): '上半年', ('十二月三十一日', '十二个月'): '全年',
                  ('十二月三十一日', '年度'): '全年'}
_EN_PERIOD = [(r'\bfirst\s+quarter\b', 'Q1'), (r'\bsecond\s+quarter\b', 'Q2'),
              (r'\bthird\s+quarter\b', 'Q3'), (r'\bfourth\s+quarter\b', 'Q4'),
              (r'\bthree\s+months\s+ended\s+(?:31\s+March|March\s+31)', 'Q1'),
              (r'\bthree\s+months\s+ended\s+(?:30\s+June|June\s+30)', 'Q2'),
              (r'\bthree\s+months\s+ended\s+(?:30\s+September|September\s+30)', 'Q3'),
              (r'\bthree\s+months\s+ended\s+(?:31\s+December|December\s+31)', 'Q4'),
              (r'\bsix\s+months\s+ended\s+(?:30\s+June|June\s+30)', 'H1')]


_HEADER = re.compile(r'截至[^\n。]{0,24}?止\s*(?:三个月|六个月|九个月|十二个月|年度)(?:\s*及\s*(?:六个月|九个月))?'
                     r'|(?:three|six|nine)\s+months\s+ended[^\n.]{0,30}', re.I)


def period_header(text):
    """Last period table header in a chunk, used as ranking context for the next chunk."""
    view = _CN_YEAR.sub(_cn_number, _T2S.convert(text) if _T2S else text)
    found = _HEADER.findall(view)
    return found[-1].strip() if found else ''


def _tag_cn_period(match):
    end, span = match.group(1), match.group(2)
    labels = [_CN_PERIOD_TAG.get((end, span))]
    if match.group(3):
        labels.append(_CN_PERIOD_TAG.get((end, match.group(3))))
    labels = [label for label in labels if label]
    return match.group(0)+('（'+'、'.join(labels)+'）' if labels else '')


@functools.lru_cache(maxsize=50000)
def filing_rank_text(text, issuer, context=''):
    """Ranking-only view of an issuer's own filing; evidence keeps the original text.

    Traditional characters, Chinese-numeral years and calendar period phrases are
    normalized. Each line is bound to the issuer because consolidated rows in its
    own filing have no other subject. ``context`` is the preceding table header
    when a PDF chunk boundary separated it from its rows.
    """
    view = _T2S.convert(text) if _T2S else text
    view = _CN_YEAR.sub(_cn_number, view)
    if context and not _HEADER.search(view[:200]):
        view = context+'\n'+view
    view = _CN_PERIOD.sub(_tag_cn_period, view)
    for pattern, tag in _EN_PERIOD:
        view = re.sub(pattern, lambda m: m.group(0)+' ('+tag+')', view, flags=re.I)
    if '截至下列日期止' in view:
        tags = [label for (end, span), label in _CN_PERIOD_TAG.items()
                if span in ('三个月', '六个月') and re.search(r'截至下列日期止\s*'+span, view) and end in view]
        if tags:
            view = re.sub(r'截至下列日期止\s*(?:三个月|六个月)', lambda m: m.group(0) + \
                          '（'+'、'.join(dict.fromkeys(tags))+'）', view, count=1)
    name = _T2S.convert(issuer) if _T2S else issuer
    return '\n'.join(name+' '+line if line.strip() else line for line in view.split('\n'))


def registry_names(entity_variants):
    """Exact-match candidates in registry script; simplified input needs conversion."""
    names = []
    for value in entity_variants:
        value = str(value or '').strip()
        if len(value) < 2:
            continue
        for candidate in ([_S2HK.convert(value)] if _S2HK else [])+[value]:
            if candidate not in names:
                names.append(candidate)
    return names
