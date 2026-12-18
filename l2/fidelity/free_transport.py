"""Document transport for the free backend.

Browser TLS fingerprint first (curl_cffi), the original urllib fetch second; the
second request is made only when the first fails or returns a challenge script.
Every redirect hop must resolve to a public address. Cookies live only inside one
fetch's redirect chain. No JavaScript, challenge solving or cookie replay.
"""
from dataclasses import dataclass
import http.client
from urllib.parse import urljoin

from .web_evidence import FetchPayload, MAX_FETCH_BYTES, _validate_public_url, fetch_document

try:
    from curl_cffi import requests as _curl
except ImportError:  # pragma: no cover - optional dependency
    _curl = None

_CURL_EXC = getattr(_curl, 'RequestsError', None)
_TRANSPORT_ERRORS = (
    (
        OSError, ValueError, TypeError, LookupError,
        AttributeError, RuntimeError, http.client.HTTPException, _CURL_EXC,
    )
    if isinstance(_CURL_EXC, type) and issubclass(_CURL_EXC, Exception)
    else (
        OSError, ValueError, TypeError, LookupError,
        AttributeError, RuntimeError, http.client.HTTPException,
    )
)

FETCH_TIMEOUT = 30.0
MAX_REDIRECTS = 8
CHALLENGE_TOKENS = ('EO_Bot_Ssid', '__tst_status', 'cf-chl-')


@dataclass
class FreeFetchPayload(FetchPayload):
    acquisition: str = 'http_direct'


class TransportHTTPError(OSError):
    def __init__(self, code, url):
        super().__init__(f'HTTP {code}: {url}')
        self.code = code


class RedirectLoop(OSError):
    pass


def impersonation_available():
    return _curl is not None


def challenge_script(raw):
    sample = raw[:5000].decode('utf-8', errors='replace')
    return sample.lstrip().lower().startswith('<script') and any(t in sample for t in CHALLENGE_TOKENS)


def _charset(content_type):
    for part in content_type.split(';')[1:]:
        key, _, value = part.strip().partition('=')
        if key.lower() == 'charset' and value:
            return value.strip('"\' ')
    return 'utf-8'


def fetch_impersonated(url, timeout=FETCH_TIMEOUT):
    if _curl is None:
        raise RuntimeError('curl_cffi not installed')
    seen = set()
    current = url
    with _curl.Session(impersonate='chrome') as session:
        for _ in range(MAX_REDIRECTS+1):
            _validate_public_url(current)
            if current in seen:
                raise RedirectLoop(f'Redirect loop at {current}')
            seen.add(current)
            response = session.get(current, timeout=timeout, allow_redirects=False, stream=True)
            try:
                location = response.headers.get('location')
                if response.status_code in (301, 302, 303, 307, 308) and location:
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise TransportHTTPError(response.status_code, current)
                declared = response.headers.get('content-length')
                if declared and declared.isdigit() and int(declared) > MAX_FETCH_BYTES:
                    raise ValueError(f'响应体超过 {MAX_FETCH_BYTES} 字节上限')
                chunks = []
                size = 0
                for chunk in response.iter_content():
                    size += len(chunk)
                    if size > MAX_FETCH_BYTES:
                        raise ValueError(f'响应体超过 {MAX_FETCH_BYTES} 字节上限')
                    chunks.append(chunk)
                content_type = response.headers.get('content-type') or ''
                return FreeFetchPayload(b''.join(chunks), content_type.split(';')[0].strip().lower(),
                                        _charset(content_type), current, 'http_impersonated')
            finally:
                response.close()
    raise RedirectLoop(f'More than {MAX_REDIRECTS} redirects from {url}')


def fetch_free_document(url, timeout=FETCH_TIMEOUT):
    _validate_public_url(url)
    first = None
    if _curl is not None:
        try:
            payload = fetch_impersonated(url, timeout)
            if not challenge_script(payload.raw):
                return payload
            first = ValueError('challenge_script_response')
        except _TRANSPORT_ERRORS as exc:
            first = exc
    try:
        payload = fetch_document(url)
    except _TRANSPORT_ERRORS:
        if first is not None and str(first) == 'challenge_script_response':
            raise first
        raise
    return FreeFetchPayload(payload.raw, payload.content_type, payload.charset, payload.final_url,
                            'http_direct_fallback' if first is not None else 'http_direct')
