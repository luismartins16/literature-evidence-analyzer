import re
from .schemas import Claim, VerifiedClaim, Record, Status
from .utils import normalized


def verify(claim: Claim, document) -> VerifiedClaim:
    warnings = []
    missing = claim.status == Status.MISSING
    if not missing and not claim.evidence:
        warnings.append('No supporting passage supplied.')
    for ev in claim.evidence:
        if not 0 <= ev.page_index < len(document.pages):
            warnings.append('Source page index is outside the PDF.')
            continue
        page = document.pages[ev.page_index]
        if not ev.excerpt.strip() or normalized(ev.excerpt) not in normalized(page.text):
            warnings.append(f'Quote does not match extracted text on page {ev.page_index+1}.')
        if ev.printed_page and page.label and ev.printed_page != page.label:
            warnings.append(f'Printed page label differs from PDF label on page {ev.page_index+1}.')
        if page.ocr:
            warnings.append('OCR evidence requires visual checking.')
    if claim.status not in (Status.MISSING, Status.NA):
        evidence_text = ' '.join(e.excerpt for e in claim.evidence)
        numbers = re.findall(r'\d+(?:[.,]\d+)*', claim.value)
        if any(n not in evidence_text for n in numbers):
            warnings.append('One or more numbers in the value are absent from the quoted evidence.')
    if claim.status in (Status.INFERRED, Status.AMBIGUOUS):
        warnings.append('Interpretation or ambiguity requires human verification.')
    return VerifiedClaim(**claim.model_dump(), verification='mismatch' if warnings else ('missing' if missing else 'quote_matched'), warnings=list(dict.fromkeys(warnings)))


def merge(claims: list[Claim], requested: dict, document, vocabs: dict) -> Record:
    by_field = {}
    for claim in claims:
        if claim.field_id in requested:
            by_field.setdefault(claim.field_id, []).append(claim)
    fields = []
    for key in requested:
        candidates = [c for c in by_field.get(key, []) if c.status != Status.MISSING]
        if not candidates:
            claim = Claim(field_id=key, value='Not reported', status=Status.MISSING, evidence=[], notes='Not located in the complete extracted text.')
        else:
            unique = list(dict.fromkeys(c.value for c in candidates))
            evidence = []
            for c in candidates:
                for ev in c.evidence:
                    if ev not in evidence:
                        evidence.append(ev)
            # Combining complementary/conflicting chunk findings is transparent and reviewed.
            status = candidates[0].status if len(unique) == 1 else Status.AMBIGUOUS
            if any(c.status == Status.INFERRED for c in candidates) and status != Status.AMBIGUOUS:
                status = Status.INFERRED
            if any(c.status == Status.AMBIGUOUS for c in candidates):
                status = Status.AMBIGUOUS
            claim = Claim(field_id=key, value='\n\n'.join(unique), status=status, evidence=evidence,
                          notes=' | '.join(dict.fromkeys(c.notes for c in candidates if c.notes)))
        verified = verify(claim, document)
        if key in vocabs and claim.status not in (Status.MISSING, Status.NA) and claim.value not in vocabs[key]:
            verified.warnings.append('Value is outside the supplied controlled vocabulary.')
            verified.verification = 'mismatch'
        fields.append(verified)
    return Record(fields=fields, document_warnings=document.warnings)
