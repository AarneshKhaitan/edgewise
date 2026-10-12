import { Navigate, Route, Routes } from "react-router-dom";
import { AuthGate } from "./auth/AuthGate";
import { Layout } from "./Layout";
import { FeedHealthView } from "./views/FeedHealthView";
import { FeedView } from "./views/FeedView";
import { ReportView } from "./views/ReportView";
import { SessionView, SessionsView } from "./views/SessionsView";

// Mandatory for the Wave 1 exit: feed, report, feed health, sessions. Analytics, backtests,
// configuration and dataset administration are optional shells and are not built here.
export default function App() {
  return (
    <AuthGate>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<FeedView />} />
          <Route path="d/:id" element={<ReportView />} />
          <Route path="health" element={<FeedHealthView />} />
          <Route path="sessions" element={<SessionsView />} />
          <Route path="sessions/:id" element={<SessionView />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthGate>
  );
}
