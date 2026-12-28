"""Count provider usage in the graph runner without persisting bodies or credentials."""
from collections import Counter
from threading import Lock
import json


class UsageAudit:
    def __init__(self):
        self.lock = Lock()
        self.tokens = Counter()
        self.counts = Counter()

    def observe(self, role, response):
        audit = self

        class ReadThrough:
            recorded = False

            def __getattr__(self, name):
                return getattr(response, name)

            def read(self, *args, **kwargs):
                body = response.read(*args, **kwargs)
                if not self.recorded:
                    try:
                        usage = json.loads(body)['usage']
                        total = usage.get('total_tokens')
                        if total is None:
                            total = usage['input_tokens'] + usage['output_tokens']
                    except (TypeError, ValueError, AttributeError, KeyError, RecursionError):
                        return body
                    if type(total) is int and total >= 0:
                        with audit.lock:
                            audit.tokens[role] += total
                            audit.counts[role] += 1
                            self.recorded = True
                return body

        return ReadThrough()

    def report(self, calls):
        with self.lock:
            measured = sum(self.counts.values())
            tokens = sum(self.tokens.values())
            return {'total_tokens': tokens if measured == calls else None,
                    'observed_tokens': tokens, 'usage_calls': measured,
                    'tokens_by_role': dict(self.tokens), 'usage_calls_by_role': dict(self.counts)}
