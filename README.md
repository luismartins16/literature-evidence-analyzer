# Literature Evidence Analyzer

**Experimental, educational prototype · significant Codex assistance · real LLM integration unvalidated.**

A local Python application for turning scientific PDF text into structured, source-linked fields for human review and controlled Excel export. It explores document processing, prompt construction, schema validation and persistence. It includes a deterministic offline demonstration that runs without credentials or network access.

The architecture is a **document processing and structured information extraction pipeline**. It has no embeddings, vector database, semantic retrieval, RAG, autonomous agent or multi-agent orchestration. A predefined workflow calls an interchangeable extraction provider.

## Try it without an API key

From a source checkout, with Python 3.11 or 3.12:

```bash
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m src.demo --output demo-output
```

Installation downloads dependencies. The demonstration itself blocks all network access. No key is required. It generates an original six-page **fictional** article and a demonstration workbook, runs the same extraction/verification/review/export pipeline used by the UI, checks known fixture values and writes:

- `SIMULATED_manifest.json`: provenance and local output locations.
- `simulated_requests.json`: locally constructed prompts and simulated request stages.
- `state/extracted_json/…`: field values, supporting passages, page indices, verification warnings and simulated provenance.
- `state/output/…xlsx`: approved fixture records with SIMULATED notes on their identifiers and workbook properties.

All numbers in the fixture are invented test constants. No clinical experiment or machine learning evaluation was performed. Repeating the command reuses valid cached results and avoids duplicate study rows.

## Interactive workflow

```bash
streamlit run app.py
```

The default server address is `127.0.0.1:8501`. On Dashboard, choose **Load fictional offline demonstration**, then use Single Article or Review Queue to inspect the saved simulated fields, source page previews, correction history and approval controls. Evidence Matrix previews the managed output and provides downloads and backup versions.

For your own review, explicitly choose a methodology folder and workbook. The app does not discover private sibling directories automatically. Workbook inspection identifies tables, headers, descriptions, formulas, merged ranges and validations; review the mapping and select a stable Study_ID column before creating a managed copy. Formula columns remain unmapped. Metadata, PRISMA and manually maintained synthesis sheets remain manual.

Single uploads, multi-file uploads, browser directory uploads and local folder batches share one pipeline. Batches run sequentially, tolerate individual failures, support cancellation between articles and resume from persisted checkpoints. Previously inserted rows require explicit synchronization before changes are written.

## Component validation

"Offline tested" means deterministic application behavior was exercised with synthetic fixtures or mocked responses. It is not a measurement of real model quality.

| Component | Implementation / validation status |
|---|---|
| PDF ingestion | Implemented; upload paths, checksums and folder discovery tested offline |
| Text extraction | PyMuPDF page text and table heuristics; valid, damaged, empty, scanned and encrypted fixtures tested |
| Preprocessing / text cleaning | Reading-order heuristics and whitespace normalization; no general scientific text-cleaning benchmark |
| Chunking | Paragraph/page provenance and conservative UTF-8 byte budget; boundaries, Unicode and zero-overlap behavior tested |
| Bibliographic metadata | Provider extraction stage; mock fields tested, real metadata accuracy unmeasured |
| Prompt construction | Shared builder with separate trusted specification and untrusted document content; offline tested |
| OpenAI integration | `responses.parse` adapter implemented; injected SDK clients tested; **no real API validation** |
| Structured outputs / schemas | JSON round trips and Pydantic checks; malformed JSON and missing fields tested |
| Evidence extraction | Deterministic fixture provider tested; real model evidence quality unmeasured |
| Source attribution | Page indices and passage references preserved; invalid references tested |
| Quotation verification | Normalized textual occurrence and numeric checks tested; **semantic entailment is not verified** |
| Information retrieval | No retrieval index or query-time passage selection implemented |
| Embeddings / vector search / semantic retrieval | Not implemented |
| RAG | Not implemented |
| Agent orchestration / autonomous agents | Not implemented; workflow is predefined |
| Human review | Editable fields, warnings, approval and correction retention; Streamlit interaction tests |
| SQLite persistence | Checkpoints, duplicates, history and restart recovery tested offline |
| Excel / JSON export | Schema mapping, append/update, formatting/formulas, provenance notes, backups and interruption recovery tested |
| Error handling | Mock timeouts/rate limits, invalid structures, unsupported quotations and SDK retry cases tested |

