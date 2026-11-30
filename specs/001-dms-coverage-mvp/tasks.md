---

description: "Task list for feature implementation"

---

# Tasks: MVP анализа наполненности ДМС

**Input**: Design documents from specs/001-dms-coverage-mvp/

**Prerequisites**: specs/001-dms-coverage-mvp/plan.md and specs/001-dms-coverage-mvp/spec.md; also research.md, data-model.md, contracts/, quickstart.md

**Tests**: Include test tasks: the specification defines independent acceptance checks, the plan selects pytest, Vitest, and Playwright, and quickstart.md lists developer checks. Write story tests before implementation tasks as required by this workflow.

**Organization**: Tasks are grouped by user story. Each story has an independent acceptance check; tests are written first, then implementation.

## Format: [ID] [P?] [Story] Description

- [P] means the task can run in parallel in a different file without depending on incomplete tasks.
- [Story] maps a task to the user story in spec.md.
- Every task includes the exact target file path.

## Path Conventions

- Backend: backend/app/, backend/migrations/, backend/tests/
- Frontend: frontend/src/, frontend/tests/
- Demo data: data/
- Offline AI evaluation: ai_experiments/
- Existing specification and validation artifacts: specs/001-dms-coverage-mvp/ and artifacts/

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Create the local application skeleton and developer tooling.

- [ ] T001 [P] Initialize the Python 3.13 FastAPI backend and lock dependencies in backend/pyproject.toml, backend/uv.lock, and backend/app/main.py.
- [ ] T002 [P] Initialize the React 19 and TypeScript frontend build in frontend/package.json, frontend/package-lock.json, frontend/vite.config.ts, and frontend/src/main.tsx.
- [ ] T003 Configure PostgreSQL 18 and the API container in docker-compose.yml and backend/Dockerfile; publish the demo only on 127.0.0.1 and serve the SPA and API from one origin.
- [ ] T004 Configure pytest, Vitest, and Playwright commands in backend/pyproject.toml, frontend/package.json, frontend/vitest.config.ts, and frontend/playwright.config.ts.
- [ ] T005 Create the local settings and CLI entry point in backend/app/settings.py and backend/app/cli.py, with no real-data credentials or external service secrets.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Establish data integrity, safe local operation, persistence, and shared API behavior before story work.

**⚠️ CRITICAL**: Story implementation depends on this phase. T006 is an external scope gate: until written customer disposition is recorded, keep the NBO scope change marked unapproved and do not claim the MVP satisfies the earlier customer requirement.

