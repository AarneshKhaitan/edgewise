import { type CSSProperties, type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  RUN_IN_FLIGHT,
  useAnalytics,
  useBacktest,
  useBacktests,
  useCreateDataset,
  useDataset,
  useDatasets,
  useFreezeDataset,
  useStartBacktest,
} from "../api/queries";
import type {
  AnalyticsFigures,
  BacktestCase,
  BacktestState,
  EvalCaseInput,
  EvalDataset,
  Figure,
  ReferenceLabel,
} from "../api/types";
import { useCurrentUser } from "../auth/AuthGate";
import { DemoNote, OriginTag } from "../components/EpisodeBadge";
import { EmptyState, ErrorState, LoadingState } from "../components/ErrorState";
import { EXPLANATION_COPY } from "../components/ScreeningBadge";
import { Explanation } from "./ReportView";
import { PageHeader, Provenance } from "../components/Provenance";
import { formatCount, formatPercent, formatTime } from "../lib/format";

const cases = (n: number) => `${n} ${n === 1 ? "case" : "cases"}`;

// --- the figures (OUT-03: an uncomputable figure is unavailable with its reason, never zero) --------

const FIGURES: { key: keyof AnalyticsFigures; label: string; definition: string }[] = [
  {
    key: "coverage",
    label: "Attribution coverage",
    definition:
      "Cases given one of the three supported causes, out of every case. Unresolved, deferred, failed and unfinished cases stay in the denominator.",
  },
  {
    key: "accuracy",
    label: "Explanation accuracy",
    definition:
      "Answers matching the analyst's reference, out of cases whose reference is not ambiguous. Abstentions and failures count as incorrect.",
  },
  {
    key: "ambiguity",
    label: "Reference ambiguity",
    definition: "Cases the analyst labelled ambiguous, out of every case.",
  },
  {
    key: "model_unresolved",
    label: "Model unresolved",
    definition: "Cases where the model's own answer was unresolved, out of every case. Not the same as ambiguity.",
  },
];
// Closing-line value is not computed in Wave 4 (decision 2.12): the API still reports it as
// unavailable, but the dashboard shows only the figures that are computed.

function FigureCard({ label, definition, figure }: { label: string; definition: string; figure: Figure }) {
  const counts = figure.numerator === null ? null : `${figure.numerator} of ${figure.denominator}`;
  // Presentational: each figure is a ratio, drawn as a ring. Only an available value fills it; an
  // unavailable or insufficient figure gets an empty, hatched ring rather than a ring at zero.
  const ratio = figure.state === "available" && figure.value !== null ? Math.min(Math.max(figure.value, 0), 1) : null;
  return (
    <article
      className={`figure-card is-${figure.state}`}
      data-testid="figure"
      data-state={figure.state}
      style={ratio === null ? undefined : ({ "--ratio": ratio } as CSSProperties)}
    >
      <span className="figure-ring" aria-hidden="true" />
      <h3>{label}</h3>
      {figure.state === "available" ? (
        <p className="figure-value">{formatPercent(figure.value, 1)}</p>
      ) : (
        <p className="figure-value figure-missing">{figure.state === "insufficient" ? "Insufficient" : "Unavailable"}</p>
      )}
      {counts && <p className="figure-counts">{counts}</p>}
      {figure.reason && <p className="figure-reason">{figure.reason}</p>}
      <p className="muted figure-definition">{definition}</p>
    </article>
  );
}

function FigureGrid({ figures }: { figures: AnalyticsFigures }) {
  return (
    <div className="figure-grid">
      {FIGURES.map((f) => (
        <FigureCard key={f.key} label={f.label} definition={f.definition} figure={figures[f.key]} />
      ))}
    </div>
  );
}

const NO_CLAIM =
  "Experimental figures over an analyst-labelled dataset: no significance, calibration or final accuracy is claimed.";

