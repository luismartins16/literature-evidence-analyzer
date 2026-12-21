from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from openai import APIConnectionError
import httpx
from src.llm import OpenAIExtractor
from src.schemas import Extraction
from config.settings import Settings


def client_response(parsed=None,status='completed'):
    return SimpleNamespace(status=status,output_parsed=parsed,usage=SimpleNamespace(model_dump=lambda:{'input_tokens':2,'output_tokens':3,'total_tokens':5}))


def test_responses_structured_sdk_adapter():
    client=Mock()
    client.responses.parse.return_value=client_response(Extraction(fields=[]))
    extraction,usage=OpenAIExtractor(Settings(),client=client).extract('Synthetic paper',{},'','test')
    kwargs=client.responses.parse.call_args.kwargs
    assert kwargs['text_format']==Extraction
    assert kwargs['store'] is False
    assert kwargs['input'][0]['role']=='system'
    assert usage['total_tokens']==5


def test_refusal_and_context_limits():
    client=Mock()
    client.responses.parse.return_value=client_response(status='incomplete')
    with pytest.raises(ValueError,match='incomplete'):
        OpenAIExtractor(Settings(),client=client).extract('text',{},'','test')
    with pytest.raises(ValueError,match='context budget'):
        OpenAIExtractor(Settings(context_tokens=4000),client=client).extract('x'*40000,{},'','test')


def test_transient_retry(monkeypatch):
    monkeypatch.setattr('src.llm.time.sleep',lambda _:None)
    client=Mock()
    client.responses.parse.side_effect=[APIConnectionError(request=httpx.Request('POST','https://api.openai.com/v1/responses')),client_response(Extraction(fields=[]))]
    OpenAIExtractor(Settings(),client=client).extract('text',{},'','test')
    assert client.responses.parse.call_count==2
