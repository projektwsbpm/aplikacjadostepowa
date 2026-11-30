# SQL Server data model

All tables are in `dbo`. Identity keys are `bigint` unless stated otherwise. Dates are UTC `datetime2(3)`. Foreign keys enforce relationships; deletes do not cascade.

| Table | Primary key | Main fields and relationships |
| --- | --- | --- |
| users | id | first_name, last_name, status (active/blocked/deleted), created_at, updated_at, deleted_at |
| user_credentials | user_id | FK users; one-to-one PIN verifier (Argon2id with its salt/parameters), changed_at |
| face_templates | id | user_id → users; model_identifier, embedding (varbinary), embedding_format, embedding_dimension, created_at |
| operators | id | login (unique), display_name, role_id → roles, is_active, timestamps |
| roles | id | name (unique), description, is_builtin, created_at |
| permissions | id (int) | code (unique), description |
| role_permissions | role_id + permission_id | many-to-many roles ↔ permissions |
| permission_conflicts | permission_id + conflicting_permission_id | two ordered FKs → permissions; reason; checked when saving custom roles |
| cameras | id | name, device_identifier (unique), capture_backend, is_enabled |
| access_attempts | id | started_at, finished_at, nullable user_id → users, method, decision, reason_code, settings_revision_id → settings_revisions |
| camera_observations | id | access_attempt_id → access_attempts, camera_id → cameras, candidate_user_id → users, observed_at, raw cosine match_score, face_count, result_code |
| system_events | id | created_at, event_type, severity, nullable FKs operator_id → operators, subject_user_id → users, access_attempt_id → access_attempts, camera_id → cameras; details_json |
| notifications | id | event_id → system_events, recipient_type, channel, status, created_at, sent_at |
| settings_revisions | id | created_at, operator_id → operators, complete immutable settings_json snapshot |
| system_settings | setting_key | value_json, value_type, revision_id → settings_revisions, updated_at, updated_by → operators |

`access_attempts.method`: face, face_pin, pin. `decision`: pending, granted, denied, retry, error. A face-to-PIN flow remains one attempt. Two observations of one person remain one attempt. No exits table is needed because the system only records entry attempts.

Unknown/failed identification has a NULL user_id. User removal erases credentials/templates and anonymizes the retained user row, so historical FKs remain valid. A successful face/PIN decision rechecks the user's current status inside the final transaction. Entry-history queries do not filter out failed or anonymous attempts.

Unique PIN assignment is enforced by comparing Argon2 verifiers while holding a transaction-owned SQL application lock. The same lock serializes changes/deletions and final admission decisions. Plain PINs and fast deterministic PIN digests are not stored. This deliberately favors clarity over throughput for a small student deployment.

`notifications.status=simulated` explicitly separates classroom delivery from actual sent messages. The audit log records the target category: service, administrator, client or security. It does not invent a real recipient address.

Camera failures/quality events may have a camera FK without an access-attempt FK. Configuration revisions and per-attempt raw observations make a decision explainable without keeping video recordings. Initialization is non-destructive; future schema changes need new migrations rather than editing the deployed schema in place.
