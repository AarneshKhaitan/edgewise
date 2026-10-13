"""Wave 4 MR-C: the evaluation layer, the lease authority and the three-role model.

Revision ID: 0018_evaluation_layer
Revises: 0017_explanation_layer

Executes WAVE-04-ACCEPTANCE.md section 18 verbatim, statement by statement, in one transaction:
evaluation datasets and cases (B21), backtest runs pinned at creation with final manifests and
frozen membership, append-only leases with capability authority, case inputs at each case's own
cutoff, case and aggregate results, the two composite keys from explanation_jobs onto the run
layer, the fences, the run lifecycle, and the transfer of every application object to the NOLOGIN
edgewise_owner. MR-A's fail-closed assert_capability is replaced by the capability check.

A test reconciles SCRIPT against the record and applies the record to an empty database at 0017,
comparing catalogs (record section 15, item 11). Downgrade returns ownership to the migration
role, restores MR-A's assert_capability and drops everything this revision added; roles are
cluster-wide and are kept.
"""

import importlib

from alembic import op

from app.models.sql_script import split_statements

revision = "0018_evaluation_layer"
down_revision = "0017_explanation_layer"
branch_labels = None
depends_on = None

SCRIPT = r"""
DO $do$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'edgewise_owner') THEN
    CREATE ROLE edgewise_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
END $do$;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, edgewise_app, edgewise_worker;
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;

ALTER TABLE session_derivations
  ADD COLUMN is_complete boolean GENERATED ALWAYS AS (state = 'complete') STORED;
ALTER TABLE session_derivations
  ADD CONSTRAINT session_derivations_id_is_complete_key UNIQUE (id, is_complete);

-- The Wave 2 transition guard compares to_jsonb(NEW) with to_jsonb(OLD). A STORED generated
-- column is NULL in NEW inside a BEFORE trigger, so the new is_complete made the two differ on
-- EVERY completion and refused them all. The comparison now excludes it; nothing else changes.
CREATE OR REPLACE FUNCTION enforce_derivation_transition() RETURNS trigger LANGUAGE plpgsql AS $fn$
      DECLARE missing_response bigint; missing_enum bigint; missing_account bigint; missing_snapshot bigint;
        current_session_state text;
      BEGIN
        IF OLD.state <> 'building' OR NEW.state NOT IN ('complete','abandoned') THEN
          RAISE EXCEPTION 'derivation % is terminal and immutable or transition is invalid', OLD.id
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        IF (to_jsonb(NEW) - ARRAY['state','settled_at','abandon_reason','is_complete']) IS DISTINCT FROM
           (to_jsonb(OLD) - ARRAY['state','settled_at','abandon_reason','is_complete']) THEN
          RAISE EXCEPTION 'derivation identity and versions are immutable'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.state = 'abandoned' THEN
          IF NEW.abandon_reason IS NULL OR btrim(NEW.abandon_reason) = '' OR NEW.settled_at IS NULL THEN
            RAISE EXCEPTION 'abandonment requires a reason and settled_at'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END IF;
        SELECT state INTO current_session_state FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
        IF current_session_state <> 'sealed' THEN
          RAISE EXCEPTION 'completion requires sealed session (currently %)', current_session_state
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT p.id INTO missing_response FROM poll_responses p
          WHERE p.session_id = NEW.session_id
            AND NOT EXISTS (SELECT 1 FROM response_derivations r
              WHERE r.derivation_id = NEW.id AND r.poll_response_id = p.id)
          LIMIT 1;
        IF missing_response IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 2: response % is unaccounted', missing_response
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT r.poll_response_id INTO missing_enum FROM response_derivations r
          WHERE r.derivation_id = NEW.id AND r.status = 'derived'
            AND NOT EXISTS (SELECT 1 FROM response_markets m
              WHERE m.derivation_id = r.derivation_id AND m.poll_response_id = r.poll_response_id)
          LIMIT 1;
        IF missing_enum IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 3: derived response % has no enumeration', missing_enum
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT m.poll_response_id INTO missing_account FROM response_markets m
          WHERE m.derivation_id = NEW.id AND NOT EXISTS (
            SELECT 1 FROM market_derivations md JOIN provider_markets pm
              ON pm.id = md.provider_market_id AND pm.mapping_version = NEW.mapping_version
             WHERE md.derivation_id = m.derivation_id AND md.poll_response_id = m.poll_response_id
               AND md.provider_market_key = m.provider_market_key)
          LIMIT 1;
        IF missing_account IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 4: enumerated market in response % lacks accounting', missing_account
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT md.poll_response_id INTO missing_snapshot FROM market_derivations md
          WHERE md.derivation_id = NEW.id AND md.status = 'derived'
            AND NOT EXISTS (SELECT 1 FROM market_snapshots s
              WHERE s.derivation_id = md.derivation_id AND s.poll_response_id = md.poll_response_id
                AND s.provider_market_id = md.provider_market_id)
          LIMIT 1;
        IF missing_snapshot IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 5: derived market in response % has no snapshot', missing_snapshot
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.settled_at IS NULL OR NEW.settled_at < NEW.started_at THEN
          RAISE EXCEPTION 'completion requires valid settled_at' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
      END $fn$;

CREATE TABLE eval_datasets (
  id              bigserial PRIMARY KEY,
  slug            text NOT NULL UNIQUE CHECK (btrim(slug) <> ''),
  state           text NOT NULL CHECK (state IN ('draft','frozen')),
  is_frozen       boolean GENERATED ALWAYS AS (state = 'frozen') STORED,
  created_by      bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  created_at      timestamptz NOT NULL,
  frozen_at       timestamptz,
  manifest_sha256 bytea CHECK (octet_length(manifest_sha256) = 32),
  case_method     text NOT NULL CHECK (btrim(case_method) <> ''),
  UNIQUE (id, is_frozen),
  CONSTRAINT eval_datasets_frozen_fields
    CHECK ((state = 'frozen') = (frozen_at IS NOT NULL AND manifest_sha256 IS NOT NULL))
);

ALTER TABLE discrepancies ADD CONSTRAINT discrepancies_episode_provenance_key
  UNIQUE (id, episode_id, episode_revision);

CREATE TABLE eval_cases (
  dataset_id     bigint NOT NULL REFERENCES eval_datasets(id) ON DELETE RESTRICT,
  case_key       text   NOT NULL,
  discrepancy_id bigint NOT NULL REFERENCES discrepancies(id) ON DELETE RESTRICT,
  reference      text   NOT NULL CHECK (reference IN
                   ('information_driven','liquidity_driven','stale_pricing','unresolved','ambiguous')),
  rationale      text   NOT NULL CHECK (btrim(rationale) <> ''),
  evidence_ref   text   NOT NULL CHECK (btrim(evidence_ref) <> ''),
  labelled_at    timestamptz NOT NULL,
  labeller_id    bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  case_version   text   NOT NULL CHECK (btrim(case_version) <> ''),
  episode_id     bigint NOT NULL,
  episode_revision int  NOT NULL,
  PRIMARY KEY (dataset_id, case_key),
  UNIQUE (dataset_id, discrepancy_id),
  CONSTRAINT eval_cases_key_is_the_discrepancy CHECK (case_key = discrepancy_id::text),
  -- the case's episode revision is its discrepancy's, never asserted by the caller
  CONSTRAINT eval_cases_episode_provenance FOREIGN KEY (discrepancy_id, episode_id, episode_revision)
    REFERENCES discrepancies (id, episode_id, episode_revision) ON DELETE RESTRICT,
  -- one case per episode revision: a run binds one job per revision (revision 2.12, row 18)
  CONSTRAINT eval_cases_one_case_per_episode_revision UNIQUE (dataset_id, episode_id, episode_revision)
);

-- draft -> frozen is one-way; a frozen dataset is immutable; only a draft may be deleted
CREATE FUNCTION eval_dataset_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.state = 'frozen' THEN
      RAISE EXCEPTION 'frozen dataset % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.state = 'frozen' THEN
    RAISE EXCEPTION 'dataset % is frozen and may not be updated', OLD.id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state AND NOT (OLD.state = 'draft' AND NEW.state = 'frozen') THEN
    RAISE EXCEPTION 'illegal dataset transition % -> %', OLD.state, NEW.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.id <> OLD.id OR NEW.slug <> OLD.slug OR NEW.created_by <> OLD.created_by
     OR NEW.created_at <> OLD.created_at OR NEW.case_method <> OLD.case_method THEN
    RAISE EXCEPTION 'dataset % identity is immutable', OLD.id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_eval_dataset_lifecycle BEFORE UPDATE OR DELETE ON eval_datasets
  FOR EACH ROW EXECUTE FUNCTION eval_dataset_lifecycle();

-- the cases of a frozen dataset reject INSERT, UPDATE and DELETE, under the dataset's lock
CREATE FUNCTION eval_cases_of_a_draft() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE did bigint; st text;
BEGIN
  IF TG_OP = 'DELETE' THEN did := OLD.dataset_id; ELSE did := NEW.dataset_id; END IF;
  SELECT state INTO st FROM eval_datasets WHERE id = did FOR SHARE;
  IF st = 'frozen' THEN
    RAISE EXCEPTION 'dataset % is frozen: its cases may not change', did
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.dataset_id <> NEW.dataset_id THEN
      SELECT state INTO st FROM eval_datasets WHERE id = OLD.dataset_id FOR SHARE;
      IF st = 'frozen' THEN
        RAISE EXCEPTION 'dataset % is frozen: its cases may not change', OLD.dataset_id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_eval_cases_of_a_draft BEFORE INSERT OR UPDATE OR DELETE ON eval_cases
  FOR EACH ROW EXECUTE FUNCTION eval_cases_of_a_draft();

CREATE TABLE backtest_runs (
  id              bigserial PRIMARY KEY,
  requested_by    bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  dataset_id      bigint NOT NULL,
  dataset_frozen  boolean NOT NULL DEFAULT true CHECK (dataset_frozen),
  state           text NOT NULL CHECK (state IN
                    ('queued','running','completed','partial','failed','aborted')),
  is_completed    boolean GENERATED ALWAYS AS (state = 'completed') STORED,
  is_terminal     boolean GENERATED ALWAYS AS
                    (state IN ('completed','partial','failed','aborted')) STORED,
  disposable      boolean NOT NULL DEFAULT false,
  requested_at    timestamptz NOT NULL,
  -- run-level provenance only: the latest included case's detection time. Every case is
  -- explained at ITS OWN cutoff (run_case_inputs.cutoff_at), never at this one.
  cutoff_at       timestamptz NOT NULL,
  settled_at      timestamptz,
  detector_method text NOT NULL CHECK (btrim(detector_method) <> ''),
  threshold_ref   text NOT NULL CHECK (btrim(threshold_ref) <> ''),
  metric_method   text NOT NULL CHECK (btrim(metric_method) <> ''),
  note            text,
  failure_reason  text,
  UNIQUE (id, cutoff_at),
  UNIQUE (id, is_completed),
  UNIQUE (id, dataset_id),
  FOREIGN KEY (dataset_id, dataset_frozen)
    REFERENCES eval_datasets (id, is_frozen) ON DELETE RESTRICT,
  CONSTRAINT backtest_runs_settled_iff_terminal CHECK (is_terminal = (settled_at IS NOT NULL)),
  CONSTRAINT backtest_runs_failure_reason_only_when_failed
    CHECK (failure_reason IS NULL OR state IN ('failed','aborted'))
);

CREATE TABLE run_input_manifests (
  run_id          bigint PRIMARY KEY REFERENCES backtest_runs(id) ON DELETE RESTRICT,
  is_final        boolean NOT NULL DEFAULT false,
  frozen_at       timestamptz,
  manifest_sha256 bytea CHECK (octet_length(manifest_sha256) = 32),
  UNIQUE (run_id, is_final),
  CONSTRAINT run_input_manifests_final_fields
    CHECK (is_final = (frozen_at IS NOT NULL AND manifest_sha256 IS NOT NULL))
);

CREATE TABLE run_input_sessions (
  run_id            bigint NOT NULL REFERENCES run_input_manifests(run_id) ON DELETE RESTRICT,
  session_id        bigint NOT NULL,
  derivation_id     bigint NOT NULL,
  -- the derivation's transform version, pinned into the manifest at creation
  transform_version int    NOT NULL,
  is_sealed         boolean NOT NULL CHECK (is_sealed),
  is_complete       boolean NOT NULL CHECK (is_complete),
  PRIMARY KEY (run_id, session_id, derivation_id),
  FOREIGN KEY (derivation_id, session_id)
    REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, is_complete)
    REFERENCES session_derivations (id, is_complete) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, transform_version)
    REFERENCES session_derivations (id, transform_version) ON DELETE RESTRICT,
  FOREIGN KEY (session_id, is_sealed)
    REFERENCES collection_sessions (id, is_sealed) ON DELETE RESTRICT
);

CREATE FUNCTION membership_frozen() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r bigint; f boolean;
BEGIN
  r := CASE WHEN TG_OP = 'DELETE' THEN OLD.run_id ELSE NEW.run_id END;
  SELECT is_final INTO f FROM run_input_manifests WHERE run_id = r FOR SHARE;
  IF f THEN
    RAISE EXCEPTION 'manifest % is final: membership may not change', r
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.run_id <> NEW.run_id THEN
      SELECT is_final INTO f FROM run_input_manifests WHERE run_id = OLD.run_id FOR SHARE;
      IF f THEN
        RAISE EXCEPTION 'manifest % is final', OLD.run_id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $fn$;
CREATE TRIGGER trg_membership_frozen BEFORE INSERT OR UPDATE OR DELETE ON run_input_sessions
  FOR EACH ROW EXECUTE FUNCTION membership_frozen();

-- once final: the hash, the freeze time and the run identity are immutable; never unfinalized
CREATE FUNCTION manifest_frozen() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_final THEN
      RAISE EXCEPTION 'manifest % is final and may not be deleted', OLD.run_id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_final THEN
    RAISE EXCEPTION 'manifest % is final and may not be changed', OLD.run_id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_manifest_frozen BEFORE UPDATE OR DELETE ON run_input_manifests
  FOR EACH ROW EXECUTE FUNCTION manifest_frozen();

CREATE TABLE run_leases (
  run_id        bigint NOT NULL REFERENCES backtest_runs(id) ON DELETE RESTRICT,
  epoch         bigint NOT NULL CHECK (epoch >= 1),
  owner_label   text   NOT NULL,
  capability_sha256 bytea NOT NULL CHECK (octet_length(capability_sha256) = 32),
  acquired_at   timestamptz NOT NULL,
  expires_at    timestamptz NOT NULL,
  superseded_at timestamptz,
  PRIMARY KEY (run_id, epoch),
  CHECK (expires_at > acquired_at),
  CHECK (superseded_at IS NULL OR superseded_at >= acquired_at)
);
CREATE UNIQUE INDEX uq_current_run_lease ON run_leases (run_id) WHERE superseded_at IS NULL;

CREATE FUNCTION run_lease_append_only() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'run_leases is append-only: DELETE is not permitted'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.superseded_at IS NOT NULL THEN
    RAISE EXCEPTION 'lease %/% is already superseded', OLD.run_id, OLD.epoch
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.superseded_at IS NULL
     OR (NEW.run_id, NEW.epoch, NEW.owner_label, NEW.capability_sha256, NEW.acquired_at,
         NEW.expires_at)
        IS DISTINCT FROM
        (OLD.run_id, OLD.epoch, OLD.owner_label, OLD.capability_sha256, OLD.acquired_at,
         OLD.expires_at) THEN
    RAISE EXCEPTION 'a lease may only be superseded; its identity is immutable'
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_run_lease_append_only BEFORE UPDATE OR DELETE ON run_leases
  FOR EACH ROW EXECUTE FUNCTION run_lease_append_only();

CREATE FUNCTION run_lifecycle() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE final_ok boolean; held bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_terminal AND OLD.state <> 'aborted' THEN
      RAISE EXCEPTION 'terminal run % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NOT OLD.disposable THEN
      RAISE EXCEPTION 'run % is not disposable', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_terminal THEN
    RAISE EXCEPTION 'run % is terminal (%) and may not be updated', OLD.id, OLD.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state THEN
    IF NOT ((OLD.state, NEW.state) IN (('queued','running'), ('queued','aborted'),
            ('running','completed'), ('running','partial'), ('running','failed'))) THEN
      RAISE EXCEPTION 'illegal run transition % -> %', OLD.state, NEW.state
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.state IN ('running','completed','partial','failed') THEN
      SELECT is_final INTO final_ok FROM run_input_manifests WHERE run_id = NEW.id FOR SHARE;
      IF final_ok IS NOT TRUE THEN
        RAISE EXCEPTION 'run % cannot enter % without a final input manifest', NEW.id, NEW.state
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
    IF NEW.state IN ('completed','partial','failed','aborted') THEN
      SELECT epoch INTO held FROM run_leases
        WHERE run_id = NEW.id AND superseded_at IS NULL FOR UPDATE;
      IF held IS NOT NULL THEN
        RAISE EXCEPTION 'run % still holds lease epoch %: supersede it before terminalizing',
          NEW.id, held USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_run_lifecycle BEFORE UPDATE OR DELETE ON backtest_runs
  FOR EACH ROW EXECUTE FUNCTION run_lifecycle();

CREATE TABLE run_case_inputs (
  run_id               bigint NOT NULL,
  dataset_id           bigint NOT NULL,
  case_key             text   NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  -- THE CASE'S OWN cutoff: its discrepancy's detection time. Revision 2.12 replaces 2.10's
  -- key to the RUN's cutoff, which forced every case onto the latest case's cutoff.
  cutoff_at            timestamptz NOT NULL,
  run_cutoff_at        timestamptz NOT NULL,
  explanation_job_id   bigint NOT NULL,
  epoch                bigint NOT NULL,
  bound_at             timestamptz NOT NULL,
  PRIMARY KEY (run_id, case_key),
  UNIQUE (run_id, case_key, explanation_job_id, evidence_snapshot_id),
  UNIQUE (run_id, explanation_job_id),
  FOREIGN KEY (run_id, dataset_id) REFERENCES backtest_runs (id, dataset_id) ON DELETE RESTRICT,
  FOREIGN KEY (dataset_id, case_key) REFERENCES eval_cases (dataset_id, case_key) ON DELETE RESTRICT,
  FOREIGN KEY (run_id, run_cutoff_at) REFERENCES backtest_runs (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (explanation_job_id, run_id)
    REFERENCES explanation_jobs (id, run_id) ON DELETE RESTRICT,
  FOREIGN KEY (explanation_job_id, evidence_snapshot_id)
    REFERENCES explanation_job_evidence (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT,
  CONSTRAINT run_case_inputs_within_run_cutoff CHECK (cutoff_at <= run_cutoff_at)
);

CREATE TABLE run_case_results (
  run_id               bigint NOT NULL,
  case_key             text   NOT NULL,
  explanation_job_id   bigint NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  epoch                bigint NOT NULL,
  outcome_class        text   NOT NULL CHECK (outcome_class IN
                         ('information_driven','liquidity_driven','stale_pricing','unresolved',
                          'deferred','failed')),
  computed_at          timestamptz NOT NULL,
  PRIMARY KEY (run_id, case_key),
  FOREIGN KEY (run_id, case_key, explanation_job_id, evidence_snapshot_id)
    REFERENCES run_case_inputs (run_id, case_key, explanation_job_id, evidence_snapshot_id)
    ON DELETE RESTRICT,
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT
);

CREATE TABLE backtest_results (
  run_id         bigint NOT NULL,
  metric         text   NOT NULL,
  epoch          bigint NOT NULL,
  numerator      numeric(18,6),
  denominator    numeric(18,6),
  value          numeric(18,6),
  method_version text NOT NULL CHECK (btrim(method_version) <> ''),
  computed_at    timestamptz NOT NULL,
  PRIMARY KEY (run_id, metric),
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT,
  CONSTRAINT backtest_results_unavailable_when_no_denominator
    CHECK ((coalesce(denominator, 0) = 0) = (value IS NULL))
);

CREATE TRIGGER trg_case_inputs_append_only BEFORE UPDATE OR DELETE ON run_case_inputs
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER trg_case_results_append_only BEFORE UPDATE OR DELETE ON run_case_results
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER trg_backtest_results_append_only BEFORE UPDATE OR DELETE ON backtest_results
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

ALTER TABLE explanation_jobs ADD CONSTRAINT explanation_jobs_run_cutoff_fkey
  FOREIGN KEY (run_id, run_cutoff_at) REFERENCES backtest_runs (id, cutoff_at) ON DELETE RESTRICT;
ALTER TABLE explanation_jobs ADD CONSTRAINT explanation_jobs_run_epoch_fkey
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT;

CREATE FUNCTION fence_current_lease() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint;
BEGIN
  IF NEW.run_id IS NULL THEN RETURN NEW; END IF;      -- a live job is not run-fenced
  SELECT epoch INTO cur FROM run_leases
    WHERE run_id = NEW.run_id AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', NEW.run_id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.epoch <> cur THEN
    RAISE EXCEPTION 'stale lease epoch % for run % (current %)', NEW.epoch, NEW.run_id, cur
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_fence_case_inputs BEFORE INSERT ON run_case_inputs
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();
CREATE TRIGGER trg_fence_case_results BEFORE INSERT ON run_case_results
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();
CREATE TRIGGER trg_fence_backtest_results BEFORE INSERT ON backtest_results
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();
CREATE TRIGGER trg_fence_run_jobs BEFORE INSERT ON explanation_jobs
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();

CREATE FUNCTION fence_through_job() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE j_run bigint; j_epoch bigint; cur bigint; jid bigint;
BEGIN
  IF TG_TABLE_NAME = 'budget_reservation_settlements' THEN
    SELECT v.job_id INTO jid FROM budget_reservations v WHERE v.id = NEW.reservation_id;
  ELSIF TG_TABLE_NAME = 'explanation_jobs' THEN
    jid := OLD.id;
  ELSE
    jid := NEW.job_id;
  END IF;
  SELECT run_id, epoch INTO j_run, j_epoch FROM explanation_jobs WHERE id = jid;
  IF j_run IS NULL THEN RETURN NEW; END IF;
  SELECT epoch INTO cur FROM run_leases
    WHERE run_id = j_run AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL OR j_epoch <> cur THEN
    RAISE EXCEPTION 'job % bound to run % epoch %, current lease % (%)',
      jid, j_run, j_epoch, cur, TG_TABLE_NAME USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_fence_attempts BEFORE INSERT ON explanation_attempts
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_reservations BEFORE INSERT ON budget_reservations
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_attempt_results BEFORE INSERT ON explanation_attempt_results
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_settlements BEFORE INSERT ON budget_reservation_settlements
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_job_transition BEFORE UPDATE ON explanation_jobs
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();

CREATE FUNCTION assert_run_capability(p_run bigint, p_capability text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint; h bytea;
BEGIN
  SELECT epoch, capability_sha256 INTO cur, h FROM run_leases
    WHERE run_id = p_run AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_capability IS NULL OR p_capability !~ '^[0-9a-f]{64}$'
     OR sha256(decode(p_capability, 'hex')) <> h THEN
    RAISE EXCEPTION 'capability does not match the current lease on run %', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN cur;
END $fn$;

-- replaces MR-A's fail-closed body: a run-scoped job now needs the current lease's capability
CREATE OR REPLACE FUNCTION assert_capability(p_job bigint, p_capability text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r bigint; e bigint; present boolean; cur bigint;
BEGIN
  SELECT run_id, epoch, true INTO r, e, present FROM explanation_jobs WHERE id = p_job;
  IF present IS NULL THEN
    RAISE EXCEPTION 'no such job %', p_job USING ERRCODE = 'no_data_found';
  END IF;
  IF r IS NULL THEN RETURN; END IF;                 -- a live job is not run-fenced
  cur := assert_run_capability(r, p_capability);
  IF e <> cur THEN
    RAISE EXCEPTION 'job % is bound to stale epoch % of run % (current %)', p_job, e, r, cur
      USING ERRCODE = 'insufficient_privilege';
  END IF;
END $fn$;

CREATE FUNCTION acquire_run_lease(p_run bigint, p_label text, p_ttl interval)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE tok bytea; nxt bigint; st text;
BEGIN
  SELECT state INTO st FROM backtest_runs WHERE id = p_run FOR UPDATE;            -- 1. run
  IF st IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  IF st <> 'running' THEN
    RAISE EXCEPTION 'run % is %, not running: no lease may be acquired', p_run, st
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  UPDATE run_leases SET superseded_at = now()                                      -- 3. lease
    WHERE run_id = p_run AND superseded_at IS NULL AND expires_at <= now();
  IF EXISTS (SELECT 1 FROM run_leases WHERE run_id = p_run AND superseded_at IS NULL) THEN
    RAISE EXCEPTION 'run % already has a live lease', p_run
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT coalesce(max(epoch), 0) + 1 INTO nxt FROM run_leases WHERE run_id = p_run;
  tok := gen_random_bytes(32);
  INSERT INTO run_leases (run_id, epoch, owner_label, capability_sha256, acquired_at, expires_at)
  VALUES (p_run, nxt, p_label, sha256(tok), now(), now() + p_ttl);
  RETURN encode(tok, 'hex');      -- the ONLY time the raw token leaves the database
END $fn$;

CREATE FUNCTION terminalize_run(p_run bigint, p_capability text, p_state text, p_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur_epoch bigint; cur_hash bytea; final_ok boolean; unsettled int; st text;
BEGIN
  IF p_state NOT IN ('completed','partial','failed') THEN
    RAISE EXCEPTION 'terminalize_run handles completed/partial/failed, not %', p_state
      USING ERRCODE = 'invalid_parameter_value';
  END IF;
  SELECT state INTO st FROM backtest_runs WHERE id = p_run FOR UPDATE;              -- 1. run
  IF st IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  IF st <> 'running' THEN
    RAISE EXCEPTION 'run % is %, not running', p_run, st
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT is_final INTO final_ok                                                     -- 2. manifest
    FROM run_input_manifests WHERE run_id = p_run FOR SHARE;
  IF final_ok IS NOT TRUE THEN
    RAISE EXCEPTION 'run % has no final input manifest', p_run
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT epoch, capability_sha256 INTO cur_epoch, cur_hash FROM run_leases           -- 3. lease
    WHERE run_id = p_run AND superseded_at IS NULL FOR UPDATE;
  IF cur_epoch IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_capability IS NULL OR p_capability !~ '^[0-9a-f]{64}$'
     OR sha256(decode(p_capability, 'hex')) <> cur_hash THEN
    RAISE EXCEPTION 'capability does not match the current lease on run %', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_state = 'completed' THEN                              -- PROC-02, scoped to THIS run
    SELECT count(*) INTO unsettled FROM run_case_inputs i
      WHERE i.run_id = p_run
        AND NOT EXISTS (SELECT 1 FROM run_case_results r
                         WHERE r.run_id = i.run_id AND r.case_key = i.case_key);
    IF unsettled > 0 THEN
      RAISE EXCEPTION 'run % has % unsettled case(s): it may be partial, not completed',
        p_run, unsettled USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
  END IF;
  UPDATE run_leases SET superseded_at = now() WHERE run_id = p_run AND epoch = cur_epoch;  -- 4.
  UPDATE backtest_runs SET state = p_state, settled_at = now(),                             -- 5.
    failure_reason = CASE WHEN p_state = 'failed' THEN coalesce(p_reason, 'failed') END
   WHERE id = p_run;
END $fn$;

-- PROC-06: validated and pinned at creation, before any cost-incurring work (decision 2.12/2)
CREATE FUNCTION create_backtest_run(p_requested_by bigint, p_dataset bigint, p_note text,
                                    p_detector_method text, p_threshold_ref text,
                                    p_metric_method text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE st text; n int; bad text; cutoff timestamptz; rid bigint;
BEGIN
  SELECT state INTO st FROM eval_datasets WHERE id = p_dataset FOR SHARE;
  IF st IS NULL THEN
    RAISE EXCEPTION 'no such dataset %', p_dataset USING ERRCODE = 'no_data_found';
  END IF;
  IF st <> 'frozen' THEN
    RAISE EXCEPTION 'dataset % is not frozen: a run needs a frozen dataset', p_dataset
      USING ERRCODE = 'check_violation';
  END IF;
  SELECT count(*) INTO n FROM eval_cases c WHERE c.dataset_id = p_dataset;
  IF n = 0 THEN
    RAISE EXCEPTION 'dataset % has no cases', p_dataset USING ERRCODE = 'check_violation';
  END IF;
  SELECT c.case_key INTO bad FROM eval_cases c
    JOIN discrepancies d ON d.id = c.discrepancy_id
    JOIN detector_scopes s ON s.id = d.scope_id
    JOIN session_derivations sd ON sd.id = s.derivation_id
    JOIN collection_sessions cs ON cs.id = sd.session_id
   WHERE c.dataset_id = p_dataset AND NOT (sd.state = 'complete' AND cs.is_sealed)
   ORDER BY c.case_key LIMIT 1;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'case % has no sealed session with a complete derivation', bad
      USING ERRCODE = 'check_violation';
  END IF;
  SELECT max(d.detected_at) INTO cutoff FROM eval_cases c
    JOIN discrepancies d ON d.id = c.discrepancy_id WHERE c.dataset_id = p_dataset;
  INSERT INTO backtest_runs (requested_by, dataset_id, state, requested_at, cutoff_at,
    detector_method, threshold_ref, metric_method, note)
  VALUES (p_requested_by, p_dataset, 'queued', now(), cutoff, p_detector_method,
    p_threshold_ref, p_metric_method, p_note)
  RETURNING id INTO rid;
  INSERT INTO run_input_manifests (run_id) VALUES (rid);
  INSERT INTO run_input_sessions (run_id, session_id, derivation_id, transform_version,
    is_sealed, is_complete)
  SELECT DISTINCT rid, sd.session_id, sd.id, sd.transform_version, true, true
    FROM eval_cases c JOIN discrepancies d ON d.id = c.discrepancy_id
    JOIN detector_scopes s ON s.id = d.scope_id
    JOIN session_derivations sd ON sd.id = s.derivation_id
   WHERE c.dataset_id = p_dataset;
  UPDATE run_input_manifests m SET is_final = true, frozen_at = now(),
    manifest_sha256 = (SELECT sha256(convert_to(string_agg(
        s.session_id::text || ':' || s.derivation_id::text || ':' || s.transform_version::text,
        ',' ORDER BY s.session_id, s.derivation_id), 'UTF8'))
      FROM run_input_sessions s WHERE s.run_id = m.run_id)
  WHERE m.run_id = rid;
  RETURN rid;
END $fn$;

CREATE FUNCTION start_backtest_run(p_run bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  UPDATE backtest_runs SET state = 'running' WHERE id = p_run;
  IF NOT FOUND THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
END $fn$;

CREATE FUNCTION create_eval_dataset(p_slug text, p_created_by bigint, p_case_method text,
                                    p_cases jsonb)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE did bigint;
BEGIN
  IF jsonb_typeof(p_cases) IS DISTINCT FROM 'array' OR jsonb_array_length(p_cases) = 0 THEN
    RAISE EXCEPTION 'a dataset is created with at least one case' USING ERRCODE = 'check_violation';
  END IF;
  INSERT INTO eval_datasets (slug, state, created_by, created_at, case_method)
  VALUES (p_slug, 'draft', p_created_by, now(), p_case_method) RETURNING id INTO did;
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(p_cases) AS c
              LEFT JOIN discrepancies d ON d.id = (c->>'discrepancy_id')::bigint
             WHERE d.id IS NULL) THEN
    RAISE EXCEPTION 'a case names a discrepancy that does not exist'
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO eval_cases (dataset_id, case_key, discrepancy_id, reference, rationale,
    evidence_ref, labelled_at, labeller_id, case_version, episode_id, episode_revision)
  SELECT did, c->>'discrepancy_id', d.id, c->>'reference',
         c->>'rationale', c->>'evidence_ref', (c->>'labelled_at')::timestamptz, p_created_by,
         c->>'case_version', d.episode_id, d.episode_revision
    FROM jsonb_array_elements(p_cases) AS c
    JOIN discrepancies d ON d.id = (c->>'discrepancy_id')::bigint;
  RETURN did;
END $fn$;

-- freezing digests the deterministically ordered cases, under the dataset's lock
CREATE FUNCTION freeze_eval_dataset(p_dataset bigint, p_expected_cases int)
RETURNS bytea LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE st text; n int; digest bytea;
BEGIN
  SELECT state INTO st FROM eval_datasets WHERE id = p_dataset FOR UPDATE;
  IF st IS NULL THEN
    RAISE EXCEPTION 'no such dataset %', p_dataset USING ERRCODE = 'no_data_found';
  END IF;
  IF st = 'frozen' THEN
    RAISE EXCEPTION 'dataset % is already frozen', p_dataset USING ERRCODE = 'unique_violation';
  END IF;
  SELECT count(*) INTO n FROM eval_cases c WHERE c.dataset_id = p_dataset;
  IF n <> p_expected_cases THEN
    RAISE EXCEPTION 'dataset % has % cases, not the % that were shown', p_dataset, n,
      p_expected_cases USING ERRCODE = 'check_violation';
  END IF;
  SELECT sha256(convert_to(string_agg(
           c.case_key || ':' || c.reference || ':' || c.case_version || ':' || c.evidence_ref,
           ',' ORDER BY c.discrepancy_id), 'UTF8'))
    INTO digest FROM eval_cases c WHERE c.dataset_id = p_dataset;
  UPDATE eval_datasets SET state = 'frozen', frozen_at = now(), manifest_sha256 = digest
   WHERE id = p_dataset;
  RETURN digest;
END $fn$;

-- a run-scoped job for one case, at THE CASE'S cutoff, under the current lease
CREATE FUNCTION create_run_explanation_job(p_run bigint, p_capability text, p_case_key text,
  p_system_budget text, p_account_budget text, p_prompt_ref text, p_model_ref text,
  p_schema_ref text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r record; c record; cur bigint; owner_of bigint; jid bigint;
BEGIN
  SELECT * INTO r FROM backtest_runs WHERE id = p_run;
  IF r IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  cur := assert_run_capability(p_run, p_capability);
  SELECT d.episode_id, d.episode_revision, d.detected_at INTO c FROM eval_cases e
    JOIN discrepancies d ON d.id = e.discrepancy_id
   WHERE e.dataset_id = r.dataset_id AND e.case_key = p_case_key;
  IF c IS NULL THEN
    RAISE EXCEPTION 'case % is not in run %''s dataset', p_case_key, p_run
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  SELECT account_id INTO owner_of FROM budget_ledger
   WHERE budget_ref = p_account_budget AND scope = 'account';
  IF owner_of IS DISTINCT FROM r.requested_by THEN
    RAISE EXCEPTION 'account ledger % does not belong to the requesting analyst', p_account_budget
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO explanation_jobs (episode_id, episode_revision, requested_by, run_id, run_cutoff_at,
    epoch, state, cutoff_at, system_budget_ref, account_budget_ref, prompt_ref, model_ref,
    schema_ref, created_at)
  VALUES (c.episode_id, c.episode_revision, r.requested_by, p_run, r.cutoff_at, cur, 'queued',
    c.detected_at, p_system_budget, p_account_budget, p_prompt_ref, p_model_ref, p_schema_ref, now())
  ON CONFLICT (episode_id, episode_revision, run_id) WHERE run_id IS NOT NULL DO NOTHING
  RETURNING id INTO jid;
  IF jid IS NULL THEN
    SELECT id INTO jid FROM explanation_jobs
     WHERE episode_id = c.episode_id AND episode_revision = c.episode_revision AND run_id = p_run;
  END IF;
  RETURN jid;
END $fn$;

-- the capability-bearing binding for a run-scoped job (MR-A's three-argument form stays for
-- live jobs, and still refuses a run-scoped one: it offers no capability)
CREATE FUNCTION bind_job_evidence(p_job bigint, p_snapshot bigint, p_packet bytea,
                                  p_capability text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE snap_cutoff timestamptz; j record; pk record;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF j.state <> 'queued' THEN
    RAISE EXCEPTION 'job % is %, not queued: evidence binds before inference', p_job, j.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_job_evidence WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % is already bound', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO pk FROM explanation_request_packets WHERE packet_sha256 = p_packet;
  IF pk IS NULL THEN
    RAISE EXCEPTION 'packet is not registered' USING ERRCODE = 'foreign_key_violation';
  END IF;
  IF (pk.prompt_ref, pk.schema_ref, pk.model_ref) IS DISTINCT FROM
     (j.prompt_ref, j.schema_ref, j.model_ref) THEN
    RAISE EXCEPTION 'packet references differ from job % references', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT cutoff_at INTO snap_cutoff FROM evidence_snapshots WHERE id = p_snapshot FOR UPDATE;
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

CREATE FUNCTION bind_case(p_run bigint, p_capability text, p_case_key text, p_job bigint)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint; r record; b record;
BEGIN
  SELECT * INTO r FROM backtest_runs WHERE id = p_run;
  cur := assert_run_capability(p_run, p_capability);
  SELECT * INTO b FROM explanation_job_evidence WHERE job_id = p_job;
  IF b IS NULL THEN
    RAISE EXCEPTION 'job % has no bound evidence', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  INSERT INTO run_case_inputs (run_id, dataset_id, case_key, evidence_snapshot_id, cutoff_at,
    run_cutoff_at, explanation_job_id, epoch, bound_at)
  VALUES (p_run, r.dataset_id, p_case_key, b.evidence_snapshot_id, b.cutoff_at, r.cutoff_at,
    p_job, cur, now());
END $fn$;

CREATE FUNCTION record_case_result(p_run bigint, p_capability text, p_case_key text,
                                   p_outcome_class text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint; i record;
BEGIN
  cur := assert_run_capability(p_run, p_capability);
  SELECT * INTO i FROM run_case_inputs WHERE run_id = p_run AND case_key = p_case_key;
  IF i IS NULL THEN
    RAISE EXCEPTION 'case % was never bound in run %', p_case_key, p_run
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO run_case_results (run_id, case_key, explanation_job_id, evidence_snapshot_id, epoch,
    outcome_class, computed_at)
  VALUES (p_run, p_case_key, i.explanation_job_id, i.evidence_snapshot_id, cur, p_outcome_class,
    now());
END $fn$;

CREATE FUNCTION record_backtest_result(p_run bigint, p_capability text, p_metric text,
  p_numerator numeric, p_denominator numeric, p_value numeric, p_method text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint;
BEGIN
  cur := assert_run_capability(p_run, p_capability);
  INSERT INTO backtest_results (run_id, metric, epoch, numerator, denominator, value,
    method_version, computed_at)
  VALUES (p_run, p_metric, cur, p_numerator, p_denominator, p_value, p_method, now());
END $fn$;

-- Every application object moves to edgewise_owner (NOLOGIN), so no login role owns a table or a
-- definer function. Alembic's bookkeeping table stays with the migration role.
DO $do$
DECLARE o record;
BEGIN
  FOR o IN SELECT c.relname, c.relkind FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','v','S')
              AND c.relname <> 'alembic_version'
              AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'a'
                                AND c.relkind = 'S')
  LOOP
    EXECUTE format('ALTER %s public.%I OWNER TO edgewise_owner',
      CASE o.relkind WHEN 'r' THEN 'TABLE' WHEN 'v' THEN 'VIEW' ELSE 'SEQUENCE' END, o.relname);
  END LOOP;
  FOR o IN SELECT p.oid::regprocedure AS sig FROM pg_proc p
            WHERE p.pronamespace = 'public'::regnamespace
              AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER FUNCTION %s OWNER TO edgewise_owner', o.sig);
  END LOOP;
END $do$;
ALTER FUNCTION evaluate_feed_health(bigint, timestamptz, int, int, int, text)
  SET search_path = pg_catalog, public;

REVOKE ALL ON eval_datasets, eval_cases, backtest_runs, run_input_manifests, run_input_sessions,
  run_leases, run_case_inputs, run_case_results, backtest_results FROM edgewise_app, edgewise_worker;
GRANT SELECT ON eval_datasets, eval_cases, backtest_runs, run_input_manifests, run_input_sessions,
  run_case_inputs, run_case_results, backtest_results TO edgewise_app, edgewise_worker;
-- the capability digest is unreadable; the rest of the lease is not
GRANT SELECT (run_id, epoch, owner_label, acquired_at, expires_at, superseded_at)
  ON run_leases TO edgewise_app, edgewise_worker;

REVOKE ALL ON FUNCTION eval_cases_of_a_draft() FROM PUBLIC;
REVOKE ALL ON FUNCTION membership_frozen() FROM PUBLIC;
REVOKE ALL ON FUNCTION run_lifecycle() FROM PUBLIC;
REVOKE ALL ON FUNCTION fence_current_lease() FROM PUBLIC;
REVOKE ALL ON FUNCTION fence_through_job() FROM PUBLIC;
REVOKE ALL ON FUNCTION assert_run_capability(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION assert_capability(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION acquire_run_lease(bigint, text, interval) FROM PUBLIC;
REVOKE ALL ON FUNCTION terminalize_run(bigint, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_backtest_run(bigint, bigint, text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION start_backtest_run(bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_eval_dataset(text, bigint, text, jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION freeze_eval_dataset(bigint, int) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_run_explanation_job(bigint, text, text, text, text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION bind_job_evidence(bigint, bigint, bytea, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION bind_case(bigint, text, text, bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION record_case_result(bigint, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION record_backtest_result(bigint, text, text, numeric, numeric, numeric, text) FROM PUBLIC;
-- the API creates datasets and runs; the worker runs them
GRANT EXECUTE ON FUNCTION create_backtest_run(bigint, bigint, text, text, text, text) TO edgewise_app;
GRANT EXECUTE ON FUNCTION create_eval_dataset(text, bigint, text, jsonb) TO edgewise_app;
GRANT EXECUTE ON FUNCTION freeze_eval_dataset(bigint, int) TO edgewise_app;
GRANT EXECUTE ON FUNCTION start_backtest_run(bigint) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION acquire_run_lease(bigint, text, interval) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION terminalize_run(bigint, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION create_run_explanation_job(bigint, text, text, text, text, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION bind_job_evidence(bigint, bigint, bytea, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION bind_case(bigint, text, text, bigint) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION record_case_result(bigint, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION record_backtest_result(bigint, text, text, numeric, numeric, numeric, text) TO edgewise_worker;
"""