- [ ] T006 Record the written customer disposition on replacing the earlier NBO/similar-client requirement with fact cards and descriptive comparison in artifacts/validation-report.md; leave approval unresolved if written confirmation is unavailable.
- [ ] T007 Set up SQLAlchemy sessions and the shared declarative model base in backend/app/persistence/database.py and backend/app/persistence/models/base.py.
- [ ] T008 Implement DataPackageVersion, DataSource, and SourceObservation models in backend/app/persistence/models/packages.py and backend/app/persistence/models/sources.py; preserve separate synthetic/public manifests, immutable data_mode, source locator, observed_at, as_of_date, and SHA-256 fields.
- [ ] T009 Implement synthetic client, profile, snapshot, product, and product-state models in backend/app/persistence/models/clients.py, backend/app/persistence/models/snapshots.py, and backend/app/persistence/models/products.py; preserve these constraints: source_client_id is unique and begins DEMO-; synthetic INN is DEMO- plus 10 digits with a valid checksum and is never sent to external search; nullable profile attributes remain NULL when unknown; snapshot_id + client_id and snapshot_date + version are unique; initial version is 1; one confirmed file creates exactly one snapshot for one date; snapshots cannot be updated or deleted and corrections create child versions; profile_id + product_id is unique; true means confirmed presence, false means explicitly absent in a complete synthetic snapshot, and NULL or a missing state means unknown; disconnected is false with disconnected_at and disconnected_at cannot precede connected_at. NBS catalog is limited to DMS and NS; bank products are context only.
- [ ] T010 Implement synthetic and public evidence models in backend/app/persistence/models/evidence.py and backend/app/persistence/models/public_organizations.py; only verified evidence with a source observation and exact excerpt can support a client card; PublicEvidenceItem link_status is verified or uncertain; uncertain evidence is excluded from confirmed facts; public facts link only to public sources; PublicOrganization is unique by legal INN and has no client_id, DMS/NS or bank-customer status, or recommendation field.
- [ ] T011 Implement import, card, and feedback models in backend/app/persistence/models/imports.py and backend/app/persistence/models/cards.py; ImportPreview is temporary for up to 30 minutes and its source file is deleted after confirmation or expiry; card_status is consider/caution/insufficient_data; supporting CardEvidence requires verified evidence and an exact excerpt; CardFeedback choice is accepted/postponed/irrelevant, reason is required, and feedback does not change facts, card status, generator, or model.
- [ ] T012 Implement analysis, comparison, bundle, report, event, and AI experiment models in backend/app/persistence/models/analysis.py, backend/app/persistence/models/reports.py, backend/app/persistence/models/events.py, and backend/app/persistence/models/ai_experiments.py; run_kind is coverage/card/comparison/bundle/report/ai_evaluation; low_n is nullable and bundle-only with integer value >= 1 and UI default 5; event phase is started/succeeded/failed in UTC; events are append-only metadata and never contain source contents; report artifacts retain source run, snapshot versions, filters hash, selected fields, and content hash; AI records model/runtime/prompt versions, dataset hash, seed, metrics, and decision; persist canonical filters, filters_hash, input snapshot versions, rules version, and result hash.
- [ ] T013 Add the initial Alembic schema and database constraints in backend/migrations/env.py and backend/migrations/versions/0001_initial_schema.py; enforce uniqueness for source_client_id, snapshot_date + version, snapshot_id + client_id, profile_id + product_id, and product code, enforce matching data_mode between evidence and source, and prevent snapshot updates/deletes and ordinary event deletion.
- [ ] T014 Implement and unit-test the data-mode policy in backend/app/domain/data_mode.py and backend/tests/unit/test_data_mode_policy.py; public data cannot link to synthetic clients or enter card, bundle, report, export, or AI workflows.
- [ ] T015 Implement common request validation, error responses, loopback and same-origin write checks, and SPA serving in backend/app/schemas/errors.py, backend/app/api/v1/router.py, backend/app/main.py, and backend/tests/contract/test_security_boundary.py; the demo role switch is not authentication or API access control.
- [ ] T016 Implement and unit-test append-only event recording in backend/app/services/event_service.py and backend/tests/unit/test_event_service.py; write started and terminal events with operation/correlation IDs, role, snapshot/run references, UTC time, outcome, duration, and safe normalized parameters, and never log file, note, fact, excerpt, token, or secret contents.
- [ ] T017 Add health and version/seed metadata endpoints in backend/app/api/v1/health.py and backend/app/api/v1/meta.py.

**Checkpoint**: Shared persistence, data-mode boundaries, safe local configuration, and event recording are ready; the customer-scope gate remains visible until written disposition is recorded.

---

## Phase 3: User Story 1 - Подготовить синтетический срез (Priority: P1)

**Goal**: Preview and validate one synthetic file, save one immutable snapshot, and create a new version for each confirmed correction batch.

**Independent Test**: Import a valid CSV/XLSX and inspect the preview and saved snapshot; repeat with a blocking issue, a warning, and a correction batch that creates exactly one new version.

### Tests for User Story 1

- [ ] T018 [P] [US1] Write failing import preview tests for CSV/XLSX parsing, row/field issues, one-date confirmation, blocking errors, warning acceptance, and 30-minute preview reuse in backend/tests/integration/test_import_preview.py.
- [ ] T019 [P] [US1] Write failing API contract tests for preview, confirm, revision, and idempotency-key behavior in backend/tests/contract/test_import_api.py.
- [ ] T020 [P] [US1] Write failing synthetic seed tests for deterministic generation, versioned manifests, one-file/one-snapshot behavior, and the expected card cases A/B/C/G plus bundle cases D/E from artifacts/mvp-baseline.md section 8 in backend/tests/integration/test_synthetic_seed.py.

