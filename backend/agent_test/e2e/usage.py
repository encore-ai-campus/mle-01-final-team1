"""Count provider usage in the graph runner without persisting bodies or credentials."""
from collections import Counter
from threading import Lock
import json


class UsageAudit:
    def __init__(self):
        self.lock = Lock()
        self.tokens = Counter()
        self.counts = Counter()
        self.outputs = Counter()
        self.reasoning = Counter()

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
                            output = usage.get('output_tokens')
                            details = usage.get('output_tokens_details')
                            reasoning = details.get('reasoning_tokens') if isinstance(details, dict) else None
                            if type(output) is int and output >= 0:
                                audit.outputs[role] += output
                            if type(reasoning) is int and reasoning >= 0:
                                audit.reasoning[role] += reasoning
                            self.recorded = True
                return body

        return ReadThrough()

    def report(self, calls):
        with self.lock:
            measured = sum(self.counts.values())
            tokens = sum(self.tokens.values())
            return {'total_tokens': tokens if measured == calls else None,
                    'observed_tokens': tokens, 'usage_calls': measured,
                    'observed_output_tokens_by_role': dict(self.outputs),
                    'observed_reasoning_tokens_by_role': dict(self.reasoning),
                    'tokens_by_role': dict(self.tokens), 'usage_calls_by_role': dict(self.counts)}
