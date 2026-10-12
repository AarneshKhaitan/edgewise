"""Wave 4 MR-A: the explanation layer and the internal identity it needs.

Revision ID: 0017_explanation_layer
Revises: 0016_feed_health

Executes WAVE-04-ACCEPTANCE.md section 17 verbatim, statement by statement, in one transaction:
the edgewise_worker role, analysts with an explicit analyst_kind and the one seeded system analyst,
the price book, the retained request packets and response artifacts, the two-ledger budget with
its daily allowance, the evidence layer and its binding, jobs and their transition matrix,
attempts, results, reservations and settlements, explanations and their citations, and the
SECURITY DEFINER procedures that are the only writers of jobs, money and explanations.

A test reconciles SCRIPT against the record's text and applies the record to an empty database,
comparing catalogs (record section 15, item 11), so this file and the record cannot drift.

Replay (run-scoped) jobs fail closed: assert_capability refuses every job with a run_id until MR-C
adds run leases. Downgrade revokes but does not DROP edgewise_worker: roles are cluster-wide.
"""

from alembic import op

from app.models.sql_script import split_statements

revision = "0017_explanation_layer"
down_revision = "0016_feed_health"
branch_labels = None
depends_on = None

SCRIPT = r"""
DO $do$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'edgewise_worker') THEN
    CREATE ROLE edgewise_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
END $do$;
GRANT USAGE ON SCHEMA public TO edgewise_worker;

CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  RAISE EXCEPTION '% is append-only: % is not permitted', TG_TABLE_NAME, TG_OP
    USING ERRCODE = 'restrict_violation';
END $fn$;

CREATE TABLE analysts (
  id             bigserial PRIMARY KEY,
  analyst_kind   text NOT NULL CHECK (analyst_kind IN ('system','human')),
  system_key     text UNIQUE CHECK (system_key IS NULL OR btrim(system_key) <> ''),
  clerk_user_id  text UNIQUE CHECK (clerk_user_id IS NULL OR btrim(clerk_user_id) <> ''),
  state          text NOT NULL CHECK (state IN ('pending','active','suspended')),
  is_privileged  boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL,
  activated_at   timestamptz,
  CONSTRAINT analysts_kind_identity CHECK (
       (analyst_kind = 'system' AND clerk_user_id IS NULL AND system_key IS NOT NULL)
    OR (analyst_kind = 'human'  AND clerk_user_id IS NOT NULL AND system_key IS NULL)),
  CONSTRAINT analysts_active_iff_activated CHECK ((state = 'active') = (activated_at IS NOT NULL)),
  CONSTRAINT analysts_privileged_is_active_human
    CHECK (NOT is_privileged OR (state = 'active' AND analyst_kind = 'human'))
);
CREATE UNIQUE INDEX uq_one_system_analyst ON analysts (analyst_kind) WHERE analyst_kind = 'system';

CREATE FUNCTION analysts_identity_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'analyst % may not be deleted', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.id <> OLD.id OR NEW.analyst_kind <> OLD.analyst_kind
     OR NEW.system_key IS DISTINCT FROM OLD.system_key
     OR NEW.clerk_user_id IS DISTINCT FROM OLD.clerk_user_id
     OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'analyst % identity is immutable', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_analysts_identity BEFORE UPDATE OR DELETE ON analysts
  FOR EACH ROW EXECUTE FUNCTION analysts_identity_guard();

INSERT INTO analysts (analyst_kind, system_key, state, created_at, activated_at)
VALUES ('system', 'system', 'active', now(), now());

CREATE TABLE llm_prices (
  price_ref  text PRIMARY KEY CHECK (btrim(price_ref) <> ''),
  provider   text NOT NULL, model_id text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL CHECK (input_cents_per_mtok  >= 0),
  output_cents_per_mtok numeric(12,4) NOT NULL CHECK (output_cents_per_mtok >= 0),
  recorded_at timestamptz NOT NULL,
  source      text NOT NULL CHECK (btrim(source) <> ''),
  UNIQUE (price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)
);
CREATE TRIGGER trg_llm_prices_append_only BEFORE UPDATE OR DELETE ON llm_prices
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_request_packets (
  packet_sha256   bytea PRIMARY KEY CHECK (octet_length(packet_sha256) = 32),
  payload_ref     text GENERATED ALWAYS AS ('sha256:' || encode(packet_sha256,'hex')) STORED,
  canonical_bytes int   NOT NULL CHECK (canonical_bytes > 0),
  tokenizer_ref   text  NOT NULL CHECK (btrim(tokenizer_ref) <> ''),
  token_count     int   NOT NULL CHECK (token_count >= 0),
  prompt_ref      text  NOT NULL CHECK (btrim(prompt_ref) <> ''),
  schema_ref      text  NOT NULL CHECK (btrim(schema_ref) <> ''),
  model_ref       text  NOT NULL CHECK (btrim(model_ref)  <> ''),
  counted_at      timestamptz NOT NULL,
  UNIQUE (packet_sha256, tokenizer_ref, token_count),
  UNIQUE (packet_sha256, canonical_bytes),
  UNIQUE (payload_ref)
);
CREATE TRIGGER trg_request_packets_append_only BEFORE UPDATE OR DELETE
  ON explanation_request_packets FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE llm_response_artifacts (
  response_sha256 bytea PRIMARY KEY CHECK (octet_length(response_sha256) = 32),
  payload_ref     text GENERATED ALWAYS AS ('sha256:' || encode(response_sha256,'hex')) STORED,
  byte_length     int NOT NULL CHECK (byte_length >= 0),
  http_status     int CHECK (http_status BETWEEN 100 AND 599),
  received_at     timestamptz NOT NULL,
  UNIQUE (payload_ref)
);
CREATE TRIGGER trg_response_artifacts_append_only BEFORE UPDATE OR DELETE
  ON llm_response_artifacts FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE budget_ledger (
  budget_ref       text PRIMARY KEY CHECK (btrim(budget_ref) <> ''),
  scope            text NOT NULL CHECK (scope IN ('system','account')),
  account_id       bigint REFERENCES analysts(id) ON DELETE RESTRICT,
  cap_cents        numeric(12,4) NOT NULL CHECK (cap_cents >= 0),
  reserved_cents   numeric(12,4) NOT NULL DEFAULT 0 CHECK (reserved_cents >= 0),
  spent_cents      numeric(12,4) NOT NULL DEFAULT 0 CHECK (spent_cents >= 0),
  daily_calls_cap  int NOT NULL CHECK (daily_calls_cap >= 0),
  fault_state      text NOT NULL DEFAULT 'none' CHECK (fault_state IN
                     ('none','capped_underrecorded','reconciling')),
  updated_at       timestamptz NOT NULL,
  UNIQUE (budget_ref, scope),
  CONSTRAINT budget_ledger_scope_owner CHECK ((scope = 'account') = (account_id IS NOT NULL)),
  CONSTRAINT budget_ledger_within_cap CHECK (reserved_cents + spent_cents <= cap_cents)
);
CREATE UNIQUE INDEX uq_system_budget  ON budget_ledger (scope)      WHERE scope = 'system';
CREATE UNIQUE INDEX uq_account_budget ON budget_ledger (account_id) WHERE scope = 'account';

CREATE TABLE budget_daily_usage (
  budget_ref text NOT NULL REFERENCES budget_ledger(budget_ref) ON DELETE RESTRICT,
  utc_date   date NOT NULL,
  calls_cap  int NOT NULL CHECK (calls_cap >= 0),
  calls_used int NOT NULL DEFAULT 0 CHECK (calls_used >= 0),
  created_at timestamptz NOT NULL,
  PRIMARY KEY (budget_ref, utc_date),
  CONSTRAINT budget_daily_usage_within_cap CHECK (calls_used <= calls_cap)
);

CREATE TABLE evidence_items (
  id                bigserial PRIMARY KEY,
  source_id         text NOT NULL,
  source_ref        text NOT NULL,
  published_at      timestamptz,
  first_observed_at timestamptz NOT NULL,
  available_at timestamptz GENERATED ALWAYS AS
    (greatest(coalesce(published_at, first_observed_at), first_observed_at)) STORED,
  title             text,
  body_sha256       bytea NOT NULL CHECK (octet_length(body_sha256) = 32),
  payload_ref       text NOT NULL CHECK (payload_ref ~ '^sha256:[0-9a-f]{64}$'),
  UNIQUE (source_id, source_ref),
  UNIQUE (id, available_at),
  CHECK (payload_ref = 'sha256:' || encode(body_sha256, 'hex'))
);
CREATE TRIGGER trg_evidence_items_append_only BEFORE UPDATE OR DELETE ON evidence_items
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE evidence_snapshots (
  id         bigserial PRIMARY KEY,
  cutoff_at  timestamptz NOT NULL,
  built_at   timestamptz NOT NULL,
  bound_at   timestamptz,
  is_bound   boolean GENERATED ALWAYS AS (bound_at IS NOT NULL) STORED,
  item_count int NOT NULL DEFAULT 0 CHECK (item_count >= 0),
  query_ref  text NOT NULL,
  UNIQUE (id, cutoff_at),
  UNIQUE (id, is_bound)
);

CREATE TABLE evidence_snapshot_items (
  snapshot_id      bigint NOT NULL,
  evidence_item_id bigint NOT NULL,
  cutoff_at        timestamptz NOT NULL,
  available_at     timestamptz NOT NULL,
  PRIMARY KEY (snapshot_id, evidence_item_id),
  FOREIGN KEY (snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_item_id, available_at)
    REFERENCES evidence_items (id, available_at) ON DELETE RESTRICT,
  CONSTRAINT evidence_snapshot_items_within_cutoff CHECK (available_at <= cutoff_at)
);

-- A bound snapshot is frozen. The compared columns are the PLAIN ones: is_bound is generated,
-- so NEW.is_bound is NULL in a BEFORE trigger and a whole-row comparison would always differ.
-- A no-op UPDATE of a bound snapshot is allowed, which is what bind_job_evidence's
-- coalesce(bound_at, now()) performs when a second job binds an already frozen snapshot.
CREATE FUNCTION evidence_snapshot_frozen() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'evidence snapshot % may not be deleted', OLD.id
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.bound_at IS NOT NULL
     AND (NEW.id, NEW.cutoff_at, NEW.built_at, NEW.bound_at, NEW.item_count, NEW.query_ref)
         IS DISTINCT FROM
         (OLD.id, OLD.cutoff_at, OLD.built_at, OLD.bound_at, OLD.item_count, OLD.query_ref) THEN
    RAISE EXCEPTION 'evidence snapshot % is bound and immutable', OLD.id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_evidence_snapshot_frozen BEFORE UPDATE OR DELETE ON evidence_snapshots
  FOR EACH ROW EXECUTE FUNCTION evidence_snapshot_frozen();

-- The item set freezes once bound, checked under the snapshot's lock. SECURITY DEFINER because
-- FOR SHARE needs UPDATE privilege on evidence_snapshots, which the worker does not hold.
CREATE FUNCTION evidence_items_of_unbound_snapshot() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE sid bigint; b timestamptz;
BEGIN
  IF TG_OP = 'DELETE' THEN sid := OLD.snapshot_id; ELSE sid := NEW.snapshot_id; END IF;
  SELECT bound_at INTO b FROM evidence_snapshots WHERE id = sid FOR SHARE;
  IF b IS NOT NULL THEN
    RAISE EXCEPTION 'evidence snapshot % is bound: its items are frozen', sid
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.snapshot_id <> NEW.snapshot_id THEN
      SELECT bound_at INTO b FROM evidence_snapshots WHERE id = OLD.snapshot_id FOR SHARE;
      IF b IS NOT NULL THEN
        RAISE EXCEPTION 'evidence snapshot % is bound: its items are frozen', OLD.snapshot_id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_evidence_items_unbound BEFORE INSERT OR UPDATE OR DELETE
  ON evidence_snapshot_items FOR EACH ROW EXECUTE FUNCTION evidence_items_of_unbound_snapshot();

CREATE FUNCTION reconcile_item_count() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE sid bigint; declared int; n int;
BEGIN
  IF TG_TABLE_NAME = 'evidence_snapshots' THEN
    IF TG_OP = 'DELETE' THEN sid := OLD.id; ELSE sid := NEW.id; END IF;
  ELSE
    IF TG_OP = 'DELETE' THEN sid := OLD.snapshot_id; ELSE sid := NEW.snapshot_id; END IF;
  END IF;
  SELECT item_count INTO declared FROM evidence_snapshots WHERE id = sid;
  IF declared IS NULL THEN RETURN NULL; END IF;
  SELECT count(*) INTO n FROM evidence_snapshot_items WHERE snapshot_id = sid;
  IF n <> declared THEN
    RAISE EXCEPTION 'snapshot % declares % items but % rows exist', sid, declared, n
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER trg_item_count_snapshot
  AFTER INSERT OR UPDATE ON evidence_snapshots
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_item_count();
CREATE CONSTRAINT TRIGGER trg_item_count_items
  AFTER INSERT OR UPDATE OR DELETE ON evidence_snapshot_items
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_item_count();

CREATE TABLE explanation_job_transitions (
  from_state text NOT NULL, to_state text NOT NULL,
  PRIMARY KEY (from_state, to_state)
);
INSERT INTO explanation_job_transitions VALUES
  ('queued','running'), ('queued','deferred'),
  ('running','done'), ('running','failed'), ('running','deferred'),
  ('running','queued');
CREATE TRIGGER trg_matrix_frozen BEFORE INSERT OR UPDATE OR DELETE
  ON explanation_job_transitions FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_jobs (
  id               bigserial PRIMARY KEY,
  episode_id       bigint NOT NULL,
  episode_revision int    NOT NULL,
  requested_by     bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  run_id           bigint,
  run_cutoff_at    timestamptz,
  epoch            bigint,
  is_live          boolean GENERATED ALWAYS AS (run_id IS NULL) STORED,
  state            text NOT NULL CHECK (state IN ('queued','running','done','failed','deferred')),
  is_done          boolean GENERATED ALWAYS AS (state = 'done') STORED,
  is_terminal      boolean GENERATED ALWAYS AS
                     (state IN ('done','failed','deferred')) STORED,
  retry_count      int NOT NULL DEFAULT 0
                     CONSTRAINT explanation_jobs_retry_bound
                     CHECK (retry_count >= 0 AND retry_count <= 3),
  defer_reason     text,
  cutoff_at        timestamptz NOT NULL,
  system_budget_ref  text NOT NULL,
  account_budget_ref text NOT NULL,
  system_scope     text GENERATED ALWAYS AS ('system'::text)  STORED,
  account_scope    text GENERATED ALWAYS AS ('account'::text) STORED,
  prompt_ref       text NOT NULL CHECK (btrim(prompt_ref) <> ''),
  model_ref        text NOT NULL CHECK (btrim(model_ref)  <> ''),
  schema_ref       text NOT NULL CHECK (btrim(schema_ref) <> ''),
  created_at       timestamptz NOT NULL,
  settled_at       timestamptz,
  UNIQUE (id, is_done),
  UNIQUE (id, cutoff_at),
  UNIQUE (id, run_id),
  FOREIGN KEY (episode_id, episode_revision)
    REFERENCES episode_revisions (episode_id, revision) ON DELETE RESTRICT,
  FOREIGN KEY (system_budget_ref,  system_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  FOREIGN KEY (account_budget_ref, account_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  CONSTRAINT explanation_jobs_deferred_has_reason
    CHECK ((state = 'deferred') = (defer_reason IS NOT NULL)),
  CONSTRAINT explanation_jobs_defer_reason_listed CHECK (defer_reason IS NULL OR defer_reason IN
         ('budget_exhausted','daily_call_limit','concurrency_limit','provider_unavailable')),
  CONSTRAINT explanation_jobs_settled_iff_terminal
    CHECK ((state IN ('done','failed','deferred')) = (settled_at IS NOT NULL)),
  CONSTRAINT explanation_jobs_run_cutoff_iff_run CHECK ((run_id IS NULL) = (run_cutoff_at IS NULL)),
  CONSTRAINT explanation_jobs_epoch_iff_run CHECK ((run_id IS NULL) = (epoch IS NULL)),
  CONSTRAINT explanation_jobs_within_run_cutoff
    CHECK (run_cutoff_at IS NULL OR cutoff_at <= run_cutoff_at)
);
CREATE UNIQUE INDEX uq_live_explanation_job
  ON explanation_jobs (episode_id, episode_revision) WHERE run_id IS NULL;
CREATE UNIQUE INDEX uq_run_explanation_job
  ON explanation_jobs (episode_id, episode_revision, run_id) WHERE run_id IS NOT NULL;

CREATE TABLE explanation_job_evidence (
  job_id               bigint PRIMARY KEY REFERENCES explanation_jobs(id) ON DELETE RESTRICT,
  evidence_snapshot_id bigint NOT NULL,
  cutoff_at            timestamptz NOT NULL,
  bound_at             timestamptz NOT NULL,
  packet_sha256        bytea NOT NULL
                         REFERENCES explanation_request_packets(packet_sha256) ON DELETE RESTRICT,
  is_bound             boolean NOT NULL DEFAULT true CHECK (is_bound),
  UNIQUE (job_id, evidence_snapshot_id),
  UNIQUE (job_id, packet_sha256),
  FOREIGN KEY (evidence_snapshot_id, is_bound)
    REFERENCES evidence_snapshots (id, is_bound) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, cutoff_at)
    REFERENCES explanation_jobs (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT
);
CREATE TRIGGER trg_job_evidence_append_only BEFORE UPDATE OR DELETE ON explanation_job_evidence
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_attempts (
  job_id        bigint NOT NULL REFERENCES explanation_jobs(id) ON DELETE RESTRICT,
  attempt_no    int    NOT NULL CHECK (attempt_no >= 1),
  stage         text   NOT NULL,
  started_at    timestamptz NOT NULL,
  provider      text NOT NULL, model_id text NOT NULL, deployment_id text,
  schema_ref    text NOT NULL, prompt_ref text NOT NULL,
  request_sha256 bytea NOT NULL CHECK (octet_length(request_sha256) = 32),
  price_ref     text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL,
  output_cents_per_mtok numeric(12,4) NOT NULL,
  packet_sha256 bytea NOT NULL,
  tokenizer_ref text  NOT NULL,
  input_tokens_counted int NOT NULL CHECK (input_tokens_counted >= 0),
  input_margin_tokens  int NOT NULL CHECK (input_margin_tokens >= 0),
  max_tokens    int NOT NULL CHECK (max_tokens > 0),
  reserved_cents numeric(12,4) NOT NULL CHECK (reserved_cents > 0),
  PRIMARY KEY (job_id, attempt_no),
  UNIQUE (job_id, attempt_no, reserved_cents),
  UNIQUE (job_id, attempt_no, price_ref),
  UNIQUE (job_id, attempt_no, input_cents_per_mtok, output_cents_per_mtok),
  UNIQUE (job_id, attempt_no, max_tokens),
  UNIQUE (job_id, attempt_no, max_tokens, reserved_cents),
  FOREIGN KEY (price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)
    REFERENCES llm_prices (price_ref, provider, model_id,
                           input_cents_per_mtok, output_cents_per_mtok) ON DELETE RESTRICT,
  FOREIGN KEY (packet_sha256, tokenizer_ref, input_tokens_counted)
    REFERENCES explanation_request_packets (packet_sha256, tokenizer_ref, token_count)
      ON DELETE RESTRICT,
  FOREIGN KEY (job_id, packet_sha256)
    REFERENCES explanation_job_evidence (job_id, packet_sha256) ON DELETE RESTRICT,
  CONSTRAINT explanation_attempts_reservation_is_the_bound CHECK (reserved_cents = round(
      ((input_tokens_counted + input_margin_tokens) * input_cents_per_mtok
     +  max_tokens                                  * output_cents_per_mtok) / 1000000, 4))
);
CREATE TRIGGER trg_attempts_append_only BEFORE UPDATE OR DELETE ON explanation_attempts
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_attempt_results (
  job_id       bigint NOT NULL,
  attempt_no   int    NOT NULL,
  finished_at  timestamptz NOT NULL,
  latency_ms   int CHECK (latency_ms >= 0),
  outcome      text NOT NULL CHECK (outcome IN
                 ('ok','invalid_output','schema_violation','citation_invalid',
                  'provider_error','timeout','budget_exhausted','over_bound')),
  response_sha256 bytea REFERENCES llm_response_artifacts(response_sha256) ON DELETE RESTRICT,
  is_ok        boolean GENERATED ALWAYS AS (outcome = 'ok') STORED,
  stop_reason  text,
  input_tokens     int CHECK (input_tokens     >= 0),
  output_tokens    int CHECK (output_tokens    >= 0),
  reasoning_tokens int CHECK (reasoning_tokens >= 0),
  price_ref    text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL,
  output_cents_per_mtok numeric(12,4) NOT NULL,
  max_tokens   int NOT NULL,
  reserved_cents numeric(12,4) NOT NULL,
  provider_reported_cents numeric(12,4) CHECK (provider_reported_cents >= 0),
  exceeds_bound boolean GENERATED ALWAYS AS
    (coalesce(provider_reported_cents > reserved_cents, false)) STORED,
  PRIMARY KEY (job_id, attempt_no),
  UNIQUE (job_id, attempt_no, is_ok),
  UNIQUE (job_id, attempt_no, provider_reported_cents),
  FOREIGN KEY (job_id, attempt_no)
    REFERENCES explanation_attempts (job_id, attempt_no) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, price_ref)
    REFERENCES explanation_attempts (job_id, attempt_no, price_ref) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, input_cents_per_mtok, output_cents_per_mtok)
    REFERENCES explanation_attempts (job_id, attempt_no,
                                     input_cents_per_mtok, output_cents_per_mtok) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, max_tokens, reserved_cents)
    REFERENCES explanation_attempts (job_id, attempt_no, max_tokens, reserved_cents)
      ON DELETE RESTRICT,
  CONSTRAINT attempt_results_usage_paired CHECK ((input_tokens IS NULL) = (output_tokens IS NULL)),
  CONSTRAINT attempt_results_cost_iff_usage
    CHECK ((input_tokens IS NULL) = (provider_reported_cents IS NULL)),
  CONSTRAINT attempt_results_reasoning_subset CHECK (reasoning_tokens IS NULL
         OR output_tokens IS NULL OR reasoning_tokens <= output_tokens),
  CONSTRAINT attempt_results_over_bound_label CHECK (exceeds_bound = (outcome = 'over_bound')),
  CONSTRAINT attempt_results_cost_derived
    CHECK (provider_reported_cents IS NULL OR provider_reported_cents = round(
                (input_tokens  * input_cents_per_mtok
               + output_tokens * output_cents_per_mtok) / 1000000, 4)),
  CONSTRAINT attempt_results_ok_has_usage
    CHECK (outcome <> 'ok' OR (input_tokens IS NOT NULL AND output_tokens IS NOT NULL
                               AND provider_reported_cents IS NOT NULL)),
  CONSTRAINT attempt_results_body_retained CHECK (outcome NOT IN
         ('ok','invalid_output','schema_violation','citation_invalid','over_bound')
         OR response_sha256 IS NOT NULL),
  CONSTRAINT attempt_results_usage_has_body
    CHECK (input_tokens IS NULL OR response_sha256 IS NOT NULL),
  CONSTRAINT attempt_results_timeout_has_no_body
    CHECK (outcome <> 'timeout' OR response_sha256 IS NULL)
);
CREATE TRIGGER trg_attempt_results_append_only BEFORE UPDATE OR DELETE
  ON explanation_attempt_results FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE budget_reservations (
  id         bigserial PRIMARY KEY,
  job_id     bigint NOT NULL,
  attempt_no int    NOT NULL,
  system_budget_ref  text NOT NULL,
  account_budget_ref text NOT NULL,
  system_scope  text GENERATED ALWAYS AS ('system'::text)  STORED,
  account_scope text GENERATED ALWAYS AS ('account'::text) STORED,
  amount_cents numeric(12,4) NOT NULL CHECK (amount_cents > 0),
  reserved_at  timestamptz NOT NULL,
  expires_at   timestamptz NOT NULL,
  UNIQUE (job_id, attempt_no),
  UNIQUE (id, amount_cents),
  FOREIGN KEY (job_id, attempt_no, amount_cents)
    REFERENCES explanation_attempts (job_id, attempt_no, reserved_cents) ON DELETE RESTRICT,
  FOREIGN KEY (system_budget_ref,  system_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  FOREIGN KEY (account_budget_ref, account_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  CHECK (expires_at > reserved_at)
);
CREATE TRIGGER trg_reservations_append_only BEFORE UPDATE OR DELETE ON budget_reservations
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE FUNCTION no_reservation_under_fault() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE bad text;
BEGIN
  PERFORM 1 FROM budget_ledger
   WHERE budget_ref IN (NEW.system_budget_ref, NEW.account_budget_ref)
   ORDER BY budget_ref FOR SHARE;
  SELECT budget_ref || '=' || fault_state INTO bad FROM budget_ledger
   WHERE budget_ref IN (NEW.system_budget_ref, NEW.account_budget_ref)
     AND fault_state <> 'none' ORDER BY budget_ref LIMIT 1;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'budget ledger % has an unreconciled fault: no reservation may be made', bad
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_no_reservation_under_fault BEFORE INSERT ON budget_reservations
  FOR EACH ROW EXECUTE FUNCTION no_reservation_under_fault();

CREATE TABLE budget_reservation_settlements (
  reservation_id bigint PRIMARY KEY,
  amount_cents   numeric(12,4) NOT NULL,
  job_id         bigint NOT NULL,
  attempt_no     int    NOT NULL,
  disposition    text NOT NULL CHECK (disposition IN ('settled','reclaimed','capped')),
  provider_reported_cents numeric(12,4) CHECK (provider_reported_cents >= 0),
  ledger_charge_cents     numeric(12,4) NOT NULL CHECK (ledger_charge_cents >= 0),
  note       text,
  settled_at timestamptz NOT NULL,
  FOREIGN KEY (reservation_id, amount_cents)
    REFERENCES budget_reservations (id, amount_cents) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, provider_reported_cents)
    REFERENCES explanation_attempt_results (job_id, attempt_no, provider_reported_cents)
      ON DELETE RESTRICT,
  CONSTRAINT settlements_charge_within_reservation CHECK (ledger_charge_cents <= amount_cents),
  CONSTRAINT settlements_disposition_rule CHECK (CASE disposition
           WHEN 'settled'   THEN provider_reported_cents IS NOT NULL
                             AND ledger_charge_cents = provider_reported_cents
           WHEN 'reclaimed' THEN provider_reported_cents IS NULL
                             AND ledger_charge_cents = amount_cents
           WHEN 'capped'    THEN provider_reported_cents > amount_cents
                             AND ledger_charge_cents = amount_cents
                             AND note IS NOT NULL
         END)
);
CREATE TRIGGER trg_settlements_append_only BEFORE UPDATE OR DELETE
  ON budget_reservation_settlements FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanations (
  job_id               bigint PRIMARY KEY,
  is_done              boolean NOT NULL CHECK (is_done),
  attempt_no           int    NOT NULL,
  is_ok                boolean NOT NULL CHECK (is_ok),
  classification       text NOT NULL CHECK (classification IN
                         ('information_driven','liquidity_driven','stale_pricing','unresolved')),
  confidence           numeric(5,4) CHECK (confidence IS NULL
                                           OR (confidence >= 0 AND confidence <= 1)),
  narrative            text NOT NULL CHECK (btrim(narrative) <> ''),
  evidence_snapshot_id bigint NOT NULL,
  citation_count       int NOT NULL CHECK (citation_count >= 0),
  committed_at         timestamptz NOT NULL,
  FOREIGN KEY (job_id, is_done) REFERENCES explanation_jobs (id, is_done) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, is_ok)
    REFERENCES explanation_attempt_results (job_id, attempt_no, is_ok) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, evidence_snapshot_id)
    REFERENCES explanation_job_evidence (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  UNIQUE (job_id, evidence_snapshot_id),
  CONSTRAINT explanations_unresolved_has_no_confidence
    CHECK ((classification = 'unresolved') = (confidence IS NULL)),
  CONSTRAINT explanations_supported_cites_evidence
    CHECK ((classification = 'unresolved') OR citation_count >= 1)
);
CREATE TRIGGER trg_explanations_append_only BEFORE UPDATE OR DELETE ON explanations
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_evidence (
  job_id               bigint NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  evidence_item_id     bigint NOT NULL,
  available_at         timestamptz NOT NULL,
  cutoff_at            timestamptz NOT NULL,
  cited_ordinal        int NOT NULL CHECK (cited_ordinal >= 1),
  quoted_span          text,
  PRIMARY KEY (job_id, evidence_item_id),
  UNIQUE (job_id, cited_ordinal),
  FOREIGN KEY (job_id, evidence_snapshot_id)
    REFERENCES explanations (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, evidence_item_id)
    REFERENCES evidence_snapshot_items (snapshot_id, evidence_item_id) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_item_id, available_at)
    REFERENCES evidence_items (id, available_at) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, cutoff_at)
    REFERENCES explanation_jobs (id, cutoff_at) ON DELETE RESTRICT,
  CONSTRAINT explanation_evidence_within_cutoff CHECK (available_at <= cutoff_at)
);
CREATE TRIGGER trg_explanation_evidence_append_only BEFORE UPDATE OR DELETE
  ON explanation_evidence FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE FUNCTION reconcile_citations() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE jid bigint; declared int; n int; lo int; hi int;
BEGIN
  IF TG_OP = 'DELETE' THEN jid := OLD.job_id; ELSE jid := NEW.job_id; END IF;
  SELECT citation_count INTO declared FROM explanations WHERE job_id = jid;
  IF declared IS NULL THEN
    RAISE EXCEPTION 'citations exist for job % with no committed explanation', jid
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  SELECT count(*), coalesce(min(cited_ordinal),0), coalesce(max(cited_ordinal),0)
    INTO n, lo, hi FROM explanation_evidence WHERE job_id = jid;
  IF n <> declared THEN
    RAISE EXCEPTION 'explanation % declares % citations but % rows exist', jid, declared, n
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  -- CONTIGUITY. `cited_ordinal >= 1` with uniqueness permits {1, 3} at a count of 2, so the
  -- ordinals must be exactly 1..n, not merely distinct positive numbers.
  IF n > 0 AND (lo <> 1 OR hi <> n) THEN
    RAISE EXCEPTION 'explanation % citation ordinals are not 1..% (min %, max %)', jid, n, lo, hi
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER trg_reconcile_on_explanation AFTER INSERT ON explanations
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_citations();
CREATE CONSTRAINT TRIGGER trg_reconcile_on_citation
  AFTER INSERT OR UPDATE OR DELETE ON explanation_evidence
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_citations();

CREATE FUNCTION explanation_job_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE has_ok boolean; is_retry boolean;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'queued' OR NEW.retry_count <> 0 THEN
      RAISE EXCEPTION 'a job is created queued with retry_count 0 (got %, %)',
        NEW.state, NEW.retry_count USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_terminal THEN
      RAISE EXCEPTION 'terminal job % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_terminal THEN
    RAISE EXCEPTION 'job % is terminal (%) and may not be updated', OLD.id, OLD.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  is_retry := (OLD.state = 'running' AND NEW.state = 'queued');
  -- retry_count changes ONLY on running -> queued, and ONLY by exactly one: a worker must not
  -- reset it on running -> failed, or the bound would never bite.
  IF NEW.retry_count <> OLD.retry_count THEN
    IF NOT is_retry THEN
      RAISE EXCEPTION 'retry_count may change only on running -> queued (attempted % -> %)',
        OLD.state, NEW.state USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.retry_count <> OLD.retry_count + 1 THEN
      RAISE EXCEPTION 'retry_count must increase by exactly one'
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
  ELSIF is_retry THEN
    RAISE EXCEPTION 'a retry must increment retry_count'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state THEN
    IF NOT EXISTS (SELECT 1 FROM explanation_job_transitions
                    WHERE from_state = OLD.state AND to_state = NEW.state) THEN
      RAISE EXCEPTION 'illegal job transition % -> %', OLD.state, NEW.state
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.state = 'done' THEN
      SELECT EXISTS (SELECT 1 FROM explanation_attempt_results
                      WHERE job_id = NEW.id AND is_ok) INTO has_ok;
      IF NOT has_ok THEN
        RAISE EXCEPTION 'job % cannot be done without an ok attempt result', NEW.id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_explanation_job_lifecycle BEFORE INSERT OR UPDATE OR DELETE
  ON explanation_jobs FOR EACH ROW EXECUTE FUNCTION explanation_job_lifecycle();

CREATE FUNCTION done_job_has_explanation() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF NEW.state = 'done'
     AND NOT EXISTS (SELECT 1 FROM explanations WHERE job_id = NEW.id) THEN
    RAISE EXCEPTION 'job % is done with no committed explanation', NEW.id
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER trg_done_has_explanation AFTER UPDATE ON explanation_jobs
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION done_job_has_explanation();

-- Every one is SECURITY DEFINER, owned by the migration role (the owner of the tables), with
-- search_path pinned to pg_catalog, public and EXECUTE revoked from PUBLIC before the grant.
-- MR-A lock order: explanation_jobs -> evidence_snapshots -> budget_reservations
--   -> budget_ledger (system, then account) -> budget_daily_usage.

-- Fail closed for replay work: run leases arrive with MR-C, so no capability can be proved yet
-- and every run-scoped job is refused. A live job is not run-fenced and needs no capability.
-- The capability is never formatted into a message.
CREATE FUNCTION assert_capability(p_job bigint, p_capability text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r bigint; present boolean;
BEGIN
  SELECT run_id, true INTO r, present FROM explanation_jobs WHERE id = p_job;
  IF present IS NULL THEN
    RAISE EXCEPTION 'no such job %', p_job USING ERRCODE = 'no_data_found';
  END IF;
  IF r IS NOT NULL THEN
    RAISE EXCEPTION 'job % is run-scoped: replay work is refused until run leases exist', p_job
      USING ERRCODE = 'insufficient_privilege';
  END IF;
END $fn$;

CREATE FUNCTION create_live_explanation_job(
  p_episode bigint, p_revision int, p_cutoff timestamptz,
  p_system_budget text, p_account_budget text,
  p_prompt_ref text, p_model_ref text, p_schema_ref text
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE actor bigint; owner_of bigint; jid bigint;
BEGIN
  SELECT id INTO actor FROM analysts WHERE analyst_kind = 'system';
  IF actor IS NULL THEN RAISE EXCEPTION 'no system analyst'; END IF;
  SELECT account_id INTO owner_of FROM budget_ledger
   WHERE budget_ref = p_account_budget AND scope = 'account';
  IF owner_of IS DISTINCT FROM actor THEN
    RAISE EXCEPTION 'account ledger % does not belong to the requesting analyst', p_account_budget
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO explanation_jobs (episode_id, episode_revision, requested_by, state, cutoff_at,
    system_budget_ref, account_budget_ref, prompt_ref, model_ref, schema_ref, created_at)
  VALUES (p_episode, p_revision, actor, 'queued', p_cutoff, p_system_budget, p_account_budget,
    p_prompt_ref, p_model_ref, p_schema_ref, now())
  ON CONFLICT (episode_id, episode_revision) WHERE run_id IS NULL DO NOTHING
  RETURNING id INTO jid;
  IF jid IS NULL THEN
    SELECT id INTO jid FROM explanation_jobs
     WHERE episode_id = p_episode AND episode_revision = p_revision AND run_id IS NULL;
  END IF;
  RETURN jid;
END $fn$;

CREATE FUNCTION bind_job_evidence(p_job bigint, p_snapshot bigint, p_packet bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE snap_cutoff timestamptz; j record; pk record;
BEGIN
  PERFORM assert_capability(p_job, NULL);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF j IS NULL THEN RAISE EXCEPTION 'no such job %', p_job; END IF;
  IF j.state <> 'queued' THEN
    RAISE EXCEPTION 'job % is %, not queued: evidence binds before inference', p_job, j.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_job_evidence WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % is already bound', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_attempts WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % already has an attempt: nothing binds after inference', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO pk FROM explanation_request_packets WHERE packet_sha256 = p_packet;
  IF pk IS NULL THEN RAISE EXCEPTION 'packet is not registered' USING ERRCODE = 'foreign_key_violation'; END IF;
  IF (pk.prompt_ref, pk.schema_ref, pk.model_ref) IS DISTINCT FROM (j.prompt_ref, j.schema_ref, j.model_ref) THEN
    RAISE EXCEPTION 'packet references differ from job % references', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT cutoff_at INTO snap_cutoff
    FROM evidence_snapshots WHERE id = p_snapshot FOR UPDATE;
  IF snap_cutoff IS NULL THEN RAISE EXCEPTION 'no such snapshot %', p_snapshot; END IF;
  IF j.cutoff_at <> snap_cutoff THEN
    RAISE EXCEPTION 'snapshot cutoff % <> job cutoff %', snap_cutoff, j.cutoff_at
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  UPDATE evidence_snapshots SET bound_at = coalesce(bound_at, now()) WHERE id = p_snapshot;
  INSERT INTO explanation_job_evidence
    (job_id, evidence_snapshot_id, cutoff_at, bound_at, packet_sha256)
  VALUES (p_job, p_snapshot, j.cutoff_at, now(), p_packet);
END $fn$;

CREATE FUNCTION transition_explanation_job(p_job bigint, p_capability text, p_to text,
                                           p_defer_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  PERFORM 1 FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF p_to = 'done' THEN
    RAISE EXCEPTION 'done is reached only through commit_explanation'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  ELSIF p_to = 'queued' THEN
    UPDATE explanation_jobs SET state = 'queued', retry_count = retry_count + 1 WHERE id = p_job;
  ELSIF p_to IN ('failed', 'deferred') THEN
    UPDATE explanation_jobs SET state = p_to, defer_reason = p_defer_reason, settled_at = now()
     WHERE id = p_job;
  ELSE
    UPDATE explanation_jobs SET state = p_to WHERE id = p_job;
  END IF;
END $fn$;

-- create-then-lock: the day row is created under the ledger's row lock, then incremented
CREATE FUNCTION reserve_on_ledger(p_ref text, p_amount numeric, p_day date)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  UPDATE budget_ledger SET reserved_cents = reserved_cents + p_amount, updated_at = now()
   WHERE budget_ref = p_ref;
  IF NOT FOUND THEN RAISE EXCEPTION 'no budget ledger %', p_ref USING ERRCODE = 'no_data_found'; END IF;
  INSERT INTO budget_daily_usage (budget_ref, utc_date, calls_cap, created_at)
    SELECT budget_ref, p_day, daily_calls_cap, now() FROM budget_ledger WHERE budget_ref = p_ref
  ON CONFLICT (budget_ref, utc_date) DO NOTHING;
  UPDATE budget_daily_usage SET calls_used = calls_used + 1
   WHERE budget_ref = p_ref AND utc_date = p_day;
END $fn$;

CREATE FUNCTION begin_attempt(p_job bigint, p_capability text, p_stage text,
                              p_deployment_id text, p_request_sha256 bytea, p_price_ref text,
                              p_max_tokens int, p_input_margin int, p_ttl interval)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE j record; b record; pk record; pr record; n int; amount numeric(12,4);
        today date := (now() AT TIME ZONE 'UTC')::date;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF j.state <> 'running' THEN
    RAISE EXCEPTION 'job % is %, not running: no attempt may begin', p_job, j.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO b FROM explanation_job_evidence WHERE job_id = p_job;
  IF b IS NULL THEN
    RAISE EXCEPTION 'job % has no bound evidence: nothing is sent before binding', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO pk FROM explanation_request_packets WHERE packet_sha256 = b.packet_sha256;
  SELECT * INTO pr FROM llm_prices WHERE price_ref = p_price_ref;
  IF pr IS NULL THEN RAISE EXCEPTION 'no price %', p_price_ref USING ERRCODE = 'foreign_key_violation'; END IF;
  SELECT coalesce(max(attempt_no), 0) + 1 INTO n FROM explanation_attempts WHERE job_id = p_job;
  amount := round(((pk.token_count + p_input_margin) * pr.input_cents_per_mtok
                   + p_max_tokens * pr.output_cents_per_mtok) / 1000000, 4);
  INSERT INTO explanation_attempts (job_id, attempt_no, stage, started_at, provider, model_id,
    deployment_id, schema_ref, prompt_ref, request_sha256, price_ref, input_cents_per_mtok,
    output_cents_per_mtok, packet_sha256, tokenizer_ref, input_tokens_counted,
    input_margin_tokens, max_tokens, reserved_cents)
  VALUES (p_job, n, p_stage, now(), pr.provider, pr.model_id, p_deployment_id, j.schema_ref,
    j.prompt_ref, p_request_sha256, pr.price_ref, pr.input_cents_per_mtok,
    pr.output_cents_per_mtok, pk.packet_sha256, pk.tokenizer_ref, pk.token_count,
    p_input_margin, p_max_tokens, amount);
  PERFORM reserve_on_ledger(j.system_budget_ref, amount, today);    -- system first
  PERFORM reserve_on_ledger(j.account_budget_ref, amount, today);   -- then account
  INSERT INTO budget_reservations (job_id, attempt_no, system_budget_ref, account_budget_ref,
    amount_cents, reserved_at, expires_at)
  VALUES (p_job, n, j.system_budget_ref, j.account_budget_ref, amount, now(), now() + p_ttl);
  RETURN n;
END $fn$;

CREATE FUNCTION settle_attempt(p_job bigint, p_attempt int, p_capability text,
                               p_outcome text, p_response_sha256 bytea, p_latency_ms int,
                               p_stop_reason text, p_in int, p_out int, p_reason int)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r record; a record; disp text; charge numeric(12,4); nte text; cost numeric(12,4);
        outc text := p_outcome;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  PERFORM 1 FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  SELECT * INTO r FROM budget_reservations
    WHERE job_id = p_job AND attempt_no = p_attempt FOR UPDATE;
  IF r IS NULL THEN
    RAISE EXCEPTION 'no reservation for %/%', p_job, p_attempt USING ERRCODE = 'no_data_found';
  END IF;
  PERFORM 1 FROM budget_ledger WHERE budget_ref = r.system_budget_ref  FOR UPDATE;
  PERFORM 1 FROM budget_ledger WHERE budget_ref = r.account_budget_ref FOR UPDATE;
  SELECT * INTO a FROM explanation_attempts WHERE job_id = p_job AND attempt_no = p_attempt;
  IF p_in IS NOT NULL AND p_out IS NOT NULL THEN
    cost := round((p_in * a.input_cents_per_mtok + p_out * a.output_cents_per_mtok) / 1000000, 4);
  END IF;
  -- the classification follows the figures, so a paid over-run is recorded, never refused
  IF cost IS NOT NULL AND cost > a.reserved_cents THEN outc := 'over_bound'; END IF;
  INSERT INTO explanation_attempt_results (job_id, attempt_no, finished_at, latency_ms, outcome,
    response_sha256, stop_reason, input_tokens, output_tokens, reasoning_tokens, price_ref,
    input_cents_per_mtok, output_cents_per_mtok, max_tokens, reserved_cents,
    provider_reported_cents)
  VALUES (p_job, p_attempt, now(), p_latency_ms, outc, p_response_sha256, p_stop_reason, p_in,
    p_out, p_reason, a.price_ref, a.input_cents_per_mtok, a.output_cents_per_mtok, a.max_tokens,
    a.reserved_cents, cost);
  IF    cost IS NULL           THEN disp := 'reclaimed'; charge := r.amount_cents;
  ELSIF cost > r.amount_cents  THEN disp := 'capped';    charge := r.amount_cents;
        nte := 'provider reported ' || cost || ' against ' || r.amount_cents;
  ELSE  disp := 'settled';     charge := cost;
  END IF;
  INSERT INTO budget_reservation_settlements (reservation_id, amount_cents, job_id, attempt_no,
    disposition, provider_reported_cents, ledger_charge_cents, note, settled_at)
  VALUES (r.id, r.amount_cents, p_job, p_attempt, disp, cost, charge, nte, now());
  UPDATE budget_ledger SET reserved_cents = reserved_cents - r.amount_cents,
                           spent_cents    = spent_cents    + charge, updated_at = now()
   WHERE budget_ref IN (r.system_budget_ref, r.account_budget_ref);
  IF disp = 'capped' THEN
    UPDATE budget_ledger SET fault_state = 'capped_underrecorded'
     WHERE budget_ref IN (r.system_budget_ref, r.account_budget_ref);
  END IF;
  RETURN disp;
END $fn$;

-- An expired, unsettled reservation is a call that may have been billed: it is recorded as a
-- timeout with no body, charged at its full amount, and the job takes its bounded retry.
CREATE FUNCTION reclaim_expired_reservations(p_now timestamptz)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE v record; j record; n int := 0;
BEGIN
  FOR v IN SELECT r.id, r.job_id, r.attempt_no FROM budget_reservations r
            WHERE r.expires_at <= p_now
              AND NOT EXISTS (SELECT 1 FROM budget_reservation_settlements s
                               WHERE s.reservation_id = r.id)
            ORDER BY r.id
  LOOP
    SELECT * INTO j FROM explanation_jobs WHERE id = v.job_id FOR UPDATE;
    IF j.run_id IS NOT NULL THEN CONTINUE; END IF;          -- replay work is MR-C's
    PERFORM 1 FROM budget_reservations WHERE id = v.id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM budget_reservation_settlements WHERE reservation_id = v.id) THEN
      CONTINUE;                                              -- settled while we waited
    END IF;
    PERFORM settle_attempt(v.job_id, v.attempt_no, NULL, 'timeout', NULL, NULL,
                           'reservation_expired', NULL, NULL, NULL);
    IF j.state = 'running' THEN
      IF j.retry_count < 3 THEN
        UPDATE explanation_jobs SET state = 'queued', retry_count = retry_count + 1
         WHERE id = v.job_id;
      ELSE
        UPDATE explanation_jobs SET state = 'failed', settled_at = now() WHERE id = v.job_id;
      END IF;
    END IF;
    n := n + 1;
  END LOOP;
  RETURN n;
END $fn$;

CREATE FUNCTION commit_explanation(p_job bigint, p_capability text, p_attempt int,
                                   p_classification text, p_confidence numeric,
                                   p_narrative text, p_citations jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE j record; b record;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  SELECT * INTO b FROM explanation_job_evidence WHERE job_id = p_job;
  IF b IS NULL THEN
    RAISE EXCEPTION 'job % has no bound evidence', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF jsonb_typeof(p_citations) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'citations must be a JSON array' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  UPDATE explanation_jobs SET state = 'done', settled_at = now() WHERE id = p_job;
  INSERT INTO explanations (job_id, is_done, attempt_no, is_ok, classification, confidence,
    narrative, evidence_snapshot_id, citation_count, committed_at)
  VALUES (p_job, true, p_attempt, true, p_classification, p_confidence, p_narrative,
    b.evidence_snapshot_id, jsonb_array_length(p_citations), now());
  INSERT INTO explanation_evidence (job_id, evidence_snapshot_id, evidence_item_id,
    available_at, cutoff_at, cited_ordinal, quoted_span)
  SELECT p_job, b.evidence_snapshot_id, (c.value->>'evidence_item_id')::bigint, i.available_at,
         j.cutoff_at, c.ordinality::int, c.value->>'quoted_span'
    FROM jsonb_array_elements(p_citations) WITH ORDINALITY AS c(value, ordinality)
    LEFT JOIN evidence_items i ON i.id = (c.value->>'evidence_item_id')::bigint
   ORDER BY c.ordinality;
END $fn$;

REVOKE ALL ON analysts, llm_prices, explanation_request_packets, llm_response_artifacts,
  budget_ledger, budget_daily_usage, evidence_items, evidence_snapshots, evidence_snapshot_items,
  explanation_job_transitions, explanation_jobs, explanation_job_evidence, explanation_attempts,
  explanation_attempt_results, budget_reservations, budget_reservation_settlements, explanations,
  explanation_evidence FROM edgewise_app, edgewise_worker;
GRANT SELECT ON analysts, llm_prices, explanation_request_packets, llm_response_artifacts,
  budget_ledger, budget_daily_usage, evidence_items, evidence_snapshots, evidence_snapshot_items,
  explanation_job_transitions, explanation_jobs, explanation_job_evidence, explanation_attempts,
  explanation_attempt_results, budget_reservations, budget_reservation_settlements, explanations,
  explanation_evidence TO edgewise_app, edgewise_worker;
GRANT INSERT ON evidence_items, evidence_snapshots, evidence_snapshot_items,
  explanation_request_packets, llm_response_artifacts TO edgewise_worker;
GRANT USAGE ON SEQUENCE evidence_items_id_seq, evidence_snapshots_id_seq TO edgewise_worker;
GRANT SELECT ON episodes, episode_revisions, discrepancies TO edgewise_worker;

REVOKE ALL ON FUNCTION evidence_items_of_unbound_snapshot() FROM PUBLIC;
REVOKE ALL ON FUNCTION assert_capability(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION reserve_on_ledger(text, numeric, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_live_explanation_job(bigint, int, timestamptz, text, text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION bind_job_evidence(bigint, bigint, bytea) FROM PUBLIC;
REVOKE ALL ON FUNCTION transition_explanation_job(bigint, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION begin_attempt(bigint, text, text, text, bytea, text, int, int, interval) FROM PUBLIC;
REVOKE ALL ON FUNCTION settle_attempt(bigint, int, text, text, bytea, int, text, int, int, int) FROM PUBLIC;
REVOKE ALL ON FUNCTION reclaim_expired_reservations(timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION commit_explanation(bigint, text, int, text, numeric, text, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION create_live_explanation_job(bigint, int, timestamptz, text, text, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION bind_job_evidence(bigint, bigint, bytea) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION transition_explanation_job(bigint, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION begin_attempt(bigint, text, text, text, bytea, text, int, int, interval) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION settle_attempt(bigint, int, text, text, bytea, int, text, int, int, int) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION reclaim_expired_reservations(timestamptz) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION commit_explanation(bigint, text, int, text, numeric, text, jsonb) TO edgewise_worker;
"""