## Explore the Code

| Start here | What to inspect |
|---|---|
| [Workflow service](src/workflows.py) | Stage ordering, checkpoints, review gates, batch execution and restart handling |
| [PDF processing](src/pdf_processing.py) | Page-level provenance, layout heuristics, chunking and page previews |
| [Prompt builder](src/prompts.py) and [instructions](config/extraction_prompts/system.txt) | Roles, context budgeting and anti-fabrication rules |
| [Provider interface](src/providers.py) | Small typed boundary between workflow and model adapter |
| [Offline mock](src/mock_provider.py) | Explicit fixture markers, JSON validation and simulated failure cases |
| [OpenAI adapter](src/llm.py) | Structured SDK method, retries, timeouts and refusal handling |
| [Schemas](src/schemas.py) and [verification](src/validation.py) | Evidence statuses, provenance, conflicts and limits of quote matching |
| [Workbook integration](src/excel.py) | Actual schema discovery, deterministic mapping, locking, atomic saves and backups |
| [Database](src/database.py) | Local state, insertion journal, duplicate identification and human corrections |
| [Tests](tests/) | Synthetic fixtures, regression checks, 30-document batch and UI tests |

Further documentation: [pipeline](docs/PIPELINE.md), [mock provider](docs/MOCK_PROVIDER.md), [LLM integration](docs/LLM_INTEGRATION.md), [future evaluation](docs/EVALUATION.md), [responsible use](docs/RESPONSIBLE_USE.md), [change provenance](docs/PROVENANCE.md).

The recorded local verification completed **51 offline tests successfully** and skipped the explicitly gated real-provider test. See [observed validation](docs/VALIDATION.md) for scope and limitations; no remote CI result is implied.

## Real provider: opt-in and not validated

Real requests require an `OPENAI_API_KEY` environment variable or an ignored `.env` file, the **openai** provider, explicit permission to transfer document/configuration text, and a user-requested analysis. The UI never stores API credentials. Real API usage can incur charges independently of a ChatGPT subscription. No real API request was performed while preparing this version.

Choose a model supporting Structured Outputs and suitable context/output budgets. The retained configurable example is `gpt-4.1`; account availability and extraction quality have not been verified. See [integration details](docs/LLM_INTEGRATION.md). Provider/configuration identity is included in cache keys so real and mocked results are separated.

## Run the offline tests

```bash
python -m pytest -q
python scripts/check_public_tree.py
```

Non-live tests reject external network connections; local loopback is allowed for Streamlit's test runner. The optional paid integration test needs **all three**: `--run-live`, `LEA_LIVE_API_TEST=1` and `OPENAI_API_KEY`. It is skipped by default, including in the prepared CI workflow. [Evaluation documentation](docs/EVALUATION.md) separates deterministic fixture checks from pending model-quality metrics.

`requirements-tested.txt` records the dependency snapshot used for local verification. Installation from version ranges and the Windows/Python 3.12 source-checkout workflow were verified locally; other operating systems and the proposed remote CI matrix are not claimed as executed.

## Constraints and responsible use

This is an experimental learning project developed with significant AI-tool assistance. Mocks test application logic, not the quality of real LLM answers. Scientific outputs require human review. The application does not replace a systematic review, critical appraisal, clinical expertise or a validated medical system.

PDF reading order, section recognition and tables are heuristic; figures are not interpreted. OCR is optional and requires local Tesseract data; OCR accuracy is not benchmarked. Oversized requests fail instead of silently truncating content. UTF-8 byte budgeting is intentionally conservative and is not reported as measured API token usage. Mock token consumption, latency and cost are not invented as real measurements.

XLSX support is deliberately conservative. Unsupported extensions, shapes, pivots, protected or multiple-table sheets, totals rows and unevaluable validation rules block automated writes. Formula expressions are preserved, but Python does not recalculate Excel formulas. Keep source files and runtime state private; `.gitignore` is an exclusion rule, not a complete security audit.

## License and publication status

**A repository license has not been selected.** Confirm redistribution rights and choose compatible terms before publishing or representing this as licensed open-source software. PyMuPDF has specific licensing terms. See [LICENSE_DECISION.md](LICENSE_DECISION.md). No remote repository, release or scientific publication is claimed by this source tree.
