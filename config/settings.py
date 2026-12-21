from pathlib import Path
import os
import json
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')


class Settings(BaseModel):
    provider: Literal['mock', 'openai'] = 'mock'
    allow_external: bool = False
    model: str = os.getenv('OPENAI_MODEL', 'gpt-4.1')
    methodology_dir: str = ''
    pdf_folder: str = ''
    auto_insert: bool = False
    duplicate_policy: str = 'skip'
    max_retries: int = Field(default=3, ge=0, le=8)
    timeout: int = Field(default=120, ge=10, le=600)
    chunk_tokens: int = Field(default=10000, ge=500, le=30000)
    context_tokens: int = Field(default=60000, ge=4000, le=200000)
    max_output_tokens: int = Field(default=16000, ge=1000, le=60000)
    ocr: bool = False
    ocr_language: str = 'eng'
    tessdata: str = ''


def data_root() -> Path:
    preference = ROOT/'config/local_workspace.json'
    if preference.exists():
        return Path(json.loads(preference.read_text(encoding='utf-8'))['data_dir']).expanduser().resolve()
    return Path(os.getenv('LEA_DATA_DIR') or ROOT / 'data').expanduser().resolve()