### Implementation for User Story 1

- [ ] T021 [US1] Implement safe CSV/XLSX parsing in backend/app/services/import_parser.py; CSV is UTF-8 with comma or semicolon, XLS/XLSM are rejected, and files over 10 MB or 50,000 rows block confirmation; inspect file signatures, do not execute formulas/macros or external links, and limit expanded XLSX content.
- [ ] T022 [US1] Implement column mapping, explicit administrator confirmation of the snapshot date and its mapping (never infer it silently from a date column), row/field issues, the first 500 detailed issues plus total count, warning retention, and 30-minute preview expiry in backend/app/services/import_preview_service.py.
- [ ] T023 [US1] Implement idempotent snapshot confirmation and correction batches in backend/app/services/snapshot_service.py; one confirmation creates one immutable version, the initial version is 1, version is unique within snapshot_date, and updates/deletes are forbidden.
- [ ] T024 [US1] Add import preview, confirmation, snapshot list/detail, and revision endpoints with request schemas in backend/app/api/v1/imports.py, backend/app/api/v1/snapshots.py, and backend/app/schemas/imports.py; require an idempotency key for confirmation and revision requests.
- [ ] T025 [US1] Build the upload, column-mapping, date-confirmation, preview, warning, and blocking-error workflow in frontend/src/features/import/ImportWorkflow.tsx.
- [ ] T026 [US1] Build the correction-batch form and snapshot version history in frontend/src/features/import/SnapshotRevisionPanel.tsx; show parent version, confirmation role/time, and changed fields.
- [ ] T027 [US1] Implement the deterministic 12-client/two-snapshot synthetic package and loader in backend/app/services/synthetic_seed.py, backend/app/cli.py, data/synthetic/v1/seed.json, and data/manifests/v1/synthetic.json; record generator version, seed, package version/date, SHA-256 manifest, DEMO- identifiers, all DMS/NS states, bank-product context, and card cases A/B/C/G and bundle cases D/E from artifacts/mvp-baseline.md section 8, with the expected card states, facts, suppression, and export results.

**Checkpoint**: A synthetic file can be previewed, rejected safely, confirmed as one snapshot, revised immutably, and reloaded from a reproducible demo package.

---

## Phase 4: User Story 2 - Изучить покрытие ДМС на графе (Priority: P1)

**Goal**: Filter a chosen snapshot, understand DMS coverage including unknown states, and navigate the graph to a client.

**Independent Test**: On the prepared snapshot, filter by region or segment, reconcile group counts with source rows, and find a client by name, Client ID, or INN.

### Tests for User Story 2

- [ ] T028 [P] [US2] Write failing coverage-service tests for filters, known-state denominators, unknown counts, and zero-denominator behavior in backend/tests/unit/test_coverage_service.py.
- [ ] T029 [P] [US2] Write failing API contract tests for graph response, filters, search, and aggregation above 2,000 nodes in backend/tests/contract/test_coverage_api.py.
- [ ] T030 [P] [US2] Write failing component tests for coverage summary, synthetic-data badge, legend, and role labeling in frontend/tests/features/coverage/CoverageDashboard.test.tsx.

### Implementation for User Story 2

- [ ] T031 [US2] Implement filtered coverage aggregation in backend/app/services/coverage_service.py; report present, absent, disconnected, and unknown separately, with a DMS edge only for confirmed presence and compute share only over known states.
- [ ] T032 [US2] Add graph and client search endpoints in backend/app/api/v1/coverage.py and backend/app/api/v1/clients.py; preserve the same canonical filters and filters_hash.
- [ ] T033 [US2] Implement graph aggregation for more than 2,000 nodes in backend/app/services/graph_aggregation.py; return a truncated/aggregated indicator while preserving summary counts and client search.
- [ ] T034 [US2] Build default-latest date/version selection, region/segment/activity/client-status/DMS-state/bank-product-context filters, descriptive region/segment distributions, group denominators, an accessible status legend, and a visible synthetic-data badge in frontend/src/features/coverage/CoverageDashboard.tsx.
- [ ] T035 [US2] Build the D3-force SVG graph, large-layout worker, search highlight, zoom, pan, and non-color status cues, a visible synthetic-data label, and a client-to-DMS edge only for confirmed presence in frontend/src/features/coverage/graph/CoverageGraph.tsx and frontend/src/features/coverage/graph/layout.worker.ts.
- [ ] T036 [US2] Add the administrator/analysis role switch in frontend/src/features/coverage/DemoRoleSwitcher.tsx and label it as a UI demonstration rather than access protection.

