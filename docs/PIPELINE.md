# Pipeline and engineering boundaries

```mermaid
flowchart TD
  A[Explicit PDF selection] --> B[Managed ingestion and content hash]
  B --> C[Page text / optional local OCR / table heuristics]
  C --> D[Paragraph chunks with source page markers]
  D --> E[Shared prompt builder]
  E --> F{Configured provider}
  F --> G[Deterministic offline fixture mock]
  F --> H[Explicit opt-in OpenAI adapter]
  G --> I[Structured JSON / Pydantic validation]
  H --> I
  I --> J[Merge fields / quote checks / conflict warnings]
  J --> K[SQLite and evidence JSON]
  K --> L[Human review and approval]
  L --> M[Mapped working XLSX / backups / download]
```

`Service._analyze` performs bibliography first, then scientific and taxonomy extraction for each chunk. Metadata is never inferred from filenames. Repeated DOI/title-year records may stop after bibliography under the skip policy. All readable chunks are otherwise traversed. Scientific and taxonomy assertions are merged conservatively; differing values are retained as ambiguous rather than converted to a fabricated consensus.

The original module split is retained: ingestion, PDF processing, prompts/providers, schemas, validation, SQLite, workbook mapping and UI. Prompt construction and the provider protocol were extracted during publication preparation to enable a genuine offline workflow without adding an orchestration framework.

## Preprocessing and chunking

Reading order uses simple coordinate-based column heuristics. The first recognized scientific heading on a page supplies its section label; there is no fine-grained section parser or general text-cleaning model. Tables are appended as best-effort text. Repeated headers and reference sections are not comprehensively removed. This behavior is documented rather than presented as validated scientific document understanding.

Chunks preserve page indices and PDF page labels when available. They use paragraphs, then bounded splitting for oversized paragraphs. Default overlap is **zero**; there is no retrieval window or embedding step. Tests check boundary preservation, Unicode and the absence of accidental overlap/duplication. Context across chunk boundaries can be incomplete, especially within long tables. An overlap algorithm should be introduced only with an explicit preservation/deduplication contract and corresponding evaluation.

Budget estimates use UTF-8 bytes as a conservative upper bound, avoiding tokenizer resource downloads in offline mode. Provider-reported API tokens are tracked separately and never inferred from these budget units.

## Persistence and review

Content hashes identify uploaded PDFs. SQLite stores studies, stage checkpoints, corrections, batches and insertion journals. Configuration and provider identity affect cache versions. Human-reviewed values survive reanalysis, which revokes previous approval. Editing and analysis of the same study are protected by a study lock; workbook writes use a separate file lock.

Only approved non-duplicates are mapped into enabled article tables. Originals remain untouched, working files are validated, backed up and atomically replaced. Recovery reconciles interrupted approved insertions using stable identifiers and recorded revisions. Mock provenance is persisted in JSON and attached to XLSX identifier notes. Unsupported preservation features block automatic editing.

The components remain prototypes: there is no distributed job scheduler, authenticated multi-user server, transaction spanning SQLite and XLSX, or semantic evidence verifier. A journal plus reconciliation handles the tested local interruption cases.
