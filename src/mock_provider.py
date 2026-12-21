"""Deterministic parser of an explicit synthetic fixture format, never an LLM."""
import json
import re
from .prompts import build_prompt
from .schemas import Claim, Evidence, Extraction, Status


class SimulatedTimeout(TimeoutError):
    pass


class SimulatedRateLimit(RuntimeError):
    pass


class MockProvider:
    name = 'mock'
    simulated = True
    model = 'deterministic-fixture-v1'

    def __init__(self, settings, failure=None):
        self.settings = settings
        self.failure = failure
        self.cache_identity = self.model + ':' + (failure or 'normal')
        self.requests = []
        self.responses = []

    def extract(self, source, fields, methodology, stage):
        prompt = build_prompt(source, fields, methodology, stage, self.settings)
        # Local transient recording is useful for inspecting the constructed prompt.
        # Nothing is sent and these request bodies are not written to application logs.
        self.requests.append(prompt)
        if self.failure == 'timeout':
            raise SimulatedTimeout('SIMULATED request timeout; no network request was made.')
        if self.failure == 'rate_limit':
            raise SimulatedRateLimit('SIMULATED rate limit; no network request was made.')
        if self.failure == 'invalid_json':
            return Extraction.model_validate_json('{invalid simulated JSON'), {}
        if self.failure == 'missing_fields':
            return Extraction.model_validate_json('{"fields":[{"field_id":"title"}]}'), {}
        claims = []
        current_page, current_label, current_section = 0, None, 'Unknown'
        found = {}
        for line in source.splitlines():
            marker = re.match(r'^\[PDF PAGE INDEX (\d+); PDF page label (.*?); section (.*?)\]$', line)
            if marker:
                current_page = int(marker.group(1))
                current_label = None if marker.group(2) == 'unknown' else marker.group(2)
                current_section = marker.group(3)
                continue
            # Only deliberately labeled fictional fixture lines are interpreted.
            match = re.match(r'^DEMO_FIELD ([a-z_]+): (.+)$', line.strip())
            if match and match.group(1) in fields:
                key, value = match.groups()
                ev = Evidence(excerpt=line.strip(), page_index=current_page,
                              printed_page=current_label, section=current_section)
                found.setdefault(key, []).append((value, ev))
        for key in fields:
            if key not in found:
                claims.append(Claim(field_id=key, value='Not reported', status=Status.MISSING,
                                    evidence=[], notes='SIMULATED: no DEMO_FIELD fixture marker for this field; not a model search.'))
            for value, ev in found.get(key, []):
                if self.failure == 'invalid_reference':
                    ev = ev.model_copy(update={'page_index': 100000})
                if self.failure == 'unsupported_quote':
                    ev = ev.model_copy(update={'excerpt': 'SIMULATED unsupported quotation.'})
                claims.append(Claim(field_id=key, value=value, status=Status.TEXT, evidence=[ev],
                                    notes='SIMULATED deterministic fixture response; no real language model was used.'))
        # Both success and failure exercise actual JSON decoding and Pydantic checks.
        parsed = Extraction.model_validate_json(json.dumps({'fields': [c.model_dump(mode='json') for c in claims]}))
        self.responses.append(parsed.model_dump(mode='json'))
        return parsed, {'stage': stage, 'provider': self.name, 'model': self.model, 'simulated': True,
                        'usage_available': False, 'input_tokens': None, 'output_tokens': None,
                        'total_tokens': None, 'cost': None}