**Checkpoint**: Graph, search, counts, and filters use the same selected snapshot and distinguish unknown from confirmed absence.

---

## Phase 5: User Story 3 - Проверить основания по клиенту и отметить решение (Priority: P1)

**Goal**: Show evidence and gaps for a client without confirmed DMS and save a manager’s reasoned response without changing facts.

**Independent Test**: Review cards with verified, unknown, conflicting, and uncertain evidence; verify the status, exact sources, and available feedback actions.

### Tests for User Story 3

- [ ] T037 [P] [US3] Write failing card-service tests for verified evidence only, caution/consider/insufficient_data statuses, conflicts, unknowns, and deterministic reruns in backend/tests/unit/test_card_service.py.
- [ ] T038 [P] [US3] Write failing API contract tests for card runs, card details, and feedback reason validation in backend/tests/contract/test_cards_api.py.

### Implementation for User Story 3

- [ ] T039 [US3] Implement deterministic card generation in backend/app/services/card_service.py; generate cards only for clients without confirmed DMS; only verified evidence with exact excerpts may support a card; distinguish product description from client fact, and card_status is consider/caution/insufficient_data without purchase likelihood or applicability claims.
- [ ] T040 [US3] Add card-run/list/detail endpoints in backend/app/api/v1/cards.py and backend/app/schemas/cards.py; expose product_state separately from card_status and include sources, dates, contradictions, gaps, and questions.
- [ ] T041 [US3] Build the evidence card view in frontend/src/features/evidence-cards/EvidenceCardPanel.tsx with product_state separate from card_status, exact excerpts, source links, fact/observed dates, unknowns, conflicts, and synthetic-data labeling.
- [ ] T042 [US3] Implement feedback persistence in backend/app/services/card_feedback_service.py and backend/app/api/v1/card_feedback.py; accepted/postponed/irrelevant requires a reason and never changes evidence, card status, or model.
- [ ] T043 [US3] Build the feedback form in frontend/src/features/evidence-cards/CardFeedbackForm.tsx and show that the response records the manager’s view, not an instruction to offer a product.

**Checkpoint**: Card content is traceable to verified evidence, and manager feedback remains separate from facts and model behavior.

---

## Phase 6: User Story 5 - Проверить связку ДМС и НС (Priority: P1)

**Goal**: Calculate descriptive DMS+NS co-occurrence on a synthetic snapshot with a user-selected low_n and suppression below that threshold.

**Independent Test**: Run the control snapshot below and above low_n, change low_n in the UI, and compare counts, known denominators, unknown counts, suppression, and history.

### Tests for User Story 5

- [ ] T044 [P] [US5] Write failing bundle-calculation tests for known-state denominators, unknown counts, joint_count, low_n >= 1, and suppression at joint_count < low_n in backend/tests/unit/test_bundle_analysis.py.
- [ ] T045 [P] [US5] Write failing API contract tests for saved low_n, default UI value 5, result history, and non-personalized output in backend/tests/contract/test_bundle_analyses_api.py.
- [ ] T046 [P] [US5] Write failing integration tests proving a bundle run records the selected low_n and a related event in backend/tests/integration/test_bundle_history.py.

### Implementation for User Story 5

- [ ] T047 [US5] Implement synthetic-only DMS+NS aggregation in backend/app/services/bundle_analysis_service.py; compute each share from its own known denominator and preserve unknown counts.
- [ ] T048 [US5] Add bundle create/detail/history endpoints in backend/app/api/v1/bundle_analyses.py; accept integer low_n >= 1, default the UI to 5, persist the value with the run and event, and suppress only the aggregate when joint_count < low_n.
- [ ] T049 [US5] Build the low_n control and aggregate result view in frontend/src/features/bundles/BundleAnalysisPanel.tsx; explain suppression and never produce a client-level recommendation.

