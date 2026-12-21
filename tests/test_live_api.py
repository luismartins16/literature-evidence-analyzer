"""Explicit opt-in test. Sends only a synthetic article, incurs API usage."""
import os
import pytest
from src.llm import OpenAIExtractor
from conftest import pdf_bytes


@pytest.mark.live
def test_live_synthetic_article(service):
    service.settings.provider='openai'
    service.settings.allow_external=True
    study=service.upload('synthetic_live_test.pdf',pdf_bytes())
    result=service.analyze(study,OpenAIExtractor(service.settings))
    assert result.values()['title'] != 'Not reported'
    service.approve(study,acknowledged=True)
    assert service.insert(study)
