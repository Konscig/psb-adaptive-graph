# Offline synthetic-note extraction experiment

## Status

- Hypothesis and criterion: presented to the customer for confirmation before any candidate-model run.
- Candidate-model run: not started.
- Candidate: local Qwen3-4B through Ollama; this is a proposed candidate, not a verified runtime on the demo computer.

## Hypothesis

For independent synthetic notes, a local language model can extract a greater share of the expected employee-count facts than the versioned rules baseline while keeping exact source attribution at least as accurate and making no unsupported claims.

## Metrics and acceptance criterion

The following definitions operationalize FR-023 and are proposed for customer confirmation:

1. **Completeness** = correctly extracted expected facts divided by all expected facts, micro-averaged over the complete evaluation set. A fact is correct when its normalized `kind` and `value` match an expected fact.
2. **Attribution accuracy** = extracted facts with the exact expected excerpt present in the source note divided by all extracted facts. If no facts are extracted, attribution accuracy is 1.0; completeness still prevents a no-output run from passing.
3. **Unsupported claims** = extracted facts whose `kind`/`value` pair is not expected for the case, or whose excerpt is not the exact expected excerpt present in that note. Acceptance requires an absolute count of exactly zero.

The candidate is accepted only if its completeness is strictly higher than baseline, attribution accuracy is at least baseline, unsupported claims equal zero, and every dataset case completed. Any failed metric is a negative result. An unavailable runtime, incomplete case set, or irreproducible run is inconclusive and cannot enable AI in cards.

**Approval status: pending.** No candidate run may start until the customer confirms these definitions and criterion. The approval decision and date will be recorded here.

## Independent evaluation cases

The independent set is `datasets/v1/cases.jsonl`, authored as fictional DEMO records and independent of the application's synthetic seed. It includes varied employee-count phrasing and a note with no eligible fact. Expected values and exact excerpts are kept out of candidate prompts. Public organization facts, bank data, and manager feedback are excluded by schema validation.

Dataset version: `synthetic-notes-v1`; fixed runner seed: `20261130`.

## Baseline and candidate

- Baseline: deterministic regex rules in `scripts/baseline_extractor.py`, version `employee-count-rules-v1`.
- Candidate: Qwen3-4B served by local Ollama; the runner uses localhost only, temperature 0, a fixed seed, and JSON output. Model digest and runtime version are captured from the runtime when available.
- No model or network service is an always-on application dependency.

## Reproducibility and limitations

The report records prompt and rule versions, model/runtime details, generation parameters, dataset version and SHA-256, seed, metrics, decision, and limitations. Candidate outputs are checked against exact expected values and excerpts. Only metric summaries and safe experiment identifiers are written to the event journal; raw notes and generated excerpts are not logged.

This synthetic evaluation does not establish accuracy on a bank portfolio, customer notes, other fact types, or business outcomes. It does not justify a purchase recommendation or prediction.