**Checkpoint**: The DMS+NS result is reproducible and aggregate-only; the chosen low_n is visible and saved.

---

## Phase 7: User Story 7 - Подготовить и экспортировать результат (Priority: P1)

**Goal**: Export the current synthetic graph and saved analysis report with the exact snapshot, filters, fields, and run shown to the user.

**Independent Test**: Export a filtered graph and report, compare them with the visible result, then reopen a report from a previous run.

### Tests for User Story 7

- [ ] T050 [P] [US7] Write failing backend tests for report/export field selection, synthetic-data labels, snapshot and filters_hash matching, prior-run retrieval, and public-mode rejection in backend/tests/integration/test_reports_exports.py.
- [ ] T051 [P] [US7] Write failing frontend tests for graph-export formats and selected-field state in frontend/tests/features/exports/ExportDialog.test.tsx.

### Implementation for User Story 7

- [ ] T052 [US7] Implement ReportArtifact creation and history in backend/app/services/report_service.py; store selected fields, format, synthetic-data label, content hash, file path, exact snapshot versions, filters_hash, and run_id; support coverage and bundle runs without requiring P2 comparison reports.
- [ ] T053 [US7] Render analytical reports as PDF and PPTX in backend/app/services/report_renderers.py using WeasyPrint for HTML/CSS-to-PDF and python-pptx for PPTX, as selected in research.md.
- [ ] T054 [US7] Implement graph export in backend/app/api/v1/exports.py and frontend/src/features/coverage/graph/exportGraph.ts for PNG, SVG, PDF, and PPTX from the visible graph state, snapshot, filters, and selected fields; preserve the synthetic-data label in every format.
- [ ] T055 [US7] Build the export-field selector and prior-run report history in frontend/src/features/exports/ExportDialog.tsx and frontend/src/features/exports/ReportHistory.tsx; reject public organization identifiers.

**Checkpoint**: Exported graph/report matches the displayed synthetic result; previous reports can be reopened and are linked to their source run.

---

## Phase 8: User Story 8 - Проверить гипотезу о пользе ИИ (Priority: P1)

**Goal**: Compare extraction from synthetic notes against the rules/template baseline and enable AI in cards only if the preregistered criterion passes.

**Independent Test**: Repeat the offline comparison on independent synthetic cases and inspect the report, evidence links, and include/omit decision.

### Tests for User Story 8

- [ ] T056 [P] [US8] Write failing evaluation tests for completeness above baseline, attribution accuracy not below baseline, zero unsupported claims, and absence of public/manager-feedback inputs in backend/tests/integration/test_ai_evaluation.py.
- [ ] T057 [P] [US8] Write failing card-gate tests proving failed or incomplete AI evaluation leaves cards on the non-AI path in backend/tests/unit/test_ai_card_gate.py.

### Implementation for User Story 8

- [ ] T058 [US8] Record the extraction hypothesis, metrics, acceptance criterion, independent cases, and baseline in ai_experiments/protocol.md and present the criterion to the customer before running the experiment.
- [ ] T059 [US8] Prepare independent synthetic evaluation cases with expected excerpts in ai_experiments/datasets/v1/cases.jsonl; exclude public facts, bank data, and manager feedback.
- [ ] T060 [US8] Implement the non-AI rules/template extractor in ai_experiments/scripts/baseline_extractor.py and version its rules.
- [ ] T061 [US8] Implement the offline candidate-model runner in ai_experiments/scripts/evaluate_extraction.py; record runtime/model/prompt versions, parameters, dataset version/hash, seed, and results without adding an always-on AI dependency.
- [ ] T062 [US8] Store the AIExperiment decision and outcome report in backend/app/services/ai_experiment_service.py and ai_experiments/reports/v1/; record positive, negative, or inconclusive result and limitations; record started and terminal events through event_service from the offline CLI/service using safe metadata, with no HTTP experiment endpoint.
- [ ] T063 [US8] Add the conditional AI evidence gate in backend/app/services/ai_result_gate.py and frontend/src/features/evidence-cards/AIResult.tsx; include only successful synthetic-note results with model version and exact excerpt, clearly separated from verified facts.