TABLES = (
    "explanation_evidence",
    "explanations",
    "budget_reservation_settlements",
    "budget_reservations",
    "explanation_attempt_results",
    "explanation_attempts",
    "explanation_job_evidence",
    "explanation_jobs",
    "explanation_job_transitions",
    "evidence_snapshot_items",
    "evidence_snapshots",
    "evidence_items",
    "budget_daily_usage",
    "budget_ledger",
    "llm_response_artifacts",
    "explanation_request_packets",
    "llm_prices",
    "analysts",
)
FUNCTIONS = (
    "commit_explanation(bigint, text, int, text, numeric, text, jsonb)",
    "reclaim_expired_reservations(timestamptz)",
    "settle_attempt(bigint, int, text, text, bytea, int, text, int, int, int)",
    "begin_attempt(bigint, text, text, text, bytea, text, int, int, interval)",
    "reserve_on_ledger(text, numeric, date)",
    "transition_explanation_job(bigint, text, text, text)",
    "bind_job_evidence(bigint, bigint, bytea)",
    "create_live_explanation_job(bigint, int, timestamptz, text, text, text, text, text)",
    "assert_capability(bigint, text)",
    "done_job_has_explanation()",
    "explanation_job_lifecycle()",
    "reconcile_citations()",
    "no_reservation_under_fault()",
    "reconcile_item_count()",
    "evidence_items_of_unbound_snapshot()",
    "evidence_snapshot_frozen()",
    "analysts_identity_guard()",
    "forbid_change()",
)


def upgrade() -> None:
    for statement in split_statements(SCRIPT):
        op.execute(statement)


def downgrade() -> None:
    op.execute("REVOKE SELECT ON episodes, episode_revisions, discrepancies FROM edgewise_worker")
    for table in TABLES:
        op.execute(f"DROP TABLE {table}")
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION {function}")
    op.execute("REVOKE USAGE ON SCHEMA public FROM edgewise_worker")