TABLES = (
    "backtest_results",
    "run_case_results",
    "run_case_inputs",
    "run_leases",
    "run_input_sessions",
    "run_input_manifests",
    "backtest_runs",
    "eval_cases",
    "eval_datasets",
)
FUNCTIONS = (
    "record_backtest_result(bigint, text, text, numeric, numeric, numeric, text)",
    "record_case_result(bigint, text, text, text)",
    "bind_case(bigint, text, text, bigint)",
    "bind_job_evidence(bigint, bigint, bytea, text)",
    "create_run_explanation_job(bigint, text, text, text, text, text, text, text)",
    "freeze_eval_dataset(bigint, int)",
    "create_eval_dataset(text, bigint, text, jsonb)",
    "start_backtest_run(bigint)",
    "create_backtest_run(bigint, bigint, text, text, text, text)",
    "terminalize_run(bigint, text, text, text)",
    "acquire_run_lease(bigint, text, interval)",
    "assert_run_capability(bigint, text)",
    "fence_through_job()",
    "fence_current_lease()",
    "run_lifecycle()",
    "run_lease_append_only()",
    "manifest_frozen()",
    "membership_frozen()",
    "eval_cases_of_a_draft()",
    "eval_dataset_lifecycle()",
)
MR_A_TRIGGERS = (
    ("trg_fence_run_jobs", "explanation_jobs"),
    ("trg_fence_job_transition", "explanation_jobs"),
    ("trg_fence_attempts", "explanation_attempts"),
    ("trg_fence_reservations", "budget_reservations"),
    ("trg_fence_attempt_results", "explanation_attempt_results"),
    ("trg_fence_settlements", "budget_reservation_settlements"),
)