**Checkpoint**: The experiment is reported regardless of outcome; an unsuccessful or unapproved result leaves the MVP fully usable without AI.

---

## Phase 9: User Story 9 - Проследить ход работы системы (Priority: P1)

**Goal**: Let users inspect a persistent chronology of significant actions, outcomes, warnings, and errors without copying source contents into the journal.

**Independent Test**: Run the success and error flows for import, correction, analysis, comparison, bundle, card feedback, experiment, report, and export; inspect the ordered journal before and after restart.

### Tests for User Story 9

- [ ] T064 [P] [US9] Write failing integration tests for started/terminal event pairs, ordering, references, persistence after restart, and absence of file/note/fact contents in backend/tests/integration/test_event_journal.py.
- [ ] T065 [P] [US9] Write failing end-to-end journal tests for role, filter, import, analysis, feedback, and export event visibility in frontend/tests/e2e/journal-flow.spec.ts.

### Implementation for User Story 9

- [ ] T066 [US9] Instrument mode/role/snapshot/filter changes, previews and import errors, snapshot confirmations/revisions, coverage/card/bundle runs, card opens/feedback, reports, and exports in backend/app/api/v1/imports.py, backend/app/api/v1/snapshots.py, backend/app/api/v1/coverage.py, backend/app/api/v1/cards.py, backend/app/api/v1/bundle_analyses.py, backend/app/api/v1/reports.py, backend/app/api/v1/exports.py, and frontend/src/features/journal/interactionEvents.ts; record safe parameters, UTC start/end status, outcome, and linked IDs. Comparison events are added with T073; offline AI events are added with T062.
- [ ] T067 [US9] Add paginated event list/detail endpoints with filters in backend/app/api/v1/events.py; expose report/import/run references without returning original contents.
- [ ] T068 [US9] Build the event journal view with chronological rows, outcome, role, filters, and linked details in frontend/src/features/journal/JournalView.tsx.
- [ ] T069 [US9] Add manual demo-history cleanup in backend/app/cli.py and confirm persisted events survive app restart until that cleanup runs.

**Checkpoint**: Significant operations and results can be traced after restart; the journal contains metadata and links, not copied source data.

---

## Phase 10: User Story 4 - Сравнить два среза (Priority: P2)

**Goal**: Compare dates or versions while separating data changes from filter membership and unknown-to-known transitions.

**Independent Test**: Compare snapshots with a new/removed client, a DMS state change, a filter entry/exit, and unknown-to-known state.

### Tests for User Story 4

- [ ] T070 [P] [US4] Write failing comparison-service tests for new/removed clients, product-state changes, filter entry/exit, and unknown-to-known transitions in backend/tests/unit/test_comparison_service.py.
- [ ] T071 [P] [US4] Write failing API contract tests for two dates/versions and saved filter parameters, and started/terminal journal events in backend/tests/contract/test_comparisons_api.py.

### Implementation for User Story 4

- [ ] T072 [US4] Implement comparison results in backend/app/services/comparison_service.py; distinguish snapshot membership, DMS state, filter membership, and unknown-to-known changes.
- [ ] T073 [US4] Add comparison create/detail endpoints in backend/app/api/v1/comparisons.py and backend/app/schemas/comparisons.py with canonical filters and input snapshot versions; record comparison start/end events through event_service after the route exists.
- [ ] T074 [US4] Build the two-snapshot selector and change breakdown in frontend/src/features/comparisons/ComparisonView.tsx; show both dates/versions and applied filters.

**Checkpoint**: Comparison output does not mislabel filter entry/exit as client creation or deletion.

---

## Phase 11: User Story 6 - Проверить публичные факты об организации (Priority: P2)

**Goal**: Provide a separate read-only view of manually prepared public facts, source provenance, uncertain matches, and data gaps.

