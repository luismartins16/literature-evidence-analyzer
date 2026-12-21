from dataclasses import dataclass, asdict
from functools import lru_cache
from pathlib import Path
import re
import pymupdf as fitz


class PDFError(ValueError):
    pass


@dataclass
class Page:
    index: int
    label: str
    text: str
    section: str
    ocr: bool = False


@dataclass
class Document:
    pages: list[Page]
    warnings: list[str]

    def json(self):
        return {'pages': [asdict(p) for p in self.pages], 'warnings': self.warnings}

    @classmethod
    def from_json(cls, data):
        return cls([Page(**p) for p in data['pages']], data['warnings'])


HEADINGS = re.compile(r'^\s*(?:\d+(?:\.\d+)*[.\s]+)?(abstract|introduction|background|materials and methods|methods|methodology|experimental setup|results|discussion|limitations|conclusions?|references|appendix|supplementary.*)\s*$', re.I)


def read_pdf(path: Path, settings, password: str = '') -> Document:
    warnings = []
    pages = []
    section = 'Front matter'
    try:
        with fitz.open(path) as doc:
            if doc.needs_pass and not doc.authenticate(password):
                raise PDFError('Password-protected PDF: provide its password for this analysis.')
            if len(doc) == 0:
                raise PDFError('PDF has no pages.')
            for i, page in enumerate(doc):
                # Reconstruct side-by-side blocks column by column where two clusters are apparent.
                blocks = [b for b in page.get_text('blocks') if b[6] == 0]
                mid = page.rect.width / 2
                left = [b for b in blocks if b[2] <= mid + 12]
                right = [b for b in blocks if b not in left and b[0] >= mid - 12]
                spans = [b for b in blocks if b not in left and b not in right]
                if len(left) >= 3 and len(right) >= 3:
                    # Full-width headings divide column regions; preserve those boundaries.
                    ordered = []
                    remaining = left + right
                    for span in sorted(spans, key=lambda b: b[1]):
                        region = [b for b in remaining if b[1] < span[1]]
                        ordered.extend(sorted([b for b in region if b in left], key=lambda b: b[1]))
                        ordered.extend(sorted([b for b in region if b in right], key=lambda b: b[1]))
                        remaining = [b for b in remaining if b not in region]
                        ordered.append(span)
                    ordered.extend(sorted([b for b in remaining if b in left], key=lambda b: b[1]))
                    ordered.extend(sorted([b for b in remaining if b in right], key=lambda b: b[1]))
                    text = '\n\n'.join(b[4] for b in ordered)
                else:
                    text = page.get_text('text', sort=True)
                used_ocr = False
                if len(re.sub(r'\s', '', text)) < 60 and settings.ocr:
                    try:
                        tp = page.get_textpage_ocr(language=settings.ocr_language, dpi=300, full=True,
                                                  tessdata=settings.tessdata or None)
                        text = page.get_text(textpage=tp)
                        used_ocr = True
                        warnings.append(f'Page {i+1}: OCR text requires visual verification, particularly numbers and tables.')
                    except Exception as exc:
                        warnings.append(f'Page {i+1}: OCR unavailable ({type(exc).__name__}).')
                if len(re.sub(r'\s', '', text)) < 60:
                    warnings.append(f'Page {i+1}: insufficient extractable text; figures/scans may be unreadable.')
                try:
                    tables = page.find_tables().tables
                    for n, table in enumerate(tables, 1):
                        rows = table.extract()
                        text += f'\n[REPORTED TABLE {n}; page {i+1}]\n' + '\n'.join(' | '.join(str(c or '') for c in row) for row in rows)
                except Exception:
                    warnings.append(f'Page {i+1}: table layout could not be extracted reliably.')
                for line in text.splitlines():
                    match = HEADINGS.match(line)
                    if match:
                        section = match.group(1).title()
                        break
                pages.append(Page(i, page.get_label() or '', text, section, used_ocr))
    except PDFError:
        raise
    except Exception as exc:
        raise PDFError(f'Damaged or unsupported PDF ({type(exc).__name__}).') from exc
    if sum(len(re.sub(r'\s', '', p.text)) for p in pages) < 150:
        raise PDFError('Scanned or unreadable PDF: insufficient text. Configure local Tesseract OCR or supply a text PDF.')
    return Document(pages, warnings)


@lru_cache(maxsize=1)
def encoder():
    # Conservative UTF-8 byte budgeting is intentionally network-free. Real API
    # token usage, when available, comes from the provider response, not this estimate.
    return None


def token_count(text: str) -> int:
    enc = encoder()
    return len(enc.encode(text)) if enc else len(text.encode('utf-8'))


def chunks(document: Document, limit: int):
    if limit < 200:
        raise ValueError('Chunk budget must be at least 200 units.')
    enc = encoder()
    count = lambda x: len(enc.encode(x)) if enc else len(x.encode('utf-8'))
    current, size = [], 0
    for page in document.pages:
        marker = f'[PDF PAGE INDEX {page.index}; PDF page label {page.label or "unknown"}; section {page.section}]\n'
        if count(marker) >= limit:
            raise ValueError('Page metadata exceeds the chunk budget; increase the budget.')
        # Paragraph boundaries first, splitting oversized paragraphs into token spans.
        for paragraph in re.split(r'\n\s*\n', page.text):
            if not paragraph.strip():
                continue
            parts = [paragraph]
            if count(paragraph + marker) > limit:
                if enc:
                    tokens = enc.encode(paragraph)
                    parts,position = [],0
                    while position<len(tokens):
                        end = min(position+limit-150,len(tokens))
                        while end>position:
                            try:
                                piece = enc.decode_bytes(tokens[position:end]).decode('utf-8')
                                break
                            except UnicodeDecodeError:
                                end -= 1
                        if end==position:
                            raise ValueError('Unable to preserve Unicode at this chunk boundary; increase the chunk budget.')
                        parts.append(piece)
                        position = end
                else:
                    # Unicode character boundaries; byte budget is conservative.
                    parts, piece = [], ''
                    for char in paragraph:
                        if count(piece + char + marker) > limit:
                            parts.append(piece)
                            piece = ''
                        piece += char
                    if piece:
                        parts.append(piece)
            for part in parts:
                block = marker + part
                cost = count(block)
                if current and size + cost > limit:
                    yield '\n\n'.join(current)
                    current, size = [], 0
                current.append(block)
                size += cost + 2
    if current:
        yield '\n\n'.join(current)


def page_preview(path: Path, index: int, password: str = '') -> bytes:
    with fitz.open(path) as doc:
        if doc.needs_pass and not doc.authenticate(password):
            raise PDFError('Encrypted PDF: enter its password or download it for inspection.')
        return doc[index].get_pixmap(matrix=fitz.Matrix(1.4, 1.4)).tobytes('png')