/** UC4: the latest completed run's figures. Runs are never merged or averaged. */
export function AnalyticsView() {
  const analytics = useAnalytics();
  const data = analytics.data;
  return (
    <section className="view view-analytics">
      <PageHeader
        title="Analytics"
        intro="How the explanations scored on the most recent completed backtest, each figure with its own numerator and denominator."
        updatedAt={analytics.dataUpdatedAt}
        refreshing={analytics.isFetching}
      />
      {analytics.isPending && <LoadingState what="analytics" />}
      {analytics.isError && <ErrorState error={analytics.error} onRetry={() => void analytics.refetch()} />}
      {data && (
        <>
          <p className="source-note" data-testid="analytics-source">
            {data.metadata.run_id !== null ? (
              <>
                From <Link to={`/backtests/${data.metadata.run_id}`}>backtest #{data.metadata.run_id}</Link>, the
                latest completed run. Partial and failed runs never enter these figures.
              </>
            ) : (
              <>No backtest has completed yet, so every figure is unavailable. Start one from Backtests.</>
            )}
          </p>
          {data.metadata.run_id !== null && <AnalyticsOrigin runId={String(data.metadata.run_id)} />}
          <FigureGrid figures={data.figures} />
          <p className="muted">{NO_CLAIM}</p>
          <Provenance metadata={data.metadata} />
        </>
      )}
    </section>
  );
}

/** Revision 2.14 row 6: figures scored on a demo dataset say so. */
function AnalyticsOrigin({ runId }: { runId: string }) {
  const run = useBacktest(runId);
  if (run.data?.backtest.origin !== "demo") return null;
  return <DemoNote what="The cases behind these figures" />;
}

// --- backtests -------------------------------------------------------------------------------------

/** Dataset names by id, so a run says which dataset it replayed rather than a bare number. */
function useDatasetNames(): (id: string) => string {
  const datasets = useDatasets();
  const names = new Map((datasets.data?.pages.flatMap((p) => p.items) ?? []).map((d) => [d.id, d.name]));
  return (id) => names.get(id) ?? `Dataset ${id}`;
}

const RUN_LABEL: Record<BacktestState, string> = {
  queued: "Queued",
  running: "Running",
  completed: "Completed",
  partial: "Partial",
  failed: "Failed",
  aborted: "Aborted",
};

function RunState({ state }: { state: BacktestState }) {
  return (
    <span className={`run-state is-${state}`} data-testid="run-state">
      {RUN_IN_FLIGHT.has(state) && <span className="spinner" aria-hidden="true" />}
      {RUN_LABEL[state]}
    </span>
  );
}

/** A queued run normally starts within a poll or two; longer means no worker is running. */
const STALE_QUEUE_SECONDS = 30;
const waitingSeconds = (createdAt: string, fetchedAt: number) => (fetchedAt - Date.parse(createdAt)) / 1000;

const WORKER_NOTE =
  "A run is executed by the controlled worker, one at a time, with the provider-call cap the operator set. With the model switched off, every case is deferred and nothing is sent.";