**Independent Test**: Open one organization with verified evidence and one with uncertain evidence; confirm status separation, unknown bank/DMS/NS status, and no export or client-card actions.

### Tests for User Story 6

- [ ] T075 [P] [US6] Write failing public-boundary tests for verified/uncertain separation, no synthetic-client link, no write/export/AI/card routes, and no live fetch in backend/tests/contract/test_public_organizations_api.py.

### Implementation for User Story 6

- [ ] T076 [P] [US6] Curate at least two legal entities from official sources into data/public/v1/organizations.json and data/public/v1/sources.json; verify official identifiers and source terms first, retain source names/URLs, exact excerpts, fact and observed dates, link status, source/excerpt hashes, and checked usage terms, include verified and uncertain cases, and exclude personal data, unclear-license sources, and SPARK without a contract.
- [ ] T077 [US6] Implement public-seed validation and a separate loader in backend/app/services/public_seed_loader.py and backend/app/cli.py; verify the manifest/hash and reject cross-mode associations.
- [ ] T078 [US6] Add read-only public organization list/detail endpoints in backend/app/api/v1/public_organizations.py; return verified facts, uncertain material, provenance, and gaps only.
- [ ] T079 [US6] Build the separate public facts screen in frontend/src/features/public-organizations/PublicOrganizationsPage.tsx; keep bank/client, DMS/NS, and AI statuses unknown and provide no card, feedback, export, or live-fetch action; record public-mode selection/opening through the shared safe event service.

**Checkpoint**: Public facts are provenance-backed, separate from synthetic clients, and read-only.

---

## Phase 12: Polish & Cross-Cutting Concerns

**Purpose**: Validate integrated behavior, local boundaries, demo datasets, performance evidence, and operating instructions.

- [ ] T080 Add a reproducible load/profile command for 1,000, 10,000, and 100,000 synthetic clients in backend/app/cli.py and backend/app/services/performance_profile.py; capture environment, node/edge counts, and key-action timings in specs/001-dms-coverage-mvp/acceptance-report.md without inventing thresholds.
- [ ] T081 Review and record the local-only security boundary, upload parser limits, same-origin write checks, public/synthetic isolation, and no-content logging in specs/001-dms-coverage-mvp/acceptance-report.md.
- [ ] T082 Validate both seed manifests and run the developer test suites and quickstart acceptance flows; record actual outcomes, including correct graph-label identification in 10–15 seconds and LCP p75 against the specified 2.5-second target, in specs/001-dms-coverage-mvp/acceptance-report.md.
- [ ] T083 Confirm event, report, snapshot, and seed persistence across restart and that manual cleanup works; record evidence in specs/001-dms-coverage-mvp/acceptance-report.md.
- [ ] T084 Update the local demo, package validation, load, and test instructions in README.md and specs/001-dms-coverage-mvp/quickstart.md.

---

## Dependencies & Execution Order

### Phase Dependencies

- Setup (Phase 1): no dependencies; T001 and T002 can start in parallel.
- Foundational (Phase 2): depends on Setup; T006 is a scope gate required before claiming customer-approved scope, and the plan records it as an unresolved input before implementation.
- User stories: depend on the foundational phase and T006; proceed in the P1 order listed, then P2.
- Polish (Phase 12): depends on all desired stories and both seed packages; performance and acceptance outcomes are recorded only after actual runs.

### User Story Dependencies

- User Story 1 (P1): starts after Foundation; provides snapshots and synthetic package used by US2, US3, US4, US5, US7, US8, and US9.
- User Story 2 (P1): depends on US1 snapshots and coverage endpoints; its graph and filters are reused by US3, US4, US7, and US9.
- User Story 3 (P1): depends on US1 evidence and US2 client selection; US8 may extend cards only after the AI gate passes.
- User Story 5 (P1): depends on US1 product states and US2 snapshot/filter selection.
- User Story 7 (P1): depends on US2 graph state and US5 bundle runs; comparison reports are an optional follow-up after P2 US4 and do not block the P1 export/report increment.
- User Story 8 (P1): depends on synthetic notes and source evidence from US1; AI output remains optional pending the registered criterion.
- User Story 9 (P1): the shared event service is foundational; Phase 9 covers available P1 operations, while US8 records offline AI events in T062, US4 records comparison events in T073, and US6 records public-mode events in T079.
- User Story 4 (P2): depends on US1 versioned snapshots and canonical filters from US2.
- User Story 6 (P2): depends on the foundational data-mode separation; seed curation may run in parallel with public API/UI work after the boundary tests are written.

