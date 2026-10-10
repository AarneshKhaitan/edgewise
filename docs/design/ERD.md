# Entity-relationship diagram

Generated from the migrated schema by `app/models/erd.py`; **do not edit by hand**. A test
(`tests/meta/test_erd_matches_schema.py`) regenerates it from a freshly migrated database and fails
if this file differs, so it always describes the schema at the latest migration.

Regenerate, from `src/backend`, against a scratch database migrated to head:

```
python -m app.models.erd --database-url postgresql://... > ../../docs/design/ERD.md
```

`PK` primary key, `FK` foreign key, `UK` unique. Generated columns are marked `generated`. Each
relationship is labelled with the referencing columns; a composite key is the mechanism that
makes a rule structural (for example `is_ok` ties a response to a *successful* result).
`alembic_version` is Alembic's own bookkeeping and is omitted.

```mermaid
erDiagram
    collection_sessions {
        bigint id PK,UK
        text state
        text drain_outcome
        boolean is_sealed UK "generated"
        timestamptz planned_start
        timestamptz planned_end
        timestamptz opened_at
        timestamptz closed_at
        timestamptz sealed_at
        text failure_reason
        timestamptz created_at
    }
    poll_attempt_results {
        bigint attempt_id PK,FK,UK
        bigint session_id FK,UK
        text outcome
        timestamptz completed_at
        integer http_status
        text error_class
        boolean is_ok UK "generated"
    }
    poll_attempts {
        bigint id PK,UK
        bigint session_id FK,UK
        bigint provider_id FK
        timestamptz requested_at
        bytea request_digest
        bigint venue_id FK,UK
    }
    poll_responses {
        bigint id PK,UK
        bigint attempt_id FK,UK
        bigint session_id FK,UK
        boolean is_ok FK
        timestamptz received_at
        bytea body_sha256
        text payload_ref
        text content_encoding
        bigint venue_id FK,UK
    }
    providers {
        bigint id PK
        text slug UK
        text display_name
        text domain
        timestamptz created_at
    }
    venues {
        bigint id PK,UK
        bigint provider_id FK,UK
        text slug UK
        text display_name
        text failure_domain
        text b1_reference
        timestamptz created_at
    }
    poll_attempts ||--o{ poll_attempt_results : "attempt_id"
    poll_attempts ||--o{ poll_attempt_results : "attempt_id, session_id"
    collection_sessions ||--o{ poll_attempts : "session_id"
    providers ||--o{ poll_attempts : "provider_id"
    venues ||--o{ poll_attempts : "venue_id"
    venues ||--o{ poll_attempts : "venue_id, provider_id"
    poll_attempt_results ||--o{ poll_responses : "attempt_id, session_id, is_ok"
    poll_attempts ||--o{ poll_responses : "attempt_id, venue_id"
    providers ||--o{ venues : "provider_id"
```

Views (read models, not tables): `session_capture_counts`, `venue_capture_counts`