/** Start a backtest on a frozen dataset: the third granted write (revision 2.14). */
function StartBacktest({ fixedDatasetId, fixedDatasetName }: { fixedDatasetId?: string; fixedDatasetName?: string }) {
  const navigate = useNavigate();
  const start = useStartBacktest();
  const datasets = useDatasets();
  const frozen = (datasets.data?.pages.flatMap((p) => p.items) ?? []).filter((d) => d.state === "frozen");
  const [datasetId, setDatasetId] = useState(fixedDatasetId ?? "");
  const [note, setNote] = useState("");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const id = (fixedDatasetId ?? datasetId).trim();
    if (!id) return;
    start.mutate(
      { dataset_id: id, note: note.trim() || null },
      { onSuccess: (run) => navigate(`/backtests/${run.id}`) },
    );
  };

  // Revision 2.14, row 4: any provisioned analyst can list datasets, so a run is started by choosing
  // one. The typed id is only a fallback for when the list itself cannot be read.
  const canList = !datasets.isError;
  return (
    <form className="panel start-run" aria-label="Start a backtest" onSubmit={submit}>
      <h2>Start a backtest</h2>
      <p className="muted">{WORKER_NOTE}</p>
      <div className="form-row">
        {fixedDatasetId ? (
          <p>
            Replays <strong>{fixedDatasetName ?? fixedDatasetId}</strong>
          </p>
        ) : canList ? (
          <label>
            Frozen dataset
            <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)} required disabled={datasets.isPending}>
              <option value="">{datasets.isPending ? "Loading datasets…" : "Choose a frozen dataset"}</option>
              {frozen.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} · {cases(d.case_count)}
                  {d.origin === "demo" ? " · Demo" : ""}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <label>
            Frozen dataset id
            <input value={datasetId} onChange={(e) => setDatasetId(e.target.value)} required inputMode="numeric" />
          </label>
        )}
        <label>
          Note (optional)
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
        </label>
        <button type="submit" className="button" disabled={start.isPending}>
          {start.isPending ? "Starting…" : "Start backtest"}
        </button>
      </div>
      {datasets.isSuccess && frozen.length === 0 && (
        <p className="muted">No dataset is frozen yet. Freeze one under Datasets first.</p>
      )}
      {start.isError && <ErrorState error={start.error} />}
    </form>
  );
}

