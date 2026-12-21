# Observed local validation

Validation was performed in a newly created isolated environment on Windows with Python 3.12. Dependencies were installed from `requirements.txt`; the exact resolved snapshot is in [requirements-tested.txt](../requirements-tested.txt). Existing project environments and private datasets were not modified.

The final local suite recorded **51 passed, 1 skipped**. The skipped case was the real-provider test. A local wheel build and an installed-package offline demo smoke test also completed successfully; the Streamlit UI remains a source-checkout entry point.

The offline suite covers core regressions, malformed and unreadable PDF fixtures, source/Unicode preservation, schemas and errors, mock provider provenance, provider-specific cache separation, persistence, duplicate handling, workbook updates/recovery, a synthetic 30-document batch and Streamlit interaction paths. Non-live tests reject external network connections.

The standalone demo was executed with all Python socket/DNS access blocked. Its synthetic expected values matched; the output workbook and JSON identify the mock provider. Repeating the demo reused cached extraction. Simulated grounding failures are held for review rather than inserted as approved results.

The OpenAI adapter was exercised only through mock SDK clients. The real-provider smoke test was skipped. No real model-quality metric, commercial request, OCR benchmark, clinical result or remote CI execution is claimed.

The included GitHub Actions file is a proposed future matrix, not evidence that Linux or every listed Python version has already passed. The local release-tree scan found no matches for its selected credential/private-path patterns in the selected public source files. This is not a comprehensive vulnerability or legal audit. License and redistribution decisions remain pending.
