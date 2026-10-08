import type { Health, Ready } from "./api/health";

export function HealthView({ health, ready }: { health: Health; ready: Ready }) {
  return (
    <section aria-label="system health">
      <h2>
        {health.service} <small>v{health.version} · {health.environment} · {health.git_sha}</small>
      </h2>
      <p role="status" data-status={ready.status}>
        {ready.status === "ok" && "All systems operational"}
        {ready.status === "degraded" && "Degraded: an optional dependency is down"}
        {ready.status === "unavailable" && "Unavailable: a required dependency is down"}
      </p>
      <ul>
        {Object.entries(ready.dependencies).map(([name, dep]) => (
          <li key={name} data-state={dep.state}>
            {name} ({dep.class}): {dep.state}
          </li>
        ))}
      </ul>
    </section>
  );
}
