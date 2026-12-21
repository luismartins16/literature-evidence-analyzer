# Deterministic offline provider

`MockProvider` is a fixture parser, not a small language model and not a substitute for one. It recognizes only lines shaped as `DEMO_FIELD field_id: value`, under page markers produced by the actual chunker. Arbitrary scientific prose yields explicit missing values. Synthetic malicious instructions remain untrusted input and cannot trigger tool use.

The mock and real adapter share `build_prompt`, the `Extraction` schema and the same workflow. The mock records prompts in memory, simulates a response locally, JSON-encodes/decodes that response, validates it with Pydantic and returns unavailable token/cost measurements as null. It never imports an HTTP client or calls a remote service.

```bash
python -m src.demo --output demo-output
python -m src.demo --output demo-output-errors --simulate-error invalid_json
```

Fault cases: `timeout`, `rate_limit`, `invalid_json`, `missing_fields`, `invalid_reference`, `unsupported_quote`. Transport/structure simulations fail with a nonzero exit status. Grounding simulations produce a record held for review; they do not insert mismatched evidence into the example workbook. The normal demonstration verifies expected fixture values and exports approved fictional records. The CLI wraps the run in a complete socket/DNS block.

Original example sources are [fictional_study.md](../examples/fictional_study.md) and [expected.json](../examples/expected.json). Generated PDFs, databases and workbooks stay in ignored runtime output. They contain no paper from a private library. Prompt transcripts are written only by this explicit fictional demo; normal application logging does not dump document request bodies.

Every exported record carries provider, model, simulation status and configuration identity. A simulated result is not relabeled as real simply because it passed schema checks or because its quotation occurs in the fictional source.