### Within Each User Story

- Write that story's tests first and confirm they fail before implementation.
- Complete models/services before routes and UI integration.
- Complete a story before moving to the next priority, except for marked independent [P] tasks.
- Do not state a criterion passed until the corresponding check was actually run and recorded.

### Parallel Opportunities

- Setup: T001 and T002 are independent; test-tooling T004 follows those project manifests.
- US1: T018, T019, and T020 are independent test files; parser T021 and synthetic generator T027 can proceed in parallel after the shared model foundation.
- US2: T028, T029, and T030 are separate test files.
- US3: T037 and T038 are separate test files.
- US5: T044, T045, and T046 are separate test files.
- US7: T050 and T051 are separate backend/frontend test files.
- US8: T056 and T057 are separate evaluation/card-gate test files.
- US9: T064 and T065 are separate backend/frontend test files.
- US4: T070 and T071 are separate test files.
- US6: T075 and T076 are independent after the data-mode contract is agreed.
- Only tasks explicitly marked [P] may be scheduled concurrently.

---

## Parallel Example: User Story 1

- T018, T019, and T020 can be written in parallel in their separate test files after Phase 2; do not start dependent implementation before the tests are ready.
- After the import contracts are agreed, T021 parser work and T027 synthetic generator work can proceed in parallel because they touch separate services and data files.

## Parallel Example: User Story 2

- T028, T029, and T030 can be written in parallel because the backend unit, backend contract, and frontend component tests use separate files.

## Parallel Example: User Story 3

- T037 and T038 can be written in parallel because the card service unit tests and API contract tests use separate files.

## Parallel Example: User Story 5

- T044, T045, and T046 can be written in parallel because calculation, API, and persistence checks are in separate files.

## Parallel Example: User Story 7

- T050 and T051 can be written in parallel because report/export backend and frontend tests use separate files.

## Parallel Example: User Story 8

- T056 and T057 can be written in parallel because evaluation tests and card-gate tests use separate files.

## Parallel Example: User Story 9

- T064 and T065 can be written in parallel because integration tests and the Playwright journal scenario use separate files.

## Parallel Example: User Story 4

- T070 and T071 can be written in parallel because comparison unit tests and API contract tests use separate files.

## Parallel Example: User Story 6

- T075 tests and T076 public-data curation can proceed in parallel because the tests use fixtures and the seed files are separate.

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1 Setup.
2. Complete Phase 2 Foundation and resolve T006 before claiming scope approval.
3. Complete Phase 3 User Story 1.
4. Run and record the import, validation, correction/version, and synthetic-seed acceptance checks.
5. Stop and review the MVP increment before adding the other stories.

### Incremental Delivery

1. Complete Setup + Foundation.
2. Add User Story 1 and validate the import/versioned snapshot increment.
3. Add remaining P1 stories in order: US2, US3, US5, US7, US8, US9.
4. Add P2 stories US4 and US6.
5. Run integrated quickstart, security, seed, and performance checks and record outcomes.

## Notes

- The earlier NBO/similar-client scope change remains unapproved until written customer disposition is recorded; do not present the current feature scope as customer-approved without it.
- The AI model is a candidate only. Record the metric and criterion with the customer before evaluation; include AI in the card only after the success gate passes, otherwise keep the non-AI workflow.
- Synthetic and public datasets remain separate. Public source terms must be checked before use; no live public-data collection or commercial source without authorization is included.
- Performance targets apply only where stated in the specification: record LCP p75 against 2.5 seconds on the agreed demo machine; record 1k/10k/100k timings without inventing pass thresholds.
