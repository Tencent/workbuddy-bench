"""Per-request telemetry without prompts, responses or credentials."""
import threading
import time


def _record(provider):
    seen = set()
    while provider is not None and id(provider) not in seen:
        seen.add(id(provider))
        record = getattr(provider, 'last_call_record', None)
        if isinstance(record, dict):
            return record
        provider = getattr(provider, 'inner', None)
    return None


class MeasuredProvider:
    def __init__(self, inner):
        self.inner = inner
        self.records = []
        self.lock = threading.Lock()

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def complete(self, request):
        before = _record(self.inner)
        start = time.monotonic()
        row = {'stage': request.tags.get('stage', 'unknown'),
             'retry': request.tags.get('retry', 0), 'status': 'failed',
             'usage': None, 'cost': None, 'billing_status': 'unknown'}
        try:
            response = self.inner.complete(request)
            row['status'] = 'ok'
            return response
        except Exception as exc:
            row['error_type'] = type(exc).__name__
            raise
        finally:
            row['seconds'] = round(time.monotonic()-start, 4)
            after = _record(self.inner)
            if after is not None and after is not before:
                row['usage'] = after.get('usage')
                row['finish_reason'] = after.get('finish_reason')
                row['billing_status'] = 'provider_usage' if row['usage'] is not None else 'unknown'
            with self.lock:
                self.records.append(row)
