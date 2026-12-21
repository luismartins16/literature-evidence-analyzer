# Responsible use and limitations

This experimental educational application was developed with significant assistance from AI coding tools. Read its implementation and tests alongside the declared development provenance and validation scope.

Real LLM behavior remains unvalidated. Structured response validation establishes shape and selected business rules, not factual truth. Quotation matching checks textual occurrence on an extracted page, not semantic entailment, completeness, experimental validity or author intent. Numeric-string checks can miss context errors and flag legitimate normalizations. Taxonomy assignments are interpretations requiring review.

Scientific results require qualified human review. The application does not replace a systematic review, critical appraisal, clinical assessment or validated medical software. It does not provide calibrated confidence probabilities or invent cost/performance estimates.

Default operation is an offline deterministic mock. Real operation requires explicit configuration and a requested analysis; private documents are not auto-discovered or automatically uploaded. Keep local workbooks, PDFs, methodology files, outputs, credentials and logs out of public commits. Confirm copyright, consent and provider-transfer permissions before using a real article or manuscript. Do not expose the local Streamlit server to untrusted networks.

The release tree contains only code, documentation and original fictional Markdown/JSON examples. Generated example PDFs/workbooks are local runtime data. The local release-tree scanner catches selected suspicious files/strings, but is not a guarantee of secret detection, dependency security or legal clearance. PDF/OOXML processing has no comprehensive hostile-file sandbox or resource-limit service; use trusted files and keep dependencies current. Optional OCR accuracy and real scientific table fidelity are not benchmarked.

The [license decision](../LICENSE_DECISION.md) and redistribution-rights checks must be completed before publication. No public hosting, publication DOI, live validation, remote CI result or production deployment is claimed.
