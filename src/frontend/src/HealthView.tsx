import type { Health, Ready } from "./api/health";
import { formatTime } from "./lib/format";

export function HealthView({ health, ready }: { health: Health; ready: Ready }) {
  return (
    <section aria-label="system health" className="system-health">
      <h3>
        {health.service} <small>v{health.version} · {health.environment} · {health.git_sha}</small>
      </h3>
      <p role="status" data-status={ready.status} className={`ready ready-${ready.status}`}>
        {ready.status === "ok" && "All systems operational"}
        {ready.status === "degraded" && "Degraded: an optional dependency is down"}
        {ready.status === "unavailable" && "Unavailable: a required dependency is down"}
      </p>
      <ul className="dependencies">
        {Object.entries(ready.dependencies).map(([name, dep]) => (
          <li key={name} data-state={dep.state}>
            {name} ({dep.class}): {dep.state}
          </li>
        ))}
      </ul>
      <p className="muted">Readiness checked {formatTime(ready.checked_at)}.</p>
    </section>
  );
}
