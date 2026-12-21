from pathlib import Path
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalized(value) -> str:
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(value or ''))).strip().casefold()


def title_key(value) -> str:
    return ''.join(c for c in normalized(value) if c.isalnum())


def doi_key(value) -> str:
    text = normalized(value)
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', text).rstrip(' .')


def atomic_bytes(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def atomic_json(path: Path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8'))


def safe_error(exc) -> str:
    # SDK exception messages may contain request bodies. Persist a safe category only.
    if type(exc).__module__.startswith(('openai', 'httpx')):
        return f'{type(exc).__name__}: provider request failed (check credentials, quota, connection and model).'
    if type(exc).__module__.startswith(('pydantic','pydantic_core')):
        return 'Structured response validation failed; inspect the schema and review the document locally.'
    return re.sub(r'sk-[\w-]+', '[REDACTED]', str(exc))[:1000]
