# Validation achieved and future model evaluation

## What the current tests establish

Offline tests exercise file ingestion, synthetic PDF extraction, chunk/page preservation, prompt roles, structured parsing, missing/ambiguous values, unsupported references/quotes, deduplication, simulated errors, retry branches, persistent review, workbook mapping and interruption recovery. Streamlit tests exercise the local screens and approval/export controls. A 30-document synthetic batch is a regression case for application behavior, not a model benchmark.

Fixture assertions are given in [examples/expected.json](../examples/expected.json). Mock values are predetermined. They must never be cited as model extraction accuracy, evidence precision or clinical results.

## Proposed real-provider evaluation — pending

Build an authorized, manually annotated corpus with page-level spans, field definitions, missing/not-applicable cases, contradictory passages and distinct experiments. Preserve a development/test separation; freeze prompts and taxonomy before measuring a held-out test set. Use at least two reviewers for ambiguous ground truth and retain adjudication decisions. Report corpus size, inclusion rules, model identifier and request configuration.

| Proposed metric | Suggested measurement | Current result |
|---|---|---|
| Extraction accuracy | Exact/normalized field agreement plus field-specific numeric/unit checks | Not measured with real models |
| Evidence precision | Fraction of predicted supporting passages judged valid for their claims | Pending human annotations and real outputs |
| Evidence recall | Fraction of relevant annotated spans recovered; specify multi-span matching rules | Pending |
| Citation correctness | Correct PDF page, label when available, source article and experiment identity | Deterministic page/quote checks tested; semantic correctness pending |
| Source grounding | Human-supported entailment, not quotation occurrence alone | Pending |
| Unsupported claims | Number/rate of unsupported, fabricated or misattributed assertions | Pending |
| Consistency | Repeated-run field agreement under fixed settings and documented seeds/options when available | Pending |
| Latency | End-to-end and per-stage wall time, including retry/cache conditions | No real-provider measurements |
| Token consumption | Actual provider input/output/cached usage fields, including failure accounting where available | No real-provider measurements |
| Estimated cost | Verified dated rate configuration multiplied by actual usage; state currency and omissions | Not estimated |

Report failures and missing outputs in denominators. Do not select only the best-performing experiment from a paper, and do not compare models on different source corpora without explaining the difference. Apply prespecified tolerances for values and page/span matching. A numeric value copied from the wrong experiment is incorrect even if its quotation occurs in the article.

## Optional future integration smoke test

Only a researcher deliberately choosing to incur API usage should run this:

```bash
# Configure OPENAI_API_KEY in your own environment first.
# Also set LEA_LIVE_API_TEST=1 explicitly for this one test run.
python -m pytest tests/test_live_api.py --run-live -q
```

All three gates are required: command-line flag, activation environment variable and key. The test uses a fictional synthetic article, then validates and exports the response. This is a connectivity/workflow smoke test, not the evaluation corpus above. It was not executed during publication preparation.
