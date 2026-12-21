# LLM adapter and explicit external use

The real adapter retains the OpenAI Python SDK Responses interface: `client.responses.parse(..., text_format=Extraction, store=False)`. It validates `output_parsed`, handles non-completed/refused outputs and applies bounded exponential backoff for transient connection, timeout, rate-limit and server failures. The shared prompt builder rejects over-budget requests. This interface is consistent with the [official Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses).

**Validation status:** adapter calls were exercised with injected mock SDK clients. No real endpoint, credential, model availability, latency, output quality or billing behavior was validated in this project. A matching SDK method signature and passing mocks are insufficient evidence of successful live integration.

To configure a future live trial, set `OPENAI_API_KEY` in the process environment or the ignored `.env` file, select `openai`, explicitly allow external transfer in Settings and request an analysis. The factory refuses real operation without consent or a key. An API key is never entered through the UI or persisted to the settings database. No external analysis is automatically run when the app opens, when a file is selected or when a demo runs.

The external request includes extracted article text, selected methodology instructions and relevant workbook coding definitions. The user must have permission to transfer all of that content. `store=False` is a request configuration, not a claim about all provider retention policies. Consult the provider's terms for the intended use.

`ExtractionProvider` defines one `extract(source, fields, methodology, stage)` interface plus provenance/cache identity. A future adapter can implement this boundary without replacing the workflow or introducing an agent framework. Keep provider-specific transport behavior outside PDF parsing and workbook mapping.

SDK exception bodies are omitted from persisted error messages. Schema-validation errors are summarized without dumping input payloads. Normal logs contain stage/status/error categories, not full credentials or request bodies. Offline tests reject external network access; integration tests have separate opt-in gates.