def upgrade() -> None:
    for statement in split_statements(SCRIPT):
        op.execute(statement)


def _mr_a_assert_capability() -> str:
    mr_a = importlib.import_module("app.models.alembic.versions.0017_explanation_layer")
    return next(
        s
        for s in split_statements(mr_a.SCRIPT)
        if s.startswith("CREATE FUNCTION assert_capability(")
    )


def downgrade() -> None:
    op.execute("REASSIGN OWNED BY edgewise_owner TO CURRENT_USER")
    for name, table in MR_A_TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON {table}")
    op.execute("ALTER TABLE explanation_jobs DROP CONSTRAINT explanation_jobs_run_epoch_fkey")
    op.execute("ALTER TABLE explanation_jobs DROP CONSTRAINT explanation_jobs_run_cutoff_fkey")
    for table in TABLES:
        op.execute(f"DROP TABLE {table}")
    op.execute("ALTER TABLE discrepancies DROP CONSTRAINT discrepancies_episode_provenance_key")
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION {function}")
    op.execute(
        _mr_a_assert_capability().replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    )
    op.execute("REVOKE ALL ON FUNCTION assert_capability(bigint, text) FROM PUBLIC")
    op.execute(
        "ALTER FUNCTION evaluate_feed_health(bigint, timestamptz, int, int, int, text) "
        "SET search_path = public"
    )
    # restore the Wave 2 transition guard's comparison, which no longer needs to exclude is_complete
    op.execute(
        "DO $do$ DECLARE d text; BEGIN "
        "SELECT pg_get_functiondef('enforce_derivation_transition()'::regprocedure) INTO d; "
        "EXECUTE replace(d, $q$,'is_complete'$q$, $q$$q$); END $do$"
    )
    op.execute(
        "ALTER TABLE session_derivations DROP CONSTRAINT session_derivations_id_is_complete_key"
    )
    op.execute("ALTER TABLE session_derivations DROP COLUMN is_complete")
    op.execute("DROP EXTENSION IF EXISTS pgcrypto")
