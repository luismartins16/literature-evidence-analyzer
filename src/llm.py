import random
import time
import os
from openai import OpenAI, APIConnectionError, APITimeoutError, RateLimitError, APIStatusError
from .schemas import Extraction
from .prompts import SYSTEM, build_prompt


class OpenAIExtractor:
    name = 'openai'
    simulated = False

    def __init__(self, settings, client=None):
        self.settings = settings
        self.model = settings.model
        self.cache_identity = 'openai:' + self.model
        if client is None:
            if not settings.allow_external:
                raise ValueError('External analysis is disabled. Explicitly enable it before using OpenAI.')
            key = os.getenv('OPENAI_API_KEY')
            if not key:
                raise ValueError('OPENAI_API_KEY is missing. Offline mock mode needs no API key.')
            self.client = OpenAI(api_key=key, timeout=settings.timeout, max_retries=0)
        else:
            # Injected clients are used only by network-blocked adapter tests.
            self.client = client

    def extract(self, source: str, fields: dict, methodology: str, stage: str):
        prompt = build_prompt(source, fields, methodology, stage, self.settings)
        for attempt in range(self.settings.max_retries + 1):
            try:
                response = self.client.responses.parse(
                    model=self.settings.model,
                    input=prompt.messages(),
                    text_format=Extraction, max_output_tokens=self.settings.max_output_tokens, store=False)
                if response.status != 'completed' or response.output_parsed is None:
                    raise ValueError('Provider returned refusal or incomplete structured output. Increase output budget or inspect document.')
                parsed = Extraction.model_validate(response.output_parsed)
                usage = response.usage.model_dump() if response.usage else {}
                return parsed, {'stage':stage,'model':self.settings.model,'provider':self.name,'simulated':False,**usage}
            except (APIConnectionError, APITimeoutError, RateLimitError, APIStatusError) as exc:
                transient = not isinstance(exc, APIStatusError) or exc.status_code in (408,409,429) or exc.status_code >= 500
                if not transient or attempt == self.settings.max_retries:
                    raise
                time.sleep(min(30, 2 ** attempt + random.random()))
