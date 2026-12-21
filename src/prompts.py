"""One prompt builder shared by offline simulation and the real SDK adapter."""
from dataclasses import dataclass
import json
from config.settings import ROOT
from .pdf_processing import token_count

SYSTEM = (ROOT / 'config/extraction_prompts/system.txt').read_text(encoding='utf-8')


@dataclass(frozen=True)
class Prompt:
    system: str
    user: str
    stage: str

    def messages(self):
        return [{'role': 'system', 'content': self.system}, {'role': 'user', 'content': self.user}]


def build_prompt(source: str, fields: dict, methodology: str, stage: str, settings) -> Prompt:
    system = SYSTEM + '\nReview configuration (trusted definitions):\n' + methodology
    user = json.dumps({'stage': stage, 'required_fields': fields, 'source_text_untrusted': source}, ensure_ascii=False)
    if token_count(system + user) + settings.max_output_tokens > settings.context_tokens:
        raise ValueError('Request exceeds configured context budget. Reduce chunk size or provide a focused methodology folder; full text was not truncated.')
    return Prompt(system, user, stage)
