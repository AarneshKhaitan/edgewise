import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "../components/ui/button";

/**
 * Development only, and only under `npm run dev:fixtures`: choose what the fixture API answers, to
 * put each documented state on screen on purpose. The choice travels to dev/fixtureApi.ts as a
 * cookie. Not rendered in a build, in tests, or against the real API.
 */
const COOKIE = "edgewise-scenario"; // dev/fixtureApi.ts SCENARIO_COOKIE

// Arrays, not objects: JavaScript puts integer-like keys ("401") first, so object order would lie.
type Key = "me" | "feed" | "report" | "health" | "sessions" | "analytics" | "ready" | "latency";
type Scenario = Partial<Record<Key, string>>;

const OPTIONS: Record<Key, { label: string; choices: [value: string, text: string][] }> = {
  me: {
    label: "Identity (/api/me)",
    choices: [["analyst", "Analyst"], ["privileged", "Administrator"], ["pending", "Pending: awaiting access"], ["401", "401 sign-in required"], ["501", "501 no verifier configured"], ["503", "503 dependency down"], ["network", "API unreachable"]],
  },
  feed: {
    label: "Feed",
    choices: [["all-states", "Every explanation state"], ["page", "Fixture page (paged in threes)"], ["explanations", "Queued, running, failed"], ["empty", "Empty"], ["invalid-cursor", "Next page: 422 invalid cursor"], ["refresh-fails", "Refresh fails after first load"], ["422", "422 validation failed"], ["403", "403 no access"], ["503", "503 dependency down"]],
  },
  report: {
    label: "Report",
    choices: [["fixture", "Fixture for the id"], ["403", "403 no access"], ["404", "404 not found"], ["503", "503 dependency down"]],
  },
  health: {
    label: "Feed health",
    choices: [["fixture", "Fixture (up, down, no data)"], ["dropped-feed", "Dropped feed with history"], ["empty", "No venues"], ["503", "503 dependency down"]],
  },
  sessions: {
    label: "Sessions",
    choices: [["fixture", "Fixture"], ["empty", "None planned"], ["503", "503 dependency down"]],
  },
  analytics: {
    label: "Analytics",
    choices: [["ok", "Figures available"], ["insufficient", "Insufficient cases"], ["unavailable", "No completed run"], ["503", "503 dependency down"]],
  },
  ready: {
    label: "API readiness",
    choices: [["ok", "OK"], ["degraded", "Degraded (Redis down)"], ["unavailable", "Unavailable (Postgres down)"], ["network", "Unreachable"]],
  },
  latency: {
    label: "Response delay",
    choices: [["0", "None"], ["1500", "1.5 s (see loading states)"]],
  },
};

function readScenario(): Scenario {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${COOKIE}=`));
  if (!match) return {};
  try {
    return JSON.parse(decodeURIComponent(match.slice(COOKIE.length + 1))) as Scenario;
  } catch {
    return {};
  }
}

export function ScenarioPanel() {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [scenario, setScenario] = useState<Scenario>(readScenario);

  function update(next: Scenario) {
    setScenario(next);
    document.cookie = `${COOKIE}=${encodeURIComponent(JSON.stringify(next))}; path=/; SameSite=Strict`;
    void client.resetQueries();
  }

  return (
    <aside className={`scenario-panel${open ? " is-open" : ""}`} aria-label="Fixture scenarios">
      <button type="button" className="scenario-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        Fixture scenarios
      </button>
      {open && (
        <form className="scenario-form" onSubmit={(e) => e.preventDefault()}>
          <p className="muted">Development only. Chooses what the fixture API answers; the UI code is unchanged.</p>
          {(Object.keys(OPTIONS) as Key[]).map((key) => (
            <label key={key}>
              <span>{OPTIONS[key].label}</span>
              <select
                value={scenario[key] ?? OPTIONS[key].choices[0][0]}
                onChange={(e) => update({ ...scenario, [key]: e.target.value })}
              >
                {OPTIONS[key].choices.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <Button type="button" variant="outline" size="sm" onClick={() => update({})}>
            Reset to defaults
          </Button>
        </form>
      )}
    </aside>
  );
}
