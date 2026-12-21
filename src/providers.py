"""Small extraction interface; no retrieval or agent framework is involved."""
from typing import Protocol
from .schemas import Extraction


class ExtractionProvider(Protocol):
    name: str
    simulated: bool
    model: str
    cache_identity: str

    def extract(self, source: str, fields: dict, methodology: str, stage: str) -> tuple[Extraction, dict]: ...


def provider_for(settings) -> ExtractionProvider:
    if settings.provider == 'mock':
        from .mock_provider import MockProvider
        return MockProvider(settings)
    if settings.provider == 'openai':
        from .llm import OpenAIExtractor
        return OpenAIExtractor(settings)
    raise ValueError('Unsupported provider.')
