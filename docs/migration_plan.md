# Migration Plan

Paper 1 direction is fixed as **Human-in-the-Loop Civic Complaint Intelligence Framework for Municipal Triage**. The architectural invariant is auditable transformation from public signal to human-verified case. Instagram/Apify, Sahabat-AI, geocoding, and dashboards are adapters or instruments, not the scientific claim.

## Component mapping

| Komponen Lama | Perilaku Saat Ini | Target Modul | Strategi Migrasi | Risiko | Test |
| --- | --- | --- | --- | --- | --- |
| Flask `backend/app.py` | global app/state, blueprints, scheduler-on-import | `app/main.py`, lifespan, acquisition routes | one FastAPI factory/lifespan; no import-time scheduler | duplicate workers/jobs | startup/shutdown acceptance |
| Flask routes | acquisition/status/source/data/reset | `modules/acquisition/routes.py` | compatibility paths retained; logic delegated to services | frontend regression | route contract integration |
| Socket.IO events | scrape progress and status | FastAPI SSE `/api/events` | bounded in-process event broker with keepalive; polling compatibility stays | disconnected clients/backpressure | SSE lifecycle test |
| `ApifyScraper` | REST, rotation, usage JSON | `acquisition/adapters/apify_instagram.py` | typed adapter; token provider; database health/usage event | quota/failover semantics | mocked 402/403/timeout |
| token rotation | process-local round robin | adapter token pool | preserve exhausted-token behavior; never expose token | concurrent selection | unit test |
| discovery/fetcher | profile fetch + normalization | `acquisition/discovery.py` | port normalization and preserve old hash | upstream schema drift | fixture integration |
| relevance scoring | auditable weighted score | `acquisition/relevance.py` | port pure function; version configuration | taxonomy confusion | legacy regression vectors |
| tracking | CSV post change detection | acquisition repository/service | database post/source records; defer count commit until success | missed updates | retry/idempotency test |
| post queue | CSV state machine | `AcquisitionPost` status fields + events | transactional pending/running/completed/failed | stuck running | restart recovery test |
| comment processing | normalize, hash, baseline, CSV append | `signals/service.py` | normalize and persist `RawSignal` directly | hash incompatibility | known hash fixtures |
| CSV writing | runtime message bus | `evaluation/exports.py` | keep versioned CSV snapshots/exports only | researcher workflow | export round-trip |
| FastAPI `app.py` | dashboard + scheduler + initial sync | `app/main.py` | unified entry point and guarded scheduler | startup side effects | app factory test |
| CSV sync job | scans sibling CSV and creates complaints | removed; migration script only | acquisition inserts RawSignal; migration handles history | partial migration | run twice, counts stable |
| NLP pipeline | hardcoded Qwen/Ollama and forced defaults | `intelligence/orchestrator.py` | provider abstraction + strict output + persisted failed prediction | behavior change | schema/fallback integration |
| rule fallback | keyword label/default | `providers/rule_based.py` | evidence/reason codes, no fabricated default | lower coverage | golden rule cases |
| geocoding | Nominatim first result, coarse bounds | `geospatial/service.py` | explicit provider/candidates, opt-in external call, store confidence/provenance | privacy/wrong coordinate | mocked boundary/correction |
| SQLAlchemy `Complaint` | raw + prediction + truth + workflow | signals/intelligence/cases/reviews models | Alembic schema with FKs/constraints/indexes | migration loss | schema and migration tests |
| complaint repository/service | analytics and 3-state status | cases/reviews/analytics services | split verification and operational transitions | frontend contract | transition table tests |
| complaint API routes | analytics/status/export/sync | domain routers + compatibility analytics routes | retain read endpoints, add review/case endpoints | clients break | HTTP acceptance |
| monitoring dashboard | collector health/control | unified web acquisition panel | preserve key controls/health, replace Socket.IO with SSE/polling | UI regression | browser smoke |
| complaint dashboard | AI analytics/map/status | triage workspace | always show raw text, prediction, evidence, uncertainty, review form, audit | unsafe trust in AI | end-to-end reviewer flow |

## Implementation sequence

1. Create isolated `surabayasambat_unified` package with typed settings and one FastAPI app factory.
2. Define SQLAlchemy/Alembic lifecycle schema: RawSignal, ModelPrediction, ComplaintCase, HumanReview, CaseEvent, ModelHealthEvent plus acquisition source/post/run records.
3. Port pure acquisition behaviors and persist normalized comments directly via RawSignal repository.
4. Implement strict intelligence schemas, Sahabat-AI OpenAI-compatible provider, rule fallback, CLOSED/OPEN/HALF_OPEN circuit breaker, evidence/taxonomy/urgency validation, and health events.
5. Implement review queue, human corrections, verification/operational transition rules, case events, location correction, and annotation export.
6. Build idempotent legacy migration preserving old hash/provenance and reporting every rejected/duplicate record.
7. Add compatibility analytics/acquisition endpoints and a unified two-space dashboard.
8. Run unit, integration, migration-twice, acceptance, actual HTTP, actual Sahabat-AI, failure/fallback, and shutdown checks.

## Data migration policy

- `raw_comments.csv` is authoritative for legacy raw signals because it contains 2609 unique hashes; old `complaints_v2.db` is a partial derived subset.
- Every valid legacy CSV row becomes exactly one RawSignal. Empty text remains preserved and is flagged for review.
- Existing 470 derived complaint rows are imported as historical ModelPrediction records with provider/fields retained. Missing prompt/taxonomy/version fields use explicit `legacy-unverified`, never invented versions.
- Historical rows do not become verified truth. ComplaintCase rows, if created for workflow continuity, remain `UNREVIEWED` with no verified attributes.
- Duplicate post rows collapse by `post_id_hash`; provenance sources are retained in migration summary.
- Migration is committed per deterministic unit, uses unique constraints, may run twice, and writes rejected rows with reason.

## Acceptance gate

The temporary repository will only be renamed after one command starts the app, migrations are idempotent, 2609 raw signals are accounted for, Sahabat-AI actual inference and fallback both work, predictions remain distinct from verified cases, review corrections create audit events, main dashboard loads, and all automated/runtime checks pass.

