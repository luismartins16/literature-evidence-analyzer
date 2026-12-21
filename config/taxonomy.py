from pathlib import Path
import json
from docx import Document as WordDocument
from src.pdf_processing import read_pdf
from src.utils import digest


def load_methodology(folder: str, settings):
    documents, warnings = [], []
    if not folder:
        return '', {}, digest(b'no methodology'), warnings
    root = Path(folder).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError('Methodology directory must be an existing absolute path.')
    vocabs = {}
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            continue
        if path.suffix.lower() not in ('.md', '.txt', '.pdf', '.docx', '.json'):
            continue
        try:
            if path.suffix.lower() == '.pdf':
                doc = read_pdf(path, settings)
                text = '\n'.join(f'[PDF page {p.index+1}; label {p.label or "unknown"}] {p.text}' for p in doc.pages)
                warnings.extend(f'{path.name}: {w}' for w in doc.warnings)
            elif path.suffix.lower() == '.docx':
                doc = WordDocument(path)
                text = '\n'.join([p.text for p in doc.paragraphs] + [' | '.join(c.text for c in r.cells) for t in doc.tables for r in t.rows])
            else:
                text = path.read_text(encoding='utf-8-sig')
                if path.name == 'taxonomy.json':
                    data = json.loads(text)
                    vocabs = data.get('controlled_vocabularies', {})
                    if not all(isinstance(k, str) and isinstance(v, dict) and all(isinstance(a, str) and isinstance(b, str) for a,b in v.items()) for k,v in vocabs.items()):
                        raise ValueError('taxonomy.json requires field_id -> {label: exact definition}.')
            documents.append(f'CONFIGURATION DOCUMENT: {path.relative_to(root)}\n{text}')
        except Exception as exc:
            # No silent partial configuration: its exact definitions must take priority.
            raise ValueError(f'Cannot load methodology {path.name}: {type(exc).__name__}: {exc}') from exc
    instructions = '\n\n'.join(documents)
    return instructions, vocabs, digest(instructions.encode()), warnings