export function BacktestsView() {
  const runs = useBacktests();
  const datasetName = useDatasetNames();
  const items = runs.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <section className="view view-backtests">
      <PageHeader
        title="Backtests"
        intro="Replays of a frozen, analyst-labelled dataset through the explanation pipeline, pinned to their inputs at creation."
        updatedAt={runs.dataUpdatedAt}
        refreshing={runs.isFetching}
      />
      <StartBacktest />
      {runs.isPending && <LoadingState what="backtests" />}
      {runs.isError && <ErrorState error={runs.error} onRetry={() => void runs.refetch()} />}
      {runs.isSuccess && items.length === 0 && (
        <EmptyState title="No backtests yet">Start one above on a frozen dataset.</EmptyState>
      )}
      {items.length > 0 && (
        <div className="table-scroll">
          <table aria-label="Backtests" className="data-table">
            <thead>
              <tr>
                <th scope="col">Run</th>
                <th scope="col">State</th>
                <th scope="col">Requested</th>
                <th scope="col">Dataset</th>
                <th scope="col" className="num">Bound</th>
                <th scope="col" className="num">Attempted</th>
                <th scope="col" className="num">Unfinished</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.id} data-testid="backtest">
                  <th scope="row">
                    <span className="name-with-tag">
                      <Link to={`/backtests/${r.id}`}>#{r.id}</Link>
                      <OriginTag origin={r.origin} />
                    </span>
                  </th>
                  <td>
                    <RunState state={r.state} />
                  </td>
                  <td>{formatTime(r.created_at)}</td>
                  <td>{datasetName(r.dataset_id)}</td>
                  <td className="num">{formatCount(r.bound_count)}</td>
                  <td className="num">{formatCount(r.attempted_count)}</td>
                  <td className="num">{formatCount(r.unfinished_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {runs.hasNextPage && (
        <button type="button" className="button button-wide" onClick={() => runs.fetchNextPage()}>
          Load more
        </button>
      )}
    </section>
  );
}

export function BacktestView() {
  const { id = "" } = useParams();
  const run = useBacktest(id);
  const datasetName = useDatasetNames();
  const data = run.data;
  return (
    <section className="view view-backtest">
      <Link className="back" to="/backtests">
        ← Backtests
      </Link>
      {run.isPending && <LoadingState what="the backtest" />}
      {run.isError && <ErrorState error={run.error} onRetry={() => void run.refetch()} />}
      {data && (
        <>
          <PageHeader title={`Backtest #${data.backtest.id}`} updatedAt={run.dataUpdatedAt} refreshing={run.isFetching} polls={false} />
          {data.backtest.origin === "demo" && <DemoNote what="This run's cases" />}
          <div className="panel run-summary">
            <RunState state={data.backtest.state} />
            <dl className="facts">
              <div>
                <dt>Dataset</dt>
                <dd>{datasetName(data.backtest.dataset_id)}</dd>
              </div>
              <div>
                <dt>Requested</dt>
                <dd>{formatTime(data.backtest.created_at)}</dd>
              </div>
              <div>
                <dt>Cases bound</dt>
                <dd>{formatCount(data.backtest.bound_count)}</dd>
              </div>
              <div>
                <dt>Sent to the model</dt>
                <dd>{formatCount(data.backtest.attempted_count)}</dd>
              </div>
              <div>
                <dt>Unfinished</dt>
                <dd>{formatCount(data.backtest.unfinished_count)}</dd>
              </div>
            </dl>
            {data.failure_reason && <p className="inline-error">Failed: {data.failure_reason}</p>}
            {RUN_IN_FLIGHT.has(data.backtest.state) && <p className="muted">{WORKER_NOTE}</p>}
            {data.backtest.state === "queued" && waitingSeconds(data.backtest.created_at, run.dataUpdatedAt) > STALE_QUEUE_SECONDS && (
              <p className="source-note" data-testid="no-worker-note">
                Still queued after {STALE_QUEUE_SECONDS} seconds: no worker has picked this run up yet. Runs are executed by the
                explanation worker (window 2 of the demo setup); start it and this run proceeds on its own.
              </p>
            )}
            {!RUN_IN_FLIGHT.has(data.backtest.state) && data.backtest.attempted_count === 0 && data.backtest.bound_count > 0 && (
              <p className="source-note" data-testid="model-off-note">
                No case reached the model: it was switched off for this run, so every case was deferred.
                The figures below score those deferrals, as the rules require; they say nothing about explanation
                quality.
              </p>
            )}
          </div>
          <RunCases cases={data.cases} />
          {data.analytics ? (
            <>
              <h2>This run's figures</h2>
              <FigureGrid figures={data.analytics} />
              <p className="muted">{NO_CLAIM}</p>
            </>
          ) : (
            <p className="muted">Figures appear once the run settles.</p>
          )}
          <Provenance metadata={data.metadata} />
        </>
      )}
    </section>
  );
}

const DEFER_COPY: Record<string, string> = {
  provider_unavailable: "the model was switched off for this run",
  budget_exhausted: "the budget was exhausted",
  daily_call_limit: "the daily call limit was reached",
  local_call_cap: "the worker's call cap was spent",
  concurrency_limit: "another explanation was in progress",
};

/** Each case with the model's answer, as the report shows a live explanation. */
function RunCases({ cases }: { cases: BacktestCase[] }) {
  if (cases.length === 0) return null;
  return (
    <section aria-label="Cases" className="run-cases">
      <h2>Cases</h2>
      {cases.map((c) => (
        <article key={c.case_id} className="panel run-case" data-testid="run-case" data-state={c.explanation_state}>
          <p className="run-case-head">
            <Link to={`/d/${c.case_id}`}>Discrepancy #{c.case_id}</Link> · {c.event}
          </p>
          {c.attribution ? (
            <Explanation a={c.attribution} />
          ) : (
            <p className="muted">
              {EXPLANATION_COPY[c.explanation_state]}
              {c.explanation_state === "deferred" && c.defer_reason && <> — {DEFER_COPY[c.defer_reason] ?? c.defer_reason}</>}
            </p>
          )}
        </article>
      ))}
    </section>
  );
}

// --- datasets (privileged, UC12) -------------------------------------------------------------------

const REFERENCES: [ReferenceLabel, string][] = [
  ["stale_pricing", "Stale pricing"],
  ["liquidity_driven", "Liquidity-driven"],
  ["information_driven", "Information-driven"],
  ["unresolved", "Unresolved"],
  ["ambiguous", "Ambiguous"],
];

const blankCase = (): EvalCaseInput => ({
  discrepancy_id: "",
  reference: "stale_pricing",
  rationale: "",
  evidence_ref: "",
  labelled_at: "",
  case_version: "v1",
});

function CreateDataset() {
  const navigate = useNavigate();
  const create = useCreateDataset();
  const [name, setName] = useState("");
  const [cases, setCases] = useState<EvalCaseInput[]>([blankCase()]);
  const set = (i: number, patch: Partial<EvalCaseInput>) =>
    setCases((all) => all.map((c, j) => (j === i ? { ...c, ...patch } : c)));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const labelledAt = new Date().toISOString();
    create.mutate(
      { name: name.trim(), cases: cases.map((c) => ({ ...c, labelled_at: labelledAt })) },
      { onSuccess: (d) => navigate(`/datasets/${d.id}`) },
    );
  };

  return (
    <form className="panel create-dataset" aria-label="Create a dataset" onSubmit={submit}>
      <h2>Create a dataset</h2>
      <p className="muted">
        Label each case by its discrepancy number. One case per episode revision; the labels are never shown to the
        explanation pipeline.
      </p>
      <label className="field">
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} />
      </label>
      {cases.map((c, i) => (
        <fieldset className="case-row" key={i} aria-label={`Case ${i + 1}`}>
          <legend>Case {i + 1}</legend>
          <label>
            Discrepancy
            <input
              value={c.discrepancy_id}
              onChange={(e) => set(i, { discrepancy_id: e.target.value })}
              required
              inputMode="numeric"
            />
          </label>
          <label>
            Reference
            <select value={c.reference} onChange={(e) => set(i, { reference: e.target.value as ReferenceLabel })}>
              {REFERENCES.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <label className="wide">
            Rationale
            <input value={c.rationale} onChange={(e) => set(i, { rationale: e.target.value })} required />
          </label>
          <label>
            Evidence reference
            <input value={c.evidence_ref} onChange={(e) => set(i, { evidence_ref: e.target.value })} required />
          </label>
          <label>
            Version
            <input value={c.case_version} onChange={(e) => set(i, { case_version: e.target.value })} required />
          </label>
          {cases.length > 1 && (
            <button type="button" className="button button-quiet" onClick={() => setCases((all) => all.filter((_, j) => j !== i))}>
              Remove
            </button>
          )}
        </fieldset>
      ))}
      <div className="form-row">
        <button type="button" className="button button-quiet" onClick={() => setCases((all) => [...all, blankCase()])}>
          Add a case
        </button>
        <button type="submit" className="button" disabled={create.isPending}>
          {create.isPending ? "Creating…" : "Create draft"}
        </button>
      </div>
      {create.isError && <ErrorState error={create.error} />}
    </form>
  );
}

function DatasetState({ dataset }: { dataset: EvalDataset }) {
  return (
    <span className={`run-state is-${dataset.state === "frozen" ? "completed" : "queued"}`}>
      {dataset.state === "frozen" ? "Frozen" : "Draft"}
    </span>
  );
}

export function DatasetsView() {
  const me = useCurrentUser();
  const datasets = useDatasets();
  const items = datasets.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <section className="view view-datasets">
      <PageHeader
        title="Evaluation datasets"
        intro="Analyst-labelled reference cases. A draft can be changed; freezing digests its cases and makes them immutable, and only a frozen dataset can be backtested."
        updatedAt={datasets.dataUpdatedAt}
        refreshing={datasets.isFetching}
        polls={false}
      />
      {!me.privileged && (
        <p className="source-note" data-testid="datasets-note">
          Datasets are created and labelled by administrators. You can see them all here and start a backtest on any
          frozen one from Backtests.
        </p>
      )}
      {me.privileged && <CreateDataset />}
      {datasets.isPending && <LoadingState what="datasets" />}
      {datasets.isError && <ErrorState error={datasets.error} onRetry={() => void datasets.refetch()} />}
      {datasets.isSuccess && items.length === 0 && <EmptyState title="No datasets yet" />}
      {items.length > 0 && (
        <div className="table-scroll">
          <table aria-label="Datasets" className="data-table">
            <thead>
              <tr>
                <th scope="col">Dataset</th>
                <th scope="col">State</th>
                <th scope="col" className="num">Cases</th>
                <th scope="col">Created</th>
                <th scope="col">Frozen</th>
              </tr>
            </thead>
            <tbody>
              {items.map((d) => (
                <tr key={d.id} data-testid="dataset">
                  <th scope="row">
                    <span className="name-with-tag">
                      <Link to={`/datasets/${d.id}`}>{d.name}</Link>
                      <OriginTag origin={d.origin} />
                    </span>
                  </th>
                  <td>
                    <DatasetState dataset={d} />
                  </td>
                  <td className="num">{d.case_count}</td>
                  <td>{formatTime(d.created_at)}</td>
                  <td>{d.frozen_at ? formatTime(d.frozen_at) : "Not yet"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Freeze({ dataset }: { dataset: EvalDataset }) {
  const freeze = useFreezeDataset(dataset.id);
  const [confirmed, setConfirmed] = useState(false);
  return (
    <form
      className="panel"
      aria-label="Freeze this dataset"
      onSubmit={(e) => {
        e.preventDefault();
        freeze.mutate(dataset.case_count);
      }}
    >
      <h2>Freeze</h2>
      <p className="muted">
        Freezing is one-way: the {cases(dataset.case_count)} above become immutable and digested.
      </p>
      <label className="checkbox">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />I have checked
        the {cases(dataset.case_count)}
      </label>
      <button type="submit" className="button" disabled={!confirmed || freeze.isPending}>
        {freeze.isPending ? "Freezing…" : "Freeze dataset"}
      </button>
      {freeze.isError && <ErrorState error={freeze.error} />}
    </form>
  );
}

export function DatasetView() {
  const { id = "" } = useParams();
  const detail = useDataset(id);
  const data = detail.data;
  return (
    <section className="view view-dataset">
      <Link className="back" to="/datasets">
        ← Datasets
      </Link>
      {detail.isPending && <LoadingState what="the dataset" />}
      {detail.isError && (
        <>
          <p className="source-note">A dataset's labelled cases are visible to administrators only.</p>
          <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
        </>
      )}
      {data && (
        <>
          <PageHeader title={data.dataset.name} updatedAt={detail.dataUpdatedAt} refreshing={detail.isFetching} polls={false} />
          {data.dataset.origin === "demo" && <DemoNote what="Cases in this dataset" />}
          <div className="panel">
            <DatasetState dataset={data.dataset} />
            <dl className="facts">
              <div>
                <dt>Cases</dt>
                <dd>{data.dataset.case_count}</dd>
              </div>
              <div>
                <dt>Created</dt>
                <dd>{formatTime(data.dataset.created_at)}</dd>
              </div>
              <div>
                <dt>Manifest</dt>
                <dd className="mono">{data.dataset.manifest_digest ?? "Assigned when frozen"}</dd>
              </div>
            </dl>
          </div>
          <div className="table-scroll">
            <table aria-label="Cases" className="data-table">
              <thead>
                <tr>
                  <th scope="col">Discrepancy</th>
                  <th scope="col">Reference</th>
                  <th scope="col">Rationale</th>
                  <th scope="col">Evidence</th>
                  <th scope="col">Labelled</th>
                </tr>
              </thead>
              <tbody>
                {data.cases.map((c) => (
                  <tr key={c.discrepancy_id} data-testid="case">
                    <th scope="row">
                      <Link to={`/d/${c.discrepancy_id}`}>#{c.discrepancy_id}</Link>
                    </th>
                    <td>{REFERENCES.find(([v]) => v === c.reference)?.[1] ?? c.reference}</td>
                    <td>{c.rationale}</td>
                    <td className="mono">{c.evidence_ref}</td>
                    <td>
                      {formatTime(c.labelled_at)} · {c.case_version}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.dataset.state === "draft" ? <Freeze dataset={data.dataset} /> : <StartBacktest fixedDatasetId={data.dataset.id} fixedDatasetName={data.dataset.name} />}
          <Provenance metadata={data.metadata} />
        </>
      )}
    </section>
  );
}
