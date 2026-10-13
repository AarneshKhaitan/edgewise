import { Navigate, Route, Routes } from "react-router-dom";
import { AuthGate } from "./auth/AuthGate";
import { ScenarioPanel } from "./dev/ScenarioPanel";
import { Layout } from "./Layout";
import { FIXTURE_API } from "./lib/dataSource";
import { FeedHealthView } from "./views/FeedHealthView";
import { FeedView } from "./views/FeedView";
import {
  AnalyticsView,
  BacktestView,
  BacktestsView,
  DatasetView,
  DatasetsView,
} from "./views/EvaluationViews";
import { ReportView } from "./views/ReportView";
import { SessionView, SessionsView } from "./views/SessionsView";

// Feed, report, feed health and sessions (Wave 1 exit), plus the evaluation views of revision 2.14:
// analytics, backtests and datasets. Configuration and preferences stay contract-only (501).
export default function App() {
  return (
    <>
      <AuthGate>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<FeedView />} />
            <Route path="d/:id" element={<ReportView />} />
            {/* Not /health: that is the API liveness route, proxied in development (Wave 3 demo). */}
            <Route path="feed-health" element={<FeedHealthView />} />
            <Route path="sessions" element={<SessionsView />} />
            <Route path="sessions/:id" element={<SessionView />} />
            <Route path="analytics" element={<AnalyticsView />} />
            <Route path="backtests" element={<BacktestsView />} />
            <Route path="backtests/:id" element={<BacktestView />} />
            <Route path="datasets" element={<DatasetsView />} />
            <Route path="datasets/:id" element={<DatasetView />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </AuthGate>
      {/* Outside the gate, so a 401 or pending scenario can be switched back. */}
      {FIXTURE_API && <ScenarioPanel />}
    </>
  );
}
